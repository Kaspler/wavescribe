# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: summaries (digests) of what was said, made by the local model as the page's are
(``web/digest.py``, ``wavescribe/digest``): what some stations said over a while, or what one is
on about now; cancelling one being made; those kept; and reading one aloud, here.

A digest spends the model as a question does, so it passes the same gate: from another machine
only with ``serve --allow-remote-ask``, and a token's questions and digests share its allowance.
Reading aloud uses this machine's speakers: a control, from this machine only."""

from __future__ import annotations

from typing import Any

from wavescribe import refusal
from wavescribe.digest import TIMEOUT_S as DIGEST_TIMEOUT_S
from wavescribe.store import DIGESTS_KEPT
from wavescribe.web.v1.heard import ASK_BURST, ASK_RATE, UNTRUSTED
from wavescribe.web.v1.table import (
    Call,
    Param,
    Refused,
    arr,
    b,
    i,
    limited,
    n,
    nullable,
    obj,
    route,
    s,
)

REQUEST_ID = {"type": "string", "pattern": "^[A-Za-z0-9_-]{8,64}$"}
AI_GENERATED = b(
    "true when an AI model wrote it (`model` names it); false when the model wasn't "
    "asked and the words are Wavescribe's own"
)
PAST_ID = {"type": "string", "pattern": "^[0-9]{1,18}$"}
DIGEST = obj(
    ["id", "untrusted"],
    description="the summary, as the page shows it (its fields can change with the page)",
    kind=s(),
    id={"type": ["string", "integer"], "description": "a digest's request id; a kept one's number"},
    language=s(),
    stations=arr(s()),
    ai_generated=AI_GENERATED,
    model=nullable(s("the model that wrote it")),
    alerts=arr(
        obj(),
        description="the alerts raised in its window, in one read by its number "
        "(GET /digests/{id}), each as GET /alerts gives it to this token; one this token "
        "isn't given is left out, never a null in its place",
    ),
    untrusted=UNTRUSTED,
)
DIGEST_EXAMPLE = {
    "id": "2b9f0c1e-digest",
    "kind": "digest",
    "language": "en",
    "stations": ["news"],
    "text": "Roadworks on the ring road [1].",
    "ai_generated": True,
    "model": "qwen3.5-9b",
    "untrusted": True,
}
HERE_ONLY = "only the Wavescribe machine itself reads aloud: its speakers are in that room"


def _gate(call: Call) -> None:
    """The gate a question passes (``heard._ask``): from elsewhere only when allowed, the model
    set up, and the token's allowance of questions."""
    from wavescribe.web.digest import digest_fields, unavailable
    from wavescribe.web.server import REMOTE_ASK_OFF
    from wavescribe.web.v1.table import _limiter

    if not call.here and not getattr(call.h.server, "remote_ask", False):
        raise Refused(403, "remote_ask_off", REMOTE_ASK_OFF)
    reason = unavailable(call.hub)
    if reason:
        raise Refused(409, str(digest_fields(reason)["digest_code"]), reason)
    assert call.token is not None
    wait = _limiter(call.h).take(call.token["id"], "ask", rate=ASK_RATE, burst=ASK_BURST)
    if wait:
        raise limited(wait, "questions and digests")


def _speaking(call: Call) -> None:
    call.needs("control", "reading aloud")
    if not call.here:
        raise Refused(403, "here_only", HERE_ONLY)


