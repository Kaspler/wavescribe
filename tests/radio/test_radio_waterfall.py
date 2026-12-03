# SPDX-License-Identifier: Apache-2.0
"""A receiver's waterfall on the page (radio/views.py), on the stand-in rtl_sdr: lines of 1024
bytes, lowest frequency first, with each transmitter in its bin; ``since`` pages; a move starts
afresh (``moved_at``); a free receiver opens only while looked at, never while paused, held by
another program, a scan or the hand tuner; and the radio view's receivers and groups."""

from __future__ import annotations

import base64
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.radio.test_radio_claims import power  # noqa: F401
from tests.radio.test_radio_keeper import A, B, radio_app, sky, stations, view  # noqa: F401
from tests.support.app import Running
from tests.support.wait import wait_for
from wavescribe.radio import live, service, views
from wavescribe.sources import sdr

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper

URL = "/api/manage/radio/receivers/{}/waterfall"


def waterfall(r: Running, rid: str, since: float | None = None) -> dict:
    status, w = r.call("GET", URL.format(rid) + (f"?since={since}" if since is not None else ""))
    assert status == 200, w
    return w


def lines(w: dict) -> np.ndarray:
    return np.stack([np.frombuffer(base64.b64decode(b), dtype=np.uint8) for _, b in w["rows"]])


def bin_of(w: dict, hz: float) -> int:
    return int((hz - w["lo_hz"]) / (w["hi_hz"] - w["lo_hz"]) * w["bins"])


def drawn(r: Running, rid: str, n: int = 8, timeout: float = 20) -> dict:
    """The waterfall once it has ``n`` lines (looking keeps a free receiver open)."""
    got: dict = {}

    def enough() -> bool:
        got.update(waterfall(r, rid))
        return len(got["rows"]) >= n

    wait_for(enough, timeout)
    return got


def in_use(serial: str) -> bool:
    dev = sdr.find_device(serial)
    return dev is not None and dev.in_use


