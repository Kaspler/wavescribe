# SPDX-License-Identifier: Apache-2.0
"""A laptop's clock: the lid closed for a night, the clock set back or forward by hand or by
network time. What is removed by age goes by real time; an incident, a mute and a line waiting
for translation each end as long after they began as they should, whichever way the clock
moved. The sleep itself, and the receivers after it, need a real lid (see docs)."""

from __future__ import annotations

import datetime as dt
import logging
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from tests.support.fakes.clock import FakeClock
from tests.test_alerts import EN, make, settle
from tests.test_pipeline import busy, line, station, wait_for
from tests.test_store import result
from wavescribe.alerts.mute import is_muted, mute_until, read_saved, saved
from wavescribe.clock import PruneClock, ZoneFollower, elapsed
from wavescribe.digest.schedule import Schedule
from wavescribe.pipeline import Result
from wavescribe.store import Store

YEAR_S, DAY_S = 365 * 86400, 86400


class Fake:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_the_clock_that_counts_sleep_is_never_behind_the_one_that_doesnt() -> None:
    assert elapsed() >= time.monotonic() - 1  # on macOS ahead by every sleep since boot


def test_removal_follows_a_night_asleep_and_a_clock_set_back_but_not_one_set_forward(
    caplog,
) -> None:
    wall, since = Fake(1_800_000_000.0), Fake(5_000.0)
    clock = PruneClock(wall, since)
    assert clock() == wall.now
    wall.now += 8 * 3600  # the lid closed for the night: real time passed
    since.now += 8 * 3600
    assert clock() == wall.now and clock.ahead_s == 0.0
    wall.now -= 3600  # set back an hour: followed, so what is kept stays an hour longer
    assert clock() == wall.now
    with caplog.at_level(logging.INFO, logger="wavescribe.clock"):
        wall.now += YEAR_S  # set a year ahead by mistake
        assert clock() == wall.now - YEAR_S
        wall.now += 60
        since.now += 60
        assert clock() == wall.now - YEAR_S  # real time still moves it on
        assert clock.ahead_s == YEAR_S
        wall.now -= YEAR_S  # set right again
        assert clock() == wall.now and clock.ahead_s == 0.0
    said = [r.getMessage() for r in caplog.records if r.name == "wavescribe.clock"]
    assert said == ["clock_set_forward", "clock_in_step"]  # each step once, not each prune
    wall.now += 30  # a correction of a few seconds isn't a step
    assert clock() == wall.now


def test_a_clock_set_a_year_ahead_removes_no_text_and_real_time_still_ages_it(
    tmp_path: Path,
) -> None:
    wall, since = Fake(time.time()), Fake(5_000.0)
    store = Store(tmp_path / "w.db", max_text_age_days=30)
    store.prune_now = PruneClock(wall, since)
    store.add_transcript(result("a", "Corte de água amanhã no centro.", wall.now - 3600))
    wall.now += YEAR_S
    assert store.prune_text(max_age_s=30 * DAY_S) == 0
    assert [u["text"] for u in store.recent("a")] == ["Corte de água amanhã no centro."]
    wall.now += 31 * DAY_S  # a month really passes, nights asleep included
    since.now += 31 * DAY_S
    assert store.prune_text(max_age_s=30 * DAY_S) == 1
    assert store.recent("a") == []


def test_a_clock_set_back_ends_the_incident_so_the_next_mention_is_announced(
    tmp_path: Path,
) -> None:
    alerter, actions, clock, *_ = make(tmp_path, {"en": EN})
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    settle(alerter)
    first = alerter._open["water"]
    clock.now -= 30  # a small correction: still the same incident, folded in
    alerter.on_transcript(result("b", "Sem água em Lisboa desde manhã.", 1030.0))
    assert wait_for(lambda: first.mentions == 2)
    assert alerter._open["water"] is first
    # Set back an hour: before, every mention for an hour and a quarter folded in unseen.
    clock.now -= 3600
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1060.0))
    settle(alerter)
    assert alerter._open["water"] is not first
    assert len([c for c in actions.calls if c[0] == "notify"]) == 2


def test_a_mute_set_before_the_clock_went_back_days_has_ended() -> None:
    now = 1_800_000_000.0
    until = mute_until("hour", now)
    assert is_muted({"water": until}, "water", now + 60)
    back = now - 2 * DAY_S  # set back two days: the hour would last 49 hours
    assert not is_muted({"water": until}, "water", back)
    assert read_saved({"water": saved(until)}, back) == {}
    # Back less: it lasts as much longer, never more than "tomorrow" can (25 hours).
    assert is_muted({"water": until}, "water", now - 7200)
    assert is_muted({"water": None}, "water", back)  # until switched back on stays on


def test_a_line_waiting_for_translation_isnt_stale_because_the_clock_jumped(
    monkeypatch,
) -> None:
    a, b = station("a", priority=1), station("b", priority=9)
    results: list[Result] = []
    clock = FakeClock(now=time.time())  # the lines are said now
    pipeline, go, done = busy(monkeypatch, 10, results, a, b, clock=clock)
    pipeline.ingest(line(a, "busy"))
    assert wait_for(lambda: pipeline.status()["mt_queue"] == 0)
    pipeline.ingest(line(b, "just said"))
    clock.now += 3600  # set an hour ahead
    status = pipeline.status()
    assert status["stations"]["b"]["behind_s"]["translation"] < 60
    assert status["load"]["state"] != "overloaded"
    go.set()
    assert wait_for(lambda: len(results) == 2)
    pipeline.stop()
    assert "just said" in done  # translated, not shown untranslated as too late


def at(zone: str, *when: int) -> float:
    return dt.datetime(*when, tzinfo=ZoneInfo(zone)).timestamp()


def test_the_server_reads_the_time_zone_again_so_local_times_follow_a_change(
    monkeypatch, caplog
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        now = at("Europe/Berlin", 2026, 12, 2, 21, 30)
        twice_a_day = Schedule(720, "en")  # at 00:00 and 12:00 on the local clock
        assert mute_until("tomorrow", now) == at("Europe/Berlin", 2026, 12, 3, 7, 0)
        assert twice_a_day.next_run(now) == at("Europe/Berlin", 2026, 12, 3, 0, 0)
        tick = Fake(0.0)
        follow = ZoneFollower(tick=tick)
        assert not follow()  # the same zone
        monkeypatch.setenv("TZ", "Asia/Tokyo")  # the zone changed
        assert time.tzname[0] != "JST"  # Python's own view of it hasn't
        tick.now += 30
        assert not follow()  # at most once a minute
        tick.now += 30
        with caplog.at_level(logging.INFO, logger="wavescribe.clock"):
            assert follow()
        assert [r.getMessage() for r in caplog.records] == ["zone_changed"]
        assert time.tzname[0] == "JST"
        # 21:30 in Berlin is 05:30 the next day in Tokyo: the morning there is an hour and a
        # half off, and the next digest at noon there.
        assert mute_until("tomorrow", now) == at("Asia/Tokyo", 2026, 12, 3, 7, 0)
        assert twice_a_day.next_run(now) == at("Asia/Tokyo", 2026, 12, 3, 12, 0)
    finally:
        monkeypatch.undo()
        time.tzset()