@route(
    "POST",
    "/digest",
    name="make_digest",
    wait_s=DIGEST_TIMEOUT_S,
    gate="assistant",
    core=True,
    scope="read",
    tag="digests",
    summary="Summarise what stations said over a while (kind digest) or now (kind now)",
    body=obj(
        (),
        additional=False,
        kind=s(enum=["digest", "now"]),
        stations=arr(s(), maxItems=20, description="by default those heard then"),
        minutes=n(minimum=1),
        since=n("seconds since 1970"),
        until=n("seconds since 1970; by default now"),
        language=s("BCP-47: what to write it in"),
        id=s(
            "your own id for it, to cancel it while it is made",
            **{k: v for k, v in REQUEST_ID.items() if k != "type"},
        ),
        speak=b("also read it aloud here (control, this machine only)"),
    ),
    response=DIGEST,
    example=DIGEST_EXAMPLE,
    refusals=(
        "no_store",
        "no_llm",
        "no_model",
        "not_set_up",
        "remote_ask_off",
        "bad_request",
        "bad_window",
        "bad_until",
        "bad_id",
        "id_in_use",
        "no_language",
        "cancelled",
        "busy",
        "failed",
        "slow_down",
        "here_only",
        "scope",
    ),
)
def _digest(call: Call) -> Any:
    """It waits for the model, a few minutes at most while live translation goes first; a
    digest not made in time, or finding the line full, is 503 `busy` with `retry_after_s`.
    From another machine it covers only what may leave this one, a few hours at most."""
    from wavescribe.digest import Busy, Cancelled, Failed, NoModel, RequestError, Unavailable
    from wavescribe.web.digest import NO_SPEECH

    body = dict(call.body or {})
    speak = bool(body.pop("speak", False))
    if speak:
        _speaking(call)
    _gate(call)
    hub = call.hub
    exports = call.exports()
    rid: dict[str, Any] = {}
    try:
        request = hub.digester.request(body, exports, remote=not call.here)
        rid = {"id": request.id}
        digest = hub.digester.run(request, exports)
    except RequestError as e:  # its own code where a program tells it apart, else bad_request
        fields = {**refusal.fields(e), **rid}
        raise Refused(400, fields.pop("code", "bad_request"), str(e), **fields) from None
    except NoModel as e:  # there is one, but it couldn't be loaded: why, in plain words
        raise Refused(409, "no_model", str(e), **rid) from None
    except Unavailable as e:
        raise Refused(409, "no_llm", str(e), **rid) from None
    except Cancelled as e:
        raise Refused(409, "cancelled", str(e), **rid) from None
    except Busy as e:
        after = max(1, round(e.retry_after_s))
        extra: dict[str, Any] = {"retry_after_s": after, **rid}
        if e.waited_s is not None:
            extra.update(waited_s=round(e.waited_s, 1), busy_with=e.busy_with)
        raise Refused(503, "busy", str(e), headers={"Retry-After": str(after)}, **extra) from None
    except Failed as e:
        raise Refused(500, "failed", str(e), **rid) from None
    out = {**digest.payload(), "untrusted": True}
    if speak:
        none = {"started": False, "error": NO_SPEECH, "code": "no_speech"}
        out["speech"] = hub.speaker.start(digest) if hub.speaker is not None else none
    return out


@route(
    "POST",
    "/digest/{id}/cancel",
    name="cancel_digest",
    scope="read",
    tag="digests",
    path_params={"id": REQUEST_ID},
    summary="Cancel a digest being made, by your id for it",
    response=obj(["id", "cancelled"], id=s(), cancelled=b()),
    example={"id": "2b9f0c1e-digest", "cancelled": True},
    refusals=("finished", "not_found"),
)
def _cancel(call: Call) -> Any:
    """Another machine cancels only what other machines asked for."""
    from wavescribe.web.digest import FINISHED, MISSING_MAKING, NOT_MADE

    rid = call.path["id"]
    digester = call.hub.digester
    state = digester.cancel(rid, here=call.here) if digester is not None else None
    if state == "cancelled":
        return {"id": rid, "cancelled": True}
    if state == "finished":
        raise Refused(409, "finished", FINISHED, id=rid)
    raise Refused(404, "not_found", NOT_MADE, id=rid, missing=MISSING_MAKING)


