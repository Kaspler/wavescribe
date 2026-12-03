# SPDX-License-Identifier: Apache-2.0
"""The walk after a look around's quick pass (radio/walk.py): which windows, how long, and on
the stand-in rtl_power and rtl_sdr, a receiver's own session carried there, said while it walks,
and let go after."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from tests.radio.test_radio_claims import power  # noqa: F401
from tests.radio.test_radio_keeper import A, B, radio_app, sky, stations  # noqa: F401
from tests.support.fakes.clock import FakeClock
from tests.support.wait import ticking, wait_for
from wavescribe.radio import walk as W
from wavescribe.sources import sdr

LOOK = "/api/manage/radio/look"
MHZ = 1_000_000


def test_a_short_stretch_is_walked_whole_and_a_long_one_where_something_was_found() -> None:
    span = W.span_hz(2_400_000)
    assert span == 2_280_000
    fm = W.windows(87_500_000, 108_000_000, span)
    assert len(fm) == 9 and fm[0] - span / 2 <= 87_500_000 and fm[-1] + span / 2 >= 108_000_000
    dial = (1, 24 * MHZ, 124 * MHZ, [30 * MHZ, 30 * MHZ + 5_000, 100 * MHZ])
    short = (0, 446 * MHZ, 446_200_000, [])
    ws = W.plan([short, dial], span)
    assert [w.center_hz for w in ws if w.run == 0] == [446_100_000]  # nothing found: walked
    walked = [w for w in ws if w.run == 1]  # 44 windows: only the two that found something
    assert len(walked) == 2 and [w.finds for w in walked] == [2, 1]
    assert W.expected_s(ws, 1) == W.SETTLE_S + W.DWELL_S + 2 * W.FIND_S
    assert W.expected_s(ws, 2) == round(W.expected_s(ws, 1) / 2, 1)


@pytest.mark.usefixtures("power", "sky")
def test_a_look_walks_its_receiver_over_what_it_swept_then_lets_it_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FAKE_POWER_HANG")  # each sweep ends
    clock = FakeClock(now=time.time())  # moved by the test while it waits
    r = radio_app(tmp_path, stations(devices=(A, B)), [], clock)
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    try:
        status, got = r.call(
            "POST",
            LOOK,
            {"groups": ["walkie-talkies"], "rds": False, "walk": True, "receivers": ["b"]},
        )
        assert status == 200, got
        seen: list[dict] = []

        def walking() -> bool:
            look = r.call("GET", LOOK)[1]["look"]
            if look["phase"] == "walking" and look["walk"] and look["walk"]["at"]:
                seen.append(look)
                return True
            return False

        wait_for(ticking(clock, walking), 30)
        walk = seen[0]["walk"]
        assert walk["windows_total"] >= 1 and walk["expected_s"] > 0
        [at] = walk["at"]
        assert at["receiver"] == "b" and at["span_mhz"] == 2.28 and at["since"] is not None
        assert r.app.keeper.held_by("b") == "a look around"
        fall = r.app.views.waterfall("b")  # its own session draws, where the walk took it
        walked = {round(x["center_mhz"], 3) for x in r.call("GET", LOOK)[1]["look"]["walk"]["at"]}
        assert fall["looking"] == "walking" and round(fall["center_hz"] / 1e6, 3) in walked | {
            round(at["center_mhz"], 3)
        }
        wait_for(ticking(clock, lambda: r.call("GET", LOOK)[1]["look"]["phase"] == "done"), 90)
        look = r.call("GET", LOOK)[1]["look"]
        assert look["walk"]["windows_done"] == walk["windows_total"] and look["walk"]["at"] == []
        wait_for(ticking(clock, lambda: sdr.find_device("SIM00002") is None))
        assert r.app.keeper.held_by("b") is None
    finally:
        r.close()


@pytest.mark.usefixtures("power", "sky")
def test_stopping_the_look_stops_the_walk_and_lets_its_receiver_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FAKE_POWER_HANG")
    monkeypatch.setattr(W, "DWELL_S", 60.0)  # it would stay
    monkeypatch.setattr(W, "DWELL_MAX_S", 60.0)
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    try:
        r.call(
            "POST",
            LOOK,
            {"groups": ["walkie-talkies"], "rds": False, "walk": True, "receivers": ["b"]},
        )
        wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] == "walking", 30)
        r.call("DELETE", LOOK)
        wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] == "error", 15)
        wait_for(lambda: sdr.find_device("SIM00002") is None)
        assert r.app.keeper.held_by("b") is None
    finally:
        r.close()


def test_places_checked_again_take_the_fewest_windows() -> None:
    span = W.span_hz(2_400_000)
    ws = W.at_places([145_500_000, 146_000_000, 433_000_000, 145_520_000], span)
    assert [(w.center_hz, w.finds) for w in ws] == [
        (145_500_000 + span // 2 - W.PLACE_GUARD_HZ, 3),
        (433_000_000 + span // 2 - 50_000, 1),
    ]


@pytest.mark.usefixtures("power", "sky")
def test_places_are_checked_again_with_no_sweep_and_each_answered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.radio.look import Look

    # The answer is read once the walk has begun, as on a busy machine, where the look's own
    # thread can get there before the request's.
    begun, walk_run, look_start = threading.Event(), W.Walk.run, Look.start

    def run(walk: W.Walk) -> None:
        begun.set()
        walk_run(walk)

    def start(look: Look, first: list) -> None:
        look_start(look, first)
        assert begun.wait(10)

    monkeypatch.setattr(W.Walk, "run", run)
    monkeypatch.setattr(Look, "start", start)
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    try:
        for bad in ([], [{"width_khz": 12.5}], [{"mhz": "x"}], "145.5"):
            status, err = r.call("POST", LOOK, {"places": bad})
            assert (status, err["code"]) == (400, "bad_places"), bad
        look = r.app.radio.check_places([{"mhz": 145.5, "width_khz": 12.5}], ["b"])
        # No sweep: nothing looked in, no runs. The answer is the look as it is then: its walk
        # not yet begun, or (here, held) already under way.
        assert look["looked"] == [] and look["runs"] == []
        assert look["phase"] == "walking" and look["walk"]["windows_total"] == 1
        wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] == "done", 40)
        look = r.call("GET", LOOK)[1]["look"]
        assert look["walk"]["windows_done"] == 1
        # Nothing on the air there in the stand-in sky: answered, not seen.
        assert look["walk"]["places"] == [
            {"mhz": 145.5, "seen": False, "rung": None, "waits": None}
        ]
        wait_for(lambda: sdr.find_device("SIM00002") is None)
    finally:
        r.close()
