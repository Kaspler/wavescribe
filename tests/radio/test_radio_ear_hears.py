# SPDX-License-Identifier: Apache-2.0
"""What the ear hears, in words (``clear``, ``weak``, ``noise``), how far over its receiver's
floor, the noise turned down, and the nearest station offered while it is only noise."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pytest

from tests.radio.test_radio_claims import power  # noqa: F401
from tests.radio.test_radio_dropouts import plug  # noqa: F401
from tests.radio.test_radio_ear import URL, now, play
from tests.radio.test_radio_keeper import SKY, radio_app, sky, stations  # noqa: F401
from tests.support.app import Running
from tests.support.wait import wait_for
from wavescribe.audio import SAMPLE_RATE
from wavescribe.clock import REAL
from wavescribe.radio import ear as ears
from wavescribe.radio import hearing as hr
from wavescribe.radio.hearing import CLEAR, NOISE, WEAK, Hearing, over_floor
from wavescribe.radio.live import Tuning
from wavescribe.radio.receiver import LINE_BINS, LINE_DB_LO, LINE_DB_STEP
from wavescribe.sources import sdr

LO, HI = 91_000_000.0, 93_400_000.0  # 1,024 bins of about 2.3 kHz
QUIET = 10 ** (-hr.QUIET_DB / 20)


def lines(peaks: dict[float, float], n: int = 8, floor_db: float = -60.0) -> np.ndarray:
    """``n`` waterfall lines over LO..HI at ``floor_db``, with ``peaks`` (Hz: dB over it)."""
    db = np.full(LINE_BINS, floor_db)
    f = LO + (np.arange(LINE_BINS) + 0.5) * (HI - LO) / LINE_BINS
    for hz, over in peaks.items():
        db[np.argmin(np.abs(f - hz))] += over
    row = np.clip(np.round((db - LINE_DB_LO) / LINE_DB_STEP), 0, 255).astype(np.uint8)
    return np.tile(row, (n, 1))


def test_the_level_is_the_highest_bin_near_the_frequency_over_the_window_floor() -> None:
    got = lines({92_010_000: 24.0, 92_100_000: 40.0})
    assert over_floor(got, LO, HI, 92_000_000, 20_000) == pytest.approx(24.0, abs=0.6)
    assert over_floor(got, LO, HI, 92_000_000, 6_250) == pytest.approx(0.0, abs=0.6)
    assert over_floor(got, LO, HI, 92_500_000, 20_000) == pytest.approx(0.0, abs=0.6)
    assert over_floor(lines({}, 0), LO, HI, 92_000_000, 20_000) is None
    assert over_floor(got, LO, HI, 95_000_000, 20_000) is None  # off the window


def said(levels: list[float], every: float = 0.25) -> list[tuple[float, str]]:
    """What ``Hearing`` says as ``levels`` are read one ``every`` seconds apart: (when, word)."""
    h, out = Hearing(), []
    for i, level in enumerate(levels):
        if h.update(level, i * every):
            out.append((i * every, h.hears))
    return out


def test_what_is_heard_is_said_at_once_then_only_once_a_change_has_held_a_second() -> None:
    assert said([0.5]) == [(0.0, NOISE)]
    assert said([14.0]) == [(0.0, WEAK)]
    assert said([30.0]) == [(0.0, CLEAR)]
    assert [said([x])[0][1] for x in (5.9, 6.0, 17.9, 18.0)] == [NOISE, WEAK, WEAK, CLEAR]
    assert said([0.5] * 4 + [30.0] * 8) == [(0.0, NOISE), (2.0, CLEAR)]  # from 1.0, held 1 s
    assert said([30.0] * 4 + [14.0] * 3 + [30.0] + [14.0] * 3) == [(0.0, CLEAR)]  # never held


@pytest.mark.parametrize("edge", [6.0, 18.0])
@pytest.mark.parametrize("start", [-1.5, 1.5])
@pytest.mark.parametrize("each", [1, 6])  # every read, or every 1.5 s (longer than the hold)
def test_a_level_wavering_two_db_at_a_threshold_changes_what_is_said_at_most_once(
    edge: float, start: float, each: int
) -> None:
    """Ten seconds at a threshold, ±2 dB, from either side of it."""
    wavering = [edge + start] + [edge + (2 if i // each % 2 else -2) for i in range(39)]
    assert len(said(wavering)) <= 2  # the first word, and at most one change


def test_a_change_that_changes_again_while_it_waits_holds_its_own_second() -> None:
    assert said([30.0] * 4 + [14.0] * 2 + [2.0] * 8) == [(0.0, CLEAR), (2.5, NOISE)]


def gains(h: Hearing, chunks: int, n: int = 1_600) -> np.ndarray:
    """The gain ``h`` gives each sample of ``chunks`` chunks of ``n`` (0.1 s)."""
    return np.concatenate([h.apply(np.ones(n, dtype=np.float32)) for _ in range(chunks)])


def test_noise_goes_out_twelve_db_lower_ramped_and_comes_back_the_same_way() -> None:
    h = Hearing()
    h.update(0.5, 0.0)
    down = gains(h, 3)
    assert 20 * np.log10(np.sqrt(np.mean(down[-1_600:] ** 2))) == pytest.approx(-12.0, abs=1.0)
    ramp = round(hr.RAMP_S * SAMPLE_RATE)
    turning = int(np.sum((down > QUIET + 1e-6) & (down < 1.0))) + 1
    assert 0.04 * SAMPLE_RATE <= turning <= 0.06 * SAMPLE_RATE  # about 50 ms
    assert down[0] < 1.0 and down[ramp - 1] == pytest.approx(QUIET, abs=1e-3)
    largest = (1 - QUIET) / ramp + 1e-6  # the whole turn in the ramp's time, never faster
    assert np.max(np.abs(np.diff(np.concatenate([[1.0], down])))) <= largest
    for t in (0.25, 1.0, 1.5):  # a station from 0.25 s, held a second
        h.update(30.0, t)
    assert h.hears == CLEAR
    up = gains(h, 2)
    assert np.max(np.abs(np.diff(np.concatenate([[QUIET], up])))) <= largest
    assert up[-1] == 1.0 and np.all(gains(h, 3) == 1.0)


@pytest.mark.parametrize("level", [8.0, 14.0, 19.0, 30.0])
def test_a_weak_or_clear_station_is_never_turned_down(level: float) -> None:
    h = Hearing()
    h.update(level, 0.0)
    assert h.hears in (WEAK, CLEAR) and np.all(gains(h, 5) == 1.0)


def programme(seconds: float, *, hiss: float = 0.0, pause_s: float = 0.0) -> np.ndarray:
    """Speech-like audio at 16 kHz: low tones in bursts, ``hiss`` (RMS) of white noise over it,
    and ``pause_s`` of near silence at its end."""
    rng = np.random.default_rng(7)
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    voice = sum(np.sin(2 * np.pi * f * t) for f in (220, 640, 1_300, 2_500)) * 0.08
    voice *= 0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)  # syllables
    out = voice + hiss * rng.standard_normal(len(t)) + 1e-5 * rng.standard_normal(len(t))
    if pause_s:
        out[-int(pause_s * SAMPLE_RATE) :] = 1e-5 * rng.standard_normal(int(pause_s * SAMPLE_RATE))
    return out.astype(np.float32)


def test_hiss_is_what_stays_in_the_high_band_while_a_programme_comes_and_goes() -> None:
    clean, hissy = hr.hiss_db(programme(2.0)), hr.hiss_db(programme(2.0, hiss=0.05))
    assert clean is not None and clean < hr.HISS_OFF_DB - 10
    assert hissy is not None and hissy > hr.HISS_ON_DB
    assert hr.hiss_db(programme(2.0, pause_s=1.2)) < hr.HISS_OFF_DB  # a pause is not hiss
    t = np.arange(32_000) / SAMPLE_RATE  # bright: highs in seven pieces of ten, then a gap
    highs = 0.1 * np.sin(2 * np.pi * 6_800 * t) * (np.arange(32_000) // 1_024 % 10 < 7)
    assert hr.hiss_db(programme(2.0) + highs) < hr.HISS_OFF_DB
    # Quiet six pieces of ten, 10 dB louder the rest: hiss heard through the quiet ones.
    louder = np.where(np.arange(32_000) // 1_024 % 10 < 6, 1.0, 3.16)
    quiet_hiss = programme(2.0) * louder + 0.03 * np.random.default_rng(5).standard_normal(32_000)
    assert hr.hiss_db(quiet_hiss) > hr.HISS_ON_DB
    rng = np.random.default_rng(3)
    assert hr.hiss_db(0.1 * rng.standard_normal(32_000)) > hr.HISS_ON_DB  # only noise
    assert hr.hiss_db(np.zeros(32_000)) is None  # silence: nothing to judge
    assert hr.hiss_db(programme(0.3, hiss=0.05)) is None  # too little yet


def heard(audio: np.ndarray, level: float, wide: bool = True) -> Hearing:
    h = Hearing(wide=wide)
    for k in range(0, len(audio), 1_600):
        h.listen(audio[k : k + 1_600])
    h.update(level, 0.0)
    return h


def test_in_wide_fm_a_station_under_the_level_is_weak_only_if_it_sounds_hissy() -> None:
    """The two mistakes aren't equal: "weak" over clean audio is a false statement."""
    assert heard(programme(2.0), 14.0).hears == CLEAR
    assert heard(programme(2.0, hiss=0.05), 14.0).hears == WEAK
    assert heard(programme(2.0), 2.0).hears == NOISE  # noise is the level's alone
    assert heard(programme(2.0, hiss=0.05), 25.0).hears == CLEAR
    assert heard(programme(2.0), 14.0, wide=False).hears == WEAK  # NFM, AM: the level alone
    assert heard(np.zeros(0, dtype=np.float32), 14.0).hears == CLEAR  # unsure: clear


