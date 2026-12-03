# SPDX-License-Identifier: Apache-2.0
"""The app harness: an App with fake models in a test's folder, behind a real HTTP server."""

import http.client
import json
import threading
from pathlib import Path

import numpy as np

from tests.alerts.test_rules import pack
from tests.pipeline.test_pipeline import ENTRY, FakeTranslator
from tests.pipeline.test_segmenter import EnergyVad, silence, tone
from tests.support.elsewhere import ElsewhereConnection
from tests.support.fakes.pipeline import NowSource, SpeakingTranscriber
from tests.support.wait import wait_for
from wavescribe.app import App
from wavescribe.config import parse_stations
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.service import RadioService
from wavescribe.registry import ModelRegistry
from wavescribe.settings import Settings
from wavescribe.store import Store
from wavescribe.web.server import WebServer

STOP_S = 30.0  # a running app stops within this (Running.close), its sources' wait included

BASE = {
    "defaults": {"language": "pt-PT", "translate_to": ["en"]},
    "station": [
        {"id": "a", "name": "Rádio A", "stream": "http://example.test/a"},
        {"id": "b", "name": "Rádio B", "stream": "http://example.test/b"},
    ],
}
ALERTS = """
[delivery]
notify_language = "en"
translation_wait_s = 1
[actions]
high = ["log"]
medium = ["log"]
low = ["log"]
[[rule]]
id = "water"
topics = ["water"]
severity = "high"
"""


def registry(tmp_path: Path) -> ModelRegistry:
    reg = ModelRegistry(
        [ENTRY], {"vad": ["m"], "asr": ["m"], "translate": ["m"]}, models_dir=tmp_path / "models"
    )
    (tmp_path / "models" / "m").mkdir(parents=True)
    (tmp_path / "models" / "m" / "x").write_bytes(b"")
    return reg


def make_app(
    tmp_path: Path,
    name: str = "node",
    *,
    transcriber=SpeakingTranscriber,
    audio=None,
    transport=None,
    start=None,
    stations=None,
    page=None,
    models=None,
    store: Store | None = None,
) -> App:
    """``page``: what config/ui.toml holds before the app starts. ``models``: the registry,
    made from the app's folder (by default one model, "m", for every job). ``stations``: the
    stations file's tables, {} for a home with none (by default BASE). ``store``: one the test
    filled already, else a new one in the app's folder."""
    root = tmp_path / name
    root.mkdir()
    (root / "alerts.toml").write_text(ALERTS)
    audio = audio if audio is not None else np.concatenate([silence(0.5), tone(2), silence(1)])
    settings = Settings(root / "ui.toml")
    settings.update(lambda d: d.update(page or {}))
    settings.update(lambda d: d.setdefault("node", {}).update(name=name))
    app = App(
        parse_stations(BASE if stations is None else stations, root / "stations.toml"),
        settings,
        (models or registry)(root),
        store=store if store is not None else Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=start if start is not None else [],
        pipeline_kwargs={
            "source_factory": lambda st: NowSource(st.id, audio),
            "vad_factory": lambda _p: EnergyVad(),
            "transcriber_factory": lambda _e, _p: transcriber(),
            "translator_factory": lambda _e, _p: FakeTranslator(),
        },
        outputs_transport=transport,
    )
    # Its radio's heard catalogue in the test's folder, never the checkout's data/radio.
    app._radio = RadioService(app, Catalog(root / "radio"))
    return app


class Running:
    def __init__(self, app: App) -> None:
        self.app = app
        self.server = WebServer(("127.0.0.1", 0), app.hub)
        app.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.runner = threading.Thread(target=app.run, daemon=True)
        self.runner.start()
        wait_for(lambda: app.pipeline.ready)

    @property
    def url(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def call(self, method: str, path: str, body=None, headers=None, *, elsewhere: bool = False):
        """``elsewhere``: the request comes from another machine on the network."""
        if elsewhere:
            conn = ElsewhereConnection(self.server)
        else:
            conn = http.client.HTTPConnection(*self.server.server_address, timeout=15)
        h = {"X-Wavescribe": "1", **(headers or {})}
        data = json.dumps(body) if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        conn.request(method, path, data, h)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            return resp.status, json.loads(raw)
        except json.JSONDecodeError:
            return resp.status, raw

    def may_listen(self, kind: str = "private") -> None:
        """The person confirms they may listen to a kind of radio (the page's own call): what a
        tune of that kind waits for, refused until then with code acknowledge."""
        status, out = self.call("POST", f"/api/v1/radio/confirmations/{kind}/listen")
        assert status == 200, out

    def close(self) -> None:
        """Stopped as serve stops: the app (``App.close``, at the end of ``App.run``) before its
        store closes, so nothing the app writes as it stops finds the store closed, and nothing
        of this app goes on into the next test."""
        self.app.pipeline.stop()
        self.server.shutdown()
        self.runner.join(STOP_S)
        if self.runner.is_alive():
            raise AssertionError(f"the app did not stop within {STOP_S:g} s")
        self.app.store.close()
