# SPDX-License-Identifier: Apache-2.0
"""The page's server for the tests: one serving a pipeline that plays given audio, one with nothing
playing, and a request to either."""

import http.client
import threading
from pathlib import Path

from tests.support.elsewhere import ElsewhereConnection
from tests.support.pipeline import PLAN, station
from wavescribe.config import StationsConfig
from wavescribe.store import Store
from wavescribe.web.server import WebHub, WebServer


def request(
    server: WebServer,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    *,
    elsewhere: bool = False,
) -> tuple[int, bytes]:
    """``elsewhere``: the request comes from another machine on the network."""
    if elsewhere:
        conn = ElsewhereConnection(server)
    else:
        conn = http.client.HTTPConnection(*server.server_address, timeout=10)
    if headers is None:
        headers = {"X-Wavescribe": "1"} if method == "POST" else {}
    conn.request(method, path, headers=headers)
    resp = conn.getresponse()
    return resp.status, resp.read()


def idle_server(store: Store | None = None, *, behind_proxy: bool = False):
    hub = WebHub(StationsConfig((station("a"),), Path("t.toml")), PLAN, {}, store=store)
    server = WebServer(("127.0.0.1", 0), hub, behind_proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hub
