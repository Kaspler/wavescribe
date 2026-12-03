# SPDX-License-Identifier: Apache-2.0
"""Look around (POST /api/manage/radio/look_around, a scan with ``band: "look_around"``): the
groups chosen are kept, choosing any of them asks nothing (a sweep finds where signals are,
never what they carry), a first look covers radio meant for everyone, and the sweep, on the
stand-in rtl_power, tunes only the scope's bands; what it finds becomes marks."""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.radio import bandplan, service
from wavescribe.radio import scan as S
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.scope import default_groups, runs, scope

URL = "/api/manage/radio/look_around"
SCAN = "/api/manage/radio/scan"
PROGRESS = "/api/v1/radio/scan"
FAKE = Path(__file__).parents[1] / "fake_rtl_power.py"
FAKE_SDR = Path(__file__).parents[1] / "fake_rtl_sdr.py"


@pytest.fixture
def radio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A serve app in the CEPT countries with receiver X, and the stand-in rtl_power on the
    PATH logging each start to ``starts.txt`` (and the stand-in rtl_sdr, to read RDS)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, fake in (("rtl_power", FAKE), ("rtl_sdr", FAKE_SDR)):
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_POWER_STARTS", str(tmp_path / "starts.txt"))
    monkeypatch.delenv("FAKE_POWER_SIGNALS", raising=False)
    monkeypatch.delenv("FAKE_RTL_WORLD", raising=False)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/v1/receivers", dongle)[0] == 200
    yield r
    r.close()


def swept(tmp_path: Path) -> list[tuple[int, int]]:
    """The ranges rtl_power was started with, in order."""
    path = tmp_path / "starts.txt"
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        args = line.split()
        lo, hi, _ = args[args.index("-f") + 1].split(":")
        out.append((int(lo), int(hi)))
    return out


def look(r: Running, rds: bool = False, band: str = "look_around") -> dict:
    status, out = r.call("POST", SCAN, {"device": "x", "band": band, "rds": rds})
    assert status == 200, out
    wait_for(lambda: r.call("GET", PROGRESS)[1]["scan"]["phase"] in ("done", "error"), 60)
    return r.call("GET", PROGRESS)[1]["scan"]


def test_a_first_look_around_tunes_only_radio_meant_for_everyone(
    radio: Running, tmp_path: Path
) -> None:
    view = radio.call("GET", "/api/manage/radio")[1]["look_around"]
    assert view.pop("estimate_s") > 0 and view.pop("estimate_kind") == "at_most"  # no FM heard
    assert view == {
        "groups": None,
        "default": ["broadcast", "amateur"],
        "confirmed": [],
        "looked": ["broadcast", "amateur"],
        "not_looked": ["aircraft", "ships", "walkie-talkies", "other"],
        "refused": None,
        "free": ["x"],
        "set_aside": [],
        "ask": True,
        "looking_in": "Looking in: Radio stations and Amateur radio",
    }
    job = look(radio)
    assert job["phase"] == "done", job
    ranges = swept(tmp_path)
    others = [b for b in bandplan.bands() if b.privacy not in ("broadcast", "amateur")]
    for lo, hi in ranges:
        tuned = [b.id for b in others if lo < b.stop_hz and hi > b.start_hz]
        assert tuned == [], (lo / 1e6, hi / 1e6, tuned)
    # FM, 2 m and 70 cm, the 433 MHz devices inside 70 cm cut out: each part once, the narrow
    # ones twice (the second run fills in the hops' centres).
    assert len(ranges) == 7
    for band in ("fm", "2m", "70cm"):
        b = bandplan.find(band)
        assert any(lo <= b.start_hz + 10_000 and b.start_hz < hi for lo, hi in ranges), band


def test_any_group_is_chosen_without_a_question(radio: Running) -> None:
    status, view = radio.call("POST", URL, {"groups": ["other", "aircraft", "broadcast"]})
    assert status == 200, view
    kept = radio.app.settings.get("radio")["look_around"]
    assert kept == {"groups": ["other", "aircraft", "broadcast"]}  # the order chosen: swept so
    got = view["look_around"]
    assert (got["groups"], got["looked"]) == (kept["groups"], kept["groups"])
    assert got["confirmed"] == [] and got["refused"] is None
    assert all(g["open"] and not g["asks_first"] for g in view["groups"])
    # An earlier page's acknowledgement is no part of it: it changes nothing.
    status, view = radio.call("POST", URL, {"groups": ["ships"], "acknowledge": "utility"})
    assert status == 200 and view["look_around"]["looked"] == ["ships"]
    assert radio.app.settings.get("radio")["look_around"] == {"groups": ["ships"]}


