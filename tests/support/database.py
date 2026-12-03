# SPDX-License-Identifier: Apache-2.0
"""The store's file from outside the store: rows written by hand, as an older version, an
archive or another program left them (``by_hand``), and the store's own writing connection
wrapped as SQLite opens it, so a test can put a full or unplugged disk under it (``writers``),
with the free space that disk says it has (``Space``)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE")


@contextmanager
def by_hand(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection of the test's own to the store's file at ``path``, in one transaction that
    is kept as the block ends (or undone if it raises), as the store's would be."""
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    finally:
        db.close()


class Writing:
    """A store's writing connection, as SQLite opened it (``db``), with what a test puts under
    it: ``full`` and ``unplugged`` (every write fails as SQLite's does on a full disk, or once
    its disk is gone) and ``before_commit`` (run on ``db`` inside each write, just before it is
    committed). ``path`` is the file it opened."""

    def __init__(self, db: sqlite3.Connection, path: Path, *, full: bool = False) -> None:
        object.__setattr__(self, "db", db)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "full", full)
        object.__setattr__(self, "unplugged", False)
        object.__setattr__(self, "before_commit", None)

    db: sqlite3.Connection
    path: Path
    full: bool
    unplugged: bool
    before_commit: Callable[[sqlite3.Connection], object] | None

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        verb = sql.split(None, 1)[0].upper()
        if self.full and verb in WRITES:
            raise sqlite3.OperationalError("database or disk is full")
        if self.unplugged and verb in WRITES:
            raise sqlite3.OperationalError("disk I/O error")
        if verb == "COMMIT" and self.before_commit is not None:
            self.before_commit(self.db)
        return self.db.execute(sql, *args)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.db, name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("full", "unplugged", "before_commit"):
            object.__setattr__(self, name, value)
        else:
            setattr(self.db, name, value)


class Space:
    """What the disk under a store says it has free, given to the store as it reads it
    (``Store(path, free_space=Space())``): room, until a test sets ``free``."""

    def __init__(self, free: int = 10 * 1024**3) -> None:
        self.free = free

    def __call__(self, _folder: Path) -> int | None:
        return self.free


@contextmanager
def writers(*, full: bool = False) -> Iterator[list[Writing]]:
    """The writing connection of each store opened in the block, in the order they open, on a
    full disk from the start if ``full``. A store's searches read through a read-only
    connection of their own, which is left as it is."""
    real = sqlite3.connect
    opened: list[Writing] = []

    def connect(*args: Any, **kwargs: Any) -> Any:
        db = real(*args, **kwargs)
        if kwargs.get("uri") or kwargs.get("check_same_thread", True):
            return db  # the store's reader, or a connection of a test's own
        opened.append(Writing(db, Path(args[0]), full=full))
        return opened[-1]

    with mock.patch("sqlite3.connect", connect):
        yield opened


def writing(opened: list[Writing], path: Path) -> Writing:
    """The writing connection of the store at ``path``, among those ``writers`` saw open."""
    [found] = [w for w in opened if w.path == path]
    return found
