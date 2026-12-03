# SPDX-License-Identifier: Apache-2.0
"""Each planned model is loaded as serve loads it: by the backend its entry names
(models/backends.py), into the class that runs it, here a stand-in that writes down how it
was made."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.pipeline import FakeTranslator
from tests.support.wait import wait_for
from wavescribe.registry import ModelEntry, ModelRegistry

MODELS = {  # id: (capability, backend)
    "vad": ("vad", "silero-onnx"),
    "parakeet": ("asr", "parakeet-mlx"),
    "whisper": ("asr", "mlx-audio"),
    "madlad": ("translate", "ctranslate2-madlad"),
    "qwen": ("translate", "mlx-lm"),
}
# Each station with its own speech model and translator, as the page chooses them.
OWN = {"a": {"asr_model": "parakeet", "mt_model": "madlad"}}
OWN["b"] = {"asr_model": "whisper", "mt_model": "qwen"}


def registry(root: Path) -> ModelRegistry:
    entries = [
        ModelEntry(i, job, backend, "url:x", "u", "MIT", "u", "default", False, ("*",), "")
        for i, (job, backend) in MODELS.items()
    ]
    chains = {"vad": ["vad"], "asr": ["parakeet", "whisper"], "translate": ["madlad", "qwen"]}
    for i in MODELS:
        (root / "models" / i).mkdir(parents=True)
        (root / "models" / i / "x").write_bytes(b"")
    return ModelRegistry(entries, chains, models_dir=root / "models")


def test_each_planned_model_is_loaded_by_its_backend_into_its_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[tuple[str, str, str, int | None]] = []  # class, id, its folder, threads

    def stand_in(cls: str, base: type) -> type:
        def init(self, model_id: str, path: Path, **kw: int) -> None:
            base.__init__(self)
            self.model_id = model_id
            folder = Path(path).relative_to(tmp_path / "node" / "models").parts[0]
            made.append((cls, model_id, folder, kw.get("threads")))

        return type(cls, (base,), {"__init__": init})

    for module, cls, base in (
        ("wavescribe.asr.parakeet", "ParakeetMlx", SpeakingTranscriber),
        ("wavescribe.asr.mlx_audio", "MlxAudioTranscriber", SpeakingTranscriber),
        ("wavescribe.translate.madlad", "MadladTranslator", FakeTranslator),
        ("wavescribe.translate.llm", "LlmTranslator", FakeTranslator),
    ):
        monkeypatch.setattr(f"{module}.{cls}", stand_in(cls, base))
    app = make_app(
        tmp_path, models=registry, page={"overrides": OWN}, start=["a", "b"], loaders=True
    )
    run = Running(app)
    try:
        status, out = run.call("GET", "/api/v1/status")
        assert status == 200 and isinstance(out, dict), out
        assert out["ready"] is True and out["state"] != "problem", out
        assert wait_for(lambda: len(made) == 4, 15), made
        assert sorted(made) == [
            ("LlmTranslator", "qwen", "qwen", None),  # on the GPU: no thread count
            ("MadladTranslator", "madlad", "madlad", 4),  # the pipeline's mt_threads
            ("MlxAudioTranscriber", "whisper", "whisper", None),
            ("ParakeetMlx", "parakeet", "parakeet", None),
        ]
    finally:
        run.close()
