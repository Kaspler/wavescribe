# SPDX-License-Identifier: Apache-2.0
"""scripts/check.py and .github/workflows/ci.yml say the same: every command a CI job runs is the
runner's setup or a step of the script, and every step runs in a job. A step whose tool is
missing is skipped on a contributor's machine and fails in CI. The pre-commit hook runs the
quick steps, the import check among them."""

import contextlib
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up
    spec.loader.exec_module(module)
    return module


check = load("check")
cc = load("commit_checks")

SETUP = ("brew install ", "sudo apt-get ", "uv sync", "npm ci ")  # the runner's, not checks
CALL = re.compile(r'python3 scripts/check\.py((?: [a-z-]+)+)(?: --base "\$BASE")?')


def runs(workflow: str) -> list[str]:
    """Each command a workflow's `run:` keys give: a line of a `|` block each, a `>` block whole."""
    commands, lines = [], workflow.splitlines()
    for i, line in enumerate(lines):
        if not (m := re.match(r"^(\s*)(?:- )?run: ?(.*)$", line)):
            continue
        indent, value = len(m[1]), m[2].strip()
        if value not in ("|", "|-", ">", ">-"):
            commands.append(value)
            continue
        block = []
        for more in lines[i + 1 :]:
            if more.strip() and len(more) - len(more.lstrip()) <= indent:
                break
            block.append(more.strip())
        commands += (
            [" ".join(filter(None, block))] if value[0] == ">" else list(filter(None, block))
        )
    return commands


def drift(workflow: str) -> list[str]:
    """What a workflow runs that isn't a step, and the steps it never runs."""
    problems, called = [], set()
    for command in runs(workflow):
        if command.startswith(SETUP):
            continue
        if not (m := CALL.fullmatch(command)):
            problems.append(f"runs {command!r}, not a step of scripts/check.py")
            continue
        steps = m[1].split()
        problems += [
            f"calls a step check.py doesn't know: {s}" for s in steps if s not in check.STEPS
        ]
        called |= set(steps)
    problems += [f"no job runs the step {s}" for s in check.STEPS if s not in called]
    return problems


