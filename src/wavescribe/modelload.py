# SPDX-License-Identifier: Apache-2.0
"""Why a model couldn't be loaded, in plain words for the person: there wasn't enough free
memory, its files are gone from this Mac or damaged, or something else. What waited for the
model (a question, a summary, a rule's check, suggested words) says this sentence at once,
never the exception's text: that stays in the log and in the status's ``errors``, which
Settings → Health shows.

A model that failed is not tried again for every line or utterance that wants it (each try can
read gigabytes, and out of memory makes things worse): ``LoadRetry`` says when it is tried next,
RETRY_S after its first failure, longer after each one in a row, and at once when what made
it fail can have changed: its files on disk (downloaded again), a setting (``forget``), or
memory (a station stopped, a model let go, or a gigabyte more free than when it failed)."""

from __future__ import annotations

import json
import os
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from wavescribe import platform
from wavescribe.units import GIB

RETRY_S = (60.0, 300.0, 900.0)  # after the 1st, 2nd and every later failure in a row
MEMORY_FREED_B = GIB  # this much more free memory than at the failure: worth a try
MEMORY_LOOK_S = 15.0  # free memory is looked at no more often than this, per model

MEMORY = "memory"
FILES = "files"
GONE = "gone"
OTHER = "other"

# Words the libraries' errors use (MLX on the GPU, CTranslate2, Python itself) when memory ran out.
_MEMORY_WORDS = (
    "out of memory",
    "outofmemory",
    "insufficient memory",
    "bad_alloc",
    "metal::malloc",
    "unable to allocate",
    "cannot allocate",
    "failed to allocate",
)
# ...and when a model's files are missing, cut short or not what they should be.
_FILES_WORDS = (
    "no such file",
    "unable to open",
    "failed to open",
    "safetensor",
    "header",
    "missing parameters",
    "deserializ",
    "corrupt",
    "truncated",
    "unexpected end",
    "invalid load key",
)
_FILES_ERRORS = (
    FileNotFoundError,
    IsADirectoryError,
    NotADirectoryError,
    json.JSONDecodeError,
    UnicodeDecodeError,
    EOFError,
    zipfile.BadZipFile,  # weights in an npz (Whisper's) cut short or damaged
)


def _chain(exc: BaseException) -> list[BaseException]:
    out: list[BaseException] = []
    e: BaseException | None = exc
    while e is not None and e not in out:
        out.append(e)
        e = e.__cause__ or e.__context__
    return out


def cause(exc: BaseException, path: Path | None = None) -> str:
    """MEMORY, GONE (the model's folder is no longer on disk), FILES (missing or damaged files)
    or OTHER."""
    chain = _chain(exc)
    text = " ".join(str(e).lower() for e in chain)
    if any(isinstance(e, MemoryError) for e in chain) or any(w in text for w in _MEMORY_WORDS):
        return MEMORY
    if path is not None and not path.exists():
        return GONE
    if any(isinstance(e, _FILES_ERRORS) for e in chain) or any(w in text for w in _FILES_WORDS):
        return FILES
    return OTHER


def sentence(name: str, why: str) -> str:
    """What to tell the person about a model that couldn't be loaded, and what to do."""
    if why == MEMORY:
        return (
            f"there wasn't enough free memory to load {name}: stop a station or close other "
            "programs, then try again"
        )
    if why == GONE:
        return (
            f"{name} is no longer on this {platform.MACHINE}: download it again under "
            "Settings → Languages"
        )
    if why == FILES:
        # A download fetches again what isn't whole (registry._drop_damaged): nothing to remove.
        return (
            f"{name} isn't whole on this {platform.MACHINE}: download it again under "
            "Settings → Languages"
        )
    return f"{name} couldn't be loaded; Settings → Health says what went wrong"