def test_a_station_said_clear_before_its_hiss_was_heard_turns_weak_once_it_is() -> None:
    h = Hearing(wide=True)
    assert h.update(14.0, 0.0) and h.hears == CLEAR  # no audio yet: unsure
    audio = programme(2.0, hiss=0.05)
    for i, k in enumerate(range(0, len(audio), 4_000)):  # a read every 0.25 s
        h.listen(audio[k : k + 4_000])
        h.update(14.0, 0.25 * (i + 1))
    assert h.hears == WEAK


def test_only_the_last_two_seconds_of_audio_are_kept() -> None:
    h = Hearing(wide=True)
    for _ in range(100):  # ten seconds
        h.listen(np.zeros(1_600, dtype=np.float32))
    assert hr.HISS_S * SAMPLE_RATE <= h._heard < hr.HISS_S * SAMPLE_RATE + 1_600


def test_hissy_turns_on_and_off_at_two_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    said_db = iter([-20.0, -23.0, -24.5, -22.0, -20.5])
    monkeypatch.setattr(hr, "hiss_db", lambda audio: next(said_db))
    h = Hearing(wide=True)
    h.listen(np.zeros(1_600, dtype=np.float32))
    got = []
    for t in range(5):
        h.update(14.0, float(t))
        got.append(h.hissy)
    assert got == [True, True, False, False, True]


