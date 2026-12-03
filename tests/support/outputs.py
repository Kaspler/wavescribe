# SPDX-License-Identifier: Apache-2.0
"""Outputs for the tests: a line and an alert as they go out, the node they come from, a recorder of
what is sent, an endpoint that takes it, and outputs on them."""

import json
import threading

from tests.support.pipeline import station
from wavescribe.outputs import OutputConfig, Outputs

NODE = {"name": "kitchen", "url": "http://mac.local:8766"}
STATIONS = {"a": station("a"), "b": station("b", language="uk")}


class Recorder:
    """A fake HTTP endpoint: records requests, answers with scripted statuses."""

    def __init__(self, statuses: list[int | Exception] | None = None) -> None:
        self.requests: list[tuple[str, bytes, dict[str, str]]] = []
        self.statuses = list(statuses or [])
        self.got = threading.Event()

    def __call__(self, url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
        self.requests.append((url, body, headers))
        self.got.set()
        status = self.statuses.pop(0) if self.statuses else 200
        if isinstance(status, Exception):
            raise status
        return status

    def json(self, i: int = -1) -> dict:
        return json.loads(self.requests[i][1])


def outputs(raw: list[dict], transport, store=None, sleeps=None) -> Outputs:
    return Outputs(
        [OutputConfig.from_dict(r) for r in raw],
        store=store,
        stations=lambda: STATIONS,
        node=lambda: NODE,
        transport=transport,
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
    )


UTTERANCE = {
    "id": 7,
    "station": "a",
    "t_start": 1764165792.0,
    "duration": 3.2,
    "language": "pt-PT",
    "text": "Corte de água",
    "translations": {"en": "Water cut", "uk": "Відключення води"},
    "flags": [],
    "hits": [{"rule": "water"}],
    "audio": True,
}
ALERT = {
    "id": 3,
    "rule": "water",
    "severity": "high",
    "status": "delivered",
    "first_at": 1764165792.0,
    "last_at": 1764165800.0,
    "stations": ["a"],
    "language": "pt-PT",
    "quote": "Corte de água",
    "terms": ["corte de água"],
    "mentions": 2,
    "segment_id": 7,
    "kind": "keyword",
}


class Endpoint:
    """A real HTTP server on this machine: answers each request with ``status`` (and Location),
    and records what it got."""

    def __init__(self, status: int = 200, location: str | None = None) -> None:
        from http.server import BaseHTTPRequestHandler

        from tests.support.http_server import LocalHTTPServer

        got = self.got = []

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                got.append((self.command, self.path, dict(self.headers), self.rfile.read(length)))
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = answer

            def log_message(self, *args) -> None:
                pass

        self.server = LocalHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
