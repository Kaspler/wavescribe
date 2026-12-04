# SPDX-License-Identifier: Apache-2.0
"""Rechecking lines for the tests: models in a registry with a stand-in Whisper, the calls it gets,
and the seconds a sound lasts."""

import threading
from pathlib import Path

import numpy as np

from wavescribe.asr import Transcript
from wavescribe.audio import SAMPLE_RATE
from wavescribe.registry import ModelEntry, ModelRegistry

# What Whisper writes when told the language is Portuguese.
WHISPER_PT = {2: "Corte de água em Vila Exemplo amanhã de manhã, disse a câmara."}


def entry(model_id: str, languages: tuple[str, ...] = ("*",)) -> ModelEntry:
    return ModelEntry(
        model_id,
        "asr",
        "fake",
        f"url:https://x/{model_id}.bin",
        "u",
        "MIT",
        "u",
        "default",
        False,
        languages,
        "",
    )


VAD = ModelEntry(
    "vad", "vad", "fake", "url:https://x/vad.bin", "u", "MIT", "u", "default", False, ("*",), ""
)
FIRST = entry("first-asr", ("pt", "en"))
WHISPER = entry("whisper-fake", ("pt", "en", "uk"))


def registry(tmp_path: Path, *, whisper: bool = True) -> ModelRegistry:
    """A registry with a first ASR model and a Whisper, installed (or the Whisper not)."""
    reg = ModelRegistry(
        [VAD, FIRST, WHISPER],
        {"vad": ["vad"], "asr": ["first-asr", "whisper-fake"]},
        models_dir=tmp_path / "models",
    )
    for e in (VAD, FIRST, WHISPER) if whisper else (VAD, FIRST):
        (tmp_path / "models" / e.id).mkdir(parents=True)
        (tmp_path / "models" / e.id / f"{e.id}.bin").write_bytes(b"")
    return reg


def seconds(samples: np.ndarray) -> int:
    return round(len(samples) / SAMPLE_RATE)


class Calls:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.lock = threading.Lock()

    def add(self, what: str) -> None:
        with self.lock:
            self.log.append(what)


class FakeWhisper:
    model_id = WHISPER.id

    def __init__(self, calls: Calls, heard: str = "pt", text: dict[int, str] | None = None):
        self.calls, self.heard = calls, heard
        self.text = WHISPER_PT if text is None else text

    def identify_language(self, samples: np.ndarray) -> dict[str, float]:
        self.calls.add(f"lid:{seconds(samples)}")
        return {self.heard: 0.97, "es": 0.02, "en" if self.heard != "en" else "pt": 0.01}

    def transcribe(self, samples: np.ndarray, language: str) -> Transcript:
        n = seconds(samples)
        self.calls.add(f"whisper:{n}:{language}")
        return Transcript(self.text.get(n, ""), language, self.model_id)
