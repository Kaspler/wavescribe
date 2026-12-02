# SPDX-License-Identifier: Apache-2.0
"""A station restarted, started and stopped through ``/api/v1`` while its old source is slow to
let go: other requests are answered meanwhile, and of a start and a stop at once the later wins,
in every set that says what is on."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from tests.radio.test_radio_keeper import radio_app, stations
from tests.support.app import BASE
from tests.support.fakes.pipeline import LINGER_CAP_S, LingeringSource
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.config import Station


@pytest.fixture
def lingering(tmp_path: Path):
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


def test_a_request_is_answered_while_a_station_waits_for_its_old_source(lingering) -> None:
    old_a = next(s for s in lingering.opened if s.station_id == "a")
    changed, changed_out = in_background(
        lingering, "POST", "/stations/a", {"stream": "http://example.test/a-moved"}
    )
    wait_for(old_a.closed.is_set)  # the restart is under way: its old source lingers

    stopped, stopped_out = in_background(lingering, "POST", "/stations/b/stop")
    assert stopped.wait(LINGER_CAP_S)
    assert not old_a.gone.is_set(), "a stop waited for another station's restart"
    assert stopped_out == [(200, {"ok": True})]
    assert not changed.is_set()  # the restart itself still waits for the old source

    lingering.let_go.set()
    assert changed.wait(LINGER_CAP_S)
    assert changed_out[0][0] == 200
    wait_for(lambda: shown(lingering, "a")["running"] and len(lingering.opened) == 3)
    assert lingering.opened[-1].stream == "http://example.test/a-moved"
    b = row(lingering, "b")
    assert (b["running"], b["kept"]) == (False, False)
    assert "b" not in run_list(lingering)


def test_a_stop_made_while_a_start_waits_wins_in_every_set(lingering) -> None:
    old_a = next(s for s in lingering.opened if s.station_id == "a")
    assert call(lingering, "POST", "/stations/a/stop", lingering.token)[0] == 200  # it lingers
    started, started_out = in_background(
        lingering, "POST", "/stations/a/start", {"listen_only": True}
    )
    wait_for(lambda: shown(lingering, "a")["listen_only_run"])  # the start waits for the old run

    stopped, stopped_out = in_background(lingering, "POST", "/stations/a/stop")
    assert stopped.wait(LINGER_CAP_S)
    assert not old_a.gone.is_set(), "a stop waited for the start before it"
    assert stopped_out == [(200, {"ok": True})]

    lingering.let_go.set()
    assert started.wait(LINGER_CAP_S)
    assert started_out[0][0] == 200
    wait_for(lambda: not shown(lingering, "a")["running"])
    a = row(lingering, "a")
    assert (a["running"], a["kept"], a["listen_only_run"]) == (False, False, False)
    assert "a" not in run_list(lingering)
    assert [s.station_id for s in lingering.opened].count("a") == 1  # never opened again


def test_a_start_made_while_a_stop_lets_go_runs_once_it_has(lingering) -> None:
    assert call(lingering, "POST", "/stations/a/stop", lingering.token)[0] == 200
    started, started_out = in_background(
        lingering, "POST", "/stations/a/start", {"listen_only": True}
    )
    wait_for(lambda: shown(lingering, "a")["listen_only_run"])
    lingering.let_go.set()
    assert started.wait(LINGER_CAP_S)
    assert started_out[0] == (200, {"ok": True})
    a = row(lingering, "a")
    assert (a["running"], a["kept"], a["listen_only_run"]) == (True, True, True)
    assert "a" in run_list(lingering)
    assert [s.station_id for s in lingering.opened].count("a") == 2


def test_a_start_its_old_source_still_refuses_says_the_station_starts_by_itself_and_keeps_it(
    lingering, monkeypatch
) -> None:
    assert call(lingering, "POST", "/stations/a/stop", lingering.token)[0] == 200  # it lingers
    assert "a" not in run_list(lingering)
    monkeypatch.setattr("wavescribe.pipeline.STOP_WAIT_S", 0.0)  # the wait for it runs out at once
    status, data, _ = call(lingering, "POST", "/stations/a/start", lingering.token, {})
    assert (status, data["code"]) == (409, "stopping")
    assert data["error"] == "Rádio A is still stopping: it starts again by itself once it has"
    assert "a" in run_list(lingering)  # what was asked stays done: the next start starts it too


def test_a_radio_start_its_old_source_still_refuses_says_so_and_it_starts_once_it_has(
    tmp_path: Path, monkeypatch
) -> None:
    let_go = threading.Event()
    r = radio_app(
        tmp_path, stations(), ["valley"], source_factory=lambda st: LingeringSource(st, let_go)
    )
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        pipeline = r.app.pipeline
        pipeline.remove_station("valley")  # its source lingers, as a slow one does
        waits, first = pipeline.join_sources, threading.Event()

        def join_sources(ids, timeout=None):
            if not first.is_set():  # the start's own wait runs out at once; later ones wait
                first.set()
                timeout = 0
            waits(ids, timeout)

        monkeypatch.setattr(pipeline, "join_sources", join_sources)
        status, data, _ = call(r, "POST", "/stations/valley/start", token(r, "control"), {})
        assert (status, data["code"]) == (409, "stopping")
        assert data["error"] == "Valley is still stopping: it starts again by itself once it has"
        assert "valley" in run_list(r)  # what was asked stays done: the next start starts it too

        let_go.set()  # nothing asks again: it starts once its old source has ended
        wait_for(lambda: pipeline.tuning("valley") is not None)
    finally:
        let_go.set()
        r.close()


# The routes whose change can start a station again (App.start_after_old_sources_end), for
# their own change or for one made elsewhere a moment before that they lay too.
STARTS_AGAIN = {
    ("post", "/stations"),
    ("post", "/stations/{id}"),
    ("delete", "/stations/{id}"),
    ("post", "/stations/{id}/start"),
    ("post", "/stations/{id}/confirm"),
    ("post", "/setup/where"),
    ("post", "/radio/plan"),
    ("post", "/receivers"),
    ("post", "/receivers/{id}"),
    ("delete", "/receivers/{id}"),
    ("post", "/receivers/{id}/move"),
    ("post", "/receivers/{id}/loan/keep"),
    ("post", "/receivers/{id}/undo"),
    ("post", "/radio/confirmations/{kind}/{act}"),
    ("delete", "/radio/confirmations/{kind}/{act}"),
    ("post", "/radio/tune"),
    ("post", "/radio/ear/keep"),
    ("post", "/radio/region"),
    ("post", "/radio/hand/{id}/station"),
    ("post", "/home-language"),
    ("post", "/models/chain"),
}


def test_the_description_lists_stopping_on_every_route_that_can_start_a_station_again(
    lingering,
) -> None:
    paths = call(lingering, "GET", "/openapi.json")[1]["paths"]
    listed = {
        (method, path.removeprefix("/api/v1"))
        for path, ops in paths.items()
        for method, op in ops.items()
        if "stopping" in op.get("x-refusals", [])
    }
    assert listed == STARTS_AGAIN
