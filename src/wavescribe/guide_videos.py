# SPDX-License-Identifier: Apache-2.0
"""The short videos beside the notes on each screen of the page: which ones this version lists,
which are on this Mac, downloading and removing them, and the files the page plays.

The list is a TOML file in the package, made with this version (``MANIFEST``, the one place it
is read from), so nothing is fetched to list them. Where it isn't there, no video is listed and
the page shows none. It says what version the set was recorded on (``made_on``), who made it
(``source``), its licence (``licence``, ``licence_url``) and where the files are published
(``base``, https only); and for each screen (``[[video]]``, ``screen``) how long its video runs
(``duration_s``), optionally the version it was recorded on (``made_on``, the set's by default)
and the version its screen last changed in (``changed_in``: a video recorded before it isn't
``current``), and its three files, ``mp4``, ``vtt`` (the captions) and ``jpg`` (a still), each
pinned by ``sha256`` and ``bytes``. A file is named ``<screen>.<ext>``.

Two places hold them: the folder that comes with Wavescribe (``WAVESCRIBE_GUIDE_VIDEOS``, used
only when it is an existing folder, never written to) and the downloaded copy
(``<data>/guides/videos``). A file counts in either place only as a regular file, never a link,
of its pinned size whose sha256 matches, checked once for each file as it is on disk: a folder
from another version shows its videos as not installed instead of playing the wrong one. Only
such a file is served, opened without following a link and checked again to be that file.

The set downloads as one, as a model does (downloads.Downloads: a child process, its progress,
Stop, the room check, the terms of use, the same sentences when it fails), each file through
the registry's pinned download (continued where it stopped, put in place only once its checksum
matches). Only that download reaches the network, over https only, redirects included.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import stat
import sys
import threading
import tomllib
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from wavescribe import partfiles
from wavescribe.refusal import Refusal
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry, fetch_pinned
from wavescribe.units import GB

log = logging.getLogger(__name__)

MANIFEST = Path(__file__).resolve().parent / "guide_videos.toml"
SHIPPED_ENV = "WAVESCRIBE_GUIDE_VIDEOS"
SET_ID = "videos"  # the set, to the downloads and in the data folder's guides/
SET_NAME = "the screen videos"
KINDS = {"mp4": "video/mp4", "vtt": "text/vtt; charset=utf-8", "jpg": "image/jpeg"}
SCHEMES: tuple[str, ...] = ("https",)  # where the files may come from (a test adds its own)
SCREEN = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
NAME = re.compile(r"([a-z0-9][a-z0-9-]{0,40})\.(mp4|vtt|jpg)")
SHA256 = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?(?:\.post(\d+))?(?:\.dev(\d+))?")
RANGE = re.compile(r"bytes=(\d{0,18})-(\d{0,18})")
SUMS_KEPT = 512  # checksums remembered, one per file as it is on disk

NOT_LISTED = (
    "No screen videos are listed for this version of Wavescribe, so there is nothing to download."
)
NOT_DOWNLOADING = "The screen videos aren't being downloaded, so there is nothing to stop."
DOWNLOADING = "The screen videos are being downloaded. Stop the download first, then remove them."


class VideoError(Refusal):
    """Something about the videos that can't be done; ``code`` names it."""


# -- the list ---------------------------------------------------------------------------------


