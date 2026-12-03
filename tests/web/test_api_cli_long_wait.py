# SPDX-License-Identifier: Apache-2.0
"""``wavescribe api`` waits for an answer as long as its operation may take (``x-wait-s``): a
digest, which may take minutes, isn't given up on at the usual wait, and every other operation
keeps the usual wait. The usual wait is made short here, so nothing waits long."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from tests.support.http_server import LocalHTTPServer
from wavescribe import api_cli
from wavescribe.cli import main

LATE_S = 1.0  # how late the answer comes: past the usual wait as made here


class Late(BaseHTTPRequestHandler):
    """Every answer comes ``LATE_S`` late."""

    def _late(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        time.sleep(LATE_S)
        body = json.dumps({"text": "Nothing new was said."}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _late

    def log_message(self, *_: object) -> None:
        pass


def test_a_digest_is_waited_for_past_the_usual_wait_and_nothing_else_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(api_cli, "TIMEOUT_S", LATE_S / 4)
    server = LocalHTTPServer(("127.0.0.1", 0), Late)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    secret = tmp_path / "t.token"
    secret.write_text("wst_x")
    secret.chmod(0o600)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    common = ["--home", str(tmp_path / "h"), "api", "--url", url, "--token-file", str(secret)]
    try:
        assert main([*common, "make-digest"]) == api_cli.OK
        assert "Nothing new was said." in capsys.readouterr().out
        assert main([*common, "get-status"]) == api_cli.NOT_RUNNING
    finally:
        server.shutdown()
        server.server_close()
