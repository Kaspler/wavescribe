# SPDX-License-Identifier: Apache-2.0
"""What ``wavescribe models fetch`` does around each download.

Before anything is downloaded it says how much there is and checks that the disk has room. Each
download runs in a thread of its own, so Ctrl-C stops the command at once instead of when the
current file ends. A download that fails is one sentence: what failed, that nothing is broken,
and that the same command again downloads only what is missing.

What "continues" means: a model is one file or several, and a file that finished is kept. A
file that was cut off continues where it stopped when its part-file is Wavescribe's own (a
Hugging Face file of 100 MB or more, a URL model with a checksum: registry.py, partfiles.py),
and the stop and failure sentences say so; a smaller file the Hugging Face library downloads is
fetched again from its beginning, and the sentences say that.

Part-files stay bounded. The library's, which nothing continues, go when the command stops, and
any of them nobody has written to for an hour goes before a download. Wavescribe's own go when
nobody has written to them for a week, when the revision they belong to is no longer the one
downloaded, and with ``models remove``; never while a download holds one.
"""

from __future__ import annotations

import contextlib
import errno
import http.client
import logging
import os
import re
import shutil
import ssl
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from wavescribe import partfiles
from wavescribe.registry import (
    RETRY,
    TEMP_SUFFIX,
    ModelEntry,
    ModelError,
    ModelRegistry,
    hub_cache,
    repo_folder,
)

GB = 1e9  # sizes are decimal, as models.toml's size_gb and Finder are

# The wording a failed or stopped download ends with, in one place. The page shows the same
# sentences with RETRY_ON_PAGE where the command line says RETRY (downloads.py).
FINISHED = "the files that finished are kept"
KEPT = f"nothing is broken and {FINISHED}"
AGAIN = f"{RETRY} and it downloads only what is missing"
# When a part-file is kept, which the next download continues:
SO_FAR = "what was downloaded is kept"
CONTINUES = f"{RETRY} and it continues where it stopped"
CUT_OFF = "a file that was cut off starts again from its beginning"
RETRY_ON_PAGE = "start the download again"
UNEXPECTED = "something unexpected went wrong; the log says what"
# Set in the downloads serve starts (downloads.py): the error's own text goes on the line before
# the sentence, for serve's log only (the command line shows only the sentence); and the
# settings are left to serve, which takes back itself the jobs a model chosen there was switched
# off for (cli.wanted_again does that for a fetch run by hand).
FOR_SERVE_ENV = "WAVESCRIBE_FETCH_FOR_SERVE"
DETAIL_PREFIX = "detail: "
DETAIL_MAX_CHARS = 2000

PROGRESS_EVERY_S = 15.0  # between progress lines when the output isn't a terminal
STALE_PART_S = 3600.0  # a part-file of the library's that nobody has written to for this long
_POLL_S = 0.2  # how often the waiting main thread looks up: Ctrl-C is answered within this

_exit: Callable[[int], NoReturn] = os._exit  # tests replace it


def size_text(n: float) -> str:
    """Bytes as a person reads them: 7.9 GB, 340 MB."""
    if n >= 0.95 * GB:
        return f"{n / GB:.1f} GB"
    return f"{max(1, round(n / 1e6))} MB" if n >= 0.5e6 else "under 1 MB"


# -- Where a model's bytes land, and how many are there ----------------------------------------


def target_dir(registry: ModelRegistry, entry: ModelEntry) -> Path:
    """Where a download's bytes land (to measure progress and free space)."""
    if entry.kind == "hf":
        return hub_cache() / repo_folder(entry)
    return registry.models_dir / entry.id


def dir_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            p = Path(root) / f
            if p.is_symlink():  # HF snapshots link to blobs: count the blobs only
                continue
            with contextlib.suppress(OSError):
                total += p.stat().st_size
    return total


_COMMIT = re.compile(r"[0-9a-f]{40}")


