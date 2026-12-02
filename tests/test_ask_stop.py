# SPDX-License-Identifier: Apache-2.0
"""A question whose page has closed, or whose time is up, stops at the model's next piece of
text (or before the model starts, if it was still waiting its turn), frees its place among the
questions and says so; the model goes back to its other work instead of writing an answer
nobody reads. A language model stuck inside a call, which can't be interrupted from here, is
said in the status and the header after STUCK_S without a word, and a question is refused at
once instead of waiting for it."""

from __future__ import annotations

import dataclasses
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.fakes.clock import FakeClock
from tests.support.v1 import call, token
from tests.test_api_v1 import node as node  # a fixture
from tests.test_ask import FakeLlm, llm_server, post_question, stocked_store
from tests.test_pipeline import ENTRY, FakeTranslator, fake_pipeline, station
from tests.test_pipeline import PLAN as PIPELINE_PLAN
from tests.test_translation_pause import held, logged, started
from wavescribe import modelload
from wavescribe.ask import GONE, PLAN_SYSTEM, STOPPED, TIME_UP, Asker
from wavescribe.pipeline import STUCK_S
from wavescribe.web import server as web_server

PLAN = {"terms": ["water"], "from": "2026-03-04 00:00", "to": "2026-03-04 12:00"}
PIECES = 400


class Writing(FakeLlm):
    """Writes its answer a piece at a time, as the model does, ``pause`` apart, and counts the
    pieces it wrote; ``on_text`` raising ends it there, as it ends a real generation. ``ended``
    is set once an answer's writing has ended, however it ended: it writes no more."""

    def __init__(self, pause: float = 0.0) -> None:
        super().__init__(PLAN)
        self.pause = pause
        self.wrote = 0
        self.planned = 0  # pieces of the plan written
        self.ended = threading.Event()

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        self.prompts.append(messages)
        if messages[0]["content"] == PLAN_SYSTEM:
            for i in range(0, len(self.plan), 10):
                self.planned += 1
                if on_text:
                    on_text(self.plan[i : i + 10])
            return self.plan
        try:
            for i in range(PIECES):
                time.sleep(self.pause)
                self.wrote += 1
                if on_text:
                    on_text(f"w{i} ")
            return "done"
        finally:
            self.ended.set()


def asker_of(store, llm, run_now: bool = False) -> tuple[Asker, list]:
    """An Asker whose questions run on a thread of their own, as on the model's; with
    ``run_now`` False they only wait in ``waiting`` until a test runs them."""
    waiting: list = []

    def submit(run, **_) -> bool:
        if run_now:
            threading.Thread(target=run, args=(llm,), daemon=True).start()
        else:
            waiting.append(run)
        return True

    stations = [station("a"), station("b")]
    return Asker(store, stations, submit, clock=lambda: 1772625600.0), waiting


def until(done, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.01)


def test_the_answer_stops_at_the_next_piece_once_told(tmp_path: Path, caplog) -> None:
    store = stocked_store(tmp_path)
    llm = Writing()
    asker, waiting = asker_of(store, llm)
    events: list[tuple[str, dict]] = []
    texts = lambda: [d for n, d in events if n == "text"]  # noqa: E731
    stop = lambda: TIME_UP if len(texts()) >= 3 else None  # noqa: E731
    assert asker.ask("water?", [], lambda n, d: events.append((n, d)), stop=stop)
    with caplog.at_level("INFO", logger="wavescribe.ask"):
        waiting.pop()(llm)
    assert len(texts()) == 3 and llm.wrote == 4  # the 4th piece is where it stopped
    assert events[-1] == ("error", {"error": STOPPED[TIME_UP], "code": "stopped"})
    [said] = logged(caplog, "ask_stopped")
    assert said["why"] == TIME_UP and said["answer_chars"] == len("w0 w1 w2 ")
    store.close()


def test_a_question_whose_page_closed_while_it_waited_never_starts(tmp_path: Path) -> None:
    store = stocked_store(tmp_path)
    llm = Writing()
    asker, waiting = asker_of(store, llm)
    events: list[tuple[str, dict]] = []
    assert asker.ask("water?", [], lambda n, d: events.append((n, d)), stop=lambda: GONE)
    waiting.pop()(llm)
    assert llm.prompts == []  # the model never read it
    assert events == [("error", {"error": STOPPED[GONE], "code": "stopped"})]
    store.close()


