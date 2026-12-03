# SPDX-License-Identifier: Apache-2.0
"""``wavescribe serve``: the pipeline plus a local web page.

Standard library only: ``ThreadingHTTPServer`` for HTTP and Server-Sent Events for live updates.
The page is the React build in ``web/dist/``, with every asset bundled (no CDNs or web fonts, so
it works with no internet).

Binds to 127.0.0.1 unless told otherwise. With ``--lan`` phones and tablets on the network can
read along and listen, but the page is read-only for them: starting and stopping stations only
works from the machine itself. There is no login, so only expose it on a LAN you trust. Through a
proxy (``--behind-proxy``) the page's reads need a feed token (``feed.page_grant``), unless
``--public-read``; asking the local model from another machine needs ``--allow-remote-ask``.
``access_line`` says which holds, once, when ``serve`` starts.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import hmac
import io
import ipaddress
import logging
import math
import os
import queue
import re
import socket
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import tzinfo
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from wavescribe import damaged, jsonsafe, refusal, terms
from wavescribe.ask import GONE, TIME_UP
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.config import EAR_ID, Station, StationsConfig, transcribed_languages
from wavescribe.control import KEY_HEADER
from wavescribe.events import to_json
from wavescribe.invocation import typed
from wavescribe.pipeline import Pipeline, Plan, Result
from wavescribe.radio import kinds, offers
from wavescribe.trials import PREFIX as TRIAL_PREFIX
from wavescribe.web import digest, feed, ports, unexpected
from wavescribe.web.audio import AudioTap
from wavescribe.web.ports import AutoPort, PortInUseError

if TYPE_CHECKING:
    from wavescribe.alerts.notify import Notifier
    from wavescribe.app import App
    from wavescribe.ask import Asker
    from wavescribe.digest import Digester
    from wavescribe.digest.speech import Speaker
    from wavescribe.radio.bandplan import Exports
    from wavescribe.store import Store

log = logging.getLogger(__name__)
API_V1 = "/api/v1"  # web/v1/table.py PREFIX, without importing the routes

# Utterances kept in memory per station for page loads, in front of the SQLite store. Per
# station, so a chatty station never pushes a quiet one's history out.
RECENT_PER_STATION = 300
AROUND_DEFAULT = 50  # utterances in a /api/history?around_id= (or at=) window unless limit says
MOMENT = re.compile(r"[0-9]{1,12}(\.[0-9]{1,9})?")  # /api/history?at=, in seconds since 1970
AT_WRONG = "at must be a moment in seconds since 1970, e.g. 1772614800"
# /api/history/days?tz=: an IANA time zone name, as a browser gives it
# (Intl.DateTimeFormat().resolvedOptions().timeZone).
TZ_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{0,30}(/[A-Za-z0-9_+-]{1,30}){0,2}")
TZ_WRONG = "tz must be a time zone name this machine knows, e.g. Europe/Paris or UTC"
# Read's feed of what was caught on the air and isn't added as a station (``WebHub.caught``),
# as /api/history's ``station``. A station id has no dot (config._STATION_ID), so none is this.
CAUGHT = "caught.air"
RECENT_ALERTS = 30
CLIENT_BACKLOG = 1000  # events a stream holds for its reader (``StreamQueue``)
STATUS_INTERVAL_S = 1.0
# A problem is said once it has lasted this long (a handover between receivers, or a stream's
# first reconnect, heals within a second or two), and goes once it has been gone this long (a
# reconnect between two of its sentences doesn't flash "listening" in between).
PROBLEM_AFTER_S = 5.0
PROBLEM_CLEAR_S = 2.0
# Utterances transcribed and not final yet (waiting for a translation or a re-check), which the
# feed's event ids wait for (feed.Mark). One waiting longer, or past the count, isn't waited for.
INFLIGHT_MAX = 1024
INFLIGHT_MAX_S = 900.0
REVOKED_MAX = 1024  # feed token ids remembered as revoked (ids are random, never reused)
MAX_LISTENERS = 8  # audio listeners per station
CONTROL_HEADER = "X-Wavescribe"  # required on changes: a cross-site form can't set it
# A write without the header the page sends: refused, so another site's form can't make one.
NO_HEADER = {"error": f"missing {CONTROL_HEADER} header", "code": "no_header"}

# On every response. The page has no inline script or style, so the policy needs no exceptions;
# frame-ancestors and X-Frame-Options stop another site from framing the control centre.
SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'",
    ),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
)

# The screen videos (guide_videos.py). A <video> can't send a header, and its token must never
# travel in its address, where proxies, browsers and logs keep it: refused there, said so.
VIDEO_PREFIX = "/api/guides/video/"
VIDEO_NO_URL_TOKEN = (
    "a token never goes in a video's address: read the video with it in the Authorization header"
)
# What the request log leaves out of a request line: a token's or a ticket's value, and the
# whole query of a screen video's address.
_SECRET_VALUES = re.compile(r"((?:^|[?&])(?:token|ticket)=)[^&\s]*")


def _without_secrets(line: str) -> str:
    """A logged request line with no token or ticket in it."""
    if VIDEO_PREFIX in line:
        return re.sub(r"(/api/guides/video/[^?\s]*)\?\S*", r"\1", line)
    return _SECRET_VALUES.sub(r"\1…", line)


# A proxy adds one of these: its visitors are other machines even when it runs on this one.
PROXY_HEADERS = ("Forwarded", "X-Forwarded-For", "X-Real-IP", "Via")
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
ASK_TIMEOUT_S = 180.0  # a question waits at most this long for its answer
REMOTE_ASK_OFF = (
    "asking from another machine is off: it spends this machine's model, so the "
    "Wavescribe machine turns it on with serve --allow-remote-ask"
)
ASK_NO_STORE = "asking needs the store (this run was started with --no-store)"
ASK_NO_LLM = (
    "asking needs the translation model, and none is running: download it under "
    "Settings → Languages on the Wavescribe machine"
)
ASK_NOT_SET_UP = "asking isn't set up in this run"
# Why Ask is off, as a code beside its sentence in /api/state (ask_code), so the page needn't
# read the words; "unavailable" for a reason this list doesn't know.
ASK_CODES = {
    ASK_NO_STORE: "no_store",
    ASK_NO_LLM: "no_llm",
    ASK_NOT_SET_UP: "not_set_up",
    REMOTE_ASK_OFF: "remote_off",
}
# The page's own reads: every GET under these (what was said, alerts, catches, audio, the live
# events), so a new one is covered without being listed. Through a proxy they need a feed token,
# as /feed/v1 does (feed.page_grant). /api/manage/ is this machine's alone, before this.
PAGE_READ_PREFIXES = ("/api/", "/audio/")
MAX_ASKS = 3  # questions queued or being answered at once
ASK_LOOK_S = 2.0  # until its answer begins, a question looks this often at what it waits for
# A question refused for now (``busy``), and which limit it met (``limit``): too many questions
# already waiting for the model, or the model's own line too full to take one.
ASK_WAITING = {
    "error": f"Several questions are already waiting for the model, {MAX_ASKS} at "
    "most. Ask again in a minute.",
    "code": "busy",
    "limit": "questions",
}
ASK_MODEL_FULL = {
    "error": "The model has too much other work waiting to take a question now. "
    "Ask again in a minute.",
    "code": "busy",
    "limit": "model",
}


def ask_code(reason: str) -> str:
    """The code of why questions can't be asked (``ASK_CODES``). Any other reason is a model
    that can't answer now, one stuck inside a call (``WebHub.model_stuck``): ``no_model``."""
    return ASK_CODES.get(reason, "no_model")


def ask_time_up(started: bool) -> str:
    """What a question whose time ran out says (the page's and the API's): an answer begun was
    stopped there; one never begun waited for a model busy with other work all that time."""
    limit = f"{round(ASK_TIMEOUT_S / 60)} minutes"
    if started:
        return (
            f"The answer took longer than {limit}, so it was stopped there and the model went "
            "back to its other work. Ask again, or ask something narrower."
        )
    return (
        f"No answer in {limit}: the model was busy with other work all that time, so the "
        "question was dropped. Ask again in a few minutes."
    )


MAX_BODY = 16_384
LOAD_FAILED = "could not be loaded; the log on the Wavescribe machine says why"
DOWNLOAD_FAILED = "the download failed; Settings → Languages on the Wavescribe machine says why"

# What other machines may hold at once. Each limit is far above what a household's phones and
# tablets use, so only a stuck or hostile device on the LAN meets one; this machine's own
# requests are never counted.
REQUEST_TIMEOUT_S = 30.0  # a read or write that makes no progress for this long ends it
REQUEST_DEADLINE_S = 30.0  # request line and headers, however slowly they trickle in
BODY_MIN_RATE = 8_192  # bytes/s a body gets on top: a large push over a slow link still fits
MAX_REMOTE_CONNECTIONS = 64  # served at once: every one is a thread
MAX_REMOTE_REFUSALS = 16  # more, kept only until they are told to come back; the rest are closed
REFUSAL_TIMEOUT_S = 2.0  # how long such a connection has to send its request
MAX_REMOTE_SUBSCRIBERS = 32  # pages following live events: every one is a queue of events
MAX_REMOTE_DECODES = 4  # archived utterances being decoded: every one is an ffmpeg process
WRITE_SLICE = 262_144  # bytes of a response per write, so the timeout measures progress


class TooManyViewers(Exception):
    """As many other machines follow the live events as may at once."""


class StreamQueue(queue.Queue[Any]):
    """A live stream's events, ``CLIENT_BACKLOG`` at most. ``behind`` is set once one didn't
    fit: a feed stream then ends rather than go on past what it lost, since its resume point
    would say those were sent. Its reader comes back from the last one it had, and the replay
    brings the rest."""

    def __init__(self) -> None:
        super().__init__(maxsize=CLIENT_BACKLOG)
        self.behind = threading.Event()

    def offer(self, item: Any) -> None:
        try:
            self.put_nowait(item)
        except queue.Full:
            self.behind.set()


