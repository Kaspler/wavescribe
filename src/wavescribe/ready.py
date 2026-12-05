# SPDX-License-Identifier: Apache-2.0
"""What a program that starts ``wavescribe serve`` reads to find it, and how it follows it.

**The ready file** (``serve --ready-file PATH``, by default ``data/serve.json`` in the home) is
written once the page's socket listens, before the models may have loaded, and removed when
``serve`` stops. It is written whole or not at all (a temporary file, then a rename), readable
by its owner only, and holds ``fields``: the address, the process and the home. ``GET
/api/hello`` gives the same with how things stand now.

**The parent** (``serve --parent-pid PID``): when that process ends, ``serve`` stops as it
does on SIGTERM, and exits 0. On macOS the system says when it ends (kqueue's ``NOTE_EXIT``);
elsewhere it is looked for once a second.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from wavescribe import __version__, platform
from wavescribe.events import iso
from wavescribe.files import write_atomic
from wavescribe.web.ports import loopback_url

log = logging.getLogger(__name__)

POLL_S = 1.0  # where the system can't say when a process ends: how often to look
# Set in the background service's environment (service.py): no screen to ask the person on.
SERVICE_ENV = "WAVESCRIBE_SERVICE"


def fields(
    *, host: str, port: int, started: float, home: Path, pid: int | None = None
) -> dict[str, Any]:
    """The ready file's fields, in its order: ``url`` is this machine's loopback address, also
    under ``--lan``."""
    return {
        "app": "wavescribe",
        "version": __version__,
        "pid": os.getpid() if pid is None else pid,
        "host": host,
        "port": port,
        "url": loopback_url(host, port),
        "home": str(Path(home).resolve()),
        "started": iso(started),
    }


def mac_app() -> bool:
    """Whether the Mac app started this server: it sets ``WAVESCRIBE_APP=1``, and its menu,
    not ``--lan``, is where the page sends people to let other devices read along."""
    return os.environ.get("WAVESCRIBE_APP") == "1"


def background_service() -> bool:
    """Whether this server runs as the background service (``wavescribe service``), which sets
    ``SERVICE_ENV``: started by the system at login, with no window of its own, so the Mac's
    questions (the microphone's) can't be shown where it runs."""
    return os.environ.get(SERVICE_ENV) == "1"


def tool_missing(tool: str, package: str = "librtlsdr") -> str:
    """The words for a tool (``rtl_sdr``, ``rtl_power``, ``ffmpeg``, from Homebrew's
    ``package``) that can't be found: install it, or, in the Mac app, which carries its own,
    reinstall the app."""
    if mac_app():
        kind = "receiver tools" if package == "librtlsdr" else "tools"
        return (
            f"{tool} couldn't be found among the app's own {kind}: reinstall "
            "Wavescribe, and report it if it happens again"
        )
    return f"{tool} isn't installed (brew install {package})"


def write(path: Path, data: dict[str, Any]) -> None:
    """Writes ``data`` to ``path`` whole: a temporary file beside it, mode 0600, then renamed
    over it, so a reader finds the old file, the new one or none, never half of one."""
    write_atomic(path, json.dumps(data, ensure_ascii=False) + "\n")


def remove(path: Path, pid: int | None = None) -> None:
    """Removes the ready file when it is still this process's (``pid``): another ``serve``
    given the same path since has its own there."""
    pid = os.getpid() if pid is None else pid
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and data.get("pid") == pid:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


# -- the parent ------------------------------------------------------------------------------


def watch_parent(
    pid: int, on_exit: Callable[[], None], *, poll_s: float = POLL_S
) -> threading.Thread:
    """Calls ``on_exit`` once, from a thread of its own, when process ``pid`` ends (at once
    when it has ended already)."""

    def run() -> None:
        try:
            platform.wait_exit(pid, poll_s)
        except OSError:
            log.exception("watching process %s: looking once a second instead", pid)
            platform.wait_exit(pid, poll_s, told=False)
        on_exit()

    thread = threading.Thread(target=run, daemon=True, name=f"parent-{pid}")
    thread.start()
    return thread
