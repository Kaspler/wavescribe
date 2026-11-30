# SPDX-License-Identifier: Apache-2.0
"""What the ear hears, in words: how far the frequency stands over its receiver's floor, said
as ``clear``, ``weak`` or ``noise``; and the ear's audio turned down while it is only noise
(wide FM gives hiss nearly as loud as a programme where there is no station).

The level is read from the receiver's waterfall: the highest bin within ``WFM_HALF_HZ`` of the
frequency in wide FM (half the channel in NFM and AM), in the mean of the last ``LEVEL_S`` of
lines, over the median of those lines (the window's floor). Not a mean over the channel: a
weak broadcast station's power is mostly near its carrier, and over ±100 kHz it would read as
noise. A state is said once it has held for ``HOLD_S``, and left only when the level is
``HYSTERESIS_DB`` past its edge, so a level wavering at a threshold doesn't flap.

The two mistakes aren't equal: "weak" over clean audio is a false statement, while saying
nothing over a hissy station costs nothing (the person hears the hiss). So in wide FM a station
under ``CLEAR_DB`` is ``weak`` only if its audio is hissy too, and wherever either measure is
unsure the word is ``clear``. Hissy (``hiss_db``): the quietest tenth of the audio's ``HISS_HZ``
band, 64 ms at a time over the last ``HISS_S``, against the audio's median power. A programme's
highs come and go, and at its quiet moments that band is nearly empty; hiss stays. Only the
pieces that carry sound count (within ``SOUND_DB`` of the loudest): a clean station's pause is
not hiss.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from wavescribe.audio import SAMPLE_RATE
from wavescribe.radio.receiver import LINE_DB_LO, LINE_DB_STEP

CLEAR, WEAK, NOISE = "clear", "weak", "noise"
NOISE_DB = 6.0  # under this over the floor: only noise (an empty channel reads about 0)
CLEAR_DB = 18.0  # from this: clear (a weak station, about 15 dB, is weak)
HYSTERESIS_DB = 3.0  # a state is left only this far past its edge
HOLD_S = 1.0  # a new state is said once it has held this long
LEVEL_S = 1.0  # the lines the level is read from
WFM_HALF_HZ = 20_000.0  # wide FM: the bins this close to the frequency
QUIET_DB = 12.0  # noise goes out this much lower: never muted
RAMP_S = 0.05  # the turn down and back up, so neither clicks
HISS_HZ = (6_000.0, 7_500.0)  # wide FM's hiss band, where a programme has little of its own
HISS_S = 2.0  # the audio judged
HISS_ON_DB = -21.0  # the band's quietest tenth over the audio's median: hissy from here
HISS_OFF_DB = -24.0  # and no longer under this
SOUND_DB = 20.0  # the pieces judged: this close to the loudest
_SEG = 1024  # 64 ms


def over_floor(lines: np.ndarray, lo_hz: float, hi_hz: float, freq_hz: float,
               half_hz: float) -> float | None:  # fmt: skip
    """dB over the floor at ``freq_hz`` in waterfall ``lines`` (bytes, one row per line,
    ``lo_hz`` to ``hi_hz``): the highest bin within ``half_hz`` of it in their mean, over its
    median. None without lines, or off them."""
    if len(lines) == 0:
        return None
    db = LINE_DB_LO + LINE_DB_STEP * np.asarray(lines, dtype=float).mean(axis=0)
    step = (hi_hz - lo_hz) / db.size
    f = lo_hz + (np.arange(db.size) + 0.5) * step
    near = np.abs(f - freq_hz) <= max(half_hz, step / 2)
    if not near.any():
        return None
    return float(db[near].max() - np.median(db))


def hiss_db(audio: np.ndarray) -> float | None:
    """How hissy ``audio`` (16 kHz) is: the quietest tenth of its ``HISS_HZ`` band over its median
    power, in the 64 ms pieces that carry sound. None with under half a second, or silence."""
    if len(audio) < 8 * _SEG:
        return None
    segs = audio[: len(audio) // _SEG * _SEG].reshape(-1, _SEG) * np.hanning(_SEG)
    p = np.abs(np.fft.rfft(segs, axis=1)) ** 2
    f = np.fft.rfftfreq(_SEG, 1 / SAMPLE_RATE)
    band = p[:, (f >= HISS_HZ[0]) & (f <= HISS_HZ[1])].sum(axis=1)
    whole = p[:, (f >= 100) & (f <= HISS_HZ[1])].sum(axis=1)
    if whole.max() <= 0:
        return None
    sound = whole >= whole.max() * 10 ** (-SOUND_DB / 10)
    return float(10 * np.log10(np.quantile(band[sound], 0.1) / np.median(whole[sound]) + 1e-20))


def _plain(level: float) -> str:
    return NOISE if level < NOISE_DB else CLEAR if level >= CLEAR_DB else WEAK


def _by_level(was: str | None, level: float) -> str:
    """The word ``level`` gives: ``was`` until the level is ``HYSTERESIS_DB`` past its edges."""
    h = HYSTERESIS_DB
    if was is not None:
        lower = {NOISE: -np.inf, WEAK: NOISE_DB - h, CLEAR: CLEAR_DB - h}[was]
        upper = {NOISE: NOISE_DB + h, WEAK: CLEAR_DB + h, CLEAR: np.inf}[was]
        if lower <= level < upper:
            return was
    return _plain(level)


class Hearing:
    """The words for one ear, and its gain. ``update`` from the level now and then, ``apply`` to
    every chunk of audio; both on the thread the audio comes on."""

    def __init__(self, wide: bool = False) -> None:
        self.level: float | None = None
        self.hears: str | None = None
        self.hissy = False  # wide FM: whether its audio is hissy; unsure is not
        self._by_level: str | None = None  # the word the level alone gives, with its hysteresis
        self._wide = wide
        self._audio: deque[np.ndarray] = deque()
        self._heard = 0  # samples in ``_audio``
        self._next: tuple[str, float] | None = None  # a state waiting to have held long enough
        self._gain = 1.0

    def listen(self, samples: np.ndarray) -> None:
        """Audio as it comes (before ``apply``): the last ``HISS_S`` of it is kept."""
        self._audio.append(samples)
        self._heard += len(samples)
        while self._heard - len(self._audio[0]) >= HISS_S * SAMPLE_RATE:
            self._heard -= len(self._audio.popleft())

    def _hiss(self) -> None:
        db = hiss_db(np.concatenate(self._audio)) if self._audio else None
        if db is not None:  # unsure: as it was
            self.hissy = db >= (HISS_OFF_DB if self.hissy else HISS_ON_DB)

    def _word(self, now_is: str) -> str:
        return CLEAR if now_is == WEAK and self._wide and not self.hissy else now_is

    def update(self, level: float | None, now: float) -> bool:
        """The level read at ``now`` (s); whether what is said changed."""
        self.level = None if level is None else round(level, 1)
        if level is None:
            return False
        if self._wide:
            self._hiss()
        self._by_level = _by_level(self._by_level, level)
        was, now_is = self.hears, self._word(self._by_level)
        if was is None:
            self.hears = now_is
            return True
        if now_is == was:
            self._next = None
            return False
        if self._next is None or self._next[0] != now_is:
            self._next = (now_is, now)
        if now - self._next[1] < HOLD_S:
            return False
        self.hears, self._next = now_is, None
        return True

    def apply(self, samples: np.ndarray) -> np.ndarray:
        """``samples`` as they go out: lower while only noise is heard, ramped both ways."""
        target = 10 ** (-QUIET_DB / 20) if self.hears == NOISE else 1.0
        if self._gain == target:
            return samples if target == 1.0 else samples * target
        step = (1.0 - 10 ** (-QUIET_DB / 20)) / (RAMP_S * SAMPLE_RATE)
        ramp = self._gain + np.sign(target - self._gain) * step * np.arange(1, len(samples) + 1)
        ramp = np.clip(ramp, min(self._gain, target), max(self._gain, target))
        self._gain = float(ramp[-1]) if len(ramp) else self._gain
        return (samples * ramp).astype(samples.dtype, copy=False)
