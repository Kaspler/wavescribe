# SPDX-License-Identifier: Apache-2.0
"""The ear (radio/ear.py) on the stand-in rtl_sdr: one at a time, a new one replacing the one
playing on the same audio; a kept station's own audio where one is on the frequency; a class
that needs confirming asked for once; a receiver borrowed where none holds it (more in
test_radio_ear_loan.py); and it stops and says why when its receiver moves away, is unplugged
or is taken, or listening pauses. What it plays is this machine's: the status says it here and
nowhere else."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.ear import URL, listen, now, play, riding, sound
from tests.support.fakes.clock import FakeClock
from tests.support.radio import (  # noqa: F401 (sky: a fixture)
    SKY,
    A,
    B,
    power,
    radio_app,
    sky,
    stations,
)
from tests.support.receivers import plug  # noqa: F401 (a fixture)
from tests.support.wait import passing, ticking, wait_for
from wavescribe.config import ConfigError, parse_stations
from wavescribe.radio import ear as ears
from wavescribe.radio import service, views
from wavescribe.radio.bandplan import apply_policies
from wavescribe.sources import sdr

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper


def refused(r: Running, **body: object) -> dict:
    status, got = r.call("POST", URL, body)
    assert status == 409, got  # Wavescribe's own refusal, as /api/v1 answers one
    return got


def test_a_second_ear_replaces_the_first_on_the_same_audio(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        assert now(r) is None
        first = play(r, mhz=92.9)
        assert {
            k: first[k]
            for k in ("mhz", "mode", "receiver", "kept", "privacy", "band", "retention", "stopped")
        } == {
            "mhz": 92.9,
            "mode": "wfm",
            "receiver": "a",
            "kept": None,
            "privacy": "broadcast",
            "band": "fm",
            "retention": "not kept until you add it",
            "stopped": None,
        }
        q = listen(r)
        assert all(sound(q))  # audio, never an end
        second = play(r, mhz=92.6)
        assert second["mhz"] == 92.6 and now(r)["mhz"] == 92.6
        [rx] = riding("SIM00001")  # one demodulator, now at the new frequency
        assert rx.tuning.freq_hz == 92_600_000
        assert all(sound(q))  # the page's player went on, unbroken
        wait_for(lambda: now(r)["signal_db"] is not None)

        assert r.call("DELETE", URL) == (200, {"ear": None})
        assert now(r) is None and riding("SIM00001") == []
        assert None in sound(q, 0.2)  # the page's audio ends
        assert r.app.running() == {"valley"}  # nothing else changed
    finally:
        r.close()


def test_a_kept_station_on_the_frequency_is_played_as_it_is(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        got = play(r, mhz=92.4, mode="nfm")  # another mode: its own demodulator
        assert got["kept"] is None and len(riding("SIM00001")) == 1
        got = play(r, mhz=92.4)
        assert got["kept"] == "valley" and got["receiver"] == "a"
        assert r.app.ear.on() == ears.EarOn("a", "broadcast", False)  # riding, not lent
        assert got["retention"] == "your station Valley"
        # For a caller given only another kind, Valley, broadcast radio, is no name.
        told = r.app.ear.view(kinds=frozenset({"amateur"}))
        assert told is not None and told["retention"] == "a station of yours"
        assert riding("SIM00001") == []  # nothing more demodulated
        q = listen(r)
        assert all(sound(q))

        r.app.stop_station("valley")  # no longer kept: the ear goes on from the receiver
        # The ear switched before the station stopped (Hub.stop_station); the station itself
        # is running until its source has ended, which takes longer on a busy machine.
        ear = now(r)
        assert ear["kept"] is None and ear["receiver"] == "a"
        wait_for(lambda: r.app.running() == set())
        ear = now(r)
        assert ear["kept"] is None and ear["receiver"] == "a" and ear["stopped"] is None
        assert ear["retention"] == "not kept until you add it"
        assert len(riding("SIM00001")) == 1 and sdr.find_device("SIM00001").in_use
        assert all(sound(q))
    finally:
        r.close()


def test_a_class_that_needs_confirming_is_asked_for_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(views, "VIEW_IDLE_S", 1.0)
    coast = {**B, "center_mhz": 156.0}  # a marine window: utility radio
    r = radio_app(tmp_path, stations(devices=(A, coast)), [])
    try:
        assert r.app.views.look(r.app.config.devices[1])["viewing"]  # B opens while looked at
        err = refused(r, mhz=156.8)
        assert err["code"] == "acknowledge" and err["privacy"] == "utility", err
        assert "Confirm" in err["error"] and riding("SIM00002") == []
        got = play(r, mhz=156.8, acknowledge=True)
        assert (got["receiver"], got["mode"], got["privacy"]) == ("b", "nfm", "utility")
        assert play(r, mhz=156.3)["mhz"] == 156.3  # confirmed for the run
        # The look ends; the ear keeps the receiver on while it plays.
        wait_for(lambda: r.app.views.viewed() == set(), 8)
        time.sleep(0.5)
        assert sdr.find_device("SIM00002").in_use and now(r)["stopped"] is None
        r.call("DELETE", URL)
        wait_for(lambda: not sdr.find_device("SIM00002").in_use)  # an idle receiver is off
    finally:
        r.close()


def test_hear_acknowledge_confirms_the_kind_as_the_command_then_plays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run
    from wavescribe.control import load_key
    from wavescribe.radio import confirmations

    coast = {**B, "center_mhz": 156.0}  # a marine window: utility radio
    r = radio_app(tmp_path, stations(devices=(A, coast)), [])
    h = tmp_path / "h"
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            r.server.control_key = load_key(h / "data", create=True)  # run in its home
            code, _, err = run(capsys, h, "radio", "hear", "156.8")
            assert code == 1 and "Pass --acknowledge to confirm it." in err
            assert "utility" not in confirmations.CONFIRMED
            code, out, _ = run(capsys, h, "radio", "hear", "156.8", "--acknowledge")
            assert code == 0 and out.startswith("Hear it plays 156.8 MHz on receiver B"), out
            assert confirmations.CONFIRMED["utility"]["listen"].by == "cli"
            r.call("DELETE", URL)
    finally:
        r.close()


def test_the_log_says_where_the_ear_listens_only_where_that_radio_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="wavescribe")
    monkeypatch.setattr(views, "VIEW_IDLE_S", 1.0)
    walkies = {**B, "center_mhz": 445.75}  # a window on PMR446: private radio
    r = radio_app(tmp_path, stations(devices=(A, walkies)), [])
    try:
        assert r.app.views.look(r.app.config.devices[1])["viewing"]
        assert play(r, mhz=446.00625, acknowledge=True)["privacy"] == "private"
        # A frequency no band plan lists counts as private radio: it says only that.
        assert play(r, mhz=445.3)["privacy"] == "private"
        apply_policies({"private": {"text_days": 1}})  # kept a day: its log may say where
        assert play(r, mhz=446.09375)["privacy"] == "private"
    finally:
        apply_policies()
        r.close()
    on = [rec.fields for rec in caplog.records if rec.getMessage() == "ear_on"]
    assert [(f["privacy"], f["listed"], f.get("band", "-"), f.get("mhz")) for f in on] == [
        ("private", True, "-", None),
        ("private", False, None, None),
        ("private", True, "pmr446", 446.09375),
    ]


def test_no_receiver_holding_it_borrows_the_one_that_loses_least(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        # A writes Valley: asked for, it says so rather than going.
        err = refused(r, mhz=98.3, receiver="a")
        assert err["code"] == "would_stop" and err["stations"] == ["Valley"]
        assert refused(r, mhz=98.3, receiver="zz")["nearest"] is None
        # B writes nothing: it goes, off the window's centre, its saved centre untouched.
        got = play(r, mhz=98.3)
        assert got["receiver"] == "b" and got["loan"]["center_mhz"] == 98.0
        assert [d.center_hz for d in r.app.config.devices] == [92_000_000, 145_000_000]
        r.call("DELETE", URL)
        wait_for(lambda: sdr.find_device("SIM00002") is None)
        for bad, said in (
            ({"mhz": "soon"}, (400, "bad_request")),  # what the API's description turns down
            ({"mhz": 0.3}, (409, "not_reached")),  # long wave: no receiver reaches it
            ({"mhz": 92.9, "mode": "usb"}, (409, "bad_mode")),
        ):
            status, got = r.call("POST", URL, bad)
            assert (status, got["code"]) == said, (bad, got)
    finally:
        r.close()


def test_the_ear_stops_when_its_receiver_moves_away(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        play(r, mhz=92.9)
        q = listen(r)
        assert all(sound(q, 0.2))
        wait_for(lambda: now(r)["signal_db"] is not None)
        time.sleep(1.0)
        before = now(r)["signal_db"]
        # A move that still holds it: it goes on, heard from the new place.
        status, _ = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 92.2})
        assert status == 200
        wait_for(lambda: sdr.find_device("SIM00001").config.center_hz == 92_200_000)
        # Its level is measured afresh from the new place: the old one, none while the channel
        # starts again there, then the new one. Waited for, however long that takes under load.
        seen, deadline, settled = [], time.monotonic() + 15, time.monotonic() + 3
        while time.monotonic() < deadline:
            seen.append(now(r)["signal_db"])
            if seen[-1] is not None and (None in seen or time.monotonic() > settled):
                break
            time.sleep(0.1)
        assert now(r)["stopped"] is None and all(sound(q, 0.2))
        assert abs(now(r)["signal_db"] - before) < 6, (before, now(r)["signal_db"])
        # One that doesn't: it stops and says so.
        status, _ = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200
        wait_for(lambda: now(r)["stopped"] == "moved")
        ear = now(r)
        assert ear["receiver"] == "a" and ear["mhz"] == 92.9 and ear["signal_db"] is None
        assert riding("SIM00001") == [] and None in sound(q, 0.2)
    finally:
        r.close()


def test_the_ear_stops_when_its_receiver_is_unplugged(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    unplug = request.getfixturevalue("plug")  # from test_radio_dropouts
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        play(r, mhz=92.9)
        unplug("SIM00001", "missing")
        wait_for(lambda: now(r)["stopped"] == "unplugged", 20)
        assert riding("SIM00001") == []
        # Not opened again for an ear while it is away: nothing can hear 92.9 now.
        assert refused(r, mhz=92.9)["code"] == "no_receiver"
    finally:
        r.close()


@pytest.mark.usefixtures("power")  # the stand-in rtl_power, from test_radio_claims
def test_a_scan_takes_the_receiver_and_a_pause_stops_the_ear(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        play(r, mhz=92.9)
        r.app.radio.start_scan({"device": "a", "start_mhz": 97.0, "stop_mhz": 99.0, "pause": True})
        assert now(r)["stopped"] == "replaced" and riding("SIM00001") == []
        assert refused(r, mhz=92.9)["code"] == "looking"  # a scan's receiver: asked first
        r.app.radio.cancel_scan()
        r.app.radio.wait_scan(10)
        wait_for(lambda: r.app.running() == {"valley"})

        play(r, mhz=92.9)
        r.app.pause()
        assert now(r) is None and riding("SIM00001") == []
        assert refused(r, mhz=92.9)["code"] == "paused"
        r.app.resume()
    finally:
        r.app.radio.cancel_scan()
        r.close()


def test_what_plays_is_this_machines_only(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        hub = r.app.hub
        assert hub.status()["ear"] is None
        assert r.call("GET", "/audio/ear.pcm")[0] == 409  # nothing plays
        play(r, mhz=92.9)
        status = hub.status()
        assert status["ear"]["mhz"] == 92.9
        lan = hub.for_lan("status", status)
        assert "ear" not in lan and "ear" not in lan["listeners"]
        conn = http.client.HTTPConnection(*r.server.server_address, timeout=15)
        conn.request("GET", "/audio/ear.pcm")
        resp = conn.getresponse()
        assert resp.status == 200 and len(resp.read(16000)) == 16000
        conn.close()
    finally:
        r.close()


def test_a_stream_with_nothing_to_play_says_why_in_one_sentence(tmp_path: Path) -> None:
    """The page's player says a refusal as it is and doesn't ask again: so it names the
    station and why it has no sound, a kept one that waits with the reason it waits."""
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        assert r.call("GET", "/audio/ear.pcm") == (
            409,
            b"Nothing plays by hand just now: press Hear it to hear a frequency.",
        )
        assert r.call("GET", "/audio/hill.pcm") == (409, b"Hill isn't on: start it to hear it.")
        why = r.app.keeper.words(r.app.keeper.assignment())["river"]
        status, said = r.call("GET", "/audio/river.pcm")
        assert status == 409 and said.decode() == f"River isn't playing: it waits. {why}"
    finally:
        r.close()


def test_no_station_may_take_the_players_id(tmp_path: Path) -> None:
    raw = stations({"id": "ear", "name": "Ear", "fm_mhz": 92.6, "device": "any"})
    with pytest.raises(ConfigError, match="page player"):
        parse_stations(raw, tmp_path / "stations.toml")
    r = radio_app(tmp_path, stations(), [])
    try:
        assert r.app._free_id("ear") == "ear-2"
    finally:
        r.close()


def test_a_free_receiver_whose_window_holds_it_is_opened_for_the_ear_and_let_go_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    talking = {"kind": "nfm", "mhz": 145.5, "tone_hz": 1000, "level": 0.05}
    monkeypatch.setenv(
        "FAKE_RTL_WORLD", json.dumps({"transmitters": [*SKY["transmitters"], talking]})
    )
    ham = {"id": "ham", "name": "Ham", "mhz": 145.5, "mode": "nfm", "device": "b"}
    r = radio_app(tmp_path, stations(ham, devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        assert not in_use("SIM00002")
        got = play(r, mhz=145.5)
        assert (got["receiver"], got["mode"], got["privacy"]) == ("b", "nfm", "amateur")
        assert in_use("SIM00002") and len(riding("SIM00002")) == 1
        assert sdr.find_device("SIM00002").config.center_hz == 145_000_000  # where it was saved
        assert all(sound(listen(r)))
        r.call("DELETE", URL)
        wait_for(lambda: not in_use("SIM00002"))  # let go with the ear

        play(r, mhz=145.5)
        r.app.start_station("ham")  # something else starts there meanwhile: it goes on
        wait_for(lambda: r.app.running() == {"valley", "ham"})
        r.call("DELETE", URL)
        time.sleep(0.5)
        assert in_use("SIM00002") and r.app.running() == {"valley", "ham"}
        r.app.stop_station("ham")
        wait_for(lambda: not in_use("SIM00002"))

        # None is opened that another program holds: A, which writes Valley, is asked about.
        held = {"SIM00002": {"program": "another program"}}
        monkeypatch.setattr(service.holders, "held_elsewhere", lambda: held)
        r.app.radio._held = None  # read afresh, not from the last few seconds
        assert refused(r, mhz=145.5)["code"] == "would_stop" and not in_use("SIM00002")
    finally:
        r.close()


def test_an_ear_nobody_listens_to_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On the app's clock, moved by the test."""
    monkeypatch.setattr(ears, "UNHEARD_S", 2.0)
    clock = FakeClock(now=time.time())
    r = radio_app(tmp_path, stations(), ["valley"], clock)
    try:
        wait_for(ticking(clock, lambda: r.app.running() == {"valley"}))
        play(r, mhz=92.9)  # and no page listens
        wait_for(ticking(clock, lambda: now(r)["stopped"] == "unheard"))
        assert riding("SIM00001") == []
        play(r, mhz=92.9)
        q = listen(r)
        passing(clock, 2.5)
        assert now(r)["stopped"] is None  # heard: it plays on
        r.app.hub.tap(ears.EAR_ID).remove_listener(q)  # the page closes
        wait_for(ticking(clock, lambda: now(r)["stopped"] == "unheard"))
        assert riding("SIM00001") == [] and r.app.running() == {"valley"}
        # A new ear has as long again for the page to start listening.
        play(r, mhz=92.9)
        passing(clock, 1.8)
        play(r, mhz=92.6)
        passing(clock, 1.2)
        assert now(r)["stopped"] is None
    finally:
        r.close()


def in_use(serial: str) -> bool:
    dev = sdr.find_device(serial)
    return dev is not None and dev.in_use


def test_one_ear_however_many_requests_ask_for_it_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        r.app._ear = None
        made, real = [], ears.Ear.__init__

        def init(self: ears.Ear, app: object) -> None:
            time.sleep(0.05)  # so that asking together really is together
            made.append(self)
            real(self, app)  # type: ignore[arg-type]

        monkeypatch.setattr(ears.Ear, "__init__", init)
        together, got = threading.Barrier(6), []

        def ask() -> None:
            together.wait()
            got.append(r.app.ear)

        asking = [threading.Thread(target=ask) for _ in range(6)]
        for t in asking:
            t.start()
        for t in asking:
            t.join()
        assert len(made) == 1 and all(x is made[0] for x in got)
    finally:
        r.close()
