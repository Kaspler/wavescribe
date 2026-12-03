# SPDX-License-Identifier: Apache-2.0
"""The serve app's marks (radio/marking.py), on the stand-in rtl_sdr: what each running
receiver's detector saw, with who covers it now, the latest looks and names; a station that
leaves is a ghost, forgetting it hides it until it is back; private radio only "seen" until
listening to it is confirmed, digital radio a find like any other; and what is kept across a
restart follows each class."""

from __future__ import annotations

import dataclasses
import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from tests.fake_world import World
from tests.radio.test_radio_keeper import (  # noqa: F401 (sky: a fixture)
    SKY,
    A,
    B,
    radio_app,
    sky,
    stations,
)
from tests.radio.test_radio_receiver import LANDED, RATE, Dongle
from tests.support.app import Running
from tests.support.fakes.clock import FakeClock
from tests.support.wait import ticking, wait_for
from tests.support.withheld import WALKED_HZ, world
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import bandplan, marking, receiver
from wavescribe.radio import marks as mk
from wavescribe.radio.marks import Marks
from wavescribe.radio.receiver import ReceiverSession
from wavescribe.store import SCHEMA_VERSION, Store

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper

URL = "/api/manage/radio/marks"
DAY = 86_400.0


def marks(r: Running, query: str = "?lo=90&hi=95") -> dict:
    status, got = r.call("GET", URL + query)
    assert status == 200, got
    return got


def at(got: dict, mhz: float) -> dict | None:
    return next((m for m in got["marks"] if abs(m["freq_hz"] - mhz * 1e6) < 50_000), None)


def test_the_marks_say_what_the_running_receivers_saw_and_who_covers_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(marking, "NAMES_S", 0.0)
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        wait_for(lambda: at(marks(r), 92.4) and at(marks(r), 92.9) and marks(r)["looks"], 20)
        got = marks(r)
        valley = at(got, 92.4)
        assert {
            k: valley[k]
            for k in (
                "freq_hz",
                "kind",
                "privacy",
                "band",
                "state",
                "held_by",
                "name",
                "steady",
                "rung",
                "new",
                "appeared",
            )
        } == {
            "freq_hz": 92_400_000,
            "kind": "wide",
            "privacy": "broadcast",
            "band": "fm",
            "state": "here",
            "held_by": ["a"],
            "name": None,
            "steady": False,
            "rung": 1,
            "new": True,  # never found here before
            "appeared": False,  # on the air when its window landed
        }
        assert valley["first_seen"] <= valley["last_seen"] <= time.time()
        assert isinstance(valley["id"], int) and valley["width_hz"] > 100_000
        [look] = got["looks"]
        assert look["receiver"] == "a" and look["settled"] and not look["deaf"]
        assert (look["lo_hz"], look["hi_hz"]) == (92_000_000 - 1_140_000, 92_000_000 + 1_140_000)
        assert got["steady_ignored"] == 0
        nothing = {
            "marks": [],
            "steady_ignored": 0,
            "wide_ignored": 0,
            "looks": [],
            "let_go": 0,
            "ghost_looks": 3,
            "news": [],
        }
        assert marks(r, "?lo=98&hi=99") == nothing
        # B runs too, elsewhere (looked at): it covers none of A's.
        assert r.app.views.look(r.app.config.devices[1])["viewing"]
        wait_for(lambda: len(marks(r, "?lo=90&hi=150")["looks"]) == 2, 20)
        assert at(marks(r), 92.4)["held_by"] == ["a"]
        assert marks(r, "?lo=90&hi=95&receiver=b")["marks"] == []
        assert [m["freq_hz"] for m in marks(r, "?receiver=a")["marks"]] == [92_400_000, 92_900_000]
        assert r.call("GET", URL + "?receiver=zz")[0] == 400
        assert r.call("GET", URL + "?lo=soon")[0] == 400
        # A name the user gave the place in the heard catalogue.
        r.app.radio.catalog.note(92_400_000, name="My valley")
        assert at(marks(r), 92.4)["name"] == "My valley"
    finally:
        r.close()


