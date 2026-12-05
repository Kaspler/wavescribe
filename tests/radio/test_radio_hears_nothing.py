# SPDX-License-Identifier: Apache-2.0
"""A receiver that hears nothing in broadcast FM: said once its settled looks there have held
nothing for ``HEARS_NOTHING_S`` (anywhere people live, FM has stations), cleared by the first
look that holds anything there and by a move, the clock stopped while it is deaf or away; never
said with under 2 MHz of FM in the window, nor in any other band."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import replace
from pathlib import Path

import pytest

from tests.fake_world import World
from tests.support.fakes.clock import FakeClock
from tests.support.radio import (  # noqa: F401 (sky: a fixture)
    A,
    B,
    power,
    radio_app,
    sky,
    stations,
    view,
)
from tests.support.receivers import plug  # noqa: F401 (a fixture)
from tests.support.session import RATE, Dongle
from tests.support.wait import ticking, wait_for
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import holders
from wavescribe.radio import receiver as rc
from wavescribe.radio.marks import Look
from wavescribe.radio.receiver import ReceiverSession
from wavescribe.sources import sdr

LONG = 6.0  # HEARS_NOTHING_S here: looks every second
STATION = {"kind": "wfm", "mhz": 100.4, "level": 0.02}


class Air:
    """A session fed a made-up sky (``transmitters``) from where its dongle is tuned."""

    def __init__(self, mhz: float, transmitters: list[dict]) -> None:
        self.dongle = Dongle(round(mhz * 1e6))
        self.session = ReceiverSession(self.dongle, region="cept", look_s=1.0)  # type: ignore[arg-type]
        self.t, self.first = 1000.0, True
        self.sky(transmitters)

    def sky(self, transmitters: list[dict]) -> None:
        self.tuned = World({"transmitters": transmitters}).tune(self.dongle.config.center_hz, RATE)

    def move(self, mhz: float) -> None:
        self.dongle.config = replace(self.dongle.config, center_hz=round(mhz * 1e6))
        self.first = True

    def run(self, seconds: float) -> dict | None:
        for _ in range(round(seconds / 0.256)):
            self.t += 0.256
            self.session._feed(iq_from_u8(self.tuned.u8()), self.t, self.first)
            self.first = False
        return self.session.status()["hears_nothing"]  # type: ignore[return-value]


@pytest.fixture(autouse=True)
def long(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rc, "HEARS_NOTHING_S", LONG)


def test_an_empty_fm_window_hears_nothing_once_its_looks_held_nothing_long_enough(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=rc.__name__)
    air = Air(100.0, [])
    assert air.run(LONG) is None  # settling, then the first looks: not yet
    said = air.run(2.0)
    assert said is not None and 1000.0 < said["since"] <= air.t - LONG
    assert "receiver_hears_nothing" in caplog.text
    assert air.run(3.0) == said  # since the first empty look, as long as it lasts
    air.sky([STATION])
    assert air.run(2.0) is None  # the first look that holds it


@pytest.mark.parametrize(
    "transmitters",
    [[STATION], [{"kind": "line", "mhz": 100.3, "level": 0.02}]],
    ids=["a station", "a steady carrier"],
)
def test_an_fm_window_that_holds_anything_never_hears_nothing(transmitters: list[dict]) -> None:
    assert Air(100.0, transmitters).run(LONG + 4.0) is None


@pytest.mark.parametrize("mhz", [120.0, 145.0, 200.0, 500.0, 88.0])
def test_never_said_outside_fm_nor_with_under_two_mhz_of_it(mhz: float) -> None:
    """Airband, 2 m, DAB, DVB-T: silence there is normal. At 88.0 MHz the window has 1.64 MHz
    of FM (from 87.5)."""
    assert Air(mhz, []).run(LONG + 4.0) is None


def test_two_mhz_of_fm_is_enough_and_only_that_part_counts() -> None:
    """At 88.5 MHz the window has 2.14 MHz of FM (from 87.5): what is below it doesn't count."""
    air = Air(88.5, [])
    said = air.run(LONG + 4.0)
    assert said is not None and air.session._fm == (87_500_000, 89_640_000)
    s = air.session
    s._heard(Look("a", 87.36e6, 89.64e6, air.t + 1, ((87.3e6, 150e3),), False), [87_350_000])
    assert s.hears_nothing == said  # a station and a carrier, both below FM
    s._heard(Look("a", 87.36e6, 89.64e6, air.t + 2, (), False), [87_350_000, 88_000_000])
    assert s.hears_nothing is None  # a carrier in it


def test_a_move_starts_the_count_again() -> None:
    air = Air(100.0, [])
    assert air.run(LONG + 3.0) is not None
    air.move(101.0)
    assert air.run(1.0) is None  # a new window: nothing said until it has looked long enough
    assert air.run(LONG + 2.0) is not None


