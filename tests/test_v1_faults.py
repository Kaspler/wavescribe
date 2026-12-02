# SPDX-License-Identifier: Apache-2.0
"""A fault of Wavescribe's own while answering a request (a programming error, not a refusal)
is answered 500 with the code ``internal`` and a plain sentence, never as a bad request with
Python's text, and its cause is logged with the route it came by, never the request's path."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import Unlimited, audited, call, token
from tests.support.wait import wait_for
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def raises(error: Exception):
    def run(*args: object, **kw: object) -> object:
        raise error

    return run


def failed(caplog: pytest.LogCaptureFixture, route: str) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if r.getMessage() == "request_failed" and getattr(r, "fields", {}).get("route") == route
    ]


@pytest.mark.parametrize("error", [KeyError("ghost"), AttributeError("ghost"), TypeError("ghost")])
def test_a_fault_of_its_own_is_a_logged_500_with_a_plain_sentence(
    node: Running,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    monkeypatch.setattr(node.app.hub, "hello", raises(error))
    monkeypatch.setattr(node.app, "status_view", raises(error))
    with caplog.at_level(logging.INFO):
        status, data, _ = call(node, "GET", "/status", token(node, "read"))
        wait_for(lambda: audited(caplog, "GET /api/v1/status 500"))
        page = node.call("GET", "/api/manage/status")  # the page's own router answers alike
        rest = node.call("GET", "/api/hello")  # and so does the server for the rest
    assert status == 500 and data["code"] == "internal", data
    assert "ghost" not in data["error"] and type(error).__name__ not in data["error"]
    assert page == rest == (500, data)
    for route in ("/api/v1/status", "/api/manage/status", "/api/hello"):
        [record] = failed(caplog, route)
        assert record.levelno == logging.ERROR and record.exc_info[1] is error


WRONG = (5, "x", True, [5], {"x": 5})  # one of each JSON type but null


def wrong_for(schema: dict[str, Any]) -> Any:
    """A value of a type ``schema`` doesn't take."""
    return next(v for v in WRONG if validate(v, {"type": schema["type"]}))


def fitting(schema: dict[str, Any]) -> Any:
    """A value ``schema`` takes, for a part of the path or a query parameter."""
    if schema.get("enum"):
        return schema["enum"][0]
    return next(v for v in ("x", "1", 1, True) if not validate(v, schema))


def wrong_bodies() -> list[tuple[Any, str, Any, str]]:
    """Every route taking a body, each property it declares, a body giving that property a value
    of a wrong type (or, for a list or a map whose values are typed, a wrong value inside), and
    the place a bad request names."""
    out = []
    for r in ROUTES:
        for name, schema in ((r.body or {}).get("properties") or {}).items():
            out.append((r, name, {name: wrong_for(schema)}, f"body.{name}"))
            items, extra = schema.get("items"), schema.get("additionalProperties")
            if isinstance(items, dict) and "type" in items:
                many = [wrong_for(items)] * max(1, int(schema.get("minItems", 1)))
                out.append((r, name, {name: many}, f"body.{name}[0]"))
            if isinstance(extra, dict) and "type" in extra:
                out.append((r, name, {name: {"k": wrong_for(extra)}}, f"body.{name}.k"))
    return out


def test_a_value_of_a_wrong_type_in_any_declared_field_is_a_bad_request_never_a_fault(
    node: Running,
) -> None:
    """Made from the route table (web/v1): each property a route's body declares, given a value
    of a type it doesn't take, is answered 400 ``bad_request`` naming that property, before the
    route runs; never 500. The two that were faults are among them: a tune's ``languages`` and an
    output's ``headers``."""
    node.server.api_limits = Unlimited()  # more requests than a token's burst
    every = token(node, "read", "control", "admin")
    cases, wrong = wrong_bodies(), []
    assert {(r.key, at) for r, _, _, at in cases} >= {
        ("POST /radio/tune", "body.languages"),
        ("POST /outputs", "body.headers.k"),
    }
    for r, _, body, at in cases:
        path = r.path
        for part in re.findall(r"{(\w+)}", path):
            path = path.replace(f"{{{part}}}", str(fitting(r.path_schema(part))))
        query = {p.name: fitting(p.schema) for p in r.params if p.required}
        if query:
            path += "?" + urlencode(query)
        status, out, _ = call(node, r.method, path, every, body=body)
        out = out or {}
        named = any(str(f).startswith(at + " ") for f in out.get("fields") or ())
        if (status, out.get("code")) != (400, "bad_request") or not named:
            wrong.append((r.key, at, status, out))
    assert not wrong, wrong
