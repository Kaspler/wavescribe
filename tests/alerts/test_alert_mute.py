# SPDX-License-Identifier: Apache-2.0
import datetime as dt
import time
from pathlib import Path

import pytest

from tests.support.alerts import latest, make, newest, settle
from tests.support.pipeline import result
from tests.support.wait import wait_for
from wavescribe.alerts.mute import is_muted, mute_until, read_saved, saved
from wavescribe.store import Store


@pytest.fixture
def lisbon(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Lisbon")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def local(*when: int) -> float:
    return dt.datetime(*when).timestamp()


def test_how_long_a_mute_lasts(lisbon) -> None:
    now = local(2026, 11, 29, 21, 30)
    assert mute_until("hour", now) == now + 3600
    assert mute_until("tomorrow", now) == local(2026, 11, 30, 7, 0)
    # After midnight "tomorrow" is the coming morning, not the one a day later.
    assert mute_until("tomorrow", local(2026, 11, 30, 1, 0)) == local(2026, 11, 30, 7, 0)
    assert mute_until("tomorrow", local(2026, 11, 30, 7, 0)) == local(2026, 12, 1, 7, 0)
    # Across the change to summer time the morning is still 07:00 on the clock.
    assert mute_until("tomorrow", local(2027, 3, 27, 22, 0)) == local(2027, 3, 28, 7, 0)
    assert mute_until("until_unmuted", now) is None
    with pytest.raises(ValueError, match="hour, tomorrow, until_unmuted"):
        mute_until("forever", now)


def test_saved_mutes_end_by_themselves() -> None:
    raw = {"water": 2000, "conflict": True, "old": 999, "bad": "soon", "no": False}
    assert read_saved(raw, 1000.0) == {"water": 2000.0, "conflict": None}
    assert read_saved(None, 1000.0) == {} and read_saved("x", 1.0) == {}
    assert (saved(1000.2), saved(None)) == (1001, True)  # never ends a moment early
    mutes = read_saved(raw, 1000.0)
    assert is_muted(mutes, "water", 1999.0) and not is_muted(mutes, "water", 2000.0)
    assert is_muted(mutes, "conflict", 10**12) and not is_muted(mutes, "other", 1.0)


def test_a_muted_rule_keeps_its_alerts_and_announces_nothing(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    alerter, actions, clock, requests, seen = make(tmp_path, store=store)
    delivered: list = []
    alerter.on_delivered = lambda a, sev, text, tr: delivered.append(a["rule"])
    alerter.mute({"water": clock.now + 600})
    alerter.on_transcript(result("a", "Corte de água em Vila Exemplo amanhã.", 1000.0))
    alerter.drain()
    [alert] = newest(seen).values()
    # On record at the severity it would have had, sent nowhere: no notification, no sound, no
    # voice, no webhook, not even a translation asked for it.
    assert (alert["status"], alert["severity"]) == ("muted", "critical")
    assert actions.calls == [] and actions.sounds == [] and delivered == [] and requests == []
    assert all(e["change"] == "update" for e in seen)  # the page is never asked to ring
    assert store.alert(alert["id"])["status"] == "muted"
    alerter.on_transcript(result("a", "Continua o corte de água.", 1010.0))
    alerter.drain()
    now = latest(seen)
    assert now["mentions"] == 2 and now["status"] == "muted" and actions.calls == []

    # The mute ends by itself: the next mention, inside the cooldown, announces it at once.
    clock.now += 600
    alerter.on_transcript(result("a", "Ainda sem água em Vila Exemplo.", 1020.0))
    wait_for(lambda: latest(seen)["status"] == "delivered")
    alerter.drain()
    assert [c[0] for c in actions.calls][:1] == ["notify"]
    assert delivered == ["water"] and any(e["change"] == "new" for e in seen)
    alerter.close()
    store.close()


def test_a_muted_rule_covers_no_other_alert_of_the_same_sentence(tmp_path: Path) -> None:
    alerter, actions, clock, _requests, seen = make(tmp_path)
    alerter.mute({"water": None})  # until switched back on, and more severe than conflict
    alerter.on_transcript(result("a", "Corte de água em Vila Exemplo, sabotagem.", 1000.0))
    settle(seen, 2)
    alerter.drain()
    by_rule = {e["rule"]: e for e in newest(seen).values()}
    assert by_rule["water"]["status"] == "muted"
    assert by_rule["conflict"]["status"] == "delivered"  # announced on its own, not covered
    assert [c[1].split(" · ")[1] for c in actions.calls if c[0] == "notify"] == ["conflict"]
    clock.now += 10**9
    assert alerter.is_muted("water")  # no end of its own
    alerter.mute({})
    assert not alerter.is_muted("water")
    alerter.close()
