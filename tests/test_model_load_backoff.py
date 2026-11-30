# SPDX-License-Identifier: Apache-2.0
"""A model that failed to load is tried again later, not for every line or utterance that
wants it: after a minute, then five, then fifteen; at once when what made it fail can have
changed (its files, a setting, memory let go). The status and the header say why and when."""

from __future__ import annotations

import dataclasses
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.test_pause import node as node  # a fixture
from tests.test_pipeline import ENTRY, PLAN, fake_pipeline, run_with, silence, station, tone
from tests.test_translation_pause import held, started
from wavescribe import modelload
from wavescribe.modelload import MEMORY_FREED_B, Backoff
from wavescribe.web.server import not_loaded

OOM = RuntimeError("[metal::malloc] Attempting to allocate 9000000000 bytes")
DAMAGED = RuntimeError("Error while deserializing header: HeaderTooLarge")


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_a_failed_model_waits_longer_after_each_failure_in_a_row(tmp_path: Path) -> None:
    clock = Clock()
    b = Backoff(clock, free_memory=lambda: None)
    assert b.wait_s("m", tmp_path) is None  # never failed: tried now
    b.failed("m", "Test LLM", DAMAGED, tmp_path)
    for gap in (60, 300, 900, 900):
        assert b.wait_s("m", tmp_path) == pytest.approx(gap)
        clock.t += gap - 1
        assert b.wait_s("m", tmp_path) == pytest.approx(1)
        clock.t += 1
        assert b.wait_s("m", tmp_path) is None  # due
        b.failed("m", "Test LLM", DAMAGED, tmp_path)
    assert b.status()["m"]["tries"] == 5
    b.worked("m")
    assert b.wait_s("m", tmp_path) is None and b.status() == {}


def test_it_is_tried_at_once_when_its_files_change(tmp_path: Path) -> None:
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "weights").write_bytes(b"half")
    b = Backoff(Clock(), free_memory=lambda: None)
    b.failed("m", "Test LLM", DAMAGED, folder)
    assert b.wait_s("m", folder) is not None
    (folder / "weights").unlink()
    (folder / "weights").write_bytes(b"whole")  # downloaded again
    assert b.wait_s("m", folder) is None


def test_out_of_memory_is_tried_at_once_when_memory_is_let_go(tmp_path: Path) -> None:
    clock, free = Clock(), [2 * MEMORY_FREED_B]
    b = Backoff(clock, free_memory=lambda: free[0])
    b.failed("llm", "Test LLM", OOM, tmp_path)
    b.failed("asr", "Test ASR", DAMAGED, tmp_path)
    assert b.wait_s("llm", tmp_path) is not None
    free[0] += MEMORY_FREED_B  # another program closed
    assert b.wait_s("llm", tmp_path) is not None  # looked at no more often than MEMORY_LOOK_S
    clock.t += modelload.MEMORY_LOOK_S
    assert b.wait_s("llm", tmp_path) is None
    b.failed("llm", "Test LLM", OOM, tmp_path)
    b.forget(memory_only=True)  # a station stopped: only what lacked memory goes
    assert b.wait_s("llm", tmp_path) is None and b.wait_s("asr", tmp_path) is not None
    b.forget()  # a setting changed: everything
    assert b.wait_s("asr", tmp_path) is None


def test_what_is_said_names_the_cause_and_when_it_is_tried_again(tmp_path: Path) -> None:
    clock = Clock()
    b = Backoff(clock, free_memory=lambda: None)
    b.failed("m", "Test LLM", OOM, tmp_path)
    assert b.says("m", tmp_path) == (
        "there wasn't enough free memory to load Test LLM: stop a station or close other "
        "programs, then try again; Wavescribe tries again in about a minute"
    )
    clock.t += 60
    assert b.says("m", tmp_path).endswith("; Wavescribe tries again at the next need")
    assert b.status()["m"] == {"says": modelload.sentence("Test LLM", modelload.MEMORY),
                               "cause": "memory", "tries": 1, "next_in_s": 0}  # fmt: skip


