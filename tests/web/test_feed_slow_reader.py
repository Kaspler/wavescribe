# SPDX-License-Identifier: Apache-2.0
"""A feed reader too slow for the lines coming loses none of them: once its stream can't take
more, it ends rather than going on past what didn't fit, and its resume point brings back every
line it hadn't had, once."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from tests.web.test_feed import FeedStream, feed_server, finish, transcribed
from wavescribe.web import server as web_server

SAID = ["um", "dois", "três", "quatro", "cinco", "seis", "sete"]


def utterances(stream: FeedStream, last: str) -> list[tuple[str | None, dict]]:
    """(event id, utterance) until one says ``last`` or the stream ends."""
    got: list[tuple[str | None, dict]] = []
    while not got or got[-1][1]["text"] != last:
        try:
            got.append(stream.next())
        except AssertionError:  # the stream ended
            break
    return got


def test_a_reader_that_falls_behind_gets_every_line_once_on_its_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_server, "CLIENT_BACKLOG", 3)
    server, hub, store = feed_server(tmp_path)
    # Once armed, the reader is held on its next line, as one whose connection is slow: it
    # takes no more meanwhile.
    armed, holding, held = threading.Event(), threading.Event(), threading.Event()
    exports, main = hub.exports, threading.current_thread()

    def slow_exports():
        if armed.is_set() and threading.current_thread() is not main:
            holding.set()
            held.wait(10)
        return exports()

    monkeypatch.setattr(hub, "exports", slow_exports)
    try:
        reader = FeedStream(server)
        armed.set()
        finish(hub, store, transcribed(hub, "b", SAID[0]))
        assert holding.wait(10)
        for text in SAID[1:-1]:  # more than its stream holds
            finish(hub, store, transcribed(hub, "b", text))
        held.set()
        finish(hub, store, transcribed(hub, "b", SAID[-1]))
        got = utterances(reader, SAID[-1])
        reader.close()
        if got[-1][1]["text"] != SAID[-1]:  # it ended: it comes back from the last line it had
            again = FeedStream(server, {"Last-Event-ID": got[-1][0] or ""})
            got += utterances(again, SAID[-1])
            again.close()
        assert [d["text"] for _, d in got] == SAID
    finally:
        held.set()
        hub.close()
        server.shutdown()
        store.close()
