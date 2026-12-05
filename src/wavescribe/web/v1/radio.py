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

from wavescribe import admin, refusal
from wavescribe.app import ChangeError
from wavescribe.dsp import DEFAULT_CHANNEL_HZ
from wavescribe.radio.bandplan import (
    band_group,
    bands,
    kind_given,
    lookup,
    may_tell_where,
    mhz_text,
    privacy_of,
)
from wavescribe.radio.confirmations import says
from wavescribe.radio.ear import EarOn
from wavescribe.radio.history import TROUBLES
from wavescribe.radio.roles import ROLES
from wavescribe.radio.watch import on_raster
from wavescribe.web import api, feed
from wavescribe.web.v1 import given
from wavescribe.web.v1.core import HEAR_NOTE, LOAN_KEPT, VOICE_NOTE, WRITER
from wavescribe.web.v1.table import (
    MAX_BODY,
    PAGE,
    PREFIX,
    STARTS,
    Call,
    Param,
    Refused,
    arr,
    b,
    confirming,
    handled_by,
    i,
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
MHZ = n("a frequency in MHz", minimum=0, example=145.5)
# How a choice of groups to look around in is refused (radio/service.py ``look_refusal``) by
# each route that uses one: a scan of band look_around, a look around, a found check and
# choosing it. No group at all is out of the field's bounds there (400 ``bad_request``).
LOOK_CHOICE = ("unknown_group", "not_offered")


def _most_channels() -> int:
    """The most channels a scan can be asked to go round: every channel of the band plans'
    widest band that is heard by ear (one with a mode), on its channel list or its raster, as
    the page lists them (radio/scan.ts ``bandChannels``)."""
    most = 1
    for band in bands():
        if band.mode:
            step = band.step_hz or (25_000 if band.mode == "am" else 12_500)
            raster = int((band.stop_hz - band.start_hz) / step + 1e-6) + 1
            most = max(most, len(band.channels) or raster)
    return most


SCAN_MAX = _most_channels()
# A scan's body: each channel in MHz as the page writes it (at most 16 bytes with its comma),
# and the rest of the request.
SCAN_BODY = SCAN_MAX * 16 + MAX_BODY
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
        "caught (Read's Caught on the air), each {now, after, fact, setting, note}: "
        "now, whether it may be done now; after, the confirmation that gives it (listen, "
        "keep_more) or null; fact, why it can't be whatever is confirmed, or null; "
        "setting, the sentence when one of the person's settings closes it now "
        "(what is kept), or null; note, the sentence that goes beside it where it is "
        "offered (digital radio's hear: it sounds like noise), or null. kept: line "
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
    gain_db=nullable(n("its own gain, saved")),
    hf_gain_db=nullable(
        n(
            "its gain through its upconverter, below 28.8 MHz, as you gave it there; "
            "null: capped as said"
        )
    ),
    gain_in_use_db=n("the gain it runs at where it is tuned now"),
    gain_capped=nullable(
        s(
            "why the gain in use is lower than its own: through its upconverter, below 28.8 "
            "MHz, the band's measured gain, or a step down while it overloaded there "
            "(gain_lowered); null when it isn't"
        )
    ),
    gain_lowered=b(
        "through its upconverter, with no gain given there, it overloaded and stepped its "
        "gain down by itself, one step of its tuner's table a minute at most; until it is "
        "tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe "
        "starts again"
    ),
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
    tuner_reach=obj(
        ["tuner", "known", "hf", "paths_mhz"],
        description="where it can be tuned: medium wave and shortwave only on a receiver "
        "that reaches them, as librtlsdr says when it opens the dongle (an RTL-SDR Blog V4)",
        tuner=nullable(s("its tuner as librtlsdr names it; null until the dongle has said")),
        known=b("whether the dongle has said which tuner it has (taken as an R820T until then)"),
        hf=b("whether it reaches medium wave and shortwave, below 28.8 MHz"),
        paths_mhz=arr(
            arr(n()),
            description="[lo, hi] in MHz, lowest first: a window lies on one, never "
            "across two (a V4's switch at 28.8 MHz, a tuner's gap)",
        ),
    ),
    antenna=nullable(s()),
    origin=s(enum=["page", "file"]),
    stations=arr(obj(["id", "name"], id=s(), name=s(), mhz=n(), running=b())),
    role=s("what it is for: look around, write stations, or both", enum=list(ROLES)),
    role_default=b("the role is the default, not one the person chose"),
    role_when_default=s(
        "the role it has while it is the default: stations for one of several receivers "
        "that writes stations, else both",
        enum=list(ROLES),
    ),
    colour_order=i("its place in the order the page colours receivers in"),
    state=nullable(
        s(
            "set_aside while the person has set it aside for another program (POST "
            "/receivers/{id}/set-aside), else null"
        )
    ),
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
    "hf_gain_db": None,
    "gain_in_use_db": 20,
    "gain_capped": None,
    "gain_lowered": False,
    "span_mhz": [91.0, 93.0],
    "saved_span_mhz": [91.0, 93.0],
    "running": True,
    "trouble": None,
    "covering": None,
    "monitoring": False,
    "tuner_reach": {
        "tuner": "R820T",
        "known": True,
        "hf": True,
        "paths_mhz": [[0.5, 28.8], [28.8, 1766.0]],
    },
    "antenna": None,
    "origin": "page",
    "stations": [{"id": "valley", "name": "Valley", "mhz": 92.4, "running": True}],
    "role": "stations",
    "role_default": True,
    "role_when_default": "stations",
    "colour_order": 0,
}
# A band of the region's plan (bandplan.Band.to_dict).
BAND = obj(
    [
        "id",
        "name",
        "start_mhz",
        "stop_mhz",
        "mode",
        "privacy",
        "tunable",
        "step_khz",
        "channel_khz",
        "channels_mhz",
        "regions",
    ],
    id=s(),
    name=s(),
    start_mhz=n(),
    stop_mhz=n(),
    mode=nullable(s("wfm, nfm or am; null for a digital band, which gives only noise")),
    privacy=s("its kind of radio: broadcast, amateur, utility, private or digital"),
    tunable=b(
        "some receiver here reaches all of it (with no receiver here: one taken to be an "
        "R820T would)"
    ),
    tunable_by=arr(s(), description="the receivers here that reach all of it, by id"),
    reach_note=nullable(
        s("why no receiver here reaches it, and what kind would; null when one does")
    ),
    finds_note=nullable(
        s("why a scan offers nothing found there yet (medium wave); null elsewhere")
    ),
    auto_note=nullable(
        s("below 30 MHz: what leaving a station's language to be detected does; null elsewhere")
    ),
    voice=nullable(s("ssb where voice there is mostly single sideband", enum=["ssb"])),
    gain_db=nullable(n("a measured starting point for a receiver's gain there, in dB")),
    note=VOICE_NOTE,
    step_khz=nullable(n("the step through it, in kHz; null where it has none of its own")),
    channel_khz=nullable(n("a channel's width there, in kHz; null: the mode's usual")),
    channels_mhz=arr(
        n(),
        description="its channels where it has a fixed list (PMR446, marine), in MHz; else empty",
    ),
    regions=arr(s(), description="the regions whose band plan has it"),
)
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
    listen_first=b(
        "a signal on medium wave or shortwave: never proposed as a station; hear it to tell"
    ),
    sidebands=b("something seen beside its carrier: only puts it higher in a list"),
    note=nullable(s("with listen_first: what was seen, and to listen to it")),
    wide=b("as wide as a wide signal (an FM station's, say)"),
    hear_note=HEAR_NOTE,
    name=nullable(s("the name it sends about itself (RDS)")),
    user_name=nullable(s()),
    station=nullable(s("the station made from it, if any")),
    ladder=nullable(
        obj(description="in GET /radio only: how far it is identified, in the server's words")
    ),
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
LEVELS = arr(
    nullable(n()),
    description=f"the level of each equal slot in dB, lowest frequency first; {given.NO_VALUE}",
)
PICTURE = obj(
    description="a sweep's picture: from start_mhz to stop_mhz, its levels (db)",
    start_mhz=n(),
    stop_mhz=n(),
    db=LEVELS,
    warnings=arr(s(), description="what it couldn't read, and where"),
)
SCAN = nullable(
    obj(
        ["device", "phase"],
        device=s("the receiver scanning"),
        what=s(),
        band=nullable(s()),
        start_mhz=n(),
        stop_mhz=n(),
        phase=s("starting, sweep, rds, done or error"),
        spectrum=nullable(PICTURE),
        spectra=arr(nullable(PICTURE), description="a look around's, one for each run"),
        done=i(),
        total=i(),
        started=n(),
        error=nullable(s()),
        watch_s=n("how long it sweeps again and again, in seconds; 0 for one sweep"),
        learn_spurs=b("whether it learns the receiver's own signals"),
        signals=arr(obj(description="a signal found, as `radio heard` lists one")),
        description="the scan under way or last made in this run; null when there is none. "
        f"{given.SWEEP_WORDS}",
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
        f"it; null when there is none. {given.LOOK_WORDS}",
        spectra=arr(nullable(PICTURE), description="one for each run"),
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
        "(stopped says why); null when nothing plays",
        note=VOICE_NOTE,
    )
)
# Listening by hand (Hear it, the hand tuner): the squelch chosen, or the band's.
HEAR_SQUELCH = nullable(
    n(
        "a fixed squelch level in dBFS (-99: open); null, automatic; left out, the band's: open "
        "on medium wave, shortwave broadcasting, single-sideband and digital bands, else automatic"
    )
)
EAR_BODY = obj(
    ["mhz"],
    mhz=MHZ,
    mode=s("wfm, nfm, am"),
    receiver=s("only this receiver"),
    squelch_db=HEAR_SQUELCH,
    channel_khz=n(),
    take=b("yes to borrowing a receiver that would stop what it runs (code would_stop)"),
    stop_look=b("yes to ending a look around or scan that has the only receiver (code looking)"),
)
EAR_TAKE = obj(["take"], take=s('"ask" (the default) or "always"', enum=["ask", "always"]))
# All a request is given of the ear (radio/ear.py) on a kind of radio whose finds it may not be
# given: nothing of where it is or of what it hears there. A field added to the ear's view is
# left out here until it is named.
EAR_GIVEN = (
    "mode",
    "squelch_db",
    "kept",
    "privacy",
    "band",
    "started",
    "stopped",
    "receiver",
    "scan",
    "skipped",
    "skipped_digital",
    "retention",
    "loan",
    "squelch_lowest_db",  # the same everywhere: says nothing of where (squelch_words would)
)
# Of a scan by the ear or by hand (radio/live.py), what is given as it is, and what is given
# channel by channel (``_channels_open``); a field not named here is left out.
SCAN_GIVEN = ("freqs_mhz", "locked_out_mhz", "mode", "threshold_db", "hold_s", "seconds")
SCAN_TALKING = ("hits", "levels", "holding_mhz")  # who talks on which channel
NOTE = obj(["freq_hz"], freq_hz=i(), name=nullable(s()), note=nullable(s()), tags=arr(s()))
NOTE_EXAMPLE = {"freq_hz": 92400000, "name": "Valley", "note": "", "tags": []}
SPURS_EXAMPLE = {"00000001": {"spurs_mhz": [96.0], "learned": 1764400000.0}}


