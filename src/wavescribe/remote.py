# SPDX-License-Identifier: Apache-2.0
"""Remote stations: another Wavescribe's station, followed through its text feed.

A station with ``remote = "http://other-mac.local:8765"`` and ``remote_station = "example-fm"``
subscribes to that machine's ``/feed/v1/events`` (Server-Sent Events) and hands every
utterance to the local pipeline (``Pipeline.ingest``): it is stored, searched, asked about and
run through the local rules like a local station, and translated here into languages the other
machine didn't provide. No audio crosses, and no model runs here for it.

Machines behind NAT can push instead: an output on the other machine pointed at our
``/feed/v1/ingest`` creates ``remote = "push"`` stations here on first sight (``App.ingest``).

Either way the other machine isn't trusted to be right: every event is checked field by field
before it is taken (``read_utterance``), and what is read from a feed is bounded. Events carry
their station's privacy class (radio/bandplan.py), and the text is kept, quoted and passed on
here by that class.

Reconnects back off from 2 s to 60 s and resume after the last utterance seen (the feed's
``Last-Event-ID``), or, after a restart, from the time of the last utterance stored for the
station. A sender whose clock runs fast then replays what was stored in the minutes before
it; those are recognised by their words and length and skipped. The stream replays ``PAGE``
lines at most, so what was missed is first read a page at a time (``/feed/v1/utterances``)
while the pages come full.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import email.utils
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from wavescribe import __version__, httpclient, jsonsafe
from wavescribe.asr import Transcript
from wavescribe.asr.recheck import MAX_WAIT_S as RECHECK_WAIT_S
from wavescribe.config import _BCP47, Station
from wavescribe.events import Seen, resume_point
from wavescribe.log import event
from wavescribe.pipeline import MT_STALE_S, Result
from wavescribe.radio.bandplan import PRIVACY, stricter_kind
from wavescribe.retry import Backoff
from wavescribe.segment import Utterance

log = logging.getLogger(__name__)

READ_TIMEOUT_S = 45.0  # the feed sends a keepalive every 15 s
_OPENER = httpclient.opener()
# An utterance event is a few kilobytes. A feed that sends a megabyte without ending a line or
# an event isn't one, and reading on would hold whatever it sends in memory.
MAX_EVENT_BYTES = 1024 * 1024
# Lines in a page of what a follower missed: as many as the feed's stream replays at once
# (web/feed.py REPLAY_MAX). A page of lines of a few kilobytes is a few megabytes; one larger
# than this isn't held, and the stream replays from there.
PAGE = 1000
MAX_PAGE_BYTES = 32 * 1024 * 1024
# How long after it was heard a line may still be unfinished over there: Whisper's second
# opinion waits at most RECHECK_WAIT_S for its turn and a translation MT_STALE_S, and each then
# takes its time. A catch-up leaves lines heard since to the stream, which sends each once it
# is finished.
SETTLE_S = 2 * (RECHECK_WAIT_S + MT_STALE_S)


# What an utterance from another machine may hold. That machine can be faulty or hostile, and
# what is taken is stored, shown to every viewer and sent on, so nothing is taken on trust.
MAX_EVENT_AGE_S = 7 * 86400.0  # catching up after a week away still works; older is a bad clock
# Machines that run for weeks with no internet have nothing to set their clocks by, and drift
# apart. A time up to this far ahead of ours is a sender whose clock runs fast: its text is
# taken and stored as heard when it arrived, so no stored time is ever in the future, which
# ordering and pruning rely on. Further ahead, the clock is wrong rather than drifting.
SENDER_CLOCK_DRIFT_S = 600.0
MAX_DURATION_S = 600.0  # the segmenter cuts at 20 s
MAX_TEXT_CHARS = 4000  # 20 s of speech is a few hundred characters
MAX_NAME_CHARS = 120
MAX_TAG_CHARS = 35  # the longest tag BCP-47 asks software to handle
MAX_TRANSLATIONS = 32
# The ASR checks' few, and one per translation left out ("untranslated:<tag>:<why>").
MAX_FLAGS = 16 + MAX_TRANSLATIONS
MAX_FLAG_CHARS = 64
# A line passes from machine to machine (a place pushes to a central server, which pushes on).
# Each event names the machines it passed through (``via``) and the one sending it
# (``node.id``). One that passed through this machine before is an echo; past MAX_HOPS it is
# going round in a loop of machines that don't know each other's ids.
MAX_HOPS = 8
MAX_ID_CHARS = 64


class BadEvent(ValueError):
    """An event from another machine that isn't taken. The message names the field and never
    quotes its value, so it can be counted and logged as it is."""


@dataclass(frozen=True)
class Heard:
    """An ``utterance`` event from another machine, checked: every field has its type and
    lies within the limits above."""

    station_id: str  # over there
    station_name: str | None
    station_language: str | None
    privacy: str | None  # the station's class over there; None: the sender didn't say
    node: str | None
    seq: int
    t_start: float
    duration: float
    language: str | None
    text: str
    translations: Mapping[str, str]
    flags: tuple[str, ...]
    node_id: str | None = None  # the sending machine's id
    via: tuple[str, ...] = ()  # the machines it passed through before the sender

    @property
    def path(self) -> tuple[str, ...]:
        """Every machine it passed through, the sender last."""
        return (*self.via, self.node_id) if self.node_id else self.via

    def refused_by(self, node_id: str | None) -> str | None:
        """Why the machine ``node_id`` doesn't take it, or None when it does."""
        if node_id and node_id in self.path:
            return "it passed through here before"
        if len(self.path) > MAX_HOPS:
            return f"it passed through more than {MAX_HOPS} machines"
        return None


