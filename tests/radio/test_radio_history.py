# SPDX-License-Identifier: Apache-2.0
"""The radio's history (radio/history.py), the Radio map's Events: when kept stations were on the
air, receivers' troubles and overloads, what was seen on open radio and when something was said
on private radio, as spans grouped by band; each class kept as long as its text, private radio
in memory only unless the user keeps it, digital services never; and what a restart keeps."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.support.app import Running
from tests.support.database import by_hand
from tests.support.fakes.clock import FakeClock
from tests.support.radio import A, radio_app, sky, stations  # noqa: F401 (a fixture)
from tests.support.wait import wait_for
from wavescribe.config import SdrDevice
from wavescribe.radio import bandplan
from wavescribe.radio.history import EVENTS_MAX, KEPT_DAYS, History, OnAir, on_air
from wavescribe.radio.watch import Catch
from wavescribe.sources.sdr import RtlSdrDevice
from wavescribe.storage.schema import SCHEMA_VERSION
from wavescribe.store import Store
from wavescribe.web import v1  # noqa: F401 (its modules fill the table)
from wavescribe.web.v1.schema import validate
from wavescribe.web.v1.table import ROUTES

DAY = 86_400.0
NOW = float(int(time.time()))  # the store prunes by the real clock
FM = 92_400_000
TWO_M = 145_500_000  # amateur
PMR = 446_006_250  # private
DAB = 225_648_000  # digital


@pytest.fixture(autouse=True)
def _policies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts from the default policies, and what it changes goes with it."""
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))


def made(tmp_path: Path, clock: FakeClock | None = None) -> tuple[History, Store, FakeClock]:
    clock = clock or FakeClock(now=NOW)
    store = Store(tmp_path / "w.db")
    return History(store, "cept", clock=clock), store, clock


def on_disk(store: Store, where: str = "1") -> list[dict]:
    """The rows as the database holds them, read past the store."""
    db = sqlite3.connect(store.path)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(f"SELECT * FROM radio_events WHERE {where}")]
    finally:
        db.close()


def every(view: dict) -> list[dict]:
    return [e for b in view["bands"] for e in b["events"]] + view["elsewhere"]


def amiss(view: dict) -> list[str]:
    """Where ``view`` differs from what /api/v1/radio/events says of its answer: nowhere."""
    (route,) = (r for r in ROUTES if r.key == "GET /radio/events")
    return validate({"since": NOW, "until": NOW, "bucket_s": 0.0} | view, route.response)


def band(view: dict, band_id: str) -> dict | None:
    return next((b for b in view["bands"] if b["band"] == band_id), None)


# -- each kind ------------------------------------------------------------------------------


def test_a_station_on_the_air_is_one_span_while_it_beats_and_a_new_one_after_a_gap(
    tmp_path: Path,
) -> None:
    h, store, clock = made(tmp_path)
    valley = OnAir("valley", "a", FM, "broadcast", "fm")
    for dt in (0, 60, 120):
        h.beat([valley], {}, NOW + dt)
    h.beat([valley], {}, NOW + 900)  # off the air for 13 minutes between
    clock.now = NOW + 900
    assert h.flush() == 2
    rows = sorted(on_disk(store, "kind = 'writing'"), key=lambda r: r["t_start"])
    assert [(r["t_start"], r["t_end"]) for r in rows] == [(NOW, NOW + 120), (NOW + 900,) * 2]
    assert {(r["station_id"], r["receiver"], r["band"], r["how"]) for r in rows} == {
        ("valley", "a", "fm", "text")
    }
    got = h.view(NOW - 60, NOW + 960)
    assert amiss(got) == []
    fm = band(got, "fm")
    assert [(e["t_start"], e["t_end"]) for e in fm["events"]] == [
        (NOW, NOW + 120),
        (NOW + 900, NOW + 900),
    ]
    assert fm["events"][0] | {} == {
        "kind": "writing",
        "t_start": NOW,
        "t_end": NOW + 120,
        "count": 1,
        "freq_hz": FM,
        "band": "fm",
        "privacy": "broadcast",
        "station": "valley",
        "receiver": "a",
        "listen_only": False,
    }