def model_bytes(folder: Path, revision: str | None = None) -> int:
    """The bytes of a model that are on disk for good: the files that finished and the
    part-files the next download continues, each counted once (a Hugging Face file is a link to
    a blob, which may be a link into the cache's shared store). The library's part-files, which
    nothing continues, don't count, nor do the files that only another revision of the
    repository uses (``revision``: the commit the registry pins)."""
    if not folder.is_dir():
        return 0
    others = _other_revisions(folder, revision)
    seen: set[tuple[int, int]] = set()
    total = 0
    for root, dirs, files in os.walk(folder):
        if root == str(folder):  # the library's notes of branches and of files a repo lacks
            dirs[:] = [d for d in dirs if d not in ("refs", ".no_exist")]
        for name in files:
            if name.endswith(TEMP_SUFFIX):
                continue
            try:
                st = (Path(root) / name).stat()
            except OSError:  # a link to nothing
                continue
            key = (st.st_dev, st.st_ino)
            if stat.S_ISREG(st.st_mode) and key not in seen and key not in others:
                seen.add(key)
                total += st.st_size
    return total


def _other_revisions(folder: Path, revision: str | None) -> set[tuple[int, int]]:
    """The files that only other revisions' snapshots link to (another program fetched them),
    when the registry pins a commit."""
    snapshots = folder / "snapshots"
    if not revision or not _COMMIT.fullmatch(revision) or not snapshots.is_dir():
        return set()
    mine: set[tuple[int, int]] = set()
    others: set[tuple[int, int]] = set()
    for snapshot in snapshots.iterdir():
        for p in snapshot.rglob("*"):
            with contextlib.suppress(OSError):
                st = p.stat()
                if stat.S_ISREG(st.st_mode):
                    (mine if snapshot.name == revision else others).add((st.st_dev, st.st_ino))
    return others - mine


def cut_bytes(folder: Path) -> int:
    """The bytes of the library's part-files in ``folder``: files that were cut off, which no
    download continues (each starts again from its beginning)."""
    return partfiles.size(_parts(folder))


def _parts(folder: Path) -> list[Path]:
    """The part-files that no download continues. The Hugging Face library writes each file as
    ``blobs/<name>.<id>.incomplete`` and renames it when it is whole; a model from a URL with no
    checksum is a file of the same suffix next to where it will be."""
    return sorted((folder / "blobs").glob("*" + TEMP_SUFFIX)) + sorted(
        folder.glob("*" + TEMP_SUFFIX)
    )


def kept_bytes(folder: Path) -> int:
    """The bytes of the part-files the next download continues (partfiles.py)."""
    return partfiles.size(partfiles.found(folder))


def library_parts(folder: Path) -> frozenset[Path]:
    """The part-files in ``folder`` that no download continues (``remove_parts`` removes them)."""
    return frozenset(_parts(folder))


def stopped_on_page(folder: Path, revision: str | None = None) -> str:
    """What the page says of a download stopped there: whether anything of it is kept, which
    the page's Continue goes on from."""
    if model_bytes(folder, revision):
        return f"{SO_FAR}: Continue goes on from there"
    return "nothing of it was downloaded yet"


def remove_parts(
    folder: Path, *, older_than_s: float = 0.0, keep: frozenset[Path] = frozenset()
) -> int:
    """Delete the part-files that no download continues, and say how many bytes that freed: a
    download that was killed leaves its part behind for good, up to the size of the model.
    ``keep`` names the ones to leave alone (they were there before this download began, so
    they may be another download's)."""
    freed = 0
    now = time.time()
    for part in _parts(folder):
        if part in keep:
            continue
        with contextlib.suppress(OSError):
            stat = part.stat()
            if now - stat.st_mtime >= older_than_s:
                part.unlink()
                freed += stat.st_size
    return freed


def _existing(path: Path) -> Path:
    path = path.absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def free_bytes(path: Path) -> int:
    """Free space on the disk that holds ``path`` (which needn't exist yet)."""
    return shutil.disk_usage(_existing(path)).free


def disk_of(path: Path) -> int:
    """Which disk holds ``path`` (which needn't exist yet): its device number."""
    return _existing(path).stat().st_dev


def to_download(registry: ModelRegistry, entry: ModelEntry) -> int | None:
    """Bytes still to download for a model that isn't installed: its size less what of it is
    on disk for good (``model_bytes``); None when the registry gives no size."""
    if not entry.size_gb:
        return None
    have = model_bytes(target_dir(registry, entry), entry.revision)
    return max(0, int(entry.size_gb * GB) - have)


