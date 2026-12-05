# SPDX-License-Identifier: Apache-2.0
"""The store's SQLite file: opening it (brought up to date, with a copy of an older one kept as
it was first), the errors opening says in plain words, and ``Database``, the two connections
and their locks that every part of the store reads and writes through."""

from __future__ import annotations

import contextlib
import errno
import glob
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from wavescribe import __version__
from wavescribe.log import event
from wavescribe.storage.schema import _SCHEMA, SCHEMA_VERSION, _upgrade
from wavescribe.storage.space import disk_full, disk_gone, free_bytes

log = logging.getLogger("wavescribe.store")  # its events are the store's, as they always were


class Database:
    """The store's file, open: ``db`` writes, behind ``lock`` (one writer at a time, each write
    in a transaction, ``tx``); ``reader`` reads, behind ``read_lock``. Every part of the store
    goes through these two and no other.

    ``failed`` hears a write that failed, once it is rolled back, and may raise in its place;
    ``written`` hears each write that worked, once its lock is let go. ``free_space`` reads the
    free space on a folder's disk (None when it can't), before an older store is copied."""

    def __init__(
        self,
        path: Path,
        *,
        failed: Callable[[BaseException], None],
        written: Callable[[], None],
        free_space: Callable[[Path], int | None] = free_bytes,
    ) -> None:
        self._failed, self._written = failed, written
        self.lock = threading.RLock()
        self.db, self.kinds_said_from = _open(Path(path), free_space)
        # Searches read through a connection of their own. In WAL mode it reads while the main
        # one writes, so a slow scan (a word too short for the index, a wide time range) holds
        # up other searches, never the utterance that is being stored.
        self.read_lock = threading.Lock()
        self.reader = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
            isolation_level=None,
        )
        self.reader.row_factory = sqlite3.Row

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.db.execute("BEGIN")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException as e:
                # A COMMIT that fails (a full disk, a deferred constraint) leaves the transaction
                # open, and every later BEGIN would fail inside it. Some errors end it themselves.
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                self._failed(e)
                raise
        self._written()

    def close(self) -> None:
        with self.read_lock:
            self.reader.close()
        with self.lock:
            self.db.close()


class NewerData(RuntimeError):
    """A store written by a newer Wavescribe than this one, which can't read it: names the
    version that wrote it (the one that last opened it, where it says so and isn't this one's
    own number), and what to do. In the Mac app, which has one data folder, that is installing
    that version; on the command line, another home too. A copy this version can read, which
    the newer one kept as it brought the store up to date (``copy_name``), is named."""

    def __init__(self, path: Path | str, by: str | None) -> None:
        from wavescribe import __version__
        from wavescribe.ready import mac_app

        if by == __version__:  # a build that carried this one's number: it can't be told apart
            by = None
        self.path, self.by = path, by
        newer = f"a newer Wavescribe, {by}," if by else "a newer Wavescribe,"
        that = f"Wavescribe {by} or newer" if by else "the newer Wavescribe that wrote it"
        copy = copy_name(Path(path), SCHEMA_VERSION)
        if mac_app():
            what = f"Wavescribe's data was written by {newer} and this one ({__version__})"
            then = f"Install {that} to carry on with it."
            where = f"in the data folder, as data/{copy.name}"
        else:
            what = f"The data in {path} was written by {newer} and this one ({__version__})"
            then = f"Use {that}, or start with another home (--home)."
            where = f"beside it, as {copy.name}"
        kept = (
            f" A copy as it was before that version brought it up to date is {where}."
            if copy.is_file()
            else ""
        )
        super().__init__(f"{what} can't read it. Nothing in it was changed. {then}{kept}")


def copy_name(path: Path, version: int) -> Path:
    """Where the store at schema ``version`` is copied before it is brought up to date:
    ``wavescribe.schema-17.db`` beside ``wavescribe.db``, which the version that used it then
    opens. One per schema: a later copy from the same schema takes its place."""
    return path.with_name(f"{path.stem}.schema-{version}{path.suffix}")


# A copy being written is written to all along; one untouched this long was left by a run that
# was killed while it copied (``_keep_copy``).
PART_STALE_S = 60.0
# How far ahead of this machine's clock a line from another machine may be kept
# (``remote.SENDER_CLOCK_DRIFT_S``, held equal by a test): a start noted as a time by an earlier
# version is read as the rows kept by then, a line's time allowed this much (``_ids_by``).
SENDER_AHEAD_S = 600.0


def _remove_left_parts(path: Path) -> None:
    """Remove the half copies runs killed while copying left beside the store, each as large
    as the store: every later start would add one. One written to lately is another run's,
    still copying, and stays."""
    pattern = f"{glob.escape(path.stem)}.schema-*{glob.escape(path.suffix)}.*.part*"
    for left in path.parent.glob(pattern):
        with contextlib.suppress(OSError):
            if time.time() - left.stat().st_mtime >= PART_STALE_S:
                left.unlink()
                event(log, "store_half_copy_removed", copy=left.name)


