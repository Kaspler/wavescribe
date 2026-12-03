# SPDX-License-Identifier: Apache-2.0
"""The text feed for the tests: a server with a store, lines transcribed and finished as the app
does it, a client of its event stream, and events pushed to an app with a token as another machine
pushes them."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

from tests.support.app import Running
from tests.support.app import node as node
from tests.support.pipeline import PLAN, result, station
from wavescribe.config import StationsConfig
from wavescribe.store import Store
from wavescribe.web.server import WebHub, WebServer


class FeedStream:
    """A client of /feed/v1/events, reading utterance events with their ids."""

    def __init__(
        self,
        server: WebServer,
        headers: dict[str, str] | None = None,
        path: str = "/feed/v1/events?events=utterance",
    ) -> None:
        self.conn = http.client.HTTPConnection(*server.server_address, timeout=10)
        self.conn.request("GET", path, headers=headers or {})
        self.resp = self.conn.getresponse()
        self.status = self.resp.status

    def next(self) -> tuple[str | None, dict]:
        event_id, name = None, None
        while True:
            line = self.resp.readline().decode()
            assert line, "the stream ended"
            line = line.rstrip("\n")
            if line.startswith("id: "):
                event_id = line[4:]
            elif line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: ") and name == "utterance":
                return event_id, json.loads(line[6:])

    def ended(self) -> bool:
        """Whether the server ended the stream (reads past keepalives)."""
        while line := self.resp.readline():
            if not line.startswith((b":", b"\n", b"retry:")):
                return False
        return True

    def close(self) -> None:
        self.conn.close()


def feed_server(tmp_path: Path):
    store = Store(tmp_path / "w.db")
    config = StationsConfig((station("a"), station("b", translate_to=())), Path("t.toml"))
    hub = WebHub(config, PLAN, {}, store=store)
    server = WebServer(("127.0.0.1", 0), hub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hub, store


def transcribed(hub: WebHub, sid: str, text: str):
    """Heard and transcribed as the app does it: stored, and in flight until ``finish``."""
    r = result(sid, text, time.time() - 30)
    hub.store_transcript(r)
    hub.on_transcript(r)
    return r


def finish(hub: WebHub, store: Store, r, **translations: str) -> None:
    r.translations.update(translations)
    store.add_translations(r)
    hub.on_result(r)


def open_stream(server: WebServer, path: str, headers: dict[str, str] | None = None):
    """The status of a streaming GET, and its connection (close it)."""
    conn = http.client.HTTPConnection(*server.server_address, timeout=10)
    conn.request("GET", path, headers=headers or {})
    resp = conn.getresponse()
    return resp, conn


def push_as(node: Running, tok: dict, machine: str, *events: dict) -> tuple[int, dict]:
    batch = {"type": "batch", "node": {"name": machine}, "events": list(events)}
    return node.call("POST", "/feed/v1/ingest", batch, {"Authorization": f"Bearer {tok['token']}"})


TOOK, REFUSED = (200, {"accepted": 1, "rejected": 0}), (200, {"accepted": 0, "rejected": 1})
