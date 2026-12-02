#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Builds Wavescribe's alert sounds from formulas.

Four files, 48 kHz, 16-bit, mono:

    valve-high.wav      two warm notes, the second a fifth above the first
    valve-critical.wav  the same phrase twice, the second time a whole tone higher
    wood-high.wav       two strokes of a soft mallet on a wooden bar
    wood-critical.wav   the same phrase twice, the second time a minor third higher

Everything is computed: sines, a small noise generator, simple filters. There are no samples
and no recordings. The only dependency is numpy.

    uv run python scripts/make_alert_sounds.py [folder]

writes them into the folder given, by default the package's own (src/wavescribe/alerts/sounds),
and prints the SHA-256 of each. tests/alerts/test_alert_sounds.py checks that the files there are
what this makes, sample by sample.
"""

import hashlib
import sys
import wave
from pathlib import Path

import numpy as np

RATE = 48000
PACKAGE = Path(__file__).resolve().parent.parent / "src" / "wavescribe" / "alerts" / "sounds"

# Gains that bring each file to the same loudness, -20 LUFS (ITU-R BS.1770). They were measured
# once for these exact formulas; change a formula and they need measuring again.
GAIN = {
    "valve-high": 0.3748,
    "valve-critical": 0.3242,
    "wood-high": 0.3946,
    "wood-critical": 0.3615,
}


def seconds(length):
    """Sample times for a sound of the given length."""
    return np.arange(int(length * RATE)) / RATE


def ramp(length):
    """Half a cosine from 0 to 1."""
    n = int(length * RATE)
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / n)


def shaped(x, attack, release):
    """Fade in and out, so that a sound starts and ends at zero without a click."""
    x = x.copy()
    a = ramp(attack)
    r = ramp(release)[::-1]
    x[: len(a)] *= a
    x[-len(r) :] *= r
    return x


def mixed(parts, length):
    """Lay sounds on a silent track; parts are (start in seconds, samples)."""
    track = np.zeros(int(length * RATE))
    for start, x in parts:
        i = int(start * RATE)
        track[i : i + len(x)] += x[: len(track) - i]
    return track


def second_order(x, cutoff, kind):
    """A second-order Butterworth low-pass or high-pass filter."""
    k = np.tan(np.pi * cutoff / RATE)
    norm = 1 / (1 + np.sqrt(2) * k + k * k)
    if kind == "low":
        b0, b1, b2 = k * k * norm, 2 * k * k * norm, k * k * norm
    else:
        b0, b1, b2 = norm, -2 * norm, norm
    a1 = 2 * (k * k - 1) * norm
    a2 = (1 - np.sqrt(2) * k + k * k) * norm
    y = np.zeros(len(x))
    x1 = x2 = y1 = y2 = 0.0
    for i, v in enumerate(x.tolist()):
        out = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, v, y1, out
        y[i] = out
    return y


def noise(n, seed):
    """Repeatable noise with unit variance: four draws of a small integer generator, added."""
    state = seed
    out = np.zeros(n)
    for i in range(n):
        total = 0
        for _ in range(4):
            state = (1664525 * state + 1013904223) % 4294967296
            total += state
        out[i] = total / 4294967296 - 2.0
    return out * np.sqrt(3.0)


def valve_note(pitch, hiss=True):
    """A warm note: even harmonics, two oscillators a hair apart, a slow tremolo, soft
    saturation and a low-pass, with a breath of hiss that dies before the note does."""
    length, decay = 0.85, 0.3
    t = seconds(length)
    y = np.zeros(len(t))
    for detune in (1.0, 2 ** (4 / 1200)):
        for harmonic, level in ((1, 1.0), (2, 0.32), (3, 0.1), (4, 0.05)):
            y += level * np.sin(2 * np.pi * pitch * detune * harmonic * t)
    tremolo = 1 - 0.14 * (0.5 - 0.5 * np.cos(2 * np.pi * 5.5 * t))
    y *= np.exp(-t / decay) * tremolo
    y = np.tanh(1.5 * y / np.max(np.abs(y)))
    y = second_order(y, 2300, "low")
    if hiss:
        seed = round(pitch * 100)
        band = second_order(second_order(noise(len(t), seed), 900, "high"), 3000, "low")
        y = y + band * 0.012 * np.exp(-t / (decay * 0.8))
    return shaped(y, 0.03, 0.1)


def valve_phrase(step=1.0, hiss=True):
    first, second = valve_note(587.33 * step, hiss), valve_note(880.0 * step, hiss)
    return mixed([(0, first), (0.22, second)], 1.1)


def wood_stroke(pitch):
    """A soft mallet on a wooden bar: a short note with one quick, dull overtone."""
    length, decay = 0.5, 0.11
    t = seconds(length)
    y = np.sin(2 * np.pi * pitch * t) * np.exp(-t / decay)
    y += 0.22 * np.sin(2 * np.pi * 3.93 * pitch * t) * np.exp(-t / (decay * 0.22))
    return shaped(second_order(y, 2800, "low"), 0.014, 0.06)


def wood_phrase(step=1.0):
    return mixed([(0, wood_stroke(440.0 * step)), (0.16, wood_stroke(659.26 * step))], 0.68)


def twice(first, second, start):
    """The phrase, then the raised phrase starting ``start`` seconds in."""
    return mixed([(0, first), (start, second)], start + len(second) / RATE)


def sounds(hiss=True):
    """The four sounds before levelling."""
    whole_tone, minor_third = 2 ** (2 / 12), 2 ** (3 / 12)
    return {
        "valve-high": valve_phrase(1.0, hiss),
        "valve-critical": twice(valve_phrase(1.0, hiss), valve_phrase(whole_tone, hiss), 0.77),
        "wood-high": wood_phrase(),
        "wood-critical": twice(wood_phrase(), wood_phrase(minor_third), 0.45),
    }


def levelled(x, gain):
    """Remove any offset, apply the gain, and make the first and last samples exactly zero."""
    x = shaped(x - np.mean(x), 0.002, 0.004) * gain
    x[0] = 0.0
    x[-1] = 0.0
    return x


def pcm(x):
    """The samples as 16-bit integers, as the files hold them."""
    return np.round(x * 32767).astype("<i2")


def rendered():
    """Each sound's name and its 16-bit samples."""
    return {name: pcm(levelled(x, GAIN[name])) for name, x in sounds().items()}


def write(path, samples):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(samples.tobytes())


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else PACKAGE
    out.mkdir(parents=True, exist_ok=True)
    for name, samples in rendered().items():
        path = out / f"{name}.wav"
        write(path, samples)
        print(hashlib.sha256(path.read_bytes()).hexdigest(), "", path.name)


if __name__ == "__main__":
    main()