def test_a_group_with_no_band_in_the_region_isnt_offered_and_is_refused(radio: Running) -> None:
    view = radio.call("GET", "/api/manage/radio")[1]
    assert "weather" not in {g["id"] for g in view["groups"]}
    status, err = radio.call("POST", URL, {"groups": ["broadcast", "weather"]})
    assert status == 400 and err["code"] == "not_offered" and err["groups"] == ["weather"]
    assert err["error"] == (
        "Weather has no band a receiver tunes in the CEPT countries "
        "(Europe): choose where to look around again."
    )
    status, err = radio.call("POST", URL, {"groups": ["nowhere"]})
    assert status == 400 and err["code"] == "unknown_group"
    assert radio.call("POST", URL, {"groups": []})[1]["code"] == "no_groups"
    assert radio.call("POST", URL, {"groups": "broadcast"})[1]["code"] == "bad_groups"


def test_a_region_change_that_refuses_the_choice_stops_the_scan_before_anything_runs(
    radio: Running, tmp_path: Path
) -> None:
    radio.call("POST", "/api/v1/radio/region", {"region": "2"})
    assert radio.call("POST", URL, {"groups": ["weather"]})[0] == 200
    radio.call("POST", "/api/v1/radio/region", {"region": "cept"})
    view = radio.call("GET", "/api/manage/radio")[1]["look_around"]
    assert view["refused"]["code"] == "not_offered" and view["looked"] == []
    status, err = radio.call("POST", SCAN, {"device": "x", "band": "look_around"})
    assert status == 400 and err["code"] == "not_offered" and swept(tmp_path) == []
    assert err["error"].startswith("Look around can't start. Weather has no band")
    assert radio.call("GET", PROGRESS)[1]["scan"] is None


def test_the_job_says_what_wasnt_looked_at_and_counts_every_run(
    radio: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # On the air: FM, 2 m and 70 cm, which are looked at, and the airband, which isn't.
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,145.5:8:20,435.0:8:20,120.0:6:20")
    job = look(radio)
    assert job["phase"] == "done", (job.get("error"), job.get("code"), job.get("note"))
    assert job["band"] == "look_around"
    assert job["what"] == "Look around: Radio stations, Amateur radio"
    assert job["look_around"]["looked"] == ["broadcast", "amateur"]
    assert job["look_around"]["not_looked"] == ["aircraft", "ships", "walkie-talkies", "other"]
    assert [x["bands"] for x in job["look_around"]["runs"]] == [["fm"], ["2m"], ["70cm"], ["70cm"]]
    assert (
        job["done"]
        == job["total"]
        == sum(
            S.hop_count(*S.fit_range(r.lo_hz, r.hi_hz)[:2])
            * (2 if S.run_bin(r) <= S.FINE_BIN_HZ else 1)
            for r in runs(scope(default_groups("cept"), "cept").bands, "cept")
        )
    )
    assert [round(s["mhz"], 1) for s in job["signals"]] == [98.0, 145.5, 435.0]
    assert len(job["spectra"]) == 4 and job["spectrum"] is None
    assert {e["mhz"] for e in radio.call("GET", "/api/manage/radio")[1]["heard"]} == {
        98.0,
        145.5,
        435.0,
    }
    scans = sorted((tmp_path / "radio" / "scans").glob("*.json"))
    assert [p.name[-8:] for p in scans] == ["-01.json", "-02.json", "-03.json", "-04.json"]


def test_a_look_around_stops_between_runs_and_within_one(monkeypatch: pytest.MonkeyPatch) -> None:
    cancel = threading.Event()
    calls: list[tuple[int, int]] = []

    def sweep(serial, lo, hi, **kw):  # the first run ends, and then it is cancelled
        calls.append((lo, hi))
        cancel.set()
        f = np.arange(lo, hi, kw["bin_hz"])
        return S.Sweep(int(lo), int(hi), kw["bin_hz"], f, np.full(len(f), -40.0), 1.0)

    monkeypatch.setattr(S, "sweep", sweep)
    plan = runs(scope(default_groups("cept"), "cept").bands, "cept")
    with pytest.raises(S.Cancelled):
        S.scan_runs("SN0042", plan, "cept", cancel=cancel)
    assert len(calls) == 1


def test_a_look_around_is_cancelled_within_a_run(
    radio: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_POWER_HANG", "1")
    status, _ = radio.call("POST", SCAN, {"device": "x", "band": "look_around"})
    assert status == 200
    wait_for(lambda: len(swept(tmp_path)) == 1)
    radio.call("DELETE", SCAN)
    wait_for(lambda: radio.call("GET", PROGRESS)[1]["scan"]["phase"] == "error")
    assert radio.call("GET", PROGRESS)[1]["scan"]["error"] == "cancelled"
    assert len(swept(tmp_path)) == 1


# What a sweep finds, as marks.

WORLD = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
        {"kind": "wfm", "mhz": 98.3, "ps": "RIVER"},
        {"kind": "wfm", "mhz": 104.0},  # no RDS: a mark with no name
        {"kind": "nfm", "mhz": 99.0},  # narrow, among broadcast FM's wide channels: never a mark
        {"kind": "wfm", "mhz": 121.0},  # wide, among the airband's narrow channels: never a mark
        {"kind": "nfm", "mhz": 145.5},  # amateur radio: a narrow mark, kept
        {"kind": "nfm", "mhz": 446.03125},  # walkie-talkies: private, in memory only
    ]
}


