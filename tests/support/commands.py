# SPDX-License-Identifier: Apache-2.0
"""Commands for the tests: the program's main run in a home, and a home held as a running serve
holds it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from wavescribe import home
from wavescribe.cli import main


def run(capsys, h: Path, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(h), *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


@contextmanager
def held(h: Path, monkeypatch, **lock: object) -> Iterator[None]:
    """``h`` held as a serve holds its home, its lock file saying ``lock`` (url, command)."""
    h.mkdir(exist_ok=True)
    monkeypatch.chdir(h)
    taken = home.hold(str(lock.pop("command", "serve")))
    taken.note(**lock)
    try:
        yield
    finally:
        taken.release()
