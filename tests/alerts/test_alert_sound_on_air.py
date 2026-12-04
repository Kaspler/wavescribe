# SPDX-License-Identifier: Apache-2.0
"""The sound an alert names, as the program that shows the notifications gets it from a running
Wavescribe (docs/FEED.md, Notifications through another program), the sound chosen through
/api/v1: Wavescribe's own for high and critical, the Mac's, or none, and none below high
(docs/FEATURES.md, Get alerts). Nothing is ever played: the test is the program, and says it
showed each one."""

from __future__ import annotations

import http.client
import json
import time
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.pipeline import FakeTranscriber
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.asr import Transcript
from wavescribe.platform import mac


class SaysAPlace(FakeTranscriber):
    def transcribe(self, samples, language):
        return Transcript("Corte de água amanhã em Vila Exemplo.", language, self.model_id)


@pytest.fixture(autouse=True)
def _never_played(monkeypatch: pytest.MonkeyPatch) -> None:
    def played(*_a, **_k):
        raise AssertionError("a sound or a voice was played")

    for name in ("play", "speak", "speak_until"):
        monkeypatch.setattr(mac, name, played)


def notifications(node: Running, many: int, within: float = 20) -> list[dict]:
    """Takes the notifications over as the Mac app does, starts station a, and says it showed
    each of the first ``many`` it gets."""
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=within)
    conn.request("GET", "/feed/v1/events?events=notify", headers={"X-Wavescribe": "1"})
    stream = conn.getresponse()
    try:
        assert stream.status == 200
        wait_for(lambda: node.call("GET", "/api/v1/hello")[1]["notifier"] == "app", what="no claim")
        assert call(node, "POST", "/stations/a/start", token(node, "control"))[0] == 200
        got: list[dict] = []
        name, deadline = None, time.monotonic() + within
        while len(got) < many and time.monotonic() < deadline:
            line = stream.readline().decode().rstrip("\n")
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: ") and name == "notify":
                got.append(json.loads(line[6:]))
                shown = node.call("POST", f"/api/v1/notify/{got[-1]['id']}/shown")
                assert shown == (200, {"shown_by": "app"}), shown
        assert len(got) == many, f"{len(got)} of {many} notifications came"
        return got
    finally:
        stream.close()
        conn.close()


def set_up(node: Running, severity: str, chosen: str) -> None:
    """A home whose line raises one alert of ``severity`` at most, each notified, with the sound
    ``chosen``."""
    admin = token(node, "admin")
    if severity == "critical":  # high, raised one level by the place named
        rule = {"id": "near", "topics": ["water"], "severity": "high", "near": ["local"]}
        assert call(node, "POST", "/rules", admin, rule)[0] == 200
    if severity == "medium":  # the home's own rule, high, off
        assert call(node, "POST", "/rules/water/enable", admin, {"on": False})[0] == 200
        rule = {"id": "talk", "topics": ["water"], "severity": "medium"}
        assert call(node, "POST", "/rules", admin, rule)[0] == 200
    body = {"actions": {s: ["notify"] for s in ("critical", "high", "medium")}, "sound": chosen}
    assert call(node, "POST", "/alerts/settings", admin, body)[0] == 200


@pytest.mark.parametrize(
    ("chosen", "severity", "sound"),
    [
        ("valve", "high", "valve-high"),
        ("valve", "critical", "valve-critical"),
        ("wood", "high", "wood-high"),
        ("wood", "critical", "wood-critical"),
        ("system", "critical", "system"),
        ("none", "critical", None),
        ("valve", "medium", None),  # below high: none, whatever is chosen
    ],
)
def test_the_sound_an_alert_names_is_the_one_chosen_for_its_severity(
    tmp_path: Path, chosen: str, severity: str, sound: str | None
) -> None:
    node = Running(make_app(tmp_path, transcriber=SaysAPlace))
    try:
        set_up(node, severity, chosen)
        [shown] = notifications(node, 1)
        assert (shown["kind"], shown["severity"], shown["sound"]) == ("alert", severity, sound)
    finally:
        node.close()
