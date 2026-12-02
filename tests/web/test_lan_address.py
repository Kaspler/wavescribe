# SPDX-License-Identifier: Apache-2.0
"""Where other devices reach this Wavescribe: under ``serve --host`` the one address it listens
on, never the machine's other addresses, which don't answer."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.web import server
from wavescribe.web.server import reachable_urls


def others(port: int) -> list[str]:
    """This machine's LAN name and addresses, as mDNS would give them."""
    return [f"http://box.local:{port}/", f"http://10.1.2.3:{port}/"]


def test_listening_on_one_address_names_that_one_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "lan_urls", others)
    r = Running(make_app(tmp_path))
    try:
        r.app.host = "192.0.2.10"  # serve --host 192.0.2.10
        status, node, _ = call(r, "GET", "/node", token(r, "read"))
        assert status == 200 and node["url"] == f"http://192.0.2.10:{r.app.port}"
    finally:
        r.close()
    # What serve prints as reachable from the LAN.
    assert reachable_urls("192.0.2.10", 8765) == ["http://192.0.2.10:8765/"]
    assert reachable_urls("fd00::5", 8765) == ["http://[fd00::5]:8765/"]
    assert reachable_urls("0.0.0.0", 8765) == others(8765)  # --lan: every address
    assert reachable_urls("127.0.0.1", 8765) == []
