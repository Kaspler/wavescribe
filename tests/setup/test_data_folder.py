# SPDX-License-Identifier: Apache-2.0
"""The data folder and the models on disk. A folder that can't be written to, or whose disk is
gone, is said in a plain sentence and left as it was. An upgrade is all or nothing, and a store
an earlier, interrupted upgrade left behind comes up to date. A model that isn't whole on disk
(a file gone, missing or cut short) says so and what to do, and its damaged files are fetched
again rather than taken as done. A real external disk unplugged while it runs is a step for real
hands."""

from __future__ import annotations

import dataclasses
import errno
import json
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import IO

import huggingface_hub
import pytest

from tests.helpers import free_port, requires_ffmpeg
from tests.support.cache import put
from tests.support.database import Space, by_hand, writers, writing
from tests.support.pipeline import result
from tests.support.serve import ready_file, serve_env
from wavescribe import home, modelfetch, modelfiles
from wavescribe.cli import main
from wavescribe.invocation import typed
from wavescribe.log import LOG_FILE_FAILED, _FileHandler
from wavescribe.registry import Licenses, ModelEntry, ModelError, ModelRegistry
from wavescribe.storage.database import NotCopied, StoreDamaged
from wavescribe.storage.schema import SCHEMA_VERSION
from wavescribe.store import GONE_SAID, AudioArchive, Store

REV, OTHER_REV = "a" * 40, "b" * 40


def columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def test_a_data_folder_that_cant_be_written_to_is_said_plainly_and_left_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    Store(data / "wavescribe.db").close()
    before = sorted(p.name for p in data.iterdir())
    data.chmod(0o555)
    try:
        monkeypatch.chdir(tmp_path)
        with pytest.raises(home.FolderUnusable) as said:
            home.hold("serve")
        assert said.value.code == "read_only"
        assert str(said.value).startswith(f"The data folder ({data}) can't be written to: it, or")
        assert "Nothing in it was changed. Make it writable, or start with another home" in str(
            said.value
        )
        with pytest.raises(home.FolderUnusable, match="read-only"):
            Store(data / "wavescribe.db")
        assert sorted(p.name for p in data.iterdir()) == before
    finally:
        data.chmod(0o755)


def test_serve_on_a_home_it_cant_write_to_says_so_in_one_line_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    h = tmp_path / "h"
    (h / "data").mkdir(parents=True)
    (h / "data").chmod(0o555)
    monkeypatch.chdir(tmp_path)
    argv = ["serve", "--home", str(h), "--port", str(free_port()), "--no-store", "--no-alerts"]
    try:
        assert main(argv) == 1
    finally:
        (h / "data").chmod(0o755)
    err = capsys.readouterr().err
    assert err.startswith("wavescribe: The data folder (") and "can't be written to" in err
    assert err.count("\n") == 1 and "Traceback" not in err  # before: a PermissionError's
    # A home that is read-only with no data folder yet: read-only too, never "unplugged".
    bare = tmp_path / "bare"
    bare.mkdir(mode=0o555)
    argv[2] = str(bare)
    try:
        assert main(argv) == 1
    finally:
        bare.chmod(0o755)
    assert "can't be written to" in capsys.readouterr().err


