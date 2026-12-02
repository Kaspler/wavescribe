# SPDX-License-Identifier: Apache-2.0
"""``/api/v1/radio/hand``: Radio's hand tuner, as the page uses it (radio/live.py): tune a
receiver to a frequency by hand, scan channels on it and skip some, and add what it is tuned to
as a station. Its sound is the page's to play; no route here plays it.

As on the page, a receiver tuned by hand is let go (its stations start again) about a minute
after nobody asks how it stands and nobody listens. A kind of radio not confirmed for listening
is refused with the call that confirms it, never confirmed here as a side effect.
"""

from __future__ import annotations

from typing import Any

from wavescribe.radio.bandplan import kind_given, may_tell_where
from wavescribe.web.v1 import given
from wavescribe.web.v1.core import LOAN_KEPT, WRITER
from wavescribe.web.v1.radio import (
    LEVELS,
    MHZ,
    _channels_aimed,
    _channels_open,
    _classes,
    _confirming,
    _ear_away,
    _ear_on,
    _hz,
    _plain,
    _station_open,
)
from wavescribe.web.v1.table import (
    PREFIX,
    STARTS,
    Call,
    Param,
    Refused,
    arr,
    b,
    n,
    nullable,
    obj,
    route,
    s,
)

HAND = obj(
    ["id", "open"],
    description="a receiver as the hand tuner has it: open, where it is "
    "tuned (mhz, mode, its kind of radio as privacy, its band), its signal, the scan on it, and "
    "what it stopped (paused)",
    spectrum=nullable(
        obj(
            description="its power from start_hz to stop_hz (db), and the floor (noise_db). "
            "Where a slot reaches a kind of radio this token may not be given, its level is "
            "null, and the floor is left out; where the receiver's window is left out, so is "
            "where the picture reaches (start_hz, stop_hz), and no level has a value",
            db=LEVELS,
        )
    ),
)
HAND_EXAMPLE = {
    "id": "a",
    "device": "a",
    "open": True,
    "center_mhz": 145.2,
    "mhz": 145.5,
    "mode": "nfm",
    "privacy": "amateur",
    "scan": None,
    "paused": [],
}
TUNE = obj(
    ["mhz"],
    mhz=MHZ,
    mode=s("wfm, nfm or am (the band's own by default)"),
    squelch_db=n("the level below which it stays quiet, in dB"),
    channel_khz=n(),
    gain_db=n("the receiver's gain, above 0 dB"),
    pause=b("yes to stopping its stations when the frequency is outside what it hears now"),
)
SCAN = obj(
    ["freqs_mhz"],
    freqs_mhz=arr(MHZ, minItems=1, maxItems=200),
    mode=s("nfm or am"),
    channel_khz=n(),
    threshold_db=n(),
    hold_s=n(minimum=0),
)
ACTIVE = ("signal_db", "squelch_open", "rds", "spectrum")  # what says something is on the air
WHERE = ("mhz", "center_mhz", "span_mhz")  # where it is tuned, and its window around it
PLACED = ("start_hz", "stop_hz")  # where its picture reaches
REFUSES = (
    "not_found",
    "paused",
    "set_aside",
    "scanning",
    "looking",
    "closed",
    "band",
    "bad_frequency",
    "out_of_band",
    "bad_mode",
    "bad_channel",
    "not_given",
)


def _hand_open(call: Call, state: dict[str, Any]) -> dict[str, Any]:
    """The receiver as this request may be given it, which never lets it work out a frequency
    of a kind of radio it may not be given (one tuned there by another token, or by the page).
    Tuned to such a kind: what says something is on the air there, who talks in its scan and
    where it is (``WHERE``) are left out. On any kind: a scan's channels of such a kind
    (``_channels_open``), and where it is when that lies inside such a kind's band or Hear it
    plays on it on such a kind; its picture's power where it reaches such a kind, and all of
    it with where the picture reaches when where it is is left out."""
    classes = _classes(call)
    if classes is None:
        return state
    rid, scan = str(state.get("id") or ""), state.get("scan")
    region = call.app.radio.region()[0]
    out = dict(state)
    barred = bool(out.get("open")) and not kind_given(classes, out.get("privacy"))
    if barred:
        out = {k: v for k, v in out.items() if k not in ACTIVE and k not in WHERE}
    if isinstance(scan, dict):
        out["scan"] = _channels_open(scan, classes, region, talking=not barred)
    away = rid in _ear_away(call) or not may_tell_where(
        classes, _hz(state.get("center_mhz")), region
    )
    if away:
        out = {k: v for k, v in out.items() if k not in ("center_mhz", "span_mhz")}
    sp = out.get("spectrum")
    if isinstance(sp, dict):  # its power, by the rule of every picture (``given.picture_open``)
        placed = not away
        sp = given.picture_open(classes, sp.get("start_hz"), sp.get("stop_hz"), sp, placed, region)
        out["spectrum"] = sp if placed else {k: v for k, v in sp.items() if k not in PLACED}
    return out


