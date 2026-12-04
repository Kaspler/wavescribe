#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What a change adds is held at once to CONTRIBUTING.md's rules for new code ("New code");
older code is counted by scripts/check_debt.py and only has to fall.

On the lines a change adds (a line it moves from elsewhere isn't new, but to a Python rule it
didn't break there): in Python, no `Any` but `dict[str, Any]`, no `cast()`, no blind `except`,
annotations on each new or changed function, no new module-level state, no ignore without its
reason; in the page, no `any` or `Any`, no `as` but `as const`, no non-null `!`, no directive
without its reason; in the Mac app's shell, no force unwrap, `try!` or `as!`; anywhere, no
waiver for a whole file. Sizes are held against
scripts/size_baseline.json (scripts/new_code_sizes.py). Each rule's words are in
scripts/new_code_rules.toml. A line that must break a rule ends with a comment that starts
`allowed: <why, in words>`; each one accepted, and each ignore or directive with its reason,
is printed.

    python3 scripts/check_new_code.py              # the staged commit (the pre-commit hook)
    python3 scripts/check_new_code.py --base REV   # what HEAD adds since it left REV (CI)
    python3 scripts/check_new_code.py --write      # write the size list as measured

Standard library only. The page's rules run node with the page's packages (Vite's
`parseSync`, its own parser), so a change to the page needs `npm ci --prefix frontend` first.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from new_code_lines import (
    TYPED,
    Change,
    Function,
    Hit,
    PageToolsMissing,
    page_hits,
    py_comments,
    py_functions,
    python_hits,
    scan_page,
    swift_code,
    swift_hits,
    worded,
)
from new_code_sizes import (
    FILE_MAX,
    FUNCTION_MAX,
    LIST,
    LISTS,
    NEW_FILE_MAX,
    Sizes,
    above,
    dump,
    measure,
    parse,
    raises,
    size_hits,
)
from tree_at import last_before, texts_at

ROOT = Path(__file__).resolve().parent.parent
WHERE = 'CONTRIBUTING.md, "New code"'
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
GENERATED = frozenset({"frontend/src/lib/api-types.ts"})
PAGE = (".ts", ".tsx", ".mjs", ".js")
WATCHED = (".py", ".swift", *PAGE)
MARKER = re.compile(r"(?:^|#|//)[\s*/]*allowed:(.*)")  # a comment that starts with it
BLIND = re.compile(r"#\s*noqa:[A-Z\d,\s]*\b(?:BLE001|E722)\b")
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Rule:
    title: str  # what breaks it
    why: str  # in one line
    fixes: tuple[str, ...]  # the preferred first
    allowed: str  # what is still fine
    tests: str = "count"  # in tests: "count", "hold" or "skip"
    marked: bool = True  # whether `allowed: <why>` at the line's end lifts it


RULES_FILE = Path(__file__).resolve().with_name("new_code_rules.toml")


def load_rules(text: str) -> dict[str, Rule]:
    """The rules' words, from scripts/new_code_rules.toml, with the sizes put in."""
    sizes = {"function_max": FUNCTION_MAX, "new_file_max": NEW_FILE_MAX, "file_max": FILE_MAX}
    for name, size in sizes.items():
        text = text.replace(f"{{{name}}}", str(size))
    return {
        key: Rule(
            str(raw["title"]),
            str(raw["why"]),
            tuple(str(fix) for fix in raw["fixes"]),
            str(raw["allowed"]),
            str(raw.get("tests", "count")),
            bool(raw.get("marked", True)),
        )
        for key, raw in tomllib.loads(text).items()
    }


RULES = load_rules(RULES_FILE.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Diff:
    changes: list[Change]  # the files the rules look at
    rows: list[tuple[str, str, str]]  # every file it touches: status, path before, path after
    listed: Sizes  # the size list it is held to
    faults: Taken  # what the rules for Python find on the lines it removes


@dataclass
class Found:
    blocked: list[Hit] = field(default_factory=list)
    counted: list[Hit] = field(default_factory=list)
    accepted: list[tuple[Hit, str]] = field(default_factory=list)
    unworded: set[Hit] = field(default_factory=set)  # `allowed:` with no reason in words
    grown: list[tuple[str, int, int]] = field(default_factory=list)  # listed over the max
    raised: list[str] = field(default_factory=list)  # the size list raised
    lines: dict[str, list[str]] = field(default_factory=dict)


def in_tests(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith(("tests/", "frontend/tests/", "frontend/flows/"))
        or "/Tests/" in path
        or name.startswith("test_")
        or name == "conftest.py"
    )


# ---- what the change adds ----


def git(root: Path, *args: str) -> str:
    run = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args], cwd=root, capture_output=True, check=True
    )
    return run.stdout.decode("utf-8", "replace")


