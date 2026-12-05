#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Checks that run before every commit, in the git pre-commit hook (`commit_checks.py install`),
which runs `scripts/check.py --quick`: these and the import check.

1. **The built page is committed and fresh.** Once `frontend/` exists, the build output in
   `src/wavescribe/web/dist/` must be committed with it, built from exactly the sources being
   committed. The build records those sources in `dist/.sources` (`commit_checks.py stamp`).
   The page's lint tools in `frontend/lint/` and its browser flows in `frontend/flows/` are
   packages of their own, and its tests in `frontend/tests/` are never built into it: none of
   them is a page source.
2. **Licences are recorded.** A new dependency (pyproject.toml, uv.lock, and package.json and
   package-lock.json in frontend/, frontend/lint/ and frontend/flows/) needs a docs/LICENSING.md
   entry, unless it is a transitive package with a tier-A licence. A new or re-pinned model in
   models.toml needs LICENSING.md updated in the same commit.
3. **The package page matches the lock.** docs/PYTHON_PACKAGES.md lists every package in uv.lock
   with its locked version, and nothing else (`scripts/licence_table.py` writes it).
4. **The feature list names every command.** Each top-level `wavescribe` command must be named
   in docs/FEATURES.md as `wavescribe <name>`: its line in that list of everything Wavescribe
   does. The names are read from the sources, where each is registered with
   `sub.add_parser("<name>", ...)`.
5. **The formatter stays on.** No Python file switches ruff's formatter off for a line
   (`fmt: skip`). An aligned table of numbers may sit between `fmt: off` and `fmt: on`, with its
   reason on the `fmt: off` line.
6. **The lists of older faults only shrink.** An upward import goes on
   scripts/check_layers_allowed.txt only with its own reason on its line (`a -> b  # why`).
   The type errors listed in .basedpyright/baseline.json may not grow in number. A file or a
   code goes on ruff's per-file ignores in pyproject.toml only with its own reason on its line.
   A file the commit renames takes its entries with it under its new name, with nothing beside
   them. A fault that must stay is marked where it is instead: `# pyright: ignore[<rule>]` or
   `# noqa: <code>`, with its reason.
7. **The page's API types match the API's description.** frontend/src/lib/api-types.ts is what
   `scripts/openapi_types.py` makes of docs/openapi.json, never edited by hand. The build erases
   types, so the file is no page source for check 1: a change of the API needs no page rebuild.
8. **Older code's counted faults only fall.** A file the commit changes breaks no rule
   scripts/check_debt.py counts more than scripts/debt_baseline.json lists for it. The list
   is raised only in a commit that changes nothing but the lists, to no more than the code
   measures there (`check_debt.py --write`, after a merge brought older code in), or as much as
   the commit lowers it elsewhere: code moved from one file to another takes its lines along. A
   file the commit renames has its line moved to its new name in the same commit. The list is
   never removed.
9. **New lines keep the rules for new code.** What the commit adds keeps CONTRIBUTING.md's
   "New code" rules (scripts/check_new_code.py): types, ignores, waivers, broad excepts,
   module-level state and force unwraps on the lines it adds, and the sizes of the functions
   and files it touches against scripts/size_baseline.json, which is kept as the debt list is.
   In CI the page job holds a whole push or pull request to them, where the page's parser is
   installed.

Checks of your own (anything local to your clone) can go in `.git/hooks/pre-commit.local`: the
installed hook runs it after these when it exists and is executable. On a checkout from before
scripts/check.py, the hook runs these checks alone.

Usage:
  commit_checks.py install        Install the pre-commit hook.
  commit_checks.py check          Checks 1-9 on the staged commit (the pre-commit hook).
  commit_checks.py check --base REV
                                  The same on what is checked out, with check 2 on everything
                                  that changed since commit REV (CI: a pull request or a push).
  commit_checks.py stamp          Record the page sources a build used (the last step of the build).

Standard library only, so it runs on any Python 3.11+ without the project's environment.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from email.parser import HeaderParser
from pathlib import Path
from types import ModuleType

FRONTEND = "frontend"
LINT = f"{FRONTEND}/lint"  # the page's lint tools: never in the build, so no page source
FLOWS = f"{FRONTEND}/flows"  # the page flows' browser tools: the same
PAGE_TESTS = f"{FRONTEND}/tests"  # nor are its tests
NPM_PACKAGES = (FRONTEND, LINT, FLOWS)
BUILT = "src/wavescribe/web/dist"
SOURCES = f"{BUILT}/.sources"
LICENSING = "docs/LICENSING.md"
MODELS = "src/wavescribe/models.toml"
FEATURES = "docs/FEATURES.md"
PACKAGE_PAGE = "docs/PYTHON_PACKAGES.md"
PAGE_ROW = re.compile(r"^\|\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*\|\s*([^|\s]+)\s*\|", re.M)
PACKAGE = "src/wavescribe"
# How a top-level command is registered: on the main parser's subcommands, which cli.py and
# every module that adds a command call `sub`. A command's own actions go on another name.
ADD_COMMAND = re.compile(r"""(?<![\w.])sub\.add_parser\(\s*["']([a-z][a-z0-9_-]*)["']""")
BUILD_COMMAND = f"npm --prefix {FRONTEND} run build"
OPENAPI = "docs/openapi.json"
API_TYPES = f"{FRONTEND}/src/lib/api-types.ts"
TYPES_COMMAND = "python3 scripts/openapi_types.py"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
HOOK_MARKER = "# installed by scripts/commit_checks.py"
TOP = 'top="$(git rev-parse --show-toplevel)"'
# The hook runs scripts/check.py's quick steps (these checks alone on a checkout without it),
# then the clone's own `.git/hooks/pre-commit.local` if there is one.
HOOKS = {
    "pre-commit": f"{TOP}\n"
    'if [ -f "$top/scripts/check.py" ]; then python3 -I "$top/scripts/check.py" --quick || exit 1\n'
    'else python3 -I "$top/scripts/commit_checks.py" check || exit 1; fi\n'
    '[ -x "$0.local" ] && exec "$0.local" "$@"\nexit 0',
}

