# SPDX-License-Identifier: Apache-2.0
"""Files Wavescribe couldn't read as it started, and what it did instead: the rest still starts.

Two kinds, treated apart:
- **Written by a person** (the stations file, alerts.toml, models.local.toml): never moved,
  renamed or rewritten. Wavescribe starts without what it holds and says which file and which
  line is wrong, in plain words; it is read again at the next start. Until then it is the
  hub's ``problem`` (web/server.py ``condition_now``): the header, Health, ``/api/hello`` and
  ``/api/v1/status`` say it.
- **Written by Wavescribe** (config/ui.toml, the licences accepted, what the radio heard): set
  aside as a dated copy beside it, and started afresh. Starting afresh is always the cautious
  side: no confirmations and no accepted terms or licences, so everything clamps to the
  defaults and is asked again, never the opposite. It is said once (``set_aside``: Health,
  ``/api/state``, ``/api/v1/health`` and serve's first lines), naming the copy.

Each is named in words (``name``: "the settings file"), and says what setting it aside asks
again (``asks_again``, from ``ASKS``), so the page can lead there.

One serve process notes them here (``note``), as it starts; ``view`` is what is said."""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from wavescribe.log import event

log = logging.getLogger(__name__)

_lock = threading.Lock()
# file -> {"file", "name", "said", "by_hand", "copy" (where it was set aside, or None),
#          "asks_again", "at"}
NOTED: dict[str, dict[str, Any]] = {}
# What starting a file afresh can ask again: the first start's steps, the terms of use, the
# radio's confirmations, the models' licences.
ASKS = ("setup", "terms", "confirmations", "licences")

_WHERE = re.compile(r"^(?P<what>.*?)\s*\(at line (?P<line>\d+), column (?P<col>\d+)\)\s*$")
_END = re.compile(r"^(?P<what>.*?)\s*\(at end of document\)\s*$")


def mistake(e: BaseException, path: Path | None = None) -> tuple[int | None, str]:
    """The line a parser stopped at (None: not known) and what it said, without its position
    or the file's name (said apart)."""
    text = str(e).strip()
    if path is not None and text.startswith(str(path)):
        text = text[len(str(path)) :].lstrip(": ")
    line = getattr(e, "lineno", None)
    if m := _WHERE.match(text):
        return int(m["line"]), m["what"]
    if m := _END.match(text):
        return None, f"{m['what']} at the end of the file"
    return (line if isinstance(line, int) else None), text


def by_hand(path: Path, e: BaseException, what: str, *, name: str) -> str:
    """The sentence for a file a person writes that couldn't be read: which file, which line,
    what Wavescribe does without it (``what``), and what to do. Noted as it is said, with the
    file in words (``name``). It asks nothing again: it is left as it is."""
    line, words = mistake(e, path)
    where = f"Line {line} of {path}" if line else str(path)
    said = (
        f"{where} can't be read ({words}), so {what}. The file is left as it is: correct "
        f"it, then start Wavescribe again."
    )
    note(path, said, by_hand=True, name=name)
    return said


def set_aside(
    path: Path, e: BaseException, what: str, *, name: str, asks_again: tuple[str, ...] = ()
) -> Path | None:
    """A file Wavescribe writes that couldn't be read, moved aside as a dated copy beside it
    (None: it couldn't be moved, and is left; it is written afresh all the same). Noted, with
    the file in words (``name``) and what starting it afresh asks again (``asks_again``, from
    ``ASKS``)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = path.with_name(f"{path.stem}.damaged-{stamp}{path.suffix}")
    try:
        path.rename(copy)
    except OSError:
        copy = None
    line, words = mistake(e, path)
    where = f" (line {line}: {words})" if line else f" ({words})"
    kept = f" A copy is kept as {copy}." if copy else ""
    said = f"{path} was damaged{where}, so {what}.{kept}"
    note(path, said, copy, by_hand=False, name=name, asks_again=asks_again)
    return copy


def note(
    path: Path,
    said: str,
    copy: Path | None = None,
    *,
    by_hand: bool,
    name: str,
    asks_again: tuple[str, ...] = (),
) -> None:
    unknown = set(asks_again) - set(ASKS)
    if unknown:
        raise ValueError(f"asks_again: {sorted(unknown)} isn't one of {ASKS}")
    with _lock:
        if (NOTED.get(str(path)) or {}).get("said") == said:
            return  # read again (a page change re-reads alerts.toml): said once
        NOTED[str(path)] = {
            "file": str(path),
            "name": name,
            "said": said,
            "by_hand": by_hand,
            "copy": str(copy) if copy else None,
            "asks_again": [a for a in ASKS if a in asks_again],
            "at": time.time(),
        }
    event(
        log,
        "file_damaged",
        level=logging.WARNING,
        file=str(path),
        copy=str(copy) if copy else None,
        said=said,
    )


def view() -> list[dict[str, Any]]:
    """Every file noted, oldest first: ``file``, ``name`` (the file in words), ``said``,
    ``by_hand`` (a person's file, left as it is), ``copy`` (where one Wavescribe writes was set
    aside), ``asks_again`` (what starting it afresh asks again, in ``ASKS``' order: empty for
    the rest) and ``at``."""
    with _lock:
        return sorted((dict(v) for v in NOTED.values()), key=lambda v: v["at"])


def problem() -> str | None:
    """The first file a person writes that wasn't read (they stay wrong until it is corrected),
    with how many more: the hub's ``problem``. Files set aside aren't one: they started afresh."""
    left = [v for v in view() if v["by_hand"]]
    if not left:
        return None
    more = f" (and {len(left) - 1} more)" if len(left) > 1 else ""
    return left[0]["said"] + more


def clear() -> None:
    """Forget what was noted (a new serve in the same process: the tests)."""
    with _lock:
        NOTED.clear()