# -- What there is to download -----------------------------------------------------------------


@dataclass
class Item:
    entry: ModelEntry
    folder: Path  # where its bytes land
    path: Path | None  # where the model is, when it is installed already
    left: int | None  # bytes still to download; None when the registry gives no size

    @property
    def id(self) -> str:
        return self.entry.id

    @property
    def installed(self) -> bool:
        return self.path is not None


def survey(registry: ModelRegistry, entries: list[ModelEntry]) -> list[Item]:
    """What is installed and how much is left to download. Part-files that a killed download
    left behind long ago are removed on the way (a recent one may be another download at work:
    the page's, say), so they neither count as progress nor take up the room: the library's
    after an hour, and Wavescribe's own, of every model in the registry, after a week. Those
    that stay count as downloaded: the next download continues them."""
    for folder in {target_dir(registry, e) for e in registry.entries() if e.kind != "local"}:
        partfiles.remove(partfiles.found(folder), older_than_s=partfiles.KEEP_S)
    items = []
    for entry in entries:
        folder = target_dir(registry, entry)
        path = registry.local_path(entry)
        left: int | None = 0
        if path is None and entry.kind != "local":
            remove_parts(folder, older_than_s=STALE_PART_S)
            left = to_download(registry, entry)
        items.append(Item(entry, folder, path, left))
    return items


def no_room_on_page(
    registry: ModelRegistry, entry: ModelEntry, running: list[ModelEntry] | None = None
) -> str | None:
    """``no_room`` for one model the page is about to download, in the page's words, counting
    what the downloads already ``running`` still have to write on the same disk."""
    if entry.kind == "local" or registry.local_path(entry) is not None:
        return None
    items = [Item(entry, target_dir(registry, entry), None, to_download(registry, entry))]
    items += [
        Item(e, target_dir(registry, e), None, to_download(registry, e))
        for e in running or ()
        if e.id != entry.id
    ]
    refusal = no_room(items, also=sum(1 for i in items[1:] if i.left))
    return refusal.replace(RETRY, RETRY_ON_PAGE) if refusal else None


def no_room(items: list[Item], *, also: int = 0) -> str | None:
    """One sentence when a disk clearly can't take what is about to be downloaded, else None.
    ``also``: how many of ``items`` are downloads already running, said in the sentence."""
    needed: dict[int, tuple[int, Path]] = {}
    for item in items:
        if item.installed or not item.left:
            continue
        place = _existing(item.folder)
        device = place.stat().st_dev
        needed[device] = (needed.get(device, (0, place))[0] + item.left, place)
    running = (
        ""
        if not also
        else " with the download already running"
        if also == 1
        else f" with the {also} downloads already running"
    )
    for need, place in needed.values():
        free = free_bytes(place)
        if free < need:
            return (
                f"Not enough room on the disk: {size_text(need)} to download{running} and "
                f"{size_text(free)} free at {place}. Nothing was downloaded. Make "
                f"{size_text(need - free)} of room, then {RETRY}."
            )
    return None


# -- A failed download, as one sentence ----------------------------------------------------------


def _chain(exc: BaseException) -> list[BaseException]:
    """The error and what caused it, outermost first."""
    seen: list[BaseException] = []
    todo: list[BaseException | None] = [exc]
    while todo:
        e = todo.pop(0)
        if e is None or any(e is s for s in seen):
            continue
        seen.append(e)
        reason = getattr(e, "reason", None)  # urllib's URLError wraps the real error here
        todo += [e.__cause__, e.__context__, reason if isinstance(reason, BaseException) else None]
    return seen


def _names(e: BaseException) -> set[str]:
    return {c.__name__ for c in type(e).__mro__}


def _host(entry: ModelEntry) -> str:
    if entry.kind == "hf":
        endpoint = os.environ.get("HF_ENDPOINT") or "https://huggingface.co"
        return urllib.parse.urlsplit(endpoint).hostname or "huggingface.co"
    return urllib.parse.urlsplit(entry.location).hostname or entry.location


