# SPDX-License-Identifier: Apache-2.0
"""Translation gives way when the machine can't keep up (translate/pauses.py), and the speech
path never waits for it. No model is loaded: the translator is a fake that is as slow as a test
needs."""

import logging
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.pipeline.test_pipeline import (
    ENTRY,
    PLAN,
    FakeTranslator,
    HeldSource,
    fake_pipeline,
    line,
    run_in_background,
    station,
)
from tests.pipeline.test_segmenter import silence, tone
from tests.support.fakes.clock import FakeClock
from tests.support.wait import wait_for
from wavescribe.pipeline import Plan, Result, fan_out
from wavescribe.platform import MACHINE
from wavescribe.translate import pauses
from wavescribe.translate.pauses import Backlog, Pauses, paused_reason

# -- the decisions, on a clock of our own ---------------------------------------------------------


def at(clock: FakeClock, t: float, p: Pauses, *waiting: Backlog):
    clock.now = t
    return p.step(list(waiting))


def B(sid: str, behind: float, priority: float = 5, order: float = 0) -> Backlog:
    return Backlog(sid, sid.upper(), behind, (priority, order))


def test_the_least_important_station_gives_way_at_the_bound() -> None:
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    assert at(clock, 1000, p, B("a", 89, 1), B("b", 10, 9, 1)) is None  # not yet
    what, pause = at(clock, 1001, p, B("a", 90, 1), B("b", 10, 9, 1))
    # The highest priority number gives way, whichever station's line waited longest.
    assert (what, pause.station_id, pause.hold_s, pause.behind_s) == ("pause", "b", 60, 90)
    assert p.paused("b") and not p.paused("a")
    # Among equals, the station started last.
    p = Pauses(clock)
    _, pause = at(clock, 2000, p, B("x", 95, 5, 0), B("y", 95, 5, 2), B("z", 95, 5, 1))
    assert pause.station_id == "y"


def test_one_station_at_a_time_while_the_queue_clears() -> None:
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    at(clock, 0, p, B("a", 95, 1), B("b", 95, 9))
    assert at(clock, 10, p, B("a", 120, 1)) is None  # the lines queued before need time
    assert at(clock, 30, p, B("a", 80, 1)) is None  # and they cleared: no more needed
    assert at(clock, 31, p, B("a", 91, 1))[1].station_id == "a"  # still behind: the next one


def test_a_paused_station_resumes_once_caught_up_the_most_important_first() -> None:
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    at(clock, 0, p, B("c", 90, 5, 2), B("d", 90, 5, 1), B("e", 90, 5, 0))
    at(clock, 30, p, B("d", 100, 5, 1), B("e", 100, 5, 0))
    assert [x.station_id for x in p.all()] == ["d", "c"]
    # Between the two bounds nothing changes (hysteresis).
    assert at(clock, 70, p, B("e", 40, 5, 0)) is None
    assert at(clock, 80, p, B("e", 14, 5, 0)) is None  # caught up only now ...
    assert at(clock, 95, p, B("e", 16, 5, 0)) is None  # ... and behind again: from scratch
    assert at(clock, 100, p, B("e", 5, 5, 0)) is None
    assert at(clock, 129, p) is None  # 29 s caught up
    what, first = at(clock, 130, p)
    assert (what, first.station_id) == ("resume", "d")  # the more important one first
    assert at(clock, 140, p) is None  # one at a time
    assert at(clock, 160, p)[1].station_id == "c"
    assert p.all() == []


def test_a_station_that_keeps_falling_behind_stays_paused_longer() -> None:
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    holds, t = [], 0.0
    for _ in range(7):
        _, pause = at(clock, t, p, B("b", 95, 9))
        holds.append(pause.hold_s)
        at(clock, t + 1, p)  # caught up from here on
        t += max(pause.hold_s, 31)
        assert at(clock, t, p)[0] == "resume"
        t += 40  # behind again soon after
    assert holds == [60, 120, 240, 480, 900, 900, 900]
    at(clock, t + 600, p)  # ten quiet minutes
    assert at(clock, t + 601, p, B("b", 95, 9))[1].hold_s == 60  # starts afresh


