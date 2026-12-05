# SPDX-License-Identifier: Apache-2.0
"""Stopping the pipeline: a stop that finishes the queued work ends even when a model doesn't,
and waits for one that is slow but working."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator

import numpy as np
import pytest

from tests.support.audio import silence, tone
from tests.support.pipeline import (
    PLAN,
    FakeTranscriber,
    FakeTranslator,
    HeldSource,
    ListSource,
    fake_pipeline,
    line,
    station,
)
from tests.support.wait import wait_for
from wavescribe.audio import AudioChunk
from wavescribe.pipeline import Pipeline

A = station("a")
STALL_S = 1.0  # how long a stop waits for a worker that does nothing, here
ANSWER_S = 3 * STALL_S  # a slow call


@pytest.fixture(autouse=True)
def short_waits(monkeypatch) -> None:
    monkeypatch.setattr("wavescribe.pipeline.STOP_DRAIN_STALL_S", STALL_S)
    monkeypatch.setattr("wavescribe.pipeline.STOP_JOIN_S", 0.5)


@pytest.fixture
def free() -> Iterator[threading.Event]:
    """Lets the test's stuck model calls come back once it ends."""
    go = threading.Event()
    yield go
    go.set()


class StuckTranscriber(FakeTranscriber):
    """A model call that doesn't come back until the test lets it."""

    def __init__(self, inside: threading.Event, free: threading.Event) -> None:
        self.inside, self.free = inside, free

    def transcribe(self, samples, language):
        self.inside.set()
        self.free.wait()
        return super().transcribe(samples, language)


class Dying(BaseException):
    """What ends the speech worker itself: a transcription that raises an Exception only costs
    its utterance."""


class DyingTranscriber(FakeTranscriber):
    def __init__(self, died: threading.Event) -> None:
        self.died = died

    def transcribe(self, samples, language):
        self.died.set()
        raise Dying


class WritingTranslator(FakeTranslator):
    """A language model that writes a word every 50 ms of a call until ``answer``: slow, but
    working."""

    def __init__(self, answer: threading.Event) -> None:
        self.answer, self.done = answer, []
        self.alive_at = 0.0

    def translate(self, text: str, source: str, target: str) -> str:
        while not self.answer.wait(0.05):
            self.alive_at = time.monotonic()
        self.done.append(text)
        return f"{target}:{text}"


class LaterSource(HeldSource):
    """Plays its audio once ``go`` is set."""

    def __init__(self, station_id: str, audio: np.ndarray, go: threading.Event) -> None:
        super().__init__(station_id, audio)
        self.go = go

    def __iter__(self) -> Iterator[AudioChunk]:
        while not self.go.wait(0.05):
            if self._closed.is_set():
                return
        yield from super().__iter__()


class FirstTakenSource(HeldSource):
    """Plays its first utterance, then the rest only once the worker has taken it (``inside``),
    so the queue fills behind a call already under way."""

    FIRST_S = 2.5  # speech(): half a second of silence, a 1 s tone, 1 s of silence

    def __init__(self, station_id: str, audio: np.ndarray, inside: threading.Event) -> None:
        super().__init__(station_id, audio)
        self.inside = inside

    def __iter__(self) -> Iterator[AudioChunk]:
        for chunk in ListSource.__iter__(self):
            if chunk.t_end - 1000.0 >= self.FIRST_S:
                self.inside.wait(5.0)
            yield chunk
        self._closed.wait()


def speech(utterances: int) -> np.ndarray:
    return np.concatenate([silence(0.5)] + [np.concatenate([tone(1), silence(1)])] * utterances)


@pytest.fixture
def started(free) -> Iterator[Callable[..., Pipeline]]:
    """Starts a pipeline for the test. At its end each is stopped without draining, the stuck
    model calls let go first, so a wait that failed leaves no thread behind."""
    made: list[Pipeline] = []

    def start(transcriber, translator=None, source=None, utterances: int = 0) -> Pipeline:
        pipeline = fake_pipeline(
            [A],
            PLAN,
            lambda _r: None,
            source or (lambda st: HeldSource(st.id, speech(utterances))),
            transcriber_factory=lambda _e, _p: transcriber,
            translator_factory=lambda _e, _p: translator or FakeTranslator(),
        )
        made.append(pipeline)
        pipeline.start()
        return pipeline

    yield start
    free.set()
    for pipeline in made:
        pipeline.stop()


def answer_later(answer: threading.Event) -> None:
    timer = threading.Timer(ANSWER_S, answer.set)
    timer.daemon = True
    timer.start()


