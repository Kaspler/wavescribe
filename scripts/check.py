#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Every check CI runs, as named steps: what to run before a pull request, and what each job in
.github/workflows/ci.yml calls, so that the two say the same (tests/tooling/test_check_steps.py
holds them to it). The pre-commit hook runs the quick steps.

    python3 scripts/check.py                     # every step
    python3 scripts/check.py ruff types          # the steps named, in that order
    python3 scripts/check.py --quick             # the hook's: commit-checks and layers, on
                                                 # what is staged
    python3 scripts/check.py commit-checks --base origin/main
                                                 # the commit checks over a branch
    python3 scripts/check.py --list              # each step and what it checks
    python3 scripts/check.py --strict shell-format
                                                 # a step that can't run here fails (nightly)

Each step says what it runs and the summary says how each went. A step whose tool isn't here is
skipped, with how to get it; in CI (`CI` set), where each job installs its tools, it fails. What
a runner may lack and its job can't install (Xcode 27.1, which the shell's format is checked
with, and which its jobs take from GitHub's `xcode-27` image) is skipped there too, with a
warning, and fails in the nightly run (`--strict`), so that a skip that lasts is seen.
The steps that run in the project's environment sync it to uv.lock once (`uv sync --locked`, as
CI does), then run without syncing (`uv run --no-sync`), so no step changes it; with
`UV_NO_SYNC` set, the environment is used as it is.
`TEST_WORKERS` sets pytest's processes (`auto`, one per CPU, by default; `0` runs them in one).

Standard library only, so it runs on any Python 3.11+ without the project's environment.
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
DIST = "src/wavescribe/web/dist"
BASELINE = ".basedpyright/baseline.json"
SHELL = re.compile(rb"#!.*[/ ](ba|da|k|z)?sh( |$)")  # a first line that runs a shell
# The Xcode the shell was formatted with (27.1.x): swift-format's rules change between releases.
# The jobs that check it run on GitHub's image for its major release (`xcode-27`), which carries
# each 27.x; tests/tooling/test_check_steps.py holds ci.yml and nightly.yml to it.
XCODE = "27.1"
# What the import check reads: in the hook, written out as they are staged.
LAYERS = (
    "scripts/check_layers.py",
    "scripts/check_layers_allowed.txt",
    "src/wavescribe",
    "frontend/src",
)
SHELLCHECK = [
    *("uvx", "--from", "shellcheck-py==0.11.0.1", "shellcheck"),
    *("--external-sources", "--source-path=SCRIPTDIR", "--severity=warning"),
]


class Skip(Exception):
    """A step can't run here: its tool is missing. The message says how to get it."""


class Lacking(Skip):
    """What a machine may lack and its CI job can't install: skipped in CI too, with a warning."""


@dataclass(frozen=True)
class Options:
    base: str | None = None  # commit-checks, new-code: all since this commit, not the staged one
    staged: bool = False  # layers: the files as they are staged (the hook), not the working tree


def run(*command: str, env: dict[str, str] | None = None) -> bool:
    print("$", " ".join(command), flush=True)
    return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode == 0


def needs(tool: str, how: str) -> None:
    if shutil.which(tool) is None:
        raise Skip(f"no {tool} here: {how}")


def needs_page(folder: str = "frontend") -> None:
    needs("npm", "install Node (`brew install node`)")
    if not (ROOT / folder / "node_modules").is_dir():
        raise Skip(f"the page's packages aren't installed: `npm ci --prefix {folder}`")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout


# ---- the steps ----


def debt(_: Options) -> bool:
    """Not isolated, as new-code: the check imports scripts/tree_at.py, beside it."""
    return run(sys.executable, "scripts/check_debt.py")


@functools.cache
def synced() -> bool:
    """The project's environment as uv.lock says, once per run: CI's `uv sync --locked`."""
    if os.environ.get("UV_NO_SYNC"):
        print("UV_NO_SYNC is set: the environment is used as it is.")
        return True
    return run("uv", "sync", "--locked")


def uv_run(*command: str) -> bool:
    """A command in the project's environment, synced once and never again by a step."""
    needs("uv", "install uv (`brew install uv`), then `uv sync`")
    return synced() and run("uv", "run", "--no-sync", *command)


def ruff(_: Options) -> bool:
    return uv_run("ruff", "check", ".") and uv_run("ruff", "format", "--check", ".")


def types(_: Options) -> bool:
    if not uv_run("basedpyright"):
        return False
    # basedpyright rewrites the baseline without the errors that are fixed: then it changed.
    if git("status", "--porcelain", "--", BASELINE):
        message = (
            f"{BASELINE} lists errors that are fixed, or differs from the committed one. Run "
            "`uv run basedpyright` and commit the shorter baseline it writes."
        )
        print(f"::error file={BASELINE}::{message}" if os.environ.get("CI") else message)
        return False
    return True


