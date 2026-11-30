# SPDX-License-Identifier: Apache-2.0
"""Making something one of your stations is "add" everywhere the server speaks; "keep" means
storing alone (how long text is kept, what is kept of a kind of radio, keeping more of it).
The server's sentences (every string but docstrings) never say "keep … as a station", "a kept
station", or "follow" for adding the plan's finds."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from wavescribe.cli import build_parser

SRC = Path(__file__).resolve().parents[1] / "src" / "wavescribe"
KEEP_AS_STATION = re.compile(
    r"\b(keep|keeps|keeping|kept)\b[^.:;]{0,30}\bas (a |your )?stations?\b"
    r"|\bkept (station|channel)s?\b|\bstations? you keep\b|\buntil you keep\b",
    re.IGNORECASE,
)
FOLLOW = re.compile(r"(?<![\w_-])follow(s|ed|ing)?(?![\w_-])", re.IGNORECASE)
PLAN = ("radio/plan.py", "web/v1/plan.py")  # the plan's words: adding, never following


def _said(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text())
    docs = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and n.body and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }  # fmt: skip
    return [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant)
            and isinstance(n.value, str) and id(n) not in docs]  # fmt: skip


def test_the_server_never_says_keep_for_making_a_station() -> None:
    found = [f"{p.relative_to(SRC)}:{line}: {s[:80]!r}"
             for p in sorted(SRC.rglob("*.py")) for line, s in _said(p)
             if KEEP_AS_STATION.search(s)]  # fmt: skip
    assert found == []


def test_the_plan_adds_finds_and_never_follows_them() -> None:
    found = [f"{name}:{line}: {s[:80]!r}" for name in PLAN for line, s in _said(SRC / name)
             if FOLLOW.search(s)]  # fmt: skip
    assert found == []


def test_radio_plan_takes_add_and_still_the_earlier_keep_unlisted() -> None:
    parser = build_parser()
    assert parser.parse_args(["radio", "plan", "--add", "1,2"]).add == "1,2"
    assert parser.parse_args(["radio", "plan", "--keep", "3"]).add == "3"
    sub = next(a for a in parser._actions if a.dest == "command")
    radio = sub.choices["radio"]  # type: ignore[attr-defined]
    plan = next(a for a in radio._actions if getattr(a, "choices", None)
                and "plan" in a.choices).choices["plan"]  # fmt: skip
    usage = plan.format_help()
    assert "--add IDS" in usage and "--keep" not in usage
