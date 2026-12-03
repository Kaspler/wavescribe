# SPDX-License-Identifier: Apache-2.0
"""A rule in plain language, in a running Wavescribe: the local model (a stand-in here) judges
what a station said, and its match is an alert with the model's reason."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from tests.support.app import Running, make_app
from tests.support.pipeline import FakeTranslator
from tests.support.wait import wait_for

REASON = "people are told to leave"


class JudgingLlm(FakeTranslator):
    """Translates as the stand-in does, and as the local model finds rule "evac" in line 1."""

    model_id = "judge"

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        if "Rules (id: what to alert about)" in messages[-1]["content"]:
            return (
                '[{"rule": "evac", "line": 1, "words": ["Corte de água amanhã"], '
                f'"reason": "{REASON}"}}]'
            )
        return f'{{"real": true, "reason": "{REASON}"}}'


def test_a_plain_language_rule_is_judged_by_the_local_model_and_is_an_alert(
    tmp_path: Path,
) -> None:
    node = Running(make_app(tmp_path, translator=JudgingLlm))
    hub = node.app.hub
    writer = dataclasses.replace(hub.plan.mt[0], backend="mlx-lm")  # a translator that writes
    hub.plan = dataclasses.replace(hub.plan, mt=(writer, Path()))
    node.app.llm_rules.interval_s = 1.0  # a pass a second, not every 45 s
    try:
        rule = {
            "id": "evac",
            "kind": "llm",
            "prompt": "people are told to leave",
            "severity": "high",
        }
        status, view = node.call("POST", "/api/v1/rules", rule)
        assert status == 200, view
        assert node.call("POST", "/api/v1/stations/a/start")[0] == 200

        def evac() -> dict | None:
            alerts = node.call("GET", "/api/v1/alerts")[1]["alerts"]
            return next((a for a in alerts if a["rule"] == "evac"), None)

        alert = wait_for(evac, 30)
        assert (alert["kind"], alert["severity"], alert["reason"]) == ("llm", "high", REASON)
        assert alert["station"]["id"] == "a" and alert["text"] == "Corte de água amanhã"
    finally:
        node.close()
