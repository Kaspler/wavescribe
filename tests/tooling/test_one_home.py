# SPDX-License-Identifier: Apache-2.0
"""Two counts scripts/check_debt.py keeps besides the older ones: the page's `Any`, and each job
scripts/one_home.toml gives one home. Every job's home is there in the tree, its pattern finds
its own bad line and not its fine one, and a file that starts doing the job elsewhere fails with
its lines, why, the fixes and what is still fine; the page's `Any` counts where it stands for a
type, never in an import, a comment, a string or the page's words."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def run(tree: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/check_debt.py"], cwd=tree, capture_output=True, text=True
    )


def write(tree: Path, path: str, text: str) -> None:
    (tree / path).parent.mkdir(parents=True, exist_ok=True)
    (tree / path).write_text(text, encoding="utf-8")


def load_debt():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import check_debt
    finally:
        sys.path.remove(str(SCRIPTS))
    return check_debt


debt = load_debt()
JOBS = debt.jobs((SCRIPTS / "one_home.toml").read_text(encoding="utf-8"))


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for name in ("check_debt.py", "tree_at.py", "one_home.toml"):
        write(tmp_path, f"scripts/{name}", (SCRIPTS / name).read_text(encoding="utf-8"))
    write(tmp_path, "src/wavescribe/__init__.py", "")
    write(tmp_path, "frontend/src/lib/http.ts", "export type Any = any;\n")
    assert (
        subprocess.run(
            [sys.executable, "scripts/check_debt.py", "--write"], cwd=tmp_path, capture_output=True
        ).returncode
        == 0
    )
    return tmp_path


@pytest.mark.parametrize("job", JOBS, ids=[job.name for job in JOBS])
def test_each_job_has_its_home_and_its_pattern_finds_its_bad_line_not_its_fine_one(job):
    assert all((ROOT / home).is_file() for home in job.home), job.home
    assert job.pattern.search(job.bad) and not job.pattern.search(job.fine)
    rule = next(r for r in debt.RULES if r.key == f"one home: {job.name}")
    elsewhere = f"{job.under[0].rstrip('/')}/elsewhere{job.suffixes[0]}"
    if not job.under[0].endswith("/"):  # a module, not a folder
        elsewhere = f"{job.under[0]}{job.suffixes[0]}"
    comment = "#" if elsewhere.endswith(".py") else "//"
    text = f"{job.bad}\n{job.fine}\n{comment} {job.bad}\n"
    assert rule.watches(elsewhere) and not any(rule.watches(home) for home in job.home)
    assert rule.count(elsewhere, text, frozenset()) == 1 and rule.finds(elsewhere, text) == [1]


def test_a_file_that_starts_doing_a_job_outside_its_home_fails_with_lines_and_fixes(tree):
    write(tree, "frontend/src/radio/List.tsx", 'const ok = 1;\nconst r = await fetch("/x");\n')
    done = run(tree)
    assert done.returncode == 1
    assert "frontend/src/radio/List.tsx, lines doing page requests outside" in done.stdout
    assert "(CONTRIBUTING.md, One home per job)" in done.stdout
    assert '     frontend/src/radio/List.tsx:2  const r = await fetch("/x");' in done.stdout
    assert "   Why: One place adds the token" in done.stdout
    assert "     1. Call `v1(...)` from lib/http.ts" in done.stdout
    assert "   Still fine: `fetch` in lib/http.ts" in done.stdout


def test_a_page_file_naming_the_confirmations_route_fails_outside_its_home(tree):
    for home in ("frontend/src/lib/confirmations.ts", "frontend/src/lib/api-types.ts"):
        write(tree, home, 'v1("POST", "/api/v1/radio/confirmations/{kind}/{act}");\n')
    assert run(tree).returncode == 0
    write(
        tree,
        "frontend/src/radio/data.ts",
        'await v1("POST", "/api/v1/radio/confirmations/{kind}/{act}", ask);\n',
    )
    done = run(tree)
    assert done.returncode == 1
    assert "frontend/src/radio/data.ts, lines doing radio confirmations outside" in done.stdout
    assert "confirmKind(kind, act)" in done.stdout


PAGE = (
    'import { type Any, v1 } from "../lib/http";\n'
    'export type { Any } from "../lib/http";\n'
    "// Any comment naming Any isn't one\n"
    "type Row = { data: Any; rows: Any[] };\n"  # 4: two
    'const said = "Any receiver";\n'
    "const p = <p>Any receiver will do</p>;\n"
    "export function load(): Promise<Any> {\n"  # 7
    "  return v1(`/radio/${'Any'}`);\n"
    "}\n"
)


def test_the_pages_any_counts_where_it_stands_for_a_type_and_nowhere_else(tree):
    assert debt.page_any("frontend/src/radio/Row.tsx", PAGE) == [4, 4, 7]
    write(tree, "frontend/src/radio/Row.tsx", PAGE)
    done = run(tree)
    assert done.returncode == 1
    assert "frontend/src/radio/Row.tsx, uses of the page's `Any`: 3, none listed" in done.stdout
    assert "frontend/src/radio/Row.tsx:7  export function load(): Promise<Any> {" in done.stdout


def test_the_api_types_are_made_not_written_and_arent_counted():
    rule = next(r for r in debt.RULES if r.key == "page Any")
    assert not rule.watches("frontend/src/lib/api-types.ts") and rule.watches("frontend/src/a.ts")


def test_a_tree_without_the_list_of_homes_counts_no_job(tree):
    (tree / "scripts" / "one_home.toml").unlink()
    shutil.copy(SCRIPTS / "check_debt.py", tree / "scripts" / "check_debt.py")
    write(tree, "frontend/src/radio/List.tsx", 'await fetch("/x");\n')
    assert run(tree).returncode == 0