# Class names, not classes: the Hugging Face library's HTTP client is its own dependency, and
# its errors are told apart here without importing it.
_NO_CONNECTION = {
    "ConnectError",
    "ConnectTimeout",
    "ProxyError",
    "ConnectionRefusedError",
    "gaierror",
    "OfflineModeIsEnabled",
}
_BROKE_OFF = {
    "ReadTimeout",
    "ReadError",
    "RemoteProtocolError",
    "IncompleteRead",
    "TimeoutError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "BrokenPipeError",
    "SSLError",
    "TimeoutException",
    "NetworkError",
}


def _status(e: BaseException) -> int | None:
    """The HTTP status an error carries, whichever library raised it."""
    code = getattr(getattr(e, "response", None), "status_code", None)
    if code is None and isinstance(e, urllib.error.HTTPError):
        code = e.code
    return code if isinstance(code, int) else None


def named(entry: ModelEntry) -> str:
    """A model as a person knows it: its name, else its id."""
    return entry.name or entry.id


def _then(todo: str | None, retry: str) -> str:
    return f"{todo}, then {retry}." if todo else f"{retry[0].upper()}{retry[1:]}."


def explain(entry: ModelEntry, exc: BaseException, *, folder: Path | None = None) -> str:
    """Why a download failed and what to do, in plain sentences a newcomer reads: the model by
    its name, one plain cause (this Mac couldn't reach the site, the download was cut off, the
    site's certificate isn't trusted, the disk is full, the site is having trouble or doesn't
    offer it, what came isn't the model), that nothing is broken and what is kept, and what to
    do. No mechanism (which lookup, which error code) and never the library's own text, an
    address or a checksum: those go to the log (``detail``). It starts with a capital, so it
    stands alone as a row. With ``folder``, it says whether the next download continues a
    part-file kept there."""
    chain = _chain(exc)
    host = _host(entry)
    head = f"Couldn't download {named(entry)}: "
    continues = folder is not None and kept_bytes(folder) > 0
    what, retry = (SO_FAR, CONTINUES) if continues else (FINISHED, AGAIN)
    kept = f"Nothing is broken; {what}."

    def said(cause: str, todo: str | None) -> str:
        return f"{head}{cause}. {kept} {_then(todo, retry)}"

    cert = next((e for e in chain if isinstance(e, ssl.SSLCertVerificationError)), None)
    if cert is None:
        cert = next((e for e in chain if "CERTIFICATE_VERIFY_FAILED" in str(e)), None)
    if cert is not None:
        return said(
            f"this Mac doesn't trust {host}'s certificate",
            "Check the date and time; if a proxy or a security program inspects HTTPS, add its "
            "certificate to the system keychain",
        )

    full = next((e for e in chain if isinstance(e, OSError) and e.errno == errno.ENOSPC), None)
    if full is not None:
        free = f" ({size_text(free_bytes(folder))} free)" if folder is not None else ""
        return said(f"the disk is full{free}", "Make room")

    status = next((code for e in chain if (code := _status(e)) is not None), None)
    if status is not None:
        if status >= 500 or status in (408, 429):
            return said(f"{host} is busy or having trouble", "Wait a few minutes")
        if status in (401, 403):
            return (
                f"{head}{host} wants you to log in for it. Nothing on this Mac is broken; "
                f"{what}. Log in there (`hf auth login`), then {retry}."
            )
        return (
            f"{head}{host} doesn't offer it now. Nothing on this Mac is broken; {what}. Trying "
            f"again gets the same answer until {host} offers {named(entry)} again."
        )

    if isinstance(exc, ModelError):  # ours, and plain sentences already
        return str(exc)

    for e in chain:
        if _names(e) & _NO_CONNECTION or type(e) is urllib.error.URLError:
            if any("OfflineModeIsEnabled" in _names(x) for x in chain):
                return said(
                    "downloads are switched off here (HF_HUB_OFFLINE is set)",
                    "Run it without HF_HUB_OFFLINE",
                )
            return said(
                f"this Mac couldn't reach {host}, as when it is offline", "Check the internet"
            )
    for e in chain:
        if _names(e) & _BROKE_OFF or isinstance(e, http.client.HTTPException):
            return said(f"the download from {host} was cut off", None)
    if "LocalEntryNotFoundError" in _names(exc):  # the library's word for "couldn't reach it"
        return said(f"this Mac couldn't reach {host}, as when it is offline", "Check the internet")
    return said(UNEXPECTED, None)


