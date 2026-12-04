# SPDX-License-Identifier: Apache-2.0
"""The drop counts (``Drops``): counted from any thread, they add up."""

from __future__ import annotations

import sys
import threading

from tests.support.fakes.clock import FakeClock
from wavescribe.workers.drops import Drops


def test_drops_counted_from_two_threads_at_once_add_up_exactly() -> None:
    drops = Drops(FakeClock())
    n = 50_000
    start = threading.Barrier(2, timeout=10)

    def count(one) -> None:
        start.wait()
        for _ in range(n):
            one()

    by_checks = threading.Thread(target=count, args=(drops.filtered,), daemon=True)
    by_drop = threading.Thread(
        target=count, args=(lambda: drops.drop("filter", None, "loop"),), daemon=True
    )
    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # the threads take turns often, as on a busy machine
    try:
        by_checks.start()
        by_drop.start()
        by_checks.join(timeout=10)
        by_drop.join(timeout=10)
    finally:
        sys.setswitchinterval(switch)
    assert not by_checks.is_alive() and not by_drop.is_alive()
    assert drops.totals()["filter"] == 2 * n
