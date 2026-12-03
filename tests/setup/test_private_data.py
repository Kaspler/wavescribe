# SPDX-License-Identifier: Apache-2.0
"""What a serve keeps in its home is its owner's alone: the folders it makes are 0700, the
store (with its -wal and -shm), the logs and every file in data/ 0600; a home an earlier
Wavescribe wrote with wider rights is tightened when serve starts, once, and the log says so.
Read from the home of a real serve, as another account on the machine would find it."""

from __future__ import annotations

import json
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers import free_port
from tests.setup.test_ready import ready_file, serve_env
from wavescribe import platform

pytestmark = pytest.mark.skipif(not platform.OWNER_RIGHTS, reason="no owner rights here")


def start(home: Path, log: Path) -> subprocess.Popen:
    """serve in ``home``, with its store (its alerts off), on a free port, started as a shell
    usually starts a program: others may read what it makes unless it says otherwise (umask
    022)."""
    out = log.open("w")
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(home),
            "--port",
            str(free_port()),
            "--no-alerts",
        ],
        stdout=out,
        stderr=subprocess.STDOUT,
        env=serve_env(),
        umask=0o022,
    )


def stop(p: subprocess.Popen, log: Path) -> None:
    p.send_signal(signal.SIGTERM)
    assert p.wait(30) == 143, log.read_text()


def modes(folder: Path) -> dict[str, int]:
    """Each entry under ``folder`` (``folder`` itself as "."), by its path, and its rights; links
    left out."""
    found = {".": stat.S_IMODE(folder.lstat().st_mode)}
    for path in sorted(folder.rglob("*")):
        if not path.is_symlink():
            found[str(path.relative_to(folder))] = stat.S_IMODE(path.lstat().st_mode)
    return found


def tightened(home: Path) -> list[dict]:
    lines = (home / "data" / "logs" / "wavescribe.jsonl").read_text().splitlines()
    return [r for r in map(json.loads, lines) if r["msg"] == "data_tightened"]


def test_a_new_home_and_what_serve_keeps_in_it_are_its_owner_s_alone(tmp_path: Path) -> None:
    home, log = tmp_path / "h", tmp_path / "serve.log"
    p = start(home, log)
    try:
        ready_file(home / "data" / "serve.json", p, log)
        kept = modes(home / "data")
        assert {"wavescribe.db", "wavescribe.db-wal", "wavescribe.db-shm"} <= set(kept), kept
        assert {"logs", "logs/wavescribe.jsonl", "serve.json", "wavescribe.lock"} <= set(kept)
    finally:
        stop(p, log)
    assert stat.S_IMODE(home.stat().st_mode) == 0o700  # made by Wavescribe
    folders = {k for k in kept if (home / "data" / k).is_dir()}
    assert {k: m for k, m in kept.items() if k in folders and m != 0o700} == {}
    assert {k: m for k, m in kept.items() if k not in folders and m != 0o600} == {}
    assert tightened(home) == []  # nothing wider was there


def test_a_home_written_with_wider_rights_is_tightened_once_and_the_log_says_so(
    tmp_path: Path,
) -> None:
    """Folders and files others could read are made their owner's alone; a link isn't followed:
    what it points to, outside the home, keeps its rights."""
    home, log = tmp_path / "h", tmp_path / "serve.log"
    data = home / "data"
    (data / "audio" / "news").mkdir(parents=True)
    (data / "audio" / "news" / "clip.ogg").write_bytes(b"OggS")
    (data / "logs").mkdir()
    (data / "logs" / "wavescribe.jsonl").write_text("")
    (data / "notes.txt").write_text("kept by an earlier Wavescribe")
    outside = tmp_path / "outside.txt"
    outside.write_text("the person's own")
    (data / "outside").symlink_to(outside)
    for path in (data, data / "audio", data / "audio" / "news", data / "logs"):
        path.chmod(0o755)
    for path in (data / "audio" / "news" / "clip.ogg", data / "notes.txt", outside):
        path.chmod(0o644)
    (data / "logs" / "wavescribe.jsonl").chmod(0o664)
    p = start(home, log)
    try:
        ready_file(data / "serve.json", p, log)
    finally:
        stop(p, log)
    kept = modes(data)
    assert {k: m for k, m in kept.items() if (data / k).is_dir() and m != 0o700} == {}
    assert {k: m for k, m in kept.items() if not (data / k).is_dir() and m != 0o600} == {}
    assert stat.S_IMODE(outside.stat().st_mode) == 0o644
    [said] = tightened(home)
    assert (said["folders"], said["files"]) == (4, 3), said  # data, audio, news, logs
    p = start(home, log)  # once: a second start finds it done
    try:
        ready_file(data / "serve.json", p, log)
    finally:
        stop(p, log)
    assert len(tightened(home)) == 1
