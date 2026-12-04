# SPDX-License-Identifier: Apache-2.0
"""The files a commit holds, or the index (rev ""), and their text read in one
`git cat-file --batch`: what scripts/check_debt.py and scripts/check_new_code.py measure a
commit of only their lists against.

Standard library only.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path


def git(root: Path, *args: str, given: bytes | None = None) -> bytes:
    run = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=root,
        input=given,
        capture_output=True,
        check=True,
    )
    return run.stdout


def paths_at(root: Path, rev: str) -> list[str]:
    args = ["ls-files", "-z"] if rev == "" else ["ls-tree", "-r", "--name-only", "-z", rev]
    return [p for p in git(root, *args).decode("utf-8", "replace").split("\0") if p]


def texts_at(root: Path, rev: str, keep: Callable[[str], bool]) -> dict[str, str]:
    """Path → text of each file at ``rev`` that ``keep`` takes."""
    paths = [p for p in paths_at(root, rev) if keep(p) and "\n" not in p]
    if not paths:
        return {}
    out = git(root, "cat-file", "--batch", given="".join(f"{rev}:{p}\n" for p in paths).encode())
    texts, i = {}, 0
    for path in paths:
        end = out.index(b"\n", i)
        header, i = out[i:end].split(), end + 1
        if len(header) != 3:
            continue  # missing
        size = int(header[2])
        if header[1] == b"blob":
            texts[path] = out[i : i + size].decode("utf-8", "replace")
        i += size + 1
    return texts


def last_before(root: Path, rev: str, path: str) -> str | None:
    """``path`` as it last stood in the history of ``rev``, where ``rev`` has none: what a file
    removed once is held to when it comes back."""
    try:
        touched = git(root, "rev-list", "-1", rev, "--", path).decode().strip()
        return git(root, "show", f"{touched}^:{path}").decode("utf-8") if touched else None
    except subprocess.CalledProcessError:
        return None
