# SPDX-License-Identifier: Apache-2.0
"""Marks (radio/marks.py): places where a detector saw something, kept across looks; when one
is steady, a ghost or quiet now; what may be written, by class."""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from tests.fake_world import World
from wavescribe.config import SdrDevice
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import marks as mk
from wavescribe.radio.bandplan import device_gain
from wavescribe.radio.ladder import Shape, Sound
from wavescribe.radio.marks import (
    AM,
    BACK,
    GHOST,
    NARROW,
    NEW,
    QUIET,
    STEADY,
    WIDE,
    Change,
    Look,
    Marks,
    snapped,
)
from wavescribe.radio.receiver import ReceiverSession

MHZ = 1_000_000
FM = 92.4 * MHZ
WINDOW = (91.0 * MHZ, 93.4 * MHZ)


def noted(marks: Marks, freq: float = FM, t: float = 0.0, snr: float = 30.0) -> list[Change]:
    return marks.seen("a", "noted", freq, 180_000, snr, t, None, 0)


def look(marks: Marks, t: float, *wide: float, deaf: bool = False) -> list[Change]:
    return marks.look(Look("a", *WINDOW, t, tuple((f, 180_000.0) for f in wide), deaf))


def talk(marks: Marks, freq: float, t: float, length: float = 2.0, track: int = 1) -> None:
    marks.seen("b", "start", freq, 3_000, 20.0, t, None, track)
    marks.seen("b", "end", freq, 3_000, 20.0, t, t + length, track)


def test_a_station_is_a_new_mark_at_its_channel_and_the_same_mark_after() -> None:
    marks = Marks("cept")
    (change,) = noted(marks, FM + 2_100)  # measured a little off its 100 kHz raster
    m = marks.marks[change.mark]
    assert change.what == NEW and m.freq_hz == 92_400_000 and m.kind == WIDE
    assert (m.privacy, m.band, m.state, m.new) == ("broadcast", "fm", "here", True)
    assert noted(marks, FM - 3_000, t=1.0) == [] and len(marks.marks) == 1


def test_a_weak_station_measured_off_its_raster_stays_one_mark_and_is_never_a_ghost() -> None:
    """As on air: a weak station shows only its middle (40 kHz) and is measured 10 to 20 kHz
    off its raster, a little differently at each look. Its mark is at the raster; every
    sighting of it is that mark, never a new one, and it never turns into a ghost."""
    marks = Marks("cept")
    weak = [(FM - 16_000, 40_000.0), (FM - 12_000, 40_000.0), (FM - 19_000, 40_000.0)]
    (change,) = marks.seen("a", "noted", weak[0][0], weak[0][1], 16.0, 0.0, None, 0)
    m = marks.marks[change.mark]
    assert m.freq_hz == 92_400_000
    for k in range(12):  # three minutes of looks
        f, w = weak[k % 3]
        marks.look(Look("a", *WINDOW, 15.0 * (k + 1), ((f, w),)))
        marks.seen("a", "noted", f, w, 16.0, 15.0 * (k + 1) + 1, None, 0)
    assert list(marks.marks) == [m.id]
    assert (m.state, m.seen_looks, m.missed_looks) == ("here", 12, 0)
    # Seen first by a look (before this run's marks), the same.
    fresh = Marks("cept")
    for k in range(6):
        f, w = weak[k % 3]
        fresh.look(Look("a", *WINDOW, 15.0 * k, ((f, w),)))
    assert len(fresh.marks) == 1 and next(iter(fresh.marks.values())).missed_looks == 0


def test_a_channel_measured_off_its_centre_stays_one_mark() -> None:
    """A narrow channel measured up to a quarter channel off its centre (dongle and handset
    each a little off) is the channel's one mark."""
    marks = Marks("cept")
    for k, off in enumerate((0, 2_500, -2_800, 3_000)):
        marks.seen("b", "short", 446_006_250 + off, 6_000, 20.0, 10.0 * k, 10.0 * k + 1, k)
    assert [m.freq_hz for m in marks.marks.values()] == [446_006_250]


@pytest.mark.parametrize(
    ("measured", "place"),
    [
        (446_031_900, 446_031_250),  # within a quarter channel of PMR446 channel 3
        (446_040_000, 446_040_000),  # between two channels: the nearest kHz
        (433_920_400, 433_920_000),  # a scanning step is no channel: the nearest kHz
        (121_508_000, 121_508_333),  # airband's 8.33 kHz channels
        (300_123_456, 300_123_000),  # no plan lists it
    ],
)
def test_a_marks_place(measured: int, place: int) -> None:
    from wavescribe.radio import bandplan

    assert snapped(measured, bandplan.lookup(measured, "cept"), NARROW) == place


