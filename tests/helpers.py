# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import random
import shutil
import socket
import subprocess
from pathlib import Path

import numpy as np
import pytest

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def free_port() -> int:
    """A port no one listens on now, as the system hands one out: never a fixed number, which
    another program or another test run on the same machine may hold."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def free_block(n: int = 10) -> int:
    """The first of ``n`` ports in a row that no one listens on now, picked at random below the
    ports the system hands out for connections (from 32768 on Linux, 49152 on macOS): never a
    fixed range, which another program or another test run on the same machine may hold."""
    for _ in range(200):
        start = random.randrange(20_000, 30_000 - n)
        if all(_bindable(p) for p in range(start, start + n)):
            return start
    raise RuntimeError(f"no {n} free ports in a row between 20000 and 30000")


def _bindable(port: int) -> bool:
    for addr in ("0.0.0.0", "127.0.0.1"):
        with socket.socket() as s:
            try:
                s.bind((addr, port))
            except OSError:
                return False
    return True


def make_tone(path: Path, seconds: float, *, rate: int = 44_100, channels: int = 2) -> Path:
    """A synthetic test signal (sine tone) rendered by ffmpeg; never real broadcast audio."""
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate={rate}:duration={seconds}",
            "-ac",
            str(channels),
            str(path),
        ],
        check=True,
    )
    return path


def say_to_pcm(path: Path, text: str, voice: str | None = None) -> np.ndarray:
    """Synthetic speech from macOS `say`, as 16 kHz mono float32. Only for local tests."""
    aiff = path.with_suffix(".aiff")
    cmd = ["say", "-o", str(aiff)] + (["-v", voice] if voice else []) + [text]
    subprocess.run(cmd, check=True)
    raw = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(aiff),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


requires_say = pytest.mark.skipif(shutil.which("say") is None, reason="needs macOS `say`")