def test_a_deleted_station_is_forgotten() -> None:
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    at(clock, 0, p, B("b", 95, 9))
    p.count("b", 3)
    assert p.view("b")["lines"] == 3
    p.forget("b")
    assert not p.paused("b") and p.view("b") is None


def test_what_a_pause_says() -> None:
    assert paused_reason(["Talk"]) == (
        f"Translation paused on Talk: this {MACHINE} fell behind and is catching up. Its words "
        "are still written down as they are said"
    )
    assert paused_reason(["A", "B", "C"]).startswith("Translation paused on A, B and C: ")
    assert "Their words" in paused_reason(["A", "B"])
    clock = FakeClock(now=0.0)
    p = Pauses(clock)
    at(clock, 1234.56, p, B("b", 95, 9))
    view = p.view("b")
    assert view["since"] == 1234.6 and view["lines"] == 0
    assert view["message"].startswith("Translation paused: catching up. ")


# -- in the pipeline, with a translator slower than speech ----------------------------------------


@pytest.fixture
def quick(monkeypatch):
    """The bounds in tenths of a second, decided at every turn of the run loop (0.2 s)."""
    for name, value in {
        "PAUSE_AFTER_S": 0.4,
        "RESUME_BELOW_S": 0.2,
        "CAUGHT_UP_S": 0.2,
        "SETTLE_S": 1.0,
        "HOLD_S": 0.4,
    }.items():
        monkeypatch.setattr(pauses, name, value)
    monkeypatch.setattr("wavescribe.pipeline.GIVE_WAY_EVERY_S", 0.0)
    return monkeypatch


# What a test started, stopped after it even when it fails, so that its threads never go on
# logging into the next test: the pipelines, and the translators they may be waiting on.
_started: list = []
_translators: list = []


@pytest.fixture(autouse=True)
def _stopped_after_each_test():
    yield
    for mt in _translators:
        mt.release()
    while _started:
        _started.pop().stop()
    _translators.clear()


class SlowTranslator:
    """Slower than speech: every line waits until ``release()``; after that they go as fast as
    they come. It notes what it was given and what it finished."""

    model_id = "slow-mt"

    def __init__(self) -> None:
        self.go = threading.Event()
        self.started: list[str] = []
        self.done: list[str] = []
        _translators.append(self)

    def translate(self, text: str, source: str, target: str) -> str:
        self.started.append(text)
        self.go.wait(10)
        self.done.append(text)
        return f"{target}:{text}"

    def release(self) -> None:
        self.go.set()


def held(st):
    return HeldSource(st.id, silence(0.5))


def started(pipeline, *stations):
    _started.append(pipeline)
    run_in_background(pipeline)
    assert wait_for(
        lambda: pipeline.ready and set(pipeline.status()["stations"]) == {s.id for s in stations}
    )
    return pipeline


def paused(pipeline, sid: str) -> bool:
    return "translation_paused" in pipeline.status()["stations"].get(sid, {})


def logged(caplog, name: str) -> list[dict]:
    return [r.fields for r in caplog.records if r.getMessage() == name]


def clocked() -> FakeClock:
    """The pipeline's time, moved only by the test: no bound is waited out until the test moves
    past it, however long this thread is held up, so what hasn't happened yet can't happen."""
    return FakeClock(now=time.time())


def moved(clock: FakeClock, seconds: float = 0.1) -> bool:
    """A little more time, for a ``wait_for`` that lets time pass until something happens."""
    clock.advance(seconds)
    return True


def finished(results: list[Result], *texts: str) -> bool:
    return set(texts) <= {r.transcript.text for r in results}


