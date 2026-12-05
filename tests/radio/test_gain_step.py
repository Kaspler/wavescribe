# SPDX-License-Identifier: Apache-2.0
"""A receiver that overloads through its upconverter (an RTL-SDR Blog V4 below 28.8 MHz) steps
its gain down by itself: clipping above 0.1 % of its samples for about 5 seconds takes it to the
next lower step of its tuner's own gain table, then it holds a minute before another step, and
it stops at the table's lowest step. It never raises the gain by itself, never touches a gain
the person gave there, and leaves alone every receiver without an upconverter and everything
from 28.8 MHz up. The receiver is the stand-in rtl_sdr, overloading above a gain
(FAKE_RTL_CLIPS_ABOVE_DB); time is a clock the test moves."""

from __future__ import annotations

import logging
import stat
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running
from tests.support.fakes.clock import FakeClock
from tests.support.radio import radio_app, sky  # noqa: F401 (sky: a fixture)
from tests.support.sdr import FAKE
from tests.support.v1 import call, token
from tests.support.wait import ticking, wait_for
from wavescribe.config import SdrDevice, SdrTuning
from wavescribe.radio.bandplan import GAIN_CAPPED, GAIN_LOWERED, TUNERS, V4, gain_at
from wavescribe.radio.gain_step import GainSteps
from wavescribe.radio.receiver import Place, ReceiverSession
from wavescribe.sources import sdr
from wavescribe.sources.sdr import RtlSdrDevice, SdrChannelSource

OWN_DB = 30.0
SUSTAIN_S = 5.0  # clipping this long takes a step
HOLD_S = 60.0  # and none follows sooner than this
SERIAL = "SIMGAIN1"
SW = 9_600_000  # a window's centre on shortwave
TABLE = TUNERS["R828D"].gains_db  # a V4's tuner, lowest first


def capped(centre_hz: int) -> float:
    """What a V4 tuned at ``centre_hz`` starts at: the band's measured gain caps its own."""
    half = 1_200_000
    return gain_at(OWN_DB, centre_hz - half, centre_hz + half, None, V4.switch_hz)[0]


def steps_down(start_db: float) -> list[float]:
    """From ``start_db`` down to the lowest step, one entry of the table at a time."""
    return [g for g in reversed(TABLE) if g <= start_db]


@pytest.fixture
def spawns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exe = tmp_path / "rtl_sdr"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "spawns.txt"
    monkeypatch.setenv("FAKE_RTL_SPAWNS", str(out))
    monkeypatch.setenv("FAKE_RTL_STATIONS", "-100000:1000")
    monkeypatch.setenv("FAKE_RTL_CLIPS_ABOVE_DB", "0")  # overloads at every gain
    return out


def a_v4(serial: str = SERIAL) -> None:
    """The dongle has said it is a V4, as librtlsdr says when it opens one."""
    sdr.note_tuner(serial, "Found Rafael Micro R828D tuner")
    sdr.note_tuner(serial, "RTL-SDR Blog V4 Detected")


def gains(spawns: Path) -> list[float]:
    """The gain each rtl_sdr run was started at."""
    lines = spawns.read_text().splitlines() if spawns.exists() else []
    return [float(line.split(" -g ")[1].split()[0]) for line in lines]


def ended(records: list[logging.LogRecord]) -> list[str]:
    """Why each rtl_sdr run ended, as its ``source_disconnect`` says."""
    ends = [rec for rec in records if rec.getMessage() == "source_disconnect"]
    return [getattr(rec, "fields", {})["reason"] for rec in ends]


class Listening:
    """A receiver with one AM channel on it, and its clock, moved a step at a time: each step
    only once the receiver has handled a block at the new time."""

    def __init__(self, dev: RtlSdrDevice, ch: SdrChannelSource, clock: FakeClock) -> None:
        self.dev, self.ch, self.clock = dev, ch, clock

    def tick(self, step: float) -> None:
        self.clock.advance(step)
        wait_for(lambda: self.ch.health.last_data_at == self.clock.now, 30, "no block then")

    def until(self, cond: Callable[[], bool], step: float = 0.25, most_s: float = 900) -> float:
        """The clock's time once ``cond`` holds."""
        end = self.clock.ticks + most_s
        while not cond():
            assert self.clock.ticks < end, "it never came"
            self.tick(step)
        return self.clock.ticks

    def going_on(self, seconds: float, step: float = 1.0) -> None:
        for _ in range(round(seconds / step)):
            self.tick(step)

    @property
    def gain(self) -> float:
        return self.dev.gain_now()[0]


