# SPDX-License-Identifier: Apache-2.0
"""``POST /api/v1/stop``: an admin token, or the page on this machine, stops this Wavescribe. It
is answered first, then the app stops as Ctrl-C stops it (``App.run`` returns), and the stop is
logged; every other request is refused and stops nothing."""

from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.elsewhere import ElsewhereConnection
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe.web.server import PROXY_HEADERS

PAGE = {"X-Wavescribe": "1"}  # the page's header


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def stopped(node: Running) -> bool:
    """The app's run has returned, as serve's does before it exits."""
    return not node.runner.is_alive()


def why_logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        getattr(r, "fields", {}).get("why")
        for r in caplog.records
        if r.name == "wavescribe.app" and r.getMessage() == "serve_stop"
    ]


def from_elsewhere(node: Running, headers: dict[str, str]) -> tuple[int, dict]:
    conn = ElsewhereConnection(node.server)
    conn.request("POST", "/api/v1/stop", headers=headers)
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read())


def test_an_admin_token_is_answered_then_the_app_stops_and_the_stop_is_logged(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    admin = token(node, "admin")
    tid = call(node, "GET", "/", admin)[1]["token"]["id"]
    asked, read = [], threading.Event()
    stop = node.app.stop

    def stop_once_read(why: str) -> None:  # the answer was read before the stop began
        asked.append(read.wait(10))
        stop(why)

    node.app.stop = stop_once_read
    status, answer, _ = call(node, "POST", "/stop", admin)
    read.set()
    assert (status, answer) == (200, {"stopping": True})
    wait_for(lambda: stopped(node))
    assert asked == [True] and node.app.pipeline.stopped
    assert why_logged(caplog) == [f"asked by token {tid}"]
    wait_for(lambda: audited(caplog, "POST /api/v1/stop 200", f"token={tid}", "scope=admin"))
    # Asked again while it stops (the page still answers until serve closes it): the same.
    assert call(node, "POST", "/stop", admin)[:2] == (200, {"stopping": True})


def posted(node: Running, path: str) -> bytes:
    """Everything sent back to a POST with the page's header, read until the server closes the
    connection: one answer, or more."""
    host, port = node.server.server_address
    with socket.create_connection((host, port), timeout=15) as s:
        s.sendall(
            f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Wavescribe: 1\r\n"
            "Content-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )
        sent = []
        while data := s.recv(65536):
            sent.append(data)
    return b"".join(sent)


def test_a_stop_that_fails_after_the_answer_is_logged_as_such_and_never_answered_again(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    """What a route runs once its answer is sent fails on its own: the request was answered
    (200, its audit line says so) and isn't answered again or logged as failed; the failure
    is logged, with its traceback and the route."""
    caplog.set_level("INFO")

    def failing(why: str) -> None:
        raise RuntimeError("the stop failed")

    node.app.stop = failing
    sent = posted(node, "/api/v1/stop")
    assert sent.count(b"HTTP/1.") == 1 and sent.endswith(b'{"stopping": true}'), sent
    [failed] = [r for r in caplog.records if r.getMessage() == "after_reply_failed"]
    assert failed.levelname == "ERROR" and failed.exc_info and failed.exc_info[0] is RuntimeError
    assert getattr(failed, "fields", {}) == {"method": "POST", "route": "/api/v1/stop"}
    assert not [r for r in caplog.records if r.getMessage() == "request_failed"]
    assert audited(caplog, "POST /api/v1/stop 200", "token=page")
    assert not stopped(node)


def test_the_page_on_this_machine_stops_it_without_a_token(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    assert call(node, "POST", "/stop", headers=PAGE)[:2] == (200, {"stopping": True})
    wait_for(lambda: stopped(node))
    assert why_logged(caplog) == ["asked by page"]
    wait_for(lambda: audited(caplog, "POST /api/v1/stop 200", "token=page", "from=loopback"))


def test_nobody_else_stops_it(node: Running) -> None:
    """Not a read or control token; not a request with no token but from this machine with the
    page's header, as the control centre judges it: not from another machine, not through a
    proxy, not under ``serve --behind-proxy``; not an admin token made for this machine alone,
    used from another."""
    for scope in ("read", "control"):
        status, refused, _ = call(node, "POST", "/stop", token(node, scope))
        assert (status, refused["code"], refused["needs"]) == (403, "scope", "admin"), refused
    for headers in (
        {},
        {"X-Wavescribe": "true"},
        *({**PAGE, p: "192.0.2.7"} for p in PROXY_HEADERS),
    ):
        status, refused, _ = call(node, "POST", "/stop", headers=headers)
        assert (status, refused["code"]) == (401, "token_required"), headers
    assert from_elsewhere(node, PAGE)[0] == 401
    status, refused = from_elsewhere(node, {"Authorization": f"Bearer {token(node, 'admin')}"})
    assert (status, refused["code"]) == (403, "remote_off"), refused
    node.server.behind_proxy = True  # every request is another machine's
    assert call(node, "POST", "/stop", headers=PAGE)[0] == 401
    node.server.behind_proxy = False
    assert not stopped(node) and not node.app.pipeline.stopped
    assert call(node, "GET", "/status", headers=PAGE)[0] == 200