def test_the_lock_holds_when_what_it_says_cant_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def full(*args: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(home.os, "pwrite", full)
    held = home.hold("serve")
    try:
        held.note(url="http://localhost:8790/")  # the page is up: not written, and no matter
        with pytest.raises(home.HomeInUse):
            home.hold("serve")  # held all the same
    finally:
        held.release()


def test_a_data_folder_whose_disk_is_gone_says_to_plug_it_back_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    volumes = tmp_path / "Volumes"  # where disks are mounted: only the system makes folders
    volumes.mkdir(mode=0o555)
    monkeypatch.setattr(home, "MOUNT_ROOTS", (volumes.as_posix(),))
    try:
        with pytest.raises(home.FolderUnusable, match="its disk may have been unplugged") as said:
            Store(volumes / "Ext" / "data" / "wavescribe.db")
        assert said.value.code == "no_disk"
        monkeypatch.chdir(tmp_path)
        with pytest.raises(home.HomeError, match="can't be reached: its disk may not be plugged"):
            home.enter(volumes / "Ext")
    finally:
        volumes.chmod(0o755)


def test_an_upgrade_that_fails_halfway_leaves_the_store_as_it_was(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "h"
    path = folder / "data" / "wavescribe.db"
    store = Store(path)
    store.add_transcript(result("a", "cheias no rio", time.time()))
    store.close()
    old = sqlite3.connect(path)  # a schema-15 store with a table where the upgrade's index goes
    old.execute("ALTER TABLE alerts DROP COLUMN place")
    old.execute("DROP INDEX segments_class")
    old.execute("CREATE TABLE segments_class (x)")
    old.execute("PRAGMA user_version = 15")
    old.commit()
    old.close()
    assert main(["search", "cheias", "--home", str(folder)]) == 1
    err = capsys.readouterr().err
    assert "couldn't be brought up to date for this version. Nothing in it was changed" in err
    assert "so the version that used it before still opens it" in err
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 15
    assert "place" not in columns(db, "alerts")  # the step before the one in the way: undone
    db.execute("DROP TABLE segments_class")  # out of the way: the next start brings it up to date
    db.commit()
    db.close()
    assert main(["search", "cheias", "--home", str(folder)]) == 0
    assert "no rio" in capsys.readouterr().out
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert "place" in columns(db, "alerts")
    assert db.execute(
        "SELECT type FROM sqlite_master WHERE name = 'segments_class'"
    ).fetchone() == ("index",)


def test_a_store_file_that_isnt_a_database_is_said_plainly_and_left_as_it_is(
    tmp_path: Path,
) -> None:
    path = tmp_path / "w.db"
    path.write_bytes(b"not what it was " * 512)
    with pytest.raises(StoreDamaged, match=r"can't be read: the file is damaged\. Nothing in it"):
        Store(path)
    assert path.read_bytes() == b"not what it was " * 512


@pytest.mark.parametrize("version", [1, 3])
def test_a_store_an_interrupted_upgrade_left_behind_comes_up_to_date(
    tmp_path: Path, version: int
) -> None:
    path = tmp_path / "w.db"
    Store(path).close()
    old = sqlite3.connect(path)  # its columns added, its version not yet noted
    old.execute(f"PRAGMA user_version = {version}")
    old.commit()
    old.close()
    Store(path).close()  # before: "duplicate column name", at every start
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def older(path: Path) -> None:
    """A store as the version before this one's schema left it (``marks.sound`` came last)."""
    Store(path).close()
    old = sqlite3.connect(path)
    old.execute("ALTER TABLE marks DROP COLUMN sound")
    old.execute(f"PRAGMA user_version = {SCHEMA_VERSION - 1}")
    old.commit()
    old.close()


def copies(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if ".schema-" in p.name)


def serve(home_: Path, out: IO[str]) -> subprocess.Popen:
    """``wavescribe serve`` in ``home_``, with its store (its alerts off), on a free port."""
    return subprocess.Popen(
        [
            *(sys.executable, "-m", "wavescribe", "serve"),
            *("--home", str(home_), "--port", str(free_port()), "--no-alerts"),
        ],
        stdout=out,
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )


def stopped(p: subprocess.Popen) -> int:
    """Stops serve as Quit does, killed if it hasn't ended within 30 s: its exit code."""
    p.send_signal(signal.SIGTERM)
    try:
        return p.wait(30)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise


def served(home_: Path, log: Path) -> None:
    """Starts serve in ``home_``, waits until it answers, and stops it; ``log`` keeps what it
    said."""
    with log.open("w") as out:
        p = serve(home_, out)
        try:
            url = ready_file(home_ / "data" / "serve.json", p, log)["url"]
            with urllib.request.urlopen(url + "api/v1/hello", timeout=10) as answer:
                assert answer.status == 200  # it runs on the store brought up to date
        finally:
            code = stopped(p)
    assert code == 143, log.read_text()


def test_serve_keeps_a_copy_of_an_older_store_once_and_the_log_says_where(
    tmp_path: Path,
) -> None:
    data = tmp_path / "h" / "data"
    older(data / "wavescribe.db")
    db = sqlite3.connect(data / "wavescribe.db")
    db.execute("INSERT INTO meta (key, value) VALUES ('before', 'the upgrade')")
    db.commit()
    db.close()
    previous = SCHEMA_VERSION - 1
    copy = data / f"wavescribe.schema-{previous}.db"
    served(tmp_path / "h", tmp_path / "serve-1.log")
    assert copies(data) == [copy.name]
    kept = sqlite3.connect(copy)
    assert kept.execute("PRAGMA user_version").fetchone() == (previous,)
    assert "sound" not in columns(kept, "marks")  # as it was
    assert kept.execute("SELECT value FROM meta WHERE key = 'before'").fetchone() == (
        "the upgrade",
    )
    kept.close()
    now = sqlite3.connect(data / "wavescribe.db")
    assert now.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
    now.close()
    lines = (data / "logs" / "wavescribe.jsonl").read_text().splitlines()
    said = [r for r in map(json.loads, lines) if r["msg"] == "store_copied"]
    # Named as the docs name it, inside the home: no full path in the log.
    assert [(r["from_version"], r["copy"]) for r in said] == [(previous, f"data/{copy.name}")]
    # Up to date now: the next start copies nothing.
    served(tmp_path / "h", tmp_path / "serve-2.log")
    assert copies(data) == [copy.name]


def test_an_older_store_is_copied_as_it_was_before_it_is_brought_up_to_date(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "data" / "wavescribe.db"
    older(path)
    # Rows only in the WAL as it opens: another connection wrote them and nothing checkpointed.
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("PRAGMA journal_mode = WAL")
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    for n in range(50):
        writer.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (f"row{n}", str(n)))
    alone = tmp_path / "alone.db"  # the main file without its WAL: those rows aren't in it yet
    alone.write_bytes(path.read_bytes())
    assert sqlite3.connect(alone).execute(
        "SELECT count(*) FROM meta WHERE key LIKE 'row%'"
    ).fetchone() == (0,)
    with caplog.at_level(logging.INFO, logger="wavescribe.store"):
        Store(path).close()
    writer.close()
    previous = SCHEMA_VERSION - 1
    copy = path.with_name(f"wavescribe.schema-{previous}.db")
    assert copies(path.parent) == [copy.name]  # nothing passing left beside it
    kept = sqlite3.connect(copy)
    assert kept.execute("PRAGMA user_version").fetchone() == (previous,)
    assert "sound" not in columns(kept, "marks")  # as it was, for the version that used it
    assert kept.execute("SELECT count(*) FROM meta WHERE key LIKE 'row%'").fetchone() == (50,)
    assert kept.execute("PRAGMA journal_mode").fetchone() == ("delete",)  # a file on its own
    kept.close()
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
    assert "sound" in columns(db, "marks")
    said = [r for r in caplog.records if r.getMessage() == "store_copied"]
    assert len(said) == 1 and said[0].fields["from_version"] == previous  # type: ignore[attr-defined]
    assert said[0].fields["bytes"] == copy.stat().st_size  # type: ignore[attr-defined]


def test_a_new_store_or_one_up_to_date_isnt_copied(tmp_path: Path) -> None:
    path = tmp_path / "wavescribe.db"
    Store(path).close()
    Store(path).close()
    assert copies(tmp_path) == []


def test_a_later_copy_from_the_same_schema_takes_the_place_of_the_earlier(tmp_path: Path) -> None:
    path = tmp_path / "wavescribe.db"
    older(path)
    Store(path).close()
    db = sqlite3.connect(path)  # given back to the version before, which wrote more
    db.execute("ALTER TABLE marks DROP COLUMN sound")
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION - 1}")
    db.execute("INSERT INTO meta (key, value) VALUES ('later', 'yes')")
    db.commit()
    db.close()
    Store(path).close()
    assert copies(tmp_path) == [f"wavescribe.schema-{SCHEMA_VERSION - 1}.db"]
    kept = sqlite3.connect(tmp_path / f"wavescribe.schema-{SCHEMA_VERSION - 1}.db")
    assert kept.execute("SELECT value FROM meta WHERE key = 'later'").fetchone() == ("yes",)


def test_without_room_for_the_copy_the_store_stays_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / "wavescribe.db"
    older(path)
    copy = tmp_path / f"wavescribe.schema-{SCHEMA_VERSION - 1}.db"
    copy.write_bytes(b"an earlier copy")  # never replaced by one that failed
    with pytest.raises(NotCopied) as said:
        Store(path, free_space=Space(free=1024))
    assert str(said.value) == (
        f"The data in {path} wasn't brought up to date for this version, as there isn't room on "
        "its disk for the copy kept from before. Nothing in it was changed, so the version that "
        "used it before still opens it. Make room on that disk, then start again."
    )
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION - 1,)
    assert "sound" not in columns(db, "marks")
    db.close()
    assert copy.read_bytes() == b"an earlier copy"
    assert copies(tmp_path) == [copy.name]
    Store(path).close()  # room made: the next start copies it and brings it up to date
    assert sqlite3.connect(copy).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION - 1,)
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)


