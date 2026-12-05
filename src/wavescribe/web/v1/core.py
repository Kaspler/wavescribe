# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the API itself, how Wavescribe stands, and its stations."""

from __future__ import annotations

from typing import Any

from wavescribe import __version__, sound_input
from wavescribe.platform import sound
from wavescribe.radio.bandplan import PRIVACY
from wavescribe.radio.writer import REASONS
from wavescribe.settings import OVERRIDE_KEYS
from wavescribe.web import api
from wavescribe.web.v1 import given
from wavescribe.web.v1.table import (
    ID,
    PREFIX,
    STARTS,
    Call,
    Refused,
    arr,
    b,
    i,
    n,
    no_station,
    nullable,
    obj,
    route,
    s,
)

# -- the API ----------------------------------------------------------------------------------

TOKEN = obj(
    ["id", "label", "scopes"],
    id=s("the token's id, as the token list shows it (`token list` on the command line)"),
    label=s(),
    scopes=arr(s(enum=["read", "push", "control", "admin"])),
    created=i("when it was made, in seconds since 1970"),
    all_kept=b("on this machine it reads everything kept, radio that stays here included"),
    remote=b("a control or admin token that may also be used from other machines"),
)


@route(
    "GET",
    "/",
    name="api_index",
    scope="read",
    tag="api",
    summary="The API's version, and the token this request came with",
    response=obj(
        ["api", "version", "token", "here"],
        api=s(const="v1"),
        version=s(),
        token=TOKEN,
        here=b("the request came from this machine, not through a proxy"),
        grants=arr(
            s(enum=["read", "push", "control", "admin"]),
            description="what the token's scopes let it do",
        ),
        openapi=s("where the API description is"),
    ),
    example={
        "api": "v1",
        "version": "0.1.0a1",
        "here": True,
        "openapi": "/api/v1/openapi.json",
        "token": {"id": "3f9c0a1b", "label": "agent", "scopes": ["control"], "created": 1764400000},
    },
)
def _index(call: Call) -> Any:
    from wavescribe.app import token_grants

    token = {k: v for k, v in (call.token or {}).items() if k in TOKEN["properties"]}
    return {
        "api": "v1",
        "version": __version__,
        "token": token,
        "here": call.here,
        "grants": sorted(token_grants(call.token or {})),
        "openapi": f"{PREFIX}/openapi.json",
    }


# -- how it stands ----------------------------------------------------------------------------


@route(
    "GET",
    "/status",
    name="get_status",
    core=True,
    scope="read",
    tag="status",
    summary="How listening stands: running or not, how many stations, a problem if any",
    response=obj(
        ["version", "state", "paused", "ready", "stations", "listening"],
        version=s(),
        started=s("when this run started (ISO 8601)"),
        state=s("as the page's header says it", enum=["listening", "paused", "loading", "problem"]),
        problem=nullable(s("what is wrong, when state is problem")),
        paused=b(),
        ready=b("the models are loaded"),
        stations=i("how many stations there are"),
        listening=i("how many of them run now"),
    ),
    example={
        "version": "0.1.0a1",
        "started": "2026-11-29T08:00:00+00:00",
        "state": "listening",
        "problem": None,
        "paused": False,
        "ready": True,
        "stations": 3,
        "listening": 2,
    },
)
def _status(call: Call) -> Any:
    """The stations a token can't see (of a kind of radio it isn't given) aren't counted, as for
    the feed."""
    hello = call.hub.hello(call.exports(), call.h.server.server_address)
    keys = ("version", "started", "state", "problem", "paused", "ready", "stations", "listening")
    return {k: hello.get(k) for k in keys}


