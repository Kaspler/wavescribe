# SPDX-License-Identifier: Apache-2.0
"""Hear it borrows a receiver (radio/ear.py), on the stand-in rtl_sdr: where none holds the
frequency, one that can tune there opens at a centre of its own, its saved centre untouched; one
that writes nothing goes at once, one that would stop something only when asked to take it (or
always, if the person chose so), else it says what would stop. What a loan paused starts again
on every way the ear ends; a look around is never taken unasked; Keep makes the loan a move."""

from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.ear import keeping_sound, kept_by_the_ear, listen, sound, station_keeps
from tests.support.radio import (  # noqa: F401 (fixtures)
    A,
    B,
    power,
    radio_app,
    sky,
    stations,
)
from tests.support.receivers import plug  # noqa: F401 (a fixture)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import ear as ears
from wavescribe.radio.service import RadioError
from wavescribe.sources import sdr

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper

URL = "/api/v1/radio/ear"
RIVER = 98.3  # on the air, in neither receiver's window where it is saved


def play(r: Running, **body: object) -> dict:
    status, got = r.call("POST", URL, body)
    assert status == 200, got
    return got["ear"]


def refused(r: Running, status: int = 409, **body: object) -> dict:
    got_status, got = r.call("POST", URL, body)
    assert got_status == status, got
    return got


def now(r: Running) -> dict | None:
    return r.call("GET", URL)[1]["ear"]


def centre(serial: str) -> int | None:
    dev = sdr.find_device(serial)
    return dev.config.center_hz if dev is not None else None


def lent_a(r: Running) -> dict:
    """Receiver A, which runs Valley, taken to River: Valley paused while the ear plays."""
    wait_for(lambda: r.app.running() == {"valley"})
    ear = play(r, mhz=RIVER, take=True)
    assert ear["receiver"] == "a" and r.app.running() == set()
    assert ear["loan"] == {
        "receiver": "a",
        "was_mhz": 92.0,
        "center_mhz": 98.0,
        "paused": ["Valley"],
    }
    return ear


