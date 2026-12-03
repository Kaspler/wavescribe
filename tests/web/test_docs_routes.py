# SPDX-License-Identifier: Apache-2.0
"""What a person can do stays described: every ``/api/v1`` route is named in docs/API.md, and
every screen of the page names the section of a shipped guide that describes it
(``DESCRIBED`` in frontend/src/lib/router.ts). With the page's routes held to ``/api/v1``
(web/v1/parity.py, tests/web/test_api_v1.py), every ``/api/v1`` route a ``wavescribe api``
command (tests/web/test_api_cli.py) and every command in docs/COMMANDS.md
(tests/tooling/test_docs_commands.py), this is what of CONTRIBUTING's rule (a change updates its
guide, the API and the CLI) can be checked by a machine."""

from __future__ import annotations

import re
from pathlib import Path

from wavescribe import guides
from wavescribe.guides import GUIDES

ROOT = Path(__file__).resolve().parents[2]
API_DOC = ROOT / "docs" / "API.md"
ROUTER = ROOT / "frontend" / "src" / "lib" / "router.ts"
SETTINGS = ROOT / "frontend" / "src" / "manage" / "Manage.tsx"

# One code span of a row's first cell: a method with or without a path, or a path written short.
_METHOD = r"(GET|POST|PUT|PATCH|DELETE)"
_SPAN = re.compile(rf"`(?:{_METHOD}(?: ((?:/api/v1|…|/)[^`?\s]*))?|((?:…|/)[^`?\s]*))[^`]*`")


def _key(method: str, path: str) -> str:
    """``METHOD /path`` under ``/api/v1``, every path parameter written ``{}``."""
    return f"{method} {re.sub(r'\{[^}]*\}', '{}', path.removeprefix('/api/v1') or '/')}"


def named_routes(markdown: str) -> set[str]:
    """The routes the tables' first cells name, by API.md's own way of writing them: a method
    alone belongs to the path after it (at the end of the cell, to the one before), and a path
    written short (``…/undo``, ``/stop``) is beside the one before, with its method."""
    out: set[str] = set()
    for line in markdown.splitlines():
        if not line.startswith("|"):
            continue
        cell = line.split("|")[1]
        pending: list[str] = []
        last: str | None = None
        prev: str | None = None
        for m in _SPAN.finditer(cell):
            method, path = m.group(1) or prev, m.group(2) or m.group(3)
            prev = method
            if path and not path.startswith("/api/v1"):
                if last is None:
                    continue
                tail = path.removeprefix("…")
                first = "/" + tail.strip("/").split("/")[0]
                at = last.rfind(first)
                path = (last[:at] if at >= 0 else last.rsplit("/", 1)[0]) + tail
            if path and method:
                out.update(_key(p, path) for p in [*pending, method])
                pending, last = [], path
            elif method:
                pending.append(method)
        if last:
            out.update(_key(p, last) for p in pending)
    return out


def test_the_way_api_md_writes_routes_is_read() -> None:
    row = (
        "| `GET`, `POST /api/v1/radio/antennas`, `POST`, `DELETE /api/v1/radio/antennas/{id}` |\n"
        "| `GET /api/v1/outputs`, `POST` |\n"
        "| `POST /api/v1/receivers/{id}/move`, `…/undo` |\n"
        "| `POST`, `DELETE /api/v1/radio/ear/scan`, `POST …/scan/lockout` |\n"
        "| `POST /api/v1/models/{id}/fetch`, `/stop` |\n"
        "| `GET /api/v1/radio/scans?lo=…&hi=…` | says `GET /api/v1/elsewhere` |\n"
    )
    assert named_routes(row) == {
        "GET /radio/antennas",
        "POST /radio/antennas",
        "POST /radio/antennas/{}",
        "DELETE /radio/antennas/{}",
        "GET /outputs",
        "POST /outputs",
        "POST /receivers/{}/move",
        "POST /receivers/{}/undo",
        "POST /radio/ear/scan",
        "DELETE /radio/ear/scan",
        "POST /radio/ear/scan/lockout",
        "POST /models/{}/fetch",
        "POST /models/{}/stop",
        "GET /radio/scans",
    }


def test_every_api_route_is_named_in_the_api_guide_and_nothing_else_is() -> None:
    from wavescribe.web.v1 import ROUTES

    named = named_routes(API_DOC.read_text(encoding="utf-8"))
    routes = {_key(r.method, r.path) for r in ROUTES}
    assert not routes - named, (
        f"docs/API.md's tables don't name {sorted(routes - named)}: give each a row under "
        "Routes (route, scope, what it does)"
    )
    assert not named - routes, f"docs/API.md names routes there aren't: {sorted(named - routes)}"


# -- the page's screens ------------------------------------------------------------------------


def _table(source: str, name: str) -> dict[str, str]:
    """The entries of ``export const <name>: Record<…> = { key: "value", … };``."""
    block = re.search(rf"export const {name}\b[^=]*=\s*\{{(.*?)\n\}};", source, re.S)
    assert block, f"router.ts has no {name}"
    return dict(re.findall(r'^\s*([a-z]+):\s*"([^"]+)",?\s*$', block.group(1), re.M))


def _section_exists(target: str) -> bool:
    file, _, anchor = target.partition("#")
    shipped = {g.file for g in GUIDES if g.tracked}
    if file not in shipped:
        return False
    if not anchor:
        return True
    _title, sections = guides.outline((ROOT / "docs" / file).read_text(encoding="utf-8"))
    return anchor in {s["anchor"] for s in sections}


def test_every_screen_names_the_guide_section_that_describes_it() -> None:
    router = ROUTER.read_text(encoding="utf-8")
    route_type = re.search(r"export type Route =(.*?);\n", router, re.S)
    assert route_type
    kinds = set(re.findall(r'kind: "([a-z]+)"', route_type.group(1)))
    described = _table(router, "DESCRIBED")
    assert set(described) == kinds, "DESCRIBED in router.ts names each kind of screen once"
    pages = set(re.findall(r'^\s*\[\s*"([a-z]+)",\s*"', SETTINGS.read_text(encoding="utf-8"), re.M))
    settings = _table(router, "SETTINGS_DESCRIBED")
    assert pages and set(settings) == pages, "SETTINGS_DESCRIBED names each of Settings' pages"
    wrong = {k: v for k, v in {**described, **settings}.items() if not _section_exists(v)}
    assert not wrong, (
        f"these screens name a guide section that doesn't exist: {wrong}. Name the shipped guide "
        "and the heading's anchor (GitHub's) that describes the screen, or write that section"
    )


def test_api_md_gives_a_scan_s_limits_as_the_band_plans_make_them() -> None:
    """How many channels a scan may list, and its body's bytes, come from the widest band heard
    by ear in bands.toml: API.md's numbers are those."""
    from wavescribe.web.v1.radio import SCAN_BODY, SCAN_MAX

    text = " ".join(API_DOC.read_text(encoding="utf-8").split())
    assert f"{SCAN_MAX:,} channels, in a body of up to {SCAN_BODY:,} bytes" in text
