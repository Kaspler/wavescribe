# SPDX-License-Identifier: Apache-2.0
"""Every request to the page's own API (``/api/manage``) that the page or a test makes names a
route that API still has, read from the route table itself (``web.api.ROUTES``), with its
method where the request says it. A route taken away while something still asks for it fails
here, whichever way the path is written: a literal, an f-string or a template, a path joined to
a prefix, a helper that adds the prefix, a loop or a parametrized list of paths; on the page, a
helper or a constant that builds it (NAMED). A request whose path can't be read fails too.
Where the rest of a path can't be worked out, the prefix and one part of any value is checked,
with the request's method. Left out: a request a test makes to be told there is no such route
(it asserts its status is 404 or 405), and a route a test adds to the table itself."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from wavescribe.web import api

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "/api/manage"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
PART = "\0"  # a part of a path written as a variable: an id, a frequency, a kind
# What a part may be, tried in turn: an id, a frequency, a word, a request's hex id.
SAMPLES = ("a", "1", "00000000")


def _page_path(text: str, i: int) -> str:
    """The path that starts at ``text[i]``, a quote or a backtick. In a template, a
    substitution that follows a slash is a part; one joined to a word adds to it (a query)."""
    if text[i] == '"':
        return text[i + 1 : text.index('"', i + 1)]
    out: list[str] = []
    depth, j = 0, i + 1
    while depth or text[j] != "`":
        if not depth and text.startswith("${", j):
            if out and out[-1] == "/":
                out.append(PART)
            depth, j = 1, j + 2
            continue
        if depth and text[j] == "`":  # a template inside a substitution: to its end
            j = text.index("`", j + 1)
        elif depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
        else:
            out.append(text[j])
        j += 1
    return "".join(out)


def exists(method: str | None, path: str, extra: tuple[re.Pattern[str], ...] = ()) -> bool:
    """A route of the page's API (or one of ``extra``) answers ``path``, with ``method`` where
    it is given; each part written as a variable may be any of SAMPLES."""
    path = path.split("?", 1)[0]
    tables = [(m, p) for m, p, _ in api.ROUTES] + [(None, p) for p in extra]
    return any(
        (method is None or m is None or m == method) and p.match(path.replace(PART, sample))
        for sample in SAMPLES
        for m, p in tables
    )


# The page: lib/http.ts's api(method, path) and get/post/del(path), and the `call` and `get` the
# radio screens are given (radio/ear.ts, found.ts, loan.ts, marks.ts). Each one's path is read
# where it is written: a quoted or a template path, a helper or a constant of NAMED, or a
# conditional of those, with a quoted method, or `m` or `method` for any. One whose path or
# method can't be read fails, unless FORWARDED names it.
_PAGE_CALL = re.compile(
    r"(?<![\w$.])(?:(?P<full>api|call)|(?P<short>get|post|del))(?:<[^>()]*>)?\("
)
_SHORT = {"get": "GET", "post": "POST", "del": "DELETE"}
# A helper or a constant that builds a path, and the file it is defined in: the path is read
# from its definition, the first string there that starts with a slash.
NAMED = {
    "foundPath": "frontend/src/radio/found.ts",
    "rxLoanPath": "frontend/src/radio/loan.ts",
    "LOAN.settingPath": "frontend/src/radio/loan.ts",
    "LOAN.keepPath": "frontend/src/radio/loan.ts",
    "marksPath": "frontend/src/radio/marks.ts",
}
# A call that passes on a path given to it, by its file, the function it is in and its path:
# that path is read where it is written.
FORWARDED = {
    ("frontend/src/lib/http.ts", "get", "path"): "each get(…) is read",
    ("frontend/src/lib/http.ts", "post", "path"): "each post(…) is read",
    ("frontend/src/lib/http.ts", "del", "path"): "each del(…) is read",
    ("frontend/src/radio/data.ts", "foundCalls", "path"): "found.ts's call(…), read there",
    ("frontend/src/radio/data.ts", "marksSource", "path"): "marks.ts's get(marksPath(…))",
}
# The function a call is in: the last declared before it.
_DECL = re.compile(
    r"\bfunction\s*\*?\s*(?P<f>[\w$]+)"
    r"|\b(?:const|let|var)\s+(?P<v>[\w$]+)\s*="
    r"|(?P<p>[\w$]+)\s*:\s*(?:async\s*)?(?:\([^()]*\)|[\w$]+)\s*=>"
)
_TYPED = re.compile(r"[\w$]+\??\s*:")  # a parameter with its type: a definition, not a call


def _enclosing(text: str, at: int) -> str:
    last = None
    for last in _DECL.finditer(text, 0, at):  # noqa: B007 (the last one is wanted)
        pass
    return (last["f"] or last["v"] or last["p"]) if last else ""


def _skip_string(text: str, j: int) -> int:
    """The index past the string, quoted or a template, that starts at ``text[j]``."""
    quote, k = text[j], j + 1
    while text[k] != quote:
        if text[k] == "\\":
            k += 2
        elif quote == "`" and text.startswith("${", k):
            k = _skip_to(text, k + 2, "}")
        else:
            k += 1
    return k + 1


def _skip_to(text: str, j: int, close: str) -> int:
    """The index past the ``close`` that ends the expression starting at ``text[j]``."""
    depth = 0
    while True:
        c = text[j]
        if c in "\"'`":
            j = _skip_string(text, j)
            continue
        if c == close and not depth:
            return j + 1
        depth += 1 if c in "([{" else -1 if c in ")]}" else 0
        j += 1


def _args(text: str, i: int) -> tuple[list[str], int]:
    """The arguments of a call whose parenthesis opens before ``text[i]``, and where it ends."""
    args, start, depth, j = [], i, 0, i
    while True:
        c = text[j]
        if c in "\"'`":
            j = _skip_string(text, j)
            continue
        if not depth and c in ",)":
            args.append(text[start:j].strip())
            if c == ")":
                return [a for a in args if a], j + 1
            start = j + 1
        depth += 1 if c in "([{" else -1 if c in ")]}" else 0
        j += 1


def _conditional(expr: str) -> tuple[str, str, str] | None:
    """``cond ? a : b`` at the top level of ``expr``, as its three parts."""
    depth, j, ask = 0, 0, None
    while j < len(expr):
        c = expr[j]
        if c in "\"'`":
            j = _skip_string(expr, j)
            continue
        depth += 1 if c in "([{" else -1 if c in ")]}" else 0
        if not depth and c == "?" and expr[j + 1 : j + 2] not in (".", "?") and expr[j - 1] != "?":
            ask = ask if ask is not None else j
        elif not depth and c == ":" and ask is not None:
            return expr[:ask].strip(), expr[ask + 1 : j].strip(), expr[j + 1 :].strip()
        j += 1
    return None


def _named(name: str) -> str | None:
    """The path NAMED's ``name`` builds, read from its definition; None if it isn't there."""
    text = (ROOT / NAMED[name]).read_text(encoding="utf-8")
    head, _, key = name.partition(".")
    at = re.search(rf"\b(?:const|function)\s+{re.escape(head)}\b", text)
    if at and key:
        at = re.compile(rf"\b{re.escape(key)}\s*:").search(text, at.end())
    slash = re.compile(r"[\"`]/").search(text, at.end()) if at else None
    return _page_path(text, slash.start()) if slash else None


def _template(expr: str) -> str:
    """A template's path: a substitution of a NAMED helper is its path; else after a slash it is
    a part, and joined to a word it adds to it (a query)."""
    out, j = [], 1
    while expr[j] != "`":
        if expr.startswith("${", j):
            end = _skip_to(expr, j + 2, "}")
            inner = expr[j + 2 : end - 1].strip()
            head = re.match(r"[\w$.]+", inner)
            if head and head[0] in NAMED:
                out.append(_named(head[0]) or "")
            elif out and out[-1].endswith("/"):
                out.append(PART)
            j = end
            continue
        out.append(expr[j])
        j += 1
    return "".join(out)


def _paths(expr: str) -> list[str] | None:
    """The paths ``expr`` may be, or None where it can't be read."""
    if (cond := _conditional(expr)) is not None:
        a, b = _paths(cond[1]), _paths(cond[2])
        return None if a is None or b is None else a + b
    if expr[:1] in "\"'" and expr[-1:] == expr[:1]:
        return [expr[1:-1]]
    if expr[:1] == "`":
        return [_template(expr)]
    head = re.match(r"[\w$.]+", expr)
    if head and head[0] in NAMED and (path := _named(head[0])) is not None:
        return [path]
    return None


