# SPDX-License-Identifier: Apache-2.0
"""scripts/check_new_code.py's sizes, held against scripts/size_baseline.json on a small made-up
repository: a listed function may not grow past its line, a long function not listed is new
(or moved: `--write` moves its line), a new file over 600 lines and a file not listed over 800
that grows past 800 are held, and a file listed over 800 that grows is printed. The list only
falls: a commit that raises it and changes more is held, a move or a rename pays for itself, a
commit of only the lists raises it, and CI holds each commit of a range so."""

import json
from pathlib import Path

import pytest

from tests.support.new_code import check, commit, function, git, made_repo, stage

LIST = "scripts/size_baseline.json"
FILLER = "".join(f"# line {n}\n" for n in range(1, 2000))


def lines(n: int) -> str:
    return FILLER[: FILLER.index(f"# line {n + 1}\n")]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    made_repo(tmp_path)
    stage(
        tmp_path,
        {
            "src/wavescribe/long.py": function("grow", 85) + "\n\n" + function("stay", 90),
            "src/wavescribe/old.py": function("moving", 95),
            "src/wavescribe/near.py": lines(790),
            "src/wavescribe/huge.py": lines(900),
        },
    )
    assert check(tmp_path, "--write")[0] == 0
    commit(tmp_path, {})
    return tmp_path


def listed(root: Path) -> dict:
    return json.loads((root / LIST).read_text())


def test_write_lists_each_function_over_80_lines_and_each_file_over_600(repo):
    assert listed(repo) == {
        "files": {"src/wavescribe/huge.py": 900, "src/wavescribe/near.py": 790},
        "functions": {
            "src/wavescribe/long.py": {"grow": 85, "stay": 90},
            "src/wavescribe/old.py": {"moving": 95},
        },
    }


GROWN = {
    "src/wavescribe/long.py": function("grow", 87) + "\n\n" + function("stay", 90),
    "src/wavescribe/old.py": "",
    "src/wavescribe/moved.py": function("moving", 95),
    "src/wavescribe/fresh.py": function("fresh", 81),
    "src/wavescribe/wide.py": lines(601),
    "src/wavescribe/near.py": lines(810),
    "src/wavescribe/huge.py": lines(905),
}


def test_sizes_are_held_against_the_list_and_a_big_listed_file_grown_is_printed(repo):
    stage(repo, GROWN)
    code, out, said = check(repo)
    assert code == 1
    assert "long.py:1  grow: listed at 85 lines, now 87" in said and "stay" not in said
    assert "fresh.py:1  fresh: 81 lines" in said
    assert "moved.py:1  moving: 95 lines; listed in src/wavescribe/old.py: `--write`" in said
    assert "A new file over 600 lines, 1" in said and "wide.py:1  601 lines" in said
    assert "A file that grows past 800 lines, 1" in said
    assert "near.py:1  was 790 lines, now 810" in said
    assert "grows 1 file over 800 lines by 5 lines: src/wavescribe/huge.py +5 (now 905)" in out
    assert "old.py:1  moving: listed at 95 lines, now gone" in said


def test_a_list_raised_with_the_code_is_held_but_a_move_pays_for_itself(repo):
    stage(repo, GROWN)
    check(repo, "--write")
    git(repo, "add", "-A")
    code, _, said = check(repo)
    assert code == 1 and said.count("raises scripts/size_baseline.json") == 1
    for up in (
        "src/wavescribe/long.py grow (85 → 87 lines)",
        "src/wavescribe/fresh.py fresh (not listed → 81 lines)",
        "src/wavescribe/wide.py (not listed → 601 lines)",
        "src/wavescribe/near.py (790 → 810 lines)",
    ):
        assert up in said
    assert "moving" not in said and "huge.py" not in said  # moved; listed over 800 already
    git(repo, "reset", "-q", "--hard")
    git(repo, "clean", "-qfd")
    stage(repo, {"src/wavescribe/old.py": "", "src/wavescribe/moved.py": function("moving", 95)})
    check(repo, "--write")
    git(repo, "add", "-A")
    assert check(repo)[0] == 0


def test_a_commit_of_only_the_lists_raises_them(repo):
    stage(repo, {"src/wavescribe/long.py": function("grow", 87) + "\n\n" + function("stay", 90)})
    git(repo, "commit", "-qm", "an older merge brought it in")  # the hook didn't run
    check(repo, "--write")
    git(repo, "add", LIST)
    assert check(repo)[0] == 0


def test_a_renamed_file_takes_its_lines_along(repo):
    git(repo, "mv", "src/wavescribe/long.py", "src/wavescribe/longer.py")
    code, _, said = check(repo)
    assert code == 1 and "longer.py:1  listed as src/wavescribe/long.py" in said
    check(repo, "--write")
    git(repo, "add", "-A")
    assert check(repo)[0] == 0


def test_ci_holds_each_commit_of_the_range_that_raised_the_list_with_code(repo):
    git(repo, "checkout", "-qb", "work")
    stage(repo, {"src/wavescribe/long.py": function("grow", 87) + "\n\n" + function("stay", 90)})
    check(repo, "--write")
    commit(repo, {})
    code, _, said = check(repo, "--base", "main")
    assert code == 1 and "Commit " in said and "long.py grow (85 → 87 lines)" in said


def test_a_line_left_above_the_code_holds_until_written(repo):
    stage(repo, {"src/wavescribe/long.py": function("grow", 82) + "\n\n" + function("stay", 90)})
    code, _, said = check(repo)
    assert code == 1 and "long.py:1  grow: listed at 85 lines, now 82" in said
    check(repo, "--write")
    git(repo, "add", "-A")
    assert check(repo)[0] == 0


def test_only_the_same_name_or_a_rename_at_its_length_pays_for_a_new_line(repo):
    stage(repo, {"src/wavescribe/long.py": function("grow", 85) + "\n\n" + function("other", 89)})
    check(repo, "--write")
    git(repo, "add", "-A")
    code, _, said = check(repo)
    assert code == 1 and "long.py other (not listed → 89 lines)" in said
    stage(repo, {"src/wavescribe/long.py": function("grow", 85) + "\n\n" + function("kept", 90)})
    check(repo, "--write")
    git(repo, "add", "-A")
    assert check(repo)[0] == 0  # renamed in its file, at its length


def test_a_commit_of_only_the_lists_raises_no_line_past_the_code(repo):
    raised = listed(repo)
    raised["functions"]["src/wavescribe/long.py"]["grow"] = 99
    stage(repo, {LIST: json.dumps(raised, indent=2) + "\n"})
    code, _, said = check(repo)
    assert code == 1 and "above what the code measures, for src/wavescribe/long.py grow" in said


def test_the_list_is_never_removed_nor_brought_back_higher(repo):
    git(repo, "rm", "-q", LIST)
    code, _, said = check(repo)
    assert code == 1 and "The commit removes scripts/size_baseline.json" in said
    git(repo, "commit", "-qm", "removed without the hook")
    stage(repo, {"src/wavescribe/long.py": function("grow", 99) + "\n\n" + function("stay", 90)})
    check(repo, "--write")
    git(repo, "add", "-A")
    code, _, said = check(repo)
    assert code == 1 and "long.py grow (85 → 99 lines)" in said
