# SPDX-License-Identifier: Apache-2.0
"""A program run for what it writes on a pipe, started, read and stopped in one place
(scripts/one_home.toml): a receiver's ``rtl_sdr`` and ``rtl_power``, and a sound input's capture
program (``platform.capture``). What restarts one is its caller's: each run is a ``Program``."""

from __future__ import annotations

import os
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from typing import IO, Any

from wavescribe import platform


class Program:
    """A program started for what it writes, the one way each is run: a receiver's (``rtl_sdr``,
    ``rtl_power``) and a sound input's capture program. ``own`` is given the process as it
    starts (``radio.holders.own``: a receiver's, while it runs, is this process's own). Its
    stdout is read with ``read``. Its stderr is read on a thread as it comes, so a full pipe
    can't stall it: each line, stripped, goes to ``on_line`` and into ``said`` (the last
    ``keep`` lines; None: all of them; 0: none, ``on_line`` keeps what it wants), on a thread
    named ``name`` (the program's name unless said: a receiver's says its id). Closing it, as
    a ``with`` block ends, kills it if it still runs, reaps it and waits for the last of what
    it said. OSError if it can't be started."""

    def __init__(
        self,
        command: list[str],
        on_line: Callable[[str], None] | None = None,
        *,
        keep: int | None = None,
        own: Callable[[subprocess.Popen[Any]], subprocess.Popen[Any]] | None = None,
        name: str | None = None,
    ) -> None:
        proc = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        self.proc: subprocess.Popen[bytes] = own(proc) if own is not None else proc
        assert self.proc.stdout is not None and self.proc.stderr is not None
        self._pipe = platform.PipeReader(self.proc.stdout.fileno())
        self.said: deque[str] = deque(maxlen=keep)
        self._on_line = on_line
        self._reader = threading.Thread(
            target=self._read_stderr,
            args=(self.proc.stderr,),
            daemon=True,
            name=name or f"{os.path.basename(command[0])}-stderr",
        )
        self._reader.start()

    def _read_stderr(self, stream: IO[bytes]) -> None:
        with stream:
            for raw in stream:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.said.append(line)
                    if self._on_line is not None:
                        self._on_line(line)

    @property
    def text(self) -> str:
        """What it said on stderr (as ``said`` keeps it), one line after another."""
        return "\n".join(self.said)

    def read(self, timeout_s: float) -> bytes | None:
        """What it has written to stdout since, as much as is there (up to 1 MiB), waiting up
        to ``timeout_s`` for some: b"" once it has ended, None if nothing came in time."""
        return self._pipe.read(timeout_s)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        assert self.proc.stdout is not None
        self.proc.stdout.close()
        self._reader.join(2)  # the last of what it said

    def __enter__(self) -> Program:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
