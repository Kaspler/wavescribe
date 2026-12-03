# SPDX-License-Identifier: Apache-2.0
"""Audio for the tests: a tone, silence, and a loudness gate standing in for the voice detector."""

import numpy as np

from wavescribe.audio import SAMPLE_RATE


class EnergyVad:
    """Deterministic stand-in for Silero: 'speech' is any frame louder than -40 dBFS."""

    def __call__(self, frame: np.ndarray) -> float:
        return 1.0 if float(np.sqrt(np.mean(frame**2))) > 0.01 else 0.0

    def reset(self) -> None:
        pass


def tone(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)