def _methods(expr: str) -> list[str | None]:
    """The methods ``expr`` may be: quoted ones, or any (None) for a variable."""
    found = [m for m in re.findall(r"\"([A-Z]+)\"", expr) if m in METHODS]
    return found or [None]


def page_calls(
    text: str, where: str
) -> Iterator[tuple[str | None, str | None, str, tuple[str, str, str] | None]]:
    """Each request in ``text`` (a page file at ``where``): its method (None for any), its path
    under PREFIX (None where it can't be read), what it is written as, and its FORWARDED key
    where it is one (its path None)."""
    for m in _PAGE_CALL.finditer(text):
        args, _ = _args(text, m.end())
        if re.search(r"\bfunction\s*\*?\s*$", text[: m.start()]) or any(
            _TYPED.match(a) for a in args
        ):
            continue  # its definition, not a request
        if m["full"]:
            if len(args) < 2:
                continue
            method, expr = args[0], args[1]
            methods = _methods(method)
            if methods == [None] and not re.fullmatch(r"m|method", method):
                methods, expr = [], f"{method}, {expr}"  # a method that can't be read
        else:
            if not args:
                continue
            methods, expr = [_SHORT[m["short"]]], args[0]
        paths = _paths(expr) if methods else None
        if paths is None:
            key = (where, _enclosing(text, m.start()), expr)
            yield (methods or [None])[0], None, expr, key if key in FORWARDED else None
            continue
        cond = _conditional(expr)
        on = _conditional(method) if m["full"] else None
        paired = len(methods) == len(paths) == 2 and cond and on and cond[0] == on[0]
        pairs = (
            zip(methods, paths, strict=True) if paired else ((x, p) for x in methods for p in paths)
        )
        for x, path in pairs:
            if not path.startswith(("/api/", "/audio/")):  # /api/v1 and the page's other ones
                yield x, PREFIX + path, expr, None


