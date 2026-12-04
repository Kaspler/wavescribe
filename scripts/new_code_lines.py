# SPDX-License-Identifier: Apache-2.0
"""What scripts/check_new_code.py's rules find in one file, a language at a time: in Python
(read with `ast` and `tokenize`), in the Mac app's shell (Swift, read as text with its strings
and comments blanked) and in the page (read by node with the page's own parser,
scripts/new_code_scan.mjs). Each finder gives the lines it found with the rule's key; which of
them were added, and what holds, is check_new_code.py's to judge.

Standard library only.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import shutil
import subprocess
import tokenize
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

SCAN = Path(__file__).resolve().with_name("new_code_scan.mjs")
TYPED = (".ts", ".tsx")
MAPPINGS = frozenset({"dict", "Dict", "Mapping", "MutableMapping"})
CONTAINERS = frozenset(
    {"dict", "list", "set", "defaultdict", "deque", "OrderedDict", "Counter", "WeakSet"}
    | {"WeakKeyDictionary", "WeakValueDictionary"}
)
LOGS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "event"})
PY_IGNORE = re.compile(
    r"#\s*(?:type:\s*ignore|pyright:\s*ignore|noqa)\b"
    r"(?:\[[^\]]*\]|:\s*[A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)*)?"
)
DIRECTIVE = re.compile(
    r"@ts-(?:ignore|expect-error|nocheck)\b|\beslint-disable(?:-next-line|-line)?\b"
)
PAGE_FILE_WAIVERS = frozenset({"@ts-nocheck", "eslint-disable"})  # for the file, or until enabled
PY_FILE_WAIVER = re.compile(
    r"#\s*(?:pyright:\s*(?!ignore\b)\w+|mypy:\s*\w+|(?:ruff|flake8):\s*noqa\b)"
)
PY_TYPE_IGNORE = re.compile(r"#\s*type:\s*ignore\b")  # for the whole module, before its code
PLACEHOLDERS = frozenset(
    {"foo", "bar", "wip", "tbd", "hack", "temp", "todo", "fix", "fixme", "xxx", "later", "tmp"}
)
SWIFT_FORCE = re.compile(r"\btry!|\bas!|(?<=[\w)\]])!(?!=)")


@dataclass(frozen=True)
class Hit:
    rule: str
    path: str
    line: int
    note: str = ""  # a name, sizes, or the directive
    reason: str | None = None  # an ignore's or a directive's own reason ("" for none)


@dataclass(frozen=True)
class Change:
    path: str  # its path now, or its last for a file the change removes
    was: str  # its path before: another for a file the change renames
    before: str | None  # None: a new file
    after: str | None  # None: a file removed
    added: frozenset[int]  # the numbers of the lines it adds in ``after``, but those it moved
    written: frozenset[int] = frozenset()  # every line it adds, moved or not


@dataclass(frozen=True)
class Function:
    name: str  # with the names it sits in: `Class.method`, `outer.inner`
    line: int
    size: int


@dataclass
class PageFile:
    hits: list[tuple[str, int, str]]
    comments: dict[int, list[str]]
    functions: list[Function]


class PageToolsMissing(Exception):
    pass


def worded(reason: str) -> bool:
    """Whether a reason is in words ("fixture", "the library ships no types"), not a ticket
    number, a code or a placeholder alone ("#123", "TS2345", "TODO", "wip")."""
    return any(w not in PLACEHOLDERS for w in re.findall(r"[a-z]{3,}", reason.lower()))


# ---- Python ----


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return ""


def py_comments(text: str) -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    with contextlib.suppress(tokenize.TokenError, SyntaxError):
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                found.setdefault(token.start[0], []).append(token.string)
    return found


def is_any(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """An `Any`, but the value of `dict[str, Any]` or `Mapping[str, Any]`."""
    if not (isinstance(node, ast.Name) and node.id == "Any") and not (
        isinstance(node, ast.Attribute) and node.attr == "Any"
    ):
        return False
    pair = parents.get(node)
    if not (isinstance(pair, ast.Tuple) and len(pair.elts) == 2 and pair.elts[1] is node):
        return True
    sub = parents.get(pair)
    return not (
        isinstance(sub, ast.Subscript)
        and dotted(pair.elts[0]) == "str"
        and dotted(sub.value).rsplit(".", 1)[-1] in MAPPINGS
    )


def blind(handler: ast.ExceptHandler) -> bool:
    """A bare or broad `except` whose body neither raises nor logs."""
    if handler.type is not None:
        kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if not any(dotted(kind) in ("Exception", "BaseException") for kind in kinds):
            return False
    for node in (n for statement in handler.body for n in ast.walk(statement)):
        if isinstance(node, ast.Raise):
            return False
        if isinstance(node, ast.Call):
            head, _, method = dotted(node.func).rpartition(".")
            if (method in LOGS and "log" in head.lower()) or method == "event":
                return False
    return True


def unannotated(node: ast.FunctionDef | ast.AsyncFunctionDef, in_class: bool) -> str:
    """What a function leaves without annotations ("" for nothing)."""
    a = node.args
    params = [*a.posonlyargs, *a.args, *a.kwonlyargs]
    if in_class and params and params[0].arg in ("self", "cls"):
        params = params[1:]
    params += [p for p in (a.vararg, a.kwarg) if p is not None]
    missing = [p.arg for p in params if p.annotation is None]
    parts = [f"{'parameter' if len(missing) == 1 else 'parameters'} {', '.join(missing)}"]
    parts = (parts if missing else []) + (["its return"] if node.returns is None else [])
    return " and ".join(parts)


def mutable(value: ast.expr) -> bool:
    if isinstance(value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
        return True
    return isinstance(value, ast.Call) and dotted(value.func).rsplit(".", 1)[-1] in CONTAINERS


def constant(name: str) -> bool:
    return name.lstrip("_").isupper() or name.startswith("__") or name == "pytest_plugins"


def module_state(body: list[ast.stmt]) -> Iterator[tuple[int, str]]:
    """Each module-level binding of a lowercase name to a new container: its line and names."""
    for node in body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value and mutable(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name) and not constant(t.id)]
            if names:
                yield node.lineno, ", ".join(names)
        if isinstance(node, (ast.If, ast.Try, ast.With)):
            inner = [*node.body, *getattr(node, "orelse", []), *getattr(node, "finalbody", [])]
            yield from module_state(
                inner + [s for h in getattr(node, "handlers", []) for s in h.body]
            )


def py_waivers(path: str, text: str, added: frozenset[int], written: frozenset[int]) -> list[Hit]:
    """The ignores on the lines added, each with its own reason; and on every line written, moved
    or not, the waivers for the whole file: `# pyright:` and `# mypy:` settings, `# ruff: noqa`,
    a `# type: ignore` before the module's first statement."""
    try:
        body = ast.parse(text).body
    except SyntaxError:
        body = []
    first = body[0].lineno if body else len(text.splitlines()) + 1
    hits = []
    for line, texts in py_comments(text).items():
        for t in texts if line in written else []:
            waiver = PY_FILE_WAIVER.search(t) or (
                PY_TYPE_IGNORE.search(t) if line < first else None
            )
            if waiver:
                hits.append(Hit("file-waiver", path, line, waiver[0]))
            elif line in added and (m := PY_IGNORE.search(t)):
                hits.append(Hit("py-ignore", path, line, m[0], t[m.end() :].strip(" #")))
    return hits


