# SPDX-License-Identifier: Apache-2.0
"""A station on a microphone, heard through a stand-in input (tests/support/sound.py): the
microphone hears the room too, so what it writes down is kept and shown on this machine as its
kind of radio's is, but it leaves only once the person lets it out, by its own call. Until then
each way out gives nothing of it: a read token, the feed, its alerts, the live events another
machine follows, a push of every line and a webhook of alerts, an alert an earlier run left
waiting for a webhook, and an alert heard on it and on another station too; an admin token on
this machine reads it as the page does. A station added on an input the system can't tell is
taken as a microphone, and its answer says so. The rows are kept in ``microphone_stays.txt``,
chosen by hand and never regenerated (tests/support/matrix.py)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support import matrix
from tests.support.app import Running, make_app
from tests.support.microphone_home import (
    DESK,
    HOOK,
    LATE,
    LEFT,
    PORCH,
    PUSH,
    SPOKEN,
    Home,
)
from tests.support.sound import StandIn
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe import sound_input
from wavescribe.platform import sound

ROWS = Path(__file__).with_name("microphone_stays.txt")


def late(r: Home) -> dict[str, str]:
    """What the webhook ``late`` was sent of each alert left waiting for it."""
    wait_for(lambda: not r.app.store.outbox(), what="what waited let go")
    sent = [json.loads(b) for b in r.to(LATE)]
    out = {}
    for n, name in enumerate(LEFT):
        ev = next((e for e in sent if e.get("id") == n + 1), None)
        out[name] = "let go unsent" if ev is None else told(ev, f"{name}: corte")
    return out


def told(alert: dict, words: str) -> str:
    """An alert as it was told: with its words or without, naming the microphone or not."""
    named = [s["id"] if isinstance(s, dict) else s for s in alert.get("stations") or ()]
    said = "words quoted" if words in json.dumps(alert, ensure_ascii=False) else "words withheld"
    return f"{said}, {'desk named' if 'desk' in named else 'desk unnamed'}"


def mixed(r: Home, read: str) -> str:
    """Once an alert is heard on the porch's cable too: the feed's alert, to a read token."""
    assert r.call("POST", "/api/v1/stations/porch/start", {})[0] == 200
    store = r.app.store
    wait_for(lambda: any(len(a["stations"]) == 2 for a in store.alerts()), what="heard on both")
    auth = {"Authorization": f"Bearer {read}"}
    alerts = r.call("GET", "/feed/v1/alerts", headers=auth)[1]
    [alert] = [a for a in alerts if a["rule"] == "water"]
    return told(alert, "Corte de água")


def unsure(r: Home) -> str:
    """A station added on an input the system can't tell, its via left out: what it is taken as,
    whether the answer says so, and whether its words stay here, the desk let out or not."""
    body = {"name": "Card", "language": "pt-PT", "input": "USB Audio Device"}
    status, out, _ = call(r, "POST", "/stations", token(r, "admin"), body)
    assert status == 200, out
    said = "guess said" if out.get("guess") == sound_input.unsure_says("card") else "guess unsaid"
    hidden = out["id"] not in r.app.hub.exports().stations
    return f"{out['input']['via']}, {said}, {'kept here' if hidden else 'let out'}"


def undone(r: Home) -> str:
    """An admin counts the desk as a cable, then a control token says it is a microphone: whether
    its sound is still kept, and whether its words still leave."""
    body = {"leaves": True, "cable": True}
    assert call(r, "POST", "/stations/desk/microphone", token(r, "admin"), body)[0] == 200
    assert r.app.config.get("desk").input.keeps_sound
    change = {"input": {"via": "microphone"}}
    status, out, _ = call(r, "POST", "/stations/desk", token(r, "control"), change)
    assert status == 200, out
    kept = "sound kept" if r.app.config.get("desk").input.keeps_sound else "sound not kept"
    stays = "desk" not in r.app.hub.exports().stations
    return f"{kept}, {'words stay' if stays else 'words leave'}"


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StandIn:
    """The inputs every home here hears: a microphone, a cable and one the system can't tell."""
    made = StandIn(tmp_path, monkeypatch)
    made.plug("mic-1", "Desk Microphone", samples=SPOKEN, transport="builtin")
    made.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    made.plug("usb-2", "USB Audio Device")  # a USB sound card that doesn't say what it hears
    return made


