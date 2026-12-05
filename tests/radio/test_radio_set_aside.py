# SPDX-License-Identifier: Apache-2.0
"""A receiver set aside for another program (``POST /api/v1/receivers/<id>/set-aside``,
radio/keeper.py): Wavescribe ends what it ran there and doesn't open it again until it is taken
back. Its kept stations are covered by another receiver and come back to it, a station pinned
to it waits, a band watch on it stops; a look around hands its stretch on and goes on, the ear
stops and says why; Look around, Hear, the hand tuner, a scan and a move refuse it
(``set_aside``); and it stays set aside over a restart. Made-up receivers on the stand-in
rtl_sdr and rtl_power only."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.look import LOOK, done, two  # noqa: F401 (a fixture)
from tests.support.radio import (  # noqa: F401 (fixtures)
    SKY,
    A,
    B,
    heard,
    power,
    radio_app,
    sky,
    stations,
    view,
)
from tests.support.receivers import (  # noqa: F401 (fixtures)
    centre,
    covering,
    pinned_to_a,
    plug,
    spawns,
    usb,
    written_by,
)
from tests.support.wait import wait_for
from wavescribe.config import SdrDevice
from wavescribe.radio import keeper
from wavescribe.radio import scan as S
from wavescribe.sources import sdr

ASIDE = "/api/v1/receivers/{}/set-aside"
SAID_A = "Receiver A is set aside: Wavescribe isn't using it."
TALKING = {"kind": "nfm", "mhz": 145.5, "tone_hz": 1000, "level": 0.05}


@pytest.fixture
def started(request: pytest.FixtureRequest) -> Path:
    """The stand-in rtl_sdr's log of its starts, its dongles pluggable (``plug``: a dongle that
    can't run is tried every second) and macOS's USB registry made up (``usb``)."""
    request.getfixturevalue("usb")
    return request.getfixturevalue("plug").spawns


@pytest.fixture(autouse=True)
def nothing_left_aside():
    """The dongle layer's list is the process's: none is left set aside for the next test."""
    yield
    sdr.set_aside(())


def set_aside(r: Running, rid: str, on: bool = True) -> dict:
    status, out = r.call("POST", ASIDE.format(rid), {"on": on})
    assert status == 200, out
    return out


def row(r: Running, rid: str) -> dict:
    return next(x for x in r.call("GET", "/api/v1/radio")[1]["receivers"] if x["id"] == rid)


def in_use(serial: str) -> bool:
    dev = sdr.find_device(serial)
    return dev is not None and dev.in_use


def halts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The dongles rtl_sdr is ended on by force (``RtlSdrDevice.halt``), by serial."""
    ended: list[str] = []
    halt = sdr.RtlSdrDevice.halt

    def record(self: sdr.RtlSdrDevice) -> None:
        ended.append(self.config.serial)
        halt(self)

    monkeypatch.setattr(sdr.RtlSdrDevice, "halt", record)
    return ended


