# SPDX-License-Identifier: Apache-2.0
"""Asking for the tests: a store stocked with lines, a stand-in language model that answers, an
asker on them, and the page's server that takes a question."""

import dataclasses
import http.client
import json
from datetime import datetime
from pathlib import Path

from tests.support.app import Running, make_app
from tests.support.pipeline import result, station
from wavescribe.ask import PLAN_SYSTEM, Asker
from wavescribe.store import Store

NOW = datetime(2026, 3, 4, 12, 0).timestamp()
HOUR = 3600.0


class FakeLlm:
    """Answers the planning prompt with ``plan`` and the answer prompt with ``answer``."""

    model_id = "fake-llm"

    def __init__(self, plan: str | dict, answer: str = "Water is back on [1].") -> None:
        self.plan = plan if isinstance(plan, str) else json.dumps(plan)
        self.answer = answer
        self.prompts: list[list[dict[str, str]]] = []
        self.last_stats = {"prompt_tokens": 1}

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        self.prompts.append(messages)
        text = self.plan if messages[0]["content"] == PLAN_SYSTEM else self.answer
        if on_text:
            for i in range(0, len(text), 5):
                on_text(text[i : i + 5])
        return text


def stocked_store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "w.db")
    rows = [
        ("a", "Corte de água amanhã no centro da vila", NOW - 30 * HOUR, "Water cut tomorrow"),
        ("a", "O abastecimento de água foi reposto", NOW - 2 * HOUR, "The water supply is back"),
        ("b", "Previsão de chuva forte para a tarde", NOW - 1 * HOUR, "Heavy rain this afternoon"),
        ("b", "Água engarrafada distribuída no pavilhão", NOW - 0.5 * HOUR, "Bottled water"),
    ]
    for sid, text, t, en in rows:
        r = result(sid, text, t)
        store.add_transcript(r)
        r.translations["en"] = en
        store.add_translations(r)
    return store


def make_asker(store: Store, llm: FakeLlm) -> Asker:
    stations = [station("a"), station("b"), station("c", language="uk")]
    return Asker(store, stations, lambda run, **_: (run(llm), True)[1], clock=lambda: NOW)


def llm_node(store: Store) -> Running:
    """An app behind its server (tests/support/app.py) over ``store``, its translator an LLM."""
    node = Running(make_app(store.path.parent, "asking", store=store))
    hub = node.app.hub
    entry = dataclasses.replace(hub.plan.mt[0], backend="mlx-lm")  # an LLM translator
    hub.plan = dataclasses.replace(hub.plan, mt=(entry, Path()))
    return node


def post_question(node: Running, headers: dict[str, str]) -> http.client.HTTPResponse:
    """``POST /api/v1/ask``, the answer asked for as it is written, as the page asks."""
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=10)
    sent = {"Content-Type": "application/json", "Accept": "text/event-stream", **headers}
    conn.request("POST", "/api/v1/ask", json.dumps({"question": "water?"}), sent)
    return conn.getresponse()