def test_sightings_within_two_khz_are_one_mark_and_further_another() -> None:
    marks = Marks("cept")
    talk(marks, 300_100_000, 0.0)
    talk(marks, 300_101_500, 10.0, track=2)
    talk(marks, 300_104_000, 20.0, track=3)
    assert sorted(m.freq_hz for m in marks.marks.values()) == [300_100_000, 300_104_000]


def test_a_station_gone_is_a_ghost_after_three_looks_over_thirty_seconds() -> None:
    marks = Marks("cept")
    noted(marks)
    for t in (15, 30, 45):
        look(marks, t, FM)
    assert look(marks, 60) == [] and look(marks, 75) == []  # two looks missed
    (ghost,) = look(marks, 90)  # the third, 30 s after the first
    assert ghost.what == GHOST and marks.marks[ghost.mark].state == "ghost"
    m = marks.marks[ghost.mark]
    assert (m.seen_looks, m.missed_looks) == (3, 3)
    (back,) = look(marks, 105, FM)
    assert back.what == BACK and m.state == "here"


def test_three_quick_looks_are_not_enough() -> None:
    marks = Marks("cept")
    noted(marks)
    assert [c.what for t in (5, 10, 15, 20, 25, 30) for c in look(marks, t)] == []
    assert [c.what for c in look(marks, 35)] == [GHOST]  # 30 s after the first miss


def test_a_deaf_window_never_makes_a_ghost() -> None:
    marks = Marks("cept")
    noted(marks)
    for t in range(15, 300, 15):
        assert look(marks, t, deaf=True) == []
    (m,) = marks.marks.values()
    assert (m.missed_looks, m.state) == (0, "here")


def test_a_weak_station_never_becomes_a_ghost() -> None:
    marks = Marks("cept")
    noted(marks, snr=3.0)
    assert [c for t in range(15, 300, 15) for c in look(marks, t)] == []
    (m,) = marks.marks.values()
    assert m.missed_looks == 19 and m.state == "seen"


def test_only_a_window_that_holds_the_whole_station_judges_it() -> None:
    marks = Marks("cept")
    noted(marks, 93.38 * MHZ)  # half of it beyond the window's top
    assert [c for t in range(15, 120, 15) for c in look(marks, t)] == []


def test_a_walkie_talkie_channel_is_quiet_now_never_a_ghost() -> None:
    marks = Marks("cept")
    marks.seen("b", "start", 446_031_300, 3_000, 15.0, 10.0, None, 7)
    (m,) = marks.marks.values()
    assert (m.kind, m.privacy, m.state, m.freq_hz) == (NARROW, "private", "active", 446_031_250)
    assert marks.seen("b", "end", 446_031_300, 3_000, 15.0, 10.0, 13.0, 7) == [Change(QUIET, m.id)]
    assert (m.state, m.last_active) == ("quiet", 13.0)
    look_there = Look("b", 445 * MHZ, 447 * MHZ, 100.0, (), False)
    assert all(marks.look(look_there) == [] for _ in range(10)) and m.state == "quiet"


def test_a_carrier_in_an_am_band_and_one_absorbed_into_a_wide_signal() -> None:
    marks = Marks("cept")
    marks.seen("c", "short", 120_500_200, 1_000, 20.0, 5.0, 5.3, 1)
    (m,) = marks.marks.values()
    assert (m.kind, m.privacy, m.freq_hz) == (AM, "utility", 120_500_000)
    marks.seen("a", "start", FM + 50_000, 3_000, 9.0, 8.0, None, 2)
    marks.seen("a", "absorbed", FM + 50_000, 3_000, 9.0, 8.0, None, 2)
    assert list(marks.marks) == [m.id]


def test_steady_after_looks_ten_minutes_apart_or_known_from_the_catalogue() -> None:
    marks = Marks("cept")
    noted(marks)
    changes = [c.what for t in range(0, 600, 60) for c in look(marks, t, FM)]
    assert changes == []
    assert [c.what for c in look(marks, 600, FM)] == [STEADY]
    known = Marks("cept", known=[92_400_000])
    assert noted(known) == []  # not new here
    (m,) = known.marks.values()
    assert m.steady and not m.new