def test_falls_behind_gives_way_writes_on_and_comes_back(quick, caplog) -> None:
    caplog.set_level(logging.INFO, logger="wavescribe.pipeline")
    a, b = station("a", priority=1), station("b", priority=9)
    results: list[Result] = []
    written: list[Result] = []
    mt = SlowTranslator()
    clock = clocked()
    pipeline = started(
        fake_pipeline(
            [a, b],
            PLAN,
            results.append,
            held,
            translator_factory=lambda _e, _p: mt,
            on_transcript=written.append,
            clock=clock,
        ),
        a,
        b,
    )
    pipeline.ingest(line(a, "a 1"))
    assert wait_for(lambda: mt.started == ["a 1"])  # it is on this one for a while
    for text in ("b 1", "b 2"):
        pipeline.ingest(line(b, text))
    pipeline.ingest(line(a, "a 2"))
    clock.advance(0.5)  # all queued, then past the bound

    # Past the bound, the less important station gives way; the other keeps its turn. Its two
    # lines waiting are left untranslated just after it pauses (from the run loop), each one
    # counted just before it is finished: it waits for both counted, and both finished.
    assert wait_for(
        lambda: (
            paused(pipeline, "b")
            and pipeline.status()["stations"]["b"]["translation_paused"]["lines"] == 2
        )
    )
    assert wait_for(lambda: finished(results, "b 1", "b 2"))
    status = pipeline.status()
    assert not paused(pipeline, "a")  # the next waits for the clock to pass the settling time
    view = status["stations"]["b"]["translation_paused"]
    assert view["lines"] == 2 and view["message"].startswith("Translation paused: catching up.")
    assert status["load"] == {"state": "behind", "reason": paused_reason(["b"])}
    # What it had waiting keeps its own words, marked as left out because the Mac was busy.
    got = {r.transcript.text: r for r in results}
    assert got["b 1"].translations == {} and got["b 1"].flags == ("untranslated:en:busy",)
    assert got["b 2"].flags == ("untranslated:en:busy",)
    # Writing goes on: a line said now is written down, and finished at once untranslated.
    pipeline.ingest(line(b, "b 3"))
    assert "b 3" in [r.transcript.text for r in written]
    assert wait_for(lambda: any(r.transcript.text == "b 3" for r in results))
    assert pipeline.status()["stations"]["b"]["translation_paused"]["lines"] == 3

    mt.release()  # the translator catches up
    assert wait_for(lambda: finished(results, "a 1", "a 2"))  # nothing waits now
    assert wait_for(lambda: moved(clock) and not paused(pipeline, "b"))
    pipeline.ingest(line(b, "b 4"))
    assert wait_for(lambda: any(r.transcript.text == "b 4" for r in results))
    status = pipeline.status()
    pipeline.stop()
    got = {r.transcript.text: r for r in results}
    assert got["b 4"].translations == {"en": "en:b 4"} and got["b 4"].flags == ()
    assert got["a 1"].translations == {"en": "en:a 1"}
    assert got["a 2"].translations == {"en": "en:a 2"}
    assert not {"b 1", "b 2", "b 3"} & set(mt.started)  # never translated by itself
    assert status["stations"]["b"]["dropped"]["mt"] == 3  # counted, not as overload
    assert status["load"] == {"state": "ok", "reason": None}
    [stop] = logged(caplog, "translation_paused")
    assert stop["station"] == "b" and stop["lines"] == 2
    # Logged just after it resumes, by the run loop, which the stop doesn't wait for.
    assert wait_for(lambda: logged(caplog, "translation_resumed"))
    [go] = logged(caplog, "translation_resumed")
    assert go["station"] == "b" and go["lines"] == 3