def show(root: Path, rev: str, path: str) -> str | None:
    """``path`` at ``rev`` ("" for the index), or None where it isn't."""
    try:
        return git(root, "show", f"{rev}:{path}")
    except subprocess.CalledProcessError:
        return None


def diff_lines(diff: str) -> tuple[dict[str, set[int]], dict[str, dict[int, str]]]:
    """Path → the numbers of the lines a `git diff -U0` adds to it; and path → the lines it
    removes from it, by their number there, stripped."""
    added: dict[str, set[int]] = {}
    removed: dict[str, dict[int, str]] = {}
    path = gone = None
    at = old = new = 0  # the next removed line's number; the lines of the hunk still to pass
    for line in diff.splitlines():
        if old or new:
            if line.startswith("-"):
                old -= 1
                removed.setdefault(gone or "", {})[at] = line[1:].strip()
                at += 1
            elif line.startswith("+"):
                new -= 1
        elif line.startswith("--- "):
            gone = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif m := HUNK.match(line):
            at, old = int(m[1]), int(m[2] if m[2] is not None else 1)
            start, new = int(m[3]), int(m[4] if m[4] is not None else 1)
            if path is not None:
                added.setdefault(path, set()).update(range(start, start + new))
    return added, removed


def looked_at(path: str) -> bool:
    return path.endswith(WATCHED) and "node_modules/" not in path and path not in GENERATED


@dataclass
class Taken:
    """What a change removes from the files the rules look at, which pays for what it adds: code
    that moved isn't new. What a test lost pays only for a test's."""

    code: Counter[Hashable] = field(default_factory=Counter)
    tests: Counter[Hashable] = field(default_factory=Counter)

    def add(self, path: str, keys: Iterable[Hashable]) -> None:
        (self.tests if in_tests(path) else self.code).update(keys)

    def pay(self, path: str, key: Hashable) -> bool:
        pools = (self.tests, self.code) if in_tests(path) else (self.code,)
        pool = next((p for p in pools if p[key] > 0), None)
        if pool is not None:
            pool[key] -= 1
        return pool is not None


def unmoved(lines: Taken, path: str, after: str, written: frozenset[int]) -> frozenset[int]:
    """The lines written that no line taken pays for."""
    text = after.splitlines()
    kept = set()
    for n in sorted(written):
        line = text[n - 1].strip() if n <= len(text) else ""
        if not (line and lines.pay(path, line)):
            kept.add(n)
    return frozenset(kept)


def python_faults(path: str, before: str, gone: Mapping[int, str]) -> Iterable[Hashable]:
    """What the rules for Python find on the lines a change removes from ``before``: the rule
    and the line, stripped."""
    lines = frozenset(gone)
    return (
        (h.rule, gone[h.line]) for h in python_hits(path, before, lines, lines) if h.line in gone
    )


