# SPDX-License-Identifier: Apache-2.0
"""The Mac app's `wavescribe` command (macos/Shell/wavescribe): the environment it gives the
app's Python, run with a stand-in Python that prints it."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[2] / "macos" / "Shell" / "wavescribe"
SHOWN = ("WAVESCRIBE_HOME", "HF_HUB_CACHE", "HF_XET_CACHE")

pytestmark = pytest.mark.skipif(os.name != "posix", reason="a POSIX shell script")


def run(tmp_path: Path, *args: str, **env: str) -> dict[str, str]:
    """The variables in ``SHOWN`` as the app's Python gets them, for ``args``."""
    app = tmp_path / "Wavescribe.app" / "Contents"
    command = app / "Resources" / "bin" / "wavescribe"
    python = app / "Resources" / "python" / "bin" / "python3"
    for made in (command, python):
        made.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(LAUNCHER, command)
    python.write_text(
        "#!/bin/sh\n" + "".join(f'printf "%s\\n" "${name}"\n' for name in SHOWN),
        encoding="utf-8",
    )
    for made in (command, python):
        made.chmod(0o755)
    home = tmp_path / "user"
    out = subprocess.run(
        [str(command), *args],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", **env},
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(zip(SHOWN, out.stdout.splitlines(), strict=True))


def test_the_models_cache_is_in_the_apps_home_by_default(tmp_path: Path) -> None:
    got = run(tmp_path, "doctor")
    home = tmp_path / "user" / "Library" / "Application Support" / "Wavescribe"
    assert got["WAVESCRIBE_HOME"] == str(home)
    assert got["HF_HUB_CACHE"] == str(home / "models" / "hf")


@pytest.mark.parametrize(
    "args",
    [
        ("--home", "/elsewhere/home", "serve"),
        ("serve", "--home", "/elsewhere/home"),
        ("serve", "--home=/elsewhere/home"),
    ],
)
def test_the_models_cache_follows_the_home_given(tmp_path: Path, args: tuple[str, ...]) -> None:
    assert run(tmp_path, *args)["HF_HUB_CACHE"] == "/elsewhere/home/models/hf"


def test_the_home_given_wins_over_the_environments(tmp_path: Path) -> None:
    got = run(tmp_path, "--home", "/given", "serve", WAVESCRIBE_HOME="/from/env")
    assert got["HF_HUB_CACHE"] == "/given/models/hf"
    assert run(tmp_path, "serve", WAVESCRIBE_HOME="/from/env")["HF_HUB_CACHE"] == (
        "/from/env/models/hf"
    )


def test_a_home_given_after_the_end_of_options_is_not_read(tmp_path: Path) -> None:
    got = run(tmp_path, "search", "--", "--home", "/not/a/home")
    assert got["HF_HUB_CACHE"] == str(
        tmp_path / "user" / "Library" / "Application Support" / "Wavescribe" / "models" / "hf"
    )


def test_xet_keeps_its_chunks_in_the_apps_caches(tmp_path: Path) -> None:
    got = run(tmp_path, "--home", "/elsewhere/home", "models", "fetch")
    assert got["HF_XET_CACHE"] == str(
        tmp_path / "user" / "Library" / "Caches" / "Wavescribe" / "xet"
    )


def test_caches_the_person_set_are_kept(tmp_path: Path) -> None:
    got = run(tmp_path, "--home", "/x", "serve", HF_HUB_CACHE="/mine/hub", HF_XET_CACHE="/mine/xet")
    assert (got["HF_HUB_CACHE"], got["HF_XET_CACHE"]) == ("/mine/hub", "/mine/xet")