@route(
    "GET",
    "/digests",
    name="list_digests",
    gate="send",
    core=True,
    scope="read",
    tag="digests",
    summary="The summaries kept, made on request or on a schedule, newest first",
    params=(
        Param("limit", i(minimum=1, maximum=200), "at most this many (20)"),
        Param("before_id", i(minimum=1), "older than this one"),
    ),
    response=obj(
        ["digests", "untrusted"],
        digests=arr(obj(ai_generated=AI_GENERATED, model=nullable(s("the model that wrote it")))),
        untrusted=UNTRUSTED,
    ),
    example={"digests": [], "untrusted": True},
)
def _past(call: Call) -> Any:
    from wavescribe.web.digest import PAST_LIMIT

    store = call.hub.store
    if store is None:
        return {"digests": [], "untrusted": True}
    limit = min(call.query.get("limit") or PAST_LIMIT, DIGESTS_KEPT)
    found = store.digests(
        limit=limit, before_id=call.query.get("before_id"), exports=call.exports()
    )
    return {"digests": found, "untrusted": True}


@route(
    "GET",
    "/digests/{id}",
    name="get_digest",
    gate="send",
    scope="read",
    tag="digests",
    path_params={"id": PAST_ID},
    summary="One summary kept, by its number",
    response=DIGEST,
    example=DIGEST_EXAMPLE,
    refusals=("not_found",),
)
def _past_one(call: Call) -> Any:
    from wavescribe.web.digest import MISSING_SUMMARY, NO_PAST

    store = call.hub.store
    exports = call.exports()
    found = store.digest(int(call.path["id"]), exports=exports) if store is not None else None
    if found is None:
        raise Refused(404, "not_found", NO_PAST, missing=MISSING_SUMMARY)
    if exports is not None:  # an alert that stays here is left out, not left as a null
        alerts = (exports.alert(a) for a in found.get("alerts") or [])
        found["alerts"] = [a for a in alerts if a is not None]
    return {**found, "untrusted": True}


@route(
    "POST",
    "/digest/speak",
    name="speak_digest",
    scope="control",
    tag="digests",
    summary="Read aloud here a digest already made, by its id (this machine only)",
    body=obj(["id"], additional=False, id=s(minLength=1, maxLength=64)),
    response=obj(["id", "speech"], id=s(), speech=obj()),
    example={"id": "2b9f0c1e-digest", "speech": {"started": True}},
    refusals=("not_found", "no_speech", "here_only"),
)
def _speak(call: Call) -> Any:
    from wavescribe.web.digest import MISSING_KEPT, NO_SPEECH, NOT_KEPT

    _speaking(call)
    hub = call.hub
    rid = call.body["id"]
    digest = hub.digester.kept(rid) if hub.digester is not None else None
    if digest is None or not _heard_by(digest, call.exports()):
        raise Refused(404, "not_found", NOT_KEPT, id=rid, missing=MISSING_KEPT)
    if hub.speaker is None:
        raise Refused(409, "no_speech", NO_SPEECH, id=rid)
    speech: dict[str, Any] = hub.speaker.start(digest)
    if not speech.get("started"):
        raise Refused(409, str(speech.get("code") or "no_speech"), str(speech.get("error")), id=rid)
    return {"id": rid, "speech": speech}


def _heard_by(digest: Any, exports: Any) -> bool:
    """Whether the digest read aloud may be given to whoever ``exports`` stands for (None:
    everything kept): every station whose name or words it carries and every class they were
    heard under, as ``GET /digests/{id}`` judges the copy kept in the store."""
    if exports is None:
        return True
    stations, classes = digest.carries()
    return exports.quotes({"stations": stations, "privacy": sorted(classes)})


@route(
    "POST",
    "/digest/speech/stop",
    name="stop_digest_speech",
    scope="control",
    tag="digests",
    summary="Stop reading a digest aloud (this machine only)",
    response=obj(["stopped"], stopped=b()),
    example={"stopped": True},
    refusals=("here_only",),
)
def _stop_speech(call: Call) -> Any:
    _speaking(call)
    speaker = call.hub.speaker
    return {"stopped": speaker.stop() if speaker is not None else False}