def python_finds(c: Change, after: str, faults: Taken) -> list[Hit]:
    """The rules' finds on the lines a change adds to a Python file. On a line it moved, a find
    stands unless the same rule found the same line where it came from: a broad `except` whose
    log stayed behind, or a function's local container now at module level, is new."""
    new = python_hits(c.path, after, c.added, c.written)
    seen = {(h.rule, h.line, h.note) for h in new}
    lines = after.splitlines()
    for h in python_hits(c.path, after, c.written, c.written):
        key = (h.rule, lines[h.line - 1].strip())
        if (h.rule, h.line, h.note) not in seen and not faults.pay(c.path, key):
            new.append(h)
    return new


def statuses(root: Path, *against: str) -> list[tuple[str, str, str]]:
    fields = git(root, "diff", "-M", "--name-status", "-z", *against).split("\0")
    rows, i = [], 0
    while i < len(fields) - 1 and fields[i]:
        status, was = fields[i][0], fields[i + 1]
        path = fields[i + 2] if status in "RC" else was
        i += 3 if status in "RC" else 2
        rows.append((status, was, path))
    return rows


def changes(root: Path, base: str | None) -> Diff:
    """The files a change touches: the staged commit, or what HEAD adds since it left ``base``."""
    if base is None:
        old = "HEAD" if show(root, "HEAD", "") is not None else EMPTY_TREE
        against, new = ["--cached", old], ""
    else:
        old = git(root, "merge-base", base, "HEAD").strip()
        against, new = [old, "HEAD"], "HEAD"
    rows = statuses(root, *against)
    diff = git(root, "diff", "-M", "-U0", "--no-color", "--no-ext-diff", *against)
    added, removed = diff_lines(diff)
    moved, faults = Taken(), Taken()
    for path, gone in removed.items():
        if not looked_at(path):
            continue
        moved.add(path, gone.values())
        if path.endswith(".py") and (before := show(root, old, path)) is not None:
            faults.add(path, python_faults(path, before, gone))
    found = []
    for status, was, path in rows:
        if not looked_at(path):
            continue
        before = None if status in "AC" else show(root, old, was)
        after = None if status == "D" else show(root, new, path)
        written = frozenset(added.get(path, ()))
        kept = unmoved(moved, path, after or "", written)
        found.append(Change(path, was if status == "R" else path, before, after, kept, written))
    return Diff(found, rows, parse(show(root, new, LIST)) or Sizes(), faults)


def measured(root: Path, texts: Mapping[str, str]) -> Sizes:
    """The size list as ``texts`` (path → text) measure."""
    page = {p: (p, t) for p, t in texts.items() if p.startswith("frontend/") and p.endswith(TYPED)}
    scans = scan_page(root, page) if page else {}
    functions = {p: py_functions(t) for p, t in texts.items() if p.endswith(".py")}
    functions |= {p: scan.functions for p, scan in scans.items()}
    return measure(texts, functions)


def list_held(
    root: Path, who: str, rev: str, parent: str, rows: list[tuple[str, str, str]]
) -> list[str]:
    """The size list as commit ``rev`` ("" the index) leaves it against ``parent``'s, or the
    last one its history had: never removed; raised only by a move, or in a commit of only the
    lists, to no more than the code measures there."""
    was = show(root, parent, LIST) or last_before(root, parent, LIST)
    paths = frozenset(p for _, old, path in rows for p in (old, path))
    if was is None or LIST not in paths:
        return []  # it begins here, or the commit leaves it
    now = show(root, rev, LIST)
    if now is None:
        return [
            f"{who} removes {LIST}. Keep it, and write it as the code measures with "
            "`python3 scripts/check_new_code.py --write`."
        ]
    before, after = parse(was) or Sizes(), parse(now) or Sizes()
    if paths <= LISTS:
        over = above(before, after, measured(root, texts_at(root, rev, looked_at)))
        if not over:
            return []
        return [
            f"{who} raises {LIST} above what the code measures, for {'; '.join(over)}. A "
            "commit of only the lists writes them as measured: "
            "`python3 scripts/check_new_code.py --write`."
        ]
    renamed = {path: old for status, old, path in rows if status == "R"}
    new = {path for status, _, path in rows if status in "AC"}
    up = raises(before, after, paths, renamed, new)
    if not up:
        return []
    return [
        f"{who} raises {LIST} for {'; '.join(up)} and changes more than it. A function's line "
        "only falls. After a merge or a pick brought older code in, raise the lines in a commit "
        "that changes only the lists (`python3 scripts/check_new_code.py --write`, subject "
        "`debt: baseline after <what landed>`)."
    ]


