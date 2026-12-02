# SPDX-License-Identifier: Apache-2.0
"""The keeper starts what a receiver is to write under the app's lock, once it has waited
outside the lock for what was stopped to let go (radio/keeper.py ``reconcile``). A station whose
old source still hasn't let go by then is refused, never waited for while the lock is held, so
other requests are answered; once the source lets go it starts, with nothing else asking."""

from __future__ import annotations

import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from tests.radio.test_radio_keeper import radio_app, stations
from tests.support.fakes.pipeline import LingeringSource
from tests.support.wait import wait_for
from wavescribe.config import Station
from wavescribe.pipeline import StationStopping


def test_a_station_still_letting_go_is_refused_under_the_lock_and_starts_once_it_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    let_go = threading.Event()

    def source(st: Station) -> LingeringSource:
        return LingeringSource(st, let_go)

    r = radio_app(tmp_path, stations(), ["valley"], source_factory=source)
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        pipeline, here = r.app.pipeline, threading.current_thread()
        pipeline.remove_station("valley")  # its source lingers, as a slow one does
        waits, add = pipeline.join_sources, pipeline.add_station
        asked: list[float | None] = []
        refused: list[Exception] = []

        def join_sources(ids: Iterable[str], timeout: float | None = None) -> None:
            if threading.current_thread() is not here:
                waits(ids, timeout)  # the keeper's own thread waits as it does

        def add_station(station: Station, asr: Any = None, *, wait_s: float | None = None) -> None:
            asked.append(wait_s)
            try:
                add(station, asr, wait_s=wait_s)
            except StationStopping as e:
                refused.append(e)
                raise

        # Here the wait outside the lock is over, and the old source hasn't let go.
        monkeypatch.setattr(pipeline, "join_sources", join_sources)
        monkeypatch.setattr(pipeline, "add_station", add_station)
        r.app.keeper.reconcile()
        assert asked == [0] and len(refused) == 1  # under the lock: refused, not waited for
        assert "valley" in r.app.keeper.on  # still kept: started once it can be

        let_go.set()  # nothing asks again: the keeper starts it once the source has ended
        wait_for(lambda: pipeline.tuning("valley") is not None)
        assert set(asked) == {0}  # on the keeper's thread too, once it waited outside the lock
    finally:
        let_go.set()
        r.close()
