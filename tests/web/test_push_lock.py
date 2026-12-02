# SPDX-License-Identifier: Apache-2.0
"""A push that makes a station lays the config again with the app's lock let go before what
changed waits for a source to let go: a request made meanwhile is answered at once. A station
that lay starts again and can't start yet leaves the push's answer as it was."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.core.test_app import heard
from tests.radio.test_radio_keeper import radio_app
from tests.support.app import BASE, Running, make_app
from tests.support.fakes.pipeline import LINGER_CAP_S, LingeringSource
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.web.test_feed_push_sender import TOOK, push_as
from wavescribe.config import Station


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def in_background(send: Callable[[], object]) -> tuple[threading.Event, list]:
    """Run ``send`` on its own thread: set once it returns, with what it returned."""
    done, out = threading.Event(), []

    def run() -> None:
        out.append(send())
        done.set()

    threading.Thread(target=run, daemon=True).start()
    return done, out


def test_a_push_that_makes_a_station_holds_no_lock_while_a_source_lets_go(
    node: Running, monkeypatch
) -> None:
    pusher = {"token": token(node, "push")}
    control = token(node, "control")
    waiting, go_on = threading.Event(), threading.Event()
    join = node.app.pipeline.join_sources

    def held(station_ids, timeout=None):
        """The push's wait for sources to let go, once its station is written: held until the
        test says."""
        if "north-a" in (node.app.settings.get("pushed_by") or {}) and not waiting.is_set():
            waiting.set()
            go_on.wait(LINGER_CAP_S)
        return join(station_ids, timeout)

    monkeypatch.setattr(node.app.pipeline, "join_sources", held)
    try:
        pushed, pushed_out = in_background(lambda: push_as(node, pusher, "north", heard("a")))
        assert waiting.wait(LINGER_CAP_S)  # the push waits for sources to let go

        stopped, stopped_out = in_background(
            lambda: call(node, "POST", "/stations/b/stop", control)[:2]
        )
        assert stopped.wait(LINGER_CAP_S), "a stop waited for the push's wait"
        assert stopped_out == [(200, {"ok": True})]
        assert not pushed.is_set()  # the push itself still waits
    finally:
        go_on.set()
    assert pushed.wait(LINGER_CAP_S)
    assert pushed_out == [TOOK]


def test_a_station_the_push_starts_again_that_cant_start_yet_leaves_the_answer_as_it_was(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    let_go = threading.Event()
    opened: list[LingeringSource] = []

    def source(st: Station) -> LingeringSource:
        opened.append(LingeringSource(st, let_go))
        return opened[-1]

    r = radio_app(tmp_path, BASE, ["a"], source_factory=source)
    try:
        wait_for(lambda: [s.station_id for s in opened] == ["a"])
        # A change to a's address written and not laid yet, as a page change is for a moment:
        # the push lays it, so a starts again while its old source still lingers.
        moved = "http://example.test/a-moved"
        r.app.settings.update(lambda d: d.setdefault("overrides", {}).update(a={"stream": moved}))
        join = r.app.pipeline.join_sources
        # The wait for the old source ends at once, as a wait that runs out does.
        monkeypatch.setattr(r.app.pipeline, "join_sources", lambda ids, timeout=None: join(ids, 0))
        caplog.set_level(logging.WARNING, logger="wavescribe")

        assert push_as(r, {"token": token(r, "push")}, "north", heard("x", "Bom dia")) == TOOK
        assert len(opened) == 1 and opened[0].closed.is_set() and not opened[0].gone.is_set()
        assert any("push_restart_refused" in m for m in caplog.messages)
        wait_for(lambda: [u["text"] for u in r.app.store.recent("north-x")] == ["Bom dia"])
    finally:
        let_go.set()
        r.close()
