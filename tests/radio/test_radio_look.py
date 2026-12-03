# SPDX-License-Identifier: Apache-2.0
"""One look around over every free receiver (radio/look.py, /api/manage/radio/look), on the
stand-in rtl_power: the runs are shared between the free receivers, each swept once; what is
found shows while it runs; the estimate holds on the fake; stopping it stops all of it; and a
kept station always wins: a receiver the look holds goes to cover at once, and the look ends
on the others with every run swept."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from tests.radio.test_radio_keeper import A, B, heard, radio_app, sky, stations, view  # noqa: F401
from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.radio import holders, service
from wavescribe.radio import look as L
from wavescribe.radio import scan as S
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.scope import default_groups, runs, scope

LOOK = "/api/manage/radio/look"
FAKE = Path(__file__).parents[1] / "fake_rtl_power.py"
C = {"id": "c", "serial": "SIM00003", "center_mhz": 145.0, "gain_db": 20}


def power_on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in rtl_power on the PATH, logging each start to the file returned."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    exe = bin_dir / "rtl_power"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    if str(bin_dir) not in os.environ["PATH"].split(os.pathsep):
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    starts = tmp_path / "starts.txt"
    monkeypatch.setenv("FAKE_POWER_STARTS", str(starts))
    monkeypatch.delenv("FAKE_POWER_SIGNALS", raising=False)
    return starts


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A serve app in the CEPT countries with receivers X and Y, both free."""
    power_on_path(tmp_path, monkeypatch)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    for rid, serial in (("x", "SN0042"), ("y", "SN0043")):
        body = {"id": rid, "serial": serial, "center_mhz": 445.85, "gain_db": 30}
        assert r.call("POST", "/api/v1/receivers", body)[0] == 200
    yield r
    r.close()


def starts(tmp_path: Path) -> list[tuple[str, int, int]]:
    """Each rtl_power start: its dongle and range."""
    path = tmp_path / "starts.txt"
    out = []
    for line in path.read_text().splitlines() if path.exists() else []:
        a = line.split()
        lo, hi, _ = a[a.index("-f") + 1].split(":")
        out.append((a[a.index("-d") + 1], int(lo), int(hi)))
    return out


def done(r: Running, timeout: float = 60) -> dict:
    wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] in ("done", "error"), timeout)
    return r.call("GET", LOOK)[1]["look"]


def test_schedule_gives_the_longest_runs_out_first() -> None:
    assert L.schedule([4, 4, 4, 3.5], 2) == 8.0
    assert L.schedule([4, 4, 4, 3.5], 1) == 15.5
    assert L.schedule([10, 1, 1, 1], 3) == 10
    assert L.schedule([1.0], 0) == 0.0


