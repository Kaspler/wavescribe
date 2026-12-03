# SPDX-License-Identifier: Apache-2.0
"""Alerts from a running Wavescribe reach this Mac: as a notification and spoken in the language
chosen, through stand-ins for macOS's notifications and voice (nothing is shown or played)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.alerts import FakeActions
from tests.support.app import Running, make_app
from tests.support.wait import wait_for


def test_an_alert_is_a_notification_and_is_spoken_as_its_settings_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = FakeActions(voices=frozenset({"Anna"}))
    monkeypatch.setattr("wavescribe.alerts.actions.platform_actions", lambda: actions)
    node = Running(make_app(tmp_path))
    try:
        sent = {
            "delivery": {"notify_language": "en", "translation_wait_s": 1},
            "actions": {
                "critical": [],
                "high": ["notify", "speak:de", "log"],
                "medium": [],
                "low": [],
            },
            "speak": {"de": {"voice": "Anna", "intro": "Achtung.", "fallback": "Achtung. Radio."}},
        }
        status, view = node.call("POST", "/api/v1/alerts/settings", sent)
        assert status == 200, view
        status, out = node.call("POST", "/api/v1/stations/a/start")
        assert status == 200, out
        wait_for(lambda: {c[0] for c in actions.calls} >= {"notify", "speak"}, 20)
        [notified] = [c for c in actions.calls if c[0] == "notify"]
        assert "water" in notified[1] and "Rádio A" in notified[1], notified
        [spoken] = [c for c in actions.calls if c[0] == "speak"]
        assert spoken[1] == "Anna" and spoken[2].startswith("Achtung."), spoken
        status, alerts = node.call("GET", "/api/v1/alerts")
        assert status == 200
        [alert] = alerts["alerts"]
        assert alert["rule"] == "water" and alert["actions"]["notify"] == "ok", alert
        assert alert["actions"]["speak:de"] == "ok", alert
    finally:
        node.close()
