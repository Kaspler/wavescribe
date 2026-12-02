# SPDX-License-Identifier: Apache-2.0
"""Waiting in tests: for a condition, never for a fixed time."""

import time
from collections.abc import Callable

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
