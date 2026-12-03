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
from collections.abc import Iterable
from typing import Any

from wavescribe.ask import FAILED, GONE, TIME_UP
from wavescribe.events import alert_event, utterance_event
from wavescribe.radio.bandplan import outcome
from wavescribe.web import feed
from wavescribe.web.server import AROUND_DEFAULT, CAUGHT, RECENT_PER_STATION, TZ_WRONG, _zone
from wavescribe.web.v1 import given
from wavescribe.web.v1.table import (
    PAGE,
    PREFIX,
    WRITTEN,
    Call,
    Param,
    Refused,
    _limiter,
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
SSE = "text/event-stream"  # Server-Sent Events, as Accept asks for them
UNTRUSTED = b("always true: these words came from the air, another machine or a model")

STATION_REF = obj(["id", "name"], id=s(), name=s(), language=nullable(s()), privacy=nullable(s()))
HIT = obj(
    ["rule", "severity", "spans"],
    rule=s("the alert rule it matched, as saved (GET /rules)"),
    severity=s("how serious the rule says it is, on this line"),
    alert=i(
        "the alert it raised or joined (GET /alerts/{id}); left out where none is kept for it "
        "yet (a line just heard) and where this token isn't given that alert"
    ),
    spans=arr(
        arr(i(), minItems=2, maxItems=2),
        description="where the rule's words are in text: the first character and the one "
        "after the last",
    ),
)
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
    hits=arr(HIT, description="each rule it matched, where and with which alert; always given"),
    audio=b(
        "whether its sound is kept here; always given, whether or not this machine has a URL "
        "to give it at (audio_url)"
    ),
    audio_url=s("where its sound is, where it is kept and this machine has a URL"),
    via=arr(s()),
    freq_hz=nullable(
        i(
            "where it was heard, in Hz; null where there is none (a stream), and so where this "
            "token may not be told it"
        )
    ),
    label=nullable(
        s(
            'what the band plan calls where it was heard ("PMR446, channel 3"); null where '
            "nothing names it (a stream, a frequency no band lists), and so where this token may "
            "not be told it"
        )
    ),
    band=nullable(s("that band's id; null as label is")),
    channel=nullable(
        i("the channel's number in that band; null where the band numbers none, and as label is")
    ),
    caught=b("true: caught on the air, not said on a station here; always given"),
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
    "hits": [{"rule": "water", "severity": "high", "alert": 77, "spans": [[0, 12]]}],
    "audio": True,
    "translations": {"en": "Water cut tomorrow morning"},
    "freq_hz": None,
    "label": None,
    "band": None,
    "channel": None,
    "caught": False,
    "untrusted": True,
}
ALERT = obj(
    ["type", "id", "rule", "severity", "text"],
    type=s(const="alert"),
    version=i(),
    id=nullable(i()),
    node=obj(),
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
    checked=nullable(
        b(
            "for a rule whose matches the LLM confirms (verify): true, it confirmed the match; "
            "false, raised without its answer; null, nothing was to be checked, or its answer "
            "hasn't come"
        )
    ),
    station=nullable(STATION_REF),
    stations=arr(STATION_REF),
    language=nullable(s()),
    text=s("what was said; empty when its words may not leave this machine"),
    translations=obj(additional=s()),
    context=arr(obj()),
    segment_id=nullable(i()),
    audio_url=s("where the sound it quotes is, where it is kept and this machine has a URL"),
    cap_url=s("the alert as a CAP 1.2 document, where this machine has a URL"),
    page_url=s("the page open at this alert, where this machine has a URL"),
    delivered_at=nullable(
        n("when a delivery last reached somebody, in seconds since 1970; null until one has")
    ),
    actions=obj(
        additional=s(),
        description="how each of its actions went (notify, speak:<language>, log), empty until "
        "it is delivered: to an admin token that reads everything kept here (the page's own), "
        "as the page says it, ok or why not; to any other, ok, failed or not shown (the "
        "notification turned off). Outputs (webhooks and the like) aren't actions: no address "
        "is here",
        covered_by=i(
            "the alert it was announced with; left out where this token isn't given that alert"
        ),
        shown_by=s("who showed its notification; given only where the actions say why one failed"),
    ),
    spans=arr(
        arr(i(), minItems=2, maxItems=2),
        description="where the words that made the first mention match are in text: the first "
        "character and the one after the last; left out where text isn't given (its words "
        "may not leave this machine)",
    ),
    exact_words=nullable(
        b(
            "a rule in words: true where spans mark the model's exact words, false where it "
            "gave none that are in the line; null for other rules; left out as spans are"
        )
    ),
    place=s(
        "where the model that first made or checked the match answered (built_in, this_mac, "
        "own_computer, online); left out where no model had a part in it"
    ),
    place_words=s("that place in words; left out as place is"),
    leaves=b("whether that place is off this machine; left out as place is"),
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
    "delivered_at": 1764403206.0,
    "actions": {"notify": "ok", "log": "ok"},
    "spans": [[0, 12]],
    "exact_words": None,
    "untrusted": True,
}
STATIONS = Param(
    "stations",
    arr(s()),
    f"only these stations (ids, comma-separated); {CAUGHT}: what was caught on the air and isn't "
    "added as a station",
)
LANGS = Param("langs", arr(s()), "only these translations (BCP-47 tags, comma-separated)")
SINCE = Param("since", n(minimum=0), "from this time on, in seconds since 1970")


