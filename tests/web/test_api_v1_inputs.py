# SPDX-License-Identifier: Apache-2.0
"""``/api/v1/inputs``, on stand-in inputs (tests/support/sound.py): listing this machine's sound
inputs asks nothing, testing one says how loud it is and keeps nothing, and each refusal the
test route declares is given with its code and what to do."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.sound import StandIn, tone
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe import sound_input, terms
from wavescribe.platform import sound
from wavescribe.web.v1.table import ROUTES

STATIONS = {
    "station": [
        {"id": "kitchen", "name": "Kitchen radio", "language": "es", "input": "USB Audio Line In"}
    ]
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Running, StandIn]]:
    stand_in = StandIn(tmp_path, monkeypatch)
    stand_in.plug("usb-1", "USB Audio Line In", samples=tone(-20))
    stand_in.plug("mic-1", "Desk Microphone", samples=tone(-70), transport="builtin")
    r = Running(make_app(tmp_path, stations=STATIONS))
    yield r, stand_in
    r.close()


def test_the_inputs_are_listed_with_a_guess_and_the_station_on_each(home) -> None:
    r, stand_in = home
    stand_in.allow(sound.ASK)
    stand_in.plug("usb-2", "USB Audio Device", samples=tone(-20), transport="usb")
    status, out, _ = call(r, "GET", "/inputs", token(r, "admin"))
    assert status == 200, out
    assert out["recording"] == "ask"  # read, never asked
    # what the person is told before choosing, in the server's words: the page has no copy
    assert out["says"] == {"room": sound_input.ROOM_SAYS, "cable": sound_input.CABLE_SAYS}
    # Who may say it is a cable: a line input is one already; an unsure one, the person adding
    # it; one that sounds like a microphone, only an admin's own call.
    assert [(i["id"], i["via"], i["cable"], i["station"]) for i in out["inputs"]] == [
        ("usb-audio-line-in", "cable", "line", "kitchen"),
        ("desk-microphone", "microphone", "admin", None),
        ("usb-audio-device", "microphone", "yours", None),
    ]
    status, out, _ = call(r, "GET", "/inputs", token(r, "control"))
    assert status == 403 and out["code"] == "scope"  # named by what is plugged in here


def test_testing_an_input_says_how_loud_it_is(home, caplog: pytest.LogCaptureFixture) -> None:
    r, _ = home
    admin, route = token(r, "admin"), "POST /api/v1/inputs/{id}/test 200"
    with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
        status, out, _ = call(r, "POST", "/inputs/usb-audio-line-in/test", admin)
        wait_for(lambda: audited(caplog, route, "act=input_test"), what="the test audited")
    assert status == 200, out
    assert (out["level"], out["says"], out["heard_s"]) == (
        "good",
        sound_input.LEVEL_SAYS["good"],
        10.0,
    )
    assert -21 < out["level_db"] < -19 and out["via"] == "cable"
    status, out, _ = call(r, "POST", "/inputs/desk-microphone/test", admin)
    assert (status, out["level"], out["via"]) == (200, "silent", "microphone")


def test_each_refusal_of_testing_an_input_has_its_code(home) -> None:
    r, stand_in = home
    admin, path = token(r, "admin"), "/inputs/usb-audio-line-in/test"
    status, out, _ = call(r, "POST", "/inputs/radio-in-the-shed/test", admin)
    assert (status, out["code"]) == (404, "not_found")
    stand_in.allow(sound.REFUSED)
    status, out, _ = call(r, "POST", path, admin)
    assert (status, out["code"], out["error"]) == (
        409,
        "microphone_refused",
        sound_input.refused_says(),
    )
    stand_in.allow(sound.ASK)
    status, out, _ = call(r, "POST", path, admin)
    assert (status, out["code"], out["error"]) == (409, "microphone_ask", sound_input.ask_says())
    stand_in.allow(sound.ALLOWED)
    stand_in.plug("usb-1", "USB Audio Line In", samples=tone(-20), speed=2.0)
    threading.Timer(1.0, stand_in.unplug, ("usb-1",)).start()
    status, out, _ = call(r, "POST", path, admin)
    assert (status, out["code"]) == (409, "input_gone") and "Nothing was kept" in out["error"]


def test_no_input_is_tested_while_listening_is_paused(home) -> None:
    r, _ = home
    admin = token(r, "admin")
    assert call(r, "POST", "/pause", admin)[0] == 200
    status, out, _ = call(r, "POST", "/inputs/usb-audio-line-in/test", admin)
    assert (status, out["code"], out["error"]) == (409, "paused", sound_input.PAUSED_TEST_SAYS)
    assert call(r, "POST", "/resume", admin)[0] == 200
    assert call(r, "POST", "/inputs/usb-audio-line-in/test", admin)[0] == 200


def test_testing_an_input_waits_for_the_terms(home, monkeypatch: pytest.MonkeyPatch) -> None:
    r, _ = home
    monkeypatch.setattr(terms, "ENFORCED", True)  # as shipped, and nothing accepted yet
    monkeypatch.delenv(terms.ENV, raising=False)
    r.app.settings.update(lambda d: (d.get("setup") or {}).pop("terms", None))
    admin = token(r, "admin")
    status, out, _ = call(r, "POST", "/inputs/usb-audio-line-in/test", admin)
    assert (status, out["code"]) == (409, "terms")
    assert call(r, "GET", "/inputs", admin)[0] == 200  # listing them stays here, asks nothing


def test_the_test_route_declares_each_refusal_it_gives() -> None:
    declared = next(x for x in ROUTES if x.name == "test_input").refusals
    assert set(declared) == {
        "not_found",
        "bad_language",
        "test_busy",
        "microphone_ask",
        "microphone_unanswered",
        "microphone_refused",
        "input_gone",
        "inputs_here_only",
        "paused",
        "terms",
    }