@pytest.fixture
def broken_llm():
    tried: list[float] = []

    def load(_entry, _path):
        tried.append(time.monotonic())
        raise OOM

    llm = dataclasses.replace(ENTRY, name="Test LLM")
    plan = dataclasses.replace(PLAN, asr={"a": PLAN.asr["a"]}, mt=(llm, Path()))
    pipeline = started(fake_pipeline([station("a")], plan, lambda r: None, held,
                                     translator_factory=load), station("a"))  # fmt: skip
    pipeline.tried = tried  # type: ignore[attr-defined]
    try:
        yield pipeline
    finally:
        pipeline.stop()


def test_jobs_that_want_a_failed_llm_are_told_without_trying_it_again(broken_llm) -> None:
    told: list[str] = []
    done = threading.Event()

    def no_model(why: str) -> None:
        told.append(why)
        if len(told) == 5:
            done.set()

    for _ in range(5):
        assert broken_llm.request_llm(lambda llm: None, "llm", no_model=no_model)
    assert done.wait(5)
    assert len(broken_llm.tried) == 1  # once, not once per job
    assert all("Wavescribe tries again in about a minute" in why for why in told)
    retry = broken_llm.status()["models"]["retry"]
    assert retry["m"]["cause"] == "memory" and retry["m"]["next_in_s"] > 0
    assert "Test LLM" in not_loaded(broken_llm.status())

    # Another translator chosen (or this one downloaded again): tried at the next need.
    broken_llm.set_translator(broken_llm._plan.mt)
    again = threading.Event()
    assert broken_llm.request_llm(lambda llm: None, "llm", no_model=lambda why: again.set())
    assert again.wait(5) and len(broken_llm.tried) == 2


class Broken:
    def __init__(self) -> None:
        self.tries = 0

    def __call__(self, _e, _p):
        self.tries += 1
        raise DAMAGED


def test_a_speech_model_that_wont_load_at_start_leaves_the_run_going(caplog) -> None:
    factory = Broken()
    audio = np.concatenate([silence(0.5), tone(2), silence(1), tone(2), silence(1), tone(2),
                            silence(1)])  # fmt: skip
    with caplog.at_level("ERROR", logger="wavescribe.pipeline"):
        results, status = run_with(audio, [station("a")], transcriber_factory=factory)
    assert results == []
    assert factory.tries == 1  # at the start, not again for each of the three utterances
    assert status["dropped"]["asr"] == 3
    assert status["models"]["retry"]["m"]["cause"] == "files"
    tracebacks = [r for r in caplog.records if r.exc_info and "loading m failed" in r.getMessage()]
    assert len(tracebacks) == 1
    said = not_loaded(status)
    assert said.startswith("M's files on this Mac are missing or damaged: remove it under ")
    assert said.endswith("Wavescribe tries again in about a minute")


def test_the_header_says_it_to_another_machine_without_the_details() -> None:
    status = {"models": {"retry": {"m": {"says": "x", "next_in_s": 280},
                                   "n": {"says": "y", "next_in_s": 0}}}}  # fmt: skip
    assert not_loaded(status) == "X; Wavescribe tries again in about 5 minutes (and 1 more)"
    assert not_loaded(status, here=False) == "a model couldn't be loaded on the Wavescribe machine"
    assert not_loaded({"models": {"retry": {}}}) is None and not_loaded({}) is None


def test_a_station_stopping_lets_an_llm_that_lacked_memory_be_tried_at_once(broken_llm) -> None:
    told = threading.Event()
    assert broken_llm.request_llm(lambda llm: None, "llm", no_model=lambda why: told.set())
    assert told.wait(5) and len(broken_llm.tried) == 1
    broken_llm.remove_station("a")  # what it held is let go
    again = threading.Event()
    assert broken_llm.request_llm(lambda llm: None, "llm", no_model=lambda why: again.set())
    assert again.wait(5) and len(broken_llm.tried) == 2


def test_the_header_says_a_model_that_couldnt_be_loaded(node) -> None:
    hub = node.app.hub
    retry = {"m": {"says": "there wasn't enough free memory to load Test LLM", "next_in_s": 50}}
    status = {"ready": True, "paused": False, "stations": {}, "models": {"retry": retry}}
    assert hub.condition_now(status=status) == (
        "problem",
        "There wasn't enough free memory to load Test LLM; Wavescribe tries again in about a "
        "minute",
    )
    assert hub.condition_now(status={**status, "models": {"retry": {}}}) == ("listening", None)
