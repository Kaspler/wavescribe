# SPDX-License-Identifier: Apache-2.0
"""The api command for the tests: a token kept in a file, and the command run against an app."""

from __future__ import annotations

from pathlib import Path

from tests.helpers import free_port
from tests.support.app import Running
from tests.support.app import node as node
from wavescribe.cli import main


def tokens(node: Running, tmp_path: Path, *scopes: str) -> Path:
    f = tmp_path / f"{'-'.join(scopes)}.token"
    f.write_text(node.app.create_token("cli", list(scopes))["token"] + "\n")
    f.chmod(0o600)
    return f


def api(capsys, tmp_path: Path, node: Running | None, *argv: str, token: Path | None = None):
    url = node.url if node is not None else f"http://127.0.0.1:{free_port()}"
    head = ["--home", str(tmp_path / "h"), "api", "--url", url]
    if token is not None:
        head += ["--token-file", str(token)]
    code = main([*head, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err