def test_a_station_moved_to_another_receiver_starts_a_new_span(tmp_path: Path) -> None:
    h, _, clock = made(tmp_path)
    h.beat([OnAir("valley", "a", FM, "broadcast", "fm", listen_only=True)], {}, NOW)
    h.beat([OnAir("valley", "b", FM, "broadcast", "fm", listen_only=True)], {}, NOW + 60)
    clock.now = NOW + 61
    got = band(h.view(NOW - 10, NOW + 61), "fm")["events"]
    assert [(e["receiver"], e["listen_only"]) for e in got] == [("a", True), ("b", True)]


def test_seen_on_open_radio_is_one_span_per_place_and_transmissions_are_counted(
    tmp_path: Path,
) -> None:
    h, store, clock = made(tmp_path)
    for i in range(40):  # ten minutes of looks: a station seen all the while
        h.seen(NOW + 15 * i, FM + 3_000 * (i % 2), 180_000.0, receiver="a")  # it wanders
    for i in range(5):  # five overs on 2 m, a minute apart at most
        t = NOW + 30 * i
        h.seen(t, TWO_M + 40, 12_500.0, t_end=t + 8, receiver="a", transmission=True)
    clock.now = NOW + 600
    h.flush()
    rows = {r["kind"] + ":" + r["band"]: r for r in on_disk(store)}
    assert set(rows) == {"seen:fm", "seen:2m"}
    assert rows["seen:fm"]["how"] == "wide" and rows["seen:fm"]["count"] == 1
    assert (rows["seen:fm"]["t_start"], rows["seen:fm"]["t_end"]) == (NOW, NOW + 585)
    assert rows["seen:2m"]["freq_hz"] == 145_500_000  # its channel's centre
    assert (rows["seen:2m"]["how"], rows["seen:2m"]["count"]) == ("narrow", 5)
    view = h.view(NOW - 60, NOW + 600)
    assert amiss(view) == []
    assert band(view, "2m")["counts"] == {"seen": 5}
    assert band(view, "2m")["privacy"] == "amateur"


def test_a_sweep_s_finds_are_seen_with_no_receiver(tmp_path: Path) -> None:
    h, _, clock = made(tmp_path)
    h.seen(NOW, FM, 200_000.0)  # Look around
    h.seen(NOW + 600, FM, 200_000.0)  # and again, ten minutes later
    clock.now = NOW + 700
    got = band(h.view(NOW - 60, NOW + 700), "fm")["events"]
    assert [(e["kind"], e["shape"], e["receiver"], e["count"]) for e in got] == [
        ("seen", "wide", None, 1),
        ("seen", "wide", None, 1),
    ]


def test_receivers_troubles_are_spans_and_an_overload_lies_on_its_window_s_band(
    tmp_path: Path,
) -> None:
    h, store, clock = made(tmp_path)
    h.troubled("b", "unplugged", NOW)
    h.beat([], {"b": "unplugged", "a": None}, NOW + 60)
    h.beat([], {"b": None, "a": None}, NOW + 120)  # back
    dongle = SimpleNamespace(
        config=SimpleNamespace(id="a", center_hz=92_000_000, sample_rate=2_400_000)
    )
    clock.now = NOW + 200
    h.level(dongle, 0.002)  # under the hard-clipping share: nothing
    clock.now = NOW + 230
    h.level(dongle, 0.03)
    clock.now = NOW + 260
    h.level(dongle, 0.05)
    clock.now = NOW + 400
    h.flush()
    got = h.view(NOW - 60, NOW + 400)
    assert amiss(got) == []
    assert got["receivers"] == [
        {"kind": "unplugged", "t_start": NOW, "t_end": NOW + 120, "receiver": "b"}
    ]
    (over,) = band(got, "fm")["events"]
    assert over["kind"] == "overload" and over["receiver"] == "a"
    assert (over["t_start"], over["t_end"]) == (NOW + 200, NOW + 260)
    assert over["clipped"] == 0.05 and over["lo_hz"] < 92_000_000 < over["hi_hz"]
    assert {r["kind"] for r in on_disk(store)} == {"unplugged", "overload"}
    assert all(r["privacy"] is None for r in on_disk(store))