def test_what_may_be_written_follows_each_classs_text() -> None:
    marks = Marks("cept")
    noted(marks, t=0.0)
    talk(marks, 446_031_250, 0.0)  # private: nothing kept by default
    marks.seen("c", "short", 120_500_000, 1_000, 20.0, 0.0, 0.3, 5)  # utility: three days
    kinds = lambda now: sorted(r["kind"] for r in marks.rows(now))  # noqa: E731
    assert kinds(3600.0) == [AM, WIDE]
    assert kinds(4 * mk.DAY_S) == [WIDE]
    assert [r["kind"] for r in marks.rows(0.0, {"private": 1.0})] == [NARROW]


def test_marks_read_back_are_seen_before_never_new_nor_quiet_now() -> None:
    marks = Marks("cept")
    noted(marks)
    marks.seen("c", "short", 120_500_000, 1_000, 20.0, 1.0, 1.3, 5)
    marks.describe(1, shape=Shape("wide_fm", 160_000, True, 1.0, 1, 3.0), name="VALLEY")
    again = Marks.restore(marks.rows(10.0), region="cept")
    wide, carrier = again.marks.values()
    assert (wide.new, wide.state, wide.name, wide.looks_like, wide.rung) == (
        False,
        "seen",
        "VALLEY",
        "wide_fm",
        4,
    )
    assert carrier.state == "seen" and carrier.last_active == 1.3
    assert [c.what for c in noted(again, t=20.0)] == [] and wide.state == "here"
    talk(again, 446_031_250, 30.0)
    assert max(again.marks) == 3  # ids go on from those read back


def test_dismissed_marks_are_left_out_and_rungs_attach() -> None:
    marks = Marks("cept")
    noted(marks)
    talk(marks, 446_031_250, 0.0)
    marks.dismiss(1)
    assert [m.freq_hz for m in marks.between(400 * MHZ, 500 * MHZ)] == [446_031_250]
    assert marks.between(0, 1e12) == [marks.marks[2]]
    assert len(marks.between(0, 1e12, dismissed=True)) == 2
    marks.describe(2, shape=Shape("narrow_fm", 5_000, False, 0.2, 3, None), sound=Sound("speech"))
    assert (marks.marks[2].looks_like, marks.marks[2].rung) == ("narrow_fm", 3)


def test_a_transmission_taken_back_on_a_mark_seen_before_leaves_it_not_talking() -> None:
    """The detector takes a transmission back (``absorbed``: it was a wide signal's). On a mark
    it made, the mark goes; on one seen before, the mark stays, quiet, not talking until the
    end of the run, and a landing has nothing left to end."""
    marks = Marks("cept")
    talk(marks, 446_006_250, 0.0)
    marks.seen("b", "start", 446_006_250, 3_000, 20.0, 10.0, None, 2)
    (m,) = marks.marks.values()
    assert m.state == "active"
    marks.seen("b", "absorbed", 446_006_250, 3_000, 20.0, 10.0, None, 2)
    assert list(marks.marks) == [m.id] and m.state == "quiet"
    assert marks.landed("b", 20.0) == []


def test_memory_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mk, "MARKS_MAX", 5)
    marks = Marks("cept")
    noted(marks)
    for i in range(8):
        talk(marks, 300_000_000 + i * 10_000, float(i), track=i + 1)
    assert len(marks.marks) == 5 and 1 in marks.marks  # the station, held now, stays
    assert min(m.last_seen for m in marks.marks.values() if m.kind == NARROW) == 4.0 + 2.0


class Dongle:
    def __init__(self, center_hz: int) -> None:
        self.config = SdrDevice("a", "SIM00001", center_hz, 20.0)
        self.load = 0.0

    def gain_now(self) -> tuple[float, str | None]:
        return device_gain(self.config)  # never stepped down