def scan_event(app: Any, leaving: Any) -> dict[str, Any]:
    """How a scan and a look around stand, for a ``scan`` event of ``/events``: as
    ``/radio/scan`` and ``/radio/look`` give them (a scan's spectrum left out), without finds on
    radio ``leaving`` may not give (None: all)."""
    classes, region = None if leaving is None else leaving.classes, app.radio.region()[0]
    scan = app.radio.scan_status(kinds=classes)
    if scan is not None:
        scan = {k: v for k, v in scan.items() if k != "spectrum"}
        scan = given.sweep_open(classes, scan, region)
    look = app.radio.look_status(kinds=classes)
    return {"scan": scan, "look": _look_kinds(classes, look, region)}


def _kinds(
    classes: frozenset[str] | None, rows: list[dict[str, Any]], key: str = "privacy"
) -> list[dict[str, Any]]:
    """``rows`` of the kinds of radio in ``classes`` (all: None): ``given.found``."""
    return given.found(classes, rows, key)


def _look_kinds(classes: frozenset[str] | None, look: dict[str, Any] | None, region: str) -> Any:
    """A look as ``classes`` may be given it (``given``): its finds of those kinds only, and,
    for a group where a find was left out, its count as null (a count says something was
    heard); where each run and each receiver sweeping reaches, only where every kind over it
    is given; each run's picture as a sweep's (``given.spectrum_open``); of its walk, where
    each walking receiver is (``center_mhz``) and each thing it finds or place it checks again
    only where its kind is given."""
    if look is None or classes is None:
        return look
    signals = look.get("signals") or []
    kept = given.found(classes, signals)
    hidden = {band_group(x.get("band")) for x in signals if x not in kept}
    found = {g: (None if g in hidden else n) for g, n in (look.get("found") or {}).items()}
    out = {**look, "signals": kept, "found": found}
    for key in ("runs", "receivers"):
        if isinstance(out.get(key), list):
            out[key] = given.runs_open(classes, out[key], region)
    if isinstance(out.get("spectra"), list):
        out["spectra"] = [given.spectrum_open(classes, sp, region) for sp in out["spectra"]]
    walk = out.get("walk")
    if isinstance(walk, dict):
        out["walk"] = _walk_open(classes, walk, region)
    return out


def _walk_open(classes: frozenset[str] | None, walk: dict[str, Any], region: str) -> Any:
    """A look's walk (radio/walk.py ``Walk.view``) as ``_look_kinds`` gives it."""
    at = []
    for w in walk.get("at") or []:
        if not isinstance(w, dict):
            continue
        finds = [f for f in w.get("finds") or [] if given.told_at(classes, f.get("mhz"), region)]
        w = {**w, "finds": finds}
        if not given.told_at(classes, w.get("center_mhz"), region):
            w.pop("center_mhz", None)
        at.append(w)
    out = {**walk, "at": at} if "at" in walk else dict(walk)
    if isinstance(walk.get("places"), list):
        places = walk["places"]
        out["places"] = [x for x in places if given.told_at(classes, x.get("mhz"), region)]
    return out


def _classes(call: Call) -> frozenset[str] | None:
    """The kinds of radio whose finds this request may be given: all (None) for a token that
    reads all that is kept, used on this machine; else those whose words may leave."""
    return given.classes_of(call)


def _open(call: Call, rows: list[dict[str, Any]], key: str = "privacy") -> list[dict[str, Any]]:
    """``rows`` without those of a kind of radio this request may not be given (one with no
    kind recorded counts as private)."""
    return _kinds(_classes(call), rows, key)


def _plain(call: Call) -> dict[str, Any]:
    """The request's body without ``acknowledge``: here nothing confirms as a side effect of
    another call; a confirmation is its own call (``/radio/confirmations/{kind}/{act}``)."""
    return {k: v for k, v in (call.body or {}).items() if k != "acknowledge"}


def by_token(call: Call) -> str:
    """Who gave a confirmation through this API, as it is recorded: the person at the page on
    this machine (``page``, as the page's own tick is), a command on this machine that sends
    its control key (``cli``, as on the page's own API), else the token's id."""
    if (call.token or {}).get("grant") == PAGE["grant"]:
        return "cli" if call.keyed else "page"
    return f"token {(call.token or {}).get('id', '?')}"


def _confirming(call: Call, run: Any) -> Any:
    """Run ``run``; a refusal for something not confirmed for its kind (code ``acknowledge``:
    listening; ``unconfirmed``: keeping more, sending out) is 409 and names the kind, the act,
    the sentence and the call that confirms it, an admin token's own (table.confirming)."""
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
        raise Refused(409, code, confirming(code, str(e), extra), **extra) from None


# -- receivers --------------------------------------------------------------------------------


@route(
    "GET",
    "/receivers",
    name="list_receivers",
    scope="control",
    tag="receivers",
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
    view = admin.receivers_view(call.app, scan=bool(call.query.get("scan")))
    aside = set(call.app.radio.set_aside_ids())
    rows = [{**d, "state": "set_aside" if d.get("id") in aside else None} for d in view["devices"]]
    return {**view, "devices": _place_open(call, rows, "span_mhz")}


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
    rid = admin.known_receiver(call.app, call.path["id"])
    return next(d for d in _receivers(call)["devices"] if d["id"] == rid)  # each one is listed


@route(
    "POST",
    "/receivers",
    name="add_receiver",
    scope="control",
    tag="receivers",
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
    refusals=("exists", "stopping"),
)
def _add_receiver(call: Call) -> Any:
    return api._add_receiver(call.app, {}, {}, call.body)


@route(
    "POST",
    "/receivers/{id}",
    name="update_receiver",
    scope="control",
    tag="receivers",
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
    response=obj(description="the receiver's row, as GET /receivers lists it"),
    example={"id": "a", "center_mhz": 92.0, "gain_db": 20},
    refusals=("not_found", "retune", "not_reached", "path_switch", "stopping", *STARTS),
)
def _update_receiver(call: Call) -> Any:
    out = api._update_receiver(call.app, call.path, {}, call.body, kinds=_classes(call))
    return _place_open(call, [out], "span_mhz")[0] if isinstance(out, dict) else out


@route(
    "DELETE",
    "/receivers/{id}",
    name="delete_receiver",
    scope="control",
    tag="receivers",
    summary="Delete a receiver added on the page",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    refusals=("not_found", "in_file", "in_use", "stopping"),
)
def _delete_receiver(call: Call) -> Any:
    return api._delete_receiver(call.app, call.path, {}, None, kinds=_classes(call))


@route(
    "POST",
    "/receivers/{id}/move",
    gate="receiver",
    name="move_receiver",
    scope="control",
    tag="receivers",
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
        "not_reached",
        "path_switch",
        "looking",
        "held",
        "set_aside",
        "stopping",
        *STARTS,
    ),
)
def _move(call: Call) -> Any:
    """Where the receiver goes, where it goes back to on Undo (``undo``), where another receiver
    could go instead (``instead``, on the ``pinned`` refusal too) and, with ``look``, where the
    loan has it and where it is saved are each left out where the kind of radio there may not
    be given to this token."""
    before = _ear_on(call)
    try:
        out = api._move_receiver(call.app, call.path, {}, call.body, kinds=_classes(call))
    except refusal.Refusal as e:
        if isinstance(e.extra.get("instead"), dict):
            instead = _moved_open(call, {"instead": e.extra["instead"]}, before)["instead"]
            e.extra["instead"] = instead
        raise
    if isinstance(out.get("loan"), dict):  # lent there to be looked at
        return {**out, "loan": _loan_open(call, out["loan"], None)}
    return _moved_open(call, out, before)


