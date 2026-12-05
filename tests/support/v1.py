# SPDX-License-Identifier: Apache-2.0
"""The v1 test client: a request to /api/v1 as another program makes it, the tokens it
carries, and the audit lines its requests leave."""

from __future__ import annotations

import http.client
import json
from typing import Any

import pytest

from tests.support.app import Running
from wavescribe.web.v1.table import RATE_PER_S, Limiter

# How often a wait may ask the API with one token: no faster than the API lets a token ask, or
# after the token's burst it is told to wait instead of answered.
TOKEN_EVERY_S = 1 / RATE_PER_S


def call(
    node: Running,
    method: str,
    path: str,
    token: str | None = None,
    body=None,
    headers: dict[str, str] | None = None,
    raw: bytes | None = None,
):
    """A request to /api/v1 without the page's header: (status, JSON, headers)."""
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, f"/api/v1{path}", data, h)
    resp = conn.getresponse()
    out = resp.read()
    return resp.status, json.loads(out) if out else None, dict(resp.getheaders())


def token(node: Running, *scopes: str, **flags: bool) -> str:
    return node.app.create_token("test", list(scopes), **flags)["token"]


def audited(caplog: pytest.LogCaptureFixture, *needles: str) -> list[str]:
    """The API's audit lines caught so far that hold every one of ``needles``. A line is
    written once its answer is on its way (web/v1/table.py), so a test waits for the lines it
    expects while they are still caught, never for any line."""
    lines = (r.getMessage() for r in caplog.records if r.name == "wavescribe.api.audit")
    return [m for m in lines if all(n in m for n in needles)]


class Unlimited(Limiter):
    """The API's limiter letting every request through at once (``server.api_limits``)."""

    def take(self, *args: Any, **kwargs: Any) -> float:
        return 0.0


class Held(Limiter):
    """The API's limiter with its clock held still (``server.api_limits``): a token's allowance
    is the burst, and once spent it stays spent."""

    def take(self, token: str, kind: str = "call", **kwargs: float) -> float:
        return super().take(token, kind, **{**kwargs, "now": 0.0})
