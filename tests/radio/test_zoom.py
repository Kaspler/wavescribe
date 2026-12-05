# SPDX-License-Identifier: Apache-2.0
"""A close look at part of a receiver's window (``dsp/zoom.py``), on synthetic IQ: carriers at
known places peak in the bin that holds them or the next, a 5 kHz raster comes apart, the bins
are as many as asked and no more, and a line comes for each half second of samples."""

import numpy as np
import pytest

from wavescribe.dsp.zoom import MAX_BINS, MIN_BIN_HZ, ZoomSpectrum

FS = 2_400_000
CENTRE = 6_400_000  # made up: a shortwave window
BLOCK = 262_144  # as rtl_sdr hands them over


def carriers(n: int, places: list[float], amp: float = 0.05, seed: int = 1) -> np.ndarray:
    """``n`` samples of IQ around CENTRE: a carrier at each of ``places`` (Hz) over faint
    noise."""
    t = np.arange(n) / FS
    rng = np.random.default_rng(seed)
    x = 1e-4 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    for f in places:
        x = x + amp * np.exp(2j * np.pi * (f - CENTRE) * t)
    return x.astype(np.complex64)


def lines(z: ZoomSpectrum, iq: np.ndarray) -> list[np.ndarray]:
    out: list[np.ndarray] = []
    for k in range(0, len(iq), BLOCK):
        out += z.feed(iq[k : k + BLOCK])
    return out


def peaks(z: ZoomSpectrum, db: np.ndarray, floor: float) -> list[float]:
    """Each local maximum ``floor`` dB over the line's median, as the middle of its bin."""
    over = db > np.median(db) + floor
    top = [
        i
        for i in range(len(db))
        if over[i] and db[i] >= db[max(0, i - 1)] and db[i] >= db[min(len(db) - 1, i + 1)]
    ]
    return [z.lo_hz + (i + 0.5) * z.bin_hz for i in top]


@pytest.mark.parametrize(
    ("lo", "hi"),
    [(5_900_000, 6_200_000), (6_000_000, 6_010_000), (5_300_000, 7_500_000)],
    ids=["49 m, 300 kHz", "10 kHz", "the whole window"],
)
def test_carriers_peak_within_a_bin_of_where_they_are(lo: int, hi: int) -> None:
    z = ZoomSpectrum(FS, CENTRE, lo, hi)
    span = hi - lo
    places = [lo + 0.21 * span, lo + 0.5 * span + 17, lo + 0.83 * span]
    got = lines(z, carriers(FS, places))
    assert len(got) >= 1
    found = peaks(z, got[-1], 20.0)
    assert len(found) == len(places)
    for f, want in zip(found, places, strict=True):
        assert abs(f - want) <= z.bin_hz


def test_broadcasters_5_khz_apart_come_apart_over_300_khz() -> None:
    z = ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000)
    assert z.bins == MAX_BINS
    assert z.bin_hz <= 300
    places = [6_000_000.0, 6_005_000.0, 6_010_000.0]
    found = peaks(z, lines(z, carriers(FS, places))[-1], 20.0)
    assert [round(f / 1000) for f in found] == [6000, 6005, 6010]


def test_the_bins_are_as_many_as_asked_and_never_more_than_the_cap() -> None:
    assert ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000, bins=256).bins == 256
    assert ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000, bins=5000).bins == MAX_BINS
    narrow = ZoomSpectrum(FS, CENTRE, 6_000_000, 6_010_000)
    assert narrow.bin_hz >= MIN_BIN_HZ  # finer says nothing more, and costs a longer FFT
    assert narrow.bins <= 10_000 / MIN_BIN_HZ
    for line in lines(narrow, carriers(FS // 2, [6_005_000.0])):
        assert line.shape == (narrow.bins,)


def test_a_line_comes_for_each_half_second_of_samples_whatever_the_blocks() -> None:
    z = ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000)
    iq = carriers(round(2.1 * FS), [6_000_000.0])
    assert len(lines(z, iq)) == 4
    z = ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000)
    small = [z.feed(iq[k : k + 10_000]) for k in range(0, len(iq), 10_000)]
    assert sum(len(x) for x in small) == 4


def test_a_carrier_reads_its_level_against_full_scale() -> None:
    """The same scale as the receiver's spectrum line: a carrier of amplitude 0.05 is 26 dB
    under full scale, near enough, in whichever bin holds it."""
    z = ZoomSpectrum(FS, CENTRE, 5_900_000, 6_200_000)
    db = lines(z, carriers(FS, [6_000_000.0]))[-1]
    assert db.max() == pytest.approx(20 * np.log10(0.05), abs=2.0)


@pytest.mark.parametrize("rate", [960_000, 1_920_000, 2_400_000, 2_880_000, 3_200_000])
@pytest.mark.parametrize("bins", [64, 1024])
def test_every_slot_of_a_15_khz_part_has_a_level_at_every_rate(rate: int, bins: int) -> None:
    """A part 15 kHz wide, the narrowest Radio's close-up draws, at each rate a receiver runs:
    each slot holds a level, the last as well (none left empty for the merge to fall over)."""
    centre, lo, hi = 100_000_000, 100_200_000, 100_215_000  # a part of an FM window
    z = ZoomSpectrum(rate, centre, lo, hi, bins)
    t = np.arange(rate) / rate
    iq = (0.05 * np.exp(2j * np.pi * (lo + 7_000 - centre) * t)).astype(np.complex64)
    got = [line for k in range(0, rate, BLOCK) for line in z.feed(iq[k : k + BLOCK])]
    assert got and all(line.shape == (z.bins,) for line in got)
    assert all(np.isfinite(line).all() for line in got)


def test_a_narrow_part_gives_fewer_slots_than_asked_none_finer_than_its_ffts() -> None:
    """As the close-up's ``bins`` says: on a 2.4 MS/s receiver, 1024 slots asked over 15 kHz
    come as 819 of about 18.3 Hz, the finest the spectrum resolves there; never under 10 Hz."""
    z = ZoomSpectrum(FS, CENTRE, 6_000_000, 6_015_000, 1024)
    assert (z.bins, round(z.bin_hz, 1)) == (819, 18.3)
    assert z.bin_hz >= z.rate / z.n >= MIN_BIN_HZ