# Tier A in docs/LICENSING.md: may be imported, linked or bundled without review.
TIER_A = {
    "MIT",
    "MIT-0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "0BSD",
    "ISC",
    "Apache-2.0",
    "BSL-1.0",
    "Zlib",
    "PSF-2.0",
    "CC0-1.0",
    "Unlicense",
    "MPL-2.0",
}
# Free-text licence fields and trove classifiers seen in Python packages.
LICENSE_ALIASES = {
    "mit": "MIT",
    "mit license": "MIT",
    "the mit license": "MIT",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "new bsd": "BSD-3-Clause",
    "new bsd license": "BSD-3-Clause",
    "bsd 3-clause": "BSD-3-Clause",
    "bsd-3": "BSD-3-Clause",
    "3-clause bsd": "BSD-3-Clause",
    "bsd 2-clause": "BSD-2-Clause",
    "apache 2.0": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "apache 2": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "isc license": "ISC",
    "isc license (iscl)": "ISC",
    "python software foundation license": "PSF-2.0",
    "psf": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "mpl 2.0": "MPL-2.0",
    "the unlicense (unlicense)": "Unlicense",
    "zlib/libpng license": "Zlib",
    "public domain": "CC0-1.0",
}


class Repo:
    """What the next commit will contain: the index. During `git commit -a` git hands its hooks
    a temporary index that already holds every tracked change. ``against`` is the commit it is
    compared with: HEAD for a commit, an earlier one (``--base``) for a range in CI, where the
    index is what was checked out."""

    def __init__(self, root: Path, against: str | None = None) -> None:
        self.root = root
        self.against = against

    def git(self, *args: str, stdin: str | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def read(self, path: str) -> str | None:
        try:
            return self.git("show", f":{path}")
        except subprocess.CalledProcessError:
            return None

    def read_head(self, path: str) -> str | None:
        """``path`` as it was in the commit compared with (HEAD, or ``--base``)."""
        try:
            return self.git("show", f"{self.base()}:{path}")
        except subprocess.CalledProcessError:
            return None

    def has_head(self) -> bool:
        try:
            self.git("rev-parse", "--verify", "-q", "HEAD")
        except subprocess.CalledProcessError:
            return False
        return True

    def renamed(self, *between: str) -> dict[str, str]:
        """Each file the commit renames (or commit ``between[1]`` renames from ``between[0]``): its
        new path → its old one."""
        against = list(between) if between else ["--cached", self.base()]
        out = self.git("diff", "-M", "--name-status", "-z", "--diff-filter=R", *against)
        fields = [f for f in out.split("\0") if f]
        return {fields[i + 2]: fields[i + 1] for i in range(0, len(fields) - 2, 3)}

    def changed(self) -> set[str]:
        out = self.git("diff", "--cached", "--name-only", "-z", self.base())
        return {p for p in out.split("\0") if p}

    def base(self) -> str:
        if self.against:
            return self.against
        return "HEAD" if self.has_head() else EMPTY_TREE

    def blobs(self, prefix: str) -> dict[str, str]:
        """Path → blob id of every file under `prefix` that the commit will contain."""
        found = {}
        for entry in self.git("ls-files", "-s", "-z", "--", prefix).split("\0"):
            if entry:
                meta, path = entry.split("\t", 1)
                found[path] = meta.split()[1]
        return found

    def hash_objects(self, paths: list[str]) -> list[str]:
        if not paths:
            return []
        return self.git("hash-object", "--stdin-paths", stdin="\n".join(paths) + "\n").split()


def shown(items: list[str], limit: int = 8) -> str:
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


# ---- the built page ----


def parse_sources(text: str | None) -> dict[str, str] | None:
    if text is None:
        return None
    found = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            blob, path = line.split(" ", 1)
            found[path] = blob
    return found


def page_source(path: str) -> bool:
    return not path.startswith((f"{LINT}/", f"{FLOWS}/", f"{PAGE_TESTS}/")) and path != API_TYPES


def stamp(repo: Repo) -> Path:
    """Record the page sources on disk (tracked or not, unless ignored) next to the build."""
    out = repo.git("ls-files", "-co", "--exclude-standard", "-z", "--", FRONTEND)
    paths = sorted(p for p in out.split("\0") if p and page_source(p) and (repo.root / p).is_file())
    lines = [f"{blob} {path}" for path, blob in zip(paths, repo.hash_objects(paths), strict=True)]
    target = repo.root / SOURCES
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "# The page sources this build was made from (scripts/commit_checks.py stamp).\n"
        + "".join(line + "\n" for line in lines)
    )
    return target