@route(
    "GET",
    "/hello",
    name="get_hello",
    scope=None,
    tag="status",
    summary="Where this Wavescribe is and how it stands, for a program that started it or "
    "watches it; no token needed",
    response=obj(
        ["app", "version", "host", "port", "url", "started", "state", "stations", "listening"],
        app=s(const="wavescribe"),
        version=s(),
        pid=i("its process; only to this machine"),
        host=s(),
        port=i(),
        url=s("its page, at this machine's loopback address"),
        home=s("its home folder; only to this machine"),
        started=s("when this run started (ISO 8601)"),
        paused=b(),
        stations=i("how many stations there are: 0 in a new home"),
        listening=i("how many of them run now"),
        ready=b("the models are loaded"),
        state=s(enum=["listening", "paused", "loading", "problem"]),
        problem=nullable(s()),
        downloads=obj(description="the model downloads now"),
        mac_app=b("the Mac app started it"),
        notifier=s(
            "who shows notifications: app, server, or none while the program says they are "
            "turned off; only to this machine"
        ),
        microphone_question=b(
            "something waits on the Mac's question about the microphone (a test of the sound, "
            "a station on an input starting), which the Mac app then asks; only to this machine"
        ),
    ),
    example={
        "app": "wavescribe",
        "version": "0.1.0a1",
        "host": "127.0.0.1",
        "port": 8765,
        "url": "http://127.0.0.1:8765/",
        "started": "2026-11-29T08:00:00+00:00",
        "state": "listening",
        "stations": 3,
        "listening": 2,
    },
)
def _hello(call: Call) -> Any:  # allowed: JSON, as each route here answers
    """The ready file's fields and how things stand (web/server.py ``Hub.hello``), as a program
    polls it while it waits for a start: to another machine, without the process, the home, who
    shows notifications, the microphone's question, or why a download failed."""
    return call.hub.hello(call.h.exports(), call.h.server.server_address)


@route(
    "POST",
    "/notify/test",
    name="test_notification",
    scope=None,
    tag="status",
    summary="Send a test notification, sounding as a high alert does, the way a real one "
    "would be shown",
    response=obj(
        ["shown_by"],
        shown_by=s(enum=["app", "server", "nobody"]),
        logged_only=b("this machine can't show notifications: it was only written to the log"),
        why=s("why it isn't on screen, with logged_only, or while they are turned off"),
    ),
    example={"shown_by": "app"},
    refusals=("notify_here_only", "no_notifier"),
)
def _test_notification(call: Call) -> Any:  # allowed: as _hello
    """Only from this machine with the page's header, not through a proxy unless the request
    carries this machine's control key, as a notification's answer is (403
    ``notify_here_only``); 409 ``no_notifier`` where this run shows none."""
    from wavescribe.web.server import test_notification

    _notifier(call)
    return test_notification(call.hub)


def _notifier(call: Call) -> Any:  # allowed: as _hello
    """This run's notifier, for a program on this machine with the page's header."""
    from wavescribe.web import feed

    if not feed.notify_allowed(call.h):
        raise Refused(403, "notify_here_only", feed.NOTIFY_HERE_ONLY)
    if call.hub.notifier is None:
        raise Refused(409, "no_notifier", "This run shows no notifications.")
    return call.hub.notifier


@route(
    "POST",
    "/notify/{id}/{answer}",
    name="answer_notification",
    scope=None,
    tag="status",
    path_params={
        "id": {"type": "string", "pattern": "^[0-9a-f-]+$", "maxLength": 36},
        "answer": {"type": "string", "enum": ["shown", "failed"]},
    },
    summary="What became of a notification a program on this machine took over: shown, or "
    "failed with why (then Wavescribe posts it itself)",
    body=obj((), additional=False, why=s("why it couldn't be shown", maxLength=500)),
    response=obj(["shown_by"], shown_by=s(enum=["app", "server"])),
    example={"shown_by": "app"},
    refusals=("notify_here_only", "not_found", "late", "no_notifier"),
)
def _answer_notification(call: Call) -> Any:  # allowed: as _hello
    """Only from this machine with the page's header, not through a proxy unless the request
    carries this machine's control key, as the live feed hands the notifications over
    (docs/FEED.md): else 403 ``notify_here_only``. An id never
    sent is 404 ``not_found``; one settled already is 409 ``late``, with who showed it."""
    from wavescribe.alerts.notify import Late, Unknown

    notifier = _notifier(call)
    shown = call.path["answer"] == "shown"
    why = None if shown else str((call.body or {}).get("why") or "")
    try:
        return {"shown_by": notifier.answer(call.path["id"], shown, why)}
    except Unknown:
        raise Refused(404, "not_found", "No notification with that id was sent here.") from None
    except Late as e:
        raise Refused(
            409, "late", f"Too late: it was shown by the {e.by}.", shown_by=e.by
        ) from None


