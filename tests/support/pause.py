# SPDX-License-Identifier: Apache-2.0
"""Pausing for the tests: three stations on streams that play silence until closed, two of them
running in an app."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.sources import SourceHealth

STATIONS = {
    "defaults": {"language": "es", "translate_to": ["en"]},
    "station": [
        {"id": "a", "name": "Radio A", "stream": "http://example.test/a"},
        {"id": "b", "name": "Radio B", "stream": "http://example.test/b"},
        {"id": "c", "name": "Radio C", "stream": "http://example.test/c"},
    ],
}


class EndlessSource:
    """A stream that plays silence until it is closed, as a radio does."""

    opened: ClassVar[list[str]] = []
    closed: ClassVar[list[str]] = []

    def __init__(self, station_id: str) -> None:
        self.station_id = station_id
        self.health = SourceHealth()
        self._stop = threading.Event()
        EndlessSource.opened.append(station_id)

    def __iter__(self):
        self.health.connected = True
        while not self._stop.wait(0.1):
            yield AudioChunk(np.zeros(SAMPLE_RATE // 10, dtype=np.float32), t_end=time.time())

    def close(self) -> None:
        self._stop.set()
        EndlessSource.closed.append(self.station_id)


@pytest.fixture
def node(tmp_path: Path):
    EndlessSource.opened, EndlessSource.closed = [], []
    app = make_app(
        tmp_path,
        stations=STATIONS,
        start=["a", "b"],
        page={"run": {"stations": ["a", "b"]}},
        source=lambda st: EndlessSource(st.id),
    )
    r = Running(app)
    wait_for(lambda: set(app.pipeline.status()["stations"]) == {"a", "b"})
    yield r
    r.close()
