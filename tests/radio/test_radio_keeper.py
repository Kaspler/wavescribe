# SPDX-License-Identifier: Apache-2.0
"""Kept radio stations follow their receivers (radio/keeper.py), on a made-up sky heard through a
stand-in rtl_sdr: a move stops what it leaves and starts what it comes to, takes along what it
still hears without restarting it, answers with Undo, won't leave a pinned station unless told
to, and starts nothing while listening is paused."""

from __future__ import annotations

import time
import tomllib
from pathlib import Path

import pytest

from tests.support.live import tuner_read
from tests.support.radio import A, B, heard, radio_app, stations, view
from tests.support.radio import sky as sky  # a fixture
from tests.support.wait import wait_for
from wavescribe import admin
from wavescribe.app import UNCONFIRMED
from wavescribe.radio import keeper, service
from wavescribe.sources import sdr


def ids(listed: list[dict]) -> list[str]:
    return sorted(x["id"] for x in listed)


def test_a_move_stops_what_it_leaves_starts_what_it_comes_to_and_undo_brings_them_back(
    sky: Path, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        assert view(r, "river")["waiting"] == "no_receiver" and view(r, "river")["kept"]
        assert view(r, "valley")["written_by"] == "a" and view(r, "valley")["receiver"] == "any"
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)

        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200, moved  # no question first
        assert ids(moved["stopped"]) == ["hill", "valley"] and ids(moved["started"]) == ["river"]
        assert moved["undo"] == {"center_mhz": 92.0} and moved["receiver"]["center_mhz"] == 98.0
        assert moved["instead"]["id"] == "b"  # the free receiver could take Valley and Hill
        wait_for(lambda: r.app.running() == {"river"})
        wait_for(lambda: heard(r, "river") == "RIVER", 20)
        assert view(r, "valley")["kept"] and view(r, "valley")["waiting"] == "no_receiver"
        assert all(view(r, sid)["kept"] for sid in ("valley", "hill", "river"))  # none dropped

        status, back = r.call("POST", "/api/v1/receivers/a/undo")
        assert status == 200, back
        assert ids(back["started"]) == ["hill", "valley"] and ids(back["stopped"]) == ["river"]
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        wait_for(lambda: heard(r, "hill") == "HILL", 20)
    finally:
        r.close()


def test_a_station_the_receiver_still_hears_goes_along_without_restarting(
    sky: Path, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        before = r.app.pipeline._live["valley"]
        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 92.6})
        assert status == 200 and moved["stopped"] == [] and moved["started"] == []
        dev = sdr.find_device("SIM00001")
        assert dev is not None and dev.config.center_hz == 92_600_000
        assert r.app.pipeline._live["valley"] is before  # the same run: nothing torn down
        assert before.source.tuning.device.center_hz == 92_600_000
        # It hears Valley at its new offset: its RDS goes on decoding (the name alone is kept
        # from before the move).
        rds = before.source._rds
        groups = rds.info.groups
        wait_for(lambda: before.source._rds is rds and rds.info.groups > groups + 5, 20)
        assert heard(r, "valley") == "VALLEY" and dev.reconnects == 0
    finally:
        r.close()


def test_a_move_keeps_what_the_receiver_still_hears_where_another_hears_it_too(
    sky: Path, tmp_path: Path
) -> None:
    near = {**B, "center_mhz": 92.6}  # B hears Valley too
    r = radio_app(tmp_path, stations(devices=(A, near)), ["valley"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert view(r, "valley")["written_by"] == "a"
        before = r.app.pipeline._live["valley"]
        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 92.2})
        assert status == 200, moved
        assert moved["stopped"] == moved["started"] == moved["handed"] == [], moved
        assert moved["failed"] == []
        assert r.app.pipeline._live["valley"] is before  # not handed to B, not restarted
        assert before.source.tuning.device.id == "a"
        assert view(r, "valley")["written_by"] == "a"
    finally:
        r.close()


