# SPDX-License-Identifier: Apache-2.0
"""Outputs: what was heard, pushed to programs the user points us at.

An output is a URL plus filters: which events (alerts, every utterance), which rules and
stations, from which severity, which translations to include, and in which format (our JSON,
CAP 1.2 XML for alerts, plain text, the same text as a chat service's incoming webhook takes
it, or an alert as one short line for channels that take small messages). An output of the
kind ``ntfy`` is a webhook to an ntfy server, with each alert's title, priority and tags in the
headers ntfy reads. One of the kind
``mesh`` (experimental) hands each alert to the ``meshtastic`` program, as a direct message to one
node of a LoRa mesh (``mesh.py``), no more often than its floor and cap allow. Alerts go out at
once, with retries and backoff; utterances can be batched (``batch_s``) to keep a live text feed
to another server cheap. Each output has its own thread and a bounded queue, so a dead endpoint
never slows the pipeline or the other outputs; what overflows is dropped and counted.

An alert that hasn't got there yet is also a row in the store's ``outbox`` table, written before
the first try and deleted once the other end has it, so a restart or a crash in between doesn't
lose it: the next run sends what is left. That makes delivery at least once. Each alert delivery
has an id (``X-Wavescribe-Delivery``, and ``delivery_id`` in the JSON body) that stays the same
on every try, for the other end to tell a repeat by. A waiting alert is given up once it is
older than the output's ``alert_max_age_hours``, so an old alert never arrives as news.
Utterances wait in memory only, and so does everything when there is no store.

This is the only runtime network use, and only to URLs the user configured (ARCHITECTURE.md,
"Network use"). Requests are signed with HMAC-SHA256 when the output has a secret.
"""

from __future__ import annotations

import base64
import collections
import hashlib
import hmac
import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any

from wavescribe import __version__, failures, httpclient, mesh
from wavescribe.events import (
    CHANGE_NOTE,
    LINE_BYTES,
    LINE_BYTES_MIN,
    alert_event,
    as_line,
    as_mesh_line,
    as_text,
    to_json,
    utterance_event,
)
from wavescribe.httpclient import Redirected
from wavescribe.log import event
from wavescribe.radio.policies import Policies
from wavescribe.retry import Backoff
from wavescribe.rules import SEVERITIES

if TYPE_CHECKING:
    from wavescribe.radio.policies import Snapshot

log = logging.getLogger(__name__)

EVENTS = ("alert", "utterance")
FORMATS = ("json", "cap", "text", "line", "chat")
LINE_BYTES_MAX = 4096
# What an output is: a webhook (any program that takes a POST), an ntfy topic, which is a
# webhook whose headers carry each alert's title, priority and tags, or one node of a LoRa mesh,
# reached through the meshtastic program (docs/FEED.md).
KINDS = ("webhook", "ntfy", "mesh")
MESH_FIELDS = ("node", "device", "command", "min_gap_s", "daily_cap")
NTFY_FORMATS = ("line", "text")  # ntfy shows the body as the message: plain text only
NTFY_PRIORITY = {"low": "2", "medium": "3", "high": "4", "critical": "5"}  # 1 min … 5 max
NTFY_TAGS = {
    "low": "information_source",
    "medium": "loudspeaker",
    "high": "warning",
    "critical": "rotating_light",
}  # tags ntfy shows as emoji
# An ntfy topic is the last part of the URL: letters, digits, - and _, at most 64.
_NTFY_URL = re.compile(r"^https?://[^\s/?#]+(?:/[^\s?#]*)?/[A-Za-z0-9_-]{1,64}$")
_TAG = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
QUEUE_MAX = 2000  # events waiting per output; the oldest utterances go first when full
BATCH_MAX = 200
ALERT_ATTEMPTS = 6  # five waits between them, 2, 4, 8, 16 and 32 s: about a minute
OTHER_ATTEMPTS = 3
# Past those tries, while the other end can't be reached (or answers 408, 425, 429, 5xx), the
# events wait at the head of the queue, still bounded by QUEUE_MAX, and go again after these
# waits, doubling: a central server restarting loses nothing.
HOLD_MIN_S = 5.0
HOLD_MAX_S = 60.0
# An alert that hasn't got there this long after it was raised is given up: late, it would read
# as news. Each output can set its own, up to a week. There is no "never", so what waits is
# bounded by age as well as by QUEUE_MAX.
ALERT_MAX_AGE_HOURS = 24.0
ALERT_MAX_AGE_LIMIT_HOURS = 168.0
DELIVERY_HEADER = "X-Wavescribe-Delivery"
CLOSE_WAIT_S = 2.0  # closing waits this long for the requests on their way to finish
PACE_CHECK_S = 30.0  # alerts held back by a mesh node's floor or cap look again this often
TERMS_CHECK_S = 5.0  # what waits for the terms of use to be accepted looks again this often
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")

# transport(url, body, headers, timeout) -> HTTP status (a ``Status`` with what the other end
# said, from urllib_transport); raises OSError when nothing came back, and
# httpclient.Redirected (never followed) for a redirect
Transport = Callable[[str, bytes, dict[str, str], float], int]
_OPENER = httpclient.opener()
TEST_REF = "test"  # a test delivery's ref in the log: the page's Test button (Outputs.test)
ANSWER_READ = 4096  # bytes of a refusal's answer read, for its short reason in the log


class Status(int):
    """An HTTP status, with the start of what came with it when it wasn't a success (a
    service's reason for refusing, which the delivery log shows)."""

    answer: str | None = None


class OutputError(ValueError):
    pass


