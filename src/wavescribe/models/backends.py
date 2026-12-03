# SPDX-License-Identifier: Apache-2.0
"""The backends that run models, by the name an entry of models.toml gives (``backend``): the job
of the models each runs, the library it runs on, where its models compute, and how one is
loaded. A choice that depends on the backend reads it here rather than comparing names, so a
backend for another computer is one entry here and its module. Each loader imports its library
when called: MLX stays out of import time, and a computer without it still starts."""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from wavescribe.asr import Transcriber
    from wavescribe.registry import ModelEntry
    from wavescribe.translate import Translator

Device = Literal["gpu", "cpu"]


@dataclass(frozen=True)
class Backend:
    """One way of running models, and what the rest of Wavescribe may ask of it."""

    name: str  # as models.toml names it
    capability: str  # the job of the models it runs: "vad", "gate", "asr" or "translate"
    library: str  # the package it runs on, which ``runs_here`` looks for
    device: Device  # where its models compute: MLX's on the GPU, the others' on the CPU
    # (entry, path[, threads=]) -> the loaded model. None: the pipeline builds it for its job.
    load: Callable[..., Any] | None = None
    writes: bool = False  # an LLM: it also writes summaries and answers and reads rules
    # Whether the model at a path says which language is spoken, read without loading it.
    # None: none of its models can.
    tells_languages: Callable[[Path], bool] | None = None
    # The targets the model at a path can't translate into, read without loading it. None: it
    # takes any language by name.
    unknown_targets: Callable[[Path, Iterable[str]], list[str]] | None = None

    def runs_here(self) -> bool:
        """Whether this computer has its library. pyproject installs MLX's only on a Mac with
        Apple Silicon, so looking for the package is the test, with no question to the system."""
        return importlib.util.find_spec(self.library) is not None


def _parakeet(entry: ModelEntry, path: Path) -> Transcriber:
    from wavescribe.asr.parakeet import ParakeetMlx

    return ParakeetMlx(entry.id, path)


def _mlx_audio(entry: ModelEntry, path: Path) -> Transcriber:
    from wavescribe.asr.mlx_audio import MlxAudioTranscriber

    return MlxAudioTranscriber(entry.id, path)


def _mlx_audio_tells(path: Path) -> bool:
    from wavescribe.asr.mlx_audio import MlxAudioTranscriber

    return MlxAudioTranscriber.tells_languages(path)


def _madlad(entry: ModelEntry, path: Path, *, threads: int) -> Translator:
    from wavescribe.translate.madlad import MadladTranslator

    return MadladTranslator(entry.id, path, threads=threads)


def _madlad_unknown(path: Path, targets: Iterable[str]) -> list[str]:
    from wavescribe.translate.madlad import unknown_targets

    return unknown_targets(path, targets)


def _mlx_lm(entry: ModelEntry, path: Path, *, threads: int) -> Translator:
    from wavescribe.translate.llm import LlmTranslator

    del threads  # its model computes on the GPU
    return LlmTranslator(entry.id, path)


BACKENDS: Mapping[str, Backend] = MappingProxyType(
    {
        b.name: b
        for b in (
            Backend("silero-onnx", "vad", "onnxruntime", "cpu"),
            Backend("yamnet-litert", "gate", "ai_edge_litert", "cpu"),
            Backend("parakeet-mlx", "asr", "parakeet_mlx", "gpu", load=_parakeet),
            Backend(
                "mlx-audio",
                "asr",
                "mlx_audio",
                "gpu",
                load=_mlx_audio,
                tells_languages=_mlx_audio_tells,
            ),
            Backend(
                "ctranslate2-madlad",
                "translate",
                "ctranslate2",
                "cpu",
                load=_madlad,
                unknown_targets=_madlad_unknown,
            ),
            Backend("mlx-lm", "translate", "mlx_lm", "gpu", load=_mlx_lm, writes=True),
        )
    }
)


def named(name: str) -> Backend | None:
    """The backend models.toml calls ``name``; None for a name Wavescribe doesn't know, such as
    one in the person's own models.local.toml."""
    return BACKENDS.get(name)


def device_of(name: str | None) -> Device | None:
    """Where models of the backend called ``name`` compute; None for a name not known."""
    backend = named(name) if name else None
    return backend.device if backend is not None else None


def writes(name: str) -> bool:
    """Whether the backend called ``name`` runs an LLM, which writes summaries and answers and
    reads rules as well as translating; False for a name Wavescribe doesn't know."""
    backend = named(name)
    return backend is not None and backend.writes


def can_tell_languages(name: str) -> bool:
    """Whether models run by the backend called ``name`` can say which language is spoken; each
    one on disk then says whether it does (``tells_languages``)."""
    backend = named(name)
    return backend is not None and backend.tells_languages is not None


def tells_languages(name: str, path: Path) -> bool:
    """Whether the model at ``path``, run by the backend called ``name``, says which language is
    spoken: as its files tell, without loading it."""
    backend = named(name)
    return (
        backend is not None
        and backend.tells_languages is not None
        and backend.tells_languages(path)
    )
