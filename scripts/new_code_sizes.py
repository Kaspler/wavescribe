# SPDX-License-Identifier: Apache-2.0
"""The sizes scripts/check_new_code.py holds, against scripts/size_baseline.json: each function
over 80 lines and each file over 600, as long as they were when the list was written.

- A listed function may not grow past its line; a function over 80 lines not listed is new.
- A new file over 600 lines that isn't listed is held, and so is a file that grows past 800
  unless it is listed over 800: such a file may still grow, which is counted and printed.
- A file's line from 600 to 800 only says it is older, not new: it rises and falls with the
  file, up to 800.

A function's line only falls, and a file's once its split brings it under 800: a commit that
leaves one above the code it touches is held, and `check_new_code.py --write` writes the list
as measured. A commit raises the list only when it changes nothing but the lists, and then to
no more than the code measures (after a merge brought older code in); or for a move: a function
moved to another file the commit changes, or renamed in its file at the same length, or a file
renamed, takes its line along, paid by the line it leaves. The list is never removed.

Standard library only.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from new_code_lines import Change, Function, Hit

LIST = "scripts/size_baseline.json"
LISTS = frozenset({LIST, "scripts/debt_baseline.json"})  # a commit of only these raises them
FUNCTION_MAX, NEW_FILE_MAX, FILE_MAX = 80, 600, 800


@dataclass
class Sizes:
    files: dict[str, int] = field(default_factory=dict)  # path → lines, over NEW_FILE_MAX
    functions: dict[str, dict[str, int]] = field(default_factory=dict)  # path → name → lines


@dataclass
class SizeFinds:
    hits: list[Hit] = field(default_factory=list)
    grown: list[tuple[str, int, int]] = field(default_factory=list)  # listed over FILE_MAX


def parse(text: str | None) -> Sizes | None:
    if text is None:
        return None
    raw = json.loads(text)
    return Sizes(
        {str(path): int(n) for path, n in raw.get("files", {}).items()},
        {
            str(path): {str(name): int(n) for name, n in names.items()}
            for path, names in raw.get("functions", {}).items()
        },
    )


def dump(sizes: Sizes) -> str:
    raw = {
        "files": dict(sorted(sizes.files.items())),
        "functions": {p: dict(sorted(n.items())) for p, n in sorted(sizes.functions.items()) if n},
    }
    return json.dumps(raw, indent=2, ensure_ascii=False) + "\n"


def measure(texts: Mapping[str, str], functions: Mapping[str, list[Function]]) -> Sizes:
    """The list as the files measure (path → text, path → its functions)."""
    sizes = Sizes()
    for path, text in texts.items():
        if (n := len(text.splitlines())) > NEW_FILE_MAX:
            sizes.files[path] = n
        for f in functions.get(path, []):
            if f.size > FUNCTION_MAX:
                named = sizes.functions.setdefault(path, {})
                named[f.name] = max(f.size, named.get(f.name, 0))
    return sizes


def file_size(c: Change, after: str, listed: Sizes, out: SizeFinds) -> None:
    now, was = len(after.splitlines()), len((c.before or "").splitlines())
    line = listed.files.get(c.path)
    if now > FILE_MAX and (line or 0) > FILE_MAX:
        if c.before is not None and now > was:
            out.grown.append((c.path, was, now))
    elif now > FILE_MAX:
        note = f"was {was} lines, now {now}" if c.before is not None else f"{now} lines"
        out.hits.append(Hit("size-past-file-max", c.path, 1, note))
    elif now > NEW_FILE_MAX and c.before is None and line is None:
        out.hits.append(Hit("size-new-file", c.path, 1, f"{now} lines"))
    if line is not None and line > FILE_MAX >= now:  # its split: lower it, or it may grow back
        out.hits.append(Hit("size-list-above", c.path, 1, f"listed at {line} lines, now {now}"))


def function_sizes(
    c: Change, now: list[Function], listed: Mapping[str, int], gone: Mapping[str, list[str]]
) -> list[Hit]:
    hits, biggest, first = [], {}, {}
    for f in now:
        biggest[f.name] = max(f.size, biggest.get(f.name, 0))
        first.setdefault(f.name, f.line)
        line = listed.get(f.name)
        if f.size <= FUNCTION_MAX or (line is not None and f.size <= line):
            continue
        if line is not None:
            note = f"{f.name}: listed at {line} lines, now {f.size}"
            hits.append(Hit("size-function-grew", c.path, f.line, note))
            continue
        moved = [g for g in gone.get(f.name, []) if g != c.path]
        note = f"{f.name}: {f.size} lines"
        if moved:
            note += f"; listed in {moved[0]}: `--write` moves its line"
        hits.append(Hit("size-new-function", c.path, f.line, note))
    for name, size in listed.items():
        if (has := biggest.get(name, 0)) < size:
            note = f"{name}: listed at {size} lines, now {has or 'gone'}"
            hits.append(Hit("size-list-above", c.path, first.get(name, 1), note))
    return hits


def size_hits(
    found: list[Change], functions: Mapping[str, list[Function]], listed: Sizes
) -> SizeFinds:
    """What the change makes too big against the list; the lines it leaves above the code (a
    function's, or a file's it brings under the max); and the files listed over the max it
    grows (counted only)."""
    out = SizeFinds()
    gone: dict[str, list[str]] = {}  # name → the files the change takes a listed function from
    for c in found:
        here = {f.name for f in functions.get(c.path, [])} if c.after is not None else set()
        for name in listed.functions.get(c.was, {}):
            if c.was != c.path or name not in here:
                gone.setdefault(name, []).append(c.was)
    for c in found:
        if c.after is None:
            if c.path in listed.files or c.path in listed.functions:
                out.hits.append(Hit("size-list-above", c.path, 1, "removed, and still listed"))
        elif c.was != c.path and (c.was in listed.files or c.was in listed.functions):
            out.hits.append(Hit("size-old-name", c.path, 1, f"listed as {c.was}"))
        else:
            file_size(c, c.after, listed, out)
            mine = listed.functions.get(c.path, {})
            out.hits += function_sizes(c, functions.get(c.path, []), mine, gone)
    return out


def raises(
    before: Sizes, after: Sizes, changed: frozenset[str], renamed: Mapping[str, str], new: set[str]
) -> list[str]:
    """What ``after`` lists beyond ``before`` in a commit that changes more than the lists: a
    function listed higher, or anew unless the commit drops a line for it from a file it
    changes, at least as long: the same name (moved, or its file renamed), or the same length in
    the same file (renamed); a file listed past FILE_MAX anew; a file the commit adds, listed."""
    dropped = [
        (path, name, n)
        for path, names in before.functions.items()
        if path in changed
        for name, n in names.items()
        if after.functions.get(path, {}).get(name) is None
    ]
    found = []
    for path, names in sorted(after.functions.items()):
        for name, n in sorted(names.items()):
            was = before.functions.get(path, {}).get(name)
            if was is not None and n <= was:
                continue
            pays = (d for d in dropped if (d[1] == name and d[2] >= n) or (d[0], d[2]) == (path, n))
            pay = next(pays, None)
            if was is None and pay is not None:
                dropped.remove(pay)
                continue
            found.append(f"{path} {name} ({'not listed' if was is None else was} → {n} lines)")
    for path, n in sorted(after.files.items()):
        was = before.files.get(path, before.files.get(renamed.get(path, ""), 0))
        if n > FILE_MAX >= was or (path in new and not was):
            found.append(f"{path} ({was or 'not listed'} → {n} lines)")
    return found


def above(before: Sizes, after: Sizes, now: Sizes) -> list[str]:
    """Each line ``after`` raises or adds over ``before`` past what the code measures (``now``):
    what a commit of only the lists may not do."""
    found = []
    for path, names in sorted(after.functions.items()):
        for name, n in sorted(names.items()):
            has = now.functions.get(path, {}).get(name, 0)
            if n > before.functions.get(path, {}).get(name, 0) and n > has:
                found.append(f"{path} {name} ({n} lines, measured {has or 'none'})")
    for path, n in sorted(after.files.items()):
        has = now.files.get(path, 0)
        if n > before.files.get(path, 0) and n > has:
            found.append(f"{path} ({n} lines, measured {has or 'under the list'})")
    return found
