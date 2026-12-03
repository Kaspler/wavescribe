# SPDX-License-Identifier: Apache-2.0
"""No test file imports another: what several share lives in tests/support, in a module named
for what it holds, so that a test file can be moved, renamed or deleted on its own."""

import ast
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]


def _is_test_module(name: str) -> bool:
    """``tests.test_x`` or ``tests.<area>.test_x``."""
    parts = name.split(".")
    return parts[0] == "tests" and parts[-1].startswith("test_")


def imported_test_files(source: str) -> list[str]:
    """The test modules ``source`` imports, in each way Python has of importing one."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:  # relative: `from .test_x import y`, `from . import test_x`
                names = [module] if module else [a.name for a in node.names]
                found += [
                    "." * node.level + n for n in names if n.split(".")[-1].startswith("test_")
                ]
            elif _is_test_module(module):
                found.append(module)
            elif module.split(".")[0] == "tests":
                found += [f"{module}.{a.name}" for a in node.names if a.name.startswith("test_")]
        elif isinstance(node, ast.Import):
            found += [a.name for a in node.names if _is_test_module(a.name)]
    return found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("from tests.radio.test_look import two", ["tests.radio.test_look"]),
        ("from tests.test_look import two", ["tests.test_look"]),
        ("from tests.radio import test_look", ["tests.radio.test_look"]),
        ("import tests.radio.test_look as look", ["tests.radio.test_look"]),
        ("def f():\n    from tests.web.test_feed import node", ["tests.web.test_feed"]),
        ("from .test_look import two", [".test_look"]),
        ("from . import test_look", [".test_look"]),
        ("from tests.support.look import two", []),
        ("from tests import helpers, story_fixture", []),
        ("import tests.fake_world", []),
    ],
)
def test_each_way_of_importing_a_test_file_is_seen(source: str, found: list[str]) -> None:
    assert imported_test_files(source) == found


def test_no_test_file_imports_another() -> None:
    found = {
        str(path.relative_to(TESTS.parent)): imported
        for path in sorted(TESTS.rglob("*.py"))
        if (imported := imported_test_files(path.read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "a test file imports another: move what they share into a module of tests/support "
        f"named for what it holds, and import it from there: {found}"
    )
