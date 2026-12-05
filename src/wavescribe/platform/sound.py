# SPDX-License-Identifier: Apache-2.0
"""The sound inputs this machine has (a USB sound card, a microphone), whether it may record
from them, and the program that captures one (``platform.capture``), whose 16 kHz mono PCM a
station reads from its pipe as it reads a receiver's.

Capture runs in a program of its own, never in this process: a crash, a hang or the system
stopping a process that opens a microphone takes only it, and the station says why and starts
it again. Listing the inputs and asking whether recording is allowed stay here; neither asks the
person anything.

Only the Mac's inputs are listed now (Core Audio, through miniaudio). Nothing outside this
package assumes Core Audio: an input is a key the system gives it and the name it shows, and a
station names its input by both, so it is found again by its name when the key changed, as it
may when the input is unplugged and plugged back in. A later system adds its listing here
(ALSA in a container, which has only /dev/snd; the desktop's sound server on a native install,
Bluetooth inputs included), and no desktop session is needed to start: without one there are
no inputs, nothing more.

``STAND_IN``, set to a JSON file, replaces the system's inputs with stand-ins whose sound comes
from files: the tests' way, so that no test opens a real microphone."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from wavescribe import platform
from wavescribe.platform import mac

RATE = 16_000  # what the capture program writes: 16-bit little-endian mono at this rate
MICROPHONE, CABLE = "microphone", "cable"
VIA = (CABLE, MICROPHONE)
# What may be recorded: "allowed", "ask" (the system asks the person at the first recording)
# or "refused" (the person said no; only they can change it, in the system's settings).
ALLOWED, ASK, REFUSED = "allowed", "ask", "refused"
STAND_IN = "WAVESCRIBE_SOUND_STAND_IN"
# How the capture program ends besides being stopped: its input isn't there (or went away),
# or recording isn't allowed.
GONE, NOT_ALLOWED = 3, 4
# How an input reaches the machine, as the system says: what makes the guess at ``via``.
TRANSPORTS = ("builtin", "usb", "bluetooth", "virtual")


@dataclass(frozen=True)
class Input:
    """A sound input as the system lists it: ``key``, what the system knows it by (on a Mac,
    Core Audio's unique id), which may change when it is plugged back in; ``name``, what it
    shows; ``via``, whether it is the microphone or a cable from a radio (a guess:
    ``guess_via``); ``transport``, how it is connected (``TRANSPORTS``), None where unknown."""

    key: str
    name: str
    via: str
    transport: str | None = None

    def view(self) -> dict[str, Any]:
        return asdict(self)


# A line input, as the system names one: the machine's own Line In, a USB sound card's.
_LINE = re.compile(r"\bline[ -]?in(put)?\b", re.IGNORECASE)


def guess_via(name: str, transport: str | None) -> str:
    """Whether an input is a microphone or a cable, as a guess the person can change: a cable
    only where the system says it is a line input (``line_input``); any other is taken as the
    microphone, whose words stay on this machine, unsure ones too (a USB sound card's own
    socket may be a microphone's)."""
    return CABLE if line_input(name, transport) else MICROPHONE


def line_input(name: str, transport: str | None) -> bool:
    """Whether the system says an input is a line input: named so (Line In, Line Input), not
    named a microphone too, and not a Bluetooth one."""
    if transport == "bluetooth" or "microphone" in name.lower():
        return False
    return _LINE.search(name) is not None


def sounds_like_microphone(name: str, transport: str | None) -> bool:
    """Whether an input sounds like a microphone, not only taken as one when unsure: the
    machine's own input, a Bluetooth one, or one named a microphone, but a line input."""
    if line_input(name, transport):
        return False
    return transport in ("builtin", "bluetooth") or "microphone" in name.lower()


# Who may say an input is a cable (``cable_said``): it is one already, a line input; the person
# adding it, where unsure; only an admin's own call, where it sounds like a microphone.
LINE, YOURS, ADMIN = "line", "yours", "admin"
CABLE_SAID = (LINE, YOURS, ADMIN)


def cable_said(name: str, transport: str | None) -> str:
    """Who may say an input is a cable, of ``CABLE_SAID``: none needs to for a line input
    (``line_input``); only an admin's own call for one that sounds like a microphone
    (``sounds_like_microphone``); the person adding it for any other, unsure."""
    if line_input(name, transport):
        return LINE
    return ADMIN if sounds_like_microphone(name, transport) else YOURS


def inputs() -> list[Input]:
    """The sound inputs there are now, in the system's order; none where none can be listed
    (a system not done yet, no sound server, no capture library)."""
    stand_in = read_stand_in()
    if stand_in is not None:
        return [
            Input(i["key"], i["name"], guess_via(i["name"], i.get("transport")), i.get("transport"))
            for i in stand_in["inputs"]
        ]
    if not platform.IS_MAC:
        return []
    listed = _core_audio()
    if not listed:
        return []
    transports = _mac_transports()
    return [
        Input(key, name, guess_via(name, transports.get(name)), transports.get(name))
        for key, name in listed
    ]


def find(key: str | None, name: str | None, listed: Sequence[Input] | None = None) -> Input | None:
    """The input a station named: by its key, else by its name (a key may change when it is
    plugged back in); None while it isn't there. Without ``listed`` it asks the system for keys
    and names alone (``named``), as a station waiting for its input does every few seconds."""
    there = named() if listed is None else listed
    by_key = next((i for i in there if key and i.key == key), None)
    return by_key or next((i for i in there if name and i.name == name), None)


def named() -> list[Input]:
    """The sound inputs there are now, by key and name alone: as ``inputs``, without asking how
    each is connected (on a Mac, a ``system_profiler`` run of its own), so ``via`` is guessed
    from the name and ``transport`` is None. What finding a station's input needs, cheaply."""
    stand_in = read_stand_in()
    if stand_in is not None:
        return [Input(i["key"], i["name"], guess_via(i["name"], None)) for i in stand_in["inputs"]]
    if not platform.IS_MAC:
        return []
    return [Input(key, name, guess_via(name, None)) for key, name in _core_audio()]


def permission() -> str:
    """Whether sound may be recorded here (``ALLOWED``, ``ASK``, ``REFUSED``), asking nobody."""
    stand_in = read_stand_in()
    if stand_in is not None:
        return str(stand_in.get("permission", ALLOWED))
    if not platform.IS_MAC:
        return ALLOWED  # no system question elsewhere: the sound server decides
    return mac.microphone_permission()


def capture_command(key: str, name: str) -> list[str]:
    """The capture program for an input (by its key, else its name): it writes the input's sound
    to its stdout until it is stopped, and ends with ``GONE`` if the input isn't there or goes
    away, ``NOT_ALLOWED`` if it may not record."""
    return [sys.executable, "-m", "wavescribe.platform.capture", key, name]


def read_stand_in() -> dict[str, Any] | None:
    """The stand-in inputs (``STAND_IN``), or None for the system's own. Read afresh each time:
    a test unplugs one by writing the file again. A file that can't be read has no inputs."""
    path = os.environ.get(STAND_IN)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"inputs": []}
    return {"inputs": [], **data} if isinstance(data, dict) else {"inputs": []}


def _core_audio() -> list[tuple[str, str]]:
    """Each capture device Core Audio has, as (its unique id, its name), through miniaudio."""
    try:
        import miniaudio
    except ImportError:
        return []
    try:
        captures = miniaudio.Devices().get_captures()
    except miniaudio.MiniaudioError:
        return []
    return [(device_key(bytes(miniaudio.ffi.buffer(d["id"]))), d["name"]) for d in captures]


def device_key(device_id: bytes) -> str:
    """A miniaudio device id's bytes as text: on Core Audio the device's unique id, which starts
    them (miniaudio's bindings leave the id's fields undeclared)."""
    return device_id.split(b"\0", 1)[0].decode("utf-8", "replace")


def _mac_transports() -> dict[str, str]:
    return transports_in(mac.system_profiler("SPAudioDataType"))


def transports_in(report: str | None) -> dict[str, str]:
    """How each sound input is connected (``TRANSPORTS``), by name, from ``system_profiler``'s
    report on the Mac's sound devices (SPAudioDataType, as JSON)."""
    try:
        groups = json.loads(report or "{}").get("SPAudioDataType") or []
    except (ValueError, AttributeError):
        return {}
    out: dict[str, str] = {}
    for group in groups:
        for item in group.get("_items") or []:
            kind = str(item.get("coreaudio_device_transport", "")).rsplit("_", 1)[-1]
            if "coreaudio_device_input" in item and kind in TRANSPORTS:
                out[str(item.get("_name", ""))] = kind
    return out