class Tap:
    def __init__(self) -> None:
        self.got: list[np.ndarray] = []

    def feed(self, samples: np.ndarray) -> None:
        self.got.append(samples)


def test_the_ears_audio_goes_out_through_what_it_hears() -> None:
    """``Ear.feed`` (both an ear's own receiver and a kept station's audio come this way): the
    level read from its receiver, the audio lowered while it is only noise."""
    ear = ears.Ear.__new__(ears.Ear)
    ear.tap, ear._hearing, ear._level_at, ear._clock = Tap(), Hearing(), 0.0, REAL
    ear._state = {"_tuning": Tuning(91_700_000, "wfm")}
    ear._level = lambda t: 1.0  # type: ignore[method-assign]
    ear._publish = lambda: None  # type: ignore[method-assign]
    for _ in range(3):
        ear.feed(np.full(1_600, 0.5, dtype=np.float32))
    assert ear._hearing.hears == NOISE and ear._hearing.level == 1.0
    assert ear.tap.got[-1] == pytest.approx(0.5 * QUIET, abs=1e-4)


# -- on the air ----------------------------------------------------------------------------------

EMPTY, WEAK_MHZ, STRONG_MHZ = 91.7, 91.4, 91.1  # in receiver A's window, 92.0 ± 1.2 MHz
AIR = {
    "transmitters": [
        *SKY["transmitters"],
        {"kind": "wfm", "mhz": WEAK_MHZ, "voice": 2, "level": 0.004},  # ~15 dB
        {"kind": "wfm", "mhz": STRONG_MHZ, "voice": 3, "level": 0.03},
    ]
}  # ~32 dB