@contextmanager
def running(tmp_path: Path, config: SdrDevice) -> Iterator[Listening]:
    clock = FakeClock()
    dev = RtlSdrDevice(config, command=str(tmp_path / "rtl_sdr"), backoff_initial=0.01, clock=clock)
    ch = SdrChannelSource(
        "sw", SdrTuning(config, config.center_hz - 100_000, mode="am"), device=dev
    )
    dev.attach(ch)
    try:
        rx = Listening(dev, ch, clock)
        wait_for(lambda: ch.health.last_data_at == clock.now, 30, "it never sent")
        yield rx
    finally:
        ch.close()
        dev.detach(ch)
        dev.wait_closed(10)


def test_overload_steps_one_table_step_down_and_holds_a_minute(
    tmp_path: Path, spawns: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="wavescribe.sources.sdr")
    a_v4()
    start_db = capped(SW)
    walk = steps_down(start_db)
    assert walk[0] == start_db and len(walk) >= 3  # the cap is an entry of the table
    with running(tmp_path, SdrDevice("a", SERIAL, SW, OWN_DB)) as rx:
        began = rx.clock.ticks
        first = rx.until(lambda: rx.gain < start_db)
        assert rx.gain == walk[1]  # the next lower entry, not some dB less
        assert first - began == pytest.approx(SUSTAIN_S, abs=0.3)
        second = rx.until(lambda: rx.gain < walk[1])
        assert rx.gain == walk[2]
        assert second - first == pytest.approx(HOLD_S, abs=0.3)
        wait_for(lambda: gains(spawns)[-1:] == [walk[2]], what="no rtl_sdr at the second step")
        assert gains(spawns) == walk[:3]
        assert rx.dev.reconnects == 0  # started again on purpose: not a dropout
        assert ended(caplog.records) == ["gain_lowered", "gain_lowered"]
        assert rx.dev.gain_now() == (walk[2], GAIN_LOWERED)