def read_utterance(ev: object, *, now: float | None = None) -> Heard:
    """Check an ``utterance`` event, pushed to us or read from a feed we follow. It is taken
    whole or not at all (``BadEvent``): a sender whose numbers can't be trusted has no claim on
    the rest. A missing time means "as it arrived", and so does one ahead of our clock by
    no more than ``SENDER_CLOCK_DRIFT_S``; any other time, when given, has to be one."""
    if not isinstance(ev, dict):
        raise BadEvent("the event is not an object")
    now = time.time() if now is None else now
    station, node = _object(ev, "station"), _object(ev, "node")
    station_id = _string(station.get("id"), "station.id", MAX_NAME_CHARS)
    text = _string(ev.get("text"), "text", MAX_TEXT_CHARS)
    if station_id is None or text is None:
        raise BadEvent(f"{'text' if station_id else 'station.id'} is missing")
    # The class is the sender's statement. A sender that says nothing is taken to send what
    # may be passed on (broadcast); one that sends radio that isn't broadcast must say so.
    privacy = _string(station.get("privacy"), "station.privacy", MAX_NAME_CHARS)
    if privacy is not None and privacy not in PRIVACY:
        privacy = "private"  # a class this version doesn't know: the strictest reading
    seq, duration = ev.get("id"), ev.get("duration")
    t_start = ev.get("t_start")
    if t_start is not None:
        t_start = _number(t_start, "t_start", now - MAX_EVENT_AGE_S, now + SENDER_CLOCK_DRIFT_S)
    raw = ev.get("translations") or {}
    if not isinstance(raw, dict) or len(raw) > MAX_TRANSLATIONS:
        raise BadEvent(f"translations is not an object of at most {MAX_TRANSLATIONS} languages")
    translations = {}
    for key, value in raw.items():
        lang = _tag(key, "translations")
        said = _string(value, "translations", MAX_TEXT_CHARS)
        if lang and said:
            translations[lang] = said
    flags = ev.get("flags") or []
    if not isinstance(flags, list) or len(flags) > MAX_FLAGS:
        raise BadEvent(f"flags is not a list of at most {MAX_FLAGS}")
    via = ev.get("via") or []
    if not isinstance(via, list) or len(via) > 2 * MAX_HOPS:
        raise BadEvent(f"via is not a list of at most {2 * MAX_HOPS}")
    return Heard(
        station_id=station_id,
        station_name=_string(station.get("name"), "station.name", MAX_NAME_CHARS),
        station_language=_tag(station.get("language"), "station.language"),
        privacy=privacy,
        node=_string(node.get("name"), "node.name", MAX_NAME_CHARS),
        seq=0 if seq is None else int(_number(seq, "id", 0, 2**63 - 1, whole=True)),
        t_start=now if t_start is None else min(t_start, now),
        duration=0.0 if duration is None else _number(duration, "duration", 0, MAX_DURATION_S),
        language=_tag(ev.get("language"), "language"),
        text=text,
        translations=translations,
        flags=tuple(f for f in (_string(v, "flags", MAX_FLAG_CHARS) for v in flags) if f),
        node_id=_string(node.get("id"), "node.id", MAX_ID_CHARS),
        via=tuple(i for i in (_string(v, "via", MAX_ID_CHARS) for v in via) if i),
    )