def test_a_station_that_leaves_is_a_ghost_and_forgetting_it_hides_it_until_it_is_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receiver, "LOOK_S", 1.0)
    monkeypatch.setattr(mk, "GHOST_SPAN_S", 2.0)
    leaving = [{**t, "until_s": 4.0} if t["mhz"] == 92.9 else t for t in SKY["transmitters"]]
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": leaving}))
    clock = FakeClock(now=time.time())  # moved by the test while it waits

    def until(cond, timeout: float = 20) -> None:
        wait_for(ticking(clock, cond), timeout)

    r = radio_app(tmp_path, stations(), ["valley"], clock)
    try:
        until(lambda: r.app.running() == {"valley"})
        until(lambda: (at(marks(r), 92.9) or {}).get("state") == "here")
        until(lambda: at(marks(r), 92.9)["state"] == "ghost", 30)
        hill = at(marks(r), 92.9)
        assert hill["missed_looks"] >= 3 and hill["held_by"] == ["a"]
        assert at(marks(r), 92.4)["state"] == "here"  # the one still there isn't

        assert r.call("DELETE", f"{URL}/{hill['id']}") == (200, {"dismissed": hill["id"]})
        assert at(marks(r), 92.9) is None
        status, err = r.call("DELETE", f"{URL}/999999")
        assert status == 404 and "999999" in err["error"]
        # On the air again (the stand-in starts its world afresh where the receiver moves):
        # back, and shown again.
        status, _ = r.call("POST", "/api/manage/receivers/a/move", {"center_mhz": 92.1})
        assert status == 200
        until(lambda: (at(marks(r), 92.9) or {}).get("state") == "here")
        assert at(marks(r), 92.9)["id"] == hill["id"]
    finally:
        r.close()


