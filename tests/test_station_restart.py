# SPDX-License-Identifier: Apache-2.0
"""A station restarted, started and stopped through ``/api/v1`` while its old source is slow to
let go: other requests are answered meanwhile, and of a start and a stop at once the later wins,
in every set that says what is on."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import BASE
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.test_pipeline import ListSource
from tests.test_radio_keeper import radio_app
from tests.test_segmenter import silence
from wavescribe.audio import AudioChunk
from wavescribe.config import Station

# An answer that comes later than this waited for the old source.
PROMPT_S = 2.0
# The most a source lingers when a test forgets to let it go: no test hangs on it.
LINGER_CAP_S = 30.0


class LingeringSource(ListSource):
    """Plays a moment of silence and stays connected; told to close, it lets go only once the
    test says (``let_go``), like a stream whose decoder is slow to exit."""

    def __init__(self, station: Station, let_go: threading.Event) -> None:
        super().__init__(station.id, silence(0.5))
        self.stream = station.stream
        self.closed = threading.Event()
        self._let_go = let_go

    def __iter__(self) -> Iterator[AudioChunk]:
        yield from super().__iter__()
        self.closed.wait(LINGER_CAP_S)
        self._let_go.wait(LINGER_CAP_S)

    def close(self) -> None:
        self.closed.set()


@pytest.fixture
def slow(tmp_path: Path):
    """Stations a and b running, each on a source that lingers once closed."""
    let_go = threading.Event()
    opened: list[LingeringSource] = []

    def source(st: Station) -> LingeringSource:
        opened.append(LingeringSource(st, let_go))
        return opened[-1]

    r = radio_app(tmp_path, BASE, ["a", "b"], source_factory=source)
    r.let_go, r.opened, r.token = let_go, opened, token(r, "control")
    wait_for(lambda: {s.station_id for s in opened} == {"a", "b"})
    yield r
    let_go.set()
    r.close()


def in_background(r: Any, method: str, path: str, body: Any = None) -> tuple[threading.Event, list]:
    """Send a request on its own thread: set when answered, with (status, JSON)."""
    answered, out = threading.Event(), []

    def send() -> None:
        status, data, _ = call(r, method, path, r.token, body)
        out.append((status, data))
        answered.set()

    threading.Thread(target=send, daemon=True).start()
    return answered, out


def row(r: Any, sid: str) -> dict:
    """The station's row through ``/api/v1``."""
    status, data, _ = call(r, "GET", f"/stations/{sid}", r.token)
    assert status == 200, data
    return data


def run_list(r: Any) -> list[str]:
    """The stations ui.toml says were running: the next serve starts them (none: no table)."""
    return (r.app.settings.get("run") or {}).get("stations", [])


def shown(r: Any, sid: str) -> dict:
    """The same row, read in-process: waits poll it, as often as they like (the API has a rate
    limit)."""
    return next(s for s in r.app.stations_view() if s["id"] == sid)


def test_a_request_is_answered_while_a_station_waits_for_its_old_source(slow) -> None:
    old_a = next(s for s in slow.opened if s.station_id == "a")
    changed, changed_out = in_background(
        slow, "POST", "/stations/a", {"stream": "http://example.test/a-moved"}
    )
    wait_for(old_a.closed.is_set)  # the restart is under way: its old source lingers

    stopped, stopped_out = in_background(slow, "POST", "/stations/b/stop")
    assert stopped.wait(PROMPT_S), "a stop waited for another station's restart"
    assert stopped_out == [(200, {"ok": True})]
    assert not changed.is_set()  # the restart itself still waits for the old source

    slow.let_go.set()
    assert changed.wait(LINGER_CAP_S)
    assert changed_out[0][0] == 200
    wait_for(lambda: shown(slow, "a")["running"] and len(slow.opened) == 3)
    assert slow.opened[-1].stream == "http://example.test/a-moved"
    b = row(slow, "b")
    assert (b["running"], b["kept"]) == (False, False)
    assert "b" not in run_list(slow)


def test_a_stop_made_while_a_start_waits_wins_in_every_set(slow) -> None:
    assert call(slow, "POST", "/stations/a/stop", slow.token)[0] == 200  # it lingers
    started, started_out = in_background(slow, "POST", "/stations/a/start", {"listen_only": True})
    wait_for(lambda: shown(slow, "a")["listen_only_run"])  # the start waits for the old run

    stopped, stopped_out = in_background(slow, "POST", "/stations/a/stop")
    assert stopped.wait(PROMPT_S), "a stop waited for the start before it"
    assert stopped_out == [(200, {"ok": True})]

    slow.let_go.set()
    assert started.wait(LINGER_CAP_S)
    assert started_out[0][0] == 200
    wait_for(lambda: not shown(slow, "a")["running"])
    a = row(slow, "a")
    assert (a["running"], a["kept"], a["listen_only_run"]) == (False, False, False)
    assert "a" not in run_list(slow)
    assert [s.station_id for s in slow.opened].count("a") == 1  # never opened again


def test_a_start_made_while_a_stop_lets_go_runs_once_it_has(slow) -> None:
    assert call(slow, "POST", "/stations/a/stop", slow.token)[0] == 200
    started, started_out = in_background(slow, "POST", "/stations/a/start", {"listen_only": True})
    wait_for(lambda: shown(slow, "a")["listen_only_run"])
    slow.let_go.set()
    assert started.wait(LINGER_CAP_S)
    assert started_out[0] == (200, {"ok": True})
    a = row(slow, "a")
    assert (a["running"], a["kept"], a["listen_only_run"]) == (True, True, True)
    assert "a" in run_list(slow)
    assert [s.station_id for s in slow.opened].count("a") == 2
