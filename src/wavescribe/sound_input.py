# SPDX-License-Identifier: Apache-2.0
"""A station heard through one of this machine's sound inputs (its kind is ``input``): a radio
plugged in by cable, or one held to the microphone.

The station names its input as the system lists it (``platform.sound``): by the name it shows,
with the key the system gave it last beside it, so it is found again after it was unplugged and
plugged back in, whatever key it has then. ``via`` says whether it is the microphone or a cable;
a new station takes ``guess_via``'s guess, which the person can change: a cable only where the
system says it is a line input, the microphone otherwise, unsure ones too (``unsure_says``).
What a microphone hears is never kept as sound, and never played back, and what it writes down
stays on this machine until the person lets it out. One input is heard by one station.

How loud what comes in is, in four words with their thresholds (``level_of``), and why a station
hears nothing (``UNPLUGGED``, ``MICROPHONE_ASK``, ``MICROPHONE_UNANSWERED``,
``MICROPHONE_REFUSED``) with its sentence, are here, so that the source, the test of an input and
the page say the same."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

import numpy as np

from wavescribe import platform, ready
from wavescribe.invocation import typed
from wavescribe.platform import sound

# How loud: an RMS under SILENT_DB is nothing coming in, under LOW_DB too quiet for every word;
# a peak at LOUD_PEAK_DB or more, or more than CLIPPED_SHARE of the samples at full scale,
# breaks up. All in dBFS (0 is full scale).
SILENT_DB, LOW_DB, LOUD_PEAK_DB, CLIPPED_SHARE = -60.0, -40.0, -1.0, 0.001
FULL_SCALE = 32767 / 32768  # the loudest a 16-bit sample is, as a float
SILENT, LOW, GOOD, LOUD = "silent", "low", "good", "loud"
LEVELS = (SILENT, LOW, GOOD, LOUD)
LEVEL_SAYS = {
    SILENT: "Nothing is coming in.",
    LOW: "Very quiet: words may be missed.",
    GOOD: "Good: speech heard clearly.",
    LOUD: "Too loud: the sound breaks up.",
}
TEST_S = 10.0  # how long a test of an input listens
# Why a station on an input hears nothing: its input isn't there, or the system asks the person
# whether this may record, or they said no.
UNPLUGGED, MICROPHONE_ASK, MICROPHONE_REFUSED = "unplugged", "microphone_ask", "microphone_refused"
# The system's question has waited ``ASK_WAIT_S`` unanswered: where this runs, it may never be
# shown (a Mac asks the program that records; one started in the background shows nobody).
MICROPHONE_UNANSWERED = "microphone_unanswered"
ASK_WAIT_S = 30.0
STATES = (UNPLUGGED, MICROPHONE_ASK, MICROPHONE_UNANSWERED, MICROPHONE_REFUSED)
_KEYS = {"device", "via", "key"}


@dataclass(frozen=True)
class SoundInput:
    """The input a station hears: ``device``, the name the system shows; ``via``, microphone or
    cable (``sound.VIA``); ``key``, what the system knew it by when it was last seen, if known;
    ``cable_given``, an admin's own word that an input that sounds like a microphone is a cable
    ([microphone_out], ``App.let_microphone_out``), never in the stations file; ``via_given``,
    whether the person said ``via`` (else it is the guess, ``guessed``)."""

    device: str
    via: str
    key: str | None = None
    cable_given: bool = False
    via_given: bool = True

    @property
    def microphone(self) -> bool:
        """Whether it counts as a microphone: the person said so, or left ``via`` out and the
        guess says so (by its name, and as each load lists how it is connected: ``guessed``),
        unless an admin counted it as a cable by its own call. A `cable` said through the API
        for one that sounds like a microphone is refused (``sounds_like_microphone``); said in
        the stations file, by the person's own hand, it is taken."""
        return not self.cable_given and self.via == sound.MICROPHONE

    @property
    def keeps_sound(self) -> bool:
        """Whether what it hears may be kept as sound, and played: never for a microphone."""
        return not self.microphone

    def table(self) -> dict[str, str]:
        """As the stations file writes it (``input = {device, via, key}``): ``via`` only where
        the person said it, so a guess is made again as the input is listed."""
        said = {"via": self.via} if self.via_given else {}
        return {"device": self.device, **said, **({"key": self.key} if self.key else {})}


