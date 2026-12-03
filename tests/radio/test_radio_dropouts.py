# SPDX-License-Identifier: Apache-2.0
"""A receiver that drops out, on the stand-in rtl_sdr (FAKE_RTL_PLUG): unplugged while it
writes, held by another program, or open and sending nothing. Its kept stations go to a free
receiver or wait with the reason said, it is tried again calmly, and when it comes back what
still waits for it returns. Nothing crashes and nothing loops."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import pytest

from tests.radio.test_radio_claims import power  # noqa: F401
from tests.radio.test_radio_keeper import (  # noqa: F401 (sky: a fixture)
    A,
    B,
    heard,
    radio_app,
    sky,
    stations,
    view,
)
from tests.support.fakes.clock import FakeClock
from tests.support.wait import ticking, wait_for
from wavescribe.radio import holders
from wavescribe.sources import sdr


@pytest.fixture
def plug(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """``plug(serial, what)``: what the dongle does from now on ("missing", "busy", "stall",
    or "" for as normal). A dongle that can't run is tried every second, so that the tests take
    seconds. A stall is noticed after ``STALL_S`` as in use: the stand-in's start (Python and
    its imports) takes seconds on a busy machine, and a shorter wait cuts every start short."""
    started = request.getfixturevalue("sky")  # the stand-in rtl_sdr: its starts
    folder = tmp_path / "plug"
    folder.mkdir()
    monkeypatch.setenv("FAKE_RTL_PLUG", str(folder))
    monkeypatch.setattr(sdr, "TROUBLE_RETRY_S", 1.0)

    def set_plug(serial: str, what: str) -> None:
        (folder / serial).write_text(what)

    set_plug.spawns = started  # type: ignore[attr-defined]
    return set_plug


def spawns(path: Path, serial: str) -> int:
    """How many times rtl_sdr was started on the dongle ``serial``."""
    lines = path.read_text().splitlines() if path.exists() else []
    return sum(f"-d {serial} " in line for line in lines)


def trouble(r, device_id: str) -> str | None:
    return next(d for d in r.app.radio.receivers() if d["id"] == device_id)["trouble"]


def test_unplugged_while_writing_a_free_receiver_takes_its_stations_over(
    plug, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    usb = {"SIM00001": None, "SIM00002": None}  # macOS's USB registry: nothing else holds them
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(usb))
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        plug("SIM00001", "missing")
        del usb["SIM00001"]
        wait_for(lambda: view(r, "valley")["written_by"] == "b", 20)
        wait_for(lambda: heard(r, "valley") == "VALLEY" and heard(r, "hill") == "HILL", 20)
        b = next(d for d in r.app.config.devices if d.id == "b")
        assert 91_500_000 < b.center_hz < 93_500_000  # sent where it hears them both
        assert "b" not in r.app.keeper.last  # the keeper's move: nothing of the person's to undo
        assert r.app.settings.get("device_overrides")["b"]["center_mhz"] == b.center_hz / 1e6
        # Nothing waits for A any more: its trouble stays until a try works (it never reads as
        # free meanwhile), and while the registry doesn't list it, it isn't opened at all.
        tried = spawns(plug.spawns, "SIM00001")
        time.sleep(2.5)
        assert spawns(plug.spawns, "SIM00001") == tried and trouble(r, "a") == "unplugged"
        assert r.app.running() == {"valley", "hill"}
    finally:
        r.close()


def test_unplugged_with_no_receiver_to_take_over_they_wait_and_come_back(
    plug, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        before = spawns(plug.spawns, "SIM00001")
        with caplog.at_level(logging.DEBUG):
            plug("SIM00001", "missing")
            wait_for(lambda: r.app.running() == set(), 20)
            valley = view(r, "valley")
            assert valley["kept"] and valley["waiting"] == "unplugged"
            assert valley["waiting_why"] == "Receiver A isn't plugged in."
            assert trouble(r, "a") == "unplugged"
            time.sleep(3.0)  # tried again calmly: about once a second here, not in a loop
            tries = spawns(plug.spawns, "SIM00001") - before
            assert 2 <= tries <= 7
        # Said once, not at each try (a busy machine may also stall it first: said apart).
        said = [
            rec
            for rec in caplog.records
            if rec.getMessage() == "receiver_trouble" and rec.fields["trouble"] == "unplugged"
        ]  # type: ignore[attr-defined]
        assert len(said) == 1 and said[0].levelno == logging.WARNING
        since = caplog.records[caplog.records.index(said[0]) :]  # this spell of trouble
        loud = [
            rec
            for rec in since
            if rec.levelno >= logging.WARNING and rec.getMessage() == "source_reconnect"
        ]
        assert len(loud) <= 1

        plug("SIM00001", "")  # plugged in again (by its serial: any port)
        wait_for(lambda: r.app.running() == {"valley", "hill"}, 20)
        wait_for(lambda: heard(r, "hill") == "HILL", 20)
        assert r.app.config.devices[0].center_hz == 92_000_000  # its saved place
        assert trouble(r, "a") is None and view(r, "valley")["waiting"] is None
    finally:
        r.close()


def logged(records: list[logging.LogRecord], name: str) -> list[logging.LogRecord]:
    """The records of event ``name`` that the JSON log keeps (info and above)."""
    return [rec for rec in records if rec.getMessage() == name and rec.levelno >= logging.INFO]


def rtl_words(records: list[logging.LogRecord]) -> list[str]:
    """rtl_sdr's own lines that the JSON log keeps."""
    return [rec.fields["stderr"] for rec in logged(records, "rtl_sdr")]  # type: ignore[attr-defined]