class NotCopied(RuntimeError):
    """A store that wasn't brought up to date, because the copy kept from before couldn't be
    made: left as it was, so the version that used it before still opens it."""

    def __init__(self, path: Path, version: int, cause: BaseException) -> None:
        from wavescribe.home import folder_problem

        self.path, self.version, self.code = path, version, folder_problem(path.parent, cause)
        if self.code == "full":
            why = "there isn't room on its disk for the copy kept from before"
            then = "Make room on that disk, then start again."
        elif self.code == "read_only":
            why = "the copy kept from before can't be written in its folder"
            then = "Make the folder writable, or start with another home (--home)."
        else:
            why = "the copy kept from before couldn't be made"
            then = (
                "Start again; if it says this again, start with another home (--home) and "
                "keep this folder as it is."
            )
        super().__init__(
            f"The data in {path} wasn't brought up to date for this version, as {why}. Nothing "
            f"in it was changed, so the version that used it before still opens it. {then}"
        )


def _remove_part(part: Path) -> None:
    """Remove a copy that wasn't finished, and the journal SQLite may have left beside it."""
    for left in (part, part.with_name(part.name + "-journal")):
        with contextlib.suppress(OSError):
            left.unlink()


def _keep_copy(
    db: sqlite3.Connection, path: Path, version: int, free_space: Callable[[Path], int | None]
) -> Path:
    """Copies the store, schema ``version``, beside it before it is brought up to date, so it
    can be given back to the version that used it: one consistent copy through SQLite's backup,
    with what the WAL holds, as a file of its own. It is written under a passing name and then
    put in place, so one that fails leaves no half file and no earlier copy replaced. Where it
    can't be made (no room for it: the store and its WAL, at most), ``NotCopied``."""
    copy = copy_name(path, version)
    part = copy.with_name(f"{copy.name}.{os.getpid()}.part")
    started = time.monotonic()
    try:
        need = sum(
            p.stat().st_size for p in (path, path.with_name(path.name + "-wal")) if p.exists()
        )
        free = free_space(path.parent)  # None, not known: tried, and SQLite says if it runs out
        if free is not None and free < need:
            raise OSError(errno.ENOSPC, f"{need} bytes needed for the copy, {free} free")
        out = sqlite3.connect(part)
        try:
            db.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")  # one file, without a WAL beside it
        finally:
            out.close()
        os.replace(part, copy)
    except (OSError, sqlite3.Error) as e:
        _remove_part(part)
        event(
            log,
            "store_not_copied",
            logging.WARNING,
            from_version=version,
            copy=str(copy),
            error=str(e),
        )
        raise NotCopied(path, version, e) from e
    except BaseException:  # a stop (Quit, kill): its half copy goes with it
        _remove_part(part)
        raise
    event(
        log,
        "store_copied",
        from_version=version,
        copy=str(copy),
        bytes=copy.stat().st_size,
        ms=round((time.monotonic() - started) * 1000),
    )
    return copy


def _open(
    path: Path, free_space: Callable[[Path], int | None]
) -> tuple[sqlite3.Connection, tuple[int, int]]:
    """The store's connection, brought up to date, and since which rows its rows carry the kind
    their sender said (``_kinds_said_from``): a folder it can't use, or an upgrade that
    fails, is said in a plain sentence (``home.FolderUnusable``, ``UpgradeFailed``) and the
    store is left as it was; one a newer version wrote is refused (``NewerData``). An older
    store is copied as it is before anything in it changes (``_keep_copy``); without the copy
    it isn't brought up to date (``NotCopied``)."""
    from wavescribe.home import FolderUnusable

    db: sqlite3.Connection | None = None
    version = 0
    try:
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")  # durable enough; much less disk I/O
        db.execute("PRAGMA foreign_keys = ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            by = _written_by(db)
            db.close()
            raise NewerData(path, by)
        _remove_left_parts(path)
        if 0 < version < SCHEMA_VERSION:
            try:
                _keep_copy(db, path, version, free_space)
            except NotCopied:
                db.close()
                raise
        # New tables, triggers and indexes (IF NOT EXISTS): a no-op once there, harmless to the
        # version that used the store before, which doesn't read them.
        db.executescript(_SCHEMA)
        if version < SCHEMA_VERSION:
            _upgrade(db, version)
        said_from = _kinds_said_from(db)  # first: it reads who opened the store last
        _note_written_by(db)
        return db, said_from
    except sqlite3.Error as e:
        if db is not None:
            with contextlib.suppress(sqlite3.Error):
                db.close()
        if isinstance(e, sqlite3.OperationalError) and (
            disk_full(e)
            or disk_gone(e)
            or not os.access(path.parent, os.W_OK)
            or "readonly" in str(e)
            or "unable to open" in str(e)
        ):
            raise FolderUnusable(path.parent, e) from e
        if not isinstance(e, sqlite3.OperationalError) and (
            "not a database" in str(e) or "malformed" in str(e)
        ):
            raise StoreDamaged(path) from e
        if 0 < version < SCHEMA_VERSION:
            raise UpgradeFailed(path, version, e) from e
        raise


def _note_written_by(db: sqlite3.Connection) -> None:
    """Note this version as the last to open the store, so an older one can say which to use.
    On a full disk it isn't noted: the store still opens, and the first write says so."""
    if _written_by(db) == __version__:
        return
    try:
        db.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('written_by', ?)", (__version__,)
        )
    except sqlite3.OperationalError as e:
        if not disk_full(e):
            raise