def _object(ev: dict[str, Any], key: str) -> dict[str, Any]:
    value = ev.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise BadEvent(f"{key} is not an object")
    return value


def _string(value: object, what: str, limit: int) -> str | None:
    """A string within its limit; None when it is absent or empty."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise BadEvent(f"{what} is not a string of at most {limit} characters")
    if not value.isascii():
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            # JSON can spell half of a surrogate pair ("\ud800"). It is not text: neither the
            # database nor ui.toml can hold it.
            raise BadEvent(f"{what} is not Unicode text") from None
    return value


def _tag(value: object, what: str) -> str | None:
    tag = _string(value, what, MAX_TAG_CHARS)
    if tag is not None and not _BCP47.fullmatch(tag):
        raise BadEvent(f"{what} is not a BCP-47 language tag (such as fr, es-MX or pt-BR)")
    return tag


def _number(value: object, what: str, low: float, high: float, *, whole: bool = False) -> float:
    # JSON as Python reads it has NaN and Infinity, and integers of any size. NaN fails every
    # comparison and the infinities one of them; the comparison is made before any conversion,
    # since float() of a huge integer raises. A bool is an int to isinstance, and isn't one here.
    kinds = int if whole else int | float
    if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
        raise BadEvent(f"{what} is not a number within its range")
    return float(value)


def held_as(said: str, station: Station) -> str:
    """The class a remote station's text is handled by when its sender says ``said``: that,
    unless the station's config gives a stricter one (``privacy`` in stations.toml, or the
    person's choice), by ``stricter_kind``: a station set private stays so when its sender
    says digital."""
    return stricter_kind(said, station.privacy_set or said)


def to_result(heard: Heard, station: Station, *, clock_ahead_s: float = 0.0) -> Result:
    """A checked utterance from another machine as a pipeline result for ``station`` (ours).
    The result's station has the class the sender gave, or the stricter one its config gives:
    what is kept of it, whether alerts quote it and whether it is sent on then follow that
    class as for a station heard here. ``clock_ahead_s``: how far the sender's clock runs ahead
    of ours, when its answer said (``_ahead_of``)."""
    if heard.privacy is not None and held_as(heard.privacy, station) != station.privacy:
        station = replace(station, privacy=held_as(heard.privacy, station))
    utt = Utterance(
        station.id,
        heard.seq,
        np.zeros(0, dtype=np.float32),
        heard.t_start,
        heard.t_start + heard.duration,
        time.time(),
        sent_s=heard.duration,
    )
    node = heard.node or "remote"
    transcript = Transcript(heard.text, heard.language or station.language, f"remote:{node}")
    result = Result(
        station, utt, transcript, translations=dict(heard.translations), flags=heard.flags
    )
    result.translations_model = f"remote:{node}" if heard.translations else None
    result.asr_done_at = time.time()
    result.clock_ahead_s = clock_ahead_s
    return result


def _ahead_of(resp: Any) -> float:
    """How far the sender's clock runs ahead of ours (negative: behind), as its answer's
    ``Date`` says; 0 when it doesn't. The times of the lines it sends are on its clock."""
    headers = getattr(resp, "headers", None)
    said = headers.get("Date") if headers is not None else None
    if said:
        with contextlib.suppress(TypeError, ValueError, OverflowError):
            at = email.utils.parsedate_to_datetime(said)
            return (at if at.tzinfo else at.replace(tzinfo=dt.UTC)).timestamp() - time.time()
    return 0.0


