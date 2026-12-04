# SPDX-License-Identifier: Apache-2.0
"""scripts/check_debt.py, run as CI runs it, on a small made-up tree: what older code breaks
is counted per file (own imports inside functions; the page files a test reads; private names a
test patches or sets), a count that
rises fails, a file that starts breaking a rule fails, one that falls passes with a note, and
`--update` only ever lowers the list."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_debt.py"

TREE = {
    "src/wavescribe/__init__.py": "",
    # Two of our own inside functions (one nested, one relative); the top one and another
    # package's inside a function aren't counted.
    "src/wavescribe/app.py": (
        "from wavescribe import store\n"
        "def run():\n"
        "    from wavescribe import pipeline\n"
        "    import numpy\n"
        "    def inner():\n"
        "        from . import radio\n"
    ),
    "src/wavescribe/store.py": "class Store:\n    def open(self):\n        import wavescribe.app\n",
    "src/wavescribe/clean.py": "import json\n",
    "frontend/src/lib/a.ts": "export const a = 1;\n",
    "frontend/src/radio/List.tsx": "export const List = 1;\n",
    "frontend/src/radio/Map.tsx": "export const Map = 1;\n",
    # Reads List by its path and Map through a helper; imports lib/a.ts, which isn't reading.
    "frontend/tests/list.test.mjs": (
        'import { a } from "../src/lib/a.ts";\n'
        'import { readFileSync } from "node:fs";\n'
        "const radio = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url));\n"
        'readFileSync(new URL("../src/radio/List.tsx", import.meta.url), "utf8");\n'
        'radio("Map.tsx");\n'
    ),
    "frontend/tests/clean.test.mjs": 'import { a } from "../src/lib/a.ts";\n',
    "tests/web/test_page.py": (
        "from pathlib import Path\n"
        "ROOT = Path(__file__).parents[2]\n"
        'PAGE = ROOT / "frontend" / "src"\n'
        'TEXT = (PAGE / "lib" / "a.ts").read_text()\n'
    ),
    # The checks' own tests name page files of the made-up trees they build.
    "tests/tooling/test_check_layers.py": 'TREE = {"frontend/src/lib/a.ts": ""}\nopen("x")\n',
}

# Three private names patched or set; its own `self._mine` and a read aren't held.
TREE["tests/core/test_app.py"] = (
    "from unittest.mock import patch\n"
    "from wavescribe import app\n"
    "def test_it(monkeypatch, fake):\n"
    '    monkeypatch.setattr(app, "_clock", None)\n'
    '    patch("wavescribe.app._now")\n'
    "    fake._closed = True\n"
    "    assert app._ready\n"
    "class Fake:\n"
    "    def __init__(self):\n"
    "        self._mine = 1\n"
)

LIST_TEST = TREE["frontend/tests/list.test.mjs"]


def run(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/check_debt.py", *args],
        cwd=tree,
        capture_output=True,
        text=True,
        check=False,
    )


def write(tree: Path, path: str, text: str) -> None:
    (tree / path).parent.mkdir(parents=True, exist_ok=True)
    (tree / path).write_text(text, encoding="utf-8")


def listed(tree: Path) -> dict:
    return json.loads((tree / "scripts" / "debt_baseline.json").read_text(encoding="utf-8"))


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for path, text in TREE.items():
        write(tmp_path, path, text)
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "check_debt.py")
    shutil.copy(SCRIPT.with_name("tree_at.py"), tmp_path / "scripts" / "tree_at.py")
    assert run(tmp_path, "--write").returncode == 0
    return tmp_path


def test_imports_of_our_own_modules_inside_functions_are_counted(tree):
    assert listed(tree)["imports inside functions"] == {
        "src/wavescribe/app.py": 2,
        "src/wavescribe/store.py": 1,
    }
    done = run(tree)
    assert done.returncode == 0
    assert "imports inside functions, 3 in 2 files" in done.stdout


def test_a_count_that_rises_fails(tree):
    write(tree, "src/wavescribe/app.py", TREE["src/wavescribe/app.py"] + "    from . import x\n")
    done = run(tree)
    assert done.returncode == 1
    assert (
        "src/wavescribe/app.py, imports of Wavescribe's own modules inside functions: 3, 2 listed"
        in done.stdout
    )


def test_a_file_that_starts_breaking_a_rule_fails(tree):
    write(tree, "src/wavescribe/clean.py", "def f():\n    from wavescribe import app\n")
    done = run(tree)
    assert done.returncode == 1
    assert "src/wavescribe/clean.py, imports of" in done.stdout
    assert ": 1, none listed" in done.stdout


def test_a_count_that_falls_passes_and_asks_for_the_list_to_be_lowered(tree):
    write(tree, "src/wavescribe/store.py", "from wavescribe import app\n")
    done = run(tree)
    assert done.returncode == 0
    assert "Fewer than listed in src/wavescribe/store.py" in done.stdout
    assert "--update" in done.stdout


def test_update_lowers_the_list_and_never_raises_or_adds(tree):
    write(tree, "src/wavescribe/store.py", "from wavescribe import app\n")
    write(
        tree,
        "src/wavescribe/app.py",
        TREE["src/wavescribe/app.py"] + "    from . import x\n    from . import y\n",
    )
    write(tree, "src/wavescribe/clean.py", "def f():\n    from wavescribe import app\n")
    assert run(tree, "--update").returncode == 0
    assert listed(tree)["imports inside functions"] == {"src/wavescribe/app.py": 2}
    assert run(tree).returncode == 1


def test_write_takes_in_what_a_merge_brought(tree):
    write(tree, "src/wavescribe/clean.py", "def f():\n    from wavescribe import app\n")
    assert run(tree).returncode == 1
    assert run(tree, "--write").returncode == 0
    assert listed(tree)["imports inside functions"]["src/wavescribe/clean.py"] == 1
    assert run(tree).returncode == 0


def test_the_list_reads_line_by_line_in_order(tree):
    text = (tree / "scripts" / "debt_baseline.json").read_text(encoding="utf-8")
    assert text.index('"src/wavescribe/app.py": 2') < text.index('"src/wavescribe/store.py": 1')
    assert text.endswith("}\n")


def test_without_a_list_it_says_how_to_make_one(tree):
    (tree / "scripts" / "debt_baseline.json").unlink()
    done = run(tree)
    assert done.returncode == 1
    assert "--write" in done.stdout


def test_the_page_files_a_test_reads_are_listed_by_test_file(tree):
    assert listed(tree)["page source read by tests"] == {
        "frontend/tests/list.test.mjs": ["radio/List.tsx", "radio/Map.tsx"],
        "tests/web/test_page.py": ["lib/a.ts"],
    }


def test_a_test_reading_another_page_file_fails(tree):
    write(tree, "frontend/tests/list.test.mjs", LIST_TEST + 'readFileSync("../src/lib/a.ts");\n')
    done = run(tree)
    assert done.returncode == 1
    assert "frontend/tests/list.test.mjs, page files whose text it reads: also lib/a.ts" in (
        done.stdout
    )


def test_a_new_test_reading_page_source_fails(tree):
    write(
        tree,
        "frontend/tests/new.test.mjs",
        'import { readFileSync } from "node:fs";\nreadFileSync("../src/radio/List.tsx");\n',
    )
    done = run(tree)
    assert done.returncode == 1
    assert "frontend/tests/new.test.mjs, page files whose text it reads: also radio/List.tsx" in (
        done.stdout
    )


def test_a_test_that_lists_a_folder_of_the_page_reads_every_file(tree):
    write(
        tree,
        "frontend/tests/clean.test.mjs",
        'import { readdirSync, readFileSync } from "node:fs";\n'
        'for (const f of readdirSync(new URL("../src/radio/", SRC))) readFileSync(f);\n',
    )
    assert "also *" in run(tree).stdout


def test_update_drops_a_page_file_no_longer_read_and_adds_none(tree):
    write(
        tree,
        "frontend/tests/list.test.mjs",
        LIST_TEST.replace('radio("Map.tsx");\n', 'readFileSync("../src/lib/a.ts");\n'),
    )
    assert "Fewer than listed in frontend/tests/list.test.mjs" in run(tree).stdout
    assert run(tree, "--update").returncode == 0
    entries = listed(tree)["page source read by tests"]
    assert entries["frontend/tests/list.test.mjs"] == ["radio/List.tsx"]
    assert run(tree).returncode == 1


def test_private_names_a_test_patches_or_sets_are_counted_and_reads_shown(tree):
    assert listed(tree)["private names in tests"] == {"tests/core/test_app.py": 3}
    done = run(tree)
    assert "private names in tests, 3 in 1 files" in done.stdout
    assert "Private names read in tests, not held: 1 in 1 files." in done.stdout

    app_test = TREE["tests/core/test_app.py"]
    write(tree, "tests/core/test_app.py", app_test + "    app._other = 2\n")
    done = run(tree)
    assert done.returncode == 1
    assert "tests/core/test_app.py, private names patched or set: 4, 3 listed" in done.stdout


def test_a_page_file_drawn_through_the_render_helper_is_not_read(tree):
    write(
        tree,
        "frontend/tests/drawn.test.mjs",
        'import { readFileSync } from "node:fs";\n'
        'import { page as draw, render } from "./render.mjs";\n'
        'const { Map } = await draw("radio/Map.tsx");\n'
        'readFileSync(new URL("../src/radio/List.tsx", import.meta.url));\n',
    )
    assert run(tree, "--write").returncode == 0
    entries = listed(tree)["page source read by tests"]
    assert entries["frontend/tests/drawn.test.mjs"] == ["radio/List.tsx"]