def test_a_receiver_that_writes_nothing_is_borrowed_at_once_and_goes_back(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        ear = play(r, mhz=RIVER)  # A writes Valley; B writes nothing: B goes
        assert ear["receiver"] == "b" and ear["stopped"] is None
        assert ear["loan"] == {"receiver": "b", "was_mhz": 145.0, "center_mhz": 98.0, "paused": []}
        assert centre("SIM00002") == 98_000_000  # where it went
        assert [d.center_hz for d in r.app.config.devices] == [92_000_000, 145_000_000]
        assert r.app.keeper.held_by("b") == "Hear it" and r.app.running() == {"valley"}
        # A person's Move waits for it; Keep is the way to make it stay.
        status, err = r.call("POST", "/api/v1/receivers/b/move", {"center_mhz": 98.0})
        assert (status, err["code"]) == (409, "held") and "Hear it" in err["error"]
        # Another frequency it can reach from there: it goes on there, no second loan.
        assert play(r, mhz=98.1)["loan"]["center_mhz"] == 98.0
        r.call("DELETE", URL)  # sent back
        wait_for(lambda: sdr.find_device("SIM00002") is None)  # dropped: it opens where saved
        assert r.app.keeper.held_by("b") is None and r.app.running() == {"valley"}
    finally:
        r.close()


def test_hear_it_keeps_nothing_of_a_broadcast_it_plays(tmp_path: Path) -> None:
    """Broadcast radio's words and sound are kept by default; what Hear it plays is not."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        keeping_sound(r)
        before = kept_by_the_ear(r)
        q = listen(r)
        assert play(r, mhz=RIVER)["receiver"] == "b"
        assert all(sound(q, 1.0))  # it plays
        r.call("DELETE", URL)
        wait_for(lambda: sdr.find_device("SIM00002") is None)
        wait_for(lambda: station_keeps(r, "valley"), 30)  # where it would show
        assert kept_by_the_ear(r) == before
    finally:
        r.close()


def test_the_same_tune_asked_several_times_at_once_opens_the_borrowed_dongle_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One click sent several times (or several clicks): the first is heard, the others wait for
    it and are what plays. The borrowed receiver's dongle starts once, not once each."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        opened, real = [], sdr.shared_device

        def shared(cfg: object, *a: object, **k: object) -> object:
            opened.append(cfg)
            time.sleep(0.2)  # rtl_sdr takes a moment to start: the others arrive meanwhile
            return real(cfg, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(sdr, "shared_device", shared)
        together, got = threading.Barrier(4), []

        def ask() -> None:
            together.wait()
            got.append(play(r, mhz=RIVER))

        asking = [threading.Thread(target=ask) for _ in range(4)]
        for t in asking:
            t.start()
        for t in asking:
            t.join()
        assert len(got) == 4 and len(opened) == 1  # one loan, one start of B's dongle
        assert {(e["mhz"], e["receiver"], e["started"]) for e in got} == {
            (RIVER, "b", got[0]["started"])
        }
        [rx] = [
            c for c in sdr.find_device("SIM00002")._snapshot() if isinstance(c, ears.EarReceiver)
        ]
        assert play(r, mhz=RIVER)["started"] == got[0]["started"]  # asked again later: as it is
        assert [
            c for c in sdr.find_device("SIM00002")._snapshot() if isinstance(c, ears.EarReceiver)
        ] == [rx]
        assert len(opened) == 1
        # Another frequency, or the same another way, is heard afresh, as before.
        assert play(r, mhz=98.1)["started"] > got[0]["started"]
        assert play(r, mhz=98.1, mode="nfm")["mode"] == "nfm"
        r.call("DELETE", URL)
    finally:
        r.close()


def test_one_that_would_stop_something_asks_first_and_says_what(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        err = refused(r, mhz=RIVER)
        assert err["code"] == "would_stop" and err["receiver"] == "a"
        assert (err["stations"], err["watches"], err["alerts"]) == (["Valley"], [], True)
        assert err["center_mhz"] == 98.0
        assert err["error"] == (
            "Receiver A can hear 98.3 MHz, but going there stops Valley while you listen, and "
            "no alert can go off on them meanwhile. It starts again when you stop listening. "
            "Take the receiver, or listen to something it hears now."
        )
        assert r.app.running() == {"valley"} and now(r) is None  # nothing moved
        assert centre("SIM00001") == 92_000_000
        lent_a(r)  # with take
        r.call("DELETE", URL)
        wait_for(lambda: r.app.running() == {"valley"})  # back where it was, Valley again
        assert centre("SIM00001") == 92_000_000 and r.app.keeper.held_by("a") is None
    finally:
        r.close()


def test_the_remembered_choice_takes_it_without_asking(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        assert r.call("GET", f"{URL}/take")[1] == {"take": "ask"}
        status, err = r.call("POST", f"{URL}/take", {"take": "sometimes"})
        assert (status, err["code"]) == (400, "bad_request")
        assert r.call("POST", f"{URL}/take", {"take": "always"})[1] == {"take": "always"}
        assert r.app.settings.get("radio")["ear"]["take"] == "always"
        wait_for(lambda: r.app.running() == {"valley"})
        assert play(r, mhz=RIVER)["loan"]["paused"] == ["Valley"]
        r.call("DELETE", URL)
        wait_for(lambda: r.app.running() == {"valley"})
    finally:
        r.close()


def test_its_kind_is_confirmed_before_anything_moves(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        err = refused(r, mhz=446.00625, take=True)  # walkie-talkies: private radio asks first
        assert err["code"] == "acknowledge" and "would_stop" not in err  # taken: no question
        assert r.app.running() == {"valley"} and now(r) is None
        assert centre("SIM00001") == 92_000_000
        # Both due: one refusal, the kind's question, carrying what taking A would stop.
        err = refused(r, mhz=446.00625)
        assert err["code"] == "acknowledge" and err["would_stop"]["stations"] == ["Valley"]
        assert err["would_stop"]["receiver"] == "a" and err["would_stop"]["code"] == "would_stop"
        assert refused(r, mhz=1700.0)["code"] == "acknowledge"  # unlisted: it asks first too
        assert r.app.running() == {"valley"} and now(r) is None
    finally:
        r.close()


@pytest.mark.parametrize("way", ["stop", "replaced", "unheard", "paused"])
def test_what_a_loan_paused_starts_again_however_the_ear_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    monkeypatch.setattr(ears, "UNHEARD_S", 2.0)
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        ear = play(r, mhz=RIVER, receiver="a", take=True)
        assert ear["loan"]["paused"] == ["Valley"] and r.app.running() == set()
        if way == "stop":
            r.call("DELETE", URL)
        elif way == "replaced":  # another listen, on B where it is saved
            assert play(r, mhz=145.5)["receiver"] == "b"
        elif way == "unheard":  # the page is gone: nobody listens
            wait_for(lambda: now(r)["stopped"] == "unheard", 10)
        else:  # listening paused: what the loan paused waits for resume
            r.app.pause()
            time.sleep(1.0)
            assert r.app.running() == set()
            r.app.resume()
        wait_for(lambda: r.app.running() == {"valley"}, 15)
        assert centre("SIM00001") == 92_000_000 and r.app.keeper.held_by("a") is None
    finally:
        r.close()


def test_a_lent_receiver_unplugged_gives_back_what_it_paused(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    unplug = request.getfixturevalue("plug")  # from test_radio_dropouts
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lent_a(r)
        unplug("SIM00001", "missing")
        wait_for(lambda: now(r)["stopped"] == "unplugged", 20)
        assert r.app.keeper.held_by("a") is None and "valley" in r.app.keeper.on
        unplug("SIM00001", "")  # back: Valley runs again where it was
        wait_for(lambda: r.app.running() == {"valley"}, 30)
        assert centre("SIM00001") == 92_000_000
    finally:
        r.close()


def test_serve_ending_while_lent_leaves_its_stations_kept_for_the_next_start(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        remembered = r.app.settings.get("run")
        lent_a(r)
    finally:
        r.close()
    # Paused, not stopped: still kept, and what the next start runs is as it was.
    assert "valley" in r.app.keeper.on and r.app.settings.get("run") == remembered
    assert sdr.find_device("SIM00001") is None


@pytest.mark.usefixtures("power")  # the stand-in rtl_power, from test_radio_claims
def test_a_receiver_looking_around_or_scanning_is_taken_only_when_asked(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        r.app.radio.start_scan({"device": "a", "start_mhz": 97.0, "stop_mhz": 99.0, "pause": True})
        err = refused(r, mhz=RIVER)
        assert err["code"] == "looking" and err["receiver"] == "a" and "left_s" in err
        ear = play(r, mhz=RIVER, stop_look=True, take=True)
        assert ear["receiver"] == "a" and ear["loan"]["center_mhz"] == 98.0
        assert r.app.radio.scan_status()["phase"] in ("done", "error")
        r.call("DELETE", URL)
        wait_for(lambda: r.app.running() == {"valley"})
    finally:
        r.app.radio.cancel_scan()
        r.close()


def test_keep_makes_the_loan_a_move_and_says_once_what_stops(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        status, err = r.call("POST", f"{URL}/keep", {})
        assert (status, err["code"]) == (409, "no_loan")
        lent_a(r)
        status, kept = r.call("POST", f"{URL}/keep", {})
        assert status == 200, kept
        assert kept["stopped"] == ["Valley"] and kept["moved"]["receiver"]["center_mhz"] == 98.0
        assert kept["words"] == (
            "Receiver A stays at 98 MHz. Valley stops until a receiver hears it again."
        )
        assert kept["ear"]["loan"] is None and kept["ear"]["stopped"] is None
        assert r.app.config.devices[0].center_hz == 98_000_000  # saved there now
        assert r.app.keeper.held_by("a") is None and "valley" in r.app.keeper.on
        r.call("DELETE", URL)
        time.sleep(0.5)
        assert centre("SIM00001") in (None, 98_000_000) and r.app.running() == set()
    finally:
        r.close()


def test_an_agent_is_held_to_the_same_rules(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        control, admin = token(r, "control"), token(r, "admin")
        status, err, _ = call(r, "POST", "/radio/ear", control, {"mhz": RIVER})
        assert (status, err["code"], err["stations"]) == (409, "would_stop", ["Valley"])
        assert call(r, "POST", "/radio/ear/take", control, {"take": "always"})[0] == 403
        assert call(r, "POST", "/radio/ear/take", admin, {"take": "always"})[0] == 200
        assert call(r, "GET", "/radio/ear/take", control)[1] == {"take": "always"}
        status, got, _ = call(r, "POST", "/radio/ear", control, {"mhz": RIVER})
        assert status == 200 and got["ear"]["loan"]["paused"] == ["Valley"]
        call(r, "DELETE", "/radio/ear", control)
        wait_for(lambda: r.app.running() == {"valley"})
    finally:
        r.close()


def test_the_command_line_hears_by_the_same_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from wavescribe.agent import home_cli
    from wavescribe.agent.client import Refused
    from wavescribe.radio import cli as radio_cli

    r = radio_app(tmp_path, stations(), ["valley"])

    def ask(client, method, path, body=None):
        status, got = r.call(method, path, body)
        if status >= 400:
            raise Refused(status, got.get("error", ""), got.get("code"))
        return got

    monkeypatch.setattr(home_cli, "ask", ask)
    monkeypatch.setattr(home_cli, "server", lambda: None)
    hear = argparse.Namespace(
        mhz=RIVER,
        take=False,
        stop_look=False,
        acknowledge=False,
        receiver=None,
        mode=None,
        squelch=None,
        keep=False,
        stop=False,
        json=False,
    )
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        assert radio_cli.cmd_hear(hear) == 1
        err = capsys.readouterr().err
        assert "going there stops Valley" in err and "--take" in err
        assert radio_cli.cmd_hear(argparse.Namespace(**{**vars(hear), "take": True})) == 0
        out = capsys.readouterr().out
        assert "Receiver A is lent to it at 98 MHz and goes back to 92 MHz" in out
        assert "paused meanwhile: Valley." in out
        assert radio_cli.cmd_hear(argparse.Namespace(**{**vars(hear), "stop": True})) == 0
        wait_for(lambda: r.app.running() == {"valley"})
        assert radio_cli.cmd_take(argparse.Namespace(choice=None)) == 0
        assert "asks before it takes a receiver" in capsys.readouterr().out
    finally:
        r.close()


def test_a_station_of_a_kind_not_given_is_named_a_station_and_listed_nowhere(
    tmp_path: Path,
) -> None:
    """For a caller given only other kinds of radio, what borrowing a receiver would stop,
    what a loan paused, what keeping it stops, what runs on a receiver and what a scan would
    pause name no station of the kinds it isn't given: "a station" in a sentence, once, and
    nothing in a list."""
    r = radio_app(tmp_path, stations(), ["valley"])
    only = frozenset({"amateur"})  # Valley is broadcast radio
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        row = next(x for x in r.app.radio.receivers(kinds=only) if x["id"] == "a")
        assert (row["busy"], row["stations"]) == (["a station"], [])
        assert r.app.live.state("a", kinds=only)["holders"] == ["a station"]
        with pytest.raises(RadioError) as scan:
            r.app.radio.start_scan({"device": "a", "start_mhz": 88, "stop_mhz": 90}, kinds=only)
        assert (scan.value.code, scan.value.extra["holders"]) == ("busy", ["a station"])
        assert str(scan.value) == (
            "Receiver A is running a station. Pause it for the scan, or scan with another receiver."
        )
        with pytest.raises(RadioError) as asked:
            r.app.ear.play({"mhz": RIVER}, kinds=only)
        e = asked.value
        assert (e.code, e.extra["stations"], e.extra["watches"]) == ("would_stop", [], [])
        assert str(e) == (
            "Receiver A can hear 98.3 MHz, but going there stops a station while you listen, "
            "and no alert can go off on them meanwhile. It starts again when you stop "
            "listening. Take the receiver, or listen to something it hears now."
        )
        assert r.app.ear.play({"mhz": RIVER, "take": True}, kinds=only)["loan"]["paused"] == []
        assert r.app.ear.view()["loan"]["paused"] == ["Valley"]  # every kind: as ever
        kept = r.app.ear.keep(kinds=only)
        assert kept["stopped"] == []
        assert kept["words"] == (
            "Receiver A stays where it went. A station stops until a receiver hears it again."
        )
    finally:
        r.close()
