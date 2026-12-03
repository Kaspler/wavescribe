# SPDX-License-Identifier: Apache-2.0
"""The home: the folder that holds a Wavescribe's settings (``config/``) and what it keeps
(``data/``, and ``models/`` for the models that aren't in the Hugging Face cache).

Every command runs in a home: ``--home DIR``, else ``$WAVESCRIBE_HOME``, else the folder it was
started in. ``cli.main`` settles it once (``enter``), before anything reads or writes a file:
the paths given on the command line are already absolute (``given_path``, the type of every
option that takes one), the paths in the environment are made absolute against the folder the
command was started in, the home is made when it is missing, and the process changes into it.
From then on every relative path (``config/stations.toml``, ``data/wavescribe.db``) is the
home's, and ``WAVESCRIBE_HOME`` names it for the programs Wavescribe starts.

What the process makes from then on is its owner's alone (``PRIVATE``, as the umask): each
folder 0700 and each file 0600, the home itself when it is made, the store with its -wal and
-shm, the logs, and what the programs it starts write (the recordings). As serve or listen
starts, ``keep_private`` tightens what in ``data/`` others could still read: what an earlier
Wavescribe wrote with wider rights, or what was put there since.

The examples that come with Wavescribe (``example``) are read from the home's ``config/`` first,
then from the package's copy: ``wavescribe/examples/`` in an installed package, ``config/`` in a
Wavescribe folder.

The commands that run stations hold the home's lock (``hold``), ``data/wavescribe.lock``, while
they run: an exclusive ``flock`` that the system lets go of when the process ends, however it
ends, so a crash leaves nothing to clean up. The file says, as JSON, which process holds it,
the home, and the page's address once there is one. A second such command on the same home
stops at once (``HomeInUse``).
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import shutil
import stat
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from wavescribe import platform
from wavescribe.units import MIB

ENV = "WAVESCRIBE_HOME"
PRIVATE = 0o077  # the rights of anyone but the owner: what Wavescribe makes gives them none
# What a home holds, relative to it: every command runs in its home (``enter``), so a
# path made from these is the home's.
CONFIG_DIR = Path("config")
DATA_DIR = Path("data")
LOG_DIR = DATA_DIR / "logs"
SETTINGS_PATH = CONFIG_DIR / "ui.toml"  # the page's settings
READY_PATH = DATA_DIR / "serve.json"  # serve's ready file, unless --ready-file says
LOCK_PATH = DATA_DIR / "wavescribe.lock"
EXAMPLES = "examples"  # the package's folder of examples, in an installed package
# Paths in the environment that Wavescribe, or a library it runs, reads: Wavescribe's model
# folder, the Hugging Face cache, certificate files, Python's temporary folder.
PATH_VARS = (
    "WAVESCRIBE_MODELS_DIR",
    "HF_HOME",
    "HF_HUB_CACHE",
    "HUGGINGFACE_HUB_CACHE",
    "HF_ASSETS_CACHE",
    "HUGGINGFACE_ASSETS_CACHE",
    "HF_XET_CACHE",
    "HF_TOKEN_PATH",
    "XDG_CACHE_HOME",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "TMPDIR",
)


class HomeError(ValueError):
    """The home can't be made or entered."""


@dataclass(frozen=True)
class Home:
    path: Path  # absolute and resolved
    source: str  # "flag" (--home), "env" (WAVESCRIBE_HOME) or "folder" (where it was started)

    @property
    def named(self) -> bool:
        """Whether --home or WAVESCRIBE_HOME named it, rather than the folder it started in."""
        return self.source != "folder"


_current: Home | None = None


def given_path(text: str) -> Path:
    """The type of every command-line option that takes a path: absolute against the folder
    the command was started in, since options are read before the change into the home. ``~``
    is the user's home folder. (A default is not passed through it unless it is a string.)"""
    return Path(os.path.abspath(os.path.expanduser(text)))


def choose(flag: Path | None, environ: MutableMapping[str, str], cwd: Path) -> Home:
    """``--home``, else ``$WAVESCRIBE_HOME`` (relative to ``cwd``), else ``cwd``; not yet
    resolved, as the folder may not exist."""
    if flag is not None:
        return Home(cwd / Path(flag).expanduser(), "flag")
    if environ.get(ENV):
        return Home(cwd / Path(environ[ENV]).expanduser(), "env")
    return Home(cwd, "folder")


def absolute_environment(environ: MutableMapping[str, str], cwd: Path) -> list[str]:
    """Makes the relative paths in ``PATH_VARS`` absolute against ``cwd``; one that starts with
    ``~`` or ``$`` is left to the library that expands it. Returns the names changed."""
    changed = []
    for name in PATH_VARS:
        value = environ.get(name)
        if value and not os.path.isabs(value) and not value.startswith(("~", "$")):
            environ[name] = os.path.abspath(cwd / value)
            changed.append(name)
    return changed