def draining_stop(pipeline, caplog) -> list[dict]:
    """Stop, finishing the queued work: what the stop logged, once it has returned."""
    stopping = threading.Thread(target=pipeline.stop, kwargs={"drain": True}, daemon=True)
    with caplog.at_level("INFO", logger="wavescribe.pipeline"):
        stopping.start()
        stopping.join(ANSWER_S + 12)
    assert not stopping.is_alive(), "the stop waited on a worker that does nothing"
    return [r.fields for r in caplog.records if r.getMessage() == "stop"]


def gave_up(stalled: list[str], dead: list[str], asr: int, mt: int) -> list[dict]:
    return [
        {
            "drained": False,
            "stalled": stalled,
            "dead": dead,
            "abandoned": {"asr": asr, "mt": mt},
            "after_s": STALL_S,
        }
    ]


def test_a_draining_stop_abandons_a_full_queue_its_worker_never_takes(
    monkeypatch, caplog, free, started
) -> None:
    monkeypatch.setattr("wavescribe.pipeline.ASR_QUEUE_MAX", 2)
    inside = threading.Event()
    pipeline = started(
        StuckTranscriber(inside, free),
        source=lambda st: FirstTakenSource(st.id, speech(5), inside),  # 2 more turned away
    )
    assert wait_for(lambda: inside.is_set() and pipeline.status()["asr_queue"] == 2)
    assert draining_stop(pipeline, caplog) == gave_up(["asr"], [], asr=2, mt=0)


def test_a_draining_stop_gives_up_on_a_model_call_that_never_ends(caplog, free, started) -> None:
    inside = threading.Event()
    pipeline = started(StuckTranscriber(inside, free), utterances=2)
    assert wait_for(lambda: inside.is_set() and pipeline.status()["asr_queue"] == 1)
    assert draining_stop(pipeline, caplog) == gave_up(["asr"], [], asr=1, mt=0)


@pytest.mark.slow
def test_a_draining_stop_waits_for_a_slow_call_that_keeps_writing(caplog, free, started) -> None:
    llm = WritingTranslator(free)
    pipeline = started(FakeTranscriber(), llm)
    pipeline.ingest(line(A, "slow"))
    assert wait_for(lambda: llm.alive_at > 0)
    answer_later(free)
    assert draining_stop(pipeline, caplog) == [{"drained": True}]
    assert llm.done == ["slow"]


def stuck_speech_while_translating(caplog, free, started) -> tuple[list[dict], list[str]]:
    """Speech stuck in a call, one utterance behind it; translation on the first of three
    lines, slow but writing: what the stop logged, and what was translated."""
    inside, answer = threading.Event(), threading.Event()
    llm = WritingTranslator(answer)
    pipeline = started(StuckTranscriber(inside, free), llm, utterances=2)
    try:
        pipeline.ingest(line(A, "line 0"))
        assert wait_for(lambda: llm.alive_at > 0)
        for i in (1, 2):
            pipeline.ingest(line(A, f"line {i}"))
        assert wait_for(lambda: inside.is_set() and pipeline.status()["asr_queue"] == 1)
        assert pipeline.status()["mt_queue"] == 2
        answer_later(answer)
        return draining_stop(pipeline, caplog), llm.done
    finally:
        answer.set()


@pytest.mark.slow
def test_stuck_speech_still_lets_translation_finish_its_lines(caplog, free, started) -> None:
    said, translated = stuck_speech_while_translating(caplog, free, started)
    assert said == gave_up(["asr"], [], asr=1, mt=0)
    assert translated == ["line 0", "line 1", "line 2"]


@pytest.mark.slow
def test_the_stop_marker_waits_while_a_full_queue_is_worked_slowly(
    monkeypatch, caplog, free, started
) -> None:
    monkeypatch.setattr("wavescribe.pipeline.MT_QUEUE_MAX", 2)  # full behind the slow call
    said, translated = stuck_speech_while_translating(caplog, free, started)
    assert said == gave_up(["asr"], [], asr=1, mt=0)
    assert translated == ["line 0", "line 1", "line 2"]


@pytest.mark.slow
def test_a_dead_speech_worker_leaves_its_queue_and_translation_drains(
    caplog, free, started
) -> None:
    died, go = threading.Event(), threading.Event()
    llm = WritingTranslator(free)
    pipeline = started(
        DyingTranscriber(died), llm, source=lambda st: LaterSource(st.id, speech(3), go)
    )
    for i in range(2):
        pipeline.ingest(line(A, f"line {i}"))
    assert wait_for(lambda: llm.alive_at > 0)  # translating before speech comes
    go.set()
    assert wait_for(lambda: died.is_set() and pipeline.status()["asr_queue"] == 2)
    answer_later(free)
    assert draining_stop(pipeline, caplog) == gave_up([], ["asr"], asr=2, mt=0)
    assert llm.done == ["line 0", "line 1"]
