# SPDX-License-Identifier: Apache-2.0
"""The keeper starts what a receiver is to write under the app's lock, once it has waited
outside the lock for what was stopped to let go (radio/keeper.py ``reconcile``). A station whose
old source still hasn't let go by then is refused at once and said, never waited for while the
lock is held, so other requests are answered; once the source lets go it starts."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from tests.support.fakes.pipeline import PROMPT_S, LingeringSource
from tests.support.wait import wait_for
from tests.test_radio_keeper import radio_app, stations
from wavescribe.config import Station


def test_a_station_still_letting_go_is_refused_at_once_under_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    let_go = threading.Event()

    def source(st: Station) -> LingeringSource:
        return LingeringSource(st, let_go)

    r = radio_app(tmp_path, stations(), ["valley"], source_factory=source)
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        r.app.pipeline.remove_station("valley")  # its source lingers, as a slow one does
        # The wait outside the lock is over (it ran out), and the old source hasn't let go.
        waits = r.app.pipeline.join_sources
        monkeypatch.setattr(r.app.pipeline, "join_sources", lambda *a, **k: None)
        took = time.monotonic()
        r.app.keeper.reconcile()
        assert time.monotonic() - took < PROMPT_S
        assert "still stopping" in r.app.keeper.failed["valley"]
        assert "valley" in r.app.keeper.on  # still kept: started once it can be

        monkeypatch.setattr(r.app.pipeline, "join_sources", waits)
        let_go.set()
        r.app.keeper.reconcile()
        wait_for(lambda: r.app.pipeline.tuning("valley") is not None)
    finally:
        let_go.set()
        r.close()