@route(
    "GET",
    "/health",
    name="get_health",
    core=True,
    scope="control",
    tag="status",
    summary="The machine's health, as the page's Health shows it: memory, power, the store, "
    "outputs and models",
    example={"uptime_s": 3600, "state": "listening", "problem": None},
)
def _health(call: Call) -> Any:
    """How listening stands (``state``, ``problem``) as ``GET /status`` says it to this token:
    the trouble of a station it can't see is never said, as the feed says it to another
    machine. Nor is such a station among those whose lag and waiting rule checks are counted,
    and whether the machine keeps up (``pipeline.load``) names it "a station"."""
    out = call.app.status_view()
    exports = call.exports()
    if exports is not None:
        out["state"], out["problem"] = call.hub.condition(exports)
    hidden = given.hidden_of(call)
    if not hidden:
        return out
    pipeline, rules = out.get("pipeline"), out.get("llm_rules")
    for part, key in ((pipeline, "lag"), (rules, "waiting")):
        if isinstance(part, dict) and isinstance(part.get(key), dict):
            part[key] = {sid: v for sid, v in part[key].items() if sid not in hidden}
    if isinstance(pipeline, dict) and "load" in pipeline:
        pipeline["load"] = call.app.pipeline.load(hide=hidden)
    return out


# -- stations ---------------------------------------------------------------------------------

# What an add form fills a new station from (app.py ``defaults_view``).
DEFAULTS = obj(
    ["language", "translate_to", "translate_state"],
    language=nullable(s("the language a new station is in, BCP-47; null where none is given")),
    translate_to=arr(s(), description="the home's translation languages, BCP-47"),
    translate_state=s(
        enum=["unset", "none", "set"],
        description="the home's languages: never chosen, the original words only, or chosen",
    ),
)

# Fields of a station the page sets and the API takes, as stations.toml names them
# (config/stations.example.toml). Others (a radio station's receiver and frequency) pass to the
# same checks.
STATION_FIELDS: dict[str, dict[str, Any]] = {
    "id": {**ID, "description": "made from the name when not given"},
    "name": s(
        "what to call it; needed to add one, but on a sound input, which is called by what it "
        "is until named (Microphone, Radio by cable)",
        maxLength=80,
    ),
    "language": s("BCP-47, or auto"),
    "translate_to": nullable(arr(s(), description="BCP-47 tags; null follows the home's")),
    "alert_languages": arr(s()),
    "stream": s("an internet stream's URL"),
    "stream_hls": s("an internet stream's HLS address (.m3u8); with stream too, stream is heard"),
    "remote": s("another Wavescribe's address, to follow one of its stations through its feed"),
    "remote_station": s("with remote: that station's id over there"),
    "remote_token": s("with remote: a feed token that Wavescribe gave, where it asks for one"),
    "privacy": s(
        "a remote station's kind of radio, as that Wavescribe says it; a sound input's, the kind "
        "of radio it hears (broadcast unless given), which a change corrects: what was kept "
        "keeps the kind it was kept as, and what leaves goes by the stricter. A kind that asks "
        "a confirmation to listen to is refused until it is given (acknowledge)",
        enum=PRIVACY,
    ),
    "input": {
        "type": ["string", "object"],
        "properties": {
            "device": s("the input's name, as GET /inputs lists it"),
            "via": s(
                "microphone or cable; left out, guessed from the input (a guess: change it "
                "when it is wrong)",
                enum=list(sound.VIA),
            ),
            "key": s("what the system knows it by, as GET /inputs lists it"),
        },
        "description": "a sound input it hears: its name, or {device, via, key}; a change may "
        "give via alone, the input staying the one it is; one input is one station",
        "example": {"device": "USB Audio Device", "via": "cable"},
    },
    "transcribe": b("write down what is said (false: listen only)"),
    "translate": b(),
    "asr_model": nullable(s()),
    "mt_model": nullable(s()),
    "disabled": b("switched off: not started, kept in the list"),
    "priority": i(),
    "device": s("a radio station's receiver, by id, or any (whichever hears it)"),
    "mhz": arr(
        n(example=145.5),
        description="a radio station's frequency in MHz (NFM or AM)",
        example=[145.5],
    ),
    "fm_mhz": arr(
        n(example=98.6), description="a broadcast FM station's frequency in MHz", example=[98.6]
    ),
    "mode": s("nfm or am, for mhz"),
    "channel_khz": n("a narrowband channel's width in kHz"),
    "squelch_db": n("a narrowband channel's squelch level in dBFS; left out, it is automatic"),
    "deemphasis_us": n("broadcast FM's de-emphasis: 50 (most of the world) or 75 (the Americas)"),
    "mw_khz": n(
        "a medium-wave frequency in kHz, kept with the station as a note; to hear it there, add "
        "a station at that frequency (mhz, am) on a receiver that reaches medium wave"
    ),
    "languages": arr(s(), description="with language auto: the languages it may be; empty: any"),
    "pin": b("stay on its receiver: a move that would leave it unwritten is refused"),
    "privacy_floor": s(
        "a stricter kind of radio kept for it after a change of region", enum=PRIVACY
    ),
    "watch": {
        "type": ["string", "array"],
        "items": {"type": "number"},
        "description": "a band watch: a band's id, or [lo_mhz, hi_mhz]",
    },
    "threshold_db": n("a band watch: how far over its noise a channel counts as busy, in dB"),
    "accept_invalid_certificate": b(
        "an internet stream: open it even when its HTTPS certificate can't be checked "
        "(expired, another name, self-signed), so anyone on the way could change what it sends; "
        "true needs an admin token, false (taking it back) a control token"
    ),
}
# What a change to a station takes (app.update_station): following another Wavescribe and a
# medium-wave note only on a station added here, not on one from the stations file.
CHANGES = OVERRIDE_KEYS - {"acknowledge"} | {"remote", "remote_station", "remote_token", "mw_khz"}


