# SPDX-License-Identifier: Apache-2.0
"""scripts/check_layers.py, run as CI runs it, on a small made-up tree: imports point down the
layers, in Python and in the page, and its list of older upward imports only shrinks."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_layers.py"

TREE = {
    "src/wavescribe/__init__.py": "",
    "src/wavescribe/app.py": "from wavescribe import pipeline\n",
    "src/wavescribe/pipeline.py": "from wavescribe.store import Store\n",
    # Up from store: at the top, inside a function, and under TYPE_CHECKING all count.
    "src/wavescribe/store.py": (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from wavescribe.pipeline import Pipeline\n"
        "class Store:\n"
        "    def start(self):\n"
        "        from wavescribe import app\n"
    ),
    "src/wavescribe/radio/__init__.py": "",
    "src/wavescribe/radio/service.py": "from . import words\n",
    # radio.words is placed in the domain layer, below the rest of radio.
    "src/wavescribe/radio/words.py": "from .service import Service\n",
    "src/wavescribe/web/__init__.py": "",
    "src/wavescribe/web/server.py": "from ..app import App\nfrom wavescribe.radio import words\n",
    "frontend/src/App.tsx": 'import { a } from "./lib/a";\n',
    "frontend/src/lib/a.ts": 'import { b } from "../radio/b";\n',
    "frontend/src/radio/b.ts": 'import { a } from "../lib/a";\n',
}
UPWARD = [
    "frontend/src/lib/a.ts -> frontend/src/radio/b",
    "radio.words -> radio.service",
    "store -> app",
    "store -> pipeline",
]


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = root / "scripts" / "check_layers.py"
    return subprocess.run(
        [sys.executable, "-I", str(script), *args], capture_output=True, text=True, check=False
    )


def listed(root: Path) -> list[str]:
    text = (root / "scripts" / "check_layers_allowed.txt").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line and not line.startswith("#")]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for path, text in TREE.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "check_layers.py")
    return tmp_path


def test_upward_imports_are_found_and_the_first_write_lists_them(tree):
    assert run(tree, "--write").returncode == 0
    assert listed(tree) == UPWARD
    done = run(tree)
    assert done.returncode == 0 and "4 older ones listed" in done.stdout


def test_a_new_upward_import_fails_and_names_itself(tree):
    run(tree, "--write")
    (tree / "src/wavescribe/rules").mkdir()
    (tree / "src/wavescribe/rules/__init__.py").write_text(
        "from wavescribe import app\n", encoding="utf-8"
    )
    done = run(tree)
    assert done.returncode == 1
    assert "Points up a layer: rules -> app" in done.stdout

    assert run(tree, "--write").returncode == 0
    assert "rules -> app" not in listed(tree)  # writing never adds one


def test_a_listed_import_that_is_gone_fails_until_its_line_is_dropped(tree):
    run(tree, "--write")
    (tree / "src/wavescribe/store.py").write_text("class Store: ...\n", encoding="utf-8")
    done = run(tree)
    assert done.returncode == 1
    assert "No longer imported: store -> app." in done.stdout
    assert "No longer imported: store -> pipeline." in done.stdout

    assert run(tree, "--write").returncode == 0
    assert listed(tree) == UPWARD[:2]
    assert run(tree).returncode == 0


def test_a_listed_import_keeps_the_reason_beside_it_through_a_write(tree):
    run(tree, "--write")
    allowed = tree / "scripts" / "check_layers_allowed.txt"
    text = allowed.read_text(encoding="utf-8")
    allowed.write_text(
        text.replace("store -> app\n", "store -> app  # until it moves\n"), encoding="utf-8"
    )
    assert run(tree).returncode == 0

    (tree / "frontend/src/lib/a.ts").write_text("export const a = 1;\n", encoding="utf-8")
    assert run(tree, "--write").returncode == 0
    assert listed(tree) == [UPWARD[1], "store -> app  # until it moves", UPWARD[3]]
