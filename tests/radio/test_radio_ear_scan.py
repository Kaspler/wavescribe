# SPDX-License-Identifier: Apache-2.0
"""Hear whoever talks (``/api/v1/radio/ear/scan``, radio/ear.py): the ear takes the hand tuner's
scan over a list of channels in one receiver's window as it is, and plays whichever one
someone talks on, on a made-up sky with two walkie-talkies taking turns. Channels outside the
window are left out and counted; none inside is refused, naming the window; each class is
confirmed once; a channel can be skipped; the scan ends whenever the ear does; and a look
around and the scan never take each other's receiver."""

from __future__ import annotations

import json
import threading
import time
import types
from pathlib import Path
from typing import cast

import pytest

from tests.support.app import Running
from tests.support.ear import (
    keeping_sound,
    kept_by_the_ear,
    listen,
    now,
    play,
    riding,
    sound,
    station_keeps,
)
from tests.support.radio import (  # noqa: F401 (fixtures)
    SKY,
    A,
    power,
    radio_app,
    sky,
    stations,
)
from tests.support.receivers import plug, unplug, usb  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import ear as ears
from wavescribe.radio import live, offers
from wavescribe.sources import sdr

URL = "/api/v1/radio/ear/scan"  # as the page asks it
EAR = "/api/v1/radio/ear/scan"  # ending it and skipping a channel
C = {"id": "c", "serial": "SIM00003", "center_mhz": 446.0, "gain_db": 20}  # walkie-talkies
ONE, TWO = 446.05625, 446.14375  # two channels in C's window, off its centre
DAB, DAB_TOO = 225.648, 227.36  # two DAB blocks in band III: digital radio
# They take turns, from each start of the stand-in: TWO talks 1.0 to 2.0 s into every 4.1 s,
# ONE 3.1 to 4.1 s, each followed by a second of quiet.
TALKERS = [
    {"kind": "nfm", "mhz": ONE, "tone_hz": 1000, "period_s": 4.096, "on_s": 1.024},
    {
        "kind": "nfm",
        "mhz": TWO,
        "tone_hz": 1500,
        "period_s": 4.096,
        "on_s": 1.024,
        "start_s": 2.048,
    },
]


