"""An RTL-SDR Blog V4 switches its upconverter in below 28.8 MHz: a window takes in one side of
the switch. Nothing asks for a window across it: not a sweep, a walk, a place for a station, a
hand tune, a hand scan or a move. The 10 m amateur band (28.0 to 29.5 MHz) crosses it."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import numpy as np
import pytest

from wavescribe.radio import bandplan, plan, walk
from wavescribe.radio import scan as S
from wavescribe.radio.bandplan import HF_SWITCH_HZ, V4, centre_off, one_path
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.cover import feasible
from wavescribe.radio.writer import Kept, Receiver, covers
from wavescribe.sources import sdr

FAKE = Path(__file__).parents[1] / "fake_rtl_power.py"
TEN_M = (28_000_000, 29_700_000)
SPAN = walk.span_hz(2_400_000)


def across(c: float, span: float) -> bool:
    return not one_path(HF_SWITCH_HZ, c - span / 2, c + span / 2)


def test_a_range_is_split_at_the_switch_only_for_a_receiver_with_an_upconverter() -> None:
    assert V4.switch_hz == HF_SWITCH_HZ and bandplan.R82XX.switch_hz is None
    assert V4.split(*TEN_M) == [(28_000_000, HF_SWITCH_HZ), (HF_SWITCH_HZ, 29_700_000)]
    assert V4.split(88e6, 108e6) == [(88_000_000, 108_000_000)]
    assert bandplan.R82XX.split(*TEN_M) == [TEN_M]
    # Clear of the centre's spike, below the frequency; above it where below is the other side.
    assert centre_off(28_500_000, 250_000, HF_SWITCH_HZ) == 28_250_000
    assert centre_off(28_900_000, 250_000, HF_SWITCH_HZ) == 29_150_000
    assert centre_off(28_900_000, 250_000, None) == 28_650_000


def test_a_walk_over_10_m_has_no_window_across_the_switch() -> None:
    cs = walk.windows(*TEN_M, SPAN)
    assert cs and not any(across(c, SPAN) for c in cs)
    assert min(cs) - SPAN / 2 <= TEN_M[0] and max(cs) + SPAN / 2 >= TEN_M[1]  # all of it
    ws = walk.at_places([28_700_000, 28_900_000], SPAN)
    assert len(ws) == 2 and not any(across(w.center_hz, SPAN) for w in ws)
    assert all(
        w.center_hz - SPAN / 2 <= f <= w.center_hz + SPAN / 2
        for w, f in zip(ws, (28_700_000, 28_900_000), strict=True)
    )


def test_a_channel_is_held_only_from_a_centre_on_its_side_of_the_switch() -> None:
    k = Kept("ten", (28_900_000,), mode="am", privacy="amateur")
    below = Receiver("x", 28_500_000, tunes=V4.ranges, switch_hz=HF_SWITCH_HZ)
    plain = Receiver("y", 28_500_000, tunes=V4.ranges)
    assert not covers(below, k) and covers(plain, k)
    parts = feasible(k, below)
    assert parts and all(a >= HF_SWITCH_HZ for a, _ in parts)
    whole = Kept("both", (28_700_000, 28_900_000), mode="am", whole=True, privacy="amateur")
    assert feasible(whole, below) == [] and feasible(whole, plain)


@pytest.fixture
def fake_power(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exe = tmp_path / "rtl_power"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    starts = tmp_path / "starts.txt"
    monkeypatch.setenv("FAKE_POWER_STARTS", str(starts))
    monkeypatch.setenv("FAKE_RTL_TUNERS", "000001=Rafael Micro R828D")  # a V4, on every open
    monkeypatch.setenv("FAKE_RTL_V4", "000001")
    monkeypatch.setattr(sdr, "list_dongles", list)  # none on this machine's USB: -d 000001
    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner("000001", said)  # as librtlsdr says it, opening a V4
    return exe


def test_a_sweep_of_10_m_is_one_run_on_each_side_of_the_switch(
    fake_power: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "28.5:4:20,29.2:4:20")
    seen: list[tuple[int, int]] = []
    sw = S.sweep(
        "000001",
        *TEN_M,
        bin_hz=5_000,
        command=str(fake_power),
        fill_centres=False,
        on_progress=lambda d, t: seen.append((d, t)),
    )
    ranges = [
        line.split()[line.split().index("-f") + 1]
        for line in (fake_power.parent / "starts.txt").read_text().splitlines()
    ]
    assert ranges == ["28000000:28800000:5000", "28800000:29700000:5000"]
    assert (sw.start_hz, sw.stop_hz) == TEN_M and bool(np.all(np.diff(sw.freqs) > 0))
    # The run above the switch begins a hop of its own.
    assert any(sw.freqs[i] >= HF_SWITCH_HZ > sw.freqs[i - 1] for i in sw.hop_starts)
    assert seen[-1][0] == seen[-1][1]
    found = [s.freq_hz for s in S.find_signals(sw, "cept")]
    assert len(found) == 2 and all(
        abs(f - want) <= 5_000 for f, want in zip(found, (28_500_000, 29_200_000), strict=True)
    )


def test_a_sweep_below_24_mhz_is_said_for_a_receiver_without_an_upconverter() -> None:
    with pytest.raises(S.ScanError, match="below 24 MHz needs a receiver that reaches shortwave"):
        S.fit_range(5.9e6, 6.2e6)
    assert S.fit_range(5.9e6, 6.2e6, V4) == (5_900_000, 6_200_000, "")


def test_a_scan_offers_nothing_on_medium_wave_but_does_on_shortwave(
    fake_power: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Medium wave: a receiver's own lines stand far over the floor there, and its learnt spurs
    # don't reach so low yet; a station there is added by hand.
    monkeypatch.setenv("PATH", f"{fake_power.parent}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "0.999:4:30,6.07:4:30")
    held, mw = S.scan("000001", 0.9e6, 1.1e6, "cept", rds=False)
    assert [s.band for s in S.find_signals(held, "cept")] == ["mw"]  # there, not offered
    assert mw == []
    said = (
        "Scans don't offer stations on medium wave yet: go to one by its kHz and press Add as a "
        "station."
    )
    assert said in held.warnings  # and it says so
    held, sw = S.scan("000001", 5.95e6, 6.2e6, "cept", rds=False)
    assert [s.band for s in sw] == ["sw-49m"]
    assert not any("medium wave" in w for w in held.warnings)


def _sweep_49m(*lines: tuple[float, float]) -> S.Sweep:
    """A 49 m sweep at 1 kHz: a flat floor with the lines given, (Hz, dB over the floor)."""
    freqs = np.arange(5_900_000, 6_200_001, 1_000.0)
    db = np.full(len(freqs), -60.0) + np.random.default_rng(1).normal(0, 0.3, len(freqs))
    for hz, over in lines:
        db[round((hz - freqs[0]) / 1_000)] = -60.0 + over
    return S.Sweep(5_900_000, 6_200_000, 1_000.0, freqs, db, 1.0, switch_hz=HF_SWITCH_HZ)


def test_a_shortwave_find_is_a_signal_to_hear_never_a_station() -> None:
    carrier = (6_035_000, 30.0)  # made up
    [bare] = S.find_signals(_sweep_49m(carrier), "cept")
    # Symmetric sidebands 2 and 3 kHz off: a bare carrier has shown them too, so they only
    # put a signal higher in the list, and never make it a station.
    sides = [(carrier[0] + d, 12.0) for d in (-3_000, -2_000, 2_000, 3_000)]
    [sided] = S.find_signals(_sweep_49m(carrier, *sides), "cept")
    said = "A signal at 6035 kHz. Listen to find out whether it carries speech."
    assert (bare.band, bare.listen_first, bare.sidebands, bare.note) == (
        "sw-49m",
        True,
        False,
        said,
    )
    assert (sided.listen_first, sided.sidebands, sided.note) == (True, True, said)
    entries = [{**x.to_dict(), "freq_hz": x.freq_hz + k} for k, x in enumerate((bare, sided))]
    finds = plan.finds_of(entries, "cept")
    assert [f.listen_first for f in finds] == [True, True]
    assert not any(plan.proposable(f) for f in finds)
    # Above shortwave a find stays as it was: no note, proposed as before.
    fm = S.Signal(98_100_000, -30.0, 30.0, 150_000.0, "fm", None, "wfm", "broadcast")
    assert (fm.listen_first, fm.note) == (False, None)


def test_a_wide_raised_block_is_no_station_but_a_carrier_in_it_is() -> None:
    block = _sweep_49m()
    inside = (block.freqs >= 5_950_000) & (block.freqs <= 6_150_000)
    block.db[inside] += 10.0  # 200 kHz raised flat, as a radar's block stands
    carrier = 6_035_000  # made up
    for d, over in ((0, 40.0), (-3_000, 24.0), (-2_000, 24.0), (2_000, 24.0), (3_000, 24.0)):
        block.db[round((carrier + d - 5_900_000) / 1_000)] = -60.0 + over
    found = S.find_signals(block, "cept")
    assert [(s.freq_hz, s.sidebands) for s in found] == [(carrier, True)]


def test_a_station_in_a_crowded_band_still_stands_over_its_floor() -> None:
    # Neighbours every 5 kHz, each 3 kHz wide and 12 dB up, fill 60 % of the 2 to 20 kHz
    # around the station: their level is that stretch's median, and the station only 5 dB
    # over it. Its floor is the noise between them, which it stands 17 dB over.
    crowd = _sweep_49m()
    station = 6_035_000  # made up
    for k in range(-4, 5):
        for d in (-1_000, 0, 1_000):
            if k:
                crowd.db[round((station + 5_000 * k + d - 5_900_000) / 1_000)] = -48.0
    crowd.db[round((station - 5_900_000) / 1_000)] = -43.0
    found = {s.freq_hz for s in S.find_signals(crowd, "cept")}
    assert station in found


def test_shortwave_signals_with_sidebands_come_first_and_say_listen(tmp_path: Path) -> None:
    low, high = (6_015_000, 30.0), (6_065_000, 30.0)  # made up
    sides = [(high[0] + d, 12.0) for d in (-3_000, -2_000, 2_000, 3_000)]
    sw = _sweep_49m(low, high, *sides)
    found = S.find_signals(sw, "cept")
    assert [(s.freq_hz, s.sidebands) for s in found] == [(low[0], False), (high[0], True)]
    heard = Catalog(tmp_path)
    heard.record(found, serial="x", start_hz=5.9e6, stop_hz=6.2e6, sweep=sw, region="cept")
    # The one with something beside its carrier is likelier to carry sound: first.
    assert [e["freq_hz"] for e in heard.entries()] == [high[0], low[0]]
    finds = plan.finds_of(heard.entries(), "cept")
    assert [f.freq_hz for f in finds] == [high[0], low[0]]
    row = finds[1].row()
    assert row["listen_first"] is True
    assert row["note"] == "A signal at 6015 kHz. Listen to find out whether it carries speech."


def test_a_cb_find_is_a_find_as_before_in_every_region() -> None:
    """The signal rule is for medium-wave and shortwave broadcast alone: CB, AM outside CEPT,
    is offered and planned as before shortwave, with no note."""
    freqs = np.arange(26_900_000, 27_500_001, 1_000.0)
    db = np.full(len(freqs), -60.0) + np.random.default_rng(1).normal(0, 0.3, len(freqs))
    channel = 27_185_000  # made up
    db[round((channel - freqs[0]) / 1_000)] = -60.0 + 30.0
    sweep = S.Sweep(26_900_000, 27_500_000, 1_000.0, freqs, db, 1.0)
    for region in ("1", "2", "3", "cept"):
        found = [s for s in S.find_signals(sweep, region) if s.band == "cb"]
        assert [s.freq_hz for s in found] == [channel], region
        assert [(s.listen_first, s.note) for s in found] == [(False, None)], region
        [find] = plan.finds_of([s.to_dict() for s in found], region)
        assert not find.listen_first and find.row()["note"] is None, region


def test_10_m_fm_is_narrow_fm_with_no_sideband_note_as_before() -> None:
    from wavescribe.config import default_mode
    from wavescribe.radio.bandplan import lookup, note_at

    for region in ("1", "2", "3", "cept"):
        assert default_mode(29_600_000, region) == "nfm", region
        assert note_at(29_600_000, region) is None, region
        band = lookup(28_400_000, region)
        assert band is not None and band.id == "10m" and band.mode == "am", region


def test_a_find_in_11_m_broadcast_is_a_signal_only_through_an_upconverter() -> None:
    """A receiver without an upconverter reaches 11 m's broadcast band (25.67 to 26.1 MHz) as it
    did before shortwave: a find there is offered as any find. Through a V4's upconverter it is
    a signal to hear first."""
    freqs = np.arange(25_600_000, 26_200_001, 1_000.0)
    db = np.full(len(freqs), -60.0) + np.random.default_rng(2).normal(0, 0.3, len(freqs))
    channel = 25_800_000  # made up
    db[round((channel - freqs[0]) / 1_000)] = -30.0
    plain = S.Sweep(25_600_000, 26_200_000, 1_000.0, freqs, db, 1.0)
    upconverted = S.Sweep(25_600_000, 26_200_000, 1_000.0, freqs, db, 1.0, switch_hz=HF_SWITCH_HZ)
    [find] = S.find_signals(plain, "cept")
    [signal] = S.find_signals(upconverted, "cept")
    assert (find.freq_hz, find.listen_first, find.note) == (channel, False, None)
    assert (signal.freq_hz, signal.listen_first) == (channel, True)