def test_each_step_down_of_a_receivers_gain_is_a_line_of_its_own(tmp_path: Path) -> None:
    h, store, clock = made(tmp_path)
    dongle = RtlSdrDevice(SdrDevice("a", "SIMGAIN1", 9_600_000, 30.0))  # never started
    clock.now = NOW + 10
    h.lowered(dongle, 7.7)
    clock.now = NOW + 70
    h.lowered(dongle, 3.7)
    clock.now = NOW + 400
    h.flush()
    got = h.view(NOW - 60, NOW + 400)
    assert amiss(got) == []
    steps = [e for e in every(got) if e["kind"] == "gain_lowered"]
    assert [(e["t_start"], e["receiver"], e["gain_db"]) for e in steps] == [
        (NOW + 10, "a", 7.7),
        (NOW + 70, "a", 3.7),
    ]
    assert all(e["lo_hz"] < 9_600_000 < e["hi_hz"] and e["count"] == 1 for e in steps)
    assert sorted(r["kind"] for r in on_disk(store)) == ["gain_lowered", "gain_lowered"]


def test_steps_joined_over_a_day_keep_a_step_down_to_0_db(tmp_path: Path) -> None:
    h, _store, clock = made(tmp_path)
    dongle = RtlSdrDevice(SdrDevice("a", "SIMGAIN1", 9_600_000, 30.0))  # never started
    clock.now = NOW + 10
    h.lowered(dongle, 0.0)  # a table's lowest entry may be 0 dB
    clock.now = NOW + 70
    h.lowered(dongle, 0.9)
    clock.now = NOW + 7_200
    got = h.view(NOW - 3 * 3_600, NOW + 7_200)  # over an hour: within 300 s, one line
    assert got["bucket_s"] > 60
    (joined,) = [e for e in every(got) if e["kind"] == "gain_lowered"]
    assert (joined["count"], joined["gain_db"]) == (2, 0.0)


def test_catches_and_alerts_on_open_radio_are_joined_in_by_id_without_words(
    tmp_path: Path,
) -> None:
    h, store, clock = made(tmp_path)
    catch = Catch(
        TWO_M,
        "nfm",
        NOW,
        NOW + 6,
        NOW - 0.5,
        np.zeros(16, np.float32),
        station_id="ham",
        privacy="amateur",
        band="2m",
        voice=True,
    )
    store.add_catch(catch)
    with by_hand(store.path) as db:
        seg = db.execute(
            "INSERT INTO segments (station_id, t_start, t_end, privacy, freq_hz) "
            "VALUES ('ham', ?, ?, 'amateur', ?)",
            (NOW + 1, NOW + 5, TWO_M),
        ).lastrowid
        db.execute(
            "INSERT INTO alerts (rule_id, severity, first_at, last_at, stations, language, "
            "quote, terms, segment_id, privacy) VALUES ('r', 'high', ?, ?, 'ham', 'de', "
            "'a quote', '[]', ?, 'amateur')",
            (NOW + 1, NOW + 5, seg),
        )
    clock.now = NOW + 60
    view = h.view(NOW - 60, NOW + 60)
    assert amiss(view) == []
    got = band(view, "2m")
    by_kind = {e["kind"]: e for e in got["events"]}
    assert by_kind["caught"] == {
        "kind": "caught",
        "t_start": NOW,
        "t_end": NOW + 6,
        "count": 1,
        "freq_hz": TWO_M,
        "band": "2m",
        "privacy": "amateur",
        "id": catch.id,
        "station": "ham",
        "voice": True,
    }
    assert {k: by_kind["alert"][k] for k in ("id", "severity", "station", "freq_hz")} == {
        "id": 1,
        "severity": "high",
        "station": "ham",
        "freq_hz": TWO_M,
    }
    assert "a quote" not in repr(got)


# -- the privacy rule -----------------------------------------------------------------------


def test_private_radio_is_only_ever_said_and_never_written_by_default(tmp_path: Path) -> None:
    h, store, clock = made(tmp_path)
    h.seen(NOW, PMR, 12_500.0, t_end=NOW + 4, receiver="a", transmission=True)
    h.seen(NOW + 20, PMR, 12_500.0, t_end=NOW + 25, receiver="a", transmission=True)
    h.seen(NOW + 30, PMR + 50_000, 12_500.0, receiver="a")  # a carrier noted: nothing
    h.caught(
        Catch(
            PMR,
            "nfm",
            NOW + 40,
            NOW + 44,
            NOW + 39,
            np.zeros(16, np.float32),
            station_id="pmr",
            privacy="private",
            band="pmr446",
            voice=None,
        )
    )
    h.beat([OnAir("pmr", "a", PMR, "private", "pmr446")], {}, NOW + 50)
    clock.now = NOW + 600
    h.flush()
    assert on_disk(store) == []  # read from the file itself: nothing of private radio
    got = h.view(NOW - 60, NOW + 600)
    assert amiss(got) == []
    assert got["memory_only"] == ["private"]
    pmr = band(got, "pmr446")
    assert pmr["counts"] == {"said": 3, "writing": 1}
    said = next(e for e in pmr["events"] if e["kind"] == "said")
    assert set(said) == {"kind", "t_start", "t_end", "count", "freq_hz", "band", "privacy", "shape"}
    assert (said["freq_hz"], said["t_start"], said["t_end"]) == (PMR, NOW, NOW + 44)
    h.close()
    assert on_disk(store) == []  # nor when serve stops


