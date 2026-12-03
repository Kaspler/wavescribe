# SPDX-License-Identifier: Apache-2.0
"""Models for the tests: a Mac as the catalogue describes one, a 16 GB Mac, and the models planned
for a Mac."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from wavescribe.catalog import models as cat
from wavescribe.registry import MeasuredSet, ModelEntry, ModelRegistry

# The machine is fixed, so that what fits doesn't depend on the one the tests run on.
MACHINE = cat.Machine("Apple M1 Max", 64.0, 32, 8, 2, "27.0.1", 400, 51.8)


MAC_16 = cat.Machine("Apple M2 Pro", 16.0, 16, 6, 4, "27.0.1", 200, None)

# id: capability, backend, languages, size (GB), what was measured ("": never measured). The
# first speech model in the chain was never measured; the Whisper tells languages apart; the
# writer is an LLM (summaries and answers) too big for 8 GB, the other translator isn't.
SPEC = {
    "vad-x": ("vad", "fake", ("*",), 0.0023, "Every run"),
    "gate-x": ("gate", "fake", ("*",), 0.004, "Every run"),
    "speech-new": ("asr", "fake", ("es", "pt"), 1.0, ""),
    "speech-x": ("asr", "fake", ("es", "pt", "uk"), 1.0, "Bake-off, es: 20x real time"),
    "whisper-x": ("asr", "mlx-audio", ("en", "es", "pt", "uk"), 1.5, "Bake-off, es: 9x real time"),
    "writer-x": ("translate", "mlx-lm", ("*",), 5.54, "es→en: 1.3 s per utterance"),
    "words-x": ("translate", "ctranslate2-madlad", ("*",), 1.0, "es→en: 2.9 s per utterance"),
}
CHAINS = {
    "vad": ["vad-x"],
    "gate": ["gate-x"],
    "asr": ["speech-new", "speech-x", "whisper-x"],
    "translate": ["writer-x", "words-x"],
}


def models(
    *installed: str,
    chains: dict[str, list[str]] | None = None,
    changed: dict[str, dict[str, Any]] | None = None,
    extra: dict[str, tuple] | None = None,
    measured: tuple[MeasuredSet, ...] = (),
):
    """A registry with ``installed`` on disk, ``extra`` entries (in no chain) and ``changed``
    fields of some entries; nothing is ever downloaded."""

    def make(root: Path) -> ModelRegistry:
        entries = []
        for i, (cap, backend, langs, size, tested) in {**SPEC, **(extra or {})}.items():
            e = ModelEntry(
                i,
                cap,
                backend,
                f"url:{i}",
                "u",
                "MIT",
                "u",
                "default",
                False,
                langs,
                "",
                size_gb=size,
                tested=tested,
                name=i.title(),
                summary=f"{i} works",
            )
            entries.append(dataclasses.replace(e, **(changed or {}).get(i, {})))
        reg = ModelRegistry(
            entries, chains or CHAINS, models_dir=root / "models", measured_memory=measured
        )
        for i in installed:
            (root / "models" / i).mkdir(parents=True)
            (root / "models" / i / i).write_bytes(b"")
        return reg

    return make