def test_a_move_hands_over_what_it_leaves_to_a_receiver_that_hears_it(
    sky: Path, tmp_path: Path
) -> None:
    near = {**B, "center_mhz": 92.6}
    r = radio_app(tmp_path, stations(devices=(A, near)), ["valley"])
    try:
        wait_for(lambda: view(r, "valley")["written_by"] == "a")
        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200 and moved["handed"] == [
            {"id": "valley", "name": "Valley", "to": "b"}
        ], moved
        assert moved["stopped"] == [] and moved["failed"] == []
        wait_for(lambda: view(r, "valley")["written_by"] == "b")
    finally:
        r.close()


@pytest.mark.parametrize(
    ("center", "status", "words"),
    [
        (98_000_000, 400, "looks like Hz"),
        (float("inf"), 400, "give a frequency in MHz"),
        (2000.0, 409, "tunes"),
        (0.3, 409, "long wave"),
        (98, 200, None),
        ("98", 400, "must be number, e.g. 145.5"),  # a number, not one in a string
        (True, 400, "must be number, e.g. 145.5"),
    ],
)
def test_a_move_takes_a_centre_in_mhz_that_the_receiver_tunes(
    sky: Path, tmp_path: Path, center: object, status: int, words: str | None
) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        got, answer = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": center})
        assert got == status, answer
        if words is None:
            assert answer["receiver"]["center_mhz"] == 98.0, answer
            return
        assert words in answer["error"], answer
        assert r.app.config.devices[0].center_hz == 92_000_000  # it stays
    finally:
        r.close()


