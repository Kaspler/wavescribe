# SPDX-License-Identifier: Apache-2.0
"""A station the app starts again while its old source still lets go is refused at that moment,
by a page change and by a push alike, and starts by itself once the old source has ended: the
keeper's thread waits for that end and starts it then (radio/keeper.py ``start_once_let_go``),
with nobody asking again. Once serve is stopping, nothing opens, however the wait ends."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from tests.core.test_app import heard
from tests.radio.test_radio_keeper import radio_app
from tests.support.app import BASE, Running
from tests.support.fakes.pipeline import LINGER_CAP_S, PROMPT_S, LingeringSource
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.web.test_feed_push_sender import TOOK, push_as
from wavescribe.config import Station

MOVED = "http://example.test/a-moved"


@pytest.fixture
def lingering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Station a running on a source that lingers once closed, until ``let_go``. The app's wait
    for an old source runs out at once, as a wait that runs out does; the keeper's own wait is
    the real one, which ends when the source does."""
    let_go = threading.Event()
    opened: list[LingeringSource] = []

    def source(st: Station) -> LingeringSource:
        opened.append(LingeringSource(st, let_go))
        return opened[-1]

    r = radio_app(tmp_path, BASE, ["a"], source_factory=source)
    r.let_go, r.opened = let_go, opened
    wait_for(lambda: [s.station_id for s in opened] == ["a"])
    r.join = join = r.app.pipeline.join_sources

    def joined(ids, timeout=None) -> None:
        join(ids, timeout if threading.current_thread().name == "keeper" else 0)

    monkeypatch.setattr(r.app.pipeline, "join_sources", joined)
    yield r
    let_go.set()
    r.close()


def refused_then_started(r: Running) -> None:
    """The restart was refused: a's old source closed and still there, no new one opened. Once
    the old source ends, a starts on its new address, and nothing in the test asks for it."""
    old = r.opened[0]
    assert len(r.opened) == 1 and old.closed.is_set() and not old.gone.is_set()
    r.let_go.set()
    wait_for(lambda: [(s.station_id, s.stream) for s in r.opened[1:]] == [("a", MOVED)])
    wait_for(lambda: r.app.pipeline.status()["stations"].get("a", {}).get("stopping") is False)


def test_a_page_change_refused_while_the_old_source_lets_go_starts_once_it_has(lingering) -> None:
    status, out, _ = call(
        lingering, "POST", "/stations/a", token(lingering, "control"), {"stream": MOVED}
    )
    assert status != 200, out
    refused_then_started(lingering)


def test_a_push_s_restart_refused_while_the_old_source_lets_go_starts_once_it_has(
    lingering,
) -> None:
    # A change to a's address written and not laid yet, as a page change is for a moment: the
    # push lays it, so a starts again while its old source still lingers.
    r = lingering
    r.app.settings.update(lambda d: d.setdefault("overrides", {}).update(a={"stream": MOVED}))
    assert push_as(r, {"token": token(r, "push")}, "north", heard("x", "Bom dia")) == TOOK
    refused_then_started(r)


def test_a_refused_stream_opens_nothing_when_the_keeper_closes_while_it_waits(
    lingering, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused; then serve closes the keeper while its thread waits for a's old source; then
    the source ends: the keeper's round ends there, and nothing opens."""
    r = lingering
    waiters: list[threading.Thread] = []
    in_wait = threading.Event()

    def joined(ids, timeout=None) -> None:
        if threading.current_thread().name != "keeper":
            return r.join(ids, 0)
        waiters.append(threading.current_thread())
        in_wait.set()
        return r.join(ids, timeout)

    monkeypatch.setattr(r.app.pipeline, "join_sources", joined)
    status, out, _ = call(r, "POST", "/stations/a", token(r, "control"), {"stream": MOVED})
    assert status != 200, out
    assert in_wait.wait(PROMPT_S)
    r.app.keeper.close()
    r.let_go.set()
    waiters[0].join(PROMPT_S)
    assert not waiters[0].is_alive()
    assert len(r.opened) == 1


def test_a_restart_waiting_for_its_old_source_opens_nothing_once_the_pipeline_has_stopped(
    lingering, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page change waits, outside the lock, for a's old source; meanwhile the source ends and
    serve stops the pipeline: the start, under the lock, opens nothing."""
    r = lingering
    in_wait, go_on, answered = threading.Event(), threading.Event(), threading.Event()

    def joined(ids, timeout=None) -> None:
        ids = list(ids)
        if threading.current_thread().name == "keeper" or "a" not in ids:
            return r.join(ids, timeout)
        in_wait.set()
        assert go_on.wait(LINGER_CAP_S)
        return r.join(ids, 0)

    monkeypatch.setattr(r.app.pipeline, "join_sources", joined)
    control = token(r, "control")

    def change() -> None:
        call(r, "POST", "/stations/a", control, {"stream": MOVED})
        answered.set()

    threading.Thread(target=change, daemon=True).start()
    assert in_wait.wait(PROMPT_S)
    r.let_go.set()
    assert r.opened[0].gone.wait(PROMPT_S)
    r.app.pipeline.stop()
    go_on.set()
    assert answered.wait(PROMPT_S)
    assert len(r.opened) == 1