def python_hits(
    path: str, text: str, added: frozenset[int], written: frozenset[int] = frozenset()
) -> list[Hit]:
    hits = py_waivers(path, text, added, written | added)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return hits  # ruff says where
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
            missing = unannotated(node, isinstance(parents.get(node), ast.ClassDef))
            if missing and added.intersection(span):
                hits.append(Hit("py-annotations", path, node.lineno, f"{node.name}: {missing}"))
        line = getattr(node, "lineno", 0)
        if line not in added:
            continue
        if is_any(node, parents):
            hits.append(Hit("py-any", path, line))
        elif isinstance(node, ast.Call) and dotted(node.func) in ("cast", "typing.cast"):
            hits.append(Hit("py-cast", path, line))
        elif isinstance(node, ast.ExceptHandler) and blind(node):
            hits.append(Hit("py-except", path, line))
        elif isinstance(node, ast.Global):
            hits.append(Hit("py-state", path, line, "global " + ", ".join(node.names)))
    hits += [Hit("py-state", path, n, name) for n, name in module_state(tree.body) if n in added]
    return hits


def py_functions(text: str | None) -> list[Function]:
    try:
        tree = ast.parse(text or "")
    except SyntaxError:
        return []
    found: list[Function] = []

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not isinstance(child, ast.ClassDef):
                    size = (child.end_lineno or child.lineno) - child.lineno + 1
                    found.append(Function(prefix + child.name, child.lineno, size))
                walk(child, f"{prefix}{child.name}.")
            else:
                walk(child, prefix)

    walk(tree, "")
    return found


