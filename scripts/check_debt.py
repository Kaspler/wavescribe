#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Older code that breaks CONTRIBUTING.md's rules, counted per file so the counts only fall.

- **imports**: imports of Wavescribe's own modules inside a function (CONTRIBUTING.md, "Layers
  and state"), counted in each file under src/wavescribe/. Another package imported inside a
  function is not counted: the rule allows that for an optional heavy dependency or a module
  some systems lack.
- **page source read**: a test that reads the page's source text (CONTRIBUTING.md, "Tests"):
  for each test file, in frontend/tests/ or tests/, the files under frontend/src/ it reads, by
  their path there. A test that reads every file a folder lists has `*`. Found from the strings
  of a file that reads files and names the page's sources, so a file that only imports the page
  has none, and a page file a test draws through `page()` of frontend/tests/render.mjs is
  imported, not read. The checks' own tests, which build made-up trees, are left out.
- **private names in tests**: a test that patches a private name (`_name`, not `__name__`) of
  the code or sets one (CONTRIBUTING.md, "Tests"): `monkeypatch.setattr(x, "_y", …)`,
  `setattr`, `delattr`, `patch.object(x, "_y")`, `patch("a.b._y")`, `x._y = …`; counted in
  each test file under tests/. A test's own `self._y` is its own. The private names tests read
  are counted too and printed, not held: many are a test's own helpers.
- **page Any**: the page's `Any` (lib/http.ts's name for `any`, CONTRIBUTING.md, "New code"),
  counted in each file under frontend/src/ where it stands for a type. scripts/check_new_code.py
  holds new lines to none.
- **one home: <job>**: a job done outside its one home (CONTRIBUTING.md, "One home per job"):
  for each job scripts/one_home.toml lists, the lines of each file that do it elsewhere.