def test_private_radio_kept_by_the_user_is_written_and_goes_when_keeping_stops(
    tmp_path: Path,
) -> None:
    bandplan.apply_policies({"private": {"text_days": 2}})
    h, store, clock = made(tmp_path)
    h.seen(NOW, PMR, 12_500.0, t_end=NOW + 4, receiver="a", transmission=True)
    clock.now = NOW + 10
    h.flush()
    assert [r["kind"] for r in on_disk(store, "privacy = 'private'")] == ["said"]
    assert h.view(NOW - 60, NOW + 10)["memory_only"] == []

    bandplan.apply_policies({"private": {"text_days": 0}})  # Settings: private kept no more
    store.prune_due()  # what a retention change sets off at once (``prune_soon``)
    assert on_disk(store, "privacy = 'private'") == []
    got = h.view(NOW - 60, NOW + 10)
    assert got["memory_only"] == ["private"]
    assert band(got, "pmr446")["counts"] == {"said": 1}  # still shown, for this run
    h.seen(NOW + 20, PMR, 12_500.0, t_end=NOW + 24, receiver="a", transmission=True)
    clock.now = NOW + 30
    h.flush()
    assert on_disk(store, "privacy = 'private'") == []


def test_a_class_switched_off_is_out_of_the_answer_before_the_prune(tmp_path: Path) -> None:
    bandplan.apply_policies({"amateur": {"text_days": 7}})
    h, store, clock = made(tmp_path)
    h.seen(NOW, TWO_M, 12_500.0, t_end=NOW + 4, receiver="a", transmission=True)
    clock.now = NOW + 300
    h.flush()
    later = History(store, "cept", clock=clock)  # another run: nothing of it in memory
    assert band(later.view(NOW - 60, NOW + 300), "2m") is not None
    bandplan.apply_policies({"amateur": {"text_days": 0}})
    assert on_disk(store, "privacy = 'amateur'") != []  # not pruned yet
    assert band(later.view(NOW - 60, NOW + 300), "2m") is None
    assert later.view(NOW - 60, NOW + 300)["memory_only"] == ["amateur", "private"]


def test_a_digital_signal_is_seen_and_kept_for_digital_radio_s_days(tmp_path: Path) -> None:
    """A digital signal is a find like any other: its frequency and time, kept for digital
    radio's days (by default like broadcast stations'), not written at all where those are 0.
    Nothing decodes it, so no station of it writes (a fact)."""
    h, store, clock = made(tmp_path)
    h.seen(NOW, DAB, 1_536_000.0, receiver="a")
    h.beat([OnAir("dab", "a", DAB, "digital", "dab")], {}, NOW)
    clock.now = NOW + 600
    h.flush()
    assert [r["kind"] for r in on_disk(store, "privacy = 'digital'")] == ["seen"]
    got = h.view(NOW - 60, NOW + 600)
    assert band(got, "dab")["counts"] == {"seen": 1} and "digital" not in got["memory_only"]
    bandplan.apply_policies({"digital": {"text_days": 0}})  # the person: not kept
    store.prune_history()
    assert on_disk(store, "privacy = 'digital'") == []
    h.seen(NOW + 700, DAB, 1_536_000.0, receiver="a")
    clock.now = NOW + 1400
    h.flush()
    assert on_disk(store, "privacy = 'digital'") == []  # shown for this run, never written
    assert "digital" in h.view(NOW - 60, NOW + 1400)["memory_only"]