def detail(exc: BaseException) -> str:
    """The error's own text, for the log only: each error in the chain, on one line."""
    return " <- ".join(f"{type(e).__name__}: {' '.join(str(e).split())}" for e in _chain(exc))


# -- Quiet where the library is loud ---------------------------------------------------------------


class _Calm(logging.Filter):
    """What the Hugging Face library says while it downloads, cut down to what helps.

    Dropped: the hub's "you are sending unauthenticated requests… set a HF_TOKEN" notice. The
    models in the registry are public and need no account, and the notice reads like a step
    someone has to take. Replaced by one plain line per model: the library's own account of
    each retry (the raw error and the address, up to five times over). The error itself is
    not lost: when the retries run out it is the sentence the command ends with. Every other
    warning and every error from the library still shows.
    """

    _RETRY = (
        "thrown while requesting",
        "Retrying in",
        "Trying to resume download",
        "Max retries exceeded",
    )

    def __init__(self) -> None:
        super().__init__()
        self.said_retry = False

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.WARNING:
            return True
        text = record.getMessage()
        if "unauthenticated" in text and "HF_TOKEN" in text:
            return False
        if any(phrase in text for phrase in self._RETRY):
            if not self.said_retry:
                self.said_retry = True
                print("  no proper answer from the server; trying again a few times", flush=True)
            return False
        return True


_calm = _Calm()
_LIBRARY_LOGGERS = ("huggingface_hub.utils._http", "huggingface_hub.file_download")


def calm_library(*, new_model: bool = False) -> None:
    """Put the filter on the library's loggers (once), and let the next model say again that
    it is retrying."""
    for name in _LIBRARY_LOGGERS:
        logger = logging.getLogger(name)
        if _calm not in logger.filters:
            logger.addFilter(_calm)
    if new_model:
        _calm.said_retry = False


def _plain_progress() -> bool:
    """Whether to print progress as plain lines. The library draws its bars on stderr, and only
    on a terminal; with either stream going elsewhere, lines that end in a newline are what
    stays readable (and the bars are switched off where they would be written to a file)."""
    if not sys.stderr.isatty():
        with contextlib.suppress(ImportError):
            from huggingface_hub.utils import disable_progress_bars

            disable_progress_bars()
    return not (sys.stdout.isatty() and sys.stderr.isatty())


# -- The downloads ---------------------------------------------------------------------------------


class _Progress:
    """Plain progress lines for an output that isn't a terminal (a log file, a pipe, the page's
    child process), where the library's redrawn bars are off: one line at most every
    PROGRESS_EVERY_S, and only when the figure has moved."""

    def __init__(self, item: Item, *, enabled: bool) -> None:
        self.item = item
        self.enabled = enabled
        self.start = dir_bytes(item.folder) if self.enabled else 0
        self.last_at = time.monotonic()
        self.last_said = ""

    def tick(self) -> None:
        if not self.enabled or time.monotonic() - self.last_at < PROGRESS_EVERY_S:
            return
        self.last_at = time.monotonic()
        done = max(0, dir_bytes(self.item.folder) - self.start)
        if done < 1e6:
            return
        if self.item.left:  # the registry gives the model's size
            done = min(done, self.item.left)
            percent = int(100 * done / self.item.left)
            line = f"  {size_text(done)} of {size_text(self.item.left)} ({percent}%)"
        else:
            line = f"  {size_text(done)} so far"
        if line != self.last_said:
            self.last_said = line
            print(line, flush=True)


def _stoppable(fn: Callable[[], Any], tick: Callable[[], None]) -> Any:
    """Run a download in a thread of its own and wait for it here.

    The library downloads a model's files in worker threads and waits for them, and a thread
    can't be interrupted: Ctrl-C took effect only when the file being downloaded was whole (110
    seconds for the largest model). The main thread waits here instead, in short steps, so
    KeyboardInterrupt (and the SystemExit that SIGTERM raises) reaches the caller at once.
    """
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["value"] = fn()
        except BaseException as e:
            box["error"] = e

    thread = threading.Thread(target=work, daemon=True, name="model-download")
    thread.start()
    while thread.is_alive():
        thread.join(_POLL_S)
        tick()
    if "error" in box:
        raise box["error"]
    return box["value"]


