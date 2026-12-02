# SPDX-License-Identifier: Apache-2.0
"""What scans and receivers find of private radio (walkie-talkies, CB, anything no band plan
names) follows what is kept of private radio (Settings → Storage and privacy). By default,
"never": it is shown and tunable for the run, and nothing of it reaches the disk, not in the
heard list, a saved scan, the marks' table or the log. Kept for some days, it is written and
ages out. Set back to never, it leaves the disk at once and is still shown for the run. A
restart forgets it, and what an earlier version wrote of it goes at start."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest

from tests.alerts.test_rules import pack
from tests.pipeline.test_pipeline import FakeTranscriber, FakeTranslator
from tests.pipeline.test_segmenter import EnergyVad, silence
from tests.support.app import ALERTS, BASE, Running, make_app, registry
from tests.support.fakes.pipeline import NowSource
from tests.support.wait import wait_for
from wavescribe.app import App
from wavescribe.config import parse_stations
from wavescribe.log import JsonFormatter
from wavescribe.radio import service
from wavescribe.radio.bandplan import apply_policies
from wavescribe.radio.catalog import LEFT_OUT, Catalog
from wavescribe.radio.scan import Signal, Sweep
from wavescribe.radio.stills import still
from wavescribe.radio.watch import Catch
from wavescribe.settings import Settings
from wavescribe.store import Store

PMR1 = 446_006_250  # PMR446 channel 1: private radio
HAM = 435_000_000  # the 70 cm amateur band
DAY = 86_400.0
TRACES = ("446.00625", "446006250", "446.006")  # how a log or a file could write PMR1


@pytest.fixture(autouse=True)
def default_policies():
    yield
    apply_policies()  # each test starts from the defaults


def pmr(**kw) -> Signal:
    return Signal(
        PMR1,
        -30.0,
        18.0,
        9e3,
        band="pmr446",
        mode="nfm",
        privacy="private",
        label="PMR446 walkie-talkies, channel 1",
        **kw,
    )


def ham() -> Signal:
    return Signal(HAM, -35.0, 15.0, 9e3, band="70cm", mode="nfm", privacy="amateur", label="70 cm")


def mixed_sweep() -> Sweep:
    """430 to 450 MHz: amateur radio, then spectrum no plan lists and PMR446 (both private
    here), with a peak at the amateur signal and one at PMR446 channel 1."""
    freqs = np.linspace(430e6, 450e6, 4001)
    db = np.zeros(4001)
    db[np.argmin(abs(freqs - HAM))] = 20.0
    db[np.argmin(abs(freqs - PMR1))] = 25.0
    return Sweep(430_000_000, 450_000_000, 5_000, freqs, db, 2.0)


def scan_files(root: Path) -> dict[str, dict]:
    d = root / "scans"
    return {p.name: json.loads(p.read_text("utf-8")) for p in sorted(d.glob("*.json"))}


def written(root: Path) -> str:
    """Everything the heard list and the saved scans hold on disk, as text."""
    files = [root / "heard.json", *sorted((root / "scans").glob("*"))]
    return "".join(p.read_text("utf-8") for p in files if p.is_file())


def peak_at(scan: dict, hz: float) -> float:
    sp = scan["spectrum"]
    step = (sp["stop_mhz"] - sp["start_mhz"]) * 1e6 / len(sp["db"])
    return sp["db"][int((hz - sp["start_mhz"] * 1e6) // step)]


@pytest.fixture
def json_log(tmp_path: Path):
    """The app log as serve writes it (``wavescribe.jsonl``: JSON lines, INFO and up)."""
    path = tmp_path / "wavescribe.jsonl"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("wavescribe")
    level = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    yield path
    root.removeHandler(handler)
    root.setLevel(level)
    handler.close()


@pytest.fixture
def radio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The serve app with one receiver, whose scans of PMR446 find channel 1 busy."""
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/manage/receivers", dongle)[0] == 200

    def fake_scan(serial, start, stop, region, **kw):
        freqs = np.linspace(start, stop, 100)
        db = np.where(abs(freqs - PMR1) < 2_000, 25.0, 0.0)
        kw["on_progress"](service.scanner.Progress("sweep", 1, 1))
        return Sweep(int(start), int(stop), 2500, freqs, db, 1.0), [pmr()]

    monkeypatch.setattr(service.scanner, "scan", fake_scan)
    yield r
    r.close()


def scan_pmr(r: Running) -> None:
    status, out = r.call("POST", "/api/manage/radio/scan", {"device": "x", "band": "pmr446"})
    assert status == 200, out
    wait_for(lambda: r.call("GET", "/api/manage/radio/scan")[1]["scan"]["phase"] == "done")


