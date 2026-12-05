# SPDX-License-Identifier: Apache-2.0
"""A close look at part of a receiver's window: power in fine bins over a span, from the IQ
the receiver delivers anyway (a zoom FFT).

    IQ at the device rate (e.g. 2.4 MS/s)
      ─► the span's middle mixed to 0 Hz and decimated, in one frequency-translating FIR
         (``channel.XlatingDecimator``), to about 1.25 times the span
      ─► Welch's average: Hann-windowed FFTs, half overlapping, summed over half a second
      ─► the FFT bins inside the span, merged into ``bins`` equal slots (each the strongest)

Why decimate first: 1024 bins over 300 kHz are about 300 Hz each, which an FFT at 2.4 MS/s
gets only at 8192 points, most of them outside the span. Decimated to 375 kS/s it takes 2048.
The FIR's stopband starts where a signal would fold back into the span (the output rate less
half the span), so the band between the span's edge and the output's Nyquist frequency takes
the aliases and nothing folds onto a bin that is kept. A narrower span takes a longer FIR at a
higher factor, so its cost per second of IQ stays about the same.

Levels are in dB against full scale, as the receiver's spectrum line's: a carrier of amplitude
``a`` reads ``20·log10(a)`` in the bin that holds it (within the Hann window's scalloping, at
most 1.4 dB)."""

from __future__ import annotations

import math

import numpy as np

from wavescribe.dsp.channel import XlatingDecimator

MAX_BINS = 1024  # the most a line has
MIN_BINS = 64
MIN_BIN_HZ = 10.0  # finer tells nothing more on the air, and costs a longer FFT
LINE_S = 0.5  # each line averages this much of the IQ
OVERSAMPLE = 1.25  # the decimated rate, over the span


class ZoomSpectrum:
    """Power in ``bins`` equal slots from ``lo_hz`` to ``hi_hz``, inside a window of IQ at
    ``rate`` centred on ``center_hz``: ``feed`` the IQ as it comes, and it gives a line (dB,
    lowest frequency first) for each ``LINE_S`` of it. Keeps its state between calls.
    ``bins`` is clamped to ``MIN_BINS``..``MAX_BINS``, and lowered where slots would be finer
    than ``MIN_BIN_HZ``: the line's own ``bins`` and ``bin_hz`` say what it is."""

    def __init__(
        self, rate: int, center_hz: float, lo_hz: float, hi_hz: float, bins: int = MAX_BINS
    ) -> None:
        if hi_hz <= lo_hz:
            raise ValueError(f"a span runs upwards: {lo_hz} to {hi_hz}")
        span = hi_hz - lo_hz
        self.factor = max(1, int(rate // (OVERSAMPLE * span)))
        self.rate = rate / self.factor
        middle = (lo_hz + hi_hz) / 2 if self.factor > 1 else center_hz
        self._mix = (
            XlatingDecimator(rate, middle - center_hz, self.factor, span / 2, self.rate - span / 2)
            if self.factor > 1
            else None
        )
        wanted = max(MIN_BINS, min(MAX_BINS, int(bins)))
        n = 2 ** math.ceil(math.log2(self.rate * wanted / span))  # FFT bins no wider than a slot
        n = min(n, 2 ** int(math.log2(self.rate / MIN_BIN_HZ)))
        self.n = n
        freqs = middle + (np.arange(n) - n // 2) * (self.rate / n)  # after fftshift
        inside = np.flatnonzero((freqs >= lo_hz) & (freqs < hi_hz))
        self.bins = min(wanted, int(span * n / self.rate), len(inside))
        self.lo_hz, self.hi_hz = float(lo_hz), float(hi_hz)
        self.bin_hz = span / self.bins
        slot = np.minimum(((freqs[inside] - lo_hz) / self.bin_hz).astype(int), self.bins - 1)
        self._inside = inside
        # Each slot's first bin. Where FFT bins are as wide as the slots, give or take a
        # rounding, a slot can hold none: it shows the bin next to it (the last, the one before).
        starts = np.searchsorted(slot, np.arange(self.bins))
        self._starts = np.minimum(starts, len(inside) - 1)
        self._window = np.hanning(n).astype(np.float32)
        self._scale = float(self._window.sum()) ** 2
        self._pending = np.zeros(0, dtype=np.complex64)
        self._power = np.zeros(n, dtype=np.float64)
        self._segments = 0
        self._per_line = max(1, round(LINE_S * self.rate / (n // 2)))  # segments in a line
        self.taps = self._mix.taps if self._mix is not None else 0

    def feed(self, iq: np.ndarray) -> list[np.ndarray]:
        """The lines this IQ completes (often none, now and then one)."""
        x = self._mix(iq) if self._mix is not None else iq.astype(np.complex64, copy=False)
        if len(self._pending):
            x = np.concatenate([self._pending, x])
        n, hop = self.n, self.n // 2
        out: list[np.ndarray] = []
        start = 0
        while len(x) - start >= n:
            room = self._per_line - self._segments
            count = min(room, (len(x) - start - n) // hop + 1)
            frames = np.lib.stride_tricks.sliding_window_view(x[start:], n)[::hop][:count]
            spectra = np.fft.fft(frames * self._window, axis=1)
            self._power += (np.abs(spectra) ** 2).sum(axis=0)
            self._segments += count
            start += count * hop
            if self._segments >= self._per_line:
                out.append(self._line())
        self._pending = x[start:].copy()
        return out

    def _line(self) -> np.ndarray:
        power = np.fft.fftshift(self._power / self._segments) / self._scale
        merged = np.maximum.reduceat(power[self._inside], self._starts)
        self._power[:] = 0.0
        self._segments = 0
        return (10 * np.log10(merged + 1e-20)).astype(np.float32)
