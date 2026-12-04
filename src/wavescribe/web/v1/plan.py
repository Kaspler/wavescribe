# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: stations you can add from here (radio/plan.py): what a look around found, the
plan for the receivers plugged in here, and adding it in one call, as the page's result of a look
around does.

Finds are the heard list's, so a token is given only the kinds of radio it may be given
(``Call.exports``), as the radio routes give finds. Following a find of a kind of radio that asks
first needs listening to that kind confirmed first, an admin token's own call
(``POST /radio/confirmations/{kind}/listen``); a batch never confirms anything by itself."""

from __future__ import annotations

from typing import Any

from wavescribe.web.v1.core import HEAR_NOTE
from wavescribe.web.v1.table import STARTS, Call, Param, arr, b, i, n, nullable, obj, route, s

WORDS = s("a sentence the page shows as it is")
FIND = obj(
    ["id", "freq_hz", "class", "asks_first"],
    id=s("the find's id: its frequency in Hz, as text"),
    freq_hz=i(),
    mhz=n(),
    band=nullable(s()),
    group=nullable(s("the look's group: broadcast, amateur…")),
    **{"class": s("its kind of radio (broadcast, amateur, utility, private)")},
    mode=s(),
    name=nullable(s("the station's own name (RDS), or the one you gave it")),
    kind=nullable(
        s("talk or music, from its programme type, where that says", enum=["talk", "music"])
    ),
    pty_name=nullable(s()),
    snr_db=nullable(n("how far over its noise it was heard")),
    strength=nullable(s(enum=["strong", "fair", "weak"])),
    same_as=nullable(s("the find with the same programme, heard more strongly")),
    asks_first=b("its kind of radio needs your confirmation before it is added"),
    listen_first=b(
        "a signal on medium wave or shortwave: never proposed as a station; hear it to tell"
    ),
    note=nullable(s("with listen_first: what was seen, and to listen to it")),
    hear_note=HEAR_NOTE,
    kept=nullable(obj(description="your station that has it already", station=s(), name=s())),
    short=nullable(
        s(
            "the few words a label shows after its frequency, as the marks' ladder "
            "gives them: its name, else what was heard, else listening…; null while "
            "nothing truthful can be said"
        )
    ),
)
WINDOW = obj(
    ["receiver", "centre_mhz", "moves", "finds", "words"],
    receiver=s(),
    centre_mhz=n("where it is, or goes"),
    moves=b(),
    finds=arr(s(), description="the finds it writes"),
    antenna=nullable(s("no_antenna or antenna_unsuited: why it may hear them less well")),
    better=nullable(s("a receiver whose antenna suits them")),
    weak=arr(s()),
    outshone=arr(s()),
    words=WORDS,
    note=nullable(WORDS),
)
PLAN = obj(
    ["id", "rule", "words", "now", "windows", "choose", "not", "more"],
    id=s("this plan: send it back with POST to add it only as it stands"),
    rule=WORDS,
    words=WORDS,
    start=nullable(s("the button: Start with these (n)")),
    now=arr(s(), description="the finds written with it, in the order chosen"),
    windows=arr(WINDOW),
    choose=arr(
        obj(
            ["find", "instead_of", "words"],
            find=s(),
            ticked=b(),
            instead_of=arr(s(), description="the finds it would replace; none: it fits too"),
            words=WORDS,
        )
    ),
    **{
        "not": arr(
            obj(
                ["find", "reason", "words"],
                find=s(),
                ticked=b(),
                reason=s(
                    enum=[
                        "needs_receiver",
                        "out_of_reach",
                        "weak",
                        "mac_limit",
                        "same_programme",
                        "heard_nothing",
                    ]
                ),
                words=WORDS,
                fix=nullable(WORDS),
            )
        )
    },
    more=arr(
        arr(s()),
        description="the windows more receivers like these would add, the "
        "first the one more receiver would reach",
    ),
)
CAPACITY = obj(
    ["receivers", "mac"],
    receivers=obj(
        free=i("the receivers free to move"),
        used=i("those the plan gives finds to, moving or not"),
        left_free=i("those it leaves free"),
        left_free_receivers=arr(
            obj(["receiver", "name"], receiver=s(), name=s("as the page names it: A")),
            description="the receivers it leaves free",
        ),
        left_free_words=nullable(s("the receivers it leaves free: C free; null when none is")),
        heard_nothing=arr(
            obj(["receiver", "name"], receiver=s(), name=s()),
            description="free receivers that heard nothing on the "
            "look around's FM stretch: never given its finds, counted "
            "neither used nor left free",
        ),
        short_by=i(),
        words=WORDS,
    ),
    mac=obj(
        write_max=nullable(i()),
        translate_max=nullable(i()),
        write_at_least=nullable(
            i("every step tried kept up: not measured higher, so it caps nothing")
        ),
        translate_at_least=nullable(
            i("every step tried kept up: not measured higher, so it caps nothing")
        ),
        measured=b("a measurement fits this Mac: null limits cap nothing"),
        models=arr(s()),
        how=nullable(s()),
        writing=i(),
        translating=i(),
        room=nullable(i()),
        words=nullable(
            s(
                "what the plan says of this Mac's capacity, once it is measured; "
                "null until then (nothing is capped)"
            )
        ),
    ),
)
FOUND = obj(
    ["finds", "groups", "asks_first", "seen_only", "words"],
    finds=arr(FIND),
    words=s(
        "what was found, in sentences, ending with what isn't listed: finds waiting for a "
        "confirmation (the condition, and where it is asked), then signals a fact rules out "
        "(with the fact)"
    ),
    seen_only=arr(
        obj(
            description="finds of a kind no station can be made of, whatever is "
            "confirmed (digital radio: nothing decodes it): counted, never listed",
            count=i(),
            fact=s(),
            **{"class": s()},
        )
    ),
    groups=arr(obj(group=s(), name=s(), count=i(), talk=i(), music=i(), words=WORDS)),
    asks_first=arr(
        obj(
            description="finds of a kind that asks first, not yet confirmed: counted "
            "only, never ticked or added",
            group=s(),
            name=s(),
            count=i(),
            after=s("the confirmation they wait for (listen)"),
            words=WORDS,
            **{"class": s()},
        )
    ),
)
EXAMPLE_FIND = {
    "id": "98000000",
    "freq_hz": 98_000_000,
    "mhz": 98.0,
    "band": "fm",
    "group": "broadcast",
    "class": "broadcast",
    "mode": "wfm",
    "name": "Valley Talk",
    "kind": "talk",
    "pty_name": "News",
    "snr_db": 30.0,
    "strength": "strong",
    "same_as": None,
    "asks_first": False,
    "listen_first": False,
    "note": None,
    "hear_note": None,
    "kept": None,
    "short": "Valley Talk",
}
EXAMPLE = {
    "from": "look",
    "look": {"started": 1764403200.0, "phase": "done", "looked": ["broadcast"], "not_looked": []},
    "found": {
        "finds": [EXAMPLE_FIND],
        "words": "Found 1. Radio stations: 1 (1 talk).",
        "groups": [
            {
                "group": "broadcast",
                "name": "Radio stations",
                "count": 1,
                "talk": 1,
                "music": 0,
                "words": "Radio stations: 1 (1 talk)",
            }
        ],
        "asks_first": [],
        "seen_only": [],
    },
    "plan": {
        "id": "3f0c2a9b1d4e",
        "rule": "Talk first, then …",
        "start": "Start with these (1)",
        "words": "You can add Valley Talk now, moving receiver B.",
        "now": ["98000000"],
        "windows": [
            {
                "receiver": "b",
                "centre_mhz": 98.8,
                "moves": True,
                "finds": ["98000000"],
                "antenna": None,
                "better": None,
                "weak": [],
                "outshone": [],
                "note": None,
                "words": "Receiver B moves to 98.8 MHz to write Valley Talk.",
            }
        ],
        "choose": [],
        "not": [],
        "more": [],
    },
    "capacity": {
        "receivers": {
            "free": 1,
            "used": 1,
            "left_free": 0,
            "left_free_receivers": [],
            "left_free_words": None,
            "heard_nothing": [],
            "short_by": 0,
            "words": "These receivers can reach everything found that comes in well.",
        },
        "mac": {
            "write_max": None,
            "translate_max": None,
            "write_at_least": None,
            "translate_at_least": None,
            "measured": False,
            "models": [],
            "how": None,
            "writing": 0,
            "translating": 0,
            "room": None,
            "words": None,
        },
    },
    "words": "You can add Valley Talk now, moving receiver B.",
}
KEPT_ROW = obj(
    ["find", "station", "name", "state", "words"],
    find=s(),
    station=s(),
    name=s(),
    receiver=nullable(s()),
    state=s(
        "running; starting (made and given a receiver, not running yet: a "
        "moment, not stuck); waiting",
        enum=["running", "starting", "waiting"],
    ),
    reason=nullable(s("why it waits: the receivers' code, or not_started")),
    station_reason=nullable(
        s(
            "the station's own line, as the stations list says "
            "it: it plays without text until a model is there…"
        )
    ),
    words=WORDS,
)


def _classes(call: Call) -> frozenset[str] | None:
    """The kinds of radio whose finds this request may be given (None: all)."""
    leaving = call.exports()
    return None if leaving is None else leaving.classes


@route(
    "GET",
    "/radio/plan",
    name="get_radio_plan",
    scope="control",
    tag="radio",
    covers=("GET /radio/plan",),
    summary="Stations you can add from here: what a look around found, and a plan for the "
    "receivers plugged in here",
    params=(
        Param("all", b(), "from everything heard, not only the last look around"),
        Param(
            "finds",
            arr(s()),
            "the plan for these finds (ids, comma-separated) instead "
            "of the proposal, or none for nothing chosen; nothing changes",
        ),
    ),
    response=obj(
        ["from", "found", "plan", "capacity", "words"],
        **{"from": s(enum=["look", "heard"])},
        look=nullable(obj()),
        found=FOUND,
        plan=PLAN,
        capacity=CAPACITY,
        words=WORDS,
    ),
    example=EXAMPLE,
)
def _plan(call: Call) -> Any:
    """The proposal: talk first, then stations that don't say what they send, then music, the
    strongest first, as many as the free receivers can hold, never a weak find or one of a kind
    that asks first. A receiver writing stations never moves. Every part has ``words``."""
    from wavescribe.radio import plan

    query = dict(call.query)
    return plan.view(call.app, query, classes=_classes(call))


@route(
    "POST",
    "/radio/plan",
    name="follow_radio_plan",
    scope="control",
    tag="radio",
    covers=("POST /radio/plan",),
    summary="Add the finds chosen as stations: their receivers move",
    body=obj(
        ["finds"],
        finds=arr(s(), description="the finds to add, by id"),
        languages=obj(
            additional=s(),
            description="a find's id -> the language spoken "
            "there (BCP-47); else the language said to be on the air at the "
            "first run (several: told apart among them), else told apart by "
            "itself",
        ),
        plan=s(
            "the plan's id as GET gave it: refused (code changed) if the plan is no longer that one"
        ),
    ),
    response=obj(
        ["started", "waiting", "moved", "refused", "words"],
        started=arr(KEPT_ROW),
        waiting=arr(KEPT_ROW),
        moved=arr(obj(receiver=s(), from_mhz=n(), to_mhz=n(), words=WORDS)),
        refused=arr(
            obj(
                ["find", "code", "error"],
                find=s(),
                name=s(),
                code=s(
                    "acknowledge (not confirmed for listening), fact "
                    "(ruled out whatever is confirmed: digital radio), "
                    "kept, or a station's own refusal"
                ),
                error=WORDS,
                says=s("for code acknowledge: the sentence to confirm"),
                confirm=s("for code acknowledge: the call that confirms it"),
            )
        ),
        words=WORDS,
    ),
    example={
        "started": [
            {
                "find": "98000000",
                "station": "valley-talk",
                "name": "Valley Talk",
                "receiver": "b",
                "state": "running",
                "reason": None,
                "station_reason": None,
                "words": "Valley Talk added, running now.",
            }
        ],
        "waiting": [],
        "moved": [
            {
                "receiver": "b",
                "from_mhz": 110.0,
                "to_mhz": 98.8,
                "words": "Receiver B moved to 98.8 MHz.",
            }
        ],
        "refused": [],
        "words": "Added and running: Valley Talk.",
    },
    refusals=(
        "paused",
        "looking",
        "no_finds",
        "bad_finds",
        "unknown_find",
        "bad_languages",
        "changed",
        "stopping",
        *STARTS,
    ),
)
def _follow(call: Call) -> Any:
    """A find of a kind not confirmed for listening isn't added: it is in ``refused`` (code
    ``acknowledge``, with the sentence and the call that confirms it); nor is one a fact rules
    out, whatever is confirmed (code ``fact``: digital radio, which nothing decodes). Adding a
    station's own refusals come there too."""
    from wavescribe.radio import plan
    from wavescribe.web.v1.table import confirm_route

    body = {k: v for k, v in (call.body or {}).items() if k not in ("acknowledge", "by")}
    out = plan.keep(call.app, body, kinds=_classes(call))
    for row in out.get("refused") or []:
        if row.get("code") == "acknowledge" and row.get("kind"):
            row["confirm"] = confirm_route(row["kind"], "listen")
    return out
