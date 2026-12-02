# SPDX-License-Identifier: Apache-2.0
"""A clock for tests (``wavescribe.clock.Clock``) whose time moves only when the test says."""

from __future__ import annotations

import threading
import time

from wavescribe.clock import Clock

# The most a sleep gives the other threads in real time. It moves no time.
YIELD_S = 0.005


class FakeClock(Clock):
    """Wall time (``now``) and monotonic time (``ticks``) that move only when the test says:
    ``advance`` is time passing, and setting ``now`` alone is the clock being set. A sleep
    moves neither: it gives the other threads a moment and returns, so whatever waits for a
    time waits until the test moves the clock past it, and a stop (``until``) still ends a
    wait at once."""

    def __init__(self, now: float = 1_000_000.0, ticks: float = 5_000.0) -> None:
        self.now, self.ticks = now, ticks
        super().__init__(wall=lambda: self.now, monotonic=lambda: self.ticks, sleep=self._pause)

    def advance(self, seconds: float) -> None:
        self.now += seconds
        self.ticks += seconds

    def time(self) -> float:
        """The wall time, as ``time.time()``: with ``monotonic``, a FakeClock stands in for the
        ``time`` module of a part that reads the module itself."""
        return self.now

    @staticmethod
    def _pause(seconds: float, until: threading.Event | None) -> bool:
        if until is not None:
            return until.wait(min(seconds, YIELD_S))
        time.sleep(min(seconds, YIELD_S))
        return False