def test_what_a_look_around_finds_is_marked(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    groups = ["broadcast", "aircraft", "amateur", "walkie-talkies"]
    assert radio.call("POST", URL, {"groups": groups})[0] == 200
    job = look(radio, rds=True)
    assert job["phase"] == "done", job
    view = radio.call("GET", "/api/manage/radio/marks?lo=24&hi=1766")[1]
    by = {m["freq_hz"]: m for m in view["marks"]}
    assert sorted(by) == [92_400_000, 98_300_000, 104_000_000, 145_500_000, 446_031_250]
    fm = [by[f] for f in (92_400_000, 98_300_000, 104_000_000)]
    assert [(m["kind"], m["name"], m["privacy"]) for m in fm] == [
        ("wide", "VALLEY", "broadcast"),
        ("wide", "RIVER", "broadcast"),
        ("wide", None, "broadcast"),
    ]
    assert (by[145_500_000]["kind"], by[145_500_000]["state"]) == ("narrow", "quiet")
    assert (by[446_031_250]["privacy"], by[446_031_250]["state"]) == ("private", "seen")
    # Found where nothing was found before: New, but nobody looked there first, so none
    # appeared while watched; walkie-talkies stay quiet until listening is confirmed. A sweep is
    # no look: no receiver holds them now.
    assert all(m["new"] == (m["privacy"] != "private") for m in view["marks"])
    assert not any(m["appeared"] or m["held_by"] or m["steady"] for m in view["marks"])
    walkie, valley = by[446_031_250]["id"], by[92_400_000]["id"]
    assert any(valley in n["new"] for n in view["news"])
    assert not any(walkie in n["new"] or walkie in n["not_seen"] for n in view["news"])
    assert any(walkie in n["still"] for n in view["news"])
    assert all(m["seen_looks"] == (m["kind"] == "wide") for m in view["marks"])
    assert radio.call("GET", "/api/manage/radio/marks?lo=118&hi=137")[1]["wide_ignored"] == 1
    assert radio.call("GET", "/api/manage/radio/marks?lo=87&hi=109")[1]["wide_ignored"] == 0
    # Private radio is kept in memory only: what is written leaves it out.
    radio.app.marks.save()
    assert sorted(r["freq_hz"] for r in radio.app.store.marks()) == [
        92_400_000,
        98_300_000,
        104_000_000,
        145_500_000,
    ]


def test_a_scan_of_a_band_marks_what_it_finds_and_another_range_doesnt(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    assert look(radio, band="2m")["phase"] == "done"
    marks = radio.call("GET", "/api/manage/radio/marks")[1]["marks"]
    assert [(m["freq_hz"], m["kind"]) for m in marks] == [(145_500_000, "narrow")]
    body = {"device": "x", "start_mhz": 91, "stop_mhz": 93, "rds": False}
    assert radio.call("POST", SCAN, body)[0] == 200
    wait_for(lambda: radio.call("GET", PROGRESS)[1]["scan"]["phase"] == "done", 30)
    assert len(radio.call("GET", "/api/manage/radio/marks")[1]["marks"]) == 1


@pytest.mark.parametrize("band", ["look_around", "2m"])
def test_a_scan_is_done_only_once_what_it_found_is_kept_and_marked(
    radio: Running, band: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    swept = radio.app.marks.swept

    def slow(*a, **k) -> None:  # marking takes its time: the job waits for it
        time.sleep(1.0)
        swept(*a, **k)

    monkeypatch.setattr(radio.app.marks, "swept", slow)
    assert look(radio, band=band)["phase"] == "done"
    marks = radio.call("GET", "/api/manage/radio/marks")[1]["marks"]
    assert 145_500_000 in {m["freq_hz"] for m in marks}
    assert 145.5 in {e["mhz"] for e in radio.call("GET", "/api/manage/radio")[1]["heard"]}


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("band", ["fm", "look_around"])
def test_no_scan_outlives_serve(
    radio: Running, band: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Serve ends while a scan's rtl_power holds the dongle, sending nothing: it is stopped,
    and the receiver is free."""
    monkeypatch.setenv("FAKE_POWER_HANG", "1")
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("FAKE_POWER_PID", str(pid_file))
    pid = None
    try:
        assert radio.call("POST", SCAN, {"device": "x", "band": band})[0] == 200
        wait_for(lambda: pid_file.exists() and pid_file.read_text().strip(), 20)
        pid = int(pid_file.read_text())
        assert alive(pid)
        t0 = time.monotonic()
        radio.app.close()
        assert time.monotonic() - t0 < 15
        assert not alive(pid)  # gone, and reaped
        assert radio.app.radio.scan_status()["phase"] == "error"
        assert radio.app.keeper.held_by("x") is None
        rx = next(d for d in radio.app.radio.receivers() if d["id"] == "x")
        assert not rx["busy_code"]
    finally:
        if pid is not None and alive(pid):  # never left behind, even when this fails
            os.kill(pid, signal.SIGKILL)


def test_a_scan_tool_that_ignores_being_told_to_stop_is_killed() -> None:
    """The backstop at serve's end: terminated, then killed once the grace is over."""
    stubborn = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print(1, flush=True); time.sleep(60)"
    )
    proc = S._started(subprocess.Popen([sys.executable, "-c", stubborn], stdout=subprocess.PIPE))
    try:
        assert proc.stdout is not None and proc.stdout.readline()  # it ignores SIGTERM now
        t0 = time.monotonic()
        assert S.stop_all(grace_s=0.5) == 1
        assert proc.returncode == -signal.SIGKILL and time.monotonic() - t0 < 5
        assert S.stop_all() == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_a_look_sweeps_in_the_order_chosen_and_radio_stations_first_by_default(
    radio: Running, tmp_path: Path
) -> None:
    """With one receiver the order costs nothing: what was chosen first is swept first, so its
    finds come first; with no order chosen, radio stations (FM) lead."""

    def groups_swept() -> list[str]:
        out = [
            "broadcast" if lo < 108e6 else "aircraft" if lo < 138e6 else "amateur"
            for lo, _hi in swept(tmp_path)
        ]
        return list(dict.fromkeys(out))

    look(radio)  # the default: radio meant for everyone
    assert groups_swept()[0] == "broadcast"
    (tmp_path / "starts.txt").unlink()
    assert radio.call("POST", URL, {"groups": ["amateur", "broadcast"]})[0] == 200
    la = radio.call("GET", "/api/manage/radio")[1]["look_around"]
    assert la["groups"] == ["amateur", "broadcast"]  # kept in the order chosen
    job = look(radio)
    assert job["what"] == "Look around: Amateur radio, Radio stations", job["what"]
    assert groups_swept() == ["amateur", "broadcast"]
