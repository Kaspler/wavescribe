# SPDX-License-Identifier: Apache-2.0
"""scripts/check_layers.py, run as CI runs it, on a small made-up tree: imports point down the
layers, in Python and in the page, its list of older upward imports only shrinks, and only
wavescribe/platform imports the modules some systems lack or asks which system it runs on."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_layers.py"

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


def test_only_the_platform_package_imports_what_some_systems_lack(tree):
    run(tree, "--write")
    (tree / "src/wavescribe/platform").mkdir()
    (tree / "src/wavescribe/platform/__init__.py").write_text(
        "import fcntl, platform, sys\nIS_MAC = sys.platform == 'darwin'\n"
        "def usage():\n    import resource\n",
        encoding="utf-8",
    )
    assert run(tree).returncode == 0  # where it belongs, at the top or inside a function

    (tree / "src/wavescribe/pipeline.py").write_text(
        "import resource\nfrom fcntl import flock\nimport os, platform, sys\n"
        "from wavescribe import platform as ours\n"
        "if sys.platform == 'darwin' or os.name == 'nt': pass\n",
        encoding="utf-8",
    )
    done = run(tree)
    assert done.returncode == 1
    said = [line.rpartition(": ")[2] for line in done.stdout.splitlines() if "or asks" in line]
    assert said == [
        "pipeline imports resource.",
        "pipeline imports fcntl.",
        "pipeline asks platform.",  # Python's own; wavescribe's is fine
        "pipeline asks sys.platform.",
        "pipeline asks os.name.",
    ]


def test_only_the_platform_package_runs_macos_own_programs(tree):
    run(tree, "--write")
    (tree / "src/wavescribe/platform").mkdir()
    (tree / "src/wavescribe/platform/mac.py").write_text(
        "import subprocess\nCAFFEINATE = '/usr/bin/caffeinate'\n"
        "def pages():\n    return subprocess.run(['vm_stat'])\n",
        encoding="utf-8",
    )
    (tree / "src/wavescribe/doctor.py").write_text(
        "ACTIONS = ('say', 'notify')\nNAMES = {'defaults', 'station'}\n"
        "SPOKEN = 'say' in ('say', 'speak')\nWHERE = 'run /usr/bin/caffeinate -i by hand'\n",
        encoding="utf-8",
    )
    assert run(tree).returncode == 0  # in platform, words in a tuple or a sentence: all fine

    (tree / "src/wavescribe/pipeline.py").write_text(
        "import subprocess\nAWAKE = '/usr/bin/caffeinate'\nUSB = ['ioreg', '-l']\n"
        "subprocess.run(['vm_stat'])\nsubprocess.run(('say', 'hello'))\n"
        "subprocess.run(['osascript'] + ['-e', 'beep'])\n"
        "subprocess.Popen(args=['afplay', 'chime.wav'])\n",
        encoding="utf-8",
    )
    done = run(tree)
    assert done.returncode == 1
    said = [line.rpartition(": ")[2] for line in done.stdout.splitlines() if "programs:" in line]
    # By its path, with an option, given to a call (first or as args=), joined to more.
    assert sorted(said) == [
        "pipeline runs /usr/bin/caffeinate.",
        "pipeline runs afplay.",
        "pipeline runs ioreg.",
        "pipeline runs osascript.",
        "pipeline runs say.",
        "pipeline runs vm_stat.",
    ]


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
