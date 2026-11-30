# SPDX-License-Identifier: Apache-2.0
"""What a sweep finds, as marks (radio/marks.py ``Marks.swept``, radio/scan.py
``wide_signals``): each find one sighting, never a look, so it misses nothing, makes no ghost
and is New only where its place had its looking time."""

from __future__ import annotations

import numpy as np
import pytest

from wavescribe.radio import marks as M
from wavescribe.radio import scan as S
from wavescribe.radio.marks import SETTLE_S, Found, Look, Marks


def only(m: Marks) -> M.Mark:
    [mark] = m.marks.values()
    return mark


def test_a_wide_find_is_a_mark_on_its_raster_seen_once_and_held_by_none() -> None:
    m = Marks("cept")
    m.swept([Found(92_412_000, 150e3, 25.0, True)], 100.0)
    mark = only(m)
    assert (mark.freq_hz, mark.kind, mark.privacy) == (92_400_000, "wide", "broadcast")
    assert (mark.seen_looks, mark.first_look, mark.held_by, mark.new) == (1, 100.0, set(), True)
    assert not mark.appeared  # nobody looked there first
    assert mark.state == "seen"
    m.swept([Found(92_396_000, 150e3, 25.0, True)], 200.0)  # the next sweep: the same mark
    assert (only(m).seen_looks, only(m).last_seen) == (2, 200.0)


def test_a_narrow_find_is_a_short_transmission() -> None:
    m = Marks("cept")
    m.swept([Found(145_500_400, 8e3, 20.0, False)], 50.0)
    mark = only(m)
    assert (mark.freq_hz, mark.kind, mark.state, mark.last_active) == (145_500_000, "narrow",
                                                                       "quiet", 50.0)  # fmt: skip
    assert mark.seen_looks == 0 and mark.new and not mark.appeared


def test_nothing_out_of_its_bands_plan_is_a_mark() -> None:
    m = Marks("cept")
    narrow_in_fm = Found(99_000_000, 8e3, 20.0, False)  # among broadcast FM's wide channels
    wide_in_air = Found(121_000_000, 120e3, 20.0, True)  # among the airband's narrow ones
    m.swept([narrow_in_fm, wide_in_air], 10.0)
    assert m.marks == {}


def test_a_find_is_new_where_nothing_was_found_and_appeared_only_where_looked_at() -> None:
    m = Marks("cept")
    m.landed("a", 0.0, 145.0e6, 146.0e6)
    m.look(Look("a", 145.0e6, 146.0e6, 1.0))
    m.look(Look("a", 145.0e6, 146.0e6, 1.0 + SETTLE_S))
    m.swept([Found(145_500_000, 8e3, 20.0, False), Found(433_500_000, 8e3, 20.0, False)], 400.0)
    assert {k.freq_hz: (k.new, k.appeared) for k in m.marks.values()} == {
        145_500_000: (True, True), 433_500_000: (True, False)}  # fmt: skip
    m.swept([Found(433_500_000, 8e3, 20.0, False)], 500.0)  # found again: not new again
    assert [c.what for c in m.swept([Found(433_500_000, 8e3, 20.0, False)], 600.0)] == ["quiet"]


def test_each_stretch_and_look_says_what_it_brought() -> None:
    """``news``: a stretch swept says what it found new, what is still there, and the wide marks
    in it that it didn't find; a receiver's latest look says the same of its window."""
    m = Marks("cept")
    lo, hi = 88e6, 94e6
    m.swept([Found(89_000_000, 150e3, 25.0, True), Found(92_400_000, 150e3, 25.0, True)], 100.0,
            lo, hi)  # fmt: skip
    at = {k.freq_hz: k.id for k in m.marks.values()}
    [first] = m.news()
    assert (first["by"], first["receiver"], first["lo_hz"], first["hi_hz"]) == ("sweep", None,
                                                                               lo, hi)  # fmt: skip
    assert (first["new"], first["still"], first["not_seen"]) == (
        [at[89_000_000], at[92_400_000]], [], [])  # fmt: skip
    m.swept([Found(92_400_000, 150e3, 25.0, True), Found(93_000_000, 150e3, 25.0, True)], 200.0,
            lo, hi)  # fmt: skip
    at = {k.freq_hz: k.id for k in m.marks.values()}
    second = m.news()[-1]
    assert (second["new"], second["still"], second["not_seen"]) == (
        [at[93_000_000]], [at[92_400_000]], [at[89_000_000]])  # fmt: skip
    m.landed("a", 300.0, 91e6, 94e6)
    m.look(Look("a", 91e6, 94e6, 301.0, ((92_400_000, 150e3),)))
    look = m.news()[-1]
    assert (look["by"], look["receiver"], look["t"]) == ("look", "a", 301.0)
    assert (look["new"], look["back"], look["still"], look["not_seen"]) == (
        [], [], [at[92_400_000]], [at[93_000_000]])  # fmt: skip
    assert len(m.news()) == 3  # the receiver's latest look only, beside each stretch


