# SPDX-License-Identifier: Apache-2.0
"""scripts/debt_baseline.json as the commit checks keep it: a commit of only the lists raises a
line no further than the code measures, the list is never removed, and one brought back is held
to the last it was."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "commit_checks.py"
spec = importlib.util.spec_from_file_location("commit_checks", SCRIPT)
assert spec is not None and spec.loader is not None
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

APP = "src/wavescribe/app.py"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def imports(n: int) -> str:
    """A module whose function imports n of our own modules inside it."""
    return "def f() -> None:\n" + "".join(f"    import wavescribe.m{i}\n" for i in range(n))


def listing(n: int) -> str:
    return json.dumps({"imports inside functions": {APP: n}}, indent=2) + "\n"


def stage(root: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git(root, "add", "-A")


@pytest.fixture
def repo(tmp_path: Path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "core.excludesFile", "/dev/null")
    git(tmp_path, "config", "core.hooksPath", "/dev/null")
    stage(tmp_path, {"src/wavescribe/__init__.py": "", APP: imports(1), cc.DEBT_LIST: listing(1)})
    git(tmp_path, "commit", "-qm", "init")
    return cc.Repo(tmp_path)


def test_a_commit_of_only_the_lists_raises_a_line_to_what_the_code_measures_no_further(repo):
    stage(repo.root, {cc.DEBT_LIST: listing(2)})
    held = cc.check_debt(repo)
    assert len(held) == 1 and "above what the code measures, for src/wavescribe/app.py" in held[0]
    stage(repo.root, {APP: imports(2), cc.DEBT_LIST: listing(1)})
    git(repo.root, "commit", "-qm", "a merge brought it in")  # the hook didn't run
    stage(repo.root, {cc.DEBT_LIST: listing(2)})
    assert cc.check_debt(repo) == []


def test_the_list_is_never_removed_and_comes_back_no_higher_than_it_was(repo):
    git(repo.root, "rm", "-q", cc.DEBT_LIST)
    held = cc.check_debt(repo)
    assert len(held) == 1 and "The commit removes scripts/debt_baseline.json" in held[0]
    git(repo.root, "commit", "-qm", "removed without the hook")
    stage(repo.root, {APP: imports(3), cc.DEBT_LIST: listing(3)})
    held = cc.check_debt(repo)
    assert len(held) == 1 and "raises scripts/debt_baseline.json" in held[0]


def head(root: Path, short: bool = False) -> str:
    args = ["git", "rev-parse", *(["--short=9"] if short else []), "HEAD"]
    return subprocess.run(args, cwd=root, capture_output=True, text=True).stdout.strip()


def test_ci_holds_each_commit_that_raised_the_list_beside_code_or_past_it(repo):
    base = head(repo.root)
    stage(repo.root, {APP: imports(3), cc.DEBT_LIST: listing(2)})
    git(repo.root, "commit", "-qm", "picked with no hook")
    bad = head(repo.root, short=True)
    stage(repo.root, {cc.DEBT_LIST: listing(3)})
    git(repo.root, "commit", "-qm", "debt: baseline after a merge")
    problems = cc.check_debt(cc.Repo(repo.root, against=base))
    assert len(problems) == 1 and problems[0].startswith(f"Commit {bad} raises")
    stage(repo.root, {cc.DEBT_LIST: listing(5)})
    git(repo.root, "commit", "-qm", "only the list, past the code")
    problems = cc.check_debt(cc.Repo(repo.root, against=base))
    assert len(problems) == 2 and "above what the code measures" in problems[1]


def test_ci_holds_a_merged_branch_commit_by_commit_not_the_merge(repo):
    base = head(repo.root)
    git(repo.root, "checkout", "-qb", "side")
    stage(repo.root, {APP: imports(2)})
    git(repo.root, "commit", "-qm", "older code, with no hook")
    stage(repo.root, {cc.DEBT_LIST: listing(2)})
    git(repo.root, "commit", "-qm", "debt: baseline after older code")
    git(repo.root, "checkout", "-q", "-")
    stage(repo.root, {"NOTES.md": "main\n"})
    git(repo.root, "commit", "-qm", "main work")
    git(repo.root, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    # The merge's diff from main holds the list and more; each of its commits is fine.
    assert cc.check_debt(cc.Repo(repo.root, against=base)) == []
