# SPDX-License-Identifier: Apache-2.0
"""A serve in a process of its own for the tests: its environment, its start, and the ready file it
writes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tests.helpers import free_port


def serve_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k != "WAVESCRIBE_HOME"}


def start_serve(
    tmp_path: Path, *extra: str, port: int | None = None
) -> tuple[subprocess.Popen, Path]:
    port = port or free_port()
    log = (tmp_path / "serve.log").open("w")
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(tmp_path / "h"),
            "--port",
            str(port),
            "--no-store",
            "--no-alerts",
            *extra,
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )
    return p, tmp_path / "serve.log"


def ready_file(path: Path, p: subprocess.Popen, log: Path, timeout: float = 60) -> dict[str, Any]:
    """The ready file serve writes once it listens, read; the test fails with serve's log if
    serve ends first or the file isn't there in time."""
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert p.poll() is None, log.read_text()
        assert time.monotonic() < deadline, log.read_text()
        time.sleep(0.05)
    return json.loads(path.read_text())
