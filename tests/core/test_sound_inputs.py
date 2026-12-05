# SPDX-License-Identifier: Apache-2.0
"""wavescribe.platform.sound and its capture program, on stand-in inputs: what the inputs are,
which is a microphone (a guess), how a station's input is found again after it was plugged back
in, and the capture program's sound, read from its pipe as a receiver's is, until its input is
unplugged."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from tests.support.sound import StandIn, pcm, tone
from wavescribe import platform
from wavescribe.platform import mac, sound
from wavescribe.programs import Program

INPUTS = [
    ("built-in", "Desk Microphone", "builtin"),
    ("usb-1", "USB Audio Device", "usb"),
    ("usb-3", "USB Audio Line In", "usb"),
    ("bt-1", "Headset", "bluetooth"),
    ("usb-2", "Display Microphone", "usb"),
    ("line", "Line In", None),
    ("usb-4", "Microphone / Line In", "usb"),
]


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StandIn:
    return StandIn(tmp_path, monkeypatch)


def test_each_input_is_guessed_a_microphone_or_a_cable(stand_in: StandIn) -> None:
    for key, name, transport in INPUTS:
        stand_in.plug(key, name, transport=transport)
    assert [(i.name, i.via) for i in sound.inputs()] == [
        ("Desk Microphone", "microphone"),  # the machine's own
        ("USB Audio Device", "microphone"),  # unsure: what it hears stays here
        ("USB Audio Line In", "cable"),  # a USB sound card's line in
        ("Headset", "microphone"),  # Bluetooth
        ("Display Microphone", "microphone"),  # named so
        ("Line In", "cable"),
        ("Microphone / Line In", "microphone"),  # says microphone too: not a line input
    ]


def test_an_input_is_found_by_its_key_else_by_its_name(stand_in: StandIn) -> None:
    stand_in.plug("usb-1", "USB Audio Device")
    stand_in.plug("usb-9", "Another Card")
    assert getattr(sound.find("usb-1", "Another Card"), "name", None) == "USB Audio Device"
    stand_in.unplug("usb-1")
    stand_in.plug("usb-7", "USB Audio Device")  # plugged back in: the system gave a new key
    assert getattr(sound.find("usb-1", "USB Audio Device"), "key", None) == "usb-7"
    stand_in.unplug("usb-7")
    assert sound.find("usb-1", "USB Audio Device") is None


def test_a_station_s_input_is_found_without_asking_how_it_is_connected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a Mac with no stand-ins: finding an input (as a station waiting for one does every
    few seconds) lists keys and names alone; only listing them all asks how each is connected,
    a ``system_profiler`` run that takes a while."""
    reports: list[str] = []
    captures = [{"id": b"usb-1\0rest", "name": "USB Audio Device"}]
    fake = types.SimpleNamespace(
        Devices=lambda: types.SimpleNamespace(get_captures=lambda: captures),
        ffi=types.SimpleNamespace(buffer=lambda b: b),
        MiniaudioError=RuntimeError,
    )
    monkeypatch.setitem(sys.modules, "miniaudio", fake)
    monkeypatch.delenv(sound.STAND_IN)
    monkeypatch.setattr(platform, "IS_MAC", True)
    monkeypatch.setattr(mac, "system_profiler", lambda kind: reports.append(kind))
    found = sound.find("usb-1", None)
    assert found is not None and found.name == "USB Audio Device" and reports == []
    assert getattr(sound.find("usb-9", "USB Audio Device"), "key", None) == "usb-1"
    assert [i.key for i in sound.inputs()] == ["usb-1"] and reports == ["SPAudioDataType"]


def test_the_mac_s_report_says_how_each_input_is_connected() -> None:
    def device(name: str, transport: str, *, recording: bool = True) -> dict:
        d = {"_name": name, "coreaudio_device_transport": f"coreaudio_device_type_{transport}"}
        return {**d, "coreaudio_device_input": 1} if recording else d

    items = [
        device("Desk Microphone", "builtin"),
        device("Desk Speakers", "builtin", recording=False),
        device("USB Audio Device", "usb"),
        device("Phone", "unknown"),
        device("Meeting Loopback", "virtual"),
    ]
    report = json.dumps({"SPAudioDataType": [{"_items": items}]})
    assert sound.transports_in(report) == {
        "Desk Microphone": "builtin",
        "USB Audio Device": "usb",
        "Meeting Loopback": "virtual",
    }
    assert sound.transports_in(None) == sound.transports_in("not json") == {}


def read(cap: Program, size: int) -> bytes:
    got = b""
    while len(got) < size:
        data = cap.read(10)
        assert data, f"it ended after {len(got)} bytes: {cap.text}"
        got += data
    return got


def test_the_capture_program_writes_its_input_s_sound_until_it_is_unplugged(
    stand_in: StandIn,
) -> None:
    said = tone(-20, seconds=0.5)
    stand_in.plug("usb-1", "USB Audio Device", samples=said)
    with Program(sound.capture_command("usb-1", "USB Audio Device")) as cap:
        got = read(cap, len(said) * 2)
        assert got[: len(said) * 2] == pcm(said)  # its sound, as it was sent
        stand_in.unplug("usb-1")
        while cap.read(10):
            pass
    assert cap.proc.returncode == sound.GONE and "unplugged" in cap.text


def test_the_capture_program_finds_its_input_by_name_after_a_replug(stand_in: StandIn) -> None:
    stand_in.plug("usb-7", "USB Audio Device", samples=tone(-20))
    with Program(sound.capture_command("usb-1", "USB Audio Device")) as cap:
        assert np.frombuffer(read(cap, 3200), "<i2").any()


@pytest.mark.parametrize(
    ("answer", "ends", "says"),
    [(None, sound.GONE, "isn't there"), (sound.REFUSED, sound.NOT_ALLOWED, "isn't allowed")],
)
def test_the_capture_program_ends_saying_why_it_can_t_record(
    stand_in: StandIn, answer: str | None, ends: int, says: str
) -> None:
    if answer is not None:
        stand_in.plug("usb-1", "USB Audio Device")
        stand_in.allow(answer)
    with Program(sound.capture_command("usb-1", "USB Audio Device")) as cap:
        assert cap.read(10) == b""
    assert cap.proc.returncode == ends and says in cap.text
    assert sound.permission() == (answer or sound.ALLOWED)


def test_no_test_sees_this_machine_s_inputs() -> None:
    assert sound.read_stand_in() == {"inputs": []} and sound.inputs() == []