def test_private_radio_once_listening_is_confirmed_is_seen_as_utility_radio_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default is only ``said`` (above); confirmed, a transmission is ``seen`` with its shape
    and receiver, as on utility radio. What is written still follows its words' time."""
    from wavescribe.radio import confirmations

    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    h, store, clock = made(tmp_path)
    h.seen(NOW, PMR, 12_500.0, t_end=NOW + 4, receiver="a", transmission=True)
    clock.now = NOW + 600
    h.flush()
    assert on_disk(store) == []  # its words aren't kept: memory only, as before
    got = h.view(NOW - 60, NOW + 600)
    [seen] = band(got, "pmr446")["events"]
    assert (seen["kind"], seen["receiver"], seen["shape"]) == ("seen", "a", "narrow")
    assert got["memory_only"] == ["private"]


# -- how long, and a restart ----------------------------------------------------------------


def test_each_class_is_kept_as_long_as_its_text(tmp_path: Path) -> None:
    clock = FakeClock(now=NOW - 40 * DAY)
    h, store, _ = made(tmp_path, clock)
    for age_days in (40, 8, 2):
        clock.now = NOW - age_days * DAY
        h.seen(clock.now, FM, 180_000.0, receiver="a")
        h.seen(clock.now, TWO_M, 12_500.0, t_end=clock.now + 4, receiver="a", transmission=True)
        h.seen(
            clock.now, 156_800_000, 12_500.0, t_end=clock.now + 4, receiver="a", transmission=True
        )  # marine: utility, 3 days
        h.troubled("b", "busy", clock.now)
        h.troubled("b", None, clock.now + 1)
        h.flush(clock.now + 3600)
    clock.now = NOW
    store.prune_history()

    def ages(where: str) -> list[int]:
        return sorted(round((NOW - r["t_start"]) / DAY) for r in on_disk(store, where))

    assert ages("band = 'fm'") == [2, 8]  # 30 days at most
    assert ages("band = '2m'") == [2]  # 7
    assert ages("band = 'marine'") == [2]  # 3
    assert ages("kind = 'busy'") == [2, 8]  # a receiver's: the store's own, 30 days at most
    assert KEPT_DAYS == 30
    store.set_retention(text_days=5)  # the store's own text retention is shorter
    store.prune_history()
    assert ages("band = 'fm'") == [2] and ages("kind = 'busy'") == [2]


def test_a_restart_keeps_what_its_class_keeps_and_nothing_of_private_radio(
    tmp_path: Path,
) -> None:
    h, store, clock = made(tmp_path)
    h.beat([OnAir("valley", "a", FM, "broadcast", "fm")], {"b": "unplugged"}, NOW)
    h.seen(NOW, FM, 180_000.0, receiver="a")
    h.seen(NOW + 5, PMR, 12_500.0, t_end=NOW + 9, receiver="a", transmission=True)
    clock.now = NOW + 30
    h.close()  # serve stops: what is open is written
    store.close()

    store = Store(tmp_path / "w.db")
    again = History(store, "cept", clock=clock)
    got = again.view(NOW - 60, NOW + 30)
    assert [b["band"] for b in got["bands"]] == ["fm"]
    assert band(got, "fm")["counts"] == {"writing": 1, "seen": 1}
    assert [e["kind"] for e in got["receivers"]] == ["unplugged"]
    assert on_disk(store, "privacy = 'private'") == []
    # a span written before is a row of its own; the next run's spans are new rows
    again.beat([OnAir("valley", "a", FM, "broadcast", "fm")], {}, NOW + 60)
    clock.now = NOW + 70
    again.flush()
    assert len(on_disk(store, "kind = 'writing'")) == 2


