# SPDX-License-Identifier: Apache-2.0
"""A clock for tests (``wavescribe.clock.Clock``) whose time moves only when the test says."""

from __future__ import annotations

import sys
import threading
import time

from wavescribe.clock import Clock

# The most a sleep gives the other threads in real time. It moves no time.
YIELD_S = 0.005

# The most ``settle`` waits for the threads that sleep on the clock to have done what fell due:
# past it, the test fails, and says which thread and where, rather than go on unproven.
SETTLE_S = 10.0

# Where a thread waits on something other than the clock, by module and function: an event, a
# condition, a queue or a join (threading); a pipe or another program (wavescribe.platform's
# reads and waits); what a server or ``communicate`` watches (selectors); a socket read or
# accept (socket); another program's end (subprocess). There it has done what fell due, up to
# its next wait. A thread blocked anywhere else (a ``select`` or ``recv`` called from its own
# code, say) reads as busy, and ``settle`` fails naming where it is.
_WAITS: dict[str, frozenset[str]] = {
    "threading": frozenset({"wait", "_wait_for_tstate_lock"}),
    "wavescribe.platform": frozenset({"read", "readable", "wait_exit"}),
    "selectors": frozenset({"select"}),
    "socket": frozenset({"readinto", "accept"}),
    "subprocess": frozenset({"_wait", "_try_wait"}),
}


class FakeClock(Clock):
    """Wall time (``now``) and monotonic time (``ticks``) that move only when the test says:
    ``advance`` is time passing, and setting ``now`` alone is the clock being set. A sleep
    moves neither: it gives the other threads a moment and returns, so whatever waits for a
    time waits until the test moves the clock past it, and a stop (``until``) still ends a
    wait at once.

    It knows who sleeps on it (``asleep``), so that a test can wait until whatever fell due when
    it last moved has been done (``settle``)."""

    def __init__(self, now: float = 1_000_000.0, ticks: float = 5_000.0) -> None:
        self.now, self.ticks = now, ticks
        self._turn = threading.Condition()
        self._moves = 0  # how many times ``advance`` has moved it
        self._asleep: dict[threading.Thread, int] = {}  # sleeping now: the move it last woke at
        self._woke: dict[threading.Thread, int] = {}  # each sleeper's last waking: the move then
        super().__init__(wall=lambda: self.now, monotonic=lambda: self.ticks, sleep=self._pause)

    def advance(self, seconds: float) -> None:
        with self._turn:
            self.now += seconds
            self.ticks += seconds
            self._moves += 1

    def time(self) -> float:
        """The wall time, as ``time.time()``: with ``monotonic``, a FakeClock stands in for the
        ``time`` module of a part that reads the module itself."""
        return self.now

    def asleep(self) -> int:
        """How many threads sleep on it now."""
        with self._turn:
            return len(self._asleep)

    def sleeping(self, name: str) -> bool:
        """Whether the thread called ``name`` sleeps on it now, or there is none: it isn't
        doing anything else (a receiver's try, say) meanwhile."""
        with self._turn:
            if any(t.name == name for t in self._asleep):
                return True
        return not any(t.name == name and t.is_alive() for t in threading.enumerate())

    def settle(self, timeout: float | None = None) -> None:
        """Back once every thread that has slept on it has done what fell due when it last
        moved: it has woken since, seen the time, and sleeps on it again; or it waits on
        something else (an event, a queue, a pipe, a socket, another program: ``_WAITS``); or
        it has ended. One between two sleeps when the clock moved is waited for too. The test
        fails if one hasn't within ``SETTLE_S``, naming it and where it is."""
        end = time.monotonic() + (SETTLE_S if timeout is None else timeout)
        with self._turn:
            while awake := self._awake():
                if time.monotonic() >= end:
                    raise AssertionError(f"still doing what fell due on the clock: {awake}")
                self._turn.wait(YIELD_S)  # a thread that ends or waits elsewhere says nothing

    def _awake(self) -> list[str]:
        """Under the turn: each thread that slept on it and hasn't yet done what fell due when
        it last moved, with where it is."""
        frames = sys._current_frames()  # pyright: ignore[reportPrivateUsage]
        awake = []
        for thread in [*self._woke, *(t for t in self._asleep if t not in self._woke)]:
            if not thread.is_alive():
                self._woke.pop(thread, None)
                continue
            if thread is threading.current_thread():
                continue
            if thread in self._asleep:
                if self._asleep[thread] < self._moves:
                    awake.append(f"{thread.name} (asleep since before the clock moved)")
                continue
            frame = frames.get(thread.ident) if thread.ident is not None else None
            if frame is None:
                continue
            if frame.f_code.co_name in _WAITS.get(frame.f_globals.get("__name__"), ()):
                continue  # waits on something else
            while frame.f_back is not None and frame.f_globals.get("__name__") == "threading":
                frame = frame.f_back  # where in its own code
            code = frame.f_code
            awake.append(f"{thread.name} ({code.co_filename}:{frame.f_lineno} {code.co_name})")
        return awake

    def _pause(self, seconds: float, until: threading.Event | None) -> bool:
        me = threading.current_thread()
        with self._turn:
            self._asleep[me] = self._woke.get(me, -1)
            self._turn.notify_all()
        try:
            if until is not None:
                return until.wait(min(seconds, YIELD_S))
            time.sleep(min(seconds, YIELD_S))
            return False
        finally:
            with self._turn:
                del self._asleep[me]
                self._woke[me] = self._moves
