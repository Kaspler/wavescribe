# SPDX-License-Identifier: Apache-2.0
"""Alerts as a running Wavescribe raises them from what a station says, read back through
/api/v1, the rules set there too: a story repeated on air is one alert with its mentions
counted; **Mentions before alerting** holds it at low until it is repeated that often; **More
severe near** raises a match one level where a place of the rule's is named
(docs/FEATURES.md, Get alerts)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from tests.support.app import Running, make_app
from tests.support.audio import silence, tone
from tests.support.pipeline import FakeTranscriber
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.asr import Transcript

THRICE = np.concatenate([silence(0.5)] + [np.concatenate([tone(2), silence(1)])] * 3)


class SaysAPlace(FakeTranscriber):
    def transcribe(self, samples, language):
        return Transcript("Corte de água amanhã em Vila Exemplo.", language, self.model_id)


def rules(node: Running, *added: dict) -> None:
    admin = token(node, "admin")
    for rule in added:
        status, out, _ = call(node, "POST", "/rules", admin, rule)
        assert status == 200, out


def on_air(node: Running, times: int) -> int:
    """Station a says its line ``times`` times or more, then is stopped: how often it said it."""
    control = token(node, "control")
    assert call(node, "POST", "/stations/a/start", control)[0] == 200
    wait_for(
        lambda: node.app.store.count().get("a", 0) >= times,
        what=f"a said it fewer than {times} times",
    )
    assert call(node, "POST", "/stations/a/stop", control)[0] == 200
    wait_for(lambda: not node.app.running(), what="a didn't stop")
    return node.app.store.count()["a"]


def raised(node: Running) -> dict[str, tuple[str, int]]:
    """Each rule's alert as the API gives it: its severity and mentions."""
    status, out, _ = call(node, "GET", "/alerts", token(node, "read"))
    assert status == 200, out
    got = [(a["rule"], (a["severity"], a["mentions"])) for a in out["alerts"]]
    assert len(got) == len(dict(got)), got  # one alert a rule
    return dict(got)


def test_a_story_repeated_on_air_is_one_alert_with_its_mentions_counted(tmp_path: Path) -> None:
    node = Running(make_app(tmp_path, audio=THRICE))
    try:
        said = on_air(node, 3)
        wait_for(
            lambda: raised(node) == {"water": ("high", said)},
            what="not one alert with each mention counted",
        )
    finally:
        node.close()


def test_an_alert_waits_at_low_until_its_story_is_repeated_that_often(tmp_path: Path) -> None:
    node = Running(make_app(tmp_path, audio=THRICE))
    try:
        often = {"topics": ["water"], "severity": "high"}
        rules(node, {"id": "twice", **often, "min_mentions": 2})
        rules(node, {"id": "rarely", **often, "min_mentions": 50})
        said = on_air(node, 3)
        wait_for(
            lambda: (
                raised(node)
                == {"water": ("high", said), "twice": ("high", said), "rarely": ("low", said)}
            ),
            what="not held at low until repeated that often",
        )
    finally:
        node.close()


def test_a_place_of_the_rules_named_raises_its_alert_one_level(tmp_path: Path) -> None:
    node = Running(make_app(tmp_path, transcriber=SaysAPlace))
    try:
        rules(
            node,
            {"id": "anywhere", "topics": ["water"], "severity": "medium"},
            {"id": "near", "topics": ["water"], "severity": "medium", "near": ["local"]},
        )
        on_air(node, 1)
        severities = {"anywhere": "medium", "near": "high"}
        wait_for(
            lambda: {k: raised(node).get(k, ("",))[0] for k in severities} == severities,
            what="the place named didn't raise near's alert one level",
        )
    finally:
        node.close()