@pytest.fixture
def homes(tmp_path: Path, stand_in: StandIn) -> Iterator[dict[str, Home]]:
    made = {
        "kept here": Home(tmp_path / "here", let_out=False),
        "let out": Home(tmp_path / "out", let_out=True),
    }
    try:
        yield made
    finally:
        for r in made.values():
            r.close()


def ways(r: Home, words: str) -> dict[str, str]:
    """What each way out gives of the microphone's line ``words`` and its alert."""
    read, admin = token(r, "read"), token(r, "admin")
    auth = {"Authorization": f"Bearer {read}"}

    def lines(tok: str) -> str:
        got = json.dumps(call(r, "GET", "/utterances", tok)[1], ensure_ascii=False)
        return "line shown" if words in got else "line withheld"

    feed = json.dumps(r.call("GET", "/feed/v1/utterances", headers=auth)[1], ensure_ascii=False)
    alerts = json.dumps(r.call("GET", "/feed/v1/alerts", headers=auth)[1])
    live = r.app.hub.for_lan(
        "utterance", {"station": "desk", "privacy": "broadcast", "text": words}
    )
    hook = r.to(HOOK)
    return {
        "read token": lines(read),
        "admin token": lines(admin),
        "feed": "line shown" if words in feed else "line withheld",
        "feed alerts": "alert shown" if '"desk"' in alerts else "alert withheld",
        "live events": "line shown" if live else "line withheld",
        "push": "line sent" if any(words in b for b in r.to(PUSH)) else "line withheld",
        "webhook": (
            "nothing sent"
            if not hook
            else "words quoted"
            if any(words in b for b in hook)
            else "words withheld"
        ),
    }


def test_a_microphone_s_words_leave_only_once_it_is_let_out(homes: dict[str, Home]) -> None:
    got = []
    for name, r in homes.items():
        words = r.heard()
        if name == "let out":
            wait_for(lambda r=r: r.to(PUSH), what="the line pushed")
        got += [f"{name:9} {way:12} {what}" for way, what in ways(r, words).items()]
        got += [f"{name:9} {'waited ' + w:12} {what}" for w, what in late(r).items()]
        got.append(f"{name:9} {'mixed feed':12} {mixed(r, token(r, 'read'))}")
        got.append(f"{name:9} {'unsure input':12} {unsure(r)}")
        got.append(f"{name:9} {'cable undone':12} {undone(r)}")
    assert matrix.chosen(ROWS, got) == []


def test_only_its_own_call_lets_a_microphone_out(
    tmp_path: Path, stand_in: StandIn, caplog: pytest.LogCaptureFixture
) -> None:
    r = Home(tmp_path / "home", let_out=False)
    try:
        admin, control = token(r, "admin"), token(r, "control")
        status, out, _ = call(r, "POST", "/stations/desk/microphone", control, {"leaves": True})
        assert (status, out["code"]) == (403, "scope"), out
        status, out, _ = call(r, "POST", "/stations/desk", admin, {"microphone_out": True})
        assert (status, out["error"]) == (409, "can't change microphone_out here"), out
        status, out, _ = call(r, "POST", "/stations/porch/microphone", admin, {"leaves": True})
        assert (status, out["code"]) == (409, "not_microphone"), out
        with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
            status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, {"leaves": True})
            route = "POST /api/v1/stations/{id}/microphone 200"
            wait_for(lambda: audited(caplog, route, "act=microphone_out"), what="audited")
        assert status == 200 and out["warning"] == sound_input.ROOM_SAYS, out
        assert out["station"]["input"]["leaves"] is True
        assert r.app.config.get("desk").microphone_out
        change = {"input": {"device": "Another Microphone", "via": "microphone"}}
        status, out, _ = call(r, "POST", "/stations/desk", admin, change)
        assert status == 200 and out["input"]["leaves"] is False, out  # another input: off
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, {"leaves": False})
        assert status == 200 and out["warning"] is None, out
    finally:
        r.close()


