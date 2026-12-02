# SPDX-License-Identifier: Apache-2.0
"""``wavescribe mcp``'s ``wait_for_events`` keeps to its own limits, which the server never sees:
how long it waits (``seconds``) and how many events it returns (``max``). One outside them is
refused at once as invalid params, never held for as long as was asked."""

from __future__ import annotations

from pathlib import Path

from tests.support.app import Running, make_app
from tests.web.test_agent import Mcp, token_file


def test_a_wait_outside_its_own_limits_is_refused_at_once(tmp_path: Path) -> None:
    node = Running(make_app(tmp_path))
    mcp = Mcp(node.url, "--token-file", token_file(node, tmp_path, "read"), cwd=tmp_path)
    try:
        for given in (
            {"seconds": 3600},
            {"seconds": 0.5},
            {"seconds": "soon"},
            {"max": 0},
            {"max": 1000},
            {"max": 2.5},
            {"max": True},
        ):
            params = {"name": "wait_for_events", "arguments": {"events": ["rds"], **given}}
            error = mcp.request("tools/call", params, timeout=5)["error"]
            assert error["code"] == -32602, given
            assert error["message"].startswith("Invalid params: "), given
        failed, waited = mcp.call("wait_for_events", events=["rds"], seconds=1, max=1)
        assert not failed and waited["events"] == [] and waited["timed_out"]
    finally:
        mcp.close()
        node.close()
