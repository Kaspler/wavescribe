# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: radio: the receivers, what they take in (spectrum and waterfall), scanning and
looking around, tuning a frequency into a station, hearing one by hand, and what was found and
caught (docs/API.md, docs/RADIO.md).

The rules the page keeps, kept here too:
- What Wavescribe asks once per kind of radio (listening to radio not meant for the public,
  keeping more of a kind, letting it leave this Mac: radio/confirmations.py) is confirmed only
  by an admin token's own call (``/radio/confirmations/{kind}/{act}``), named in the audit line
  (``act=confirm``). Tuning, hearing, following or changing what is kept never confirms: refused
  with code ``acknowledge`` or ``unconfirmed``, the answer names the sentence (``says``) and the
  call that confirms it (``confirm``). Looking around asks nothing.
- What was found or heard on radio that stays on this machine (private radio, by default) is
  left out of every answer, unless the token reads all that is kept and the request is this
  machine's (``Call.exports``). What a receiver takes in (its spectrum, its waterfall) is power,
  not anything heard, and is given to a control token whole.
- Digital radio is never decoded, at any level.
- No route here plays sound: the ear's sound is the page's to play (``/audio/ear.pcm``).
"""

from __future__ import annotations

from typing import Any

from wavescribe import admin
from wavescribe.radio.bandplan import lookup
from wavescribe.radio.confirmations import says
from wavescribe.radio.roles import ROLES
from wavescribe.web import api, feed
from wavescribe.web.v1.core import LOAN_KEPT, WRITER
from wavescribe.web.v1.table import (
    STARTS,
    Call,
    Param,
    Refused,
    arr,
    b,
    confirm_route,
    i,
    manage,
    n,
    nullable,
    obj,
    route,
    s,
)

ID_PATH = {"type": "string", "pattern": "^[a-z0-9_-]+$", "maxLength": 80}
HZ_PATH = {"type": "string", "pattern": "^[0-9]{1,12}$", "description": "a frequency in Hz"}
MARK_PATH = {"type": "string", "pattern": "^[0-9]{1,15}$", "description": "a mark's id"}
KIND_PATH = {
    "type": "string",
    "enum": ["broadcast", "amateur", "utility", "private", "digital"],
    "description": "a kind of radio",
}
MHZ = n("a frequency in MHz", minimum=0)
ACT_PATH = {
    "type": "string",
    "enum": ["listen", "keep_more", "send_out"],
    "description": "what is confirmed: listening to it, keeping more of it, letting it leave",
}
CONFIRMATIONS = obj(
    ["kinds", "waiting"],
    kinds=obj(
        description="each kind of radio that asks: its name, each act it asks (at and by "
        "when given, else null), the sentence of each (says), what taking each given "
        "one back does now (taking_back: a sentence, with counts) and the number its "
        "take-back would answer as count (taking_back_count); each null where it isn't "
        "given"
    ),
    waiting=arr(
        obj(["kind", "act", "line"]),
        description="what the person chose that waits for a confirmation, in one line each",
    ),
    kind_names=obj(
        description="every kind of radio, broadcast included, in the order to list "
        "them: label (a short title), name (as in a sentence), words (one line) and "
        "warning (what may be forbidden where you live, and what to check; shown "
        "beside each confirmation)"
    ),
    kind_rules=obj(
        description="what may be done with each kind of radio now. offers: add, "
        "hear, scan, watch, ear (the nearest station, a moment's listening) and "
        "caught (Read's Caught on the air), each {now, after, fact, setting}: now, "
        "whether it may be done now; after, the confirmation that gives it (listen, "
        "keep_more) or null; fact, why it can't be whatever is confirmed, or null; "
        "setting, the sentence when one of the person's settings closes it now "
        "(what is kept), or null. kept: line "
        "(what is kept, in a few words), found_line (how long the frequency and "
        "time of its finds are kept, a sentence; null for digital radio), days (a "
        'number of days, "never": nothing kept, or "keep": as long as the '
        "general retention keeps text), sound, leaves (may leave "
        "this Mac now). fact: the kind's fact line, or null. marks_quiet: its marks "
        "show only as seen on the dial until listening to it is confirmed"
    ),
    taking_back=nullable(
        s(
            "a take-back's answer only: what it did, as the confirmations said "
            "just before; null when nothing was taken back"
        )
    ),
    count=i(
        "a take-back's answer only: the stations and watches switched off (listen), all "
        "it removes (keep_more: 0 exactly when it removes nothing), 0 (send_out); the "
        "kind's taking_back_count just before"
    ),
)
CONFIRMATIONS_EXAMPLE = {
    "kinds": {
        "utility": {
            "name": "aircraft and ship radio",
            "acts": {"listen": None, "keep_more": None, "send_out": None},
            "says": {"listen": says("utility", "listen")},
            "taking_back": {"listen": None, "keep_more": None, "send_out": None},
            "taking_back_count": {"listen": None, "keep_more": None, "send_out": None},
        }
    },
    "waiting": [],
}
UNTRUSTED = b("always true: these words came from the air")

RECEIVER = obj(
    ["id", "serial", "running"],
    id=s(),
    name=nullable(s()),
    serial=s("the dongle's serial"),
    center_mhz=n("its saved place: where it is tuned while nothing has it elsewhere"),
    gain_db=nullable(n()),
    span_mhz=arr(
        n(),
        description="what it takes in now, [lo, hi] in MHz: where Hear it or a "
        "look has it for now included",
    ),
    saved_span_mhz=arr(
        n(),
        description="what it takes in at its saved place, [lo, hi] in "
        "MHz; the same as span_mhz while it is there",
    ),
    running=b(),
    trouble=nullable(s("why it sends nothing now: unplugged, busy, stalled, failed")),
    covering=nullable(obj()),
    monitoring=b("kept running with no station, for its spectrum"),
    antenna=nullable(s()),
    origin=s(enum=["page", "file"]),
    stations=arr(obj(["id", "name"], id=s(), name=s(), mhz=n(), running=b())),
    role=s("what it is for: look around, write stations, or both", enum=list(ROLES)),
    role_default=b("the role is the default, not one the person chose"),
    colour_order=i("its place in the order the page colours receivers in"),
)
# The added receiver, and while another dongle on USB has its serial what the page would say:
# the add succeeds, but which of the two opens for it isn't certain.
ADDED = {
    **RECEIVER,
    "properties": {
        **RECEIVER["properties"],
        "warning": s(
            "only while another dongle on USB has its serial: which of them opens for "
            "this receiver isn't certain, and what to do"
        ),
        "guide": s(
            "with warning: where the packaged guide says how to give each its own serial "
            "(guide#heading)"
        ),
    },
}
RECEIVER_EXAMPLE = {
    "id": "a",
    "name": "Receiver A",
    "serial": "00000001",
    "center_mhz": 92.0,
    "gain_db": 20,
    "span_mhz": [91.0, 93.0],
    "saved_span_mhz": [91.0, 93.0],
    "running": True,
    "trouble": None,
    "covering": None,
    "monitoring": False,
    "antenna": None,
    "origin": "page",
    "stations": [{"id": "valley", "name": "Valley", "mhz": 92.4, "running": True}],
    "role": "stations",
    "role_default": True,
    "colour_order": 0,
}
HEARD = obj(
    ["freq_hz", "mhz", "privacy"],
    freq_hz=i(),
    mhz=n(),
    band=nullable(s()),
    label=nullable(s()),
    mode=nullable(s()),
    privacy=s("its kind of radio"),
    level_db=nullable(n()),
    snr_db=nullable(n()),
    first_heard=nullable(n()),
    last_heard=nullable(n()),
    times=nullable(i()),
    name=nullable(s("the name it sends about itself (RDS)")),
    user_name=nullable(s()),
    station=nullable(s("the station made from it, if any")),
)
HEARD_EXAMPLE = {
    "freq_hz": 92400000,
    "mhz": 92.4,
    "band": "fm",
    "label": "FM broadcast",
    "mode": "wfm",
    "privacy": "broadcast",
    "level_db": -31.5,
    "snr_db": 24.0,
    "first_heard": 1764400000.0,
    "last_heard": 1764403200.0,
    "times": 3,
    "name": "VALLEY",
    "user_name": None,
    "station": "valley",
}
SCAN = nullable(
    obj(
        ["device", "phase"],
        device=s("the receiver scanning"),
        what=s(),
        band=nullable(s()),
        start_mhz=n(),
        stop_mhz=n(),
        phase=s("starting, sweep, rds, done or error"),
        done=i(),
        total=i(),
        started=n(),
        error=nullable(s()),
        signals=arr(obj(description="a signal found, as `radio heard` lists one")),
        description="the scan under way or last made in this run; null when there is none",
    )
)
SCAN_EXAMPLE = {
    "device": "a",
    "serial": "…0001",
    "band": "fm",
    "what": "FM broadcast",
    "start_mhz": 87.5,
    "stop_mhz": 108.0,
    "phase": "sweep",
    "done": 3,
    "total": 9,
    "started": 1764400000.0,
    "signals": [],
    "error": None,
}
LOOK = nullable(
    obj(
        description="the look around under way or last made in this run, as the Radio page shows "
        "it; null when there is none",
        signals=arr(
            obj(
                description="a signal found, as `radio heard` lists one",
                short=nullable(
                    s(
                        "the few words a label shows after its frequency, as the "
                        "marks' ladder gives them: its name, else what was heard, "
                        "else listening…; null for a kind of radio not confirmed "
                        "and while nothing truthful can be said"
                    )
                ),
            )
        ),
    )
)
EAR = nullable(
    obj(
        description="what the ear plays, or played until it stopped by itself "
        "(stopped says why); null when nothing plays"
    )
)
EAR_BODY = obj(
    ["mhz"],
    mhz=MHZ,
    mode=s("wfm, nfm, am"),
    receiver=s("only this receiver"),
    squelch_db=n(),
    channel_khz=n(),
    take=b("yes to borrowing a receiver that would stop what it runs (code would_stop)"),
    stop_look=b("yes to ending a look around or scan that has the only receiver (code looking)"),
)
EAR_TAKE = obj(["take"], take=s('"ask" (the default) or "always"', enum=["ask", "always"]))
NOTE = obj(["freq_hz"], freq_hz=i(), name=nullable(s()), note=nullable(s()), tags=arr(s()))
NOTE_EXAMPLE = {"freq_hz": 92400000, "name": "Valley", "note": "", "tags": []}
SPURS_EXAMPLE = {"00000001": {"spurs_mhz": [96.0], "learned": 1764400000.0}}


def scan_event(app: Any, leaving: Any) -> dict[str, Any]:
    """How a scan and a look around stand, for a ``scan`` event of ``/events``: as
    ``/radio/scan`` and ``/radio/look`` give them (a scan's spectrum left out), without finds on
    radio ``leaving`` may not give (None: all)."""
    classes = None if leaving is None else leaving.classes
    scan = app.radio.scan_status()
    if scan is not None:
        scan = {k: v for k, v in scan.items() if k != "spectrum"}
        scan["signals"] = _kinds(classes, scan.get("signals") or [])
    return {"scan": scan, "look": _look_kinds(classes, app.radio.look_status())}


def _kinds(
    classes: frozenset[str] | None, rows: list[dict[str, Any]], key: str = "privacy"
) -> list[dict[str, Any]]:
    """``rows`` of the kinds of radio in ``classes`` (all: None); one with no kind recorded
    counts as private."""
    if classes is None:
        return rows
    return [r for r in rows if (r.get(key) or "private") in classes]


def _look_kinds(classes: frozenset[str] | None, look: dict[str, Any] | None) -> Any:
    """A look as ``classes`` may be given it: its finds of those kinds only, and, for a group
    where a find was left out, its count as null (a count says something was heard)."""
    if look is None or classes is None:
        return look
    from wavescribe.radio.look import _group

    signals = look.get("signals") or []
    kept = _kinds(classes, signals)
    hidden = {_group(x.get("band")) for x in signals if x not in kept}
    found = {g: (None if g in hidden else n) for g, n in (look.get("found") or {}).items()}
    return {**look, "signals": kept, "found": found}


def _classes(call: Call) -> frozenset[str] | None:
    """The kinds of radio whose finds this request may be given: all (None) for a token that
    reads all that is kept, used on this machine; else those whose words may leave."""
    leaving = call.exports()
    return None if leaving is None else leaving.classes


def _open(call: Call, rows: list[dict[str, Any]], key: str = "privacy") -> list[dict[str, Any]]:
    """``rows`` without those of a kind of radio this request may not be given (one with no
    kind recorded counts as private)."""
    return _kinds(_classes(call), rows, key)


def _plain(call: Call) -> dict[str, Any]:
    """The request's body without ``acknowledge``: here nothing confirms as a side effect of
    another call; a confirmation is its own call (``/radio/confirmations/{kind}/{act}``)."""
    return {k: v for k, v in (call.body or {}).items() if k != "acknowledge"}


def by_token(call: Call) -> str:
    """Who gave a confirmation through this API, as it is recorded: the token's id."""
    return f"token {(call.token or {}).get('id', '?')}"


def _confirming(call: Call, run: Any) -> Any:
    """Run ``run``; a refusal for something not confirmed for its kind (code ``acknowledge``:
    listening; ``unconfirmed``: keeping more, sending out) is 409 and names the sentence and the
    call that confirms it, an admin token's own (radio/confirmations.py)."""
    from wavescribe import refusal

    try:
        return run()
    except refusal.Refusal as e:
        code = getattr(e, "code", None)
        if code not in ("acknowledge", "unconfirmed"):
            raise
        extra = {
            k: v
            for k, v in {**refusal.fields(e), **getattr(e, "extra", {})}.items()
            if k not in ("error", "code")
        }
        kind = extra.get("kind") or extra.get("privacy")
        act = extra.get("act") or "listen"
        if kind:
            extra["confirm"] = confirm_route(str(kind), str(act))
        raise Refused(409, code, str(e), **extra) from None


# -- receivers --------------------------------------------------------------------------------


@route(
    "GET",
    "/receivers",
    name="list_receivers",
    scope="control",
    tag="receivers",
    covers=("GET /receivers",),
    summary="The radio receivers: where each is tuned, whether it runs, its stations",
    params=(Param("scan", b(), "also list the dongles plugged in that no receiver uses"),),
    response=obj(
        ["devices"],
        devices=arr(RECEIVER),
        dongles=arr(
            obj(
                description="a dongle plugged in (with scan); "
                "shared: another on USB has its serial, so Wavescribe "
                "can't tell them apart"
            )
        ),
        rtl_sdr=b("whether the rtl_sdr program is there"),
        mac_app=b("Wavescribe runs as the Mac app, which carries its own tools"),
    ),
    example={"devices": [RECEIVER_EXAMPLE], "rtl_sdr": True, "mac_app": False},
)
def _receivers(call: Call) -> Any:
    return admin.receivers_view(call.app, scan=bool(call.query.get("scan")))


@route(
    "GET",
    "/receivers/{id}",
    name="get_receiver",
    scope="control",
    tag="receivers",
    summary="One receiver",
    response=RECEIVER,
    example=RECEIVER_EXAMPLE,
    refusals=("not_found",),
)
def _receiver(call: Call) -> Any:
    found = next(
        (d for d in admin.receivers_view(call.app)["devices"] if d["id"] == call.path["id"]), None
    )
    if found is None:
        raise Refused(404, "not_found", f"no receiver {call.path['id']!r}")
    return found


@route(
    "POST",
    "/receivers",
    name="add_receiver",
    scope="control",
    tag="receivers",
    covers=("POST /receivers",),
    summary="Add a receiver: a dongle by its serial, where to tune it, its gain; the answer "
    "warns when another dongle on USB has the same serial",
    body=obj(
        ["id", "serial"],
        id=ID_PATH,
        serial=s(maxLength=40),
        center_mhz=MHZ,
        gain_db=n(),
        sample_rate=n(),
        ppm=n(),
    ),
    response=ADDED,
    example=RECEIVER_EXAMPLE,
    refusals=("exists",),
)
def _add_receiver(call: Call) -> Any:
    return api._add_receiver(call.app, {}, {}, call.body)


@route(
    "POST",
    "/receivers/{id}",
    name="update_receiver",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}",),
    summary="Change a receiver: its centre, gain, sample rate, ppm or antenna",
    body=obj(
        (),
        center_mhz=MHZ,
        gain_db=n(),
        sample_rate=n(),
        ppm=n(),
        antenna=nullable(s("the antenna that feeds it, by id")),
        retune=b("yes to retuning although stations are left out (code retune)"),
    ),
    response=obj(),
    example={"ok": True},
    refusals=("not_found", "retune", *STARTS),
)
def _update_receiver(call: Call) -> Any:
    return api._update_receiver(call.app, call.path, {}, call.body)


