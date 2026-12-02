"""A full disk while words and sound are kept: what heard them goes on, the page's header,
Health and the API say it once in a plain sentence with what to do, and keeping starts again by
itself once there is room. SQLite is filled for real (``max_page_count``); sound through a
stand-in ffmpeg that runs out of space as the real one does."""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

import pytest

from tests.pipeline.test_store import result
from tests.support.app import Running, make_app
from tests.support.v1 import TOKEN_EVERY_S, call, token
from tests.support.wait import wait_for
from wavescribe.store import CANT_KEEP, AudioArchive, Store
from wavescribe.web import server

BIG = "palavra " * 4000  # more than the pages a full database has left


def fill(store: Store) -> None:
    """The database may grow no further, as on a full disk; and the disk says it has no room."""
    pages = store._db.execute("PRAGMA page_count").fetchone()[0]
    store._db.execute(f"PRAGMA max_page_count = {pages}")
    store._free = lambda: 0  # type: ignore[method-assign]


def make_room(store: Store) -> None:
    store._db.execute("PRAGMA max_page_count = 1073741823")


def said(caplog: pytest.LogCaptureFixture, name: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == name]


def test_a_full_disk_keeps_nothing_new_says_so_once_and_keeps_again_when_there_is_room(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = Store(tmp_path / "w.db")
    try:
        assert store.add_transcript(result("a", "antes", time.time())) is not None
        assert store.cant_keep() is None
        fill(store)
        with caplog.at_level(logging.INFO, logger="wavescribe.store"):
            for _ in range(3):
                line = result("a", BIG, time.time())
                assert store.add_transcript(line) is None and line.segment_id is None
            store.add_translations(line)  # (nothing to add to: left out quietly too)
            full = store.cant_keep()
            assert full is not None and full["what"] == "words", full
            assert full["said"] == CANT_KEEP["words"] and full["since"] <= time.time()
            # Said once, in its sentence; never a traceback, never at each write.
            [line_said] = said(caplog, "cant_keep")
            assert line_said.fields["said"] == CANT_KEEP["words"]  # type: ignore[attr-defined]
            assert not any(r.exc_info for r in caplog.records)
            make_room(store)
            assert store.add_transcript(result("a", "depois", time.time())) is not None
        assert store.cant_keep() is None
        assert len(said(caplog, "keeping_again")) == 1
        assert [r["text"] for r in store.search("depois")] == ["depois"]
    finally:
        store.close()


def test_space_freed_by_hand_is_noticed_before_anything_is_written(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    try:
        fill(store)
        assert store.add_transcript(result("a", BIG, time.time())) is None
        assert store.cant_keep() is not None
        store._free = lambda: 10 * 1024**3  # type: ignore[method-assign]
        assert store.cant_keep() is None
    finally:
        store.close()


FFMPEG = """#!{python}
import pathlib, sys
sys.stdin.buffer.read()
out = pathlib.Path(sys.argv[-1])
if pathlib.Path({full!r}).exists():
    out.write_bytes(b"Ogg")  # a beginning, then no room: as ffmpeg does
    sys.stderr.write(f"av_interleaved_write_frame(): No space left on device\\n")
    sys.exit(1)
out.write_bytes(b"OggS" * 64)
"""


def test_sound_that_cant_be_kept_is_said_the_words_are_kept_and_no_half_file_is_left(
    tmp_path: Path,
) -> None:
    flag = tmp_path / "full"
    ffmpeg = tmp_path / "ffmpeg"
    ffmpeg.write_text(FFMPEG.format(python=sys.executable, full=str(flag)))
    ffmpeg.chmod(0o755)
    audio = tmp_path / "audio"
    store = Store(tmp_path / "w.db", archive=AudioArchive(audio, ffmpeg=str(ffmpeg)))
    try:
        store._free = lambda: 0  # type: ignore[method-assign]
        flag.touch()
        assert store.add_transcript(result("a", "sem som", time.time())) is not None
        wait_for(lambda: (store.cant_keep() or {}).get("what") == "sound")
        assert store.cant_keep()["said"] == CANT_KEEP["sound"]  # type: ignore[index]
        assert [r["text"] for r in store.search("som")] == ["sem som"]  # the words still are
        assert not list(audio.rglob("*.ogg"))  # never half a file
        flag.unlink()
        seg = store.add_transcript(result("a", "com som", time.time()))
        wait_for(lambda: store.cant_keep() is None)
        assert [p.name for p in audio.rglob("*.ogg")] == [f"{seg}.ogg"]
    finally:
        store.close()
        if store.archive is not None:
            store.archive.close()


def test_the_header_health_and_the_api_say_it_and_stop_once_there_is_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "PROBLEM_AFTER_S", 0.1)
    monkeypatch.setattr(server, "PROBLEM_CLEAR_S", 0.1)
    r = Running(make_app(tmp_path))
    try:
        reader = token(r, "read")

        def how() -> tuple:
            hello, health = r.call("GET", "/api/hello")[1], r.call("GET", "/api/manage/status")[1]
            status, v1, _ = call(r, "GET", "/status", reader)
            assert status == 200, v1
            return (
                (hello["state"], hello["problem"]),
                (health["state"], health["problem"]),
                (v1["state"], v1["problem"]),
                health["store"]["cant_keep"],
            )

        store = r.app.store
        fill(store)
        assert store.add_transcript(result("a", BIG, time.time())) is None
        full = ("problem", CANT_KEEP["words"])
        wait_for(lambda: how()[:3] == (full, full, full), every=TOKEN_EVERY_S)
        assert how()[3]["what"] == "words"
        make_room(store)
        assert store.add_transcript(result("a", "de novo", time.time())) is not None
        wait_for(lambda: (h := how())[0][0] != "problem" and h[3] is None, every=TOKEN_EVERY_S)
        assert how()[2][0] != "problem"
    finally:
        r.close()
