# SPDX-License-Identifier: Apache-2.0
"""The doubling wait before trying again (retry.py)."""

from __future__ import annotations

from wavescribe.retry import Backoff


def test_a_wait_after_failures_doubles_to_its_most_and_starts_short_after_it_worked() -> None:
    """``Backoff``: the one way a source, a station, an output or a follower waits to try
    again."""
    backoff = Backoff(1.0, 60.0)
    assert backoff.wait_s == 1.0  # what the next failure gets, before any
    assert [backoff.failed() for _ in range(8)] == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    assert backoff.failures == 8 and backoff.wait_s == 60.0
    backoff.worked()
    assert (backoff.failures, backoff.failed()) == (0, 1.0)
    for _ in range(2000):  # a day of failures: 2.0 ** 2000 would raise OverflowError
        backoff.failed()
    assert backoff.failed() == 60.0
