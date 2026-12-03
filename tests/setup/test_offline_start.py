# SPDX-License-Identifier: Apache-2.0
"""Serve needs no name service: with no internet, or a name server set but out of reach, its
page opens and answers at once, never after a lookup's wait; on the LAN too, where this
machine's addresses come from a lookup of its own name."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

from tests.helpers import free_port
from tests.support.serve import ready_file, serve_env
from tests.support.wait import wait_for

ROOT = Path(__file__).resolve().parents[2]

# The program as a person runs it, in a process whose every lookup waits (tests/support/resolver).
BOOT = (
    "import runpy, sys\n"
    "from pathlib import Path\n"
    "from tests.support import resolver\n"
    "resolver.install(Path(sys.argv.pop(1)))\n"
    "sys.argv[0] = 'wavescribe'\n"
    "runpy.run_module('wavescribe', run_name='__main__')\n"
)


def start(tmp_path: Path, *extra: str) -> tuple[subprocess.Popen, int]:
    """Serve, started with every lookup hanging, and its port once it says it listens."""
    ready, log = tmp_path / "ready.json", tmp_path / "serve.log"
    p = subprocess.Popen(
        [
            sys.executable,
            "-c",
            BOOT,
            str(tmp_path / "lookups.txt"),
            "serve",
            "--home",
            str(tmp_path / "h"),
            "--port",
            f"auto:{free_port()}",
            "--ready-file",
            str(ready),
            *extra,
        ],
        cwd=ROOT,
        stdout=log.open("w"),
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )
    try:
        return p, int(ready_file(ready, p, log)["port"])
    except BaseException:
        stop(p)
        raise


def stop(p: subprocess.Popen) -> None:
    p.terminate()
    try:
        p.wait(30)
    except subprocess.TimeoutExpired:  # held in a lookup that never answers
        p.kill()
        p.wait(30)


def get(port: int, route: str) -> bytes:
    """``route`` of the page, which must answer within a few seconds."""
    ask = urllib.request.Request(f"http://127.0.0.1:{port}/{route}", headers={"X-Wavescribe": "1"})
    with urllib.request.urlopen(ask, timeout=5) as r:
        assert r.status == 200, route
        return r.read()


def test_serve_starts_and_answers_while_every_name_lookup_hangs(tmp_path: Path) -> None:
    p, port = start(tmp_path)
    try:
        for route in ("", "api/hello", "api/state"):
            get(port, route)
        asked = tmp_path / "lookups.txt"
        assert not asked.exists(), asked.read_text()  # not one lookup was made
    finally:
        stop(p)


def test_serve_on_the_lan_starts_and_answers_while_its_own_name_cant_be_looked_up(
    tmp_path: Path,
) -> None:
    """Under ``--lan`` this machine's addresses come from a lookup of its name, which here never
    answers: the stations start all the same, the start says the LAN name it has, and no
    request waits for the lookup, the node's own address in links included."""
    p, port = start(tmp_path, "--lan")
    try:
        for route in ("", "api/hello", "api/state", "feed/v1/node"):
            get(port, route)
        wait_for(lambda: json.loads(get(port, "api/hello"))["ready"], 30, "the stations' start")
        log = tmp_path / "serve.log"

        def said() -> str:  # what serve printed, once it has said who may open the page
            text = log.read_text()
            return text if "Access:" in text else ""

        text = wait_for(said, 30, "the start's last lines")
        assert f".local:{port}/" in text, text  # the LAN name, which needs no lookup
    finally:
        stop(p)