The counts are listed in `debt_baseline.json` beside this script. A file whose count rises
above its line fails (for page source read: a file it didn't read before), and so does a file
with no line that gets a count. A file whose count falls passes, with a note to lower its line:
`--update` lowers every line to what is measured and never raises one, so a branch that removes
some never conflicts on the list.

When a merge brings in older code, `--write` writes the lines as measured. The commit checks
take a raised line only in a commit that changes nothing but the lists
(scripts/commit_checks.py), or where the same commit lowers others as much: code that moved
from one file to another, whose lines `--write` moves with it.

    python3 scripts/check_debt.py            # check, and print the totals
    python3 scripts/check_debt.py --update   # lower the lines to what is measured
    python3 scripts/check_debt.py --write    # write the lines as measured

Standard library only.
"""

from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from tree_at import paths_at, texts_at

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "scripts/debt_baseline.json"
PAGE = "frontend/src/"
PAGE_TESTS = "frontend/tests/"
EVERY = "*"  # a test that reads every file a folder of the page lists

# The checks' own tests build made-up trees that name page files they never read.
OWN_TESTS = frozenset(
    {
        "tests/tooling/test_check_debt.py",
        "tests/tooling/test_check_layers.py",
        "tests/tooling/test_check_new_code.py",
        "tests/tooling/test_commit_checks.py",
        "tests/tooling/test_one_home.py",
    }
)

# A file's entry: how many times it breaks the rule, or the page files it reads.
Entry = int | list[str]


@dataclass(frozen=True)
class Rule:
    key: str  # its name in the baseline
    what: str  # what is counted, as "<what>: <n>"
    where: str  # the rule in CONTRIBUTING.md
    instead: str  # what to do instead
    watches: Callable[[str], bool]  # the files it counts in, by path from the root
    # A file's path, its text and the page's files (by their path under frontend/src/) → its
    # entry; 0 or [] for none.
    count: Callable[[str, str, frozenset[str]], Entry]
    # For a rule that names lines: a file's path and text → the lines that break it; and what a
    # rise says beside them: why in one line, the fixes (the preferred first), what is fine.
    finds: Callable[[str, str], list[int]] | None = None
    why: str = ""
    fixes: tuple[str, ...] = ()
    allowed: str = ""


# ---- imports inside functions ----


def own_imports_inside_functions(path: str, text: str, pages: frozenset[str]) -> int:
    """How many imports of Wavescribe's own modules (``wavescribe…`` or relative) sit inside a
    function, at any depth."""
    del path, pages
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0  # not Python: ruff says so

    def own(node: ast.Import | ast.ImportFrom) -> bool:
        if isinstance(node, ast.ImportFrom):
            name = node.module or ""
            return node.level > 0 or name == "wavescribe" or name.startswith("wavescribe.")
        return any(a.name == "wavescribe" or a.name.startswith("wavescribe.") for a in node.names)

    found = 0

    def walk(node: ast.AST, inside: bool) -> None:
        nonlocal found
        for child in ast.iter_child_nodes(node):
            if inside and isinstance(child, (ast.Import, ast.ImportFrom)) and own(child):
                found += 1
            walk(child, inside or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)))

    walk(tree, False)
    return found


# ---- page source read by tests ----

# A string that names a file by a path (no spaces); and a string that names the page's sources
# (`../src/…` or `frontend/src/…`), closed or going on as a template with `${…}`: a helper's
# prefix.
JS_PATH = re.compile(r"[\"'`]([\w@./-]+\.(?:tsx?|jsx?|css|json))[\"'`]")
JS_PAGE = re.compile(r"[\"'`]((?:\.{1,2}/)*(?:frontend/)?src/?(?:[\w@./-]*?))(\$\{|[\"'`])")
RENDER_IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*[\"']\./render\.mjs[\"']")
JS_IMPORT = re.compile(r"(?:\bfrom|\bimport)\s*\(?\s*$")
JS_READS = re.compile(r"\breadFileSync\b|\breadFile\(")
JS_LISTS = re.compile(r"\breaddirSync\b|\breaddir\(|\bglobSync\b|\bopendirSync\b")
PY_READS = frozenset({"read_text", "read_bytes", "open"})
PY_LISTS = frozenset({"rglob", "glob", "iterdir", "walk", "listdir"})


def page_root(text: str) -> str | None:
    """What a string names under frontend/src/ ("" for the folder itself), or None when it
    names no place there."""
    s = text.strip()
    while s.startswith(("./", "../")):
        s = s.split("/", 1)[1]
    s = s.removeprefix("frontend/")
    if s in ("src", "src/"):
        return ""
    return s.removeprefix("src/") if s.startswith("src/") else None


def named(strings: list[str], prefixes: set[str], pages: frozenset[str]) -> set[str]:
    """The page files the strings name: by their path under frontend/src/, from the folder
    itself, or after a prefix a helper puts before them (`../src/radio/${f}`)."""
    found = set()
    for s in strings:
        under = page_root(s)
        for candidate in (s, under, *(p + s for p in prefixes)):
            if candidate in pages:
                found.add(candidate)
    return found


def page_reads_js(text: str, pages: frozenset[str]) -> list[str]:
    if not JS_READS.search(text):
        return []

    # The render helper's page() imports a component to draw it (frontend/tests/render.mjs).
    loads = [
        part.split(" as ")[-1].strip()
        for names in RENDER_IMPORT.findall(text)
        for part in names.split(",")
        if part.split(" as ")[0].strip() == "page"
    ]
    load = re.compile(rf"\b(?:{'|'.join(map(re.escape, loads))})\s*\(\s*$") if loads else None

    def imported(m: re.Match[str]) -> bool:  # an import runs the page's code, never reads it
        before = text[max(0, m.start() - 40) : m.start()]
        return bool(JS_IMPORT.search(before) or (load and load.search(before)))

    starts = [m for m in JS_PAGE.finditer(text) if not imported(m)]
    if not starts:
        return []
    prefixes = {page_root(m[1]) or "" for m in starts if m[2] == "${"} - {""}
    strings = [m[1] for m in JS_PATH.finditer(text) if not imported(m)]
    found = named(strings, prefixes, pages)
    if JS_LISTS.search(text):
        found.add(EVERY)
    return sorted(found)


def py_paths(tree: ast.AST) -> tuple[list[str], set[str]]:
    """The strings of a module, with the parts of a path joined (`root / "lib" / "a.ts"` gives
    "lib/a.ts"), docstrings left out; and the names of the methods it calls."""
    strings, calls, inside = [], set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            inside.add(id(node.value))  # a docstring, or a string standing alone
        elif isinstance(node, ast.Call):
            fn = node.func
            calls.add(fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", ""))
        elif (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and id(node) not in inside
        ):
            parts: list[ast.AST] = []
            stack: list[ast.AST] = [node]
            while stack:
                item = stack.pop()
                if isinstance(item, ast.BinOp) and isinstance(item.op, ast.Div):
                    inside.add(id(item))
                    stack += [item.right, item.left]
                else:
                    parts.append(item)
            run: list[str] = []
            for part in [*parts, None]:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    inside.add(id(part))
                    run.append(part.value)
                elif run:
                    strings.append("/".join(run))
                    run = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in inside
        ):
            strings.append(node.value)
    return strings, calls


def page_reads_py(text: str, pages: frozenset[str]) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    strings, calls = py_paths(tree)
    if not calls & PY_READS:
        return []
    # "src" alone is Python's own folder in these tests: only a path through frontend/ counts.
    front = [s for s in strings if re.match(r"(?:\.{1,2}/)*frontend(?:/|$)", s)]
    if not any(page_root(s) is not None for s in front):
        return []
    found = {p for s in front if (p := page_root(s)) in pages}
    # A folder of the page kept in a name and joined to later (`src / "lib" / "a.ts"`).
    found |= {s for s in strings if "/" in s and s in pages}
    if calls & PY_LISTS:
        found.add(EVERY)
    return sorted(found)


def page_source_read(path: str, text: str, pages: frozenset[str]) -> list[str]:
    """The page files a test file reads, by their path under frontend/src/."""
    if path.endswith(".py"):
        return page_reads_py(text, pages)
    return page_reads_js(text, pages)


def is_page_test(path: str) -> bool:
    if path.startswith(PAGE_TESTS):
        return path.endswith((".mjs", ".js", ".ts")) and "/fixtures/" not in path
    return path.startswith("tests/") and path.endswith(".py") and path not in OWN_TESTS


# ---- private names in tests ----


def private(name: str) -> bool:
    return name.startswith("_") and not name.endswith("__")


def string(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def own_object(node: ast.AST) -> bool:
    """``self`` or ``cls``: a test's own class, whose private names are its own."""
    return isinstance(node, ast.Name) and node.id in ("self", "cls")


def private_patches(path: str, text: str, pages: frozenset[str]) -> int:
    """How many times a test file patches or sets a private name of the code."""
    del path, pages
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0
    found = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn, args = node.func, node.args
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            first = string(args[0]) if args else None
            second = string(args[1]) if len(args) > 1 else None
            if name in ("setattr", "delattr", "object") and first is None and second:
                found += private(second)  # setattr(module, "_y", …), patch.object(x, "_y")
            elif name in ("setattr", "delattr", "patch") and first and "." in first:
                found += private(first.rsplit(".", 1)[1])  # patch("a.b._y")
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found += sum(
                isinstance(t, ast.Attribute) and private(t.attr) and not own_object(t.value)
                for t in targets
            )
    return found


def private_reads(text: str) -> int:
    """How many times a test file reads a private name (counted, not held)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0
    return sum(
        isinstance(node, ast.Attribute)
        and isinstance(node.ctx, ast.Load)
        and private(node.attr)
        and not own_object(node.value)
        for node in ast.walk(tree)
    )


# ---- the page's Any ----

# An import or a re-export, whose names aren't uses; and `Any` where a type stands, followed by
# what follows a type and never by a word (the page's own words, "Any receiver", aren't one).
TS_IMPORT = re.compile(r"^[ \t]*(?:import|export)\b[^;]*?\bfrom\b[^;\n]*", re.M)
TS_ANY = re.compile(r"(?<![\w$.])Any(?=[ \t]*(?:[\[\]>,);|&=}]|$))", re.M)
API_TYPES = "frontend/src/lib/api-types.ts"


def blanked(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def ts_code(text: str) -> str:
    """The page's text with its strings, templates and comments blanked, its lines kept."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i):
            end = n if (e := text.find("\n", i)) < 0 else e
        elif text.startswith("/*", i):
            end = n if (e := text.find("*/", i + 2)) < 0 else e + 2
        elif (quote := text[i]) in "\"'`":
            end = i + 1
            while end < n and text[end] != quote and (quote == "`" or text[end] != "\n"):
                end += 2 if text[end] == "\\" else 1
            end = min(end + 1, n)
        else:
            out.append(text[i])
            i += 1
            continue
        out.append(blanked(text[i:end]))
        i = end
    return "".join(out)


def page_any(path: str, text: str) -> list[int]:
    """The lines where the page's `Any` stands for a type."""
    del path
    code = TS_IMPORT.sub(lambda m: blanked(m[0]), ts_code(text))
    return [code.count("\n", 0, m.start()) + 1 for m in TS_ANY.finditer(code)]


# ---- one home per job ----

HOMES = Path(__file__).resolve().with_name("one_home.toml")
PY_COMMENT = re.compile(r"(?:^|\s)#.*$")
JS_COMMENT = re.compile(r"(?:^|\s)//.*$")


@dataclass(frozen=True)
class Job:
    name: str
    home: tuple[str, ...]  # the files that do it
    under: tuple[str, ...]  # where it is looked for, by path prefix
    suffixes: tuple[str, ...]
    pattern: re.Pattern[str]  # what doing it looks like, on one line
    why: str
    fixes: tuple[str, ...]
    allowed: str
    bad: str  # a line that does it
    fine: str  # a line that doesn't


def jobs(text: str) -> list[Job]:
    """The jobs scripts/one_home.toml lists."""
    return [
        Job(
            str(job["name"]),
            tuple(str(p) for p in job["home"]),
            tuple(str(p) for p in job["under"]),
            tuple(str(s) for s in job["suffixes"]),
            re.compile(str(job["pattern"])),
            str(job["why"]),
            tuple(str(fix) for fix in job["fixes"]),
            str(job["allowed"]),
            str(job["bad"]),
            str(job["fine"]),
        )
        for job in tomllib.loads(text)["job"]
    ]


def doing(job: Job, path: str, text: str) -> list[int]:
    """The lines of a file that do ``job``, their comments aside."""
    comment = PY_COMMENT if path.endswith(".py") else JS_COMMENT
    lines = text.splitlines()
    return [n for n, line in enumerate(lines, 1) if job.pattern.search(comment.sub("", line))]


def home_rule(job: Job) -> Rule:
    return Rule(
        key=f"one home: {job.name}",
        what=f"lines doing {job.name} outside {' and '.join(job.home)}",
        where="One home per job",
        instead=job.fixes[0],
        watches=lambda path: (
            path.startswith(job.under) and path.endswith(job.suffixes) and path not in job.home
        ),
        count=lambda path, text, pages: len(doing(job, path, text)),
        finds=lambda path, text: doing(job, path, text),
        why=job.why,
        fixes=job.fixes,
        allowed=job.allowed,
    )


RULES = (
    Rule(
        key="imports inside functions",
        what="imports of Wavescribe's own modules inside functions",
        where="Layers and state",
        instead=(
            "Import at the top of the module. One that would make a cycle means something "
            "belongs a layer down (scripts/check_layers.py)."
        ),
        watches=lambda path: path.startswith("src/wavescribe/") and path.endswith(".py"),
        count=own_imports_inside_functions,
    ),
    Rule(
        key="page source read by tests",
        what="page files whose text it reads",
        where="Tests",
        instead=(
            "Test what the page does instead: what a module exports, the page mounted "
            "(frontend/tests/mount.mjs), or a browser flow (frontend/flows/)."
        ),
        watches=is_page_test,
        count=page_source_read,
    ),
    Rule(
        key="private names in tests",
        what="private names patched or set",
        where="Tests",
        instead=(
            "Test through what the module offers: its public functions, or a stand-in passed "
            "in (tests/support/)."
        ),
        watches=lambda path: path.startswith("tests/") and path.endswith(".py"),
        count=private_patches,
    ),
    Rule(
        key="page Any",
        what="uses of the page's `Any`",
        where="New code",
        instead="Name the type instead of `Any`.",
        watches=lambda path: (
            path.startswith(PAGE) and path.endswith((".ts", ".tsx")) and path != API_TYPES
        ),
        count=lambda path, text, pages: len(page_any(path, text)),
        finds=page_any,
        why="lib/http.ts's `Any` is `any`: it switches TypeScript off for every value it touches.",
        fixes=(
            "Use the API's own types: `v1(...)` returns them, from lib/api-types.ts.",
            "A type of the module's own, or `unknown` narrowed where it is read.",
        ),
        allowed="The uses debt_baseline.json lists for the file, until they go.",
    ),
    *(
        home_rule(job)
        for job in (jobs(HOMES.read_text(encoding="utf-8")) if HOMES.is_file() else [])
    ),
)


# ---- measuring and comparing ----

Counts = dict[str, dict[str, Entry]]  # rule → path → entry


def size(entry: Entry) -> int:
    return entry if isinstance(entry, int) else len(entry)


def beyond(entry: Entry, allowed: Entry | None) -> Entry:
    """What ``entry`` has over ``allowed``: a number above it, or the files not in it."""
    if isinstance(entry, int):
        return max(0, entry - (allowed if isinstance(allowed, int) else 0))
    return sorted(set(entry) - set(allowed if isinstance(allowed, list) else []))


def measure(texts: Mapping[str, str], pages: frozenset[str]) -> Counts:
    """Each rule's entries for the files given (path → text); a file with nothing has none.
    ``pages``: the page's files, by their path under frontend/src/."""
    found: Counts = {rule.key: {} for rule in RULES}
    for rule in RULES:
        for path, text in texts.items():
            if rule.watches(path) and (entry := rule.count(path, text, pages)):
                found[rule.key][path] = entry
    return found


def measured_at(root: Path, rev: str) -> Counts:
    """The counts as commit ``rev`` (the index for "") measures."""
    texts = texts_at(root, rev, lambda p: any(rule.watches(p) for rule in RULES))
    pages = frozenset(p.removeprefix(PAGE) for p in paths_at(root, rev) if p.startswith(PAGE))
    return measure(texts, pages)


def tree(root: Path) -> tuple[dict[str, str], frozenset[str]]:
    """Every file a rule watches under ``root`` (path → text), and the page's files."""
    texts = {}
    for top in ("src", "tests", "frontend/tests", "frontend/src"):
        for path in sorted((root / top).rglob("*")):
            rel = path.relative_to(root).as_posix()
            if path.is_file() and any(rule.watches(rel) for rule in RULES):
                texts[rel] = path.read_text(encoding="utf-8")
    page = root / PAGE
    pages = frozenset(p.relative_to(page).as_posix() for p in page.rglob("*") if p.is_file())
    return texts, pages


def parse(text: str) -> Counts:
    """The list's lines, for each rule it has (a rule added later has none until `--write`)."""
    found = json.loads(text)
    return {rule.key: dict(found[rule.key]) for rule in RULES if rule.key in found}


def dump(counts: Counts) -> str:
    """Sorted, one file (or one page file) to a line, so that its diffs read."""
    return json.dumps({k: dict(sorted(v.items())) for k, v in counts.items()}, indent=2) + "\n"


def rises(
    listed: Counts, now: Counts, paths: set[str] | None = None
) -> list[tuple[Rule, str, str]]:
    """Each (rule, file, line) where a file breaks a rule more than its line allows. ``paths``:
    only those files (the commit checks give the files a commit changes)."""
    found = []
    for rule in RULES:
        was, measured = listed.get(rule.key, {}), now.get(rule.key, {})
        for path in sorted(measured):
            if paths is not None and path not in paths:
                continue
            allowed = was.get(path)
            if not (over := beyond(measured[path], allowed)):
                continue
            if isinstance(over, list):
                found.append((rule, path, f"{path}, {rule.what}: also {', '.join(over)}"))
            else:
                listed_as = f"{allowed} listed" if allowed else "none listed"
                found.append((rule, path, f"{path}, {rule.what}: {measured[path]}, {listed_as}"))
    return found


def falls(listed: Counts, now: Counts) -> list[str]:
    """Each file whose line holds more than is measured now."""
    return sorted(
        path
        for key, was in listed.items()
        for path, entry in was.items()
        if beyond(entry, now.get(key, {}).get(path))
    )


def lowered(listed: Counts, now: Counts) -> Counts:
    """The lines, each lowered to what is measured; none raised, none added."""
    out: Counts = {}
    for key, was in listed.items():
        out[key] = {}
        for path, entry in was.items():
            found = now.get(key, {}).get(path)
            if isinstance(entry, int):
                low: Entry = min(entry, found if isinstance(found, int) else 0)
            else:
                low = sorted(set(entry) & set(found if isinstance(found, list) else []))
            if low:
                out[key][path] = low
    return out


def matched(up: Mapping[str, Entry], down: Mapping[str, Entry]) -> bool:
    """Whether the rises ``up`` are matched by the falls ``down`` (each by its file): code moved
    from one file to another. Counts match by their sums; page files by the files the falls
    dropped."""
    if all(isinstance(e, int) for e in up.values()):
        return sum(size(e) for e in up.values()) <= sum(size(e) for e in down.values())
    dropped = {f for e in down.values() if isinstance(e, list) for f in e}
    return all(isinstance(e, list) and set(e) <= dropped for e in up.values())


def lost(before: Counts, after: Counts) -> Counts:
    """What each file lost between two measurements of it: by how much, or the page files it
    no longer reads."""
    return {
        key: {p: o for p, e in was.items() if (o := beyond(e, after.get(key, {}).get(p)))}
        for key, was in before.items()
    }


def moved(listed: Counts, now: Counts, paths: set[str], gone: Counts) -> set[str]:
    """The rules whose rises among ``paths`` (measured ``now`` against ``listed``) are matched by
    what those files lost in the same commit (``gone``, from `lost`): code moved between them."""
    rules = set()
    for rule in RULES:
        was, measured = listed.get(rule.key, {}), now.get(rule.key, {})
        up = {p: o for p in paths if (o := beyond(measured.get(p, 0), was.get(p)))}
        if up and matched(up, gone.get(rule.key, {})):
            rules.add(rule.key)
    return rules


def raised(
    before: Counts,
    after: Counts,
    renamed: Mapping[str, str],
    gone: Counts | None = None,
    changed: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Each line ``after`` raises or adds over ``before``, unless the commit moved that much:
    the raised lines are files it changes, and what its changed files lost in it (``gone``, from
    `lost`, measured before and after the commit) matches them. A line lowered without its
    file changing pays for nothing. A swap (one fault fixed in a file, another added in a
    second, in one commit) can't be told from a move: that stays for review.
    ``renamed``: new path → old, so that a file that moved keeps its line under its new name. A
    rule ``before`` hasn't begins here."""
    found = []
    for key, now in after.items():
        if (was := before.get(key)) is None:
            continue
        up = {
            p: o
            for p, e in now.items()
            if (o := beyond(e, was.get(p, was.get(renamed.get(p, "")))))
        }
        if not up or (gone is not None and set(up) <= changed and matched(up, gone.get(key, {}))):
            continue
        found += [f"{p} ({key})" for p in sorted(up)]
    return found


def above(before: Counts, after: Counts, now: Counts) -> list[str]:
    """Each line ``after`` raises or adds over ``before`` past what the code measures (``now``):
    what a commit of only the lists may not do."""
    found = []
    for key, entries in after.items():
        was, measured = before.get(key, {}), now.get(key, {})
        found += [
            f"{p} ({key})"
            for p, e in sorted(entries.items())
            if beyond(e, was.get(p)) and beyond(e, measured.get(p))
        ]
    return found


def advice(rule: Rule, path: str, text: str | None) -> str:
    """What follows a rise's sentence: the rule's advice; or, for a rule that names lines, the
    file's lines that break it, why, the fixes and what is still fine, one to a line."""
    if rule.finds is None or text is None:
        return f" {rule.instead}"
    lines = text.splitlines()
    out = [f"     {path}:{n}  {lines[n - 1].strip()[:90]}" for n in rule.finds(path, text)]
    out += [f"   Why: {rule.why}", "   Fix, the first that fits:"]
    out += [f"     {n}. {fix}" for n, fix in enumerate(rule.fixes, 1)]
    out.append(f"   Still fine: {rule.allowed}")
    return "\n" + "\n".join(out)


def totals(counts: Counts) -> str:
    parts = []
    for rule in RULES:
        entries = counts.get(rule.key, {})
        n = sum(size(e) for e in entries.values())
        parts.append(f"{rule.key}, {n} in {len(entries)} files")
    return "; ".join(parts)


# ---- the command ----


def main(argv: list[str], root: Path = ROOT) -> int:
    if argv not in ([], ["--update"], ["--write"]):
        print(__doc__, file=sys.stderr)
        return 2
    baseline = root / BASELINE
    texts, pages = tree(root)
    now = measure(texts, pages)
    if argv == ["--write"]:
        baseline.write_text(dump(now), encoding="utf-8")
        print(f"Wrote {BASELINE}: {totals(now)}.")
        return 0
    if not baseline.exists():
        print(f"There is no {BASELINE}: `python3 scripts/check_debt.py --write` makes it.")
        return 1
    listed = parse(baseline.read_text(encoding="utf-8"))
    if argv == ["--update"]:
        listed = lowered(listed, now)
        baseline.write_text(dump(listed), encoding="utf-8")
        print(f"Lowered {BASELINE}: {totals(listed)}.")
        return 0
    found = rises(listed, now)
    for rule, path, line in found:
        named = advice(rule, path, texts.get(path)) if rule.finds else ""
        print(f"{line} (CONTRIBUTING.md, {rule.where}).{named}")
    for rule in RULES:
        if rule.finds is None and any(r is rule for r, _, _ in found):
            print(rule.instead)
    fell = falls(listed, now)
    if fell:
        print(
            f"Fewer than listed in {', '.join(fell)}: run `python3 scripts/check_debt.py "
            f"--update` to lower {BASELINE}."
        )
    if not found:
        print(f"Older code, as {BASELINE} lists it: {totals(lowered(listed, now))}.")
        reads = {
            p: n for p, t in texts.items() if p.startswith("tests/") and (n := private_reads(t))
        }
        print(
            f"Private names read in tests, not held: {sum(reads.values())} in {len(reads)} files."
        )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