def _or_null(field: dict[str, Any]) -> dict[str, Any]:
    """A field of a change, which null takes back (to the stations file's, or none), as the
    page's Undo page changes does."""
    kinds = field.get("type", [])
    return field if "null" in ([kinds] if isinstance(kinds, str) else kinds) else nullable(field)


CHANGE_FIELDS: dict[str, dict[str, Any]] = {
    k: _or_null(v) for k, v in STATION_FIELDS.items() if k in CHANGES
}
# A find's, a mark's or a heard entry's (``offers.hear_note``).
HEAR_NOTE = nullable(
    s("the sentence beside its Hear it: a wide signal that isn't FM radio; null elsewhere")
)
VOICE_NOTE = nullable(
    s(
        "what a listener there should know first: voices sent as single sideband, which "
        "can't be turned into speech yet, so a garbled hiss, not words"
    )
)
# A station on a sound input: what it hears (sound_input.view).
INPUT = obj(
    ["device", "via", "level", "level_db", "keeps_sound", "leaves", "state"],
    device=nullable(
        s(
            "the input's name, as this machine lists it; null but to the page and admin tokens "
            "used on this machine, since it says what is plugged in here"
        )
    ),
    via=s("whether it is the microphone or a cable from a radio", enum=list(sound.VIA)),
    level=nullable(
        s(
            "how loud what comes in is: silent, low, good or loud; null while it doesn't run",
            enum=list(sound_input.LEVELS),
        )
    ),
    level_db=nullable(n("its loudness in dBFS (0 is the loudest)")),
    keeps_sound=b("whether its sound may be kept and played: never for a microphone"),
    leaves=nullable(
        b(
            "a microphone: whether what it writes down may leave this machine (off until the "
            "person turns it on, POST /stations/{id}/microphone); null for a cable, which "
            "follows its kind of radio"
        )
    ),
    state=nullable(
        s(
            "why it hears nothing: unplugged, microphone_ask (the system asks the person whether "
            "it may record), microphone_unanswered (asked for a while unanswered: it can't be "
            "shown where this runs) or microphone_refused (they said no); null while it hears",
            enum=list(sound_input.STATES),
        )
    ),
)
STATION = obj(
    ["id", "name", "running", "kind"],
    id=ID,
    name=s(),
    language=s(),
    translate_to=arr(s()),
    kind=s(enum=["stream", "sdr", "remote", "input"]),
    running=b(),
    disabled=b(),
    available=b(),
    reason=nullable(s("why it can't run, or runs less")),
    privacy=nullable(s("its kind of radio (broadcast, amateur, utility, private, digital)")),
    transcribe=b(),
    translate=b(),
    asr_model=nullable(s()),
    mt_model=nullable(s()),
    waiting_why=nullable(s("why a radio station kept on doesn't run now")),
    band=nullable(s("a radio station's band of the region's plan, by id")),
    note=VOICE_NOTE,
    # A radio station's: where it is heard, which receiver may write it, and why it doesn't run.
    device=s("a radio station's receiver, by id, or any (whichever hears it)"),
    fm_mhz=STATION_FIELDS["fm_mhz"],
    mhz=STATION_FIELDS["mhz"],
    watch=nullable(STATION_FIELDS["watch"]),
    listen_only=b("plays without text until its models are downloaded (reason says which)"),
    out_of_reach=nullable(s("why its receiver doesn't hear it")),
    receiver=nullable(s("the receiver it was given, by id, or any")),
    pinned=nullable(s("the receiver it stays on (or any), where it is pinned")),
    kept=b("switched on: written whenever a receiver hears it"),
    written_by=nullable(s("the receiver writing it now, by id")),
    waiting=nullable(s("why a station kept on doesn't run now", enum=list(REASONS))),
    waiting_on=nullable(s("the one receiver it waits for, by id: the one waiting_why names")),
    input=INPUT,
)
STATION_EXAMPLE = {
    "id": "news",
    "name": "News",
    "language": "fr",
    "translate_to": ["en"],
    "kind": "stream",
    "running": True,
    "disabled": False,
    "available": True,
    "reason": None,
    "privacy": "broadcast",
    "transcribe": True,
    "translate": True,
    "asr_model": "parakeet-tdt-0.6b-v3",
    "mt_model": "qwen3.5-9b",
    "waiting_why": None,
}
# What adding a radio station answers besides the station (add_station, tune): the receiver
# writing it now, or null while it waits; and a receiver lent elsewhere kept as its place.
WRITER = nullable(
    obj(
        ["id", "moved"],
        id=s(),
        center_mhz=n("left out where the kind of radio there may not be given to this token"),
        moved=b("it changed place for this"),
        gain_db=n("only when it took a gain given by hand for the station: that gain"),
        gain_words=s(
            "with gain_db: what it says, naming the other stations that run at that gain too"
        ),
        description="the receiver writing it now; null while it waits",
    )
)
LOAN_KEPT = nullable(
    obj(
        ["receiver", "moved", "stopped", "words"],
        receiver=s(),
        moved=obj(description="the move's own answer, with undo"),
        stopped=arr(s("a station it no longer hears, by name")),
        words=s(),
        description="a receiver lent elsewhere kept as its place",
    )
)
ADDED = {
    **STATION,
    "properties": {
        **STATION["properties"],
        "receiver": WRITER,
        "loan_kept": LOAN_KEPT,
        "guess": nullable(
            s(
                "a station on a sound input whose via was left out and taken as a microphone for "
                "being unsure: the sentence that says so, and how to say it is a cable"
            )
        ),
    },
}
# What a token that reads only what may leave doesn't get of a station: where its audio comes
# from (a stream's address can carry a key) and another Wavescribe's access code.
STAYS_HERE = ("stream", "stream_hls", "remote", "remote_station", "remote_token")


