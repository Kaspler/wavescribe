# SPDX-License-Identifier: Apache-2.0
"""What Ask and summaries say when they can't go ahead, as a newcomer reads it, on the page, in
the API and on the command line alike: the page's own words when no model runs; a question
refused for now says which limit it met (``limit``); the three digests not found say which
(``missing``); one made already says there is nothing to cancel; anything unexpected is the
same plain sentence here and elsewhere, with what went wrong in the log only; a cause joins
after a full stop, never a second colon; and a question waiting for the model to load is told
so while it waits."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.web.test_api_v1 import node as node  # a fixture
from tests.web.test_digest_web import LOCAL
from wavescribe import modelload
from wavescribe.ask import UNANSWERED, unanswered
from wavescribe.digest import not_made
from wavescribe.web import digest as page_digest
from wavescribe.web import server as web_server

CAUSES = [
    modelload.sentence("Test LLM", why)
    for why in (modelload.MEMORY, modelload.GONE, modelload.FILES, modelload.OTHER)
]


@pytest.mark.parametrize("cause", CAUSES)
def test_a_cause_comes_after_a_full_stop_never_a_second_colon(cause: str) -> None:
    said = unanswered(cause)
    assert said.startswith(f"{UNANSWERED} {cause[:1].upper()}{cause[1:]}")
    assert said.count(":") == cause.count(":") and said.endswith(".") and ".." not in said
    made = not_made(cause)
    assert made.startswith("the digest couldn't be made. ")
    assert made.count(":") == cause.count(":")  # the page ends it as a sentence (asSentence)


def test_no_model_running_is_said_as_the_page_says_it() -> None:
    for said in (web_server.ASK_NO_LLM, page_digest.NO_LLM):
        assert "the translation model, and none is running" in said
        assert "LLM" not in said and "qwen" not in said.lower() and "loaded" not in said
        assert said.endswith("download it under Settings → Languages on the Wavescribe machine")
        assert said[:1].islower() and not said.endswith(".")  # the page puts it in its sentence


def page_ask(node) -> tuple[int, dict]:
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("POST", "/api/ask", json.dumps({"question": "water?"}), LOCAL)
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read())


class Full:
    """An Asker the model can't take a question from: its line is full."""

    def ask(self, *_a, **_k) -> bool:
        return False


def test_a_question_refused_for_now_says_which_limit(node, monkeypatch) -> None:
    hub = node.app.hub
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(hub, "asker", Full())
    status, data = page_ask(node)
    assert (status, data["code"], data["limit"]) == (409, "busy", "model")
    assert data["error"] == web_server.ASK_MODEL_FULL["error"] and "queue" not in data["error"]
    status, data, _ = call(node, "POST", "/ask", token(node), body={"question": "water?"})
    assert (status, data["code"], data["limit"]) == (429, "busy", "model")
    taken = 0
    while hub.asks.acquire(blocking=False):  # every place for a question is taken
        taken += 1
    try:
        status, data = page_ask(node)
        assert (status, data["code"], data["limit"]) == (429, "busy", "questions")
        assert data["error"].startswith("Several questions are already waiting for the model, ")
        status, data, _ = call(node, "POST", "/ask", token(node), body={"question": "water?"})
        assert (status, data["code"], data["limit"]) == (429, "busy", "questions")
    finally:
        for _ in range(taken):
            hub.asks.release()


def page_post(node, path: str, body: object = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("POST", path, json.dumps(body or {}), LOCAL)
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read())


def page_get(node, path: str) -> tuple[int, dict]:
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("GET", path, headers=LOCAL)
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read())


def test_the_three_digests_not_found_say_which(node) -> None:
    rid = "a1b2c3d4-unknown"
    status, data, _ = call(node, "POST", f"/digest/{rid}/cancel", token(node))
    assert (status, data["code"], data["missing"]) == (404, "not_found", "making")
    assert data["error"] == page_digest.NOT_MADE and "finished already" in data["error"]
    status, data, _ = call(node, "GET", "/digests/987654", token(node))
    assert (status, data["code"], data["missing"]) == (404, "not_found", "summary")
    status, data, _ = call(node, "POST", "/digest/speak", token(node, "control"), body={"id": rid})
    assert (status, data["code"]) == (404, "not_found") and data["missing"] == "kept"
    assert page_post(node, f"/api/digest/{rid}/cancel")[1]["missing"] == "making"
    assert page_get(node, "/api/digest/past/987654")[1]["missing"] == "summary"
    assert page_post(node, "/api/digest/speak", {"id": rid})[1]["missing"] == "kept"


