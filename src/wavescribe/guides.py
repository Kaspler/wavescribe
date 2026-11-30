# SPDX-License-Identifier: Apache-2.0
"""The user guides that come with Wavescribe, so they read with no internet.

``GUIDES`` is the one list of them: tracked files from ``docs/``, in the order a reader gets
them, each for an ``audience`` (``starting``: a person starting out; ``developers``: a program or
a person who builds on Wavescribe). Nothing else in ``docs/`` is ever listed or served. One entry
is a guide a packaged build adds to the package itself (``tracked=False``): it isn't in ``docs/``,
it is read from the package's folder only, and where it isn't there it isn't listed.

Where a guide is read from (``locate``): ``wavescribe/docs/<file>`` in an installed package
(``force-include`` in ``pyproject.toml`` puts each there, with any image it references), else
``docs/<file>`` in the Wavescribe folder the package runs from, as ``home.packaged`` does for
the examples.

``read`` gives a guide's Markdown, unchanged, with its title (its first ``# `` heading) and its
sections (each ``##`` and ``###`` heading, with the anchor GitHub gives it, so a link such as
``RADIO.md#looking-around`` names the same section here). A file is read once and kept until
its modification time or size changes. ``image`` gives an image a guide references, and only
such an image. No network, ever.
"""

from __future__ import annotations

import html
import re
import threading
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote

FOLDER = "docs"  # the package's folder of guides, in an installed package


@dataclass(frozen=True)
class Guide:
    id: str
    file: str  # its name in docs/ and in the package's docs/
    audience: str  # "starting" or "developers"
    tracked: bool = True  # False: added to the package by a packaged build, not in docs/


GUIDES = (
    Guide("mac-app", "MAC_APP.md", "starting", tracked=False),
    Guide("getting-started", "GETTING_STARTED.md", "starting"),
    Guide("features", "FEATURES.md", "starting"),  # everything it does, one line each
    Guide("hardware", "HARDWARE.md", "starting"),
    Guide("radio", "RADIO.md", "starting"),
    Guide("terms", "TERMS.md", "starting"),  # the terms of use (terms.py)
    Guide("feed", "FEED.md", "developers"),
    Guide("commands", "COMMANDS.md", "developers"),
    Guide("models", "MODELS.md", "developers"),
    Guide("licensing", "LICENSING.md", "developers"),
    Guide("agent-tools", "AGENT_TOOLS.md", "developers"),
    Guide("api", "API.md", "developers"),
)
BY_ID = {g.id: g for g in GUIDES}
UNTRACKED = {g.file for g in GUIDES if not g.tracked}

# The images a guide may show, by extension.
IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "webp": "image/webp",
}

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
CLOSING = re.compile(r"(?:^|[ \t]+)#+$")  # an ATX heading's optional closing #s
CODE_SPAN = re.compile(r"(`+)(.+?)\1")
IMAGE_MD = re.compile(r"!\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)")
IMAGE_HTML = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE)


def roots() -> list[Path]:
    """The folders guides are read from, in order: the package's ``docs/``, and in a
    Wavescribe folder its ``docs/``."""
    from wavescribe.invocation import is_checkout

    package = Path(__file__).resolve().parent
    places = [package / FOLDER]
    if is_checkout(package):
        places.append(package.parent.parent / "docs")
    return places


def locate(name: str) -> tuple[Path, Path] | None:
    """(the folder, the file) for ``name`` relative to the guides (a guide's file, or an image
    it references): the first folder of ``roots`` that has it, or None."""
    for root in roots():
        file = root / name
        if file.is_file():
            return root, file
    return None


# -- headings and anchors ------------------------------------------------------------------


def plain(text: str) -> str:
    """A heading's text as it reads: code spans keep their content without the backticks;
    links keep their words, images, HTML tags, emphasis and backslash escapes go."""
    out = []
    last = 0
    for m in CODE_SPAN.finditer(text):
        out.append(_plain_inline(text[last : m.start()]))
        code = m[2]
        if code.startswith(" ") and code.endswith(" ") and code.strip():
            code = code[1:-1]
        out.append(code)
        last = m.end()
    out.append(_plain_inline(text[last:]))
    return "".join(out).strip()


def _plain_inline(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # an image has no text
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # a link reads as its words
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(?<!\w)(\*{1,3}|_{1,3})(\S(?:.*?\S)?)\1(?!\w)", r"\2", text)
    text = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)
    return html.unescape(text)


def slug(text: str) -> str:
    """GitHub's anchor for a heading that reads ``text``: lower case; letters (any script),
    marks, digits, ``_`` and ``-`` kept, every other character dropped, each space a ``-``."""
    kept = []
    for ch in text.lower():
        category = unicodedata.category(ch)
        if ch == " ":
            kept.append("-")
        elif ch == "-" or category[0] in "LMN" or category == "Pc":  # Pc: "_" and its kin
            kept.append(ch)
    return "".join(kept)


def outside_code(markdown: str) -> Iterator[str]:
    """The lines of ``markdown`` that aren't in a fenced code block (``` or ~~~)."""
    fence: str | None = None
    for line in markdown.splitlines():
        if fence is not None:
            closing = line.strip()
            if closing.startswith(fence[0] * len(fence)) and set(closing) == {fence[0]}:
                fence = None
            continue
        opening = FENCE.match(line)
        if opening and not (opening[1][0] == "`" and "`" in opening[2]):
            fence = opening[1]
            continue
        yield line


