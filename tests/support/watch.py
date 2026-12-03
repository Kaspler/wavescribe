# SPDX-License-Identifier: Apache-2.0
"""A band watch for the tests: PMR446 channels, the air a watch hears as blocks of samples with
bursts keyed on it, the tone a channel hears most, and a watch station on a receiver under the
band."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from wavescribe.asr.language import AUTO
from wavescribe.config import SdrDevice, Station, build_station
from wavescribe.dsp.wfm import iq_from_u8

FS = 1_200_000
BLOCK = FS * 256 // 1000  # what the dongle hands over at a time: 0.256 s
T0 = 1_000_000.0  # wall-clock time of the first sample
PMR = tuple(446_006_250 + 12_500 * k for k in range(16))  # PMR446 channels 1 to 16
BELOW = PMR[0] - 250_000  # where a watch puts the centre: under the band, clear of its spike


@dataclass
class Burst:
    freq_hz: int
    start_s: float
    stop_s: float
    amp: float = 0.1
    tone_hz: float = 1_000.0
    deviation_hz: float = 2_000.0
    image_db: float | None = None  # also its mirror about the centre, this far down


def air(
    seconds: float,
    bursts: list[Burst],
    *,
    centre: int = BELOW,
    noise: float = 0.05,
    extra: Callable[[np.ndarray], np.ndarray] | None = None,
) -> Iterator[tuple[np.ndarray, float]]:
    """Blocks of IQ as a dongle tuned to ``centre`` would send them: noise, the bursts, and
    whatever ``extra`` adds, quantised to 8 bits."""
    rng = np.random.default_rng(0)
    for k in range(int(seconds * FS) // BLOCK):
        t = (k * BLOCK + np.arange(BLOCK)) / FS
        x = noise * (rng.standard_normal(BLOCK) + 1j * rng.standard_normal(BLOCK))
        for b in bursts:
            on = (t >= b.start_s) & (t < b.stop_s)
            if not on.any():
                continue
            phase = 2 * np.pi * (b.freq_hz - centre) * t
            phase += b.deviation_hz / b.tone_hz * np.sin(2 * np.pi * b.tone_hz * t)
            wave = on * b.amp * np.exp(1j * phase)
            x += wave
            if b.image_db is not None:  # the weaker mirror a receiver shows of strong signals
                x += 10 ** (-b.image_db / 20) * np.conj(wave)
        if extra is not None:
            x += extra(t)
        pairs = np.empty(2 * BLOCK)
        pairs[0::2], pairs[1::2] = x.real, x.imag
        raw = np.clip(np.rint(pairs * 128 + 127.4), 0, 255).astype(np.uint8)
        yield iq_from_u8(raw), T0 + (k + 1) * BLOCK / FS


def dominant_hz(audio: np.ndarray) -> float:
    spec = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
    return float(np.fft.rfftfreq(len(audio), 1 / 16_000)[np.argmax(spec)])


def louder(start_s: float, stop_s: float = 1e9, amp: float = 0.14) -> Callable:
    """More noise across the whole window (about 9 dB more): a charger, USB, overload."""
    rng = np.random.default_rng(5)

    def noise(t: np.ndarray) -> np.ndarray:
        on = (t >= start_s) & (t < stop_s)
        return on * amp * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))

    return noise


def keyed_close(
    freq_hz: int,
    start_s: float,
    stop_s: float,
    *,
    centre: int = BELOW,
    amp: float = 2.0,
    rise: float = 0.15,
    intermod: bool = True,
) -> Callable[[np.ndarray], np.ndarray]:
    """A walkie-talkie keyed a few metres from the antenna (a 1 kHz tone at 2 kHz deviation),
    with what it does to the receiver: ``amp`` times full scale, so the converter clips, and
    across the window noise (``rise``: about 24 dB over ``air``'s 0.01) and an intermodulation
    copy at twice the deviation, 100 kHz up and 30 dB down."""
    rng = np.random.default_rng(7)

    def overload(t: np.ndarray) -> np.ndarray:
        on = (t >= start_s) & (t < stop_s)
        if not on.any():
            return np.zeros(len(t))  # quicker over a long air
        x = amp * np.exp(1j * (2 * np.pi * (freq_hz - centre) * t + 2 * np.sin(2e3 * np.pi * t)))
        x = x + rise * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
        if intermod:
            copy = 2 * np.pi * (freq_hz + 100_000 - centre) * t + 4 * np.sin(2e3 * np.pi * t)
            x = x + 0.03 * amp * np.exp(1j * copy)
        return on * x

    return overload


DEVICE = SdrDevice("a", "00001234", BELOW, 30.0, FS)


def watch_station(**extra: object) -> Station:
    d: dict[str, object] = {
        "id": "walkies",
        "language": AUTO,
        "device": "a",
        "watch": "pmr446",
        "acknowledge": True,
    }
    d.update(extra)
    return build_station(d, "test", {"a": DEVICE}, "cept")
