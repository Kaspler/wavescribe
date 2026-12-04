# SPDX-License-Identifier: Apache-2.0
"""No test reaches a real receiver tool: one installed outside the stand-ins' folders can't be
found or started, and listing the dongles or reading a tuner then does nothing, as on a machine
without the tools."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tests.support import no_real_receivers
from wavescribe.radio import scan
from wavescribe.sources import sdr

TOOLS = ("rtl_test", "rtl_sdr", "rtl_power", "rtl_eeprom")


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The receiver tools in a folder taken for a real install (outside the stand-ins'
    folders), first on the PATH; each writes to the file returned if it ever runs."""
    bin_dir, ran = tmp_path / "installed", tmp_path / "ran.txt"
    bin_dir.mkdir()
    for name in TOOLS:
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\necho "{name} $*" >> "{ran}"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    real = os.path.realpath(bin_dir)
    roots = [r for r in no_real_receivers.STAND_IN_ROOTS if not real.startswith(r + os.sep)]
    monkeypatch.setattr(no_real_receivers, "STAND_IN_ROOTS", roots)
    return ran


def test_a_real_receiver_tool_is_never_found_nor_run(installed: Path) -> None:
    assert [shutil.which(n) for n in TOOLS] == [None] * len(TOOLS)
    with pytest.raises(FileNotFoundError):
        subprocess.run(["rtl_test", "-t"], check=False)
    with pytest.raises(FileNotFoundError):
        subprocess.run([str(installed.parent / "installed" / "rtl_sdr")], check=False)
    assert sdr.list_dongles() == []
    assert scan.read_tuner("00001234") == sdr.reach("00001234")  # not known, nothing opened
    assert not installed.exists()
    assert subprocess.run(["true"], check=False).returncode == 0  # anything else runs


def test_this_machines_own_receiver_tools_are_out_of_reach() -> None:
    """Whatever is installed here (Homebrew's rtl-sdr, say) is found by no test."""
    if not any(no_real_receivers._which(n) for n in TOOLS):
        pytest.skip("no receiver tool is installed on this machine")
    assert [shutil.which(n) for n in TOOLS] == [None] * len(TOOLS)
