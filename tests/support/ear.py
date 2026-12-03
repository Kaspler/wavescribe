# SPDX-License-Identifier: Apache-2.0
"""The ear for the tests: the page asking it to play and what it plays now, the receivers it rides,
and the sound it sends."""

from __future__ import annotations

import contextlib
import queue
import time

from tests.support.app import Running
from wavescribe.radio import ear as ears
from wavescribe.sources import sdr

URL = "/api/manage/ear"


def play(r: Running, **body: object) -> dict:
    status, got = r.call("POST", URL, body)
    assert status == 200, got
    return got["ear"]


def now(r: Running) -> dict | None:
    status, got = r.call("GET", URL)
    assert status == 200
    return got["ear"]


def riding(serial: str) -> list[ears.EarReceiver]:
    dev = sdr.find_device(serial)
    return [c for c in dev._snapshot() if isinstance(c, ears.EarReceiver)] if dev else []


def listen(r: Running) -> queue.Queue:
    return r.app.hub.tap(ears.EAR_ID).add_listener()


def sound(q: queue.Queue, seconds: float = 1.0) -> list[bytes | None]:
    """What came to the page's player for ``seconds``, waiting up to 10 s for the first."""
    got = [q.get(timeout=10)]
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        with contextlib.suppress(queue.Empty):
            got.append(q.get(timeout=0.1))
    return got
