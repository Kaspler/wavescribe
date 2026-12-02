# SPDX-License-Identifier: Apache-2.0
"""Files written whole: the one way Wavescribe replaces a file it keeps (``write_atomic``)."""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path


def write_atomic(path: Path, data: str | bytes, *, mode: int = 0o600) -> None:
    """Write ``data`` (text as UTF-8) to ``path`` whole: whoever reads it finds the old file, the
    new one or none, never half of one, and a failure or a crash leaves ``path`` as it was.

    The data goes to a new file beside ``path``, under a name of its own (two writers never
    share one), made where no file or link stood (a link put there is never written through),
    with ``mode`` whatever the umask. It is flushed to the disk and then moved over ``path``.
    The folder is made when it is missing. On any failure the new file is removed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
