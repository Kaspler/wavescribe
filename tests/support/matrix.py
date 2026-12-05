# SPDX-License-Identifier: Apache-2.0
"""Kept matrix rows: a matrix test's expected rows live in a text file beside it, one row per
line, so a change to a rule shows in a diff as the rows it changed. A plain run only reads them.

``WAVESCRIBE_REGEN_MATRIX=1`` writes what the code gives now in their place. It is used only in
a commit that changes nothing else, so each kept row that moves is seen, and agreed to, alone.
Lines starting with ``#`` are notes: kept as they are, never compared.

Rows chosen by hand (``chosen``) are never written, regenerating or not: each was picked, with
its reason in the notes beside it, so a regeneration can't bless a regression there; a row
that moves is changed by hand.
"""

from __future__ import annotations

import os
from pathlib import Path

REGEN = "WAVESCRIBE_REGEN_MATRIX"


def regenerating() -> bool:
    return os.environ.get(REGEN) == "1"


def kept(path: Path) -> list[str]:
    """The rows kept in ``path``, its notes left out."""
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    return [line for line in lines if line and not line.startswith("#")]


def notes(path: Path) -> list[str]:
    """The notes at the head of ``path``, as they are."""
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    return [line for line in lines if line.startswith("#")]


def changed(path: Path, got: list[str]) -> list[str]:
    """``got`` against the rows kept in ``path``: each kept row the code no longer gives
    (``-``), then each it gives that isn't kept (``+``). Regenerating, ``got`` is written
    there first, under the file's notes."""
    if regenerating():
        path.write_text("\n".join([*notes(path), *got]) + "\n", "utf-8")
    return chosen(path, got)


def chosen(path: Path, got: list[str]) -> list[str]:
    """``got`` against rows chosen by hand in ``path``, as ``changed`` says them; never
    written."""
    rows = kept(path)
    out = [f"- {r}" for r in rows if r not in got] + [f"+ {r}" for r in got if r not in rows]
    return out or ([] if rows == got else ["~ the same rows, in another order"])