def test_its_stations_are_covered_and_come_back_once_it_is_taken_back(
    started: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended = halts(monkeypatch)
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            out = set_aside(r, "a")
            assert ended == []  # its stations stopped as stations stop: nothing was killed
            assert out["stopped"] == ["station"]
            rx = row(r, "a")  # as the radio view lists it
            assert out["receiver"]["id"] == "a"
            assert (rx["id"], rx["state"], rx["trouble"], rx["busy_code"], rx["busy"]) == (
                "a",
                "set_aside",
                None,
                None,
                [],
            )
            assert r.app.settings.get("device_overrides")["a"]["set_aside"] is True
            assert sdr.find_device("SIM00001") is None  # let go, rtl_sdr ended
            wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
            assert covering(r, "b") == {"for": "a", "back_to_mhz": 145.0}
            assert row(r, "b")["state"] is None
            tried = spawns(started, "SIM00001")
            time.sleep(2.5)  # two retries' time here: it isn't tried
            assert spawns(started, "SIM00001") == tried and not in_use("SIM00001")
            assert set_aside(r, "a")["stopped"] == []  # set aside already: nothing changes

            out = set_aside(r, "a", on=False)
            assert (out["receiver"]["state"], out["stopped"]) == (None, [])
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert "set_aside" not in (r.app.settings.get("device_overrides") or {}).get("a", {})
        said = [rec.getMessage() for rec in caplog.records]
        assert "receiver_set_aside" in said and "receiver_taken_back" in said
        wait_for(lambda: heard(r, "hill") == "HILL", 20)
    finally:
        r.close()


@pytest.mark.parametrize("b_mhz", [145.0, 92.0], ids=["b-elsewhere", "b-hears-them"])
def test_a_station_pinned_to_it_waits_and_is_never_covered(
    started: Path, tmp_path: Path, b_mhz: float
) -> None:
    """Valley and Hill pinned to A: set aside, A leaves them waiting, whether B is elsewhere (it
    isn't sent) or hears them where it is (it doesn't write them)."""
    b = {**B, "center_mhz": b_mhz}
    r = radio_app(tmp_path, pinned_to_a(devices=(A, b)), ["valley", "hill"])
    try:
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        assert set_aside(r, "a")["stopped"] == ["station"]
        wait_for(lambda: r.app.running() == set())
        time.sleep(1.0)  # more than a cover takes here
        assert centre(r, "b") == round(b_mhz * 1e6) and covering(r, "b") is None
        for sid in ("valley", "hill"):
            v = view(r, sid)
            assert (v["waiting"], v["waiting_on"], v["waiting_why"]) == ("held", "a", SAID_A)
        assert r.app.waiting_why() == {"valley": SAID_A, "hill": SAID_A}
        assert {"valley", "hill"} <= {s["id"] for s in row(r, "a")["stations"]}  # listed there

        set_aside(r, "a", on=False)
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        assert written_by(r, "a", "valley", "hill")
    finally:
        r.close()


def test_with_no_receiver_to_cover_its_stations_wait_and_say_why(
    started: Path, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        set_aside(r, "a")
        wait_for(lambda: r.app.running() == set())
        assert view(r, "valley")["waiting_why"] == SAID_A
        set_aside(r, "a", on=False)
        wait_for(lambda: r.app.running() == {"valley"})
    finally:
        r.close()


def test_it_stays_set_aside_over_a_restart_and_nothing_opens_it(
    started: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        set_aside(r, "a")
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
    finally:
        r.close()
    sdr.set_aside(())  # as in a new process: only the settings know
    started.unlink()
    again = tmp_path / "again"
    (again / "node").mkdir(parents=True)
    (again / "node" / "ui.toml").write_bytes((tmp_path / "node" / "ui.toml").read_bytes())
    known_at_begin: list[bool] = []
    begin = keeper.Keeper.begin

    def first(self: keeper.Keeper):
        known_at_begin.append(sdr.is_set_aside("SIM00001"))  # before the keeper's first bind
        return begin(self)

    monkeypatch.setattr(keeper.Keeper, "begin", first)
    r = radio_app(again, stations(devices=(A, B)), ["valley", "hill"])
    try:
        assert known_at_begin == [True]
        assert sdr.is_set_aside("SIM00001") and r.app.keeper.held_by("a") == keeper.SET_ASIDE
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)  # through B
        assert row(r, "a")["state"] == "set_aside"
        # Nothing opens it: not its picture, not the spectrum monitor.
        r.call("GET", "/api/v1/receivers/a/waterfall")
        status, err = r.call("POST", "/api/v1/receivers/a/monitor", {"on": True})
        assert status == 400 and "set aside" in err["error"]
        time.sleep(1.5)
        assert spawns(started, "SIM00001") == 0 and sdr.find_device("SIM00001") is None
    finally:
        r.close()


def test_the_ear_on_it_stops_and_says_why_and_everything_refuses_it_after(
    started: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ear plays on B, opened for it. Set aside, B stops it (``set_aside``) and is let go;
    Hear, Hear whoever talks, the hand tuner, a scan, a move and Look around refuse it."""
    monkeypatch.setenv(
        "FAKE_RTL_WORLD", json.dumps({"transmitters": [*SKY["transmitters"], TALKING]})
    )
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        status, got = r.call("POST", "/api/v1/radio/ear", {"mhz": 145.5})
        assert status == 200 and got["ear"]["receiver"] == "b", got
        wait_for(lambda: spawns(started, "SIM00002") == 1)
        assert in_use("SIM00002")
        out = set_aside(r, "b")
        assert out["stopped"] == ["hear"]
        ear = r.call("GET", "/api/v1/radio/ear")[1]["ear"]
        assert (ear["stopped"], ear["receiver"]) == ("set_aside", "b")
        assert sdr.find_device("SIM00002") is None and r.app.running() == {"valley"}

        def refused(method: str, path: str, body: dict | None = None) -> dict:
            status, err = r.call(method, path, body)
            refusal = 409 if path.startswith("/api/v1/") else 400  # each API's own status for it
            assert (status, err.get("code")) == (refusal, "set_aside"), (path, status, err)
            return err

        assert refused("POST", "/api/v1/radio/ear", {"mhz": 145.5})["receiver"] == "b"
        refused("POST", "/api/v1/radio/ear", {"mhz": 92.4, "receiver": "b"})
        refused("POST", "/api/v1/radio/ear/scan", {"freqs_mhz": [145.5]})
        refused("POST", "/api/v1/radio/hand/b", {"mhz": 145.5})
        refused("POST", "/api/v1/radio/scan", {"device": "b", "band": "fm"})
        refused("POST", "/api/v1/receivers/b/move", {"center_mhz": 100.0})
        refused(
            "POST",
            "/api/v1/receivers/b/move",
            {"center_mhz": 100.0, "look": True, "take": True},
        )  # nor lent to look
        refused("POST", "/api/v1/radio/receivers/b/check")  # Check my setup
        err = refused("POST", LOOK, {})  # A writes Valley: B would have been the free one
        assert err["receivers"] == ["b"] and "receiver B is set aside" in err["error"]
        assert r.call("GET", "/api/v1/radio")[1]["look_around"]["set_aside"] == ["b"]
        assert not in_use("SIM00002") and spawns(started, "SIM00002") == 1  # the ear's
    finally:
        r.close()


def test_a_band_watch_on_it_stops(started: Path, tmp_path: Path) -> None:
    walkies = {
        "id": "walkies",
        "name": "Walkies",
        "language": "en",
        "device": "b",
        "watch": "pmr446",
        "acknowledge": True,
    }
    b = {**B, "center_mhz": 445.75625}  # where it watches PMR446
    r = radio_app(tmp_path, stations(walkies, devices=(A, b)), ["valley", "walkies"])
    try:
        wait_for(lambda: r.app.running() == {"valley", "walkies"})
        assert set_aside(r, "b")["stopped"] == ["watch"]
        wait_for(lambda: r.app.running() == {"valley"})
        assert view(r, "walkies")["waiting_why"] == SAID_A.replace("A", "B", 1)
        assert sdr.find_device("SIM00002") is None
    finally:
        r.close()


def test_a_look_hands_the_stretch_of_a_receiver_set_aside_on_and_goes_on(
    two: Running,  # noqa: F811 (the fixture, imported above)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X is set aside while it sweeps: its stretch is handed on, Y sweeps every stretch, the
    look ends as done, and X isn't taken again."""
    real = S.scan_runs

    def held_open(serial, *a, **k):
        if serial == "SN0042":  # X's sweep never ends by itself
            k["cancel"].wait(30)
            raise S.Cancelled("stopped")
        return real(serial, *a, **k)

    monkeypatch.setattr(S, "scan_runs", held_open)
    assert two.call("POST", LOOK, {"groups": ["amateur"], "rds": False})[0] == 200
    wait_for(
        lambda: any(
            p["receiver"] == "x" and p["state"] == "sweeping"
            for p in two.call("GET", LOOK)[1]["look"]["runs"]
        )
    )
    out = set_aside(two, "x")
    assert out["stopped"] == ["look"] and out["receiver"]["state"] == "set_aside"
    job = done(two)
    assert job["phase"] == "done" and job["error"] is None, job
    assert [p["state"] for p in job["runs"] if p["receiver"] == "x"] == ["handed_on"]
    swept = [p for p in job["runs"] if p["state"] == "done"]
    assert {p["receiver"] for p in swept} == {"y"}
    assert job["runs_done"] == job["runs_total"] == len(swept)
    assert two.app.keeper.held_by("x") == keeper.SET_ASIDE
    look = two.call("GET", "/api/v1/radio")[1]["look_around"]
    assert (look["free"], look["set_aside"]) == (["y"], ["x"])
    # Deleted, it is forgotten: one added again under its id isn't set aside.
    assert two.call("DELETE", "/api/v1/receivers/x")[0] == 200
    assert two.app.keeper.held_by("x") is None and not sdr.is_set_aside("SN0042")
    assert "set_aside" not in (two.app.settings.get("device_overrides") or {}).get("x", {})


def test_the_dongle_layer_never_opens_one_set_aside() -> None:
    sdr.set_aside(["SIM00009"])
    with pytest.raises(ValueError, match="Receiver Z is set aside"):
        sdr.shared_device(SdrDevice("z", "SIM00009", 100_000_000, 20.0, 2_400_000))
    with pytest.raises(S.ScanError, match="set aside"):
        S.sweep("SIM00009", 88e6, 108e6)
    with pytest.raises(S.ScanError, match="set aside"):
        S.name_fm("SIM00009", [])
    sdr.set_aside(())
    assert not sdr.is_set_aside("SIM00009")


def test_rtl_sdr_is_ended_by_force_only_when_it_doesnt_let_go(
    started: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended = halts(monkeypatch)
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        monkeypatch.setattr(sdr.RtlSdrDevice, "wait_closed", lambda self, timeout: False)
        with caplog.at_level(logging.WARNING):
            set_aside(r, "a")
        assert ended == ["SIM00001"] and sdr.find_device("SIM00001") is None
        assert any("still held" in rec.getMessage() for rec in caplog.records)
    finally:
        r.close()


class Settings(dict):
    def update(self, mutate) -> None:  # type: ignore[override]
        mutate(self)


def test_taken_back_its_dongle_forgets_the_trouble_it_had_while_set_aside() -> None:
    import threading
    from types import SimpleNamespace

    device = SdrDevice("z", "SIM00009", 100_000_000, 20.0, 2_400_000)
    app = SimpleNamespace(
        settings=Settings(device_overrides={"z": {"set_aside": True}}),
        config=SimpleNamespace(devices=[device]),
        _lock=threading.RLock(),
    )
    k = keeper.Keeper(app)  # type: ignore[arg-type]
    try:
        k.guard()
        assert sdr.is_set_aside("SIM00009")
        sdr.note_trouble("SIM00009", sdr.BUSY)  # as when another program had it
        assert sdr.trouble_of("SIM00009") == sdr.BUSY
        assert k.set_aside("z", False)
        assert not sdr.is_set_aside("SIM00009") and sdr.trouble_of("SIM00009") is None
        assert app.settings["device_overrides"]["z"] == {}
    finally:
        k._unlisten()


def test_the_command_sets_it_aside_and_takes_it_back_through_the_running_serve(
    started: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tests.support.commands import held, run

    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    h = tmp_path / "h"
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with held(h, monkeypatch, url=f"{r.url}/"):
            code, out, err = run(capsys, h, "radio", "set-aside", "A")
            assert code == 0 and out.startswith("Receiver A is set aside: ")
            assert "`uv run wavescribe radio set-aside a --off`" in out
            assert "Ended there: its stations." in out
            assert r.app.keeper.held_by("a") == keeper.SET_ASIDE
            code, out, _ = run(capsys, h, "radio", "set-aside", "a", "--json")
            answer = json.loads(out)
            assert code == 0 and answer["receiver"]["state"] == "set_aside"
            assert answer["stopped"] == []  # set aside already
            code, out, _ = run(capsys, h, "radio", "set-aside", "a", "--off")
            assert (code, out) == (
                0,
                "Receiver A is Wavescribe's again: its stations come back to it.\n",
            )
            assert r.app.keeper.held_by("a") is None
            code, out, err = run(capsys, h, "radio", "set-aside", "z")
            assert (code, out) == (1, "") and "There is no receiver 'z'." in err
    finally:
        r.close()
