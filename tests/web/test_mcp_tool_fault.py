# SPDX-License-Identifier: Apache-2.0
"""A call to one of ``wavescribe mcp``'s tools that fails in a way nobody expected (here, a server
that answers with a page, not JSON) gives the agent a plain sentence and the code ``internal``,
never Python's text, and its cause goes to the log."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from tests.support.agent import Mcp
from tests.support.http_server import LocalHTTPServer
from wavescribe.web.v1.openapi import document

HELLO = json.dumps({"grants": ["read"]}).encode()
PAGE = b"<html>a page, not an answer</html>"


class PageNotAnswer(BaseHTTPRequestHandler):
    """What the token may do and the API's description, as Wavescribe gives them; a page for
    everything else."""

    doc = json.dumps(document()).encode()

    def do_GET(self) -> None:
        body, kind = {
            "/api/v1/": (HELLO, "application/json"),
            "/api/v1/openapi.json": (self.doc, "application/json"),
        }.get(self.path, (PAGE, "text/html"))
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def test_a_tool_that_fails_unexpectedly_says_so_plainly_with_the_code_internal(
    tmp_path: Path,
) -> None:
    server = LocalHTTPServer(("127.0.0.1", 0), PageNotAnswer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    secret = tmp_path / "read.token"
    secret.write_text("a-token\n")
    secret.chmod(0o600)
    mcp = Mcp(f"http://127.0.0.1:{server.server_port}", "--token-file", str(secret), cwd=tmp_path)
    try:
        failed, said = mcp.call("get_status")
        assert failed and said["code"] == "internal" and said["error"][:1].isupper()
        assert "JSON" not in said["error"] and "Expecting" not in said["error"]
    finally:
        mcp.proc.stdin.close()
        assert mcp.proc.wait(10) == 0
        server.shutdown()
        server.server_close()
    log = mcp.proc.stderr.read().decode()
    assert "tool_failed" in log and "JSONDecodeError" in log  # the cause, in the log only