def test_every_ci_command_is_setup_or_a_step_and_every_step_runs_in_a_job():
    assert drift((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")) == []


def test_the_nightly_run_holds_the_shells_format_strictly_by_a_known_step():
    nightly = runs((ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8"))
    calls = [c for c in nightly if c.startswith("python3 scripts/check.py")]
    assert calls == ["python3 scripts/check.py --strict shell-format"]


def runners_of(workflow: str, step: str) -> dict[str, str]:
    """Each job of a workflow that calls ``step`` of scripts/check.py, with its ``runs-on``."""
    found, job, runner = {}, None, None
    for line in workflow.splitlines():
        if m := re.fullmatch(r"  ([a-z0-9-]+):", line):
            job, runner = m[1], None
        elif m := re.fullmatch(r"    runs-on: (\S+)", line):
            runner = m[1]
        elif job and re.search(rf"python3 scripts/check\.py.* {step}\b", line):
            found[job] = runner
    return found


@pytest.mark.parametrize("workflow", ["ci.yml", "nightly.yml"])
def test_the_shells_format_runs_on_the_image_of_its_xcode_release(workflow):
    text = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
    image = f"xcode-{check.XCODE.split('.')[0]}"  # GitHub's, with each of that release's Xcodes
    assert set(runners_of(text, "shell-format").values()) == {image}


def test_a_job_of_the_shells_format_on_another_image_is_seen():
    jobs = (
        "jobs:\n  a:\n    runs-on: macos-latest\n    steps:\n"
        "      - run: python3 scripts/check.py shell-format\n"
        "  b:\n    runs-on: xcode-27\n    steps:\n"
        "      - run: python3 scripts/check.py --strict shell-format\n"
        "  c:\n    runs-on: xcode-27\n    steps:\n      - run: python3 scripts/check.py shell\n"
    )
    assert runners_of(jobs, "shell-format") == {"a": "macos-latest", "b": "xcode-27"}


def test_a_check_written_into_ci_or_a_step_no_job_runs_is_drift():
    steps = " ".join(check.STEPS)
    fine = (
        "jobs:\n  a:\n    steps:\n      - run: uv sync --locked\n"
        f"      - run: python3 scripts/check.py {steps}\n"
    )
    assert drift(fine) == []
    written = fine + "      - run: >-\n          uv run ruff\n          check .\n"
    assert drift(written) == ["runs 'uv run ruff check .', not a step of scripts/check.py"]
    block = fine + "      - run: |\n          echo hi\n          python3 scripts/check.py nope\n"
    assert drift(block) == [
        "runs 'echo hi', not a step of scripts/check.py",
        "calls a step check.py doesn't know: nope",
    ]
    fewer = fine.replace(" pytest", "")
    assert drift(fewer) == ["no job runs the step pytest"]


def test_a_missing_tool_skips_a_step_here_and_fails_it_in_ci(monkeypatch, capsys):
    def missing(_):
        raise check.Skip("no tool here: install it")

    monkeypatch.setitem(check.STEPS, "fake", check.Step("fake", "a step", missing))
    monkeypatch.delenv("CI", raising=False)
    assert check.main(["fake"]) == 0
    assert "fake" in (out := capsys.readouterr().out) and "skipped: no tool here" in out
    assert "0 passed, 0 failed, 1 skipped." in out
    monkeypatch.setenv("CI", "true")
    assert check.main(["fake"]) == 1
    assert "FAILED: no tool here: install it" in capsys.readouterr().out


def test_what_a_runner_lacks_and_cant_install_is_skipped_in_ci_too(monkeypatch, capsys):
    def lacking(_):
        raise check.Lacking("no Xcode 1.0 here")

    monkeypatch.setitem(check.STEPS, "fake", check.Step("fake", "a step", lacking))
    monkeypatch.setenv("CI", "true")
    assert check.main(["fake"]) == 0
    out = capsys.readouterr().out
    assert "::warning::no Xcode 1.0 here: fake is skipped" in out and "1 skipped." in out


def test_the_shells_format_is_skipped_without_its_xcode_release(monkeypatch):
    monkeypatch.setattr(check, "XCODE", "0.0")
    monkeypatch.delenv("XCODE", raising=False)
    with pytest.raises(check.Skip, match=r"no Xcode 0\.0 in /Applications|macOS only"):
        check.shell_format(check.Options(None))
    monkeypatch.setenv("XCODE", "/nowhere/Xcode.app")  # one given that isn't there
    with pytest.raises(check.Skip, match=r"no Xcode at /nowhere/Xcode\.app|macOS only"):
        check.shell_format(check.Options(None))


def test_a_swift_format_outside_the_xcode_is_not_its_own(monkeypatch, tmp_path):
    xcode = tmp_path / "Xcode.app"
    inside = xcode / "Contents/Developer/Toolchains/X.xctoolchain/usr/bin/swift-format"
    said = iter([f"{tmp_path}/other/swift-format\n", f"{inside}\n", ""])
    monkeypatch.setattr(
        check.subprocess, "run", lambda c, **_: subprocess.CompletedProcess(c, 0, next(said), "")
    )
    assert check.swift_format_in(xcode) is None
    assert check.swift_format_in(xcode) == inside
    assert check.swift_format_in(xcode) is None


def test_the_shells_format_passes_only_when_its_xcodes_tool_read_files(
    monkeypatch, tmp_path, capsys
):
    xcode, ran = tmp_path / "Xcode.app", []
    xcode.mkdir()
    tool, tracked = xcode / "swift-format", {"tool": None, "files": ""}
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("XCODE", str(xcode))
    monkeypatch.setattr(check, "run", lambda *command, env=None: ran.append(command) or True)
    monkeypatch.setattr(check, "swift_format_in", lambda _: tracked["tool"])
    monkeypatch.setattr(check, "git", lambda *args: tracked["files"])
    assert not check.shell_format(check.Options())
    assert "has no swift-format of its own" in capsys.readouterr().out and ran == []
    tracked["tool"] = tool
    assert not check.shell_format(check.Options())
    assert "the format check would read nothing" in capsys.readouterr().out and ran == []
    tracked["files"] = "macos/Shell/A.swift\0macos/Shell/B.swift\0"
    assert check.shell_format(check.Options())
    assert f"2 files, with {tool}:" in capsys.readouterr().out
    assert ran[-1] == (str(tool), "lint", "--strict", "macos/Shell/A.swift", "macos/Shell/B.swift")


@pytest.fixture
def uv_steps(monkeypatch):
    """The uv steps' commands, recorded: each answers what `ok` says of it."""
    ran, ok = [], {"sync": True}
    monkeypatch.setattr(check, "needs", lambda *_: None)
    monkeypatch.setattr(check, "git", lambda *args: "")
    monkeypatch.setattr(check, "run", lambda *c, env=None: ran.append(c) or ok.get(c[1], True))
    monkeypatch.delenv("UV_NO_SYNC", raising=False)
    check.synced.cache_clear()
    yield ran, ok
    check.synced.cache_clear()


def test_the_uv_steps_sync_the_environment_once_and_never_again(uv_steps):
    ran, _ = uv_steps
    assert check.main(["ruff", "types"]) == 0
    assert ran == [
        ("uv", "sync", "--locked"),
        ("uv", "run", "--no-sync", "ruff", "check", "."),
        ("uv", "run", "--no-sync", "ruff", "format", "--check", "."),
        ("uv", "run", "--no-sync", "basedpyright"),
    ]


def test_a_failed_sync_runs_no_uv_step_and_uv_no_sync_skips_it(uv_steps, monkeypatch, capsys):
    ran, ok = uv_steps
    ok["sync"] = False
    assert check.main(["ruff", "pytest"]) == 1
    assert ran == [("uv", "sync", "--locked")]
    assert "0 passed, 2 failed" in capsys.readouterr().out
    ran.clear()
    check.synced.cache_clear()
    monkeypatch.setenv("UV_NO_SYNC", "1")
    assert check.main(["types"]) == 0
    assert ran == [("uv", "run", "--no-sync", "basedpyright")]
    assert "UV_NO_SYNC is set: the environment is used as it is." in capsys.readouterr().out


def test_an_unknown_step_is_refused_with_the_list(capsys):
    assert check.main(["nope"]) == 2
    assert "No step nope. The steps: commit-checks, layers," in capsys.readouterr().err


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)


def hooked(root: Path) -> Path:
    """A repository with the scripts the hook runs and the hook installed; its package."""
    git(root, "init", "-q")
    for key, value in (("user.email", "t@example.invalid"), ("user.name", "T")):
        git(root, "config", key, value)
    (root / "scripts").mkdir()
    for name in ("check.py", "commit_checks.py", "check_layers.py"):
        shutil.copy(SCRIPTS / name, root / "scripts" / name)
    (root / "scripts/check_layers_allowed.txt").write_text("")
    package = root / "src/wavescribe"
    package.mkdir(parents=True)
    for name in ("__init__.py", "app.py", "store.py"):
        (package / name).write_text("")
    assert all(n.startswith("installed") for n in cc.install(cc.Repo(root)))
    return package


def test_the_hook_runs_the_quick_steps_and_the_import_check_reads_what_is_staged(tmp_path):
    assert {"commit-checks", "layers"} <= set(check.QUICK)
    store = hooked(tmp_path) / "store.py"
    store.write_text("from wavescribe import app\n")
    git(tmp_path, "add", "-A")
    held = git(tmp_path, "commit", "-qm", "store reaches up")
    said = held.stderr  # git gives a hook's output there
    assert held.returncode != 0 and "Points up a layer: store -> app" in said
    assert re.search(r"commit-checks +[\d.]+ s  passed\n  layers +[\d.]+ s  FAILED", said)
    store.write_text("")  # fixed, but not staged: the commit would still reach up
    assert git(tmp_path, "commit", "-qm", "store reaches up").returncode != 0
    git(tmp_path, "add", "-A")
    store.write_text("from wavescribe import app\n")  # staged fixed; the tree may differ
    done = git(tmp_path, "commit", "-qm", "store stays down")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_hook_older_than_the_checkout_says_to_install_it_again(tmp_path):
    hooked(tmp_path)
    repo = cc.Repo(tmp_path)
    assert cc.stale_hooks(repo) == []
    hook = cc.hooks_at(repo) / "pre-commit"
    hook.write_text(hook.read_text().replace("--quick", "--quick --older"))
    assert cc.stale_hooks(repo) == [
        "The installed pre-commit hook is older than this checkout's: run "
        "`python3 scripts/commit_checks.py install` to update it."
    ]
    git(tmp_path, "add", "-A")
    checked = subprocess.run(
        [sys.executable, "-I", "scripts/commit_checks.py", "check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "commit_checks.py install` to update it." in checked.stderr


def test_a_build_that_differs_says_whether_uncommitted_sources_made_it(monkeypatch, capsys):
    status = {"dist": " M src/wavescribe/web/dist/index.html\n", "frontend": ""}
    monkeypatch.setattr(check, "needs_page", lambda: None)
    monkeypatch.setattr(check, "run", lambda *command: True)
    monkeypatch.setattr(
        check, "git", lambda *args: status["dist" if check.DIST in args else "frontend"]
    )
    assert not check.page_build(check.Options())
    assert "isn't built from the committed sources: commit what it wrote" in capsys.readouterr().out
    status["frontend"] = " M frontend/src/lib/api-types.ts\0?? frontend/tests/new.test.mjs\0"
    assert not check.page_build(check.Options())  # made from the API's description, and a test
    assert "isn't built from the committed sources" in capsys.readouterr().out
    status["frontend"] += "R  frontend/src/New.tsx\0frontend/src/Old.tsx\0 M frontend/src/App.tsx\0"
    assert not check.page_build(check.Options())
    out = capsys.readouterr().out
    assert "sources have changes not committed, and the build is of them:\n" in out
    assert (
        "R  frontend/src/New.tsx\n M frontend/src/App.tsx\nCommit them with what the build" in out
    )


@pytest.mark.parametrize(
    ("version", "fits"), [("27.1", True), ("27.1.2", True), ("27.10", False), ("27.2", False)]
)
def test_the_shells_format_takes_any_xcode_of_its_release(version, fits):
    assert check.fits(version) is fits


def test_strict_fails_even_what_a_runner_lacks(monkeypatch, capsys):
    def lacking(_):
        raise check.Lacking("no Xcode 1.0 here")

    monkeypatch.setitem(check.STEPS, "fake", check.Step("fake", "a step", lacking))
    monkeypatch.delenv("CI", raising=False)
    assert check.main(["--strict", "fake"]) == 1
    assert "FAILED: no Xcode 1.0 here" in capsys.readouterr().out


def test_a_step_runs_alone_and_says_what_it_ran(capsys, monkeypatch):
    ran = []
    monkeypatch.setattr(check, "run", lambda *command: ran.append(command) or True)
    assert check.main(["layers"]) == 0
    assert ran == [(sys.executable, "-I", "scripts/check_layers.py")]
    out = capsys.readouterr().out
    assert "== layers: imports point down the layers" in out and "1 passed, 0 failed" in out


def test_new_code_takes_the_base_and_falls_back_to_the_last_commit(capsys, monkeypatch):
    ran = []
    monkeypatch.setattr(check, "run", lambda *command: ran.append(command) or True)
    monkeypatch.setattr(check, "git", lambda *args: "")  # no such commit here
    assert check.main(["new-code", "--base", ""]) == 0
    assert ran == [(sys.executable, "scripts/check_new_code.py", "--base", "HEAD^")]
    assert "No commit (none given) here: checking since the last one." in capsys.readouterr().out


def test_a_script_step_runs_isolated_or_says_why_not(uv_steps, monkeypatch):
    ran, _ = uv_steps
    monkeypatch.setattr(check, "needs_page", lambda *_: None)
    monkeypatch.setattr(check, "swift_format_in", lambda _: None)
    scripts = set()
    for step in check.STEPS.values():
        ran.clear()
        with contextlib.suppress(check.Skip):  # a platform it can't run on here
            step.check(check.Options())
        for command in (c for c in ran if c[0] == sys.executable):
            scripts.add(step.name)
            isolated = "-I" in command
            assert isolated or (step.check.__doc__ or "").startswith("Not isolated"), step.name
    assert {"commit-checks", "layers", "debt"} <= scripts