def settled(r: Running) -> None:
    """Receiver A on, with a second of its waterfall."""
    wait_for(lambda: r.app.running() == {"valley"})
    dev = sdr.find_device("SIM00001")
    wait_for(lambda: dev.session is not None and len(dev.session.lines(0)[0]) >= 8, 20)


@pytest.mark.usefixtures("sky")
def test_the_ear_says_what_it_hears_and_offers_the_nearest_station_over_noise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(AIR))
    # What the ear hears is judged as it plays (``HISS_S`` of audio, then ``HOLD_S``): a dongle's
    # pace, not as fast as the stand-in is read.
    monkeypatch.setenv("FAKE_RTL_PACE", "1")
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        settled(r)
        t0 = time.monotonic()
        play(r, mhz=EMPTY)
        wait_for(lambda: now(r)["hears"] == NOISE, 1.5)
        assert time.monotonic() - t0 <= 1.5 and now(r)["over_floor_db"] < hr.NOISE_DB

        # The nearest broadcast mark on the air in A's window, once there are marks.
        wait_for(lambda: now(r)["nearest_mark"] is not None, 20)
        _, got = r.call("GET", "/api/manage/radio/marks?lo=90.8&hi=93.2")
        on_air = [
            m
            for m in got["marks"]
            if m["state"] in ("here", "active") and m["privacy"] in ("broadcast", "amateur")
        ]
        nearest = min(on_air, key=lambda m: abs(m["freq_hz"] - EMPTY * 1e6))
        assert now(r)["nearest_mark"] == {"freq_hz": nearest["freq_hz"], "name": nearest["name"]}

        play(r, mhz=WEAK_MHZ)
        assert r.app._ear._hearing._wide  # wide FM: weak only when it sounds hissy too
        # Two seconds of audio judged (HISS_S) and a second held (HOLD_S) at least: longer where
        # the machine is slow.
        wait_for(lambda: now(r)["hears"] == WEAK, 20)  # once the hiss is heard, and held
        assert now(r)["nearest_mark"] is None  # only offered over noise
        play(r, mhz=STRONG_MHZ)
        wait_for(lambda: now(r)["hears"] == CLEAR, 20)
        play(r, mhz=WEAK_MHZ, mode="nfm", acknowledge=True)
        assert not r.app._ear._hearing._wide  # NFM and AM: the level alone
        play(r, mhz=92.4)  # kept as Valley: its audio, read the same way
        assert now(r)["kept"] == "valley"
        wait_for(lambda: now(r)["hears"] == CLEAR, 20)

        assert r.call("DELETE", URL) == (200, {"ear": None})
    finally:
        r.close()


@pytest.mark.usefixtures("sky")
def test_a_private_or_digital_mark_is_never_offered_nor_the_frequency_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        settled(r)

        def mark(mhz: float, privacy: str, state: str = "here") -> dict:
            return {
                "freq_hz": round(mhz * 1e6),
                "privacy": privacy,
                "state": state,
                "name": f"{privacy} {mhz}",
            }

        offered: list[dict] = []
        monkeypatch.setattr(
            r.app.marks, "view", lambda lo, hi, receiver=None, kinds=None: {"marks": offered}
        )
        t = Tuning(round(EMPTY * 1e6), "wfm")
        play(r, mhz=EMPTY)
        offered[:] = [mark(91.7, "broadcast"), mark(91.65, "private"), mark(91.75, "digital")]
        offered += [mark(91.8, "broadcast", "gone"), mark(92.4, "broadcast", "active")]
        assert r.app._ear._nearest_mark(t) == {"freq_hz": 92_400_000, "name": "broadcast 92.4"}
        offered[:] = [mark(91.65, "private"), mark(91.75, "digital", "active")]
        assert r.app._ear._nearest_mark(t) is None
        offered[:] = [mark(91.3, "amateur"), mark(92.4, "broadcast")]
        assert r.app._ear._nearest_mark(t)["freq_hz"] == 91_300_000
    finally:
        r.close()