def layers(options: Options) -> bool:
    if not options.staged:
        return run(sys.executable, "-I", "scripts/check_layers.py")
    with tempfile.TemporaryDirectory(prefix="layers-") as staged:
        paths = git("ls-files", "-z", "--", *LAYERS)
        subprocess.run(
            ["git", "checkout-index", "-z", "--stdin", f"--prefix={staged}/"],
            cwd=ROOT,
            input=paths,
            text=True,
            check=True,
        )
        print("The files as they are staged:")
        return run(sys.executable, "-I", f"{staged}/scripts/check_layers.py")


def shellcheck(_: Options) -> bool:
    needs("uvx", "install uv (`brew install uv`)")
    scripts = []
    for path in git("ls-files", "-z").split("\0"):
        if path and (ROOT / path).is_file():
            with (ROOT / path).open("rb") as f:
                if SHELL.match(f.readline()):
                    scripts.append(path)
    return run(*SHELLCHECK, *scripts)


def since(base: str) -> str:
    """The commit ``--base`` names; the one before HEAD when it names none here (a first push,
    or a run by hand)."""
    if base and git("rev-parse", "--verify", "-q", f"{base}^{{commit}}"):
        return base
    print(f"No commit {base or '(none given)'} here: checking since the last one.")
    return "HEAD^"


def commit_checks(options: Options) -> bool:
    if options.base is None:
        return run(sys.executable, "-I", "scripts/commit_checks.py", "check")
    base = since(options.base)
    return run(sys.executable, "-I", "scripts/commit_checks.py", "check", "--base", base)


def new_code(options: Options) -> bool:
    """Not isolated, as CI ran it: the check imports the modules beside it."""
    base = [] if options.base is None else ["--base", since(options.base)]
    return run(sys.executable, "scripts/check_new_code.py", *base)


def page_format(_: Options) -> bool:
    needs_page()
    return run("npm", "--prefix", "frontend", "run", "format:check")


def page_lint(_: Options) -> bool:
    needs_page("frontend/lint")
    return run("npm", "--prefix", "frontend/lint", "run", "report")


def page_tests(_: Options) -> bool:
    needs_page()
    return run("npm", "--prefix", "frontend", "test")