def _raw(call: Call) -> dict[str, str]:
    """The query as the feed's code reads it: text, lists comma-separated."""
    return {k: ",".join(v) if isinstance(v, list) else str(v) for k, v in call.query.items()}


# Where a line was heard, as the band plan names it (``WebHub.labelled``).
PLACE = ("freq_hz", "label", "band", "channel")
# What a line from the list has and a live line does not: where it was heard, whether it was
# caught on the air, the rules it matched and whether its sound is kept.
LIST_ONLY = (*PLACE, "caught", "hits", "audio")


def _lines(call: Call, rows: list[dict[str, Any]], langs: Iterable[str] = ()) -> list[Any]:
    """The lines as an answer gives them: as the feed does (``events.utterance_event``), with
    where each was heard (``PLACE``) where its kind of radio may be told to the request
    (``given.told_at``), else null, whether it was caught on the air rather than said on a
    station here (``caught``), the rules it matched (``hits``: each alert named only where the
    request is given it, so none answers 404) and whether its sound is kept (``audio``)."""
    hub = call.hub
    stations_, node_ = feed._context(call.h)
    via = feed._via(call.h)
    classes, region = given.classes_of(call), call.app.radio.region()[0]
    named = {h["alert"] for r in rows for h in r.get("hits") or () if h.get("alert") is not None}
    shown = {a for a in named if _given_alert(call, hub.alert(a)) is not None}
    out = []
    for r in hub.labelled([dict(r) for r in rows]):  # copies: memory's rows are live
        line = utterance_event(r, stations_, node_, languages=langs, via=via(r["station"]))
        hz = r.get("freq_hz")
        told = hz is not None and given.told_at(classes, hz / 1e6, region)
        line.update({k: r.get(k) if told else None for k in PLACE})
        line["caught"] = bool(r.get("caught")) or hub.caught_line(r)
        line["hits"] = [_hit(h, shown) for h in r.get("hits") or ()]
        line["audio"] = bool(r.get("audio"))
        out.append(line)
    return out


def _hit(hit: dict[str, Any], shown: set[int]) -> dict[str, Any]:
    """A rule a line matched, as ``HIT`` gives it: its alert only where it is ``shown``."""
    out = {
        "rule": hit["rule"],
        "severity": hit["severity"],
        "spans": [list(span) for span in hit.get("spans") or ()],
    }
    if hit.get("alert") in shown:
        out["alert"] = hit["alert"]
    return out