NAMELESS = "body.name is required: only a station on a sound input is named by what it is"


def told(call: Call, row: dict[str, Any]) -> dict[str, Any]:
    """A station as this caller is told it: an input's device name only to the page on this
    machine and admin tokens used on it, since it says what is plugged in here."""
    inp = row.get("input")
    if not isinstance(inp, dict) or (call.here and call.may("admin")):
        return row
    return {**row, "input": {**inp, "device": None}}


def _stations(call: Call) -> list[dict[str, Any]]:
    """The page's station rows: of the kinds of radio the token is given (a token that reads
    all that is kept, used on this machine, is given every kind); to a read token, without
    where their audio comes from; but to an admin on this machine, without an input's device
    name."""
    hidden = given.hidden_of(call)
    rows = [told(call, r) for r in call.app.stations_view() if r["id"] not in hidden]
    leaving = None if call.may("control") else call.exports()
    if leaving is None:
        return rows
    return [
        {k: v for k, v in r.items() if k not in STAYS_HERE}
        for r in rows
        if r["id"] in leaving.stations
    ]


@route(
    "GET",
    "/stations",
    name="list_stations",
    core=True,
    scope="read",
    tag="stations",
    summary="The stations, each as the page lists it, and what a new one is made from",
    response=obj(["stations", "defaults"], stations=arr(STATION), defaults=DEFAULTS),
    example={
        "stations": [STATION_EXAMPLE],
        "defaults": {"language": "es-ES", "translate_to": ["en"], "translate_state": "set"},
    },
)
def _list(call: Call) -> Any:
    return {"stations": _stations(call), "defaults": call.app.defaults_view()}


@route(
    "GET",
    "/stations/{id}",
    name="get_station",
    core=True,
    scope="read",
    tag="stations",
    summary="One station, as the page lists it",
    response=STATION,
    example=STATION_EXAMPLE,
    refusals=("not_found",),
)
def _get(call: Call) -> Any:
    found = next((r for r in _stations(call) if r["id"] == call.path["id"]), None)
    if found is None:
        raise no_station(call.path["id"])
    return found


def _set_up(call: Call) -> None:
    """An id no station has: 404 ``not_found``, as on the other station routes (the app says it
    as a setting's error). Set up is as ``App.stop_station`` counts it: one whose page entry
    broke too, and one still running."""
    app, sid = call.app, call.path["id"]
    known = {st.id for st in app.config.stations}
    known |= {st.get("id") for st in app.settings.get("station") or []}
    if sid not in known and sid not in app.running():
        raise no_station(sid)


