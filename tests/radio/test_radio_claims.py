# SPDX-License-Identifier: Apache-2.0
"""Kept stations beside the hand tuner and the scans, on the stand-in rtl_sdr: the hand tuner
listening inside the stations' window shares the receiver with them, one tuned elsewhere has it
to itself until it lets go; and a stop, a pause or a scan that comes while a move is under way
is not undone by it."""

from __future__ import annotations

import os
import stat
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.radio.test_radio_keeper import radio_app, sky, stations, view  # noqa: F401
from tests.support.wait import wait_for
from wavescribe import admin

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper


def test_the_hand_tuner_inside_the_window_shares_the_receiver(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        status, tuned = r.call("POST", "/api/manage/live/a", {"mhz": 92.4})
        assert status == 200 and tuned["center_mhz"] == 92.0, tuned  # the dongle stays put
        r.app.start_station("valley")
        wait_for(lambda: r.app.running() == {"valley"})
        assert view(r, "valley")["waiting"] is None
        # Sharing still holds it against a move: 409, as while a scan has it.
        status, err = r.call("POST", "/api/manage/receivers/a/move", {"center_mhz": 93.0})
        assert status == 409 and err["code"] == "held", err
        assert err["holder"] == "the hand tuner" and r.app.config.devices[0].center_hz == 92_000_000

        r.app.pause()
        assert r.app.running() == set() and not r.app.live.is_open("a")
        r.app.resume()
        wait_for(lambda: r.app.running() == {"valley"})
        assert r.app.live.is_open("a")  # both again

        assert r.call("DELETE", "/api/manage/live/a")[0] == 200
        time.sleep(0.5)
        assert r.app.running() == {"valley"}
    finally:
        r.close()


def test_the_hand_tuner_elsewhere_holds_it_until_it_lets_go(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, tuned = r.call("POST", "/api/manage/live/a", {"mhz": 98.3, "pause": True})
        assert status == 200 and tuned["center_mhz"] != 92.0, tuned
        assert r.app.running() == set()
        assert view(r, "valley")["waiting"] == "held" and view(r, "valley")["kept"]
        with pytest.raises(Exception, match="tuned by hand"):  # nothing more starts there
            r.app.start_station("hill")
        r.app.keeper.reconcile()  # as any change would: it leaves the receiver alone
        assert r.app.running() == set()
        assert r.call("DELETE", "/api/manage/live/a")[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})
    finally:
        r.close()


def test_letting_the_hand_tuner_go_starts_what_waited_for_the_receiver(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["river"])  # waits: A doesn't hear it
    try:
        status, tuned = r.call("POST", "/api/manage/live/a", {"mhz": 145.5})
        assert status == 200 and tuned["center_mhz"] != 92.0, tuned
        # My setup puts A where River is meanwhile (it is the tuner's to move now).
        r.app.settings.update(
            lambda d: (
                d.setdefault("device_overrides", {}).setdefault("a", {}).update(center_mhz=98.0)
            )
        )
        r.app._reload()
        assert r.app.running() == set() and view(r, "river")["waiting"] == "held"
        assert r.call("DELETE", "/api/manage/live/a")[0] == 200  # nothing was paused for it
        wait_for(lambda: r.app.running() == {"river"})
    finally:
        r.close()


# -- what comes while a move waits for the stations it stopped --------------------------------


def moving(r, center_mhz: float) -> tuple[threading.Thread, threading.Event, threading.Event]:
    """Move receiver A on a thread, held at the reconcile's wait for the stations it stopped
    until ``go`` is set; ``waiting`` is set once it is there."""
    waiting, go = threading.Event(), threading.Event()
    join = r.app.pipeline.join_sources

    def held(ids, timeout=None):
        if threading.current_thread().name == "mover":
            waiting.set()
            go.wait(10)
        return join(ids, timeout)

    r.app.pipeline.join_sources = held
    t = threading.Thread(
        target=admin.move_receiver, args=(r.app, "a", center_mhz), name="mover", daemon=True
    )
    t.start()
    assert waiting.wait(10)
    return t, waiting, go


def meanwhile(r, center_mhz: float, act: Callable[[], object]) -> None:
    """``act`` on another thread while a move of A waits for what it stopped: it answers
    without waiting for the move (the keeper lets go of the lock meanwhile). Then the move
    goes on."""
    mover, _, go = moving(r, center_mhz)
    other = threading.Thread(target=act, daemon=True)
    other.start()
    other.join(8)
    assert not other.is_alive()  # answered while the move still waits
    go.set()
    mover.join(20)
    assert not mover.is_alive()


def test_a_stop_during_a_move_is_not_undone_by_it(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        meanwhile(r, 98.0, lambda: r.app.stop_station("river"))  # the one the move starts
        time.sleep(1.0)
        assert r.app.running() == set()
        assert not view(r, "river")["kept"]
        assert "river" not in (r.app.settings.get("run") or {}).get("stations", [])
    finally:
        r.close()


def test_a_pause_during_a_move_lets_go_of_what_it_starts(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        meanwhile(r, 98.0, r.app.pause)
        time.sleep(1.0)
        assert r.app.paused_since is not None and r.app.running() == set()
        r.app.resume()
        wait_for(lambda: r.app.running() == {"river"})
    finally:
        r.close()


@pytest.fixture
def power(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in rtl_power beside the stand-in rtl_sdr, hanging once open, as a long scan
    does: the scan runs until it is cancelled."""
    request.getfixturevalue("sky")
    exe = tmp_path / "bin" / "rtl_power"
    fake = Path(__file__).parents[1] / "fake_rtl_power.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_POWER_HANG", "1")
    assert os.access(exe, os.X_OK)


def test_a_scan_started_during_a_move_pauses_what_the_move_starts(
    power: None, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        scan = {"device": "a", "start_mhz": 97.0, "stop_mhz": 99.0, "pause": True}
        meanwhile(r, 98.0, lambda: r.app.radio.start_scan(scan))
        job = r.app.radio.scan_status()
        assert job is not None and job["phase"] not in ("done", "error"), job
        # What it paused is told by what it stopped, whichever station that is: to a caller
        # given only another kind, none by name.
        hidden = r.app.radio.scan_status(kinds=frozenset({"amateur"}))
        assert hidden is not None and "_paused" not in hidden, hidden
        assert hidden["paused"] == ["a station"] * bool(job["paused"]), (job, hidden)
        time.sleep(1.0)
        assert r.app.running() == set()  # nothing on the receiver the scan has
        assert view(r, "river")["waiting"] == "held"
        status, err = r.call("POST", "/api/manage/receivers/a/move", {"center_mhz": 93.0})
        assert status == 409 and err["code"] == "held" and err["holder"] == "a scan", err
        r.app.radio.cancel_scan()
        r.app.radio.wait_scan(10)
        wait_for(lambda: r.app.running() == {"river"})  # back where the move put A
    finally:
        r.app.radio.cancel_scan()
        r.close()


def test_the_hand_tuner_taking_a_receiver_during_a_move_is_not_undone_by_it(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        mover, _, go = moving(r, 98.0)  # held while Valley lets go; it then starts River
        at_open, gate = threading.Event(), threading.Event()
        live = r.app.live
        opened = live._open

        def slow_open(*args):  # between its look at what runs there and the reopen
            at_open.set()
            gate.wait(10)
            return opened(*args)

        live._open = slow_open
        tuner = threading.Thread(
            target=live.tune, args=("a", {"mhz": 145.5, "pause": True}), daemon=True
        )
        tuner.start()
        assert at_open.wait(10)
        go.set()  # the move goes on while the hand tuner is about to take the dongle
        mover.join(20)
        gate.set()
        tuner.join(20)
        assert not mover.is_alive() and not tuner.is_alive() and live.is_open("a")
        time.sleep(1.0)
        assert r.app.running() == set()  # nothing started on the dongle the tuner took
        assert view(r, "river")["waiting"] == "held"
        live._open = opened
        live.close("a")
        wait_for(lambda: r.app.running() == {"river"})
    finally:
        r.close()


def test_a_hand_tuner_that_fails_to_reopen_gives_the_receiver_back(tmp_path: Path) -> None:
    from wavescribe.radio.live import LiveError

    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})

        def broken(*_args):
            raise LiveError("the dongle wouldn't open")

        r.app.live._open = broken
        status, err = r.call("POST", "/api/manage/live/a", {"mhz": 145.5, "pause": True})
        assert status == 400 and "wouldn't open" in err["error"], err
        wait_for(lambda: r.app.running() == {"valley"})  # stopped for it, started again
        assert not r.app.live.is_open("a") and view(r, "valley")["waiting"] is None
    finally:
        r.close()


def test_claims_on_one_receiver_are_counted(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    k = r.app.keeper
    try:
        with k.claim("a", "a scan"):
            with k.claim("a", "the hand tuner"):
                assert k.held_by("a") == "a scan"
            assert k.held_by("a") == "a scan"  # the other's end doesn't end this one
        assert k.held_by("a") is None and k.claims == {}
    finally:
        r.close()


def test_nothing_starts_once_the_app_closes(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, _ = r.call("POST", "/api/manage/live/a", {"mhz": 145.5, "pause": True})
        assert status == 200 and r.app.running() == set()
        r.app.close()  # the tuner goes; what it paused doesn't come back
        time.sleep(1.0)
        assert r.app.running() == set() and not r.app.live.is_open("a")
        r.app.keeper.reconcile()
        assert r.app.running() == set()
    finally:
        r.close()