def _settled(lines: list[str], before: float) -> list[str]:
    """A catch-up page's lines up to the first heard at ``before`` or later (on the sender's
    clock): that one may still be in flight there, without its translations or with words
    Whisper is to check, and taken so it would keep its finished version out (``Seen``)."""
    for i, line in enumerate(lines):
        try:
            ev = jsonsafe.loads(line)
        except ValueError:
            continue
        at = ev.get("t_start") if isinstance(ev, dict) else None
        if isinstance(at, int | float) and not isinstance(at, bool) and at >= before:
            return lines[:i]
    return lines


def feed_lines(resp: Any) -> Iterator[bytes]:
    """The lines of a feed response, none longer than ``MAX_EVENT_BYTES``: a longer one is an
    error (``ValueError``) and what was read of it is dropped."""
    while line := resp.readline(MAX_EVENT_BYTES + 1):
        if len(line) > MAX_EVENT_BYTES:
            raise ValueError("the feed sent a line too long to be an event")
        yield line


def sse_events(lines: Iterator[bytes]) -> Iterator[tuple[str, str, str | None]]:
    """(event, data, id) from a Server-Sent Events byte stream. An event whose data lines add
    up to more than ``MAX_EVENT_BYTES`` is an error (``ValueError``)."""
    name, data, size, last_id = "message", [], 0, None
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        if not line:
            if data:
                yield name, "\n".join(data), last_id
            name, data, size = "message", [], 0
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            name = value
        elif field == "data":
            size += len(raw)
            if size > MAX_EVENT_BYTES:
                raise ValueError("the feed sent an event too large to be one")
            data.append(value)
        elif field == "id":
            last_id = value