def test_a_copy_that_cant_be_put_in_place_leaves_the_store_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / "wavescribe.db"
    older(path)
    in_the_way = tmp_path / f"wavescribe.schema-{SCHEMA_VERSION - 1}.db"
    (in_the_way / "something").mkdir(parents=True)  # a folder by that name, not a file
    with pytest.raises(
        NotCopied,
        match=r"as the copy kept from before couldn't be made\. Nothing "
        r"in it was changed, so the version that used it before still opens it\. "
        r"Start again",
    ):
        Store(path)
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION - 1,)
    assert copies(tmp_path) == [in_the_way.name]  # no passing file left


def test_a_stop_during_the_copy_leaves_no_half_copy_and_ones_left_before_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "wavescribe.db"
    older(path)
    copy = f"wavescribe.schema-{SCHEMA_VERSION - 1}.db"
    killed = [tmp_path / f"{copy}.4242.part", tmp_path / f"{copy}.4242.part-journal"]
    for left in killed:  # a run killed while it copied, an hour ago
        left.write_bytes(b"half a copy")
        os.utime(left, (time.time() - 3600,) * 2)
    copying = tmp_path / f"{copy}.4343.part"  # another run, copying now
    copying.write_bytes(b"being written")
    real = os.replace

    def quit_meanwhile(src: object, dst: object) -> None:
        if str(src).endswith(".part"):
            raise SystemExit(143)  # Quit, or a kill: how SIGTERM lands in the copy
        real(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", quit_meanwhile)
    with pytest.raises(SystemExit):
        Store(path)
    assert copies(tmp_path) == [copying.name]  # neither its own half copy nor those left before
    monkeypatch.undo()
    Store(path).close()  # the next start copies and comes up to date
    assert copies(tmp_path) == [copy, copying.name]
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)


