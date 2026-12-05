# SPDX-License-Identifier: Apache-2.0
"""Marks: what the receivers' detectors saw at a place, kept across looks.

A mark is a place where something was seen: a wide signal (a broadcast station, a flat
block), a narrow transmission (a voice on a channel), or a carrier in an AM band. Its frequency
is the channel's centre when the measurement is within a quarter channel of one (in a band
with channels of its kind), else the nearest kHz; a later sighting this close (``STICKY_HZ``,
a quarter of a wide signal's width) is the same mark.

What the detector reports (``radio.receiver.Seen``) makes and updates marks. A **look** is a
receiver's window settled and hearing (not deaf) at one moment, with the wide signals its
detector holds then: every wide mark the window holds whole was there or wasn't.

- A wide mark seen in at least ``STEADY_SHARE`` of the looks that covered it, over looks at
  least ``STEADY_SPAN_S`` apart, is **steady** (so is one a broadcast entry of the heard
  catalogue already knew).
- A wide mark missed in ``GHOST_LOOKS`` looks in a row spanning ``GHOST_SPAN_S`` becomes a
  **ghost** ("not seen since …"), only if it was first seen ``GHOST_MIN_DB`` over the floor: a
  weak station present when a window lands may not be noted, which is no evidence it left. A
  look while the window is deaf counts for nothing.
- A narrow or AM mark is occasional: it is **active** while a transmission lasts and **quiet**
  after ("quiet now, last active …"), and it never becomes a ghost. "Quiet now" is only said of
  what was seen since Wavescribe started: marks read back after a restart are only "seen".

What a sweep finds (``rtl_power``: Look around, a scan of a band) makes and updates marks too
(``swept``), each find as if a detector had seen it once: a wide signal noted and seen in one
look, a narrow one a short transmission. A sweep is no look: it misses nothing, so it never
makes a ghost. Its strength is a sweep's, not a detector's, so a wide mark a sweep made never
becomes a ghost until a detector has noted it.

A mark is **New** at a place never found before, whatever found it: no mark there in what is
kept, none let go at the cap there, and no station the heard catalogue already knew. That it
**appeared** while watched is stricter: first noted after its place had ``SETTLE_S`` of
looking, since what is noted sooner may have been on the air all along (a sweep adds no
looking time: what it finds appeared only where a receiver had looked first).

What each finished stretch of a sweep and each receiver's latest look brought (``news``): the
marks found new, those back on the air, those still there and the wide ones not seen, so the
page can say it in a line.

Marks follow their class's text retention (``bandplan.where_days``; digital radio, with no
words, as open radio): ``rows`` gives only the marks that may be written, and private radio,
kept nowhere by default, stays in memory for the run. Nothing here demodulates; the ladder's
rungs (``radio.ladder``) attach to a mark as they are measured, and its shape, its name and
what a short listen heard (speech or music: ``KEPT_SOUNDS``) are written with it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple, Protocol

from wavescribe.radio import bandplan, ladder

WIDE, NARROW, AM = "wide", "narrow", "am"
KINDS = (WIDE, NARROW, AM)
STICKY_HZ = 2_000.0  # a narrow sighting this close to a mark is that mark
WIDE_STICKY = 0.25  # of a wide mark's width
WIDE_MIN_HZ = 40_000.0  # a wide signal's width when the detector gives none
HEARD_WIDE_HZ = 200_000.0  # the width an FM station scans heard is taken to have, as a place
STEADY_SHARE = 0.8
STEADY_SPAN_S = 600.0
GHOST_LOOKS = 3
GHOST_SPAN_S = 30.0
GHOST_MIN_DB = 10.0
MARKS_MAX = 2_000  # in memory; past it, idle narrow and AM marks seen longest ago go first
LET_GO_MAX = 10_000  # places of marks let go at the cap kept, the earliest let go first
SETTLE_S = 300.0  # looking time a place needs before what is first noted there appeared
SWEEP_NEWS_MAX = 40  # the latest sweeps' stretches whose news is kept
CELL_HZ = 100_000  # looking time is kept per this much of the dial
DAY_S = 86_400.0

# What a change to a mark is, for the screen and the catalogue.
NEW, ACTIVE, QUIET, STEADY, GHOST, BACK = "new", "active", "quiet", "steady", "ghost", "back"


@dataclass
class Mark:
    id: int
    freq_hz: int
    kind: str  # WIDE, NARROW or AM
    width_hz: float
    privacy: str
    band: str | None
    first_seen: float
    last_seen: float
    first_snr_db: float
    seen_looks: int = 0
    missed_looks: int = 0
    first_look: float | None = None  # the first and last look it was seen in
    last_look: float | None = None
    steady: bool = False
    ghost: bool = False
    last_active: float | None = None  # a narrow or AM mark's last transmission
    dismissed: bool = False
    # The ladder: rung 1 at once, the others as they are measured.
    place: ladder.Place | None = None
    looks_like: str | None = None  # rung 2: ``ladder.Shape.kind``
    ignored: bool = False  # the person asked not to be told it is new: never ``new`` again
    sound: ladder.Sound | None = None  # rung 3
    name: str | None = None  # rung 4
    # This run only.
    snr_db: float = 0.0  # the strongest a detector measured it this run
    # Never found here before: no mark at its place in what is kept (not read back from the
    # store), none let go there at the cap, no station the heard catalogue knew.
    new: bool = True
    # New, and appeared while its place was being looked at: first noted after its place had
    # ``SETTLE_S`` of looking (sooner, it may have been on the air all along).
    appeared: bool = False
    kept: bool = False  # read back from the store
    held_by: set[str] = field(default_factory=set)  # receivers whose detector holds it now
    active: bool = False
    since_start: bool = True  # seen since Wavescribe started
    miss_run: int = 0
    miss_from: float | None = None
    swept: bool = False  # made by a sweep, and no detector has noted it since
    shape: ladder.Shape | None = None  # rung 2 as measured this run (``looks_like`` is kept)

    @property
    def strength_db(self) -> float:
        """How strong it comes in here: the strongest a detector measured it."""
        return max(self.first_snr_db, self.snr_db)

    @property
    def here(self) -> bool:
        """A wide mark some receiver's detector holds now."""
        return bool(self.held_by)

    @property
    def state(self) -> str:
        """In a word, for the screen: "ghost", "active", "quiet", "here" or "seen"."""
        if self.ghost:
            return "ghost"
        if self.kind == WIDE:
            return "here" if self.here else "seen"
        if self.active:
            return "active"
        return "quiet" if self.since_start and self.last_active is not None else "seen"

    @property
    def rung(self) -> int:
        """The highest rung that says something of it."""
        if self.name:
            return 4
        if self.sound is not None:
            return 3
        return 2 if self.looks_like else 1