LOAN = obj(["receiver", "loan"], receiver=s(), loan=nullable(obj()))


@route(
    "DELETE",
    "/receivers/{id}/loan",
    name="send_receiver_back",
    scope="control",
    tag="receivers",
    summary="Send a lent receiver back where it is saved; what its loan paused starts again",
    response=LOAN,
    example={"receiver": "a", "loan": None},
    refusals=("not_found", "no_loan"),
)
def _send_back(call: Call) -> Any:
    # a receiver lent to be looked at (or to Hear it, which stops) goes back where it is saved,
    # and what it paused starts again
    return call.app.ear.send_back(call.path["id"])


@route(
    "POST",
    "/receivers/{id}/loan/keep",
    gate="receiver",
    name="keep_receiver_loan",
    scope="control",
    tag="receivers",
    summary="Keep a lent receiver where it went, as a move: what the loan paused and the new "
    "place hears starts again, the rest stops until a receiver hears it",
    response=obj((), receiver=s(), moved=obj(), stopped=arr(s()), words=s()),
    example={
        "receiver": "a",
        "moved": {},
        "stopped": [],
        "words": "Receiver A stays at 145.5 MHz.",
    },
    refusals=("not_found", "no_loan", "held", "set_aside", "stopping"),
)
def _keep_loan(call: Call) -> Any:
    before = _ear_on(call)
    return _kept_open(call, call.app.ear.keep_loan(call.path["id"], kinds=_classes(call)), before)


@route(
    "POST",
    "/receivers/{id}/undo",
    gate="receiver",
    name="undo_move",
    scope="control",
    tag="receivers",
    summary="Undo a receiver's last move",
    response=obj(),
    example={"moved": True},
    refusals=("not_found", "stopping", *STARTS),
)
def _undo(call: Call) -> Any:
    """The answer is a move's: where it goes back to and where Undo would take it again are
    each left out where the kind of radio there may not be given to this token."""
    before = _ear_on(call)
    return _moved_open(call, admin.undo_move(call.app, call.path["id"]), before)


@route(
    "POST",
    "/receivers/{id}/monitor",
    name="monitor_receiver",
    scope="control",
    tag="receivers",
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
        "level at each, in dB; null when it isn't running. Where it is centred (center_hz) "
        "is left out where the kind of radio there may not be given to this token; a level "
        "(db) is null where it has no value: where it reaches a kind not given, and everywhere "
        "when center_hz is left out; then how much clipped (clipped) is left out too",
        db=LEVELS,
        t=n("when it was taken, in seconds since 1970"),
        center_hz=n("where the receiver is centred, in Hz"),
        sample_rate=n("how wide it takes in around center_hz, in Hz"),
        clipped=n("the share of samples at full scale, 0 to 1"),
    )
)
AXIS = ("center_hz", "lo_hz", "hi_hz")  # where a spectrum or a waterfall takes in


@route(
    "GET",
    "/receivers/{id}/spectrum",
    name="get_spectrum",
    scope="control",
    tag="receivers",
    summary="What a running receiver takes in now: its spectrum line",
    response=obj(["spectrum"], spectrum=SPECTRUM),
    example={"spectrum": None},
    refusals=("not_found",),
)
def _spectrum(call: Call) -> Any:
    out = {"spectrum": admin.spectrum(call.app, call.path["id"])}
    line = out.get("spectrum")
    if isinstance(line, dict):
        out = {**out, "spectrum": _axis_open(call, call.path["id"], line)}
    return out


@route(
    "GET",
    "/receivers/{id}/waterfall",
    name="get_waterfall",
    scope="control",
    tag="receivers",
    summary="A receiver's waterfall: its spectrum lines over time; a free receiver opens to "
    "be looked at",
    params=(Param("since", n(minimum=0), "only lines after this time (a line's first item)"),),
    response=obj(
        description="the lines, lowest frequency first; where they take in (center_hz, "
        "lo_hz, hi_hz) is left out where the kind of radio there may not be given to this token. "
        "A row is [time, base64 bytes]: level = floor_db + byte * step_db, and no value is 255, "
        "as where a bin reaches a kind of radio not given, and every bin where the lines' place "
        "is left out",
        rows=arr(arr({}), description=f"its lines, oldest first, each {given.ROW_WORDS}"),
    ),
    example={"rows": [], "lo_hz": 91000000, "hi_hz": 93000000},
    refusals=("not_found", *STARTS),
)
def _waterfall(call: Call) -> Any:
    out = handled_by(api._waterfall)(call)
    return _axis_open(call, call.path["id"], out) if isinstance(out, dict) else out


# -- the radio: what is around ----------------------------------------------------------------


