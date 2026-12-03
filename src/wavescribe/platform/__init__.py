# SPDX-License-Identifier: Apache-2.0
"""What differs from one operating system to another, in one place. The rest of Wavescribe
calls these and doesn't ask which system it runs on (scripts/check_layers.py holds that).

The modules only some systems have (``resource``, ``fcntl``…) are imported here alone, and only
when they are used, so every other module imports anywhere; scripts/check_layers.py refuses
them elsewhere."""

from __future__ import annotations

import errno
import functools
import importlib.util
import os
import platform as python_platform
import queue
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

NAME = sys.platform  # "darwin", "linux", "win32"…
IS_MAC = NAME == "darwin"
IS_LINUX = NAME.startswith("linux")
MACHINE = "Mac" if IS_MAC else "computer"  # what the person's machine is called in a sentence
# A clock that is never set and keeps counting while the machine sleeps: on macOS
# CLOCK_MONOTONIC counts sleep (CLOCK_UPTIME_RAW, like mach_absolute_time, doesn't); on Linux
# CLOCK_BOOTTIME counts suspend. None elsewhere: time.monotonic is the nearest there is.
ELAPSED_CLOCK: int | None = (
    time.CLOCK_MONOTONIC if IS_MAC else getattr(time, "CLOCK_BOOTTIME", None)
)
FILE_LOCKS = importlib.util.find_spec("fcntl") is not None  # none on Windows
# Whether files and folders carry their owner's, group's and others' rights (POSIX), which
# Wavescribe keeps to the owner alone (home.PRIVATE); Windows has none of these.
OWNER_RIGHTS = os.name == "posix"
# Whether a socket with SO_REUSEADDR binds the wildcard address of a port beside another that
# listens on one address of it, as on macOS, the BSDs and Windows. Linux refuses that bind
# whoever listens, so no program takes the wildcard there while the page listens.
SHARES_PORTS = not IS_LINUX
OUTPUT_TIMEOUT_S = 2.0


def architecture() -> str:
    """The processor's instruction set as the system names it ("arm64", "x86_64"); "" unknown."""
    return python_platform.machine()


def processor() -> str:
    """The processor as the system describes it; "" where it doesn't."""
    return python_platform.processor()


def macos_version() -> str | None:
    """The macOS version ("27.0.1"); None on another system."""
    return python_platform.mac_ver()[0] or None


@functools.cache
def _which(name: str) -> str | None:
    # A launchd job's PATH may lack /usr/sbin, where sysctl, ioreg and netstat live.
    return shutil.which(name) or shutil.which(name, path="/usr/bin:/usr/sbin:/bin:/sbin")