def test_through_a_session_a_station_is_marked_within_a_second_and_looked_at() -> None:
    """A broadcast FM window: the station is marked at once, and not New (on the air when the
    window landed); a voice on a narrow carrier in the band is no mark at all, only, while it
    stays, one of the steady carriers counted."""
    station = {"kind": "wfm", "mhz": 92.4, "level": 0.1}
    talking = {"kind": "nfm", "mhz": 92.0571, "voice": 3, "level": 0.01}
    sky = {"transmitters": [station, talking]}
    tuned = World(sky).tune(92_000_000, 2_400_000)
    session = ReceiverSession(Dongle(92_000_000), region="cept", look_s=5.0)  # type: ignore[arg-type]
    marks, looks, when, landed = Marks("cept"), [], {}, []
    session.on_seen = marks.take
    session.on_look = lambda lk: (looks.append(lk), marks.look(lk))
    session.on_land = lambda r, t, lo, hi: (landed.append((t, lo, hi)), marks.landed(r, t, lo, hi))
    for i in range(round(12.0 / 0.256)):
        now = 1000.0 + 0.256 * (i + 1)
        session._feed(iq_from_u8(tuned.u8()), now, i == 0)
        for k in marks.marks:
            when.setdefault(k, now)
    (wide,) = marks.marks.values()
    assert wide.kind == WIDE and wide.freq_hz == 92_400_000 and when[wide.id] - 1000.0 <= 1.2
    assert wide.new and not wide.appeared  # never found here; on the air when the window landed
    assert session.status()["lines_known"] == 1
    assert looks[0].t - 1000.0 < 2.0
    assert [round(b.t - a.t) for a, b in itertools.pairwise(looks)] == [5, 5]
    assert looks[0].lo_hz == 92_000_000 - 1_140_000 and looks[0].wide
    assert wide.seen_looks == 3 and wide.state == "here"
    assert landed == [(1000.0, 92_000_000 - 1_140_000, 92_000_000 + 1_140_000)]


def test_new_is_never_found_before_and_appeared_needs_five_minutes_of_looking() -> None:
    """Every mark first found is New. In a window no mark was known in, what is first noted
    before its place has had ``SETTLE_S`` of looking (settled looks that aren't deaf; time away
    doesn't count) may have been on the air all along: it didn't appear while watched. After
    that it did. A window holding marks read back from the store has had its time; marks read
    back are never New."""
    w1, w2, w3 = (91.0 * MHZ, 93.4 * MHZ), (100.0 * MHZ, 102.4 * MHZ), (103.0 * MHZ, 105.4 * MHZ)
    marks = Marks("cept")

    def looks(window: tuple[float, float], t0: int, t1: int, deaf: bool = False) -> None:
        for t in range(t0, t1 + 1, 5):
            marks.look(Look("a", *window, float(t), (), deaf))

    marks.landed("a", 0.0, *w1)
    noted(marks, 92.4 * MHZ, t=1.0)  # before the first look
    looks(w1, 10, 210)  # 200 s
    noted(marks, 92.0 * MHZ, t=211.0)
    marks.landed("a", 212.0, *w2)
    looks(w2, 220, 620)  # 400 s here, none in w1
    noted(marks, 101.0 * MHZ, t=621.0)
    marks.landed("a", 622.0, *w1)
    looks(w1, 630, 720)  # 290 s in w1 in all
    noted(marks, 91.6 * MHZ, t=721.0)
    looks(w1, 725, 735)  # 305 s
    noted(marks, 93.0 * MHZ, t=736.0)
    marks.landed("a", 740.0, *w3)
    looks(w3, 745, 1145, deaf=True)  # deaf: no looking time
    noted(marks, 104.0 * MHZ, t=1146.0)
    looks(w3, 1150, 1250)  # 100 s; then off the air for an hour and back to the same window
    marks.landed("a", 4850.0, *w3)
    looks(w3, 4855, 4955)  # 100 s, 200 s in all
    noted(marks, 104.4 * MHZ, t=4956.0)
    assert all(m.new for m in marks.marks.values())
    appeared = {m.freq_hz / MHZ: m.appeared for m in marks.marks.values()}
    assert appeared == {
        92.4: False,
        92.0: False,
        101.0: True,
        91.6: False,
        93.0: True,
        104.0: False,
        104.4: False,
    }
    again = Marks.restore(marks.rows(5000.0), region="cept")
    assert not any(m.new or m.appeared for m in again.marks.values())
    again.landed("a", 5100.0, *w1)  # holds marks read back: has had its time
    again.seen("a", "noted", 92.8 * MHZ, 180_000, 30.0, 5101.0, None, 0)
    again.landed("b", 5100.0, 106.0 * MHZ, 108.0 * MHZ)  # holds none
    again.seen("b", "noted", 107.0 * MHZ, 180_000, 30.0, 5101.0, None, 0)
    fresh = {
        m.freq_hz / MHZ: (m.new, m.appeared) for m in again.marks.values() if m.first_seen > 5100
    }
    assert fresh == {92.8: (True, True), 107.0: (True, False)}


