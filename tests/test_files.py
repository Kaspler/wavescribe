# SPDX-License-Identifier: Apache-2.0
"""Files written whole (files.py)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from wavescribe.files import write_atomic


def test_a_file_written_whole_is_the_old_or_the_new_never_half_and_leaves_nothing_beside_it(
    tmp_path: Path, monkeypatch
) -> None:
    """``write_atomic``: the one way a kept file is replaced (ui.toml among them)."""
    path = tmp_path / "made" / "kept.json"  # its folder is made
    write_atomic(path, "première\n")
    assert path.read_text("utf-8") == "première\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600  # whatever the umask
    write_atomic(path, b"\x00bytes", mode=0o644)
    assert path.read_bytes() == b"\x00bytes" and stat.S_IMODE(path.stat().st_mode) == 0o644

    def fails(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", fails)  # the disk fills before it is moved in place
    with pytest.raises(OSError, match="No space"):
        write_atomic(path, "half")
    assert path.read_bytes() == b"\x00bytes"
    assert [p.name for p in path.parent.iterdir()] == ["kept.json"]  # the new one is gone
