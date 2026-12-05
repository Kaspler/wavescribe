# SPDX-License-Identifier: Apache-2.0
"""What happened on the radio, over time: the Radio map's Events layer
(``GET /api/v1/radio/events``), grouped by band.

What is recorded, and from where:

- ``writing``: a kept station running and receiving, every ``BEAT_S`` (``on_air``), with the
  receiver writing it; ``how`` is ``listen`` for a station that writes no text.
- a receiver's trouble (``unplugged``, ``busy``, ``stalled``, ``failed``): as it changes
  (``sdr.on_trouble``) and every ``BEAT_S`` (``sdr.trouble_of``, which also knows what the USB
  registry said of a dongle nothing has opened).
- ``overload``: a receiver whose converter clipped hard (``CLIPPING``) in one of its level
  periods (``sdr.on_level``), with its window then.
- ``gain_lowered``: a receiver that stepped its gain down by itself, overloading through its
  upconverter (``sdr.on_gain_lowered``, radio/gain_step.py): one line per step, with its window
  and the gain it went down to.
- ``seen``: radio the receivers' detectors held (each settled look's wide signals, each narrow
  transmission: radio/marking.py) or a sweep found: open and digital radio (``SEEN_CLASSES``),
  and private radio once the person has confirmed they may listen to it (``lit``).
- ``said``: until then, a transmission on private radio, from the detectors and from band
  watches: its time and frequency, not its words, voice or strength.

Spans, not points. An event extends the open span of its kind at its place when it comes within
``GAP_S`` of it (a transmission adds to its ``count``), so a station seen all day is one row,
not a row per look. Spans are held in memory and written once every ``FLUSH_S`` (and when serve
stops) as rows of the store's ``radio_events``; nothing on a dongle's thread touches the disk.

How long a row is kept is its class's text retention, the rule catches and marks follow, never
past the store's own and never past ``KEPT_DAYS`` (``kept_days``). A class whose text is not
kept (private radio by default) is never written: its spans live in memory for this run and are
gone on restart, and a class switched to "not kept" loses its rows at once (the store prunes on
every retention change) and is filtered out of answers until then. Digital radio, which gives
no words, is kept as open radio (``bandplan.where_days``). Receiver events have no class: the
store's own retention.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from wavescribe.dsp import NARROW_MARGIN_HZ
from wavescribe.dsp.activity import CLIPPING
from wavescribe.radio import bandplan
from wavescribe.radio.ladder import WIDE_HZ
from wavescribe.radio.marks import AM, NARROW, WIDE, snapped
from wavescribe.rules import SEVERITIES

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.radio.watch import Catch
    from wavescribe.sources.sdr import RtlSdrDevice
    from wavescribe.store import Store

log = logging.getLogger(__name__)

BEAT_S = 60.0  # how often the stations on the air and the receivers' troubles are noted
FLUSH_S = 60.0  # how often the spans are written
KEPT_DAYS = 30.0  # the longest any row is kept: the map goes back a week
LEVEL_S = 30.0  # a receiver's level period (sources/sdr.py LEVEL_LOG_S)
GAP_S = {
    "writing": 2.5 * BEAT_S,
    "trouble": 2.5 * BEAT_S,
    "overload": 2.5 * LEVEL_S,
    "gain_lowered": 0.0,  # each step a line of its own
    "seen": 60.0,
    "said": 60.0,
}
TROUBLES = ("unplugged", "busy", "stalled", "failed")
SEEN_CLASSES = ("broadcast", "amateur", "utility", "digital")  # private radio: see ``lit``
MEMORY_S = 7 * 86_400.0  # spans held for this run only go after this long
MEMORY_MAX = 5_000  # and past this many, the oldest first
OPEN_MAX = 4_000  # open spans at once; past it, the one touched longest ago is closed
EVENTS_MAX = 2_000  # events in one answer; past it the buckets widen
BUCKET_MAX_S = 6 * 3_600.0
LONGEST_S = 7 * 86_400.0  # the widest range one answer covers


def lit(privacy: str) -> bool:
    """Whether what is found of ``privacy`` is ``seen`` (with its shape and receiver, its catches
    and alerts): open and digital radio, and private radio once the person has confirmed they
    may listen to it (until then a transmission on it is only ``said``). The default, not a
    ban: radio/confirmations.py."""
    if privacy in SEEN_CLASSES:
        return True
    from wavescribe.radio import plan

    return privacy == "private" and plan.may_listen("private")


def kept_days(store: Store | None) -> dict[str | None, float]:
    """How long each class's rows are kept, in days (0: never written): where and when its
    signals were found (``bandplan.where_days``: digital radio as open radio), never past the
    store's own nor ``KEPT_DAYS``; ``None`` is the receivers' events, which have no class."""
    own = store.max_text_age_s / 86_400 if store is not None and store.max_text_age_s else None
    cap = KEPT_DAYS if own is None else min(own, KEPT_DAYS)
    days: dict[str | None, float] = {None: cap}
    for cls in bandplan.POLICIES:
        d = bandplan.where_days(cls)
        days[cls] = cap if d is None else min(d, cap)
    return days


@dataclass
class Span:
    """One event, or several of one kind at one place close together."""

    kind: str
    t_start: float
    t_end: float
    freq_hz: int | None = None
    band: str | None = None
    privacy: str | None = None  # None: a receiver's own event, which has no class
    receiver: str | None = None
    station: str | None = None
    how: str | None = None  # seen and said: wide|narrow|am; writing: text|listen
    lo_hz: int | None = None  # overload, gain_lowered: the receiver's window then
    hi_hz: int | None = None
    # overload: the worst share of samples clipped; gain_lowered: the gain it went down to, dB
    level: float | None = None
    count: int = 1
    row: int | None = None  # its row in the store, once written
    dirty: bool = True

    def values(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "freq_hz": self.freq_hz,
            "band": self.band,
            "privacy": self.privacy,
            "receiver": self.receiver,
            "station_id": self.station,
            "how": self.how,
            "lo_hz": self.lo_hz,
            "hi_hz": self.hi_hz,
            "level": self.level,
            "count": self.count,
        }


@dataclass(frozen=True)
class OnAir:
    """A kept station running and receiving now (``on_air``)."""

    station: str
    receiver: str | None
    freq_hz: int | None
    privacy: str
    band: str | None = None
    listen_only: bool = False


class History:
    def __init__(
        self,
        store: Store | None,
        region: Callable[[], str] | str = bandplan.AUTO,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self._region = region if callable(region) else (lambda: region)
        self._clock = clock
        self._lock = threading.Lock()
        self._open: dict[tuple, Span] = {}
        self._done: list[Span] = []  # closed, not written yet
        self._memory: deque[Span] = deque(maxlen=MEMORY_MAX)  # closed, of this run only
        self._troubles: dict[str, str | None] = {}  # receiver -> its trouble as last told
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None
        self._source: Callable[[], tuple[Iterable[OnAir], Mapping[str, str | None]]] | None
        self._source = None

    # -- recording, from any thread: memory only ---------------------------------------------

    def seen(
        self,
        t_start: float,
        freq_hz: float,
        width_hz: float,
        shape: str | None = None,
        *,
        t_end: float | None = None,
        receiver: str | None = None,
        transmission: bool = False,
    ) -> None:
        """Something a detector held (``receiver``) or a sweep found (none): ``seen`` where it
        is ``lit``, else ``said`` for a transmission on private radio (``transmission``: one
        that started and ended) and nothing for anything else on it. ``shape`` (wide, narrow,
        am) by default from the width and the band."""
        band = bandplan.lookup(freq_hz, self._region(), width_hz)
        privacy = band.privacy if band else "private"  # as ``bandplan.privacy_of``
        if lit(privacy):
            kind = "seen"
        elif privacy == "private" and transmission:
            kind = "said"
        else:
            return
        if shape is None:
            shape = WIDE if width_hz >= WIDE_HZ else AM if band and band.mode == "am" else NARROW
        place = snapped(freq_hz, band, shape)
        span = Span(
            kind,
            t_start,
            t_end or t_start,
            place,
            band.id if band else None,
            privacy,
            receiver,
            how=shape,
        )
        self._touch((kind, place, shape), span, counted=transmission or receiver is None)

    def caught(self, catch: Catch) -> None:
        """A band watch's transmission (``watch.subscribe``): on private radio, that something
        was said there and when, unless the catches table keeps it and it is ``lit``; the
        catches table keeps the others' (``Store.add_catch``)."""
        if catch.privacy != "private" or catch.voice is False:
            return
        if lit("private") and bandplan.POLICIES["private"].text_days != 0:
            return  # a catch like any other: ``answer`` reads it from the catches table
        region = self._region()
        band = bandplan.lookup(catch.freq_hz, region)
        place = snapped(catch.freq_hz, band, NARROW)
        band_id = catch.band or (band.id if band else None)
        span = Span("said", catch.t_start, catch.t_end, place, band_id, "private", how=NARROW)
        self._touch(("said", place, NARROW), span, counted=True)

    def level(self, device: RtlSdrDevice, clipped_max: float) -> None:
        """A receiver's level period ended (``sdr.on_level``): an overload where it clipped
        hard."""
        if clipped_max < CLIPPING:
            return
        cfg = device.config
        t = self._clock()
        half = cfg.sample_rate / 2 - NARROW_MARGIN_HZ
        band = bandplan.lookup(cfg.center_hz, self._region())
        span = Span(
            "overload",
            t - LEVEL_S,
            t,
            int(cfg.center_hz),
            band.id if band else None,
            receiver=cfg.id,
            lo_hz=int(cfg.center_hz - half),
            hi_hz=int(cfg.center_hz + half),
            level=round(clipped_max, 4),
        )
        self._touch(("overload", cfg.id), span, gap="overload")

    def lowered(self, device: RtlSdrDevice, gain_db: float) -> None:
        """A receiver stepped its gain down to ``gain_db`` by itself, overloading
        (``sdr.on_gain_lowered``): a line of its own, never joined to another step."""
        cfg = device.config
        t = self._clock()
        half = cfg.sample_rate / 2 - NARROW_MARGIN_HZ
        band = bandplan.lookup(cfg.center_hz, self._region())
        span = Span(
            "gain_lowered",
            t,
            t,
            int(cfg.center_hz),
            band.id if band else None,
            receiver=cfg.id,
            lo_hz=int(cfg.center_hz - half),
            hi_hz=int(cfg.center_hz + half),
            level=gain_db,
        )
        self._touch(("gain_lowered", cfg.id, t, gain_db), span)

    def trouble(self, device: RtlSdrDevice) -> None:
        """A receiver's trouble changed (``sdr.on_trouble``, on its thread)."""
        self.troubled(device.config.id, device.trouble, self._clock())

    def troubled(self, receiver: str, trouble: str | None, t: float) -> None:
        """What keeps ``receiver`` from sending samples at ``t`` (None: nothing)."""
        with self._lock:
            was = self._troubles.get(receiver)
            self._troubles[receiver] = trouble
            if was is not None and was != trouble:
                old = self._open.pop((was, receiver), None)
                if old is not None:
                    old.t_end, old.dirty = max(old.t_end, t), True
                    self._done.append(old)
        if trouble in TROUBLES:
            self._touch((trouble, receiver), Span(trouble, t, t, receiver=receiver), gap="trouble")

    def beat(
        self, on_air: Iterable[OnAir], troubles: Mapping[str, str | None], t: float | None = None
    ) -> None:
        """The stations on the air and each receiver's trouble now (``on_air``)."""
        t = self._clock() if t is None else t
        for s in on_air:
            if s.privacy == "digital":
                continue
            span = Span(
                "writing",
                t,
                t,
                s.freq_hz,
                s.band,
                s.privacy,
                s.receiver,
                s.station,
                how="listen" if s.listen_only else "text",
            )
            with self._lock:
                old = self._open.get(("writing", s.station))
                if old is not None and old.receiver != s.receiver:  # written by another now
                    self._done.append(self._open.pop(("writing", s.station)))
            self._touch(("writing", s.station), span, gap="writing")
        for receiver, trouble in troubles.items():
            self.troubled(receiver, trouble, t)

    def _touch(
        self, key: tuple, span: Span, *, gap: str | None = None, counted: bool = False
    ) -> None:
        with self._lock:
            s = self._open.get(key)
            if s is not None and span.t_start - s.t_end <= GAP_S[gap or span.kind]:
                s.t_start = min(s.t_start, span.t_start)
                s.t_end = max(s.t_end, span.t_end)
                if counted:
                    s.count += 1
                if span.level is not None and span.kind == "overload":
                    s.level = max(s.level or 0.0, span.level)
                    s.lo_hz, s.hi_hz = span.lo_hz, span.hi_hz
                s.dirty = True
                return
            if s is not None:
                self._done.append(s)
            self._open[key] = span
            if len(self._open) > OPEN_MAX:
                oldest = min(self._open, key=lambda k: self._open[k].t_end)
                self._done.append(self._open.pop(oldest))

    # -- writing -----------------------------------------------------------------------------

    def start(self, source: Callable[[], tuple[Iterable[OnAir], Mapping[str, str | None]]]) -> None:
        """Beat from ``source`` every ``BEAT_S`` and write every ``FLUSH_S``, on a thread of
        its own, until ``close``."""
        self._source = source
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="radio-history")
            self._thread.start()

    def _run(self) -> None:
        next_beat = 0.0
        while not self._closed.is_set():
            try:
                if self._source is not None and time.monotonic() >= next_beat:
                    next_beat = time.monotonic() + BEAT_S
                    self.beat(*self._source())
                self.flush()
            except Exception:  # a closed store, a page change mid-read: try again next time
                log.exception("the radio's history wasn't noted")
            self._closed.wait(min(BEAT_S, FLUSH_S))

    def close(self) -> None:
        """Stop beating and write what is open (kept classes only): serve stops."""
        self._closed.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        try:
            self.flush(closing=True)
        except Exception:
            log.exception("the radio's history wasn't written")

    def flush(self, now: float | None = None, *, closing: bool = False) -> int:
        """Close the spans nothing has extended within their gap, write what changed of the
        kept classes, and hold the rest in memory. How many rows were written."""
        now = self._clock() if now is None else now
        days = kept_days(self.store)
        with self._lock:
            for key, s in list(self._open.items()):
                gap = GAP_S["trouble" if s.kind in TROUBLES else s.kind]
                if closing or now - s.t_end > gap:
                    self._done.append(self._open.pop(key))
            done, self._done = self._done, []
            write: list[Span] = []
            for s in [*self._open.values(), *done]:
                if days.get(s.privacy, 0.0) <= 0 or self.store is None:
                    s.row = None  # its rows go with the class's keeping (``Store.prune_history``)
                elif s.dirty:
                    s.dirty = False
                    write.append(s)
            for s in done:
                if days.get(s.privacy, 0.0) <= 0 or self.store is None:
                    self._memory.append(s)
            edge = now - MEMORY_S
            while self._memory and self._memory[0].t_end < edge:
                self._memory.popleft()
            values = [(s.row, s.values()) for s in write]
        if not write or self.store is None:
            return 0
        try:
            rows = self.store.save_history(values)
        except Exception:
            with self._lock:
                for s in write:
                    s.dirty = True
                    if s not in self._open.values():
                        self._done.append(s)
            raise
        with self._lock:
            for s, row in zip(write, rows, strict=True):
                s.row = row
        return len(write)

    # -- the page ----------------------------------------------------------------------------

    def view(
        self, since: float, until: float, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """``GET /api/v1/radio/events``: everything between ``since`` and ``until``, rows
        per band (lowest first) with counts per kind, the receivers' troubles apart, and the
        classes shown from this run only (``memory_only``). Spans of one kind at one place
        closer than ``bucket_s`` are one, their counts summed; at most ``EVENTS_MAX``.

        ``kinds``: the kinds of radio the caller may be given (None: every kind). An event that
        may not be told (``_told``) is left out before it is grouped, so no band is listed for
        it: a band's kind isn't enough, since a band watch can catch private radio inside a
        utility band. A receiver's troubles have no frequency and stay."""
        now = self._clock()
        until = min(until, now)
        since = max(since, until - LONGEST_S)
        days = kept_days(self.store)
        region = self._region()

        def kept(cls: str | None, t_end: float) -> bool:
            d = days.get(cls, 0.0)
            return d > 0 and t_end >= now - d * 86_400

        with self._lock:
            mine = [
                replace(s)
                for s in [*self._open.values(), *self._done, *self._memory]
                if s.t_end >= since and s.t_start <= until
            ]
        rows = {s.row for s in mine if s.row is not None}
        events = [_event(s) for s in mine]
        if self.store is not None:
            for r in self.store.history(since, until):
                if r["id"] not in rows and kept(r["privacy"], r["t_end"]):
                    events.append(_event(_span(r)))
            for c in self.store.history_catches(since, until):
                if lit(c["privacy"]) and kept(c["privacy"], c["t_end"]):
                    events.append(
                        {
                            "kind": "caught",
                            "t_start": c["t_start"],
                            "t_end": c["t_end"],
                            "count": 1,
                            "freq_hz": c["freq_hz"],
                            "band": c["band"],
                            "privacy": c["privacy"],
                            "id": c["id"],
                            "station": c["station_id"],
                            "voice": None if c["voice"] is None else bool(c["voice"]),
                        }
                    )
            for a in self.store.history_alerts(since, until):
                if lit(a["privacy"]):
                    band = bandplan.lookup(a["freq_hz"], region)
                    events.append(
                        {
                            "kind": "alert",
                            "t_start": a["first_at"],
                            "t_end": a["last_at"],
                            "count": 1,
                            "freq_hz": a["freq_hz"],
                            "band": band.id if band else None,
                            "privacy": a["privacy"],
                            "id": a["id"],
                            "station": a["station_id"],
                            "severity": a["severity"],
                        }
                    )
        events = [e for e in events if e["kind"] in TROUBLES or e.get("freq_hz") is not None]
        events = [e for e in events if _told(e, kinds, region)]
        span_s = until - since
        bucket = 0.0 if span_s <= 3_600 else 300.0 if span_s <= 86_400 else 3_600.0
        merged = _merged(events, bucket)
        while len(merged) > EVENTS_MAX and bucket < BUCKET_MAX_S:
            bucket = min(max(bucket * 2, 300.0), BUCKET_MAX_S)
            merged = _merged(events, bucket)
        truncated = len(merged) > EVENTS_MAX
        if truncated:
            merged = sorted(merged, key=lambda e: e["t_end"])[-EVENTS_MAX:]
        return {
            "since": round(since, 1),
            "until": round(until, 1),
            "bucket_s": bucket,
            **_grouped(merged, region),
            "truncated": truncated,
            "memory_only": sorted(c for c, d in days.items() if c and d <= 0),
        }


def on_air(app: App) -> tuple[list[OnAir], dict[str, str | None]]:
    """The kept stations running and receiving now, each with the receiver writing it, and
    each configured receiver's trouble: what the serve app beats (``History.start``)."""
    from wavescribe.sources import sdr

    pipeline = getattr(app, "pipeline", None)
    status = pipeline.status()["stations"] if pipeline is not None else {}
    writing = app.keeper.writing(app.config)
    out = []
    for s in app.config.stations:
        st = status.get(s.id)
        if st is None or not st.get("connected") or st.get("stopping"):
            continue
        out.append(
            OnAir(
                s.id,
                writing.get(s.id),
                s.sdr.freq_hz if s.sdr else None,
                bandplan.class_of(s),
                s.band,
                listen_only=not s.transcribe,
            )
        )
    troubles = {d.id: sdr.trouble_of(d.serial) for d in app.config.devices}
    return out, troubles


def _span(r: Mapping[str, Any]) -> Span:
    return Span(
        r["kind"],
        r["t_start"],
        r["t_end"],
        r["freq_hz"],
        r["band"],
        r["privacy"],
        r["receiver"],
        r["station_id"],
        r["how"],
        r["lo_hz"],
        r["hi_hz"],
        r["level"],
        r["count"],
        r["id"],
        dirty=False,
    )


def _told(e: Mapping[str, Any], kinds: Collection[str] | None, region: str) -> bool:
    """Whether a caller given the kinds of radio ``kinds`` (None: every kind) may be told of an
    event (``bandplan.may_tell_where``): an overload or a step down of a receiver's gain by its
    receiver's centre, which says where the receiver is; anything else with a frequency by its
    own kind, private when none was recorded, as for every class nobody recorded. A receiver's
    trouble has no frequency and is always told."""
    if e.get("freq_hz") is None:
        return True
    if e["kind"] in ("overload", "gain_lowered"):
        return bandplan.may_tell_where(kinds, e["freq_hz"], region)
    return bandplan.may_tell_where(kinds, None, region, e.get("privacy") or "private")


def _event(s: Span) -> dict[str, Any]:
    """A span as the page reads it: a ``said`` span has no words, voice or strength."""
    e: dict[str, Any] = {
        "kind": s.kind,
        "t_start": s.t_start,
        "t_end": s.t_end,
        "count": s.count,
        "freq_hz": s.freq_hz,
        "band": s.band,
        "privacy": s.privacy,
    }
    if s.kind == "writing":
        e |= {"station": s.station, "receiver": s.receiver, "listen_only": s.how == "listen"}
    elif s.kind == "seen":
        e |= {"shape": s.how, "receiver": s.receiver}
    elif s.kind == "said":
        e["shape"] = s.how
    elif s.kind == "overload":
        e |= {"receiver": s.receiver, "lo_hz": s.lo_hz, "hi_hz": s.hi_hz, "clipped": s.level}
    elif s.kind == "gain_lowered":
        e |= {"receiver": s.receiver, "lo_hz": s.lo_hz, "hi_hz": s.hi_hz, "gain_db": s.level}
    else:  # a receiver's trouble
        e = {"kind": s.kind, "t_start": s.t_start, "t_end": s.t_end, "receiver": s.receiver}
    return e


def _merged(events: list[dict[str, Any]], bucket_s: float) -> list[dict[str, Any]]:
    """Events of one kind at one place (and station, receiver) closer than ``bucket_s``, as
    one: counts summed, the highest severity, an id only where it is still one event."""

    def key(e: dict[str, Any]) -> tuple:
        return (
            e["kind"],
            e.get("freq_hz") or 0,
            e.get("station") or "",
            e.get("receiver") or "",
            e.get("shape") or "",
        )

    out: list[dict[str, Any]] = []
    last: dict[tuple, dict[str, Any]] = {}
    for e in sorted(events, key=lambda e: (key(e), e["t_start"])):
        k, prev = key(e), last.get(key(e))
        if prev is not None and e["t_start"] - prev["t_end"] <= bucket_s:
            prev["t_end"] = max(prev["t_end"], e["t_end"])
            if "count" in prev:  # a receiver's trouble has none
                prev["count"] += e.get("count", 1)
            prev.pop("id", None)
            if "severity" in e and _rank(e["severity"]) > _rank(prev["severity"]):
                prev["severity"] = e["severity"]
            if e.get("clipped") is not None:
                prev["clipped"] = max(prev.get("clipped") or 0.0, e["clipped"])
            if e.get("gain_db") is not None:  # steps down joined: the lowest it went to
                low = prev["gain_db"] if prev.get("gain_db") is not None else e["gain_db"]
                prev["gain_db"] = min(low, e["gain_db"])
            if e.get("voice"):
                prev["voice"] = True
            continue
        e = dict(e)
        last[k] = e
        out.append(e)
    for e in out:
        e["t_start"], e["t_end"] = round(e["t_start"], 1), round(e["t_end"], 1)
    return sorted(out, key=lambda e: e["t_start"])


def _rank(severity: str | None) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else -1


def _grouped(events: list[dict[str, Any]], region: str) -> dict[str, Any]:
    bands: dict[str, dict[str, Any]] = {}
    receivers, elsewhere = [], []
    for e in events:
        if e["kind"] in TROUBLES:
            receivers.append(e)
            continue
        band = _band(e.get("band"), region)
        if band is None:
            elsewhere.append(e)
            continue
        row = bands.setdefault(
            band.id,
            {
                "band": band.id,
                "lo_hz": band.start_hz,
                "hi_hz": band.stop_hz,
                "privacy": band.privacy,
                "counts": {},
                "events": [],
            },
        )
        e["band"] = band.id
        row["events"].append(e)
        row["counts"][e["kind"]] = row["counts"].get(e["kind"], 0) + e.get("count", 1)
    return {
        "bands": sorted(bands.values(), key=lambda b: (b["lo_hz"], b["hi_hz"])),
        "receivers": receivers,
        "elsewhere": elsewhere,
    }


def _band(band_id: str | None, region: str) -> bandplan.Band | None:
    if not band_id:
        return None
    try:
        return bandplan.region_band(band_id, region) or bandplan.find(band_id)
    except (KeyError, ValueError):
        return None
