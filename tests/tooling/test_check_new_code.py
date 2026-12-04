# SPDX-License-Identifier: Apache-2.0
"""scripts/check_new_code.py, run as the hook and CI run it, on a small made-up repository: each
rule holds a known-bad new line with where it is, why and how to fix it; older lines and lines
moved from elsewhere pass; a reason in words lifts a rule and is printed; a waiver for a whole
file always holds; tests are counted, not held. The sizes are test_check_new_code_sizes.py's."""

import importlib.util
import shutil
import tomllib
from pathlib import Path

import pytest

from tests.support.new_code import (
    PAGE_MODULES,
    SCRIPTS,
    check,
    commit,
    function,
    git,
    made_repo,
    stage,
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return made_repo(tmp_path)


BAD_PY = (
    "from typing import Any, cast\n"  # 1
    "\n"
    "cache = {}\n"  # 3: state
    "\n"
    "\n"
    "def load(path):\n"  # 6: annotations
    "    global cache\n"  # 7: state
    "    try:\n"
    "        return cast(dict, path)\n"  # 9: cast
    "    except Exception:\n"  # 10: except
    "        return None\n"
    "\n"
    "\n"
    "def shape(row: dict[str, Any]) -> Any:\n"  # 14: Any, but not dict[str, Any]
    "    return row  # type: ignore[return-value]\n"  # 15: ignore
)


def test_each_python_rule_holds_a_new_line_with_where_why_and_how_to_fix_it(repo):
    stage(repo, {"src/wavescribe/bad.py": BAD_PY})
    code, _, said = check(repo)
    assert code == 1
    for title, line in (
        ("`Any` in new Python, 1", "bad.py:14  def shape"),
        ("`cast()` in new Python, 1", "bad.py:9  "),
        ("An ignore without its reason, 1", "bad.py:15  "),
        ("A broad `except` that neither raises again nor logs, 1", "bad.py:10  "),
        ("A new or changed function without annotations, 1", "bad.py:6  load: parameter path"),
        ("New module-level state, 2", "bad.py:3  cache = {}"),
    ):
        assert title in said and line in said
    assert "bad.py:7  global cache" in said
    assert "Why: `Any` switches the type checker off" in said
    assert "1. Name the real type" in said and 'CONTRIBUTING.md, "New code"' in said
    assert "Still fine: `dict[str, Any]`" in said


def test_older_lines_pass_and_a_changed_function_must_be_annotated(repo):
    commit(repo, {"src/wavescribe/bad.py": BAD_PY})
    stage(repo, {"src/wavescribe/bad.py": BAD_PY + "\n\n" + function("added", 3)})
    assert check(repo)[0] == 0
    stage(repo, {"src/wavescribe/bad.py": BAD_PY.replace("return None", "return {}")})
    code, _, said = check(repo)
    assert code == 1 and "bad.py:6  load: parameter path and its return" in said
    assert "Any" not in said and "cast" not in said


def test_a_reason_in_words_lifts_a_rule_and_is_printed_a_number_alone_does_not(repo):
    stage(
        repo,
        {
            "src/wavescribe/ok.py": (
                "from typing import Any\n\n\n"
                "def f(x: Any) -> None:  # allowed: the library ships no types\n"
                "    try:\n"
                "        pass\n"
                "    except Exception:  # noqa: BLE001 the caller reports it\n"
                "        pass\n\n\n"
                "def g(y: Any) -> None:  # allowed: #123\n"
                "    z = 1  # type: ignore[assignment]  # the stand-in has no type\n"
                "    from os import path  # noqa: F401 (fixture)\n"
                "    from os import sep  # noqa: F401 TODO\n"
                "    from os import curdir  # noqa: F401 wip, fix later\n"
            )
        },
    )
    code, out, said = check(repo)
    assert "ok.py:4  `Any` in new Python: the library ships no types" in out
    assert "ok.py:7  a broad `except` that neither raises again nor logs: the caller" in out
    assert code == 1 and "ok.py:11  " in said and "needs its reason in words" in said
    assert "An ignore without its reason, 2" in said and "ok.py:14  from os import sep" in said
    assert "ok.py:15  from os import curdir" in said


def test_tests_are_counted_not_held_but_an_ignore_there_holds(repo):
    test = "from typing import Any\n\n\ndef test_it(fake: Any):\n    assert fake\n"
    stage(repo, {"tests/test_it.py": test})
    code, out, _ = check(repo)
    assert code == 0
    assert "In tests, 1 new lines break a rule, counted and not held: `Any` in new Python 1" in out
    stage(repo, {"tests/test_it.py": test + "    fake.x = 1  # type: ignore[attr-defined]\n"})
    assert check(repo)[0] == 1


SWIFT = (
    "import Foundation\n"
    "\n"
    'let url = URL(string: "http://example.invalid/!")!\n'  # 3: the `)!`, not the string's
    "let data = try! Data(contentsOf: url)\n"  # 4
    "let n = value as! Int\n"  # 5
    "let same = a != b\n"
    "let off = !flag  // a comment with a bang!\n"
    "let k = value! // allowed: set in init, before anything reads it\n"  # 8: accepted
)


def test_the_shell_holds_force_unwraps_in_its_sources_and_not_its_tests(repo):
    stage(
        repo,
        {"macos/Shell/Sources/App/A.swift": SWIFT, "macos/Shell/Tests/AppTests/T.swift": SWIFT},
    )
    code, out, said = check(repo)
    assert code == 1 and "A force unwrap, `try!` or `as!` in the shell, 3" in said
    assert all(f"Sources/App/A.swift:{n}  " in said for n in (3, 4, 5))
    assert "Tests/" not in said and "A.swift:8  " in out


def test_code_moved_from_another_file_is_not_new_but_a_line_added_with_it_is(repo):
    commit(repo, {"src/wavescribe/old.py": BAD_PY})
    stage(repo, {"src/wavescribe/old.py": "", "src/wavescribe/moved.py": BAD_PY})
    assert check(repo)[0] == 0
    stage(repo, {"src/wavescribe/moved.py": BAD_PY + "\n\ndef more(x: Any) -> None:\n    pass\n"})
    code, _, said = check(repo)
    assert code == 1 and "`Any` in new Python, 1" in said and "moved.py:18  def more" in said


def test_only_code_and_tests_removed_pay_for_lines_and_a_test_line_only_for_a_tests(repo):
    commit(repo, {"docs/notes.md": "x: Any = 1\n", "tests/test_a.py": "y: Any = 2\n"})
    stage(
        repo,
        {
            "docs/notes.md": "",
            "tests/test_a.py": "",
            "src/wavescribe/a.py": "from typing import Any\n\nx: Any = 1\ny: Any = 2\n",
        },
    )
    code, _, said = check(repo)
    assert code == 1 and "`Any` in new Python, 2" in said


LOGGED = (
    "import logging\n\nlog = logging.getLogger(__name__)\n\n\n"
    "def run() -> None:\n    try:\n        go()\n    except Exception:\n"
    '        log.exception("it failed")\n'
)
BLIND = "def run() -> None:\n    try:\n        go()\n    except Exception:\n        pass\n"


def test_a_moved_line_pays_only_where_it_broke_the_same_rule_before(repo):
    local = "def kept() -> list[int]:\n    cache: list[int] = []\n    return cache\n"
    commit(repo, {"src/wavescribe/a.py": LOGGED, "src/wavescribe/b.py": local})
    stage(
        repo,
        {
            "src/wavescribe/a.py": "",
            "src/wavescribe/b.py": "",
            "src/wavescribe/c.py": BLIND + "\n\ncache: list[int] = []\n",
        },
    )
    code, _, said = check(repo)
    assert code == 1 and "c.py:4  except Exception:" in said  # its log stayed behind
    assert "c.py:8  cache" in said  # a local, now at module level
    faults = {"src/wavescribe/a.py": BLIND, "src/wavescribe/b.py": "cache: list[int] = []\n"}
    commit(repo, faults | {"src/wavescribe/c.py": None})
    stage(
        repo,
        {
            "src/wavescribe/a.py": "",
            "src/wavescribe/b.py": "",
            "src/wavescribe/c.py": BLIND + "\n\ncache: list[int] = []\n",
        },
    )
    assert check(repo)[0] == 0  # the same faults, moved


def test_a_whole_file_waiver_moved_to_another_file_still_holds(repo):
    commit(repo, {"src/wavescribe/a.py": "# ruff: noqa: E501 long lines\nx = 1\n"})
    stage(
        repo,
        {
            "src/wavescribe/a.py": "x = 1\n",
            "src/wavescribe/b.py": "# ruff: noqa: E501 long lines\n",
        },
    )
    code, _, said = check(repo)
    assert code == 1 and "A waiver for a whole file, 1" in said and "b.py:1  " in said


def test_a_waiver_for_a_whole_file_holds_whatever_its_reason(repo):
    stage(
        repo,
        {
            "src/wavescribe/w.py": (
                "# type: ignore  # older code\n"  # 1: before the code
                '"""A module."""\n'
                "# pyright: basic\n"  # 3
                "# ruff: noqa: E501 long lines\n"  # 4
                "x = 1  # type: ignore[assignment]  # the stand-in has no type\n"
                "y = 2  # kinds allowed: broadcast\n"
            )
        },
    )
    code, out, said = check(repo)
    assert code == 1 and "A waiver for a whole file, 3" in said
    assert all(f"w.py:{n}  " in said for n in (1, 3, 4)) and "w.py:5" not in said
    assert "w.py:5  # type: ignore[assignment]: the stand-in has no type" in out


def test_allowed_lifts_a_rule_only_where_the_comment_starts_with_it(repo):
    stage(
        repo,
        {"src/wavescribe/a.py": "from typing import Any\n\nx: Any = 1  # kinds allowed: all\n"},
    )
    code, _, said = check(repo)
    assert code == 1 and "a.py:3  x: Any = 1" in said


def test_ci_holds_what_a_branch_adds_since_it_left_its_base(repo):
    git(repo, "checkout", "-qb", "work")
    commit(repo, {"src/wavescribe/a.py": "from typing import Any\n\nx: Any = 1\n"})
    commit(repo, {"src/wavescribe/b.py": "y = 2\n"})
    code, _, said = check(repo, "--base", "main")
    assert code == 1 and "a.py:3  x: Any = 1" in said
    assert check(repo)[0] == 0  # nothing staged
    assert check(repo, "--base", "nowhere")[0] == 2


def test_a_change_to_the_page_without_its_parser_is_held_with_the_command_to_install_it(repo):
    stage(repo, {"frontend/src/a.ts": "export const a = 1;\n"})
    code, _, said = check(repo)
    assert code == 1 and "npm ci --prefix frontend" in said


TSX = (
    'import type { Any } from "../lib/http";\n'
    "\n"
    "export function Row(props: { rx?: number; data: Any }) {\n"  # 3: Any
    "  const a: any = props.data;\n"  # 4: any
    "  const b = props.data as number;\n"  # 5: cast
    '  const c = ["x"] as const;\n'
    "  const d = props.rx!;\n"  # 7: non-null
    "  // @ts-ignore\n"  # 8: directive
    "  const e = 1;\n"
    "  // eslint-disable-next-line no-console -- printed once while the page starts\n"
    "  console.log(a, b, c, d, e);\n"
    "  const f = props.data as number; // allowed: the server sends it for every kind\n"
    "  return f;\n"
    "}\n"
    "// @ts-nocheck older code\n"  # 15: the whole file
    "/* eslint-disable */ // -- older code\n"  # 16: the whole file
)


@pytest.mark.skipif(
    shutil.which("node") is None or not (PAGE_MODULES / "vite" / "package.json").is_file(),
    reason="needs node and the page's packages (npm ci --prefix frontend); the page job has them",
)
def test_each_page_rule_holds_a_new_line_read_by_the_pages_own_parser(repo):
    (repo / "frontend").mkdir()
    (repo / "frontend" / "node_modules").symlink_to(PAGE_MODULES)
    stage(repo, {"frontend/src/radio/Row.tsx": TSX})
    code, out, said = check(repo)
    assert code == 1
    for title, lines in (
        ("`any` or `Any` in the page, 2", (3, 4)),
        ("An `as` cast in the page, 1", (5,)),
        ("A non-null `!` in the page, 1", (7,)),
        ("A TypeScript or ESLint directive without its reason, 1", (8,)),
    ):
        assert title in said and all(f"Row.tsx:{n}  " in said for n in lines)
    assert "Row.tsx:12  an `as` cast in the page: the server sends it" in out
    assert "Row.tsx:10  eslint-disable-next-line: printed once while the page starts" in out
    assert (
        "A waiver for a whole file, 2" in said and "Row.tsx:15  " in said and "Row.tsx:16  " in said
    )


def test_every_rule_has_its_words():
    rules = tomllib.loads((SCRIPTS / "new_code_rules.toml").read_text())
    assert len(rules) == 18
    for key, rule in rules.items():
        assert rule["title"] and rule["why"] and rule["fixes"] and rule["allowed"], key
        assert rule.get("tests", "count") in ("count", "hold", "skip"), key


def test_the_commit_checks_hold_a_commit_to_them_and_leave_ci_to_the_page_job(repo):
    spec = importlib.util.spec_from_file_location("commit_checks", SCRIPTS / "commit_checks.py")
    assert spec is not None and spec.loader is not None
    cc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cc)
    stage(repo, {"src/wavescribe/new.py": "from typing import Any\n\nx: Any = 1\n"})
    held = cc.check_new_code(cc.Repo(repo))
    assert len(held) == 1 and held[0].startswith("`Any` in new Python, 1 (CONTRIBUTING.md")
    assert "src/wavescribe/new.py:3  x: Any = 1" in held[0]
    assert cc.check_new_code(cc.Repo(repo, against="HEAD")) == []
    stage(repo, {"src/wavescribe/new.py": "x: int = 1\n"})
    assert cc.check_new_code(cc.Repo(repo)) == []