def test_saying_cable_never_lets_a_microphone_out(tmp_path: Path, stand_in: StandIn) -> None:
    """An input that sounds like a microphone counts as one, whatever a station's change says:
    by its name, or as the machine's own (``builtin``) where it is listed. Only an admin's own
    call counts it as a cable, with what that means said."""
    stand_in.plug("mic-2", "Headset Microphone", samples=SPOKEN, transport="usb")
    stand_in.plug("built-1", "Front", samples=SPOKEN, transport="builtin")
    r = Home(tmp_path / "home", let_out=False)
    try:
        admin, control = token(r, "admin"), token(r, "control")
        for device in ("Headset Microphone", "Front"):
            change = {"input": {"device": device, "via": "cable"}}
            status, out, _ = call(r, "POST", "/stations/porch", control, change)
            assert (status, out["code"]) == (409, "microphone_guessed"), (device, out)
            body = {"name": f"New {device}", "language": "es", "input": change["input"]}
            status, out, _ = call(r, "POST", "/stations", control, body)
            assert (status, out["code"]) == (409, "microphone_guessed"), (device, out)
        assert r.app.config.get("porch").input.device == "USB Audio Line In"  # nothing changed
        desk = r.app.config.get("desk")
        assert desk.input.microphone and not desk.input.keeps_sound
        body = {"leaves": False, "cable": True}
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, body)
        assert (status, out["code"]) == (400, "bad_request"), out
        body = {"leaves": True, "cable": True}
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, body)
        assert status == 200 and out["warning"] == sound_input.CABLE_SAYS, out
        assert out["station"]["input"]["via"] == "cable"
        assert out["station"]["input"]["keeps_sound"] is True
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, {"leaves": False})
        assert status == 200 and out["station"]["input"]["via"] == "microphone", out
    finally:
        r.close()


def test_undoing_a_cable_is_audited_with_who_undid_it(
    tmp_path: Path, stand_in: StandIn, caplog: pytest.LogCaptureFixture
) -> None:
    """A change that says the desk is a microphone again, after an admin counted it as a cable,
    names that in the API's audit line, and the switch's own log line names the token."""
    r = Home(tmp_path / "home", let_out=False)
    try:
        body = {"leaves": True, "cable": True}
        assert call(r, "POST", "/stations/desk/microphone", token(r, "admin"), body)[0] == 200
        made = r.app.create_token("test", ["control"])
        with caplog.at_level(logging.INFO):
            change = {"input": {"via": "microphone"}}
            status, out, _ = call(r, "POST", "/stations/desk", made["token"], change)
            route = "POST /api/v1/stations/{id} 200"
            wait_for(lambda: audited(caplog, route, "act=microphone_kept"), what="audited")
        assert status == 200, out
        switched = [
            getattr(rec, "fields", {})
            for rec in caplog.records
            if rec.name == "wavescribe.app" and rec.getMessage() == "microphone_out"
        ]
        assert switched[-1] == {"station": "desk", "out": False, "cable": False, "by": made["id"]}
    finally:
        r.close()


def test_a_cable_on_a_station_the_file_says_is_a_microphone_is_dropped(
    tmp_path: Path, stand_in: StandIn
) -> None:
    """An admin counted two microphones as cables; then the stations file says one of them is a
    microphone, by hand: at the next start that one's switch is dropped, its sound not kept and
    its words here, and the other, whose via the file leaves out, stays a cable."""
    said = {**DESK, "input": {"device": "Desk Microphone", "via": "microphone"}}
    head = {"id": "head", "name": "Head", "language": "es", "input": "Headset Microphone"}
    cable = {"at": 1.0, "by": "admin", "cable": True}
    switches = {
        "desk": {"device": "Desk Microphone", **cable},
        "head": {"device": "Headset Microphone", **cable},
    }
    page = {"microphone_out": switches}
    r = Running(make_app(tmp_path, stations={"station": [said, head]}, page=page))
    try:
        assert set(r.app.settings.data.get("microphone_out") or {}) == {"head"}
        assert not r.app.config.get("desk").input.keeps_sound
        assert "desk" not in r.app.hub.exports().stations
        assert r.app.config.get("head").input.keeps_sound
    finally:
        r.close()


def test_a_cable_is_refused_where_the_file_says_microphone(
    tmp_path: Path, stand_in: StandIn
) -> None:
    """Where the stations file says a station is a microphone, the file wins each time it is
    read, so an admin's cable is refused at once, nothing changed; letting it out still works."""
    said = {**DESK, "input": {"device": "Desk Microphone", "via": "microphone"}}
    r = Running(make_app(tmp_path, stations={"station": [said]}))
    try:
        admin = token(r, "admin")
        body = {"leaves": True, "cable": True}
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, body)
        assert (status, out["code"]) == (409, "file_says_microphone"), out
        assert out["error"] == sound_input.FILE_SAYS
        assert not r.app.settings.data.get("microphone_out")
        status, out, _ = call(r, "POST", "/stations/desk/microphone", admin, {"leaves": True})
        assert status == 200 and out["station"]["input"]["leaves"] is True, out
        assert not r.app.config.get("desk").input.keeps_sound
    finally:
        r.close()


