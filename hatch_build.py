# SPDX-License-Identifier: Apache-2.0
"""What the wheel carries beside the package's code, worked out as it is built: the examples in
config/ (only files named ``*.example.toml`` that git tracks, so neither a real config file nor
a stray copy goes into a wheel), in ``wavescribe/examples/`` (wavescribe/home.py reads them
there); and the user guides wavescribe/guides.py lists, with the images they show, in
``wavescribe/docs/``, so they read with no internet."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any


def package_data(root: Path) -> dict[str, str]:
    """{a file, relative to ``root``: where the wheel carries it}."""
    out = {path: "wavescribe/examples/" + path.removeprefix("config/") for path in examples(root)}
    guides = _guides(root)
    for guide in guides.GUIDES:
        if not guide.tracked:  # one a build adds itself, as the Mac app's does
            continue
        out[f"docs/{guide.file}"] = f"wavescribe/docs/{guide.file}"
        text = (root / "docs" / guide.file).read_text(encoding="utf-8")
        for src in guides.images(text):
            if (rel := guides.relative(src)) is not None:
                out[f"docs/{rel}"] = f"wavescribe/docs/{rel}"
    return out


def examples(root: Path) -> list[str]:
    """The example files in ``root``'s config/, relative to ``root``: in a checkout, those git
    tracks; elsewhere (the sdist a wheel is built from) every one there, as it carries only what
    was packaged. A checkout without git, or whose git refuses the folder, builds as an sdist
    does rather than failing the build."""
    found = [p.relative_to(root).as_posix() for p in (root / "config").rglob("*.example.toml")]
    if (root / ".git").exists():  # a folder, or a file in a worktree
        try:
            listed = subprocess.run(
                ["git", "ls-files", "-z", "--", "config"], cwd=root, capture_output=True, check=True
            ).stdout.decode("utf-8")
        except (OSError, subprocess.CalledProcessError):
            return sorted(found)
        tracked = set(listed.split("\0"))
        found = [p for p in found if p in tracked]
    return sorted(found)


def _guides(root: Path) -> Any:
    """wavescribe/guides.py on its own (it needs the standard library only), without importing
    the package, which the build doesn't install."""
    name = "_wavescribe_guides"
    spec = importlib.util.spec_from_file_location(name, root / "src/wavescribe/guides.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up while they are made
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


try:
    from hatchling.builders.hooks.plugin.interface import BuildHookInterface
except ModuleNotFoundError:  # the tests read package_data() without the build's own tools
    pass
else:

    class PackageData(BuildHookInterface):
        def initialize(self, version: str, build_data: dict[str, Any]) -> None:
            if version == "editable":  # a checkout reads config/ and docs/ where they are
                return
            build_data["force_include"].update(package_data(Path(self.root)))