def headings(markdown: str) -> list[tuple[int, str]]:
    """Every ATX heading outside fenced code, as (level, text as it reads), in order."""
    found: list[tuple[int, str]] = []
    for line in outside_code(markdown):
        m = HEADING.match(line)
        if m:
            found.append((len(m[1]), plain(CLOSING.sub("", m[2] or ""))))
    return found


def outline(markdown: str) -> tuple[str | None, list[dict[str, Any]]]:
    """(the title: the first ``# `` heading, or None; the ``##`` and ``###`` sections as
    ``{"anchor", "title", "level"}``). Anchors count every heading, as GitHub's do: a repeated
    one gets ``-1``, ``-2``."""
    title = None
    sections = []
    seen: dict[str, int] = {}
    for level, text in headings(markdown):
        anchor = _unique(slug(text), seen)
        if level == 1 and title is None:
            title = text
        if level in (2, 3):
            sections.append({"anchor": anchor, "title": text, "level": level})
    return title, sections


def _unique(anchor: str, seen: dict[str, int]) -> str:
    original = anchor
    while anchor in seen:
        seen[original] += 1
        anchor = f"{original}-{seen[original]}"
    seen[anchor] = 0
    return anchor


# -- images --------------------------------------------------------------------------------


def images(markdown: str) -> list[str]:
    """The images ``markdown`` shows, outside code, as written: ``![…](src)`` and
    ``<img src>``."""
    found = []
    for line in outside_code(markdown):
        line = CODE_SPAN.sub("", line)  # `![…](path)` in a sentence shows nothing
        found += [m[1].strip("<>") for m in IMAGE_MD.finditer(line)]
        found += [m[1].strip("\"'") for m in IMAGE_HTML.finditer(line)]
    return found


def relative(src: str) -> str | None:
    """``src`` as a path inside the guides' folder (``img/a.png``), or None when it isn't one:
    an address, an absolute path, one that climbs out with ``..``, or not an image type."""
    path = unquote(src.split("#", 1)[0].split("?", 1)[0])
    if not path or "\\" in path or "\x00" in path or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path):
        return None
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    parts = [p for p in pure.parts if p != "."]
    if not parts or pure.suffix.lower().lstrip(".") not in IMAGE_TYPES:
        return None
    return "/".join(parts)


# -- reading, once per change --------------------------------------------------------------


@dataclass(frozen=True)
class _Read:
    stamp: tuple[str, int, int]  # path, modification time, size
    data: Any


_cache: dict[str, _Read] = {}
_lock = threading.Lock()


def _cached(name: str, parse: Any) -> Any:
    """``parse(path)`` for the guides' ``name``, kept until the file changes; None when no
    folder has it, or when only a Wavescribe folder has a guide that isn't tracked."""
    found = locate(name)
    if found is None or (name in UNTRACKED and found[0] != roots()[0]):
        return None
    _, file = found
    try:
        st = file.stat()
    except OSError:
        return None
    stamp = (str(file), st.st_mtime_ns, st.st_size)
    with _lock:
        kept = _cache.get(name)
        if kept is not None and kept.stamp == stamp:
            return kept.data
    data = parse(file)
    with _lock:
        _cache[name] = _Read(stamp, data)
    return data


def _parse_guide(file: Path) -> dict[str, Any]:
    markdown = file.read_text(encoding="utf-8")
    title, sections = outline(markdown)
    shown = {r for src in images(markdown) if (r := relative(src)) is not None}
    return {"markdown": markdown, "title": title, "sections": sections, "images": shown}


def read(guide_id: str) -> dict[str, Any] | None:
    """``{"id", "file", "title", "audience", "markdown", "sections"}`` for one guide, or None
    for an id not in ``GUIDES`` or a file that isn't there."""
    guide = BY_ID.get(guide_id)
    if guide is None:
        return None
    parsed = _cached(guide.file, _parse_guide)
    if parsed is None:
        return None
    return {
        "id": guide.id,
        "file": guide.file,
        "title": parsed["title"] or guide.id,
        "audience": guide.audience,
        "markdown": parsed["markdown"],
        "sections": parsed["sections"],
    }


def index() -> list[dict[str, Any]]:
    """Every guide that is there, in ``GUIDES`` order, without its Markdown."""
    out = []
    for guide in GUIDES:
        one = read(guide.id)
        if one is not None:
            out.append({k: v for k, v in one.items() if k != "markdown"})
    return out


def image(guide_id: str, src: str) -> tuple[bytes, str] | None:
    """(the bytes, the media type) of an image the guide ``guide_id`` references as ``src``
    (relative to it), or None: an unknown guide, a path that isn't a referenced image, or one
    that resolves outside the guides' folder."""
    guide = BY_ID.get(guide_id)
    name = relative(src)
    if guide is None or name is None:
        return None
    parsed = _cached(guide.file, _parse_guide)
    if parsed is None or name not in parsed["images"]:
        return None
    found = locate(name)
    if found is None:
        return None
    root, file = found
    if not file.resolve().is_relative_to(root.resolve()):  # a link that points out
        return None
    data = _cached(name, lambda f: f.read_bytes())
    if data is None:
        return None
    return data, IMAGE_TYPES[PurePosixPath(name).suffix.lower().lstrip(".")]
