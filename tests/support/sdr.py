# SPDX-License-Identifier: Apache-2.0
"""The stand-in rtl_sdr for the tests: where it is, and the tone a channel hears most."""

from __future__ import annotations

from pathlib import Path

import numpy as np

FAKE = Path(__file__).parents[1] / "fake_rtl_sdr.py"


def dominant_hz(audio: np.ndarray) -> float:
    seg = audio[4000:]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    return float(np.fft.rfftfreq(len(seg), 1 / 16_000)[np.argmax(spec)])