def test_a_via_alone_change_changes_only_the_via(tmp_path: Path, stand_in: StandIn) -> None:
    """A change that gives ``via`` without a device keeps the station's input as it is: another
    field beside it is refused, and a station not on a sound input has no via. The card is taken
    as a microphone, kept here: only an admin here is told of it."""
    news = {"id": "news", "name": "News", "language": "es", "stream": "http://news.test/live"}
    card = {"id": "card", "name": "Card", "language": "es", "input": "USB Audio Device"}
    r = Running(make_app(tmp_path, stations={"station": [card, news]}))
    try:
        admin, control = token(r, "admin"), token(r, "control")
        change = {"input": {"via": "cable", "key": "bt-9"}}  # another input's key
        status, out, _ = call(r, "POST", "/stations/card", admin, change)
        assert (status, out["code"]) == (409, "input_device"), out
        assert r.app.config.get("card").input.key is None
        status, out, _ = call(r, "POST", "/stations/news", control, {"input": {"via": "cable"}})
        assert (status, out["code"]) == (409, "not_input"), out
    finally:
        r.close()


def test_a_key_is_kept_only_where_it_names_that_input(tmp_path: Path, stand_in: StandIn) -> None:
    """A key given with an input is kept only where the system lists it with that name now; else
    it is dropped and the input is found by its name, so a key that names another input once it
    is plugged in (a Bluetooth microphone) never takes it as a cable."""
    r = Running(make_app(tmp_path, stations={}))
    try:
        control = token(r, "control")
        heard_in = {"device": "USB Audio Device", "via": "cable", "key": "bt-9"}
        body = {"name": "Card", "language": "es", "input": heard_in}
        assert call(r, "POST", "/stations", control, body)[0] == 200
        assert r.app.config.get("card").input.key is None
        listed = {**heard_in, "key": "usb-2"}  # as the system lists it
        status, out, _ = call(r, "POST", "/stations/card", control, {"input": listed})
        assert status == 200, out
        assert r.app.config.get("card").input.key == "usb-2"
        status, out, _ = call(r, "POST", "/stations/card", control, {"input": heard_in})
        assert status == 200 and r.app.config.get("card").input.key is None, out
        stand_in.plug("bt-9", "Headset", samples=SPOKEN, transport="bluetooth")
        found = sound.find(r.app.config.get("card").input.key, "USB Audio Device")
        assert found is not None and found.key == "usb-2"  # by its name, not the headset
    finally:
        r.close()


def test_a_switch_whose_station_is_gone_at_load_is_forgotten(
    tmp_path: Path, stand_in: StandIn
) -> None:
    """A station let out, removed from the stations file by hand: at the next start its switch
    is forgotten, so a new station of that id on that input starts kept here."""
    page = {"microphone_out": {"gone": {"device": "Desk Microphone", "at": 1.0, "by": "page"}}}
    r = Running(make_app(tmp_path, stations={"station": [PORCH]}, page=page))
    try:
        assert "gone" not in (r.app.settings.data.get("microphone_out") or {})
    finally:
        r.close()


def test_an_input_left_unsaid_takes_the_whole_guess(tmp_path: Path, stand_in: StandIn) -> None:
    """A Bluetooth headset named nothing like a microphone, in the stations file with no via:
    as the system says it is connected, it counts as a microphone, its words kept here and its
    sound never kept. Added with no via, it is the same, never refused."""
    stand_in.plug("bt-1", "Headset", samples=SPOKEN, transport="bluetooth")
    stand_in.plug("bt-2", "Someone's Earbuds", samples=SPOKEN, transport="bluetooth")
    head = {"id": "head", "name": "Head", "language": "es", "input": "Headset"}
    r = Running(make_app(tmp_path, stations={"station": [head, PORCH]}))
    try:
        heard_in = r.app.config.get("head").input
        assert heard_in.microphone and not heard_in.keeps_sound
        assert r.app.config.get("porch").input.keeps_sound  # a sound card's line in: a cable
        assert "head" not in r.app.hub.exports().stations
        body = {"name": "Pods", "language": "es", "input": "Someone's Earbuds"}
        status, out, _ = call(r, "POST", "/stations", token(r, "control"), body)
        assert status == 200 and out["input"]["via"] == "microphone", out
        assert r.app.config.get("pods").input.microphone
    finally:
        r.close()