def test_a_look_shares_its_runs_between_the_free_receivers(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # FM is on the air as it always is: a sweep of it finds stations (``look.hears``).
    on = "98.0:150:25,98.6:150:25,99.2:150:25,145.5:8:20,435.0:8:20"
    monkeypatch.setenv("FAKE_POWER_SIGNALS", on)
    view = two.call("GET", "/api/manage/radio")[1]
    assert view["look_around"]["free"] == ["x", "y"]
    assert view["look_around"]["estimate_kind"] == "at_most"  # FM to name, and none heard yet
    groups = {g["id"]: g for g in view["groups"]}
    assert not groups["broadcast"]["asks_first"] and not groups["aircraft"]["asks_first"]
    status, out = two.call("POST", LOOK, {"rds": False})
    assert status == 200, out
    job = done(two)
    assert job["phase"] == "done", job
    assert (job["runs_done"], job["runs_total"], job["swept"]) == (4, 4, 1.0)
    assert {p["receiver"] for p in job["runs"]} == {"x", "y"}
    assert job["receivers"] == [] and job["gave_up"] == []
    assert job["left_s"] is None and job["left_kind"] == "about"  # over: nothing left
    assert job["found"] == {"broadcast": 3, "amateur": 2}
    assert [round(s["mhz"], 1) for s in job["signals"]] == [98.0, 98.6, 99.2, 145.5, 435.0]
    # Each run swept once, by one receiver: its first pass is its range.
    plan = runs(scope(default_groups("cept"), "cept").bands, "cept")
    firsts = sorted((lo, hi) for _, lo, hi in starts(tmp_path) if any(lo == r.lo_hz for r in plan))
    assert len(firsts) == len(plan) == 4
    assert {d for d, *_ in starts(tmp_path)} == {"SN0042", "SN0043"}
    # What it found is heard, and marked; with FM heard, the estimate counts what was heard.
    heard_now = {e["mhz"] for e in two.call("GET", "/api/manage/radio")[1]["heard"]}
    assert heard_now == {98.0, 98.6, 99.2, 145.5, 435.0}
    assert len(two.call("GET", "/api/manage/radio/marks")[1]["marks"]) == 5
    la = two.call("GET", "/api/manage/radio")[1]["look_around"]
    assert la["estimate_s"] > 0 and la["estimate_kind"] == "about"


def test_what_is_left_counts_the_naming_listens_once_they_are_known() -> None:
    """What a stretch still takes: its sweep by how far it has got, plus naming as guessed
    before; once naming starts, by the listens left (12.5 s each), however long the estimate
    said, so a minute of naming after the sweep never reads as a few seconds left."""
    run = runs(scope(default_groups("cept"), "cept").bands, "cept")[0]
    p = L.Part(0, run, seconds=10.0, total=10, naming_s=17.0)
    assert p.left_s() == 27.0  # waiting: all of it
    p.state, p.done = "sweeping", 5
    assert p.left_s() == pytest.approx(22.0)
    p.state, p.naming = "naming", (3, 8)
    assert p.left_s() == pytest.approx(5 * 12.5)
    assert p.view()["naming"] == {"done": 3, "total": 8}
    p.state = "done"
    assert p.left_s() == 0.0 and p.view()["naming"] is None


def test_every_stretch_a_look_makes_counts_its_naming() -> None:
    """A stretch made at the start, for a changed choice, or handed on to another receiver that
    may hear FM there counts naming as guessed: a look whose first receivers hear nothing still
    counts the naming the last one will do. With FM not named, none."""
    run = runs(scope(default_groups("cept"), "cept").bands, "cept")[0]
    svc = type("Svc", (), {"naming_guess": staticmethod(lambda r: (125.0, True))})()
    look = type("LookLike", (), {"svc": svc, "rds": True})()
    p = L.Look._part(look, 3, run)
    assert (p.k, p.naming_s, p.naming_most, p.seconds) == (3, 125.0, True, S.run_seconds(run))
    look.rds = False
    assert L.Look._part(look, 4, run).naming_s == 0.0
    src = Path(L.__file__).read_text()
    handed_on = r"naming_s=p\.naming_s,\s*naming_most=p\.naming_most"
    assert re.search(handed_on, src)  # handed on: the same guess
    assert src.count("Part(k, r, scanner") == 0 and src.count("self._part(k, r)") == 1


def test_the_estimate_holds_on_the_fake(two: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    """rtl_power's own pace (0.5 s to open the dongle, 40 ms a hop): within a factor of two."""
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.5,0.04")
    t0 = time.monotonic()
    status, job = two.call("POST", LOOK, {"groups": ["amateur"], "rds": False})
    assert status == 200, job
    estimate = job["look"]["estimate_s"]
    job = done(two)
    took = time.monotonic() - t0
    assert job["phase"] == "done" and estimate is not None
    assert estimate / 2 <= took <= estimate * 2, (estimate, took)


def test_the_estimate_is_at_most_until_fm_is_heard(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FM to name and no FM station heard yet: naming is counted as if every 2 MHz of the FM
    band held stations (ten stretches of 87.5 to 108 MHz, 12.5 s each), and the estimate says
    it is at most that. Once a look has heard FM, it counts the stations heard: about. With
    nothing to name, about; with no receiver free, none."""

    def estimate() -> tuple[float | None, str | None]:
        la = two.call("GET", "/api/manage/radio")[1]["look_around"]
        return la["estimate_s"], la["estimate_kind"]

    def started(rds: bool) -> dict:
        status, out = two.call("POST", LOOK, {"rds": rds})
        assert status == 200, out
        two.call("DELETE", LOOK)  # only its estimate is wanted here
        done(two)
        return out["look"]

    first, kind = estimate()
    assert kind == "at_most" and first is not None
    plan = two.app.radio._look_plan("cept")
    swept, _ = two.app.radio.look_estimate(plan, 2, rds=False)  # the sweeps alone
    assert first == pytest.approx(swept + 10 * 12.5, abs=20)
    job = started(rds=True)
    assert (job["estimate_s"], job["estimate_kind"]) == (first, "at_most")
    job = started(rds=False)
    assert job["estimate_kind"] == "about" and job["estimate_s"] < first
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,98.6:150:25,99.2:150:25,145.5:8:20")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    assert done(two)["phase"] == "done"
    second, kind = estimate()  # FM stations heard within one stretch: one to name
    assert kind == "about" and second == pytest.approx(swept + 12.5, abs=10)
    job = started(rds=True)
    assert (job["estimate_s"], job["estimate_kind"]) == (second, "about")
    for rid in ("x", "y"):
        two.call("DELETE", f"/api/v1/receivers/{rid}")
    assert estimate() == (None, None)


def test_a_name_from_private_radio_reaches_no_achievement_and_from_fm_it_does(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A look in the walkie-talkie bands finds PMR446 sending a name,
    as RDS would: kept and shown, and no achievement is reached. A second look, in the FM band,
    finds a station naming itself: A name off the air is reached."""
    real = S.scan_runs
    also = {
        446_006_250: S.Signal(
            446_006_250,
            -30.0,
            18.0,
            9e3,
            band="pmr446",
            mode="nfm",
            privacy="private",
            rds={"ps": "NAME"},
        ),
        98_600_000: S.Signal(
            98_600_000,
            -30.0,
            20.0,
            150e3,
            band="fm",
            mode="wfm",
            privacy="broadcast",
            rds={"ps": "NAME"},
        ),
    }

    def named(serial, runs, *a, **k):
        out = real(serial, runs, *a, **k)
        [(sw, found)] = out
        r = runs[0]
        return [(sw, [*found, *(s for f, s in also.items() if r.start_hz <= f <= r.stop_hz)])]

    monkeypatch.setattr(S, "scan_runs", named)

    def reached() -> float | None:
        out = two.call("GET", "/api/manage/radio/achievements")[1]["achievements"]
        return {a["id"]: a["reached_at"] for a in out}["name_off_the_air"]

    url = "/api/manage/radio/look_around"
    status, out = two.call("POST", url, {"groups": ["walkie-talkies"]})
    assert status == 200, out
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done", job
    [pmr] = [s for s in job["signals"] if s["band"] == "pmr446"]
    assert (pmr["privacy"], pmr["rds"]) == ("private", {"ps": "NAME"})
    assert reached() is None
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done", job
    assert [s["rds"] for s in job["signals"] if s["band"] == "fm"] == [{"ps": "NAME"}]
    assert reached() is not None


def tuners(r: Running) -> dict[str, str | None]:
    return {x["id"]: x["tuner"] for x in r.call("GET", "/api/manage/radio")[1]["receivers"]}


def walkie_talkies(r: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Y has an Elonics E4000, which tunes nothing below 52 MHz: CB radio (27 MHz) is beyond it.
    Looking around is set to the walkie-talkie bands (CB, business radio, PMR446). How many
    rtl_power starts there were before."""
    monkeypatch.setenv("FAKE_RTL_TUNERS", "SN0043=Elonics E4000")
    body = {"groups": ["walkie-talkies"]}
    assert r.call("POST", "/api/manage/radio/look_around", body)[0] == 200
    return len(starts(tmp_path))


def test_a_tuner_said_to_a_scan_keeps_a_look_within_it(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One scan with Y and its tuner is known: rtl_power names it as it opens the dongle, as
    rtl_sdr does. A look then never gives Y CB radio: X sweeps it."""
    walkie_talkies(two, tmp_path, monkeypatch)
    assert tuners(two) == {"x": None, "y": None}
    scan = "/api/manage/radio/scan"
    progress = "/api/v1/radio/scan"
    assert two.call("POST", scan, {"device": "y", "band": "2m", "rds": False})[0] == 200
    wait_for(lambda: two.call("GET", progress)[1]["scan"]["phase"] in ("done", "error"), 30)
    assert tuners(two) == {"x": None, "y": "E4000"}
    before = len(starts(tmp_path))
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (3, 3)
    assert {p["bands"][0]: p["receiver"] for p in job["runs"]}["cb"] == "x"
    assert not [lo for d, lo, _ in starts(tmp_path)[before:] if d == "SN0043" and lo < 52e6]
    assert tuners(two) == {"x": "R820T", "y": "E4000"}  # X's, said as it swept


def test_a_first_stretch_beyond_a_tuner_not_known_yet_goes_to_another_receiver(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Y's tuner isn't known before its first sweep, and Y takes CB radio first (X the
    longest stretch): rtl_power says the tuner, and that it can't tune there. The stretch goes
    back, nothing of Y's sweep of it kept; Y never gets it again, and X sweeps it."""
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "27.065:10:20")
    before = walkie_talkies(two, tmp_path, monkeypatch)
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and job["error"] is None and job["note"] == ""
    assert (job["runs_done"], job["runs_total"]) == (3, 3)
    by = {p["bands"][0]: p["receiver"] for p in job["runs"]}
    assert by["cb"] == "x" and by["land-mobile-vhf"] == "x"
    assert [round(s["mhz"], 3) for s in job["signals"]] == [27.065]  # X's, once
    beyond = [lo < 52e6 for d, lo, _ in starts(tmp_path)[before:] if d == "SN0043"]
    assert beyond[0] and beyond == sorted(beyond, reverse=True)  # its first sweep only
    assert tuners(two)["y"] == "E4000"


def test_a_stretch_no_receiver_reaches_once_their_tuners_are_known_is_left_out(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Y alone: once its first sweep has said it has an E4000, CB radio is beyond every
    receiver here. It is left out and said, and the look ends then, without waiting for a
    receiver that would never come."""
    assert two.call("DELETE", "/api/v1/receivers/x")[0] == 200
    before = walkie_talkies(two, tmp_path, monkeypatch)
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two, 30)
    assert job["phase"] == "done" and job["error"] is None
    assert {p["bands"][0]: p["state"] for p in job["runs"]}["cb"] == "left_out"
    assert (job["runs_done"], job["runs_total"]) == (2, 2)
    assert job["note"].startswith("1 of its stretches no receiver here tunes: "), job["note"]
    assert not [lo for d, lo, _ in starts(tmp_path)[before:] if lo < 52e6]


# FM stations on the air, and one strong local one that a receiver with no antenna still
# hears: one hit, which isn't hearing.
FM_ON_AIR = [89.1, 92.4, 97.5, 101.2, 104.8]
LOCAL_MHZ = 95.0


def on_air(
    monkeypatch: pytest.MonkeyPatch,
    *no_antenna: str,
    fm: list[float] = FM_ON_AIR,
    local: bool = True,
) -> None:
    """The stand-in rtl_power's world: FM stations ``fm`` (and the strong ``local`` one), heard
    over a raised floor by the dongles ``no_antenna`` (by serial), as with no antenna."""
    strong = [{"kind": "wfm", "mhz": LOCAL_MHZ, "level": 1000}] if local else []
    world = {
        "transmitters": [*({"kind": "wfm", "mhz": m} for m in fm), *strong],
        "receivers": {serial: {"noise": 100} for serial in no_antenna},
    }
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(world))


DEAF = "Receiver X heard nothing on FM radio, where stations are always on: check its antenna."


def fm_runs(job: dict) -> list[tuple[str, str, bool]]:
    """The look's runs of FM, in order: receiver, state, and whether it heard nothing."""
    return [
        (p["receiver"], p["state"], p["heard_nothing"]) for p in job["runs"] if p["bands"] == ["fm"]
    ]


def kept_by(r: Running, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Each stretch whose finds are kept: (receiver, its first band)."""
    out: list[tuple[str, str]] = []
    real = r.app.radio.keep_finds

    def keep(d, plan, k, run, *a):
        out.append((d.id, run.bands[0].id))
        return real(d, plan, k, run, *a)

    monkeypatch.setattr(r.app.radio, "keep_finds", keep)
    return out


def test_hearing_fm_takes_three_stations_or_two_names() -> None:
    """At the scan's own margin: one or two stations come through even with no antenna, and
    one may send its name through, so hearing FM takes three, or the names of two stations
    (two PIs); a receiver's own lines never count."""

    def fm(mhz: float, **kw: object) -> S.Signal:
        return S.Signal(
            int(mhz * 1e6), -30.0, 20.0, 150e3, band="fm", mode="wfm", privacy="broadcast", **kw
        )

    assert not L.hears([fm(95.0), fm(98.0)])
    assert L.hears([fm(95.0), fm(98.0), fm(101.0)])
    assert not L.hears([fm(95.0, rds={"pi": "1234", "ps": "NAME"}), fm(98.0)])
    assert L.hears(
        [fm(95.0, rds={"pi": "1234", "ps": "NAME"}), fm(98.0, rds={"pi": "5678", "ps": "OTHER"})]
    )
    same = {"pi": "1234", "ps": "NAME"}  # the same station, twice
    assert not L.hears([fm(95.0, rds=same), fm(98.0, rds=same)])
    assert not L.hears(
        [fm(95.0, rds={"pi": "1234", "ps": "   "}), fm(98.0, rds={"pi": "5678", "ps": None})]
    )
    assert not L.hears([fm(95.0), fm(96.0, spur=True), fm(97.0, spur=True)])


def test_fm_heard_by_nobody_on_one_receiver_goes_to_another(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X has no antenna. Y's first stretch waits until X has swept FM, so X gets FM, as a
    receiver with no antenna did on real dongles: it hears one station, which isn't hearing.
    FM goes back to Y, nothing of X's sweep of it kept, and X never gets it again."""
    on_air(monkeypatch, "SN0042")
    kept = kept_by(two, monkeypatch)
    real, x_on_fm = S.scan_runs, threading.Event()

    def held(serial, runs, *a, **k):
        if serial == "SN0043" and not x_on_fm.is_set():
            x_on_fm.wait(20)
        out = real(serial, runs, *a, **k)
        if serial == "SN0042" and runs[0].bands[0].id == "fm":
            x_on_fm.set()
        return out

    monkeypatch.setattr(S, "scan_runs", held)
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (4, 4)
    assert fm_runs(job) == [("x", "handed_on", True), ("y", "done", False)]
    assert job["heard_nothing"] == ["x"]
    assert job["found"]["broadcast"] == len(FM_ON_AIR) + 1
    assert job["note"] == f"{DEAF} Receiver Y looked there instead."
    assert ("x", "fm") not in kept and ("y", "fm") in kept
    on_fm = [d for d, lo, _ in starts(tmp_path) if 87e6 < lo < 108e6]
    assert on_fm.count("SN0042") <= 2  # one sweep (and its second pass)
    assert {p["receiver"] for p in job["runs"] if p["bands"][0] != "fm"} == {"x", "y"}


def test_fm_goes_round_the_receivers_until_one_hears(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X and Y have no antenna, Z has one: FM goes from X to Y to Z, and Z finds it."""
    on_air(monkeypatch, "SN0042", "SN0043")
    body = {"id": "z", "serial": "SN0044", "center_mhz": 445.85, "gain_db": 30}
    assert two.call("POST", "/api/v1/receivers", body)[0] == 200
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (1, 1)
    assert fm_runs(job) == [
        ("x", "handed_on", True),
        ("y", "handed_on", True),
        ("z", "done", False),
    ]
    assert job["heard_nothing"] == ["x", "y"]
    assert job["found"]["broadcast"] == len(FM_ON_AIR) + 1
    said = (
        "Receivers X and Y heard nothing on FM radio, where stations are always on: check "
        "their antennas. Receiver Z looked there instead."
    )
    assert job["note"] == said


def test_fm_where_one_receiver_finds_nothing_and_another_many_names_the_first(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X has no antenna and no strong station near: it finds nothing at all on FM, Y finds
    every station. X is named, and Y looked there instead."""
    on_air(monkeypatch, "SN0042", local=False)
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert fm_runs(job) == [("x", "handed_on", True), ("y", "done", False)]
    assert job["heard_nothing"] == ["x"]
    assert job["found"] == {"broadcast": len(FM_ON_AIR)}
    assert job["note"] == f"{DEAF} Receiver Y looked there instead."


def test_fm_found_by_the_first_receiver_and_not_the_second_is_kept_under_the_first(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One FM station in the whole band: X finds it, under what hearing takes, so Y tries too.
    Y has no antenna and finds nothing at all: Y is named, alone, and X, which looked first and
    found little, didn't look there instead. X's find is kept, as the stretch's last run, under
    X, with X's spectrum."""
    on_air(monkeypatch, "SN0043", fm=[97.5], local=False)
    kept = kept_by(two, monkeypatch)
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (1, 1)
    assert fm_runs(job) == [("y", "handed_on", True), ("x", "done", False)]
    assert [bool(sp) for sp in job["spectra"]] == [False, True]
    assert job["heard_nothing"] == ["y"]
    assert job["found"] == {"broadcast": 1}
    assert job["note"] == (
        "Receiver Y heard nothing on FM radio, where stations are always on: check its antenna."
    )
    assert [d for d, band in kept if band == "fm"] == ["x"]


def test_a_name_read_by_a_receiver_with_no_antenna_is_not_hearing(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X has no antenna and reads the strong station's name, its one find: one name isn't
    hearing, so FM goes on to Y, which finds every station. Y found clearly more, so X is named,
    and its find isn't counted again beside Y's."""
    on_air(monkeypatch, "SN0042")
    kept = kept_by(two, monkeypatch)
    real = S.scan_runs

    def named(serial, runs, *a, **k):
        out = real(serial, runs, *a, **k)
        if serial != "SN0042":
            return out
        [(sw, found)] = out
        rds = {"pi": "AB12", "ps": "LOCAL"}
        return [
            (
                sw,
                [
                    replace(s, rds=rds) if abs(s.freq_hz - LOCAL_MHZ * 1e6) < 1e5 else s
                    for s in found
                ],
            )
        ]

    monkeypatch.setattr(S, "scan_runs", named)
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert fm_runs(job) == [("x", "handed_on", True), ("y", "done", False)]
    assert job["heard_nothing"] == ["x"]
    assert job["found"] == {"broadcast": len(FM_ON_AIR) + 1}
    assert not [s for s in job["signals"] if s["rds"]]
    assert job["note"] == f"{DEAF} Receiver Y looked there instead."
    assert [d for d, band in kept if band == "fm"] == ["y"]


def test_one_fm_station_alone_names_no_receiver(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One FM station in the whole band: X finds it, under what hearing takes. Y finds the same
    one. Neither is named: it's the place, not their antennas. Their finds are kept once, the
    station counted once, and nothing is said. With X alone, its find is kept as is."""
    on_air(monkeypatch, fm=[97.5], local=False)
    kept = kept_by(two, monkeypatch)
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (1, 1)
    assert fm_runs(job) == [("x", "handed_on", False), ("y", "done", False)]
    assert job["heard_nothing"] == [] and job["note"] == ""
    assert job["found"] == {"broadcast": 1}
    assert [round(s["mhz"], 1) for s in job["signals"]] == [97.5]
    assert len([d for d, band in kept if band == "fm"]) == 1
    assert two.call("DELETE", "/api/v1/receivers/y")[0] == 200
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert fm_runs(job) == [("x", "done", False)]
    assert job["heard_nothing"] == [] and job["note"] == ""
    assert job["found"] == {"broadcast": 1}


def test_fm_heard_by_no_receiver_says_so(two: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither X nor Y has an antenna, and no strong station is near: each finds nothing at all
    on FM. FM is done with nothing found, the last empty sweep its run, and the look says why
    instead of a bare nothing found, naming no one as having looked instead. With X alone, it
    names X."""
    on_air(monkeypatch, "SN0042", "SN0043", local=False)
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (1, 1)
    assert fm_runs(job) == [("x", "handed_on", True), ("y", "done", True)]
    assert job["heard_nothing"] == ["x", "y"] and job["signals"] == []
    assert job["found"] == {"broadcast": 0}
    assert job["note"] == (
        "No receiver heard anything on FM radio, where stations are always on: check the antennas."
    )
    assert two.call("DELETE", "/api/v1/receivers/y")[0] == 200
    assert two.call("POST", LOOK, {"groups": ["broadcast"], "rds": False})[0] == 200
    job = done(two)
    assert fm_runs(job) == [("x", "done", True)] and job["heard_nothing"] == ["x"]
    assert job["note"] == DEAF


def test_when_every_receiver_hears_fm_nothing_is_said(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both receivers hear: whoever sweeps FM finds it; an amateur stretch with nothing on it
    is no evidence about anyone."""
    on_air(monkeypatch)
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (4, 4)
    assert job["heard_nothing"] == [] and job["note"] == ""
    assert not any(p["heard_nothing"] for p in job["runs"])
    assert job["found"] == {"broadcast": len(FM_ON_AIR) + 1, "amateur": 0}


def test_finds_show_while_it_runs(two: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,145.5:8:20,435.0:8:20")
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.2,0.04")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    seen = []

    def some() -> bool:
        job = two.call("GET", LOOK)[1]["look"]
        if job["phase"] == "looking" and job["signals"]:
            seen.append(job)
            return True
        return False

    wait_for(some, 30)
    # Seen while it ran: the runs still to come take no time (rtl_power's own, slowed down
    # above so that some were still to come).
    monkeypatch.delenv("FAKE_POWER_TIMING")
    job = seen[0]
    assert job["runs_done"] < job["runs_total"] and 0 < job["swept"] < 1
    assert sum(job["found"].values()) == len(job["signals"])
    assert all({"id", "lo_mhz", "hi_mhz", "bands", "phase"} <= set(x) for x in job["receivers"])
    assert done(two)["phase"] == "done"


def test_one_look_at_a_time_and_stopping_it_stops_all_of_it(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_POWER_HANG", "1")
    assert two.call("POST", LOOK, {})[0] == 200
    wait_for(lambda: len(starts(tmp_path)) == 2)
    status, err = two.call("POST", LOOK, {})
    assert status == 400 and err["code"] == "looking"
    # Its receivers are held: no scan, no move, no hand tuning on them.
    scan = {"device": "x", "band": "fm"}
    status, err = two.call("POST", "/api/manage/radio/scan", scan)
    assert status == 400 and err["code"] == "looking"
    status, err = two.call("POST", "/api/manage/receivers/y/move", {"center_mhz": 100.0})
    assert (status, err["code"], err["holder"]) == (409, "held", "a look around")
    status, err = two.call("POST", "/api/manage/live/x", {"mhz": 145.5})
    assert status == 400 and err["code"] == "looking"
    rx = {r["id"]: r for r in two.call("GET", "/api/manage/radio")[1]["receivers"]}
    assert rx["x"]["looking"] and rx["y"]["looking"] and rx["x"]["busy_code"] == "scan"
    assert two.app.keeper.held_by("x") == "a look around"
    assert two.call("DELETE", LOOK)[0] == 200
    job = done(two, 20)
    assert (job["phase"], job["error"]) == ("error", "cancelled")
    assert job["receivers"] == [] and two.app.keeper.held_by("x") is None
    wait_for(lambda: two.call("GET", "/api/manage/radio")[1]["look_around"]["free"] == ["x", "y"])
    assert len(starts(tmp_path)) == 2


def test_with_no_receiver_free_a_look_is_refused(two: Running) -> None:
    two.app.pause()
    status, err = two.call("POST", LOOK, {})
    assert status == 400 and err["code"] == "paused"
    two.app.resume()
    two.call("DELETE", "/api/v1/receivers/x")
    two.call("DELETE", "/api/v1/receivers/y")
    status, err = two.call("POST", LOOK, {})
    assert status == 400 and err["code"] == "no_receiver"
    # The groups it takes are chosen as /look_around chooses them, and refused alike.
    two.call("POST", "/api/v1/receivers", {"id": "x", "serial": "SN0042", "center_mhz": 445.85})
    status, err = two.call("POST", LOOK, {"groups": ["weather"]})
    assert status == 400 and err["code"] == "not_offered"


@pytest.mark.usefixtures("sky")
def test_a_kept_station_always_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A writes Valley and Hill; B and C look around. A is unplugged: the look gives B up at
    once, B covers for A, and the look ends on C with every run swept."""
    usb = {"SIM00001": None, "SIM00002": None, "SIM00003": None}
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(usb))
    plugs = tmp_path / "plug"
    plugs.mkdir()
    monkeypatch.setenv("FAKE_RTL_PLUG", str(plugs))
    monkeypatch.setattr(S, "START_S", 3.0)
    power_on_path(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.5,0.04")
    r = radio_app(tmp_path, stations(devices=(A, B, C)), ["valley", "hill"])
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        status, job = r.call("POST", LOOK, {"groups": ["amateur"], "rds": False})
        assert status == 200, job
        assert {x["id"] for x in r.call("GET", LOOK)[1]["look"]["receivers"]} == {"b", "c"}
        t0 = time.monotonic()
        (plugs / "SIM00001").write_text("missing")
        del usb["SIM00001"]
        wait_for(lambda: view(r, "valley")["written_by"] in ("b", "c"), 20)
        took = time.monotonic() - t0
        job = r.call("GET", LOOK)[1]["look"]
        [gave] = job["gave_up"]
        assert gave["receiver"] == view(r, "valley")["written_by"]
        assert sorted(gave["for"]) == ["hill", "valley"]
        assert job["note"].startswith(
            f"Receiver {gave['receiver'].upper()} stopped looking around to write"
        )
        assert r.app.keeper.covering_of(gave["receiver"]) is not None
        other = ({"b", "c"} - {gave["receiver"]}).pop()
        # Given up while it swept: the runs still to come take no time (rtl_power's own, slowed
        # down above so that a run was under way when A went).
        monkeypatch.delenv("FAKE_POWER_TIMING")
        job = done(r, 60)
        assert job["phase"] == "done", job
        assert (job["runs_done"], job["runs_total"]) == (3, 3)
        by = [p["receiver"] for p in job["runs"]]
        assert set(by) <= {"b", "c"} and by.count(other) >= 2  # the given-up run too
        assert job["note"] == (
            f"Receiver {gave['receiver'].upper()} stopped looking around to "
            "write Valley and Hill: your stations come first."
        )
        # For a caller given only another kind, the broadcast stations are no names.
        told = r.app.radio.look_view(kinds=frozenset({"amateur"}))
        assert told is not None and told["gave_up"][0]["for"] == []
        assert told["note"] == (
            f"Receiver {gave['receiver'].upper()} stopped looking around to "
            "write a station: your stations come first."
        )
        # Said from the stations as they are when read: those gone since are of no kind known.
        with monkeypatch.context() as m:
            m.setattr(r.app.radio, "stations_of", service.unknown)
            gone = r.app.radio.look_view(kinds=frozenset({"amateur"}))
        assert gone is not None and "Valley" not in gone["note"], gone["note"]
        assert "write a station:" in gone["note"]
        wait_for(lambda: heard(r, "valley") == "VALLEY" and heard(r, "hill") == "HILL", 20)
        print(f"covered {took:.1f} s after the unplug")
    finally:
        r.close()


def test_a_receiver_with_nothing_left_in_its_reach_is_let_go_at_once(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Amateur radio on X and Y, Y's tuner reaching 2 m only. Y sweeps 2 m and is let go at
    once, the keeper woken (what waits for it goes on), while X sweeps 70 cm; Y isn't taken
    again. X, given up for a kept station, shows as letting go until rtl_power has let its
    dongle go. At each moment the receivers the look lists are those it holds."""
    monkeypatch.setattr(L, "POLL_S", 0.2)
    svc = two.app.radio
    whole, two_m = svc.tunes("x"), ((140_000_000, 150_000_000),)
    monkeypatch.setattr(svc, "tunes", lambda rid: two_m if rid == "y" else whole)
    gates = {"SN0042": threading.Event(), "SN0043": threading.Event()}
    slow = threading.Event()  # rtl_power, stopped, lets the dongle go once this is set
    real, first = S.scan_runs, set()

    def gated(serial, *a, **k):
        if serial not in first:  # each receiver's first stretch waits for its gate
            first.add(serial)
            while not gates[serial].wait(0.05):
                if k["cancel"].is_set():
                    slow.wait(10)
                    raise S.Cancelled("stopped")
        return real(serial, *a, **k)

    monkeypatch.setattr(S, "scan_runs", gated)
    wakes, wake = [], two.app.keeper.wake
    monkeypatch.setattr(two.app.keeper, "wake", lambda *a, **k: (wakes.append(1), wake(*a, **k)))

    def looking() -> set[str]:
        return {
            x["id"] for x in two.call("GET", "/api/manage/radio")[1]["receivers"] if x["looking"]
        }

    def held() -> dict[str, dict]:
        """At a moment nothing changes: the receivers the look lists, which are those the radio
        view says it holds."""
        listed = {x["id"]: x for x in two.call("GET", LOOK)[1]["look"]["receivers"]}
        assert set(listed) == looking(), listed
        return listed

    assert two.call("POST", LOOK, {"groups": ["amateur"], "rds": False})[0] == 200
    rows = held()
    assert (rows["x"]["bands"], rows["y"]["bands"]) == (["70cm"], ["2m"])
    assert {x["phase"] for x in rows.values()} == {"sweep"}
    woken = len(wakes)
    gates["SN0043"].set()  # Y sweeps 2 m: the other 70 cm stretch is beyond its tuner
    wait_for(lambda: "y" not in looking(), 20)
    wait_for(lambda: len(wakes) > woken, 5)
    time.sleep(1.0)  # five times the look looks for a free receiver: Y has nothing to do
    assert set(held()) == {"x"}
    assert two.call("GET", "/api/manage/radio")[1]["look_around"]["free"] == ["y"]
    assert svc.give_up("x", ["hill"])
    rows = held()
    assert rows["x"]["phase"] == "letting_go" and rows["x"]["bands"] == []
    woken = len(wakes)
    slow.set()  # X let go: the keeper woken again, and the look takes X again
    wait_for(lambda: len(wakes) > woken, 20)
    job = done(two)  # X, taken again, sweeps both 70 cm stretches
    assert job["phase"] == "done" and (job["runs_done"], job["runs_total"]) == (3, 3)
    assert [p["receiver"] for p in job["runs"]] == ["y", "x", "x"]
    assert held() == {}


def test_a_look_stops_waiting_once_nothing_was_swept_for_long(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X sweeps one stretch (FM, at rtl_power's pace), then another program has it: the look
    waits for Y, which a station holds all along, and stops waiting 3 s after its last stretch
    was done, not 3 s after it started. The groups it swept nothing of weren't looked at. (With
    no Y, it doesn't wait at all: tests/radio/test_receiver_drills.py.)"""
    monkeypatch.setattr(L, "WAIT_MAX_S", 3.0)
    monkeypatch.setattr(L, "POLL_S", 0.2)
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.5,0.04")
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,98.6:150:25,99.2:150:25")  # FM heard
    real, calls = S.scan_runs, []

    def held_after_one(*a, **k):
        calls.append(1)
        if len(calls) > 1:
            raise S.ScanError("Receiver X is used by another program.")
        return real(*a, **k)

    monkeypatch.setattr(S, "scan_runs", held_after_one)
    free = two.app.radio.free_for_look
    monkeypatch.setattr(
        two.app.radio, "free_for_look", lambda **k: [d for d in free(**k) if d.id != "y"]
    )
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    wait_for(lambda: two.call("GET", LOOK)[1]["look"]["phase"] == "waiting", 30)
    t0 = time.monotonic()
    job = done(two, 30)
    assert time.monotonic() - t0 > 2.0  # its 3 s count from the stretch done, not the start
    assert job["phase"] == "done" and job["error"] is None
    [swept] = [p for p in job["runs"] if p["state"] == "done"]
    assert swept["bands"] == ["fm"]  # radio stations first, as no order was chosen
    assert [p["state"] for p in job["runs"]].count("unswept") == 3
    assert (job["runs_done"], job["runs_total"]) == (1, 4) and job["swept"] < 1
    assert job["looked"] == ["broadcast"] and "amateur" in job["not_looked"]
    assert job["note"] == (
        "Receiver X couldn't look around: unplug it, wait a few seconds and plug it in again, "
        "then look around again. Stopped waiting: no receiver came free. Not looked at: Amateur "
        "2 m, Amateur 70 cm."
    )
    assert [(f["receiver"], f["code"]) for f in job["failed"]] == [("x", "failed")]
    assert two.call("POST", LOOK, {"rds": False})[0] == 200  # the one look slot is free again
    assert two.call("DELETE", LOOK)[0] == 200


def test_a_look_stopped_halfway_keeps_what_it_found_and_lets_its_receivers_go(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A stopped look ends as `error` with `error` `cancelled` (the page reads it so, as the
    # scan's): what the runs swept before it was stopped found stays found and in the heard
    # list, and no receiver is left held.
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,145.5:8:20,431.5:8:20,435.0:8:20")
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.2,0.04")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200

    def swept_a_find() -> bool:
        job = two.call("GET", LOOK)[1]["look"]
        done_runs = [r for r in job["runs"] if r["state"] == "done"]
        return job["phase"] == "looking" and any(
            r["lo_mhz"] * 1e6 <= s["freq_hz"] <= r["hi_mhz"] * 1e6
            for r in done_runs
            for s in job["signals"]
        )

    wait_for(swept_a_find, 30)
    assert two.call("DELETE", LOOK)[0] == 200
    job = done(two, 20)
    assert (job["phase"], job["error"]) == ("error", "cancelled")
    assert 1 <= job["runs_done"] < job["runs_total"]
    assert job["signals"] and sum(job["found"].values()) == len(job["signals"])
    heard = {e["freq_hz"] for e in two.app.radio.catalog.entries()}
    assert {s["freq_hz"] for s in job["signals"]} <= heard
    assert job["receivers"] == [] and two.app.keeper.held_by("x") is None
    assert two.app.keeper.held_by("y") is None
    wait_for(lambda: two.call("GET", "/api/manage/radio")[1]["look_around"]["free"] == ["x", "y"])


def test_with_one_receiver_free_a_look_sweeps_in_the_order_chosen(
    two: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dry run's home: one receiver free to look. Radio stations come first by default, and
    the groups come in the order chosen otherwise, since one receiver takes as long in any
    order. With more than one, an order that would make the whole look longer isn't taken."""
    free = two.app.radio.free_for_look
    monkeypatch.setattr(
        two.app.radio, "free_for_look", lambda **k: [d for d in free(**k) if d.id != "y"]
    )

    def groups_swept() -> list[str]:
        out = [
            "broadcast" if lo < 108e6 else "aircraft" if lo < 138e6 else "amateur"
            for _d, lo, _hi in starts(tmp_path)
        ]
        return list(dict.fromkeys(out))

    assert (
        two.call(
            "POST",
            "/api/manage/radio/look_around",
            {"groups": ["amateur", "aircraft", "broadcast"]},
        )[0]
        == 200
    )
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done" and {p["receiver"] for p in job["runs"]} == {"x"}, job
    assert groups_swept() == ["amateur", "aircraft", "broadcast"]
    assert job["what"] == "Look around: Amateur radio, Aircraft, Radio stations"
    (tmp_path / "starts.txt").unlink()
    two.app.settings.update(lambda d: d["radio"].pop("look_around", None))  # never chosen
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    done(two)
    assert groups_swept()[0] == "broadcast"
    # The order costs nothing on one receiver; on two it is weighed against longest first.
    assert L.schedule([1, 4, 4], 1, in_order=True) == L.schedule([1, 4, 4], 1) == 9
    assert L.schedule([1, 1, 4], 2, in_order=True) == 5 > L.schedule([1, 1, 4], 2) == 4
