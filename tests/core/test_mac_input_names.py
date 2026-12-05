# SPDX-License-Identifier: Apache-2.0
"""A Mac's sound inputs as the Mac names them (platform/sound.py on Core Audio), from stand-in
device lists: Core Audio's own list (through a stand-in for miniaudio) and the Mac's report on
how each is connected (a stand-in for ``system_profiler``). No real device is listed or opened.

Each input keeps the name the Mac gives it and its key, Core Audio's unique id; the API's id
for it comes from its name, so it stays when the key changes, as a USB card's does in another
port. The guess at microphone or cable is the one platform/sound.py makes, unchanged."""

from __future__ import annotations

import json
import sys
import types

import pytest

from wavescribe import platform, sound_input
from wavescribe.platform import mac, sound

BUILT_IN = ("BuiltInMicrophoneDevice", "Built-in Microphone", "builtin")
USB_CARD = ("AppleUSBAudioEngine:Generic:USB Audio Device:14200000:1", "USB Audio Device", "usb")
HEADSET = ("00-00-5E-00-53-01:input", "Casque de la cuisine", "bluetooth")
LINE_IN = ("AppleHDAEngineInput:1B,0,1,0:1", "Line In", "builtin")


class Mac:
    """The Mac's devices, as Core Audio lists them (``devices``: key, name, how connected) and
    as ``system_profiler`` reports them (by ``reported`` name, else the same)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.devices: list[tuple[str, str, str]] = []
        self.reported: dict[str, str] = {}
        fake = types.SimpleNamespace(
            Devices=lambda: types.SimpleNamespace(get_captures=self._captures),
            ffi=types.SimpleNamespace(buffer=lambda b: b),
            MiniaudioError=RuntimeError,
        )
        monkeypatch.setitem(sys.modules, "miniaudio", fake)
        monkeypatch.delenv(sound.STAND_IN)
        monkeypatch.setattr(platform, "IS_MAC", True)
        monkeypatch.setattr(mac, "system_profiler", lambda kind: self._report())

    def _captures(self) -> list[dict]:
        # miniaudio's device id: Core Audio's unique id, then the rest of its buffer
        return [{"id": key.encode() + b"\0rest", "name": name} for key, name, _ in self.devices]

    def _report(self) -> str:
        items = [
            {
                "_name": self.reported.get(name, name),
                "coreaudio_device_input": 1,
                "coreaudio_device_transport": f"coreaudio_device_type_{transport}",
            }
            for _, name, transport in self.devices
        ]
        return json.dumps({"SPAudioDataType": [{"_items": items}]})


@pytest.fixture
def mac_inputs(monkeypatch: pytest.MonkeyPatch) -> Mac:
    return Mac(monkeypatch)


def test_each_input_has_the_mac_s_name_and_core_audio_s_key(mac_inputs: Mac) -> None:
    mac_inputs.devices = [BUILT_IN, USB_CARD, HEADSET, LINE_IN]
    got = [(i.key, i.name, i.transport, i.via) for i in sound.inputs()]
    assert got == [
        (*BUILT_IN, "microphone"),
        (*USB_CARD, "microphone"),  # unsure what its socket hears: taken as the microphone
        (*HEADSET, "microphone"),  # Bluetooth: always a microphone
        (*LINE_IN, "cable"),
    ]
    assert [i["id"] for i in sound_input.listed(sound.inputs())] == [
        "built-in-microphone",
        "usb-audio-device",
        "casque-de-la-cuisine",
        "line-in",
    ]


def test_a_usb_card_in_another_port_keeps_its_id_and_is_found(mac_inputs: Mac) -> None:
    mac_inputs.devices = [USB_CARD]
    [before] = sound_input.listed(sound.inputs())
    moved = USB_CARD[0].replace("14200000", "14100000")  # its key names the port
    mac_inputs.devices = [(moved, *USB_CARD[1:])]
    [after] = sound_input.listed(sound.inputs())
    assert (after["id"], after["key"]) == (before["id"], moved)
    found = sound.find(USB_CARD[0], USB_CARD[1])  # as the station last saw it
    assert found is not None and found.key == moved


def test_two_cards_of_one_name_are_told_apart_by_key(mac_inputs: Mac) -> None:
    second = (USB_CARD[0].replace("14200000", "14300000"), *USB_CARD[1:])
    mac_inputs.devices = [USB_CARD, second]
    listed = sound_input.listed(sound.inputs())
    assert [(i["id"], i["key"]) for i in listed] == [
        ("usb-audio-device", USB_CARD[0]),
        ("usb-audio-device-2", second[0]),
    ]
    assert getattr(sound.find(second[0], USB_CARD[1]), "key", None) == second[0]


def test_an_input_the_report_names_otherwise_is_taken_as_the_microphone(
    mac_inputs: Mac,
) -> None:
    """How it is connected is matched by name: an input the report doesn't name alike has no
    transport, and is guessed by its name alone (a Line In still a cable)."""
    mac_inputs.devices = [HEADSET, LINE_IN]
    mac_inputs.reported = {HEADSET[1]: "Casque", LINE_IN[1]: "Line Input"}
    got = [(i.name, i.transport, i.via) for i in sound.inputs()]
    assert got == [(HEADSET[1], None, "microphone"), (LINE_IN[1], None, "cable")]
