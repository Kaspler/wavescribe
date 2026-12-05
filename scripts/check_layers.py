#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Imports point down the layers (CONTRIBUTING.md, "Layers and state").

Python, bottom to top: domain types and helpers; store, sources and models; pipeline and radio;
`app`; web, agent and CLI. A module may import its own layer and the ones below. Every import
counts, at the top of a module, inside a function or under `TYPE_CHECKING`.

The page, bottom to top: `src/lib/` (shared logic); `src/components/` (shared parts); each
area's folder (`radio/`, `manage/`, `reading/`…); `App.tsx` and `main.tsx`.

The imports that pointed up when this check began are listed in `check_layers_allowed.txt`
beside it: the list can only shrink. An import that points up and isn't listed fails, and so
does a listed one that is gone, so that its line is removed and it can't come back. A line
added to the list later carries its own reason after ` # ` (the commit checks refuse one
without).

The modules only some operating systems have (`OS_MODULES`) are imported in `wavescribe/platform`
alone, so every other module imports anywhere, and only it asks which system it runs on
(`SYSTEM_ASKS`) or runs macOS's own programs (`MAC_PROGRAMS`: named first in a command, or by
their path; a command is a list or tuple given to a call, first or as `args=`, or joined to
more with `+`, or one with an option such as `-v`). A command kept in a name first and given
by it (`CMD = ["say", text]; run(CMD)`) is not seen.

    python3 scripts/check_layers.py           # check
    python3 scripts/check_layers.py --write   # drop the lines of imports that are gone

Standard library only.
"""

from __future__ import annotations

import ast
import posixpath
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "wavescribe"
PAGE = ROOT / "frontend" / "src"
ALLOWED = Path(__file__).with_name("check_layers_allowed.txt")

LAYERS = ("domain", "parts", "flow", "app", "edges")

# Module (without `wavescribe.`) → layer. The longest listed prefix wins; a top-level module not
# listed is a domain helper.
PLACES = {
    "": "domain",
    # store, sources and models
    "store": "parts",
    "registry": "parts",
    "modelfiles": "parts",
    "modelfetch": "parts",
    "modelload": "parts",
    "modelremove": "parts",
    "mlxmem": "parts",
    "models": "parts",  # the backends that run models, by name
    "downloads": "parts",
    "guide_videos": "parts",
    "system": "parts",
    "sources": "parts",
    "asr": "parts",
    "translate": "parts",
    "gate": "parts",
    "segment": "parts",
    "catalog": "parts",
    "outside": "parts",
    "radio.holders": "parts",  # which program holds a dongle: the receivers' hardware
    # pipeline and radio
    "pipeline": "flow",
    "workers": "flow",  # the pipeline's workers, beside pipeline.py
    "build": "flow",  # the store, alerter and pipeline listen and serve both run
    "remote": "flow",
    "ask": "flow",
    "outputs": "flow",
    "mesh": "flow",
    "alerts": "flow",
    "rules": "flow",
    "digest": "flow",
    "radio": "flow",
    "translate.later": "flow",  # a job over what is stored, as Ask is
    "outside.assistant": "flow",
    # the app
    "app": "app",
    "admin": "app",
    "setup": "app",
    "trials": "app",
    # web, agent and CLI
    "web": "edges",
    "agent": "edges",
    "cli": "edges",
    "__main__": "edges",
    "api_cli": "edges",
    "token_cli": "edges",
    "guide_videos_cli": "edges",
    "doctor": "edges",
    "service": "edges",
    "digest.cli": "edges",
    "outside.cli": "edges",
    "radio.cli": "edges",
    "radio.watch_cli": "edges",
    "radio.moment_cli": "edges",
    # Domain types and helpers that live beside the code that uses them most: they import
    # nothing above the domain.
    "web.ports": "domain",
    "dsp": "domain",
    "rules.text": "domain",
    "radio.bandplan": "domain",
    "radio.confirmations": "domain",
    "radio.policies": "domain",
    "radio.kinds": "domain",
    "radio.offers": "domain",
    "radio.words": "domain",
    "radio.scope": "domain",
    "radio.ladder": "domain",
    "radio.marks": "domain",
    "radio.found": "domain",
    "radio.reach": "domain",
    "radio.tuners": "domain",
    "radio.gain_step": "domain",
    "radio.antennas": "domain",
    "radio.watch": "domain",
}

# Modules only some operating systems have, or have in part (select: no kqueue or poll on
# Windows, nor a wait on a pipe), and the package that alone imports them.
OS_MODULES = ("fcntl", "msvcrt", "resource", "select", "termios", "winreg", "winsound")
PLATFORM = "platform"
# What asks which system this is (the last, Python's own platform module).
SYSTEM_ASKS = ("sys.platform", "os.name", "os.uname", "platform")
# macOS's own programs, run in wavescribe/platform/mac.py alone.
MAC_PROGRAMS = (
    "afplay",
    "caffeinate",
    "defaults",
    "ioreg",
    "launchctl",
    "osascript",
    "pmset",
    "say",
    "security",
    "sysctl",
    "system_profiler",
    "vm_stat",
)

PAGE_LAYERS = ("lib", "components", "area", "root")
PAGE_IMPORT = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(?\s*)["'](\.{1,2}/[^"']+)["']""")


