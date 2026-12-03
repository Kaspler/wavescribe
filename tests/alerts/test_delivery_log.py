# SPDX-License-Identifier: Apache-2.0
"""The delivery log under Settings → Connections: test deliveries counted and marked, and the
common failures said in plain words with the technical text in brackets."""

from __future__ import annotations

import errno
import socket
import ssl
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from tests.helpers import free_port
from tests.support.http_server import LocalHTTPServer
from tests.support.outputs import ALERT, Recorder, outputs
from tests.support.wait import wait_for
from wavescribe import failures
from wavescribe.outputs import TEST_REF, urllib_transport
from wavescribe.store import Store


class Refusing:
    """A real HTTP server on this machine that answers every POST with ``status`` and
    ``body``, as a chat service refusing a message does."""

    def __init__(self, status: int, body: str, ctype: str = "application/json") -> None:
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        self.server = LocalHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_test_delivery_counts_and_the_log_marks_it(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    rec = Recorder([404])
    outs = outputs([{"id": "hook", "url": "http://h/x"}], rec, store=store)
    try:
        entry = outs.test(outs.configs()[0])
        assert not entry["ok"] and entry["test"] is True and entry["ref"] == TEST_REF
        st = outs.status()["hook"]
        assert (st["sent"], st["failed"]) == (0, 1)  # the line agrees with the log
        assert st["last_error"] == "Nothing at that address on the server (HTTP 404)"
        assert outs.test(outs.configs()[0])["ok"]
        assert outs.status()["hook"]["sent"] == 1
        outs.on_alert(ALERT, "high", "x", {})  # a real one, not a test
        wait_for(lambda: outs.status()["hook"]["sent"] == 2)
        log = outs.recent("hook")
        assert [(e["event"], e["ref"], e["test"]) for e in log] == [
            ("alert", "3", False),
            ("alert", TEST_REF, True),
            ("alert", TEST_REF, True),
        ]
    finally:
        outs.close()
        store.close()


def test_without_a_store_the_log_marks_a_test_too() -> None:
    outs = outputs([{"id": "hook", "url": "http://h/x", "events": ["utterance"]}], Recorder())
    try:
        outs.test(outs.configs()[0])
        [entry] = outs.recent()
        assert (entry["event"], entry["ref"], entry["test"]) == ("utterance", TEST_REF, True)
        assert outs.status()["hook"]["sent"] == 1
    finally:
        outs.close()


def test_nothing_listening_is_said_in_plain_words() -> None:
    port = free_port()  # nobody listens there
    outs = outputs([{"id": "hook", "url": f"http://127.0.0.1:{port}/x"}], urllib_transport)
    try:
        entry = outs.test(outs.configs()[0])
        assert entry["error"] == "Nothing answered at that address (connection refused)"
        assert entry["status"] is None
    finally:
        outs.close()


@pytest.mark.parametrize(
    ("raised", "said"),
    [
        (
            urllib.error.URLError(
                socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided, or not known")
            ),
            "No server by that name was found (the name doesn't resolve: nodename nor servname "
            "provided, or not known)",
        ),
        (TimeoutError("timed out"), "No answer in time (timed out after 10 s)"),
        (
            urllib.error.URLError(TimeoutError("timed out")),
            "No answer in time (timed out after 10 s)",
        ),
        (
            urllib.error.URLError(
                ssl.SSLCertVerificationError(
                    1,
                    "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed "
                    "certificate (_ssl.c:1006)",
                )
            ),
            "The server's certificate wasn't accepted (certificate verify failed: self-signed "
            "certificate)",
        ),
        (
            urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")),
            "Nothing answered at that address (connection refused)",
        ),
        (
            ConnectionResetError(errno.ECONNRESET, "Connection reset by peer"),
            "The other end closed the connection (connection reset by peer)",
        ),
        (  # the system's own numbers: no route to host is 65 on macOS and 113 on Linux
            urllib.error.URLError(OSError(errno.EHOSTUNREACH, "No route to host")),
            "This machine can't reach that address (no route to host)",
        ),
        (
            OSError(errno.ENETUNREACH, "Network is unreachable"),
            "This machine can't reach that address (network is unreachable)",
        ),
    ],
)
def test_common_failures_in_plain_words(raised: Exception, said: str) -> None:
    rec = Recorder([raised])
    outs = outputs([{"id": "hook", "url": "https://hook.example.org/x"}], rec)
    try:
        assert outs.test(outs.configs()[0])["error"] == said
    finally:
        outs.close()


@pytest.mark.parametrize(
    ("status", "body", "ctype", "said"),
    [
        (
            400,
            "invalid_payload",
            "text/plain",
            "The service refused the message (HTTP 400: invalid_payload)",
        ),
        (
            404,
            '{"message": "Unknown Webhook", "code": 10015}',
            "application/json",
            "Nothing at that address on the server (HTTP 404: Unknown Webhook)",
        ),
        (
            400,
            '{"error": {"code": 400, "message": "Invalid JSON payload received.", '
            '"status": "INVALID_ARGUMENT"}}',
            "application/json",
            "The service refused the message (HTTP 400: Invalid JSON payload received.)",
        ),
        (
            403,
            '{"error": "unauthorized"}',
            "application/json",
            "The service refused access (HTTP 403: unauthorized)",
        ),
        (
            404,
            "<html><body><h1>Not Found</h1></body></html>",
            "text/html",
            "Nothing at that address on the server (HTTP 404)",
        ),
        (418, "", "text/plain", "The service refused the message (HTTP 418)"),
        (
            503,
            "busy\nretry later",
            "text/plain",
            "The service is unavailable for now (HTTP 503: busy retry later)",
        ),
    ],
)
def test_an_http_refusal_says_the_services_short_answer(status, body, ctype, said) -> None:
    hook = Refusing(status, body, ctype)
    outs = outputs([{"id": "hook", "url": hook.url}], urllib_transport)
    try:
        entry = outs.test(outs.configs()[0])
        assert entry["status"] == status and entry["error"] == said
    finally:
        outs.close()
        hook.close()


def test_a_long_answer_is_cut_and_the_status_text_stays_short() -> None:
    said = failures.http_status(400, "x" * 500)
    assert said.startswith("The service refused the message (HTTP 400: xxx")
    assert said.endswith("…)") and len(said) < 200
    assert failures.short_answer('{"ok": false}') is None  # nothing that reads as a reason
    assert failures.short_answer("[1, 2]") is None
    assert failures.short_answer('"quoted reason"') == "quoted reason"
