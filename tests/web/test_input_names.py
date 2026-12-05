# SPDX-License-Identifier: Apache-2.0
"""An input device's name stays on this machine: the page here and admin tokens used here read
it, and every other reader (a control or read token, an admin token from another machine, the
feed another machine follows) reads the station's own name and no device. A station made on an
input with no name of its own is called by what it is, never by its device's name. The rows
are kept in ``input_names.txt``, chosen by hand and never regenerated (tests/support/matrix.py)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support import matrix
from tests.support.app import Running, make_app
from tests.support.sound import StandIn, tone
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.sources import open_source

ROWS = Path(__file__).with_name("input_names.txt")
DEVICES = ("USB Audio Device", "Desk Microphone")
ELSEWHERE = {"X-Forwarded-For": "192.0.2.7"}  # through a proxy: another machine's request
SECOND = {"input": "USB Audio Device", "language": "fr"}  # the porch's input again
PORCH = {"id": "porch", "name": "Porch", "language": "es", "input": "USB Audio Device"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Running, StandIn]]:
    stand_in = StandIn(tmp_path, monkeypatch)
    stand_in.plug("mic-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    stand_in.plug("mic-2", "Headset Microphone", samples=tone(-20), transport="usb")
    stand_in.plug("line-1", "Line In", samples=tone(-20))
    r = Running(make_app(tmp_path, stations={"station": [PORCH]}, source=open_source))
    yield r, stand_in
    r.close()


def named(got: object) -> str:
    text = json.dumps(got, ensure_ascii=False)
    return "device named" if any(d in text for d in DEVICES) else "device withheld"


def test_an_input_s_name_stays_on_this_machine(home) -> None:
    r, _ = home
    admin, control, read = token(r, "admin"), token(r, "control"), token(r, "read")
    far = token(r, "admin", remote=True)  # an admin token made for use from other machines
    # The porch's input is never plugged in: it says so when started.
    assert r.call("POST", "/api/v1/stations/porch/start", {})[0] == 200
    wait_for(lambda: r.app.stations_view()[0].get("reason"), what="the porch says why")
    auth = {"Authorization": f"Bearer {read}"}
    got = {
        "page here     station": named(r.call("GET", "/api/v1/stations/porch")[1]),
        "admin token   station": named(call(r, "GET", "/stations/porch", admin)[1]),
        "admin elsewhere station": named(
            call(r, "GET", "/stations/porch", far, headers=ELSEWHERE)[1]
        ),
        "control token station": named(call(r, "GET", "/stations/porch", control)[1]),
        "read token    station": named(call(r, "GET", "/stations/porch", read)[1]),
        "control token change": named(
            call(r, "POST", "/stations/porch", control, {"name": "Porch radio"})[1]
        ),
        "feed          stations": named(r.call("GET", "/feed/v1/stations", headers=auth)[1]),
        "read token    status": named(call(r, "GET", "/status", read)[1]),
        "admin token   inputs": named(call(r, "GET", "/inputs", admin)[1]),
        "admin elsewhere inputs": str(call(r, "GET", "/inputs", far, headers=ELSEWHERE)[0]),
        "admin elsewhere input test": str(
            call(r, "POST", "/inputs/line-in/test", far, headers=ELSEWHERE)[0]
        ),
        "control token taken": named(call(r, "POST", "/stations", control, SECOND)[1]),
        "control token inputs": str(call(r, "GET", "/inputs", control)[0]),
        "control token input test": str(call(r, "POST", "/inputs/line-in/test", control)[0]),
    }
    for device in ("Desk Microphone", "Headset Microphone", "Line In"):
        body = {"input": device, "language": "fr", "start": False}
        status, out, _ = call(r, "POST", "/stations", control, body)
        assert status == 200, out
        got[f"new station on {device}"] = out["name"]
    body = {"leaves": False}
    switch = call(r, "POST", "/stations/microphone/microphone", far, body, headers=ELSEWHERE)
    got["admin elsewhere switch"] = f"{switch[0]} {switch[1]['code']}"
    rows = [f"{way:28} {what}" for way, what in got.items()]
    assert matrix.chosen(ROWS, rows) == []
