# SPDX-License-Identifier: Apache-2.0
"""A made-up air with one place of each kind of radio, each with something on it, for the
stand-in rtl_sdr (``air``, on top of ``tests.support.radio.sky``), and how loud what the ear sent
the page's player was (``loud``)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

WHERE = {
    "broadcast": 98.3,  # an FM station
    "amateur": 145.55,  # a 2 m calling channel
    "utility": 156.8,  # marine channel 16
    "private": 446.00625,  # PMR446 channel 1
    "digital": 225.648,  # a DAB block
}
AIR = {
    "transmitters": [
        {"kind": "wfm", "mhz": WHERE["broadcast"], "ps": "RIVER"},
        {"kind": "nfm", "mhz": WHERE["amateur"], "tone_hz": 800},
        {"kind": "nfm", "mhz": WHERE["utility"], "tone_hz": 1200},
        {"kind": "nfm", "mhz": WHERE["private"], "tone_hz": 1000},
        {"kind": "block", "mhz": WHERE["digital"], "width_khz": 1536, "level": 0.03},
    ]
}


@pytest.fixture
def air(monkeypatch: pytest.MonkeyPatch, sky: Path) -> None:
    """``sky``'s stand-in rtl_sdr, hearing ``AIR``."""
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(AIR))


def loud(chunks: list[bytes | None]) -> float:
    """How loud what came to the page's player was: RMS of full scale."""
    pcm = b"".join(c for c in chunks if c)
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32767
    return float(np.sqrt(np.mean(x**2))) if len(x) else 0.0