def test_a_question_told_to_stop_while_planned_never_asks_for_the_answer(tmp_path: Path) -> None:
    store = stocked_store(tmp_path)
    llm = Writing()
    asker, waiting = asker_of(store, llm)
    events: list[tuple[str, dict]] = []
    stop = lambda: GONE if llm.prompts else None  # noqa: E731
    assert asker.ask("water?", [], lambda n, d: events.append((n, d)), stop=stop)
    waiting.pop()(llm)
    assert len(llm.prompts) == 1 and llm.wrote == 0  # the plan's prompt only
    assert llm.planned == 1  # stopped at the plan's next piece, not after the whole plan
    assert [n for n, _ in events] == ["error"]
    store.close()


def free_places(hub) -> bool:
    """Whether every place for a question is free again."""
    taken = 0
    while hub.asks.acquire(blocking=False):
        taken += 1
    for _ in range(taken):
        hub.asks.release()
    return taken == web_server.MAX_ASKS


def test_the_page_closing_stops_the_answer_and_frees_its_place(tmp_path: Path) -> None:
    store = stocked_store(tmp_path)
    server, hub, pipeline = llm_server(store)
    llm = Writing(pause=0.02)  # 8 s for the whole answer
    hub.asker, _ = asker_of(store, llm, run_now=True)
    body = json.dumps({"question": "water?"}).encode()
    try:
        with socket.create_connection(server.server_address, timeout=10) as s:
            s.sendall(
                b"POST /api/ask HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Wavescribe: 1\r\n"
                b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s"
                % (len(body), body)
            )
            got = b""
            while b"event: text" not in got:
                got += s.recv(4096)
        # The page closed: the model stops within a few pieces, not after the 400.
        until(lambda: free_places(hub))
        until(llm.ended.is_set)  # and writes no more
        assert llm.wrote < 50
    finally:
        hub.close()
        pipeline.stop()
        server.shutdown()
        store.close()


