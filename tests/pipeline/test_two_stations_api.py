# SPDX-License-Identifier: Apache-2.0
"""Several stations written down at once, as /api/v1 shows it: both run together and each one's
lines come back under its own name."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from tests.support.app import Running, make_app
from tests.support.audio import silence, tone
from tests.support.fakes.pipeline import NowSource
from tests.support.v1 import call, token
from tests.support.wait import wait_for

SPEECH = np.concatenate([silence(0.5), tone(2), silence(1)])


class StaysOn(NowSource):
    """Plays its audio, then stays connected and quiet until it is closed, as a stream does."""

    def __init__(self, station_id: str) -> None:
        super().__init__(station_id, SPEECH)
        self._closed = threading.Event()

    def __iter__(self):
        yield from super().__iter__()
        self._closed.wait()

    def close(self) -> None:
        self._closed.set()


def test_two_stations_run_together_and_each_one_s_lines_are_read_back(tmp_path: Path) -> None:
    r = Running(make_app(tmp_path, start=["a", "b"], source=lambda st: StaysOn(st.id)))
    try:
        reader, control = token(r, "read"), token(r, "control")

        def running() -> set[str]:
            status, got, _ = call(r, "GET", "/health", control)
            assert status == 200, got
            return set(got["pipeline"]["stations"])

        def lines() -> dict[str, list[str]]:
            status, got, _ = call(r, "GET", "/utterances", reader)
            assert status == 200, got
            out: dict[str, list[str]] = {}
            for u in got["utterances"]:
                out.setdefault(u["station"]["id"], []).append(u["text"])
            return out

        # asked every quarter second: a token has 30 requests at once, then a few a second
        assert wait_for(lambda: set(lines()) == {"a", "b"}, 20, "no lines of both", every=0.25)
        assert running() == {"a", "b"}  # both still on, together
        assert all(texts and all(texts) for texts in lines().values())
    finally:
        r.close()