@route(
    "GET",
    "/radio",
    name="get_radio",
    scope="control",
    tag="radio",
    summary="The Radio page's view: the region and its bands, the receivers, what was heard "
    "(as far as this token may be given it), the scan, the spurs and what is kept of each "
    "kind of radio",
    params=(
        Param(
            "dongles",
            b(),
            "also what is plugged in (dongles, listing, usb_seen, usb_held), which comes "
            "anyway where no receiver is set up",
        ),
    ),
    response=obj(
        ["region", "receivers", "heard"],
        region=s(),
        bands=arr(BAND),
        receivers=arr(obj()),
        heard=arr(HEARD),
        spurs=obj(),
        scan=SCAN,
        last_scan=nullable(
            obj(description=f"the last scan saved. {given.SWEEP_WORDS}", spectrum=nullable(PICTURE))
        ),
        policies=obj(),
        confirmations=obj(
            description="what is confirmed for each kind of radio and what may be done with "
            "each (kind_rules), as GET /radio/confirmations gives them"
        ),
        region_source=s(
            "where the region comes from: chosen on the page, in the config, else guessed from "
            "the system's time zone or locale (none: no guess)",
            enum=["page", "config", "zone", "locale", "none"],
        ),
        antenna_kinds=arr(obj(), description="the kinds of antenna, as GET /radio/antennas lists"),
        antenna_catalogue=s("the version of GET /radio/antenna_kinds that goes with this answer"),
        antennas=arr(obj(), description="the antennas, as GET /radio/antennas lists them"),
        tools=obj(
            ["rtl_power", "rtl_sdr", "mac_app"],
            rtl_power=b("the scanning tool is there"),
            rtl_sdr=b("the receiving tool is there"),
            mac_app=b("running from the Mac app, which carries its own tools"),
        ),
        groups=arr(obj()),
        look_around=obj(),
        dongles=arr(
            obj(
                description="a dongle plugged in that no receiver uses: its index, vendor, "
                "product and serial, whether another on USB has its serial (shared), and what "
                "else holds it (held_elsewhere: the program, or null); with dongles, or where "
                "no receiver is set up"
            )
        ),
        listing=obj(
            ["error", "detail"],
            description="why the dongles couldn't be listed; only when that failed, as dongles is",
            error=s("the plain reason"),
            detail=s(
                "the first line of the listing tool's own output that says it; empty for none"
            ),
        ),
        usb_seen=nullable(
            i(
                "how many RTL-SDR dongles the system itself sees on USB, receivers set up "
                "included; null where that can't be told; as dongles is"
            )
        ),
        usb_held=arr(
            obj(
                description="what holds a dongle on USB that neither dongles nor a receiver "
                "accounts for; as dongles is"
            )
        ),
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
    view = call.app.radio.view(bool(call.query.get("dongles")), kinds=_classes(call))
    return _radio_open(call, view)


def _radio_open(call: Call, view: dict[str, Any]) -> dict[str, Any]:
    """The Radio page's view as this token is given it."""
    view["heard"] = _open(call, view["heard"])
    if view.get("scan"):
        view["scan"] = _scan_open(call, view["scan"])
    view["last_scan"] = _scan_open(call, view.get("last_scan"))
    view["receivers"] = _place_open(call, view["receivers"], "span_mhz")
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


ACHIEVEMENT = obj(
    ["id", "title", "takes", "reached_at"],
    id=s(),
    title=s(),
    takes=s("what it needs, in one line"),
    reached_at=nullable(n("when it was reached, in seconds since 1970; null: not yet")),
)


@route(
    "GET",
    "/radio/achievements",
    name="list_achievements",
    scope="read",
    tag="radio",
    summary="The small firsts Wavescribe notes in finding stations, each with when it was reached",
    response=obj(["achievements"], achievements=arr(ACHIEVEMENT)),
    example={
        "achievements": [
            {
                "id": "first_words",
                "title": "First words written",
                "takes": "A line of broadcast or amateur radio written down from one of your "
                "receivers.",
                "reached_at": None,
            }
        ]
    },
)
def _achievements(call: Call) -> Any:
    """In their order, as the page shows them. Read only: Wavescribe sets each itself, and only
    radio open to everyone counts towards one (radio/achievements.py)."""
    return api._radio_achievements(call.app, {}, {}, None)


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
    """A scan as this request may be given it (``given.sweep_open``)."""
    return given.sweep_open(_classes(call), job, call.app.radio.region()[0])


@route(
    "GET",
    "/radio/scan",
    name="get_scan",
    scope="control",
    tag="radio",
    summary="How the scan stands: its progress, then what it found",
    response=obj(["scan"], scan=SCAN),
    example={"scan": SCAN_EXAMPLE},
)
def _scan(call: Call) -> Any:
    return {"scan": _scan_open(call, call.app.radio.scan_status(kinds=_classes(call)))}


@route(
    "POST",
    "/radio/scan",
    gate="receiver",
    name="start_scan",
    scope="control",
    tag="radio",
    summary="Sweep a band or a range with one receiver to find what is on the air",
    body=obj(
        ["device"],
        device=s("the receiver"),
        band=s("a band's id, all (the tuner's range) or look_around"),
        start_mhz=MHZ,
        stop_mhz=MHZ,
        gain_db=n(),
        watch_minutes=n("sweep again and again for this long, 60 minutes at most", minimum=0),
        rds=b("name the FM stations found from their RDS (true by default)"),
        learn_spurs=b("learn the receiver's own signals (spurs), with no antenna"),
        pause=b("pause the stations the receiver runs for the scan, instead of a refusal"),
    ),
    response=obj(["scan"], scan=SCAN),
    example={"scan": SCAN_EXAMPLE},
    refusals=(
        "paused",
        "no_receiver",
        "set_aside",
        "checking",
        "looking",
        "busy",
        *LOOK_CHOICE,
        "out_of_band",
        "not_reached",
        "refused",
        "scanning",
        *STARTS,
    ),
)
def _start_scan(call: Call) -> Any:
    """A scan finds; it confirms nothing and makes no station."""
    return {
        "scan": _scan_open(call, call.app.radio.start_scan(call.body or {}, kinds=_classes(call)))
    }


@route(
    "DELETE",
    "/radio/scan",
    name="cancel_scan",
    scope="control",
    tag="radio",
    summary="Stop the scan; what it found so far is kept",
    response=obj(["scan"], scan=SCAN),
    example={"scan": None},
)
def _cancel_scan(call: Call) -> Any:
    call.app.radio.cancel_scan()
    return {"scan": _scan_open(call, call.app.radio.scan_status(kinds=_classes(call)))}


@route(
    "GET",
    "/radio/scans",
    name="get_scan_picture",
    scope="control",
    tag="radio",
    summary="A still picture of a stretch of the dial from the saved scans",
    params=(
        Param("lo", n(minimum=0), "from (MHz)", required=True),
        Param("hi", n(minimum=0), "to (MHz)", required=True),
    ),
    response=obj(
        ["scan"],
        scan=nullable(
            obj(
                description="the stretch asked for, cut from a saved scan: its picture "
                "(spectrum: start_mhz, stop_mhz, db) and what was found in it (signals); null "
                "when no scan reached it. As far as this token may be given it: finds of a kind "
                "of radio not given are left out, and so is what the scan swept (what); the "
                "picture spans the stretch asked for, a level null (no value) where the scan "
                "didn't reach or where it reaches a kind not given; null when nothing is left",
                spectrum=PICTURE,
            )
        ),
    ),
    example={"scan": None},
)
def _scans(call: Call) -> Any:
    """To a token not given every kind of radio, a stretch that would take more of the scan's
    slots than a scan keeps (2,000) comes in that many equal slots, each the strongest level
    inside it, or null."""
    out = handled_by(api._radio_still)(call)
    classes, still = _classes(call), out.get("scan") if isinstance(out, dict) else None
    if classes is None or not isinstance(still, dict):
        return out
    lo, hi = float(call.query["lo"]), float(call.query["hi"])
    return {**out, "scan": given.still_open(classes, still, lo, hi, call.app.radio.region()[0])}


# -- looking around ---------------------------------------------------------------------------


@route(
    "GET",
    "/radio/look",
    name="get_look",
    core=True,
    scope="control",
    tag="radio",
    summary="How the look around stands, then what it found",
    response=obj(["look"], look=LOOK),
    example={"look": None},
)
def _look(call: Call) -> Any:
    return {"look": _look_open(call, call.app.radio.look_view(kinds=_classes(call)))}


@route(
    "POST",
    "/radio/look",
    gate="receiver",
    name="start_look",
    core=True,
    scope="control",
    tag="radio",
    summary="Look around with every free receiver, in the groups chosen",
    body=obj(
        (),
        groups=arr(s(), minItems=1, description="where to look first, as look_around chooses"),
        rds=b("name FM stations (default true)"),
        walk=b(
            "after the quick pass, carry the receivers' own sessions window by window "
            "over what was swept: a moving waterfall, real looks, probes (status: "
            "walk)"
        ),
        receivers=arr(
            s(),
            minItems=1,
            description="only these receivers look, whatever their role "
            "(the look's chosen); none free: no_receiver, saying why",
        ),
        places=arr(
            obj(["mhz"], mhz=MHZ, width_khz=n("its width, if known")),
            minItems=1,
            description="check these places again: no sweep, a walk over the "
            "windows that hold them, each answered in walk.places (seen, rung, "
            "waits)",
        ),
    ),
    response=obj(["look"], look=LOOK),
    example={"look": None},
    refusals=(
        "paused",
        "bad_receiver",
        "bad_places",
        *LOOK_CHOICE,
        "looking",
        "out_of_band",
        "set_aside",
        "no_receiver",
        "not_given",
        *STARTS,
    ),
)
def _start_look(call: Call) -> Any:
    """Looking around asks nothing, whatever the groups hold: a sweep finds where signals are,
    never what they carry. A place to check again of a kind of radio this token isn't given is
    refused (``not_given``); nothing starts."""
    body, region = call.body or {}, call.app.radio.region()[0]
    for place in body.get("places") or []:
        khz = place.get("width_khz")
        width = float(khz) * 1e3 if isinstance(khz, (int, float)) and khz > 0 else None
        given.aimed(_classes(call), _hz(place.get("mhz")), region, width)
    return {"look": _look_open(call, call.app.radio.start_look(body, kinds=_classes(call)))}


@route(
    "DELETE",
    "/radio/look",
    name="cancel_look",
    core=True,
    scope="control",
    tag="radio",
    summary="Stop the look around",
    response=obj(["look"], look=LOOK),
    example={"look": None},
)
def _cancel_look(call: Call) -> Any:
    call.app.radio.cancel_look()
    return {"look": _look_open(call, call.app.radio.look_status(kinds=_classes(call)))}


@route(
    "POST",
    "/radio/look_around",
    name="choose_look_around",
    scope="control",
    tag="radio",
    summary="Choose where to look around; it asks nothing, whatever the groups hold",
    body=obj(
        ["groups"],
        groups=arr(
            s(),
            minItems=1,
            description="the groups to look in, by id, in the "
            "order to sweep them where it costs no time",
        ),
    ),
    response=obj(description="the Radio page's view after it, as ``GET /radio`` gives it"),
    example={"look_around": {"groups": ["broadcast"]}},
    refusals=LOOK_CHOICE,
)
def _look_around(call: Call) -> Any:
    """Answers the Radio view as this token is given it, as ``GET /radio`` does."""
    call.app.radio.set_look_around(_plain(call))
    return _radio_open(call, call.app.radio.view(kinds=_classes(call)))


# -- what is confirmed once per kind of radio (radio/confirmations.py) -------------------------


@route(
    "GET",
    "/radio/confirmations",
    name="list_radio_confirmations",
    scope="control",
    tag="radio",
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
    summary="Confirm, for the person, one sentence for a kind of radio: that they may listen "
    "to it, keep more of it, or let it leave this Mac",
    response=CONFIRMATIONS,
    example={**CONFIRMATIONS_EXAMPLE, "given": True},
    refusals=("not_found", "bad_request", "nothing_to_keep", "stopping"),
    path_params={"kind": KIND_PATH, "act": ACT_PATH},
)
def _confirm(call: Call) -> Any:
    """A setting with legal weight: an admin token's own call, never a side effect of another,
    named in the audit line (``act=confirm``) and kept with who gave it: the page on this
    machine, or the token's id. The person is responsible, as the sentence says (``says``);
    the built-in assistant never calls this for them. Digital radio is never decoded,
    confirmed or not."""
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
    summary="Take back a confirmation; the answer says what that stopped or removes "
    "(taking_back, count)",
    response=CONFIRMATIONS,
    example={
        **CONFIRMATIONS_EXAMPLE,
        "withdrawn": True,
        "stopped": {"stations": [], "ear": False, "tuned": [], "scans": [], "scans_stopped": []},
        "taking_back": "Hear it and the hand tuner stop playing it until you confirm again. "
        "Nothing is removed.",
        "count": 0,
    },
    refusals=("not_found", "bad_request", "in_file", "stopping"),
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
    try:
        return run()
    except refusal.Refusal as e:
        code = getattr(e, "code", None)
        if code not in ("not_found", "bad_request"):
            raise
        raise Refused(404 if code == "not_found" else 400, code, str(e)) from None


def _look_open(call: Call, look: dict[str, Any] | None) -> dict[str, Any] | None:
    """A look as this request may be given it (``_look_kinds``)."""
    return _look_kinds(_classes(call), look, call.app.radio.region()[0])


# -- tuning and hearing -----------------------------------------------------------------------


@route(
    "POST",
    "/radio/tune",
    gate="station",
    name="tune",
    core=True,
    scope="control",
    tag="radio",
    summary="Make a station of a frequency on a receiver (or on whichever hears it)",
    body=obj(
        ["mhz"],
        device=s("the receiver, or any"),
        mhz=MHZ,
        mode=s(),
        name=s(),
        language=s("BCP-47, or auto"),
        languages=arr(s(), description="with language auto: the languages it may be (BCP-47)"),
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
    refusals=(
        "acknowledge",
        "retune",
        "bad_frequency",
        "not_reached",
        "out_of_band",
        "bad_mode",
        "language",
        "not_given",
        "stopping",
        *STARTS,
    ),
)
def _tune(call: Call) -> Any:
    """A kind of radio not confirmed for listening is refused (code ``acknowledge``, with the
    call that confirms it). Digital radio asks nothing: it is never decoded. On any receiver
    the station is always saved: where none hears it now it waits, kept, until one is there.
    ``receiver`` is the receiver writing it (``id``, ``center_mhz``, ``moved``), or null while
    it waits. A receiver lent elsewhere whose window hears it, the one named or any, keeps the
    loan as its place, so writing starts at once (``loan_kept``: the move's line with Undo).
    Where a receiver is, its own or a kept loan's, is left out for a kind of radio this token may
    not be given, as a saved centre is (``GET /receivers``), though it chose the frequency."""
    before, kinds = _ear_on(call), _classes(call)  # before the tune keeps the ear's loan
    given.aimed(kinds, _hz((call.body or {}).get("mhz")), call.app.radio.region()[0])
    out = _confirming(call, lambda: call.app.radio.tune(_plain(call), kinds=kinds))
    return _station_open(call, out, before)


@route(
    "GET",
    "/radio/ear",
    name="get_ear",
    scope="control",
    tag="radio",
    summary="What the ear plays (the page plays its sound; no route here does)",
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
)
def _ear(call: Call) -> Any:
    return {"ear": _ear_open(call, call.app.ear.view(kinds=_classes(call)))}


@route(
    "POST",
    "/radio/ear",
    gate="receiver",
    name="hear",
    scope="control",
    tag="radio",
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
        "not_reached",
        "paused",
        "not_given",
        *STARTS,
    ),
)
def _hear(call: Call) -> Any:
    """Nothing of the ear is written down or kept. Its sound goes to the page, never to this
    API. A receiver that would stop stations, a watch or the alerts on them is borrowed only
    with ``take`` or the remembered choice "always" (``radio_ear_take``); else ``would_stop``
    names what would stop. An agent's call follows the same rules as the page's. A frequency
    of a kind of radio this token isn't given is refused (``not_given``); nothing plays.
    The terms of use answer first, as for the hand tuner."""
    given.channel_aimed(_classes(call), call.body or {}, call.app.radio.region()[0], "hear")
    return _confirming(
        call,
        lambda: {"ear": _ear_open(call, call.app.ear.play(_plain(call), kinds=_classes(call)))},
    )


@route(
    "POST",
    "/radio/ear/keep",
    gate="receiver",
    name="keep_ear_receiver",
    scope="control",
    tag="radio",
    summary="Keep the receiver lent to the ear where it went, as a move: what the loan "
    "paused and the new place hears starts again, the rest stops until a receiver hears it",
    response=obj(
        ["ear", "moved", "stopped", "words"], ear=EAR, moved=obj(), stopped=arr(s()), words=s()
    ),
    example={"ear": None, "moved": {}, "stopped": [], "words": "Receiver B stays at 145.5 MHz."},
    refusals=("no_loan", "held", "set_aside", "stopping"),
)
def _keep_ear(call: Call) -> Any:
    before = _ear_on(call)
    return _kept_open(call, call.app.ear.keep(kinds=_classes(call)), before)


@route(
    "GET",
    "/radio/ear/take",
    name="get_ear_take",
    scope="read",
    tag="radio",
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
    gate="receiver",
    name="hear_whoever_talks",
    scope="control",
    tag="radio",
    summary="Hear whoever talks: listen on a list of channels and play the one someone talks on",
    max_body=SCAN_BODY,
    body=obj(
        ["freqs_mhz"],
        freqs_mhz=arr(MHZ, minItems=1, maxItems=SCAN_MAX),
        mode=s("nfm (the default, as on the page), am or wfm"),
        channel_khz=n(),
        threshold_db=n(),
        hold_s=n(minimum=0),
        receiver=s("only this receiver"),
    ),
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
    refusals=("acknowledge", "no_receiver", "paused", "fact", "not_given", *STARTS),
)
def _hear_scan(call: Call) -> Any:
    """A list holding a channel of a kind of radio this token isn't given is refused
    (``not_given``, naming the kind); nothing starts. The terms of use answer first."""
    _channels_aimed(call, call.body or {}, "hear")
    return _confirming(call, lambda: {"ear": _ear_open(call, call.app.ear.scan(_plain(call)))})


def _channels_aimed(call: Call, body: dict[str, Any], act: str | None = None) -> None:
    """A scan's channels (``freqs_mhz``) as the request aims them, each as wide as the scan
    hears it (``_channels_open``): one of a kind not given refuses it (``given.aimed``). Hear
    whoever talks (``act`` "hear") never listens on digital radio, whatever the token: the
    ear's own answer says so, for every token alike."""
    classes, region = _classes(call), call.app.radio.region()[0]
    width, freqs = _channel_hz(body), [float(f) * 1e6 for f in body.get("freqs_mhz") or []]
    for f in freqs:
        if act == "hear" and privacy_of(f, region, width) == "digital":
            continue
        given.aimed(classes, f, region, width, act)


def _channel_hz(body: dict[str, Any]) -> float:
    """How wide a scan hears each channel: its ``channel_khz``, else its mode's."""
    khz = body.get("channel_khz")
    if isinstance(khz, (int, float)) and khz > 0:
        return float(khz) * 1e3
    return DEFAULT_CHANNEL_HZ.get(body.get("mode") or "", DEFAULT_CHANNEL_HZ["nfm"])


@route(
    "DELETE",
    "/radio/ear/scan",
    name="stop_whoever_talks",
    scope="control",
    tag="radio",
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
    summary="Skip, or stop skipping, one channel of Hear whoever talks",
    body=obj(["mhz"], mhz=MHZ, on=b("true (the default) to skip it")),
    response=obj(["ear"], ear=EAR),
    example={"ear": None},
    refusals=("not_given",),
)
def _lockout(call: Call) -> Any:
    """A channel of a kind of radio this token isn't given is refused (``not_given``)."""
    body = call.body or {}
    given.aimed(_classes(call), _hz(body.get("mhz")), call.app.radio.region()[0])
    return {"ear": _ear_open(call, call.app.ear.lock_out(call.body))}


def _ear_open(call: Call, ear: dict[str, Any] | None) -> dict[str, Any] | None:
    """The ear as this request may be given it, which never lets it work out a frequency of a
    kind of radio it may not be given. On such a kind it is given only ``EAR_GIVEN`` (not
    where the ear is, which follows whoever talks in a scan, nor what it hears there), and of
    its scan nothing of who talks (``SCAN_TALKING``). On any kind, the receiver lent to it says
    where it is and where it was only as ``_loan_open`` allows, a scan's channels of such a kind
    say nothing of who talks there (``_channels_open``), and the nearest mark is null, as when
    no mark is near, where it is of such a kind."""
    if ear is None:
        return None
    classes = _classes(call)
    if classes is None:
        return ear
    region = call.app.radio.region()[0]
    out = dict(ear)
    barred = not kind_given(classes, ear.get("privacy"))
    if barred:
        out = {k: v for k, v in out.items() if k in EAR_GIVEN}
    if isinstance(out.get("loan"), dict):
        out["loan"] = _loan_open(call, out["loan"], ear.get("privacy") or "private")
    mark = out.get("nearest_mark")
    if isinstance(mark, dict) and not may_tell_where(classes, mark["freq_hz"], region):
        out["nearest_mark"] = None
    if isinstance(out.get("scan"), dict):
        out["scan"] = _channels_open(out["scan"], classes, region, talking=not barred)
    return out


def _channels_open(
    scan: dict[str, Any],
    classes: frozenset[str],
    region: str,
    *,
    talking: bool = True,
) -> dict[str, Any]:
    """A scan by the ear or by hand (radio/live.py ``Scan.to_dict``) as a request whose kinds
    of radio are ``classes`` may be given it: ``SCAN_GIVEN``, its channels of other kinds left
    out of ``freqs_mhz`` and ``locked_out_mhz``; and,
    with ``talking``, who talks (``SCAN_TALKING``) on its channels of those kinds only. Each
    channel is judged as wide as the scan hears it (``holding_mhz`` is null while it holds one
    of another kind)."""
    out = {k: v for k, v in scan.items() if k in SCAN_GIVEN}
    width = DEFAULT_CHANNEL_HZ.get(scan.get("mode") or "", DEFAULT_CHANNEL_HZ["nfm"])

    def given(mhz: Any) -> bool:
        return kind_given(classes, privacy_of(round(float(mhz) * 1e6), region, width))

    for key in ("freqs_mhz", "locked_out_mhz"):
        if isinstance(out.get(key), list):
            out[key] = [f for f in out[key] if given(f)]
    if not talking:
        return out
    for key in ("hits", "levels"):
        if isinstance(scan.get(key), dict):
            out[key] = {f: v for f, v in scan[key].items() if given(f)}
    holding = scan.get("holding_mhz")
    out["holding_mhz"] = holding if holding is not None and given(holding) else None
    return out


def _ear_away(call: Call) -> set[str]:
    """The receivers whose place now this request may not be given: the one Hear it plays on
    (``_ear_on``), lent to it or not, while it plays a kind of radio the request may not be
    given, or while the loan has it at such a kind (its window holds the ear's frequency)."""
    classes = _classes(call)
    if classes is None:
        return set()
    rid, heard, _ = _ear_on(call)
    if rid is None:
        return set()
    loan = (call.app.ear.view() or {}).get("loan")
    centre = _hz(loan.get("center_mhz")) if isinstance(loan, dict) else None
    if may_tell_where(classes, centre, call.app.radio.region()[0], heard):
        return set()
    return {rid}


def _loan_open(call: Call, loan: dict[str, Any], heard: str | None) -> dict[str, Any]:
    """A receiver's loan (to the ear or a look) as this request may be given it, its two
    places by one rule (``bandplan.may_tell_where``): where the loan has it now
    (``center_mhz``) by that centre's kind and the kind the ear hears there (``heard``; None
    for a look), which sits a fixed offset from it; where it was saved (``was_mhz``) by that
    centre's kind, as a saved centre is."""
    classes = _classes(call)
    if classes is None:
        return loan
    region, out = call.app.radio.region()[0], dict(loan)
    if not may_tell_where(classes, _hz(loan.get("center_mhz")), region, heard):
        out.pop("center_mhz", None)
    if not may_tell_where(classes, _hz(loan.get("was_mhz")), region):
        out.pop("was_mhz", None)
    return out


def _place_open(call: Call, receivers: list[dict[str, Any]], *where: str) -> list[dict[str, Any]]:
    """``receivers`` as a view lists them, as this request may be given them: of the one Hear it
    plays on where this request may not be told (``_ear_away``) not ``where``, the keys that
    say where it is now, nor, unless it is lent to Hear it, its saved place, which is then
    where it plays; of a loan, its places as ``_loan_open`` allows; and no place at a kind of
    radio it may not be given (``bandplan.may_tell_where``): neither a saved one
    (``center_mhz``, ``saved_span_mhz``), nor where a cover goes back to (``back_to_mhz``, by
    its own kind), nor where one takes in now (``span_mhz``)."""
    classes = _classes(call)
    if classes is None:
        return receivers
    away, region = _ear_away(call), call.app.radio.region()[0]
    ear_on, heard, _ = _ear_on(call)
    out = []
    for r in receivers:
        if r.get("id") in away:
            saved = () if call.app.ear.lends(str(r["id"])) else ("center_mhz", "saved_span_mhz")
            r = {k: v for k, v in r.items() if k not in (*where, *saved)}
        loan = r.get("loan")
        if isinstance(loan, dict):
            hears = heard if r.get("id") == ear_on and loan.get("for") == "ear" else None
            r = {**r, "loan": _loan_open(call, loan, hears)}
        if not may_tell_where(classes, _hz(r.get("center_mhz")), region):
            r = {k: v for k, v in r.items() if k not in ("center_mhz", "saved_span_mhz")}
        cover = r.get("covering")
        if isinstance(cover, dict) and not given.told_at(classes, cover.get("back_to_mhz"), region):
            r = {**r, "covering": {k: v for k, v in cover.items() if k != "back_to_mhz"}}
        span = r.get("span_mhz")
        if (
            isinstance(span, list)
            and len(span) == 2
            and not may_tell_where(classes, _hz(sum(span) / 2), region)
        ):
            r = {k: v for k, v in r.items() if k != "span_mhz"}
        out.append(r)
    return out


def _axis_open(call: Call, rid: str, view: dict[str, Any]) -> dict[str, Any]:
    """A spectrum line or a waterfall of receiver ``rid`` as this request may be given it: its
    power with no value where a bin reaches a kind not given, and in every bin where it takes in
    is left out (``given.picture_open``); where it takes in (``AXIS``) by the rule of the
    receiver's place in a view
    (``bandplan.may_tell_where``): the kind at its centre, and, while Hear it plays on it
    (``_ear_on``), the kind it plays, which its window holds."""
    classes = _classes(call)
    if classes is None:
        return view
    ear_on, heard, _ = _ear_on(call)
    region = call.app.radio.region()[0]
    told = may_tell_where(classes, view.get("center_hz"), region, heard if rid == ear_on else None)
    lo, hi = view.get("lo_hz"), view.get("hi_hz")
    centre, rate = view.get("center_hz"), view.get("sample_rate")
    if lo is None and isinstance(centre, (int, float)) and isinstance(rate, (int, float)):
        lo, hi = centre - rate / 2, centre + rate / 2  # a spectrum line: centred, rate wide
    view = given.picture_open(classes, lo, hi, view, told, region)
    return view if told else {k: v for k, v in view.items() if k not in AXIS}


def _moved_open(call: Call, moved: dict[str, Any], before: EarOn) -> dict[str, Any]:
    """A move's answer (``admin.move_receiver``: a move, its Undo, a kept loan's ``moved``, a
    station's receiver) as this request may be given it, each place by one rule
    (``bandplan.may_tell_where``): where the receiver is (``receiver``) by its centre's kind
    and, when it is the receiver Hear it played on before the act (``before``, as ``_ear_on``
    read it), lent to it or not, the kind Hear it played, which its window held; where it was
    (``undo``) by its centre's kind and, when that is where Hear it played (that receiver, not
    lent: its saved place), that kind too; where another receiver could go instead
    (``instead``) by its centre's kind. A lent receiver's saved place is where it was before
    the loan, which Hear it never played at."""
    classes = _classes(call)
    if classes is None:
        return moved
    region, out = call.app.radio.region()[0], dict(moved)
    r = out.get("receiver")
    ours = before.receiver is not None and isinstance(r, dict) and r.get("id") == before.receiver
    ears = before.kind if ours else None
    saved = None if before.lent else ears
    for key, also in (("receiver", ears), ("undo", saved), ("instead", None)):
        place = out.get(key)
        if isinstance(place, dict) and not may_tell_where(
            classes, _hz(place.get("center_mhz")), region, also
        ):
            out[key] = {k: v for k, v in place.items() if k != "center_mhz"}
    return out


def _hz(mhz: Any) -> int | None:
    """A centre given in MHz, in Hz as the band plan judges it (``bandplan.may_tell_where``);
    None when there is none."""
    return round(mhz * 1e6) if isinstance(mhz, (int, float)) else None


def _ear_on(call: Call) -> EarOn:
    """Where Hear it plays now (``Ear.on``). Read before an act that may keep its loan as the
    receiver's place, too (``_station_open``)."""
    return call.app.ear.on()


def _station_open(call: Call, out: Any, before: EarOn) -> Any:
    """A station's answer (made by tuning, added, started) as this request may be given it: where
    the receiver writing it is (``receiver``) as a move's answer says it (``_moved_open``), and
    a loan it kept (``loan_kept``) as keeping one is (``_kept_open``). ``before`` is where Hear
    it played before the act (``_ear_on``)."""
    classes = _classes(call)
    if classes is None or not isinstance(out, dict):
        return out
    if isinstance(out.get("loan_kept"), dict):
        out = {**out, "loan_kept": _kept_open(call, out["loan_kept"], before)}
    return _moved_open(call, out, before)


def _kept_open(call: Call, out: dict[str, Any], before: EarOn) -> dict[str, Any]:
    """A kept loan's answer (``Ear.keep``, ``keep_loan``) as this request may be given it. Its
    ``words`` are already so (``kinds``); ``moved`` is a move's answer (``_moved_open``), judged
    by where Hear it played before the act (``before``, ``_ear_on``)."""
    if out.get("ear") is not None:
        out = {**out, "ear": _ear_open(call, out["ear"])}
    if isinstance(out.get("moved"), dict):
        out = {**out, "moved": _moved_open(call, out["moved"], before)}
    return out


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
            enum=["station", "you"],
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
    offer=nullable(
        obj(
            ["language", "words"],
            description="once speech was heard there and it isn't one of your stations: what "
            "adding it offers, never done by itself",
            language=nullable(
                s("the language it sounds like, a guess to add it in; null: none, so ask which")
            ),
            words=s(
                "Sounds like French. Add it as a station in French?, or with no guess, "
                "Speech heard. Which language is spoken?"
            ),
        )
    ),
)


@route(
    "GET",
    "/radio/marks",
    name="list_marks",
    scope="control",
    tag="radio",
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
                hear_note=HEAR_NOTE,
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

    classes = _classes(call)
    view = handled_by(lambda app, m, q, b: api._marks(app, m, q, b, kinds=classes))(call)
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
    summary="Forget a mark (a ghost) until it is on the air again",
    response=obj(["dismissed"], dismissed=i()),
    example={"dismissed": 12},
    refusals=("not_found",),
    path_params={"id": MARK_PATH},
)
def _forget_mark(call: Call) -> Any:
    if not call.path["id"].isdigit() or len(call.path["id"]) > 15:
        raise Refused(404, "not_found", f"There is no mark {call.path['id']!r}.")
    return api._mark_forget(call.app, call.path, {}, None, kinds=_classes(call))


@route(
    "POST",
    "/radio/marks/{id}/ignore",
    name="ignore_mark",
    scope="control",
    tag="radio",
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
    summary="Take back ignoring a mark: it is called new again when it is",
    response=obj(["id", "ignored"], id=i(), ignored=b()),
    example={"id": 12, "ignored": False},
    refusals=("not_found",),
    path_params={"id": MARK_PATH},
)
def _unignore_mark(call: Call) -> Any:
    return _ignoring(call, False)


def _ignoring(call: Call, on: bool) -> Any:
    """A mark of a kind of radio this token may not be given is no mark to it: the same answer
    as for an id no mark has."""
    raw = call.path["id"]
    if not raw.isdigit() or len(raw) > 15:
        raise Refused(404, "not_found", f"There is no mark {raw!r}.")
    return api._ignoring(call.app, int(raw), on, _classes(call))


def _note_open(call: Call, note: dict[str, Any]) -> bool:
    classes = _classes(call)
    if classes is None:
        return True
    band = lookup(int(note["freq_hz"]), call.app.radio.region()[0])
    return kind_given(classes, band.privacy if band else None)


@route(
    "GET",
    "/radio/notes",
    name="list_notes",
    scope="control",
    tag="radio",
    summary="The names, notes and tags given to frequencies, lowest first",
    response=obj(["notes"], notes=arr(NOTE)),
    example={"notes": [NOTE_EXAMPLE]},
)
def _notes(call: Call) -> Any:
    """A frequency in a kind of radio this request may not be given is left out, and so is one
    at a find of such a kind: its name says where that radio is."""
    notes = sorted(call.app.radio.catalog.notes(kinds=_classes(call)).values(), key=_at)
    return {"notes": [x for x in notes if _note_open(call, x)]}


def _at(note: dict[str, Any]) -> int:
    return int(note["freq_hz"])


@route(
    "POST",
    "/radio/notes/{freq}",
    name="note_frequency",
    scope="control",
    tag="radio",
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
    refusals=("not_given",),
)
def _note(call: Call) -> Any:
    """A frequency of a kind of radio this token isn't given is refused (``not_given``), the
    same whether or not anything is noted there; nothing changes. Its kind is judged where the
    note is kept: on its band's raster (``on_raster``), as a watch's catches have it."""
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    region = call.app.radio.region()[0]
    given.aimed(_classes(call), on_raster(int(call.path["freq"]), region), region)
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
    return found.page(_open(call, found.of_app(call.app, kinds=_classes(call))), **q)


@route(
    "POST",
    "/radio/found",
    name="save_place",
    scope="control",
    tag="radio",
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
    refusals=("not_given",),
)
def _save_place(call: Call) -> Any:
    """A frequency of a kind of radio this token isn't given is refused (``not_given``), the
    same whether or not anything is there; nothing is saved."""
    return api._found_save(call.app, call.path, {}, call.body, kinds=_classes(call))


def _found_rows(call: Call, ids: list[int]) -> list[dict[str, Any]]:
    from wavescribe.radio import found

    rows = _open(call, found.of_app(call.app, kinds=_classes(call)))
    out = []
    for row_id in ids:
        try:
            out.append(found.find(rows, row_id))
        except KeyError:
            raise Refused(
                404,
                "not_found",
                f"Nothing was found or saved at {mhz_text(row_id / 1e6)} MHz.",
                places=f"GET {PREFIX}/radio/found",
            ) from None
    return out


@route(
    "DELETE",
    "/radio/found/{id}",
    name="forget_found",
    scope="control",
    tag="radio",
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
    gate="receiver",
    name="check_found",
    scope="control",
    tag="radio",
    summary="Look again at chosen places of Found, and only them",
    body=obj(
        ["ids"],
        ids=arr(i(), minItems=1, maxItems=200),
        receivers=nullable(
            arr(s(maxLength=80), minItems=1, description="left out or null: every free one")
        ),
    ),
    response=obj(["look"], look=LOOK),
    example={"look": None},
    refusals=(
        "not_found",
        "paused",
        "bad_receiver",
        "looking",
        *LOOK_CHOICE,
        "out_of_band",
        "set_aside",
        "no_receiver",
        *STARTS,
    ),
)
def _check_found(call: Call) -> Any:
    """A look with no sweep, over only the windows that hold those places, as
    ``GET /radio/look`` then shows it: each place answered in its ``walk.places``, whether it
    was seen there on this visit or not. Refused as a look around is, by the choice of groups
    kept too; ``not_found`` for an id not in Found. Its places come from Found, one per id, so
    they can't be given wrong (no ``bad_places``)."""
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
    summary="Give a frequency the scans found a name of your own (empty: none)",
    body=obj((), name=nullable(s(maxLength=80))),
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    path_params={"freq": HZ_PATH},
    refusals=("not_found", "not_given"),
)
def _name_heard(call: Call) -> Any:
    """A frequency of a kind of radio this token isn't given is refused (``not_given``), the
    same whether or not the scans found anything there; nothing changes. Of one it is given,
    what the scans found only of another kind is none (``not_found``)."""
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    return api._radio_name(call.app, call.path, {}, call.body or {}, kinds=_classes(call))


