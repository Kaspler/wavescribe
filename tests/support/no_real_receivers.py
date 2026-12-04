# SPDX-License-Identifier: Apache-2.0
"""No test runs a real receiver tool (rtl_test, rtl_sdr, rtl_power, rtl_eeprom…): the machine the
tests run on may have receivers in use. Only stand-ins do, scripts a test writes under the
temporary folders or ships in tests/. A real one, wherever it is installed, is as if it weren't:
``shutil.which`` doesn't find it, and starting it fails as a missing program does, which is what
a machine without the tools (CI's) does anyway. ``conftest.py`` puts this in place for every
test; ``guard`` does it."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

TESTS = Path(__file__).resolve().parents[1]
# Where stand-ins live: what a test writes (pytest's temporary folders) and what tests/ ships.
STAND_IN_ROOTS: list[str] = [os.path.realpath(tempfile.gettempdir()), str(TESTS)]
REFUSED = "a receiver tool outside the tests' stand-ins is never run in a test"

_which = shutil.which
_popen = subprocess.Popen


def receiver_tool(name: str) -> bool:
    return os.path.basename(name).startswith("rtl_")


def stand_in(path: str) -> bool:
    """Whether ``path`` is a stand-in: under one of ``STAND_IN_ROOTS``."""
    real = os.path.realpath(path)
    return any(real == root or real.startswith(root + os.sep) for root in STAND_IN_ROOTS)


def which(cmd: Any, mode: int = os.F_OK | os.X_OK, path: Any = None) -> str | None:
    found = _which(cmd, mode, path)
    if found is not None and receiver_tool(str(cmd)) and not stand_in(found):
        return None
    return found


class Popen(_popen):  # type: ignore[type-arg,misc]  # the real Popen, kept before the patch
    """``subprocess.Popen``, refusing a real receiver tool as a missing program."""

    def __init__(self, args: Any, *rest: Any, **kw: Any) -> None:
        first = args if isinstance(args, str | bytes | os.PathLike) else _first(args)
        exe = os.fsdecode(first) if first is not None else ""
        if receiver_tool(exe):
            env = kw.get("env") or os.environ
            found = exe if os.sep in exe else _which(exe, path=env.get("PATH"))
            if found is not None and not stand_in(found):
                raise FileNotFoundError(2, REFUSED, exe)
        super().__init__(args, *rest, **kw)


def _first(args: Sequence[Any]) -> Any:
    return args[0] if len(args) else None


def guard(monkeypatch: pytest.MonkeyPatch, basetemp: Path) -> None:
    """For one test: real receiver tools can't be found or started (see the module)."""
    root = os.path.realpath(basetemp)
    if root not in STAND_IN_ROOTS:
        STAND_IN_ROOTS.append(root)
    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(subprocess, "Popen", Popen)
