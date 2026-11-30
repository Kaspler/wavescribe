# SPDX-License-Identifier: Apache-2.0
"""Whether a downloaded Hugging Face model is whole on disk, checked without loading it.

The library counts a model as downloaded once its revision's folder exists, whatever is in it.
These checks look at the files themselves and say, in a few words, what makes the model
unusable:

- a file whose download is gone: the cache was moved or partly deleted;
- a file the registry names (``files``) that isn't there;
- a file that isn't whole: missing, or of another size than when its download finished (the
  record written then, ``record``), or weights cut short: safetensors (their header says how
  long they are) or npz (a zip, whose directory is at its end), which needs no record.

``drop_damaged`` removes such files (the link, and the repository's own copy of the bytes it
points to; bytes other repositories share stay), so the next download fetches them again rather
than taking the damaged bytes as done. Only the files the registry downloads count (``files``,
or all of them): one another program added to the same folder is its own.
"""

from __future__ import annotations

import json
import os
import zipfile
from fnmatch import fnmatch
from pathlib import Path

RECORD = "files.json"  # in the registry's own folder for the model: what a finished download had
WEIGHTS = (".safetensors", ".npz")  # weights whose length can be checked without a record
_checked: dict[tuple[str, int, int], bool] = {}  # (path, size, mtime) -> cut short


def damage(snapshot: Path, patterns: tuple[str, ...] | None, record: Path | None) -> str | None:
    """What makes the model at ``snapshot`` unusable, or None when it looks whole."""
    files = _files(snapshot, patterns)
    for rel, path in files.items():
        if path.is_symlink() and not path.exists():
            return f"{rel} is gone from the download folder"
    for pattern in patterns or ():
        if not any(fnmatch(rel, pattern) for rel in files):
            return f"{pattern} is missing"
    expected = _recorded(record, snapshot, patterns)
    for rel, size in expected.items():
        path = files.get(rel)
        if path is None:
            return f"{rel} is missing"
        if path.stat().st_size != size:
            return f"{rel} isn't whole"
    for rel, path in files.items():
        if rel.endswith(WEIGHTS) and cut_short(path):
            return f"{rel} is cut short"
    return None


def drop_damaged(
    snapshot: Path, patterns: tuple[str, ...] | None, record: Path | None
) -> list[str]:
    """Remove what ``damage`` would point at, so a download fetches it again; says which files,
    by their paths in the repository."""
    expected = _recorded(record, snapshot, patterns)
    dropped = []
    for rel, path in _files(snapshot, patterns).items():
        broken = path.is_symlink() and not path.exists()
        wrong = not broken and (
            (rel in expected and path.stat().st_size != expected[rel])
            or (rel.endswith(WEIGHTS) and cut_short(path))
        )
        if not (broken or wrong):
            continue
        if wrong and path.is_symlink():  # the repository's blob (itself a link when shared)
            (path.parent / os.readlink(path)).unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        dropped.append(rel)
    return dropped


def write_record(snapshot: Path, patterns: tuple[str, ...] | None, record: Path) -> None:
    """Note what a finished download has (each file and its size, and the revision: the
    snapshot folder's name), for ``damage`` to check."""
    found = _files(snapshot, patterns)
    files = {rel: path.stat().st_size for rel, path in found.items() if path.exists()}
    record.parent.mkdir(parents=True, exist_ok=True)
    tmp = record.with_name(record.name + ".tmp")
    tmp.write_text(json.dumps({"revision": snapshot.name, "files": files}, indent=1), "utf-8")
    os.replace(tmp, record)


def cut_short(path: Path) -> bool:
    """Whether weights are cut short: safetensors shorter than their header says (8 bytes
    giving the header's length, the header, JSON with each tensor's byte range, then the
    bytes), or an npz without the directory a zip ends with."""
    try:
        stat = path.stat()
    except OSError:
        return True
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _checked:
        if path.name.endswith(".npz"):
            _checked[key] = not zipfile.is_zipfile(path)  # reads only its end
        else:
            _checked[key] = _short(path, stat.st_size)
    return _checked[key]


def _short(path: Path, size: int) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(8)
            length = int.from_bytes(head, "little") if len(head) == 8 else 0
            if not 0 < length <= size - 8:
                return True
            header = json.loads(f.read(length))
    except (OSError, ValueError):
        return True
    ends = [
        t["data_offsets"][1]
        for name, t in header.items()
        if name != "__metadata__" and isinstance(t, dict) and len(t.get("data_offsets", ())) == 2
    ]
    return 8 + length + max(ends, default=0) > size


def _files(snapshot: Path, patterns: tuple[str, ...] | None) -> dict[str, Path]:
    """The files in the snapshot that ``patterns`` name (all with none), by their paths in the
    repository; links included, broken ones too."""
    out = {}
    for root, _dirs, names in os.walk(snapshot):
        for name in names:
            path = Path(root) / name
            rel = path.relative_to(snapshot).as_posix()
            if _wanted(rel, patterns):
                out[rel] = path
    return out


def _wanted(rel: str, patterns: tuple[str, ...] | None) -> bool:
    return not patterns or any(fnmatch(rel, pattern) for pattern in patterns)


def _recorded(
    record: Path | None, snapshot: Path, patterns: tuple[str, ...] | None
) -> dict[str, int]:
    """The files ``patterns`` name and their sizes as a finished download of this revision had
    them, or {} with no record (a download from before records were written) or one of another
    revision."""
    if record is None or not record.is_file():
        return {}
    try:
        data = json.loads(record.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if data.get("revision") != snapshot.name:
        return {}
    files = data.get("files")
    try:
        return {str(k): int(v) for k, v in files.items() if _wanted(str(k), patterns)}
    except (AttributeError, TypeError, ValueError):  # not a record of ours: as if none
        return {}
