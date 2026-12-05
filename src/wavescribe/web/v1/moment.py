# SPDX-License-Identifier: Apache-2.0
"""``/api/v1/radio/moment``: listening to a signal for a moment and saying what it is
(radio/moment.py), for a program. Ask, then read how it went: speech, music or neither, and
the language it sounds like where a speech model that tells languages apart runs already, with
the offer to add it as a station in that language. Nothing is added or confirmed here, and no
words or sound are kept; what it heard is kept with the find, as a probe's is. A kind of radio
not confirmed for listening is refused with the call that confirms it.
"""

from __future__ import annotations

from typing import Any

from wavescribe.radio import moment
from wavescribe.web.v1 import given
from wavescribe.web.v1.radio import MHZ, _classes, _confirming, _hz
from wavescribe.web.v1.table import Call, Param, Refused, b, n, nullable, obj, route, s

MOMENT = obj(
    ["mhz", "receiver", "state", "words", "speech", "music", "sounds_like", "telling", "offer"],
    description="a moment's listening asked for at a frequency, as it goes",
    mhz=n("the frequency asked for, in MHz"),
    receiver=nullable(s("the receiver whose window it is heard through, as the ask found it")),
    state=s(
        "waiting (for the receiver's next chance, within seconds), listening, heard, missed "
        "(not heard within two minutes: ask again), taken_back (listening to its kind was "
        "taken back before it was heard: confirm it to ask again), or none (nothing asked "
        "there)",
        enum=["waiting", "listening", "heard", "missed", "taken_back", "none"],
    ),
    words=nullable(s("how it stands, or what it heard, in the person's words")),
    speech=nullable(b("once heard: whether someone spoke")),
    music=nullable(b("once heard: whether music played")),
    sounds_like=nullable(
        s("once heard: the language the speech sounds like, a guess, never the station's")
    ),
    telling=b("the language of what it heard is still being told: read again for it"),
    offer=nullable(
        obj(
            ["language", "words"],
            description="once speech was heard and it isn't one of your stations: what adding "
            "it offers, never done by itself",
            language=nullable(s("the language it sounds like; null: none, so ask which")),
            words=s(),
        )
    ),
)
HEARD_EXAMPLE = {
    "mhz": 9.6,
    "receiver": "a",
    "state": "heard",
    "words": "Speech; it sounds like French.",
    "speech": True,
    "music": False,
    "sounds_like": "fr",
    "telling": False,
    "offer": {"language": "fr", "words": "Sounds like French. Add it as a station in French?"},
}
REFUSALS = (
    "acknowledge",
    "not_given",
    "digital",
    "ssb",
    "no_sound",
    "cant_hear",
    "not_covered",
    "busy",
    "paused",
)


def _freq(call: Call, mhz: object) -> int:
    """The frequency asked about, in Hz, once this token may be given the kind a moment there
    listens as (``moment.kind_at``: a find's own, held and shown under, else the place's)."""
    hz = _hz(mhz)
    if hz is None or hz <= 0:
        raise Refused(400, "bad_request", "bad request: mhz must be a frequency in MHz")
    kind = moment.kind_at(call.app.marks, hz)
    given.aimed(_classes(call), hz, call.app.radio.region()[0], kind=kind)
    return hz


@route(
    "POST",
    "/radio/moment",
    gate="receiver",
    name="ask_moment",
    scope="control",
    tag="radio",
    summary="Listen to a signal for a moment and say what it is",
    body=obj(["mhz"], mhz=MHZ),
    response=obj(["moment"], moment=MOMENT),
    example={"moment": {**HEARD_EXAMPLE, "state": "waiting", "words": moment.WORDS["waiting"]}},
    refusals=REFUSALS,
)
def _ask(call: Call) -> dict[str, Any]:
    """A receiver whose window takes the frequency in, on already and free or writing stations,
    listens to it at its next chance (no retune): about 8 seconds of sound, 16 at most, then
    ``GET`` says what it heard. Each refusal says the way out."""
    hz = _freq(call, (call.body or {}).get("mhz"))
    app = call.app
    return {
        "moment": _confirming(
            call,
            lambda: moment.ask(app.marks, app.radio.busy, hz, paused=app.paused_since is not None),
        )
    }


@route(
    "GET",
    "/radio/moment",
    name="get_moment",
    scope="control",
    tag="radio",
    summary="How a moment's listening asked for goes, and what it heard",
    params=(Param("mhz", n(minimum=0), "the frequency asked for (MHz)", required=True),),
    response=obj(["moment"], moment=MOMENT),
    example={"moment": HEARD_EXAMPLE},
    refusals=("not_given",),
)
def _told(call: Call) -> dict[str, Any]:
    hz = _freq(call, call.query.get("mhz"))
    return {"moment": moment.told(call.app.marks, hz)}