def module_name(path: Path) -> str:
    parts = list(path.relative_to(PACKAGE).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def layer_of(module: str) -> str:
    name = module
    while True:
        if name in PLACES:
            return PLACES[name]
        name = name.rpartition(".")[0]


def python_imports() -> set[tuple[str, str]]:
    """(importer, imported) for every import of one Wavescribe module by another."""
    modules = {module_name(p): p for p in PACKAGE.rglob("*.py")}

    def known(name: str) -> str | None:
        while name and name not in modules:
            name = name.rpartition(".")[0]
        return name if name in modules else None

    found = set()
    for module, path in modules.items():
        package = module if path.name == "__init__.py" else module.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = package.split(".") if package else []
                    base = base[: len(base) - node.level + 1]
                    origin = ".".join(["wavescribe", *base, *filter(None, [node.module])])
                else:
                    origin = node.module or ""
                names = [f"{origin}.{a.name}" for a in node.names]
            else:
                continue
            for name in names:
                if name == "wavescribe" or name.startswith("wavescribe."):
                    target = known(name.removeprefix("wavescribe").removeprefix("."))
                    if target is not None and target != module:
                        found.add((module, target))
    return found


def os_imports() -> list[str]:
    """Every import of one of `OS_MODULES` outside `PLATFORM`, written `importer imports name`,
    and every question of which system it runs on (`SYSTEM_ASKS`), `importer asks name`."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        module = module_name(path)
        if module == PLATFORM or module.startswith(f"{PLATFORM}."):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if f"{node.value.id}.{node.attr}" in SYSTEM_ASKS:
                    found.append(f"{module or 'wavescribe'} asks {node.value.id}.{node.attr}")
                continue
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module or ""]
            else:
                continue
            found += [
                f"{module or 'wavescribe'} {'asks' if name in SYSTEM_ASKS else 'imports'} {name}"
                for name in names
                if name.split(".")[0] in OS_MODULES or name in SYSTEM_ASKS
            ]
    return found


def _command(node: ast.AST, given: set[int]) -> str | None:
    """The program a command runs when it is one of `MAC_PROGRAMS`: a list or tuple whose first
    item names it, given to a call (first, or as ``args=``) or joined to more (``given``), or
    holding an option ("-v"). Words in a tuple elsewhere, ("say", "notify"), are no command;
    nor is a command kept in a name and given by it, which this doesn't follow."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return None
    first = node.elts[0]
    if not isinstance(first, ast.Constant) or first.value not in MAC_PROGRAMS:
        return None
    option = any(
        isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.startswith("-")
        for e in node.elts[1:]
    )
    return first.value if id(node) in given or option else None


def mac_programs() -> list[str]:
    """Every command outside `PLATFORM` that runs one of `MAC_PROGRAMS` (`_command`), or a
    string that is such a program's path ("/usr/bin/caffeinate"), written `module runs name`."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        module = module_name(path)
        if module == PLATFORM or module.startswith(f"{PLATFORM}."):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        given = {id(n.args[0]) for n in calls if n.args}
        given |= {id(k.value) for n in calls for k in n.keywords if k.arg == "args"}
        given |= {
            id(n.left)
            for n in ast.walk(tree)
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)
        }
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple)):
                if program := _command(node, given):
                    found.append(f"{module or 'wavescribe'} runs {program}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                name = text.rpartition("/")[2]
                if "/" in text and not any(c.isspace() for c in text) and name in MAC_PROGRAMS:
                    found.append(f"{module or 'wavescribe'} runs {text}")
    return found


def page_layer(path: str) -> str:
    top = path.split("/", 1)[0]
    if "/" not in path:
        return "root"
    return top if top in ("lib", "components") else "area"


def page_imports() -> set[tuple[str, str]]:
    """(importer, imported) between the page's source files, as paths under frontend/src."""
    found = set()
    for path in sorted(PAGE.rglob("*.ts*")):
        importer = path.relative_to(PAGE).as_posix()
        for spec in PAGE_IMPORT.findall(path.read_text(encoding="utf-8")):
            target = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
            found.add((importer, target))
    return found


def upward() -> set[str]:
    """Every import that points up a layer, written `importer -> imported`."""
    lines = set()
    for importer, target in python_imports():
        if LAYERS.index(layer_of(importer)) < LAYERS.index(layer_of(target)):
            lines.add(f"{importer or 'wavescribe'} -> {target or 'wavescribe'}")
    for importer, target in page_imports():
        if PAGE_LAYERS.index(page_layer(importer)) < PAGE_LAYERS.index(page_layer(target)):
            lines.add(f"frontend/src/{importer} -> frontend/src/{target}")
    return lines


def allowed() -> dict[str, str]:
    """Each listed import → its whole line, with the reason a later one gives after ` # `."""
    if not ALLOWED.exists():
        return {}
    text = ALLOWED.read_text(encoding="utf-8")
    return {
        line.split(" #", 1)[0].strip(): line
        for line in text.splitlines()
        if line and not line.startswith("#")
    }


def write(lines: dict[str, str]) -> None:
    ALLOWED.write_text(
        "# Imports that pointed up a layer when scripts/check_layers.py began. Only removals:\n"
        "# `python3 scripts/check_layers.py --write` drops the lines of imports that are gone.\n"
        + "".join(f"{lines[key]}\n" for key in sorted(lines)),
        encoding="utf-8",
    )


def main(argv: list[str]) -> int:
    now = upward()
    listed = allowed()
    if argv == ["--write"]:
        if ALLOWED.exists():
            write({key: line for key, line in listed.items() if key in now})
        else:
            write({key: key for key in now})
        return 0
    new = sorted(now - listed.keys())
    gone = sorted(listed.keys() - now)
    for line in new:
        print(f"Points up a layer: {line} (CONTRIBUTING.md, Layers and state).")
    if new:
        print(
            "Move what both need down a layer, or pass it in from above. A module in the wrong "
            "layer is placed in PLACES in scripts/check_layers.py."
        )
    for line in gone:
        print(f"No longer imported: {line}.")
    if gone:
        print(f"Run `python3 scripts/check_layers.py --write` to drop it from {ALLOWED.name}.")
    system = os_imports()
    for line in system:
        print(f"Only wavescribe/platform imports what some systems lack or asks which: {line}.")
    if system:
        print("Call wavescribe.platform for it, or add what is missing there.")
    programs = mac_programs()
    for line in programs:
        print(f"Only wavescribe/platform runs macOS's own programs: {line}.")
    if programs:
        print("Call wavescribe/platform/mac.py for it, or add a function there that runs it.")
    if not new and not gone and not system and not programs:
        print(f"Imports point down the layers ({len(now)} older ones listed in {ALLOWED.name}).")
    return 1 if new or gone or system or programs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