@route(
    "DELETE",
    "/receivers/{id}",
    name="delete_receiver",
    scope="control",
    tag="receivers",
    covers=("DELETE /receivers/{id}",),
    summary="Delete a receiver added on the page",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    refusals=("not_found", "in_file", "in_use"),
)
def _delete_receiver(call: Call) -> Any:
    return api._delete_receiver(call.app, call.path, {}, None)


@route(
    "POST",
    "/receivers/{id}/move",
    name="move_receiver",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/move",),
    summary="Move a receiver to another centre; the answer says what stopped and started. "
    "With look, lend it there to be looked at instead, its saved centre untouched",
    body=obj(
        ["center_mhz"],
        center_mhz=MHZ,
        force=b("move it although stations pinned to it stop (code pinned)"),
        look=b(
            "lend it there to be looked at: what it runs pauses until it is sent "
            "back, a listen starts on another receiver or nobody looks for a minute"
        ),
        take=b("with look: yes to pausing what it runs (code would_stop)"),
        stop_look=b("with look: end a look around or scan that has it (code looking)"),
    ),
    response=obj(),
    example={"moved": True, "undo": {"center_mhz": 92.0}},
    refusals=(
        "not_found",
        "pinned",
        "would_stop",
        "out_of_reach",
        "looking",
        "held",
        "set_aside",
        *STARTS,
    ),
)
def _move(call: Call) -> Any:
    return api._move_receiver(call.app, call.path, {}, call.body)