@dataclass(frozen=True)
class Change:
    what: str  # NEW, ACTIVE, QUIET, STEADY, GHOST or BACK
    mark: int


@dataclass(frozen=True)
class Look:
    """A receiver's window, settled, at ``t``: its edges, the wide signals its detector holds
    (centre, width), and whether it was deaf then."""

    receiver: str
    lo_hz: float
    hi_hz: float
    t: float
    wide: tuple[tuple[float, float], ...] = ()
    deaf: bool = False


@dataclass(frozen=True)
class Found:
    """What a sweep found at one place: its centre, its width, how far over the floor, and
    whether it is a wide signal (one the sweep saw whole: ``scan.wide_signals``)."""

    freq_hz: float
    width_hz: float
    snr_db: float
    wide: bool


@dataclass(frozen=True)
class Gone:
    """A mark let go at the cap, by its place (kind, Hz): enough for one heard there again to
    be the same mark, not New. Its class and last sighting rule it as they rule a mark."""

    id: int
    freq_hz: int
    width_hz: float
    privacy: str
    first_seen: float
    last_seen: float


@dataclass
class Marks:
    """Every mark, for all receivers. Safe to call from several threads."""

    region: str = bandplan.AUTO
    known: Sequence[int] = ()  # steady broadcast stations the heard catalogue knows (Hz)
    marks: dict[int, Mark] = field(default_factory=dict)
    _next: int = 1
    _tracks: dict[tuple[str, int], int] = field(default_factory=dict)
    # Looking time (s) per ``CELL_HZ`` of the windows receivers have landed in or looked at,
    # and each receiver's latest look since it landed (lo_hz, hi_hz, t, deaf). Bounded by the
    # dial.
    _looked: dict[int, float] = field(default_factory=dict)
    _last_look: dict[str, tuple[float, float, float, bool]] = field(default_factory=dict)
    let_go: int = 0  # marks let go at the cap this run
    # What each finished sweep stretch (the latest ``SWEEP_NEWS_MAX``) and each receiver's
    # latest look brought (``news``).
    _sweep_news: list[dict[str, Any]] = field(default_factory=list)
    _look_news: dict[str, dict[str, Any]] = field(default_factory=dict)
    _gone: dict[tuple[str, int], Gone] = field(default_factory=dict)  # their places
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # What the detectors report.

    def seen(
        self,
        receiver: str,
        kind: str,
        freq_hz: float,
        width_hz: float,
        snr_db: float,
        t_start: float,
        t_end: float | None,
        track: int,
    ) -> list[Change]:
        """One of a session's ``Seen`` (its fields): "noted"/"gone" for a wide signal,
        "start"/"end"/"short" for a transmission, "absorbed" for one that was a wide signal's."""
        with self._lock:
            if kind in ("noted", "gone"):
                return self._wide(receiver, kind == "noted", freq_hz, width_hz, snr_db, t_start)
            key = (receiver, track)
            if kind == "absorbed":
                m = self.marks.get(self._tracks.pop(key, -1))
                if m is not None and m.first_seen == t_start:
                    del self.marks[m.id]  # it never was a transmission of its own
                elif m is not None and m.id not in self._tracks.values():
                    m.active = False  # seen before: it stays, and nothing talks on it now
                return []
            if kind == "start":
                m, out = self._narrow(freq_hz, width_hz, snr_db, t_start)
                self._tracks[key] = m.id
                m.active, m.last_active = True, t_start
                return [*out, Change(ACTIVE, m.id)]
            m = self.marks.get(self._tracks.pop(key, -1))
            out = []
            if m is None:  # "short", or the start was before this run's marks
                m, out = self._narrow(freq_hz, width_hz, snr_db, t_start)
            end = t_end if t_end is not None else t_start
            m.active, m.last_active, m.last_seen = False, end, max(m.last_seen, end)
            m.since_start = True
            return [*out, Change(QUIET, m.id)]

    def take(self, receiver: str, seen: Any) -> list[Change]:
        """A session's ``radio.receiver.Seen``, as ``seen`` takes it."""
        s = seen
        return self.seen(
            receiver, s.kind, s.freq_hz, s.width_hz, s.snr_db, s.t_start, s.t_end, s.track
        )

    def landed(
        self, receiver: str, t: float, lo_hz: float | None = None, hi_hz: float | None = None
    ) -> list[Change]:
        """A receiver's window starts afresh (moved, or back after a gap): what its detector
        held is no longer held by it, and the transmissions it was following end there. The
        window (``lo_hz`` to ``hi_hz``) gathers looking time from its next look on (time away
        is none); one holding marks read back from the store has had its time already."""
        out: list[Change] = []
        with self._lock:
            self._last_look.pop(receiver, None)
            if lo_hz is not None and hi_hz is not None:
                kept = any(m.kept and lo_hz <= m.freq_hz <= hi_hz for m in self.marks.values())
                for c in _cells(lo_hz, hi_hz):
                    self._looked[c] = max(self._looked.get(c, 0.0), SETTLE_S if kept else 0.0)
            for m in self.marks.values():
                m.held_by.discard(receiver)
            for key in [k for k in self._tracks if k[0] == receiver]:
                m = self.marks.get(self._tracks.pop(key))
                if m is not None and m.active:
                    m.active, m.last_active = False, t
                    out.append(Change(QUIET, m.id))
        return out

    def look(self, look: Look) -> list[Change]:
        """A settled window: each wide mark inside it was there or wasn't; and the time since
        the receiver's last look (since it landed) is looking time there when both heard."""
        out: list[Change] = []
        with self._lock:
            last = self._last_look.get(look.receiver)
            self._last_look[look.receiver] = (look.lo_hz, look.hi_hz, look.t, look.deaf)
            if look.deaf:
                return []
            if last is not None and not last[3]:  # since landing, and since a look that heard
                for c in _cells(look.lo_hz, look.hi_hz):
                    self._looked[c] = self._looked.get(c, 0.0) + max(look.t - last[2], 0.0)
            # Where each is a mark (its raster), as a mark is placed: measured, a weak station
            # sits 10 to 20 kHz off its raster, more than its own width lets it be matched.
            held = [(self._at(WIDE, f, max(w, WIDE_MIN_HZ)), w) for f, w in look.wide]
            for f, w in held:  # held now, though noted before this run's marks: its strength
                if self._find(WIDE, f, w) is None:  # unknown, so it never becomes a ghost
                    out += self._wide(look.receiver, True, f, w, 0.0, look.t)
            still, missed = [], []
            for m in list(self.marks.values()):
                half = m.width_hz / 2
                whole = look.lo_hz <= m.freq_hz - half and m.freq_hz + half <= look.hi_hz
                if m.kind != WIDE or not whole:
                    continue  # only a wide mark the window holds whole
                if any(self._near(m, f) for f, _ in held):
                    out += self._seen_in(m, look.receiver, look.t)
                    still.append(m.id)
                    continue
                if not (m.ghost or m.dismissed):  # not seen just now (a ghost already isn't)
                    missed.append(m.id)
                out += self._missed_in(m, look.receiver, look.t)
            edges = (look.lo_hz, look.hi_hz, look.t)
            self._look_news[look.receiver] = _news(
                "look", look.receiver, *edges, out, still, missed
            )
        return out

    def swept(
        self,
        found: Iterable[Found],
        t: float,
        lo_hz: float | None = None,
        hi_hz: float | None = None,
    ) -> list[Change]:
        """What one sweep found, at ``t``: each find one sighting, as if a detector had seen it
        once. A wide signal in a band of narrow channels only (``out_of_place``), or a narrow
        one in a band of wide channels only (``Band.only``), is never a mark. The marks the
        sweep didn't find are not missed: a sweep is no look. With the stretch swept
        (``lo_hz`` to ``hi_hz``), what it brought is kept as its ``news``: the wide marks there
        it didn't find are not seen just now."""
        out: list[Change] = []
        with self._lock:
            ids: list[int] = []
            for f in found:
                m, changes = self._swept_wide(f, t) if f.wide else self._swept_narrow(f, t)
                out += changes
                if m is not None:
                    ids.append(m.id)
            if lo_hz is not None and hi_hz is not None:
                got = set(ids)
                missed = [
                    m.id
                    for m in self.marks.values()
                    if m.kind == WIDE
                    and not m.ghost
                    and not m.dismissed
                    and m.id not in got
                    and lo_hz <= m.freq_hz - m.width_hz / 2
                    and m.freq_hz + m.width_hz / 2 <= hi_hz
                ]
                news = _news("sweep", None, lo_hz, hi_hz, t, out, list(dict.fromkeys(ids)), missed)
                self._sweep_news = [*self._sweep_news, news][-SWEEP_NEWS_MAX:]
        return out

    def news(self) -> list[dict[str, Any]]:
        """What the latest sweep stretches and each receiver's latest look brought, oldest
        first: each ``{by, receiver, lo_hz, hi_hz, t, new, back, still, not_seen}``, the last
        four lists of mark ids (``by``: sweep or look; ``receiver``: the look's)."""
        with self._lock:
            return sorted([*self._sweep_news, *self._look_news.values()], key=lambda n: n["t"])

    def dismiss(self, mark_id: int) -> bool:
        """Forget a mark until it is on the air again (a ghost that comes back); whether there
        was one."""
        with self._lock:
            if mark_id not in self.marks:
                return False
            self.marks[mark_id].dismissed = True
            return True

    def ignore(self, mark_id: int, on: bool = True) -> bool:
        """Ignore a mark (``on``) or take that back: it stays where it is, and is never called
        new; whether there was one."""
        with self._lock:
            m = self.marks.get(mark_id)
            if m is None:
                return False
            m.ignored = on
            return True

    def describe(
        self,
        mark_id: int,
        *,
        shape: ladder.Shape | None = None,
        sound: ladder.Sound | None = None,
        name: str | None = None,
    ) -> None:
        """Attach what the ladder's rungs 2 to 4 measured."""
        with self._lock:
            m = self.marks.get(mark_id)
            if m is not None:
                self._describe(m, shape, sound, name)

    def shaped(
        self, freq_hz: float, width_hz: float, wide: bool, shape: ladder.Shape
    ) -> int | None:
        """Rung 2 measured by a receiver at a place (``radio.receiver``'s ``on_shape``): onto the
        mark there, if there is one; its id."""
        with self._lock:
            if wide:
                width = max(width_hz, WIDE_MIN_HZ)
                m = self._find(WIDE, self._at(WIDE, freq_hz, width), width)
            else:
                band = bandplan.lookup(freq_hz, self.region)
                kind = AM if band is not None and band.mode == "am" else NARROW
                m = self._find(kind, self._at(kind, freq_hz, width_hz), width_hz)
            if m is None:
                return None
            self._describe(m, shape, None, None)
            return m.id

    @staticmethod
    def _describe(
        m: Mark, shape: ladder.Shape | None, sound: ladder.Sound | None, name: str | None
    ) -> None:
        if shape is not None and shape.kind != "nothing":
            m.looks_like, m.shape = shape.kind, shape
        m.sound = sound or m.sound
        m.name = name or m.name

    def between(self, lo_hz: float, hi_hz: float, *, dismissed: bool = False) -> list[Mark]:
        with self._lock:
            return sorted(
                (
                    m
                    for m in self.marks.values()
                    if lo_hz <= m.freq_hz <= hi_hz and (dismissed or not m.dismissed)
                ),
                key=lambda m: m.freq_hz,
            )

    def reregion(self, region: str) -> set[Went]:
        """Every mark placed in ``region``'s band plan, its kind the stricter of the one it has
        and the one its place has there: a region alone never loosens a find, and one that
        makes it stricter rules how it is shown, kept and listened to from now on. The marks
        it put in a kind whose finds aren't kept (``bandplan.where_days`` 0)."""
        went: set[Went] = set()

        def kind(was: str, now: str, hz: int, wide: bool, width_hz: float) -> str:
            if now != was and bandplan.where_days(now) == 0:
                went.add(Went(now, hz, reach_hz(wide, width_hz), True))
            return now

        with self._lock:
            self.region = region
            for m in self.marks.values():
                m.place = ladder.place(m.freq_hz, region, m.width_hz if m.kind == WIDE else None)
                stricter = bandplan.stricter_kind(m.privacy, m.place.privacy)
                m.privacy = kind(m.privacy, stricter, m.freq_hz, m.kind == WIDE, m.width_hz)
            for key, g in self._gone.items():
                width = g.width_hz if key[0] == WIDE else None
                stricter = bandplan.stricter_kind(
                    g.privacy, bandplan.privacy_of(g.freq_hz, region, width)
                )
                now = kind(g.privacy, stricter, g.freq_hz, key[0] == WIDE, g.width_hz)
                self._gone[key] = replace(g, privacy=now)
        return went

    # What may be written, and reading it back.

    def rows(self, now: float, text_days: Mapping[str, float | None] | None = None) -> list[dict]:
        """The marks that may be written: those whose class keeps where they were found
        (``text_days``, by default ``bandplan.where_days``; None is the store's own retention,
        0 never), last seen within that many days."""
        days = text_days or {c: bandplan.where_days(c) for c in bandplan.POLICIES}
        with self._lock:
            keep = [m for m in self.marks.values() if _kept(m, days, now)]
            gone = [_gone_row(k, g) for k, g in self._gone.items() if _kept(g, days, now)]
            return [_row(m) for m in sorted(keep, key=lambda m: m.id)] + gone

    def drop_unkept(self, now: float, text_days: Mapping[str, float | None]) -> None:
        """Let go of the marks their class keeps no longer (``rows``' rule): those read back
        after a change to what is kept."""
        with self._lock:
            for m in [m for m in self.marks.values() if not _kept(m, text_days, now)]:
                del self.marks[m.id]
            self._gone = {k: g for k, g in self._gone.items() if _kept(g, text_days, now)}

    @classmethod
    def restore(
        cls, rows: Iterable[Mapping], *, region: str = bandplan.AUTO, known: Sequence[int] = ()
    ) -> Marks:
        """Marks read back: seen before this run, so never "new" and never "quiet now"."""
        marks = cls(region, known)
        for r in rows:
            marks._next = max(marks._next, int(r["id"]) + 1)
            if r.get("let_go"):
                marks._gone[(str(r["kind"]), int(r["freq_hz"]))] = Gone(
                    int(r["id"]),
                    int(r["freq_hz"]),
                    float(r["width_hz"]),
                    str(r["privacy"]),
                    float(r["first_seen"]),
                    float(r["last_seen"]),
                )
                continue
            m = Mark(
                int(r["id"]),
                int(r["freq_hz"]),
                str(r["kind"]),
                float(r["width_hz"]),
                str(r["privacy"]),
                r.get("band"),
                float(r["first_seen"]),
                float(r["last_seen"]),
                float(r["first_snr_db"]),
                int(r.get("seen_looks", 0)),
                int(r.get("missed_looks", 0)),
                r.get("first_look"),
                r.get("last_look"),
                bool(r.get("steady")),
                bool(r.get("ghost")),
                r.get("last_active"),
                bool(r.get("dismissed")),
            )
            m.looks_like, m.name = r.get("looks_like"), r.get("name")
            m.ignored = bool(r.get("ignored"))
            m.sound = _sound_of(r.get("sound"))  # what a short listen heard, before
            m.new, m.appeared, m.since_start, m.kept = False, False, False, True
            marks.marks[m.id] = m
        marks.reregion(region)  # each in its place, and of the kind it is there now
        return marks

    # Inside.

    def _wide(
        self, receiver: str, here: bool, freq: float, width: float, snr: float, t: float
    ) -> list[Change]:
        width = max(width, WIDE_MIN_HZ)
        if out_of_place(freq, width, self.region):
            return []
        m = self._find(WIDE, self._at(WIDE, freq, width), width)
        if m is None:
            if not here:
                return []
            m = self._make(WIDE, freq, width, snr, t)
            m.held_by.add(receiver)
            return [Change(NEW, m.id)] if m.new else []
        if not here:
            m.held_by.discard(receiver)
        else:
            m.held_by.add(receiver)
            m.last_seen = max(m.last_seen, t)
            m.width_hz = width
            m.since_start = True
            m.snr_db = max(m.snr_db, snr)
            if m.swept:  # a detector's measure of it at last: it may become a ghost now
                m.first_snr_db, m.swept = snr, False
            if m.ghost:
                m.ghost = m.dismissed = False  # forgotten until it came back: it has
                m.miss_run, m.miss_from = 0, None
                return [Change(BACK, m.id)]
        return []

    def _narrow(
        self, freq: float, width: float, snr: float, t: float, swept: bool = False
    ) -> tuple[Mark, list]:
        band = bandplan.lookup(freq, self.region)
        kind = AM if band is not None and band.mode == "am" else NARROW
        m = self._find(kind, self._at(kind, freq, width), width)
        if m is not None:
            m.last_seen = max(m.last_seen, t)
            m.since_start = True
            m.snr_db = max(m.snr_db, snr)
            return m, []
        m = self._make(kind, freq, width, snr, t, swept=swept)
        return m, [Change(NEW, m.id)] if m.new else []

    def _swept_wide(self, f: Found, t: float) -> tuple[Mark | None, list[Change]]:
        """A wide signal a sweep found, and its mark: noted, and seen in one look (no
        receiver's window holds it after). Made by the sweep, its strength is unknown to the
        ghost rule."""
        width = max(f.width_hz, WIDE_MIN_HZ)
        if out_of_place(f.freq_hz, width, self.region):
            return None, []
        out: list[Change] = []
        m = self._find(WIDE, self._at(WIDE, f.freq_hz, width), width)
        if m is None:
            m = self._make(WIDE, f.freq_hz, width, 0.0, t, swept=True)
            m.swept = True
            out += [Change(NEW, m.id)] if m.new else []
        return m, out + self._seen_in(m, None, t)

    def _swept_narrow(self, f: Found, t: float) -> tuple[Mark | None, list[Change]]:
        """A narrow signal a sweep found, and its mark: a short transmission at ``t``, unless a
        receiver follows one there now. In a band of wide channels only it is a steady carrier
        or nothing, never a mark."""
        band = bandplan.lookup(f.freq_hz, self.region)
        if band is not None and band.only == "wide":
            return None, []
        m, out = self._narrow(f.freq_hz, f.width_hz, f.snr_db, t, swept=True)
        if m.active:
            return m, out
        m.last_active = max(m.last_active or t, t)
        return m, [*out, Change(QUIET, m.id)]

    def _at(self, kind: str, freq: float, width: float) -> int:
        """Where a sighting's mark is: its channel's centre, as ``_make`` places the mark, so
        that each sighting is compared with the mark where the mark is."""
        return snapped(
            freq, bandplan.lookup(freq, self.region, width if kind == WIDE else None), kind
        )

    def _make(
        self, kind: str, freq: float, width: float, snr: float, t: float, swept: bool = False
    ) -> Mark:
        at = self._at(kind, freq, width)
        was = self._let_go_at(kind, at, width)
        at = was.freq_hz if was else at
        place = ladder.place(at, self.region, width if kind == WIDE else None)
        m = Mark(
            was.id if was else self._next,
            at,
            kind,
            width,
            place.privacy,
            place.band,
            was.first_seen if was else t,
            t,
            snr,
            place=place,
        )
        if was is not None:  # let go at the cap and heard again: the same mark, never New
            m.new = False
        if kind == WIDE and any(abs(k - at) <= WIDE_STICKY * width for k in self.known):
            m.new, m.steady = False, True
        # It appeared while watched only where its place had its looking time: sooner, it may
        # have been on the air all along. A window lands before its detector notes anything
        # there; a sweep adds no looking time.
        looked = self._looked.get(int(at // CELL_HZ), 0.0 if swept else SETTLE_S)
        m.appeared = m.new and looked >= SETTLE_S
        self._next += 1
        self.marks[m.id] = m
        self._bound(m)
        return m

    def _find(self, kind: str, freq: float, width: float) -> Mark | None:
        near = [m for m in self.marks.values() if m.kind == kind and self._near(m, freq, width)]
        return min(near, key=lambda m: abs(m.freq_hz - freq)) if near else None

    @staticmethod
    def _near(m: Mark, freq: float, width: float | None = None) -> bool:
        if m.kind == WIDE:
            return abs(m.freq_hz - freq) <= WIDE_STICKY * max(m.width_hz, width or 0.0)
        return abs(m.freq_hz - freq) <= STICKY_HZ

    def _seen_in(self, m: Mark, receiver: str | None, t: float) -> list[Change]:
        """Seen in a look (``receiver``'s, or a sweep's, which holds nothing after)."""
        out: list[Change] = []
        m.seen_looks += 1
        m.first_look = t if m.first_look is None else m.first_look
        m.last_look, m.last_seen = t, max(m.last_seen, t)
        if receiver is not None:
            m.held_by.add(receiver)
        m.since_start = True
        m.miss_run, m.miss_from = 0, None
        if m.ghost:
            m.ghost = m.dismissed = False  # forgotten until it came back: it has
            out.append(Change(BACK, m.id))
        looks = m.seen_looks + m.missed_looks
        if (
            not m.steady
            and m.seen_looks / looks >= STEADY_SHARE
            and t - m.first_look >= STEADY_SPAN_S
        ):
            m.steady = True
            out.append(Change(STEADY, m.id))
        return out

    def _missed_in(self, m: Mark, receiver: str, t: float) -> list[Change]:
        m.missed_looks += 1
        m.miss_run += 1
        m.miss_from = t if m.miss_from is None else m.miss_from
        m.held_by.discard(receiver)
        if (
            not m.ghost
            and m.first_snr_db >= GHOST_MIN_DB
            and m.miss_run >= GHOST_LOOKS
            and t - m.miss_from >= GHOST_SPAN_S
        ):
            m.ghost = True
            return [Change(GHOST, m.id)]
        return []

    def _bound(self, made: Mark) -> None:
        if len(self.marks) <= MARKS_MAX:
            return
        idle = [m for m in self.marks.values() if not m.active and not m.here and m is not made]
        for m in sorted(idle, key=lambda m: (m.kind == WIDE, m.last_seen))[
            : len(self.marks) - MARKS_MAX
        ]:
            del self.marks[m.id]
            self.let_go += 1
            if not m.dismissed:  # one the person dismissed is forgotten, its place too
                self._gone[(m.kind, m.freq_hz)] = Gone(
                    m.id, m.freq_hz, m.width_hz, m.privacy, m.first_seen, m.last_seen
                )
        while len(self._gone) > LET_GO_MAX:
            del self._gone[next(iter(self._gone))]

    def _let_go_at(self, kind: str, at: int, width: float) -> Gone | None:
        """The place of a mark let go at the cap within a mark's reach of ``at``, taken back
        (places are whole kHz or channel centres)."""
        reach = int(WIDE_STICKY * width if kind == WIDE else STICKY_HZ) // 1_000
        for k in sorted(range(-reach, reach + 1), key=abs):
            was = self._gone.pop((kind, at + k * 1_000), None)
            if was is not None:
                return was
        return None


def out_of_place(freq: float, width: float, region: str) -> bool:
    """A wide signal in a band whose plan has only narrow channels (``Band.only``: airband,
    marine, PMR446): on these receivers a strong station's image or the front end
    overloading, never the band's service, so never a mark."""
    band = bandplan.lookup(freq, region, max(width, WIDE_MIN_HZ))
    return band is not None and band.only == "narrow"


def _news(
    by: str,
    receiver: str | None,
    lo_hz: float,
    hi_hz: float,
    t: float,
    changes: Sequence[Change],
    found: Sequence[int],
    missed: Sequence[int],
) -> dict[str, Any]:
    """What one sweep stretch or look brought (``Marks.news``): of the marks it ``found``,
    those new and those back on the air, the rest still there; and those ``missed``."""
    new = [c.mark for c in changes if c.what == NEW]
    back = [c.mark for c in changes if c.what == BACK]
    fresh = {*new, *back}
    return {
        "by": by,
        "receiver": receiver,
        "lo_hz": lo_hz,
        "hi_hz": hi_hz,
        "t": t,
        "new": new,
        "back": back,
        "still": [i for i in found if i not in fresh],
        "not_seen": list(missed),
    }


def _cells(lo_hz: float, hi_hz: float) -> range:
    return range(int(lo_hz // CELL_HZ), int(hi_hz // CELL_HZ) + 1)


def snapped(freq: float, band: bandplan.Band | None, kind: str = NARROW) -> int:
    """A measured frequency as a mark's place: the channel's centre within a quarter channel
    of it, where the band has channels (a list, a channel width, or broadcast FM's raster) of
    the mark's kind; else the nearest kHz (a dongle and a transmitter are each about 1 ppm off:
    hundreds of Hz, nowhere near the Hz a measurement gives). A band's scanning step alone is
    no channel: short-range devices sit anywhere in theirs."""
    khz = round(freq / 1_000) * 1_000
    if band is None or band.mode is None or (kind == WIDE) != (band.mode == "wfm"):
        return khz
    if not (band.channels or band.channel_hz or band.mode == "wfm"):
        return khz
    centre = band.snap(freq)
    return centre if abs(centre - freq) <= bandplan.channel_width(band) / 4 else khz


def _kept(m: Mark | Gone, days: Mapping[str, float | None], now: float) -> bool:
    d = days.get(m.privacy, 0)
    if d == 0:
        return False
    return d is None or now - m.last_seen <= d * DAY_S


_ROW = (
    "id",
    "freq_hz",
    "kind",
    "width_hz",
    "privacy",
    "band",
    "first_seen",
    "last_seen",
    "first_snr_db",
    "seen_looks",
    "missed_looks",
    "first_look",
    "last_look",
    "steady",
    "ghost",
    "last_active",
    "dismissed",
    "looks_like",
    "name",
    "ignored",
    "sound",
)
KEPT_SOUNDS = ("speech", "music")  # what a short listen heard that is kept with a mark


def _row(m: Mark) -> dict:
    """A mark as the store writes it. Its sound: "speech", "music" or "speech:" and the
    language it sounds like ("speech:pt")."""
    sound = None
    if m.sound is not None and m.sound.kind in KEPT_SOUNDS:
        sound = m.sound.kind + (f":{m.sound.language}" if m.sound.language else "")
    return {**{k: getattr(m, k) for k in _ROW if k != "sound"}, "sound": sound, "let_go": False}


def _sound_of(text: object) -> ladder.Sound | None:
    kind, _, language = str(text or "").partition(":")
    if kind not in KEPT_SOUNDS:
        return None
    return ladder.Sound(kind, language if kind == "speech" and language else None)


def _gone_row(key: tuple[str, int], g: Gone) -> dict:
    """A place let go at the cap, as a row of the marks' table (``let_go``)."""
    row: dict[str, Any] = dict.fromkeys(_ROW)
    row.update(
        id=g.id,
        kind=key[0],
        freq_hz=g.freq_hz,
        width_hz=g.width_hz,
        privacy=g.privacy,
        first_seen=g.first_seen,
        last_seen=g.last_seen,
        first_snr_db=0.0,
        seen_looks=0,
        missed_looks=0,
        steady=False,
        ghost=False,
        dismissed=False,
        ignored=False,
        let_go=True,
    )
    return row


class Kept(Protocol):
    """Where marks are kept, as these read and write them (the store)."""

    @property
    def max_text_age_s(self) -> float | None: ...

    def marks(self) -> list[dict[str, Any]]: ...

    def save_marks(self, rows: list[dict[str, Any]]) -> None: ...


def text_days(store: Kept | None) -> dict[str, float | None]:
    """How long each class's marks are kept, in days (0: not written; None: for good):
    ``bandplan.where_days``, the store's own where the class has none."""
    own = store.max_text_age_s / 86_400 if store is not None and store.max_text_age_s else None
    days = {c: bandplan.where_days(c) for c in bandplan.POLICIES}
    return {c: own if d is None else d for c, d in days.items()}


def reregion_kept(store: Kept | None, was: str, region: str, now: float) -> set[Went]:
    """``MarkKeeper.set_region`` (radio/marking.py) for the marks no keeper has read yet: those
    kept in ``store`` (placed in ``was``, the region before), placed in ``region`` and written
    back so at ``now``. The ones it put in a kind whose finds aren't kept, as
    ``Marks.reregion`` gives them."""
    if store is None:
        return set()
    marks = Marks.restore(store.marks(), region=was)
    went = marks.reregion(region)
    if went:
        store.save_marks(marks.rows(now, text_days(store)))
    return went


def reach_hz(wide: bool, width_hz: float) -> float:
    """How near something found must be to a place to be that place: ``STICKY_HZ``, or
    ``WIDE_STICKY`` of a wide place's width. Found merges by it (radio/found.py), and so does
    the count of what a change of region took out (``places``)."""
    return WIDE_STICKY * width_hz if wide else STICKY_HZ


def heard_reach(found: Mapping[str, Any]) -> float:
    """``reach_hz`` of what scans heard (a heard entry, a saved scan's find): an FM station
    is a wide place ``HEARD_WIDE_HZ`` across, anything else a narrow one."""
    return reach_hz(found.get("mode") == "wfm", HEARD_WIDE_HZ)


def nearest[P](
    places: Sequence[P], freq_hz: float, at: Callable[[P], tuple[float, float]]
) -> P | None:
    """The place ``freq_hz`` is part of: the nearest of ``places`` within its reach (``at``
    gives a place's frequency and ``reach_hz``), or None."""
    near = [p for p in places if abs(at(p)[0] - freq_hz) <= at(p)[1]]
    return min(near, key=lambda p: abs(at(p)[0] - freq_hz)) if near else None


class Went(NamedTuple):
    """A find a change of region took out, where its new kind's finds aren't kept: that kind,
    its frequency, its ``reach_hz``, and whether it was a mark (else what scans heard)."""

    kind: str
    freq_hz: int
    reach_hz: float
    mark: bool


def places(went: Iterable[Went]) -> int:
    """How many places ``went`` are, as Found lists them (radio/found.py ``rows``): each mark
    a place of its own, and what scans heard the place of the ``nearest`` mark or earlier find
    whose reach it is within, else a place of its own."""
    finds = sorted(set(went), key=lambda w: (not w.mark, w.freq_hz))
    counted: list[Went] = []
    for w in finds:
        if w.mark or nearest(counted, w.freq_hz, lambda c: (c.freq_hz, c.reach_hz)) is None:
            counted.append(w)
    return len(counted)