def test_the_time_about_a_deaf_look_is_not_looking_time() -> None:
    """Looking time is the time between two looks that both heard: a deaf look ends it, and
    the next look that hears starts it again, since the receiver may have been deaf till
    then."""
    marks = Marks("cept")
    window = (91.0 * MHZ, 93.4 * MHZ)
    marks.landed("a", 0.0, *window)
    for t in range(10, 261, 5):  # 250 s
        marks.look(Look("a", *window, float(t)))
    marks.look(Look("a", *window, 600.0, deaf=True))
    marks.look(Look("a", *window, 900.0))  # hears again, after 300 s it may have been deaf
    marks.look(Look("a", *window, 945.0))  # 295 s in all
    noted(marks, 92.4 * MHZ, t=946.0)
    marks.look(Look("a", *window, 950.0))  # 300 s
    noted(marks, 92.0 * MHZ, t=951.0)
    assert {m.freq_hz / MHZ: m.appeared for m in marks.marks.values()} == {92.4: False, 92.0: True}


def test_a_wide_signal_where_only_narrow_channels_are_is_never_a_mark() -> None:
    """Airband, marine and PMR446 have only narrow channels (``Band.only``): a wide shape
    there is a strong station's image or the receiver overloading, not an aircraft or a boat.
    Noted or held in a look, it is no mark; a narrow one there is marked as always."""
    marks = Marks("cept")
    window = (126.0 * MHZ, 128.4 * MHZ)
    marks.seen("a", "noted", 127.2 * MHZ, 180_000, 25.0, 0.0, None, 0)
    marks.look(Look("a", *window, 5.0, ((127.2 * MHZ, 180_000.0),)))
    marks.seen("a", "noted", 156.8 * MHZ, 60_000, 25.0, 6.0, None, 0)  # marine
    marks.seen("a", "noted", 446.1 * MHZ, 60_000, 25.0, 7.0, None, 0)  # PMR446
    assert marks.marks == {}
    talk(marks, 127.2 * MHZ, 8.0)
    assert [m.kind for m in marks.marks.values()] == [AM]


def test_the_page_counts_the_wide_signals_out_of_place_in_each_receivers_latest_look() -> None:
    from types import SimpleNamespace

    from wavescribe.radio.marking import MarkKeeper

    keeper = MarkKeeper(SimpleNamespace(store=None), "cept")  # type: ignore[arg-type]
    session = SimpleNamespace(
        status=lambda: {"lines_known": 1, "deaf": None}, settling=False, place=None
    )
    window = (135.8 * MHZ, 138.2 * MHZ)  # airband ends at 137 MHz
    keeper._windows = lambda: {"a": (*window, session)}  # type: ignore[method-assign]
    keeper._catalogue = lambda: {}  # type: ignore[method-assign]
    held = ((136.5 * MHZ, 180_000.0), (137.6 * MHZ, 180_000.0))
    keeper._look(Look("a", *window, 5.0, held))
    got = keeper.view(*window)
    assert (got["steady_ignored"], got["wide_ignored"]) == (1, 1)
    assert [m["freq_hz"] for m in got["marks"]] == [137_600_000]  # in place: a mark
    assert keeper.view(136.6 * MHZ, 138.2 * MHZ)["wide_ignored"] == 0  # not in view
    keeper.marks.let_go = 4  # marks let go at the cap this run: the page is told
    assert keeper.view(*window)["let_go"] == 4
    keeper._look(Look("a", *window, 10.0, held, deaf=True))
    assert keeper.view(*window)["wide_ignored"] == 0  # a deaf look says nothing


def landings(sky: dict, legs: list[tuple[int, float]]) -> tuple[list, list[float]]:
    """A session fed ``sky`` window by window (centre Hz, seconds) in 32 ms blocks: what it
    saw, each with when it said so, and when it landed."""
    world, dongle = World(sky), Dongle(legs[0][0])
    session = ReceiverSession(dongle, region="cept", look_s=5.0)  # type: ignore[arg-type]
    seen: list = []
    lands: list[float] = []
    now = 1000.0
    session.on_seen = lambda r, s: seen.append((s, now))
    session.on_land = lambda r, t, lo, hi: lands.append(t)
    for center, seconds in legs:
        dongle.config = SdrDevice("a", "SIM00001", center, 20.0)
        tuned = world.tune(center, 2_400_000)
        first = True
        for _ in range(round(seconds / 0.256)):
            for piece in np.array_split(iq_from_u8(tuned.u8()), 8):
                now += 0.032
                session._feed(piece, now, first)
                first = False
    return seen, lands