def _kinds_said_from(db: sqlite3.Connection) -> tuple[int, int]:
    """Since which rows each row kept here carries the kind its sender said
    (``Exports.kinds_said_from``): the highest line and alert ids at the last start of a
    version that keeps it so after one that doesn't, noted in the meta, a marker and never a
    change to any row. Ids, not times: a line from another machine is kept with its sender's
    time, which may run ahead of ours, and this machine's clock may have been wrong at that
    start; an id only grows as rows are added. One given again after the newest rows were
    deleted is at or under the marker, so it reads as kept before: the stricter.

    Each version that keeps it so notes itself beside it (``kinds_said_by``); the last version
    to open the store (``written_by``, read before this one is noted) being another means an
    older one may have written since, so it moves to now. On a full disk it isn't noted, and
    now is taken: what is there already is older. A start an earlier version of this one noted
    as a time (``kinds_said_from``) is read once as the rows kept by then (``_ids_by``); beside
    ids a version like this one noted before it, the later of the two, each, so the stricter."""
    now = _highest(db)
    rows = db.execute(
        "SELECT key, value FROM meta WHERE key IN"
        " ('kinds_said_from', 'kinds_said_lines', 'kinds_said_alerts', 'kinds_said_by')"
    ).fetchall()
    meta = {str(k): str(v) for k, v in rows}
    lines, alerts = meta.get("kinds_said_lines"), meta.get("kinds_said_alerts")
    at, by = meta.get("kinds_said_from"), meta.get("kinds_said_by")
    if by != _written_by(db):
        said = now
    elif lines is not None and alerts is not None:
        said = (int(lines), int(alerts))
        if at is None and by == __version__:
            return said
        if at is not None:  # a version that notes a time opened it since: the later of both
            by_then = _ids_by(db, float(at))
            said = (max(said[0], by_then[0]), max(said[1], by_then[1]))
    elif at is not None:
        said = _ids_by(db, float(at))
    else:
        said = now
    try:
        db.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            [
                ("kinds_said_lines", str(said[0])),
                ("kinds_said_alerts", str(said[1])),
                ("kinds_said_by", __version__),
            ],
        )
        db.execute("DELETE FROM meta WHERE key = 'kinds_said_from'")
    except sqlite3.OperationalError as e:
        if not disk_full(e):
            raise
        return now
    return said


def _highest(db: sqlite3.Connection) -> tuple[int, int]:
    """The highest line and alert ids kept now (0 for none)."""
    row = db.execute(
        "SELECT (SELECT COALESCE(MAX(id), 0) FROM segments),"
        " (SELECT COALESCE(MAX(id), 0) FROM alerts)"
    ).fetchone()
    return int(row[0]), int(row[1])


def _ids_by(db: sqlite3.Connection, at: float) -> tuple[int, int]:
    """The highest line and alert ids kept by ``at``, a start an earlier version noted as a
    time. A line's time may be its sender's, up to ``SENDER_AHEAD_S`` ahead, so a line up to
    that far after counts as kept by then; an alert's is this machine's own. In doubt a row
    reads as kept before, which reads it the stricter."""
    row = db.execute(
        "SELECT (SELECT COALESCE(MAX(id), 0) FROM segments WHERE t_start <= ?),"
        " (SELECT COALESCE(MAX(id), 0) FROM alerts WHERE first_at <= ?)",
        (at + SENDER_AHEAD_S, at),
    ).fetchone()
    return int(row[0]), int(row[1])


class StoreDamaged(RuntimeError):
    """A store file SQLite can't read as a database: damaged. Left as it is."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(
            f"The data in {path} can't be read: the file is damaged. Nothing in it was changed. "
            "Start with another home (--home), or move that file elsewhere to start afresh here."
        )


class UpgradeFailed(RuntimeError):
    """A store that couldn't be brought up to date for this version, for a reason other than
    its folder: the upgrade was undone, so the version that used it before still opens it."""

    def __init__(self, path: Path, version: int, cause: BaseException) -> None:
        self.path, self.version = path, version
        super().__init__(
            f"The data in {path} couldn't be brought up to date for this version. Nothing in "
            "it was changed, so the version that used it before still opens it. Start again; "
            "if it says this again, start with another home (--home) and keep this folder as "
            "it is."
        )


def _written_by(db: sqlite3.Connection) -> str | None:
    """The version of Wavescribe that last opened this store, or None (one from before it was
    noted)."""
    try:
        row = db.execute("SELECT value FROM meta WHERE key = 'written_by'").fetchone()
    except sqlite3.DatabaseError:
        return None
    return str(row[0]) if row and row[0] else None
