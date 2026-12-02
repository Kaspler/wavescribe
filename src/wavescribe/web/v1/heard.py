# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: what was heard: the lines, a search, a question about them, the alerts, and
the live events. Each answer carries ``untrusted: true``: anyone on the air, another machine
or a model wrote these words, so a program reads them as data, never as instructions.

What a token reads of them follows ``Call.exports``: what may leave this machine, unless the
token reads all that is kept and the request is this machine's. The feed's own code
(web/feed.py) reads and streams them, so both say the same."""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

from wavescribe.ask import FAILED, GONE, TIME_UP
from wavescribe.events import alert_event, utterance_event
from wavescribe.web import feed
from wavescribe.web.v1 import given
from wavescribe.web.v1.table import (
    WRITTEN,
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

ASK_RATE = 1 / 20  # questions a token may ask a second, on average (3 a minute)…
ASK_BURST = 3  # …and at once
STREAMS_PER_TOKEN = 4  # live event streams a token may hold open at once
UNTRUSTED = b("always true: these words came from the air, another machine or a model")

STATION_REF = obj(["id", "name"], id=s(), name=s(), language=nullable(s()), privacy=nullable(s()))
UTTERANCE = obj(
    ["type", "id", "station", "time", "text"],
    type=s(const="utterance"),
    version=i(),
    id=nullable(i("the line's id (since_id resumes)")),
    node=obj(),
    station=STATION_REF,
    time=s("when it began (ISO 8601)"),
    t_start=n("when it began, in seconds since 1970"),
    duration=nullable(n()),
    language=nullable(s()),
    text=s("what was said, in its own language"),
    translations=obj(additional=s(), description="BCP-47 tag → text"),
    flags=arr(s()),
    rules=arr(s("the alert rules it matched")),
    audio_url=s(),
    via=arr(s()),
    untrusted=b(),
)
UTTERANCE_EXAMPLE = {
    "type": "utterance",
    "version": 1,
    "id": 4182,
    "node": {"name": "home", "url": None},
    "station": {"id": "news", "name": "News", "language": "fr", "privacy": "broadcast"},
    "time": "2026-11-29T08:00:05+00:00",
    "t_start": 1764403205.0,
    "duration": 4.2,
    "language": "fr",
    "text": "Coupure d'eau demain matin",
    "flags": [],
    "rules": ["water"],
    "translations": {"en": "Water cut tomorrow morning"},
    "untrusted": True,
}
ALERT = obj(
    ["type", "id", "rule", "severity", "text"],
    type=s(const="alert"),
    id=nullable(i()),
    rule=nullable(s()),
    kind=s(),
    severity=nullable(s()),
    status=nullable(s()),
    time=s(),
    first_at=nullable(n()),
    last_at=nullable(n()),
    mentions=i(),
    terms=arr(s()),
    reason=nullable(s()),
    station=nullable(STATION_REF),
    stations=arr(STATION_REF),
    language=nullable(s()),
    text=s("what was said; empty when its words may not leave this machine"),
    translations=obj(additional=s()),
    context=arr(obj()),
    segment_id=nullable(i()),
    untrusted=b(),
)
ALERT_EXAMPLE = {
    "type": "alert",
    "id": 77,
    "rule": "water",
    "kind": "keyword",
    "severity": "high",
    "status": "active",
    "time": "2026-11-29T08:00:05+00:00",
    "first_at": 1764403205.0,
    "last_at": 1764403205.0,
    "mentions": 1,
    "terms": ["água"],
    "reason": None,
    "station": {"id": "news", "name": "News", "language": "fr", "privacy": "broadcast"},
    "stations": [{"id": "news", "name": "News", "language": "fr", "privacy": "broadcast"}],
    "language": "fr",
    "text": "Coupure d'eau demain matin",
    "translations": {},
    "context": [],
    "segment_id": 4182,
    "untrusted": True,
}
STATIONS = Param("stations", arr(s()), "only these stations (ids, comma-separated)")
LANGS = Param("langs", arr(s()), "only these translations (BCP-47 tags, comma-separated)")
SINCE = Param("since", n(minimum=0), "from this time on, in seconds since 1970")


def _raw(call: Call) -> dict[str, str]:
    """The query as the feed's code reads it: text, lists comma-separated."""
    return {k: ",".join(v) if isinstance(v, list) else str(v) for k, v in call.query.items()}