def commit_checks_module() -> ModuleType:
    """scripts/commit_checks.py, which says what the page's sources are (`page_source`)."""
    spec = importlib.util.spec_from_file_location(
        "commit_checks", ROOT / "scripts" / "commit_checks.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def page_sources_changed() -> list[str]:
    """`git status` of the page's sources with changes not committed, as commit_checks.py says
    which files they are."""
    sources = commit_checks_module().page_source
    out = git("status", "--porcelain", "-z", "--untracked-files=all", "--", "frontend")
    entries, found = iter(out.split("\0")), []
    for entry in entries:
        if entry[:1] in ("R", "C"):
            next(entries, None)  # where it was renamed or copied from
        if entry and sources(entry[3:]):
            found.append(entry)
    return found


def page_build(_: Options) -> bool:
    needs_page()
    if not run("npm", "--prefix", "frontend", "run", "build"):
        return False
    changed = git("status", "--porcelain", "--untracked-files=all", "--", DIST)
    if not changed:
        return True
    print(f"A fresh build differs from the committed page in {DIST}:\n{changed}", end="")
    if edited := page_sources_changed():
        print("The page's sources have changes not committed, and the build is of them:")
        print("\n".join(edited))
        print("Commit them with what the build wrote, or set them aside and run this again.")
    else:
        print("The committed page isn't built from the committed sources: commit what it wrote.")
    return False


def xcode_version(app: Path) -> str | None:
    try:
        with (app / "Contents" / "version.plist").open("rb") as f:
            return str(plistlib.load(f).get("CFBundleShortVersionString"))
    except (OSError, plistlib.InvalidFileException):
        return None


def fits(version: str | None) -> bool:
    """Whether an Xcode is of the release the shell is formatted with: 27.1 or 27.1.x."""
    return version is not None and (version == XCODE or version.startswith(f"{XCODE}."))


def swift_format_in(xcode: Path) -> Path | None:
    """The swift-format of that Xcode's toolchain, as xcrun finds it there; None without one."""
    env = os.environ | {"DEVELOPER_DIR": str(xcode / "Contents" / "Developer")}
    found = subprocess.run(
        ["xcrun", "--find", "swift-format"], env=env, capture_output=True, text=True, check=False
    ).stdout.strip()
    tool = Path(found) if found else None
    return tool if tool and tool.resolve().is_relative_to(xcode.resolve()) else None


def shell_format(_: Options) -> bool:
    if sys.platform != "darwin":
        raise Skip("the Mac app's shell is checked on macOS only")
    given = os.environ.get("XCODE")  # an Xcode to check with, wherever it is
    apps = [Path(given)] if given else sorted(Path("/Applications").glob("Xcode*.app"))
    xcode = next((a for a in apps if a.is_dir() if given or fits(xcode_version(a))), None)
    if xcode is None and given:
        raise Lacking(f"no Xcode at {given}, which XCODE names")
    if xcode is None:
        have = ", ".join(f"{app.name} ({xcode_version(app)})" for app in apps) or "none"
        raise Lacking(
            f"no Xcode {XCODE} in /Applications (here: {have}), and swift-format's rules "
            "change between Xcode releases; XCODE=<path to an Xcode> checks with another"
        )
    env = os.environ | {"DEVELOPER_DIR": str(xcode / "Contents" / "Developer")}
    # It passes only when that Xcode's swift-format read the shell's files: with none, it would
    # pass having checked nothing.
    if (tool := swift_format_in(xcode)) is None:
        print(f"{xcode} has no swift-format of its own: `xcrun --find swift-format` finds none.")
        return False
    files = [path for path in git("ls-files", "-z", "macos/Shell/*.swift").split("\0") if path]
    if not files:
        print("No .swift file is tracked in macos/Shell: the format check would read nothing.")
        return False
    print(f"{len(files)} files, with {tool}:")
    return (
        run("xcodebuild", "-version", env=env)
        and run(str(tool), "--version", env=env)
        and run(str(tool), "lint", "--strict", *files, env=env)
    )


def shell(_: Options) -> bool:
    if sys.platform != "darwin":
        raise Skip("the Mac app's shell builds on macOS only")
    needs("swift", "install Xcode or its command line tools (`xcode-select --install`)")
    package = "macos/Shell"
    return run(
        "swift", "build", "-c", "release", "--arch", "arm64", "--package-path", package
    ) and run("swift", "test", "--package-path", package)


def pytest(_: Options) -> bool:
    workers = os.environ.get("TEST_WORKERS", "auto")
    return uv_run(
        *("pytest", "-m", "not models and not slow", "-rs", "--durations=50"),
        *("-n", workers, "--dist", "loadfile"),
    )


@dataclass(frozen=True)
class Step:
    name: str
    what: str
    check: Callable[[Options], bool]


STEPS = {
    s.name: s
    for s in (
        Step(
            "commit-checks",
            "scripts/commit_checks.py, on the staged commit or since --base",
            commit_checks,
        ),
        Step("layers", "imports point down the layers (scripts/check_layers.py)", layers),
        Step("debt", "older code's counted faults only fall (scripts/check_debt.py)", debt),
        Step(
            "new-code",
            "new lines keep the rules for new code (scripts/check_new_code.py)",
            new_code,
        ),
        Step("ruff", "ruff's lint and its formatter", ruff),
        Step("types", f"basedpyright, with {BASELINE} unchanged", types),
        Step("shellcheck", "every tracked shell script, through ShellCheck", shellcheck),
        Step("page-format", "the page's sources are laid out by Prettier", page_format),
        Step("page-lint", "ESLint on the page: what it finds is shown, not failing yet", page_lint),
        Step("page-tests", "the page's own tests", page_tests),
        Step("page-build", "the page type-checks and builds into the committed page", page_build),
        Step(
            "shell-format",
            "the Mac app's shell is formatted as its .swift-format says",
            shell_format,
        ),
        Step("shell", "the Mac app's shell builds and passes its tests (macOS)", shell),
        Step("pytest", "the tests that need no model and aren't slow", pytest),
    )
}
QUICK = ("commit-checks", "layers")  # the pre-commit hook's


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="check.py", description="Every check CI runs, as named steps."
    )
    parser.add_argument("steps", nargs="*", metavar="step", help="the steps to run; all by default")
    parser.add_argument("--quick", action="store_true", help="the pre-commit hook's steps")
    parser.add_argument("--base", metavar="REV", help="commit-checks, new-code: all since REV")
    parser.add_argument("--list", action="store_true", help="list the steps and stop")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="a step that can't run here fails, whatever the reason",
    )
    args = parser.parse_args(argv)
    if args.list:
        for step in STEPS.values():
            print(f"{step.name:14} {step.what}{'  (quick)' if step.name in QUICK else ''}")
        return 0
    unknown = [name for name in args.steps if name not in STEPS]
    if unknown or (args.quick and args.steps):
        problem = f"No step {', '.join(unknown)}" if unknown else "--quick names its own steps"
        print(f"{problem}. The steps: {', '.join(STEPS)}.", file=sys.stderr)
        return 2
    names = list(QUICK) if args.quick else args.steps or list(STEPS)
    options, results = Options(args.base, staged=args.quick), []
    for name in names:
        step = STEPS[name]
        print(f"\n== {name}: {step.what}", flush=True)
        started = time.monotonic()
        try:
            result = "passed" if step.check(options) else "FAILED"
        except Skip as e:
            if args.strict or (os.environ.get("CI") and not isinstance(e, Lacking)):
                result = f"FAILED: {e}"
            else:
                print(f"::warning::{e}: {name} is skipped" if os.environ.get("CI") else e)
                result = f"skipped: {e}"
        results.append((name, result, time.monotonic() - started))
    print("\nSummary:")
    for name, result, took in results:
        print(f"  {name:14} {took:6.1f} s  {result}")
    failed = [name for name, result, _ in results if result.startswith("FAILED")]
    skipped = sum(result.startswith("skipped") for _, result, _ in results)
    passed = len(results) - len(failed) - skipped
    print(f"{passed} passed, {len(failed)} failed, {skipped} skipped.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
