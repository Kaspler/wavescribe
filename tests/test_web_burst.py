# SPDX-License-Identifier: Apache-2.0
"""A burst of connections at once (two tabs opening together, the app's window and a phone, a
reload while the event stream reconnects) is answered on every one: the page's socket keeps a
listen queue as long as the system allows, not socketserver's 5, past which macOS resets them."""

from __future__ import annotations

import socket
import threading
from pathlib import Path

from tests.support.app import Running, make_app
from wavescribe.web.server import WebServer

BURST = 64


def test_a_burst_of_connections_before_any_is_taken_is_answered_on_every_one(
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path))
    # A second server on the same app, not yet taking connections: the burst waits in its
    # listen queue, as it does while the server is busy with a page's first requests.
    server = WebServer(("127.0.0.1", 0), r.app.hub)
    socks: list[socket.socket | str] = [""] * BURST

    def connect(i: int) -> None:
        try:
            s = socket.create_connection(server.server_address, timeout=3)
            s.sendall(b"GET /api/hello HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            socks[i] = s
        except OSError as e:  # refused, reset or never let in: a queue too short
            socks[i] = type(e).__name__

    try:
        burst = [threading.Thread(target=connect, args=(i,)) for i in range(BURST)]
        for t in burst:
            t.start()
        for t in burst:
            t.join(10)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        answers = []
        for s in socks:
            if isinstance(s, str):
                answers.append(s)
                continue
            try:
                s.settimeout(20)
                answers.append(s.recv(12).decode("ascii", "replace"))
            except OSError as e:
                answers.append(type(e).__name__)
        assert answers == ["HTTP/1.0 200"] * BURST, sorted(set(answers))
    finally:
        for s in socks:
            if not isinstance(s, str):
                s.close()
        server.shutdown()
        server.server_close()
        r.close()