@route(
    "DELETE",
    "/radio/heard/{freq}",
    name="forget_heard",
    scope="control",
    tag="radio",
    summary="Forget one frequency the scans found (all of them: DELETE /radio/heard)",
    response=obj(["ok"], ok=b()),
    example={"ok": True},
    path_params={"freq": HZ_PATH},
    refusals=("not_given",),
)
def _forget_heard(call: Call) -> Any:
    """A frequency of a kind of radio this token isn't given is refused (``not_given``), the
    same whether or not the scans found anything there; nothing is forgotten."""
    if not call.path["freq"].isdigit():
        raise Refused(400, "bad_request", "the frequency is a whole number of Hz")
    return api._radio_forget(call.app, call.path, {}, None, kinds=_classes(call))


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
    """Only what this token may be given is forgotten: of the kinds of radio it is given."""
    return api._radio_forget(call.app, {"freq": None}, {}, None, kinds=_classes(call))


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
                enum=["tuned", "near", "off", "deaf", "unknown"],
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
    return handled_by(api._antenna_reach)(call)


@route(
    "POST",
    "/radio/antennas",
    name="add_antenna",
    scope="control",
    tag="radio",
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
    summary="Delete an antenna added on the page or here; the receivers it fed have none",
    response=obj(["unlinked"], unlinked=arr(s())),
    example={"unlinked": ["a"]},
    refusals=("not_found", "from_file"),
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
    summary="What is kept of one kind of radio (amateur, utility, private, digital): how "
    "long its text, its sound, whether it may leave this Mac",
    body=obj(
        (),
        additional=False,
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
        online=b(
            "never set here: whether a kind may go to a model online is its own call (own_switch)"
        ),
    ),
    response=obj(["policies"], policies=obj()),
    example={"policies": {}},
    refusals=("bad_request", "unconfirmed", "own_switch", "nothing_to_keep"),
    path_params={"cls": KIND_PATH},
)
def _policy(call: Call) -> Any:
    """A setting, so an admin token's own call, named in the audit line (``act=retention``). A
    shorter time takes effect within a minute. Broadcast radio is kept like any station. More
    than the default, or letting a kind leave, waits for its confirmation (``unconfirmed``, with
    the call that gives it): never confirmed by this call. Whether a kind of radio may go to a
    model online isn't set here (``own_switch``): it is ``set_online_class``. Broadcast radio
    has no rule of its own to set, ever, and a key other than these is none: 400
    ``bad_request``."""
    call.acts.append("retention")  # a refused one too: its status says it was refused
    if call.path["cls"] == "broadcast":
        raise Refused(
            400,
            "bad_request",
            "Broadcast radio is kept like any station, by how long text is kept: it has no "
            "rule of its own.",
        )
    _confirming(call, lambda: call.app.radio.set_policy(call.path["cls"], call.body or {}))
    return {"policies": call.app.radio.view()["policies"]}