LOAN = obj(["receiver", "loan"], receiver=s(), loan=nullable(obj()))


@route(
    "DELETE",
    "/receivers/{id}/loan",
    name="send_receiver_back",
    scope="control",
    tag="receivers",
    covers=("DELETE /receivers/{id}/loan",),
    summary="Send a lent receiver back where it is saved; what its loan paused starts again",
    response=LOAN,
    example={"receiver": "a", "loan": None},
    refusals=("not_found", "no_loan"),
)
def _send_back(call: Call) -> Any:
    return api._send_back(call.app, call.path, {}, None)


@route(
    "POST",
    "/receivers/{id}/loan/keep",
    name="keep_receiver_loan",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/loan/keep",),
    summary="Keep a lent receiver where it went, as a move: what the loan paused and the new "
    "place hears starts again, the rest stops until a receiver hears it",
    response=obj((), receiver=s(), moved=obj(), stopped=arr(s()), words=s()),
    example={
        "receiver": "a",
        "moved": {},
        "stopped": [],
        "words": "Receiver A stays at 145.5 MHz.",
    },
    refusals=("not_found", "no_loan", "held", "set_aside"),
)
def _keep_loan(call: Call) -> Any:
    return api._keep_loan(call.app, call.path, {}, None)


@route(
    "POST",
    "/receivers/{id}/undo",
    name="undo_move",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/undo",),
    summary="Undo a receiver's last move",
    response=obj(),
    example={"moved": True},
    refusals=("not_found", *STARTS),
)
def _undo(call: Call) -> Any:
    return api._undo_move(call.app, call.path, {}, None)


@route(
    "POST",
    "/receivers/{id}/monitor",
    name="monitor_receiver",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/monitor",),
    summary="Keep a receiver running with no station, to watch its spectrum (no sound)",
    body=obj((), on=b("true (the default) to keep it running, false to let it go")),
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    refusals=("not_found", *STARTS),
)
def _monitor(call: Call) -> Any:
    return api._monitor(call.app, call.path, {}, call.body or {})


SPECTRUM = nullable(
    obj(
        description="the receiver's latest spectrum: the frequencies and the "
        "level at each, in dB; null when it isn't running"
    )
)


@route(
    "GET",
    "/receivers/{id}/spectrum",
    name="get_spectrum",
    scope="control",
    tag="receivers",
    covers=("GET /receivers/{id}/spectrum",),
    summary="What a running receiver takes in now: its spectrum line",
    response=obj(["spectrum"], spectrum=SPECTRUM),
    example={"spectrum": None},
    refusals=("not_found",),
)
def _spectrum(call: Call) -> Any:
    return api._spectrum(call.app, call.path, {}, None)


@route(
    "GET",
    "/receivers/{id}/waterfall",
    name="get_waterfall",
    scope="control",
    tag="receivers",
    covers=("GET /radio/receivers/{id}/waterfall",),
    summary="A receiver's waterfall: its spectrum lines over time; a free receiver opens to "
    "be looked at",
    params=(Param("since", n(minimum=0), "only lines after this time (a line's first item)"),),
    response=obj(),
    example={"rows": [], "lo_hz": 91000000, "hi_hz": 93000000},
    refusals=("not_found", *STARTS),
)
def _waterfall(call: Call) -> Any:
    return manage(api._waterfall)(call)


# -- the radio: what is around ----------------------------------------------------------------


@route(
    "GET",
    "/radio",
    name="get_radio",
    scope="control",
    tag="radio",
    covers=("GET /radio",),
    summary="The Radio page's view: the region and its bands, the receivers, what was heard "
    "(as far as this token may be given it), the scan, the spurs and what is kept of each "
    "kind of radio",
    response=obj(
        ["region", "receivers", "heard"],
        region=s(),
        bands=arr(obj()),
        receivers=arr(obj()),
        heard=arr(HEARD),
        spurs=obj(),
        scan=SCAN,
        last_scan=nullable(obj()),
        policies=obj(),
        groups=arr(obj()),
        look_around=obj(),
    ),
    example={
        "region": "cept",
        "bands": [],
        "receivers": [],
        "heard": [HEARD_EXAMPLE],
        "spurs": {},
        "scan": None,
        "last_scan": None,
        "policies": {},
        "groups": [],
        "look_around": {},
    },
)
def _radio(call: Call) -> Any:
    view = call.app.radio.view()
    view["heard"] = _open(call, view["heard"])
    if view.get("scan"):
        view["scan"] = _scan_open(call, view["scan"])
    for key in ("dongles", "usb_words"):  # the page's own setup screen
        view.pop(key, None)
    return view


@route(
    "GET",
    "/radio/heard",
    name="list_heard",
    scope="read",
    tag="radio",
    summary="The frequencies the scans found, lowest first, as far as this token may be given them",
    params=(Param("band", s(maxLength=40), "only this band (its id)"),),
    response=obj(["heard", "untrusted"], heard=arr(HEARD), untrusted=UNTRUSTED),
    example={"heard": [HEARD_EXAMPLE], "untrusted": True},
)
def _heard(call: Call) -> Any:
    """``name`` is what a station sends about itself (RDS): words from the air."""
    rows = _open(call, call.app.radio.catalog.entries())
    band = call.query.get("band")
    if band:
        rows = [r for r in rows if r.get("band") == band]
    return {"heard": rows, "untrusted": True}


@route(
    "GET",
    "/radio/spurs",
    name="list_spurs",
    scope="control",
    tag="radio",
    summary="The receivers' own spurs: the frequencies each dongle makes itself, left out of "
    "what scans find",
    response=obj(),
    example=SPURS_EXAMPLE,
)
def _spurs(call: Call) -> Any:
    return call.app.radio.catalog.spur_info()


@route(
    "GET",
    "/radio/catches",
    name="list_catches",
    gate="send",
    scope="read",
    tag="radio",
    summary="What band watches caught, newest first, as far as this token may be given it",
    params=(
        Param("hours", n(minimum=0), "this far back (24; 0: all kept)"),
        Param("mhz", s(maxLength=20), "only near this frequency"),
        Param("width_khz", n(minimum=0), "how near (kHz)"),
        Param("stations", arr(s()), "only these watches (station ids)"),
        Param("limit", i(minimum=1, maximum=1000), "at most this many"),
    ),
    response=obj(["catches", "untrusted"], catches=arr(obj()), untrusted=UNTRUSTED),
    example={"catches": [], "untrusted": True},
    refusals=("no_store",),
)
def _catches(call: Call) -> Any:
    """Each catch as `wavescribe radio catches --json` gives it, its words included where they
    may be read."""
    hub = call.hub
    if hub.store is None:
        raise Refused(
            409,
            "no_store",
            "nothing is kept on this run (it was started with "
            "--no-store), so nothing caught is kept either: start it again without "
            "--no-store",
        )
    raw = {k: ",".join(v) if isinstance(v, list) else str(v) for k, v in call.query.items()}
    try:
        args = feed.catch_filter(raw)
    except ValueError as e:
        raise Refused(400, "bad_request", str(e)) from None
    return {"catches": hub.store.catches(**args, exports=call.exports()), "untrusted": True}


# -- scanning ---------------------------------------------------------------------------------