def parse(raw: object) -> SoundInput:
    """A station's ``input``: the device's name, or a table of ``device``, ``via`` (guessed from
    the name when left out) and ``key``. ValueError says what is wrong."""
    table: Mapping[str, Any] = {"device": raw} if isinstance(raw, str) else {}
    if isinstance(raw, Mapping):
        table = raw
        if unknown := set(table) - _KEYS:
            raise ValueError(f"'input' takes device, via and key, not {', '.join(sorted(unknown))}")
    device, via, key = table.get("device"), table.get("via"), table.get("key")
    if not isinstance(device, str) or not device.strip():
        raise ValueError("'input' must name the sound input, as the system lists it")
    if via is not None and via not in sound.VIA:
        raise ValueError(f"'input' via must be {' or '.join(sound.VIA)}")
    if key is not None and not isinstance(key, str):
        raise ValueError("'input' key must be text")
    guess = sound.guess_via(device, None)
    return SoundInput(device.strip(), via or guess, key or None, via_given=via is not None)


def guessed(inp: SoundInput, listed: Iterable[sound.Input]) -> SoundInput:
    """An input whose ``via`` the person left out, as the whole guess has it: by its name, and
    by how the system says it is connected where it is ``listed`` (the machine's own, Bluetooth:
    a microphone). One whose ``via`` was said is as it was said."""
    if inp.via_given or inp.via == sound.MICROPHONE:
        return inp
    found = sound.find(inp.key, inp.device, list(listed))
    if found is None or sound.guess_via(found.name, found.transport) != sound.MICROPHONE:
        return inp
    return replace(inp, via=sound.MICROPHONE)


def guess_all[T: Kept](stations: list[T], with_input: Callable[[T, SoundInput], T]) -> list[T]:
    """The stations, each whose input's ``via`` was left out as the whole guess has it
    (``guessed``): the system is asked how its inputs are connected once, and only when one
    such input's name says it is a line input (a Bluetooth one is never one). Run as the
    stations are built, under the app's lock at each change: only a station on an input with
    no via said asks the system, and a station added here is saved with its via."""
    unsure = [
        s for s in stations if s.input and not s.input.via_given and s.input.via == sound.CABLE
    ]
    if not unsure:
        return stations
    listed = sound.inputs()
    return [
        with_input(s, guessed(s.input, listed)) if s.input is not None and s in unsure else s
        for s in stations
    ]


def said_or_guessed(raw: object, listed: Sequence[sound.Input] | None = None) -> object:
    """A new station's ``input`` as it is saved: with the whole guess for ``via`` where the
    person left it out and the input is listed now, saved as said, so the station keeps it from
    then on as if the person had given it (a change of its input corrects it); as given
    otherwise (a guess from the name alone is made again at each load, until the input is
    listed). ``listed``: the inputs as the system listed them already; without it, the system is
    asked how they are connected only where the input is there."""
    try:
        inp = parse(raw)
    except ValueError:
        return raw
    if inp.via_given:
        return raw
    if listed is None:
        if sound.find(inp.key, inp.device) is None:  # by key and name alone: cheap
            return raw
        listed = sound.inputs()
    if sound.find(inp.key, inp.device, listed) is None:
        return raw
    return {**inp.table(), "via": guessed(inp, listed).via}


def keyed(raw: object) -> object:
    """An input as an add or a change from the page or the API gives it, its ``key`` kept only
    where the system lists that key with that name now; else dropped, and the input is found
    again by its name. A key finds its input by itself once that is plugged in, so one that
    names another input (a Bluetooth microphone not there now) would take that one in its
    place. Asks the system for keys and names alone."""
    try:
        inp = parse(raw)
    except ValueError:
        return raw
    if inp.key is None or any(i.key == inp.key and i.name == inp.device for i in sound.named()):
        return raw
    return {k: v for k, v in inp.table().items() if k != "key"}


def for_add(raw: object) -> tuple[object, bool]:
    """A new station's ``input`` as it is saved (``said_or_guessed``), and whether it was taken
    as a microphone only for being unsure (``unsure_says``): neither said, nor a line input, nor
    one that sounds like a microphone. The system is asked how its inputs are connected once,
    and a given key kept only where it names that input (``keyed``)."""
    raw = keyed(raw)
    try:
        inp = parse(raw)
    except ValueError:
        return raw, False
    if inp.via_given:
        return raw, False
    listed = sound.inputs()
    found = sound.find(inp.key, inp.device, listed)
    name, transport = (found.name, found.transport) if found else (inp.device, None)
    return said_or_guessed(raw, listed), sound.cable_said(name, transport) == sound.YOURS


