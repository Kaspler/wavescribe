# SPDX-License-Identifier: Apache-2.0
"""Stand-in sound inputs for the tests (``platform.sound.STAND_IN``): a file that lists them,
each with the sound it sends from a file, written again to plug one in, unplug it or change
what the system says about recording. No test opens a real microphone: ``conftest.py`` gives
every test an empty list unless it makes its own."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from wavescribe.platform import sound

FAST = 20.0  # stand-ins send their sound this many times faster than real time


def pcm(samples: np.ndarray) -> bytes:
    """Float samples (-1..1) as the capture program writes them."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def tone(db: float, seconds: float = 1.0, hz: float = 440.0) -> np.ndarray:
    """A sine whose RMS is ``db`` dBFS."""
    t = np.arange(int(seconds * sound.RATE)) / sound.RATE
    return (10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class StandIn:
    """The stand-in inputs of one test, in its folder."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.path = folder / "sound-inputs.json"
        self.folder = folder
        self.inputs: list[dict[str, Any]] = []
        self.permission = sound.ALLOWED
        self.write()
        monkeypatch.setenv(sound.STAND_IN, str(self.path))

    def write(self) -> None:
        data = {"inputs": self.inputs, "permission": self.permission}
        self.path.write_text(json.dumps(data), "utf-8")

    def plug(
        self,
        key: str,
        name: str,
        *,
        transport: str | None = "usb",
        samples: np.ndarray | None = None,
        speed: float = FAST,
    ) -> None:
        """An input there now, sending ``samples`` over and over (silence without)."""
        entry: dict[str, Any] = {"key": key, "name": name, "transport": transport, "speed": speed}
        if samples is not None:
            path = self.folder / f"{key}.pcm"
            path.write_bytes(pcm(samples))
            entry["sound"] = str(path)
        self.inputs = [i for i in self.inputs if i["key"] != key] + [entry]
        self.write()

    def unplug(self, key: str) -> None:
        self.inputs = [i for i in self.inputs if i["key"] != key]
        self.write()

    def allow(self, answer: str) -> None:
        """What the system says about recording: ``sound.ALLOWED``, ``ASK`` or ``REFUSED``."""
        self.permission = answer
        self.write()