def test_each_mark_climbs_its_ladder_and_ignoring_one_only_stops_new(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.v1 import call, token

    monkeypatch.setattr(receiver, "LOOK_S", 1.0)
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        shaped = lambda: (at(marks(r), 92.9) or {}).get("rung", 1) >= 2  # noqa: E731
        wait_for(shaped, 20)
        hill = at(marks(r), 92.9)
        lad = hill["ladder"]
        assert hill["rung"] == lad["rung"] >= 2 and not lad["swept"] and not lad["ignored"]
        assert [x["name"] for x in lad["rungs"]] == ["Where", "Shape", "Sound", "What it is"]
        assert lad["rungs"][1]["says"] == "Wide and steady, like a broadcast station"
        assert lad["status"]["words"] in (
            "Seen; not heard yet",
            "Heard; still learning what it is",
            "Looks like",
        )
        assert r.call("POST", f"{URL}/{hill['id']}/ignore") == (
            200,
            {"id": hill["id"], "ignored": True},
        )
        again = at(marks(r), 92.9)  # still on the dial, never new
        assert again["ignored"] and again["ladder"]["ignored"] and again["new"] is False
        assert r.call("POST", f"{URL}/999999/ignore")[0] == 404
        control = token(r, "control")
        status, got, _ = call(r, "DELETE", f"/radio/marks/{hill['id']}/ignore", control)
        assert (status, got) == (200, {"id": hill["id"], "ignored": False})
        status, v, _ = call(r, "GET", "/radio/marks?lo=90&hi=95", control)
        assert status == 200 and all("ladder" in m for m in v["marks"])
        heard = r.call("GET", "/api/manage/radio")[1]["heard"]
        assert all(h["ladder"]["rungs"][0]["n"] == 1 for h in heard)
    finally:
        r.close()


def test_private_radio_is_seen_until_confirmed_and_digital_is_a_find_like_any_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.radio import confirmations

    monkeypatch.setattr(marking, "NAMES_S", 0.0)
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        kept, now = r.app.marks.marks, time.time()
        kept.seen("a", "start", 446_006_250, 6_000, 20.0, now, None, 7)  # talking now
        kept.seen("a", "noted", 211_648_000, 1_536_000, 20.0, now, None, 0)  # held now
        r.app.radio.catalog.note(211_648_000, name="A multiplex")
        got = marks(r, "?lo=200&hi=500")
        pmr, dab = at(got, 446.00625), at(got, 211.648)
        assert (pmr["privacy"], pmr["state"]) == ("private", "seen")  # quiet by default
        assert (dab["privacy"], dab["state"], dab["name"]) == ("digital", "here", "A multiplex")
        assert kept.marks[pmr["id"]].state == "active"  # what the detector knows stays
        monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
        r.app.radio.catalog.note(446_006_250, name="Our walkie-talkies")
        pmr = at(marks(r, "?lo=200&hi=500"), 446.00625)
        assert (pmr["state"], pmr["name"]) == ("active", "Our walkie-talkies")  # once confirmed
    finally:
        r.close()


def test_what_is_kept_across_a_restart_follows_each_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "w.db", max_text_age_days=30)  # broadcast keeps text 30 days here
    now = time.time()
    before = Marks("cept")
    before.seen("a", "noted", 92_400_000, 180_000, 30.0, now - 60, None, 0)  # broadcast
    before.seen("a", "noted", 98_300_000, 180_000, 30.0, now - 40 * DAY, None, 0)  # too long
    before.seen("a", "short", 446_006_250, 6_000, 20.0, now - 30, now - 28, 1)  # private
    before.seen("a", "short", 145_500_000, 6_000, 20.0, now - 30, now - 28, 2)  # amateur
    before.seen("a", "short", 145_600_000, 6_000, 20.0, now - 8 * DAY, now - 8 * DAY, 3)
    store.save_marks(before.rows(now, marking.text_days(store)))
    store.close()

    store = Store(tmp_path / "w.db", max_text_age_days=30)
    after = marking.restored(store, "cept", now)
    kept = sorted(m.freq_hz for m in after.marks.values())
    assert kept == [92_400_000, 145_500_000]  # private never written; amateur for 7 days
    assert all(not m.new and m.state == "seen" for m in after.marks.values())
    # Kept no more under what the user set since: let go when read back.
    monkeypatch.setitem(
        bandplan.POLICIES, "amateur", dataclasses.replace(bandplan.POLICIES["amateur"], text_days=0)
    )
    assert [m.freq_hz for m in marking.restored(store, "cept", now).marks.values()] == [92_400_000]
    store.close()