class RemoteFollower:
    """Follows one remote station on its own thread until closed."""

    def __init__(
        self,
        station: Station,
        ingest: Callable[[Result], None],
        *,
        since: float | None = None,
        stored: Iterable[tuple[str, float]] = (),
        opener: Callable[..., Any] | None = None,
        sleep: Callable[[float], bool] | None = None,
        node_id: str | None = None,
    ) -> None:
        self.station = station
        self._ingest = ingest
        self._since = since
        # (text, duration) of what was stored here in the SENDER_CLOCK_DRIFT_S before ``since``.
        # A sender whose clock runs fast had those stored as they arrived, behind its own times,
        # so asking it from ``since`` replays them; they are skipped until it gives an id.
        self._stored = Counter((text, round(duration, 1)) for text, duration in stored)
        self._seen = Seen()  # what a resume sends again is taken once
        self.repeated = 0  # replayed events skipped as already stored or taken
        self._open = opener or _OPENER.open  # never follows a redirect: the token stays here
        self._node_id = node_id  # this machine: a line that passed through it is an echo
        self.upstream: tuple[str, ...] = ()  # the machines the last line taken passed through
        self.looped = 0  # lines refused for having passed through here or too many machines
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self.last_id: str | None = None
        self.clock_ahead_s = 0.0  # the sender's clock, ahead of ours, as its latest answer said
        self.connected = False
        self.reconnects = 0
        self.received = 0
        self.skipped = 0  # events that weren't taken: not JSON, or a value out of bounds
        self.last_data_at: float | None = None
        self.started_at = time.time()
        self.error: str | None = None
        self._resp: Any = None
        # Held while the response is handed over, shut down by close() or closed by this
        # follower's thread: its connection is never shut down after being closed (the file
        # descriptor may then be another connection's).
        self._resp_lock = threading.Lock()
        self._noted = False  # a skipped event was logged on this connection
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"remote-{station.id}")
        self._thread.start()

    @property
    def closed(self) -> bool:
        return self._stop.is_set()

    def close(self) -> None:
        """Stop following, at once. The read the thread is in ends now, not with the feed's
        next line (a keepalive comes every 15 s; a feed gone quiet, READ_TIMEOUT_S): its
        connection is shut down, and the thread closes the response and ends."""
        self._stop.set()
        with self._resp_lock:
            if self._resp is not None:
                httpclient.interrupt(self._resp)

    def url(self) -> str:
        q = {"stations": self.station.remote_station or "", "events": "utterance"}
        if self.last_id is None and self._since:
            q["since"] = f"{self._since:.3f}"
        # The token goes in the Authorization header only: a URL is written to logs, here and
        # on any proxy in between.
        return f"{self.station.remote}/feed/v1/events?{urllib.parse.urlencode(q)}"

    def _run(self) -> None:
        backoff = Backoff(2.0, 60.0)
        while not self._stop.is_set():
            taken = self.received
            try:
                self._follow()
            except (OSError, ValueError, urllib.error.URLError) as e:
                self.error = str(getattr(e, "reason", e))[:200]
            except Exception:
                # This thread is the station: whatever a feed makes the code here or behind
                # ``ingest`` raise, it is logged and the feed is tried again. Closing still
                # ends the loop, through the stop flag.
                log.exception("following %s failed; reconnecting", self.station.id)
                self.error = "an unexpected error (see the log)"
            finally:
                self.connected = False
                self._let_go()
            if self._stop.is_set():
                break
            if self.received > taken:
                backoff.worked()  # the feed worked: the next wait starts short again
            self.reconnects += 1
            wait_s = backoff.failed()
            event(
                log,
                "remote_reconnect",
                level=logging.WARNING,
                station=self.station.id,
                error=self.error,
                wait_s=wait_s,
            )
            if self._sleep(wait_s):
                break

    def _follow(self) -> None:
        headers = {"User-Agent": f"wavescribe/{__version__}"}
        if self.station.remote_token:
            headers["Authorization"] = f"Bearer {self.station.remote_token}"
        self._noted = False
        self._catch_up(headers)
        if self._stop.is_set():
            return
        headers["Accept"] = "text/event-stream"
        if self.last_id:
            headers["Last-Event-ID"] = self.last_id
        resp = self._connect(urllib.request.Request(self.url(), headers=headers))
        if resp is None:
            return
        event(log, "remote_connect", station=self.station.id, url=self.station.remote)
        by_time = self.last_id is None  # resumed from a time, not an id: may replay what's here
        if not by_time:
            self._stored.clear()
        for name, data, last_id in sse_events(feed_lines(resp)):
            if self._stop.is_set():
                return
            # Ids are resume points (events.resume_point). Anything else isn't sent back as
            # Last-Event-ID: a header the HTTP client refuses would fail every reconnect.
            if last_id and resume_point(last_id) is not None:
                self.last_id = last_id
            if name == "utterance":
                self._take(data, by_time)
        raise OSError("the feed ended")

    def _connect(self, req: urllib.request.Request) -> Any:
        """The response to ``req``, held where ``close`` can end its read; None when closed
        meanwhile. An answer other than 200 is an error (``OSError``)."""
        resp = self._open(req, timeout=READ_TIMEOUT_S)
        self.clock_ahead_s = _ahead_of(resp)  # from its latest answer, a page or the stream
        with self._resp_lock:
            self._resp = resp
        if self._stop.is_set():  # closed while connecting: close() may not have seen it
            return None
        status = getattr(resp, "status", 200)
        if status != 200:
            raise OSError(f"HTTP {status}")
        self.connected, self.error = True, None
        return resp

    def _catch_up(self, headers: dict[str, str]) -> None:
        """What the feed kept after the resume point, taken a page of ``PAGE`` lines at a time
        while the pages come full: the stream replays one such page, and what lies past it
        would wait for the next reconnect. The first page that isn't full is left to the
        stream, which replays it with the lines still in flight once they finish, and so are the
        lines heard in the last ``SETTLE_S`` (``_settled``). Nothing to catch up on when
        following from now (no id or time to resume from)."""
        while not self._stop.is_set():
            station = self.station.remote_station or ""
            q = {"stations": station, "limit": str(PAGE), "format": "ndjson"}
            start = resume_point(self.last_id)
            if start is not None:
                # From the low mark alone: the feed counts a page before it leaves out the ids
                # a live id lists above it, so a page asked with them comes back short. What
                # was taken already is skipped by its id (``_seen``).
                q["since_id"] = str(start[0])
            elif self._since:
                q["since"] = f"{self._since:.3f}"
            else:
                return
            url = f"{self.station.remote}/feed/v1/utterances?{urllib.parse.urlencode(q)}"
            accept = {**headers, "Accept": "application/x-ndjson"}
            resp = self._connect(urllib.request.Request(url, headers=accept))
            if resp is None:
                return
            lines, size = [], 0
            there = time.time() + self.clock_ahead_s
            try:
                for line in feed_lines(resp):
                    size += len(line)
                    if size > MAX_PAGE_BYTES:
                        return  # too much to hold: the stream replays from here
                    if line.strip():
                        lines.append(line.decode("utf-8", errors="replace"))
            finally:
                self._let_go()
            if len(lines) < PAGE:
                return
            lines = _settled(lines, there - SETTLE_S)
            if not lines:
                return
            try:
                last = jsonsafe.loads(lines[-1])
            except ValueError:
                return
            last_seg = last.get("id") if isinstance(last, dict) else None
            if type(last_seg) is not int or (start is not None and last_seg <= start[0]):
                return  # no way on from this page: the stream replays from here
            by_time = self.last_id is None
            if not by_time:
                self._stored.clear()
            for line in lines:
                if self._stop.is_set():
                    return
                self._take(line, by_time)
            self.last_id = str(last_seg)
            if len(lines) < PAGE:
                return  # the rest was heard lately: the stream sends it once finished

    def _take(self, data: str, by_time: bool) -> None:
        """One utterance event as the feed sent it (``data``, its JSON), handed on unless
        nothing was heard, it isn't one that is taken, it was taken before, it came back round,
        or it is stored here already (``by_time``: asked for from a time, not an id)."""
        try:
            ev = jsonsafe.loads(data)
            if isinstance(ev, dict) and not ev.get("text"):
                return  # nothing was heard
            heard = read_utterance(ev)
        except ValueError as e:  # not JSON, or an event that isn't taken (BadEvent)
            self.skipped += 1
            if not self._noted:
                self._noted = True  # once a connection: every event may have the same fault
                event(
                    log,
                    "remote_event_skipped",
                    level=logging.WARNING,
                    station=self.station.id,
                    error=str(e),
                )
            return
        if not self._seen.first(ev):
            self.repeated += 1  # sent again on a resume
            return
        if heard.refused_by(self._node_id):
            self.looped += 1
            return
        self.upstream = heard.path
        if by_time and self._already_stored(heard):
            return
        self._ingest(to_result(heard, self.station, clock_ahead_s=self.clock_ahead_s))
        self.received += 1
        self.last_data_at = time.time()

    def _let_go(self) -> None:
        """Close the response being read, if any, under the lock ``close`` shuts it down with:
        a connection is never shut down after it was closed (its file descriptor may then be
        another connection's)."""
        with self._resp_lock:
            resp, self._resp = self._resp, None
            if resp is not None:
                with contextlib.suppress(Exception):  # the socket may already be gone
                    resp.close()

    def _already_stored(self, heard: Heard) -> bool:
        """Whether a replayed event is one stored here before (by its words and length); each
        stored one accounts for one replayed event only."""
        key = (heard.text, round(heard.duration, 1))
        if self._stored[key] <= 0:
            return False
        self._stored[key] -= 1
        self.repeated += 1
        return True

    def status(self) -> dict[str, Any]:
        now = time.time()
        return {
            "connected": self.connected,
            "reconnects": self.reconnects,
            "last_data_age": round(now - self.last_data_at, 1) if self.last_data_at else None,
            "in_speech": False,
            "music": False,
            "quiet_s": round(now - (self.last_data_at or self.started_at)),
            "level": 0,
            "stopping": self.closed,
            "remote": self.station.remote,
            "received": self.received,
            "skipped": self.skipped,
            "error": self.error,
        }
