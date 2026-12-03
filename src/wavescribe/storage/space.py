# SPDX-License-Identifier: Apache-2.0
"""The disk under the store: its free space, and whether an error says it is full, or can't be
reached."""

from __future__ import annotations

import errno
import shutil
import sqlite3
from pathlib import Path


def free_bytes(folder: Path) -> int | None:
    """The free space on ``folder``'s disk, or None when it can't be read."""
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def disk_full(e: BaseException) -> bool:
    """Whether ``e`` says the disk is full: SQLite's own code, or the system's."""
    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return True
    if isinstance(e, sqlite3.OperationalError):
        code = getattr(e, "sqlite_errorcode", None)
        return code == sqlite3.SQLITE_FULL or "database or disk is full" in str(e)
    return False


def disk_gone(e: BaseException) -> bool:
    """Whether ``e`` says the disk can't be reached: SQLite's I/O error, or the system's."""
    if isinstance(e, OSError) and e.errno in (errno.EIO, errno.ENXIO, errno.ENODEV):
        return True
    if isinstance(e, sqlite3.OperationalError):
        code = getattr(e, "sqlite_errorcode", None)
        return (code is not None and code & 0xFF == sqlite3.SQLITE_IOERR) or (
            "disk i/o error" in str(e).lower()
        )
    return False