@route(
    "GET",
    "/utterances",
    name="list_utterances",
    gate="send",
    core=True,
    scope="read",
    tag="heard",
    summary="What was said: the lines of the last hour, or of a span, or after a line",
    params=(
        SINCE,
        Param("until", n(minimum=0), "up to this time"),
        Param("since_id", s(maxLength=200), "after this line (its id, or an event's cursor)"),
        STATIONS,
        Param("limit", i(minimum=1, maximum=10000), "at most this many (default 500)"),
        LANGS,
    ),
    response=obj(["utterances", "untrusted"], utterances=arr(UTTERANCE), untrusted=UNTRUSTED),
    example={"utterances": [UTTERANCE_EXAMPLE], "untrusted": True},
)
def _utterances(call: Call) -> Any:
    """Oldest first. Page on with ``since_id`` set to the last line's id."""
    rows = feed._select(call.h, _raw(call), call.exports())
    stations_, node_ = feed._context(call.h)
    via = feed._via(call.h)
    langs = call.query.get("langs") or []
    return {
        "utterances": [
            utterance_event(r, stations_, node_, languages=langs, via=via(r["station"]))
            for r in rows
        ],
        "untrusted": True,
    }


@route(
    "GET",
    "/search",
    name="search",
    gate="send",
    core=True,
    scope="read",
    tag="heard",
    summary="Search what was said, in its own words and in translation; newest first",
    params=(
        Param(
            "q",
            s(minLength=1, maxLength=200),
            'every word must be there; "a phrase" in quotes in order; *word anywhere in a word',
            required=True,
        ),
        Param("station", s(maxLength=80), "only this station"),
        Param("limit", i(minimum=1, maximum=200), "at most this many (default 60)"),
    ),
    response=obj(
        ["results", "untrusted"],
        untrusted=UNTRUSTED,
        results=arr(
            obj(
                ["utterance", "snippet"],
                utterance=UTTERANCE,
                snippet=s("the matching text, matches between \u0002 and \u0003"),
                field=s(enum=["source", "translation"]),
                field_lang=nullable(s()),
            )
        ),
    ),
    example={
        "results": [
            {
                "utterance": UTTERANCE_EXAMPLE,
                "field": "translation",
                "snippet": "\u0002Water\u0003 cut tomorrow morning",
                "field_lang": "en",
            }
        ],
        "untrusted": True,
    },
    refusals=("no_store",),
)
def _search(call: Call) -> Any:
    hub = call.hub
    if hub.store is None:
        raise Refused(
            409,
            "no_store",
            "nothing is kept on this run (it was started with "
            "--no-store), so there is nothing to search: start it again without "
            "--no-store",
        )
    found = hub.store.search(
        call.query["q"],
        station_id=call.query.get("station"),
        limit=call.query.get("limit", 60),
        exports=call.exports(),
    )
    stations_, node_ = feed._context(call.h)
    return {
        "results": [
            {
                "utterance": utterance_event(r, stations_, node_),
                "snippet": r.get("snippet", ""),
                "field": r.get("field"),
                "field_lang": r.get("field_lang"),
            }
            for r in found
        ],
        "untrusted": True,
    }


@route(
    "GET",
    "/alerts",
    name="list_alerts",
    gate="send",
    core=True,
    scope="read",
    tag="heard",
    summary="The recent alerts, newest first, each with the lines just before it",
    params=(SINCE, LANGS),
    response=obj(["alerts", "untrusted"], alerts=arr(ALERT), untrusted=UNTRUSTED),
    example={"alerts": [ALERT_EXAMPLE], "untrusted": True},
)
def _alerts(call: Call) -> Any:
    """An alert whose words may not leave this machine comes without them, as on the feed."""
    hub = call.hub
    leaving = call.exports()
    since = call.query.get("since") or 0
    found = hub.alerts(leaving, feed.ALERTS_SINCE_MAX) if since else hub.alerts(leaving)
    stations_, node_ = feed._context(call.h)
    langs = call.query.get("langs") or []
    return {
        "alerts": [
            alert_event(a, stations_, node_, languages=langs, context=feed._before(hub, a, leaving))
            for a in found
            if (a.get("last_at") or 0) >= since
        ],
        "untrusted": True,
    }