def test_writing_never_waits_for_translation(quick) -> None:
    audio = np.concatenate([tone(1), silence(1)] * 4)
    results: list[Result] = []
    written: list[Result] = []
    mt = SlowTranslator()
    a = station("a")
    pipeline = started(
        fake_pipeline(
            [a],
            PLAN,
            results.append,
            lambda st: HeldSource(st.id, audio),
            translator_factory=lambda _e, _p: mt,
            on_transcript=written.append,
        ),
        a,
    )
    # All four are written down while the translator hasn't finished the first.
    assert wait_for(lambda: len(written) == 4)
    assert mt.done == []
    # Then the station gives way (the only one), and the three waiting are kept untranslated.
    assert wait_for(lambda: paused(pipeline, "a"))
    assert wait_for(lambda: len(results) == 3)
    assert all(r.flags == ("untranslated:en:busy",) for r in results)
    assert pipeline.status()["stations"]["a"]["behind_s"]["text"] is None  # text is live
    mt.release()
    assert wait_for(lambda: len(results) == 4)
    pipeline.stop()
    last = results[-1]  # the one it was on
    assert last.translations == {"en": f"en:{last.transcript.text}"} and last.flags == ()


def test_several_stations_give_way_one_by_one_and_come_back_in_order(quick, caplog) -> None:
    caplog.set_level(logging.INFO, logger="wavescribe.pipeline")
    quick.setattr(pauses, "SETTLE_S", 0.6)
    quick.setattr(pauses, "HOLD_S", 0.3)
    s1, s2, s3 = (station(f"s{i}") for i in (1, 2, 3))  # equal priorities, started in order
    plan = Plan(vad=PLAN.vad, asr={s.id: (ENTRY, Path()) for s in (s1, s2, s3)}, mt=PLAN.mt)
    mt = SlowTranslator()
    results: list[Result] = []
    clock = clocked()
    pipeline = started(
        fake_pipeline(
            [s1, s2, s3],
            plan,
            results.append,
            held,
            translator_factory=lambda _e, _p: mt,
            clock=clock,
        ),
        s1,
        s2,
        s3,
    )
    pipeline.ingest(line(s1, "busy"))
    assert wait_for(lambda: mt.started == ["busy"])
    for s in (s1, s2, s3):
        pipeline.ingest(line(s, f"{s.id} 1"))
    clock.advance(0.5)  # past the bound
    assert wait_for(lambda: paused(pipeline, "s3"))
    # The next gives way only once the clock has passed the settling time.
    assert not paused(pipeline, "s2") and not paused(pipeline, "s1")
    clock.advance(0.7)
    assert wait_for(lambda: paused(pipeline, "s2"))  # still behind after the first
    assert not paused(pipeline, "s1")
    mt.release()
    assert wait_for(lambda: finished(results, "busy", "s1 1"))  # nothing waits now
    # Caught up, they come back as the clock passes their hold and the settling time.
    assert wait_for(
        lambda: moved(clock) and not paused(pipeline, "s2") and not paused(pipeline, "s3")
    )
    # Each logged just after it resumes, by the run loop, which the stop doesn't wait for.
    assert wait_for(lambda: len(logged(caplog, "translation_resumed")) == 2)
    pipeline.stop()
    assert [e["station"] for e in logged(caplog, "translation_paused")] == ["s3", "s2"]
    assert [e["station"] for e in logged(caplog, "translation_resumed")] == ["s2", "s3"]