def private_rows(db_path: Path) -> dict[str, int]:
    """What the store holds of private radio, read from the database itself."""
    db = sqlite3.connect(db_path)
    try:
        return {
            "marks": db.execute(
                "SELECT count(*) FROM marks WHERE privacy = 'private' OR freq_hz = ?", (PMR1,)
            ).fetchone()[0],
            "catches": db.execute(
                "SELECT count(*) FROM catches WHERE privacy = 'private' OR freq_hz = ?", (PMR1,)
            ).fetchone()[0],
            "segments": db.execute(
                "SELECT count(*) FROM segments WHERE privacy = 'private' OR freq_hz = ?", (PMR1,)
            ).fetchone()[0],
        }
    finally:
        db.close()


def private_catch(t: float) -> Catch:
    return Catch(
        PMR1,
        "nfm",
        t,
        t + 2.0,
        t - 0.5,
        np.zeros(16_000, dtype=np.float32),
        station_id="walkies",
        privacy="private",
        band="pmr446",
    )


NONE = {"marks": 0, "catches": 0, "segments": 0}


# -- by default: shown for the run, nothing on disk ------------------------------------------


def test_by_default_a_private_find_is_shown_and_never_reaches_the_disk(
    radio: Running, tmp_path: Path, json_log: Path
) -> None:
    scan_pmr(radio)
    view = radio.call("GET", "/api/manage/radio")[1]
    assert [e["mhz"] for e in view["heard"]] == [446.00625]  # shown, from memory
    assert view["last_scan"]["signals"][0]["label"] == "PMR446 walkie-talkies, channel 1"
    marks = radio.call("GET", "/api/manage/radio/marks?lo=445.9&hi=446.3")[1]["marks"]
    assert [(m["freq_hz"], m["state"]) for m in marks] == [(PMR1, "seen")]  # seen, no words
    radio.app.store.add_catch(private_catch(time.time()))  # what a watch caught there
    radio.app.marks.save()  # as serve does now and then, and when it stops

    root = tmp_path / "radio"
    assert not any(t in written(root) for t in TRACES)
    assert scan_files(root) == {}  # a scan of private radio alone: no file at all
    assert private_rows(tmp_path / "node" / "w.db") == NONE
    log = json_log.read_text("utf-8")
    assert not any(t in log for t in TRACES)  # whatever was logged says nothing of where

    # Still tunable: keeping it as a station is the person's own act, and asks first.
    body = {"device": "x", "mhz": 446.00625, "language": "es-ES", "acknowledge": True}
    status, st = radio.call("POST", "/api/manage/radio/tune", body)
    assert status == 200 and st["name"] == "PMR446 walkie-talkies, channel 1"


