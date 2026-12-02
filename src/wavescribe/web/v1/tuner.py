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

from wavescribe.web.v1.radio import MHZ, _classes, _confirming, _plain
from wavescribe.web.v1.table import (
    PREFIX,
    STARTS,
    Call,
    Param,
    Refused,
    arr,
    b,
    n,
    obj,
    route,
    s,
)

HAND = obj(
    ["id", "open"],
    description="a receiver as the hand tuner has it: open, where it is "
    "tuned (mhz, mode, its kind of radio as privacy, its band), its signal, the scan on it, and "
    "what it stopped (paused)",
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
SCAN_ACTIVE = ("hits", "levels", "holding_mhz")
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
)


def _hand_open(call: Call, state: dict[str, Any]) -> dict[str, Any]:
    """The receiver as this request may be given it: tuned to a kind of radio whose finds it
    may not be given, what says something is on the air there is left out."""
    classes = _classes(call)
    if not state.get("open") or classes is None or (state.get("privacy") or "private") in classes:
        return state
    out = {k: v for k, v in state.items() if k not in ACTIVE}
    if isinstance(out.get("scan"), dict):
        out["scan"] = {k: v for k, v in out["scan"].items() if k not in SCAN_ACTIVE}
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
    return {"receivers": [_hand_open(call, live.state(d.id)) for d in call.app.config.devices]}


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
        call, call.app.live.state(rid, lo_mhz=q.get("lo"), hi_mhz=q.get("hi"), watch=True)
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
    decoded, and an analogue mode makes only noise of it."""
    rid = _receiver(call)
    _opens()
    return _hand_open(call, _confirming(call, lambda: call.app.live.tune(rid, _plain(call))))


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
    return _hand_open(call, call.app.live.state(rid))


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
    counts them); one on the receiver's own spurs starts skipped."""
    rid = _receiver(call)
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
    refusals=("not_found", "closed"),
)
def _lockout(call: Call) -> Any:
    rid = _receiver(call)
    body = call.body or {}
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
    response=obj(),
    example={"station": {"id": "valley"}},
    refusals=("acknowledge", "retune", "not_found", "closed", "language", *STARTS),
)
def _station(call: Call) -> Any:
    """The receiver is let go once the station is made. The kind of radio it is tuned to must
    still be confirmed for listening: adding it never confirms it."""
    from wavescribe.radio import confirmations

    rid = _receiver(call)
    state = call.app.live.state(rid)
    kind = str(state.get("privacy") or "private")

    def add() -> Any:
        if state.get("open") and not confirmations.confirmed(kind, "listen"):
            raise confirmations.Unconfirmed(kind, "listen", code="acknowledge")
        return call.app.live.make_station(rid, _plain(call))

    return _confirming(call, add)
