# SPDX-License-Identifier: Apache-2.0
"""A language model that is set up but couldn't be loaded (out of memory, its files damaged or
gone): whatever waited for it (a question, a summary, a rule's check, a keyword hit's check,
suggested words) says so at once, in plain words, never after its time ran out and never as
"the model was busy"; a rule's check it cost counts as a possibly missed alert."""

from __future__ import annotations

import dataclasses
import http.client
import json
import time
from pathlib import Path

import pytest

from tests.test_api_v1 import call, token
from tests.test_api_v1 import node as node  # a fixture
from tests.test_ask import llm_server, post_question, stocked_store
from tests.test_digest import NOW, STATIONS, talk
from tests.test_digest_web import LOCAL
from tests.test_pipeline import ENTRY, PLAN, fake_pipeline
from tests.test_store import result
from tests.test_translation_pause import held, started
from tests.test_unverified import rule as keyword_rule
from wavescribe import modelload
from wavescribe.ask import Asker
from wavescribe.digest import Digester, NoModel, model_of
from wavescribe.rules import Hit, LlmRule, suggest
from wavescribe.rules.llm import LlmRuleChecker
from wavescribe.store import Store

LLM = dataclasses.replace(ENTRY, name="Test LLM")
OOM = "[metal::malloc] Attempting to allocate 9000000000 bytes which is greater than the maximum"
SAYS = "there wasn't enough free memory to load Test LLM"


def until(done, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.01)


@pytest.fixture
def broken():
    """A running pipeline whose LLM fails to load for want of memory, every time it is tried."""
    tried: list[int] = []

    def load(_entry, _path):
        tried.append(1)
        raise RuntimeError(OOM)

    a = PLAN.asr["a"]
    plan = dataclasses.replace(PLAN, asr={"a": a}, mt=(LLM, Path()))
    from tests.test_pipeline import station

    pipeline = started(fake_pipeline([station("a")], plan, lambda r: None, held,
                                     translator_factory=load), station("a"))  # fmt: skip
    pipeline.tried = tried  # type: ignore[attr-defined]
    try:
        yield pipeline
    finally:
        pipeline.stop()


def test_a_question_ends_at_once_saying_why_the_model_isnt_there(tmp_path: Path, broken) -> None:
    store = stocked_store(tmp_path)
    events: list[tuple[str, dict]] = []
    asker = Asker(store, list(STATIONS), broken.request_llm)
    began = time.monotonic()
    assert asker.ask("water?", [], lambda name, data: events.append((name, data)))
    until(lambda: events)
    assert time.monotonic() - began < 5  # not the 180 s a question may wait
    name, data = events[0]
    assert name == "error" and data["code"] == "no_model"
    assert data["error"].startswith(f"The question couldn't be answered. T{SAYS[1:]}")
    assert "stop a station or close other programs" in data["error"]
    assert "metal" not in data["error"] and "allocate" not in data["error"]  # not the exception's
    assert broken.tried  # it was tried for the question
    store.close()


def test_questions_the_model_couldnt_take_never_use_up_the_places_to_ask(tmp_path: Path) -> None:
    store = stocked_store(tmp_path)
    server, hub, pipeline = llm_server(store)

    def no_model_at_all(run, no_model=None, **_):
        no_model(SAYS)  # as the pipeline tells it, from its thread
        return True

    hub.asker = Asker(store, list(STATIONS), no_model_at_all)
    try:
        for _ in range(5):  # more than the questions that may wait at once
            resp = post_question(server, {"X-Wavescribe": "1"})
            assert resp.status == 200
            text = resp.read().decode()
            assert "event: error" in text and '"code": "no_model"' in text and SAYS[1:] in text
    finally:
        hub.close()
        pipeline.stop()
        server.shutdown()
        store.close()


def test_a_summary_ends_at_once_saying_why(tmp_path: Path, broken) -> None:
    store = Store(tmp_path / "w.db")
    talk(store, "a", NOW - 50 * 60, NOW)
    d = Digester(store, lambda: STATIONS, home=lambda: "en", clock=lambda: NOW,
                 **model_of(broken))  # fmt: skip
    began = time.monotonic()
    with pytest.raises(NoModel) as e:
        d.run(d.request({"minutes": 60, "language": "en"}))
    assert time.monotonic() - began < 10  # not the ten minutes a summary may wait
    assert str(e.value).startswith(f"the digest couldn't be made. T{SAYS[1:]}")
    store.close()