def test_a_question_out_of_time_says_it_was_stopped_and_frees_its_place(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    store = stocked_store(tmp_path)
    server, hub, pipeline = llm_server(store)
    monkeypatch.setattr(web_server, "ASK_TIMEOUT_S", 0.6)
    caplog.set_level("INFO", logger="wavescribe.ask")
    llm = Writing(pause=0.02)
    hub.asker, _ = asker_of(store, llm, run_now=True)
    try:
        resp = post_question(server, {"X-Wavescribe": "1"})
        text = resp.read().decode()
        last = json.loads(text.rsplit("event: error\ndata: ", 1)[1].split("\n")[0])
        assert last["code"] == "timeout"
        assert last["error"].startswith("The answer took longer than ")
        assert "so it was stopped there and the model went back to its other work" in last["error"]
        until(lambda: free_places(hub))
        assert llm.wrote < PIECES
        assert [f["why"] for f in logged(caplog, "ask_stopped")] == [TIME_UP]
    finally:
        hub.close()
        pipeline.stop()
        server.shutdown()
        store.close()


def test_a_question_that_never_began_says_the_model_was_busy(tmp_path: Path, monkeypatch) -> None:
    store = stocked_store(tmp_path)
    server, hub, pipeline = llm_server(store)
    monkeypatch.setattr(web_server, "ASK_TIMEOUT_S", 0.3)
    llm = Writing()
    hub.asker, waiting = asker_of(store, llm)  # the model is busy: it waits its turn
    try:
        text = post_question(server, {"X-Wavescribe": "1"}).read().decode()
        last = json.loads(text.rsplit("event: error\ndata: ", 1)[1].split("\n")[0])
        assert last["error"].startswith("No answer in ")
        assert "the model was busy with other work all that time" in last["error"]
        assert not free_places(hub)
        waiting.pop()(llm)  # its turn comes: it ends at once, and its place is free
        assert llm.prompts == [] and free_places(hub)
    finally:
        hub.close()
        pipeline.stop()
        server.shutdown()
        store.close()


def test_the_api_stops_the_answer_when_its_time_is_up(node, monkeypatch, caplog) -> None:
    hub = node.app.hub
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(web_server, "ASK_TIMEOUT_S", 0.6)
    caplog.set_level("INFO", logger="wavescribe.ask")
    llm = Writing(pause=0.02)
    monkeypatch.setattr(hub, "asker", asker_of(node.app.store, llm, run_now=True)[0])
    status, data, _ = call(node, "POST", "/ask", token(node), body={"question": "water?"})
    assert (status, data["code"]) == (504, "timeout")
    assert data["error"].startswith("The answer took longer than ")
    until(lambda: free_places(hub))
    until(llm.ended.is_set)  # it writes no more
    assert llm.wrote < PIECES
    assert [f["why"] for f in logged(caplog, "ask_stopped")] == [TIME_UP]


# -- a model stuck inside a call --------------------------------------------------------------


@pytest.fixture
def stuck():
    """A running pipeline whose language model is on a job that doesn't end until let go."""
    model = FakeTranslator()
    model.alive_at = 0.0  # type: ignore[attr-defined]
    llm = dataclasses.replace(ENTRY, name="Test LLM")
    plan = dataclasses.replace(PIPELINE_PLAN, asr={"a": PIPELINE_PLAN.asr["a"]}, mt=(llm, Path()))
    clock = FakeClock()
    made = fake_pipeline(
        [station("a")],
        plan,
        lambda r: None,
        held,
        translator_factory=lambda _e, _p: model,
        clock=clock,
    )
    pipeline = started(made, station("a"))
    entered, release = threading.Event(), threading.Event()
    assert pipeline.request_llm(lambda _llm: (entered.set(), release.wait(20)), "ask")
    assert entered.wait(5)
    try:
        yield SimpleNamespace(pipeline=pipeline, clock=clock, model=model, release=release)
    finally:
        release.set()
        pipeline.stop()


def test_a_model_without_a_word_for_five_minutes_is_said_to_be_stuck(stuck) -> None:
    p, clock = stuck.pipeline, stuck.clock
    assert p.status()["models"]["stuck"] is None
    clock.advance(STUCK_S - 1)
    assert p.stuck() is None  # a long answer, not yet a stuck one
    clock.advance(61)
    said = modelload.stuck("Test LLM", STUCK_S + 60)
    assert p.status()["models"]["stuck"] == {
        "id": ENTRY.id,
        "name": "Test LLM",
        "for_s": 360,
        "says": said,
    }
    assert said == (
        "Test LLM hasn't answered for 6 minutes, so translations, questions and "
        "summaries wait for it. Listening and keyword alerts go on. Restart "
        "Wavescribe to get it going again."
    )
    stuck.model.alive_at = clock.monotonic()  # a word: it is writing, slowly
    assert p.stuck() is None
    clock.advance(STUCK_S)
    assert p.stuck() is not None
    stuck.release.set()  # the job ended after all
    until(lambda: p.stuck() is None)


def test_the_header_and_ask_say_a_stuck_model(node, monkeypatch) -> None:
    hub = node.app.hub
    says = modelload.stuck("Test LLM", 400)
    status = {
        "ready": True,
        "paused": False,
        "stations": {},
        "models": {"retry": {}, "stuck": {"says": says}},
    }
    assert hub.condition_now(status=status) == ("problem", says)
    assert web_server.stuck_model(status, here=False) == (
        "The Wavescribe machine's language model isn't answering"
    )
    monkeypatch.setattr(hub, "llm_available", lambda: True)
    monkeypatch.setattr(hub, "asker", object())
    monkeypatch.setattr(hub.pipeline, "stuck", lambda: {"says": says})
    assert hub.ask_unavailable() == says
    status_code, data, _ = call(node, "POST", "/ask", token(node), body={"question": "water?"})
    assert (status_code, data["code"], data["error"]) == (409, "no_model", says)
    assert hub.state()["ask_code"] == "no_model"
    # Questions that go where the person chose don't wait for the stuck built-in model.
    assistant: Any = node.app.assistant
    monkeypatch.setattr(assistant, "source", lambda: SimpleNamespace(where="elsewhere"))
    assert hub.ask_unavailable() is None