def enter(flag: Path | None) -> Home:
    """Settles the home for this process and changes into it (see the module's docstring)."""
    global _current
    cwd = Path.cwd()
    home = choose(flag, os.environ, cwd)
    absolute_environment(os.environ, cwd)
    os.umask(PRIVATE)  # before anything is made, the home included
    try:
        home.path.mkdir(parents=True, exist_ok=True)
        os.chdir(home.path)
    except FileExistsError:
        raise HomeError(f"the home {home.path} isn't a folder") from None
    except OSError as e:
        if not home.path.exists() and unplugged(home.path):
            raise HomeError(
                f"the home {home.path} can't be reached: its disk may not be plugged in. Plug it "
                "in and start again, or choose another home (--home)"
            ) from None
        raise HomeError(f"the home {home.path} can't be used: {e.strerror or e}") from None
    _current = Home(Path.cwd().resolve(), home.source)
    os.environ[ENV] = str(_current.path)
    return _current


def keep_private(folder: Path = DATA_DIR) -> None:
    """Makes ``folder`` (the home's ``data/``) and what is in it its owner's alone, as serve and
    listen start: a folder or file others could read, write or enter (written by an earlier
    Wavescribe, or put there since) loses those rights, 0700 or 0600, and the log says how many
    once it has. A link is neither followed nor changed; an entry that can't be changed
    (another account's) is counted and left as it is."""
    if not platform.OWNER_RIGHTS:
        return
    try:
        top = os.lstat(folder)
    except OSError:
        return  # none yet
    counts = {"folders": 0, "files": 0, "refused": 0}
    found = [(str(folder), top.st_mode)]
    while found:
        path, mode = found.pop()
        if stat.S_ISLNK(mode):
            continue
        if stat.S_ISDIR(mode):
            with contextlib.suppress(OSError), os.scandir(path) as entries:
                for entry in entries:
                    with contextlib.suppress(OSError):  # gone meanwhile
                        found.append((entry.path, entry.stat(follow_symlinks=False).st_mode))
        if mode & PRIVATE:
            try:
                os.chmod(path, stat.S_IMODE(mode) & ~PRIVATE)  # not a link: lstat said so
            except OSError:
                counts["refused"] += 1
            else:
                counts["folders" if stat.S_ISDIR(mode) else "files"] += 1
    if any(counts.values()):
        logging.getLogger(__name__).info("data_tightened", extra={"fields": counts})


def current() -> Home:
    """The home this process runs in: the one ``enter`` settled, else the current folder."""
    return _current or Home(Path.cwd().resolve(), "folder")


# -- the examples that come with Wavescribe ------------------------------------------------


def packaged(name: str) -> Path | None:
    """An example as Wavescribe ships it (``name`` relative to ``config/``, such as
    ``stations.example.toml`` or ``keywords``): ``wavescribe/examples/<name>`` in an installed
    package, ``config/<name>`` in the Wavescribe folder the package runs from. None when
    neither has it."""
    from wavescribe.invocation import is_checkout

    package = Path(__file__).resolve().parent
    places = [package / EXAMPLES / name]
    if is_checkout(package):
        places.append(package.parent.parent / "config" / name)
    return next((p for p in places if p.exists()), None)


def example(name: str) -> Path | None:
    """The home's ``config/<name>``, else the copy that comes with Wavescribe, else None."""
    own = CONFIG_DIR / name
    return own if own.exists() else packaged(name)


# -- the lock ------------------------------------------------------------------------------


class HomeInUse(RuntimeError):
    """Another long-running command holds the home's lock. ``holder`` is what its lock file
    says (pid, command, home, url), or {} when it says nothing yet."""

    def __init__(self, holder: dict[str, Any], *, installing: bool = False) -> None:
        self.holder = holder
        super().__init__(in_use(holder, installing=installing))


def in_use(holder: dict[str, Any], *, installing: bool = False) -> str:
    """What a long-running command says when ``holder`` has the home."""
    pid, url, command = holder.get("pid"), holder.get("url"), holder.get("command")
    said = []
    if isinstance(pid, int):
        said.append(f"pid {pid}")
    if isinstance(url, str) and url:
        said.append(f"at {url}")
    elif isinstance(command, str) and command and said:
        said.append(command)
    who = f" ({', '.join(said)})" if said else ""
    if installing:
        then = "stop it first, or install with another --home"
    elif isinstance(url, str) and url:
        then = "use its page, stop it first, or give this one another --home"
    else:
        then = "stop it first, or give this one another --home"
    return f"Wavescribe is already running with this home{who}; {then}"


# What a data folder that can't be used says: the folder, one plain cause, that nothing in it
# was lost, and what to do. The raw error stays in the exception's cause.
FOLDER_SAID = {
    "read_only": "The data folder ({folder}) can't be written to: it, or its disk, is "
    "read-only. Nothing in it was changed. Make it writable, or start with another home "
    "(--home).",
    "no_disk": "The data folder ({folder}) can't be reached: its disk may have been "
    "unplugged. Nothing in it was changed. Plug the disk back in and start again, or start "
    "with another home (--home).",
    "full": "The data folder ({folder}) has no room left: the disk is full. Nothing in it was "
    "lost. Free some space, then start again.",
    "other": "The data folder ({folder}) couldn't be used. Nothing in it was lost. Start "
    "again; if it says this again, start with another home (--home).",
}