def test_an_older_store_gains_the_history_table(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("DROP TABLE radio_events")
    db.execute("PRAGMA user_version = 13")
    db.commit()
    db.close()
    store = Store(path)
    assert store.history(0, NOW) == [] and SCHEMA_VERSION == 18
    h = History(store, "cept", clock=FakeClock(now=NOW))
    h.seen(NOW, FM, 180_000.0, receiver="a")
    assert h.flush() == 1
    store.close()
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 18
    db.close()


# -- a week ---------------------------------------------------------------------------------


def test_a_busy_week_comes_back_small_with_every_transmission_counted(tmp_path: Path) -> None:
    h, _, clock = made(tmp_path)
    t0, n = NOW - 7 * DAY, 0
    for minute in range(0, 7 * 24 * 60, 7):  # a transmission every 7 minutes on 40 channels
        for ch in range(0, 40, 3):
            t = t0 + minute * 60 + ch
            h.seen(
                t,
                144_000_000 + 12_500 * (ch + 1),
                12_500.0,
                t_end=t + 5,
                receiver="a",
                transmission=True,
            )
            n += 1
    clock.now = NOW
    got = h.view(NOW - 7 * DAY, NOW)
    events = every(got)
    assert got["bucket_s"] >= 3600 and not got["truncated"]
    assert len(events) <= EVENTS_MAX
    assert sum(e["count"] for e in events) == n == band(got, "2m")["counts"]["seen"]
    hour = h.view(NOW - 3600, NOW)
    assert hour["bucket_s"] == 0


# -- the page, on the stand-in receiver -----------------------------------------------------


def events(r: Running, query: str = "?hours=1") -> dict:
    status, got = r.call("GET", "/api/v1/radio/events" + query)
    assert status == 200, got
    return got


@pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper
def test_the_page_s_events_name_a_running_station_and_what_its_receiver_saw(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(devices=(A,)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        wait_for(lambda: on_air(r.app)[0], 10)  # receiving
        r.app.history.beat(*on_air(r.app))  # the minute's beat, now
        wait_for(lambda: (band(events(r), "fm") or {}).get("counts", {}).get("seen"), 20)
        fm = band(events(r), "fm")
        writing = next(e for e in fm["events"] if e["kind"] == "writing")
        assert (writing["station"], writing["receiver"], writing["freq_hz"]) == (
            "valley",
            "a",
            92_400_000,
        )
        assert any(e["kind"] == "seen" and e["freq_hz"] == 92_400_000 for e in fm["events"])
        assert events(r, "?hours=24")["bucket_s"] == 300
        # A range out of its bounds is a request to change, never right: 400, whichever bound.
        assert events(r, "?hours=168")["bucket_s"] == 3600  # a week at most, as --hours
        for query, said in (
            ("?hours=lots", "hours"),
            ("?hours=-5", "hours"),
            ("?hours=0", "a week"),
            ("?hours=169", "a week"),
            ("?since=10&until=5", "before until"),
            (f"?since={NOW - 8 * 86_400:.0f}&until={NOW:.0f}", "a week"),
        ):
            status, body = r.call("GET", "/api/v1/radio/events" + query)
            assert (status, body["code"]) == (400, "bad_request"), (query, body)
            assert said in body["error"], (query, body)
        week = events(r, f"?since={NOW - 7 * 86_400:.0f}&until={NOW:.0f}")
        assert week["bucket_s"] == 3600
    finally:
        r.close()
    rows = on_disk(r.app.store, "kind = 'writing'")  # serve stopped: written
    assert [x["station_id"] for x in rows] == ["valley"]
    assert time.time() - rows[0]["t_end"] < 60


# -- the command line -----------------------------------------------------------------------


def test_radio_events_prints_what_the_store_keeps_with_the_same_privacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from wavescribe.cli import main

    monkeypatch.chdir(tmp_path)
    store = Store(tmp_path / "data" / "wavescribe.db")
    now = time.time()
    h = History(store, "cept", clock=FakeClock(now=now - 600))
    h.beat([OnAir("valley", "a", FM, "broadcast", "fm")], {"b": "unplugged"}, now - 600)
    h.seen(now - 590, PMR, 12_500.0, t_end=now - 585, receiver="a", transmission=True)
    h.flush(now - 500, closing=True)
    with by_hand(store.path) as db:  # left from a time private radio was kept: not kept now
        db.execute(
            "INSERT INTO radio_events (kind, t_start, t_end, freq_hz, band, privacy, how) "
            "VALUES ('said', ?, ?, ?, 'pmr446', 'private', 'narrow')",
            (now - 400, now - 399, PMR),
        )
    store.close()

    assert main(["radio", "events", "--json", "--region", "cept"]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [(x["kind"], x.get("station"), x.get("receiver")) for x in lines] == [
        ("writing", "valley", "a"),
        ("unplugged", None, "b"),
    ]
    assert main(["radio", "events", "--hours", "1", "--region", "cept"]) == 0
    got = capsys.readouterr()
    assert "fm (" in got.out and "writing 1" in got.out and "receiver B" in got.out
    assert (
        "pmr446" not in got.out
        and "seen on walkie-talkies, business radio and unlisted frequencies" in got.err
    )
    with pytest.raises(SystemExit):
        main(["radio", "events", "--hours", "500"])
