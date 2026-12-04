# SPDX-License-Identifier: Apache-2.0
"""A receiver lent to be looked at elsewhere (``Ear.look_there``, radio/ear.py), on the stand-in
rtl_sdr: a move with ``look`` goes there with its saved centre untouched, by the ear's rules
(what it runs pauses, asked first unless taken or always); what it paused starts again however
the loan ends; Keep it here makes it a move; a listen on the same receiver carries the loan."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.radio import A, B, radio_app, sky, stations  # noqa: F401 (fixtures)
from tests.support.receivers import plug  # noqa: F401 (a fixture)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import ear as ears
from wavescribe.radio.keeper import claiming
from wavescribe.sources import sdr

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper

EAR = "/api/manage/ear"
MOVE = "/api/manage/receivers/a/move"
LOAN = "/api/manage/receivers/a/loan"


def look(r: Running, mhz: float = 145.0, status: int = 200, **body: object) -> dict:
    got_status, got = r.call("POST", MOVE, {"center_mhz": mhz, "look": True, **body})
    assert got_status == status, got
    return got


def centre(serial: str = "SIM00001") -> int | None:
    dev = sdr.find_device(serial)
    return dev.config.center_hz if dev is not None else None


def loan(r: Running, rid: str = "a") -> dict | None:
    return next(x for x in r.app.radio.receivers() if x["id"] == rid)["loan"]


def lent(r: Running) -> None:
    """Receiver A, which runs Valley, lent to be looked at at 145 MHz: Valley paused."""
    wait_for(lambda: r.app.running() == {"valley"})
    got = look(r, take=True)
    assert got["loan"] == {
        "was_mhz": 92.0,
        "center_mhz": 145.0,
        "paused": ["Valley"],
        "for": "look",
    }
    assert r.app.running() == set() and centre() == 145_000_000


def back(r: Running) -> None:
    wait_for(lambda: r.app.running() == {"valley"}, 20)
    assert centre() == 92_000_000 and r.app.keeper.held_by("a") is None and loan(r) is None
    assert r.app.config.devices[0].center_hz == 92_000_000


def test_looking_elsewhere_asks_first_then_lends_and_sends_back(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        err = look(r, status=400)
        assert err["code"] == "would_stop" and err["receiver"] == "a"
        assert (err["stations"], err["watches"], err["alerts"]) == (["Valley"], [], True)
        assert err["error"] == (
            "Looking at 145 MHz with receiver A stops Valley while you look, and no alert can go "
            "off on them meanwhile. It starts again when you send it back. Take the receiver, or "
            "look where it is now."
        )
        assert r.app.running() == {"valley"} and centre() == 92_000_000
        assert look(r, 2000.0, status=400)["code"] == "not_reached"
        lent(r)
        assert loan(r)["for"] == "look" and r.app.keeper.held_by("a") == ears.LOOK_BY
        status, err = r.call("POST", MOVE, {"center_mhz": 100.0})  # an ordinary move waits
        assert (status, err["code"]) == (409, "held")
        assert look(r, 146.0)["loan"]["paused"] == ["Valley"]  # looked further: carried on
        assert centre() == 146_000_000
        assert r.call("DELETE", LOAN) == (200, {"receiver": "a", "loan": None})
        back(r)
        status, err = r.call("DELETE", LOAN)
        assert (status, err["code"]) == (400, "no_loan")
    finally:
        r.close()


def test_a_receiver_that_runs_nothing_is_lent_without_asking(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, got = r.call(
            "POST", "/api/manage/receivers/b/move", {"center_mhz": 430.0, "look": True}
        )
        assert status == 200 and got["loan"]["paused"] == [] and centre("SIM00002") == 430_000_000
        assert r.call("DELETE", "/api/manage/receivers/b/loan")[0] == 200
        wait_for(lambda: sdr.find_device("SIM00002") is None)
        assert r.app.running() == {"valley"}
    finally:
        r.close()


@pytest.mark.parametrize("way", ["elsewhere", "unseen", "claimed", "paused"])
def test_what_a_look_paused_starts_again_however_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    monkeypatch.setattr(ears, "LOOK_IDLE_S", 1.5)
    monkeypatch.setattr(ears, "LOOK_EVERY_S", 0.2)
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        lent(r)
        if way == "elsewhere":  # a listen on another receiver: A is looked at no more
            r.app.views.waterfall("a")
            status, got = r.call("POST", EAR, {"mhz": 145.5, "receiver": "b"})
            assert status == 200 and got["ear"]["receiver"] == "b", got
        elif way == "unseen":  # nobody looks at its waterfall: the page is gone
            r.app.views.waterfall("a")
        elif way == "claimed":
            with claiming(r.app, "a", "a scan"):
                assert loan(r) is None
            r.app.keeper.reconcile()  # as what claimed it does as it ends (a scan's resume)
        else:  # a pause: what it paused waits for resume
            r.app.pause()
            time.sleep(1.0)
            assert r.app.running() == set() and loan(r) is None
            r.app.resume()
        back(r)
    finally:
        r.close()


def test_a_lent_receiver_unplugged_gives_back_what_it_paused(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    unplug = request.getfixturevalue("plug")  # from test_radio_dropouts
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lent(r)
        unplug("SIM00001", "missing")
        wait_for(lambda: loan(r) is None, 20)
        assert "valley" in r.app.keeper.on and r.app.keeper.held_by("a") is None
        unplug("SIM00001", "")
        back(r)
    finally:
        r.close()


def test_serve_ending_while_lent_keeps_its_stations_for_the_next_start(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        remembered = r.app.settings.get("run")
        lent(r)
    finally:
        r.close()
    assert "valley" in r.app.keeper.on and r.app.settings.get("run") == remembered
    assert sdr.find_device("SIM00001") is None


def test_keep_it_here_makes_the_look_a_move(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lent(r)
        status, kept = r.call("POST", f"{LOAN}/keep", {})
        assert status == 200, kept
        assert kept["stopped"] == ["Valley"] and kept["words"] == (
            "Receiver A stays at 145 MHz. Valley stops until a receiver hears it again."
        )
        assert r.app.config.devices[0].center_hz == 145_000_000 and loan(r) is None
        assert r.app.keeper.held_by("a") is None and "valley" in r.app.keeper.on
        status, err = r.call("POST", f"{LOAN}/keep", {})
        assert (status, err["code"]) == (400, "no_loan")
    finally:
        r.close()


def test_one_receiver_looks_then_hears_by_the_same_loan(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lent(r)
        status, got = r.call("POST", EAR, {"mhz": 145.5})  # inside what is looked at: rides it
        assert status == 200 and got["ear"]["receiver"] == "a" and got["ear"]["loan"] is None
        assert loan(r)["for"] == "look"
        status, got = r.call("POST", EAR, {"mhz": 98.3})  # elsewhere: the loan carried on
        assert status == 200 and got["ear"]["loan"]["paused"] == ["Valley"], got
        assert loan(r) == {"was_mhz": 92.0, "center_mhz": 98.0, "paused": ["Valley"], "for": "ear"}
        # And looking again while it plays: Hear it stops, the loan carried back.
        assert look(r, 146.0)["loan"]["paused"] == ["Valley"]
        assert r.call("GET", EAR)[1]["ear"]["stopped"] == "replaced"
        r.call("DELETE", LOAN)
        back(r)
    finally:
        r.close()


def test_an_agent_and_the_command_line_follow_the_same_rules(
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
    move = argparse.Namespace(
        receiver="a",
        mhz=145.0,
        look=True,
        take=False,
        stop_look=False,
        force=False,
        back=False,
        keep=False,
        json=False,
    )
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        control = token(r, "control")
        status, err, _ = call(
            r, "POST", "/receivers/a/move", control, {"center_mhz": 145.0, "look": True}
        )
        assert (status, err["code"], err["stations"]) == (409, "would_stop", ["Valley"])
        assert radio_cli.cmd_move(move) == 1
        assert "--look --take" in capsys.readouterr().err
        assert radio_cli.cmd_move(argparse.Namespace(**{**vars(move), "take": True})) == 0
        assert "paused meanwhile: Valley." in capsys.readouterr().out
        assert call(r, "DELETE", "/receivers/a/loan", control)[0] == 200
        back(r)
        assert radio_cli.cmd_move(argparse.Namespace(**{**vars(move), "back": True})) == 1
    finally:
        r.close()


def test_every_view_of_a_lent_receiver_says_where_it_is_now_and_where_it_is_saved(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        half = r.app.config.devices[0].sample_rate / 2e6
        every, control = token(r, "control", all_kept=True), token(r, "control")

        def window(mhz: float) -> list[float]:
            return [round(mhz - half, 6), round(mhz + half, 6)]

        def views() -> list[dict]:
            return [
                next(x for x in r.app.radio.receivers() if x["id"] == "a"),
                r.call("GET", "/api/manage/radio")[1]["receivers"][0],
                r.call("GET", "/api/v1/receivers")[1]["devices"][0],
                call(r, "GET", "/receivers/a", every)[1],  # a token given every kind
            ]

        for v in views():
            assert v["span_mhz"] == v["saved_span_mhz"] == window(92.0), v
        lent(r)
        for v in views():  # the page draws and judges it where it is: the saved place apart
            assert (v["span_mhz"], v["saved_span_mhz"], v["center_mhz"]) == (
                window(145.0),
                window(92.0),
                92.0,
            ), v
        # A token not given amateur radio isn't told where it takes in now, only where it's saved.
        mine = call(r, "GET", "/receivers/a", control)[1]
        assert "span_mhz" not in mine, mine
        assert (mine["saved_span_mhz"], mine["center_mhz"]) == (window(92.0), 92.0), mine
        r.call("DELETE", LOAN)
        back(r)
        for v in views():
            assert v["span_mhz"] == v["saved_span_mhz"] == window(92.0), v
    finally:
        r.close()