def _acknowledged(call: Call) -> dict[str, Any]:
    """The body as the station takes it: ``acknowledge`` left out (nothing here confirms a kind
    of radio as a side effect; ``POST /radio/confirmations/{kind}/listen`` or
    ``/stations/{id}/confirm`` does, an admin token's own call), and opening a stream whose
    certificate can't be checked asks an admin token (taking that back asks nothing more)."""
    if call.body and call.body.get("accept_invalid_certificate") is True:
        call.needs("admin", "accept_invalid_certificate")
    return {k: v for k, v in (call.body or {}).items() if k != "acknowledge"}


def _waits(call: Call, run: Any) -> Any:
    """A station of a kind not confirmed for listening is refused (409 ``acknowledge``), naming
    the call that confirms it."""
    from wavescribe.web.v1.radio import _confirming

    return _confirming(call, run)


def _input_here(call: Call) -> None:
    """A station's sound input is given only on this machine (``inputs_here_only``): its name
    says what is plugged in here, and a microphone hears the room."""
    if isinstance(call.body, dict) and call.body.get("input") and not call.here:
        raise Refused(403, "inputs_here_only", sound_input.INPUT_HERE_SAYS)


@route(
    "POST",
    "/stations",
    name="add_station",
    core=True,
    scope="control",
    tag="stations",
    status=200,
    summary="Add a station: an internet stream, radio on a receiver, or a sound input",
    body=obj(
        (),
        **STATION_FIELDS,
        start=b("start it now"),
        retune=b("yes to moving its receiver, when the answer asked (code retune)"),
    ),
    response=ADDED,
    example=STATION_EXAMPLE,
    refusals=(
        "acknowledge",
        "input_taken",
        "microphone_guessed",
        "language",
        "retune",
        "not_reached",
        "out_of_band",
        "scope",
        "not_given",
        "stopping",
        "inputs_here_only",
        *STARTS,
    ),
    ahead=_input_here,
)
def _add(call: Call) -> Any:
    """A kind of radio not confirmed for listening is refused (code ``acknowledge``, with the
    call that confirms it). Radio on any receiver is always saved: where no receiver hears it
    now it waits, kept, and ``waiting_why`` says so; ``receiver`` is the receiver writing it,
    or null while it waits. On a receiver lent elsewhere whose window hears it, the loan is
    kept as the receiver's place when it starts (``loan_kept``). Where a receiver is, its own or
    a kept loan's, is left out for a kind of radio this token may not be given. A station is
    judged by the kind it would be made in (the band plan's kind at each of its frequencies, its
    channel as wide as it is made, each kind a watch covers, its ``privacy_floor``, a
    remote station's stated ``privacy``): of a kind this token isn't given, it is refused
    (``not_given``) and nothing is made."""
    from wavescribe.web.v1.radio import _classes, _ear_on, _station_open

    body, before, kinds = _acknowledged(call), _ear_on(call), _classes(call)
    if not body.get("name") and not body.get("input"):
        raise Refused(400, "bad_request", NAMELESS, fields=[NAMELESS])
    given.station_aimed(kinds, body, call.app.radio.region()[0], call.app)  # one it can see
    unsure = False
    if body.get("input"):  # its via guessed here, the system asked once
        heard_in, unsure = sound_input.for_add(body["input"])
        body = {**body, "input": heard_in}
    out = _waits(call, lambda: api._add_station(call.app, {}, {}, body, kinds=kinds))
    made = told(call, _station_open(call, out, before))
    return {**made, "guess": sound_input.unsure_says(made["id"]) if unsure else None}