def _given_alert(call: Call, alert: dict[str, Any] | None) -> dict[str, Any] | None:
    """An alert (as the store keeps it) as this request is given it, as it may leave this
    machine; None where ``GET /alerts`` leaves it out: it stays on this machine, or was first
    heard on a station of a kind not given, or there is none."""
    if alert is None:
        return None
    leaving = call.exports()
    out = alert if leaving is None else leaving.alert(alert)
    if out is None:
        return None
    stations_, node_ = feed._context(call.h)
    event = alert_event(out, stations_, node_)
    return out if given.event_out(call.app, given.classes_of(call), event) is not None else None


# Each reads a window of one station's lines, as Read's columns page and jump.
WINDOWS = ("before_id", "around_id", "at")
ONE_STATION = (
    f"before_id, around_id and at read one station's lines, and {CAUGHT} is read on its own: "
    "stations=<id>"
)
ONE_WINDOW = (
    "before_id, around_id and at each read a window of their own: give one, without since, "
    "until or since_id"
)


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
        Param("before_id", i(minimum=1), "one station's lines just before this line"),
        Param("around_id", i(minimum=1), "one station's lines about this line"),
        Param(
            "at",
            n(minimum=0),
            "one station's lines about the line said at this moment, in seconds since 1970",
        ),
        STATIONS,
        Param(
            "limit",
            i(minimum=1, maximum=10000),
            f"at most this many (default 500; with before_id, around_id or at, or of {CAUGHT}, "
            f"default {RECENT_PER_STATION}, {AROUND_DEFAULT} about a line, and at most "
            f"{RECENT_PER_STATION})",
        ),
        LANGS,
    ),
    response=obj(["utterances", "untrusted"], utterances=arr(UTTERANCE), untrusted=UNTRUSTED),
    example={"utterances": [UTTERANCE_EXAMPLE], "untrusted": True},
    refusals=("bad_station",),
)
def _utterances(call: Call) -> Any:
    """Oldest first. Page on with ``since_id`` set to the last line's id, and back with
    ``before_id`` set to the first's."""
    q = call.query
    ids, window = q.get("stations") or [], [k for k in WINDOWS if k in q]
    if window or CAUGHT in ids:
        if len(ids) != 1:
            raise Refused(400, "bad_station", ONE_STATION)
        if len(window) > 1 or any(k in q for k in ("since", "until", "since_id")):
            raise Refused(400, "bad_request", ONE_WINDOW)
        near = "around_id" in q or "at" in q
        limit = q.get("limit") or (AROUND_DEFAULT if near else RECENT_PER_STATION)
        rows = call.hub.history(
            ids[0],
            before_id=q.get("before_id"),
            around_id=q.get("around_id"),
            at=q.get("at"),
            limit=min(limit, RECENT_PER_STATION),
            exports=call.exports(),
        )
    else:
        rows = feed._select(call.h, _raw(call), call.exports())
    return {"utterances": _lines(call, rows, q.get("langs") or []), "untrusted": True}