def check_page(repo: Repo) -> list[str]:
    if repo.read(f"{FRONTEND}/package.json") is None:
        return []
    problems = []
    recorded = parse_sources(repo.read(SOURCES))
    current = {p: blob for p, blob in repo.blobs(FRONTEND).items() if page_source(p)}
    if recorded is None:
        problems.append(
            f"{SOURCES} is not in the commit: the page in {FRONTEND}/ was never "
            "built, or its build isn't staged."
        )
    elif recorded != current:
        differ = sorted(
            p for p in recorded.keys() | current.keys() if recorded.get(p) != current.get(p)
        )
        problems.append(
            f"The built page doesn't match the page sources being committed ({shown(differ)})."
        )
    loose = repo.git("ls-files", "-o", "--exclude-standard", "-z", "--", BUILT).split("\0")
    loose += repo.git("diff", "--name-only", "-z", "--", BUILT).split("\0")
    loose = sorted({p for p in loose if p})
    if loose:
        problems.append(f"Build output isn't staged: {shown(loose)}.")
    if problems:
        problems.append(
            f"Fix: run `{BUILD_COMMAND}` (its last step runs "
            f"`scripts/commit_checks.py stamp`), then `git add -A {FRONTEND} {BUILT}`. "
            "The built page is always committed with its sources, so running "
            "Wavescribe never needs Node (CONTRIBUTING.md)."
        )
    return problems


# ---- the page's API types ----


