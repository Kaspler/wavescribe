# SPDX-License-Identifier: Apache-2.0
"""A home whose station on a microphone runs, heard through a stand-in input
(tests/support/sound.py) saying an alert rule's words, with a webhook of alerts, a push of
every line and a webhook an earlier run left alerts waiting for: what the microphone tests
(tests/web/test_microphone_stays.py, test_microphone_kept.py) hear and look for."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from tests.support.app import Running, make_app
from tests.support.audio import silence
from tests.support.outputs import Recorder
from tests.support.sound import tone
from tests.support.wait import wait_for
from wavescribe.events import alert_event, to_json
from wavescribe.sources import open_source
from wavescribe.store import Store

SPOKEN = np.concatenate([tone(-20, seconds=1.0), silence(1.0)])
HOOK = {"id": "hook", "name": "Hook", "url": "http://hook.test/in", "min_severity": "low"}
PUSH = {"id": "central", "name": "Central", "url": "http://central.test/feed/v1/ingest"}
# Takes only what an earlier run left waiting for it: no live alert is of its rule.
LATE = {"id": "late", "name": "Late", "url": "http://late.test/in", "rules": ["left"]}
OUTPUTS = [
    {**HOOK, "events": ["alert"]},
    {**PUSH, "events": ["utterance"]},
    {**LATE, "events": ["alert"], "min_severity": "low"},
]
LEFT = {"alone": ["desk"], "mixed": ["porch", "desk"]}  # what each waiting alert was heard on
DESK = {"id": "desk", "name": "Desk", "language": "pt-PT", "input": "Desk Microphone"}
PORCH = {"id": "porch", "name": "Porch", "language": "pt-PT", "input": "USB Audio Line In"}
LET_OUT = {"desk": {"device": "Desk Microphone", "at": 1.0, "by": "page"}}


class Home(Running):
    """A home whose microphone station runs, heard saying "Corte de água amanhã" over and over
    (an alert rule's words), with a webhook of alerts and a push of every line; ``let_out``:
    the person let it out."""

    def __init__(self, tmp_path: Path, let_out: bool) -> None:
        tmp_path.mkdir()
        page = {"output": OUTPUTS, **({"microphone_out": LET_OUT} if let_out else {})}
        self.sent = Recorder()
        stations = {"station": [DESK, PORCH]}
        app = make_app(
            tmp_path,
            stations=stations,
            page=page,
            transport=self.sent,
            source=open_source,
            store=left_waiting(tmp_path / "w.db"),
        )
        super().__init__(app)
        self.delivered = threading.Event()
        alerter = app.alerter
        assert alerter is not None
        announce = alerter.on_delivered
        assert announce is not None

        def announced(
            alert: dict[str, Any], output: str, change: str, said: dict[str, str]
        ) -> None:
            announce(alert, output, change, said)
            self.delivered.set()

        alerter.on_delivered = announced

    def to(self, output: dict) -> list[str]:
        return [body.decode() for url, body, _ in self.sent.requests if url == output["url"]]

    def heard(self) -> str:
        """Once the microphone's first alert was announced and every delivery let go: a line
        it wrote down."""
        status, out = self.call("POST", "/api/v1/stations/desk/start", {})
        assert status == 200, out
        assert self.delivered.wait(20), "the alert was announced"
        outputs = self.app.outputs_view
        wait_for(lambda: outputs()["outputs"][0]["status"]["alerts_waiting"] == 0, what="let go")
        store = self.app.store
        assert store is not None
        [line, *_] = store.recent("desk")
        return line["text"]


def left_waiting(path: Path) -> Store:
    """A store an earlier run left with an alert of each of ``LEFT`` waiting for the webhook
    ``late``, its words those of the station it is named by."""
    store = Store(path)
    for n, (name, ids) in enumerate(LEFT.items()):
        alert = {"id": n + 1, "rule": "left", "severity": "high", "stations": ids}
        alert |= {"first_at": time.time(), "quote": f"{name}: corte de água"}
        ev = alert_event(alert, {}, {"name": "home"})
        store.outbox_add("late", f"{n:032d}", to_json(ev), time.time(), privacy=["broadcast"])
    return store