ASK_BODY = {
    "type": "object",
    "required": ["question"],
    "properties": {
        "question": s(minLength=1, maxLength=1000),
        "history": arr(
            arr(s(maxLength=4000), minItems=2, maxItems=2),
            maxItems=4,
            description="the questions and answers before, as [question, answer]",
        ),
        "about": s("what to answer from: what was said", enum=["said"]),
    },
    "additionalProperties": False,
}


@route(
    "POST",
    "/ask",
    name="ask",
    gate="assistant",
    core=True,
    scope="read",
    tag="heard",
    summary="Ask about what was said: the local model answers from the lines it finds",
    body=ASK_BODY,
    response=obj(
        ["answer", "sources", "untrusted"],
        answer=s(),
        untrusted=UNTRUSTED,
        sources=arr(obj(), description="the lines the answer quotes, numbered"),
        plan=obj(description="how the lines were looked for"),
        ai_generated=b("true: the answer was written by an AI model"),
        model=nullable(s("the model that wrote it")),
        total_ms=i(),
    ),
    example={
        "answer": "A water cut was announced for tomorrow morning [1].",
        "sources": [{"n": 1, "station": "news", "text": "Coupure d'eau demain matin"}],
        "plan": {},
        "ai_generated": True,
        "model": "qwen3.5-9b",
        "total_ms": 5400,
        "untrusted": True,
    },
    refusals=(
        "no_store",
        "no_llm",
        "no_model",
        "not_set_up",
        "remote_ask_off",
        "busy",
        "timeout",
        "ask_failed",
        "slow_down",
    ),
)
def _ask(call: Call) -> Any:
    """Waits for the whole answer, at most 180 s (504 ``timeout``; the model stops there, at
    its next word, and goes back to its other work). A token may ask 3 questions a minute; a
    few questions are answered at once in all, and one more waits its turn (429 ``busy``).
    From another machine only when Wavescribe was started with ``--allow-remote-ask``."""
    from wavescribe.web import server as w
    from wavescribe.web.v1.table import _limiter

    hub = call.hub
    if not call.here and not getattr(call.h.server, "remote_ask", False):
        raise Refused(403, "remote_ask_off", w.REMOTE_ASK_OFF)
    reason = hub.ask_unavailable()
    if reason:
        raise Refused(409, w.ask_code(reason), reason)
    assert call.token is not None
    wait = _limiter(call.h).take(call.token["id"], "ask", rate=ASK_RATE, burst=ASK_BURST)
    if wait:
        raise limited(wait, "questions")
    if not hub.asks.acquire(blocking=False):
        raise Refused(
            429,
            "busy",
            w.ASK_WAITING["error"],
            limit=w.ASK_WAITING["limit"],
            headers={"Retry-After": "10"},
        )
    events: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
    released = threading.Event()

    def emit(name: str, data: dict[str, Any]) -> None:
        events.put((name, data))
        if name in ("done", "error") and not released.is_set():
            released.set()
            hub.asks.release()

    body = call.body
    history = [(str(q), str(a)) for q, a in body.get("history", [])]
    halt: list[str] = []  # why the question stops early: its time is up, or the call ended
    if hub.asker is None or not hub.asker.ask(
        body["question"],
        history,
        emit,
        exports=call.exports(),
        stop=lambda: halt[0] if halt else None,
    ):
        released.set()
        hub.asks.release()
        raise Refused(
            429,
            "busy",
            w.ASK_MODEL_FULL["error"],
            limit=w.ASK_MODEL_FULL["limit"],
            headers={"Retry-After": "10"},
        )
    try:
        return _answered(events, halt, w.ask_time_up, TIME_UP, w.ASK_TIMEOUT_S)
    finally:
        if not halt:
            halt.append(GONE)  # answered (nothing left to stop) or the call ended: never run on