def openapi_types():
    """scripts/openapi_types.py, beside this file (the hook runs isolated: no import path)."""
    path = Path(__file__).resolve().with_name("openapi_types.py")
    spec = importlib.util.spec_from_file_location("openapi_types", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_api_types(repo: Repo) -> list[str]:
    described = repo.read(OPENAPI)
    if described is None or repo.read(f"{FRONTEND}/package.json") is None:
        return []
    try:
        made = openapi_types().types_ts(json.loads(described))
    except (ValueError, KeyError, TypeError) as e:
        return [f"{OPENAPI} can't be read to make the page's API types ({e})."]
    if repo.read(API_TYPES) == made:
        return []
    return [
        f"{API_TYPES} doesn't match {OPENAPI}. Fix: run `{TYPES_COMMAND}`, then "
        f"`git add {API_TYPES}`. The page's API types are made from the API's description, "
        "never edited by hand (CONTRIBUTING.md)."
    ]


# ---- licences ----


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def mentioned(name: str, licensing: str) -> bool:
    text = re.sub(r"[_.]+", "-", licensing.lower())
    pattern = rf"(?<![a-z0-9@/-]){re.escape(norm(name))}(?![a-z0-9-])"
    return re.search(pattern, text) is not None


def requirement_name(spec: str) -> str | None:
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return match.group(1) if match else None


def python_direct(pyproject: str) -> set[str]:
    data = tomllib.loads(pyproject)
    project = data.get("project", {})
    specs = list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        specs += group
    for group in data.get("dependency-groups", {}).values():
        specs += [s for s in group if isinstance(s, str)]
    specs += data.get("build-system", {}).get("requires", [])
    return {n for n in map(requirement_name, specs) if n}


def lock_packages(text: str | None) -> set[str]:
    if not text:
        return set()
    return {p["name"] for p in tomllib.loads(text).get("package", []) if "name" in p}


def npm_direct(package_json: str) -> set[str]:
    data = json.loads(package_json)
    names: set[str] = set()
    for key in ("dependencies", "devDependencies", "optionalDependencies"):
        names |= set(data.get(key, {}))
    return names


def npm_locked(text: str | None) -> dict[str, str | None]:
    """Package name → its licence, from a lockfile v2/v3."""
    if not text:
        return {}
    found = {}
    for path, meta in json.loads(text).get("packages", {}).items():
        if path:
            license_ = meta.get("license")
            found[path.rsplit("node_modules/", 1)[-1]] = (
                license_ if isinstance(license_, str) else None
            )
    return found


def spdx_ok(expression: str | None) -> bool:
    """True when the SPDX expression can be used under tier A (an OR needs one side)."""
    if not expression:
        return False
    tokens = re.findall(r"\(|\)|[A-Za-z0-9.+-]+", expression)
    pos = 0

    def parse_or() -> bool:
        nonlocal pos
        ok = parse_and()
        while pos < len(tokens) and tokens[pos].upper() == "OR":
            pos += 1
            ok = parse_and() or ok
        return ok

    def parse_and() -> bool:
        nonlocal pos
        ok = parse_atom()
        while pos < len(tokens) and tokens[pos].upper() == "AND":
            pos += 1
            ok = parse_atom() and ok
        return ok

    def parse_atom() -> bool:
        nonlocal pos
        if pos >= len(tokens):
            return False
        token = tokens[pos]
        pos += 1
        if token == "(":
            ok = parse_or()
            pos += 1  # ")"
        else:
            ok = token in TIER_A
        if pos < len(tokens) and tokens[pos].upper() == "WITH":
            pos += 2  # the exception keeps the base licence's terms
        return ok

    try:
        return parse_or()
    except IndexError:
        return False


def python_license(root: Path, name: str) -> str | None:
    """The licence of an installed package, from its metadata in .venv (None if unknown)."""
    for dist in root.glob(".venv/lib/python*/site-packages/*.dist-info"):
        if norm(dist.name.removesuffix(".dist-info").rsplit("-", 1)[0]) != norm(name):
            continue
        meta = HeaderParser().parsestr((dist / "METADATA").read_text(errors="replace"))
        if meta.get("License-Expression"):
            return meta["License-Expression"].strip()
        free = (meta.get("License") or "").strip()
        if free and len(free) < 80:
            alias = LICENSE_ALIASES.get(free.lower(), free)
            if spdx_ok(alias):
                return alias
        for classifier in meta.get_all("Classifier") or []:
            if classifier.startswith("License ::"):
                alias = LICENSE_ALIASES.get(classifier.split("::")[-1].strip().lower())
                if alias:
                    return alias
        return free or None
    return None


def check_licences(repo: Repo) -> list[str]:
    changed = repo.changed()
    licensing = repo.read(LICENSING) or ""
    missing: list[str] = []
    risky: list[str] = []

    if "pyproject.toml" in changed and (text := repo.read("pyproject.toml")):
        missing += [
            f"{n} (pyproject.toml)"
            for n in sorted(python_direct(text))
            if n != "wavescribe" and not mentioned(n, licensing)
        ]
    if "uv.lock" in changed:
        new = lock_packages(repo.read("uv.lock")) - lock_packages(repo.read_head("uv.lock"))
        for name in sorted(new - {"wavescribe"}):
            if mentioned(name, licensing):
                continue
            license_ = python_license(repo.root, name)
            if not spdx_ok(license_):
                risky.append(f"{name} (uv.lock, transitive; licence: {license_ or 'unknown'})")
    for folder in NPM_PACKAGES:
        package_json = f"{folder}/package.json"
        if package_json in changed and (text := repo.read(package_json)):
            missing += [
                f"{n} ({package_json})"
                for n in sorted(npm_direct(text))
                if not mentioned(n, licensing)
            ]
        lock = f"{folder}/package-lock.json"
        if lock in changed:
            now = npm_locked(repo.read(lock))
            before = npm_locked(repo.read_head(lock))
            for name in sorted(set(now) - set(before)):
                if not spdx_ok(now[name]) and not mentioned(name, licensing):
                    licence = now[name] or "unknown"
                    risky.append(f"{name} ({lock}, transitive; licence: {licence})")

    problems = []
    if missing:
        problems.append(
            "No docs/LICENSING.md entry for these dependencies: " + ", ".join(missing) + ". "
            "Check each licence at its source (the package page and the LICENSE file in its "
            "repository), sort it into the tiers under 'Policy' in LICENSING.md, add a row to "
            "'Python dependencies' (page packages: 'Page dependencies (npm)') saying what it is, "
            "its licence and how Wavescribe uses it, and stage docs/LICENSING.md. A tier B or C "
            "licence can't be a dependency: remove it and tell the maintainers."
        )
    if risky:
        problems.append(
            "New transitive packages without a tier-A licence: " + ", ".join(risky) + ". "
            "Check each licence at its source; if it is allowed, record it in LICENSING.md "
            "('Transitive Python dependencies' or 'Page dependencies (npm)') with its licence "
            "and how Wavescribe uses it, "
            "otherwise find another way and tell the maintainers. For an unknown Python licence, "
            "`uv sync --offline` first so its metadata is installed."
        )
    problems += check_models(repo, changed)
    return problems


def check_models(repo: Repo, changed: set[str]) -> list[str]:
    if MODELS not in changed:
        return []

    def entries(text: str | None) -> dict[str, dict]:
        if not text:
            return {}
        return {m["id"]: m for m in tomllib.loads(text).get("model", []) if "id" in m}

    now, before = entries(repo.read(MODELS)), entries(repo.read_head(MODELS))
    keys = ("source", "revision", "sha256", "upstream", "license")
    touched = sorted(
        i
        for i, m in now.items()
        if i not in before or any(m.get(k) != before[i].get(k) for k in keys)
    )
    problems = []
    incomplete = sorted(
        i for i in touched if not all(now[i].get(k) for k in ("license", "license_url", "tier"))
    )
    if incomplete:
        problems.append(
            "models.toml entries without license, license_url or tier: "
            + ", ".join(incomplete)
            + "."
        )
    if touched and LICENSING not in changed:
        problems.append(
            "Models added or re-pinned in models.toml: " + ", ".join(touched) + ". LICENSING.md "
            "says to re-check a model's licence on every version bump: read it upstream (the "
            "model card and its licence at that revision), then add or update the model's row "
            "in 'Models' (and in 'Conversions' for a conversion), and stage docs/LICENSING.md."
        )
    return problems


def check_package_page(repo: Repo) -> list[str]:
    """Every package in uv.lock is on the package page with its locked version, and nothing
    else is: names and versions only, so no package is imported here."""
    lock = repo.read("uv.lock")
    if not lock:
        return []
    locked = {
        (norm(p["name"]), p.get("version", ""))
        for p in tomllib.loads(lock).get("package", [])
        if "name" in p and not {"editable", "virtual"} & set(p.get("source", {}))
    }
    listed = {
        (norm(name), version)
        for name, version in PAGE_ROW.findall(repo.read(PACKAGE_PAGE) or "")
        if name != "Package"
    }
    missing = sorted(f"{n} {v}".strip() for n, v in locked - listed)
    extra = sorted(f"{n} {v}".strip() for n, v in listed - locked)
    if not missing and not extra:
        return []
    found = []
    if missing:
        found.append("not on it: " + shown(missing))
    if extra:
        found.append("on it but not locked: " + shown(extra))
    return [
        f"{PACKAGE_PAGE} doesn't match uv.lock ({'; '.join(found)}). Fix: `uv sync --offline`, "
        "then `uv run --offline python scripts/licence_table.py`, and stage "
        f"{PACKAGE_PAGE} (CONTRIBUTING.md)."
    ]


# ---- the formatter stays on ----

FORMATTER_OFF = re.compile(r"#\s*fmt:\s*(skip|off)\b(.*)$")


def formatter_off(lines: str) -> tuple[list[str], list[str]]:
    """From `git grep -n` output: where the formatter is skipped for a line, and where a block
    switches it off without a reason beside it."""
    skipped, unexplained = [], []
    for line in lines.splitlines():
        path, number, text = line.split(":", 2)
        found = FORMATTER_OFF.search(text)
        if found is None:
            continue
        if found.group(1) == "skip":
            skipped.append(f"{path}:{number}")
        elif not found.group(2).strip(" #-:()"):
            unexplained.append(f"{path}:{number}")
    return skipped, unexplained


def check_formatting(repo: Repo) -> list[str]:
    try:
        pattern = r"#[[:space:]]*fmt:[[:space:]]*(skip|off)"  # git grep -E has no \s
        found = repo.git("grep", "--cached", "-nE", pattern, "--", "*.py")
    except subprocess.CalledProcessError as e:
        if e.returncode != 1:
            raise
        return []
    skipped, unexplained = formatter_off(found)
    problems = []
    if skipped:
        problems.append(
            f"These lines skip the formatter: {shown(skipped)}. Remove the `fmt: skip` comment "
            "and let `ruff format` lay the code out (CONTRIBUTING.md, Conventions)."
        )
    if unexplained:
        problems.append(
            f"These lines switch the formatter off without a reason: {shown(unexplained)}. "
            "Only an aligned table of numbers may sit between `fmt: off` and `fmt: on`, with "
            "its reason on the `fmt: off` line (CONTRIBUTING.md, Conventions)."
        )
    return problems


# ---- the feature list ----


def commands_in(source: str) -> list[str]:
    """The top-level `wavescribe` commands a module's source registers."""
    return ADD_COMMAND.findall(source)


def unlisted(commands: list[str], features: str) -> list[str]:
    """The commands ``features`` doesn't name as `wavescribe <name>`."""
    return sorted(
        c
        for c in set(commands)
        if not re.search(rf"(?<![\w-])wavescribe\s+{re.escape(c)}(?![\w-])", features)
    )


def check_features(repo: Repo) -> list[str]:
    try:
        found = repo.git("grep", "--cached", "-lzF", "sub.add_parser(", "--", f"{PACKAGE}/*.py")
    except subprocess.CalledProcessError as e:
        if e.returncode != 1:
            raise
        return []  # nothing registers a command
    commands = [c for p in found.split("\0") if p for c in commands_in(repo.read(p) or "")]
    missing = unlisted(commands, repo.read(FEATURES) or "")
    if not missing:
        return []
    return [
        f"{FEATURES} doesn't name these commands: "
        + ", ".join(f"`wavescribe {c}`" for c in missing)
        + f". Every `wavescribe` command has a line in {FEATURES}: add one for each, under "
        "the group it belongs to, saying in plain words what a person can do with it, with "
        "the command written as `wavescribe <name>` and a link to its how-to in docs/, and "
        f"stage {FEATURES} (CONTRIBUTING.md, Conventions)."
    ]


# ---- the lists of older faults ----

LAYER_LIST = "scripts/check_layers_allowed.txt"
TYPE_BASELINE = ".basedpyright/baseline.json"
PYPROJECT = "pyproject.toml"
RUFF_IGNORES = "[tool.ruff.lint.per-file-ignores]"
RUFF_IGNORE_LINE = re.compile(r'^\s*"([^"]+)"\s*=.*?\](?:\s*#\s*(.*\S))?\s*$')


def listed_imports(text: str) -> dict[str, str]:
    """Each upward import the layer check's list allows → the reason beside it ("" for none)."""
    found = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            key, _, reason = line.partition(" #")
            found[key.strip()] = reason.strip()
    return found


def baseline_errors(text: str) -> int:
    """How many older errors the type checker's baseline lists."""
    try:
        files = json.loads(text).get("files", {})
    except (ValueError, AttributeError):
        return 0  # not a baseline: the type checker itself says so
    return sum(len(errors) for errors in files.values() if isinstance(errors, list))


def ruff_ignores(text: str) -> dict[str, tuple[list[str], str]] | None:
    """Each file in pyproject.toml's ruff ignores → its codes and the reason after ` # ` on its
    line ("" for none); None when there is no such table."""
    try:
        lint = tomllib.loads(text).get("tool", {}).get("ruff", {}).get("lint", {})
    except tomllib.TOMLDecodeError:
        return None  # not readable: ruff itself says so
    table = lint.get("per-file-ignores")
    if not isinstance(table, dict):
        return None
    reasons, inside = {}, False
    for line in text.splitlines():
        if line.startswith("["):
            inside = line.strip() == RUFF_IGNORES
        elif inside and (found := RUFF_IGNORE_LINE.match(line)):
            reasons[found.group(1)] = found.group(2) or ""
    return {path: (list(codes), reasons.get(path, "")) for path, codes in table.items()}


def module_of(path: str) -> str | None:
    """The layer list's name for a file of the package (``web.server``); None outside it."""
    prefix = "src/wavescribe/"
    if not (path.startswith(prefix) and path.endswith(".py")):
        return None
    parts = path.removeprefix(prefix).removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts) or None


