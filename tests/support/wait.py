# SPDX-License-Identifier: Apache-2.0
"""Waiting in tests: for a condition, never for a fixed time; and, on a FakeClock the test
moves, for its time to pass (``ticking``, ``passing``)."""

import time
from collections.abc import Callable

from tests.support.fakes.clock import FakeClock

# How often a condition is asked: a test goes on barely later than what it waits for.
EVERY_S = 0.01


def wait_for[T](
    cond: Callable[[], T], timeout: float = 10.0, what: str = "timed out", every: float = EVERY_S
) -> T:
    """What ``cond`` returns once it is something (true), asked every ``every`` seconds. The test
    fails with ``what`` if it is still nothing after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while not (got := cond()):
        if time.monotonic() >= deadline:
            raise AssertionError(what)
        time.sleep(every)
    return got


# How far a FakeClock moves each time ``ticking`` asks: ten times real time at ``wait_for``'s
# pace, and finer than any hold the radio keeps, so nothing is skipped.
TICK_S = 0.1


def ticking[T](clock: FakeClock, cond: Callable[[], T], step: float = TICK_S) -> Callable[[], T]:
    """``cond`` for ``wait_for``, moving ``clock`` on by ``step`` each time it is still nothing:
    time passes while the test waits, as fast as the stand-in receiver (unpaced) keeps up."""

    def asked() -> T:
        got = cond()
        if not got:
            clock.advance(step)
        return got

    return asked


def passing(clock: FakeClock, seconds: float, step: float = TICK_S) -> None:
    """``seconds`` going by on ``clock``, a ``step`` at a time, each step only once whatever fell
    due at the last has been done (``FakeClock.settle``): for what must not happen before then."""
    for _ in range(round(seconds / step)):
        clock.advance(step)
        clock.settle()