def ends(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    """Every run's end, the quiet ones (a try that never sent samples) included."""
    return [rec for rec in records if rec.getMessage() == "source_disconnect"]


@pytest.mark.parametrize(("what", "trouble"), [("missing", "unplugged"), ("busy", "busy")])
def test_a_long_wait_is_logged_when_it_starts_hourly_and_when_it_ends_not_at_each_try(
    plug,
    what: str,
    trouble: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unplugged while it runs, or held by another program from the start: its stations wait
    while the dongle is tried about once a second here (every 10 s for real), and an hour is
    3 s. rtl_sdr's words are copied once, the same words at the next tries only counted; no try
    that never sent samples is said to connect or end; the trouble is said once, again each
    "hour" with the tries counted, and its end once. The log records come from the readers'
    own threads, so it waits for them rather than for a fixed time: a slow machine only makes
    it take longer. It listens from before the app starts, so a first run's words said while
    the app is still starting are heard too."""
    monkeypatch.setattr(sdr, "STILL_S", 3.0)
    monkeypatch.setenv("FAKE_RTL_SERIALS", "SIM00001,SIM00002")  # rtl_sdr lists both each try
    began = time.monotonic()  # the trouble starts no earlier (busy: from the start)
    if what == "busy":
        plug("SIM00001", "busy")
    caplog.set_level(logging.DEBUG)  # before the app starts: its first run's words are heard
    r = radio_app(tmp_path, stations(), ["valley", "hill"])
    try:
        if what == "missing":
            wait_for(lambda: heard(r, "valley") == "VALLEY", 60)
            # A first run's words are said: the dongles found, and which tuner it has.
            wait_for(
                lambda: (
                    "Found 2 device(s):" in rtl_words(caplog.records)
                    and logged(caplog.records, "sdr_tuner")
                ),
                60,
            )
            caplog.clear()
            began = time.monotonic()
            plug("SIM00001", what)
        wait_for(lambda: r.app.running() == set() and view(r, "valley")["waiting"], 60)
        before, start = spawns(plug.spawns, "SIM00001"), time.monotonic()
        # Seven seconds of waiting and five tries at least: longer where the machine is slow.
        wait_for(
            lambda: (
                time.monotonic() - start >= 7.0 and spawns(plug.spawns, "SIM00001") - before >= 5
            ),
            120,
        )
        tries = spawns(plug.spawns, "SIM00001") - before
        # Every one of those tries has said its end before the log is read.
        wait_for(lambda: len(ends(caplog.records)) > tries, 60)
        out = list(caplog.records)
        elapsed = time.monotonic() - began
        tried = spawns(plug.spawns, "SIM00001") - before  # by the time the log was read
        plug("SIM00001", "")
        wait_for(lambda: r.app.running() == {"valley", "hill"}, 60)
        wait_for(lambda: logged(caplog.records, "source_connect"), 60)
        assert tries >= 5
        # Each of rtl_sdr's lines once at most, however many tries said it; the rest counted.
        words = rtl_words(out)
        assert len(words) == len(set(words)) and len(words) <= 8, words
        quiet = [
            rec for rec in out if rec.getMessage() == "rtl_sdr" and rec.levelno == logging.DEBUG
        ]
        assert len(quiet) >= 3 * tries
        # Only a run that sent samples is said to end (the one unplugged); no try connects.
        assert logged(out, "source_connect") == []
        ended = [rec.fields["reason"] for rec in logged(out, "source_disconnect")]  # type: ignore[attr-defined]
        assert ended == (["eof"] if what == "missing" else [])
        assert len(ends(out)) > tries
        assert len(logged(out, "source_reconnect")) == len(ended)  # that run's drop
        # Said when it starts (a busy machine may stall it first: said apart) ...
        said = [rec.fields["trouble"] for rec in logged(out, "receiver_trouble")]  # type: ignore[attr-defined]
        assert said in ([trouble], ["stalled", trouble]), said
        # ... once an "hour" while it lasts (never at each try), with the tries since it began ...
        still = [rec.fields for rec in logged(out, "receiver_still")]  # type: ignore[attr-defined]
        hours = elapsed // sdr.STILL_S  # whole "hours" since it began, at most
        assert 1 <= len(still) <= hours + 1 and len(still) < tries, (still, elapsed)
        assert {x["trouble"] for x in still} == {trouble} and still[-1]["device"] == "a"
        assert 2 <= still[-1]["tries"] <= tried + 2 and still[-1]["since"] < time.time() - 2
        # ... and when it ends, once.
        back = [rec.fields for rec in logged(caplog.records, "receiver_back")]  # type: ignore[attr-defined]
        assert len(back) == 1 and back[0]["was"] == trouble and back[0]["tries"] >= tries
        # The first run that opened it says its tuner: here the first after the wait.
        assert bool(logged(caplog.records, "sdr_tuner")) == (what == "busy")
    finally:
        r.close()


def listed_under(r, sid: str) -> list[str]:
    """The receivers Radio lists station ``sid`` under."""
    return [d["id"] for d in r.app.radio.receivers() if any(s["id"] == sid for s in d["stations"])]


def test_a_station_waiting_on_two_receivers_is_named_alike_everywhere(plug, tmp_path: Path) -> None:
    """Pinned to A, written by B while A is out, then B pulled too: the sentence, the
    station's ``waiting_on`` and Radio all name the same receiver (its pin)."""
    config = stations(devices=(A, B))
    for st in config["station"]:
        if st["id"] in ("valley", "hill"):
            st["device"] = "a"
    r = radio_app(tmp_path, config, ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        plug("SIM00001", "missing")
        wait_for(lambda: view(r, "valley")["written_by"] == "b", 20)
        assert listed_under(r, "valley") == ["b"] and view(r, "valley")["waiting_on"] is None
        plug("SIM00002", "missing")
        wait_for(lambda: r.app.running() == set() and view(r, "valley")["waiting"], 20)
        # They wait: not handed from one receiver that can't run to the other and back.
        before = spawns(plug.spawns, "SIM00001") + spawns(plug.spawns, "SIM00002")
        time.sleep(3.0)
        assert r.app.running() == set()
        assert spawns(plug.spawns, "SIM00001") + spawns(plug.spawns, "SIM00002") - before <= 10
        for sid in ("valley", "hill"):
            v = view(r, sid)
            assert v["waiting"] == "unplugged" and v["waiting_on"] == "a"
            assert v["waiting_why"] == "Receiver A isn't plugged in."
            assert listed_under(r, sid) == ["a"]
    finally:
        r.close()


def test_a_pinned_station_comes_back_when_its_receiver_is_back(
    plug, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A receiver nothing waits for is looked at again by the server whoever looks: from the
    USB registry while it isn't there or another program has it (never opened then), and
    tried once it is there and free. A station pinned to it comes back, and so does one not
    pinned that the receiver sent to cover wrote meanwhile (a cover is temporary)."""
    usb = {"SIM00001": None, "SIM00002": None}
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(usb))
    config = stations(devices=(A, B))
    config["station"][0]["device"] = "a"  # valley; hill stays on any receiver
    r = radio_app(tmp_path, config, ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        plug("SIM00001", "missing")
        del usb["SIM00001"]
        wait_for(lambda: view(r, "valley")["written_by"] == "b", 20)
        tried = spawns(plug.spawns, "SIM00001")
        usb["SIM00001"] = {"pid": 4321, "program": "sdrpp"}  # back, but another program has it
        wait_for(lambda: trouble(r, "a") == "busy", 10)
        time.sleep(1.5)
        assert spawns(plug.spawns, "SIM00001") == tried  # neither state opened it
        assert view(r, "valley")["written_by"] == "b"
        plug("SIM00001", "")
        usb["SIM00001"] = None  # the other program let go
        wait_for(lambda: view(r, "valley")["written_by"] == "a", 20)
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert trouble(r, "a") is None
        wait_for(lambda: view(r, "hill")["written_by"] == "a", 20)  # home too, though unpinned
        assert centre(r, "b") == 145_000_000  # and B, sent to cover them, went back
    finally:
        r.close()


def test_a_receiver_stations_wait_for_isnt_opened_while_the_registry_says_it_cant_run(
    plug, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing takes its stations over, so they wait for it: while macOS's USB registry plainly
    says it is gone, then held by another program, it is looked at there calmly and never
    opened (the change of trouble said, the looks counted); once the registry has it there and
    free, it is tried, and its stations come back."""
    monkeypatch.setattr(sdr, "STILL_S", 2.0)
    usb: dict[str, object] = {"SIM00001": None}
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(usb))
    r = radio_app(tmp_path, stations(), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            del usb["SIM00001"]
            plug("SIM00001", "missing")
            wait_for(lambda: r.app.running() == set() and view(r, "valley")["waiting"], 20)
            assert view(r, "valley")["waiting"] == "unplugged"
            tried = spawns(plug.spawns, "SIM00001")
            time.sleep(2.5)  # about two retries' time here
            assert spawns(plug.spawns, "SIM00001") == tried
            usb["SIM00001"] = {"pid": 4321, "program": "sdrpp"}  # back, but another program has it
            wait_for(lambda: view(r, "valley")["waiting"] == "held", 10)
            assert trouble(r, "a") == "busy"
            time.sleep(2.5)
            assert spawns(plug.spawns, "SIM00001") == tried
        said = [
            (rec.fields["trouble"], rec.fields.get("seen"))  # type: ignore[attr-defined]
            for rec in caplog.records
            if rec.getMessage() == "receiver_trouble"
        ]
        assert said[-2:] == [("unplugged", None), ("busy", "usb")], said  # by rtl_sdr, then usb
        still = [
            rec.fields
            for rec in caplog.records  # type: ignore[attr-defined]
            if rec.getMessage() == "receiver_still"
        ]
        assert still and still[-1]["trouble"] == "busy" and still[-1]["tries"] == 0
        assert still[-1]["looks"] >= 1
        plug("SIM00001", "")
        usb["SIM00001"] = None  # the other program let go
        wait_for(lambda: r.app.running() == {"valley", "hill"}, 20)
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert trouble(r, "a") is None
    finally:
        r.close()


def test_a_receiver_another_program_holds_is_waited_for_calmly(plug, tmp_path: Path) -> None:
    plug("SIM00001", "busy")
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: view(r, "valley")["waiting"] == "held", 20)
        assert view(r, "valley")["waiting_why"] == "Receiver A is in use by another program."
        assert r.app.running() == set() and trouble(r, "a") == "busy"
        before = spawns(plug.spawns, "SIM00001")
        time.sleep(3.0)
        assert 2 <= spawns(plug.spawns, "SIM00001") - before <= 7
        plug("SIM00001", "")  # the other program let go
        wait_for(lambda: r.app.running() == {"valley"}, 20)
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
    finally:
        r.close()


def test_a_stalled_pipe_is_restarted_and_said_once(
    plug, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Heard from the start: a busy machine may stall the first run before it sends anything
    # (said at WARNING), and the "back" that ends that spell is said at INFO.
    caplog.set_level(logging.INFO)
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        live = r.app.pipeline._live["valley"]
        with caplog.at_level(logging.INFO):
            plug("SIM00001", "stall")
            wait_for(lambda: trouble(r, "a") == "stalled", 10)
            stalled = spawns(plug.spawns, "SIM00001")
            wait_for(lambda: spawns(plug.spawns, "SIM00001") > stalled + 1, 15)  # restarted
            # Said once while it stays stalled, however often its pipe is restarted (a busy
            # machine may stall it for a moment before: that spell ended with "back").
            said = [
                rec.fields.get("trouble", "back")  # type: ignore[attr-defined]
                for rec in caplog.records
                if rec.getMessage() in ("receiver_trouble", "receiver_back")
            ]
            spell = said[len(said) - said[::-1].index("back") :] if "back" in said else said
            assert spell == ["stalled"], said
            plug("SIM00001", "")
            wait_for(lambda: trouble(r, "a") is None, 15)
        # The station was never stopped: the same run goes on, and hears again.
        assert r.app.pipeline._live["valley"] is live
        after = time.time()
        wait_for(lambda: (live.source.health.last_data_at or 0) > after, 15)
    finally:
        r.close()


def test_a_free_receiver_that_cant_run_says_why_and_is_tried_calmly(plug, tmp_path: Path) -> None:
    from tests.radio.test_radio_waterfall import waterfall

    plug("SIM00002", "missing")
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    try:
        wait_for(lambda: waterfall(r, "b")["trouble"] == "unplugged", 10)
        before, polls = spawns(plug.spawns, "SIM00002"), 0
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:  # the page keeps asking, three times a second
            w = waterfall(r, "b")
            assert w["rows"] == []  # nothing comes from a dongle that isn't there
            polls += 1
            time.sleep(0.3)
        assert spawns(plug.spawns, "SIM00002") - before <= 5 < polls  # not once a look
        plug("SIM00002", "")  # plugged in: the next try opens it
        wait_for(lambda: waterfall(r, "b")["rows"] != [], 20)
        w = waterfall(r, "b")
        assert w["viewing"] and w["trouble"] is None
    finally:
        r.close()


def test_a_looked_at_receiver_says_its_kept_trouble_between_tries_too(
    plug, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The waterfall's answer says what the radio view says: a trouble kept until the dongle
    sends samples, not None while its view waits to try it again."""
    monkeypatch.setattr(sdr, "TROUBLE_RETRY_S", 1.0)
    plug("SIM00002", "missing")
    r = radio_app(tmp_path, stations(devices=(A, B)), [])
    try:
        said = []
        deadline = time.monotonic() + 4  # several tries of the view, and the waits between
        while time.monotonic() < deadline:
            said.append(r.app.views.waterfall("b")["trouble"])
            time.sleep(0.2)
        assert set(said[3:]) == {"unplugged"}, said  # the first look opens it: not known yet
        assert trouble(r, "b") == "unplugged"
        plug("SIM00002", "")
        wait_for(lambda: r.app.views.waterfall("b")["trouble"] is None, 15)
        assert trouble(r, "b") is None
    finally:
        r.close()


def how(r, path: str = "/api/hello", key: str | None = None, **headers: str) -> tuple:
    """``(state, problem)`` as an answer says them (under ``key`` for /api/state's status)."""
    status, got = r.call("GET", path, headers=headers)
    assert status == 200, got
    got = got[key] if key else got
    return got["state"], got["problem"]


def test_while_every_station_waits_hello_status_and_the_page_say_why(plug, tmp_path: Path) -> None:
    """Nothing runs, so hello's ``problem`` (the Mac app's menu), Health's status and the
    page's status say the waiting sentence; a station that waits while others run is no
    problem. River waits all along: receiver A doesn't hear it where it is. On the app's clock,
    moved by the test."""
    clock = FakeClock(now=time.time())
    r = radio_app(tmp_path, stations(), ["valley", "hill", "river"], clock)
    r.app.hub.clock = clock.monotonic  # how long a problem has lasted, too

    def until(cond, timeout: float = 20) -> None:
        wait_for(ticking(clock, cond), timeout)

    try:
        until(lambda: heard(r, "valley") == "VALLEY")
        assert view(r, "river")["waiting"] == "no_receiver"
        until(lambda: how(r) == ("listening", None))
        plug("SIM00001", "missing")
        until(lambda: r.app.running() == set() and how(r)[0] == "problem")
        river = view(r, "river")["waiting_why"]
        assert river and river != "Receiver A isn't plugged in."
        several = ("problem", "Receiver A isn't plugged in (and 1 more).")
        assert how(r) == several and r.call("GET", "/api/hello")[1]["listening"] == 0
        assert how(r, "/api/manage/status") == several
        assert how(r, "/api/state", "status") == several
        # Another machine reads the stations it may see: these broadcast ones (held on its own
        # clock: said once it has lasted 5 s there too).
        until(lambda: how(r, **{"X-Forwarded-For": "192.0.2.7"}) == several)

        assert r.call("POST", "/api/manage/stations/river/stop")[0] == 200
        one = ("problem", "Receiver A isn't plugged in.")  # Valley's and Hill's, said once
        assert how(r) == one and how(r, "/api/manage/status") == one
        assert how(r, "/api/state", "status") == one
        # The person's own scan or hand tuner having the receiver is no problem.
        r.app.keeper.held_by = lambda rid: "a scan" if rid == "a" else None  # type: ignore[method-assign]
        until(lambda: how(r) == ("listening", None))  # said gone 2 s on
        del r.app.keeper.held_by
        until(lambda: how(r) == one)  # said again once it has lasted 5 s

        plug("SIM00001", "")  # plugged in again: they run, and it clears
        until(lambda: r.app.running() == {"valley", "hill"})
        until(lambda: how(r) == ("listening", None))
        assert how(r, "/api/manage/status") == ("listening", None)
        assert how(r, "/api/state", "status") == ("listening", None)
    finally:
        r.close()


# -- a receiver sent to cover goes back where it was -------------------------------------------

C = {"id": "c", "serial": "SIM00003", "center_mhz": 120.3, "gain_db": 20}


def pinned_to_a(*more: dict, devices: tuple[dict, ...]) -> dict:
    """Valley and Hill pinned to receiver A, so they go home to it when it is back."""
    config = stations(*more, devices=devices)
    for st in config["station"]:
        if st["id"] in ("valley", "hill"):
            st["device"] = "a"
    return config


def centre(r, device_id: str) -> int:
    return next(d for d in r.app.config.devices if d.id == device_id).center_hz


def covering(r, device_id: str) -> dict | None:
    """What both radio views say of a receiver sent to cover (they say the same)."""
    radio = r.call("GET", "/api/manage/radio")[1]["receivers"]
    devices = r.call("GET", "/api/manage/receivers")[1]["devices"]
    said = [next(d for d in rows if d["id"] == device_id)["covering"] for rows in (radio, devices)]
    assert said[0] == said[1], said
    return said[0]


def returned(caplog: pytest.LogCaptureFixture) -> list[dict]:
    return [
        rec.fields
        for rec in caplog.records  # type: ignore[attr-defined]
        if rec.getMessage() == "kept_returned"
    ]


def written_by(r, device_id: str, *sids: str) -> bool:
    return all(view(r, sid)["written_by"] == device_id for sid in sids)


@pytest.fixture
def usb(monkeypatch: pytest.MonkeyPatch) -> dict:
    """macOS's USB registry as the keeper reads it: the made-up dongles, nothing holding them."""
    listed: dict = {"SIM00001": None, "SIM00002": None, "SIM00003": None}
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: dict(listed))
    return listed


def unplug(plug, usb: dict, serial: str) -> None:
    plug(serial, "missing")
    usb.pop(serial, None)


def plug_in(plug, usb: dict, serial: str) -> None:
    plug(serial, "")
    usb[serial] = None


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "not-pinned"])
def test_a_receiver_sent_to_cover_goes_back_once_the_stations_go_home(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture, pinned: bool
) -> None:
    """A cover is temporary: once A runs again and hears them, the stations go home to it,
    pinned to it or not, and B goes back where it was."""
    config = pinned_to_a(devices=(A, B)) if pinned else stations(devices=(A, B))
    r = radio_app(tmp_path, config, ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert covering(r, "b") is None
        with caplog.at_level(logging.INFO):
            unplug(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
            assert 91_500_000 < centre(r, "b") < 93_500_000
            assert covering(r, "b") == {"for": "a", "back_to_mhz": 145.0}
            saved = r.app.settings.get("device_overrides")["b"]  # kept for a restart
            assert saved["covering_from_mhz"] == 145.0 and saved["covering_for"] == ["a"]
            plug_in(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            # In the same go: B writes nothing any more, so it went back where it was.
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert returned(caplog) == [{"receiver": "b", "center_mhz": 145.0}]
        assert r.app.settings.get("device_overrides")["b"] == {"center_mhz": 145.0}
        wait_for(lambda: heard(r, "hill") == "HILL", 20)
    finally:
        r.close()


def hold(plug, usb: dict, serial: str) -> None:
    """Another program opens the dongle (a test tool, say): rtl_sdr can't open it, and the USB
    registry names the program."""
    plug(serial, "busy")
    usb[serial] = {"pid": 4321, "program": "rtl_test"}


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "not-pinned"])
def test_a_receiver_another_program_holds_is_covered_until_the_program_lets_go(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture, pinned: bool
) -> None:
    """A kept station comes first, whatever keeps its receiver from running. Another program
    holds A from the start: a free receiver is sent to cover it, as for an unplugged one,
    pinned or not, and A isn't opened while the registry names the program. Once the program
    lets go, the stations go home to A and B goes back where it was."""
    hold(plug, usb, "SIM00001")
    config = pinned_to_a(devices=(A, B)) if pinned else stations(devices=(A, B))
    with caplog.at_level(logging.INFO):
        r = radio_app(tmp_path, config, ["valley", "hill"])
        try:
            wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
            assert trouble(r, "a") == "busy"
            assert 91_500_000 < centre(r, "b") < 93_500_000
            assert covering(r, "b") == {"for": "a", "back_to_mhz": 145.0}
            assert [f.fields["receiver"] for f in taken_over(caplog)] == ["b"]  # type: ignore[attr-defined]
            assert view(r, "valley")["waiting"] is None and "b" not in r.app.keeper.last
            wait_for(lambda: heard(r, "valley") == "VALLEY" and heard(r, "hill") == "HILL", 20)
            tried = spawns(plug.spawns, "SIM00001")
            time.sleep(2.5)  # about two retries' time here
            assert spawns(plug.spawns, "SIM00001") == tried and written_by(r, "b", "valley")

            plug_in(plug, usb, "SIM00001")  # the other program let go
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert returned(caplog) == [{"receiver": "b", "center_mhz": 145.0}]
            assert r.app.keeper.covering == {} and trouble(r, "a") is None
            wait_for(lambda: heard(r, "hill") == "HILL", 20)
        finally:
            r.close()


def test_an_idle_receiver_another_program_holds_is_never_sent_to_cover(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Another program holds A, and idle B too: the registry, asked before a cover is sent,
    says so of B, so C is sent, once, and B is never opened."""
    hold(plug, usb, "SIM00001")
    hold(plug, usb, "SIM00002")
    with caplog.at_level(logging.INFO):
        r = radio_app(tmp_path, stations(devices=(A, B, C)), ["valley", "hill"])
        try:
            wait_for(lambda: written_by(r, "c", "valley", "hill"), 20)
            assert [f.fields["receiver"] for f in taken_over(caplog)] == ["c"]  # type: ignore[attr-defined]
            assert trouble(r, "b") == "busy" and spawns(plug.spawns, "SIM00002") == 0
            assert covering(r, "b") is None
            assert covering(r, "c") == {"for": "a", "back_to_mhz": 120.3}
        finally:
            r.close()


@pytest.mark.parametrize("by", ["the hand tuner", "a scan"])
def test_stations_our_own_hand_tuner_or_scan_pauses_are_not_covered(
    plug,
    usb: dict,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    request: pytest.FixtureRequest,
    by: str,
) -> None:
    """Taking A elsewhere by hand, or scanning with it, pauses its stations on purpose and
    briefly: they wait for A, B stays where it is, and they come back to A after."""
    if by == "a scan":
        request.getfixturevalue("power")  # the stand-in rtl_power, sweeping until cancelled
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            if by == "a scan":
                scan = {"device": "a", "start_mhz": 97.0, "stop_mhz": 99.0, "pause": True}
                r.app.radio.start_scan(scan)
            else:
                status, tuned = r.call("POST", "/api/manage/live/a", {"mhz": 98.3, "pause": True})
                assert status == 200 and tuned["center_mhz"] != 92.0, tuned
            wait_for(lambda: r.app.running() == set(), 10)
            r.app.keeper.reconcile()  # as any change would
            time.sleep(1.5)
            for sid in ("valley", "hill"):
                assert view(r, sid)["waiting"] == "held" and view(r, sid)["waiting_on"] == "a"
            assert view(r, "valley")["waiting_why"] == f"Receiver A is used by {by}."
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert taken_over(caplog) == [] and r.app.keeper.covering == {}
            if by == "a scan":
                r.app.radio.cancel_scan()
                r.app.radio.wait_scan(10)
            else:
                assert r.call("DELETE", "/api/manage/live/a")[0] == 200
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            time.sleep(1.0)
            assert taken_over(caplog) == [] and centre(r, "b") == 145_000_000
        assert r.app.running() == {"valley", "hill"}
    finally:
        if by == "a scan":
            r.app.radio.cancel_scan()
        r.close()


def test_a_receiver_sent_to_cover_goes_back_when_its_stations_stop(
    plug, usb: dict, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, pinned_to_a(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        unplug(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        assert r.call("POST", "/api/manage/stations/valley/stop")[0] == 200
        assert covering(r, "b") is not None  # it still writes Hill
        assert r.call("POST", "/api/manage/stations/hill/stop")[0] == 200  # answers at once
        # Decided on the keeper's own thread once Hill has let go of the receiver.
        wait_for(lambda: centre(r, "b") == 145_000_000, 10)
        assert covering(r, "b") is None
    finally:
        r.close()


def test_a_receiver_the_person_moves_while_it_covers_stays_where_they_put_it(
    plug, usb: dict, tmp_path: Path
) -> None:
    r = radio_app(tmp_path, pinned_to_a(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        unplug(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        to = round(centre(r, "b") / 1e6 - 0.05, 3)  # still hears both
        status, moved = r.call("POST", "/api/manage/receivers/b/move", {"center_mhz": to})
        assert status == 200 and moved["stopped"] == [], moved
        assert covering(r, "b") is None
        assert "covering_from_mhz" not in r.app.settings.get("device_overrides")["b"]
        plug_in(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
        assert centre(r, "b") == round(moved["receiver"]["center_mhz"] * 1e6)
        assert covering(r, "b") is None and r.app.keeper.covering == {}
    finally:
        r.close()


def test_a_covered_station_the_person_pins_to_the_covering_receiver_ends_the_cover(
    plug, usb: dict, tmp_path: Path
) -> None:
    """The person's own pin wins over a cover's: B keeps Hill, and stays where it is."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        unplug(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        there = centre(r, "b")
        r.app.update_station("hill", {"device": "b"})
        assert covering(r, "b") is None
        plug_in(plug, usb, "SIM00001")
        wait_for(lambda: trouble(r, "a") is None, 20)
        r.app.keeper.reconcile()
        assert written_by(r, "b", "valley", "hill") and centre(r, "b") == there
    finally:
        r.close()


def test_a_receiver_given_other_work_where_it_covers_stays_there(
    plug, usb: dict, tmp_path: Path
) -> None:
    """The person keeps a station of their own where B covers: B has work there now, and it
    stays even once that station stops."""
    extra = {"id": "extra", "name": "Extra", "fm_mhz": 92.6, "device": "any"}  # between the two
    r = radio_app(tmp_path, pinned_to_a(extra, devices=(A, B)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        unplug(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
        there = centre(r, "b")
        assert r.call("POST", "/api/manage/stations/extra/start")[0] == 200
        wait_for(lambda: written_by(r, "b", "extra"), 20)
        assert covering(r, "b") is None
        plug_in(plug, usb, "SIM00001")
        wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
        assert r.call("POST", "/api/manage/stations/extra/stop")[0] == 200
        r.app.keeper.reconcile()  # whatever reconciles next: B has nothing to go back for
        assert centre(r, "b") == there and covering(r, "b") is None
    finally:
        r.close()


def test_chained_covers_each_go_back_to_their_own_place(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A out: one free receiver covers; that one out too: the last covers. A back: its stations
    go home and the last goes back; the first, still out, keeps its cover and goes back once it
    runs again."""
    r = radio_app(tmp_path, pinned_to_a(devices=(A, B, C)), ["valley", "hill"])
    home = {"b": 145_000_000, "c": 120_300_000}
    serial = {"b": "SIM00002", "c": "SIM00003"}
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            unplug(plug, usb, "SIM00001")
            wait_for(lambda: view(r, "valley")["written_by"] in ("b", "c"), 20)
            first = view(r, "valley")["written_by"]
            second = "c" if first == "b" else "b"
            assert covering(r, first) == {"for": "a", "back_to_mhz": home[first] / 1e6}
            unplug(plug, usb, serial[first])
            wait_for(lambda: written_by(r, second, "valley", "hill"), 20)
            assert covering(r, second) == {"for": "a", "back_to_mhz": home[second] / 1e6}
            # Out itself, it covers for nobody, as the views say; its cover is kept, so that it
            # goes back once it runs again.
            assert covering(r, first) is None and first in r.app.keeper.covering
            there = centre(r, first)

            plug_in(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            assert centre(r, second) == home[second] and covering(r, second) is None
            # Still out: it keeps its cover, and waits where it is.
            assert centre(r, first) == there
            assert covering(r, first) is None and first in r.app.keeper.covering

            plug_in(plug, usb, serial[first])
            wait_for(lambda: centre(r, first) == home[first], 20)
            assert covering(r, first) is None
            assert sorted(f["receiver"] for f in returned(caplog)) == ["b", "c"]
        assert written_by(r, "a", "valley", "hill")
    finally:
        r.close()


@pytest.mark.parametrize("gone", ["b", "c"])
def test_an_idle_receiver_the_usb_registry_says_is_gone_is_never_sent_to_cover(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture, gone: str
) -> None:
    """One free receiver was never plugged in. Nothing opens an idle receiver, so only the USB
    registry can tell: asked before a cover is sent, it sends the other, once, and says the
    missing one is unplugged, covering for nobody."""
    serial = {"b": "SIM00002", "c": "SIM00003"}
    other = "c" if gone == "b" else "b"
    unplug(plug, usb, serial[gone])
    r = radio_app(tmp_path, pinned_to_a(devices=(A, B, C)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        assert trouble(r, gone) is None  # idle: nothing has looked yet
        with caplog.at_level(logging.INFO):
            unplug(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, other, "valley", "hill"), 20)
        assert [f.fields["receiver"] for f in taken_over(caplog)] == [other]  # type: ignore[attr-defined]
        assert trouble(r, gone) == "unplugged"
        assert covering(r, gone) is None and gone not in r.app.keeper.covering
        assert spawns(plug.spawns, serial[gone]) == 0  # never opened
        assert covering(r, other) == {"for": "a", "back_to_mhz": {"b": 145.0, "c": 120.3}[other]}
    finally:
        r.close()


def saved_cover(tmp_path: Path) -> None:
    """The page's settings as a run left them with B away covering for A (``Keeper.place``)."""
    root = tmp_path / "node"
    root.mkdir()
    (root / "ui.toml").write_text(
        "[device_overrides.b]\ncenter_mhz = 92.65\ncovering_from_mhz = 145.0\n"
        'covering_for = ["a"]\ncovering_stations = ["valley", "hill"]\n'
    )


def started_at(path: Path, serial: str) -> list[int]:
    """Where rtl_sdr was tuned each time it was started on the dongle ``serial`` (Hz)."""
    lines = path.read_text().splitlines() if path.exists() else []
    return [
        int(re.search(r"-f (\d+)", line).group(1))  # type: ignore[union-attr]
        for line in lines
        if f"-d {serial} " in line
    ]


def taken_over(caplog: pytest.LogCaptureFixture) -> list:
    return [rec for rec in caplog.records if rec.getMessage() == "kept_taken_over"]


def test_after_a_restart_a_cover_stays_while_its_receiver_is_still_out(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing is decided until it is known whether A runs: its stations stay with B
    meanwhile, and once the USB registry says A is gone, B goes on covering. No churn."""
    saved_cover(tmp_path)
    unplug(plug, usb, "SIM00001")
    with caplog.at_level(logging.INFO):
        r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
        try:
            wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
            wait_for(lambda: trouble(r, "a") == "unplugged" and not r.app.keeper._unknown, 10)
            assert written_by(r, "b", "valley", "hill")
            assert centre(r, "b") == 92_650_000
            assert covering(r, "b") == {"for": "a", "back_to_mhz": 145.0}
            assert "b" not in r.app.keeper.last  # never moved
            assert spawns(plug.spawns, "SIM00001") == 0  # nor A opened
            assert returned(caplog) == [] and taken_over(caplog) == []
        finally:
            r.close()


def test_after_a_restart_a_cover_ends_once_its_receiver_is_known_to_run(
    plug, usb: dict, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A is tried calmly; once it has run, the stations go home to it and B goes back."""
    saved_cover(tmp_path)
    with caplog.at_level(logging.INFO):
        r = radio_app(tmp_path, stations(devices=(A, B)), ["valley", "hill"])
        try:
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            assert centre(r, "b") == 145_000_000 and covering(r, "b") is None
            assert returned(caplog) == [{"receiver": "b", "center_mhz": 145.0}]
            assert r.app.settings.get("device_overrides")["b"] == {"center_mhz": 145.0}
            # It wasn't sent back at the start: it wrote them where it was until A had run.
            assert started_at(plug.spawns, "SIM00002")[0] == 92_650_000
            wait_for(lambda: heard(r, "hill") == "HILL", 20)
        finally:
            r.close()