def check_layer_list(before: str, after: str, renamed: dict[str, str]) -> list[str]:
    was = listed_imports(before)
    modules = {
        new: old
        for new_path, old_path in renamed.items()
        if (new := module_of(new_path)) and (old := module_of(old_path))
    }

    def known(line: str) -> bool:
        importer, _, imported = (part.strip() for part in line.partition("->"))
        old = f"{modules.get(importer, importer)} -> {modules.get(imported, imported)}"
        return line in was or old in was

    added = sorted(k for k, why in listed_imports(after).items() if not known(k) and not why)
    if not added:
        return []
    return [
        f"{LAYER_LIST} adds upward imports with no reason of their own: {shown(added)}. "
        "Make each point down a layer instead, or, if one must stay, give its line its own "
        "reason after ` # ` (`a -> b  # why`). A module the commit renames takes its lines "
        "with it under its new name."
    ]


def check_type_baseline(before: str, after: str, renamed: dict[str, str]) -> list[str]:
    del renamed  # counted, not matched by path: a file that moves takes its entries along
    was, now = baseline_errors(before), baseline_errors(after)
    if now <= was:
        return []
    return [
        f"{TYPE_BASELINE} grew from {was} to {now} type errors. It only shrinks: fix the new "
        "error instead (`uv run basedpyright` names it), or, if it must stay, end its line with "
        "`# pyright: ignore[<rule>]` and the reason, and leave the baseline as it was."
    ]


