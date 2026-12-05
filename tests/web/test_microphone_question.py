# SPDX-License-Identifier: Apache-2.0
"""The Mac's question about the microphone, on stand-in inputs (tests/support/sound.py): hello
says while something waits on it (an input station's first start, a test of the sound), which
is when the Mac app asks it; and a background service, where it can't be shown, records nothing
and says what to do. No real microphone is opened."""

from __future__ import annotations

import http.client
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.sound import StandIn, tone
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe import ready, sound_input
from wavescribe.platform import sound
from wavescribe.sources import open_source

STATIONS = {
    "station": [
        {"id": "desk", "name": "Desk", "language": "es", "input": "Desk Microphone"},
    ]
}


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StandIn:
    made = StandIn(tmp_path, monkeypatch)
    made.plug("mic-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    made.allow(sound.ASK)  # never asked yet
    return made


@pytest.fixture
def r(tmp_path: Path, stand_in: StandIn) -> Iterator[Running]:
    made = Running(make_app(tmp_path, stations=STATIONS, source=open_source))
    yield made
    made.close()


def hello(r: Running, headers: dict[str, str] | None = None) -> dict:
    conn = http.client.HTTPConnection(*r.server.server_address, timeout=15)
    conn.request("GET", "/api/hello", headers=headers or {})
    return json.loads(conn.getresponse().read())


def test_hello_says_the_question_waits_while_a_station_starts(
    r: Running, stand_in: StandIn
) -> None:
    assert hello(r)["microphone_question"] is False  # nothing asks it yet
    status, out, _ = call(r, "POST", "/stations/desk/start", token(r, "admin"), {})
    assert status == 200, out
    wait_for(lambda: hello(r)["microphone_question"], what="the question waited on")
    stand_in.allow(sound.ALLOWED)  # answered
    wait_for(lambda: not hello(r)["microphone_question"], what="no longer waited on")


def test_hello_says_the_question_waits_while_a_test_listens(r: Running, stand_in: StandIn) -> None:
    held = r.app.input_test  # a test of the sound under way
    assert held.acquire(blocking=False)
    try:
        assert hello(r)["microphone_question"] is True
        stand_in.allow(sound.REFUSED)  # answered no: nothing to ask
        assert hello(r)["microphone_question"] is False
    finally:
        held.release()
    stand_in.allow(sound.ASK)
    assert hello(r)["microphone_question"] is False  # no test now


def test_hello_to_another_machine_leaves_the_question_out(r: Running) -> None:
    held = r.app.input_test
    assert held.acquire(blocking=False)
    try:
        assert hello(r)["microphone_question"] is True  # this machine's own
        there = hello(r, {"X-Forwarded-For": "192.0.2.7"})
        assert "microphone_question" not in there and there["app"] == "wavescribe"
    finally:
        held.release()


def test_a_service_tests_no_sound_while_the_question_is_unanswered(
    r: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ready.SERVICE_ENV, "1")
    status, out, _ = call(r, "POST", "/inputs/desk-microphone/test", token(r, "admin"))
    assert (status, out["code"]) == (409, "microphone_unanswered"), out
    assert out["error"] == sound_input.unanswered_says() and "app" in out["error"]
