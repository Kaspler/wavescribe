# SPDX-License-Identifier: Apache-2.0
"""Stations on sound inputs in a running home, on stand-in inputs (tests/support/sound.py): how
the API lists one, why one hears nothing, a microphone, which is never played and is said to
be on while it runs, and the kind of radio one hears, which the person may correct."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.audio import silence
from tests.support.kept import kept
from tests.support.sound import StandIn, tone
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe import sound_input
from wavescribe.sources import open_source

SPOKEN = np.concatenate([tone(-20, seconds=1.0), silence(1.0)])
STATIONS = {
    "station": [
        {"id": "kitchen", "name": "Kitchen radio", "language": "es", "input": "USB Audio Line In"},
        {"id": "desk", "name": "Desk", "language": "fr", "input": "Desk Microphone"},
    ]
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Running, StandIn]]:
    stand_in = StandIn(tmp_path, monkeypatch)
    stand_in.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    stand_in.plug("mic-1", "Desk Microphone", samples=SPOKEN, transport="builtin")
    r = Running(make_app(tmp_path, stations=STATIONS, source=open_source, start=["kitchen"]))
    yield r, stand_in
    r.close()


def station(r: Running, sid: str) -> dict:
    status, out = r.call("GET", f"/api/v1/stations/{sid}")
    assert status == 200, out
    return out


def test_an_input_station_is_listed_with_its_input_and_level(home) -> None:
    r, _ = home
    got = wait_for(lambda: (s := station(r, "kitchen"))["input"]["level"] and s, what="a level")
    assert (got["kind"], got["receiver"], got["running"]) == ("input", None, True)
    assert got["input"]["device"] == "USB Audio Line In" and got["input"]["via"] == "cable"
    assert got["input"]["keeps_sound"] is True and got["input"]["state"] is None
    assert got["input"]["level"] in sound_input.LEVELS and got["reason"] is None
    desk = station(r, "desk")
    assert desk["input"]["via"] == "microphone" and desk["input"]["keeps_sound"] is False
    assert desk["input"]["level"] is None and not desk["running"]  # not tested, not on
    # The page's state says cable or microphone, and whether it may be played; never the input.
    page = {s["id"]: s["input"] for s in r.app.hub.state(can_control=False)["stations"]}
    assert page == {
        "kitchen": {"via": "cable", "keeps_sound": True},
        "desk": {"via": "microphone", "keeps_sound": False},
    }


def test_an_unplugged_input_station_says_so(home) -> None:
    r, stand_in = home
    wait_for(lambda: station(r, "kitchen")["input"]["level"], what="a level")
    stand_in.unplug("usb-1")
    got = wait_for(lambda: (s := station(r, "kitchen"))["input"]["state"] and s, what="unplugged")
    assert got["input"]["state"] == sound_input.UNPLUGGED
    assert got["reason"] == sound_input.unplugged_says(sound_input.parse("USB Audio Line In"))


def test_a_microphone_is_never_played_and_is_said_on(home) -> None:
    r, _ = home
    assert r.app.hub.status()["microphone_on"] is False
    status, out = r.call("POST", "/api/v1/stations/desk/start", {})
    assert status == 200, out
    wait_for(lambda: r.app.hub.status()["microphone_on"], what="the microphone said on")
    status, said = r.call("GET", "/audio/desk.pcm")
    assert status == 409 and b"microphone" in said and b"never played" in said
    status, _ = r.call("POST", "/api/v1/stations/desk/stop", {})
    wait_for(lambda: not r.app.hub.status()["microphone_on"], what="the microphone said off")


def test_an_input_station_is_added_and_its_guess_changed(home) -> None:
    r, _ = home
    body = {"name": "Porch", "language": "de", "input": "Line In"}
    status, made = r.call("POST", "/api/v1/stations", body)
    assert status == 200, made
    assert (made["kind"], made["input"]["via"], made["privacy"]) == ("input", "cable", "broadcast")
    assert not made["running"]  # added though nothing of that name is plugged in
    change = {"input": {"device": "Line In", "via": "microphone"}}
    status, changed = r.call("POST", f"/api/v1/stations/{made['id']}", change)
    assert status == 200, changed
    assert changed["input"]["via"] == "microphone" and changed["input"]["keeps_sound"] is False


def test_an_input_station_s_kind_changes_and_never_loosens_what_was_kept(home) -> None:
    """The kind of radio an input hears is the person's to correct. Each line keeps the kind it
    was kept as, and what leaves goes by the stricter of that and the station's now: a token
    given broadcast radio alone reads neither line while the station is amateur radio's, and
    once it is broadcast again only the line kept as broadcast."""
    r, _ = home
    store, read = r.app.store, token(r, "read")
    kept(store, "kitchen", "a green door")
    status, out = r.call("POST", "/api/v1/stations/kitchen", {"privacy": "amateur"})
    assert status == 200 and out["privacy"] == "amateur", out
    kept(store, "kitchen", "a white cup", "amateur")

    def lines() -> str:
        return json.dumps(call(r, "GET", "/utterances?since=0", read)[1])

    assert "a green door" not in lines() and "a white cup" not in lines()
    status, out = r.call("POST", "/api/v1/stations/kitchen", {"privacy": "broadcast"})
    assert status == 200 and out["privacy"] == "broadcast", out
    assert "a green door" in lines() and "a white cup" not in lines()
    with sqlite3.connect(store.path) as db:
        rows = db.execute("SELECT privacy FROM segments ORDER BY id").fetchall()
    assert rows == [("broadcast",), ("amateur",)]  # each as it was kept
    status, out = r.call("POST", "/api/v1/stations/kitchen", {"privacy": "private"})
    assert status == 409 and out["code"] == "acknowledge", out  # confirmed by its own call
    status, out = r.call("POST", "/api/v1/stations/kitchen", {"privacy": "nowhere"})
    assert status == 400, out


def test_only_a_station_on_an_input_says_its_own_kind(tmp_path: Path) -> None:
    stream = {"id": "news", "name": "News", "language": "es", "stream": "http://example.test/n"}
    r = Running(make_app(tmp_path, stations={"station": [stream]}))
    try:
        status, out = r.call("POST", "/api/v1/stations/news", {"privacy": "broadcast"})
        assert status == 409 and out["error"] == "can't change privacy here", out
    finally:
        r.close()


def test_a_second_station_on_one_input_is_refused(home) -> None:
    r, _ = home
    body = {"name": "Again", "language": "es", "input": {"device": "USB Audio Line In"}}
    status, out = r.call("POST", "/api/v1/stations", body)
    assert status == 409 and out["code"] == "input_taken", out
    assert "Kitchen radio" in out["error"] and "Nothing was changed" in out["error"]
    status, out = r.call("POST", "/api/v1/stations/desk", {"input": "USB Audio Line In"})
    assert status == 409 and out["code"] == "input_taken", out