@pytest.fixture
def talkers(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The made-up sky, with the two walkie-talkies, at a dongle's pace: the ear's scanner
    hears their turns as they come, and holds and lets go by the time between them."""
    request.getfixturevalue("sky")  # the stand-in rtl_sdr, from test_radio_keeper
    world = {"transmitters": [*SKY["transmitters"], *TALKERS]}
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(world))
    monkeypatch.setenv("FAKE_RTL_PACE", "1")


pytestmark = pytest.mark.usefixtures("talkers")


def scan(r: Running, **body: object) -> dict:
    """``acknowledge``: the person's tick, given as the page gives it, by the kind's own call
    for the kind the refusal names (one at a time, for a list of more than one kind)."""
    tick = body.pop("acknowledge", False)
    status, got = r.call("POST", URL, body)
    while tick and status == 409 and got.get("code") == "acknowledge":
        kind = got["privacy"]
        assert r.call("POST", f"/api/v1/radio/confirmations/{kind}/listen", {})[0] == 200
        status, got = r.call("POST", URL, body)
    assert status == 200, got
    return got["ear"]


def refused(r: Running, status: int = 409, **body: object) -> dict:
    """Refused as /api/v1 refuses: what the ear turns down is 409 with its code; a body its
    description turns down, 400."""
    tick = body.pop("acknowledge", False)
    got = r.call("POST", URL, body)
    while tick and got[0] == 409 and got[1].get("code") == "acknowledge":
        kind = got[1]["privacy"]
        assert r.call("POST", f"/api/v1/radio/confirmations/{kind}/listen", {})[0] == 200
        got = r.call("POST", URL, body)
    assert got[0] == status, got
    return got[1]


def in_use(serial: str) -> bool:
    dev = sdr.find_device(serial)
    return dev is not None and dev.in_use


def walkies(tmp_path: Path) -> Running:
    """Receiver A writing Valley, and C free where walkie-talkies talk."""
    r = radio_app(tmp_path, stations(devices=(A, C)), ["valley"])
    wait_for(lambda: r.app.running() == {"valley"})
    return r


def test_it_goes_where_someone_talks_lets_go_after_the_hold_and_skips_what_it_is_told(
    tmp_path: Path,
) -> None:
    r = walkies(tmp_path)
    try:
        assert not in_use("SIM00003")
        got = scan(r, freqs_mhz=[TWO, ONE], hold_s=0.5, acknowledge=True)
        assert (got["receiver"], got["mode"], got["privacy"], got["band"]) == (
            "c",
            "nfm",
            "private",
            "pmr446",
        )
        assert got["scan"]["freqs_mhz"] == [ONE, TWO] and got["skipped"] == 0
        assert got["scan"]["hold_s"] == 0.5 and got["stopped"] is None
        # C was free: opened for it where it is saved, never moved; A untouched.
        assert in_use("SIM00003") and sdr.find_device("SIM00003").config.center_hz == 446_000_000
        assert [d.center_hz for d in r.app.config.devices] == [92_000_000, 446_000_000]
        q = listen(r)
        # Each talker in turn: the ear's demodulator goes there and says so (mhz), and lets
        # go once the channel has been quiet for hold_s; it never ends moving between them.
        on, let_go = set(), []

        def both() -> bool:
            e = now(r)
            held = e["scan"]["holding_mhz"]
            if held is not None and e["mhz"] == held:
                on.add(held)
            elif held is None and on:
                let_go.append(e["mhz"])
            return on == {ONE, TWO} and bool(let_go)

        wait_for(both, 20)
        e = now(r)
        assert e["stopped"] is None and r.app.running() == {"valley"}
        assert e["scan"]["hits"][f"{ONE:.5f}"] >= 1 and e["scan"]["hits"][f"{TWO:.5f}"] >= 1
        assert all(sound(q, 0.2))  # its audio goes on

        # Skipped while the ear is on it: it goes to the other channel, and never back.
        was = now(r)["mhz"]
        other = TWO if was == ONE else ONE
        status, got = r.call("POST", f"{EAR}/lockout", {"mhz": was})
        assert status == 200 and got["ear"]["scan"]["locked_out_mhz"] == [was]
        assert got["ear"]["mhz"] == other and got["ear"]["scan"]["holding_mhz"] != was
        seen, until = set(), time.monotonic() + 5  # more than one turn of each
        while time.monotonic() < until:
            seen.add(now(r)["scan"]["holding_mhz"])
            time.sleep(0.1)
        assert was not in seen and other in seen
        status, got = r.call("POST", f"{EAR}/lockout", {"mhz": was, "on": False})
        assert status == 200 and got["ear"]["scan"]["locked_out_mhz"] == []

        # A new one replaces it: held for 30 s, it stays on the first that talks.
        scan(r, freqs_mhz=[ONE, TWO], hold_s=30)
        wait_for(lambda: now(r)["scan"]["holding_mhz"] is not None, 10)
        first = now(r)["scan"]["holding_mhz"]
        until = time.monotonic() + 4.5  # the other one talks meanwhile
        while time.monotonic() < until:
            assert now(r)["scan"]["holding_mhz"] == first
            time.sleep(0.1)
        assert len(riding("SIM00003")) == 1

        # Stop: the ear goes on where it is, with nothing scanned.
        status, got = r.call("DELETE", EAR)
        assert status == 200 and got["ear"]["scan"] is None and got["ear"]["skipped"] is None
        assert got["ear"]["mhz"] == first and got["ear"]["stopped"] is None
        [rx] = riding("SIM00003")
        assert rx.scan is None and rx.tuning.freq_hz == round(first * 1e6)
        assert all(sound(q, 0.2))
        status, err = r.call("POST", f"{EAR}/lockout", {"mhz": ONE})
        assert (status, err["code"]) == (409, "not_scanning")
    finally:
        r.close()


def test_hear_whoever_talks_keeps_nothing_even_where_its_kind_is_kept(tmp_path: Path) -> None:
    r = walkies(tmp_path)
    try:
        # Private radio's words and sound may be kept: what the ear plays still is not.
        admin = token(r, "admin")
        assert call(r, "POST", "/radio/confirmations/private/keep_more", admin, {})[0] == 200
        policy = {"text_days": 3, "audio": True}
        assert call(r, "POST", "/radio/policy/private", admin, policy)[0] == 200
        keeping_sound(r)
        before = kept_by_the_ear(r)
        q = listen(r)
        scan(r, freqs_mhz=[ONE, TWO], hold_s=0.5, acknowledge=True)
        wait_for(lambda: now(r)["scan"]["holding_mhz"] is not None, 20)  # someone talks
        assert all(sound(q, 0.5))
        r.call("DELETE", "/api/v1/radio/ear")
        wait_for(lambda: not in_use("SIM00003"))
        wait_for(lambda: station_keeps(r, "valley"), 30)  # where it would show
        assert kept_by_the_ear(r) == before
    finally:
        r.close()


def test_channels_outside_the_window_are_skipped_and_none_inside_is_refused(
    tmp_path: Path,
) -> None:
    r = walkies(tmp_path)
    try:
        # On C's centre (a spike there), and far from it: left out and counted.
        got = scan(r, freqs_mhz=[446.00625, ONE, TWO, 430.1], acknowledge=True)
        assert got["receiver"] == "c" and got["scan"]["freqs_mhz"] == [ONE, TWO]
        assert got["skipped"] == 2
        r.call("DELETE", "/api/v1/radio/ear")
        wait_for(lambda: not in_use("SIM00003"))

        err = refused(r, freqs_mhz=[430.1, 430.2], device="c")
        assert err["code"] == "band"
        assert err["error"] == (
            "None of those channels is in what receiver C hears now (444.800 to 447.200 MHz)."
        )
        assert err["nearest"] == {"id": "c", "center_mhz": 429.9}  # it could go there
        err = refused(r, freqs_mhz=[430.1])
        assert err["code"] == "band" and err["error"] == (
            "None of those channels is in what any receiver hears now (A 90.800 to 93.200, "
            "C 444.800 to 447.200 MHz)."
        )
        assert refused(r, freqs_mhz=[ONE], device="a")["code"] == "band"
        # Nothing was opened, moved or played.
        assert not in_use("SIM00003") and now(r) is None
        assert [d.center_hz for d in r.app.config.devices] == [92_000_000, 446_000_000]
        for bad, status, code in (
            ({"freqs_mhz": []}, 400, "bad_request"),  # what the API's description turns down
            ({"freqs_mhz": 446.1}, 400, "bad_request"),
            ({"freqs_mhz": ["soon"]}, 400, "bad_request"),
            ({"freqs_mhz": [ONE], "mode": "usb"}, 409, "bad_mode"),  # and what the ear does
            ({"freqs_mhz": [ONE], "channel_khz": 99}, 409, "bad_channel"),
            ({"freqs_mhz": [ONE], "device": "zz"}, 409, "no_receiver"),
        ):
            assert refused(r, status, **bad)["code"] == code, bad
    finally:
        r.close()


def test_digital_channels_are_skipped_and_counted_and_none_else_refused(
    tmp_path: Path,
) -> None:
    r = walkies(tmp_path)
    try:
        # Nobody is heard talking on digital radio: left out wherever it is, and counted.
        got = scan(r, freqs_mhz=[ONE, TWO, DAB, DAB_TOO], acknowledge=True)
        assert got["receiver"] == "c" and got["scan"]["freqs_mhz"] == [ONE, TWO]
        assert (got["skipped"], got["skipped_digital"]) == (0, 2)
        r.call("DELETE", "/api/v1/radio/ear")
        wait_for(lambda: not in_use("SIM00003"))
        # Only digital channels: nothing to listen on, said as the fact it is.
        err = refused(r, freqs_mhz=[DAB, DAB_TOO])
        assert (err["code"], err["kind"]) == ("fact", "digital"), err
        assert offers.DIGITAL_NOTE in err["error"]
        assert not in_use("SIM00003") and now(r) is None
    finally:
        r.close()


def test_broadcast_fm_rides_the_receiver_writing_a_station_without_moving_it(
    tmp_path: Path,
) -> None:
    r = walkies(tmp_path)
    try:
        got = scan(r, freqs_mhz=[92.4, 92.9, 98.3], mode="wfm")  # broadcast: nothing to confirm
        assert (got["receiver"], got["privacy"], got["skipped"]) == ("a", "broadcast", 1)
        wait_for(lambda: now(r)["scan"]["holding_mhz"] in (92.4, 92.9))
        assert now(r)["mhz"] == now(r)["scan"]["holding_mhz"]
        assert sdr.find_device("SIM00001").config.center_hz == 92_000_000
        assert r.app.running() == {"valley"} and not in_use("SIM00003")
    finally:
        r.close()


def test_each_kind_of_radio_is_confirmed_once(tmp_path: Path) -> None:
    r = walkies(tmp_path)
    try:
        err = refused(r, freqs_mhz=[ONE, TWO])
        assert err["code"] == "acknowledge" and err["privacy"] == "private", err
        assert "Confirm" in err["error"]
        assert not in_use("SIM00003") and now(r) is None  # nothing opened before it is
        assert scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)["receiver"] == "c"
        assert scan(r, freqs_mhz=[ONE])["scan"]["freqs_mhz"] == [ONE]  # confirmed for the run
        assert play(r, mhz=TWO)["privacy"] == "private"  # and for the ear as a whole
    finally:
        r.close()


def test_it_ends_whenever_the_ear_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ears, "UNHEARD_S", 2.0)
    r = walkies(tmp_path)
    try:
        body = {"freqs_mhz": [ONE, TWO], "acknowledge": True}

        def gone() -> None:
            e = now(r)
            assert e is None or (e["scan"] is None and e["skipped"] is None), e
            assert all(rx.scan is None for rx in riding("SIM00003"))

        scan(r, **body)  # and no page listens
        wait_for(lambda: now(r)["stopped"] == "unheard")
        gone()
        wait_for(lambda: not in_use("SIM00003"))

        scan(r, **body)  # Stop on the bar
        assert r.call("DELETE", "/api/v1/radio/ear") == (200, {"ear": None})
        gone()

        scan(r, **body)  # one frequency asked for: it plays that instead
        got = play(r, mhz=446.10625)
        assert got["mhz"] == 446.10625 and got["scan"] is None and got["skipped"] is None
        [rx] = riding("SIM00003")
        assert rx.scan is None and rx.tuning.freq_hz == 446_106_250

        scan(r, **body)  # listening paused
        r.app.pause()
        gone()
        assert riding("SIM00003") == []
        assert refused(r, **body)["code"] == "paused"
        r.app.resume()
    finally:
        r.close()


def test_it_ends_when_its_receiver_is_unplugged(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    set_plug = request.getfixturevalue("plug")  # from test_radio_dropouts
    r = walkies(tmp_path)
    try:
        scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)
        set_plug("SIM00003", "missing")
        wait_for(lambda: now(r)["stopped"] == "unplugged", 20)
        assert now(r)["scan"] is None and riding("SIM00003") == []
        # Not opened again while it can't run, and it says which receiver hears them.
        err = refused(r, freqs_mhz=[ONE, TWO])
        assert err["code"] == "no_receiver" and err["receiver"] == "c"
        assert err["trouble"] == "unplugged"  # why, for a program; the sentence says what to do
        assert err["error"] == (
            "Receiver C hears those channels, but it isn't plugged in: plug it in, then try again."
        )
    finally:
        r.close()


def test_it_ends_when_kept_stations_take_its_receiver(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """A, writing Valley and Hill, is unplugged: C, the only free receiver, is sent to cover
    for it, and the ear on C ends there."""
    set_plug, listed = request.getfixturevalue("plug"), request.getfixturevalue("usb")
    r = radio_app(tmp_path, stations(devices=(A, C)), ["valley", "hill"])
    try:
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)
        unplug(set_plug, listed, "SIM00001")
        wait_for(lambda: now(r)["stopped"] in ("moved", "replaced"), 20)
        assert now(r)["scan"] is None and riding("SIM00003") == []
        wait_for(lambda: 91_500_000 < sdr.find_device("SIM00003").config.center_hz < 93_500_000)
    finally:
        r.close()


def test_a_move_that_keeps_its_channel_keeps_the_channels_the_new_window_holds(
    tmp_path: Path,
) -> None:
    r = walkies(tmp_path)
    try:
        scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)
        got = r.call("POST", f"{EAR}/lockout", {"mhz": TWO})[1]["ear"]
        assert got["mhz"] == ONE  # it waits on ONE, which the move keeps
        listen(r)
        status, _ = r.call("POST", "/api/v1/receivers/c/move", {"center_mhz": 445.0})
        assert status == 200
        wait_for(lambda: now(r)["scan"]["freqs_mhz"] == [ONE])  # TWO is past its edge now
        e = now(r)
        assert e["skipped"] == 1 and e["scan"]["locked_out_mhz"] == [] and e["stopped"] is None
        wait_for(lambda: now(r)["scan"]["holding_mhz"] == ONE)  # and it still hears ONE talk
    finally:
        r.close()


def test_a_look_around_never_takes_its_receiver(tmp_path: Path) -> None:
    r = walkies(tmp_path)
    try:
        assert [d.id for d in r.app.radio.free_for_look()] == ["c"]
        writes = ("writing", "is writing Valley")
        assert r.app.radio.busy() == {"a": writes}  # each one busy says why; C is free
        scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)
        assert r.app.radio.free_for_look() == []
        status, err = r.call("POST", "/api/v1/radio/look", {"rds": False})
        assert (status, err["code"]) == (409, "no_receiver")
        r.call("DELETE", EAR)  # the scan stops, the ear plays on: still not free
        assert r.app.radio.free_for_look() == []
        assert r.app.radio.busy() == {"a": writes, "c": ("ear", "is playing what you listen to")}
        r.call("DELETE", "/api/v1/radio/ear")
        wait_for(lambda: [d.id for d in r.app.radio.free_for_look()] == ["c"])
    finally:
        r.close()


def test_the_page_asks_for_the_whole_airband_and_it_starts(tmp_path: Path) -> None:
    """Hear whoever talks on the airband, as the page asks once Move there put a receiver there
    and none held a channel before: every channel of the band (radio/scan.ts bandChannels), 2,281
    of them, more than a request's usual 16 KB. The page's own route refused it as too large;
    /api/v1 takes the page's request whole, and the scan starts."""
    from wavescribe.radio.bandplan import bands

    band = next(b for b in bands() if b.id == "airband")
    step, start, stop = band.step_hz / 1e6, band.start_hz / 1e6, band.stop_hz / 1e6
    chs = []
    while (f := round(start + len(chs) * step, 5)) <= stop + 1e-9:
        chs.append(f)
    assert len(chs) == 2281
    body = {
        "freqs_mhz": chs,
        "mode": "am",
        "channel_khz": band.step_hz / 1e3,
        "receiver": "c",
    }
    assert len(json.dumps(body)) > 16_384
    air = {**C, "center_mhz": 127.0}  # C, moved there
    r = radio_app(tmp_path, stations(devices=(A, air)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, _ = r.call("POST", "/api/v1/radio/confirmations/utility/listen", {})
        assert status == 200  # the person's tick, confirmed by its own call
        status, got = r.call("POST", "/api/v1/radio/ear/scan", body)
        assert status == 200, got
        assert got["ear"]["receiver"] == "c" and got["ear"]["scan"]["freqs_mhz"]
        assert all(125.8 < f < 128.2 for f in got["ear"]["scan"]["freqs_mhz"])  # its window's
    finally:
        r.close()


@pytest.mark.usefixtures("power")  # the stand-in rtl_power, hanging once open
def test_it_waits_for_a_look_around_or_a_scan_that_has_its_receiver(tmp_path: Path) -> None:
    r = walkies(tmp_path)
    try:
        status, job = r.call("POST", "/api/v1/radio/look", {"groups": ["amateur"], "rds": False})
        assert status == 200, job
        wait_for(lambda: r.app.keeper.held_by("c") == "a look around")
        err = refused(r, freqs_mhz=[ONE, TWO], acknowledge=True)
        assert err["code"] == "looking" and err["receiver"] == "c"
        assert err["error"] == (
            "Receiver C is looking around: Hear whoever talks can start when "
            "the look is done or stopped."
        )
        assert r.call("DELETE", "/api/v1/radio/look")[0] == 200
        r.app.radio.wait_look(10)
        wait_for(lambda: r.app.keeper.held_by("c") is None)

        r.app.radio.start_scan({"device": "c", "start_mhz": 440.0, "stop_mhz": 450.0})
        wait_for(lambda: r.app.keeper.held_by("c") == "a scan")
        err = refused(r, 409, freqs_mhz=[ONE, TWO], acknowledge=True)
        assert (err["code"], err["holder"]) == ("held", "a scan")
        r.app.radio.cancel_scan()
        r.app.radio.wait_scan(10)
        wait_for(lambda: r.app.keeper.held_by("c") is None)

        assert scan(r, freqs_mhz=[ONE, TWO], acknowledge=True)["receiver"] == "c"
    finally:
        r.app.radio.cancel_look()
        r.app.radio.cancel_scan()
        r.close()


MARINE, LAND = 156.8, 157.8  # utility and private radio, both in D's window
D = {"id": "c", "serial": "SIM00003", "center_mhz": 157.3, "gain_db": 20}


def test_taking_back_a_kind_mid_scan_never_stops_on_it_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hear whoever talks over a marine channel (utility) and a private one, on the marine
    one when listening to private radio is taken back: the private channel is left out at
    once and never stopped on after, though its talker goes on, and the scan goes on with
    the marine one."""
    talk = [{**TALKERS[0], "mhz": LAND}, {**TALKERS[1], "mhz": MARINE}]  # MARINE talks first
    monkeypatch.setenv(
        "FAKE_RTL_WORLD", json.dumps({"transmitters": [*SKY["transmitters"], *talk]})
    )
    r = radio_app(tmp_path, stations(devices=(A, D)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        scan(r, freqs_mhz=[MARINE, LAND], hold_s=0.5, acknowledge=True)
        wait_for(lambda: now(r)["scan"]["holding_mhz"] == MARINE, 20)
        status, got = r.call("DELETE", "/api/v1/radio/confirmations/private/listen")
        assert status == 200 and got["stopped"]["ear"] is False
        assert (got["stopped"]["scans"], got["stopped"]["scans_stopped"]) == (["c"], [])
        assert now(r)["scan"]["freqs_mhz"] == [MARINE]
        seen, until = set(), time.monotonic() + 9  # two turns of each talker
        while time.monotonic() < until:
            e = now(r)
            seen.add((e["mhz"], e["scan"]["holding_mhz"]))
            time.sleep(0.1)
        assert not any(LAND in s for s in seen) and (MARINE, MARINE) in seen
        assert now(r)["stopped"] is None
    finally:
        r.close()


def test_a_kind_taken_back_while_the_receiver_moves_stays_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its receiver moves while the ear scans, and listening to a kind is taken back as the
    scan is fitted to the new window: the channels left out stay out, the move's fit never
    puts them back."""
    near, gone, far = (
        [446_006_250, 446_056_250, 446_143_750],
        {446_056_250, 446_143_750},
        447_000_000,
    )
    scan = live.Scan(freqs=[*near, far], mode="nfm", channel_hz=None)
    dropping: list[threading.Thread] = []

    def holds(_cfg: object, t: live.Tuning) -> bool:
        if not dropping:  # taken back between reading the channels and writing them
            dropping.append(threading.Thread(target=scan.drop, args=(gone.__contains__,)))
            dropping[0].start()
            dropping[0].join(0.3)
        return t.freq_hz != far  # the new window no longer holds this one

    monkeypatch.setattr(ears, "holds", holds)
    receiver = types.SimpleNamespace(device=types.SimpleNamespace(config=None))
    ears.EarReceiver._refit(cast("ears.EarReceiver", receiver), scan)
    dropping[0].join(5)
    assert scan.freqs == near[:1]