@route(
    "POST",
    "/stations/{id}",
    name="update_station",
    scope="control",
    tag="stations",
    summary="Change a station: what is given changes",
    body={**obj(()), "properties": CHANGE_FIELDS},
    response=STATION,
    example=STATION_EXAMPLE,
    refusals=(
        "not_found",
        "acknowledge",
        "input_taken",
        "microphone_guessed",
        "not_input",
        "input_device",
        "scope",
        "not_given",
        "stopping",
        "inputs_here_only",
    ),
    ahead=_input_here,
)
def _update(call: Call) -> Any:
    """Switching on a station that is off until its kind of radio is confirmed is refused (code
    ``acknowledge``): confirm it (``POST /stations/{id}/confirm``, or the kind's
    ``/radio/confirmations/{kind}/listen``). A change that leaves the station of a kind of
    radio this token isn't given (by a frequency, a watch, a floor or a channel's width) is
    refused (``not_given``); nothing changes. A sound input's ``input`` may give ``via`` alone,
    which changes that alone: anything beside it is refused (``input_device``), as is a station
    not on a sound input (``not_input``). A change that says it is a microphone undoes an admin's
    letting it out or counting it as a cable. A ``key`` is kept only where the inputs list it
    with that name now."""
    _set_up(call)
    body, kinds = _acknowledged(call), given.classes_of(call)
    given.station_aimed(kinds, body, call.app.radio.region()[0])
    sid, who = call.path["id"], str((call.token or {}).get("id", "page"))
    out, undone = _waits(call, lambda: call.app.change_station(sid, body, kinds=kinds, by=who))
    if undone:
        call.acts.append("microphone_kept")  # a microphone again: its switch undone
    return told(call, out)


@route(
    "POST",
    "/stations/{id}/confirm",
    name="confirm_station",
    scope="admin",
    tag="stations",
    summary="Confirm that the person may listen to this station's kind of radio "
    "where they are (for the kind, as /radio/confirmations does)",
    body=obj(
        (),
        switch_on=b("also switch it on, when it was off until confirmed"),
        follow_region=s(
            "a station kept as a stricter kind after a change of region: the kind this region "
            "counts it as (its privacy_region), as the person was shown it; that kind is "
            "confirmed instead and the stricter one dropped",
            enum=PRIVACY,
        ),
    ),
    response=STATION,
    example=STATION_EXAMPLE,
    refusals=("not_found", "region_changed", "stopping", *STARTS),
)
def _confirm(call: Call) -> Any:
    """The person's responsibility, as the sentence says ("… I confirm I may listen to … where I
    am …, and I take responsibility for it.", radio/confirmations.py), kept for the station's
    kind with who gave it: the page on this machine, or the token's id. A station a change of
    region left as the stricter kind it had (``privacy_region``: the kind this region counts it
    as) keeps that kind until ``follow_region``, naming the region's kind as the person was
    shown it, confirms that one, as the page's note on the station does. Where the station no
    longer has that kind to follow (the region changed again), it is refused (409
    ``region_changed``, with the station's ``privacy`` and ``privacy_region`` now) and nothing
    is confirmed: no other kind is confirmed in its place.
    Laws on radio that isn't broadcast differ by country (docs/RADIO.md).
    Digital radio is never decoded, confirmed or not."""
    from wavescribe.radio import confirmations
    from wavescribe.radio.kinds import name as kind_name
    from wavescribe.web.v1.radio import by_token

    call.acts.append("confirm")
    sid = call.path["id"]
    station = next((s for s in call.app.config.stations if s.id == sid), None)
    if station is None:
        raise no_station(sid)
    named = (call.body or {}).get("follow_region")
    if named is not None and station.privacy_region != named:
        now = station.privacy_region
        raise Refused(
            409,
            "region_changed",
            f"{station.name} counts as {kind_name(now)} in this region now, not "
            f"{kind_name(named)}: nothing was confirmed. Confirm {kind_name(now)} if you may "
            "receive it."
            if now
            else f"{station.name} counts as {kind_name(station.privacy)} in this region again, "
            "so there is no change of region to follow: nothing was confirmed.",
            privacy=station.privacy,
            privacy_region=now,
        )
    kind = named or station.privacy
    if confirmations.asks(kind, "listen"):
        call.app.radio.confirm(kind, "listen", by_token(call))
    changes: dict[str, Any] = {"privacy_floor": None} if named else {}
    if (call.body or {}).get("switch_on"):
        changes["disabled"] = False
    return call.app.update_station(sid, changes)


@route(
    "DELETE",
    "/stations/{id}",
    name="delete_station",
    scope="control",
    tag="stations",
    summary="Delete a station; what it wrote stays, until How long it's kept removes it",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    refusals=("not_found", "from_file", "stopping"),
)
def _delete(call: Call) -> Any:
    """A station from stations.toml can't be deleted here (409 ``from_file``): switch it off
    (``disabled: true``), or edit that file."""
    _set_up(call)
    return api._delete_station(call.app, call.path, {}, None)