def test_a_full_disk_at_start_doesnt_stop_the_store_opening(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    Store(path).close()
    with by_hand(path) as db:  # last opened by another version, which this one would note
        db.execute("UPDATE meta SET value = '0.0.1' WHERE key = 'written_by'")
    with writers(full=True) as made:
        store = Store(path)  # not noted; the first write says why
    try:
        assert store.add_transcript(result("a", "sem espaço", time.time())) is None
        writing(made, path).full = False
        assert store.add_transcript(result("a", "com espaço", time.time())) is not None
    finally:
        store.close()
    db = sqlite3.connect(path)
    assert db.execute("SELECT value FROM meta WHERE key = 'written_by'").fetchone() == ("0.0.1",)


def test_a_disk_unplugged_while_it_runs_keeps_nothing_new_and_says_to_plug_it_back_in(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with writers() as made:
        store = Store(tmp_path / "w.db", free_space=Space())  # room: it isn't the cure
    disk = writing(made, tmp_path / "w.db")
    try:
        disk.unplugged = True
        with caplog.at_level(logging.INFO, logger="wavescribe.store"):
            for _ in range(3):
                assert store.add_transcript(result("a", "sem disco", time.time())) is None
            gone = store.cant_keep()
            assert gone is not None and gone["what"] == "words" and gone["said"] == GONE_SAID
            said = [r for r in caplog.records if r.getMessage() == "cant_keep"]
            assert [r.fields["said"] for r in said] == [GONE_SAID]  # type: ignore[attr-defined]
            assert not any(r.exc_info for r in caplog.records)
        disk.unplugged = False  # plugged in and started again: the first write that works ends it
        assert store.add_transcript(result("a", "de volta", time.time())) is not None
        assert store.cant_keep() is None
    finally:
        store.close()


@requires_ffmpeg
def test_sound_that_cant_be_archived_is_said_once_not_at_each_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "audio"
    root.write_text("in the way")  # its folder can't be made, as on a disk that is gone
    store = Store(tmp_path / "w.db", archive=AudioArchive(root))
    try:
        with caplog.at_level(logging.INFO, logger="wavescribe.store"):
            for i in range(3):
                store.add_transcript(result("a", f"sem som {i}", time.time() - 9 + i))
            deadline = time.time() + 30
            while "could not archive audio" not in caplog.text and time.time() < deadline:
                time.sleep(0.05)
            root.unlink()  # back: the next one is kept, after the three before it (in order)
            kept = store.add_transcript(result("a", "com som", time.time() - 1))
            while store.audio_file(kept) is None and time.time() < deadline:
                time.sleep(0.05)
        assert store.audio_file(kept) is not None
        said = [r for r in caplog.records if "could not archive audio" in r.getMessage()]
        assert len(said) == 1
    finally:
        store.close()


class GoneStream:
    def write(self, text: str) -> int:
        raise OSError(errno.EIO, "Input/output error")

    def flush(self) -> None:
        pass


def test_a_log_file_that_cant_be_written_says_so_once_not_a_traceback_a_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    handler = _FileHandler(tmp_path / "w.jsonl")
    real = handler.stream
    line = logging.LogRecord("wavescribe", logging.INFO, __file__, 1, "said", None, None)
    try:
        handler.stream = GoneStream()  # type: ignore[assignment]
        for _ in range(3):
            handler.emit(line)
        assert capsys.readouterr().err == LOG_FILE_FAILED + "\n"
        handler.stream = real
        handler.emit(line)  # a line went in
        handler.stream = GoneStream()  # type: ignore[assignment]
        handler.emit(line)
        assert capsys.readouterr().err == LOG_FILE_FAILED + "\n"  # said again
    finally:
        handler.stream = real
        handler.close()
    assert (tmp_path / "w.jsonl").read_text().count("said") == 1


# -- models on disk ------------------------------------------------------------------------


def weights(n: int) -> bytes:
    """Safetensors bytes: the header's length, the header, then ``n`` bytes of one tensor."""
    header = json.dumps({"w": {"dtype": "U8", "shape": [n], "data_offsets": [0, n]}}).encode()
    return len(header).to_bytes(8, "little") + header + b"\0" * n


SPEECH = ModelEntry(
    "speech",
    "asr",
    "fake",
    "hf:org/speech",
    "u",
    "MIT",
    "https://licence.example",
    "default",
    False,
    ("*",),
    "",
    revision=REV,
)


@pytest.fixture
def models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModelRegistry, Path]:
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    for name in ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    cache = home_dir / ".cache" / "huggingface" / "hub"
    monkeypatch.setattr(huggingface_hub.constants, "HF_HUB_CACHE", str(cache))
    assert modelfetch.hub_cache() == cache  # the temporary cache, never the real one
    registry = ModelRegistry(
        [SPEECH],
        {"asr": ["speech"]},
        models_dir=tmp_path / "models",
        licenses=Licenses(tmp_path / "accepted.json"),
    )
    put(cache, "org/speech", REV, "config.json", b'{"model": "speech"}', ref="main")
    put(cache, "org/speech", REV, "tokenizer.json", b'{"t": 1}')
    put(cache, "org/speech", REV, "model.safetensors", weights(4096))
    snapshot = registry.local_path(SPEECH)
    assert snapshot is not None and snapshot.name == REV
    modelfiles.write_record(snapshot, None, registry.models_dir / "speech" / modelfiles.RECORD)
    return registry, snapshot


def test_a_model_missing_a_file_since_its_download_isnt_installed_and_says_so(
    models: tuple[ModelRegistry, Path],
) -> None:
    registry, snapshot = models
    (snapshot / "tokenizer.json").unlink()
    assert registry.local_path(SPEECH) is None
    with pytest.raises(
        ModelError,
        match=r"speech isn't whole on disk \(tokenizer\.json is "
        r"missing\); download it again: .*models fetch speech",
    ):
        registry.installed("speech")


def test_weights_cut_short_or_gone_from_the_cache_arent_taken_as_a_model(
    models: tuple[ModelRegistry, Path],
) -> None:
    registry, snapshot = models
    blob = (snapshot / "model.safetensors").resolve()
    with blob.open("r+b") as f:
        f.truncate(blob.stat().st_size - 100)
    assert registry.local_path(SPEECH) is None
    assert registry.damaged["speech"] == "model.safetensors isn't whole"  # by the record
    blob.unlink()  # the cache moved or partly deleted while it ran
    assert registry.local_path(SPEECH) is None
    assert registry.damaged["speech"] == "model.safetensors is gone from the download folder"


def test_weights_cut_short_are_checked_without_a_record_too(
    models: tuple[ModelRegistry, Path],
) -> None:
    registry, snapshot = models
    (registry.models_dir / "speech" / modelfiles.RECORD).unlink()  # from before records
    blob = (snapshot / "model.safetensors").resolve()
    blob.write_bytes(weights(4096)[:-1])
    assert registry.local_path(SPEECH) is None
    assert registry.damaged["speech"] == "model.safetensors is cut short"


def test_only_the_pinned_revision_counts(models: tuple[ModelRegistry, Path], tmp_path) -> None:
    registry, snapshot = models
    snapshot.rename(snapshot.with_name(OTHER_REV))  # another revision than models.toml pins
    assert registry.local_path(SPEECH) is None
    assert "speech" not in registry.damaged  # simply not installed: "download"


def test_a_download_fetches_damaged_files_again_rather_than_taking_them_as_done(
    models: tuple[ModelRegistry, Path],
) -> None:
    registry, snapshot = models
    record = registry.models_dir / "speech" / modelfiles.RECORD
    blob = (snapshot / "model.safetensors").resolve()
    blob.write_bytes(weights(4096)[:-1])
    config_blob = (snapshot / "config.json").resolve()
    config_blob.unlink()
    dropped = modelfiles.drop_damaged(snapshot, None, record)
    assert sorted(dropped) == ["config.json", "model.safetensors"]
    assert not blob.exists() and not os.path.lexists(snapshot / "model.safetensors")
    assert (snapshot / "tokenizer.json").exists()  # what was whole stays


def test_only_the_files_it_downloads_count(models: tuple[ModelRegistry, Path]) -> None:
    registry, snapshot = models
    record = registry.models_dir / "speech" / modelfiles.RECORD
    (snapshot / "theirs.bin").symlink_to("../../blobs/" + "0" * 64)  # another program's, gone
    assert modelfiles.damage(snapshot, ("config.json", "*.safetensors"), record) is None
    assert modelfiles.drop_damaged(snapshot, ("config.json", "*.safetensors"), record) == []
    said = modelfiles.damage(snapshot, None, record)  # all of them: theirs counts too
    assert said == "theirs.bin is gone from the download folder"
    whole = dataclasses.replace(SPEECH, files=("config.json", "model.safetensors"))
    assert registry.local_path(whole) == snapshot


def test_bytes_other_repositories_share_stay_when_a_damaged_file_goes(
    models: tuple[ModelRegistry, Path], tmp_path: Path
) -> None:
    link = put(
        modelfetch.hub_cache(), "org/shared", REV, "model.safetensors", weights(2048), shared=True
    )
    blob = link.parent / os.readlink(link)  # the repository's blob: a link into the shared store
    payload = blob.resolve()
    assert blob.is_symlink() and payload.exists()
    record = tmp_path / "files.json"
    modelfiles.write_record(link.parent, None, record)
    payload.chmod(0o644)  # the shared store keeps its bytes read-only: damaged all the same
    with payload.open("r+b") as f:
        f.truncate(100)
    assert modelfiles.drop_damaged(link.parent, None, record) == ["model.safetensors"]
    assert not os.path.lexists(link) and not os.path.lexists(blob)
    assert payload.exists()  # another repository's to judge


def test_models_list_says_which_isnt_whole_and_how_to_download_it_again(
    models: tuple[ModelRegistry, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, snapshot = models
    (snapshot / "tokenizer.json").unlink()
    monkeypatch.setattr(ModelRegistry, "load", classmethod(lambda cls, *a, **k: registry))
    monkeypatch.chdir(tmp_path)
    assert main(["models", "list"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "not whole" in out[1]
    assert out[-1] == (
        "speech isn't whole on disk (tokenizer.json is missing); download it again: "
        f"{typed('models fetch speech')}"
    )
    assert main(["models", "list", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["installed"] is False and row["damaged"] == "tokenizer.json is missing"


def test_npz_weights_cut_short_are_found_without_a_record(tmp_path: Path) -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("w.npy", b"\0" * 4096)
    whole = tmp_path / "weights.npz"
    whole.write_bytes(buf.getvalue())
    assert not modelfiles.cut_short(whole)
    short = tmp_path / "short" / "weights.npz"
    short.parent.mkdir()
    short.write_bytes(buf.getvalue()[:-30])
    assert modelfiles.cut_short(short)
    assert modelfiles.damage(short.parent, None, None) == "weights.npz is cut short"
