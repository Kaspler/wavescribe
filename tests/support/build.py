# SPDX-License-Identifier: Apache-2.0
"""The package build for the tests: the repository, its build hook, and the files the hook forces
in."""

import importlib.util
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def build_hook() -> Any:
    """hatch_build.py, the wheel's build hook, loaded as the build loads it."""
    spec = importlib.util.spec_from_file_location("hatch_build", ROOT / "hatch_build.py")
    assert spec is not None and spec.loader is not None
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def force_include() -> dict[str, str]:
    """What the wheel carries beside the package's code, as its build works it out
    (hatch_build.py): {a file in the checkout: where the wheel carries it}."""
    return build_hook().package_data(ROOT)