@route(
    "DELETE",
    "/radio/policy",
    name="reset_policies",
    scope="admin",
    tag="radio",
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
    summary="Choose the region's band plan (null: from this Mac's locale)",
    body=obj(["region"], region=nullable(s("a region, as GET /radio lists them"))),
    response=obj(
        ["region"],
        region=s(),
        region_source=s(),
        finds_not_kept={"type": "integer"},
        says=nullable(s("what the change did to what was found")),
    ),
    example={
        "region": "cept",
        "region_source": "chosen",
        "finds_not_kept": 2,
        "says": "2 finds now count as private radio; where they were heard is no longer kept.",
    },
    refusals=("stopping",),
)
def _region(call: Call) -> Any:
    """A setting, an admin token's own call (``act=region``). A station the new region would
    put in a less strict kind keeps the one it has until that kind is confirmed: a region alone
    never loosens. A find whose place the new region puts in a stricter kind is that kind at
    once, and where that kind's finds aren't kept (private radio's, by default) where it was
    heard is no longer kept: ``finds_not_kept`` counts those places and ``says`` says so (null
    when there are none)."""
    call.acts.append("region")
    went = call.app.radio.set_region((call.body or {}).get("region") or None)
    view = call.app.radio.view()
    return {"region": view["region"], "region_source": view["region_source"], **went}


