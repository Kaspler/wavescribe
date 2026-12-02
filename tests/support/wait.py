# SPDX-License-Identifier: Apache-2.0
"""Waiting in tests: for a condition, never for a fixed time."""

import time


def wait_for(cond, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")