def _receiver(call: Call) -> str:
    rid = call.path["id"]
    if not any(d.id == rid for d in call.app.config.devices):
        raise Refused(404, "not_found", f"no receiver {rid!r}: GET {PREFIX}/receivers lists them")
    return rid


def _opens() -> None:
    """Opening a receiver waits for the terms of use, as on the page."""
    from wavescribe.web import api

    api._opens_a_receiver()


@route(
    "GET",
    "/radio/hand",
    name="list_hand_tuned",
    scope="control",
    tag="radio",
    covers=("GET /live",),
    summary="Each receiver as Radio's hand tuner has it",
    response=obj(["receivers"], receivers=arr(HAND)),
    example={"receivers": [HAND_EXAMPLE]},
)
def _all(call: Call) -> Any:
    live = call.app.live
    return {
        "receivers": [
            _hand_open(call, live.state(d.id, kinds=_classes(call)))
            for d in call.app.config.devices
        ]
    }


@route(
    "GET",
    "/radio/hand/{id}",
    name="get_hand_tuned",
    scope="control",
    tag="radio",
    covers=("GET /live/{id}",),
    summary="How a receiver tuned by hand stands, with its spectrum; asking keeps it tuned",
    params=(
        Param("lo", n(), "the spectrum from this frequency, in MHz"),
        Param("hi", n(), "the spectrum to this frequency, in MHz"),
    ),
    response=HAND,
    example=HAND_EXAMPLE,
    refusals=("not_found",),
)
def _get(call: Call) -> Any:
    """Nobody asking for about a minute, and nobody listening, lets the receiver go: its
    stations start again."""
    rid = _receiver(call)
    q = call.query
    return _hand_open(
        call,
        call.app.live.state(
            rid, lo_mhz=q.get("lo"), hi_mhz=q.get("hi"), watch=True, kinds=_classes(call)
        ),
    )


@route(
    "POST",
    "/radio/hand/{id}",
    name="tune_by_hand",
    scope="control",
    tag="radio",
    covers=("POST /live/{id}",),
    summary="Tune a receiver to a frequency by hand; a frequency outside what it hears now "
    "moves it, stopping its stations",
    body=TUNE,
    response=HAND,
    example=HAND_EXAMPLE,
    refusals=("acknowledge", *REFUSES, *STARTS),
)
def _tune(call: Call) -> Any:
    """Nothing tuned by hand is written down or kept. Digital radio asks nothing: it is never
    decoded, and an analogue mode makes only noise of it. A frequency of a kind of radio this
    token isn't given is refused (``not_given``); nothing is tuned."""
    rid = _receiver(call)
    given.channel_aimed(_classes(call), call.body or {}, call.app.radio.region()[0])
    _opens()
    return _hand_open(
        call, _confirming(call, lambda: call.app.live.tune(rid, _plain(call), kinds=_classes(call)))
    )


@route(
    "DELETE",
    "/radio/hand/{id}",
    name="stop_tuning_by_hand",
    scope="control",
    tag="radio",
    covers=("DELETE /live/{id}",),
    summary="Let a receiver tuned by hand go: what it stopped starts again",
    response=HAND,
    example={"id": "a", "open": False},
    refusals=("not_found",),
)
def _close(call: Call) -> Any:
    rid = _receiver(call)
    call.app.live.close(rid)
    return _hand_open(call, call.app.live.state(rid, kinds=_classes(call)))


