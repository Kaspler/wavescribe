# SPDX-License-Identifier: Apache-2.0
"""When serve stops, the marks are written last: a save the saver thread is making ends first,
so none lands after it, over newer marks or on a store closed since."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support.fakes.pipeline import PROMPT_S
from wavescribe.radio import marking
from wavescribe.radio.marking import MarkKeeper
from wavescribe.store import Store


def test_the_last_save_waits_for_one_the_saver_is_making(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(marking, "SAVE_S", 0.0)  # the saver saves at once
    store = Store(tmp_path / "store.db")
    write = store.save_marks
    making, go_on = threading.Event(), threading.Event()
    written: list[str] = []

    def save_marks(rows: list[dict]) -> None:  # the saver's first save waits, half made
        if threading.current_thread().name == "marks-saver" and not making.is_set():
            making.set()
            assert go_on.wait(PROMPT_S)
        write(rows)
        written.append(threading.current_thread().name)

    store.save_marks = save_marks  # type: ignore[method-assign]
    keeper = MarkKeeper(SimpleNamespace(store=store), "cept")  # type: ignore[arg-type]
    assert making.wait(PROMPT_S)
    saver = keeper._saver
    assert saver is not None

    class Waited:  # the saver thread, going on once it is waited for
        def join(self, timeout: float | None = None) -> None:
            go_on.set()
            saver.join(timeout)

    keeper._saver = Waited()  # type: ignore[assignment]
    with caplog.at_level(logging.ERROR, logger="wavescribe.radio.marking"):
        keeper.close()
        store.close()  # as serve does next
        go_on.set()  # a save nothing waited for goes on only now
        saver.join(PROMPT_S)
    assert not saver.is_alive()
    assert [r.getMessage() for r in caplog.records if r.name == marking.log.name] == []
    assert written == ["marks-saver", threading.current_thread().name]  # the last: close's
