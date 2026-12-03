# SPDX-License-Identifier: Apache-2.0
"""A pipeline for the tests: stations, sources that play given audio, stand-in speech and
translation models, ways to run it, and a result as it gives one."""

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from tests.support.audio import EnergyVad, silence
from tests.support.fakes.clock import FakeClock
from tests.support.wait import wait_for
from wavescribe.asr import Transcript
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.config import Station
from wavescribe.pipeline import Pipeline, Plan, Result
from wavescribe.registry import ModelEntry
from wavescribe.segment import Utterance
from wavescribe.sources import SourceHealth


def station(
    sid: str, priority: int = 5, translate_to: tuple[str, ...] = ("en",), language: str = "pt-PT"
) -> Station:
    return Station(sid, sid, language, translate_to, (), priority=priority)


class ListSource:
    def __init__(self, station_id: str, audio: np.ndarray) -> None:
        self.station_id = station_id
        self._audio = audio
        self.health = SourceHealth()

    def __iter__(self) -> Iterator[AudioChunk]:
        step = SAMPLE_RATE // 2
        for i in range(0, len(self._audio), step):
            yield AudioChunk(
                self._audio[i : i + step], t_end=1000.0 + i / SAMPLE_RATE, discontinuity=i == 0
            )

    def close(self) -> None:
        pass


class FakeTranscriber:
    model_id = "fake-asr"

    def transcribe(self, samples: np.ndarray, language: str) -> Transcript:
        return Transcript(f"{len(samples) / SAMPLE_RATE:.0f}s", language, self.model_id)


class FakeTranslator:
    model_id = "fake-mt"
    calls = 0

    def translate(self, text: str, source: str, target: str) -> str:
        FakeTranslator.calls += 1
        return f"{target}:{text}"


ENTRY = ModelEntry("m", "x", "fake", "url:x", "u", "MIT", "u", "default", False, ("*",), "")
PLAN = Plan(
    vad=(ENTRY, Path()), asr={"a": (ENTRY, Path()), "b": (ENTRY, Path())}, mt=(ENTRY, Path())
)


def run_pipeline(stations: list[Station], audio: np.ndarray, plan: Plan = PLAN) -> list[Result]:
    results: list[Result] = []
    pipeline = Pipeline(
        stations,
        plan,
        results.append,
        source_factory=lambda st: ListSource(st.id, audio),
        vad_factory=lambda _path: EnergyVad(),
        transcriber_factory=lambda _e, _p: FakeTranscriber(),
        translator_factory=lambda _e, _p: FakeTranslator(),
    )
    pipeline.run(duration=30)
    return results


def fake_pipeline(stations: list[Station], plan: Plan, on_result, source_factory, **fakes):
    factories = {
        "vad_factory": lambda _path: EnergyVad(),
        "transcriber_factory": lambda _e, _p: FakeTranscriber(),
        "translator_factory": lambda _e, _p: FakeTranslator(),
        **fakes,
    }
    return Pipeline(stations, plan, on_result, source_factory=source_factory, **factories)


def run_with(audio: np.ndarray, stations: list[Station], plan: Plan = PLAN, **fakes: object):
    results: list[Result] = []
    pipeline = fake_pipeline(
        stations, plan, results.append, lambda st: ListSource(st.id, audio), **fakes
    )
    pipeline.run(duration=30)
    return results, pipeline.status()


def run_in_background(pipeline: Pipeline) -> list[BaseException]:
    """Run until stopped; returns the list that gets what ended the run, if anything does."""
    crashed: list[BaseException] = []

    def run() -> None:
        try:
            pipeline.run(until_idle=False)
        except Exception as e:  # noqa: BLE001 - a crash is what the test looks for
            crashed.append(e)

    threading.Thread(target=run, daemon=True).start()
    return crashed


class HeldSource(ListSource):
    """Plays its audio, then stays connected and silent until it is closed."""

    def __init__(self, station_id: str, audio: np.ndarray) -> None:
        super().__init__(station_id, audio)
        self._closed = threading.Event()

    def __iter__(self) -> Iterator[AudioChunk]:
        yield from super().__iter__()
        self._closed.wait()

    def close(self) -> None:
        self._closed.set()


class SlowToClose(HeldSource):
    """Like a stream whose ffmpeg takes a moment to exit once it is told to: ``let_go`` is set
    once it has."""

    def __init__(self, station_id: str, linger_s: float) -> None:
        super().__init__(station_id, silence(1))
        self.linger_s = linger_s
        self.let_go = threading.Event()

    def __iter__(self) -> Iterator[AudioChunk]:
        yield from super().__iter__()
        time.sleep(self.linger_s)
        self.let_go.set()


class GatedTranslator(FakeTranslator):
    """Translates once ``go`` is set, so the translation worker stays busy until then."""

    def __init__(self, go: threading.Event, done: list) -> None:
        self.go, self.done = go, done

    def translate(self, text: str, source: str, target: str) -> str:
        self.go.wait(10)
        self.done.append(text)
        return f"{target}:{text}"


def line(st: Station, text: str, waited_s: float = 0.0) -> Result:
    """A transcript as ``Pipeline.ingest`` takes it, its text ready ``waited_s`` ago."""
    now = time.time()
    u = Utterance(st.id, 1, np.zeros(1, np.float32), now - 2, now - 1, now - 1 - waited_s)
    r = Result(st, u, Transcript(text, st.language, "remote-asr"))
    r.asr_done_at = now - waited_s
    return r


def busy(monkeypatch, size: int, results: list, *stations: Station, clock: FakeClock | None = None):
    """A running pipeline with room for ``size`` jobs and a translator that waits for ``go``."""
    monkeypatch.setattr("wavescribe.pipeline.MT_QUEUE_MAX", size)
    go, done = threading.Event(), []
    pipeline = fake_pipeline(
        list(stations),
        PLAN,
        results.append,
        lambda st: HeldSource(st.id, silence(0.5)),
        translator_factory=lambda _e, _p: GatedTranslator(go, done),
        clock=clock,
    )
    run_in_background(pipeline)
    assert wait_for(
        lambda: pipeline.ready and set(pipeline.status()["stations"]) >= {s.id for s in stations}
    )
    return pipeline, go, done


def result(sid: str, text: str, t: float, lang: str = "pt-PT", **translations: str) -> Result:
    st = station(sid, language=lang)
    samples = np.zeros(16000, dtype=np.float32)
    u = Utterance(sid, 1, samples, t_start=t, t_end=t + 1, ready_at=t + 1.5)
    r = Result(st, u, Transcript(text, lang, "fake-asr"), timings={"asr_ms": 12.0})
    if translations:
        r.translations.update(translations)
        r.translations_model = "fake-mt"
    return r