def level_of(samples: np.ndarray) -> tuple[str, float | None]:
    """How loud ``samples`` (float, -1..1) are, in a word of ``LEVELS``, and their RMS in dBFS
    to a tenth (None for no samples)."""
    if not samples.size:
        return SILENT, None
    x = np.abs(samples.astype(np.float64))
    rms = math.sqrt(float(np.mean(x * x)))
    db = round(20 * math.log10(max(rms, 1e-10)), 1)
    peak = 20 * math.log10(max(float(x.max()), 1e-10))
    clipped = float(np.mean(x >= FULL_SCALE))
    if db < SILENT_DB:
        return SILENT, db
    if db < LOW_DB:
        return LOW, db
    if peak >= LOUD_PEAK_DB or clipped > CLIPPED_SHARE:
        return LOUD, db
    return GOOD, db


def what(inp: SoundInput) -> str:
    """An input as a sentence names it: by what it is, never its device's name, which stays
    on this machine (a station's ``reason`` reaches every reader of the station)."""
    return "microphone" if inp.microphone else "sound input"


def default_name(inp: SoundInput) -> str:
    """What a station on ``inp`` is called until the person names it: by what it is, never its
    device's name."""
    return "Microphone" if inp.microphone else "Radio by cable"


def unplugged_says(inp: SoundInput) -> str:
    return f"The {what(inp)} is unplugged. Plug it back in; it starts again by itself."


def ask_says() -> str:
    return f"Answer the {platform.MACHINE}'s question about the microphone."


def refused_says() -> str:
    """Only a Mac asks (``sound.permission``), so the way to allow it is the Mac's."""
    return (
        f"The {platform.MACHINE} said no to the microphone. Nothing was recorded. To allow it, "
        "open System Settings → Privacy & Security → Microphone, turn it on, then test the "
        "sound again."
    )


def not_started_says(inp: SoundInput) -> str:
    return (
        f"The {what(inp)} couldn't be listened to: the program that records it didn't start. "
        "Nothing else stopped. It tries again by itself; if it keeps saying so, start "
        "Wavescribe again."
    )


def stopped_says(inp: SoundInput) -> str:
    return (
        f"The sound of the {what(inp)} stopped: the program that records it ended. Nothing else "
        "stopped, and it starts again by itself."
    )


def unanswered_says() -> str:
    """A Mac asks the program that records, once; a program started in the background, as a
    service, has no screen to ask on."""
    machine = platform.MACHINE
    if ready.background_service():
        return (
            f"The {machine}'s question about the microphone can't be shown while Wavescribe "
            "runs as a background service. Nothing is recorded from the input until it is "
            "answered. Run Wavescribe from the app rather than as a service, and answer the "
            "question there."
        )
    return (
        f"The {machine}'s question about the microphone hasn't been answered: it can't be shown "
        f"where Wavescribe runs now. Nothing is written down from the input until it is. Start "
        f"listening from the {machine} app instead, and answer the question there."
    )


def question_waits(stations: Mapping[str, Mapping[str, Any]], testing: bool) -> bool:
    """Whether something waits on the system's question about the microphone, which is when
    the Mac app asks it: a station on an input that started while it asks (``MICROPHONE_ASK``,
    or ``MICROPHONE_UNANSWERED`` where it can't be shown), or a test of the sound under way
    (``testing``) while it asks. ``stations``: each running station's status."""
    asking = (MICROPHONE_ASK, MICROPHONE_UNANSWERED)
    if any((st.get("input") or {}).get("state") in asking for st in stations.values()):
        return True
    return testing and sound.permission() == sound.ASK


STATE_SAYS = {
    MICROPHONE_ASK: ask_says,
    MICROPHONE_UNANSWERED: unanswered_says,
    MICROPHONE_REFUSED: refused_says,
}


class Heard(Protocol):
    """What these helpers read of a station (``config.Station``)."""

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def input(self) -> SoundInput | None: ...


def taken_by(stations: Iterable[Heard], station_id: str, device: str) -> str | None:
    """The name of another station that hears ``device``, or None: one input, one station."""
    for s in stations:
        if s.id != station_id and s.input is not None and s.input.device == device:
            return s.name
    return None


def taken_says(other: str) -> str:
    """Names no input: a caller who may not be told what is plugged in here learns nothing by
    guessing names."""
    return (
        f"That input is heard by {other} already: one input is one station. "
        f"Nothing was changed. Use another input, or change {other}."
    )