# ---- the shell and the page ----


def swift_code(text: str) -> tuple[str, dict[int, list[str]]]:
    """The text with its strings and comments blanked, lines kept; and its comments by line."""
    out: list[str] = []
    comments: dict[int, list[str]] = {}
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            end = n if (e := text.find("\n", i)) < 0 else e
            comments.setdefault(text.count("\n", 0, i) + 1, []).append(text[i:end])
        elif text.startswith("/*", i):
            end = n if (e := text.find("*/", i + 2)) < 0 else e + 2
        elif text.startswith('"""', i):
            end = n if (e := text.find('"""', i + 3)) < 0 else e + 3
        elif text[i] == '"':
            end = i + 1
            while end < n and text[end] not in '"\n':
                end += 2 if text[end] == "\\" else 1
            end = min(end + 1, n)
        else:
            out.append(text[i])
            i += 1
            continue
        out.append(re.sub(r"[^\n]", " ", text[i:end]))
        i = end
    return "".join(out), comments


def swift_hits(path: str, code: str, added: frozenset[int]) -> list[Hit]:
    return [
        Hit("swift-force", path, number, m[0])
        for number, line in enumerate(code.splitlines(), 1)
        if number in added
        for m in SWIFT_FORCE.finditer(line)
    ]


def scan_page(root: Path, files: Mapping[str, tuple[str, str]]) -> dict[str, PageFile]:
    """What the page's parser finds in each file (key → its path and its text)."""
    frontend = root / "frontend"
    node = shutil.which("node")
    if node is None or not (frontend / "node_modules" / "vite" / "package.json").is_file():
        raise PageToolsMissing(
            "The page's rules read the page with its own parser, which isn't installed here: "
            "run `npm ci --prefix frontend` (node 22 or later), then commit again."
        )
    sent = [{"key": k, "path": p, "text": t} for k, (p, t) in files.items()]
    run = subprocess.run(
        [node, str(SCAN)],
        input=json.dumps({"frontend": str(frontend), "files": sent}),
        capture_output=True,
        text=True,
        cwd=root,
    )
    if run.returncode != 0:
        raise PageToolsMissing(
            "The page's parser stopped: run `npm ci --prefix frontend` and commit again. "
            f"It said: {run.stderr.strip()[-300:]}"
        )
    return {
        key: PageFile(
            [(str(r), int(n), str(w)) for r, n, w in got["hits"]],
            comments_by_line(got["comments"]),
            [Function(str(q), int(a), int(s)) for q, a, s in got["functions"]],
        )
        for key, got in json.loads(run.stdout).items()
    }


def comments_by_line(pairs: list[list[object]]) -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    for line, text in pairs:
        found.setdefault(int(str(line)), []).append(str(text))
    return found


def page_hits(
    path: str, scan: PageFile, added: frozenset[int], written: frozenset[int] = frozenset()
) -> list[Hit]:
    """The rules' finds on the lines added; each directive there with its own reason; and on
    every line written, moved or not, the ones that waive the whole file (`@ts-nocheck`,
    `eslint-disable` without `-line`)."""
    hits = [Hit(r, path, n, w) for r, n, w in scan.hits if n in added and path.endswith(TYPED)]
    for line, texts in scan.comments.items():
        for text in texts if line in written | added else []:
            if not (m := DIRECTIVE.search(text)):
                continue
            if m[0] in PAGE_FILE_WAIVERS:
                hits.append(Hit("file-waiver", path, line, m[0]))
                continue
            if line not in added:
                continue
            reason = text[m.end() :]
            if m[0].startswith("eslint"):  # its reason follows ` -- `, after the rules
                reason = reason.split("--", 1)[1] if "--" in reason else ""
            hits.append(Hit("ts-directive", path, line, m[0], reason.strip(" */")))
    return hits
