# SPDX-License-Identifier: Apache-2.0
"""What you can follow from here (radio/plan.py): the proposal, the reasons, the words, and
following a choice in one call. Station names and frequencies are made up."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.withheld import SCAN_FIND_MHZ, world
from wavescribe.radio import plan as rp
from wavescribe.radio import service
from wavescribe.radio.bandplan import privacy_of
from wavescribe.radio.ear import EarOn
from wavescribe.radio.scan import Signal
from wavescribe.radio.service import RadioError
from wavescribe.radio.writer import Kept, Receiver

TALK = rp.Find("98000000", 98_000_000, name="Valley Talk", kind="talk", snr_db=30, level_db=-30)
MUSIC = rp.Find("98600000", 98_600_000, name="Harbour FM", kind="music", snr_db=35, level_db=-25)
NEWS = rp.Find("104000000", 104_000_000, name="Hill News", kind="talk", snr_db=22, level_db=-35)
FAINT = rp.Find("106500000", 106_500_000, name="Far Radio", snr_db=6, level_db=-60)
FINDS = [TALK, MUSIC, NEWS, FAINT]
A, B = Receiver("a", 90_000_000), Receiver("b", 110_000_000)


def test_a_programme_type_says_talk_or_music_only_where_the_regions_table_agrees() -> None:
    assert rp.kind(1, "cept") == rp.kind(1, "2") == "talk"  # news in both tables
    assert rp.kind(10, "cept") == rp.kind(10, "2") == "music"
    assert rp.kind(5, "cept") == "talk" and rp.kind(5, "2") is None  # education / rock
    assert rp.kind(0, "cept") is None and rp.kind(None, "cept") is None


def test_the_same_programme_on_another_frequency_points_at_the_stronger_one() -> None:
    entries = [
        {
            "freq_hz": 98_000_000,
            "mode": "wfm",
            "privacy": "broadcast",
            "band": "fm",
            "snr_db": 30,
            "rds": {"pi": "C201", "ps": "VALLEY", "pty": 1},
        },
        {
            "freq_hz": 101_200_000,
            "mode": "wfm",
            "privacy": "broadcast",
            "band": "fm",
            "snr_db": 12,
            "rds": {"pi": "C201", "ps": "VALLEY", "pty": 1},
        },
    ]
    strong, weak = rp.finds_of(entries, "cept")
    assert strong.same_as is None and weak.same_as == strong.id
    assert strong.kind == "talk" and strong.group == "broadcast" and strong.name == "VALLEY"
    p = rp.plan([strong, weak], rp.propose([strong, weak], rp.Setup([A, B])), rp.Setup([A, B]))
    assert p.now == [strong.id] and p.not_ == {weak.id: rp.SAME_PROGRAMME}


def test_one_receiver_follows_talk_first_and_what_shares_its_window() -> None:
    setup = rp.Setup([A])
    chosen = rp.propose(FINDS, setup)
    assert chosen == [TALK.id, MUSIC.id]  # Hill News is talk, but too far from Valley Talk
    p = rp.plan(FINDS, chosen, setup)
    [w] = p.windows
    assert w.receiver == "a" and w.moves and sorted(w.channels) == [TALK.id, MUSIC.id]
    assert p.choose == {NEWS.id: [TALK.id, MUSIC.id]}  # in their place
    assert p.not_ == {FAINT.id: rp.WEAK}  # never proposed
    assert p.more == [[NEWS.id]]  # one more receiver would reach it
    by_id = {f.id: f for f in FINDS}
    said = rp.window_words(w, by_id, frozenset())
    assert said.startswith("Receiver A moves to ") and "Valley Talk and Harbour FM" in said
    assert rp.choose_words([TALK, MUSIC]) == (
        "Instead of Valley Talk and Harbour FM: too far apart on the dial for one receiver."
    )
    words, fix = rp.not_words(FAINT, rp.WEAK, by_id, 1, {})
    assert words == "Too weak to write reliably: heard 6 dB over the noise." and fix


def test_two_receivers_follow_both_talk_stations_and_nobody_is_short() -> None:
    setup = rp.Setup([A, B])
    p = rp.plan(FINDS, rp.propose(FINDS, setup), setup)
    assert p.now == [TALK.id, NEWS.id, MUSIC.id]
    assert sorted(w.receiver for w in p.windows) == ["a", "b"] and all(w.moves for w in p.windows)
    assert p.more == [] and p.choose == {}
    assert rp.plan_id(p) == rp.plan_id(rp.plan(FINDS, p.now, setup))
    assert rp.plan_id(p) != rp.plan_id(rp.plan(FINDS, [TALK.id], setup))


def test_a_receiver_writing_kept_stations_never_moves_and_writes_what_its_window_holds() -> None:
    a = Receiver("a", 98_300_000)
    setup = rp.Setup([a], kept=[Kept("mine", (98_100_000,))], writing=frozenset({"a"}))
    p = rp.plan(FINDS, rp.propose(FINDS, setup), setup)
    [w] = p.windows
    assert not w.moves and w.centre_hz == 98_300_000 and p.now == [TALK.id, MUSIC.id]
    assert p.not_[NEWS.id] == rp.NEEDS_RECEIVER
    said = rp.window_words(w, {f.id: f for f in FINDS}, setup.writing)
    assert (
        said
        == "Receiver A writes Valley Talk and Harbour FM too, where it is, beside its stations."
    )
    words, _ = rp.not_words(NEWS, rp.NEEDS_RECEIVER, {}, 0, {})
    assert words.startswith("No receiver is free")


def test_this_macs_measured_limit_caps_the_proposal() -> None:
    setup = rp.Setup([A, B], room=1)
    p = rp.plan(FINDS, rp.propose(FINDS, setup), setup)
    assert p.now == [TALK.id] and p.not_[NEWS.id] == rp.MAC_LIMIT


# -- on the page ------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_real_dongles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)


WAITING = (
    "Not shown: 1 find on private radio. It appears here once you have confirmed listening to "
    "private radio, which is asked on its bands on Radio."
)


def heard(tmp_path: Path) -> Running:
    """Two free receivers, and a heard list with three FM stations, a faint one and a find of
    walkie-talkie radio. Stations started are held as running, with nothing opened."""
    raw = {
        "radio": {"region": "cept"},
        "device": [
            {"id": "a", "serial": "SN0001", "center_mhz": 90.0, "gain_db": 30},
            {"id": "b", "serial": "SN0002", "center_mhz": 110.0, "gain_db": 30},
        ],
        "station": [
            {"id": "s", "name": "Stream", "language": "fr-FR", "stream": "http://example.test/s"}
        ],
    }
    r = Running(make_app(tmp_path, stations=raw))
    fm = [
        Signal(
            f.freq_hz,
            f.level_db,
            f.snr_db,
            150_000,
            "fm",
            mode="wfm",
            privacy="broadcast",
            rds={"ps": f.name, "pty": 1 if f.kind == "talk" else 10 if f.kind else 0},
        )
        for f in FINDS
    ]
    walkie = Signal(446_031_250, -40, 25, 8_000, "pmr446", mode="nfm", privacy="private")
    r.app.radio.catalog.record(
        [*fm, walkie], serial="SN0001", start_hz=87.5e6, stop_hz=447e6, region="cept"
    )
    held: set[str] = set()
    real = r.app.running
    r.app.running = lambda: real() | held  # type: ignore[method-assign]
    r.app.pipeline.add_station = lambda s, asr=None, wait_s=None: held.add(s.id)  # type: ignore[method-assign]
    r.app.pipeline.remove_station = lambda sid, wait=0: held.discard(sid)  # type: ignore[method-assign]
    return r


def test_the_plan_names_what_was_found_and_follows_it_in_one_call(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        status, v = r.call("GET", "/api/manage/radio/plan")
        assert status == 200, v
        assert v["from"] == "heard" and v["look"] is None
        assert v["found"]["words"].startswith(  # where the list comes from, said here
            "No look around has run since Wavescribe started, so this is everything heard so "
            "far. Found 4. Radio stations: 4"
        )
        assert [f["id"] for f in v["found"]["finds"]] == [f.id for f in FINDS]  # no walkie-talkie
        shorts = {f["id"]: f["short"] for f in v["found"]["finds"]}
        assert shorts[TALK.id] == "Valley Talk"  # the name it sends, as its ladder says it
        assert v["found"]["words"].endswith(WAITING) and v["found"]["seen_only"] == []
        [asks] = v["found"]["asks_first"]
        assert asks["group"] == "walkie-talkies" and asks["class"] == "private"
        assert asks["count"] == 1 and asks["words"].endswith(
            "listening to walkie-talkies, business radio and unlisted frequencies asks you first."
        )
        p = v["plan"]
        assert p["now"] == [TALK.id, NEWS.id, MUSIC.id] and p["start"] == "Start with these (3)"
        assert all(w["moves"] and w["words"].startswith("Receiver ") for w in p["windows"])
        assert [(n["find"], n["reason"]) for n in p["not"]] == [(FAINT.id, "weak")]
        # Not measured on this kind of Mac: nothing is capped, and nothing is said of it.
        assert v["capacity"]["mac"]["measured"] is False and v["capacity"]["mac"]["words"] is None
        assert v["capacity"]["receivers"]["short_by"] == 0 and v["words"] == p["words"]

        status, kept = r.call(
            "POST", "/api/manage/radio/plan", {"finds": p["now"], "plan": p["id"]}
        )
        assert status == 200, kept
        assert sorted(m["receiver"] for m in kept["moved"]) == ["a", "b"]
        assert sorted(s["name"] for s in kept["started"]) == [
            "Harbour FM",
            "Hill News",
            "Valley Talk",
        ]
        assert kept["refused"] == [] and kept["words"].startswith("Added and running: ")
        made = r.app.config.get(kept["started"][0]["station"])
        assert made.language == "auto" and made.sdr is not None

        again = r.call("GET", "/api/manage/radio/plan")[1]
        assert again["plan"]["now"] == []
        assert {f["id"] for f in again["found"]["finds"] if f["kept"]} == {
            TALK.id,
            NEWS.id,
            MUSIC.id,
        }
    finally:
        r.close()


@pytest.mark.parametrize("lent", [False, True])
def test_a_move_of_the_receiver_hear_it_plays_on_says_where_as_far_as_its_kind_allows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lent: bool
) -> None:
    """Following the plan for a caller given broadcast radio alone moves A from broadcast to
    broadcast. Hear it plays private radio on A, so the window A went to says it: no ``to_mhz``.
    Where A came from is its saved place, said unless A is lent to Hear it (its window held
    what Hear it played only there, where it was before the loan)."""
    r = heard(tmp_path)
    try:
        monkeypatch.setattr(r.app.ear, "on", lambda: EarOn("a", "private", lent))
        got = rp.keep(r.app, {"finds": [TALK.id, NEWS.id, MUSIC.id]}, kinds={"broadcast"})
        [a] = [m for m in got["moved"] if m["receiver"] == "a"]
        assert "to_mhz" not in a and a["words"] == "Receiver A moved.", a
        assert ("from_mhz" in a) is lent, a
        if lent:
            assert a["from_mhz"] == 90.0
    finally:
        r.close()


def test_following_refuses_what_asks_first_and_a_plan_the_receivers_changed_under(
    tmp_path: Path,
) -> None:
    r = heard(tmp_path)
    try:
        status, kept = r.call("POST", "/api/manage/radio/plan", {"finds": ["446031250"]})
        assert status == 200 and kept["started"] == [] and kept["moved"] == []
        assert [x["code"] for x in kept["refused"]] == ["acknowledge"]
        assert kept["refused"][0]["error"].endswith(
            ": confirm first that you may listen to walkie-talkies, business radio and "
            "unlisted frequencies where you are."
        )
        status, data = r.call(
            "POST", "/api/manage/radio/plan", {"finds": [TALK.id], "plan": "not-this-one"}
        )
        assert status == 409 and data["code"] == "changed" and data["plan"]["now"] == [TALK.id]
        status, data = r.call("POST", "/api/manage/radio/plan", {"finds": ["1"]})
        assert status == 400 and data["code"] == "unknown_find"
        assert [s.id for s in r.app.config.stations] == ["s"]  # nothing was kept
    finally:
        r.close()


def test_nothing_found_is_one_line_with_the_way_forward(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        r.app.radio.catalog.entries = lambda: []  # type: ignore[method-assign]
        status, v = r.call("GET", "/api/manage/radio/plan")
        assert status == 200 and v["from"] == "heard"
        line = "Nothing found yet: a look around finds what's on the air near you."
        assert v["words"] == v["plan"]["words"] == v["found"]["words"] == line
        look = {
            "started": 0.0,
            "phase": "done",
            "looked": ["broadcast"],
            "not_looked": [],
            "heard_nothing": [],
            "runs": [],
        }
        r.app.radio.look_status = lambda: look  # type: ignore[method-assign]
        v = r.call("GET", "/api/manage/radio/plan")[1]
        assert v["words"] == v["found"]["words"] == "Nothing found in the last look around."
    finally:
        r.close()


def test_a_receiver_that_heard_nothing_in_the_look_is_never_offered_its_finds(
    tmp_path: Path,
) -> None:
    """Three receivers, two with no antenna: the look around names B and C for hearing nothing
    on FM. Only A is offered FM finds; what A can't hold says why, and the capacity counts B and
    C neither used nor free."""
    r = heard(tmp_path)
    try:
        raw = r.app.config.devices
        c = replace(raw[1], id="c", serial="SN0003", center_hz=120_000_000)
        r.app.config = replace(r.app.config, devices=(*raw, c))
        fm = {"lo_mhz": 87.5, "hi_mhz": 108.0, "bands": ["fm"], "state": "done"}
        look = {
            "started": 0.0,
            "phase": "done",
            "looked": ["broadcast"],
            "not_looked": [],
            "heard_nothing": ["b", "c"],
            "runs": [
                {**fm, "receiver": "b", "heard_nothing": True},
                {**fm, "receiver": "c", "heard_nothing": True},
                {**fm, "receiver": "a", "heard_nothing": False},
            ],
        }
        r.app.radio.look_status = lambda: look  # type: ignore[method-assign]
        free = r.app.radio.free_for_look
        r.app.radio.free_for_look = lambda *a, **k: [  # type: ignore[method-assign]
            *free(*a, **k),
            c,
        ]
        assert r.call("GET", "/api/manage/radio/plan?all=1")[1]["found"]["words"].startswith(
            "This is everything heard so far, not only the last look around. Found "
        )
        status, v = r.call("GET", "/api/manage/radio/plan")
        assert status == 200 and v["from"] == "look", v
        assert v["found"]["words"].startswith("Found ")  # the last look around's, as it says
        p = v["plan"]
        assert {w["receiver"] for w in p["windows"]} == {"a"}
        assert p["now"] == [TALK.id, MUSIC.id]
        # Hill News fits only instead of those two, on A: one more receiver would follow it.
        [news] = [x for x in p["choose"] if x["find"] == NEWS.id]
        assert news["instead_of"] == [TALK.id, MUSIC.id]
        rx = v["capacity"]["receivers"]
        assert [x["receiver"] for x in rx["heard_nothing"]] == ["b", "c"]
        assert (rx["free"], rx["used"], rx["left_free"], rx["left_free_words"]) == (3, 1, 0, None)
        assert rx["short_by"] == 1 and rx["words"] == (
            "One more receiver would also reach Hill News. B and C heard nothing here in the "
            "look around: check their antennas."
        )
        # Asked for by hand, NEWS is still not given to B or C.
        status, v = r.call("GET", f"/api/manage/radio/plan?finds={NEWS.id}")
        assert [w["receiver"] for w in v["plan"]["windows"]] == ["a"]
        # With A busy, nothing here can follow FM: each find says why.
        r.app.radio.free_for_look = lambda *a, **k: [  # type: ignore[method-assign]
            d for d in (*raw, c) if d.id != "a"
        ]
        status, v = r.call("GET", "/api/manage/radio/plan")
        p = v["plan"]
        assert p["windows"] == [] and p["now"] == []
        why = {x["find"]: (x["reason"], x["words"]) for x in p["not"]}
        assert (
            why[NEWS.id]
            == why[TALK.id]
            == (
                "heard_nothing",
                ("B and C heard nothing here in the look around: check their antennas."),
            )
        )
    finally:
        r.close()


def test_none_chosen_plans_nothing_and_the_receivers_left_free_are_named(tmp_path: Path) -> None:
    from tests.support.v1 import call, token

    r = heard(tmp_path)
    try:
        for finds in ("none", ","):
            v = r.call("GET", f"/api/manage/radio/plan?finds={finds}")[1]
            assert v["plan"]["now"] == [] and v["plan"]["windows"] == [], finds
            rx = v["capacity"]["receivers"]
            assert rx["left_free"] == 2 and rx["left_free_words"] == "A and B free"
            assert rx["left_free_receivers"] == [
                {"receiver": "a", "name": "A"},
                {"receiver": "b", "name": "B"},
            ]
        v = r.call("GET", f"/api/manage/radio/plan?finds={NEWS.id}")[1]
        [w] = v["plan"]["windows"]
        rx = v["capacity"]["receivers"]
        other = ({"a", "b"} - {w["receiver"]}).pop()
        assert rx["used"] == 1 and rx["left_free"] == 1
        assert rx["left_free_receivers"] == [{"receiver": other, "name": other.upper()}]
        assert rx["left_free_words"] == f"{other.upper()} free"
        assert (
            r.call("GET", "/api/manage/radio/plan")[1]["capacity"]["receivers"]["left_free_words"]
            is None
        )  # the proposal uses both
        status, v, _ = call(r, "GET", "/radio/plan?finds=none", token(r, "control"))
        assert status == 200 and v["plan"]["now"] == [], v
        assert r.call("POST", "/api/manage/radio/plan", {"finds": "none"})[1]["code"] == "no_finds"
    finally:
        r.close()


def test_a_kept_find_takes_the_languages_said_to_be_on_the_air(tmp_path: Path) -> None:
    from wavescribe.setup import set_on_air

    r = heard(tmp_path)
    try:
        set_on_air(r.app, ["fr-FR"])
        kept = r.call("POST", "/api/manage/radio/plan", {"finds": [TALK.id]})[1]
        assert r.app.config.get(kept["started"][0]["station"]).language == "fr-FR"
        set_on_air(r.app, ["fr-FR", "de-DE"])
        body = {"finds": [NEWS.id, MUSIC.id], "languages": {MUSIC.id: "it-IT"}}
        kept = r.call("POST", "/api/manage/radio/plan", body)[1]
        made = {s["find"]: r.app.config.get(s["station"]) for s in kept["started"]}
        assert made[NEWS.id].language == "auto" and made[NEWS.id].languages == ("fr-FR", "de-DE")
        assert made[MUSIC.id].language == "it-IT"  # its own language wins
    finally:
        r.close()


def test_a_station_still_starting_says_so_and_a_waiting_one_says_why(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        r.app.pipeline.add_station = lambda s, asr=None, wait_s=None: None  # type: ignore[method-assign]
        kept = r.call("POST", "/api/manage/radio/plan", {"finds": [TALK.id]})[1]
        [row] = kept["started"]
        assert row["state"] == "starting" and row["reason"] is None and kept["waiting"] == []
        assert row["words"].startswith("Valley Talk added, starting. Plays without text")
        assert "tells languages apart" in row["station_reason"]  # auto, and no model for it
        assert kept["words"] == "Added, starting: Valley Talk."
    finally:
        r.close()
    own = "Plays without text until its speech model is downloaded: it can't tell languages."
    row = rp._kept_row("1", {"id": "s", "running": True, "reason": own}, "Valley Talk")
    assert row["state"] == "running" and row["station_reason"] == own and own in row["words"]
    row = rp._kept_row(
        "1",
        {"id": "s", "running": False, "waiting": "busy", "waiting_why": "receiver B is busy"},
        "Valley Talk",
    )
    assert (row["state"], row["reason"]) == ("waiting", "busy")
    assert row["words"] == "Valley Talk added, waiting: receiver B is busy"
    row = rp._kept_row("1", {"id": "s", "running": False, "start_error": "No room."}, "X")
    assert (row["state"], row["reason"]) == ("waiting", "not_started")


def test_a_finds_short_words_name_only_what_may_be_named(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        r.app.radio.catalog.note(446_031_250, name="Our channel")
        rows = [
            {"freq_hz": TALK.freq_hz, "mode": "wfm", "privacy": "broadcast"},
            {"freq_hz": 446_031_250, "mode": "nfm", "privacy": "private"},
            {"freq_hz": 120_000_000, "mode": "am", "privacy": "utility"},
        ]
        # Named by its RDS; a kind not confirmed is counted, never named, even by your name;
        # nothing heard: nothing to say.
        assert r.app.marks.shorts(rows) == ["Valley Talk", None, None]
        assert r.call("GET", "/api/manage/radio/look")[1] == {"look": None}
    finally:
        r.close()


def test_where_to_look_is_asked_once_then_said(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        la = r.call("GET", "/api/manage/radio")[1]["look_around"]
        assert la["ask"] is True and la["looking_in"].startswith("Looking in: Radio stations")
        status, view = r.call("POST", "/api/v1/radio/look_around", {"groups": ["broadcast"]})
        assert status == 200, view
        la = r.call("GET", "/api/manage/radio")[1]["look_around"]
        assert la["ask"] is False and la["looking_in"] == "Looking in: Radio stations"
        assert r.app.settings.get("radio")["look_around"]["groups"] == ["broadcast"]
    finally:
        r.close()


def test_a_measured_capacity_is_read_for_the_same_kind_of_mac_only() -> None:
    from wavescribe.registry import MeasuredCapacity, ModelRegistry

    mc = MeasuredCapacity("Example Chip", 32, (), write_max=6, translate_max=3, measured="test")
    reg = ModelRegistry([], {}, measured_capacity=[mc])
    assert reg.capacity_for("Example Chip", 32.0) == mc
    assert reg.capacity_for("Example Chip", 64.0) == mc  # more memory than measured
    assert reg.capacity_for("Example Chip", 16.0) is None
    assert reg.capacity_for("Another Chip", 32.0) is None
    from wavescribe.registry import ModelError

    for wrong in (
        {"write_max": 6, "write_at_least": 6},
        {},
        {"write_at_least": 6, "translate_max": 3, "translate_at_least": 3},
    ):
        with pytest.raises(ModelError):
            ModelRegistry(
                [], {}, measured_capacity=[MeasuredCapacity("Example Chip", 32, (), **wrong)]
            )


def test_a_measured_limit_caps_the_plan_and_one_not_measured_higher_caps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = heard(tmp_path)
    try:
        base = {
            "write_max": None,
            "translate_max": None,
            "write_at_least": None,
            "translate_at_least": None,
            "measured": True,
            "models": [],
            "how": "test",
        }
        monkeypatch.setattr(r.app, "capacity", lambda: {**base, "write_max": 2})
        v = r.call("GET", "/api/manage/radio/plan")[1]
        assert len(v["plan"]["now"]) == 2 and v["capacity"]["mac"]["room"] == 2
        [over] = [n for n in v["plan"]["not"] if n["reason"] == "mac_limit"]
        assert over["find"] not in v["plan"]["now"]
        assert v["capacity"]["mac"]["words"].startswith(
            "This Mac writes up to 2 stations at once, as measured on this kind of Mac; "
        )
        # Every step tried kept up: not measured higher, so nothing is capped or refused.
        monkeypatch.setattr(
            r.app, "capacity", lambda: {**base, "write_at_least": 2, "translate_at_least": 1}
        )
        v = r.call("GET", "/api/manage/radio/plan")[1]
        assert v["plan"]["now"] == [TALK.id, NEWS.id, MUSIC.id]
        assert v["capacity"]["mac"]["room"] is None
        assert "mac_limit" not in [n["reason"] for n in v["plan"]["not"]]
        assert v["capacity"]["mac"]["words"].startswith(
            "This Mac writes at least 2 stations at once and translates at least 1 of them, as "
            "measured on this kind of Mac; "
        )
    finally:
        r.close()


def test_the_command_shows_the_plan_and_follows_it_through_the_running_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run
    from wavescribe.invocation import typed

    r = heard(tmp_path)
    h = tmp_path / "h"
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            code, out, _ = run(capsys, h, "radio", "plan")
            assert code == 0 and out.startswith(
                "No look around has run since Wavescribe started, so this is everything heard "
                "so far. Found 4. Radio stations: 4 (2 talk and 1 mostly"
            )
            assert out.splitlines()[0].endswith(WAITING)  # what isn't listed, and where to act
            assert (
                f"To confirm listening from here: `{typed('radio confirm private listen')}`" in out
            )
            assert "Not with this setup:\n  106.5 MHz Far Radio: Too weak to write reliably" in out
            assert f"--add {TALK.id},{NEWS.id},{MUSIC.id}`" in out
            code, out, _ = run(
                capsys, h, "radio", "plan", "--add", TALK.id, "--language", f"{TALK.id}=fr-FR"
            )
            assert code == 0 and out.startswith("Added and running: Valley Talk.")
            [made] = [s for s in r.app.config.stations if s.name == "Valley Talk"]
            assert made.language == "fr-FR"
    finally:
        r.close()


def test_the_api_gives_the_plan_to_a_control_token_and_confirming_is_an_admins_own_call(
    tmp_path: Path,
) -> None:
    from tests.support.v1 import call, token

    r = heard(tmp_path)
    try:
        read, control = token(r, "read"), token(r, "control")
        assert call(r, "GET", "/radio/plan", read)[0] == 403
        status, v, _ = call(r, "GET", "/radio/plan", control)
        assert status == 200 and v["plan"]["now"] == [TALK.id, NEWS.id, MUSIC.id]
        status, v, _ = call(r, "GET", f"/radio/plan?finds={NEWS.id}", control)
        assert status == 200 and v["plan"]["now"] == [NEWS.id]
        # acknowledge in the request confirms nothing here: the find waits for its own call.
        # A find of private radio is followed by a token given that kind.
        every = token(r, "control", all_kept=True)
        body = {"finds": ["446031250"], "acknowledge": ["private"]}
        status, out, _ = call(r, "POST", "/radio/plan", every, body=body)
        assert status == 200 and [x["code"] for x in out["refused"]] == ["acknowledge"], out
        assert out["refused"][0]["confirm"] == (
            "POST /api/v1/radio/confirmations/private/listen (an admin token)"
        )
        assert "I confirm I may listen to walkie-talkies" in out["refused"][0]["says"]
        assert call(r, "POST", "/radio/confirmations/private/listen", control)[0] == 403
        status, _, _ = call(r, "POST", "/radio/confirmations/private/listen", token(r, "admin"))
        assert status == 200
        status, kept, _ = call(
            r, "POST", "/radio/plan", every, body={"finds": [NEWS.id, "446031250"]}
        )
        assert status == 200 and kept["refused"] == [], kept
        assert "Hill News" in [s["name"] for s in kept["started"] + kept["waiting"]]
    finally:
        r.close()


def test_a_receiver_kept_for_looking_around_is_never_placed(tmp_path: Path) -> None:
    r = heard(tmp_path)
    try:
        assert r.call("POST", "/api/v1/receivers/b/role", {"role": "look"})[0] == 200
        p = r.call("GET", "/api/manage/radio/plan")[1]["plan"]
        assert [w["receiver"] for w in p["windows"]] == ["a"]
        assert p["now"] == [TALK.id, MUSIC.id] and p["more"] == [[NEWS.id]]
    finally:
        r.close()


def test_a_kind_that_asks_first_is_listed_once_confirmed_never_proposed_and_kept_when_confirmed(
    tmp_path: Path,
) -> None:
    r = heard(tmp_path)
    from wavescribe.radio import confirmations

    walkie = "446031250"
    try:
        # Looking around in a group that asks first confirms nothing: its finds are only counted.
        body = {"groups": ["broadcast", "walkie-talkies"]}
        assert r.call("POST", "/api/v1/radio/look_around", body)[0] == 200
        v = r.call("GET", "/api/manage/radio/plan")[1]
        assert [g["class"] for g in v["found"]["asks_first"]] == ["private"]
        assert walkie not in [f["id"] for f in v["found"]["finds"]]
        status, kept = r.call("POST", "/api/manage/radio/plan", {"finds": [walkie]})
        assert status == 200 and [x["code"] for x in kept["refused"]] == ["acknowledge"]
        assert kept["refused"][0]["kind"] == "private" and kept["refused"][0]["act"] == "listen"
        # The person's own tick as they follow it confirms listening to the kind.
        status, kept = r.call(
            "POST", "/api/manage/radio/plan", {"finds": [walkie], "acknowledge": ["private"]}
        )
        assert status == 200 and kept["refused"] == [], kept
        assert len(kept["started"]) + len(kept["waiting"]) == 1
        assert confirmations.CONFIRMED["private"]["listen"].by == "page"
        v = r.call("GET", "/api/manage/radio/plan?all=1")[1]
        assert v["found"]["asks_first"] == []
        [row] = [f for f in v["found"]["finds"] if f["id"] == walkie]
        assert row["asks_first"] is True and walkie not in v["plan"]["now"]
    finally:
        r.close()


def test_plan_add_acknowledge_confirms_the_kind_as_the_command_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run
    from wavescribe.control import load_key
    from wavescribe.radio import confirmations

    r = heard(tmp_path)
    h = tmp_path / "h"
    walkie = "446031250"
    try:
        body = {"groups": ["broadcast", "walkie-talkies"]}
        assert r.call("POST", "/api/v1/radio/look_around", body)[0] == 200
        with held(h, monkeypatch, url=f"{r.url}/"):
            r.server.control_key = load_key(h / "data", create=True)  # run in its home
            code, out, _ = run(capsys, h, "radio", "plan", "--add", walkie)
            assert code == 1 and "private" not in confirmations.CONFIRMED, out
            before = len(r.app.config.stations)
            add = ("radio", "plan", "--add", walkie, "--acknowledge", "private")
            code, out, _ = run(capsys, h, *add)
            assert code == 0, out
        assert confirmations.CONFIRMED["private"]["listen"].by == "cli"
        assert len(r.app.config.stations) == before + 1  # the find, followed
    finally:
        r.close()


def test_a_digital_find_is_never_listed_counted_or_proposed_and_adding_it_says_the_fact(
    tmp_path: Path,
) -> None:
    """Digital radio's finds are in the heard list (its frequency and time), but nothing decodes
    it: the plan reads the page's own rule (radio/offers.py ``add``), so a DAB block is never a
    station to add, whatever is confirmed."""
    from tests.support.v1 import call, token
    from wavescribe.radio.offers import DIGITAL_FACT

    dab = rp.finds_of(
        [{"freq_hz": 225_648_000, "privacy": "digital", "snr_db": 30, "level_db": -20}], "cept"
    )[0]
    assert not rp.addable("digital") and not rp.may_add("digital") and not rp.proposable(dab)
    assert rp.ruled_out("digital") == DIGITAL_FACT and rp.may_listen("digital")  # still named
    r = heard(tmp_path)
    try:
        block = Signal(225_648_000, -20, 30, 1_536_000, "dab", mode=None, privacy="digital")
        r.app.radio.catalog.record(
            [block], serial="SN0002", start_hz=174e6, stop_hz=240e6, region="cept"
        )
        assert "225648000" in {str(e["freq_hz"]) for e in r.app.radio.catalog.entries()}
        status, v = r.call("GET", "/api/manage/radio/plan")
        assert status == 200, v
        p = v["plan"]
        assert [f["id"] for f in v["found"]["finds"]] == [f.id for f in FINDS]
        assert [a["class"] for a in v["found"]["asks_first"]] == ["private"]  # not counted
        assert "Found 4." in v["found"]["words"] and p["now"] == [TALK.id, NEWS.id, MUSIC.id]
        # No row and no tick, but said, so the plan doesn't contradict the scale.
        assert v["found"]["words"].endswith(
            f"{WAITING} Also seen: 1 digital signal. {DIGITAL_FACT}"
        )
        assert v["found"]["seen_only"] == [{"class": "digital", "count": 1, "fact": DIGITAL_FACT}]
        assert "225648000" not in {n["find"] for n in p["not"]}
        status, kept = r.call("POST", "/api/manage/radio/plan", {"finds": ["225648000"]})
        assert status == 200 and kept["started"] == [] and kept["moved"] == [], kept
        [no] = kept["refused"]
        assert (no["code"], no["kind"]) == ("fact", "digital")
        assert no["error"].endswith(f": {DIGITAL_FACT}") and "confirm" not in no
        dab = {"finds": ["225648000"]}
        status, out, _ = call(r, "POST", "/radio/plan", token(r, "control", all_kept=True), dab)
        assert status == 200 and [x["code"] for x in out["refused"]] == ["fact"], out
        # To a token not given digital radio, it is no find: as one not heard here.
        status, out, _ = call(r, "POST", "/radio/plan", token(r, "control"), body=dab)
        assert (status, out["code"]) == (409, "unknown_find"), out
        assert [s.id for s in r.app.config.stations] == ["s"]  # nothing was kept
    finally:
        r.close()


def test_every_way_of_proposing_stations_asks_the_same_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """radio/offers.py's ``add``, one question for the page's plan and its Start with these,
    the API's plan and follow, and ``radio plan`` with its ``--add``: a digital find is never
    offered, and adding it says the fact; a private find is counted with what it waits for until
    listening is confirmed, then listed but never ticked for the person; a kind no band plan has
    is private; utility, once confirmed, is proposed like any other."""
    from tests.support.commands import held, run
    from tests.support.v1 import call, token
    from wavescribe.radio import confirmations
    from wavescribe.radio.offers import DIGITAL_FACT

    walkie, dab, odd = "446031250", "225648000", "301000000"

    def find(privacy: str, hz: int) -> rp.Find:
        e = {"freq_hz": hz, "privacy": privacy, "snr_db": 30, "level_db": -20, "mode": "nfm"}
        return rp.finds_of([e], "cept")[0]

    ticked = {
        k: rp.proposable(find(k, hz))
        for k, hz in (
            ("digital", 225_648_000),
            ("private", 446_031_250),
            ("mystery", 301_000_000),
            ("utility", 118_100_000),
            ("broadcast", 98_000_000),
        )
    }
    assert ticked == {
        "digital": False,
        "private": False,
        "mystery": False,
        "utility": False,
        "broadcast": True,
    }
    monkeypatch.setitem(
        confirmations.CONFIRMED, "utility", {"listen": confirmations.Given(None, "page")}
    )
    assert rp.proposable(find("utility", 118_100_000))  # confirmed: like any other
    monkeypatch.delitem(confirmations.CONFIRMED, "utility")

    r = heard(tmp_path)
    r.app.radio.catalog.record(
        [
            Signal(225_648_000, -20, 30, 1_536_000, "dab", privacy="digital"),
            Signal(301_000_000, -40, 25, 12_500, None, mode="nfm", privacy="mystery"),
        ],
        serial="SN0002",
        start_hz=174e6,
        stop_hz=302e6,
        region="cept",
    )
    control, admin = token(r, "control"), token(r, "admin")
    h = tmp_path / "h"

    def offered() -> list[tuple[set[str], list[tuple[str, str, int]], set[str]]]:
        page = r.call("GET", "/api/manage/radio/plan")[1]
        v1 = call(r, "GET", "/radio/plan", control)[1]
        return [
            (
                {f["id"] for f in v["found"]["finds"]},
                [(a["class"], a["after"], a["count"]) for a in v["found"]["asks_first"]],
                set(v["plan"]["now"]),
            )
            for v in (page, v1)
        ]

    def refused(out: dict) -> dict[str, str]:
        return {x["find"]: x["code"] for x in out["refused"]}

    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            # A token is given only what may leave this Mac (private radio doesn't, by default).
            (listed, asks, now), (v1_listed, v1_asks, v1_now) = offered()
            assert not {walkie, dab, odd} & (listed | now | v1_listed | v1_now)
            assert asks == [("private", "listen", 1), ("private", "listen", 1)] and v1_asks == []
            assert now == v1_now == {TALK.id, NEWS.id, MUSIC.id}
            code, out, _ = run(capsys, h, "radio", "plan")
            assert code == 0 and "225.648" not in out and "301" not in out
            assert f"--add {TALK.id},{NEWS.id},{MUSIC.id}`" in out
            three = {"finds": [dab, walkie, odd]}
            want = {dab: "fact", walkie: "acknowledge", odd: "acknowledge"}
            assert refused(r.call("POST", "/api/manage/radio/plan", three)[1]) == want
            out = call(r, "POST", "/radio/plan", control, body=three)[1]  # none of them its own
            assert out["code"] == "unknown_find" and set(out["finds"]) == set(three["finds"]), out
            every = token(r, "control", all_kept=True)
            assert refused(call(r, "POST", "/radio/plan", every, body=three)[1]) == want
            code, out, _ = run(capsys, h, "radio", "plan", "--add", dab)
            assert code == 1 and out.rstrip().endswith(DIGITAL_FACT)

            assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
            (listed, asks, now), (v1_listed, _, v1_now) = offered()
            assert {walkie, odd} <= listed and dab not in listed and asks == []  # listed now,
            assert now == v1_now == {TALK.id, NEWS.id, MUSIC.id}  # never ticked for the person
            assert not {walkie, dab, odd} & v1_listed
            code, out, _ = run(capsys, h, "radio", "plan")
            assert f"--add {TALK.id},{NEWS.id},{MUSIC.id}`" in out and "225.648" not in out
            # Ticked by the person: added; the digital find still says its fact.
            status, kept = r.call("POST", "/api/manage/radio/plan", {"finds": [walkie, dab]})
            assert status == 200 and refused(kept) == {dab: "fact"}, kept
            assert [x["find"] for x in kept["started"] + kept["waiting"]] == [walkie]
    finally:
        r.close()


GIVEN = frozenset({"broadcast", "amateur"})  # as the barred token is given
TWO_M_HZ = 144_431_700  # an amateur find no receiver's window holds: one must move to hear it


def test_a_find_of_a_kind_not_given_is_none_and_a_move_from_one_says_no_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Following the plan for a caller given only some kinds of radio (``plan.keep`` with
    ``kinds``), on the world of tests/support/withheld.py: a find of a kind not given is answered
    exactly as one not heard here, and nothing changes; the plan given back when it changed holds
    none of it; a receiver moved from a centre of a kind not given is said to move without where
    from."""
    with world(tmp_path, monkeypatch) as w:
        app = w.node.app
        region = app.radio.region()[0]
        [hum] = [
            f
            for f in rp.finds_of(app.radio.catalog.entries(), region)
            if abs(f.freq_hz - SCAN_FIND_MHZ * 1e6) < 25_000
        ]
        stations = [s.id for s in app.config.stations]
        said = []
        for fid in (hum.id, "nothing-heard-here"):
            with pytest.raises(RadioError) as e:
                rp.keep(app, {"finds": [fid]}, kinds=GIVEN)
            assert e.value.extra == {"finds": [fid]}
            said.append((e.value.code, str(e.value).replace(fid, "<find>")))
        assert said[0] == said[1] and said[0][0] == "unknown_find", said
        assert [s.id for s in app.config.stations] == stations
        assert hum.id not in json.dumps(rp.view(app, {"all": "1"}, classes=GIVEN))

        # An amateur find, heard here: following it moves a free receiver from private radio.
        seen = Signal(TWO_M_HZ, -30.0, 20.0, 12_500.0, mode="nfm", privacy="amateur")
        app.radio.catalog.record(
            [seen], serial="SIM00001", start_hz=144e6, stop_hz=146e6, region=region
        )
        [ham] = [
            f for f in rp.finds_of(app.radio.catalog.entries(), region) if f.freq_hz == TWO_M_HZ
        ]
        got = rp.keep(app, {"finds": [ham.id]}, kinds=GIVEN)
        [moved] = got["moved"]
        assert "from_mhz" not in moved, moved  # A or B, each at a private centre
        if "to_mhz" in moved:
            assert privacy_of(round(moved["to_mhz"] * 1e6), region) in GIVEN, moved
            assert moved["words"].endswith(" MHz."), moved
        else:
            assert moved["words"].endswith(" moved."), moved
        assert [r["find"] for r in got["started"] + got["waiting"]] == [ham.id], got