@dataclass(frozen=True)
class OutputConfig:
    id: str
    url: str
    name: str = ""
    kind: str = "webhook"  # webhook, ntfy or mesh
    events: tuple[str, ...] = ("alert",)
    rules: tuple[str, ...] = ()  # alert rules; empty means every rule
    min_severity: str = "medium"  # alerts below this aren't sent ("low" sends everything)
    stations: tuple[str, ...] = ()  # empty means every station
    languages: tuple[str, ...] = ()  # translations to include; empty means all of them
    format: str = "json"
    batch_s: float = 0.0  # utterances: 0 sends each one, otherwise one request per window
    headers: Mapping[str, str] = field(default_factory=dict)
    secret: str = ""  # signs each request (X-Wavescribe-Signature)
    context: int = 2  # utterances before an alert's to include
    enabled: bool = True
    timeout_s: float = 10.0
    alert_max_age_hours: float = ALERT_MAX_AGE_HOURS  # a waiting alert older than this is given up
    max_bytes: int = LINE_BYTES  # the one-line form's longest message, in bytes of UTF-8
    # A mesh output: the node it sends to, the node attached to this machine that sends, the
    # program that talks to it, and the band's share it takes (mesh.py)
    node: str = ""
    device: str = ""
    command: str = mesh.COMMAND
    min_gap_s: float = mesh.MIN_GAP_S
    daily_cap: int = mesh.DAILY_CAP

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> OutputConfig:
        """An output as saved or sent by the page. Whatever is wrong with it is an
        ``OutputError`` that names it: a hand-edited settings file is read at start, where any
        other error would stop Wavescribe instead of skipping one output."""
        try:
            return cls._read(raw)
        except OutputError:
            raise
        except (TypeError, ValueError, AttributeError) as e:
            who = raw.get("id") if isinstance(raw, Mapping) else None
            raise OutputError(
                f"{who or 'an output'}: a setting has the wrong kind of value ({e})"
            ) from None

    @classmethod
    def _read(cls, raw: Mapping[str, Any]) -> OutputConfig:  # noqa: C901 - an output's config read key by key, each with its own message
        oid = str(raw.get("id", ""))
        if not _ID.fullmatch(oid):  # match() with $ would let "id\n" through
            raise OutputError("an output id is lowercase letters, digits, - or _")
        # Named as the page names it: by its name, else by its id (an [[output]] in a file).
        who = repr(str(raw["name"]).strip()) if str(raw.get("name") or "").strip() else oid
        url = str(raw.get("url", "")).strip()
        kind = raw.get("kind", "webhook")
        if kind not in KINDS:
            raise OutputError(f"{who}: kind is one of {', '.join(KINDS)}")
        if kind == "mesh":
            url = ""  # it reaches its node through the program, not a URL
        elif not re.match(r"^https?://[^\s/]+", url):
            raise OutputError(f"{who}: the URL must start with http:// or https://")
        events = tuple(raw.get("events", ("alert",)))
        if not events or any(e not in EVENTS for e in events):
            raise OutputError(f"{who}: events are any of {', '.join(EVENTS)}")
        fmt = raw.get("format", "json" if kind == "webhook" else "line")
        if fmt not in FORMATS:
            raise OutputError(f"{who}: format is one of {', '.join(FORMATS)}")
        if kind == "ntfy":
            if not _NTFY_URL.fullmatch(url):
                raise OutputError(
                    f"{who}: an ntfy URL is the server's address and the topic, "
                    "https://ntfy.example.org/<topic>; a topic is letters, digits, - or _"
                )
            if events != ("alert",):
                raise OutputError(f"{who}: ntfy carries alerts only")
            if fmt not in NTFY_FORMATS:
                raise OutputError(f"{who}: an ntfy message is one line (line) or text (text)")
        node, device, command = "", "", mesh.COMMAND
        if kind == "mesh":
            node = mesh.node_id(str(raw.get("node", ""))) or ""
            if not node:
                raise OutputError(
                    f"{who}: node is the id of the one node that gets the alerts, !1a2b3c4d "
                    "(never !ffffffff, which is every node)"
                )
            device = str(raw.get("device", "")).strip()
            if wrong := mesh.device_error(device):
                raise OutputError(f"{who}: {wrong}")
            command = str(raw.get("command") or "").strip() or mesh.COMMAND
            if wrong := mesh.command_error(command):  # from the page, the API or ui.toml alike
                raise OutputError(f"{who}: {wrong}")
            if events != ("alert",):
                raise OutputError(f"{who}: a mesh node gets alerts only")
            if fmt != "line":
                raise OutputError(f"{who}: a mesh message is the one-line form (line)")
        if fmt == "cap" and events != ("alert",):
            raise OutputError(f"{who}: CAP carries alerts only")
        if fmt == "line" and events != ("alert",):
            raise OutputError(f"{who}: the one-line form carries alerts only")
        severity = raw.get("min_severity", "medium")
        if severity not in SEVERITIES:
            raise OutputError(f"{who}: min_severity is one of {', '.join(SEVERITIES)}")
        headers = raw.get("headers") or {}
        if not isinstance(headers, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) and "\n" not in k + v
            for k, v in headers.items()
        ):
            raise OutputError(f"{who}: headers are name = value text")

        def number(key: str, default: float) -> float:
            value = raw.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise OutputError(f"{who}: {key} is a number, not {value!r}")
            return float(value)

        batch_s = number("batch_s", 0)
        max_bytes = number("max_bytes", LINE_BYTES)
        most = mesh.MESSAGE_BYTES if kind == "mesh" else LINE_BYTES_MAX
        if not LINE_BYTES_MIN <= max_bytes <= most or max_bytes != int(max_bytes):
            raise OutputError(f"{who}: max_bytes is a whole number from {LINE_BYTES_MIN} to {most}")
        min_gap_s = number("min_gap_s", mesh.MIN_GAP_S)
        daily_cap = number("daily_cap", mesh.DAILY_CAP)
        timeout_s = number("timeout_s", mesh.ACK_TIMEOUT_S if kind == "mesh" else 10)
        if kind == "mesh":
            low, high = mesh.MIN_GAP_LIMITS
            if not low <= min_gap_s <= high:
                raise OutputError(f"{who}: min_gap_s is {low:g} to {high:g} seconds")
            low, high = mesh.DAILY_CAP_LIMITS
            if not low <= daily_cap <= high or daily_cap != int(daily_cap):
                raise OutputError(f"{who}: daily_cap is a whole number from {low} to {high}")
            timeout_s = max(mesh.ACK_TIMEOUT_LIMITS[0], min(mesh.ACK_TIMEOUT_LIMITS[1], timeout_s))
        else:
            timeout_s = max(1.0, min(60.0, timeout_s))
        if not 0 <= batch_s <= 3600:
            raise OutputError(f"{who}: batch_s is 0 to 3600 seconds")
        try:
            max_age = float(raw.get("alert_max_age_hours", ALERT_MAX_AGE_HOURS))
        except (TypeError, ValueError):
            max_age = 0.0
        if not 0 < max_age <= ALERT_MAX_AGE_LIMIT_HOURS:  # no "never": what waits stays bounded
            raise OutputError(
                f"{who}: alert_max_age_hours is more than 0 and at most "
                f"{ALERT_MAX_AGE_LIMIT_HOURS:g} (a week)"
            )
        return cls(
            id=oid,
            url=url,
            name=str(raw.get("name", "")),
            kind=kind,
            events=events,
            rules=tuple(raw.get("rules", ())),
            min_severity=severity,
            stations=tuple(raw.get("stations", ())),
            languages=tuple(raw.get("languages", ())),
            format=fmt,
            batch_s=batch_s,
            headers=dict(headers),
            secret=str(raw.get("secret", "")),
            context=max(0, min(10, int(number("context", 2)))),
            enabled=bool(raw.get("enabled", True)),
            timeout_s=timeout_s,
            alert_max_age_hours=max_age,
            max_bytes=int(max_bytes),
            node=node,
            device=device,
            command=command,
            min_gap_s=min_gap_s,
            daily_cap=int(daily_cap),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("events", "rules", "stations", "languages"):
            d[k] = list(d[k])
        d["headers"] = dict(self.headers)
        if self.format != "line":
            del d["max_bytes"]  # only the one-line form has a length
        if self.kind != "mesh":
            for k in MESH_FIELDS:
                del d[k]
        return d

    def public(self) -> dict[str, Any]:
        """For the page: the secret and header values hidden."""
        d = self.to_dict()
        d["secret"] = bool(self.secret)
        d["headers"] = {k: "•••" for k in self.headers}
        return d

    def wants_alert(self, rule: str | None, severity: str, stations: list[str]) -> bool:
        if not self.enabled or "alert" not in self.events:
            return False
        if SEVERITIES.index(severity) < SEVERITIES.index(self.min_severity):
            return False
        if self.rules and rule not in self.rules:
            return False
        return not self.stations or any(s in self.stations for s in stations)

    def wants_utterance(self, station: str) -> bool:
        return (
            self.enabled
            and "utterance" in self.events
            and (not self.stations or station in self.stations)
        )


_terms_said = [0.0]


def _may_send() -> bool:
    """Whether events may leave this computer: not until the terms of use are accepted (an
    older acceptance lets what was set up carry on). Said in the log once a minute at most."""
    from wavescribe import terms

    if terms.terms_needed("send", carrying_on=True) is None:
        return True
    if time.monotonic() - _terms_said[0] >= 60:
        _terms_said[0] = time.monotonic()
        log.warning("outputs: nothing is sent until the terms of use are accepted")
    return False


def _header_text(text: str) -> str:
    """A header value as ntfy reads it: ASCII as it is, anything else as an RFC 2047 encoded
    word (``=?UTF-8?B?…?=``), which ntfy decodes; an HTTP header can't carry it raw."""
    if text.isascii():
        return text
    return "=?UTF-8?B?" + base64.b64encode(text.encode("utf-8")).decode("ascii") + "?="


def ntfy_headers(ev: Mapping[str, Any]) -> dict[str, str]:
    """The headers ntfy shows an alert by: its title (the severity, the rule and the station),
    its priority (from the severity: low 2, medium 3, high 4, critical 5) and its tags (an emoji
    for the severity, and the rule)."""
    severity = str(ev.get("severity") or "")
    unchecked = ", not checked" if ev.get("checked") is False else ""
    rule = " ".join(str(ev.get("rule") or "").split())
    station = " ".join(str((ev.get("station") or {}).get("name") or "").split())
    change = CHANGE_NOTE.get(ev.get("change") or "", "")
    title = " · ".join(p for p in (f"{severity.upper()}{unchecked}", rule + change, station) if p)
    tags = [t for t in (NTFY_TAGS.get(severity), rule) if t and _TAG.fullmatch(t)]
    out = {"Title": _header_text(title), "Priority": NTFY_PRIORITY.get(severity, "3")}
    if tags:
        out["Tags"] = ",".join(tags)
    return out


def urllib_transport(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            resp.read(65536)
            return int(resp.status)
    except urllib.error.HTTPError as e:
        moved = httpclient.redirected(e)
        if moved is not None:
            raise moved from None
        status = Status(e.code)
        try:
            status.answer = e.read(ANSWER_READ).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - no body, or cut short: the status says enough
            status.answer = None
        return status


GOOGLE_CHAT_HOST = "chat.googleapis.com"  # refuses a field it doesn't know, such as content


DISCORD_HOSTS = ("discord.com", "discordapp.com")  # and their subdomains (ptb., canary.)


def chat_message(url: str, text: str) -> dict[str, Any]:
    """A chat webhook's message: the words under ``text`` (Slack, Mattermost, Rocket.Chat,
    Google Chat) and ``content`` (Discord), or under ``text`` alone for Google Chat. Discord
    also gets an empty ``allowed_mentions``, so words heard on the radio ("@everyone", "@here")
    never ping anyone there."""
    host = (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()
    if host == GOOGLE_CHAT_HOST:
        return {"text": text}
    if any(host == h or host.endswith("." + h) for h in DISCORD_HOSTS):
        return {"text": text, "content": text, "allowed_mentions": {"parse": []}}
    return {"text": text, "content": text}


def _retryable(status: int | None) -> bool:
    """Whether a failure may pass: nothing came back, or the other end asked to wait."""
    return status is None or status in (408, 425, 429) or status >= 500


def _span(seconds: float) -> str:
    """How long until something may happen: "40 s", "3 min", "2 h 5 min"."""
    s = max(1, round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{round(s / 60)} min"
    h, m = divmod(round(s / 60), 60)
    return f"{h} h {m} min" if m else f"{h} h"


def sign(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


@dataclass
class _Stats:
    sent: int = 0
    failed: int = 0
    dropped: int = 0  # events that made room in a full queue, alerts among them
    alerts_expired: int = 0  # alerts given up because they were too old to send
    alerts_dropped: int = 0  # alerts that made room in a full queue
    last_ok_at: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    last_status: int | None = None
    waiting: bool = False  # the other end is away: events wait for it to be back


@dataclass
class _Waiting:
    """An alert on its way to one output, until the other end has it or it is given up."""

    raised_at: float
    attempts: int = 0  # tries so far, the ones before a restart included
    stored: bool = False  # it has a row in the store's outbox
    after_restart: bool = False  # an earlier run raised it
    done: bool = False  # over: a copy still queued anywhere isn't sent


def _fit(config: OutputConfig, ev: dict[str, Any]) -> dict[str, Any] | None:
    """An alert that was waiting for an output, as that output sends it now: None when the
    output no longer asks for it (its events, rules, stations or severity changed while it
    waited), and without the translations and context it no longer asks for. The URL, the
    format and the headers are the output's own at every try."""
    ids = [s.get("id") for s in ev.get("stations") or [] if isinstance(s, Mapping)]
    ids = [i for i in ids if isinstance(i, str)]  # an id that isn't a name is no station's
    severity = ev.get("severity")
    if not isinstance(severity, str):
        return None  # no severity this version knows
    try:
        asked = replace(config, enabled=True).wants_alert(ev.get("rule"), severity, ids)
    except ValueError:  # a severity this version doesn't know
        return None
    if not asked:
        return None
    context = [c for c in ev.get("context") or [] if isinstance(c, Mapping)]
    context = context[-config.context :] if config.context else []
    translations = dict(ev.get("translations") or {})
    if config.languages:
        translations = {k: v for k, v in translations.items() if k in config.languages}
        context = [
            {
                **c,
                "translations": {
                    k: v for k, v in (c.get("translations") or {}).items() if k in config.languages
                },
            }
            for c in context
        ]
    return {**ev, "translations": translations, "context": context}


def _unnamed(ev: dict[str, Any], hidden: Collection[str]) -> dict[str, Any]:
    """An alert event without the stations ``hidden``, as ``Exports.alert`` leaves an alert
    heard on one whose words stay here and on another too."""
    if not hidden:
        return ev
    refs = [
        s for s in ev.get("stations") or [] if not (isinstance(s, dict) and s.get("id") in hidden)
    ]
    return {**ev, "stations": refs, "station": refs[0] if refs else None}


def _unquoted(ev: dict[str, Any]) -> dict[str, Any]:
    """An alert event without the words that were heard, as ``bandplan.redact_alert`` leaves
    an alert: which rule, when, on which stations and how severe."""
    out = {
        **ev,
        "text": "",
        "translations": {},
        "terms": [],
        "reason": None,
        "context": [],
        "segment_id": None,
    }
    out.pop("audio_url", None)
    return out


def _kept(classes: Iterable[str], first_at: float, now: float, snap: Snapshot) -> bool:
    """Whether the store still keeps words first heard at ``first_at`` on radio of these
    classes, by ``snap``: a class that keeps text for days, or not at all, puts an end to it."""
    for cls in classes:
        days = snap.policy(cls).text_days
        if days is not None and first_at + days * 86400 <= now:
            return False
    return True


class _Worker:
    def __init__(
        self,
        outputs: Outputs,
        config: OutputConfig,
        alerts: Iterable[tuple[dict[str, Any], _Waiting]] = (),
        not_before: float = 0.0,
    ) -> None:
        """``alerts``: the ones already waiting for this output, oldest first (left by an
        earlier run, or by the output as it was before a change). ``not_before``: when their
        next try was planned."""
        self.outputs = outputs
        self.config = config
        self.stats = _Stats()
        self._q: collections.deque[dict[str, Any]] = collections.deque()
        self._alerts: dict[str, _Waiting] = {}  # by delivery id: every alert that isn't over
        self._flying: list[dict[str, Any]] = []  # the request on its way
        self._not_before = not_before
        self._cv = threading.Condition()
        self._closed = False
        self._capped = False  # a mesh output's alerts wait for its daily cap
        for ev, waiting in alerts:
            self._q.append(ev)
            self._alerts[ev["delivery_id"]] = waiting
        extra = [self._drop_one() for _ in range(max(0, len(self._q) - QUEUE_MAX))]
        self._over(extra, lost="dropped")
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"output-{config.id}")
        self._thread.start()

    def put(self, ev: dict[str, Any], waiting: _Waiting | None = None) -> None:
        """Queue an event. An alert has a ``delivery_id`` and comes with its ``waiting``."""
        dropped = []
        with self._cv:
            if len(self._q) >= QUEUE_MAX:
                dropped.append(self._drop_one())
            self._q.append(ev)
            if waiting is not None:
                self._alerts[ev["delivery_id"]] = waiting
            self._cv.notify()
        self._over(dropped, lost="dropped")

    def _drop_one(self) -> dict[str, Any]:
        """Make room by dropping the oldest utterance, or the oldest alert when only alerts
        wait. Returns what went."""
        for i, old in enumerate(self._q):
            if old["type"] != "alert":
                del self._q[i]
                break
        else:
            old = self._q.popleft()
        self.stats.dropped += 1
        return old

    def _hold(self, events: list[dict[str, Any]]) -> None:
        """Events the other end couldn't take go back to the head of the queue, in order,
        to go again once it is back; the oldest utterances make room past QUEUE_MAX."""
        dropped = []
        with self._cv:
            self._flying = []
            self._q.extendleft(reversed(events))
            while len(self._q) > QUEUE_MAX:
                dropped.append(self._drop_one())
        self._over(dropped, lost="dropped")

    def _over(self, events: list[dict[str, Any]], lost: str | None = None) -> None:
        """These events are over: delivered, refused for good, or ``lost`` ("expired" or
        "dropped", which is counted and logged). Their alerts leave the outbox, after the
        request and never before it: a crash in between sends one again and loses none."""
        rows = []
        for ev in events:
            if ev["type"] != "alert":
                continue
            with self._cv:
                waiting = self._alerts.pop(ev.get("delivery_id", ""), None)
            if waiting is None:
                continue
            waiting.done = True
            if waiting.stored:
                rows.append(ev["delivery_id"])
            if lost == "expired":
                self.stats.alerts_expired += 1
                hours = self.config.alert_max_age_hours
                why = f"not delivered within {hours:g} h of the alert: given up"
                self.outputs.lost(self.config, ev, waiting, why)
            elif lost == "dropped":
                self.stats.alerts_dropped += 1
                why = f"more than {QUEUE_MAX} events were waiting: dropped"
                self.outputs.lost(self.config, ev, waiting, why)
        self.outputs.forget(rows)

    def _tried(self, events: list[dict[str, Any]], attempts: int, wait: float) -> None:
        """An alert didn't get there: its tries so far and when it goes again are kept, so a
        restart neither starts over nor tries sooner."""
        for ev in events:
            waiting = self._alerts.get(ev.get("delivery_id", "")) if ev["type"] == "alert" else None
            if waiting is not None:
                waiting.attempts += attempts
                if waiting.stored:
                    self.outputs.tried(ev["delivery_id"], waiting.attempts, wait)

    def close(self) -> list[tuple[dict[str, Any], _Waiting]]:
        """Stop. Returns the alerts that hadn't got there, oldest first, the one on its way
        included: whoever takes this output over goes on with them."""
        with self._cv:
            self._closed = True
            self._cv.notify()
            left = [ev for ev in (*self._flying, *self._q) if ev["type"] == "alert"]
            return [
                (ev, self._alerts[ev["delivery_id"]])
                for ev in left
                if ev.get("delivery_id") in self._alerts
            ]

    def join(self, timeout: float) -> None:
        self._thread.join(timeout)

    def queued(self) -> int:
        return len(self._q)

    def alerts(self, now: float) -> dict[str, Any]:
        """The alerts that haven't got there yet, the one being sent included: how many, and
        how long ago the oldest was raised."""
        with self._cv:
            raised = [w.raised_at for w in self._alerts.values()]
        oldest = round(max(0.0, now - min(raised)), 1) if raised else None
        return {"alerts_waiting": len(raised), "alerts_oldest_age_s": oldest}

    def _old(self) -> list[dict[str, Any]]:
        """Take the alerts that are too old to send out of the queue and return them. One that
        this output delivered meanwhile, as it was before a change, just goes."""
        if not self._alerts:
            return []
        limit = self.outputs.clock() - self.config.alert_max_age_hours * 3600
        old: list[dict[str, Any]] = []
        keep: collections.deque[dict[str, Any]] = collections.deque()
        for ev in self._q:
            waiting = self._alerts.get(ev.get("delivery_id", "")) if ev["type"] == "alert" else None
            if waiting is not None and waiting.done:
                del self._alerts[ev["delivery_id"]]
            elif waiting is not None and waiting.raised_at < limit:
                old.append(ev)
            else:
                keep.append(ev)
        if len(keep) != len(self._q):
            self._q = keep
        return old

    def _next_check(self) -> float | None:
        """How long an output with nothing to send may sleep: until its oldest waiting alert
        is too old. One that is switched off sends nothing, and still gives them up in time."""
        if not self._alerts:
            return None
        oldest = min(w.raised_at for w in self._alerts.values())
        left = oldest + self.config.alert_max_age_hours * 3600 - self.outputs.clock()
        return min(600.0, max(0.05, left))  # the clock may be set while this sleeps

    def _take(self) -> list[dict[str, Any]] | None:
        """The next request's events: one alert, or utterances for up to ``batch_s``."""
        while True:
            with self._cv:
                if self._closed:
                    return None
                old = self._old()
                if not old:
                    if self._q and self.config.enabled and not _may_send():
                        # Alerts an earlier run left in the outbox wait, kept, until the
                        # terms of use are accepted, as everything new does (on_alert).
                        self._cv.wait(min(TERMS_CHECK_S, self._next_check() or TERMS_CHECK_S))
                        continue
                    if self._q and self.config.enabled:
                        hold, why = self.outputs.pace(self.config)
                        if hold > 0:  # a mesh node's floor or cap: the alerts wait
                            if why == "cap" and not self._capped:
                                event(
                                    log,
                                    "output_mesh_cap",
                                    level=logging.WARNING,
                                    output=self.config.id,
                                    cap=self.config.daily_cap,
                                    waiting=len(self._alerts),
                                    next_in_s=round(hold),
                                )
                            self._capped = why == "cap"
                            # Again at least this often: the clock may be set meanwhile.
                            self._cv.wait(min(hold, PACE_CHECK_S, self._next_check() or hold))
                            continue
                        self._capped = False
                        self._flying = self._pick()
                        return self._flying
                    self._cv.wait(self._next_check())
                    continue
            self._over(old, lost="expired")

    def _pick(self) -> list[dict[str, Any]]:
        # An alert goes before any utterance waiting, even ones held while the other end
        # was away.
        alert = next((i for i, ev in enumerate(self._q) if ev["type"] == "alert"), None)
        if alert:
            first = self._q[alert]
            del self._q[alert]
            return [first]
        first = self._q.popleft()
        if first["type"] == "alert" or self.config.batch_s <= 0:
            return [first]
        deadline = time.monotonic() + self.config.batch_s
        batch = [first]
        while len(batch) < BATCH_MAX and not self._closed:
            if self._q and self._q[0]["type"] != "alert":
                batch.append(self._q.popleft())
                continue
            if self._q:  # an alert is waiting: send what we have, then the alert
                break
            left = deadline - time.monotonic()
            if left <= 0:
                break
            self._cv.wait(left)
        return batch

    def _holds(self) -> tuple[float, float]:
        """How long events wait after a round of tries failed, at first and at most. A mesh
        node's start at its floor and grow to half an hour: each try takes the band."""
        if self.config.kind == "mesh":
            return self.config.min_gap_s, mesh.HOLD_MAX_S
        return HOLD_MIN_S, HOLD_MAX_S

    def _run(self) -> None:
        hold_min, hold_max = self._holds()
        backoff = Backoff(hold_min, hold_max)
        # Alerts an earlier run left go no sooner than their next try was planned (at most
        # hold_max away): a service that restarts in a loop doesn't try a struggling end at
        # every start.
        pause = min(hold_max, self._not_before - self.outputs.clock())
        if self._alerts and self.config.enabled and pause > 0:
            self.stats.waiting = True
            with self._cv:
                self._cv.wait_for(lambda: self._closed, timeout=pause)
        while (events := self._take()) is not None:
            waiting = self._alerts.get(events[0].get("delivery_id", ""))
            try:
                entry, again = self.outputs.deliver(
                    self.config,
                    events,
                    stats=self.stats,
                    closed=lambda: self._closed,
                    after_restart=bool(waiting and waiting.after_restart),
                )
            except Exception:
                log.exception("output %s failed", self.config.id)
                if not self._closed:
                    self._over(events)  # not again: it would fail the same way at every start
                with self._cv:
                    self._flying = []
                continue
            if entry["ok"]:
                self._over(events)
            elif self._closed:
                # Stopped while trying: an alert stays in the outbox, for this output as it is
                # after the change, or for the next run.
                self._tried(events, entry["attempts"], backoff.wait_s)
                return
            elif not again:
                self._over(events)  # refused for good: not tried again
            else:
                self.stats.waiting = True
                wait = backoff.failed()
                self._tried(events, entry["attempts"], wait)
                self._hold(events)
                with self._cv:  # closing ends the wait
                    self._cv.wait_for(lambda: self._closed, timeout=wait)
                continue
            self.stats.waiting = False
            backoff.worked()
            with self._cv:
                self._flying = []


def batched(config: OutputConfig, events: list[dict[str, Any]]) -> bool:
    """Whether a request's body is a batch (``{"type": "batch", …}``), as its
    ``X-Wavescribe-Event`` header then says: what an output that batches utterances gathered,
    one of them included, but never an alert, nor what a mesh node, CAP, a line or ntfy takes
    (one event each)."""
    if config.kind in ("mesh", "ntfy") or config.format in ("cap", "line"):
        return False
    return not (len(events) == 1 and (config.batch_s <= 0 or events[0]["type"] == "alert"))


class Outputs:
    """Every configured output, fed by the pipeline (utterances) and the alerter (alerts)."""

    def __init__(
        self,
        configs: list[OutputConfig] | None = None,
        *,
        store: Any = None,  # wavescribe.store.Store: the outbox, delivery log and alert context
        stations: Callable[[], Mapping[str, Any]] = dict,
        node: Callable[[], Mapping[str, Any]] = dict,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        via: Callable[[str], list[str]] = lambda _station: [],
        clock: Callable[[], float] = time.time,
        mesh_send: Callable[..., mesh.Sent] = mesh.send,
        policies: Policies | None = None,
    ) -> None:
        self.store = store
        # What may leave this machine, and what the store keeps (radio/policies.py): the
        # store's, unless given.
        self.policies = policies or getattr(store, "policies", None) or Policies()
        self.clock = clock  # the time alerts are raised at and aged by
        self._stations = stations
        self._node = node
        self._via = via  # where a station's lines from another machine have been
        self._transport = transport
        self._mesh_send = mesh_send
        self._pacers: dict[str, mesh.Pacer] = {}  # by the node attached to this machine
        self._pacers_lock = threading.Lock()
        self._sleep = sleep
        self._lock = threading.Lock()
        self._workers: dict[str, _Worker] = {}
        self._log: collections.deque[dict[str, Any]] = collections.deque(maxlen=200)
        left, not_before = self._left_waiting()
        self._configure(configs or [], left, not_before)

    def configure(self, configs: list[OutputConfig]) -> None:
        """Replace the set of outputs. Unchanged ones keep their queue and counters. A changed
        one keeps the alerts that were waiting for it, as far as it still asks for them, and
        loses its utterances. What waited for a removed one is dropped."""
        self._configure(configs, {}, {})

    def _configure(
        self,
        configs: list[OutputConfig],
        left: dict[str, list[tuple[dict[str, Any], _Waiting]]],
        not_before: dict[str, float],
    ) -> None:
        dropped: list[tuple[dict[str, Any], _Waiting]] = []
        with self._lock:
            keep: dict[str, _Worker] = {}
            for c in configs:
                old = self._workers.pop(c.id, None)
                if old is not None and old.config == c:
                    keep[c.id] = old
                    continue
                waiting = old.close() if old is not None else left.pop(c.id, [])
                fits = []
                for ev, w in waiting:
                    fitted = _fit(c, ev)
                    if fitted is None:
                        dropped.append((ev, w))
                    else:
                        fits.append((fitted, w))
                keep[c.id] = _Worker(self, c, fits, not_before.get(c.id, 0.0))
            for gone in self._workers.values():
                dropped += gone.close()
            for rows in left.values():  # an earlier run's, for outputs that are no more
                dropped += rows
            self._workers = keep
        for _ev, w in dropped:
            w.done = True
        self.forget(ev["delivery_id"] for ev, w in dropped if w.stored)
        if dropped:
            event(
                log,
                "output_alerts_dropped",
                alerts=len(dropped),
                why="their output was removed or no longer asks for them",
            )

    def configs(self) -> list[OutputConfig]:
        with self._lock:
            return [w.config for w in self._workers.values()]

    def close(self) -> None:
        """Stop sending. The alerts that haven't got there stay in the outbox for the next
        run; requests on their way get a moment to finish, so that fewer are sent twice."""
        with self._lock:
            workers, self._workers = list(self._workers.values()), {}
        for w in workers:
            w.close()
        deadline = time.monotonic() + CLOSE_WAIT_S
        for w in workers:
            w.join(max(0.0, deadline - time.monotonic()))

    # -- the outbox ---------------------------------------------------------------------------

    def _left_waiting(
        self,
    ) -> tuple[dict[str, list[tuple[dict[str, Any], _Waiting]]], dict[str, float]]:
        """The alerts an earlier run left in the outbox, by output and oldest first, and when
        each output's next try was planned. Words that may no longer leave this machine (the
        station is gone, or its class of radio stopped being exported) are taken out, in the
        row too: the alert still goes, the words don't. One heard only on kinds whose alerts
        stay here (``Exports.stays``) is let go unsent, as a new one is never sent."""
        left: dict[str, list[tuple[dict[str, Any], _Waiting]]] = {}
        not_before: dict[str, float] = {}
        if self.store is None:
            return left, not_before
        try:
            rows = self.store.outbox()
        except Exception:
            log.exception("could not read the alerts that were waiting for outputs")
            return left, not_before
        leaving = self.policies.now().exports(self._stations().values())
        let_go = []
        for row in rows:
            try:
                ev = json.loads(row["event"])
            except ValueError:
                ev = None
            if not isinstance(ev, dict) or ev.get("type") != "alert":
                let_go.append(row["delivery_id"])
                continue
            ev["delivery_id"] = row["delivery_id"]
            waiting = _Waiting(
                row["raised_at"], attempts=row["attempts"], stored=True, after_restart=True
            )
            ids = [s.get("id") for s in ev.get("stations") or [] if isinstance(s, dict)]
            if leaving.stays({"stations": ids, "privacy": row["privacy"] or ()}):
                let_go.append(row["delivery_id"])
                continue
            judged = {"stations": ids, "privacy": row["privacy"]}
            room = leaving.room.intersection(ids)  # heard in a room too: unnamed, no words
            if room or (row["privacy"] is not None and not leaving.quotes(judged)):
                ev = _unnamed(_unquoted(ev), room)
                self._keep(row["output_id"], ev, waiting, None, row["first_at"])
                if not waiting.stored:  # the row couldn't be rewritten: it goes
                    self.forget([row["delivery_id"]])
            left.setdefault(row["output_id"], []).append((ev, waiting))
            not_before[row["output_id"]] = max(
                not_before.get(row["output_id"], 0.0), row["next_at"]
            )
        self.forget(let_go)
        return left, not_before

    def _keep(
        self,
        output_id: str,
        ev: dict[str, Any],
        waiting: _Waiting,
        classes: Iterable[str] | None,
        first_at: float | None,
    ) -> None:
        """Write an alert delivery to the store's outbox, before its first try. ``classes``:
        the classes of radio its words were heard on, None when it carries none. Words the
        store itself wouldn't keep (radio whose class keeps no text, or kept it for fewer days
        than have passed) don't go to disk: such an alert waits in memory only. Without a
        store, every alert does."""
        if self.store is None:
            return
        waiting.stored = False
        if classes is not None:
            classes = sorted(classes)
            if not _kept(classes, first_at or waiting.raised_at, self.clock(), self.policies.now()):
                return
        try:
            self.store.outbox_add(
                output_id,
                ev["delivery_id"],
                to_json(ev),
                waiting.raised_at,
                privacy=classes,
                first_at=first_at,
            )
            waiting.stored = True
        except Exception as e:  # noqa: BLE001 - a full disk: it is sent all the same, from memory
            log.warning("an alert for output %s is not in the outbox: %s", output_id, e)

    def forget(self, delivery_ids: Iterable[str]) -> None:
        """These alert deliveries are over: their outbox rows go. When that fails the rows
        are still there at the next start and go again: a repeat, never a loss."""
        ids = list(delivery_ids)
        if self.store is None or not ids:
            return
        try:
            self.store.outbox_remove(ids)
        except Exception as e:  # noqa: BLE001 - the rows stay and go at the next start: a repeat, never a loss
            log.warning("could not take %d alert(s) out of the outbox: %s", len(ids), e)

    def tried(self, delivery_id: str, attempts: int, wait: float) -> None:
        """An alert delivery failed for now: the outbox notes its tries and the next one."""
        if self.store is None:
            return
        try:
            self.store.outbox_tried(delivery_id, attempts, self.clock() + wait)
        except Exception as e:  # noqa: BLE001 - a note that fails is logged; the delivery is tried again all the same
            log.warning("could not note a failed alert delivery in the outbox: %s", e)

    def lost(self, config: OutputConfig, ev: dict[str, Any], waiting: _Waiting, error: str) -> None:
        """An alert that is given up goes into the delivery log as a failure, with the
        reason, so that "did it go out?" has an answer."""
        ref = None if ev.get("id") is None else str(ev["id"])
        entry = {
            "t": time.time(),
            "output": config.id,
            "event": "alert",
            "ref": ref,
            "ok": False,
            "status": None,
            "error": error,
            "attempts": waiting.attempts,
            "ms": None,
            "delivery": ev.get("delivery_id"),
            "after_restart": waiting.after_restart,
        }
        self._record(entry)
        event(
            log,
            "output_alert_lost",
            level=logging.WARNING,
            output=config.id,
            ref=ref,
            error=error,
            attempts=waiting.attempts,
            age_s=round(self.clock() - waiting.raised_at),
        )

    # -- inputs -----------------------------------------------------------------------------

    def on_utterance(self, payload: Mapping[str, Any]) -> None:
        """A finished utterance as the page takes it (``events.utterance_view``)."""
        if not payload.get("text") or not _may_send():
            return
        if not self.policies.now().exports(self._stations().values()).utterance(payload):
            # Radio that isn't broadcast stays on this machine (docs/RADIO.md), and so does a
            # station this run doesn't know: nothing says its words may leave.
            return
        with self._lock:
            workers = [
                w for w in self._workers.values() if w.config.wants_utterance(payload["station"])
            ]
        if not workers:
            return
        stations, node = self._stations(), self._node()
        via = self._via(payload["station"])
        for w in workers:
            w.put(utterance_event(payload, stations, node, languages=w.config.languages, via=via))

    def on_alert(
        self, alert: Mapping[str, Any], severity: str, text: str, translations: Mapping[str, str]
    ) -> None:
        """An alert was announced at ``severity`` (Alerter delivery), with the text it announced
        and its checked translations."""
        if not _may_send():
            return
        rule, ids = alert["rule"], list(alert["stations"])
        with self._lock:
            workers = [
                w for w in self._workers.values() if w.config.wants_alert(rule, severity, ids)
            ]
        if not workers:
            return
        stations, node = self._stations(), self._node()
        context: list[dict[str, Any]] = []
        snap = self.policies.now()  # what leaves and what it says, of one moment
        leaving = snap.exports(stations.values())
        whole = dict(alert)
        shown = leaving.alert(whole)
        if shown is None:  # heard on radio whose alerts stay here until confirmed
            return
        alert = shown
        classes: set[str] | None = None  # of the radio its words were heard on
        if leaving.quotes(whole):
            classes = {
                *(whole.get("privacy") or ()),
                *(snap.class_of(stations[s]) for s in ids if s in stations),
            }
        else:
            # Heard on radio that stays here, or on a station this run doesn't know: the alert
            # goes out, the words don't.
            text, translations = "", {}
        seg = alert.get("segment_id")
        if self.store is not None and seg is not None:
            n = max(w.config.context for w in workers)
            before = self.store.context(seg, before=n, after=0, exports=leaving) if n else []
            context = [c for c in before if c["id"] != seg]
        sent = {**alert, "severity": severity}
        now = self.clock()
        ready = []
        for w in workers:
            ctx = context[-w.config.context :] if w.config.context else []
            ev = alert_event(
                sent,
                stations,
                node,
                text=text,
                translations=translations,
                context=ctx,
                languages=w.config.languages,
            )
            # What the other end tells a repeat by. Random: it says nothing about this machine
            # or the alert, and each output's is its own.
            ev["delivery_id"] = uuid.uuid4().hex
            ready.append((w, ev))
        with self._lock:  # no output changes between the outbox row and the queue
            for w, ev in ready:
                now_is = self._workers.get(w.config.id)
                if now_is is None:
                    continue  # removed meanwhile
                if now_is is not w:  # changed meanwhile
                    fitted = _fit(now_is.config, ev) if now_is.config.enabled else None
                    if fitted is None:
                        continue
                    ev = fitted
                waiting = _Waiting(raised_at=now)
                self._keep(now_is.config.id, ev, waiting, classes, whole.get("first_at"))
                now_is.put(ev, waiting)

    # -- delivery ---------------------------------------------------------------------------

    # -- a mesh node's share of the band -------------------------------------------------------

    def _pacer(self, config: OutputConfig) -> mesh.Pacer:
        """The messages sent through the node this mesh output uses, in the last 24 hours,
        those of earlier runs included (the store's delivery log), so a restart doesn't start the
        cap over. Outputs that use the same node share it: the band's limit is the node's."""
        with self._pacers_lock:
            pacer = self._pacers.setdefault(config.device or "usb", mesh.Pacer())
            if config.id in pacer.seeded:
                return pacer
            pacer.seeded.add(config.id)
        if self.store is not None:
            since = self.clock() - mesh.DAY_S
            try:
                rows = self.store.deliveries(config.id, limit=4 * mesh.DAILY_CAP_LIMITS[1])
            except Exception:
                log.exception("could not read the earlier messages of %s", config.id)
                rows = []
            pacer.add(r["t"] for r in rows if r["t"] > since and r["attempts"] > 0)
        return pacer

    def pace(self, config: OutputConfig) -> tuple[float, str | None]:
        """How long a mesh output's next message must wait, and why ("gap" or "cap"); 0 for
        any other output."""
        if config.kind != "mesh":
            return 0.0, None
        return self._pacer(config).wait(self.clock(), config.min_gap_s, config.daily_cap)

    def _mesh_status(self, config: OutputConfig) -> dict[str, Any]:
        """For the page: how many messages went through this output's node in the last 24
        hours, against its cap, and when the next may go if it has to wait."""
        now = self.clock()
        hold, why = self.pace(config)
        return {
            "sent_24h": self._pacer(config).count(now),
            "daily_cap": config.daily_cap,
            "min_gap_s": config.min_gap_s,
            "cap_reached": why == "cap",
            "next_at": now + hold if hold > 0 else None,
        }

    def _to_mesh(
        self, config: OutputConfig, text: str, closed: Callable[[], bool]
    ) -> tuple[str | None, int, bool]:
        """Hand one message to the mesh program: (what went wrong, 1 when it went on air else
        0, whether to try again later)."""
        pacer = self._pacer(config)
        if not pacer.busy.acquire(blocking=False):
            return "not sent: the node is sending another message; it goes again later", 0, True
        try:
            now = self.clock()
            hold, why = pacer.wait(now, config.min_gap_s, config.daily_cap)
            if why == "cap":
                return (
                    (
                        f"not sent: the daily cap of {config.daily_cap} messages through this "
                        f"node is reached; the next can go in {_span(hold)}"
                    ),
                    0,
                    True,
                )
            if why == "gap":
                return (
                    (
                        f"not sent: one message every {config.min_gap_s:g} s through this node; "
                        f"the next can go in {_span(hold)}"
                    ),
                    0,
                    True,
                )
            pacer.note(now)  # at once: another output on this node waits for it
            sent = self._mesh_send(
                text,
                config.node,
                device=config.device,
                command=config.command,
                timeout_s=config.timeout_s,
                closed=closed,
            )
            if not sent.on_air:
                pacer.undo(now)
            return sent.error, int(sent.on_air), sent.retry
        finally:
            pacer.busy.release()

    def body(self, config: OutputConfig, events: list[dict[str, Any]]) -> tuple[bytes, str]:
        """What goes in the request, and its content type: one event as it is, or a batch
        (``batched``)."""
        if config.kind == "mesh":
            return as_mesh_line(events[0], config.max_bytes).encode(), "text/plain; charset=utf-8"
        if config.format == "cap":
            from wavescribe.alerts.cap import to_cap

            ev = events[0]
            alert = {
                "id": ev["id"],
                "rule": ev["rule"],
                "severity": ev["severity"],
                "first_at": ev["first_at"] or 0,
                "last_at": ev["last_at"] or 0,
                "stations": [s["id"] for s in ev["stations"]],
                "language": ev["language"],
                "quote": ev["text"],
                "terms": ev["terms"],
                "mentions": ev["mentions"],
                "summaries": ev["translations"],
                "kind": ev.get("kind"),
                "change": ev.get("change"),
                "status": ev.get("status"),
                "checked": ev.get("checked"),
            }
            names = {s["id"]: s["name"] for s in ev["stations"]}
            return to_cap(alert, station_names=names).encode(), "application/xml; charset=utf-8"
        if config.format == "line":  # alerts only: one per request
            return as_line(events[0], config.max_bytes).encode(), "text/plain; charset=utf-8"
        if config.kind == "ntfy":  # the title says what the text's first line would
            text = as_text(events[0], config.languages).split("\n", 1)[-1]
            return text.encode(), "text/plain; charset=utf-8"
        payload = (
            events[0]
            if not batched(config, events)
            else {
                "type": "batch",
                "version": 1,
                "node": events[0]["node"],
                "events": events,
            }
        )
        if config.format == "text":
            return as_text(payload, config.languages).encode(), "text/plain; charset=utf-8"
        if config.format == "chat":  # the text, as chat services' incoming webhooks take it
            text = as_text(payload, config.languages)
            return to_json(chat_message(config.url, text)).encode(), "application/json"
        # An alert's ``delivery_id`` is in the event, so in the JSON, and so under the signature.
        return to_json(payload).encode(), "application/json"  # never NaN: not JSON

    def send(
        self,
        config: OutputConfig,
        events: list[dict[str, Any]],
        *,
        stats: _Stats | None = None,
        closed: Callable[[], bool] = lambda: False,
        attempts: int | None = None,
        after_restart: bool = False,
    ) -> dict[str, Any]:
        """POST one request with retries; returns its log entry. ``after_restart``: the alert
        was raised by an earlier run and waited in the outbox."""
        return self.deliver(
            config,
            events,
            stats=stats,
            closed=closed,
            attempts=attempts,
            after_restart=after_restart,
        )[0]

    def deliver(
        self,
        config: OutputConfig,
        events: list[dict[str, Any]],
        *,
        stats: _Stats | None = None,
        closed: Callable[[], bool] = lambda: False,
        attempts: int | None = None,
        after_restart: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """``send``, and whether what didn't get there is worth sending again later: a webhook
        that couldn't be reached or asked to wait, a mesh node that didn't acknowledge."""
        body, ctype = self.body(config, events)
        kind = "batch" if len(events) > 1 or batched(config, events) else events[0]["type"]
        ref = ",".join(str(e.get("id")) for e in events[:20] if e.get("id") is not None) or None
        test = len(events) == 1 and events[0].get("test") is True  # the Test button's sample
        if test:
            ref = TEST_REF
        delivery = events[0].get("delivery_id") if kind == "alert" else None
        headers = {
            "Content-Type": ctype,
            "User-Agent": f"wavescribe/{__version__}",
            "X-Wavescribe-Event": kind,
            **(ntfy_headers(events[0]) if config.kind == "ntfy" else {}),
            **config.headers,
        }
        if delivery:  # the same on every try of this alert to this output, also after a restart
            headers[DELIVERY_HEADER] = delivery
        if config.secret:
            ts = str(int(time.time()))
            headers["X-Wavescribe-Timestamp"] = ts
            headers["X-Wavescribe-Signature"] = sign(config.secret, ts, body)
        tries = attempts or (ALERT_ATTEMPTS if kind == "alert" else OTHER_ATTEMPTS)
        status: int | None = None
        error: str | None = None
        n = 0
        t0 = time.perf_counter()
        if config.kind == "mesh":  # one try: the node itself sends a message again a few times
            tries = 0
            error, n, retry = self._to_mesh(config, body.decode("utf-8"), closed)
        for n in range(1, tries + 1):
            try:
                got = self._transport(config.url, body, headers, config.timeout_s)
                status, answer = int(got), getattr(got, "answer", None)
                error = None if 200 <= status < 300 else failures.http_status(status, answer)
            except Redirected as e:  # not followed: the headers and signature stay here
                status, error = e.status, str(e)[:300]
            except (OSError, ValueError) as e:  # URLError, timeouts, refused connections
                status, error = None, failures.network(e, config.timeout_s)[:300]
            except http.client.HTTPException as e:  # an answer that isn't HTTP, or cut short
                status, error = None, failures.cut_short(e)[:300]
            if error is None:
                break
            if not _retryable(status) or n == tries or closed():
                break
            self._sleep(min(60.0, 2.0**n))
            if closed():  # stopped while it waited: nothing more goes to this URL
                break
        ok = error is None
        if config.kind != "mesh":
            retry = _retryable(status)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        entry = {
            "t": time.time(),
            "output": config.id,
            "event": kind,
            "ref": ref,
            "ok": ok,
            "status": status,
            "error": error,
            "attempts": n,
            "ms": ms,
            "delivery": delivery,
            "after_restart": after_restart,
            "test": test,
        }
        if stats is not None:
            if ok:
                stats.sent += 1
                stats.last_ok_at = entry["t"]
            else:
                stats.failed += 1
                stats.last_error, stats.last_error_at = error, entry["t"]
            stats.last_status = status
        self._record(entry)
        level = logging.INFO if ok else logging.WARNING
        event(
            log,
            "output",
            level=level,
            output=config.id,
            kind=kind,
            n=len(events),
            ok=ok,
            status=status,
            error=error,
            attempts=n,
            ms=ms,
        )
        return entry, not ok and retry

    def _record(self, entry: dict[str, Any]) -> None:
        """Put a delivery into the log the page shows (and the store's ``deliveries``)."""
        self._log.appendleft(entry)
        if self.store is not None:
            try:
                self.store.add_delivery(
                    entry["output"],
                    entry["event"],
                    entry["ref"],
                    entry["ok"],
                    entry["status"],
                    entry["error"],
                    entry["attempts"],
                    entry["ms"],
                    delivery=entry["delivery"],
                    after_restart=entry["after_restart"],
                )
            except Exception:
                log.exception("could not log the delivery")

    def test(self, config: OutputConfig) -> dict[str, Any]:
        """Send one sample event now (no retries) and report what came back. It is marked
        ``"test": true``: a Wavescribe that takes pushes answers it and keeps nothing. It counts
        with the output's sent and failed, and the log marks it as a test (``"test": true``,
        ref ``test``)."""
        node = self._node()
        now = time.time()
        sample: dict[str, Any]
        if "alert" in config.events:
            sample = alert_event(
                {
                    "id": 0,
                    "rule": "test",
                    "severity": "medium",
                    "status": "test",
                    "first_at": now,
                    "last_at": now,
                    "stations": [],
                    "language": "en",
                    "quote": "This is a test alert from Wavescribe.",
                    "terms": ["test"],
                },
                {},
                node,
            )
            sample["test"] = True
            sample["delivery_id"] = uuid.uuid4().hex  # as a real alert has one
        else:
            sample = utterance_event(
                {
                    "id": None,
                    "station": "test",
                    "t_start": now,
                    "duration": 1.0,
                    "language": "en",
                    "text": "This is a test from Wavescribe.",
                    "translations": {},
                },
                {},
                node,
            )
            sample["test"] = True
        with self._lock:
            worker = self._workers.get(config.id)
        stats = worker.stats if worker is not None and worker.config == config else None
        return self.send(config, [sample], attempts=1, stats=stats)

    def status(self) -> dict[str, dict[str, Any]]:
        """Per output: its counters since it was started or last changed, what is queued, and
        the alerts that haven't got there yet."""
        with self._lock:
            workers = list(self._workers.values())
        now = self.clock()
        out = {
            w.config.id: {**asdict(w.stats), "queued": w.queued(), **w.alerts(now)} for w in workers
        }
        for w in workers:
            if w.config.kind == "mesh":
                out[w.config.id]["mesh"] = self._mesh_status(w.config)
        return out

    def recent(self, output_id: str | None = None) -> list[dict[str, Any]]:
        """The delivery log, newest first; a test delivery says ``"test": true``."""
        if self.store is not None:
            return [
                {**r, "test": r.get("ref") == TEST_REF} for r in self.store.deliveries(output_id)
            ]
        return [e for e in list(self._log) if output_id in (None, e["output"])]
