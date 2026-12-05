# SPDX-License-Identifier: Apache-2.0
"""``inputs list``, ``inputs test`` and ``stations add --input``, driving the serve of this
home as its page does, on stand-in inputs (tests/support/sound.py)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.commands import held, run
from tests.support.sound import StandIn, tone
from wavescribe import sound_input
from wavescribe.invocation import typed
from wavescribe.platform import sound
from wavescribe.sources import heard_words


@pytest.fixture
def home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Running, StandIn]]:
    stand_in = StandIn(tmp_path, monkeypatch)
    stand_in.plug("usb-1", "USB Audio Line In", samples=tone(-20))
    stand_in.plug("mic-1", "Desk Microphone", samples=tone(-50), transport="builtin")
    r = Running(make_app(tmp_path, stations={}))
    with held(tmp_path / "h", monkeypatch, url=f"{r.url}/"):
        yield tmp_path / "h", r, stand_in
    r.close()


def test_the_inputs_are_listed_and_tested_from_the_terminal(home, capsys) -> None:
    h, _, _ = home
    code, out, err = run(capsys, h, "inputs")
    head = ["ID", "NAME", "VIA", "CABLE", "STATION"]
    assert code == 0 and out.splitlines()[0].split() == head
    assert "usb-audio-line-in  USB Audio Line In  cable       line" in out
    assert "desk-microphone    Desk Microphone    microphone  admin" in out
    assert "VIA is a guess" in err and "admin: " in err
    code, out, _ = run(capsys, h, "inputs", "list", "--json")
    got = json.loads(out)
    assert code == 0 and got["recording"] == "allowed" and len(got["inputs"]) == 2
    code, out, _ = run(capsys, h, "inputs", "test", "desk-microphone")
    assert code == 0 and out.startswith(f"Desk Microphone: {sound_input.LEVEL_SAYS['low']} (-5")
    code, out, _ = run(capsys, h, "inputs", "test", "usb-audio-line-in", "--json")
    assert code == 0 and json.loads(out)["level"] == "good"


def test_a_test_from_the_terminal_says_what_was_heard(home, capsys) -> None:
    h, r, _ = home
    code, out, _ = run(capsys, h, "inputs", "test", "usb-audio-line-in", "--language", "es")
    assert code == 0 and out.splitlines()[1] == "Heard: Corte de água amanhã", out
    code, out, _ = run(capsys, h, "inputs", "test", "usb-audio-line-in")  # no station on it
    assert code == 0 and out.splitlines()[1] == heard_words.NO_LANGUAGE_SAYS, out
    assert r.app.store.recent("usb-audio-line-in") == []


def test_an_unsure_input_is_added_as_a_microphone_saying_so(home, capsys, monkeypatch) -> None:
    h, r, stand_in = home
    stand_in.plug("usb-2", "USB Audio Device")  # a USB sound card that doesn't say what it hears
    asked, listing = [], sound.inputs
    monkeypatch.setattr(sound, "inputs", lambda: asked.append(1) or listing())
    argv = ["stations", "add", "--input", "USB Audio Device", "--language", "es", "--no-start"]
    code, out, err = run(capsys, h, *argv)
    assert (code, out) == (0, "Added Microphone as microphone (es), not started.\n")
    assert len(asked) == 1  # how each input is connected, asked once
    sid = "microphone"
    assert sound_input.unsure_says(sid) in err and typed(f"stations via {sid} cable") in err
    made = r.app.config.get(sid)
    assert made.input and made.input.microphone and not made.input.keeps_sound
    code, _, err = run(capsys, h, *argv[:3], "USB Audio Line In", *argv[4:], "--json")
    assert code == 0 and "Taken as a microphone" not in err  # a line in: a cable, unsaid


def test_an_unsure_input_is_said_a_cable_from_the_terminal(home, capsys) -> None:
    h, r, stand_in = home
    stand_in.plug("usb-2", "USB Audio Device")
    add = ["stations", "add", "--language", "es", "--no-start", "--input"]
    assert run(capsys, h, *add, "USB Audio Device", "--name", "Card")[0] == 0
    code, out, _ = run(capsys, h, "stations", "via", "card", "cable")
    assert (code, out) == (0, "Card counts as a cable now: its sound is kept.\n")
    made = r.app.config.get("card").input
    assert made and made.device == "USB Audio Device" and made.keeps_sound
    code, out, _ = run(capsys, h, "stations", "via", "card", "microphone", "--json")
    assert code == 0 and json.loads(out)["input"]["via"] == "microphone"
    assert run(capsys, h, *add, "Desk Microphone", "--name", "Desk")[0] == 0
    code, _, err = run(capsys, h, "stations", "via", "desk", "cable")
    assert code == 1 and "sounds like a microphone" in err  # only by the admin call
    assert typed("stations microphone ID cable") in err
    assert not r.app.config.get("desk").input.keeps_sound


def test_an_input_test_refused_says_why_and_what_to_do(home, capsys) -> None:
    h, _, stand_in = home
    stand_in.allow(sound.REFUSED)
    code, out, err = run(capsys, h, "inputs", "test", "desk-microphone")
    assert (code, out) == (1, "") and "System Settings" in err and "Nothing was recorded" in err
    code, _, err = run(capsys, h, "inputs", "test", "the-shed")
    assert code == 1 and "There is no sound input the-shed here" in err


def test_a_station_on_a_sound_input_is_added_from_the_terminal(home, capsys) -> None:
    h, r, _ = home
    argv = ["stations", "add", "--input", "Desk Microphone", "--language", "fr", "--no-start"]
    code, out, _ = run(capsys, h, *argv)
    assert (code, out) == (0, "Added Microphone as microphone (fr), not started.\n")
    made = r.app.config.get("microphone")  # by what it is: the device's name stays here
    assert made.input and made.input.via == "microphone" and made.privacy == "broadcast"
    argv = ["stations", "add", "--input", "USB Audio Line In", "--name", "Scanner", "--language"]
    code, out, err = run(capsys, h, *argv, "auto", "--via", "cable", "--kind", "private")
    assert code == 1 and "radio confirm private listen" in err  # its own call, never this one
    code, out, err = run(capsys, h, *argv, "es", "--kind", "amateur", "--no-start", "--json")
    assert code == 0 and json.loads(out)["kind"] == "input"
    assert r.app.config.get("scanner").privacy == "amateur"
    code, _, err = run(
        capsys,
        h,
        "stations",
        "add",
        "--input",
        "Desk Microphone",
        "--name",
        "Desk",
        "--language",
        "de",
    )
    assert code == 1 and "one input is one station" in err
    code, out, _ = run(capsys, h, "stations", "kind", "scanner", "broadcast")
    assert (
        out == "Scanner hears broadcast radio now. What was kept keeps the kind it was kept as.\n"
    )
    assert r.app.config.get("scanner").privacy == "broadcast"
    code, _, err = run(capsys, h, "stations", "kind", "scanner", "private")
    assert code == 1 and "radio confirm private listen" in err
    code, out, err = run(capsys, h, "stations", "microphone", "microphone", "out")
    assert code == 0 and sound_input.ROOM_SAYS in err
    assert out == (
        "What Microphone writes down leaves this machine now, as its kind of radio's does.\n"
    )
    code, out, _ = run(capsys, h, "stations", "microphone", "microphone", "here")
    assert out == "What Microphone writes down stays on this machine.\n"
    code, _, err = run(capsys, h, "stations", "microphone", "scanner", "out")
    assert code == 1 and "isn't heard through a microphone" in err


def test_only_its_own_command_counts_a_microphone_as_a_cable(home, capsys) -> None:
    h, r, _ = home
    argv = ["stations", "add", "--input", "Desk Microphone", "--name", "Desk", "--language"]
    code, _, err = run(capsys, h, *argv, "fr", "--via", "cable", "--no-start")
    assert code == 1 and "sounds like a microphone" in err  # the room's words: not this way
    code, _, _ = run(capsys, h, *argv, "fr", "--no-start")
    assert code == 0 and r.app.config.get("desk").input.microphone
    code, out, err = run(capsys, h, "stations", "microphone", "desk", "cable")
    assert code == 0 and sound_input.CABLE_SAYS in err
    assert out == (
        "Desk counts as a cable: its sound is kept, and what it writes down leaves this machine "
        "now, as its kind of radio's does.\n"
    )
    assert r.app.config.get("desk").input.keeps_sound


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["--input", "Line In"], "give --language for a station on a sound input"),
        (["--input", "Line In", "--url", "http://example.test/a"], "--url and --list can't go"),
        (["--via", "cable", "--url", "http://example.test/a"], "--via and --kind are for"),
    ],
)
def test_stations_add_with_an_input_says_what_it_needs_first(
    argv: list[str], said: str, tmp_path: Path, capsys
) -> None:
    code, out, err = run(capsys, tmp_path / "h", "stations", "add", *argv)
    assert (code, out) == (2, "") and said in err
