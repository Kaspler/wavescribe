# SPDX-License-Identifier: Apache-2.0
"""A small made-up repository for scripts/check_new_code.py's tests, and the script run on it
as the hook and CI run it."""

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SCRIPT = SCRIPTS / "check_new_code.py"
PAGE_MODULES = SCRIPTS.parent / "frontend" / "node_modules"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def stage(root: Path, files: dict[str, str | None]) -> None:
    for path, text in files.items():
        if text is None:
            (root / path).unlink()
            continue
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git(root, "add", "-A")


def commit(root: Path, files: dict[str, str | None]) -> None:
    stage(root, files)
    git(root, "commit", "-qm", "change")


def check(root: Path, *args: str) -> tuple[int, str, str]:
    run = subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=root, capture_output=True, text=True
    )
    return run.returncode, run.stdout, run.stderr


def made_repo(root: Path) -> Path:
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "Test")
    git(root, "config", "core.excludesFile", "/dev/null")  # no global ignores
    git(root, "config", "core.hooksPath", "/dev/null")
    commit(root, {".gitignore": "frontend/node_modules\n", "src/wavescribe/__init__.py": ""})
    return root


def function(name: str, lines: int) -> str:
    """A function of ``lines`` lines, from its `def` to its last."""
    return f"def {name}() -> None:\n" + "    x = 1\n" * (lines - 1)