def check_ruff_ignores(before: str, after: str, renamed: dict[str, str]) -> list[str]:
    was, now = ruff_ignores(before), ruff_ignores(after)
    if was is None or now is None:
        return []  # the table begins or ends here
    old = {(path, code) for path, (codes, _) in was.items() for code in codes}
    added = sorted(
        f"{path} ({code})"
        for path, (codes, why) in now.items()
        for code in codes
        if (path, code) not in old and (renamed.get(path), code) not in old and not why
    )
    if not added:
        return []
    return [
        f"{PYPROJECT}'s ruff ignores take findings with no reason of their own: {shown(added)}. "
        "Fix each instead, or, if one must stay, mark it where it is with `# noqa: <code>` and "
        "its reason. A file the commit renames takes its line with it under its new path."
    ]


def check_lists(repo: Repo) -> list[str]:
    """Nothing goes on the layer list or the ruff ignores without its own reason, and the type
    baseline doesn't grow (basedpyright checks which errors it lists). A file the commit renames
    keeps its entries under its new name. A list that begins or ends here is left be."""
    problems, renamed = [], repo.renamed()
    for path, check in (
        (LAYER_LIST, check_layer_list),
        (TYPE_BASELINE, check_type_baseline),
        (PYPROJECT, check_ruff_ignores),
    ):
        before, after = repo.read_head(path), repo.read(path)
        if before is not None and after is not None:
            problems += check(before, after, renamed)
    return problems


# ---- what the public repository says ----

# Sound devices are named generically in tests and docs, never by a product: a real one names
# somebody's own kit.
PRODUCT_NAMES = re.compile(
    r"AirPods|Studio Display|MacBook (?:Pro|Air) Microphone|iMac Microphone|Jabra|Bose"
    r"|Sennheiser|Shure|Focusrite|Scarlett|Behringer|Blue Yeti"
)
# A three-digit number after a B, as an issue list kept elsewhere numbers its entries: the text
# says the thing itself instead.
NOTE_NUMBER = re.compile(r"\bB[1-9]\d{2}\b")
WORDS_SKIP = (
    "src/wavescribe/web/dist/",
    "uv.lock",
    "package-lock.json",
    "docs/openapi.json",
    "scripts/commit_checks.py",  # the lists themselves
    "tests/tooling/test_commit_checks.py",
)


def check_public_words(repo: Repo) -> list[str]:
    """No product names of sound devices and no issue numbers of a list kept elsewhere, in the
    text files the commit changes."""
    problems = []
    for path in sorted(repo.changed()):
        if path.startswith(WORDS_SKIP) or path.endswith(WORDS_SKIP):
            continue
        text = repo.read(path)
        if text is None or "\0" in text:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for pattern, what in (
                (PRODUCT_NAMES, "names a sound device's product; use a generic name"),
                (NOTE_NUMBER, "gives an issue number; say the thing itself"),
            ):
                found = pattern.search(line)
                if found:
                    problems.append(f"{path}:{n} {what} ({found[0]!r}).")
    return problems


# ---- older code's counted faults ----

DEBT_LIST = "scripts/debt_baseline.json"
LISTS = frozenset({DEBT_LIST, "scripts/size_baseline.json"})  # a commit of only these raises them


def check_debt_module() -> ModuleType:
    """scripts/check_debt.py, beside this file (the hook runs isolated: no import path)."""
    return script_module("check_debt")


