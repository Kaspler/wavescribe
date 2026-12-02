# SPDX-License-Identifier: Apache-2.0
"""Trying again after failures in a row: the one doubling wait (``Backoff``) a stream, a
receiver, a station, an output and the feed client go by. A model that failed to load is
tried again on a fixed schedule of its own instead (``modelload.LoadRetry``)."""

from __future__ import annotations


class Backoff:
    """How long to wait before trying again: ``first`` after a failure, twice as long after
    each failure in a row, never more than ``most``; after it worked, ``first`` again.

    The exponent stops at 16: something down for a day fails thousands of times, and
    ``2.0 ** 1024`` overflows."""

    def __init__(self, first: float, most: float) -> None:
        self.first, self.most = first, most
        self.failures = 0  # in a row

    @property
    def wait_s(self) -> float:
        """The wait the next failure gets."""
        return min(self.most, self.first * 2 ** min(self.failures, 16))

    def failed(self) -> float:
        """A failure: counted in the row, and the wait before the next try returned."""
        wait = self.wait_s
        self.failures += 1
        return wait

    def worked(self) -> None:
        """It worked (or ran long enough): the next failure waits ``first`` again."""
        self.failures = 0