@route(
    "POST",
    "/radio/hand/{id}/scan",
    name="scan_by_hand",
    scope="control",
    tag="radio",
    covers=("POST /live/{id}/scan",),
    summary="Scan channels in what a receiver tuned by hand hears, stopping where someone talks",
    body=SCAN,
    response=HAND,
    example=HAND_EXAMPLE,
    refusals=("acknowledge", *REFUSES, *STARTS),
)
def _scan(call: Call) -> Any:
    """Channels outside what the receiver hears now are left out (the scan's ``skipped``
    counts them); one on the receiver's own spurs starts skipped. A list holding a channel of a
    kind of radio this token isn't given is refused (``not_given``, naming the kind); nothing
    starts."""
    rid = _receiver(call)
    _channels_aimed(call, call.body or {})
    _opens()
    live = call.app.live
    return _hand_open(call, _confirming(call, lambda: live.start_scan(rid, _plain(call))))


@route(
    "DELETE",
    "/radio/hand/{id}/scan",
    name="stop_scan_by_hand",
    scope="control",
    tag="radio",
    covers=("DELETE /live/{id}/scan",),
    summary="End the scan; the receiver stays on the channel it is on",
    response=HAND,
    example=HAND_EXAMPLE,
    refusals=("not_found",),
)
def _scan_stop(call: Call) -> Any:
    rid = _receiver(call)
    return _hand_open(call, call.app.live.stop_scan(rid))


@route(
    "POST",
    "/radio/hand/{id}/lockout",
    name="skip_hand_channel",
    scope="control",
    tag="radio",
    covers=("POST /live/{id}/lockout",),
    summary="Skip, or stop skipping, a channel of the scan by hand",
    body=obj(["mhz"], mhz=MHZ, on=b("true (the default) to skip it")),
    response=HAND,
    example=HAND_EXAMPLE,
    refusals=("not_found", "closed", "not_given"),
)
def _lockout(call: Call) -> Any:
    """A channel of a kind of radio this token isn't given is refused (``not_given``)."""
    rid = _receiver(call)
    body = call.body or {}
    given.aimed(_classes(call), _hz(body.get("mhz")), call.app.radio.region()[0])
    return _hand_open(call, call.app.live.lock_out(rid, body["mhz"], bool(body.get("on", True))))


@route(
    "POST",
    "/radio/hand/{id}/station",
    name="add_tuned_station",
    scope="control",
    tag="radio",
    covers=("POST /live/{id}/station",),
    summary="Add what a receiver is tuned to by hand as one of your stations",
    body=obj(
        name=s(),
        language=s("BCP-47, or auto"),
        languages=arr(s(), description="with language auto: those it may be"),
        translate_to=arr(s()),
        does=s(enum=["listen", "transcribe", "translate"]),
        retune=b("yes to moving its receiver, when the answer asked (code retune)"),
    ),
    response=obj(["receiver"], receiver=WRITER, loan_kept=LOAN_KEPT),
    example={
        "id": "valley",
        "name": "Valley",
        "running": True,
        "waiting_why": None,
        "receiver": {"id": "a", "center_mhz": 145.2, "moved": False},
        "loan_kept": None,
    },
    refusals=(
        "acknowledge",
        "retune",
        "not_found",
        "closed",
        "language",
        "not_given",
        "stopping",
        *STARTS,
    ),
)
def _station(call: Call) -> Any:
    """The receiver is let go once the station is made. The kind of radio it is tuned to must
    still be confirmed for listening: adding it never confirms it. The answer is the station
    as ``POST /radio/tune`` gives it, by the same rule for where its receiver is and for the
    words of a loan it keeps."""
    from wavescribe.radio import confirmations

    rid = _receiver(call)
    state = call.app.live.state(rid)
    kind = str(state.get("privacy") or "private")
    if state.get("open"):  # what it is tuned to: a station of a kind not given is never made
        given.aimed_kind(_classes(call), state.get("privacy"))
    before = _ear_on(call)  # before the station keeps the ear's loan

    def add() -> Any:
        if state.get("open") and not confirmations.confirmed(kind, "listen"):
            raise confirmations.Unconfirmed(kind, "listen", code="acknowledge")
        return call.app.live.make_station(rid, _plain(call), kinds=_classes(call))

    return _station_open(call, _confirming(call, add), before)