def test_the_keeper_places_each_receiver_only_where_its_own_tuner_can_be_set(
    sky: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the keeper places by (a take-over, the assignment) knows each tuner once the
    dongle has said it: an E4000's gap included, not an R820T's range for all."""
    from wavescribe.radio.bandplan import R82XX, TUNERS

    monkeypatch.setenv("FAKE_RTL_TUNERS", "SIM00002=Elonics E4000")
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    try:
        tuner_read(r, "b", 145.5)  # B says so when it is first opened
        rs = {x.id: x for x in r.app.keeper.receivers(r.app.config)}
        gap = ((52_000_000, 1_100_000_000), (1_250_000_000, 2_200_000_000))
        assert rs["b"].tunes == TUNERS["E4000"].ranges == gap
        assert rs["a"].tunes == R82XX.ranges  # not said yet: as an R820T
        status, answer = r.call("POST", "/api/v1/receivers/b/move", {"center_mhz": 1175.0})
        assert status == 409 and "tunes" in answer["error"], answer  # a gap: refused, said
    finally:
        r.close()


def test_a_file_station_that_wants_a_confirmation_asks_for_it(sky: Path, tmp_path: Path) -> None:
    from wavescribe.app import UNCONFIRMED, ChangeError

    walkie = {"id": "walkie", "name": "Walkie", "mhz": 446.00625}  # named no receiver
    r = radio_app(tmp_path, stations(walkie), ["valley", "walkie"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})  # the rest of the file runs
        assert r.app.unavailable["walkie"] == UNCONFIRMED
        status, err = r.call("POST", "/api/v1/stations/walkie/start")
        assert status == 409 and err["code"] == "unconfirmed", err
        with pytest.raises(ChangeError) as refused:  # switching it on isn't confirming it
            r.app.update_station("walkie", {"disabled": False})
        assert refused.value.code == "acknowledge"
        assert r.app.unavailable["walkie"] == UNCONFIRMED
        with pytest.raises(ChangeError) as refused:  # nor is a tick sent with a change
            r.app.update_station("walkie", {"acknowledge": True})
        assert "confirms no kind of radio" in str(refused.value)
        assert "acknowledge" not in (r.app.settings.get("overrides") or {}).get("walkie", {})
        assert r.app.unavailable["walkie"] == UNCONFIRMED
        status, _ = r.call("POST", "/api/v1/stations/walkie/confirm", {})  # the kind's own call
        assert status == 200
        r.app.start_station("walkie")
        assert view(r, "walkie")["kept"] and view(r, "walkie")["waiting"] == "no_receiver"
    finally:
        r.close()


def test_an_unconfirmed_station_takes_any_change_but_being_switched_on(
    sky: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    walkie = {"id": "walkie", "name": "Walkie", "mhz": 446.00625}  # in the file
    r = radio_app(tmp_path, stations(walkie), ["valley"])
    try:
        status, added = r.call(
            "POST",
            "/api/v1/stations",
            {"id": "pmr", "name": "Handheld", "language": "de-DE", "mhz": [446.00625]},
        )
        assert status == 200 and added["kind"] == "sdr", added
        with caplog.at_level("WARNING"):  # each change reloads the settings
            for sid in ("walkie", "pmr"):
                assert r.app.unavailable[sid] == UNCONFIRMED and sid not in r.app.config_errors
                status, changed = r.call(
                    "POST",
                    f"/api/v1/stations/{sid}",
                    {"name": f"{sid} renamed", "language": "es-ES"},
                )
                assert status == 200 and changed["name"] == f"{sid} renamed", changed
                assert r.app.unavailable[sid] == UNCONFIRMED  # still off
                status, err = r.call("POST", f"/api/v1/stations/{sid}", {"disabled": False})
                assert status == 409 and err["code"] == "acknowledge", err
                assert (err["kind"], err["act"]) == ("private", "listen") and err["says"], err
                status, err = r.call("POST", f"/api/v1/stations/{sid}/start")
                assert status == 409 and err["code"] == "unconfirmed", err
        assert not [x for x in caplog.records if "not applied" in x.getMessage()]
        status, _ = r.call("POST", "/api/v1/stations/pmr/confirm", {})  # its own call
        assert status == 200 and r.app.unavailable.get("pmr") != UNCONFIRMED
        assert not r.app.config.get("pmr").disabled  # on: it waits for a receiver now
    finally:
        r.close()


def test_a_move_while_paused_says_no_failure_of_before(sky: Path, tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        r.app.keeper.failed = {"valley": "an old failure"}
        r.app.pause()
        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200 and moved["paused"] and moved["failed"] == [], moved
    finally:
        r.close()


def test_a_stream_started_on_the_page_that_becomes_radio_is_still_on(
    sky: Path, tmp_path: Path
) -> None:
    import numpy as np

    from tests.support.pipeline import HeldSource
    from wavescribe.sources import open_source

    def source(s):
        return open_source(s) if s.sdr is not None else HeldSource(s.id, np.zeros(1600, "f4"))

    r = radio_app(tmp_path, stations(), [], source_factory=source)
    try:
        r.app.add_station(
            {
                "id": "web",
                "name": "Web",
                "language": "de-DE",
                "stream": "http://example.invalid/web",
            },
            start=True,
        )
        wait_for(lambda: r.app.running() == {"web"})
        r.app.update_station("web", {"stream": None, "fm_mhz": [92.4]})
        wait_for(lambda: view(r, "web")["written_by"] == "a", 20)
        assert view(r, "web")["kind"] == "sdr" and view(r, "web")["kept"]
        wait_for(lambda: heard(r, "web") == "VALLEY", 20)
    finally:
        r.close()


def test_a_pinned_station_keeps_its_receiver_unless_moved_anyway(sky: Path, tmp_path: Path) -> None:
    pinned = {"id": "lake", "name": "Lake", "fm_mhz": 92.4, "device": "a"}
    raw = stations(pinned)
    raw["station"] = [s for s in raw["station"] if s["id"] != "valley"]
    r = radio_app(tmp_path, raw, ["lake", "hill"])
    try:
        wait_for(lambda: r.app.running() == {"lake", "hill"})
        assert view(r, "lake")["pinned"] == "a" and view(r, "hill")["pinned"] is None
        status, err = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 409 and err["code"] == "pinned", err
        assert ids(err["pinned"]) == ["lake"] and "Lake" in err["error"]
        # For a caller given only another kind, Lake, broadcast radio, is no name.
        with pytest.raises(service.RadioError) as other:
            admin.move_receiver(r.app, "a", 98.0, kinds=frozenset({"amateur"}))
        assert (other.value.code, other.value.extra["pinned"]) == ("pinned", [])
        assert str(other.value) == (
            "Receiver A stays where it is: moving it stops a station, pinned to it. Move it "
            "anyway, or unpin it first."
        )
        assert r.app.config.devices[0].center_hz == 92_000_000
        assert r.app.running() == {"lake", "hill"}

        status, moved = r.call(
            "POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0, "force": True}
        )
        assert status == 200 and ids(moved["stopped"]) == ["hill", "lake"]
        wait_for(lambda: r.app.running() == set())
        assert view(r, "lake")["kept"] and view(r, "lake")["waiting"] == "no_receiver"
    finally:
        r.close()


def test_a_move_while_paused_starts_nothing_until_resume(sky: Path, tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        r.app.pause()
        assert r.app.running() == set()
        status, moved = r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})
        assert status == 200 and moved["paused"] and ids(moved["started"]) == ["river"]
        time.sleep(1.0)
        assert r.app.running() == set() and sdr.find_device("SIM00001") is None
        r.app.resume()
        wait_for(lambda: r.app.running() == {"river"})
        wait_for(lambda: heard(r, "river") == "RIVER", 20)
        assert "valley" not in r.app.running() and view(r, "valley")["kept"]
    finally:
        r.close()


def test_the_place_is_written_once_the_receiver_rests_there(
    sky: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keeper, "REST_S", 0.3)
    r = radio_app(tmp_path, stations(), [])
    path = tmp_path / "node" / "ui.toml"

    def saved() -> float | None:
        data = tomllib.loads(path.read_text()) if path.exists() else {}
        return data.get("device_overrides", {}).get("a", {}).get("center_mhz")

    try:
        for mhz in (93.0, 94.0, 95.0):
            assert r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": mhz})[0] == 200
        assert r.app.settings.get("device_overrides")["a"]["center_mhz"] == 95.0
        assert saved() is None  # not yet: it has only just come there
        wait_for(lambda: saved() == 95.0, 3)
        r.app.keeper.close()
        assert r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 96.0})[0] == 200
        assert saved() == 96.0  # closing: written at once, not after a timer that may not come
    finally:
        r.close()


def test_a_kept_station_stays_in_the_feeds_list_while_it_waits(sky: Path, tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"})
        assert r.call("POST", "/api/v1/receivers/a/move", {"center_mhz": 98.0})[0] == 200
        wait_for(lambda: r.app.running() == set())
        status, listed = r.call("GET", "/feed/v1/stations")
        assert status == 200
        rows = {s["id"]: s for s in (listed["stations"] if isinstance(listed, dict) else listed)}
        assert rows["valley"]["running"] is False and rows["valley"]["kind"] == "sdr"
    finally:
        r.close()


def test_a_receiver_notes_each_rtl_sdr_it_starts_as_its_own(sky, tmp_path: Path) -> None:
    from wavescribe.radio.holders import _started_here

    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        proc = r.app.pipeline._live["valley"].source._device._proc
        assert proc is not None and _started_here(proc.pid)
    finally:
        r.close()


def test_a_receivers_own_stations_are_named_wherever_they_run_now(
    sky: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing a receiver is refused while a station is its own, wherever that station runs or
    waits now (another receiver may be covering it): ``assigned`` names those, so the page can
    say what Remove takes with it; ``stations`` stays what is listed under the receiver."""
    peak = {"id": "peak", "name": "Peak", "fm_mhz": 92.4, "device": "b"}
    r = radio_app(tmp_path, stations(peak, devices=(A, B)), [])
    try:
        monkeypatch.setattr(r.app.keeper, "listed_on", lambda running: {"peak": "a"})
        status, got = r.call("GET", "/api/v1/receivers")
        assert status == 200
        devices = {d["id"]: d for d in got["devices"]}
        assert [s["id"] for s in devices["a"]["stations"]] == ["peak"]
        assert devices["b"]["stations"] == [] and devices["a"]["assigned"] == []
        assert devices["b"]["assigned"] == [{"id": "peak", "name": "Peak", "origin": "file"}]
    finally:
        r.close()