def _scan_open(call: Call, job: dict[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return {**job, "signals": _open(call, job.get("signals") or [])}


@route(
    "GET",
    "/radio/scan",
    name="get_scan",
    scope="control",
    tag="radio",
    covers=("GET /radio/scan",),
    summary="How the scan stands: its progress, then what it found",
    response=obj(["scan"], scan=SCAN),
    example={"scan": SCAN_EXAMPLE},
)
def _scan(call: Call) -> Any:
    return {"scan": _scan_open(call, call.app.radio.scan_status())}


@route(
    "POST",
    "/radio/scan",
    name="start_scan",
    scope="control",
    tag="radio",
    covers=("POST /radio/scan",),
    summary="Sweep a band or a range with one receiver to find what is on the air",
    body=obj(
        ["device"],
        device=s("the receiver"),
        band=s("a band's id, all (the tuner's range) or look_around"),
        start_mhz=MHZ,
        stop_mhz=MHZ,
        gain_db=n(),
        watch_minutes=n("sweep again and again for this long", minimum=0),
    ),
    response=obj(["scan"], scan=SCAN),
    example={"scan": SCAN_EXAMPLE},
    refusals=("paused", "busy", "scanning", *STARTS),
)
def _start_scan(call: Call) -> Any:
    """A scan finds; it confirms nothing and makes no station."""
    return {"scan": _scan_open(call, call.app.radio.start_scan(call.body or {}))}


@route(
    "DELETE",
    "/radio/scan",
    name="cancel_scan",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/scan",),
    summary="Stop the scan; what it found so far is kept",
    response=obj(["scan"], scan=SCAN),
    example={"scan": None},
)
def _cancel_scan(call: Call) -> Any:
    call.app.radio.cancel_scan()
    return {"scan": _scan_open(call, call.app.radio.scan_status())}


@route(
    "GET",
    "/radio/scans",
    name="get_scan_picture",
    scope="control",
    tag="radio",
    covers=("GET /radio/scans",),
    summary="A still picture of a stretch of the dial from the saved scans",
    params=(
        Param("lo", n(minimum=0), "from (MHz)", required=True),
        Param("hi", n(minimum=0), "to (MHz)", required=True),
    ),
    response=obj(["scan"], scan=nullable(obj())),
    example={"scan": None},
)
def _scans(call: Call) -> Any:
    """Saved scans leave out where private radio was found (docs/RADIO.md)."""
    return manage(api._radio_still)(call)


# -- looking around ---------------------------------------------------------------------------


@route(
    "GET",
    "/radio/look",
    name="get_look",
    core=True,
    scope="control",
    tag="radio",
    covers=("GET /radio/look",),
    summary="How the look around stands, then what it found",
    response=obj(["look"], look=LOOK),
    example={"look": None},
)
def _look(call: Call) -> Any:
    return {"look": _look_open(call, call.app.radio.look_view())}


@route(
    "POST",
    "/radio/look",
    name="start_look",
    core=True,
    scope="control",
    tag="radio",
    covers=("POST /radio/look",),
    summary="Look around with every free receiver, in the groups chosen",
    body=obj(
        (),
        groups=arr(s(), description="where to look first, as look_around chooses"),
        rds=b("name FM stations (default true)"),
        walk=b(
            "after the quick pass, carry the receivers' own sessions window by window "
            "over what was swept: a moving waterfall, real looks, probes (status: "
            "walk)"
        ),
        receivers=arr(
            s(),
            description="only these receivers look, whatever their role "
            "(the look's chosen); none free: no_receiver, saying why",
        ),
        places=arr(
            obj(["mhz"], mhz=MHZ, width_khz=n("its width, if known")),
            description="check these places again: no sweep, a walk over the "
            "windows that hold them, each answered in walk.places (seen, rung, "
            "waits)",
        ),
    ),
    response=obj(["look"], look=LOOK),
    example={"look": None},
    refusals=("paused", "looking", "no_receiver", "bad_receiver", "bad_places", *STARTS),
)
def _start_look(call: Call) -> Any:
    """Looking around asks nothing, whatever the groups hold: a sweep finds where signals are,
    never what they carry."""
    return {"look": _look_open(call, call.app.radio.start_look(call.body or {}))}


@route(
    "DELETE",
    "/radio/look",
    name="cancel_look",
    core=True,
    scope="control",
    tag="radio",
    covers=("DELETE /radio/look",),
    summary="Stop the look around",
    response=obj(["look"], look=LOOK),
    example={"look": None},
)
def _cancel_look(call: Call) -> Any:
    call.app.radio.cancel_look()
    return {"look": _look_open(call, call.app.radio.look_status())}


@route(
    "POST",
    "/radio/look_around",
    name="choose_look_around",
    scope="control",
    tag="radio",
    covers=("POST /radio/look_around",),
    summary="Choose where to look around; it asks nothing, whatever the groups hold",
    body=obj(
        ["groups"],
        groups=arr(
            s(),
            description="the groups to look in, by id, in the "
            "order to sweep them where it costs no time",
        ),
    ),
    response=obj(),
    example={"look_around": {"groups": ["broadcast"]}},
    refusals=("not_offered", "unknown_group"),
)
def _look_around(call: Call) -> Any:
    return call.app.radio.set_look_around(_plain(call))


# -- what is confirmed once per kind of radio (radio/confirmations.py) -------------------------


@route(
    "GET",
    "/radio/confirmations",
    name="list_radio_confirmations",
    scope="control",
    tag="radio",
    covers=("GET /radio/confirmations",),
    summary="What is confirmed for each kind of radio, the sentence of each, and what waits",
    response=CONFIRMATIONS,
    example=CONFIRMATIONS_EXAMPLE,
)
def _confirmations(call: Call) -> Any:
    return call.app.radio.confirmations()


@route(
    "POST",
    "/radio/confirmations/{kind}/{act}",
    name="confirm_radio_kind",
    scope="admin",
    tag="radio",
    covers=("POST /radio/confirmations/{kind}/{act}",),
    summary="Confirm, for the person, one sentence for a kind of radio: that they may listen "
    "to it, keep more of it, or let it leave this Mac",
    response=CONFIRMATIONS,
    example={**CONFIRMATIONS_EXAMPLE, "given": True},
    refusals=("not_found", "bad_request", "nothing_to_keep"),
    path_params={"kind": KIND_PATH, "act": ACT_PATH},
)
def _confirm(call: Call) -> Any:
    """A setting with legal weight: an admin token's own call, never a side effect of another,
    named in the audit line (``act=confirm``) and kept with the token's id. The person is
    responsible, as the sentence says (``says``); the built-in assistant never calls this for
    them. Digital radio is never decoded, confirmed or not."""
    call.acts.append("confirm")
    return _asked(
        lambda: call.app.radio.confirm(call.path["kind"], call.path["act"], by_token(call))
    )


@route(
    "DELETE",
    "/radio/confirmations/{kind}/{act}",
    name="withdraw_radio_confirmation",
    scope="admin",
    tag="radio",
    covers=("DELETE /radio/confirmations/{kind}/{act}",),
    summary="Take back a confirmation; the answer says what that stopped or removes "
    "(taking_back, count)",
    response=CONFIRMATIONS,
    example={
        **CONFIRMATIONS_EXAMPLE,
        "withdrawn": True,
        "stopped": {"stations": [], "ear": False, "tuned": []},
        "taking_back": "Hear it and the hand tuner stop playing it until you confirm again. "
        "Nothing is removed.",
        "count": 0,
    },
    refusals=("not_found", "bad_request", "in_file"),
    path_params={"kind": KIND_PATH, "act": ACT_PATH},
)
def _withdraw(call: Call) -> Any:
    """``in_file`` (409): the stations file confirms it, and only the file takes it back. No
    second step: the answer says what it did (``taking_back``, as the confirmations said just
    before, and ``count``: the stations and watches switched off for listen, all it removes for
    keep_more, 0 for send_out, as ``taking_back_count`` said); keep_more's ``stopped.removes``
    has each count. Taking back keep_more removes, within a minute, its words past the default
    days and all its sound."""
    call.acts.append("withdraw")
    return _asked(
        lambda: call.app.radio.withdraw_confirmation(
            call.path["kind"], call.path["act"], by_token(call)
        )
    )


def _asked(run: Any) -> Any:
    """A kind of radio that asks nothing (broadcast) or an act that isn't one is 404; an act the
    kind doesn't ask (listening to digital radio) is a bad request (400)."""
    from wavescribe import refusal

    try:
        return run()
    except refusal.Refusal as e:
        code = getattr(e, "code", None)
        if code not in ("not_found", "bad_request"):
            raise
        raise Refused(404 if code == "not_found" else 400, code, str(e)) from None


def _look_open(call: Call, look: dict[str, Any] | None) -> dict[str, Any] | None:
    """A look's finds, without those this request may not be given."""
    return _look_kinds(_classes(call), look)


# -- tuning and hearing -----------------------------------------------------------------------


@route(
    "POST",
    "/radio/tune",
    name="tune",
    core=True,
    scope="control",
    tag="radio",
    covers=("POST /radio/tune",),
    summary="Make a station of a frequency on a receiver (or on whichever hears it)",
    body=obj(
        ["mhz"],
        device=s("the receiver, or any"),
        mhz=MHZ,
        mode=s(),
        name=s(),
        language=s("BCP-47, or auto"),
        translate_to=arr(s()),
        squelch_db=n(),
        transcribe=b(),
        translate=b(),
        retune=b("yes to moving its receiver, when the answer asked (code retune)"),
    ),
    response=obj(["receiver"], receiver=WRITER, loan_kept=LOAN_KEPT),
    example={
        "id": "valley",
        "name": "Valley",
        "running": True,
        "waiting_why": None,
        "receiver": {"id": "a", "center_mhz": 92.0, "moved": False},
        "loan_kept": None,
    },
    refusals=("acknowledge", "retune", "bad_frequency", "out_of_band", "language", *STARTS),
)
def _tune(call: Call) -> Any:
    """A kind of radio not confirmed for listening is refused (code ``acknowledge``, with the
    call that confirms it). Digital radio asks nothing: it is never decoded. On any receiver
    the station is always saved: where none hears it now it waits, kept, until one is there.
    ``receiver`` is the receiver writing it (``id``, ``center_mhz``, ``moved``), or null while
    it waits. A receiver lent elsewhere whose window hears it, the one named or any, keeps the
    loan as its place, so writing starts at once (``loan_kept``: the move's line with Undo)."""
    return _confirming(call, lambda: call.app.radio.tune(_plain(call)))


@route(
    "GET",
    "/radio/ear",
    name="get_ear",
    scope="control",
    tag="radio",
    covers=("GET /ear",),
    summary="What the ear plays (the page plays its sound; no route here does)",
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
)
def _ear(call: Call) -> Any:
    return {"ear": _ear_open(call, call.app.ear.view())}


@route(
    "POST",
    "/radio/ear",
    name="hear",
    scope="control",
    tag="radio",
    covers=("POST /ear",),
    summary="Hear a frequency, replacing what plays: on a receiver that holds it, else on "
    "one borrowed for it, which goes back when the ear ends",
    body=EAR_BODY,
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
    refusals=(
        "acknowledge",
        "would_stop",
        "looking",
        "held",
        "set_aside",
        "no_receiver",
        "bad_frequency",
        "out_of_band",
        "paused",
        *STARTS,
    ),
)
def _hear(call: Call) -> Any:
    """Nothing of the ear is written down or kept. Its sound goes to the page, never to this
    API. A receiver that would stop stations, a watch or the alerts on them is borrowed only
    with ``take`` or the remembered choice "always" (``radio_ear_take``); else ``would_stop``
    names what would stop. An agent's call follows the same rules as the page's."""
    return _confirming(call, lambda: {"ear": _ear_open(call, call.app.ear.play(_plain(call)))})


@route(
    "POST",
    "/radio/ear/keep",
    name="keep_ear_receiver",
    scope="control",
    tag="radio",
    covers=("POST /ear/keep",),
    summary="Keep the receiver lent to the ear where it went, as a move: what the loan "
    "paused and the new place hears starts again, the rest stops until a receiver hears it",
    response=obj(
        ["ear", "moved", "stopped", "words"], ear=EAR, moved=obj(), stopped=arr(s()), words=s()
    ),
    example={"ear": None, "moved": {}, "stopped": [], "words": "Receiver B stays at 145.5 MHz."},
    refusals=("no_loan", "held", "set_aside"),
)
def _keep_ear(call: Call) -> Any:
    out = call.app.ear.keep()
    return {**out, "ear": _ear_open(call, out["ear"])}


@route(
    "GET",
    "/radio/ear/take",
    name="get_ear_take",
    scope="read",
    tag="radio",
    covers=("GET /ear/take",),
    summary="Whether hearing asks before a receiver is taken from what it runs",
    response=EAR_TAKE,
    example={"take": "ask"},
)
def _ear_take(call: Call) -> Any:
    return {"take": call.app.ear.take()}


@route(
    "POST",
    "/radio/ear/take",
    name="set_ear_take",
    scope="admin",
    tag="radio",
    covers=("POST /ear/take",),
    summary='Remember whether hearing asks ("ask") before a receiver is taken from what it '
    'runs, or takes it ("always")',
    body=EAR_TAKE,
    response=EAR_TAKE,
    example={"take": "ask"},
    refusals=("bad_take",),
)
def _set_ear_take(call: Call) -> Any:
    """A setting, so an admin token's own call, named in the audit line (``act=ear_take``)."""
    call.acts.append("ear_take")
    return call.app.ear.set_take((call.body or {}).get("take"), by_token(call))


@route(
    "DELETE",
    "/radio/ear",
    name="stop_hearing",
    scope="control",
    tag="radio",
    covers=("DELETE /ear",),
    summary="Stop the ear",
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
)
def _stop_hearing(call: Call) -> Any:
    call.app.ear.stop()
    return {"ear": None}


@route(
    "POST",
    "/radio/ear/scan",
    name="hear_whoever_talks",
    scope="control",
    tag="radio",
    covers=("POST /ear/scan",),
    summary="Hear whoever talks: listen on a list of channels and play the one someone talks on",
    body=obj(
        ["freqs_mhz", "mode"],
        freqs_mhz=arr(MHZ, minItems=1, maxItems=200),
        mode=s(),
        channel_khz=n(),
        threshold_db=n(),
        hold_s=n(minimum=0),
        receiver=s("only this receiver"),
    ),
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
    refusals=("acknowledge", "no_receiver", "paused", *STARTS),
)
def _hear_scan(call: Call) -> Any:
    return _confirming(call, lambda: {"ear": _ear_open(call, call.app.ear.scan(_plain(call)))})


@route(
    "DELETE",
    "/radio/ear/scan",
    name="stop_whoever_talks",
    scope="control",
    tag="radio",
    covers=("DELETE /ear/scan",),
    summary="End Hear whoever talks; the ear stays on the channel it is on",
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
)
def _hear_scan_stop(call: Call) -> Any:
    return {"ear": _ear_open(call, call.app.ear.stop_scan())}


@route(
    "POST",
    "/radio/ear/scan/lockout",
    name="skip_channel",
    scope="control",
    tag="radio",
    covers=("POST /ear/scan/lockout",),
    summary="Skip, or stop skipping, one channel of Hear whoever talks",
    body=obj(["mhz"], mhz=MHZ, on=b("true (the default) to skip it")),
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
)
def _lockout(call: Call) -> Any:
    return {"ear": _ear_open(call, call.app.ear.lock_out(call.body))}


def _ear_open(call: Call, ear: dict[str, Any] | None) -> dict[str, Any] | None:
    """The ear as this request may be given it: on a kind of radio whose finds it may not be
    given, which channel is talking now (``talking``, a scan's ``active``) is left out."""
    if ear is None:
        return None
    classes = _classes(call)
    if classes is None or (ear.get("privacy") or "private") in classes:
        return ear
    return {k: v for k, v in ear.items() if k not in ("talking", "active", "level_db")}


# -- marks and notes --------------------------------------------------------------------------

WORDS = s("a sentence the page shows as it is")
RUNG = obj(
    ["n", "name", "says", "waits"],
    n=i(minimum=1, maximum=4),
    name=s("Where, Shape, Sound or What it is"),
    says=nullable(WORDS),
    waits=nullable(
        obj(
            ["reason", "words"],
            reason=s(
                enum=[
                    "listening",
                    "probing",
                    "next",
                    "quiet",
                    "needs_receiver",
                    "needs_keeping",
                    "asks_first",
                    "not_yet",
                ]
            ),
            words=WORDS,
        )
    ),
)
LADDER = obj(
    ["status", "rungs", "rung", "short", "name_from", "swept", "ignored", "stay_teaches"],
    description="how far it has been identified, each rung saying what its evidence allows or "
    "why it waits",
    status=obj(
        ["id", "words"],
        id=s(enum=["seen", "heard", "confirmed", "looks_like", "unknown"]),
        words=WORDS,
        **{"try": nullable(s("with unknown: what to try"))},
    ),
    rungs=arr(RUNG),
    rung=i("the highest rung that says something", minimum=1, maximum=4),
    short=nullable(
        s(
            "the few words a label shows after the frequency: the name, else what "
            "was heard (speech, French; music; talk; voice; digital; short bursts), "
            "else listening…; null while nothing truthful can be said"
        )
    ),
    name_from=nullable(
        s(
            "station: the name it sends (confirmed); you: the one you gave it",
            enum=["station", "you", None],
        )
    ),
    swept=b("only a sweep's pass saw its shape"),
    ignored=b("you asked not to be told it is new"),
    stay_teaches=s(
        "what a free receiver staying on it would add: name (broadcast FM: its "
        "sound, and its name if it sends one), sound, voice (private radio, "
        "confirmed), or shape (it can't or may not listen to it)",
        enum=["name", "sound", "voice", "shape"],
    ),
)


@route(
    "GET",
    "/radio/marks",
    name="list_marks",
    scope="control",
    tag="radio",
    covers=("GET /radio/marks",),
    summary="What the receivers' detectors saw between two frequencies, as far as this token "
    "may be given it",
    params=(
        Param("lo", n(minimum=0), "from (MHz)"),
        Param("hi", n(minimum=0), "to (MHz)"),
        Param("receiver", s(maxLength=80), "only what this receiver covers now"),
    ),
    response=obj(
        ["marks"],
        marks=arr(
            obj(
                ["freq_hz"],
                freq_hz=n(),
                privacy=nullable(s()),
                rung=i(),
                new=b(
                    "found at a place never found before (none there in what is kept), "
                    "whatever found it"
                ),
                appeared=b(
                    "new, and came on the air while its place was being looked "
                    "at (it had 5 minutes of looking first)"
                ),
                misses=i(
                    "looks in a row that missed it; a wide mark becomes a ghost after ghost_looks"
                ),
                ignored=b(),
                ladder=LADDER,
            )
        ),
        looks=arr(obj()),
        ghost_looks=i(),
        news=arr(
            obj(
                ["by", "lo_hz", "hi_hz", "t", "new", "back", "still", "not_seen"],
                by=s(
                    "a finished stretch of a sweep, or a receiver's latest look",
                    enum=["sweep", "look"],
                ),
                receiver=nullable(s("the look's receiver")),
                lo_hz=n(),
                hi_hz=n(),
                t=n(),
                new=arr(i(), description="marks found new (ids)"),
                back=arr(i(), description="marks back on the air"),
                still=arr(i(), description="marks still there"),
                not_seen=arr(i(), description="wide marks not seen just now"),
            ),
            description="what the latest sweep stretches and each receiver's "
            "latest look there brought, oldest first; only marks this answer "
            "lists",
        ),
    ),
    example={
        "marks": [],
        "looks": [],
        "steady_ignored": 0,
        "wide_ignored": 0,
        "ghost_looks": 3,
        "news": [],
    },
)
def _marks(call: Call) -> Any:
    from wavescribe.radio.marking import news_of

    view = manage(api._marks)(call)
    view["marks"] = _open(call, view["marks"])
    if view.get("news"):  # only the marks this token may be given
        view["news"] = news_of(view["news"], view["marks"], 0.0, float("inf"))
    if _classes(call) is not None:
        view.pop("let_go", None)  # the places of marks let go hold every kind
    return view


@route(
    "DELETE",
    "/radio/marks/{id}",
    name="forget_mark",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/marks/{id}",),
    summary="Forget a mark (a ghost) until it is on the air again",
    response=obj(["dismissed"], dismissed=i()),
    example={"dismissed": 12},
    refusals=("not_found",),
    path_params={"id": MARK_PATH},
)
def _forget_mark(call: Call) -> Any:
    if not call.path["id"].isdigit() or len(call.path["id"]) > 15:
        raise Refused(404, "not_found", f"There is no mark {call.path['id']!r}.")
    return api._mark_forget(call.app, call.path, {}, None)


@route(
    "POST",
    "/radio/marks/{id}/ignore",
    name="ignore_mark",
    scope="control",
    tag="radio",
    covers=("POST /radio/marks/{id}/ignore",),
    summary="Ignore a mark: it stays on the dial, and is never called new",
    response=obj(["id", "ignored"], id=i(), ignored=b()),
    example={"id": 12, "ignored": True},
    refusals=("not_found",),
    path_params={"id": MARK_PATH},
)
def _ignore_mark(call: Call) -> Any:
    return _ignoring(call, True)


@route(
    "DELETE",
    "/radio/marks/{id}/ignore",
    name="unignore_mark",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/marks/{id}/ignore",),
    summary="Take back ignoring a mark: it is called new again when it is",
    response=obj(["id", "ignored"], id=i(), ignored=b()),
    example={"id": 12, "ignored": False},
    refusals=("not_found",),
    path_params={"id": MARK_PATH},
)
def _unignore_mark(call: Call) -> Any:
    return _ignoring(call, False)


def _ignoring(call: Call, on: bool) -> Any:
    """A mark of a kind of radio this token may not be given is no mark to it."""
    raw = call.path["id"]
    m = call.app.marks.marks.marks.get(int(raw)) if raw.isdigit() and len(raw) <= 15 else None
    if m is None or not _open(call, [{"privacy": m.privacy}]):
        raise Refused(404, "not_found", f"There is no mark {raw!r}.")
    return (api._mark_ignore if on else api._mark_unignore)(call.app, call.path, {}, None)


def _note_open(call: Call, note: dict[str, Any]) -> bool:
    classes = _classes(call)
    if classes is None:
        return True
    band = lookup(int(note["freq_hz"]), call.app.radio.region()[0])
    return (band.privacy if band and band.privacy else "private") in classes


@route(
    "GET",
    "/radio/notes",
    name="list_notes",
    scope="control",
    tag="radio",
    covers=("GET /radio/notes",),
    summary="The names, notes and tags given to frequencies, lowest first",
    response=obj(["notes"], notes=arr(NOTE)),
    example={"notes": [NOTE_EXAMPLE]},
)
def _notes(call: Call) -> Any:
    """A frequency in a kind of radio this request may not be given is left out: its name says
    where that radio is."""
    notes = api._radio_notes(call.app, {}, {}, None)["notes"]
    return {"notes": [x for x in notes if _note_open(call, x)]}


@route(
    "POST",
    "/radio/notes/{freq}",
    name="note_frequency",
    scope="control",
    tag="radio",
    covers=("POST /radio/notes/{freq}",),
    summary="Name a frequency, note something about it, tag it; a field left out stays",
    body=obj(
        (),
        name=nullable(s(maxLength=80)),
        note=nullable(s(maxLength=2000)),
        tags=arr(s(maxLength=40), maxItems=20),
    ),
    response=NOTE,
    example=NOTE_EXAMPLE,
    path_params={"freq": HZ_PATH},
)
def _note(call: Call) -> Any:
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    return api._radio_note(call.app, call.path, {}, call.body)


FOUND_ROW = obj(
    ["id", "freq_hz", "state", "first_seen"],
    id=i(
        "the place, by its frequency in Hz: what DELETE /radio/found/{id} and "
        "POST /radio/found/check take"
    ),
    freq_hz=i(),
    band=nullable(s()),
    kind=nullable(s("wide, narrow or am; null where no receiver noted it")),
    privacy=nullable(s()),
    words=nullable(s("what was learnt about it in a few words (the ladder's), else its name")),
    name=nullable(s()),
    state=s(
        "here, active (on the air now), quiet, seen (seen at last_seen), ghost (not seen "
        "since last_seen), saved (saved by hand, nothing found there yet)",
        enum=["here", "active", "quiet", "seen", "ghost", "saved"],
    ),
    new=b("found where nothing was found before"),
    first_seen=n("when it was first found, or saved"),
    last_seen=nullable(n()),
    last_active=nullable(n()),
    mark=nullable(i("its mark's id (GET /radio/marks)")),
    saved=nullable(
        obj(
            ["t"],
            t=n("when"),
            name=nullable(s()),
            note=nullable(s()),
            description="saved by you, to look at later: not listened to",
        )
    ),
)
FOUND_EXAMPLE = {
    "id": 145500000,
    "freq_hz": 145500000,
    "band": "2m",
    "kind": "narrow",
    "privacy": "amateur",
    "words": "speech",
    "name": None,
    "state": "quiet",
    "new": True,
    "first_seen": 1764460800.0,
    "last_seen": 1764461100.0,
    "last_active": 1764461100.0,
    "mark": 7,
    "saved": None,
}
FOUND_PATH = {
    "type": "string",
    "pattern": "^[0-9]{1,12}$",
    "description": "a place of Found, by its id (its frequency in Hz), or where it "
    "was saved or heard",
}


@route(
    "GET",
    "/radio/found",
    name="list_found",
    scope="control",
    tag="radio",
    covers=("GET /radio/found",),
    summary="Everything found and every place saved by hand, newest first, as far as this "
    "token may be given it",
    params=(
        Param("band", s(maxLength=40), "one band only, by id"),
        Param("limit", i(minimum=1, maximum=1000), "rows (200 if left out)"),
        Param("offset", i(minimum=0), "from this row"),
    ),
    response=obj(
        ["found", "total", "offset", "limit"],
        found=arr(FOUND_ROW),
        total=i("rows there are (of that band)"),
        offset=i(),
        limit=i(),
    ),
    example={"found": [FOUND_EXAMPLE], "total": 1, "offset": 0, "limit": 200},
)
def _found(call: Call) -> Any:
    """What a request may not be given of a kind of radio is left out, as for the marks."""
    from wavescribe.radio import found

    q = api._found_page({k: str(v) for k, v in call.query.items()})
    return found.page(_open(call, found.of_app(call.app)), **q)


@route(
    "POST",
    "/radio/found",
    name="save_place",
    scope="control",
    tag="radio",
    covers=("POST /radio/found",),
    summary="Save a place by hand to look at later; saved is not listened to",
    body=obj(
        ["mhz"], mhz=n(minimum=0), name=nullable(s(maxLength=80)), note=nullable(s(maxLength=2000))
    ),
    response=obj(["saved"], saved=FOUND_ROW),
    example={
        "saved": {
            **FOUND_EXAMPLE,
            "state": "saved",
            "kind": None,
            "words": None,
            "new": False,
            "last_seen": None,
            "last_active": None,
            "mark": None,
            "saved": {"t": 1764460800.0, "name": None, "note": "voices here at night"},
        }
    },
)
def _save_place(call: Call) -> Any:
    return api._found_save(call.app, call.path, {}, call.body)


def _found_rows(call: Call, ids: list[int]) -> list[dict[str, Any]]:
    from wavescribe.radio import found

    rows = _open(call, found.of_app(call.app))
    out = []
    for row_id in ids:
        try:
            out.append(found.find(rows, row_id))
        except KeyError:
            raise Refused(
                404,
                "not_found",
                f"nothing was found or saved at {row_id / 1e6:g} "
                "MHz: GET /radio/found lists the places",
            ) from None
    return out


@route(
    "DELETE",
    "/radio/found/{id}",
    name="forget_found",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/found/{id}",),
    summary="Forget a place of Found: its mark until it is on the air again, what the scans "
    "found there, and that it was saved by hand",
    response=obj(["forgot", "what"], forgot=i(), what=arr(s(enum=["mark", "heard", "saved"]))),
    example={"forgot": 145500000, "what": ["mark", "heard"]},
    refusals=("not_found",),
    path_params={"id": FOUND_PATH},
)
def _forget_found(call: Call) -> Any:
    from wavescribe.radio import found

    if not call.path["id"].isdigit():
        raise Refused(400, "bad_request", "a place's id is its frequency in Hz")
    [row] = _found_rows(call, [int(call.path["id"])])
    return found.forget(call.app, row)


@route(
    "POST",
    "/radio/found/check",
    name="check_found",
    scope="control",
    tag="radio",
    covers=("POST /radio/found/check",),
    summary="Look again at chosen places of Found, and only them",
    body=obj(
        ["ids"], ids=arr(i(), minItems=1, maxItems=200), receivers=nullable(arr(s(maxLength=80)))
    ),
    response=obj(["look"], look=LOOK),
    example={"look": None},
    refusals=("not_found", "bad_places", "paused", "looking", "no_receiver", *STARTS),
)
def _check_found(call: Call) -> Any:
    """A look over only the windows that hold those places (``RadioService.check_places``),
    as ``GET /radio/look`` then shows it, each place answered in its ``walk.places``; refused
    as a look around is (``no_receiver`` where no receiver is free for it)."""
    from wavescribe.radio import found

    body = call.body or {}
    chosen = _found_rows(call, list(body.get("ids") or []))
    return {"look": _look_open(call, found.check(call.app, chosen, body.get("receivers")))}


@route(
    "POST",
    "/radio/heard/{freq}",
    name="name_heard",
    scope="control",
    tag="radio",
    covers=("POST /radio/heard/{freq}",),
    summary="Give a frequency the scans found a name of your own (empty: none)",
    body=obj((), name=nullable(s(maxLength=80))),
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    path_params={"freq": HZ_PATH},
)
def _name_heard(call: Call) -> Any:
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    return api._radio_name(call.app, call.path, {}, call.body or {})


@route(
    "DELETE",
    "/radio/heard/{freq}",
    name="forget_heard",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/heard/{freq}",),
    summary="Forget one frequency the scans found (all of them: DELETE /radio/heard)",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    path_params={"freq": HZ_PATH},
)
def _forget_heard(call: Call) -> Any:
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    return api._radio_forget(call.app, call.path, {}, None)


@route(
    "DELETE",
    "/radio/heard",
    name="forget_all_heard",
    scope="control",
    tag="radio",
    summary="Forget every frequency the scans found",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
)
def _forget_all_heard(call: Call) -> Any:
    return api._radio_forget(call.app, {"freq": None}, {}, None)


# -- antennas ---------------------------------------------------------------------------------

ANTENNA_BODY = {
    "name": s(maxLength=80),
    "kind": s("one of the kinds GET /radio/antenna_kinds lists"),
    "size_cm": nullable(n("for a kind whose length matters; null: its usual one", minimum=0)),
    "place": s("where it is: indoors, window, outdoors or roof"),
    "chargers_near": b("chargers or other electronics are near it"),
    "filtered": nullable(b("a filter is built in (a kind that may have one)")),
    "range_mhz": nullable(
        arr(
            n(minimum=0),
            minItems=2,
            maxItems=2,
            description="[low, high] printed on it (a log-periodic aerial)",
        )
    ),
    "coated_glass": b("the windows near it are metal-coated"),
}
ANTENNA_REFUSALS = ("kind", "size", "place", "filtered", "range")
LEVEL = s("how likely the band is to come in", enum=["likely", "possible", "unlikely"])
REACH = arr(
    obj(
        ["band", "level", "why", "score", "fit"],
        band=s("a band of the region's plan, by id"),
        level=LEVEL,
        why=s("why, in one line for the person"),
        score=nullable(
            n("about how many dB the band has to spare; null where no number can be given")
        ),
        fit=nullable(
            s(
                "what the antenna is at the band; null outside what the tuner tunes",
                enum=["tuned", "near", "off", "deaf", "unknown", None],
            )
        ),
    ),
    description="one row a band of the region's plan",
)
TUNED_MHZ = arr(
    obj(["lo", "hi", "fit"], lo=n(), hi=n(), fit=s(enum=["tuned", "near"])),
    description="where the antenna is tuned or near, lowest first (MHz)",
)
TEXTS = obj(["tuned", "place"], tuned=s("the bands it suits"), place=s("what its place costs"))
REACH_EXAMPLE = [
    {
        "band": "2m",
        "level": "possible",
        "score": 3.9,
        "fit": "tuned",
        "why": "Walls take roughly 7-15 dB, and this band has little to spare: by a "
        "window or outside helps.",
    }
]
TEXTS_EXAMPLE = {
    "tuned": "Suits about 78-210 and 380-470 MHz.",
    "place": "Inside a brick or concrete home, signals are much weaker than "
    "outside (roughly 7-15 dB less).",
}
ANTENNAS_EXAMPLE = {
    "antenna_kinds": [],
    "antenna_catalogue": "3f2a9c1b7d4e",
    "antennas": [],
    "receivers": {},
}


@route(
    "GET",
    "/radio/antennas",
    name="list_antennas",
    scope="control",
    tag="radio",
    summary="The antennas, the kinds there are, and per receiver its antenna, tuner and how "
    "likely each band is on it",
    response=obj(
        ["antennas"],
        antenna_kinds=arr(obj()),
        antenna_catalogue=s("the version of GET /radio/antenna_kinds that goes with this answer"),
        antennas=arr(obj()),
        receivers=obj(),
    ),
    example=ANTENNAS_EXAMPLE,
)
def _antennas(call: Call) -> Any:
    return admin.antennas_view(call.app)


@route(
    "GET",
    "/radio/antenna_kinds",
    name="antenna_kinds",
    scope="read",
    tag="radio",
    covers=("GET /radio/antenna_kinds",),
    summary="The catalogue of antennas: every kind and group, how likely each band is with "
    "one, and the lines said the same for every antenna",
    response=obj(
        ["version", "region", "antenna_kinds", "antenna_groups", "texts"],
        version=s("changes only with what is in it"),
        region=s(),
        antenna_kinds=arr(
            obj(
                ["key", "name", "reach", "set_cm"],
                key=s(),
                name=s(),
                reach=REACH,
                set_cm=nullable(
                    obj(
                        description="for a kind whose length is set (each arm of "
                        "rabbit ears, a rod or a whip): per band id, the length to "
                        "set in cm, a quarter wave at the band's middle, only where "
                        "it has that length; null for a kind of fixed size"
                    )
                ),
            )
        ),
        antenna_groups=arr(
            obj(["key", "name", "kinds", "reach"], key=s(), name=s(), kinds=arr(s()), reach=REACH)
        ),
        texts=obj(
            ["strong", "height", "note", "places", "coated"],
            strong=s(),
            height=s(),
            note=s(),
            places=obj(),
            coated=s(),
        ),
    ),
    example={
        "version": "3f2a9c1b7d4e",
        "region": "cept",
        "antenna_kinds": [
            {
                "key": "rod",
                "name": "Telescopic rod",
                "reach": REACH_EXAMPLE,
                "set_cm": {"fm": 75, "2m": 50},
            }
        ],
        "antenna_groups": [],
        "texts": {"strong": "", "height": "", "note": "", "places": {}, "coated": ""},
    },
)
def _antenna_kinds(call: Call) -> Any:
    return admin.antenna_catalogue(call.app)


@route(
    "GET",
    "/radio/antenna_reach",
    name="antenna_reach",
    scope="read",
    tag="radio",
    covers=("GET /radio/antenna_reach",),
    summary="How likely each band would be with an antenna not saved: a kind, a length, a place",
    params=(
        Param("kind", s(maxLength=40), "one of the kinds", required=True),
        Param("size_cm", n(minimum=0), "its length, for a kind whose length matters"),
        Param("place", s(enum=["indoors", "window", "outdoors", "roof"]), "where it is"),
        Param("filtered", b(), "a filter is built in"),
        Param("range_mhz", s(maxLength=20), "the range printed on it, as 470-790"),
        Param("coated_glass", b(), "the windows near it are metal-coated"),
        Param("receiver", s(maxLength=80), "on this receiver's tuner (by id)"),
    ),
    response=obj(
        ["antenna", "reach", "tuned_mhz", "texts"],
        antenna=obj(description="what was said of it, as it would be saved, and size_known"),
        reach=REACH,
        tuned_mhz=TUNED_MHZ,
        texts=TEXTS,
    ),
    example={
        "antenna": {"kind": "rod", "size_cm": 52, "place": "indoors", "size_known": True},
        "reach": REACH_EXAMPLE,
        "tuned_mhz": [{"lo": 78, "hi": 210, "fit": "tuned"}],
        "texts": TEXTS_EXAMPLE,
    },
    refusals=(*ANTENNA_REFUSALS, "not_found"),
)
def _antenna_reach(call: Call) -> Any:
    return manage(api._antenna_reach)(call)


@route(
    "POST",
    "/radio/antennas",
    name="add_antenna",
    scope="control",
    tag="radio",
    covers=("POST /radio/antennas",),
    summary="Add an antenna; nothing is retuned",
    body=obj(["kind"], **ANTENNA_BODY),
    response=obj(["antenna"], antenna=obj()),
    example={"antenna": {"id": "whip", "kind": "whip"}},
    refusals=ANTENNA_REFUSALS,
)
def _add_antenna(call: Call) -> Any:
    return api._add_antenna(call.app, {}, {}, call.body)


@route(
    "POST",
    "/radio/antennas/{id}",
    name="change_antenna",
    scope="control",
    tag="radio",
    covers=("POST /radio/antennas/{id}",),
    summary="Change an antenna's name, kind, length, place, filter, printed range or what "
    "is near it; nothing is retuned",
    body=obj((), **ANTENNA_BODY),
    response=obj(["antenna"], antenna=obj()),
    example={"antenna": {"id": "whip", "kind": "whip"}},
    refusals=("not_found", *ANTENNA_REFUSALS),
)
def _change_antenna(call: Call) -> Any:
    return api._change_antenna(call.app, call.path, {}, call.body)


@route(
    "DELETE",
    "/radio/antennas/{id}",
    name="delete_antenna",
    scope="control",
    tag="radio",
    covers=("DELETE /radio/antennas/{id}",),
    summary="Delete an antenna added on the page or here; the receivers it fed have none",
    response=obj(["unlinked"], unlinked=arr(s())),
    example={"unlinked": ["a"]},
    refusals=("not_found",),
)
def _delete_antenna(call: Call) -> Any:
    return api._delete_antenna(call.app, call.path, {}, None)


# -- settings: what is kept of each kind, the region ------------------------------------------


@route(
    "POST",
    "/radio/policy/{cls}",
    name="set_policy",
    scope="admin",
    tag="radio",
    covers=("POST /radio/policy/{cls}",),
    summary="What is kept of one kind of radio (amateur, utility, private, digital): how "
    "long its text, its sound, whether it may leave this Mac",
    body=obj(
        (),
        text_days={
            "type": ["number", "string"],
            "description": "a number of days "
            'more than 0, "keep": as long as the general retention keeps '
            'text, or "never": none kept, shown live only (0 is refused: say '
            '"never"); for digital radio, which gives no words, the frequency '
            "and time of each find",
        },
        audio=b("its speech audio may be kept"),
        export=b("its text may leave this Mac (feed, webhooks, followers)"),
    ),
    response=obj(["policies"], policies=obj()),
    example={"policies": {}},
    refusals=("unconfirmed", "own_switch", "nothing_to_keep"),
    path_params={"cls": KIND_PATH},
)
def _policy(call: Call) -> Any:
    """A setting, so an admin token's own call, named in the audit line (``act=retention``). A
    shorter time takes effect within a minute. Broadcast radio is kept like any station. More
    than the default, or letting a kind leave, waits for its confirmation (``unconfirmed``, with
    the call that gives it): never confirmed by this call. Whether a kind of radio may go to a
    model online isn't set here (``own_switch``): it is ``set_online_class``."""
    call.acts.append("retention")
    _confirming(call, lambda: call.app.radio.set_policy(call.path["cls"], call.body or {}))
    return {"policies": call.app.radio.view()["policies"]}


@route(
    "DELETE",
    "/radio/policy",
    name="reset_policies",
    scope="admin",
    tag="radio",
    covers=("DELETE /radio/policy",),
    summary="What is kept of each kind of radio, back to the defaults",
    response=obj(["policies"], policies=obj()),
    example={"policies": {}},
)
def _reset_policies(call: Call) -> Any:
    call.acts.append("retention")
    call.app.radio.reset_policies()
    return {"policies": call.app.radio.view()["policies"]}


@route(
    "POST",
    "/radio/region",
    name="set_region",
    scope="admin",
    tag="radio",
    covers=("POST /radio/region",),
    summary="Choose the region's band plan (null: from this Mac's locale)",
    body=obj(["region"], region=nullable(s("a region, as GET /radio lists them"))),
    response=obj(["region"], region=s(), region_source=s()),
    example={"region": "cept", "region_source": "chosen"},
)
def _region(call: Call) -> Any:
    """A setting, an admin token's own call (``act=region``). A station the new region would
    put in a less strict kind keeps the one it has until that kind is confirmed: a region alone
    never loosens."""
    call.acts.append("region")
    call.app.radio.set_region((call.body or {}).get("region") or None)
    view = call.app.radio.view()
    return {"region": view["region"], "region_source": view["region_source"]}


# -- set aside, check my setup, what happened -------------------------------------------------


@route(
    "POST",
    "/receivers/{id}/set-aside",
    name="set_aside",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/set-aside",),
    summary="Set a receiver aside for another program, or take it back",
    body=obj(
        ["on"],
        on=b(
            "true: Wavescribe lets it go and opens it for nothing until it is "
            "taken back, a restart included; false: take it back"
        ),
    ),
    response=obj(["receiver", "stopped"], receiver=RECEIVER, stopped=arr(s())),
    example={"receiver": RECEIVER_EXAMPLE, "stopped": []},
    refusals=("bad_request", *STARTS),
)
def _set_aside(call: Call) -> Any:
    """Its stations move to another receiver that hears them or wait (a pinned one waits), and
    what ran there ends; taken back, they come back. While it is set aside, what would open it
    (a scan, a look, tuning, hearing, a move) is refused with code `set_aside`."""
    return api._set_aside(call.app, call.path, {}, call.body)


@route(
    "POST",
    "/receivers/{id}/role",
    name="set_receiver_role",
    scope="control",
    tag="receivers",
    covers=("POST /receivers/{id}/role",),
    summary="Say what a receiver is for: look around, write stations, or both",
    body=obj(
        ["role"],
        role=s(
            "look, stations or both; null: back to the default",
            type=["string", "null"],
            enum=[*ROLES, None],
        ),
    ),
    response=obj(
        ["id", "role", "role_default", "colour_order"],
        id=s(),
        role=s(enum=list(ROLES)),
        role_default=b(),
        colour_order=arr(s()),
    ),
    example={"id": "b", "role": "look", "role_default": False, "colour_order": ["a", "b"]},
    refusals=("not_found",),
)
def _set_role(call: Call) -> Any:
    """A preference, not a wall: a look around takes the free receivers set to look (or both)
    while there is one, else whatever is free, and says so; a plan never moves a receiver set to
    look; a station can still be given to one. Nothing is stopped or retuned."""
    from wavescribe.radio.roles import RoleError, set_role

    try:
        return set_role(call.app, call.path["id"], (call.body or {}).get("role"))
    except RoleError as e:
        if e.code == "unknown_receiver":
            raise Refused(404, "not_found", str(e)) from None
        raise Refused(400, "bad_request", str(e)) from None


CHECK_EXAMPLE = {"check": None, "before": {"pauses": [], "seconds": 40, "refusal": None}}


@route(
    "GET",
    "/radio/receivers/{id}/check",
    name="get_check",
    core=True,
    scope="control",
    tag="receivers",
    covers=("GET /radio/receivers/{id}/check",),
    summary="A receiver's last check of its setup, and what a check would do now",
    response=obj(
        ["check", "before"],
        check=nullable(obj()),
        before=obj(
            ["pauses", "seconds"],
            pauses=arr(s(), description="the stations it stops a while"),
            seconds=n("about how long it takes"),
            refusal=nullable(obj(description="why it can't run now: code and error")),
        ),
    ),
    example=CHECK_EXAMPLE,
    refusals=("bad_request",),
)
def _check(call: Call) -> Any:
    return api._check(call.app, call.path, {}, None)


@route(
    "POST",
    "/radio/receivers/{id}/check",
    name="check_receiver",
    core=True,
    scope="control",
    tag="receivers",
    covers=("POST /radio/receivers/{id}/check",),
    summary="Check a receiver's setup: its stations stop for a few seconds and start again",
    response=obj(["check"], check=obj()),
    example={"check": {"state": "running"}},
    refusals=("paused", "looking", "scanning", "hearing", "live", *STARTS),
)
def _start_check(call: Call) -> Any:
    """What it measures is the receiver's own (noise, overload, whether it hears broadcast
    FM), nothing heard."""
    return api._start_check(call.app, call.path, {}, None)


@route(
    "DELETE",
    "/radio/receivers/{id}/check",
    name="cancel_check",
    scope="control",
    tag="receivers",
    covers=("DELETE /radio/receivers/{id}/check",),
    summary="Stop a receiver's check; its stations start again",
    response=obj(["check"], check=nullable(obj())),
    example={"check": None},
)
def _cancel_check(call: Call) -> Any:
    return api._cancel_check(call.app, call.path, {}, None)


@route(
    "GET",
    "/radio/events",
    name="radio_events",
    scope="control",
    tag="radio",
    covers=("GET /radio/events",),
    summary="What happened on the radio, by band: found, caught, alerts, a receiver's "
    "trouble; the last hours, at most a week",
    params=(
        Param("hours", n(minimum=0), "this far back (1 by default; at most 168)"),
        Param("since", n(), "from this time (seconds since 1970)"),
        Param("until", n(), "to this time (now by default); at most a week after since"),
    ),
    response=obj(
        ["bands", "receivers", "elsewhere"],
        bands=arr(obj()),
        receivers=arr(obj()),
        elsewhere=arr(obj()),
    ),
    example={"bands": [], "receivers": [], "elsewhere": []},
    refusals=("refused",),
)
def _radio_events(call: Call) -> Any:
    """As far as this token may be given it: bands of a kind of radio that stays on this
    machine are left out, and so are events elsewhere of such a kind."""
    raw = {k: str(v) for k, v in call.query.items()}
    view = api._events(call.app, {}, raw, None)
    classes = _classes(call)
    if classes is None:
        return view
    return {
        **view,
        "bands": [b for b in view["bands"] if b.get("privacy") in classes],
        "elsewhere": _kinds(classes, view["elsewhere"]),
    }