def stuck(name: str, quiet_s: float) -> str:
    """What to tell the person about a language model stuck inside a call: it can't be
    interrupted from here, so only a restart frees it (``Pipeline.stuck``)."""
    minutes = max(1, int(quiet_s // 60))
    return (
        f"{name} hasn't answered for {minutes} minute{'' if minutes == 1 else 's'}, so "
        "translations, questions and summaries wait for it. Listening and keyword alerts go "
        "on. Restart Wavescribe to get it going again."
    )


def trouble(name: str, exc: BaseException, path: Path | None = None) -> str:
    """``sentence`` for this failure."""
    return sentence(name, cause(exc, path))


class CantAnswer(RuntimeError):
    """No model could take a call: the built-in one couldn't be loaded, or where the assistant
    runs (outside/) failed and nothing answered for it. The text says why in plain words;
    ``anywhere`` says whether it may be shown to another machine (it names no host), and
    ``counted`` that the pipeline already counted a rule check it cost."""

    def __init__(self, says: str, *, anywhere: bool = False, counted: bool = False) -> None:
        super().__init__(says)
        self.anywhere, self.counted = anywhere, counted


class NotNow(RuntimeError):
    """A model that failed isn't tried again yet; the message says why and when it is."""


def _files(path: Path | None) -> tuple:
    """What a model's folder holds, cheaply: its own and each entry's inode and mtime. Another
    download (or a removal) changes it."""
    if path is None:
        return ()
    try:
        st = path.stat()
    except OSError:
        return ("gone",)
    out: list[tuple] = [(st.st_ino, st.st_mtime_ns)]
    if path.is_dir():
        try:
            with os.scandir(path) as it:
                for e in sorted(it, key=lambda e: e.name):
                    est = e.stat(follow_symlinks=False)
                    out.append((e.name, est.st_ino, est.st_mtime_ns))
        except OSError:
            return ("unreadable",)
    return tuple(out)


@dataclass
class _Failed:
    cause: str
    says: str
    at: float
    tries: int
    files: tuple
    free: int | None
    looked: float


def about(seconds: float) -> str:
    """ "in about 4 minutes", for when a model is tried again."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "in under a minute"
    return "in about a minute" if minutes == 1 else f"in about {minutes} minutes"


class LoadRetry:
    """When a model that failed to load is tried again (see the module's docstring)."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        free_memory: Callable[[], int | None] | None = None,
    ) -> None:
        if free_memory is None:
            from wavescribe.system import available_bytes

            free_memory = available_bytes
        self._clock = clock
        self._free = free_memory
        self._lock = threading.Lock()
        self._failed: dict[str, _Failed] = {}

    def failed(self, model_id: str, name: str, exc: BaseException, path: Path | None) -> str:
        """A load of ``model_id`` raised ``exc``: kept, and its sentence returned."""
        why = cause(exc, path)
        now = self._clock()
        free = self._free() if why == MEMORY else None
        with self._lock:
            tries = self._failed[model_id].tries + 1 if model_id in self._failed else 1
            self._failed[model_id] = _Failed(
                why, sentence(name, why), now, tries, _files(path), free, now
            )
        return sentence(name, why)

    def worked(self, model_id: str) -> None:
        with self._lock:
            self._failed.pop(model_id, None)

    def forget(self, *, memory_only: bool = False) -> None:
        """Try again at the next need: a setting changed, or (``memory_only``) memory was let
        go (a station stopped, a model unloaded), which helps only a model that lacked it."""
        with self._lock:
            for model_id in list(self._failed):
                if not memory_only or self._failed[model_id].cause == MEMORY:
                    del self._failed[model_id]

    def wait_s(self, model_id: str, path: Path | None) -> float | None:
        """Seconds until ``model_id`` is tried again, or None when it may be tried now."""
        with self._lock:
            f = self._failed.get(model_id)
        if f is None:
            return None
        now = self._clock()
        left = f.at + RETRY_S[min(f.tries, len(RETRY_S)) - 1] - now
        if left <= 0 or (path is not None and _files(path) != f.files):
            return None
        if f.cause == MEMORY and f.free is not None and now - f.looked >= MEMORY_LOOK_S:
            f.looked = now
            free = self._free()
            if free is not None and free >= f.free + MEMORY_FREED_B:
                return None
        return left

    def says(self, model_id: str, path: Path | None = None) -> str | None:
        """Why ``model_id`` isn't loaded and when it is tried again, or None if it didn't fail."""
        with self._lock:
            f = self._failed.get(model_id)
        if f is None:
            return None
        left = self.wait_s(model_id, path)
        when = "at the next need" if left is None else about(left)
        return f"{f.says}; Wavescribe tries again {when}"

    def status(self) -> dict[str, dict[str, object]]:
        """Each model that failed: why (``says``, ``cause``), how often in a row (``tries``)
        and the seconds until it is tried again (``next_in_s``; 0: at the next need)."""
        with self._lock:
            failed = dict(self._failed)
        out: dict[str, dict[str, object]] = {}
        for model_id, f in failed.items():
            left = f.at + RETRY_S[min(f.tries, len(RETRY_S)) - 1] - self._clock()
            out[model_id] = {
                "says": f.says,
                "cause": f.cause,
                "tries": f.tries,
                "next_in_s": max(0, round(left)),
            }
        return out