@route(
    "GET",
    "/utterances/days",
    name="list_days",
    gate="send",
    scope="read",
    tag="heard",
    summary="The days a station has text on, oldest first, in a time zone",
    params=(
        Param("station", s(minLength=1, maxLength=80), "the station (its id)", required=True),
        Param(
            "tz",
            s(maxLength=80),
            "the time zone the days are in, by its name (Europe/Paris, UTC); this machine's "
            "when left out",
        ),
    ),
    response=obj(
        ["station", "tz", "days"],
        station=s(),
        tz=nullable(s()),
        days=arr(
            obj(
                ["date", "first", "last"],
                date=s("the day, YYYY-MM-DD"),
                first=n("its first line, in seconds since 1970"),
                last=n("its last line"),
            )
        ),
    ),
    example={
        "station": "news",
        "tz": "Europe/Paris",
        "days": [{"date": "2026-11-29", "first": 1764403205.0, "last": 1764446400.0}],
    },
    refusals=("bad_station", "bad_tz"),
)
def _days(call: Call) -> Any:
    """At most the latest 3,660 days, and none more than a day ahead of this machine's clock.
    A station whose lines this token isn't given has none, as one that never said anything."""
    station, name = call.query["station"], call.query.get("tz") or None
    if station == CAUGHT:
        raise Refused(400, "bad_station", "days are listed for one station: station=<id>")
    zone = _zone(name) if name is not None else None
    if name is not None and zone is None:
        raise Refused(400, "bad_tz", TZ_WRONG)
    days = call.hub.days(station, tz=zone, exports=call.exports())
    return {"station": station, "tz": name, "days": days}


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
    return {
        "results": [
            {
                "utterance": line,
                "snippet": r.get("snippet", ""),
                "field": r.get("field"),
                "field_lang": r.get("field_lang"),
            }
            for r, line in zip(found, _lines(call, found), strict=True)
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
    since = call.query.get("since")  # 0 is a time: 1970, so every alert kept
    kept = hub.alerts() if since is None else hub.alerts(None, feed.ALERTS_SINCE_MAX)
    stations_, node_ = feed._context(call.h)
    langs = call.query.get("langs") or []
    out = []
    for alert in kept:
        found = alert if leaving is None else leaving.alert(alert)
        if found is None or (since is not None and (found.get("last_at") or 0) < since):
            continue
        context = feed._before(hub, found, leaving)
        event = alert_event(found, stations_, node_, languages=langs, context=context)
        out.append({**event, **_alert_more(call, alert, event)})
    return {"alerts": out, "untrusted": True}


# Where a model judged an alert (``outside.source.place_fields``), as kept with it.
JUDGED = ("place", "place_words", "leaves")


def _alert_more(call: Call, alert: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    """What an answer adds to an alert's event (``alert`` as kept): how its delivery went
    (``_actions``), where its matching words are where its words are given (``event``'s text),
    and where a model judged it."""
    out: dict[str, Any] = {
        "delivered_at": alert.get("delivered_at"),
        "actions": _actions(call, alert),
    }
    if event.get("text"):
        out["spans"] = [list(span) for span in alert.get("spans") or ()]
        out["exact_words"] = alert.get("exact_words")
    out.update({k: alert[k] for k in JUDGED if k in alert})
    return out


def _actions(call: Call, alert: dict[str, Any]) -> dict[str, Any]:
    """An alert's actions as ``ALERT`` gives them: as kept to an admin token that reads all that
    is kept here (the page's own); to any other, whether each worked; the alert it was
    announced with only where that one is given."""
    actions: dict[str, Any] = dict(alert.get("actions") or {})
    lead = actions.pop("covered_by", None)
    if not (call.exports() is None and call.may("admin")):
        actions = {a: outcome(o) for a, o in actions.items() if a != "shown_by"}
    if isinstance(lead, int) and _given_alert(call, call.hub.alert(lead)) is not None:
        actions["covered_by"] = lead
    return actions


ALERT_ID = {"type": "string", "pattern": "^[0-9]{1,18}$"}
NO_ALERT = f"no alert with this number is kept here: GET {PREFIX}/alerts lists the latest"


@route(
    "GET",
    "/alerts/{id}",
    name="get_alert",
    gate="send",
    scope="read",
    tag="heard",
    path_params={"id": ALERT_ID},
    summary="One alert, by its number, with the lines just before it",
    params=(LANGS,),
    response=ALERT,
    example=ALERT_EXAMPLE,
    refusals=("not_found",),
)
def _alert(call: Call) -> Any:
    """As ``/alerts`` gives each, also when it is older than those it lists. One this token
    isn't given, as ``/alerts`` leaves it out, is answered 404 ``not_found``, as a number no
    alert has."""
    hub = call.hub
    leaving = call.exports()
    kept = hub.alert(int(call.path["id"]))
    found = kept if kept is None or leaving is None else leaving.alert(kept)
    event = None
    if found is not None:
        stations_, node_ = feed._context(call.h)
        event = alert_event(
            found,
            stations_,
            node_,
            languages=call.query.get("langs") or [],
            context=feed._before(hub, found, leaving),
        )
        event = given.event_out(call.app, given.classes_of(call), event)
    if kept is None or event is None:
        raise Refused(404, "not_found", NO_ALERT)
    return {**event, **_alert_more(call, kept, event), "untrusted": True}


def take_question(call: Call, what: str) -> None:
    """A question's or a digest's place in its token's allowance, 429 ``slow_down`` past it. The
    person at the page has none, as on the page's own routes before: only the few answered at
    once hold it back."""
    assert call.token is not None
    if call.token.get("grant") == PAGE["grant"]:
        return
    wait = _limiter(call.h).take(call.token["id"], "ask", rate=ASK_RATE, burst=ASK_BURST)
    if wait:
        raise limited(wait, what)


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
    its next word, and goes back to its other work). Sent ``Accept: text/event-stream``, the
    answer comes as Server-Sent Events while the model writes it instead: ``waiting`` (what it
    waits for, such as a model loading) until it begins, then ``plan``, ``sources``, the words as
    written (``text``), and ``done`` (with ``model``) or ``error`` (with ``code``: ``timeout``
    after 180 s); each event's data carries ``untrusted``. A token may ask 3 questions a minute,
    the page on this machine as often as it likes; a few questions are answered at once in all,
    and one more waits its turn (429 ``busy``).
    From another machine only when Wavescribe was started with ``--allow-remote-ask``."""
    from wavescribe.web import server as w

    hub = call.hub
    if not call.here and not getattr(call.h.server, "remote_ask", False):
        raise Refused(403, "remote_ask_off", w.REMOTE_ASK_OFF)
    reason = hub.ask_unavailable()
    if reason:
        raise Refused(409, w.ask_code(reason), reason)
    take_question(call, "questions")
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
        if SSE in (call.h.headers.get("Accept") or ""):  # as the model writes it, as the page reads
            hidden = given.hidden_stations(call.app, given.classes_of(call))
            call.h.ask_stream(
                events, halt, lambda d: {**given.stations_out(hidden, d), "untrusted": True}
            )
            return WRITTEN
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
    example={
        "event": "utterance",
        "cursor": "4182",
        **{k: v for k, v in UTTERANCE_EXAMPLE.items() if k not in LIST_ONLY},
    },
    refusals=("slow_down", "busy", "scope"),
)
def _events(call: Call) -> Any:
    """Each event is a feed event (docs/FEED.md): `utterance` with the fields `/utterances` gives a
    line except where it was heard (`freq_hz`, `label`, `band`, `channel`), `caught`, the rules it
    matched with their alerts (`hits`) and whether its sound is kept (`audio`), which a later
    `/utterances` read gives, `alert` as `/alerts` gives it, `status` every 10 s and at once when
    listening is paused or resumed, with each station and whether it runs, `rds` when a station's
    RDS changes (as `/rds/changes` gives each change), `scan` (a control token) each time a scan or
    a look around moves on, with `scan` and `look` as `/radio/scan` and `/radio/look` give them,
    finds on radio that stays on this machine left out. An event of a station this token can't see
    is left out, as an answer leaves it out (an alert first heard on one, as `/alerts` does), and so
    is such a station from the lists of an event that comes. As SSE, each event's `id` is its cursor
    (an EventSource resumes with it by itself); as NDJSON, `cursor`. A comment (SSE) or an empty
    line (NDJSON) comes after 15 s without one. A token may hold 4 streams open at once; revoking it
    ends them."""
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