def output(args: Sequence[str], timeout: float = OUTPUT_TIMEOUT_S) -> str | None:
    """What a system program printed, or None if it is missing, fails or hangs."""
    exe = _which(args[0])
    if exe is None:
        return None
    try:
        # An absolute path and close_fds=False let CPython 3.12 posix_spawn instead of fork:
        # 1.5 ms instead of 3.7 ms per command in a 6 GB process. Our fds aren't inheritable.
        done = subprocess.run(
            [exe, *args[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=False,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # sysctl exits non-zero if one name is unknown but still prints the others.
    return done.stdout or None


@dataclass(frozen=True)
class Usage:
    """What this process has used so far: CPU seconds (its own and the system's on its behalf)
    and the most memory it has held at once (its peak resident size), in bytes."""

    cpu_s: float
    peak_rss_bytes: int


def own_usage() -> Usage | None:
    """This process's ``Usage``; None where the system doesn't say (no ``resource``)."""
    try:
        import resource
    except ImportError:
        return None
    usage = resource.getrusage(resource.RUSAGE_SELF)
    # ru_maxrss is in bytes on macOS and in KiB on Linux.
    peak = usage.ru_maxrss if IS_MAC else usage.ru_maxrss * 1024
    return Usage(usage.ru_utime + usage.ru_stime, peak)


class PipeReader:
    """Reads what another program writes to a pipe as it comes, waiting at most a given time:
    the one way a running program's output is read. Where the system can wait on a pipe
    (``select``) it does; where it can't (Windows), a thread of its own reads ahead
    (``threaded``: which of the two, when said)."""

    def __init__(self, fd: int, size: int = 1 << 20, *, threaded: bool | None = None) -> None:
        self._fd, self._size = fd, size
        self._ahead: queue.Queue[bytes] | None = None
        if sys.platform == "win32" if threaded is None else threaded:
            self._ahead = queue.Queue()
            threading.Thread(target=self._read_ahead, daemon=True, name=f"pipe-{fd}").start()

    def _read_ahead(self) -> None:
        assert self._ahead is not None
        while True:
            try:
                data = os.read(self._fd, self._size)
            except OSError:  # closed under it: the end
                data = b""
            self._ahead.put(data)
            if not data:
                return

    def read(self, timeout_s: float | None) -> bytes | None:
        """What has come since, as much as is there (up to ``size``), waiting up to
        ``timeout_s`` for some (None: as long as it takes): b"" once the program has closed
        it, None if nothing came in time."""
        if self._ahead is None:
            ready, _, _ = select.select([self._fd], [], [], timeout_s)
            return os.read(self._fd, self._size) if ready else None
        try:
            data = self._ahead.get(timeout=timeout_s)
        except queue.Empty:
            return None
        if not data:
            self._ahead.put(data)  # the end, for every read after this one too
        return data


def readable(conn: socket.socket | int, timeout_s: float = 0) -> bool:
    """Whether reading the socket (or descriptor) ``conn`` would find something now, or at
    its end, waiting up to ``timeout_s`` for that."""
    ready, _, _ = select.select([conn], [], [], timeout_s)
    return bool(ready)


def unread(fd: int) -> bool:
    """Whether nobody reads ``fd`` any more: a pipe or socket whose reading end is closed (a
    write would fail with BrokenPipeError), or a descriptor that isn't open. False where the
    system can't tell (no ``poll``)."""
    try:
        poller = select.poll()
        poller.register(fd, select.POLLOUT)
        gone = select.POLLHUP | select.POLLERR | select.POLLNVAL
        return any(events & gone for _, events in poller.poll(0))
    except (OSError, ValueError, AttributeError):
        return False


def has_kqueue() -> bool:
    """Whether the system says when a process ends (kqueue: macOS and the BSDs)."""
    return hasattr(select, "kqueue") and hasattr(select, "KQ_NOTE_EXIT")


def _kqueue_event(pid: int) -> Any:
    return select.kevent(
        pid,
        filter=select.KQ_FILTER_PROC,  # type: ignore[attr-defined]
        flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,  # type: ignore[attr-defined]
        fflags=select.KQ_NOTE_EXIT,
    )  # type: ignore[attr-defined]


def process_alive(pid: int) -> bool:
    """Whether process ``pid`` runs. One that ended and wasn't reaped yet (a zombie) doesn't:
    kqueue refuses to watch it, and elsewhere /proc says so where there is one."""
    if has_kqueue():
        kq = select.kqueue()  # type: ignore[attr-defined]
        try:
            kq.control([_kqueue_event(pid)], 0)
        except OSError as e:
            return e.errno != errno.ESRCH
        finally:
            kq.close()
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # another user's: it exists
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return True
    return stat.rsplit(")", 1)[-1].split()[:1] != ["Z"]


def wait_exit(pid: int, poll_s: float, *, told: bool | None = None) -> None:
    """Returns once process ``pid`` has ended, at once if it has already. Where the system
    says when (``has_kqueue``; ``told``, when said), it waits for that; elsewhere it looks
    every ``poll_s``. OSError when the system refuses to say."""
    if has_kqueue() if told is None else told:
        kq = select.kqueue()  # type: ignore[attr-defined]
        try:
            try:
                kq.control([_kqueue_event(pid)], 0)
            except OSError as e:
                if e.errno != errno.ESRCH:
                    raise
                return  # gone already
            while not kq.control(None, 1, None):
                pass
        finally:
            kq.close()
        return
    while process_alive(pid):
        time.sleep(poll_s)


def _fcntl() -> ModuleType | None:
    try:
        import fcntl
    except ImportError:
        return None
    return fcntl


def lock(fd: int, *, shared: bool = False) -> bool | None:
    """Locks the open file ``fd`` for this process without waiting, for it alone or, ``shared``,
    beside other readers: True when it is taken, False when another process holds it, None
    where the system has no such locks (``FILE_LOCKS``: what would take one goes on without).
    The lock goes with the descriptor, however the process ends. Any other failure raises."""
    fcntl = _fcntl()
    if fcntl is None:
        return None
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            return False
        raise
    return True


def unlock(fd: int) -> None:
    """Lets go of the lock ``lock`` took on ``fd``."""
    fcntl = _fcntl()
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