def test_a_saved_scan_leaves_private_radio_out_and_this_run_still_sees_it(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    digital = Signal(440_100_000, -40.0, 10.0, 25e3, band="x", privacy="digital")
    cat.record(
        [pmr(), ham(), digital],
        serial="000001",
        start_hz=430e6,
        stop_hz=450e6,
        sweep=mixed_sweep(),
        now=1000.0,
        region="cept",
    )
    # A digital signal's frequency and time are written, by default; private radio isn't, by
    # default, and is shown for this run.
    assert [e["freq_hz"] for e in cat.entries()] == [HAM, 440_100_000, PMR1]
    heard = json.loads((tmp_path / "heard.json").read_text("utf-8"))
    assert list(heard["entries"]) == [str(HAM), "440100000"] and heard["last_scan"]["found"] == 2

    [saved] = scan_files(tmp_path).values()
    assert saved[LEFT_OUT] and [s["freq_hz"] for s in saved["signals"]] == [HAM, 440_100_000]
    assert peak_at(saved, HAM) == 20.0  # amateur radio as it was
    assert peak_at(saved, PMR1) == 0.0  # flat where private radio is: no peak says where
    assert not any(t in written(tmp_path) for t in TRACES)

    # This run: the scan whole, for the page's last scan and its stills.
    assert {s["freq_hz"] for s in cat.last_scan()["signals"]} == {HAM, PMR1, 440_100_000}
    live = still(tmp_path / "scans", 445.9, 446.3, cat.recent_scans())
    assert live is not None and max(live["spectrum"]["db"]) == 25.0
    assert [s["freq_hz"] for s in live["signals"]] == [PMR1]


def test_a_name_given_to_a_private_find_stays_with_it_in_memory(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    cat.record([pmr()], serial="000001", start_hz=446e6, stop_hz=446.2e6, now=1000.0)
    cat.name(PMR1, "Neighbours")
    assert cat.entries()[0]["user_name"] == "Neighbours"
    assert cat.notes()[PMR1]["name"] == "Neighbours"
    assert "Neighbours" not in written(tmp_path) and not any(t in written(tmp_path) for t in TRACES)
    cat.forget(PMR1)
    assert cat.entries() == []


# -- kept for some days: written, and gone when they are up ----------------------------------


def test_kept_for_days_private_finds_are_written_and_age_out(tmp_path: Path) -> None:
    apply_policies({"private": {"text_days": 3}})
    cat = Catalog(tmp_path)
    t0 = 1_000_000.0
    cat.record(
        [pmr(), ham()],
        serial="000001",
        start_hz=430e6,
        stop_hz=450e6,
        sweep=mixed_sweep(),
        now=t0,
        region="cept",
    )
    heard = json.loads((tmp_path / "heard.json").read_text("utf-8"))["entries"]
    assert set(heard) == {str(PMR1), str(HAM)}
    [saved] = scan_files(tmp_path).values()
    assert LEFT_OUT not in saved and peak_at(saved, PMR1) == 25.0
    assert {s["freq_hz"] for s in saved["signals"]} == {PMR1, HAM}

    cat.prune(3, "cept", now=t0 + 2 * DAY)  # within its days: nothing changes
    assert json.loads((tmp_path / "heard.json").read_text("utf-8"))["entries"] == heard
    assert list(scan_files(tmp_path).values()) == [saved]

    cat.prune(3, "cept", now=t0 + 4 * DAY)
    heard = json.loads((tmp_path / "heard.json").read_text("utf-8"))["entries"]
    assert list(heard) == [str(HAM)]  # amateur radio unchanged
    [saved] = scan_files(tmp_path).values()
    assert saved[LEFT_OUT] and [s["freq_hz"] for s in saved["signals"]] == [HAM]
    assert peak_at(saved, PMR1) == 0.0 and peak_at(saved, HAM) == 20.0
    assert [e["freq_hz"] for e in cat.entries()] == [HAM]  # past its days: not in memory either


def test_kept_for_days_private_marks_are_kept_and_age_out_of_the_store(tmp_path: Path) -> None:
    apply_policies({"private": {"text_days": 3}})
    store = Store(tmp_path / "w.db")
    now = time.time()

    def row(mark_id: int, last_seen: float) -> dict:
        return {
            "id": mark_id,
            "freq_hz": PMR1 + mark_id,
            "kind": "narrow",
            "width_hz": 9e3,
            "privacy": "private",
            "band": "pmr446",
            "first_seen": last_seen,
            "last_seen": last_seen,
            "first_snr_db": 20.0,
            "seen_looks": 0,
            "missed_looks": 0,
            "first_look": None,
            "last_look": None,
            "steady": False,
            "ghost": False,
            "last_active": last_seen,
            "dismissed": False,
            "looks_like": None,
            "name": None,
            "let_go": False,
        }

    store.save_marks([row(1, now - 60), row(2, now - 4 * DAY)])
    assert {m["id"] for m in store.marks()} == {1, 2}  # written as kept
    store.prune_marks()
    assert [m["id"] for m in store.marks()] == [1]  # the one past three days goes
    apply_policies()  # never again
    store.save_marks([row(1, now - 60)])  # rows chosen before the change: not written
    assert store.marks() == []
    store.close()


# -- set back to never: off the disk at once, shown for the run ------------------------------


def test_setting_private_radio_back_to_never_takes_it_off_the_disk_at_once(
    radio: Running, tmp_path: Path
) -> None:
    radio.call("POST", "/api/manage/radio/confirmations/private/keep_more")
    keep = radio.call("POST", "/api/manage/radio/policy/private", {"text_days": 7})
    assert keep[0] == 200
    scan_pmr(radio)
    root, db = tmp_path / "radio", tmp_path / "node" / "w.db"
    assert str(PMR1) in json.loads((root / "heard.json").read_text("utf-8"))["entries"]
    assert any(t in written(root) for t in TRACES)  # kept: written
    radio.app.store.add_catch(private_catch(time.time()))
    radio.app.marks.save()
    assert private_rows(db)["marks"] == 1 and private_rows(db)["catches"] == 1

    assert radio.call("POST", "/api/manage/radio/policy/private", {"text_days": "never"})[0] == 200
    assert not any(t in written(root) for t in TRACES)  # at once
    wait_for(lambda: private_rows(db) == NONE, 5)  # within the minute: the pruner wakes now
    view = radio.call("GET", "/api/manage/radio")[1]
    assert [e["mhz"] for e in view["heard"]] == [446.00625]  # still shown for this run
    assert view["last_scan"]["signals"][0]["freq_hz"] == PMR1

    # And kept again: what this run still shows is written again.
    assert radio.call("POST", "/api/manage/radio/policy/private", {"text_days": 7})[0] == 200
    assert str(PMR1) in json.loads((root / "heard.json").read_text("utf-8"))["entries"]


# -- a restart forgets ---------------------------------------------------------------------


def test_a_restart_forgets_private_finds(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    cat.record(
        [pmr(), ham()],
        serial="000001",
        start_hz=430e6,
        stop_hz=450e6,
        sweep=mixed_sweep(),
        now=1000.0,
        region="cept",
    )
    assert {e["freq_hz"] for e in cat.entries()} == {PMR1, HAM}

    again = Catalog(tmp_path)  # the next run
    assert [e["freq_hz"] for e in again.entries()] == [HAM]
    assert [s["freq_hz"] for s in again.last_scan()["signals"]] == [HAM]
    picture = still(tmp_path / "scans", 445.9, 446.3, again.recent_scans())
    assert picture is not None and set(picture["spectrum"]["db"]) == {0.0}  # flat, as saved
    assert picture["signals"] == []


# -- what an earlier version wrote goes at start ---------------------------------------------


def app_in(root: Path) -> App:
    """The serve app in ``root``, which may hold what an earlier run left (``make_app`` makes
    a new folder)."""
    root.mkdir(exist_ok=True)
    (root / "alerts.toml").write_text(ALERTS)
    return App(
        parse_stations(BASE, root / "stations.toml"),
        Settings(root / "ui.toml"),
        registry(root),
        store=Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=[],
        pipeline_kwargs={
            "source_factory": lambda st: NowSource(st.id, silence(0.5)),
            "vad_factory": lambda _p: EnergyVad(),
            "transcriber_factory": lambda _e, _p: FakeTranscriber(),
            "translator_factory": lambda _e, _p: FakeTranslator(),
        },
    )


def test_private_radio_an_earlier_version_wrote_is_removed_at_start(tmp_path: Path) -> None:
    root, radio_dir = tmp_path / "node", tmp_path / "radio"
    root.mkdir()
    now = time.time()
    # As an earlier version left them: the heard list and a saved scan with PMR446 channel 1,
    # and in the store a mark and a catch of it.
    old = Catalog(radio_dir)
    apply_policies({"private": {"text_days": "keep"}})  # it wrote private finds like any other
    old.record(
        [pmr(), ham()],
        serial="000001",
        start_hz=430e6,
        stop_hz=450e6,
        sweep=mixed_sweep(),
        now=now - 60,
        region="cept",
    )
    store = Store(root / "w.db")
    store.add_catch(private_catch(now - 60))
    store.save_marks(
        [
            {
                "id": 1,
                "freq_hz": PMR1,
                "kind": "narrow",
                "width_hz": 9e3,
                "privacy": "private",
                "band": "pmr446",
                "first_seen": now - 60,
                "last_seen": now - 60,
                "first_snr_db": 20.0,
                "let_go": False,
            }
        ]
    )
    store.close()
    apply_policies()  # this version, with the default: private radio is never kept
    assert any(t in written(radio_dir) for t in TRACES)

    app = app_in(root)
    try:
        app._radio = service.RadioService(app, Catalog(radio_dir))
        app.keep_finds_pruned()  # as serve does at start
        assert not any(t in written(radio_dir) for t in TRACES)
        assert [e["freq_hz"] for e in app.radio.catalog.entries()] == [HAM]  # not carried in
        assert {s["freq_hz"] for s in app.radio.catalog.last_scan()["signals"]} == {HAM}
        wait_for(lambda: private_rows(root / "w.db") == NONE, 5)  # the store's first prune
        assert app.radio.prune_finds in app.store.pruners  # and from now on with its prunes
    finally:
        app.close()
        app.store.close()


def test_the_store_prunes_private_finds_with_its_own_prunes(tmp_path: Path) -> None:
    """Kept for some days, private finds age out while nothing is scanned: the store's prune
    runs the heard list's too."""
    store = Store(tmp_path / "w.db", prune_text_every_s=0)
    calls: list[str] = []
    store.pruners.append(lambda: calls.append("pruned"))
    store.pruners.append(lambda: 1 / 0)  # one failing doesn't stop the store's own prune
    store.prune_due()
    store.prune_soon()
    store.prune_due()
    assert calls == ["pruned", "pruned"]
    store.close()