def _leave(code: int, current: Item, not_ours: frozenset[Path]) -> NoReturn:
    """Stop now. The download threads are still running and can't be told to stop, so the
    process ends without waiting for them. Their part-files that nothing continues go first,
    because nothing would ever reuse or remove them; Wavescribe's own stay for the next
    download, and the lock on the one being written goes with the process."""
    remove_parts(current.folder, keep=not_ours)
    with contextlib.suppress(Exception):
        sys.stdout.flush()
        sys.stderr.flush()
    _exit(code)


def _stopped(items: list[Item], done: list[Item], current: Item, not_ours: frozenset[Path]) -> str:
    """What Ctrl-C says: what finished, what didn't, and what the next download does with
    the file that was cut off (continues it, or starts it again)."""
    finished = ", ".join(i.id for i in items if i.installed or i in done) or "nothing"
    waiting = [i for i in items if not i.installed and i not in done]
    cut = [p for p in _parts(current.folder) if p not in not_ours]  # removed on the way out
    rest = []
    for item in waiting:
        note = ""
        if item is current:
            kept = dir_bytes(item.folder) - partfiles.size(cut)
            note = f" ({size_text(kept)} of it kept)" if kept >= 1e6 else ""
        rest.append(item.id + note)
    if kept_bytes(current.folder):
        then = f"Nothing is broken and {SO_FAR}: {CONTINUES}."
    else:
        then = f"{KEPT[0].upper()}{KEPT[1:]}: {AGAIN}" + (f"; {CUT_OFF}." if cut else ".")
    return f"Stopped. Downloaded: {finished}. Not downloaded: {', '.join(rest)}. {then}"


def run(registry: ModelRegistry, entries: list[ModelEntry]) -> int:
    """Download ``entries`` (their licences are settled already). 0 when all are installed."""
    items = survey(registry, entries)
    todo = [i for i in items if not i.installed]
    if todo:
        known = sum(i.left or 0 for i in todo)
        unknown = [i.id for i in todo if i.left is None]
        models = "1 model" if len(todo) == 1 else f"{len(todo)} models"
        size = f", {size_text(known)}" + (" in all" if len(todo) > 1 else "") if known else ""
        if unknown and known:
            size += f" plus {', '.join(unknown)} (size not known)"
        have = len(items) - len(todo)
        already = f" ({have} already installed)" if have else ""
        free = size_text(free_bytes(todo[0].folder))
        print(f"Downloading {models}{size}{already}; {free} free on the disk.", flush=True)
        refusal = no_room(items)
        if refusal:
            print(f"wavescribe: {refusal}", file=sys.stderr)
            return 1
    plain = _plain_progress()
    below_bars = "\n\n" if sys.stderr.isatty() else ""  # the library draws three, stacked
    done: list[Item] = []
    for item in items:
        entry = item.entry
        print(f"{entry.id}: {entry.license} ({entry.license_url})")
        if item.installed:
            print(f"  already installed: {item.path}", flush=True)
            continue
        source = f"  from {entry.source}" + (f" @ {entry.revision}" if entry.revision else "")
        print(source + (f", {size_text(item.left)}" if item.left else ""), flush=True)
        calm_library(new_model=True)
        not_ours = library_parts(item.folder)
        progress = _Progress(item, enabled=plain)
        try:
            path = _stoppable(lambda entry=entry: registry.fetch(entry), progress.tick)
        except KeyboardInterrupt:
            print(below_bars + _stopped(items, done, item, not_ours), file=sys.stderr)
            _leave(130, item, not_ours)
        except SystemExit as e:  # SIGTERM: `serve` stopping the download it started
            _leave(e.code if isinstance(e.code, int) else 1, item, not_ours)
        except Exception as e:
            sentence = explain(entry, e, folder=item.folder)
            if os.environ.get(FOR_SERVE_ENV) or UNEXPECTED in sentence:  # raw text, for the log
                print(f"{below_bars}{DETAIL_PREFIX}{detail(e)[:DETAIL_MAX_CHARS]}", file=sys.stderr)
                below_bars = ""
            print(f"{below_bars}wavescribe: {sentence}", file=sys.stderr)
            return 1
        done.append(item)
        print(f"  -> {path}", flush=True)
    return 0