# Said when a sound test is asked for while listening is paused (``paused``).
PAUSED_TEST_SAYS = "Listening is paused: resume it to test the sound. Nothing was recorded."
# Said when a station's sound input is given from another machine (``inputs_here_only``).
INPUT_HERE_SAYS = (
    "A station's sound input is given only on the computer it is plugged into: its name says "
    "what is plugged in there, and a microphone hears the room. Nothing was changed. Use the "
    "page, or a token, on that computer."
)
ROOM_SAYS = (
    "The microphone hears the room too: what people say near it would go out with the radio."
)
# Said when an admin counts an input that sounds like a microphone as a cable.
CABLE_SAYS = (
    "It sounds like a microphone, which hears the room too: as a cable, what is said near it "
    "would go out with the radio, and its sound is kept and can be played."
)
# Said when an admin counts as a cable a station the stations file says is a microphone.
FILE_SAYS = (
    "The stations file says it is a microphone, and the file wins each time it is read. "
    'Nothing was changed. To count it as a cable, say via = "cable" for it there.'
)
GUESSED_SAYS = (
    "That input sounds like a microphone, which hears the room too, so it counts as one. "
    "Nothing was changed. Add or keep it as a microphone; an admin can count it as a cable by "
    f"its own call ({typed('stations microphone ID cable')}, or POST "
    "/api/v1/stations/{id}/microphone with cable)."
)


def unsure_says(sid: str) -> str:
    """Said as station ``sid`` is added on an input taken as a microphone for being unsure
    (``for_add``), with the way to say it is a cable."""
    return (
        f"Taken as a microphone, so what it hears stays on this {platform.MACHINE}; if it's a "
        f"cable from a radio, say so with {typed(f'stations via {sid} cable')}."
    )


def sounds_like_microphone(inp: SoundInput) -> bool:
    """Whether an input said to be a cable sounds like a microphone: by its name, or by how the
    system says it is connected (the machine's own, Bluetooth) where it is listed now. Asks the
    system how each input is connected only when its name doesn't say."""
    if inp.cable_given or not inp.via_given or inp.via != sound.CABLE:
        return False
    if sound.sounds_like_microphone(inp.device, None):
        return True
    found = sound.find(inp.key, inp.device, sound.inputs())
    return found is not None and sound.sounds_like_microphone(found.name, found.transport)


class Kept(Protocol):
    """What ``stays_here`` reads of a station (``config.Station``)."""

    @property
    def input(self) -> SoundInput | None: ...

    @property
    def microphone_out(self) -> bool: ...


def stays_here(station: Kept) -> bool:
    """Whether what a station writes down stays on this machine whatever its kind: one on a
    microphone, until the person lets it out (``microphone_out``), since it hears the room."""
    heard_in = station.input
    return heard_in is not None and heard_in.microphone and not station.microphone_out


def microphone_on(stations: Iterable[Heard], running: Iterable[str]) -> bool:
    """Whether a station on a microphone runs now."""
    on = set(running)
    return any(s.id in on and s.input is not None and s.input.microphone for s in stations)


def brief(inp: SoundInput | None) -> dict[str, Any] | None:
    """What any reader of a station on a sound input is told of its input: microphone or cable,
    and whether its sound may be kept and played; never the input's name. None for a station on
    no sound input."""
    return None if inp is None else _said(inp)


def _said(inp: SoundInput) -> dict[str, Any]:
    return {
        "via": sound.MICROPHONE if inp.microphone else sound.CABLE,
        "keeps_sound": inp.keeps_sound,
    }


def view(
    inp: SoundInput, live: Mapping[str, Any] | None, *, let_out: bool = False
) -> dict[str, Any]:
    """A station's ``input`` as the API lists it: its device, microphone or cable, how loud it
    is now (null while it doesn't run), whether its sound may be kept, whether a microphone's
    words may leave this machine (``let_out``; null for a cable, which follows its kind), and
    why it hears nothing (``STATES``), if it doesn't."""
    live = live or {}
    return {
        "device": inp.device,
        **_said(inp),
        "level": live.get("level"),
        "level_db": live.get("level_db"),
        "leaves": let_out if inp.microphone else None,
        "state": live.get("state"),
    }


def listed(inputs: Iterable[sound.Input]) -> list[dict[str, Any]]:
    """The inputs as the API lists them, each with an ``id`` made from its name (a second of the
    same name gets -2), since its key may change when it is plugged back in."""
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for i in inputs:
        base = "".join(c if c.isalnum() else "-" for c in i.name.lower()).strip("-") or "input"
        base = "-".join(p for p in base.split("-") if p)
        seen[base] = seen.get(base, 0) + 1
        ident = base if seen[base] == 1 else f"{base}-{seen[base]}"
        out.append({"id": ident, **i.view(), "cable": sound.cable_said(i.name, i.transport)})
    return out
