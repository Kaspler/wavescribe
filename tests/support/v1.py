# SPDX-License-Identifier: Apache-2.0
"""The v1 test client: a request to /api/v1 as another program makes it, the tokens it
carries, and the audit lines its requests leave."""

from __future__ import annotations

import http.client
import json

import pytest

from tests.support.app import Running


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