def test_a_rule_in_words_that_couldnt_be_checked_is_a_possibly_missed_alert(broken) -> None:
    rules = [LlmRule("evacuation", "they tell people to leave an area", "high")]
    checker = LlmRuleChecker(lambda: rules, broken.request_llm, lambda r, hits: None,
                             interval_s=30, max_chars=200, clock=lambda: 0.0,
                             timer=False, has_llm=lambda: True)  # fmt: skip
    checker.on_transcript(result("a", "Os moradores devem sair da zona.", 100.0))
    checker.flush("a")
    until(lambda: checker.status()["error"])
    assert checker.status()["error"].startswith(f"rules in words couldn't be checked: {SAYS}")
    status = broken.status()
    assert status["stations"]["a"]["dropped"]["rules"] == 1  # counted against the station
    assert "Too many stations" not in str(status["load"])  # not blamed on the machine's load


def test_a_keyword_hits_check_is_unanswered_at_once_with_why(broken) -> None:
    handed: list = []
    checker = LlmRuleChecker(lambda: [], broken.request_llm, lambda r, hits: handed.extend(hits),
                             timer=False, has_llm=lambda: True)  # fmt: skip
    checker.verify_timeout_s = 60.0  # it must not be the timeout that answers
    hit = Hit("bridge", "high", ["puente cerrado"], [], [], again=True)
    checker.verify(result("a", "El puente cerrado desde ayer.", 1.0, "es-ES"), hit,
                   keyword_rule("announce"))  # fmt: skip
    until(lambda: handed)
    assert checker.status()["verify"]["not_run"]["no_model"] == 1
    assert checker.status()["verify"]["not_run"]["timeout"] == 0
    assert handed[0].reason.startswith(f"not checked by the LLM: {SAYS}")


def test_suggested_words_say_why_for_every_language(broken) -> None:
    out = suggest.suggest(lambda run, **how: broken.request_llm(run, "suggest", 0.4, **how),
                          ["bridge closed"], ["de", "fr"])  # fmt: skip
    assert out["count"] == 0
    assert [e["why"] for e in out["languages"].values()] == ["no_model", "no_model"]
    assert all(SAYS in e["message"] for e in out["languages"].values())
    assert SAYS in out["message"]


@pytest.mark.parametrize(
    ("error", "gone", "why"),
    [
        (MemoryError(), False, modelload.MEMORY),
        (RuntimeError(OOM), False, modelload.MEMORY),
        (RuntimeError("std::bad_alloc"), False, modelload.MEMORY),
        (FileNotFoundError("config.json"), False, modelload.FILES),
        (json.JSONDecodeError("Expecting value", "", 0), False, modelload.FILES),
        (RuntimeError("Error while deserializing header: HeaderTooLarge"), False, modelload.FILES),
        (ValueError("Missing parameters: lm_head.weight."), False, modelload.FILES),
        (FileNotFoundError("model.safetensors"), True, modelload.GONE),
        (RuntimeError("[metal::malloc] out of memory"), True, modelload.MEMORY),
        (ValueError("Model type qwen9 not supported."), False, modelload.OTHER),
    ],
)
def test_why_a_model_couldnt_be_loaded_is_said_plainly(tmp_path: Path, error, gone, why) -> None:
    path = tmp_path / ("gone" if gone else "")
    assert modelload.cause(error, path) == why
    said = modelload.sentence("Test LLM", why)
    assert "Test LLM" in said and not (str(error) and str(error) in said)


def test_a_cause_wrapped_in_another_error_is_still_found() -> None:
    try:
        try:
            raise MemoryError
        except MemoryError as inner:
            raise RuntimeError("loading failed") from inner
    except RuntimeError as outer:
        assert modelload.cause(outer) == modelload.MEMORY


def test_the_page_and_the_api_answer_no_model_with_the_plain_words(node, monkeypatch) -> None:
    """The page's /api/digest, and /api/v1's /ask and /digest: 409 ``no_model`` (not no_llm,
    whose answer offers a download), with the sentence."""
    import wavescribe.web.digest as page_digest

    def tell(run, given_up=None, no_model=None, **_):
        (no_model or run.no_model)(SAYS)  # a question's, or a digest call's (Call.no_model)
        return True

    hub = node.app.hub
    store = node.app.store
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(page_digest, "unavailable", lambda hub: None)
    monkeypatch.setattr(hub, "asker", Asker(store, list(node.app.config.stations), tell))
    monkeypatch.setattr(hub, "digester", Digester(store, lambda: node.app.config.stations, tell,
                                                  home=lambda: "en"))  # fmt: skip
    talk(store, "a", time.time() - 50 * 60, time.time())
    control = token(node, "control")
    for path, body in (("/ask", {"question": "water?"}), ("/digest", {"minutes": 60})):
        status, data, _ = call(node, "POST", path, control, body=body)
        assert (status, data["code"]) == (409, "no_model"), path
        assert SAYS[1:] in data["error"]
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("POST", "/api/digest", json.dumps({"minutes": 60}), LOCAL)
    resp = conn.getresponse()
    data = json.loads(resp.read())
    assert (resp.status, data["code"]) == (409, "no_model") and SAYS[1:] in data["error"]