def test_a_sweep_misses_nothing_and_its_mark_ghosts_only_once_a_detector_measured_it() -> None:
    m = Marks("cept")
    # A detector's mark at 92.4: sweeps that don't find it are no looks at it.
    m.seen("a", "noted", 92.4e6, 150e3, 20.0, 0.0, None, 1)
    for t in (100.0, 200.0, 300.0, 400.0):
        m.swept([Found(98.3e6, 150e3, 30.0, True)], t)
    held = m.marks[1]
    assert (held.missed_looks, held.ghost) == (0, False)
    # The sweep's own mark at 98.3: missed in three looks over 30 s, never a ghost, since its
    # strength is a sweep's ...
    swept = next(k for k in m.marks.values() if k.freq_hz == 98_300_000)
    assert swept.first_snr_db == 0.0 and swept.swept
    for t in (500.0, 520.0, 540.0):
        m.look(Look("b", 97.5e6, 99e6, t))
    assert (swept.missed_looks, swept.ghost) == (3, False)
    # ... until a detector notes it: then it may.
    m.seen("b", "noted", 98.3e6, 150e3, 20.0, 600.0, None, 2)
    assert (swept.first_snr_db, swept.swept) == (20.0, False)
    for t in (610.0, 630.0, 650.0):
        m.look(Look("b", 97.5e6, 99e6, t))
    assert swept.ghost
    m.swept([Found(98.3e6, 150e3, 30.0, True)], 700.0)  # seen again: back
    assert not swept.ghost


def test_sweeps_keep_to_the_marks_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(M, "MARKS_MAX", 5)
    m = Marks("cept")
    m.swept([Found(144_000_000 + k * 25_000, 8e3, 20.0, False) for k in range(8)], 10.0)
    assert len(m.marks) == 5 and m.let_go == 3


def test_private_finds_are_never_written() -> None:
    m = Marks("cept")
    m.swept([Found(145_500_000, 8e3, 20.0, False), Found(446_031_250, 8e3, 20.0, False)], 10.0)
    assert {k.privacy for k in m.marks.values()} == {"amateur", "private"}
    assert [r["freq_hz"] for r in m.rows(20.0)] == [145_500_000]


def sweep_of(lo: float, hi: float, bin_hz: float, *bumps: tuple[float, float, float]) -> S.Sweep:
    """A sweep with a -40 dB floor and bumps (Hz, width in Hz, dB over it), noisy all over, as
    a real one is."""
    f = np.arange(lo, hi, bin_hz)
    db = np.full(len(f), -40.0)
    for c, w, level in bumps:
        db = np.maximum(db, -40 + level * np.exp(-0.5 * ((f - c) / (w / 2.355)) ** 2))
    db += np.random.default_rng(3).normal(0, 1.5, len(f))
    return S.Sweep(int(lo), int(hi), bin_hz, f, db, 1.0)


def test_a_wide_signal_among_narrow_channels_is_seen_whole() -> None:
    sw = sweep_of(118e6, 120e6, 1_000, (119.0e6, 150e3, 26.0), (118.5e6, 11e3, 26.0))
    [wide] = S.wide_signals(sw, "cept")
    assert abs(wide.signal.freq_hz - 119.0e6) < 2_000 and wide.signal.width_hz >= 40_000
    assert wide.signal.privacy == "utility" and wide.signal.band == "airband"
    # find_signals sees it as narrow ones side by side: every one within its reach.
    parts = [s for s in S.find_signals(sw, "cept") if abs(s.freq_hz - 119.0e6) < 200e3]
    assert len(parts) > 1
    assert all(wide.lo_hz <= s.freq_hz <= wide.hi_hz for s in parts)
    assert not wide.lo_hz <= 118.5e6 <= wide.hi_hz  # the narrow one beside it is its own