# -- set aside, check my setup, what happened -------------------------------------------------


@route(
    "POST",
    "/receivers/{id}/set-aside",
    name="set_aside",
    scope="control",
    tag="receivers",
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
    (a scan, a look, tuning, hearing, a move) is refused with code `set_aside`. The receiver is
    as ``GET /receivers/{id}`` gives it to this token: its row, one shape."""
    # true sets it aside (Wavescribe doesn't open it until it is taken back), false takes it back
    out = admin.set_aside(call.app, call.path["id"], (call.body or {}).get("on"))
    if isinstance(out, dict):
        out = {**out, "receiver": _receiver(call)}
    return out


@route(
    "POST",
    "/receivers/{id}/role",
    name="set_receiver_role",
    scope="control",
    tag="receivers",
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
        ["id", "role", "role_default", "role_when_default", "colour_order"],
        id=s(),
        role=s(enum=list(ROLES)),
        role_default=b(),
        role_when_default=s("the role null goes back to", enum=list(ROLES)),
        colour_order=arr(s()),
    ),
    example={
        "id": "b",
        "role": "look",
        "role_default": False,
        "role_when_default": "both",
        "colour_order": ["a", "b"],
    },
    refusals=("not_found", "bad_request"),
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
    refusals=("not_found", "bad_request"),
)
def _check(call: Call) -> Any:
    admin.known_receiver(call.app, call.path["id"])
    return api._check(call.app, call.path, {}, None, kinds=_classes(call))


@route(
    "POST",
    "/radio/receivers/{id}/check",
    gate="receiver",
    name="check_receiver",
    core=True,
    scope="control",
    tag="receivers",
    summary="Check a receiver's setup: its stations stop for a few seconds and start again",
    response=obj(["check"], check=obj()),
    example={"check": {"state": "running"}},
    refusals=("not_found", "paused", "looking", "scanning", "hearing", "live", *STARTS),
)
def _start_check(call: Call) -> Any:
    """What it measures is the receiver's own (noise, overload, whether it hears broadcast
    FM), nothing heard. The terms of use come first, as on every route that opens one."""
    admin.known_receiver(call.app, call.path["id"])
    return api._start_check(call.app, call.path, {}, None, kinds=_classes(call))


@route(
    "DELETE",
    "/radio/receivers/{id}/check",
    name="cancel_check",
    scope="control",
    tag="receivers",
    summary="Stop a receiver's check; its stations start again",
    response=obj(["check"], check=nullable(obj())),
    example={"check": None},
    refusals=("not_found",),
)
def _cancel_check(call: Call) -> Any:
    admin.known_receiver(call.app, call.path["id"])
    return api._cancel_check(call.app, call.path, {}, None, kinds=_classes(call))


# One thing that happened at one frequency (radio/history.py): the fields after privacy are
# there by its kind, and events of one kind at one place close together are one, counted.
EVENT = obj(
    ["kind", "t_start", "t_end", "count", "freq_hz", "band", "privacy"],
    kind=s("writing, seen, said, overload, gain_lowered, caught or alert"),
    t_start=n("from (seconds since 1970)"),
    t_end=n("to"),
    count=i("how many it stands for"),
    freq_hz=n(),
    band=nullable(s("the band's id; null outside every band")),
    privacy=nullable(s("the kind of radio there")),
    id=i("caught and alert: the catch's or the alert's id, where it is still one"),
    station=nullable(s("writing, caught and alert: the station's id")),
    receiver=nullable(s("writing, seen, overload and gain_lowered: the receiver's id")),
    listen_only=b("writing: listened to, nothing written"),
    shape=nullable(s("seen and said: wide, narrow or am")),
    clipped=nullable(n("overload: the worst share of samples clipped")),
    voice=nullable(b("caught: whether a voice was heard")),
    severity=s("alert: how serious"),
    gain_db=n("gain_lowered: the gain it stepped down to, in dB"),
    lo_hz=n("overload and gain_lowered: the receiver's window, from"),
    hi_hz=n("overload and gain_lowered: to"),
)
EVENTS_BAND = obj(
    ["band", "lo_hz", "hi_hz", "privacy", "counts", "events"],
    band=s("the band's id"),
    lo_hz=n(),
    hi_hz=n(),
    privacy=s("the band's kind of radio"),
    counts=obj(additional=i(), description="how many of each kind"),
    events=arr(EVENT),
)
TROUBLE = obj(
    ["kind", "t_start", "t_end", "receiver"],
    kind=s(enum=list(TROUBLES)),
    t_start=n(),
    t_end=n(),
    receiver=s("the receiver's id"),
)


@route(
    "GET",
    "/radio/events",
    name="radio_events",
    scope="control",
    tag="radio",
    summary="What happened on the radio, by band: found, caught, alerts, a receiver's "
    "trouble; the last hours, at most a week",
    params=(
        Param("hours", n(minimum=0), "this far back (1 by default; at most 168)"),
        Param("since", n(), "from this time (seconds since 1970)"),
        Param("until", n(), "to this time (now by default); at most a week after since"),
    ),
    response=obj(
        ["since", "until", "bucket_s", "bands", "receivers", "elsewhere"],
        since=n("from (seconds since 1970)"),
        until=n("to"),
        bucket_s=n("events of one kind at one place closer than this are one; 0: none merged"),
        bands=arr(EVENTS_BAND),
        receivers=arr(TROUBLE, description="a receiver's trouble"),
        elsewhere=arr(EVENT, description="outside every known band"),
        truncated=b("more happened than one answer lists: the newest are kept"),
        memory_only=arr(s(), description="the kinds of radio shown from this run only"),
    ),
    example={
        "since": 1764400000.0,
        "until": 1764403600.0,
        "bucket_s": 0.0,
        "bands": [],
        "receivers": [],
        "elsewhere": [],
    },
    refusals=("bad_request",),
)
def _radio_events(call: Call) -> Any:
    """As far as this token may be given it: an event of a kind of radio that stays on this
    machine is left out by its own kind, wherever it falls, so no band is listed for it: a band
    watch on utility radio can catch private radio inside its band (radio/history.py). A range
    out of its bounds (``since`` not before ``until``, ``hours`` not above 0 or over a week, a
    span over a week) is never right: a parameter out of its bounds (400 ``bad_request``)."""
    raw = {k: str(v) for k, v in call.query.items()}
    try:
        return api._events(call.app, {}, raw, None, kinds=_classes(call))
    except ChangeError as e:  # only the range's bounds: radio/history.py refuses nothing
        raise Refused(400, "bad_request", str(e)) from None