FULL_BYTES = 16 * MIB  # less free than this, and a folder that can't be used is full
MOUNT_ROOTS = ("/Volumes", "/media", "/mnt", "/run/media")  # where the system mounts disks


def unplugged(path: Path) -> bool:
    """Whether ``path`` is on a disk that isn't there: the nearest folder of it that exists is
    where disks are mounted (``/Volumes``, or a user's folder under ``/media``)."""
    for parent in path.absolute().parents:
        if parent.exists():
            return parent.as_posix() in MOUNT_ROOTS or parent.parent.as_posix() in MOUNT_ROOTS
    return False


def _free(folder: Path) -> int:
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return FULL_BYTES  # not known: not taken as full


class FolderUnusable(RuntimeError):
    """The home's data folder can't be used: read-only, its disk unplugged or full, or not
    this user's. ``code`` is one of ``FOLDER_SAID``."""

    def __init__(self, folder: Path, cause: BaseException) -> None:
        self.folder, self.code = folder, folder_problem(folder, cause)
        super().__init__(FOLDER_SAID[self.code].format(folder=folder))


def folder_problem(folder: Path, e: BaseException) -> str:
    """Why ``folder`` couldn't be used, from the folder itself first, then the error."""
    number, text = getattr(e, "errno", None), str(e).lower()
    refused = number in (errno.EACCES, errno.EPERM, errno.EROFS)
    if not folder.exists() and (unplugged(folder) or not refused):
        return "no_disk"  # an unplugged disk's folder is gone, and can't be made again
    if refused or "readonly" in text:
        return "read_only"
    if number == errno.ENOSPC or "disk is full" in text or _free(folder) < FULL_BYTES:
        return "full"  # SQLite may say only "disk I/O error" when it can't make its files
    if number in (errno.EIO, errno.ENXIO, errno.ENODEV, errno.ENOENT) or "disk i/o" in text:
        return "no_disk"
    if not os.access(folder, os.W_OK):  # SQLite's "unable to open database file" says less
        return "read_only"
    return "other"


def _read(fd: int) -> dict[str, Any]:
    try:
        data = json.loads(os.pread(fd, 65536, 0) or b"{}")
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class Lock:
    """The home's lock, held: ``note`` adds to what its file says, ``release`` lets it go."""

    def __init__(self, fd: int, path: Path, info: dict[str, Any]) -> None:
        self.fd: int | None = fd
        self.path = path
        self.info = info
        self._write()

    def _write(self) -> None:
        if self.fd is None:
            return
        data = (json.dumps(self.info, ensure_ascii=False) + "\n").encode()
        # On a full disk, or one unplugged, what it says isn't written; the lock holds all the
        # same, and the store says what can't be kept.
        with contextlib.suppress(OSError):
            os.ftruncate(self.fd, 0)
            os.pwrite(self.fd, data, 0)

    def note(self, **fields: Any) -> None:
        self.info.update(fields)
        self._write()

    def release(self) -> None:
        global _held
        if self.fd is None:
            return
        try:
            with contextlib.suppress(OSError):  # its disk unplugged: nothing to say it on
                os.ftruncate(self.fd, 0)  # nobody holds it now: say nothing about anyone
        finally:
            os.close(self.fd)  # closing lets go of the flock
            self.fd = None
            if _held is self:
                _held = None


_held: Lock | None = None


def hold(command: str) -> Lock:
    """Takes the home's lock for ``command`` (``serve``, ``listen``…), or raises HomeInUse."""
    global _held
    path = LOCK_PATH.absolute()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)  # not inherited by programs it starts
    except OSError as e:
        raise FolderUnusable(path.parent, e) from e
    try:
        taken = platform.lock(fd)  # None without file locks (Windows): it runs without
    except OSError:
        os.close(fd)
        raise
    if taken is False:
        holder = _read(fd)
        os.close(fd)
        raise HomeInUse(holder)
    info = {"pid": os.getpid(), "command": command, "home": str(current().path)}
    _held = Lock(fd, path, info)
    return _held


def note_page(url: str) -> None:
    """The page's address, written into the lock file of the command that holds it."""
    if _held is not None:
        _held.note(url=url)


def running() -> dict[str, Any] | None:
    """What the lock file of the command that holds the home says ({} when nothing yet), or
    None when no command holds it. It doesn't keep the lock."""
    if not platform.FILE_LOCKS:
        return None
    try:
        fd = os.open(LOCK_PATH, os.O_RDONLY)
    except OSError:
        return None
    try:
        try:
            taken = platform.lock(fd, shared=True)
        except OSError:
            taken = False
        if not taken:
            return _read(fd)
        platform.unlock(fd)
        return None
    finally:
        os.close(fd)


F = TypeVar("F", bound=Callable[..., Any])


def holds(command: str) -> Callable[[F], F]:
    """Marks a command's function as one that runs stations: ``cli.main`` holds the home's
    lock while it runs."""

    def mark(func: F) -> F:
        func.holds_home = command  # type: ignore[attr-defined]
        return func

    return mark