def script_module(name: str) -> ModuleType:
    """A script beside this file, loaded as a module; its own siblings import as it runs (the
    hook runs isolated, with no import path of its own)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    path = Path(here) / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclass looks itself up there
    spec.loader.exec_module(module)
    return module


def debt_raised(who: str, up: list[str]) -> str:
    return (
        f"{who} raises {DEBT_LIST} for {shown(up)} and changes more than it. The counts only "
        "fall. After a merge or a pick brought older code in, raise them in a commit that changes "
        "only the list (`python3 scripts/check_debt.py --write`, subject "
        "`debt: baseline after <what landed>`)."
    )


def debt_over(who: str, over: list[str]) -> str:
    return (
        f"{who} raises {DEBT_LIST} above what the code measures, for {shown(over)}. A commit of "
        "only the lists writes them as measured: `python3 scripts/check_debt.py --write`."
    )


def debt_removed(who: str) -> str:
    return (
        f"{who} removes {DEBT_LIST}. The counts only fall: keep the list, and lower it with "
        "`python3 scripts/check_debt.py --update`."
    )


def debt_list_before(repo: Repo, parent: str) -> str | None:
    """The list in commit ``parent``, or the last one its history had: one removed is held to
    that when it comes back."""
    try:
        return repo.git("show", f"{parent}:{DEBT_LIST}")
    except subprocess.CalledProcessError:
        pass
    try:
        touched = repo.git("rev-list", "-1", parent, "--", DEBT_LIST).strip()
        return repo.git("show", f"{touched}^:{DEBT_LIST}") if touched else None
    except subprocess.CalledProcessError:
        return None


def debt_list_held(
    repo: Repo, debt: ModuleType, who: str, rev: str, parent: str, files: set[str]
) -> list[str]:
    """The list as commit ``rev`` ("" the index) leaves it against ``parent``'s, or the last one
    its history had: never removed, and in a commit of only the lists never raised past what
    the code measures there."""
    was = debt_list_before(repo, parent)
    if was is None or DEBT_LIST not in files:
        return []
    try:
        now = repo.git("show", f"{rev}:{DEBT_LIST}")
    except subprocess.CalledProcessError:
        return [debt_removed(who)]
    if not files <= LISTS:
        return []  # the commit's own losses must pay: debt.raised
    over = debt.above(debt.parse(was), debt.parse(now), debt.measured_at(repo.root, rev))
    return [debt_over(who, over)] if over else []


def debt_gone(
    repo: Repo,
    debt: ModuleType,
    older: str,
    newer: str | None,
    paths: set[str],
    renamed: dict[str, str],
) -> dict:
    """What the watched ``paths`` lost from commit ``older`` to ``newer`` (None: the index), per
    counted rule; a renamed file is measured under its old name before."""

    def show(rev: str | None, path: str) -> str | None:
        try:
            return repo.git("show", f"{rev or ''}:{path}")
        except subprocess.CalledProcessError:
            return None

    def pages(rev: str | None) -> frozenset[str]:
        listed = repo.git("ls-tree", "-r", "--name-only", "-z", rev, "--", debt.PAGE) if rev else ""
        found = listed.split("\0") if rev else list(repo.blobs(debt.PAGE))
        return frozenset(f.removeprefix(debt.PAGE) for f in found if f)

    before = {p: t for p in paths if (t := show(older, renamed.get(p, p))) is not None}
    after = {p: t for p in paths if (t := show(newer, p)) is not None}
    return debt.lost(debt.measure(before, pages(older)), debt.measure(after, pages(newer)))


def watched_by(debt: ModuleType, paths: set[str]) -> set[str]:
    return {p for p in paths if any(rule.watches(p) for rule in debt.RULES)}


def debt_raised_since(repo: Repo, debt: ModuleType) -> list[str]:
    """CI: each commit since ``--base`` that changes the list and more, held against its parent
    as the hook holds a commit; a pick or a fast-forward ran no hook. A merge brings commits the
    range holds one by one, so it is passed over."""
    problems = []
    for commit in repo.git("rev-list", "--reverse", "--no-merges", f"{repo.against}..HEAD").split():
        try:
            parent = repo.git("rev-parse", "--verify", "-q", f"{commit}^1").strip()
            files = set(repo.git("diff", "--name-only", "-z", parent, commit).split("\0")) - {""}
        except subprocess.CalledProcessError:
            continue  # a first commit
        held = debt_list_held(repo, debt, f"Commit {commit[:9]}", commit, parent, files)
        problems += held
        if held or DEBT_LIST not in files or files <= LISTS:
            continue
        was = debt_list_before(repo, parent)
        if was is None:
            continue  # the list begins here
        now = repo.git("show", f"{commit}:{DEBT_LIST}")
        renamed = repo.renamed(parent, commit)
        paths = watched_by(debt, files)
        gone = debt_gone(repo, debt, parent, commit, paths, renamed)
        if up := debt.raised(debt.parse(was), debt.parse(now), renamed, gone, paths):
            problems.append(debt_raised(f"Commit {commit[:9]}", up))
    return problems


def check_debt(repo: Repo) -> list[str]:
    """The files the commit changes break no counted rule more than the list says, and the list
    is raised only in a commit of its own, or as much as the commit's own files lost in it (a
    move). In CI (``--base``) each commit of the range is held so; the CI job runs the whole
    check besides."""
    after = repo.read(DEBT_LIST)
    if after is None and debt_list_before(repo, repo.base()) is None:
        return []  # not counted here
    debt = check_debt_module()
    if not repo.against and (
        held := debt_list_held(repo, debt, "The commit", "", "HEAD", repo.changed())
    ):
        return held
    if after is None:
        return []  # not counted here
    listed, changed, renamed = debt.parse(after), repo.changed(), repo.renamed()
    watched = watched_by(debt, changed)
    gone = debt_gone(repo, debt, repo.base(), None, watched, renamed)
    problems = []
    before = debt_list_before(repo, repo.base())
    if repo.against:
        problems += debt_raised_since(repo, debt)
    elif before is not None and not changed <= LISTS:
        up = debt.raised(debt.parse(before), listed, renamed, gone, watched)
        problems += [debt_raised("The commit", up)] if up else []
    left = {new: old for new, old in renamed.items() for x in listed.values() if old in x}
    if left:
        problems.append(
            f"{DEBT_LIST} still lists under its old name what the commit renames: "
            f"{shown([f'{old} (now {new})' for new, old in sorted(left.items())])}. Move each "
            "line to the new name (`python3 scripts/check_debt.py --write` does it), so that CI "
            "finds it there."
        )
    watched -= set(left)
    texts = {path: text for path in sorted(watched) if (text := repo.read(path)) is not None}
    if texts:
        pages = frozenset(path.removeprefix(debt.PAGE) for path in repo.blobs(debt.PAGE))
        measured = debt.measure(texts, pages)
        moves = debt.moved(listed, measured, watched, gone)
        for rule, path, line in debt.rises(listed, measured, set(texts)):
            advice = debt.advice(rule, path, texts.get(path))
            if rule.key in moves:
                advice = (
                    " It moved here from another file this commit changes: "
                    "`python3 scripts/check_debt.py --write` moves its line with it."
                )
            problems.append(f"{line} (CONTRIBUTING.md, {rule.where}).{advice}")
    return problems


def check_new_code(repo: Repo) -> list[str]:
    """What the commit adds keeps the rules for new code (scripts/check_new_code.py); what it
    accepted, and what it counts, is printed either way. In CI (``--base``) the page job runs
    the script on the whole range, after installing the page's parser."""
    if repo.against or not Path(__file__).with_name("check_new_code.py").is_file():
        return []  # in CI, the page job's; or a tree without it
    held, said = script_module("check_new_code").run(repo.root, None)
    if said:
        print("\n".join(said))
    return held