def test_each_transmitter_is_in_its_bin_lowest_frequency_first(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        w = drawn(r, "a")
        assert {
            k: w[k]
            for k in (
                "receiver",
                "center_hz",
                "sample_rate",
                "lo_hz",
                "hi_hz",
                "bins",
                "floor_db",
                "step_db",
                "viewing",
                "paused",
                "held_elsewhere",
            )
        } == {
            "receiver": "a",
            "center_hz": 92_000_000,
            "sample_rate": 2_400_000,
            "lo_hz": 90_800_000,
            "hi_hz": 93_200_000,
            "bins": 1024,
            "floor_db": -120.0,
            "step_db": 0.5,
            "viewing": False,
            "paused": False,
            "held_elsewhere": None,
        }
        got = lines(w)
        assert got.shape[1] == 1024
        level = got.astype(float).mean(axis=0)
        for mhz in (92.4, 92.9):  # each above its mirror image across the centre by 10 dB
            at, mirror = bin_of(w, mhz * 1e6), bin_of(w, 184e6 - mhz * 1e6)
            assert level[at - 2 : at + 3].max() - level[mirror - 2 : mirror + 3].max() >= 20
        times = [t for t, _ in w["rows"]]
        assert times == sorted(times) and times[0] > time.time() - 31
        assert w["moved_at"] is not None and w["moved_at"] <= times[0]
    finally:
        r.close()


def test_since_gives_what_came_after_and_never_more_than_thirty_seconds(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        w = drawn(r, "a")
        last = w["rows"][-1][0]
        wait_for(lambda: waterfall(r, "a", since=last)["rows"])
        newer = waterfall(r, "a", since=last)["rows"]
        assert all(t > last for t, _ in newer)
        assert waterfall(r, "a", since=time.time() + 60)["rows"] == []
        old = waterfall(r, "a", since=0)["rows"]
        assert old and old[0][0] > time.time() - 31
        status, err = r.call("GET", URL.format("a") + "?since=soon")
        assert status == 400 and "since" in err["error"]
        assert r.call("GET", URL.format("zz"))[0] == 400
    finally:
        r.close()


def test_a_move_starts_the_waterfall_afresh_where_it_lands(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        before = drawn(r, "a")["moved_at"]
        status, _ = r.call("POST", "/api/manage/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200
        wait_for(lambda: waterfall(r, "a")["center_hz"] == 98_000_000)
        w = drawn(r, "a")
        assert w["moved_at"] > before and w["lo_hz"] == 96_800_000
        assert all(t >= w["moved_at"] for t, _ in w["rows"])
        level = lines(w).astype(float).mean(axis=0)
        at, mirror = bin_of(w, 98.3e6), bin_of(w, 97.7e6)
        assert level[at - 2 : at + 3].max() - level[mirror - 2 : mirror + 3].max() >= 20
    finally:
        r.close()


def test_a_free_receiver_opens_while_looked_at_and_closes_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(views, "VIEW_IDLE_S", 2.0)
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    try:
        assert not in_use("SIM00001")
        w = drawn(r, "a", n=4)
        assert w["viewing"] and w["center_hz"] == 92_000_000 and in_use("SIM00001")
        assert r.app.radio.receivers()[0]["busy"] == []  # being looked at holds nothing
        wait_for(lambda: not in_use("SIM00001"), 8)  # nobody asks: let go
        assert r.app.views.viewed() == set() and r.app.running() == set()
    finally:
        r.close()


def test_two_receivers_are_looked_at_at_once(tmp_path: Path) -> None:
    b = {**B, "center_mhz": 98.0}
    r = radio_app(tmp_path, stations(devices=(A, b)), [])
    try:
        wa, wb = drawn(r, "a", n=4), drawn(r, "b", n=4)
        assert wa["viewing"] and waterfall(r, "b")["viewing"] and r.app.views.viewed() == {"a", "b"}
        assert wb["center_hz"] == 98_000_000 and lines(wb).shape[1] == 1024
    finally:
        r.close()


def test_a_station_started_meanwhile_keeps_the_receiver_after_the_look(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(views, "VIEW_IDLE_S", 2.0)
    r = radio_app(tmp_path, stations(), [])
    try:
        assert drawn(r, "a", n=4)["viewing"]
        r.app.start_station("valley")
        wait_for(lambda: r.app.running() == {"valley"})
        assert not waterfall(r, "a")["viewing"]  # not only while looked at now
        wait_for(lambda: r.app.views.viewed() == set(), 8)
        time.sleep(1.0)
        assert in_use("SIM00001") and r.app.running() == {"valley"}
        assert drawn(r, "a")["rows"] and not waterfall(r, "a")["viewing"]
    finally:
        r.close()


def test_nothing_opens_while_paused(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        r.app.pause()
        w = waterfall(r, "a")
        assert w["paused"] and not w["viewing"] and w["rows"] == [] and w["moved_at"] is None
        assert w["center_hz"] == 92_000_000 and not in_use("SIM00001")
        r.app.resume()
        assert drawn(r, "a", n=1)["viewing"]
        r.app.pause()  # a pause lets go of what is looked at
        assert r.app.views.viewed() == set() and not in_use("SIM00001")
        assert not waterfall(r, "a")["viewing"] and not in_use("SIM00001")
    finally:
        r.close()


def test_nothing_opens_a_dongle_another_program_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = {"SIM00001": {"program": "another program"}}
    monkeypatch.setattr(service.holders, "held_elsewhere", lambda: held)
    r = radio_app(tmp_path, stations(), [])
    try:
        w = waterfall(r, "a")
        assert w["held_elsewhere"] == held["SIM00001"] and not w["viewing"] and w["rows"] == []
        time.sleep(0.5)
        assert not in_use("SIM00001") and sdr.find_device("SIM00001") is None
    finally:
        r.close()


@pytest.mark.usefixtures("power")  # the stand-in rtl_power, from test_radio_claims
def test_a_scan_takes_a_receiver_that_is_only_looked_at(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        assert drawn(r, "a", n=1)["viewing"]
        r.app.radio.start_scan({"device": "a", "start_mhz": 97.0, "stop_mhz": 99.0})
        assert r.app.views.viewed() == set() and not in_use("SIM00001")
        w = waterfall(r, "a")  # the scan has it: nothing opens
        assert not w["viewing"] and w["rows"] == [] and not in_use("SIM00001")
        r.app.radio.cancel_scan()
        r.app.radio.wait_scan(10)
    finally:
        r.app.radio.cancel_scan()
        r.close()


def test_the_hand_tuner_takes_a_receiver_that_is_only_looked_at(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        assert drawn(r, "a", n=1)["viewing"]
        status, tuned = r.call("POST", "/api/manage/live/a", {"mhz": 145.5})
        assert status == 200 and tuned["center_mhz"] != 92.0, tuned
        assert r.app.views.viewed() == set()
        w = drawn(r, "a", n=1)  # the hand tuner's waterfall, where it took the dongle
        assert not w["viewing"] and w["center_hz"] != 92_000_000
        assert r.app.views.viewed() == set()
    finally:
        r.close()


def test_the_radio_view_says_each_receivers_range_session_and_the_groups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A's rtl_sdr names no tuner here, so it stays not checked however soon its words are read.
    monkeypatch.setenv("FAKE_RTL_TUNERS", f"{A['serial']}=-")
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        # Valley runs once its source is made; A is on, with its session, once that source
        # first reads, on the pipeline's thread, which a busy machine may start later.
        wait_for(lambda: r.app.radio.receivers()[0]["session"] is not None)
        status, v = r.call("GET", "/api/manage/radio")
        assert status == 200
        a, b = v["receivers"]
        assert a["tunes_mhz"] == [[24.0, 1766.0]] and a["tuner"] is None
        assert a["tuner_checked"] is False
        assert set(a["session"]) == {"settling", "deaf"} and b["session"] is None
        assert a["hears_nothing"] is None and b["hears_nothing"] is None
        wait_for(lambda: not r.app.radio.receivers()[0]["session"]["settling"])
        groups = {g["id"]: g for g in v["groups"]}
        assert groups["broadcast"] == {
            "id": "broadcast",
            "name": "Radio stations",
            "classes": ["broadcast"],
            "open": True,
            "asks_first": False,
        }
        # Choosing where to look around asks nothing (radio/confirmations.py): every group reads
        # as open, the fields kept only until the page drops them.
        assert groups["walkie-talkies"]["open"] and not groups["walkie-talkies"]["asks_first"]
    finally:
        r.close()


def test_tune_on_any_receiver_moves_none(tmp_path: Path) -> None:
    """Keep's default: the station is kept on whichever receiver hears it."""
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, kept = r.call(
            "POST", "/api/manage/radio/tune", {"device": "any", "mhz": 92.9, "name": "Hill too"}
        )
        assert status == 200, kept
        assert kept["receiver"] == {"id": "a", "center_mhz": 92.0, "moved": False}
        wait_for(lambda: view(r, kept["id"])["written_by"] == "a")
        assert view(r, kept["id"])["receiver"] == "any"
        status, far = r.call(
            "POST", "/api/manage/radio/tune", {"device": "any", "mhz": 98.3, "name": "River too"}
        )
        # Where no receiver hears it: saved all the same, kept, and it waits; nothing moves.
        assert status == 200, far
        assert far["receiver"] is None and far["start_error"] is None
        assert far["waiting_why"] == (
            "Waits for a receiver at 98.3 MHz: none is tuned there now. Move Receiver A there."
        )
        assert r.app.config.devices[0].center_hz == 92_000_000
        assert far["id"] in r.app.keeper.on
    finally:
        r.close()


def slowed(monkeypatch: pytest.MonkeyPatch, cls: type) -> list[object]:
    """``cls`` made slowly, so that requests that ask for it together really are together."""
    made: list[object] = []
    real = cls.__init__

    def init(self: object, app: object) -> None:
        time.sleep(0.05)
        made.append(self)
        real(self, app)  # type: ignore[misc]

    monkeypatch.setattr(cls, "__init__", init)
    return made


@pytest.mark.parametrize(
    ("attr", "cls"),
    [("views", views.Views), ("radio", service.RadioService), ("live", live.LiveService)],
)
def test_each_part_is_made_once_however_many_ask_for_it_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attr: str, cls: type
) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        setattr(r.app, f"_{attr}", None)  # as before anything asked for it
        made = slowed(monkeypatch, cls)
        together, got = threading.Barrier(6), []

        def ask() -> None:
            together.wait()
            got.append(getattr(r.app, attr))

        asking = [threading.Thread(target=ask) for _ in range(6)]
        for t in asking:
            t.start()
        for t in asking:
            t.join()
        assert len(made) == 1 and all(x is made[0] for x in got)
    finally:
        r.close()


def test_waterfalls_asked_for_at_once_are_each_viewed_and_none_is_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Radio page's first moment: every free receiver's waterfall asked for together. Each
    is opened once, says it is shown while looked at, and stays open while it is looked at."""
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    try:
        r.app._views = None
        slowed(monkeypatch, views.Views)
        together, said = threading.Barrier(2), {"a": [], "b": []}

        def look(rid: str) -> None:
            together.wait()
            for _ in range(4):
                status, w = r.call("GET", f"/api/manage/radio/receivers/{rid}/waterfall")
                said[rid].append((status, w.get("viewing")))
                time.sleep(0.3)

        looking = [threading.Thread(target=look, args=(x,)) for x in said]
        for t in looking:
            t.start()
        for t in looking:
            t.join()
        assert said == {k: [(200, True)] * 4 for k in said}
        for d in r.app.config.devices:  # its one monitor is the view's that the app knows
            assert sdr.find_device(d.serial)._snapshot() == [r.app.views._views[d.id].monitor]
    finally:
        r.close()