def test_overload_in_bursts_still_steps_after_about_5_s(
    tmp_path: Path, spawns: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_CLIP_BURSTS", "3:4")  # a fading station: 3 blocks in 4
    a_v4()
    walk = steps_down(capped(SW))
    with running(tmp_path, SdrDevice("a", SERIAL, SW, OWN_DB)) as rx:
        began = rx.clock.ticks
        first = rx.until(lambda: rx.gain < walk[0], most_s=30)
        assert rx.gain == walk[1]
        assert first - began == pytest.approx(SUSTAIN_S, abs=0.5)


def test_a_second_of_quiet_blocks_ends_an_overload_and_a_burst_doesnt() -> None:
    block = 0.256
    bursty, broken = GainSteps(), GainSteps()
    due_bursty, due_broken = [], []
    for k in range(40):  # about 10 s of blocks
        t = k * block
        due_bursty.append(bursty.due(0.0 if k % 4 == 3 else 0.005, t))
        # clipping, then four quiet blocks in a row after 3 s: it starts again from there
        due_broken.append(broken.due(0.0 if 12 <= k < 16 else 0.005, t))
    first = due_bursty.index(True)
    assert first * block == pytest.approx(SUSTAIN_S, abs=block)
    assert due_broken.index(True) * block == pytest.approx(16 * block + SUSTAIN_S, abs=block)


def test_overload_walks_down_to_the_lowest_step_and_stops_there(
    tmp_path: Path, spawns: Path
) -> None:
    a_v4()
    walk = steps_down(capped(SW))
    with running(tmp_path, SdrDevice("a", SERIAL, SW, OWN_DB)) as rx:
        rx.until(lambda: rx.gain == TABLE[0], step=1.0)
        rx.going_on(2.5 * HOLD_S)  # clipping still: there is no lower step
        assert rx.gain == TABLE[0]
        assert gains(spawns) == walk


def test_a_receiver_that_stops_clipping_keeps_its_gain_and_never_rises(
    tmp_path: Path, spawns: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_v4()
    walk = steps_down(capped(SW))
    quiet_db = walk[3]  # it overloads only above this
    monkeypatch.setenv("FAKE_RTL_CLIPS_ABOVE_DB", str((walk[2] + walk[3]) / 2))
    with running(tmp_path, SdrDevice("a", SERIAL, SW, OWN_DB)) as rx:
        rx.until(lambda: rx.gain == quiet_db, step=1.0)
        rx.going_on(3 * HOLD_S)
        assert rx.gain == quiet_db
        assert gains(spawns) == walk[:4]


def test_a_gain_given_through_the_upconverter_is_never_stepped(
    tmp_path: Path, spawns: Path
) -> None:
    a_v4()
    with running(tmp_path, SdrDevice("a", SERIAL, SW, OWN_DB, hf_gain_db=20.0)) as rx:
        rx.going_on(2 * HOLD_S)
        assert rx.dev.gain_now() == (20.0, None)
        assert gains(spawns) == [20.0]


def test_a_receiver_without_an_upconverter_is_never_stepped(
    tmp_path: Path, spawns: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_PLAIN", SERIAL)  # an R828D with nothing in front of it
    with running(tmp_path, SdrDevice("a", SERIAL, 27_200_000, OWN_DB)) as rx:
        rx.going_on(2 * HOLD_S)
        assert rx.dev.gain_now() == (OWN_DB, None)
        assert gains(spawns) == [OWN_DB]


@pytest.mark.parametrize("centre_hz", [30_000_000, 100_000_000])
def test_a_v4_tuned_at_30_mhz_or_above_is_never_stepped(
    tmp_path: Path, spawns: Path, centre_hz: int
) -> None:
    a_v4()
    with running(tmp_path, SdrDevice("a", SERIAL, centre_hz, OWN_DB)) as rx:
        rx.going_on(2 * HOLD_S)
        assert rx.dev.gain_now() == (OWN_DB, None)
        assert gains(spawns) == [OWN_DB]


def test_a_new_window_starts_again_from_the_capped_gain(tmp_path: Path, spawns: Path) -> None:
    a_v4()
    config = SdrDevice("a", SERIAL, SW, OWN_DB)
    with running(tmp_path, config) as rx:
        rx.until(lambda: rx.gain < capped(SW))
        there = replace(config, center_hz=6_100_000)
        rx.ch.repoint(SdrTuning(there, 6_000_000, mode="am"))
        rx.dev.move(there)
        assert rx.dev.gain_now() == (capped(6_100_000), GAIN_CAPPED)
        wait_for(lambda: gains(spawns)[-1:] == [capped(6_100_000)], what="not started again")


def on_shortwave(tmp_path: Path, clock: FakeClock) -> Running:
    """A serve with receiver A, a V4, tuned on shortwave with nothing on it yet."""
    raw = {
        "radio": {"region": "cept"},
        "device": [{"id": "a", "serial": "SIM00001", "center_mhz": SW / 1e6, "gain_db": OWN_DB}],
        "station": [],
    }
    return radio_app(tmp_path, raw, [], clock)


def placed_at(session: ReceiverSession, gain_db: float) -> Place | None:
    """The waterfall's place now, once it is at ``gain_db``."""
    place = session.place
    return place if place is not None and place.gain_db == gain_db else None


def answer(r: Running, path: str) -> dict[str, Any]:
    """What ``GET path`` answers, which must be a JSON object."""
    status, out = r.call("GET", path)
    assert status == 200 and isinstance(out, dict), out
    return out


def test_the_receivers_view_and_the_events_say_each_step(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_RTL_CLIPS_ABOVE_DB", "0")
    a_v4("SIM00001")
    walk = steps_down(capped(SW))
    clock = FakeClock(now=time.time())
    r = on_shortwave(tmp_path, clock)
    try:
        assert r.call("POST", "/api/v1/receivers/a/monitor", {"on": True})[0] == 200
        dev = wait_for(lambda: sdr.find_device("SIM00001"))
        assert dev is not None
        wait_for(ticking(clock, lambda: dev.gain_now()[0] == walk[2], step=0.5), 60)
        (rx,) = answer(r, "/api/v1/receivers")["devices"]
        assert (rx["gain_in_use_db"], rx["gain_lowered"]) == (walk[2], True)
        assert rx["gain_capped"] == GAIN_LOWERED
        events = answer(r, "/api/v1/radio/events?hours=1")
        every = [e for b in events["bands"] for e in b["events"]] + events["elsewhere"]
        lowered = [e for e in every if e["kind"] == "gain_lowered"]
        assert [(e["receiver"], e["gain_db"]) for e in lowered] == [("a", walk[1]), ("a", walk[2])]
        assert all(e["lo_hz"] < SW < e["hi_hz"] for e in lowered)
    finally:
        r.call("POST", "/api/v1/receivers/a/monitor", {"on": False})
        r.close()


def test_the_listen_view_and_the_waterfall_take_the_lowered_gain(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_RTL_CLIPS_ABOVE_DB", "0")
    a_v4("SIM00001")
    walk = steps_down(capped(SW))
    clock = FakeClock(now=time.time())
    r = on_shortwave(tmp_path, clock)
    try:
        status, st = r.call("POST", "/api/v1/radio/hand/a", {"mhz": 9.5, "mode": "am"})
        assert status == 200 and st["gain_db"] == walk[0], st
        dev = wait_for(lambda: sdr.find_device("SIM00001"))
        assert dev is not None and dev.session is not None
        session = dev.session
        wait_for(ticking(clock, lambda: dev.gain_now()[0] == walk[1], step=0.5), 60)
        assert answer(r, "/api/v1/radio/hand/a")["gain_db"] == walk[1]
        # The step is a new place on the waterfall, at the gain it runs at from then on.
        place = wait_for(ticking(clock, lambda: placed_at(session, walk[1]), step=0.5), 30)
        assert answer(r, "/api/v1/receivers/a/waterfall")["moved_at"] == round(place.since, 3)
    finally:
        r.call("DELETE", "/api/v1/radio/hand/a")
        r.close()


def test_a_station_added_from_a_stepped_down_receiver_saves_no_gain(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The step is the open dongle's, never the receiver's: a station added from the hand tuner
    while it is stepped down leaves the receiver's gain below 30 MHz as it was (none given)."""
    monkeypatch.setenv("FAKE_RTL_CLIPS_ABOVE_DB", "0")
    a_v4("SIM00001")
    walk = steps_down(capped(SW))
    clock = FakeClock(now=time.time())
    r = on_shortwave(tmp_path, clock)
    try:
        assert r.call("POST", "/api/v1/radio/hand/a", {"mhz": 9.5, "mode": "am"})[0] == 200
        dev = wait_for(lambda: sdr.find_device("SIM00001"))
        assert dev is not None
        wait_for(ticking(clock, lambda: dev.gain_now()[0] == walk[1], step=0.5), 60)
        keep = {"name": "Shortwave", "language": "fr-FR", "retune": True}
        status, out = r.call("POST", "/api/v1/radio/hand/a/station", keep)
        assert status == 200, out
        (kept,) = r.app.config.devices
        assert (kept.hf_gain_db, kept.gain_db) == (None, OWN_DB)
        assert "the gain this was heard at" not in str(out)
    finally:
        r.call("DELETE", "/api/v1/radio/hand/a")
        r.close()


def test_a_station_added_from_the_hand_tuner_saves_the_gain_the_person_gave(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
) -> None:
    a_v4("SIM00001")
    r = on_shortwave(tmp_path, FakeClock(now=time.time()))
    try:
        tuned = {"mhz": 9.5, "mode": "am", "gain_db": 12.5}
        assert r.call("POST", "/api/v1/radio/hand/a", tuned)[0] == 200
        keep = {"name": "Shortwave", "language": "fr-FR", "retune": True}
        assert r.call("POST", "/api/v1/radio/hand/a/station", keep)[0] == 200
        (kept,) = r.app.config.devices
        assert (kept.hf_gain_db, kept.gain_db) == (12.5, OWN_DB)
    finally:
        r.call("DELETE", "/api/v1/radio/hand/a")
        r.close()


def test_a_step_on_a_kind_not_given_isnt_told_to_a_token_below_admin(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
) -> None:
    r = on_shortwave(tmp_path, FakeClock(now=time.time()))
    try:
        control, every = token(r, "control"), token(r, "control", all_kept=True)
        # A window centred on ship radio (utility), which a control token isn't given.
        r.app.history.lowered(RtlSdrDevice(SdrDevice("a", "SIM00001", 8_500_000, OWN_DB)), 7.7)

        def steps(who: str) -> int:
            view = call(r, "GET", "/radio/events?hours=1", who)[1]
            told = [e for b in view["bands"] for e in b["events"]] + view["elsewhere"]
            return sum(e["kind"] == "gain_lowered" for e in told)

        assert (steps(control), steps(every)) == (0, 1)
    finally:
        r.close()
