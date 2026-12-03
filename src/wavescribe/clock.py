# SPDX-License-Identifier: Apache-2.0
"""The clocks Wavescribe goes by, and what each one is for.

- ``time.time()``, the wall clock: what a person reads, what is stored with a line, and what a
  day, a mute or a schedule is counted in. It can be set back or forward at any moment: by
  hand, by network time when the network comes back, after a battery ran flat.
- ``time.monotonic()``: never set, but on macOS (``mach_absolute_time``) it stops while the
  Mac sleeps. It is for timeouts and for how long work has taken: a lid closed for the night
  isn't a model that got stuck.
- :func:`elapsed`: never set, and it keeps counting while the machine sleeps. It is for how
  much real time has passed.

:class:`Clock` carries the first two and a sleep into a part that keeps time (the pipeline,
the radio, a dongle), so that a test can give it time of its own: :func:`clock_of` finds the
one a part goes by and :func:`pause` waits on it. :class:`PruneClock` puts the last two together for
what is removed by age, and :class:`ZoneFollower` keeps local times in the zone the machine is
in now.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from wavescribe import platform
from wavescribe.log import event

log = logging.getLogger(__name__)


def elapsed() -> float:
    """Seconds on a clock that is never set and keeps counting while the machine sleeps."""
    clock = platform.ELAPSED_CLOCK
    return time.clock_gettime(clock) if clock is not None else time.monotonic()


def _sleep(seconds: float, until: threading.Event | None) -> bool:
    if until is None:
        time.sleep(seconds)
        return False
    return until.wait(seconds)


class Clock:
    """The wall clock, the monotonic clock and a sleep, handed to a part that keeps time
    instead of it reading ``time``, so that a test can give it time that moves when the test
    says. Called, it reads the wall clock: it goes wherever a plain clock function is taken
    (the alerter's, the LLM queue's)."""

    def __init__(
        self,
        wall: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float, threading.Event | None], bool] = _sleep,
    ) -> None:
        self.wall = wall
        self.monotonic = monotonic
        self._sleep = sleep

    def __call__(self) -> float:
        return self.wall()

    def sleep(self, seconds: float, until: threading.Event | None = None) -> bool:
        """Wait ``seconds``, or less once ``until`` is set: whether it is set. A stop that
        ``until`` stands for ends the wait at once."""
        return self._sleep(seconds, until)


REAL = Clock()


def clock_of(app: object) -> Clock:
    """The clock ``app`` goes by (``App.clock``); the real one for an app that has none, as a
    test's stand-in for an app may not."""
    return getattr(app, "clock", None) or REAL


def pause(clock: Clock, seconds: float, until: threading.Event | None = None) -> bool:
    """Wait ``seconds`` by ``clock``, or less once ``until`` is set: whether it is set. A test's
    clock passes the time only when the test moves it, and the wait lasts until it has."""
    end = clock.monotonic() + seconds
    while (left := end - clock.monotonic()) > 0:
        if clock.sleep(left, until):
            return True
    return until is not None and until.is_set()


# The wall clock moving this much further than real time means it was set.
STEP_S = 120.0
FORWARD_SAID = (
    "The clock moved forward by more than the time that passed. Nothing kept is removed "
    "because of it: what is kept goes on aging by the time that really passes. If the clock "
    "is right now, a restart removes what is past its time."
)


class PruneClock:
    """The time removal by age goes by: the wall clock, followed only as fast as real time
    passes.

    Set back, the clock is followed at once: what is kept stays longer by as much, and nothing
    is lost. Set forward, it isn't followed: the time used goes on from where it was, at real
    speed, so a clock set a year ahead by mistake doesn't remove a year of text in one go. A lid
    closed for the night is real time (``elapsed`` counts it), so it is followed. Each forward
    step is logged once. It starts from the wall clock, so a step made while Wavescribe was
    stopped can't be told from a long stop.
    """

    def __init__(
        self,
        wall: Callable[[], float] = time.time,
        since: Callable[[], float] = elapsed,
    ) -> None:
        self._wall, self._since = wall, since
        self._lock = threading.Lock()
        self._at = (wall(), since())  # a wall time trusted, and the elapsed reading then
        self.ahead_s = 0.0  # how far the wall clock is ahead of the time used (0: in step)

    def __call__(self) -> float:
        with self._lock:
            wall, since = self._wall(), self._since()
            due = self._at[0] + (since - self._at[1])
            if wall > due + STEP_S:
                if self.ahead_s == 0.0:
                    event(
                        log,
                        "clock_set_forward",
                        level=logging.WARNING,
                        ahead_s=round(wall - due),
                        said=FORWARD_SAID,
                    )
                self.ahead_s = wall - due
                return due
            if self.ahead_s:
                event(log, "clock_in_step", behind_s=round(due - wall))
                self.ahead_s = 0.0
            self._at = (wall, since)
            return wall


ZONE_EVERY_S = 60.0


class ZoneFollower:
    """Reads the machine's time zone again (``time.tzset``), at most once a minute.

    Python's own view of the zone (``time.tzname``, ``time.timezone``) is read once, at start.
    The C library's local time may follow a change by itself (macOS's follows ``TZ``), but
    nothing promises it for the system setting. If it didn't, a running server would go on in
    the zone it started in: a mute "until tomorrow" would end at 07:00 somewhere else, and so
    would a digest schedule's hours, quiet hours and Ask's "yesterday". Reading it again costs a
    small file read. A change is logged once.
    """

    def __init__(
        self, every_s: float = ZONE_EVERY_S, tick: Callable[[], float] = time.monotonic
    ) -> None:
        self._every_s, self._tick = every_s, tick
        self._next = 0.0

    def __call__(self) -> bool:
        """Read the zone again if a minute has passed; whether it changed."""
        now = self._tick()
        if now < self._next:
            return False
        self._next = now + self._every_s
        if not hasattr(time, "tzset"):  # not on Windows
            return False
        before = _zone()
        time.tzset()
        after = _zone()
        if after == before:
            return False
        event(log, "zone_changed", before=before[0], after=after[0], utc_offset_s=-time.timezone)
        return True


def _zone() -> tuple[str, int, int]:
    return "/".join(time.tzname), time.timezone, time.altzone