def page_requests() -> Iterator[tuple[str, str | None, str | None, str, tuple | None]]:
    for f in sorted((ROOT / "frontend" / "src").rglob("*.ts*")):
        if ".test." in f.name or f.name == "api-types.ts":
            continue
        where = str(f.relative_to(ROOT))
        for method, path, expr, key in page_calls(f.read_text(encoding="utf-8"), where):
            yield where, method, path, expr, key


# -- the tests --------------------------------------------------------------------------------


def _text(node: ast.AST | None) -> str | None:
    """A string node as a path: a constant (a ``{}`` in it, for str.format, is a part), or an
    f-string whose substitutions are parts."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return re.sub(r"\{[^{}]*\}", PART, node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else PART for v in node.values)
    return None


def _builder(node: ast.AST) -> tuple[str, str] | None:
    """``f"/api/manage…{var}"`` or ``"/api/manage…" + var``: the prefix, and the variable that
    holds the rest of the path."""
    if isinstance(node, ast.JoinedStr) and node.values:
        *head, last = node.values
        if isinstance(last, ast.FormattedValue) and isinstance(last.value, ast.Name):
            text = _text(ast.JoinedStr(values=head))
            if text and text.startswith(PREFIX):
                return text, last.value.id
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Add)
        and isinstance(node.right, ast.Name)
        and (text := _text(node.left))
        and text.startswith(PREFIX)
    ):
        return text, node.right.id
    return None


def _method(call: ast.AST | None) -> ast.AST | None:
    """The method a request names: the first of its first arguments that is one
    (``node.call("POST", path)``, ``call(node, "GET", path)``), or a variable in its place."""
    if not isinstance(call, ast.Call):
        return None
    for a in call.args[:3]:
        if isinstance(a, ast.Constant) and a.value in METHODS:
            return a
    return next((a for a in call.args[:3] if isinstance(a, ast.Name) and "method" in a.id), None)


def _module_value(tree: ast.Module, name: ast.AST) -> ast.AST:
    """What a module-level name is set to, or the node itself."""
    if isinstance(name, ast.Name):
        for node in tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else []
            if isinstance(node, ast.AnnAssign):
                targets = [node.target]
            if any(isinstance(t, ast.Name) and t.id == name.id for t in targets) and node.value:
                return node.value
    return name


def _items(tree: ast.Module, it: ast.AST) -> list[ast.AST]:
    """The rows a loop or a parametrize goes over: written there, or a module-level list, its
    rows module-level names too, or lists spread into it (``*PAGE``)."""
    it = _module_value(tree, it)
    if not isinstance(it, (ast.List, ast.Tuple)):
        return []
    rows: list[ast.AST] = []
    for e in it.elts:
        if isinstance(e, ast.Starred):
            rows += _items(tree, e.value)
        else:
            rows.append(_module_value(tree, e))
    return rows


def _bind(target: ast.AST, row: ast.AST) -> dict[str, ast.AST]:
    if isinstance(row, ast.Call) and getattr(row.func, "attr", "") == "param":
        row = ast.Tuple(elts=row.args)  # pytest.param(*values, id=…)
    if isinstance(target, ast.Name):
        return {target.id: row}
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(row, (ast.Tuple, ast.List)):
        out: dict[str, ast.AST] = {}
        for t, v in zip(target.elts, row.elts, strict=False):
            out |= _bind(t, v)
        return out
    return {}


def _names(target: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}


def _rows(
    tree: ast.Module, var: str, loop: ast.For | None, fn: ast.FunctionDef | None
) -> list[dict[str, ast.AST]]:
    """What ``var`` (the rest of a path) is bound to, each time: by the loop it is in, by the
    parametrize of its test, or by each call to the helper it is a parameter of."""
    if loop is not None and var in _names(loop.target):
        return [_bind(loop.target, row) for row in _items(tree, loop.iter)]
    params = [a.arg for a in fn.args.args] if fn is not None else []
    if fn is None or var not in params:
        return []
    marks = [
        d
        for d in fn.decorator_list
        if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "parametrize"
    ]
    if marks:  # @pytest.mark.parametrize(names, rows)
        names = marks[0].args[0]
        keys = (
            [k.strip() for k in names.value.split(",")]
            if isinstance(names, ast.Constant)
            else [e.value for e in getattr(names, "elts", [])]
        )
        target = ast.Tuple(elts=[ast.Name(id=k) for k in keys])
        return [_bind(target, row) for row in _items(tree, marks[0].args[1])]
    return [  # a helper: each call to it in the module
        dict(zip(params, c.args, strict=False)) | {k.arg: k.value for k in c.keywords if k.arg}
        for c in ast.walk(tree)
        if isinstance(c, ast.Call) and getattr(c.func, "id", None) == fn.name
    ]


def requests_in(tree: ast.Module) -> Iterator[tuple[ast.AST, str | None, str]]:
    """Each request to the page's API a test module writes: where, its method (None where it
    can't be told) and its path."""
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}

    def up(node: ast.AST, kind: type | tuple[type, ...]) -> ast.AST | None:
        while node in parents:
            node = parents[node]
            if isinstance(node, kind):
                return node
        return None

    def told_none(node: ast.AST) -> bool:  # asserted to be told there is no such route
        check = up(node, ast.Assert)
        return check is not None and any(
            isinstance(c, ast.Compare)
            and all(isinstance(op, ast.Eq) for op in c.ops)
            and any(_none_status(side) for side in (c.left, *c.comparators))
            for c in ast.walk(check.test)  # type: ignore[attr-defined]  # up() gave an ast.Assert
        )

    def method(m: ast.AST | None, bound: dict[str, ast.AST]) -> str | None:
        if isinstance(m, ast.Name):
            m = bound.get(m.id)
        return m.value if isinstance(m, ast.Constant) and m.value in METHODS else None

    for node in ast.walk(tree):
        parent = parents.get(node)
        if isinstance(parent, ast.JoinedStr) or (parent is not None and _builder(parent)):
            continue  # a part of a path read whole
        if told_none(node):
            continue
        request = up(node, ast.Call)
        found = _builder(node)
        if not found:
            text = _text(node)
            if text and text.startswith(PREFIX + "/"):
                yield node, method(_method(request), {}), text
            continue
        prefix, var = found
        fn = up(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        rows = _rows(tree, var, up(node, ast.For), fn)  # type: ignore[arg-type]  # up() gives the kind asked
        if not rows:  # the rest can't be worked out: the prefix and one part of any value
            yield node, method(_method(request), {}), prefix + PART
            continue
        for bound in rows:
            rest = _text(bound.get(var))
            if rest is not None:
                yield node, method(_method(request), bound), prefix + rest


def _none_status(node: ast.AST) -> bool:
    """404 or 405, alone or first in a tuple: the status a request is told there is none with."""
    first = node.elts[0] if isinstance(node, ast.Tuple) and node.elts else node
    return isinstance(first, ast.Constant) and first.value in (404, 405)


def _made_here(tree: ast.Module) -> tuple[re.Pattern[str], ...]:
    """The routes a test module adds to the page's API itself: ``re.compile("^/api/manage…")``."""
    return tuple(
        re.compile(n.args[0].value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and getattr(n.func, "attr", "") == "compile"
        and n.args
        and isinstance(n.args[0], ast.Constant)
        and str(n.args[0].value).startswith(f"^{PREFIX}/")
    )


def test_every_request_the_page_makes_to_its_own_api_has_a_route() -> None:
    gone, unread, forwarded = [], [], set()
    for where, m, path, expr, key in page_requests():
        if key is not None:
            forwarded.add(key)
        elif path is None:
            unread.append(f"{where}: {m or 'any'} {expr}")
        elif not exists(m, path):
            gone.append(f"{where}: {m or 'any'} {path.replace(PART, '{…}')}")
    assert not unread, "the page asks with paths this can't read (NAMED, FORWARDED):\n" + (
        "\n".join(unread)
    )
    assert not gone, "the page asks for routes its API no longer has:\n" + "\n".join(gone)
    assert forwarded == set(FORWARDED), set(FORWARDED) - forwarded  # none left listed for nothing


def test_every_named_path_is_read_from_its_definition() -> None:
    assert {name: _named(name) for name in NAMED} == {
        "foundPath": "/radio/found?limit=&offset=",
        "rxLoanPath": f"/receivers/{PART}/loan",
        "LOAN.settingPath": "/ear/take",
        "LOAN.keepPath": "/ear/keep",
        "marksPath": "/radio/marks?",
    }


def test_a_page_request_is_read_whichever_way_its_path_is_written() -> None:
    source = """
    call("GET", foundPath(band));
    call(back ? "DELETE" : "POST", back ? rxLoanPath(id) : `${rxLoanPath(id)}/keep`, {});
    call("POST", LOAN.keepPath, {});
    const r = await get(marksPath(lo, hi));
    const r = on ? await api("POST", "/radio/gone", {}) : null;
    call(kind, "/radio/found");
    await api<Any>("POST", `/radio/gone/${encodeURIComponent(id)}?x=${y}`, body);
    del(somewhere);
    api(m, path, body);
    export async function get<T>(path: string): Promise<T> {
    """
    read = {(m, p and p.replace(PART, "{}"), e) for m, p, e, _ in page_calls(source, "x.ts")}
    gone = {(m, p) for m, p, _ in read if p is not None and not exists(m, p.replace("{}", PART))}
    assert {(m, e) for m, p, e in read if p is None} == {
        ("DELETE", "somewhere"),
        (None, "path"),  # passed on, but not listed (FORWARDED) for this function
        (None, 'kind, "/radio/found"'),  # its method can't be read
    }, read
    assert gone == {
        ("POST", "/api/manage/radio/gone/{}?x="),
        ("POST", "/api/manage/radio/gone"),  # the first branch of a conditional
    }, read
    assert {(m, p) for m, p, _ in read} >= {
        ("GET", "/api/manage/radio/found?limit=&offset="),
        ("DELETE", "/api/manage/receivers/{}/loan"),
        ("POST", "/api/manage/receivers/{}/loan/keep"),
        ("POST", "/api/manage/ear/keep"),
        ("GET", "/api/manage/radio/marks?"),
    }
    assert len(read) == 10, read  # the definition is no request


def test_every_request_a_test_makes_to_the_page_s_api_has_a_route() -> None:
    gone = []
    for f in sorted((ROOT / "tests").rglob("*.py")):
        if f == Path(__file__):
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        extra = _made_here(tree)
        for node, m, path in requests_in(tree):
            if path.startswith(PREFIX + "/") and not exists(m, path, extra):
                where = f"{f.relative_to(ROOT)}:{getattr(node, 'lineno', '?')}"
                gone.append(f"{where}: {m or 'any'} {path.replace(PART, '{…}')}")
    assert not gone, "tests ask for routes the page's API no longer has:\n" + "\n".join(gone)


def test_a_route_taken_away_is_found_whichever_way_a_test_writes_it() -> None:
    """The reading above, on paths that are gone, written each way a test writes one."""
    source = """
import pytest
NO_ROOM = pytest.param("POST", "/models/huge/fetch", "no_room", id="no room")
PAGE = [NO_ROOM]
ALL = [*PAGE, ("GET", "/gone-too", "x")]
@pytest.mark.parametrize(("method", "path", "code"), ALL)
def test_page(node, method, path, code):
    node.call(method, f"/api/manage{path}")
def ok(r, method, path, body=None):
    return r.call(method, "/api/manage/setup" + path, body)
def test_loop(node, rid):
    ok(node, "GET", "/gone")
    for path, body in (("/live/x", {}),):
        node.call("POST", f"/api/manage{path}", body)
    node.call("POST", f"/api/manage/live/{rid}/scan", {})
    node.call("DELETE", "/api/manage/live/x")
    node.call("POST", f"/api/manage/radio/found/{HZ}")
    node.call("DELETE", f"/api/manage/radio/found/{HZ}")
    assert node.call("POST", "/api/manage/nowhere")[0] == 404
    assert node.call("GET", "/api/manage/maybe")[0] in (200, 404)
"""
    found = {(m, p.replace(PART, "{}")) for _, m, p in requests_in(ast.parse(source))}
    gone = {(m, p) for m, p in found if not exists(m, p.replace("{}", PART))}
    assert gone == {
        ("POST", "/api/manage/models/huge/fetch"),  # a pytest.param, spread into a list
        ("GET", "/api/manage/gone-too"),
        ("GET", "/api/manage/setup/gone"),
        ("POST", "/api/manage/live/x"),
        ("POST", "/api/manage/live/{}/scan"),
        ("POST", "/api/manage/radio/found/{}"),  # the method is checked, not what is under it
        ("GET", "/api/manage/maybe"),  # not asserted to be none: it is asked for
    }, found
    assert ("DELETE", "/api/manage/live/x") in found - gone  # the page's one call still there
    assert not {p for _, p in found if "nowhere" in p}  # asked to be told there is none