@route(
    "POST",
    "/stations/{id}/start",
    gate="station",
    name="start_station",
    core=True,
    scope="control",
    tag="stations",
    summary="Start a station",
    body=obj(
        (),
        listen_only=b("for this run only: play it, write nothing down"),
        retune=b("yes to moving its receiver, when the answer asked (code retune)"),
    ),
    response=obj(
        ["ok"],
        ok=b(),
        running=b("false: started, kept, and waiting (waiting_why says why)"),
        waiting={
            "type": ["string", "array"],
            "items": s(),
            "description": "while it waits, why: no_receiver, unplugged, held; else, after "
            "its receiver moved, the ids of the stations that move left waiting",
        },
        waiting_why=s("why it waits, in words"),
        loan_kept=LOAN_KEPT,
        receiver=WRITER,
        unfit=arr(
            obj(["id", "name", "running"], id=s(), name=s(), running=b()),
            description="after its receiver moved: the stations that move left out",
        ),
        live_closed=b("after its receiver moved: the hand tuner had it and let it go"),
        start_error=nullable(s("moved to it, but it couldn't start: why, in words")),
    ),
    example={"ok": True},
    refusals=(
        "not_found",
        "unconfirmed",
        "switched_off",
        "retune",
        "out_of_reach",
        "held",
        "set_aside",
        "stopping",
        *STARTS,
    ),
)
def _start(call: Call) -> Any:
    """A station whose kind of radio isn't confirmed is refused with code ``unconfirmed``, its
    ``kind``, ``act``, ``says`` and ``confirm``, as every refusal waiting for a confirmation. A
    radio station that waits once started says so
    (``running`` false, ``waiting_why``); one whose receiver a scan, a check of its setup or
    being set aside has is refused with those words (code ``held`` or ``set_aside``), nothing
    changed. A receiver lent elsewhere whose window hears it keeps the loan as its place
    (``loan_kept``); one the station needs otherwise is given back first. Where a receiver is,
    its own or a kept loan's, is left out for a kind of radio this token may not be given."""
    from wavescribe.web.v1.radio import _classes, _ear_on, _station_open

    _set_up(call)
    before, kinds, how = _ear_on(call), _classes(call), {**call.path, "action": "start"}
    out = api._start_stop(call.app, how, {}, call.body or {}, kinds=kinds)
    return _station_open(call, out, before)


@route(
    "POST",
    "/stations/{id}/stop",
    name="stop_station",
    core=True,
    scope="control",
    tag="stations",
    summary="Stop a station",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    refusals=("not_found",),
)
def _stop(call: Call) -> Any:
    _set_up(call)
    return api._start_stop(call.app, {**call.path, "action": "stop"}, {}, None)


@route(
    "POST",
    "/stop",
    name="stop_serving",
    scope="admin",
    tag="status",
    summary="Stop this Wavescribe: it answers first, then stops as Ctrl-C stops it",
    description=(
        "An admin token, or the page's rights (a request from this machine with the page's "
        "header, not through a proxy unless it carries this machine's control key). "
        "Everything it runs stops and closes: stations, receivers, downloads, the page. It "
        "exits with code 0, so a background service leaves it stopped until the next login, and "
        "the Mac app until Start Wavescribe in its menu. Asked again while it stops, it answers "
        "the same."
    ),
    response=obj(["stopping"], stopping=b("true: it stops once this answer is sent")),
    example={"stopping": True},
)
def _stop_serving(call: Call) -> Any:
    from wavescribe.web.v1.radio import by_token

    who = by_token(call)
    call.then.append(lambda: call.app.stop(f"asked by {who}"))
    return {"stopping": True}


PAUSE = obj(
    ["paused", "since", "resumes"],
    paused=b(),
    since=nullable({"type": "number", "description": "when it was paused (seconds since 1970)"}),
    resumes=arr(s(), description="the stations resume starts again"),
)


@route(
    "POST",
    "/pause",
    name="pause",
    core=True,
    scope="control",
    tag="stations",
    summary="Pause listening: every station stops until resume; nothing is forgotten",
    response=PAUSE,
    example={"paused": True, "since": 1764400000.0, "resumes": ["news"]},
)
def _pause(call: Call) -> Any:
    return call.app.pause()


@route(
    "POST",
    "/resume",
    name="resume",
    core=True,
    scope="control",
    tag="stations",
    summary="Resume listening after a pause",
    response=PAUSE,
    example={"paused": False, "since": None, "resumes": []},
    refusals=STARTS,
)
def _resume(call: Call) -> Any:
    """A station on a microphone kept on this machine starts again only when the page, or an
    admin token, on this machine resumes; resumed by anyone else, it stays stopped."""
    return call.app.resume(room=given.sees_room(call))
