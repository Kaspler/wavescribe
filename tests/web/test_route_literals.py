# SPDX-License-Identifier: Apache-2.0
"""Every path to the API (``/api/v1/…``) written as a literal in the tests, the page, the Mac app,
the commands and the agent tools names a route its table has: with or without its leading slash, and
for an f-string or a template its head up to the first part written as a variable, which must begin
some route. In the page, its tests and the Mac app, every other ``/api/…`` or ``/audio/…`` path is
one of the page's own addresses or one left for later (web/v1/parity.py OWN and LATER), and each of
those is named there; the Python files also name outside services' ``/api/…`` addresses (the tests
stand in for them), so only their ``/api/v1`` paths are read. Where the call it sits in names its
method as a literal on the same line (``node.call("DELETE", …)``, ``fetch(…, {method: "POST"})``),
the route must have that method too. A literal is a string that starts with the path (or follows a
substitution, as ``f"{url}/api/v1/…"``), so a sentence or a comment that names a route isn't one. A
route taken away while something still names it fails here, with the file, the line and the
literal."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from wavescribe.web import v1  # noqa: F401 (its modules fill the table)
from wavescribe.web.v1 import parity
from wavescribe.web.v1.table import PREFIX, ROUTES

ROOT = Path(__file__).resolve().parents[2]
WHERE = (
    ("tests", ("*.py",)),
    ("frontend/src", ("*.ts", "*.tsx")),
    ("frontend/tests", ("*.mjs", "*.ts")),
    ("macos", ("*.swift",)),
    ("src/wavescribe", ("cli.py", "*_cli.py")),
    ("src/wavescribe/agent", ("*.py",)),
)
# A path that starts a string (after a quote or a backtick) or follows a substitution's end.
LITERAL = re.compile(r"""(?<=["'`}])(?:/?api/|/audio/)[^\s"'`?#,;:)\]]*""")
# The API: the paths read in the Python files too.
TABLED = re.compile(r"/?api/v1(?:/|$)")
# Where a path stops being written out: a substitution (``${…}``, ``{…}``, Swift's ``\(…)``).
VARIABLE = re.compile(r"\$?\{|\\\(")
# The method of the call a path sits in: a literal just before it, or ``method: "…"`` after it.
BEFORE = re.compile(r"""["'](GET|POST|PUT|PATCH|DELETE)["'][^()]*$""")
AFTER = re.compile(r"""^[^()]*method:\s*["'](GET|POST|PUT|PATCH|DELETE)["']""")
# A path the rest is joined to (``"/api/v1/setup" + path``): its head, as one cut at a variable.
JOINED = re.compile(r"""["'`]\s*\+""")
# Paths written precisely because no route answers them (with a method, for that method only):
# a method a route never had.
NOT_REQUESTS = {
    "tests/radio/test_radio_achievements.py": {"POST api/v1/radio/achievements"},
    "tests/web/test_v1_audit_act.py": {"GET api/v1/nowhere"},  # a probe's miss is audited
    # Asked for because nothing answers them: the logs stay on the machine.
    "tests/web/test_microphone_kept.py": {"api/v1/logs"},
}
# Lines whose paths are a function's inputs, not requests: how the page names what a refused
# address was for, old addresses among them.
INPUT_LINES = {"frontend/tests/terms.test.mjs": re.compile(r"\bwhatFor\(")}


def _tables() -> list[tuple[str, re.Pattern[str], str]]:
    """Each route: its method, a pattern to match a whole path, a template to begin with."""
    table: list[tuple[str, re.Pattern[str], str]] = []
    for r in ROUTES:
        path = PREFIX + r.path
        whole = re.compile("^" + re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(path)) + "$")
        table.append((r.method, whole, re.sub(r"\{\w+\}", "{}", path)))
    return table + _own()


def _own() -> list[tuple[str, re.Pattern[str], str]]:
    """The page's own addresses and those left for later, as routes: ``{}`` one part, a last
    ``/`` everything under it."""
    out = []
    for key in (*parity.OWN, *parity.LATER):
        method, path = key.split(" ", 1)
        whole = re.escape(path).replace(r"\{\}", "[^/]+") + (".*" if path.endswith("/") else "")
        out.append((method, re.compile(f"^{whole}$"), path))
    return out


def _literals() -> list[tuple[str, str, bool, str | None]]:
    """``(file:line, literal, cut, method)``: each path literal, cut at its first variable
    part, with the method its call names on that line, if it does."""
    found = []
    for folder, globs in WHERE:
        for glob in globs:
            for f in sorted((ROOT / folder).rglob(glob)):
                if "node_modules" in f.parts or f == Path(__file__):
                    continue
                rel = f.relative_to(ROOT).as_posix()
                skip, inputs = NOT_REQUESTS.get(rel, set()), INPUT_LINES.get(rel)
                for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                    if inputs is not None and inputs.search(line):
                        continue
                    for m in LITERAL.finditer(line):
                        text = m.group(0)
                        if f.suffix == ".py" and not TABLED.match(text):
                            continue
                        head = VARIABLE.split(text, maxsplit=1)[0]
                        said = BEFORE.search(line[: m.start()]) or AFTER.search(line[m.end() :])
                        method = said.group(1) if said else None
                        bare = head.lstrip("/")
                        if bare in skip or f"{method} {bare}" in skip:
                            continue
                        cut = head != text or JOINED.match(line[m.end() :]) is not None
                        found.append((f"{rel}:{n}", "/" + bare, cut, method))
    return found


def answered(
    table: list[tuple[str, re.Pattern[str], str]], path: str, cut: bool, method: str | None
) -> bool:
    """A route of ``table`` answers ``path`` (or begins with it, when it was ``cut``), with
    ``method`` where it is known; one that ends in ``/`` answers everything under it."""
    rows = [(p, t) for m, p, t in table if method is None or m == method]
    if cut or path.endswith("/") or path == "/api/v1":
        return any(t.startswith(path) or (t.endswith("/") and path.startswith(t)) for _, t in rows)
    return any(p.match(path) for p, _ in rows)


def test_every_route_literal_names_a_route_the_tables_have() -> None:
    table, literals = _tables(), _literals()
    assert len(literals) > 500  # the walk reads what it should
    assert sum(1 for *_, m in literals if m) > 300  # and the methods of most calls
    missing = [
        f"{where}: {method or 'any'} {path}"
        for where, path, cut, method in literals
        if not answered(table, path, cut, method)
    ]
    assert not missing, "no route answers these:\n" + "\n".join(missing)


def test_each_of_the_page_s_own_addresses_is_named_where_it_is_used() -> None:
    literals = [(path, cut, method) for _, path, cut, method in _literals()]
    unused = [
        f"{method} {template}"
        for method, whole, template in _own()
        if not template.startswith("/feed/")
        and not any(answered([(method, whole, template)], p, cut, m) for p, cut, m in literals)
    ]
    assert unused == []  # the feed's ticket, under /feed/v1, isn't read here


def test_each_address_left_for_later_names_the_v1_route_that_does_it() -> None:
    table = _tables()
    for key, why in parity.LATER.items():
        said = re.search(r"\b(GET|POST|DELETE) (/api/v1/[^\s,;:]+)", why)
        assert said, f"{key}: {why}"
        assert answered(table, said.group(2), False, said.group(1)), f"{key}: {why}"


@pytest.mark.parametrize(
    ("line", "literal", "method"),
    [
        ('r.call("GET", "/api/v1/stations")', "/api/v1/stations", "GET"),
        ('call(f, "GET", "api/v1/radio/look")', "/api/v1/radio/look", "GET"),
        ('f"{r.url}/api/v1/radio/ear"', "/api/v1/radio/ear", None),
        ("v1(`/api/v1/stations/${id}/start`)", "/api/v1/stations/", None),
        ('node.call("DELETE", f"/api/v1/receivers/{rid}/loan")', "/api/v1/receivers/", "DELETE"),
        ('fetch("/api/v1/radio/look", { method: "POST" })', "/api/v1/radio/look", "POST"),
        ('ask("POST", x) or get("/api/v1/stations")', "/api/v1/stations", None),
        ('fetchRead("/api/state")', "/api/state", None),
        ("fetchRead(`/api/alerts/${id}`)", "/api/alerts/", None),
        ('url.appending(path: "api/notify/\\(id)/\\(answer)")', "/api/notify/", None),
        ("`/audio/${encodeURIComponent(source)}.pcm`", "/audio/", None),
    ],
)
def test_a_literal_is_read_with_its_method_and_cut_at_a_variable(
    line: str, literal: str, method: str | None
) -> None:
    m = LITERAL.search(line)
    assert m is not None
    assert "/" + VARIABLE.split(m.group(0), maxsplit=1)[0].lstrip("/") == literal
    said = BEFORE.search(line[: m.start()]) or AFTER.search(line[m.end() :])
    assert (said.group(1) if said else None) == method


def test_a_deleted_method_on_a_living_path_is_caught() -> None:
    table = _tables()
    assert answered(table, "/api/v1/stations/a", False, "DELETE")
    assert not answered(table, "/api/v1/radio/plan", False, "DELETE")  # its GET lives on


def test_an_address_of_the_page_s_own_answers_what_is_under_it() -> None:
    table = _tables()
    assert answered(table, "/api/guides/video/", False, "GET")
    assert answered(table, "/api/guides/hardware/img/a.png", False, None)
    assert answered(table, "/audio/ear.pcm", False, "GET")
    assert not answered(table, "/audio/a/b.pcm", False, "GET")  # one part, no more
    assert not answered(table, "/api/state", False, "POST")
    assert not answered(table, "/api/somewhere", False, None)


def test_a_route_named_in_a_sentence_or_a_comment_is_no_literal() -> None:
    assert LITERAL.findall("// GET /api/v1/radio/events: what happened") == []
    assert LITERAL.findall('"POST /api/v1/radio/confirmations/utility/listen"') == []
    assert LITERAL.findall('type: "audio/wav"') == []  # a kind of file, not an address
