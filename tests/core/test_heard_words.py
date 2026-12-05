# SPDX-License-Identifier: Apache-2.0
"""Writing down what a test of a sound input heard (sources/heard_words.py), against a stand-in
for the pipeline's speech worker: it uses a model the worker has loaded, never loads a second
beside one loaded meanwhile, and a test that stopped waiting leaves no job to run later."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.pipeline import ENTRY
from tests.support.sound import tone
from wavescribe.registry import ModelEntry, ModelRegistry
from wavescribe.sources import heard_words

WORDS = "Corte de água amanhã"  # what the stand-in model writes down
ENGLISH = ModelEntry("en-asr", "x", "fake", "url:x", "u", "MIT", "u", "default", False, ("en",), "")
SPOKEN = tone(-20, seconds=2.0)


class Worker:
    """The speech worker: the models it has loaded (``loaded``, and ``loaded_by_then`` once a
    job ahead of the test's has run), and the jobs it runs, at once or when ``run_held``."""

    def __init__(
        self,
        loaded: frozenset[str] = frozenset(),
        loaded_by_then: frozenset[str] | None = None,
        hold: bool = False,
    ) -> None:
        self.loaded, self.loaded_by_then, self.hold = loaded, loaded_by_then, hold
        self.held: list[Callable[[heard_words.Get], None]] = []
        self.got: list[str] = []  # the models a job asked for, by id

    def loaded_asr(self) -> frozenset[str]:
        return self.loaded

    def request_asr(self, run: Callable[[heard_words.Get], None]) -> bool:
        self.held.append(run)
        if not self.hold:
            self.run_held()
        return True

    def run_held(self) -> None:
        if self.loaded_by_then is not None:
            self.loaded = self.loaded_by_then
        for run in self.held:
            run(self.get)
        self.held.clear()

    def get(self, entry: ModelEntry, path: Path) -> SpeakingTranscriber:
        self.got.append(entry.id)
        self.loaded |= {entry.id}
        return SpeakingTranscriber()


@pytest.fixture
def registry(tmp_path: Path) -> ModelRegistry:
    chains = {"vad": ["m"], "asr": ["m"]}
    reg = ModelRegistry([ENTRY, ENGLISH], chains, models_dir=tmp_path / "models")
    for mid in ("m", "en-asr"):
        (tmp_path / "models" / mid).mkdir(parents=True)
        (tmp_path / "models" / mid / "x").write_bytes(b"")
    return reg


def heard(worker: Worker, registry: ModelRegistry, language: str) -> dict:
    return heard_words.written(worker, registry, SPOKEN, "good", language)


def test_a_test_writes_down_with_the_model_already_loaded(registry: ModelRegistry) -> None:
    worker = Worker(loaded=frozenset({"en-asr"}))
    assert heard(worker, registry, "en")["words"] == WORDS
    assert worker.got == ["en-asr"]  # the one loaded, not the first in the chain


def test_a_test_loads_no_second_model_beside_the_stations_one(registry) -> None:
    worker = Worker(loaded=frozenset({"en-asr"}))  # writes only English
    got = heard(worker, registry, "es")
    assert (got["state"], got["words"]) == ("no_model", None)
    assert "loads no second one" in got["says"] and worker.got == []


def test_a_model_loaded_while_the_test_waited_is_not_joined(registry) -> None:
    """A station's model load queued ahead of the test's job runs first: the job loads none."""
    worker = Worker(loaded_by_then=frozenset({"en-asr"}))
    got = heard(worker, registry, "es")
    assert (got["state"], got["words"]) == ("no_model", None)
    assert "loads no second one" in got["says"] and worker.got == []


def test_a_test_that_stopped_waiting_leaves_no_job_behind(
    registry: ModelRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heard_words, "WAIT_S", 0.05)
    worker = Worker(hold=True)  # a first model load that outlasts the wait
    got = heard(worker, registry, "es")
    assert (got["state"], got["says"]) == ("busy", heard_words.BUSY_SAYS)
    assert "loading" in heard_words.BUSY_SAYS  # true with no station running too
    worker.run_held()
    assert worker.got == []  # it returned at once: nothing loaded, nothing written down


def test_a_worker_whose_queue_is_full_gives_no_words(registry: ModelRegistry) -> None:
    worker = Worker()
    worker.request_asr = lambda run: False  # its queue full of the stations' lines
    got = heard(worker, registry, "es")
    assert got == {"state": "busy", "language": "es", "words": None, "says": heard_words.BUSY_SAYS}


def test_silence_asks_no_model_for_words(registry: ModelRegistry) -> None:
    worker = Worker()
    silent = np.zeros(32000, dtype=np.float32)
    got = heard_words.written(worker, registry, silent, "silent", "es")
    assert got["state"] == "nothing" and worker.held == [] and worker.got == []