def look(t: float, *, deaf: bool = False, wide: tuple = ()) -> Look:
    return Look("a", 98.9e6, 101.1e6, t, wide, deaf)


def test_deaf_looks_stop_the_clock_and_clear_nothing() -> None:
    """Deaf (overloaded) or away (a gap where it is): the time neither counts nor clears."""
    air = Air(100.0, [])
    air.run(1.0)  # landed and settled: no look yet
    s = air.session
    for t in (0.0, 1.0, 2.0, 3.0):  # 3 s of empty looks
        s._heard(look(2000.0 + t), [])
    for t in (4.0, 50.0, 90.0):  # deaf for a long while: not counted
        s._heard(look(2000.0 + t, deaf=True), [])
    for t in (91.0, 92.0):  # 1 s more after the first look back: 4 s in all
        s._heard(look(2000.0 + t), [])
    assert s.hears_nothing is None
    for t in (93.0, 94.0):
        s._heard(look(2000.0 + t), [])
    assert s.hears_nothing == {"since": 2000.0}
    s._heard(look(2095.0, deaf=True), [])
    assert s.hears_nothing == {"since": 2000.0}  # deaf: not cleared either
    s._heard(look(2096.0, wide=((100.4e6, 200e3),)), [])
    assert s.hears_nothing is None


def test_a_gap_where_it_is_stops_the_clock() -> None:
    air = Air(100.0, [])
    air.run(LONG - 1.0)
    first = air.session._empty_since
    assert first is not None and air.session.hears_nothing is None
    air.t += 600.0  # rtl_sdr gone a while, then back at the same place
    air.first = True
    assert air.run(2.5) is None  # settled and looking again: the ten minutes counted nothing
    assert air.session._empty_last is not None  # it has looked since
    said = air.run(LONG)
    assert said == {"since": first}


@pytest.mark.usefixtures("sky")
def test_both_receivers_lists_say_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``GET /api/v1/radio`` and ``GET /api/v1/receivers``, per receiver; with no time
    asked for, at the first empty look."""
    monkeypatch.setattr(rc, "HEARS_NOTHING_S", 0.0)
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": []}))
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        wait_for(lambda: r.app.radio.receivers()[0]["hears_nothing"] is not None, 15)
        _, radio = r.call("GET", "/api/v1/radio")
        _, listed = r.call("GET", "/api/v1/receivers")
        said = radio["receivers"][0]["hears_nothing"]
        assert set(said) == {"since"} and said["since"] > time.time() - 60
        assert [d["hears_nothing"] for d in listed["devices"]] == [said, None]
        assert radio["receivers"][1]["hears_nothing"] is None  # B isn't running
    finally:
        r.close()


def said(r, device_id: str) -> dict | None:
    return next(d for d in r.app.radio.receivers() if d["id"] == device_id)["hears_nothing"]


def hears_nothing(serial: str) -> dict | None:
    """What the receiver's session holds, which the list says (``said``): cheap to read at each
    step of the test's clock. The whole list worked out at each step made a step as slow as the
    machine was busy, so the clock time the session needs raced the wait's real seconds."""
    dev = sdr.find_device(serial)
    session = dev.session if dev is not None else None
    return session.hears_nothing if session is not None else None


def test_a_receiver_sent_to_cover_says_it_once_its_new_window_held_nothing_long_enough(
    plug,  # noqa: F811 (the fixture, imported above)
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server's own move counts like the person's: a receiver it sends into empty FM to
    cover for one that was unplugged (it has no antenna, say) says so once it has looked there
    long enough, and not before. On the app's clock, moved by the test."""
    monkeypatch.setattr(rc, "HEARS_NOTHING_S", 4.0)
    monkeypatch.setattr(rc, "LOOK_S", 1.0)  # looks every second, as above
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": []}))
    usb = {"SIM00001": None, "SIM00002": None}
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(usb))
    clock = FakeClock(now=time.time())
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"], clock)
    try:
        wait_for(ticking(clock, lambda: r.app.running() == {"valley", "hill"}))
        wait_for(ticking(clock, lambda: hears_nothing("SIM00001") is not None), 20)
        assert said(r, "a") is not None  # A, in the same empty FM
        assert said(r, "b") is None  # B is outside FM
        plug("SIM00001", "missing")
        del usb["SIM00001"]
        wait_for(ticking(clock, lambda: view(r, "valley")["written_by"] == "b"), 20)
        moved = clock()
        assert said(r, "b") is None  # it has only just arrived
        wait_for(ticking(clock, lambda: hears_nothing("SIM00002") is not None), 20)
        assert said(r, "b") is not None
        assert clock() - moved >= 4.0 - 1.5  # its clock started at the move
        assert said(r, "b")["since"] >= moved - 1.5
    finally:
        r.close()