def hooks_at(repo: Repo) -> Path:
    return repo.root / repo.git("rev-parse", "--git-path", "hooks").strip()


def hook_text(name: str) -> str:
    return f"#!/bin/sh\n{HOOK_MARKER}\n{HOOKS[name]}\n"


def install(repo: Repo) -> list[str]:
    hooks = hooks_at(repo)
    hooks.mkdir(parents=True, exist_ok=True)
    notes = []
    for name, command in HOOKS.items():
        target = hooks / name
        if target.exists() and HOOK_MARKER not in target.read_text(errors="replace"):
            notes.append(f"kept your own {target}: add `{command}` to it yourself")
            continue
        target.write_text(hook_text(name))
        target.chmod(0o755)
        notes.append(f"installed {target}")
    return notes


def stale_hooks(repo: Repo) -> list[str]:
    """The hooks `install` wrote that differ from what it writes now: older ones."""
    found = []
    for name in HOOKS:
        try:
            text = (hooks_at(repo) / name).read_text(errors="replace")
        except OSError:
            continue
        if HOOK_MARKER in text and text != hook_text(name):
            found.append(
                f"The installed {name} hook is older than this checkout's: "
                "run `python3 scripts/commit_checks.py install` to update it."
            )
    return found


# ---- entry points ----


def run_checks(repo: Repo) -> list[str]:
    return (
        check_page(repo)
        + check_api_types(repo)
        + check_licences(repo)
        + check_package_page(repo)
        + check_features(repo)
        + check_formatting(repo)
        + check_lists(repo)
        + check_public_words(repo)
        + check_debt(repo)
        + check_new_code(repo)
    )


def report(problems: list[str]) -> str:
    lines = ["Commit blocked by scripts/commit_checks.py. Fix these, then commit again:"]
    lines += [f"{n}. {p}" for n, p in enumerate(problems, 1)]
    return "\n".join(lines)


def repo_at(path: str | Path) -> Repo | None:
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        return None
    return Repo(Path(top))


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "check"
    base = argv[3] if len(argv) == 4 and argv[2] == "--base" and mode == "check" else None
    if len(argv) > 2 and base is None:
        print(__doc__, file=sys.stderr)
        return 1
    repo = repo_at(Path.cwd()) or repo_at(Path(__file__).resolve().parent)
    if repo is None:
        print("not inside a git repository", file=sys.stderr)
        return 1
    if base is not None:
        try:
            repo.against = repo.git("rev-parse", "--verify", "-q", f"{base}^{{commit}}").strip()
        except subprocess.CalledProcessError:
            print(f"--base {base}: no such commit here (fetch it first)", file=sys.stderr)
            return 1
    if mode == "install":
        print("\n".join(install(repo)))
        return 0
    if mode == "stamp":
        print(f"wrote {stamp(repo).relative_to(repo.root)}")
        return 0
    if mode == "check":
        for note in stale_hooks(repo) if base is None else []:
            print(note, file=sys.stderr)
        problems = run_checks(repo)
    else:
        print(__doc__, file=sys.stderr)
        return 1
    if problems:
        print(report(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