def test_cancelling_one_made_already_says_there_is_nothing_to_cancel(node, monkeypatch) -> None:
    hub = node.app.hub
    if hub.digester is None:
        pytest.skip("no digester in this run")
    monkeypatch.setattr(hub.digester, "cancel", lambda *_a, **_k: "finished")
    rid = "a1b2c3d4-finished"
    status, data, _ = call(node, "POST", f"/digest/{rid}/cancel", token(node))
    assert (status, data["code"], data["error"]) == (409, "finished", page_digest.FINISHED)
    status, data = page_post(node, f"/api/digest/{rid}/cancel")
    assert (status, data["code"], data["error"]) == (409, "finished", page_digest.FINISHED)
    assert "nothing to cancel" in page_digest.FINISHED


SAYS_LOADING = "Test LLM is loading, which takes a minute or so; the answer begins once it's ready."


@pytest.mark.parametrize("from_the_start", [True, False])
def test_a_question_waiting_for_the_model_to_load_is_told_so(
    node, monkeypatch, from_the_start
) -> None:
    """At once when the model is loading as the question comes; else at the next look."""
    hub = node.app.hub
    says = SAYS_LOADING
    looks: list[int] = []

    def loading() -> str | None:
        looks.append(1)
        return says if from_the_start or len(looks) > 1 else None

    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(hub, "model_loading", loading)
    monkeypatch.setattr(web_server, "ASK_LOOK_S", 60.0 if from_the_start else 0.05)
    began = threading.Event()

    class Waiting:
        def ask(self, question, history, emit, *, exports=None, stop=None) -> bool:
            def later() -> None:
                began.wait(10)
                emit("done", {"model": "m"})

            threading.Thread(target=later, daemon=True).start()
            return True

    monkeypatch.setattr(hub, "asker", Waiting())
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("POST", "/api/ask", json.dumps({"question": "water?"}), LOCAL)
    resp = conn.getresponse()
    got = b""
    while b"event: waiting" not in got:
        got += resp.fp.readline()
    data = json.loads(resp.fp.readline().decode().removeprefix("data: "))
    assert data == {"says": says}
    began.set()
    rest = resp.read().decode()
    assert "event: done" in rest and rest.count("event: waiting") == 0  # said once


def test_the_pipeline_names_the_language_model_while_it_loads_and_no_other() -> None:
    import dataclasses

    from tests.pipeline.test_pipeline import (
        ENTRY,
        PLAN,
        FakeTranscriber,
        FakeTranslator,
        fake_pipeline,
        run_in_background,
        station,
    )
    from tests.pipeline.test_translation_pause import held

    llm = dataclasses.replace(ENTRY, id="llm", name="Test LLM")
    plan = dataclasses.replace(PLAN, asr={"a": PLAN.asr["a"]}, mt=(llm, Path()))
    loading = {"asr": threading.Event(), "mt": threading.Event()}
    go = {"asr": threading.Event(), "mt": threading.Event()}

    def slow(kind: str, made):
        def load(_entry, _path):
            loading[kind].set()
            go[kind].wait(10)
            return made()

        return load

    p = fake_pipeline(
        [station("a")],
        plan,
        lambda r: None,
        held,
        transcriber_factory=slow("asr", FakeTranscriber),
        translator_factory=slow("mt", FakeTranslator),
    )
    assert p.llm_loading() is None
    run_in_background(p)
    try:
        wait_for(loading["asr"].is_set, what="the speech model was never loaded")
        assert p.status()["models"]["loading"] == ENTRY.id  # another model: not the LLM
        assert p.llm_loading() is None
        go["asr"].set()
        wait_for(loading["mt"].is_set, what="the language model was never loaded")
        assert p.llm_loading() == "Test LLM" and p.status()["models"]["loading"] == "llm"
        go["mt"].set()
        wait_for(lambda: p.llm_loading() is None, what="still said to be loading once loaded")
    finally:
        for event in go.values():
            event.set()
        p.stop()