def test_serve_writes_its_marks_when_it_stops(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        wait_for(lambda: at(marks(r), 92.4) is not None, 20)
        r.app.close()
        assert {row["freq_hz"] for row in r.app.store.marks()} >= {92_400_000, 92_900_000}
    finally:
        r.close()


def test_an_older_store_gains_the_marks_table(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("DROP TABLE marks")
    db.execute("PRAGMA user_version = 10")
    db.commit()
    db.close()
    store = Store(path)
    assert store.marks() == [] and SCHEMA_VERSION == 18
    assert store._db.execute("PRAGMA user_version").fetchone()[0] == 18
    store.close()


@pytest.mark.parametrize(("level", "snr_db"), [(0.0026, 8), (0.0057, 15), (0.032, 30)])
def test_a_voice_already_talking_when_the_window_lands_is_an_active_mark(
    level: float, snr_db: int
) -> None:
    """Step 7's first case, through a session into the marks: a track within 1.5 s."""
    talking = {"kind": "nfm", "mhz": LANDED, "voice": 3, "voice_s": 20.0, "level": level}
    tuned = World({"transmitters": [talking]}).tune(446_100_000, RATE)
    session = ReceiverSession(Dongle(446_100_000), region="cept")  # type: ignore[arg-type]
    kept = Marks("cept")
    session.on_seen = kept.take
    for i in range(round(3.0 / 0.256)):
        session._feed(iq_from_u8(tuned.u8()), 1000.0 + 0.256 * (i + 1), i == 0)
    [m] = kept.marks.values()
    assert m.state == "active" and m.kind == "narrow" and m.privacy == "private"
    assert abs(m.freq_hz - LANDED * 1e6) < 1_500 and m.first_seen < 1000.0 + 1.5
    assert m.first_snr_db == pytest.approx(snr_db, abs=2.5)


GIVEN = frozenset({"broadcast", "amateur"})  # as the barred token is given
# When a look was made or a mark seen: a clock's reading, never a place, though its digits can
# hold one (a look at 1796259164.63 holds the place 164.6 MHz written to one decimal).
TIMES = ("t", "first_seen", "last_seen", "last_active")


def times_apart(x: Any) -> Any:
    """``x`` without the times in it, at any depth: what can hold a place."""
    if isinstance(x, dict):
        return {k: times_apart(v) for k, v in x.items() if k not in TIMES}
    if isinstance(x, list):
        return [times_apart(v) for v in x]
    return x


def test_the_marks_give_no_mark_and_no_place_of_a_kind_not_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The marks, for a caller given only some kinds of radio (``MarkKeeper.view`` with
    ``kinds``), on the world of tests/support/withheld.py, where every place is private radio: no
    mark of another kind, a receiver's look without its edges where its place isn't told
    (``bandplan.may_tell_where``), no news of a window or a stretch that says where, nothing asked
    of such a receiver alone; and a mark of another kind is none to forget or to ignore."""
    (tmp_path / "world").mkdir()  # its own folder: this file's sky has the tmp_path's
    with world(tmp_path / "world", monkeypatch) as w:
        marks = w.node.app.marks
        every = marks.view(0.0, math.inf)
        [walked] = [m for m in every["marks"] if abs(m["freq_hz"] - WALKED_HZ) < 12_500]
        looks = {x["receiver"]: x for x in every["looks"]}
        assert {"c", "f"} <= set(looks) and all("lo_hz" in x for x in looks.values())
        assert {(n["by"], n["receiver"]) for n in every["news"]} >= {("look", "d")}

        barred = marks.view(0.0, math.inf, kinds=GIVEN)
        assert barred["marks"] == [] and barred["news"] == []
        assert [x["receiver"] for x in barred["looks"]] == list(looks)
        assert not any({"lo_hz", "hi_hz"} & set(x) for x in barred["looks"])
        assert barred["wide_ignored"] <= every["wide_ignored"]
        assert barred["steady_ignored"] <= every["steady_ignored"]
        text = json.dumps(times_apart(barred))
        forms = [f for fs in w.forms.values() for f in fs]  # each way a place is written
        assert [f for f in forms if f in text] == []
        held = {"looks": [{"receiver": "c", "t": float(f"1796259{w.forms['receiver'][-2]}3")}]}
        assert w.forms["receiver"][-2] in json.dumps(held)  # a time can hold a place's digits
        assert not [f for f in forms if f in json.dumps(times_apart(held))]
        for rid in ("c", "f"):  # asked of one receiver whose place isn't told: nothing of it
            one = marks.view(0.0, math.inf, rid, kinds=GIVEN)
            assert (one["marks"], one["looks"], one["news"]) == ([], [], []), rid
        # A receiver whose window is told now (as if moved to broadcast) still gives no edges
        # of its last look, made at a place that isn't.
        region = w.node.app.radio.region()[0]
        elsewhere = {
            k
            for k, last in marks._looks.items()
            if not bandplan.may_tell_where(GIVEN, (last.lo_hz + last.hi_hz) / 2, region)
        }
        assert elsewhere, "the world's receivers have looked where it isn't told"
        with monkeypatch.context() as m:
            m.setattr(marks, "_away", lambda *_: set())
            moved = marks.view(0.0, math.inf, kinds=GIVEN)["looks"]
        assert not any({"lo_hz", "hi_hz"} & set(x) for x in moved if x["receiver"] in elsewhere)

        assert not marks.ignore(walked["id"], kinds=GIVEN)
        assert not marks.dismiss(walked["id"], kinds=GIVEN)
        [still] = [m for m in marks.view(0.0, math.inf)["marks"] if m["id"] == walked["id"]]
        assert not still["ignored"]
        assert marks.ignore(walked["id"])  # given every kind, it is one
