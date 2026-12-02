# SPDX-License-Identifier: Apache-2.0
"""The person's moves of a receiver the server sent to cover, on the stand-in rtl_sdr: Undo is
only for the person's own moves, and moving a covering receiver elsewhere is honoured. It isn't
sent back to those stations while it stays where they put it: another free receiver covers
them, or they wait and say why, and the move's answer names those left waiting. Their next
move or use of it (a move, Undo, the hand tuner, a scan) lifts that, and so does the receiver
covered for coming back."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest

from tests.radio.test_radio_claims import power  # noqa: F401
from tests.radio.test_radio_dropouts import (  # noqa: F401 (plug, usb: fixtures)
    C,
    centre,
    covering,
    plug,
    plug_in,
    taken_over,
    unplug,
    usb,
    written_by,
)
from tests.radio.test_radio_keeper import A, B, heard, radio_app, sky, stations, view  # noqa: F401
from tests.support.wait import wait_for

MOVED_OFF = "Waits for A: you moved B, which was covering it, elsewhere."


class DongleA:
    """Receiver A's dongle, unplugged and plugged in again (the stand-in rtl_sdr's plug, and
    macOS's USB registry as the keeper reads it)."""

    def __init__(self, set_plug, listed: dict) -> None:
        self.plug, self.usb = set_plug, listed

    def out(self) -> None:
        unplug(self.plug, self.usb, "SIM00001")

    def back(self) -> None:
        plug_in(self.plug, self.usb, "SIM00001")


@pytest.fixture
def a(request: pytest.FixtureRequest) -> DongleA:
    return DongleA(request.getfixturevalue("plug"), request.getfixturevalue("usb"))


def covered_by(r, a: DongleA) -> str:
    """Receiver A unplugged while it writes Valley and Hill: the free receiver sent to cover."""
    a.out()

    def one() -> bool:
        by = view(r, "valley")["written_by"]
        return by in ("b", "c") and view(r, "hill")["written_by"] == by

    wait_for(one, 20)
    return view(r, "valley")["written_by"]


def move(r, device_id: str, mhz: float) -> dict:
    status, answer = r.call("POST", f"/api/manage/receivers/{device_id}/move", {"center_mhz": mhz})
    assert status == 200, answer
    return answer


def undo(r, device_id: str) -> dict:
    status, answer = r.call("POST", f"/api/manage/receivers/{device_id}/undo")
    assert status == 200, answer
    return answer


def waiting(r) -> list[str]:
    """The kept stations waiting for a receiver that can't run, as the stations view says."""
    return [s["id"] for s in r.app.stations_view() if s["waiting"] in ("unplugged", "held")]


