# SPDX-License-Identifier: Apache-2.0
"""A frequency ``/api/v1`` writes in a sentence is written to the hertz: a narrow channel,
6.25 kHz wide, keeps all its digits (446.00625 MHz, not 446.006)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.radio.test_radio_antennas import file_with
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.radio import service

NARROW_HZ, NARROW = 446_006_250, "446.00625 MHz"


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


def test_a_narrow_channel_with_nothing_found_there_is_named_to_the_hertz(node: Running) -> None:
    control = token(node, "control")
    status, data, _ = call(node, "DELETE", f"/radio/found/{NARROW_HZ}", control)
    assert status == 404 and data["code"] == "not_found" and NARROW in data["error"], data
    body = {"ids": [NARROW_HZ]}
    status, data, _ = call(node, "POST", "/radio/found/check", control, body=body)
    assert status == 404 and data["code"] == "not_found" and NARROW in data["error"], data
    # The page's own routes, the only way to theirs, say it alike.
    status, data = node.call("DELETE", f"/api/manage/radio/found/{NARROW_HZ}")
    assert status == 404 and NARROW in data["error"], data
    status, data = node.call("POST", "/api/manage/radio/found/check", body)
    assert status == 404 and NARROW in data["error"], data