def test_a_weak_station_on_the_air_when_the_window_lands_is_noted_as_soon_as_any() -> None:
    """A weak station shows only its middle, so the floor the window lands on has a hump
    there too narrow for a wide signal: in a band whose plan has only wide signals that hump
    is put back to the window's level, and the station is noted within 1.2 s, as when it
    comes on after landing, and again each time the receiver comes back. An empty band,
    landed on again and again with the dongle's own untruths, gives nothing; and in airband,
    where a carrier is the signal, one keyed before the window landed is still no
    transmission starting."""
    weak = {"kind": "wfm", "mhz": 92.5, "voice": 2, "level": 0.004}  # 9 dB as the detector has it
    seen, lands = landings(
        {"transmitters": [weak]}, [(92_000_000, 6.0), (96_000_000, 6.0), (92_000_000, 6.0)]
    )
    noted = [now for s, now in seen if s.kind == "noted"]
    assert len(noted) == 2 and noted[0] - lands[0] <= 1.2 and noted[1] - lands[2] <= 1.2
    untruths = {"dc": 0.05, "rolloff_db": 6, "ppm": 30, "noise": 0.012, "transmitters": []}
    seen, _ = landings(untruths, [(92_000_000 + k % 3 * 2_000_000, 4.0) for k in range(9)])
    assert seen == []
    keyed = {"kind": "line", "mhz": 127.3, "level": 0.006}
    assert landings({"transmitters": [keyed]}, [(127_000_000, 6.0)])[0] == []


def test_through_a_session_a_narrow_signal_in_a_digital_multiplex_band_is_no_mark() -> None:
    """DAB has only wide blocks (``Band.only``): a narrow carrier there is no digital mark;
    while it stays it is one of the steady carriers counted."""
    talking = {"kind": "nfm", "mhz": 202.3571, "voice": 3, "level": 0.01}
    tuned = World({"transmitters": [talking]}).tune(202_000_000, 2_400_000)
    session = ReceiverSession(Dongle(202_000_000), region="cept", look_s=5.0)  # type: ignore[arg-type]
    marks = Marks("cept")
    session.on_seen = marks.take
    session.on_look = marks.look
    for i in range(round(12.0 / 0.256)):
        session._feed(iq_from_u8(tuned.u8()), 1000.0 + 0.256 * (i + 1), i == 0)
    assert marks.marks == {} and session.status()["lines_known"] == 1


def test_a_receiver_that_lands_elsewhere_lets_go_of_what_it_held() -> None:
    marks = Marks("cept")
    noted(marks)
    marks.seen("a", "start", 92_057_000, 3_000, 12.0, 5.0, None, 4)
    noted_by_b = marks.seen("b", "noted", FM, 180_000, 30.0, 6.0, None, 0)
    assert noted_by_b == []
    wide, talking = marks.marks.values()
    assert marks.landed("a", 9.0) == [Change(QUIET, talking.id)]
    assert (talking.state, talking.last_active) == ("quiet", 9.0)
    assert wide.held_by == {"b"} and wide.state == "here"
    marks.landed("b", 10.0)
    assert wide.state == "seen"


def test_an_ignored_mark_stays_is_kept_and_takes_its_shape() -> None:
    marks = Marks("cept")
    marks.seen("a", "short", 145.5 * MHZ, 9_000, 20.0, 8.0, 8.2, 1)  # amateur, kept for good
    [m] = marks.marks.values()
    assert marks.ignore(m.id) and m.ignored and not marks.ignore(999_999)
    shape = Shape("narrow_fm", 9_000.0, False, 0.4, 2, None)
    assert marks.shaped(145.5003 * MHZ, 9_000.0, False, shape) == m.id
    assert (m.looks_like, m.shape) == ("narrow_fm", shape)
    assert marks.shaped(150.0 * MHZ, 9_000.0, False, shape) is None  # no mark there
    back = Marks.restore(marks.rows(10.0), region="cept").marks[m.id]
    assert back.ignored and back.looks_like == "narrow_fm" and back.shape is None
    assert marks.ignore(m.id, False) and not m.ignored