def test_undo_after_a_cover_and_its_return_goes_where_the_person_last_moved_it_from(
    a: DongleA, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert move(r, "b", 150.0)["undo"] == {"center_mhz": 145.0}
        assert covered_by(r, a) == "b"
        assert covering(r, "b") == {"for": "a", "back_to_mhz": 150.0}
        assert r.app.keeper.last["b"] == 145_000_000  # the keeper's move left it as it was
        a.back()
        wait_for(lambda: written_by(r, "a", "valley", "hill") and centre(r, "b") == 150_000_000, 20)
        assert r.app.keeper.last["b"] == 145_000_000  # and so did its return
        back = undo(r, "b")
        assert back["receiver"] == {"id": "b", "center_mhz": 145.0, "moved": True}, back
        assert back["undo"] == {"center_mhz": 150.0} and back["waiting"] == []
        assert centre(r, "b") == 145_000_000
    finally:
        r.close()


def test_the_keepers_own_moves_leave_nothing_to_undo(a: DongleA, tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert covered_by(r, a) == "b"
        there = centre(r, "b")
        status, err = r.call("POST", "/api/manage/receivers/b/undo")
        assert status == 400 and "no move of yours to undo" in err["error"], err
        assert centre(r, "b") == there and covering(r, "b") is not None  # nothing changed
        a.back()
        wait_for(lambda: centre(r, "b") == 145_000_000, 20)  # it went back: the keeper's too
        assert "b" not in r.app.keeper.last
        assert r.call("POST", "/api/manage/receivers/b/undo")[0] == 400
    finally:
        r.close()


def test_undo_while_covering_is_the_persons_move(a: DongleA, tmp_path: Path) -> None:
    """Undo takes B where the person last moved it from, not where the server sent it from;
    and it is their move of a covering receiver: B stays there, and the stations wait."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        move(r, "b", 150.0)
        assert covered_by(r, a) == "b"
        there = centre(r, "b")
        back = undo(r, "b")
        assert back["receiver"]["center_mhz"] == 145.0, back
        assert back["waiting"] == ["valley", "hill"]
        assert covering(r, "b") is None and r.app.keeper.last["b"] == there
        wait_for(lambda: r.app.running() == set(), 20)
        assert waiting(r) == back["waiting"] and view(r, "hill")["waiting_why"] == MOVED_OFF
        r.app.keeper.reconcile()
        assert centre(r, "b") == 145_000_000  # not sent back
    finally:
        r.close()


@pytest.mark.parametrize("paused", [False, True], ids=["listening", "paused"])
def test_moving_the_covering_receiver_away_lets_another_free_one_cover(
    a: DongleA, tmp_path: Path, paused: bool
) -> None:
    """The answer leaves none waiting, and none does: the other free receiver covers at once,
    or, while listening is paused, on resume (nothing moves meanwhile)."""
    home = {"b": 145.0, "c": 120.3}
    r = radio_app(tmp_path, stations(devices=(A, B, C)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        first = covered_by(r, a)
        second = "c" if first == "b" else "b"
        if paused:
            r.app.pause()
        moved = move(r, first, home[first])
        assert moved["waiting"] == [], moved
        if paused:
            assert covering(r, second) is None
            r.app.resume()
        wait_for(lambda: written_by(r, second, "valley", "hill"), 20)
        assert covering(r, second) == {"for": "a", "back_to_mhz": home[second]}
        assert centre(r, first) == round(home[first] * 1e6) and covering(r, first) is None
        assert waiting(r) == []
        wait_for(lambda: heard(r, "hill") == "HILL", 20)
    finally:
        r.close()


def test_with_no_other_free_receiver_the_stations_wait_and_say_why_until_their_receiver_is_back(
    a: DongleA, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            assert covered_by(r, a) == "b"
            moved = move(r, "b", 145.0)
            assert moved["waiting"] == ["valley", "hill"], moved
            wait_for(lambda: r.app.running() == set(), 20)
            assert waiting(r) == moved["waiting"]  # the answer said what then happened
            for sid in ("valley", "hill"):
                v = view(r, sid)
                assert v["waiting"] == "unplugged" and v["waiting_on"] == "a"
                assert v["waiting_why"] == MOVED_OFF
            r.app.keeper.reconcile()  # whatever reconciles next: B isn't sent back
            time.sleep(2.0)  # a couple of the keeper's calm looks at A
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert len(taken_over(caplog)) == 1  # only when A first went
            assert waiting(r) == ["valley", "hill"]
        a.back()
        wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
        assert "b" not in r.app.keeper.moved_off and centre(r, "b") == 145_000_000
        # Free again as any receiver: A out once more, and B is sent to cover.
        a.out()
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        assert covering(r, "b") == {"for": "a", "back_to_mhz": 145.0}
    finally:
        r.close()


@pytest.mark.parametrize("how", ["move", "undo", "hand tuner", "scan"])
def test_the_persons_next_move_or_use_of_the_receiver_lifts_it(
    a: DongleA, tmp_path: Path, request: pytest.FixtureRequest, how: str
) -> None:
    if how == "scan":
        request.getfixturevalue("power")  # the stand-in rtl_power: the scan runs until cancelled
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert covered_by(r, a) == "b"
        there = centre(r, "b")
        assert move(r, "b", 145.0)["waiting"] == ["valley", "hill"]
        assert "b" in r.app.keeper.moved_off
        if how == "move":
            assert move(r, "b", 146.0)["waiting"] == []
        elif how == "undo":
            back = undo(r, "b")  # back where it covered: it hears them there
            assert round(back["receiver"]["center_mhz"] * 1e6) == there and back["waiting"] == []
        elif how == "hand tuner":
            status, st = r.call("POST", "/api/manage/live/b", {"mhz": 98.3, "from": "listen"})
            assert status == 200 and st["open"], st
            assert "b" not in r.app.keeper.moved_off
            assert r.call("DELETE", "/api/manage/live/b")[0] == 200
        else:
            r.app.radio.start_scan({"device": "b", "start_mhz": 97.0, "stop_mhz": 99.0})
            assert "b" not in r.app.keeper.moved_off
            r.app.radio.cancel_scan()
            r.app.radio.wait_scan(10)
        assert "b" not in r.app.keeper.moved_off
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        if how == "undo":
            assert covering(r, "b") is None and centre(r, "b") == there
        else:  # free as any receiver: sent to cover them again
            back_to = 146.0 if how == "move" else 145.0
            assert covering(r, "b") == {"for": "a", "back_to_mhz": back_to}
        assert waiting(r) == []
    finally:
        r.app.radio.cancel_scan()
        r.close()
