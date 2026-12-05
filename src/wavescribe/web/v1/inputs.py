# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: this machine's sound inputs (platform/sound.py, sound_input.py), for a station
heard through one: listing them, and testing one for how loud what comes in is.

Listing asks the person nothing: whether the system lets this record is read, never asked.
Testing listens to the input for ``sound_input.TEST_S`` and keeps nothing it heard: the answer
is its level in words, and what was said, written down (``sources.heard_words``) for the caller
alone. Starting to record is what makes a Mac ask the person, once, whether
this may; until they answer, a test answers ``microphone_ask``, and after a no,
``microphone_refused``, each with what to do. A station is added on an input through
``POST /stations`` with ``input``, whether or not it is plugged in."""

from __future__ import annotations

from typing import Any

import numpy as np

from wavescribe import ready, sound_input
from wavescribe.config import _BCP47
from wavescribe.platform import sound
from wavescribe.sources import heard_words
from wavescribe.sources.input import GRACE_S, listen_to
from wavescribe.web.v1.core import told
from wavescribe.web.v1.table import Call, Refused, arr, b, n, nullable, obj, route, s

MAX_LANGUAGE = 35  # a BCP-47 tag's length in practice
BAD_LANGUAGE_SAYS = (
    "The language given isn't a BCP-47 tag. Nothing was recorded. Give one such as es or "
    "pt-PT, or leave it out to hear the station's language."
)

LISTED = obj(
    ["id", "key", "name", "via", "cable", "transport", "station"],
    id=s("made from its name, which stays when the system's key changes"),
    key=s("what the system knows it by now; it may change when it is plugged back in"),
    name=s("as the system shows it"),
    via=s(
        "microphone or cable, a guess: a cable only where the system says it is a line input, "
        "the microphone otherwise, unsure ones too; a station's input can change it",
        enum=list(sound.VIA),
    ),
    cable=s(
        "who may say it is a cable: line (a line input, one already), yours (unsure: the "
        "person adding it may say so, via cable), admin (it sounds like a microphone: only "
        "POST /stations/{id}/microphone with cable, refused file_says_microphone where the "
        "stations file says microphone)",
        enum=list(sound.CABLE_SAID),
    ),
    transport=nullable(
        s("how it is connected, where the system says", enum=list(sound.TRANSPORTS))
    ),
    station=nullable(s("the station that hears it, by id: one input is one station")),
)
LISTED_EXAMPLE = {
    "id": "usb-audio-line-in",
    "key": "AppleUSBAudioEngine:Generic:USB Audio Line In:1",
    "name": "USB Audio Line In",
    "via": "cable",
    "cable": "line",
    "transport": "usb",
    "station": None,
}
SAYS = obj(
    ["room", "cable"],
    room=s(
        "said beside a microphone: it hears the room too (the warning on letting one out, POST "
        "/stations/{id}/microphone)"
    ),
    cable=s(
        "said before an input that sounds like a microphone is counted as a cable (that call's "
        "warning with cable)"
    ),
)
HEARD = obj(
    ["state", "language", "words", "says"],
    state=s(
        "words: some were understood; nothing: none (silence, or too unclear); no_model: no "
        "speech model for that language is ready; busy: the speech model was busy, with the "
        "stations or still loading; no_language: none was given, and no station hears it",
        enum=list(heard_words.STATES),
    ),
    language=nullable(s("the language it was written down in, as BCP-47")),
    words=nullable(s("what was said, when state is words; kept nowhere")),
    says=nullable(s("why there are no words and what to do, for every state but words")),
)
TESTED = obj(
    ["id", "name", "via", "level", "level_db", "says", "heard_s", "heard"],
    id=s(),
    name=s(),
    via=s(enum=list(sound.VIA)),
    level=s("how loud what came in was", enum=list(sound_input.LEVELS)),
    level_db=nullable(n("its loudness in dBFS (0 is the loudest); null when nothing came")),
    says=s("the level in a sentence, as the page shows it"),
    heard_s=n("how many seconds it listened"),
    heard={**HEARD, "description": "what was said in it, written down for this caller alone"},
)


def _here_only(call: Call) -> None:
    """An input's name stays on this machine: only the page and admin tokens used on it are
    told the inputs (``inputs_here_only``)."""
    if not call.here:
        raise Refused(403, "inputs_here_only", HERE_ONLY)


def _listed(call: Call) -> list[dict[str, Any]]:
    hearing = {st.input.device: st.id for st in call.app.config.stations if st.input}
    return [{**i, "station": hearing.get(i["name"])} for i in sound_input.listed(sound.inputs())]


@route(
    "GET",
    "/inputs",
    name="list_inputs",
    scope="admin",
    tag="inputs",
    summary="This machine's sound inputs, each a microphone or a cable (a guess), and whether "
    "the system lets this record; it asks the person nothing",
    response=obj(
        ["inputs", "recording", "says"],
        inputs=arr(LISTED),
        recording=s(
            "allowed; ask (the system asks the person at the first recording); refused (they "
            "said no, and only they can change it, in the system's settings)",
            enum=[sound.ALLOWED, sound.ASK, sound.REFUSED],
        ),
        says={
            **SAYS,
            "description": "what the person is told before choosing, as the server says it",
        },
    ),
    example={
        "inputs": [LISTED_EXAMPLE],
        "recording": "allowed",
        "says": {"room": sound_input.ROOM_SAYS, "cable": sound_input.CABLE_SAYS},
    },
    refusals=("inputs_here_only",),
    ahead=_here_only,
)
def _list(call: Call) -> dict[str, Any]:
    return {
        "inputs": _listed(call),
        "recording": sound.permission(),
        "says": {"room": sound_input.ROOM_SAYS, "cable": sound_input.CABLE_SAYS},
    }


HERE_ONLY = (
    "Sound inputs are listed and tested only on this computer: their names say what is plugged "
    "in here. Nothing was changed. Use the page, or an admin token, on this computer."
)


@route(
    "POST",
    "/inputs/{id}/test",
    name="test_input",
    scope="admin",
    tag="inputs",
    gate="listen",
    wait_s=sound_input.TEST_S + GRACE_S + heard_words.WAIT_S + 5,
    summary="Test a sound input: listen to it for 10 seconds, say how loud it is and what was "
    "said; nothing heard is kept",
    body=obj(
        (),
        language=s(
            "the language it speaks, as BCP-47, to write down what it heard in (default: the "
            "language of the station on it)",
            example="es",
        ),
    ),
    response=TESTED,
    example={
        "id": "usb-audio-line-in",
        "name": "USB Audio Line In",
        "via": "cable",
        "level": "good",
        "level_db": -21.5,
        "says": sound_input.LEVEL_SAYS["good"],
        "heard_s": 10.0,
        "heard": {"state": "words", "language": "es", "words": "Buenos días", "says": None},
    },
    refusals=(
        "not_found",
        "bad_language",
        "test_busy",
        "microphone_ask",
        "microphone_unanswered",
        "microphone_refused",
        "input_gone",
        "inputs_here_only",
        "paused",
    ),
    ahead=_here_only,
)
def _test(call: Call) -> dict[str, Any]:
    """Refused while the system says no to recording (``microphone_refused``), and when the
    input goes away while it listens (``input_gone``). The first recording is what makes a
    Mac ask the person: while they haven't answered when it ends, ``microphone_ask``. Run as
    the background service, where the question can't be shown, it records nothing while the
    question is unanswered (``microphone_unanswered``). What it
    heard is never kept, a microphone's or any other: its words, written down in the language
    given or the station's (``heard``), go to this caller alone, never to the store, the feed,
    an output or a log line. A language that isn't a BCP-47 tag is refused (``bad_language``,
    400). One test at a time: another meanwhile is refused (``test_busy``) with nothing
    recorded, as is one while listening is paused (``paused``). Only on this machine
    (``inputs_here_only``), as listing them is."""
    if call.app.paused_since is not None:
        raise Refused(409, "paused", sound_input.PAUSED_TEST_SAYS)
    language = (call.body or {}).get("language")
    if language is not None and not _is_tag(language):
        raise Refused(400, "bad_language", BAD_LANGUAGE_SAYS, field="language")
    if ready.background_service() and sound.permission() == sound.ASK:
        raise Refused(409, "microphone_unanswered", sound_input.unanswered_says())
    one = call.app.input_test
    if not one.acquire(blocking=False):
        raise Refused(409, "test_busy", heard_words.TEST_BUSY_SAYS)
    try:
        return _tested(call, language)
    finally:
        one.release()


def _is_tag(language: object) -> bool:
    return (
        isinstance(language, str)
        and len(language) <= MAX_LANGUAGE
        and _BCP47.fullmatch(language) is not None
    )


def _tested(call: Call, language: str | None) -> dict[str, Any]:
    """A test of an input, as ``_test`` gives it, once it is the one test under way."""
    listed = next((i for i in _listed(call) if i["id"] == call.path["id"]), None)
    if listed is None:
        raise Refused(
            404,
            "not_found",
            f"There is no sound input {call.path['id']} here: GET /api/v1/inputs lists them.",
        )
    _allowed()
    call.acts.append("input_test")
    found = sound.Input(listed["key"], listed["name"], listed["via"], listed["transport"])
    heard = listen_to(found)
    _allowed()
    if heard["ended"] == sound.GONE:
        raise Refused(
            409,
            "input_gone",
            f"The {found.name} was unplugged during the test. Nothing was kept. Plug it back "
            "in, then test the sound again.",
        )
    if sound.permission() == sound.ASK:
        raise Refused(409, "microphone_ask", sound_input.ask_says())
    out = {"id": listed["id"], "name": found.name, "via": found.via}
    level = {k: v for k, v in heard.items() if k not in ("ended", "samples")}
    language = language or _station_language(call, listed["station"])
    samples = heard["samples"]
    assert isinstance(samples, np.ndarray)
    words = heard_words.written(
        call.app.pipeline, call.app.registry, samples, str(heard["level"]), language
    )
    return {**out, **level, "heard": words}


def _station_language(call: Call, sid: str | None) -> str | None:
    """The language of the station on an input (``auto`` for one told by ear, which writing
    the words down takes as none), None where no station hears it."""
    if sid is None:
        return None
    try:
        return call.app.config.get(sid).language
    except KeyError:
        return None


@route(
    "POST",
    "/stations/{id}/microphone",
    name="let_microphone_out",
    scope="admin",
    tag="inputs",
    gate="send",
    summary="Let what a station on a microphone writes down leave this machine, or keep it here",
    body=obj(
        ["leaves"],
        leaves=b(
            "true: its words, lines and alerts go where its kind of radio's go (other machines, "
            "the feed, webhooks, pushes, tokens); false: they stay on this machine, as they do "
            "until this is turned on"
        ),
        cable=b(
            "with leaves true: an input that sounds like a microphone counts as a cable, its "
            "sound kept and played and its words going by its kind of radio; leaves false "
            "counts it as a microphone again"
        ),
    ),
    response=obj(["station", "warning"], station=obj(()), warning=nullable(s())),
    example={
        "station": {"id": "desk", "input": {"leaves": True}},
        "warning": sound_input.ROOM_SAYS,
    },
    refusals=(
        "not_found",
        "not_microphone",
        "file_says_microphone",
        "bad_request",
        "inputs_here_only",
    ),
    ahead=_here_only,
)
def _let_out(call: Call) -> dict[str, Any]:
    """A microphone hears the room too, so what a station on one writes down stays on this
    machine until the person turns this on, for that station on that input: given another
    input, it is off again. Only this call changes it, never a change of the station. A cable
    follows its kind of radio as any station does (``not_microphone``). An input that sounds
    like a microphone (by its name, or as the machine's own input but its Line In, or a
    Bluetooth one) counts as one
    whatever a station's change says; ``cable`` here alone counts it as a cable, but where the
    stations file says it is a microphone (``file_says_microphone``): the file wins each time it
    is read. Only on this machine (``inputs_here_only``), as listing the inputs is."""
    out, cable = bool(call.body["leaves"]), bool(call.body.get("cable"))
    if cable and not out:
        raise Refused(400, "bad_request", CABLE_STAYS, fields=[CABLE_STAYS])
    call.acts.append(
        "microphone_cable" if cable else "microphone_out" if out else "microphone_kept"
    )
    who = str((call.token or {}).get("id", "page"))
    station = told(call, call.app.let_microphone_out(call.path["id"], out, who, cable=cable))
    warning = sound_input.CABLE_SAYS if cable else sound_input.ROOM_SAYS if out else None
    return {"station": station, "warning": warning}


CABLE_STAYS = "body.cable goes with leaves true: a cable's words go where its kind of radio's go"


def _allowed() -> None:
    if sound.permission() == sound.REFUSED:
        raise Refused(409, "microphone_refused", sound_input.refused_says())
