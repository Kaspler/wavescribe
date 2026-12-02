# SPDX-License-Identifier: Apache-2.0
"""Taking back letting a kind of radio leave this Mac says what really happens (docs/RADIO.md,
"Taking a confirmation back"). Amateur radio's alerts leave without the words whether or not it
was confirmed, so taking it back stops its text leaving, and its alerts keep leaving, without
the words. Aircraft and ship radio's alerts stay here once it is taken back."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.core.test_app import alert_on, kept
from tests.support.app import Running, make_app
from tests.support.v1 import call, token


@pytest.fixture
def node(tmp_path: Path):
    n = Running(make_app(tmp_path))
    try:
        yield n
    finally:
        n.close()


def test_taking_back_send_out_says_amateur_alerts_still_leave_without_the_words(
    node: Running,
) -> None:
    admin, read = token(node, "admin"), token(node, "read")
    store = node.app.store
    alert_on(store, "a", "Corte de água", kept(store, "a", "Corte de água", "amateur"), ["amateur"])
    assert call(node, "POST", "/radio/confirmations/amateur/send_out", admin)[0] == 200
    shown = call(node, "GET", "/radio/confirmations", admin)[1]["kinds"]["amateur"]["taking_back"]

    status, got, _ = call(node, "DELETE", "/radio/confirmations/amateur/send_out", admin)
    assert status == 200 and got["taking_back"] == shown["send_out"]
    said = got["taking_back"]
    assert "stops leaving this Mac" in said and "alerts included" not in said
    assert "Its alerts still leave without the words" in said
    # What it says is what happens: the alert still leaves, without its words.
    [alert] = call(node, "GET", "/alerts", read)[1]["alerts"]
    assert alert["severity"] == "high" and alert["text"] == "" and alert["terms"] == []

    # Utility radio's alerts stay here until it is confirmed again: its sentence says so.
    assert call(node, "POST", "/radio/confirmations/utility/send_out", admin)[0] == 200
    got = call(node, "DELETE", "/radio/confirmations/utility/send_out", admin)[1]
    assert "its alerts included" in got["taking_back"]
