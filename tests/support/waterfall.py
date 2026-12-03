# SPDX-License-Identifier: Apache-2.0
"""The waterfall for the tests: a receiver's waterfall as the page reads it."""

from __future__ import annotations

from tests.support.app import Running

URL = "/api/manage/radio/receivers/{}/waterfall"


def waterfall(r: Running, rid: str, since: float | None = None) -> dict:
    status, w = r.call("GET", URL.format(rid) + (f"?since={since}" if since is not None else ""))
    assert status == 200, w
    return w
