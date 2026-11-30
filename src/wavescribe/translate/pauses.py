# SPDX-License-Identifier: Apache-2.0
"""Translation gives way when the machine can't keep up: one station at a time, back by itself.

Writing down what is said comes first. The speech worker never waits for translation (it hands
a line on without blocking), and the alert rules read the original words the moment they are
written down, never a translation. Translation is the heavy part: with several stations talking
at once on a smaller Mac, lines wait longer and longer for it.

So once a line of any translated station has waited ``PAUSE_AFTER_S`` for translation, the
translation of the least important station that has lines waiting is paused: the highest
``priority`` number (the page's "Transcribe first when busy"), then the station started last.
Its waiting lines, and those it says while paused, keep their own words only, marked
``untranslated:<language>:busy`` (translate/checks.py ``BUSY``). Nothing translates them by
itself, as nothing does a line that waited too long (pipeline.py ``MT_STALE_S``): the person can
ask for the stretch afterwards (translate/later.py). Its words are still written down, stored,
shown and read by the alert rules. Another station is paused only if
translation is still ``PAUSE_AFTER_S`` behind ``SETTLE_S`` later, so the lines already queued
when the first was paused have time to clear.

A paused station resumes by itself once translation has caught up: no line of a translated
station has waited ``RESUME_BELOW_S`` or more for ``CAUGHT_UP_S`` in a row, and the station has
been paused for its hold: ``HOLD_S`` the first time, twice as long each time it is paused again
within ``CALM_S`` of resuming, up to ``HOLD_MAX_S``, so a machine that is always a little short
doesn't switch a station's translation on and off every minute. The most important paused
station resumes first, one per ``SETTLE_S``.

How far behind translation is counts from when the translator could work, not from while it was
loading (pipeline.py says when it last loaded). Nothing here is kept across a restart: a
restarted Wavescribe translates every station and pauses one again if it falls behind again;
the lines left untranslated keep their mark in the store.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

PAUSE_AFTER_S = 90.0  # a line waiting this long for translation: one station's translation pauses
RESUME_BELOW_S = 15.0  # caught up: no line waits this long ...
CAUGHT_UP_S = 30.0  # ... for this long in a row
SETTLE_S = 30.0  # at most one pause or resume this often
HOLD_S = 60.0  # a pause lasts at least this long the first time
HOLD_MAX_S = 900.0  # and twice as long each time it comes back soon, up to this
CALM_S = 600.0  # "soon": paused again within this long of resuming

# What a paused station's status says, and what the status's load says of the paused stations.
MACHINE = "Mac" if sys.platform == "darwin" else "computer"
PAUSED_MESSAGE = (
    f"Translation paused: catching up. This {MACHINE} fell behind with translation, so this "
    "station's lines stay in their own language for now, marked “no translation”. Its words "
    "are still written down as they are said, and alerts still work. Translation resumes by "
    f"itself once the {MACHINE} has caught up."
)


def paused_reason(names: list[str]) -> str:
    """The load's sentence while stations' translation is paused."""
    many = len(names) > 1
    who = names[0] if not many else ", ".join(names[:-1]) + " and " + names[-1]
    whose = "Their" if many else "Its"
    return (f"Translation paused on {who}: this {MACHINE} fell behind and is catching up. "
            f"{whose} words are still written down as they are said")  # fmt: skip


@dataclass(frozen=True)
class Backlog:
    """A translated station with lines waiting: how long its oldest has waited, in seconds, and
    how it ranks (a larger rank is less important: its priority number, then its start order)."""

    station_id: str
    name: str
    behind_s: float
    rank: tuple[float, ...]
    remote: bool = False  # another Wavescribe's station, followed here


@dataclass
class Pause:
    station_id: str
    name: str
    rank: tuple[float, ...]
    since: float
    hold_s: float
    behind_s: float  # how far behind translation was when it was paused
    remote: bool = False
    lines: int = 0  # lines left untranslated since


class Pauses:
    """Which stations' translation is paused, and when to pause or resume the next. Thread-safe:
    the speech and translation workers ask ``paused``; the pipeline's loop calls ``step``."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._paused: dict[str, Pause] = {}
        self._resumed: dict[str, tuple[float, float]] = {}  # station -> (resumed at, its hold)
        self._changed_at = float("-inf")
        self._calm_since: float | None = None

    def paused(self, station_id: str) -> bool:
        with self._lock:
            return station_id in self._paused

    def step(self, waiting: list[Backlog]) -> tuple[str, Pause] | None:
        """One decision from the stations with lines waiting (none of them paused):
        ``("pause", pause)``, ``("resume", pause)`` or None."""
        now = self._clock()
        with self._lock:
            worst = max((w.behind_s for w in waiting), default=0.0)
            if worst >= RESUME_BELOW_S:
                self._calm_since = None
            elif self._calm_since is None:
                self._calm_since = now
            for sid, (at, _) in list(self._resumed.items()):
                if now - at >= CALM_S:
                    del self._resumed[sid]
            if now - self._changed_at < SETTLE_S:
                return None
            if worst >= PAUSE_AFTER_S:
                open_ = [w for w in waiting if w.station_id not in self._paused]
                if not open_:
                    return None
                least = max(open_, key=lambda w: w.rank)
                last = self._resumed.pop(least.station_id, None)
                hold = HOLD_S if last is None else min(HOLD_MAX_S, 2 * last[1])
                pause = Pause(least.station_id, least.name, least.rank, now, hold, worst,
                              least.remote)  # fmt: skip
                self._paused[least.station_id] = pause
                self._changed_at = now
                return "pause", pause
            caught_up = self._calm_since is not None and now - self._calm_since >= CAUGHT_UP_S
            due = [p for p in self._paused.values() if now - p.since >= p.hold_s]
            if caught_up and due:
                first = min(due, key=lambda p: p.rank)
                del self._paused[first.station_id]
                self._resumed[first.station_id] = (now, first.hold_s)
                self._changed_at = now
                return "resume", first
            return None

    def count(self, station_id: str, n: int = 1) -> None:
        """``n`` more lines of a paused station left untranslated."""
        with self._lock:
            if (p := self._paused.get(station_id)) is not None:
                p.lines += n

    def forget(self, station_id: str) -> None:
        """A station that was deleted: neither paused nor remembered."""
        with self._lock:
            self._paused.pop(station_id, None)
            self._resumed.pop(station_id, None)

    def all(self) -> list[Pause]:
        """The paused stations, the most important first."""
        with self._lock:
            return sorted(self._paused.values(), key=lambda p: p.rank)

    def view(self, station_id: str) -> dict[str, Any] | None:
        """What a paused station's status says: since when (epoch seconds), how many lines
        were left untranslated since, and the sentence; None when it isn't paused."""
        with self._lock:
            p = self._paused.get(station_id)
            if p is None:
                return None
            return {"since": round(p.since, 1), "lines": p.lines, "message": PAUSED_MESSAGE}