def version_key(text: str) -> tuple[Any, ...]:
    """A version as it sorts: ``0.1.0a1`` before ``0.1.0`` before ``0.1.1``."""
    m = VERSION.fullmatch(str(text).strip())
    if m is None:
        raise ValueError(f"{text!r} isn't a version")
    release = [int(x) for x in m[1].split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre = ({"a": 0, "b": 1, "rc": 2}[m[2]], int(m[3])) if m[2] else (3, 0)
    if m[5] is not None and not m[2] and m[4] is None:
        pre = (-1, 0)  # 1.0.dev1 comes before 1.0a1
    post = int(m[4]) if m[4] is not None else -1
    dev = int(m[5]) if m[5] is not None else float("inf")
    return (tuple(release), pre, post, dev)


@dataclass(frozen=True)
class File:
    screen: str
    ext: str
    sha256: str
    bytes: int

    @property
    def name(self) -> str:
        return f"{self.screen}.{self.ext}"


@dataclass(frozen=True)
class Video:
    screen: str
    duration_s: float
    made_on: str
    changed_in: str | None
    files: tuple[File, ...]

    @property
    def bytes(self) -> int:
        return sum(f.bytes for f in self.files)

    @property
    def current(self) -> bool:
        """Recorded on the version its screen last changed in, or later."""
        return self.changed_in is None or version_key(self.made_on) >= version_key(self.changed_in)

    def file(self, ext: str) -> File:
        return next(f for f in self.files if f.ext == ext)


@dataclass(frozen=True)
class Manifest:
    made_on: str
    source: str
    licence: str
    licence_url: str
    base: str
    videos: tuple[Video, ...]

    def video(self, screen: str) -> Video | None:
        return next((v for v in self.videos if v.screen == screen), None)

    def url(self, f: File) -> str:
        return urllib.parse.urljoin(self.base, f.name)

    @property
    def files(self) -> list[File]:
        return [f for v in self.videos for f in v.files]


def _text(raw: dict[str, Any], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is missing")
    return value.strip()


def parse(raw: dict[str, Any]) -> Manifest:
    """The manifest's TOML, checked whole; a ValueError says what is wrong."""
    base = _text(raw, "base")
    base = base if base.endswith("/") else f"{base}/"
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in SCHEMES or not parts.hostname:
        raise ValueError(f"base must be an {' or '.join(SCHEMES)} address")
    made_on = _text(raw, "made_on")
    version_key(made_on)
    videos: list[Video] = []
    for v in raw.get("video") or []:
        if not isinstance(v, dict):
            raise ValueError("each video is a table")
        screen = _text(v, "screen")
        if not SCREEN.fullmatch(screen) or any(x.screen == screen for x in videos):
            raise ValueError(f"screen {screen!r} is not a screen id, or is listed twice")
        duration = v.get("duration_s")
        if isinstance(duration, bool) or not isinstance(duration, int | float) or duration <= 0:
            raise ValueError(f"{screen}: duration_s is missing")
        own = str(v.get("made_on") or made_on)
        changed = v.get("changed_in")
        for each in (own, changed):
            if each is not None:
                version_key(str(each))
        files = []
        for ext in KINDS:
            f = v.get(ext)
            sha, size = (f.get("sha256"), f.get("bytes")) if isinstance(f, dict) else (None, None)
            if not isinstance(sha, str) or not SHA256.fullmatch(sha):
                raise ValueError(f"{screen}.{ext}: sha256 is missing")
            if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
                raise ValueError(f"{screen}.{ext}: bytes is missing")
            files.append(File(screen, ext, sha, size))
        videos.append(
            Video(screen, float(duration), own, str(changed) if changed else None, tuple(files))
        )
    return Manifest(
        made_on,
        _text(raw, "source"),
        _text(raw, "licence"),
        _text(raw, "licence_url"),
        base,
        tuple(videos),
    )


_lock = threading.Lock()
_read: dict[str, Any] = {}
_sums: dict[tuple[Any, ...], str] = {}


def load() -> Manifest | None:
    """The list this version comes with, or None when there is none (or it can't be read, which
    the log says): read again only when the file changes."""
    path = MANIFEST
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _lock:
        if _read.get("key") == key:
            return _read["manifest"]
    try:
        manifest: Manifest | None = parse(tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as e:  # TOMLDecodeError is a ValueError
        log.warning("the list of screen videos can't be read, so none is offered: %s", e)
        manifest = None
    with _lock:
        _read.update(key=key, manifest=manifest)
    return manifest


# -- where the files are ----------------------------------------------------------------------


def folder(data_dir: Path) -> Path:
    """The downloaded copy."""
    return data_dir / "guides" / SET_ID


def shipped() -> Path | None:
    """The folder that comes with Wavescribe, when it names an existing folder."""
    raw = os.environ.get(SHIPPED_ENV, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.is_dir() else None


def _identity(st: os.stat_result) -> tuple[int, int, int, int]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def good(path: Path, f: File) -> os.stat_result | None:
    """``path``'s stat when it holds ``f``: a regular file (not a link) of its size whose
    sha256 matches; the checksum is worked out once for the file as it is on disk."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size != f.bytes:
        return None
    key = (str(path), *_identity(st))
    with _lock:
        got = _sums.get(key)
    if got is None:
        try:
            got = partfiles.checksum(path)
        except OSError:
            return None
        with _lock:
            if len(_sums) >= SUMS_KEPT:
                _sums.clear()
            _sums[key] = got
    return st if got == f.sha256 else None


def locate(data_dir: Path, f: File) -> tuple[str, Path, os.stat_result] | None:
    """Where ``f`` is on this Mac: ``shipped`` first, then ``downloaded``; None when neither
    place holds it."""
    places = [("shipped", shipped()), ("downloaded", folder(data_dir))]
    for where, root in places:
        if root is None:
            continue
        path = root / f.name
        st = good(path, f)
        if st is not None:
            return where, path, st
    return None


def open_file(data_dir: Path, name: str) -> tuple[int, int, str] | None:
    """(an open file descriptor, its size, its content type) for ``name``, a file of a screen
    the list names (``listen.mp4``); None for any other name or a file not on this Mac. It is
    opened without following a link and must still be the file that was checked."""
    m = NAME.fullmatch(name)
    manifest = load() if m else None
    video = manifest.video(m[1]) if manifest and m else None
    if video is None or m is None:
        return None
    f = video.file(m[2])
    found = locate(data_dir, f)
    if found is None:
        return None
    _where, path, st = found
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    opened = os.fstat(fd)
    if not stat.S_ISREG(opened.st_mode) or _identity(opened) != _identity(st):
        os.close(fd)
        return None
    return fd, opened.st_size, KINDS[f.ext]


def byte_range(header: str | None, size: int) -> tuple[int, int] | str | None:
    """The one byte range a request asks for (first and last byte), ``"unsatisfiable"`` when it
    lies past the end, or None for the whole file: when none is asked, and when what is asked
    isn't a single range of bytes (several, or malformed), which is answered whole."""
    if not header:
        return None
    m = RANGE.fullmatch(header.strip())
    if m is None or (not m[1] and not m[2]):
        return None
    if not m[1]:  # the last N bytes
        n = int(m[2])
        return "unsatisfiable" if n == 0 else (max(0, size - n), size - 1)
    first = int(m[1])
    last = int(m[2]) if m[2] else size - 1
    if first >= size:
        return "unsatisfiable"
    if last < first:
        return None
    return first, min(last, size - 1)


# -- the listing ------------------------------------------------------------------------------


def mb(n: int) -> float:
    return round(n / 1e6, 1)


def _holds_files(path: Path) -> bool:
    try:
        return path.is_dir() and not path.is_symlink() and any(path.iterdir())
    except OSError:
        return False


def view(data_dir: Path, download: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the page, the API and ``guides videos`` list: the set (who made it, its licence, the
    version it was recorded on, its size and what is left to download), whether a downloaded
    copy is there to remove, the download when one runs or ended, and each screen's video."""
    manifest = load()
    out: dict[str, Any] = {
        "source": None,
        "licence": None,
        "licence_url": None,
        "made_on": None,
        "total_mb": 0.0,
        "left_mb": 0.0,
        "removable": _holds_files(folder(data_dir)),
        "download": download,
        "videos": [],
    }
    if manifest is None:
        return out
    left = 0
    for v in manifest.videos:
        found = [locate(data_dir, f) for f in v.files]
        left += sum(f.bytes for f, at in zip(v.files, found, strict=True) if at is None)
        installed = all(found)
        out["videos"].append(
            {
                "screen": v.screen,
                "duration_s": v.duration_s,
                "size_mb": mb(v.bytes),
                "installed": installed,
                "where": found[0][0] if installed and found[0] else None,
                "made_on": v.made_on,
                "current": v.current,
            }
        )
    out.update(
        source=manifest.source,
        licence=manifest.licence,
        licence_url=manifest.licence_url,
        made_on=manifest.made_on,
        total_mb=mb(sum(v.bytes for v in manifest.videos)),
        left_mb=mb(left),
    )
    return out


# -- downloading and removing -----------------------------------------------------------------


def set_entry(manifest: Manifest, data_dir: Path) -> ModelEntry:
    """The set as one model to the downloads: its size is what the downloaded copy holds once
    done (what the folder that comes with Wavescribe has isn't downloaded)."""
    here = shipped()
    held = sum(f.bytes for f in manifest.files if here is None or good(here / f.name, f) is None)
    return ModelEntry(
        SET_ID,
        "guide",
        "files",
        f"url:{manifest.base}",
        manifest.source,
        manifest.licence,
        manifest.licence_url,
        "default",
        False,
        ("*",),
        manifest.source,
        name=SET_NAME,
        size_gb=held / GB,
    )


class SetRegistry(ModelRegistry):
    """The set as one model to downloads.Downloads and modelfetch.run: installed when every file
    is on this Mac, downloaded file by file into the downloaded copy."""

    def __init__(self, data_dir: Path, manifest: Manifest) -> None:
        self.data_dir, self.manifest = data_dir, manifest
        super().__init__([set_entry(manifest, data_dir)], {}, models_dir=data_dir / "guides")

    def local_path(self, entry: ModelEntry) -> Path | None:
        if entry.id != SET_ID:
            return super().local_path(entry)
        here = all(locate(self.data_dir, f) for f in self.manifest.files)
        return folder(self.data_dir) if here else None

    def fetch(self, entry: ModelEntry) -> Path:
        if entry.id != SET_ID:
            return super().fetch(entry)
        target = folder(self.data_dir)
        for f in self.manifest.files:
            if locate(self.data_dir, f) is not None:
                continue
            path = target / f.name
            if path.is_symlink() or path.exists():  # not this file (another version's): replaced
                path.unlink()
            fetch_pinned(
                entry, self.manifest.url(f), f.sha256, path, what="the video", schemes=SCHEMES
            )
        return target


def child_command(data_dir: Path) -> list[str]:
    """The child process that downloads the set for the page: ``guides videos download``."""
    return [
        sys.executable,
        "-m",
        "wavescribe",
        "guides",
        "videos",
        "download",
        "--data",
        str(data_dir),
    ]


def remove_downloaded(data_dir: Path) -> int:
    """Remove the downloaded copy (never the folder that comes with Wavescribe): the bytes it
    freed. A part-file another download is writing refuses it (code ``downloading``)."""
    here = folder(data_dir)
    if here.is_symlink():
        here.unlink()
        return 0
    if not here.is_dir():
        return 0
    for part in partfiles.found(here):
        try:
            with partfiles.held(part):
                pass
        except partfiles.Busy:
            raise VideoError(DOWNLOADING, "downloading") from None
        except OSError:
            continue
    freed = 0
    for path in here.iterdir():
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(path, ignore_errors=True)
            continue
        freed += st.st_size if stat.S_ISREG(st.st_mode) else 0
        path.unlink()
    here.rmdir()
    return freed


class Videos:
    """The page's and the API's: the listing, the set's download (one, as a model's, in a child
    process), its Stop, and removing the downloaded copy."""

    def __init__(self, data_dir: Path, command: Callable[[Path], list[str]] | None = None) -> None:
        self.data_dir = data_dir
        self.command = command  # the child; ``child_command`` unless a test gives its own
        self._lock = threading.Lock()
        self._fetching: Any = None  # downloads.Downloads, made for the list it downloads

    def _job(self) -> dict[str, Any] | None:
        fetching = self._fetching
        return fetching.status().get(SET_ID) if fetching is not None else None

    def _running(self) -> bool:
        job = self._job()
        return job is not None and job["state"] in ("running", "stopping")

    def view(self) -> dict[str, Any]:
        return view(self.data_dir, self._job())

    def start(self) -> dict[str, Any]:
        """Download what of the set isn't on this Mac; the listing, with the download. Refused
        until the terms of use are accepted (code ``terms``), with no list (``not_listed``) and
        without room on the disk (``no_room``)."""
        from wavescribe.downloads import Downloads

        manifest = load()
        if manifest is None:
            raise VideoError(NOT_LISTED, "not_listed")
        with self._lock:
            if self._running():
                return self.view()
            registry = SetRegistry(self.data_dir, manifest)
            command = self.command or child_command
            self._fetching = Downloads(registry, command=lambda _id: command(self.data_dir))
            fetching = self._fetching
        if registry.local_path(registry.get(SET_ID)) is None:
            try:
                fetching.start(SET_ID)
            except ModelError as e:
                raise VideoError(str(e), "no_room") from None
        return self.view()

    def stop(self) -> dict[str, Any]:
        """Stop the download (what it finished stays for the next); the listing."""
        if not self._running():
            raise VideoError(NOT_DOWNLOADING, "not_downloading")
        self._fetching.stop(SET_ID)
        return self.view()

    def remove(self) -> dict[str, Any]:
        """Remove the downloaded copy; the listing, with ``freed_mb``. Refused while it
        downloads (code ``downloading``)."""
        if self._running():
            raise VideoError(DOWNLOADING, "downloading")
        freed = remove_downloaded(self.data_dir)
        if self._fetching is not None:
            self._fetching.forget(SET_ID)
        return {**self.view(), "freed_mb": mb(freed)}

    def close(self) -> None:
        """Stop a download still running: a child process mustn't outlive serve."""
        if self._fetching is not None:
            self._fetching.close()