def test_a_restart_in_the_middle_of_a_pause_starts_afresh(quick, tmp_path) -> None:
    from wavescribe.store import Store

    a, b = station("a", priority=1), station("b", priority=9)
    store = Store(tmp_path / "w.db")
    mt = SlowTranslator()
    clock = clocked()
    first = started(
        fake_pipeline(
            [a, b],
            PLAN,
            store.add_translations,
            held,
            translator_factory=lambda _e, _p: mt,
            on_transcript=store.add_transcript,
            clock=clock,
        ),
        a,
        b,
    )
    first.ingest(line(a, "a 1"))
    assert wait_for(lambda: mt.started == ["a 1"])
    first.ingest(line(b, "b 1"))
    clock.advance(0.5)  # past the bound
    assert wait_for(lambda: paused(first, "b"))
    # Its line waiting is marked just after it pauses, by the run loop: kept before the stop.
    assert wait_for(lambda: any("untranslated:en:busy" in u["flags"] for u in store.recent("b")))
    mt.release()  # so the stop needn't wait for it
    assert paused(first, "b")  # stopped while paused: its time hasn't moved to resume it
    first.stop()
    store.close()

    store = Store(tmp_path / "w.db")
    results: list[Result] = []
    second = started(
        fake_pipeline(
            [a, b],
            PLAN,
            fan_out(store.add_translations, results.append),
            held,
            on_transcript=store.add_transcript,
        ),
        a,
        b,
    )
    assert not paused(second, "b") and second.status()["load"]["state"] == "ok"
    second.ingest(line(b, "b 2"))
    assert wait_for(lambda: len(results) == 1)
    second.stop()
    said = {u["text"]: u for u in store.recent("b")}
    store.close()
    # The stretch keeps its mark across the restart; nothing translates it by itself (the
    # person can ask for it: test_translate_later.py).
    assert said["b 1"]["translations"] == {}
    assert "untranslated:en:busy" in said["b 1"]["flags"]
    assert said["b 2"]["translations"] == {"en": "en:b 2"}


def test_alert_rules_read_a_paused_stations_own_words(quick, tmp_path) -> None:
    from tests.alerts.test_alerts import EN, UK, make, settle

    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": UK}, wait=0.5)
    a, b = station("a", priority=9), station("b", priority=1)
    mt = SlowTranslator()
    clock = clocked()
    pipeline = started(
        fake_pipeline(
            [a, b],
            PLAN,
            lambda _r: None,
            held,
            translator_factory=lambda _e, _p: mt,
            on_transcript=alerter.on_transcript,
            clock=clock,
        ),
        a,
        b,
    )
    pipeline.ingest(line(b, "b 1"))
    assert wait_for(lambda: mt.started == ["b 1"])
    pipeline.ingest(line(a, "a 1"))
    clock.advance(0.5)  # past the bound
    assert wait_for(lambda: paused(pipeline, "a"))
    said = line(a, "Corte de água em Vila Nova amanhã.")
    pipeline.ingest(said)
    [alert] = settle(seen)  # the rule read the words as said, untranslated
    assert [h.rule_id for h in said.hits] == ["water"]
    assert alert["status"] == "delivered" and actions.calls
    assert said.translations == {} and said.flags == ("untranslated:en:busy",)
    # An alert's own translation isn't a station's line: it isn't paused.
    mt.release()
    got: list[dict] = []
    pipeline.request_translation("Olá", "pt-PT", ["en"], lambda t, _m: got.append(t))
    assert wait_for(lambda: got == [{"en": "en:Olá"}])
    assert paused(pipeline, "a")  # still: its time hasn't moved to resume it
    pipeline.stop()


def test_lines_that_wait_for_the_translator_to_load_pause_nothing(quick, caplog) -> None:
    caplog.set_level(logging.INFO, logger="wavescribe.pipeline")
    loaded = threading.Event()

    def slow_to_load(_e, _p):
        loaded.wait(10)
        return FakeTranslator()

    a, b = station("a", priority=1), station("b", priority=9)
    results: list[Result] = []
    pipeline = started(
        fake_pipeline([a, b], PLAN, results.append, held, translator_factory=slow_to_load), a, b
    )
    for s in (a, b, b):
        pipeline.ingest(line(s, f"{s.id} waits"))
    time.sleep(1.0)  # well past the bound
    assert results == []
    loaded.set()
    assert wait_for(lambda: len(results) == 3)
    pipeline.stop()
    assert all(r.translations for r in results)
    assert logged(caplog, "translation_paused") == []