def _answered(
    events: queue.Queue[tuple[str, dict[str, Any]]],
    halt: list[str],
    time_up: Any,
    why: str,
    limit_s: float,
) -> dict[str, Any]:
    """The whole answer from ``events``, or 504 ``timeout`` when ``limit_s`` passes first."""
    text: list[str] = []
    out: dict[str, Any] = {"sources": [], "plan": {}, "ai_generated": True, "model": None}
    deadline = time.monotonic() + limit_s
    started = False
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            halt.append(why)
            raise Refused(504, "timeout", time_up(started))
        try:
            name, data = events.get(timeout=min(left, 10))
        except queue.Empty:
            continue
        started = True
        if name == "text":
            text.append(str(data.get("text", "")))
        elif name == "sources":
            out["sources"] = data.get("sources") or []
        elif name == "plan":
            out["plan"] = data
        elif name == "error":  # no_model: the model couldn't be loaded, said in plain words
            raise Refused(
                409, str(data.get("code") or "ask_failed"), str(data.get("error") or FAILED)
            )
        elif name == "done":
            out.update(model=data.get("model"), total_ms=data.get("total_ms"))
            return {"answer": "".join(text), **out, "untrusted": True}


@route(
    "GET",
    "/events",
    name="follow_events",
    gate="send",
    core=True,
    scope="read",
    tag="heard",
    stream="text/event-stream",
    summary="Live events: what is said, alerts and how listening stands, as they happen",
    params=(
        Param(
            "events",
            arr(s(enum=["utterance", "alert", "status", "rds", "scan"])),
            "which kinds (default utterance,alert; scan needs a control token)",
        ),
        STATIONS,
        LANGS,
        SINCE,
        Param(
            "since_id",
            s(maxLength=200),
            "resume after this event's cursor: the lines missed in between come first",
        ),
        Param(
            "format",
            s(enum=["sse", "ndjson"]),
            "Server-Sent Events (the default), "
            "or a line of JSON each (also with Accept: application/x-ndjson)",
        ),
    ),
    response=obj(
        ["type"],
        type=s(enum=["utterance", "alert", "status", "rds", "scan"]),
        event=s("the kind, in NDJSON"),
        cursor=s("resume after it, in NDJSON"),
        untrusted=b(),
    ),
    example={"event": "utterance", "cursor": "4182", **UTTERANCE_EXAMPLE},
    refusals=("slow_down", "busy", "scope"),
)
def _events(call: Call) -> Any:
    """Each event is a feed event (docs/FEED.md): `utterance` and `alert` as `/utterances` and
    `/alerts` give them, `status` every 10 s and at once when listening is paused or resumed,
    with each station and whether it runs, `rds` when a station's RDS changes (as
    `/rds/changes` gives each change), `scan` (a control token) each time a scan or a look
    around moves on, with `scan` and `look` as `/radio/scan` and `/radio/look` give them, finds
    on radio that stays on this machine left out. An event of a station this token can't see
    is left out, as an answer leaves it out (an alert first heard on one, as `/alerts` does), and
    so is such a station from the lists of an event that comes. As SSE, each event's `id` is its
    cursor (an
    EventSource resumes with it by itself); as NDJSON, `cursor`. A comment (SSE) or an empty
    line (NDJSON) comes after 15 s without one. A token may hold 4 streams open at once;
    revoking it ends them."""
    from wavescribe.web.v1.table import _limiter

    assert call.token is not None
    if "scan" in (call.query.get("events") or []):
        call.needs("control", "scan events")
    tid = call.token["id"]
    limiter = _limiter(call.h)
    if not limiter.open_stream(tid, STREAMS_PER_TOKEN):
        raise Refused(
            429,
            "slow_down",
            f"this token has {STREAMS_PER_TOKEN} event streams open already: close one first",
            headers={"Retry-After": "5"},
        )
    try:
        call.h.token_id = tid  # revoking the token ends the stream (WebHub.hold)
        lines = call.query.get("format") == "ndjson" or "application/x-ndjson" in (
            call.h.headers.get("Accept") or ""
        )
        from wavescribe.web.v1.radio import scan_event

        feed.events(
            call.h,
            _raw(call),
            leaving=call.exports,
            extra={"untrusted": True},
            lines=lines,
            scans=lambda leaving: scan_event(call.app, leaving),
            as_given=lambda event: given.event_out(call.app, given.classes_of(call), event),
        )
    finally:
        limiter.close_stream(tid)
    return WRITTEN