def list_raised(root: Path, base: str | None, diff: Diff) -> list[str]:
    """The hook: the staged list against HEAD's. CI: each commit of the range against its
    parent, as the hook held it; a pick or a fast-forward ran no hook."""
    if base is None:
        return list_held(root, "The commit", "", "HEAD", diff.rows)
    found = []
    start = git(root, "merge-base", base, "HEAD").strip()
    for commit in git(root, "rev-list", "--reverse", "--no-merges", f"{start}..HEAD").split():
        rows = statuses(root, f"{commit}^", commit)
        found += list_held(root, f"Commit {commit[:9]}", commit, f"{commit}^", rows)
    return found


# ---- judging and saying ----


def marker(texts: list[str], rule: str) -> str | None:
    """The reason a line's comments give for breaking ``rule``, or None for none given."""
    for text in texts:
        if m := MARKER.search(text):
            return m[1]
        if rule == "py-except" and (m := BLIND.search(text)):
            return text[m.end() :]
    return None


def judge(hits: list[Hit], comments: Mapping[str, Mapping[int, list[str]]], found: Found) -> None:
    """Each hit accepted (its reason in words: an ignore's or a directive's own, or the line's
    `allowed:`), counted (in tests) or held."""
    for hit in hits:
        rule, test = RULES[hit.rule], in_tests(hit.path)
        if test and rule.tests == "skip":
            continue
        reason = hit.reason
        if reason is None and rule.marked:
            reason = marker(comments.get(hit.path, {}).get(hit.line, []), hit.rule)
        if reason is not None and worded(reason):
            found.accepted.append((hit, reason.strip()))
        elif test and rule.tests == "count":
            found.counted.append(hit)
        else:
            found.blocked.append(hit)
            if reason is not None and hit.reason is None:
                found.unworded.add(hit)


def check(root: Path, base: str | None) -> Found:
    found, hits = Found(), []
    diff = changes(root, base)
    page = {
        c.path: (c.path, c.after)
        for c in diff.changes
        if c.after is not None and c.path.startswith("frontend/") and c.path.endswith(PAGE)
    }
    scans = scan_page(root, page) if page else {}
    comments: dict[str, Mapping[int, list[str]]] = {}
    functions: dict[str, list[Function]] = {}
    for c in diff.changes:
        if c.after is None:
            continue
        found.lines[c.path] = c.after.splitlines()
        if c.path.endswith(".py"):
            hits += python_finds(c, c.after, diff.faults)
            comments[c.path] = py_comments(c.after)
            functions[c.path] = py_functions(c.after)
        elif c.path.endswith(".swift") and c.path.startswith("macos/"):
            code, comments[c.path] = swift_code(c.after)
            hits += swift_hits(c.path, code, c.added)
        elif (scan := scans.get(c.path)) is not None:
            hits += page_hits(c.path, scan, c.added, c.written)
            comments[c.path] = scan.comments
            functions[c.path] = scan.functions if c.path.endswith(TYPED) else []
    sizes = size_hits(diff.changes, functions, diff.listed)
    found.grown = sizes.grown
    judge(hits + sizes.hits, comments, found)
    found.raised = list_raised(root, base, diff)
    return found


def shown(found: Found, hit: Hit, times: int) -> str:
    """A line the rule holds: where, what it says (or the note), and how often it breaks it."""
    lines = found.lines.get(hit.path, [])
    text = lines[hit.line - 1].strip() if 0 < hit.line <= len(lines) else ""
    said = hit.note if hit.rule.startswith(("size-", "py-annotations")) else text[:90]
    said += f"   ({times} on this line)" if times > 1 else ""
    if hit in found.unworded:
        said += "   <- `allowed:` needs its reason in words"
    return f"     {hit.path}:{hit.line}  {said}"