class WebHub:
    """Bridges the pipeline to browsers: recent utterances, live events, audio relays."""

    def __init__(
        self,
        config: StationsConfig,
        plan: Plan,
        unavailable: dict[str, str],
        store: Store | None = None,
    ) -> None:
        self.config = config
        self.plan = plan
        self.store = store
        self.unavailable = dict(unavailable)
        self.pipeline: Pipeline | None = None
        self.app: App | None = None  # set by App: page changes, outputs, feed tokens
        self.asker: Asker | None = None
        self.digester: Digester | None = None
        self.speaker: Speaker | None = None  # reads digests aloud
        # Shows notifications, or hands them to the program on this machine that took them
        # over (alerts/notify.py, feed.events)
        self.notifier: Notifier | None = None
        self.final_hooks: list[Any] = []  # called with each finished utterance's payload
        self.counts: dict[str, int] = {}  # finished utterances per station since start
        self.asks = threading.BoundedSemaphore(MAX_ASKS)
        # condition()'s hold, per viewer (None: this machine; else what another may see).
        self._held: dict[Any, _Held] = {}
        self._held_lock = threading.Lock()
        self.clock: Callable[[], float] = time.monotonic
        self.decodes = threading.BoundedSemaphore(MAX_REMOTE_DECODES)
        self.tickets = feed.Tickets()  # one-time ?ticket= for clients that can't send headers
        self._lock = threading.Lock()
        # Taken around giving a segment id and noting it in flight, around a final utterance
        # leaving the in-flight set and being queued, and by a feed stream reading where things
        # stand (``mark``): so every queue sees finals in the order they left, and a mark never
        # misses an id the store has given.
        self._order = threading.RLock()
        self._inflight: OrderedDict[int, tuple[str, float]] = OrderedDict()  # id -> station, since
        self._highest = store.last_id() if store is not None else 0  # highest segment id known
        self._recent: dict[str, OrderedDict[str, dict[str, Any]]] = {}
        self._clients: set[StreamQueue] = set()
        self._lan_clients: set[StreamQueue] = set()  # other machines
        self._marked: set[StreamQueue] = set()  # feed streams: a final utterance has a Mark
        self._taps: dict[str, AudioTap] = {}
        # Streams let in by a feed token: its id -> each stream's queue -> set when it is revoked
        self._held: dict[str, dict[queue.Queue[Any], threading.Event]] = {}
        self._revoked: OrderedDict[str, None] = OrderedDict()
        self._alerts: OrderedDict[int, dict[str, Any]] = OrderedDict()  # without a store
        self._closed = threading.Event()

    def attach(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline
        threading.Thread(target=self._status_loop, daemon=True, name="web-status").start()

    # -- pipeline callbacks -------------------------------------------------------------------

    def store_transcript(self, result: Result) -> None:
        """The store's ``add_transcript`` as a pipeline observer, with the id it gives noted as
        in flight in the same step: a feed stream that reads where things stand meanwhile
        (``mark``) can't take an id the store has given for one that is final."""
        assert self.store is not None
        with self._order:
            self.store.add_transcript(result, prune=False)
            self._note(result)
        self.store.prune_due()

    def on_transcript(self, result: Result) -> None:
        if result.transcript.text:  # silence the ASR heard nothing in: nothing to show
            with self._order:
                self._note(result)
            self._remember(self._payload(result, final=False))

    def on_result(self, result: Result) -> None:
        seg = result.segment_id
        if not result.transcript.text:
            if seg is not None:  # a re-check that heard nothing: it won't come
                with self._order:
                    self._inflight.pop(seg, None)
            return
        payload = self._payload(result, final=True)
        with self._order:  # out of flight and queued in one step (``publish``)
            if seg is not None:
                self._inflight.pop(seg, None)
            self._remember(payload)
        sid = result.station.id
        self.counts[sid] = self.counts.get(sid, 0) + 1
        for hook in list(self.final_hooks):
            try:
                hook(payload)
            except Exception:
                log.exception("utterance hook %r failed", hook)

    def _payload(self, result: Result, *, final: bool) -> dict[str, Any]:
        archived = self.store is not None and self.store.archive is not None
        payload = _payload(result, final=final, mt=self.plan.mt is not None, audio=archived)
        if self.caught_line(payload):
            payload["caught"] = True  # read in Caught on the air, not in a station's column
        return self.labelled([payload])[0]

    def caught_line(self, u: dict[str, Any]) -> bool:
        """Whether a line was caught on the air without being kept: heard on a frequency, of
        open radio or of private radio while its words are kept (``bandplan.caught_classes``),
        by something that isn't a station here (a look-around, a scan, a watch nobody kept).
        Read shows such lines in Caught on the air."""
        from wavescribe.radio.bandplan import caught_classes

        return (
            u.get("freq_hz") is not None
            and u.get("privacy") in caught_classes()
            and all(s.id != u.get("station") for s in self.config.stations)
        )

    def caught(
        self,
        *,
        before_id: int | None = None,
        around_id: int | None = None,
        at: float | None = None,
        limit: int = RECENT_PER_STATION,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Caught on the air: what was caught of open radio without being added as a station,
        as ``history`` gives a station's lines (oldest first), each with ``caught`` true. From
        the store's catches (``Store.caught``); without a store, the lines heard in this run.
        For another machine, only what ``exports`` lets leave."""
        if self.store is not None:
            kept = [s.id for s in self.config.stations]
            rows = self.store.caught(
                kept, before_id=before_id, around_id=around_id, at=at, limit=limit, exports=exports
            )
            return [{**u, "caught": True} for u in self.labelled(rows)]
        if before_id is not None or around_id is not None or at is not None:
            return []  # nothing older to page to, nor ids or times to look around
        with self._lock:
            lines = [
                u for recent in self._recent.values() for u in recent.values() if u.get("caught")
            ]
        lines = [u for u in lines if self.caught_line(u)]  # added as a station since
        lines = [u for u in lines if exports is None or exports.utterance(u)]
        lines.sort(key=lambda u: u["t_start"])
        return lines[-limit:]

    def labelled(self, utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Utterances with the ``label`` of where each was heard (``freq_hz``), as the band plan
        in effect names it (``bandplan.channel_label``, as a watch's catches have it), and that
        band's id (``band``) and channel number (``channel``), so the page needn't read words."""
        from wavescribe.radio.bandplan import AUTO, channel_place

        region = self.config.radio_region or AUTO
        for u in utterances:
            u["label"], u["band"], u["channel"] = channel_place(u.get("freq_hz"), region)
        return utterances

    def on_alert(self, alert: dict[str, Any]) -> None:
        """Alerter observer: a new alert, a new mention, a translation or a delivery outcome."""
        with self._lock:
            self._alerts[alert["id"] or 0] = alert
            self._alerts.move_to_end(alert["id"] or 0)
            while len(self._alerts) > RECENT_ALERTS:
                self._alerts.popitem(last=False)
        self.publish("alert", alert)

    def alerts(
        self, exports: Exports | None = None, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Recent alerts, newest first, ``limit`` at most (without a store, those in memory);
        as they may leave this machine when ``exports`` is given."""
        if self.store is not None:
            alerts = self.store.alerts(limit=limit or RECENT_ALERTS)
        else:
            with self._lock:
                alerts = list(reversed(self._alerts.values()))
        if exports is None:
            return alerts
        return [s for a in alerts if (s := exports.alert(a)) is not None]

    def alert(self, alert_id: int, exports: Exports | None = None) -> dict[str, Any] | None:
        """One alert, as ``alerts`` lists them, or None when there is no such alert (or no
        longer one: without a store, only those in memory)."""
        if self.store is not None:
            alert = self.store.alert(alert_id)
        else:
            with self._lock:
                alert = self._alerts.get(alert_id)
        if alert is None:
            return None
        return alert if exports is None else exports.alert(alert)

    def on_rds(self, change: dict[str, Any]) -> None:
        """A change in a station's RDS (radio/rds_changes.py), for the event streams."""
        self.publish("rds", change)

    def on_audio(self, station_id: str, chunk: AudioChunk) -> None:
        tap = self._taps.get(station_id)
        if tap is not None:
            tap.feed(chunk.samples)
        ear = getattr(self.app, "_ear", None)
        if ear is not None and ear.kept == station_id:  # the ear plays this kept station
            ear.feed(chunk.samples)

    def _remember(self, payload: dict[str, Any]) -> None:
        with self._lock:
            recent = self._recent.setdefault(payload["station"], OrderedDict())
            recent[payload["key"]] = payload
            recent.move_to_end(payload["key"])
            while len(recent) > RECENT_PER_STATION:
                recent.popitem(last=False)
        self.publish("utterance", payload)

    def _note(self, result: Result) -> None:
        """A transcribed utterance with a segment id is in flight until ``on_result``. Called
        with ``_order`` held."""
        seg = result.segment_id
        if seg is None or not result.transcript.text:
            return
        if seg not in self._inflight:
            self._inflight[seg] = (result.station.id, time.monotonic())
        self._highest = max(self._highest, seg)
        while len(self._inflight) > INFLIGHT_MAX:
            self._inflight.popitem(last=False)

    def mark(self, *, sync: bool = False) -> feed.Mark:
        """Where the utterances stand now: the highest segment id given, and those in flight.
        ``sync`` also asks the store, which knows of rows written past the hub (another program
        on the same database): a stream starting replays those too."""
        with self._order:
            if sync and self.store is not None:
                self._highest = max(self._highest, self.store.last_id())
            cutoff = time.monotonic() - INFLIGHT_MAX_S
            while self._inflight and next(iter(self._inflight.values()))[1] < cutoff:
                self._inflight.popitem(last=False)
            return feed.Mark(self._highest, tuple((i, s) for i, (s, _) in self._inflight.items()))

    # -- browsers -----------------------------------------------------------------------------

    def subscribe(self, *, lan: bool = False, marked: bool = False) -> StreamQueue:
        """A queue of live events, ``(event, text)``; for a feed stream (``marked``), ``(event,
        text, mark)``, the mark (``feed.Mark``) on a final utterance with a segment id. For
        another machine (``lan``) it raises TooManyViewers when as many of them follow along as
        may. None comes when the stream should end."""
        q = StreamQueue()
        with self._lock:
            if lan and len(self._lan_clients) >= MAX_REMOTE_SUBSCRIBERS:
                raise TooManyViewers
            (self._lan_clients if lan else self._clients).add(q)
            if marked:
                self._marked.add(q)
        return q

    def unsubscribe(self, q: StreamQueue) -> None:
        with self._lock:
            self._clients.discard(q)
            self._lan_clients.discard(q)
            self._marked.discard(q)

    # -- feed tokens --------------------------------------------------------------------------

    def hold(self, token: str | None, q: queue.Queue[Any]) -> threading.Event | None:
        """Tie a stream, which reads ``q``, to the feed token it was let in by (None: it needed
        none). Revoking the token sets the event returned and wakes ``q`` with None; the stream
        checks the event before each write, so it sends nothing more. None when the token was
        revoked already: the stream must not start. ``let_go`` when it ends."""
        ended = threading.Event()
        if token is None:
            return ended
        with self._lock:
            if token in self._revoked:
                return None
            self._held.setdefault(token, {})[q] = ended
        return ended

    def let_go(self, token: str | None, q: queue.Queue[Any]) -> None:
        if token is None:
            return
        with self._lock:
            held = self._held.get(token, {})
            held.pop(q, None)
            if not held:
                self._held.pop(token, None)

    def revoke(self, token_id: str) -> None:
        """A feed token was deleted: end the streams opened with it at once, and void the
        tickets made from it."""
        with self._lock:
            self._revoked[token_id] = None
            while len(self._revoked) > REVOKED_MAX:
                self._revoked.popitem(last=False)
            held = self._held.pop(token_id, {})
        self.tickets.void(token_id)
        for q, ended in held.items():
            ended.set()
            _wake(q)
        if held:
            log.info("feed token %s revoked: %d stream(s) ended", token_id, len(held))

    def revoked(self, token_id: str) -> bool:
        with self._lock:
            return token_id in self._revoked

    def publish(self, event: str, data: dict[str, Any]) -> None:
        text = to_json(data)
        with self._order:  # queued in the order finals leave the in-flight set
            mark = None
            seg = data.get("id")
            if event == "utterance" and data.get("final") and type(seg) is int:
                self._highest = max(self._highest, seg)
                mark = self.mark()
            with self._lock:
                clients, lan = list(self._clients), list(self._lan_clients)
                marked = set(self._marked)
            for q in clients:
                q.offer((event, text, mark) if q in marked else (event, text))
            if not lan:
                return
            shown = self.for_lan(event, data)
            if shown is None:
                return
            lan_text = text if shown is data else to_json(shown)
            for q in lan:
                q.offer((event, lan_text, mark) if q in marked else (event, lan_text))

    # -- what other machines see --------------------------------------------------------------

    def exports(self) -> Exports:
        """What may leave this machine as things stand (radio/bandplan.py). Everything another
        machine is given goes through it: a station it doesn't list isn't shown at all (radio
        that stays here, a receiver tuned by hand, a spectrum monitor, a station that was
        deleted), and stored words are judged by the class they were heard under."""
        from wavescribe.radio.bandplan import exports

        return exports(self.config.stations)

    def for_lan(self, event: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """An event as other machines may see it: None to leave it out, as for any event this
        doesn't know."""
        leaving = self.exports()
        if event == "utterance":
            return data if leaving.utterance(data) else None
        if event == "alert":
            return leaving.alert(data)  # an action's failure text stays here: only ok/failed
        if event == "status":
            return self._lan_status(data, leaving)
        if event == "rds":  # what a station sends about itself, of a station that may be seen
            return data if data.get("station") in leaving.stations else None
        return None

    def _lan_status(self, status: dict[str, Any], leaving: Exports) -> dict[str, Any]:
        out = dict(status)
        out.pop("ear", None)  # what plays by hand on this machine, which only it can start
        out.pop("trials", None)  # internet addresses heard before they are kept: likewise
        # Judged by the stations it may see, from the whole status (errors included).
        out["state"], out["problem"] = self.condition(leaving, status)
        for key in ("stations", "listeners", "lag"):
            if isinstance(out.get(key), dict):
                out[key] = {k: v for k, v in out[key].items() if k in leaving.stations}
        if isinstance(out.get("resumes"), list):
            out["resumes"] = [k for k in out["resumes"] if k in leaving.stations]
        models = out.get("models")
        if isinstance(models, dict) and models.get("errors"):
            # Why a model didn't load is the exception's own text, which may name folders of
            # this machine's user: another machine learns which model, not why.
            out["models"] = {**models, "errors": dict.fromkeys(models["errors"], LOAD_FAILED)}
        if isinstance(out.get("downloads"), dict):
            out["downloads"] = lan_downloads(out["downloads"])
        if isinstance(out.get("stations"), dict):
            # Where a followed station's text comes from, and why that connection failed, stay
            # here: the address can carry a name or credentials of a private network.
            out["stations"] = {
                k: {f: v for f, v in s.items() if f not in ("remote", "error")}
                if isinstance(s, dict)
                else s
                for k, s in out["stations"].items()
            }
        out.pop("notifier", None)  # who shows notifications here is this machine's business
        if isinstance(out.get("digests"), list):
            # A digest's id cancels it: another machine sees those other machines asked for,
            # without their ids, and nothing of this machine's.
            out["digests"] = [
                {k: v for k, v in d.items() if k != "id"}
                for d in out["digests"]
                if not d.get("here")
            ]
        return out

    def tap(self, station_id: str) -> AudioTap:
        with self._lock:
            if station_id not in self._taps:
                self._taps[station_id] = AudioTap(station_id)
            return self._taps[station_id]

    def state(self, *, can_control: bool = True, exports: Exports | None = None) -> dict[str, Any]:
        """What the page loads; for another machine, only what ``exports`` lets leave."""
        running = set(self.status()["stations"])
        stations = []
        for s in self.config.stations:
            if exports is not None and s.id not in exports.stations:
                continue
            entry = self.plan.asr.get(s.id)
            listen_only = getattr(self.app, "listen_only", None) or {}
            stations.append(
                {
                    "id": s.id,
                    "name": s.name,
                    "language": s.language,
                    "translate_to": (
                        list(s.translation_targets) if self.plan.translator_for(s) else []
                    ),
                    "transcribe": s.transcribe or bool(s.remote),
                    # Started listen-only for this run; ``transcribe`` is its saved mode.
                    "listen_only_run": s.id in getattr(self.app, "listen_only_run", ()),
                    "priority": s.priority,
                    "available": s.id not in self.unavailable,
                    # Why not, or why it plays without text until its model is there.
                    "reason": self.unavailable.get(s.id) or listen_only.get(s.id),
                    "listen_only": s.id in listen_only,
                    "running": s.id in running,
                    "asr_model": entry[0].id if entry else ("remote" if s.remote else None),
                    "kind": "remote" if s.remote else "sdr" if s.sdr else "stream",
                    "disabled": s.disabled,
                    **_radio_fields(s, self.config.stations, running),
                }
            )
        recent = self.history(exports=exports)
        recent.sort(key=lambda u: u["t_start"])
        caught = self.caught(exports=exports)
        status = self.status()
        if exports is not None:
            status = self._lan_status(status, exports)
        return {
            "stations": stations,
            "can_control": can_control,
            "store": self.store is not None,
            "mt_model": self.plan.mt[0].id if self.plan.mt else None,
            **_ask_fields(self.ask_unavailable()),
            **digest.digest_fields(digest.unavailable(self)),
            "noncommercial": self.plan.noncommercial(),
            "audio_rate": SAMPLE_RATE,
            "recent": recent,
            # Caught on the air (``caught``): its newest lines, oldest first, as ``recent``.
            "caught": caught,
            "alerts": self.alerts(exports),
            "topic_languages": _topic_languages(self.app),
            "invocation": typed(),  # how a command is typed here, for hints on the page
            "status": status,
            "node": self.app.node() if self.app else None,
            "manage": can_control and self.app is not None,
            "paused": status["paused"],
            "paused_since": status["paused_since"],
            "kind_names": kinds.view(),  # each kind of radio's one name (radio/kinds.py)
            "kind_rules": offers.kind_rules(),  # what may be done with each now (radio/offers.py)
        }

    def condition(
        self, exports: Exports | None = None, status: dict[str, Any] | None = None
    ) -> tuple[str, str | None]:
        """How listening stands (``condition_now``), held so that what heals by itself isn't
        said: a problem is said once it has lasted ``PROBLEM_AFTER_S`` (a handover between
        receivers, a stream's first reconnect), and then stays, its sentence as it is now,
        until it has been gone ``PROBLEM_CLEAR_S``. Everything ``condition_now`` calls a
        problem can heal by itself; hello, the status events, Health and the feed all ask
        here, so they agree. Each viewer (this machine, each set of ``exports``) is held apart."""
        state, said = self.condition_now(exports, status)
        now = self.clock()
        with self._held_lock:
            held = self._held.setdefault(exports, _Held())
            if state == "problem":
                held.clear_since = None
                held.since = now if held.since is None else held.since
                held.said = said
                if held.shown or now - held.since >= PROBLEM_AFTER_S:
                    held.shown = True
                    return state, said
                return "listening", None
            if held.shown:
                held.clear_since = now if held.clear_since is None else held.clear_since
                if now - held.clear_since < PROBLEM_CLEAR_S and state == "listening":
                    return "problem", held.said
            self._held.pop(exports, None)
            return state, said

    def condition_now(
        self, exports: Exports | None = None, status: dict[str, Any] | None = None
    ) -> tuple[str, str | None]:
        """How listening stands now, in one word, with a short text for ``problem``:
        ``paused``; ``loading`` until the models are loaded (``/healthz``); ``problem`` while
        the disk is too full to keep what is heard (``Store.cant_keep``), while a station that
        runs is down or reconnecting, as the Health tab shows it (``trouble``), while the
        language model is stuck (``stuck_model``), while a model couldn't be loaded
        (``not_loaded``), while no station runs and kept radio stations
        wait for a receiver (``waiting``), or while a receiver set up shares its serial with
        another dongle on USB (``RadioService.shared_words``); else
        ``listening``. For another machine (``exports``), only the stations that may leave."""
        status = status or self.status()
        if status.get("paused"):
            return "paused", None
        if not status.get("ready"):
            return "loading", None
        if self.store is not None and (full := self.store.cant_keep()):
            return "problem", full["said"]  # every station loses it: before any one's trouble
        if wrong := damaged.problem():  # a person's file that couldn't be read, until corrected
            return "problem", wrong
        names = {s.id: s.name for s in self.config.stations}
        troubles = [
            f"{names.get(sid, sid)}: {why}"
            for sid, st in status.get("stations", {}).items()
            if (exports is None or sid in exports.stations) and (why := trouble(st))
        ]
        if troubles:
            more = f" (and {len(troubles) - 1} more)" if len(troubles) > 1 else ""
            return "problem", troubles[0] + more
        if said := stuck_model(status, here=exports is None):
            return "problem", said
        if said := not_loaded(status, here=exports is None):
            return "problem", said
        if said := self.waiting(exports, status):
            return "problem", said
        if said := self._shared_serial():
            return "problem", said
        return "listening", None

    def _shared_serial(self) -> str | None:
        """``RadioService.shared_words``, asked only once a receiver is set up."""
        radio = getattr(self.app, "radio", None) if self.config.devices else None
        return None if radio is None else radio.shared_words()

    def waiting(self, exports: Exports | None, status: dict[str, Any]) -> str | None:
        """Why nothing is heard while no station runs (``listening`` in hello is 0) and kept
        radio stations wait for a receiver: the sentence their ``waiting_why`` says
        (``App.waiting_why``), or the first of them and how many others there are, as
        "Receiver A isn't plugged in (and 1 more)." None while any station runs (an internet
        station, say: something is heard) or none waits."""

        def shown(sid: str) -> bool:
            return exports is None or sid in exports.stations

        stations = status.get("stations", {})
        if any(not st.get("pushed") and shown(sid) for sid, st in stations.items()):
            return None
        why = getattr(self.app, "waiting_why", None)
        said = list(dict.fromkeys(w for sid, w in (why() if why else {}).items() if shown(sid)))
        if len(said) <= 1:
            return said[0] if said else None
        return f"{said[0].removesuffix('.')} (and {len(said) - 1} more)."

    def hello(self, exports: Exports | None, address: tuple[Any, ...]) -> dict[str, Any]:
        """``GET /api/hello``: the ready file's fields and how things stand (``stations`` how many
        there are, none in a new home; ``listening`` how many run now), the model downloads
        included, ``mac_app`` (the Mac app started it) and ``notifier`` (who shows
        notifications); for another machine (``exports``), without the process id, the home,
        who shows notifications, and why a download failed."""
        from wavescribe import ready
        from wavescribe.home import current

        app = self.app
        host, port = (app.host, app.port) if app is not None else address[:2]
        started = app.started_at if app is not None else time.time()
        out: dict[str, Any] = ready.fields(
            host=host, port=port, started=started, home=current().path
        )
        status = self.status()
        state, problem = self.condition(exports, status)
        running = [
            sid
            for sid, st in status.get("stations", {}).items()
            if not st.get("pushed") and (exports is None or sid in exports.stations)
        ]
        kept = [s for s in self.config.stations if exports is None or s.id in exports.stations]
        out.update(
            paused=status["paused"],
            stations=len(kept),
            listening=len(running),
            ready=bool(status.get("ready")),
            state=state,
            problem=problem,
            downloads=status["downloads"],
            mac_app=ready.mac_app(),
            notifier=status["notifier"],
        )
        if exports is not None:
            del out["pid"], out["home"], out["notifier"]
            out["downloads"] = lan_downloads(out["downloads"])
        return out

    def llm_available(self) -> bool:
        """Whether the assistant's jobs can be answered: by the built-in model (one that
        answers, not only translates), or where the person chose to run them (outside/)."""
        assistant = getattr(self.app, "assistant", None)
        if assistant is not None:
            return bool(assistant.available())
        return self.plan.mt is not None and self.plan.mt[0].backend == "mlx-lm"

    def ask_unavailable(self) -> str | None:
        """Why questions can't be asked in this run, or None when they can."""
        if self.store is None:
            return ASK_NO_STORE
        if not self.llm_available():
            return ASK_NO_LLM
        if self.asker is None:
            return ASK_NOT_SET_UP
        return self.model_stuck()  # a question would only wait for it, then run out of time

    def model_loading(self) -> str | None:
        """What a question waits for before it begins, when the built-in language model is
        loading and the assistant's jobs run on it; None otherwise."""
        name = self.pipeline.llm_loading() if self.pipeline is not None else None
        if name is None:
            return None
        assistant = getattr(self.app, "assistant", None)
        if assistant is not None and assistant.source().where != "built_in":
            return None
        return f"{name} is loading, which takes a minute or so; the answer begins once it's ready."

    def model_stuck(self) -> str | None:
        """Why the built-in language model can't answer now, when it is stuck inside a call
        (``Pipeline.stuck``) and the assistant's jobs run on it; None otherwise."""
        stuck = self.pipeline.stuck() if self.pipeline is not None else None
        if stuck is None:
            return None
        assistant = getattr(self.app, "assistant", None)
        if assistant is not None and assistant.source().where != "built_in":
            return None  # questions go where the person chose, not to the stuck model
        return str(stuck["says"])

    def history(
        self,
        station_id: str | None = None,
        *,
        before_id: int | None = None,
        around_id: int | None = None,
        at: float | None = None,
        limit: int = RECENT_PER_STATION,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Recent utterances (oldest first), at most ``limit`` per station: from the store when
        there is one, else memory. ``around_id``: one station's window around that segment
        instead (``Store.around``); else ``at``, around the line said at that moment (seconds
        since 1970, ``Store.near``). ``CAUGHT`` is Caught on the air (``caught``). For another
        machine, only what ``exports`` lets leave."""
        if station_id == CAUGHT:
            return self.caught(
                before_id=before_id, around_id=around_id, at=at, limit=limit, exports=exports
            )
        ids = [station_id] if station_id else [s.id for s in self.config.stations]
        if self.store is not None:
            if around_id is not None and station_id:
                rows = self.store.around(station_id, around_id, limit=limit, exports=exports)
                return self.labelled(rows)
            if at is not None and station_id:
                rows = self.store.near(station_id, at, limit=limit, exports=exports)
                return self.labelled(rows)
            return self.labelled(
                [
                    u
                    for sid in ids
                    for u in self.store.recent(
                        sid, limit=limit, before_id=before_id, exports=exports
                    )
                ]
            )
        with self._lock:
            return [
                u
                for sid in ids
                for u in list(self._recent.get(sid, {}).values())[-limit:]
                # without a store there is nothing older to page to, nor ids or times to look
                # around
                if before_id is None
                and around_id is None
                and at is None
                and (exports is None or exports.utterance(u))
            ]

    def days(
        self, station_id: str, *, tz: tzinfo | None = None, exports: Exports | None = None
    ) -> list[dict[str, Any]]:
        """The days on which a station has text, as ``Store.days`` gives them; none without a
        store, since ``history`` then has nothing to go to."""
        if self.store is None:
            return []
        return self.store.days(station_id, tz=tz, exports=exports)

    def status(self) -> dict[str, Any]:
        status = self.pipeline.status() if self.pipeline else {"ready": False, "stations": {}}
        if self.app is not None:
            status["stations"].update(self.app.remote_status())
        since = getattr(self.app, "paused_since", None)
        status["paused"], status["paused_since"] = since is not None, since
        # What resume starts again, so a page opened during a pause can tell them from the rest.
        resumes = getattr(self.app, "resumes", None)
        status["resumes"] = resumes() if resumes is not None else []
        status["listeners"] = {sid: t.listeners for sid, t in list(self._taps.items())}
        status["downloads"] = downloads_now(self.app)
        # The digests asked for and not made yet, and where each stands (Digester.status).
        status["digests"] = self.digester.status() if self.digester is not None else []
        # Who shows notifications: a program on this machine that took them over (app), nobody
        # while it says they are turned off (none), or this one (server)
        status["notifier"] = self.notifier.who if self.notifier is not None else "server"
        if self.app is not None:  # what plays by hand: this machine's only (for_lan)
            ear = getattr(self.app, "_ear", None)
            status["ear"] = ear.view() if ear is not None else None
            trials = getattr(self.app, "_trials", None)  # Hear it, before Keep (trials.py)
            status["trials"] = trials.views() if trials is not None else []
        status["damaged_files"] = damaged.view()  # what couldn't be read as it started
        # Where the assistant's jobs run, for the header's mark: the built-in model, a model
        # program, or online (outside/assistant.py; no address in it).
        assistant = getattr(self.app, "assistant", None)
        status["jobs"] = assistant.brief() if assistant is not None else None
        # How listening stands, as /api/hello says it; another machine's is its own (for_lan).
        status["state"], status["problem"] = self.condition(status=status)
        return status

    def start_station(self, station_id: str) -> None:
        if self.app is not None:  # remembers it for the next start, follows remote stations
            self.app.start_station(station_id)
            return
        if station_id in self.unavailable:
            raise ValueError(self.unavailable[station_id])
        assert self.pipeline is not None
        self.pipeline.add_station(self.config.get(station_id))

    def stop_station(self, station_id: str) -> None:
        assert self.pipeline is not None
        ear = getattr(self.app, "_ear", None)
        if ear is not None:  # before it stops: the ear goes on from its receiver, if it can
            ear.kept_stopped(station_id)
        self.pipeline.remove_station(station_id)
        tap = self._taps.pop(station_id, None)
        if tap is not None:
            tap.close()

    def close(self) -> None:
        self._closed.set()
        for tap in list(self._taps.values()):
            tap.close()
        with self._lock:
            for q in (*self._clients, *self._lan_clients):  # this machine's and the others'
                with contextlib.suppress(queue.Full):
                    q.put_nowait(None)

    def _status_loop(self) -> None:
        while not self._closed.wait(STATUS_INTERVAL_S):
            self.publish("status", self.status())


def test_notification(hub: WebHub) -> dict[str, str]:
    """A test notification, sounding as a high alert does: ``{"shown_by": "app"|"server"}``;
    ``{"shown_by": "nobody", "why": …}`` while the person has them turned off; with
    ``"logged_only": true`` and ``why`` where this machine can only write it to the log."""
    from wavescribe.alerts import sound
    from wavescribe.alerts.actions import LOGGED_ONLY, NOBODY, TURNED_OFF, Notice
    from wavescribe.alerts.notify import SERVER

    assert hub.notifier is not None
    alerter = getattr(hub.app, "alerter", None)
    chosen = (
        alerter.config.sound_for("high")
        if alerter is not None
        else (sound.for_severity(sound.DEFAULT, "high"))
    )
    by = hub.notifier.notify(
        "Wavescribe test", "Alerts can reach this screen.", sound=chosen, notice=Notice("test")
    )
    if by == NOBODY:
        return {"shown_by": by, "why": TURNED_OFF}
    if by == SERVER and not getattr(hub.notifier.actions, "shows", True):
        return {"shown_by": by, "logged_only": True, "why": LOGGED_ONLY}  # no screen to show it
    return {"shown_by": by}


def downloads_now(app: Any) -> dict[str, Any]:
    """The model downloads in ``/api/hello`` and the status event: ``Downloads.summary``, or
    the shape of none when there is no app to download with (docs/FEED.md)."""
    from wavescribe.downloads import NO_DOWNLOADS

    downloads = getattr(app, "downloads", None)
    return downloads.summary() if downloads is not None else {**NO_DOWNLOADS, "failed": []}


def lan_downloads(downloads: dict[str, Any]) -> dict[str, Any]:
    """The downloads as another machine sees them: which failed, not why (the sentence may name
    this machine's folders)."""
    failed = [{"model": f["model"], "error": DOWNLOAD_FAILED} for f in downloads["failed"]]
    return {**downloads, "failed": failed}


@dataclass
class _Held:
    """A viewer's problem as ``WebHub.condition`` holds it."""

    since: float | None = None  # when the problem began, as seen here
    shown: bool = False  # said: it lasted long enough
    said: str | None = None  # its sentence, as last seen
    clear_since: float | None = None  # when it went, once said


def not_loaded(status: dict[str, Any], *, here: bool = True) -> str | None:
    """A model that couldn't be loaded (``status["models"]["retry"]``, modelload.py): why in
    plain words and when it is tried again; to another machine, only that one wasn't."""
    from wavescribe.modelload import about

    retry = (status.get("models") or {}).get("retry") or {}
    if not retry:
        return None
    if not here:
        return "a model couldn't be loaded on the Wavescribe machine"
    first = next(iter(retry.values()))
    says = str(first["says"])
    left = int(first.get("next_in_s") or 0)
    more = f" (and {len(retry) - 1} more)" if len(retry) > 1 else ""
    when = about(left) if left else "at the next need"
    return f"{says[:1].upper()}{says[1:]}; Wavescribe tries again {when}{more}"


def stuck_model(status: dict[str, Any], *, here: bool = True) -> str | None:
    """The language model stuck inside a call (``status["models"]["stuck"]``, Pipeline.stuck):
    its plain sentence; to another machine, only that it isn't answering."""
    stuck = (status.get("models") or {}).get("stuck")
    if not stuck:
        return None
    return str(stuck["says"]) if here else "The Wavescribe machine's language model isn't answering"


def trouble(st: dict[str, Any]) -> str | None:
    """What is wrong with a running station, from its status, as the Health tab says it
    (frontend manage/Status.tsx ``stationLamp``); None while it is fine, stopping, or still
    making its first connection (the station list's "connecting", lib/station.ts). A station
    another Wavescribe pushes here is that one's to run."""
    if st.get("pushed") or st.get("stopping") or st.get("connected"):
        return None
    error = st.get("error")
    if not error and not st.get("reconnects"):
        return None
    if st.get("remote"):
        return f"reconnecting: {error}" if error else "reconnecting"
    return f"down: {error}" if error else "reconnecting"


def _radio_fields(s: Station, stations: Any = (), running: Any = ()) -> dict[str, Any]:
    """What ``/api/state`` says of a station's radio: its receiver (``device``), the band id or
    ``[lo_mhz, hi_mhz]`` it watches (``watch``) and the languages a watch or a station in
    language ``auto`` transcribes (an empty list: any it tells), its privacy class, why its
    receiver doesn't hear it where that is tuned (``out_of_reach``) and the centre that brings it
    back (``reach_center_mhz``, radio/service.py ``reach_centre``: ``stations`` and the
    ``running`` ids are what that planner tries to keep). None where they don't apply (a
    stream, a fixed frequency, a station in one language)."""
    t = s.sdr
    watch = t.watch if t is not None else None
    spec = None
    if watch is not None:
        spec = watch.spec if isinstance(watch.spec, str) else list(watch.spec)
    return {
        "device": t.device.id if t is not None else None,
        "watch": spec,
        "languages": transcribed_languages(s),
        "privacy": s.privacy,
        # A station switched off is in nobody's way, and its reach says nothing until it is on.
        "out_of_reach": None if s.disabled else s.out_of_reach,
        "reach_center_mhz": _reach(s, stations, running) if t is not None else None,
    }


def _reach(s: Station, stations: Any, running: Any) -> float | None:
    """A radio station's ``reach_center_mhz``. Imported here, for radio stations only: the radio
    service loads the scanner's numerics, and a page with only internet stations never needs
    them (on a first start, before Python has compiled them, that import alone takes seconds)."""
    from wavescribe.radio.service import reach_center_mhz

    return reach_center_mhz(s, stations, running)


def _payload(result: Result, *, final: bool, mt: bool, audio: bool = False) -> dict[str, Any]:
    from wavescribe.radio.bandplan import class_of, policy_of

    u, st = result.utterance, result.station
    targets = list(st.translation_targets)
    stored = result.segment_id is not None
    policy = policy_of(st)
    return {
        "id": result.segment_id,
        # The same key as the store's rows, so live updates and history merge on the page.
        "key": f"{st.id}:{result.segment_id}" if stored else f"{st.id}:s{u.seq}",
        # Archived only where its class keeps audio (Store.add_transcript), as a reload says.
        "audio": audio and stored and (policy is None or policy.audio),
        "flags": list(result.flags),
        "hits": [h.payload() for h in result.hits],
        "station": st.id,
        "privacy": class_of(st),
        "t_start": round(u.t_start, 2),
        "duration": round(u.duration, 1),
        "language": result.transcript.language,
        "text": result.transcript.text,
        "translations": dict(result.translations),
        "pending": [] if final or not mt else targets,
        "final": final,
        "latency_ms": round(result.timings["total_ms"]) if "total_ms" in result.timings else None,
        "freq_hz": result.freq_hz,  # where it was heard (radio); the hub adds its ``label``
    }


PAGE_TYPES = {
    "html": "text/html; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "svg": "image/svg+xml",
    "txt": "text/plain; charset=utf-8",
    "png": "image/png",
    "ico": "image/x-icon",
    "webmanifest": "application/manifest+json",
    "woff2": "font/woff2",
}
# The built page's files at its root (frontend/public/): icons, the web manifest, licences.
PAGE_ROOT_FILES = frozenset(
    {
        "/favicon.svg",
        "/favicon.ico",
        "/apple-touch-icon.png",
        "/icon-192.png",
        "/icon-512.png",
        "/icon-maskable-512.png",
        "/manifest.webmanifest",
        "/licenses.txt",
    }
)


class Handler(BaseHTTPRequestHandler):
    server: WebServer
    server_version = "wavescribe"
    token_id: str | None = None  # the feed token this request was let in by (``_let_in``)
    answering = False  # this request's answer has begun: it can be cut short, not begun again

    def setup(self) -> None:
        # The base class applies it to every read and write on the connection. The streams (live
        # events, audio, answers) only write, a piece at a time, so it ends them only when the
        # other side stops reading.
        over_limit = self.server.over_limit(self.request)
        self.timeout = REFUSAL_TIMEOUT_S if over_limit else REQUEST_TIMEOUT_S
        super().setup()
        # That timeout is per read, so a client sending a byte now and then would keep its
        # thread for as long as it liked: reading a request also ends at a deadline.
        allowed = REFUSAL_TIMEOUT_S if over_limit else REQUEST_DEADLINE_S
        self._reads = _Deadline(self.rfile.detach(), self.connection, self.timeout, allowed)
        self.rfile = io.BufferedReader(self._reads)

    def handle_one_request(self) -> None:
        self._reads.start()
        self.answering = False
        try:
            super().handle_one_request()
        except Exception as e:  # noqa: BLE001 - what neither router nor handler answered (web/unexpected.py)
            self.close_connection = True
            # Its numbers left out: a path can carry a frequency, which the log never holds.
            path = urlsplit(getattr(self, "path", "") or "").path
            route = re.sub(r"[0-9]+", "N", path) or "(unread)"
            method = getattr(self, "command", None) or "-"
            if self.answering or isinstance(e, unexpected.GONE):
                unexpected.cut_short(e, method, route)
                return
            status, data = unexpected.answer(e, method, route)
            with contextlib.suppress(OSError):
                self._json(data, HTTPStatus(status))

    def send_response(self, code: int, message: str | None = None) -> None:
        self.answering = True
        super().send_response(code, message)

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        size = self.headers.get("Content-Length") or ""  # read later, by the handler
        if size.isascii() and size.isdigit() and len(size) < 19:
            self._reads.deadline += min(int(size), feed.MAX_INGEST) / BODY_MIN_RATE
        return True

    def _admit(self) -> bool:
        """Whether to serve this request at all; the reason was sent if not."""
        if not self._is_local():  # e.g. forwarded by a proxy on this machine: counted from now
            self.server.count_remote(self.request)
        if self.server.over_limit(self.request):
            self._busy("too many connections from other machines; try again in a moment")
            return False
        return self._host_ok()

    def _busy(self, why: str) -> None:
        self.send_response(HTTPStatus.SERVICE_UNAVAILABLE)
        self.send_header("Retry-After", "5")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(why.encode())))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(why.encode())

    def log_message(self, format: str, *args: Any) -> None:
        log.debug("%s %s", self.address_string(), _without_secrets(format % args))

    def version_string(self) -> str:
        return self.server_version  # no Python version in the Server header

    def end_headers(self) -> None:
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def _host_ok(self) -> bool:
        """Against DNS rebinding: a website whose name is made to resolve to this machine's
        address (127.0.0.1 in a browser here, its LAN address in a viewer's) would reach this
        server from that browser, with its own name in the Host header. So a request must name
        this machine; it gets 421 otherwise. Another machine may also use any ``.local`` name
        (only the LAN itself answers for those) and the name of the public URL."""
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return True  # no browser leaves it out
        name = host[1 : host.find("]")] if host.startswith("[") else host.rsplit(":", 1)[0]
        if name in LOOPBACK_NAMES or name.endswith(".localhost") or name in _own_names():
            return True
        with contextlib.suppress(ValueError):
            ipaddress.ip_address(name)
            return True  # an address typed by hand; rebinding needs a name
        if self._is_local():
            log.warning("refused a local request for host %r (DNS rebinding?)", host)
            self._send(HTTPStatus.MISDIRECTED_REQUEST, b"unknown host name", "text/plain")
            return False
        app = self.server.hub.app
        url = app.node()["url"] if app is not None else None
        public = urlsplit(url).hostname if url else None
        if name.endswith(".local") or name == public:
            return True
        log.warning("refused a request for host %r (DNS rebinding?)", host)
        why = (
            "unknown host name: open the page by this machine's address or its .local name, "
            "or set this name as the public URL (Settings → Connections, on the Wavescribe machine)"
        )
        self._send(HTTPStatus.MISDIRECTED_REQUEST, why.encode(), "text/plain; charset=utf-8")
        return False

    def do_GET(self) -> None:  # noqa: C901 - one branch for each of the page's GET routes
        if not self._admit() or self._api_v1("GET"):
            return
        url = urlsplit(self.path)
        path, query = url.path, {k: v[-1] for k, v in parse_qs(url.query).items()}
        if path in ("/", "/index.html"):
            self._page("index.html")
        elif path.startswith("/assets/") or path in PAGE_ROOT_FILES:
            self._page(path[1:])
        elif path.startswith("/api/manage/"):
            self._manage("GET", path, query)
        elif path.startswith("/api/sounds/"):
            self._sound(path)
        elif path == "/api/hello":  # like /healthz: no header, no token
            self._json(self.server.hub.hello(self._exports(), self.server.server_address))
        elif path.startswith(VIDEO_PREFIX) and "token" in query:  # never a token in an address
            self._unauthorised(VIDEO_NO_URL_TOKEN)
        elif feed.handle_get(self, path, query) or self._refused_read(path, query):
            pass
        elif path.startswith(VIDEO_PREFIX):
            self._guide_video(path[len(VIDEO_PREFIX) :])
        elif path == "/api/guides" or path.startswith("/api/guides/"):
            self._guides(path)
        elif path.startswith("/api/segments/") and path.endswith("/audio.wav"):
            self._wav(path[len("/api/segments/") : -len("/audio.wav")])
        elif path == "/api/state":
            hub = self.server.hub
            state = hub.state(can_control=self._is_local(), exports=self._exports())
            state.update(_ask_fields(self._ask_unavailable()))
            state.update(digest.digest_fields(self._model_unavailable(state["digest"])))
            self._json(state)
        elif path == "/api/events":
            self._events()
        elif path.startswith("/audio/") and path.endswith(".pcm"):
            self._audio(path[len("/audio/") : -len(".pcm")])
        elif path == "/api/history/days":
            self._days(query)
        elif path == "/api/history" and query.get("station"):
            before_id = _row_id(query.get("before_id", ""))
            around_id = _row_id(query.get("around_id", ""))
            at = _moment(query["at"]) if "at" in query else None
            if "at" in query and at is None:
                self._json({"error": AT_WRONG, "code": "bad_at"}, HTTPStatus.BAD_REQUEST)
                return
            near = around_id is not None or at is not None
            default = AROUND_DEFAULT if near else RECENT_PER_STATION
            limit = min(_row_id(query.get("limit", "")) or default, RECENT_PER_STATION)
            hub = self.server.hub
            self._json(
                hub.history(
                    query["station"],
                    before_id=before_id,
                    around_id=around_id,
                    at=at,
                    limit=limit,
                    exports=self._exports(),
                )
            )
        elif path == "/api/search":
            self._search(query.get("q", ""), query.get("station"))
        elif path.startswith("/api/segments/") and path.endswith("/audio.pcm"):
            self._replay(path[len("/api/segments/") : -len("/audio.pcm")])
        elif path == "/api/alerts":
            self._json(self.server.hub.alerts(self._exports()))
        elif re.fullmatch(r"/api/alerts/[0-9]+", path):  # one alert: the page's #/alert/<id>
            alert = self.server.hub.alert(int(path.rsplit("/", 1)[1]), self._exports())
            if alert is None:
                self._json({"error": "no such alert"}, HTTPStatus.NOT_FOUND)
            else:
                self._json(alert)
        elif path == "/api/catches":
            self._catches(query)
        elif path == digest.PAST_PATH:
            digest.past(
                self,
                limit=_row_id(query.get("limit", "")),
                before_id=_row_id(query.get("before_id", "")),
            )
        elif (past := digest.past_id(path)) is not None:
            digest.past_one(self, past)
        elif path.startswith("/api/alerts/") and path.endswith(".cap"):
            self._cap(path[len("/api/alerts/") : -len(".cap")])
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def do_DELETE(self) -> None:
        if not self._admit() or self._api_v1("DELETE"):
            return
        url = urlsplit(self.path)
        if url.path.startswith("/api/manage/"):
            self._manage("DELETE", url.path, {})
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def _api_v1(self, method: str) -> bool:
        """``/api/v1`` (web/v1/); whether it was served. A request is given what its token may
        do; one with no token is refused, but for the page on this machine, given what the person
        there may do, and, where the page's reads need no token, whoever reads along, given what
        was said (``table._granted``). Imported only for such a request: its routes bring in the
        radio's numerics, which a page of internet stations never needs."""
        path = urlsplit(self.path).path
        if path != API_V1 and not path.startswith(API_V1 + "/"):
            return False
        from wavescribe.web import v1

        v1.handle(self, method)
        return True

    def _manage(self, method: str, path: str, query: dict[str, str]) -> None:
        """The control centre: only from this machine, and every request needs the header (some
        GETs reach the network or open a receiver, so an <img> on another site mustn't)."""
        from wavescribe.web import api

        hub = self.server.hub
        if not self._is_local():
            self._json({"error": self._controls_off()}, HTTPStatus.FORBIDDEN)
            return
        if self.headers.get(CONTROL_HEADER) != "1":
            self._json(NO_HEADER, HTTPStatus.FORBIDDEN)
            return
        if hub.app is None:
            self._json({"error": "this run has no page controls"}, HTTPStatus.CONFLICT)
            return
        try:
            body = self._read_json() if method in ("POST", "PUT") else None
        except ValueError as e:
            self._json({"error": f"bad JSON: {e}"}, HTTPStatus.BAD_REQUEST)
            return
        status, data = api.dispatch(hub.app, method, path, query, body)
        self._json(data, HTTPStatus(status))

    def do_POST(self) -> None:  # noqa: C901 - one branch for each of the page's POST routes
        if not self._admit() or self._api_v1("POST"):
            return
        url = urlsplit(self.path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if feed.handle_post(self, url.path, query):  # token-checked for other machines
            return
        if url.path.startswith("/api/manage/"):
            self._manage("POST", url.path, query)
            return
        # From another machine only with --allow-remote-ask. A digest spends the model as a
        # question does, so it passes the same gate, and so does cancelling one.
        cancelled = digest.cancel_id(url.path)
        if url.path in ("/api/ask", digest.PATH) or cancelled is not None:
            if self.headers.get(CONTROL_HEADER) != "1":
                self._json(NO_HEADER, HTTPStatus.FORBIDDEN)
                return
            if not self._is_local() and not getattr(self.server, "remote_ask", False):
                self._json({"error": REMOTE_ASK_OFF}, HTTPStatus.FORBIDDEN)
                return
            if feed.page_grant(self, query) is None:  # an answer quotes what was said
                self._unauthorised()
                return
            waiting = None if cancelled is not None else terms.terms_needed("assistant")
            if waiting is not None:  # nothing is processed until the terms are accepted
                self._json({"error": str(waiting), **refusal.fields(waiting)}, HTTPStatus.CONFLICT)
                return
            if cancelled is not None:
                digest.cancel(self, cancelled)
            elif url.path == digest.PATH:
                digest.handle(self)
            else:
                self._ask()
            return
        if not self._is_local():
            self._json({"error": self._controls_off()}, HTTPStatus.FORBIDDEN)
            return
        if self.headers.get(CONTROL_HEADER) != "1":
            self._json(NO_HEADER, HTTPStatus.FORBIDDEN)
            return
        if url.path == digest.SPEAK_PATH:  # the speakers are in this machine's room
            digest.speak(self)
            return
        if url.path == digest.STOP_PATH:
            digest.stop_speech(self)
            return
        if url.path.startswith("/api/notify/"):  # alerts/notify.py
            self._notify(url.path)
            return
        if url.path in ("/api/pause", "/api/resume"):  # the body is ignored
            app = self.server.hub.app
            if app is None:
                self._json({"error": "nothing to pause here"}, HTTPStatus.CONFLICT)
                return
            self._json(app.pause() if url.path == "/api/pause" else app.resume())
            return
        parts = self.path.strip("/").split("/")
        if len(parts) == 4 and parts[:2] == ["api", "stations"] and parts[3] in ("start", "stop"):
            try:
                hub = self.server.hub
                if parts[3] == "start":
                    hub.start_station(parts[2])
                elif hub.app is not None:  # remembers it for the next start
                    hub.app.stop_station(parts[2])
                else:
                    hub.stop_station(parts[2])
            except ValueError as e:  # with its code (terms, unconfirmed…), as api.dispatch's
                self._json({"error": str(e), **refusal.fields(e)}, HTTPStatus.CONFLICT)
                return
            self._json({"ok": True})
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def _notify(self, path: str) -> None:
        """A program on this machine that took the notifications over says what became of one:
        ``/api/notify/<id>/shown`` (204), or ``…/failed`` with ``{"why": …}`` (204, and it is
        posted here at once); 409 when it was settled already, 404 for an id never sent.
        ``/api/notify/test`` sends a test notification, as a high alert sounds."""
        from wavescribe.alerts.notify import Late, Unknown

        notifier = self.server.hub.notifier
        if notifier is None:
            self._json({"error": "this run shows no notifications"}, HTTPStatus.CONFLICT)
            return
        if path == "/api/notify/test":
            self._json(test_notification(self.server.hub))
            return
        found = re.fullmatch(r"/api/notify/([0-9a-f-]{36})/(shown|failed)", path)
        if found is None:
            self._json({"error": "no such notification", "code": "unknown"}, HTTPStatus.NOT_FOUND)
            return
        why = None
        if found[2] == "failed":
            try:
                body = self._read_json()
            except ValueError:
                body = None
            why = str(body.get("why") or "") if isinstance(body, dict) else None
        try:
            notifier.answer(found[1], found[2] == "shown", why)
        except Unknown:
            self._json({"error": "no such notification", "code": "unknown"}, HTTPStatus.NOT_FOUND)
            return
        except Late as e:
            self._json(
                {
                    "error": f"too late: it was shown by the {e.by}",
                    "code": "late",
                    "shown_by": e.by,
                },
                HTTPStatus.CONFLICT,
            )
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _days(self, query: dict[str, str]) -> None:
        """``GET /api/history/days?station=&tz=``: the days a station has text on, as the page
        shows days: in ``tz``, the reader's time zone by its name, else this machine's."""
        station = query.get("station", "")
        if not station or station == CAUGHT:
            self._json(
                {"error": "days are listed for one station: station=<id>", "code": "bad_station"},
                HTTPStatus.BAD_REQUEST,
            )
            return
        name = query.get("tz") or None
        zone = _zone(name) if name is not None else None
        if name is not None and zone is None:
            self._json({"error": TZ_WRONG, "code": "bad_tz"}, HTTPStatus.BAD_REQUEST)
            return
        days = self.server.hub.days(station, tz=zone, exports=self._exports())
        self._json({"station": station, "tz": name, "days": days})

    def _exports(self) -> Exports | None:
        """What this request may be given: everything (None) on this machine, and for another
        machine what may leave this one. Every read path passes it on to the hub or the store,
        so none decides for itself what another machine sees."""
        return None if self._is_local() else self.server.hub.exports()

    def _proxied(self) -> bool:
        """The request came through a proxy: ``serve --behind-proxy``, or it carries a header
        a proxy adds. Its sender may be anyone who reaches that proxy."""
        if getattr(self.server, "behind_proxy", False):
            return True
        return any(h in self.headers for h in PROXY_HEADERS)

    def _unauthorised(self, why: str = "a feed token is needed (Authorization: Bearer …)") -> None:
        """401, with what the page needs to ask for a token: ``token_required``."""
        body = to_json({"error": why, "token_required": True}).encode()
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("WWW-Authenticate", 'Bearer realm="wavescribe"')
        self.end_headers()
        self.wfile.write(body)

    def _refused_read(self, path: str, query: dict[str, str]) -> bool:
        """For the page's data: whether this request was refused (and answered 401)."""
        if not path.startswith(PAGE_READ_PREFIXES) or path.startswith("/api/manage/"):
            return False
        return not self._let_in(feed.page_grant(self, query))

    def _let_in(self, grant: feed.Grant | None) -> bool:
        """Whether ``grant`` lets this request go on (401 when not). A stream it opens is held
        by the token it came with (``token_id``), and ends when that token is revoked."""
        self.token_id = grant.token if grant is not None else None
        if grant is None:
            self._unauthorised()
        return grant is not None

    def _ask_unavailable(self) -> str | None:
        """Why this request can't ask questions, or None when it can."""
        return self._model_unavailable(self.server.hub.ask_unavailable())

    def _model_unavailable(self, reason: str | None) -> str | None:
        """Why this request can't have the model work for it (a question, a digest), given why
        that can't be done in this run (``reason``), or None when it can."""
        allowed = self._is_local() or getattr(self.server, "remote_ask", False)
        return reason if reason is not None or allowed else REMOTE_ASK_OFF

    def _hidden_here(self, station_id: str) -> bool:
        """A station another machine may not see (its radio stays here); never for this one."""
        leaving = self._exports()
        return leaving is not None and station_id not in leaving.stations

    def _audio_file(self, segment: str) -> Any:
        """An archived utterance's file, or None (also when this viewer may not hear it)."""
        store, segment_id = self.server.hub.store, _row_id(segment)
        if store is None or segment_id is None:
            return None
        return store.audio_file(segment_id, exports=self._exports())

    def _is_local(self) -> bool:
        """The request comes from this machine (only it may start and stop stations). Behind a
        proxy, even one on this machine, every request is another machine's, unless it also
        carries this machine's control key (``wavescribe.control``: ``wavescribe token``)."""
        if not _loopback(self.client_address[0]):
            return False
        return not self._proxied() or self._holds_key()

    def _here(self) -> bool:
        """The request comes from this machine and not through a proxy: where a token kept to
        this machine is taken (``App.token_id``). Unlike ``_is_local``, the control key doesn't
        make a proxied request this machine's here."""
        return _loopback(self.client_address[0]) and not self._proxied()

    def _controls_off(self) -> str:
        """Why this request may not change anything, as true for a proxy as for the LAN."""
        if self._proxied():
            return (
                "through a proxy the page's controls are off, also on the Wavescribe machine; "
                f"there, `{typed('token')}` and the agent tools still reach them"
            )
        return "read-only from the LAN: change things on the Wavescribe machine"

    def _holds_key(self) -> bool:
        key, given = getattr(self.server, "control_key", None), self.headers.get(KEY_HEADER)
        if not key or not given:
            return False
        return hmac.compare_digest(key.encode(), given.encode("latin-1", "replace"))

    def _page(self, name: str) -> None:
        """The built page: frontend/ builds into web/dist/, which ships with the package, so
        running Wavescribe never needs Node. Assets carry a content hash, so they may be cached."""
        parts = [p for p in name.split("/") if p not in ("", ".", "..")]
        kind = PAGE_TYPES.get(name.rsplit(".", 1)[-1])
        file = resources.files("wavescribe.web").joinpath("dist", *parts)
        if not parts or kind is None or not file.is_file():
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return
        cache = "public, max-age=31536000, immutable" if parts[0] == "assets" else "no-store"
        self._send(HTTPStatus.OK, file.read_bytes(), kind, cache)

    def _guides(self, path: str) -> None:
        """The user guides that come with Wavescribe (wavescribe/guides.py), read-only, as the
        page's other data: ``/api/guides`` lists them, ``/api/guides/<id>`` gives one with its
        Markdown, ``/api/guides/<id>/<path>`` an image it references; anything else is 404."""
        from wavescribe import guides

        if path == "/api/guides":
            self._json({"guides": guides.index()})
            return
        guide_id, _, src = path[len("/api/guides/") :].partition("/")
        if not src:
            one = guides.read(guide_id)
            if one is None:
                self._json({"error": "no such guide", "code": "not_found"}, HTTPStatus.NOT_FOUND)
            else:
                self._json(one)
            return
        found = guides.image(guide_id, src)
        if found is None:
            self._json(
                {"error": "no such image in this guide", "code": "not_found"}, HTTPStatus.NOT_FOUND
            )
            return
        self._send(HTTPStatus.OK, *found)

    def _guide_video(self, name: str) -> None:
        """A screen's video, its captions or its still (guide_videos.py), from this Mac only: a
        file of a screen the list names that matched its sha256, from one of its two folders.
        One range of bytes when one is asked (a video element asks), the whole file when what
        is asked is several or malformed, 416 past its end; anything else is 404."""
        from wavescribe import guide_videos

        app = self.server.hub.app
        opened = guide_videos.open_file(app.videos.data_dir, name) if app is not None else None
        if opened is None:
            self._json(
                {"error": "no such video on this Mac", "code": "not_found"}, HTTPStatus.NOT_FOUND
            )
            return
        fd, size, kind = opened
        with os.fdopen(fd, "rb") as f:
            asked = guide_videos.byte_range(self.headers.get("Range"), size)
            if asked == "unsatisfiable":
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first, last = asked if isinstance(asked, tuple) else (0, size - 1)
            self.send_response(HTTPStatus.PARTIAL_CONTENT if asked else HTTPStatus.OK)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(last - first + 1))
            self.send_header("Accept-Ranges", "bytes")
            if asked:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            f.seek(first)
            left = last - first + 1
            while left > 0 and (block := f.read(min(WRITE_SLICE, left))):
                self.wfile.write(block)
                left -= len(block)

    def _sound(self, path: str) -> None:
        """One of Wavescribe's alert sounds (alerts/sound.py), for the Play buttons beside the
        Alert sound setting: on this machine only, where the setting is, and cached as the
        page's assets are (the files change only with the package). No header: an <audio>
        element can't send one, and playing it changes nothing."""
        from wavescribe.alerts import sound

        if not self._is_local():
            self._json(
                {"error": "the alert sounds play on the Wavescribe machine only"},
                HTTPStatus.FORBIDDEN,
            )
            return
        found = re.fullmatch(r"/api/sounds/([a-z-]+)\.wav", path)
        file = sound.wav(found[1]) if found and found[1] in sound.NAMES else None
        if file is None:
            self._json({"error": "no such sound"}, HTTPStatus.NOT_FOUND)
            return
        self._send(
            HTTPStatus.OK, file.read_bytes(), "audio/wav", "public, max-age=31536000, immutable"
        )

    def _send(
        self, status: HTTPStatus, body: bytes, content_type: str, cache: str = "no-store"
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        for start in range(0, len(body), WRITE_SLICE):
            self.wfile.write(body[start : start + WRITE_SLICE])

    def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = to_json(data).encode()
        self._send(status, body, "application/json; charset=utf-8")

    def _events(self) -> None:
        hub = self.server.hub
        try:
            q = hub.subscribe(lan=not self._is_local())
        except TooManyViewers:
            self._busy("too many pages on other machines are following along; try again later")
            return
        token = self.token_id
        ended = hub.hold(token, q)  # revoking the token it came with ends it
        if ended is None:
            hub.unsubscribe(q)
            self._unauthorised()
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(b"retry: 2000\n\n")
            self.wfile.flush()
            while True:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                if item is None or ended.is_set():
                    break
                event, data = item
                self.wfile.write(f"event: {event}\ndata: {data}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            hub.unsubscribe(q)
            hub.let_go(token, q)

    def _read_json(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY:  # rfile.read(-1) would wait for the connection to close
            raise ValueError("request too large" if length > 0 else "bad Content-Length")
        return jsonsafe.loads(self.rfile.read(length) or b"{}")

    def _ask(self) -> None:
        """A question in, the answer out as Server-Sent Events while the LLM writes it."""
        hub = self.server.hub
        reason = hub.ask_unavailable()
        if reason:  # with its code, as a digest's refusal: no_llm when no model writes here
            code = ask_code(reason)
            self._json({"error": reason, "code": code}, HTTPStatus.CONFLICT)
            return
        try:
            body = self._read_json()
            question = str(body.get("question", "")).strip()
            history = [(str(q), str(a)) for q, a in body.get("history", [])][-4:]
        except (ValueError, TypeError, AttributeError):
            self._json({"error": "expected {question, history}"}, HTTPStatus.BAD_REQUEST)
            return
        if not question:
            self._json({"error": "ask a question"}, HTTPStatus.BAD_REQUEST)
            return
        if not hub.asks.acquire(blocking=False):
            self._json(ASK_WAITING, HTTPStatus.TOO_MANY_REQUESTS)
            return
        events: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        released = threading.Event()

        def emit(name: str, data: dict[str, Any]) -> None:
            events.put((name, data))
            if name in ("done", "error") and not released.is_set():
                released.set()
                hub.asks.release()

        assert hub.asker is not None
        halt: list[str] = []  # why the question stops early: the page closed, or its time is up
        stop = lambda: halt[0] if halt else None  # noqa: E731
        if not hub.asker.ask(question, history, emit, exports=self._exports(), stop=stop):
            released.set()
            hub.asks.release()
            self._json(ASK_MODEL_FULL, HTTPStatus.CONFLICT)
            return
        self.ask_stream(events, halt)

    def ask_stream(
        self,
        events: queue.Queue[tuple[str, dict[str, Any]]],
        halt: list[str],
        shown: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        """A question's answer as Server-Sent Events while the model writes it (the page's,
        and ``/api/v1/ask``'s when asked for them): ``waiting`` with what it waits for, when
        known, until it begins, then each event as the asker emits it (``plan``, ``sources``,
        the words as written in ``text``, then ``done`` or ``error``), each one's data as
        ``shown`` gives it. After ``ASK_TIMEOUT_S`` an ``error`` (code ``timeout``) ends it, and
        ``halt`` stops the model at its next word; so does a reader going away (``GONE``)."""
        hub = self.server.hub
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        deadline = time.monotonic() + ASK_TIMEOUT_S
        started = finished = False
        told: str | None = None  # what the "waiting" event last said

        def send(name: str, data: dict[str, Any]) -> None:
            data = data if shown is None else shown(data)
            self.wfile.write(f"event: {name}\ndata: {to_json(data)}\n\n".encode())

        def waiting() -> None:  # before the answer begins: what it waits for, when known
            nonlocal told
            says = hub.model_loading()
            if says is not None and says != told:
                send("waiting", {"says": says})
                told = says

        try:
            self.wfile.write(b": queued\n\n")
            waiting()
            self.wfile.flush()
            while (left := deadline - time.monotonic()) > 0:
                try:
                    name, data = events.get(timeout=min(left, 10 if started else ASK_LOOK_S))
                except queue.Empty:
                    self.wfile.write(b": waiting\n\n")  # a page that closed is found here
                    if not started:
                        waiting()
                    self.wfile.flush()
                    continue
                started = True
                send(name, data)
                self.wfile.flush()
                if name in ("done", "error"):
                    finished = True
                    return
            halt.append(TIME_UP)  # the model stops at its next word, and frees the slot
            send("error", {"error": ask_time_up(started), "code": "timeout"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            if not finished and not halt:  # the page closed: nobody reads the rest
                halt.append(GONE)

    def _search(self, q: str, station_id: str | None) -> None:
        store = self.server.hub.store
        if store is None:
            self._json({"error": "search needs the store (started with --no-store)"}, 409)
            return
        found = store.search(q[:200], station_id=station_id, limit=60, exports=self._exports())
        self._json(self.server.hub.labelled(found))

    def _catches(self, query: dict[str, str]) -> None:
        """What watches caught and kept (radio/watch.py), newest first, with their words. For
        another machine only what may leave this one, and none of the user's notes."""
        hub = self.server.hub
        try:
            args = feed.catch_filter(query)
        except ValueError as e:
            self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            return
        if hub.store is None:
            self._json({"catches": []})
            return
        rows = hub.store.catches(**args, exports=self._exports())
        if self._is_local() and hub.app is not None:
            from wavescribe.radio.watch import with_notes

            with_notes(rows, hub.app.radio.catalog.notes())
        self._json({"catches": rows})

    def _cap(self, alert_id: str) -> None:
        from wavescribe.alerts.cap import to_cap

        hub, row_id = self.server.hub, _row_id(alert_id)
        alert = hub.store.alert(row_id) if hub.store and row_id is not None else None
        if alert is None:
            self._send(HTTPStatus.NOT_FOUND, b"no such alert", "text/plain")
            return
        leaving = self._exports()
        if leaving is not None:
            alert = leaving.alert(alert)
            if alert is None:
                self._send(HTTPStatus.NOT_FOUND, b"no such alert", "text/plain")
                return
        names = {s.id: s.name for s in hub.config.stations}
        body = to_cap(alert, station_names=names).encode()
        self._send(HTTPStatus.OK, body, "application/xml; charset=utf-8")

    def _decoded(self, segment: str) -> bytes | None:
        """One archived utterance as PCM, or None once the reason was sent. Each decode is an
        ffmpeg process, so other machines get only so many at a time."""
        hub = self.server.hub
        path = self._audio_file(segment)
        if path is None or hub.store is None or hub.store.archive is None:
            self._send(HTTPStatus.NOT_FOUND, b"no audio kept for this moment", "text/plain")
            return None
        limited = not self._is_local()
        if limited and not hub.decodes.acquire(blocking=False):
            self._busy("busy with other viewers' recordings; try again in a moment")
            return None
        try:
            return hub.store.archive.decode(path)
        except Exception as e:  # noqa: BLE001 - a segment that can't be decoded answers 500 and is logged, whatever the decoder raised
            log.warning("decoding segment %s failed: %s", segment, e)
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, b"could not decode", "text/plain")
            return None
        finally:
            if limited:
                hub.decodes.release()

    def _replay(self, segment: str) -> None:
        """One archived utterance, decoded to the same raw PCM the live player takes."""
        pcm = self._decoded(segment)
        if pcm is not None:
            self._send(HTTPStatus.OK, pcm, f"audio/L16;rate={SAMPLE_RATE};channels=1")

    def _wav(self, segment: str) -> None:
        """One archived utterance as a WAV file: the ``audio_url`` in feed events and webhooks."""
        import struct

        pcm = self._decoded(segment)
        if pcm is None:
            return
        header = (
            b"RIFF"
            + struct.pack("<I", 36 + len(pcm))
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16)
            + b"data"
            + struct.pack("<I", len(pcm))
        )
        self._send(HTTPStatus.OK, header + pcm, "audio/wav")

    def _refuse_audio(self, status: HTTPStatus, said: str) -> None:
        """``/audio/<id>.pcm`` has nothing to play: one sentence, which the page shows as it is
        and doesn't ask again after (a refusal isn't a dropped connection)."""
        self._send(status, said.encode(), "text/plain; charset=utf-8")

    def _not_playing(self, station_id: str) -> str:
        """Why a station has no sound to play: it isn't on, or, kept on, why it waits (the
        sentence the stations view says, ``Keeper.words``)."""
        hub = self.server.hub
        if station_id == EAR_ID:
            return "Nothing plays by hand just now: press Hear it to hear a frequency."
        if station_id.startswith(TRIAL_PREFIX):
            return "That address isn't playing any more."
        station = next((s for s in hub.config.stations if s.id == station_id), None)
        if station is None:
            return "There is no such station here."
        keeper = getattr(hub.app, "keeper", None)
        why = None
        if keeper is not None and station_id in keeper.on:
            try:
                why = keeper.words(keeper.assignment()).get(station_id)
            except Exception:
                log.debug("why %s waits not read", station_id, exc_info=True)
        if why:
            return f"{station.name} isn't playing: it waits. {why}"
        return f"{station.name} isn't on: start it to hear it."

    def _audio(self, station_id: str) -> None:
        """Raw s16le mono PCM at SAMPLE_RATE until the listener leaves or the station stops."""
        hub = self.server.hub
        agent = self.headers.get("User-Agent", "?")
        app = hub.app
        live = station_id.startswith("live.") and app is not None
        live = live and getattr(app, "_live", None) is not None
        live = live and app.live.is_open(station_id[5:])
        ear = getattr(app, "_ear", None) if station_id == EAR_ID else None
        live = live or (ear is not None and ear.playing())
        # An address heard before it is kept (trials.py): its own tap, never the hub's.
        trials = getattr(app, "_trials", None) if station_id.startswith(TRIAL_PREFIX) else None
        trial_tap = trials.tap(station_id) if trials is not None else None
        live = live or trial_tap is not None
        if self._hidden_here(station_id):
            self._send(HTTPStatus.NOT_FOUND, b"no such station", "text/plain")
            return
        remote = next((s for s in hub.config.stations if s.id == station_id and s.remote), None)
        if remote is not None:
            self._refuse_audio(
                HTTPStatus.CONFLICT,
                f"{remote.name} comes as text from another machine: its sound stays there.",
            )
            return
        if not live and station_id not in hub.status().get("stations", {}):
            log.info("audio %s refused: station not running (%s)", station_id, agent)
            self._refuse_audio(HTTPStatus.CONFLICT, self._not_playing(station_id))
            return
        tap = trial_tap if trial_tap is not None else hub.tap(station_id)
        if tap.listeners >= MAX_LISTENERS:
            self._refuse_audio(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "It is playing on too many pages already: close one of them, "
                "then play it here again.",
            )
            return
        q = tap.add_listener()
        token = self.token_id
        ended = hub.hold(token, q)  # revoking the token it came with ends it
        if ended is None:
            tap.remove_listener(q)
            self._unauthorised()
            return
        log.info("audio %s: listener joined (%s)", station_id, agent)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"audio/L16;rate={SAMPLE_RATE};channels=1")
        self.send_header("X-Sample-Rate", str(SAMPLE_RATE))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        sent = 0
        try:
            while True:
                try:
                    block = q.get(timeout=30)
                except queue.Empty:
                    break  # no audio for 30 s: the station stalled; the page can retry
                if block is None or ended.is_set() or self._hidden_here(station_id):
                    break  # stopped, revoked, or retuned to radio that stays on this machine
                self.wfile.write(block)
                self.wfile.flush()
                sent += len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            tap.remove_listener(q)
            hub.let_go(token, q)
            log.info("audio %s: listener left after %.0f s", station_id, sent / 2 / SAMPLE_RATE)


class _Deadline(io.RawIOBase):
    """A connection's reads, each bounded by the time left until ``deadline`` as well as by the
    per-read timeout. ``start`` sets the deadline for the next request; writes keep the per-read
    timeout alone, so the streams go on as long as the other side reads them."""

    def __init__(self, raw: Any, sock: socket.socket, timeout: float, allowed_s: float) -> None:
        super().__init__()
        self.raw, self.sock, self.timeout, self.allowed_s = raw, sock, timeout, allowed_s
        self.deadline = math.inf

    def start(self) -> None:
        self.deadline = time.monotonic() + self.allowed_s

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int | None:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long to arrive")
        self.sock.settimeout(min(self.timeout, left))
        try:
            return self.raw.readinto(buffer)
        finally:
            self.sock.settimeout(self.timeout)

    def close(self) -> None:
        if not self.closed:
            self.raw.close()
        super().close()


def _wake(q: queue.Queue[Any]) -> None:
    """Put None on a stream's queue, making room if it is full, so its reader stops waiting."""
    while True:
        try:
            q.put_nowait(None)
            return
        except queue.Full:
            with contextlib.suppress(queue.Empty):
                q.get_nowait()


def _row_id(text: str) -> int | None:
    """A row id from a URL, or None when it isn't one. ASCII digits only: str.isdigit() alone
    also passes characters such as "²", which int() then refuses."""
    return int(text) if text.isascii() and text.isdigit() else None


def _moment(text: str) -> float | None:
    """A moment from a URL, in seconds since 1970 (``1772614800``, ``1772614800.5``), or None
    when it isn't one."""
    return float(text) if MOMENT.fullmatch(text) else None


def _zone(name: str) -> tzinfo | None:
    """The time zone of an IANA name (``Europe/Paris``, ``UTC``), or None when this machine
    doesn't know it."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not TZ_NAME.fullmatch(name):
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def _topic_languages(app: Any) -> list[str] | None:
    """``topic_languages`` in ``/api/state``: the languages (primary subtags) in which a rule
    that listens for topics has a word list, so the page can say when none of the running
    stations is in one of them and such rules can't match. None when no rule that is on
    listens for topics, or alerts are off."""
    alerter = getattr(app, "alerter", None)
    if alerter is None:
        return None
    rules = alerter.config.rules
    topics = {topic for rule in rules.rules for topic in rule.topics}
    if not topics:
        return None
    return sorted(lang for lang, pack in rules.packs.items() if topics & set(pack.topics))


def _ask_fields(reason: str | None) -> dict[str, str | None]:
    """``ask`` (why questions can't be asked here, None when they can) and its ``ask_code``."""
    return {
        "ask": reason,
        "ask_code": None if reason is None else ask_code(reason),
    }


def _loopback(host: str) -> bool:
    return host in ("127.0.0.1", "::1") or host.startswith("::ffff:127.")


@functools.cache
def _own_names() -> frozenset[str]:
    """This machine's own names, as a browser on it may use them."""
    name = socket.gethostname().lower()
    short = name.split(".")[0]
    return frozenset({name, short, f"{short}.local"})


def check_port(host: str, port: int) -> None:
    """Fail early if some socket listens on ``port``, on any address (``ports.taken``): on macOS
    the page's socket would bind beside one on the wildcard address and take its local
    connections. The system's table of sockets says; nothing connects."""
    ports.check(host, port)


class WebServer(ThreadingHTTPServer):
    daemon_threads = True
    # Connections waiting to be taken: socketserver's 5 is passed by two tabs opening at once or
    # a reload while the event stream reconnects, and macOS resets the rest. The system caps it
    # (kern.ipc.somaxconn, 128 by default), so asking for that much costs nothing.
    request_queue_size = socket.SOMAXCONN

    def __init__(
        self,
        address: tuple[str, int],
        hub: WebHub,
        behind_proxy: bool = False,
        *,
        public_read: bool = False,
        remote_ask: bool = False,
        control_key: str | None = None,
    ) -> None:
        super().__init__(address, Handler)
        self.hub = hub
        self.behind_proxy = behind_proxy
        self.control_key = control_key  # this machine's commands carry it (wavescribe.control)
        self.public_read = public_read  # through a proxy, the page's reads need no token
        self.remote_ask = remote_ask  # other machines may ask the local model
        self._remote_lock = threading.Lock()
        # Open connections from other machines; True for those past the limit.
        self._remote: dict[socket.socket, bool] = {}

    def process_request(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        """A thread per connection, as the base class does it, but only so many for other
        machines: past MAX_REMOTE_CONNECTIONS a few more get a thread just to be told to come
        back (``Handler._admit``), and beyond those a connection is closed unanswered. Nothing
        was read from it yet, so it is another machine's by its address alone."""
        if self.behind_proxy or not _loopback(client_address[0]):
            with self._remote_lock:
                open_now = len(self._remote)
                room = open_now < MAX_REMOTE_CONNECTIONS + MAX_REMOTE_REFUSALS
                if room:
                    self._remote[request] = open_now >= MAX_REMOTE_CONNECTIONS
            if not room:
                self.shutdown_request(request)
                return
        super().process_request(request, client_address)

    def shutdown_request(self, request: socket.socket) -> None:
        with self._remote_lock:
            self._remote.pop(request, None)
        super().shutdown_request(request)

    def count_remote(self, request: socket.socket) -> None:
        """Count a connection from this machine's address as another machine's, once a request
        on it shows it is (a proxy here forwarded it): past the limit, it is told to come back."""
        with self._remote_lock:
            if request not in self._remote:
                self._remote[request] = len(self._remote) >= MAX_REMOTE_CONNECTIONS

    def over_limit(self, request: socket.socket) -> bool:
        """Whether this connection is one of those past the limit for other machines."""
        with self._remote_lock:
            return self._remote.get(request, False)


def serve(
    app: App,
    *,
    host: str,
    port: int,
    on_ready: Any = None,
    behind_proxy: bool = False,
    public_read: bool = False,
    remote_ask: bool = False,
    control_key: str | None = None,
    auto: AutoPort | None = None,
) -> None:
    """Run ``app`` (``wavescribe.app.App``) with its page until Ctrl-C. With ``auto``, ``port``
    is the one ``--port auto`` chose: if it was taken meanwhile, the next free one is used.
    ``app.port`` is the page's port once it listens."""

    def make(at: int) -> WebServer:
        return WebServer(
            (host, at),
            app.hub,
            behind_proxy,
            public_read=public_read,
            remote_ask=remote_ask,
            control_key=control_key,
        )

    server = bind(make, host, port, auto)
    app.port = port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True, name="web").start()
    app.start_sampling()
    if on_ready is not None:
        local = host in ("127.0.0.1", "::1", "0.0.0.0", "::")
        on_ready(f"http://{'localhost' if local else host}:{port}/")
    try:
        app.run()
    finally:
        server.shutdown()
        server.server_close()  # it doesn't listen from here: the ready file goes next
        time.sleep(0.1)


def bind(make: Any, host: str, port: int, auto: AutoPort | None = None) -> WebServer:
    """The page's socket, bound and listening; ``make(port)`` builds the server, with
    SO_REUSEADDR as servers usually bind, so connections of a run that just stopped don't hold
    the port.

    A fixed port is refused (PortInUseError) when some socket listens on it (``ports.check``),
    or when another one listens there too once the page's socket does (``ports.shared``: a
    program that started meanwhile). Under ``--port auto`` such a port is skipped for the next
    free one (``ports.choose``)."""
    tried: set[int] = set()
    while True:
        if auto is None:
            ports.check(host, port)
        if port not in tried and (auto is None or not ports.taken(host, port)):
            try:
                server = make(port)
            except OSError as e:
                if e.errno != errno.EADDRINUSE:
                    raise
                if auto is None:
                    raise PortInUseError(f"port {port} is already in use on {host}") from e
            else:
                if not ports.shared(host, port):
                    return server
                server.server_close()
                if auto is None:
                    raise PortInUseError(f"port {port} is already in use on {host}")
        tried.add(port)
        port = ports.choose(host, auto, frozenset(tried))


def access_line(
    host: str, *, behind_proxy: bool = False, public_read: bool = False, remote_ask: bool = False
) -> str:
    """One line for ``serve`` to print at start: who can read what, and who can ask."""
    if behind_proxy:
        who = (
            "through the proxy, anyone can read the page (what was said, alerts, audio) and "
            "what was said through /api/v1 without a token (--public-read); the feed needs a "
            "token"
            if public_read
            else "through the proxy, reading the page (what was said, alerts, audio), what was "
            "said through /api/v1 and the feed needs a feed token with the read scope"
        )
    elif host in LOOPBACK_NAMES or host == "localhost":
        return "Access: only this machine can open the page."
    else:
        who = (
            "devices on the network read the page (what was said, alerts, audio) and what was "
            "said through /api/v1 without a token; the feed needs one once a token exists"
        )
    ask = (
        "other machines may ask the local model (--allow-remote-ask)"
        if remote_ask
        else "only this machine may ask questions (--allow-remote-ask lets others)"
    )
    return f"Access: {who}; {ask}."


def lan_urls(port: int) -> list[str]:
    """Addresses other devices on the LAN can use: the mDNS name and its private IPv4 addresses.

    Resolving our own ``.local`` name returns the addresses mDNS advertises, which are the real
    LAN interfaces; asking for the default route instead would pick a VPN tunnel when one is up.
    """
    name = socket.gethostname()
    if not name or name == "localhost":
        return []
    name = name if name.endswith(".local") else name + ".local"
    urls = [f"http://{name}:{port}/"]
    try:
        infos = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return urls  # mDNS unavailable: the name may still work from the phones
    ips = sorted({str(info[4][0]) for info in infos})
    for ip in ips:
        addr = ipaddress.ip_address(ip)
        if addr.is_private and not addr.is_loopback and not addr.is_link_local:
            urls.append(f"http://{ip}:{port}/")
    return urls


def reachable_urls(host: str, port: int) -> list[str]:
    """Where other devices reach a page listening on ``host``: on every address (``--lan``),
    this machine's LAN name and private addresses (``lan_urls``); on one address (``--host``),
    that one alone, as the others don't answer; on this machine only, none."""
    if host in LOOPBACK_NAMES:
        return []
    if host in ports.WILDCARD:
        return lan_urls(port)
    return [f"http://{f'[{host}]' if ':' in host else host}:{port}/"]