def problems(found: Found) -> list[str]:
    """One instruction for each rule broken: where, why, how to fix it, what is still fine."""
    out = []
    for key, rule in RULES.items():
        hits = sorted((h for h in found.blocked if h.rule == key), key=lambda h: (h.path, h.line))
        if not hits:
            continue
        lines = [f"{rule.title[0].upper()}{rule.title[1:]}, {len(hits)} ({WHERE}):"]
        times = Counter((h.path, h.line) for h in hits)
        first = {(h.path, h.line): h for h in reversed(hits)}
        lines += [shown(found, first[where], n) for where, n in times.items()]
        lines += [f"   Why: {rule.why}", "   Fix, the first that fits:"]
        lines += [f"     {n}. {fix}" for n, fix in enumerate(rule.fixes, 1)]
        lines.append(f"   Still fine: {rule.allowed}")
        out.append("\n".join(lines))
    return out + found.raised


def notes(found: Found, who: str) -> list[str]:
    """What is said whether or not the change is held: exceptions, tests, big files grown."""
    out = []
    if found.accepted:
        out.append(f"Exceptions accepted by scripts/check_new_code.py, {len(found.accepted)}:")
        out += [
            f"  {h.path}:{h.line}  {RULES[h.rule].title if h.reason is None else h.note}: {why}"
            for h, why in found.accepted
        ]
    if found.counted:
        each = Counter(RULES[h.rule].title for h in found.counted)
        out.append(
            f"In tests, {len(found.counted)} new lines break a rule, counted and not held: "
            + "; ".join(f"{title} {n}" for title, n in each.items())
            + "."
        )
    if found.grown:
        more = sum(now - was for _, was, now in found.grown)
        files = ", ".join(f"{p} +{now - was} (now {now:,})" for p, was, now in found.grown)
        out.append(
            f"{who} grows {len(found.grown)} {'file' if len(found.grown) == 1 else 'files'} over "
            f"{FILE_MAX} lines by {more} {'line' if more == 1 else 'lines'}: {files}. Counted, "
            "not held yet: each file's split brings it down."
        )
    return out


def run(root: Path, base: str | None) -> tuple[list[str], list[str]]:
    """What holds the change, and what to say either way."""
    try:
        found = check(root, base)
    except PageToolsMissing as e:
        return [str(e)], []
    return problems(found), notes(found, "The commit" if base is None else "The branch")


def write(root: Path) -> int:
    """Write the size list as the tracked files measure in the working tree."""
    texts = {
        path: (root / path).read_text(encoding="utf-8", errors="replace")
        for path in git(root, "ls-files", "-z").split("\0")
        if looked_at(path) and (root / path).is_file()
    }
    try:
        sizes = measured(root, texts)
    except PageToolsMissing as e:
        print(e, file=sys.stderr)
        return 1
    (root / LIST).parent.mkdir(parents=True, exist_ok=True)
    (root / LIST).write_text(dump(sizes), encoding="utf-8")
    print(f"Wrote {LIST}.")
    return 0


def main(argv: list[str]) -> int:
    if argv not in ([], ["--write"]) and not (len(argv) == 2 and argv[0] == "--base"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        root = ROOT
    if argv == ["--write"]:
        return write(root)
    base = argv[1] if argv else None
    if base is not None and show(root, base, "") is None:
        print(f"--base {base}: no such commit here (fetch it first)", file=sys.stderr)
        return 2
    held, said = run(root, base)
    if said:
        print("\n".join(said))
    if held:
        print("Held by scripts/check_new_code.py. Fix these, then commit again:", file=sys.stderr)
        print("\n".join(f"{n}. {p}" for n, p in enumerate(held, 1)), file=sys.stderr)
    return 1 if held else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
