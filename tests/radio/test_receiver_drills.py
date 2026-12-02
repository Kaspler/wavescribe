# SPDX-License-Identifier: Apache-2.0
"""Receiver drills.

Unplugged under a look around, on the stand-in rtl_power: a receiver not plugged in (or pulled
out as it sweeps) is named in a sentence that says what to do, on the page and through the API;
the look goes on with the others, or ends at once when only receivers that failed reach what is
left, never waiting ten minutes for one; plugged in again, the next look uses it.

Two dongles with one serial (they ship alike): read from a synthetic USB registry, a receiver
set up with that serial is the hub's problem (header, Health, the API) in a sentence that says
what to do, until each has its own; the dongles offered say which share one; one added by that
serial anyway (the API, `api add-receiver`) is added, and its answer says the same sentence."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests.radio import test_radio_look
from tests.radio.test_radio_check import FakeProbe, run, stopped_at
from tests.radio.test_radio_holders import OWN_PID, device, listing_of
from tests.radio.test_radio_look import LOOK, done
from tests.support.app import Running, make_app
from tests.support.v1 import TOKEN_EVERY_S, call, token
from tests.support.wait import wait_for
from wavescribe import admin
from wavescribe.radio import holders, service
from wavescribe.radio import look as L
from wavescribe.radio import scan as S
from wavescribe.sources import sdr
from wavescribe.web import server

two = test_radio_look.two  # the fixture: receivers X and Y, both free

ONE = "Receiver X isn't plugged in: plug it in, then look around again."
BOTH = "Receivers X and Y aren't plugged in: plug them in, then look around again."
FM = "98.0:150:25,98.6:150:25,99.2:150:25"  # FM on the air, as it always is


def test_a_look_whose_receivers_are_all_unplugged_says_so_and_ends_at_once(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_POWER_GONE", "SN0042,SN0043")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two, timeout=30)  # not WAIT_MAX_S: no receiver that could will come
    assert job["phase"] == "done" and job["error"] is None, job
    assert job["seconds"] < L.WAIT_MAX_S
    assert [(f["receiver"], f["code"]) for f in job["failed"]] == [
        ("x", "unplugged"),
        ("y", "unplugged"),
    ]
    assert job["failed"][0]["said"] == ONE
    assert job["note"].startswith(BOTH) and "Not looked at:" in job["note"], job["note"]
    assert "Stopped waiting" not in job["note"] and "come free" not in job["note"]
    assert job["runs_done"] == 0


def test_a_look_goes_on_with_the_others_and_uses_the_receiver_once_it_is_back(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_POWER_SIGNALS", FM)  # Y hears FM: nothing else to say
    monkeypatch.setenv("FAKE_POWER_GONE", "SN0042")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    job = done(two)
    assert job["phase"] == "done", job
    assert job["runs_done"] == job["runs_total"] > 0  # Y swept all of it
    assert {p["receiver"] for p in job["runs"]} == {"y"}
    assert [(f["receiver"], f["code"], f["said"]) for f in job["failed"]] == [
        ("x", "unplugged", ONE)
    ]
    assert job["note"] == ONE  # nothing left out: no "Not looked at"
    # The API says it as the page does.
    status, v1, _ = call(two, "GET", "/radio/look", token(two, "control"))
    assert status == 200 and v1["look"]["failed"] == job["failed"], v1
    assert v1["look"]["note"] == ONE
    # Plugged in again: the next look takes it, and says nothing of the last one.
    monkeypatch.delenv("FAKE_POWER_GONE")
    assert two.call("POST", LOOK, {"rds": False})[0] == 200
    again = done(two)
    assert again["failed"] == [] and again["note"] == "", again
    assert {p["receiver"] for p in again["runs"]} == {"x", "y"}


def test_a_sweep_that_gives_nothing_from_a_receiver_no_longer_on_usb_says_unplugged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert S._gone("SN0042", "No matching devices found.")
    assert S._gone("SN0042", "No supported devices found.")
    assert not S._gone("SN0042", "")  # the registry wasn't read (conftest): it can't tell
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: {})  # no USB device has it
    assert S._gone("SN0042", "")
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: {"SN0042": None})
    assert not S._gone("SN0042", "")  # there: something else went wrong
    assert L.failed_code(S.Unplugged()) == "unplugged"
    assert L.failed_code(S.Busy()) == "busy"
    assert L.failed_code(S.ScanError("rtl_power found nothing to report")) == "failed"
    assert L.failed_words(["x", "y"], "busy") == (
        "Other programs have receivers X and Y open: close them, then look around again."
    )


def test_the_setup_check_says_a_receiver_pulled_out_is_not_found_not_a_tool_failure() -> None:
    stopped_at(run(FakeProbe(fail=S.Unplugged())), "open", "not_found")


def test_the_fake_unplugged_dongle_is_only_the_one_named(tmp_path: Path) -> None:
    """(The stand-in's switch, used above.)"""
    import os
    import subprocess
    import sys

    fake = Path(__file__).parents[1] / "fake_rtl_power.py"
    env = {**os.environ, "FAKE_POWER_GONE": "SN0042"}
    args = ["-f", "88000000:89000000:10000", "-1", "-"]
    gone = subprocess.run(
        [sys.executable, str(fake), "-d", "SN0042", *args], env=env, capture_output=True, text=True
    )
    assert gone.returncode == 1 and "No matching devices found" in gone.stderr
    there = subprocess.run(
        [sys.executable, str(fake), "-d", "SN0043", *args], env=env, capture_output=True, text=True
    )
    assert there.returncode == 0 and there.stdout


# -- two dongles with one serial ----------------------------------------------------------------

SHARED = (
    "Receiver X shares its serial with another receiver on USB, so the two can't be told apart: "
    "either may be opened for Receiver X, and which one may change when they are plugged in "
    "again; the other can't be used. Give each its own serial (the hardware guide says how), "
    "then plug them in again."
)


def test_the_usb_registry_says_which_serials_more_than_one_dongle_has() -> None:
    factory = "00000001"
    both = holders.held_elsewhere(
        listing_of(
            device("RTL2838UHIDIR", factory),
            device("Blog V4L", "00001234"),
            device("RTL2838UHIDIR", factory, location="00120000"),
        ),
        own_pid=OWN_PID,
    )
    assert both.shared == (factory,) and both.seen == 3
    alone = holders.held_elsewhere(listing_of(device("RTL2838UHIDIR", factory)), own_pid=OWN_PID)
    assert alone.shared == ()
    # A dongle a hub lists again under its port is one dongle in one place, not two.
    from tests.radio.test_radio_holders import LISTING

    again = holders.held_elsewhere(
        lambda args: LISTING if list(args) == holders.IOREG else "1\n", own_pid=OWN_PID
    )
    assert again.shared == ()


def held(*shared: str) -> holders.Held:
    out = holders.Held()
    out.seen, out.shared = 2, shared
    return out


def test_a_receiver_whose_serial_another_dongle_has_is_a_problem_until_each_has_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "PROBLEM_AFTER_S", 0.1)
    monkeypatch.setattr(server, "PROBLEM_CLEAR_S", 0.1)
    monkeypatch.setattr(service, "SHARED_TTL_S", 0.0)  # read at each ask
    reading = [held("00000001")]
    monkeypatch.setattr(service.holders, "held_elsewhere", lambda: reading[0])
    r = Running(make_app(tmp_path))
    try:
        reader = token(r, "read")

        def how() -> tuple:
            hello, health = r.call("GET", "/api/hello")[1], r.call("GET", "/api/manage/status")[1]
            status, v1, _ = call(r, "GET", "/status", reader)
            assert status == 200, v1
            return (
                (hello["state"], hello["problem"]),
                (health["state"], health["problem"]),
                (v1["state"], v1["problem"]),
            )

        body = {"id": "x", "serial": "00000001", "center_mhz": 98.0, "gain_db": 30}
        assert r.call("POST", "/api/manage/receivers", body)[0] == 200
        problem = ("problem", SHARED)
        wait_for(lambda: how() == (problem, problem, problem), every=TOKEN_EVERY_S)
        reading[0] = held()  # each has its own serial now, plugged in again
        wait_for(lambda: how()[0][0] != "problem", every=TOKEN_EVERY_S)
        assert how()[2][0] != "problem"
        reading[0] = held("00009999")  # two others share one: none of ours
        time.sleep(0.3)
        assert how()[0][0] != "problem"
    finally:
        r.close()


def test_a_receiver_added_by_a_serial_another_dongle_has_is_added_and_told_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The page offers no Use it for such a dongle. An agent or a script that adds it anyway
    gets the receiver, and in the answer the header's sentence and where the guide says how
    to give each its own serial; the command line says the sentence on stderr too."""
    from tests.web.test_api_cli import api, tokens
    from wavescribe import guides

    monkeypatch.setattr(service.holders, "held_elsewhere", lambda: held("00000001", "00000002"))
    r = Running(make_app(tmp_path))
    try:
        body = {"id": "x", "serial": "00000001", "center_mhz": 98.0, "gain_db": 30}
        status, row = r.call("POST", "/api/manage/receivers", body)
        assert status == 200 and row["id"] == "x", row
        assert (row["warning"], row["guide"]) == (SHARED, service.SHARED_GUIDE)
        control = token(r, "control")
        status, row, _ = call(
            r, "POST", "/receivers", control, {**body, "id": "y", "serial": "SN0042"}
        )
        assert status == 200 and "warning" not in row and "guide" not in row, row
        code, out, err = api(
            capsys,
            tmp_path,
            r,
            "add-receiver",
            "--id",
            "z",
            "--serial",
            "00000002",
            "--center-mhz",
            "99",
            "--gain-db",
            "30",
            "--json",
            token=tokens(r, tmp_path, "control"),
        )
        said = service.shared_sentence(["z"])
        assert code == 0 and json.loads(out)["warning"] == said, (out, err)
        assert err.strip() == f"wavescribe: warning: {said}"
        assert {d["id"] for d in r.call("GET", "/api/manage/receivers")[1]["devices"]} >= {
            "x",
            "y",
            "z",
        }
    finally:
        r.close()
    guide, anchor = service.SHARED_GUIDE.split("#")
    found = guides.read(guide)
    assert found is not None and anchor in [x["anchor"] for x in found["sections"]]
    assert "rtl_eeprom" in found["markdown"]
    two = service.shared_sentence(["x", "y"])
    assert two is not None and two.startswith("Receivers X and Y each share their serial")


def test_the_dongles_offered_say_which_share_a_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)
    monkeypatch.setattr(
        sdr,
        "list_dongles",
        lambda: [
            {"index": "0", "vendor": "V", "product": "P", "serial": "00000001"},
            {"index": "1", "vendor": "V", "product": "P", "serial": "00000001"},
            {"index": "2", "vendor": "V", "product": "P", "serial": "00001234"},
        ],
    )
    assert [d["shared"] for d in sdr.recent_dongles()] == [True, True, False]
    r = Running(make_app(tmp_path))
    try:
        offered = r.call("GET", "/api/manage/radio?dongles=1")[1]["dongles"]
        assert [(d["serial"], d["shared"]) for d in offered] == [
            ("00000001", True),
            ("00000001", True),
            ("00001234", False),
        ]
    finally:
        r.close()


# -- what the receiver refusals say -------------------------------------------------------------


def test_receiver_refusals_say_receiver_with_a_code_and_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)
    r = Running(make_app(tmp_path))
    try:
        control = token(r, "control")
        status, err = r.call("DELETE", "/api/manage/receivers/nope")
        assert (status, err["code"], err["error"]) == (
            404,
            "not_found",
            "There is no receiver 'nope'.",
        )
        status, err, _ = call(r, "DELETE", "/receivers/nope", control)
        assert (status, err["code"]) == (404, "not_found"), err
        status, err = r.call("POST", "/api/manage/receivers/nope", {"gain_db": 20})
        assert (status, err["code"]) == (404, "not_found"), err
        body = {"id": "x", "serial": "SN0042", "center_mhz": 98.0, "gain_db": 30}
        assert r.call("POST", "/api/manage/receivers", body)[0] == 200
        status, err = r.call("POST", "/api/manage/receivers", {**body, "serial": "SN0043"})
        assert err["code"] == "exists" and err["error"] == (
            "There is already a receiver X: choose another id."
        )
        status, err, _ = call(r, "POST", "/receivers", control, {**body, "serial": "SN0043"})
        assert (status, err["code"]) == (409, "exists"), err
        st = r.app.add_station(
            {"name": "Valley FM", "language": "es-ES", "device": "x", "fm_mhz": [98.6]}
        )
        status, err = r.call("DELETE", "/api/manage/receivers/x")
        assert (err["code"], err["stations"]) == ("in_use", [st["id"]]), err
        assert err["error"] == (
            "Receiver X is the receiver of Valley FM: move those stations to "
            "another receiver, or remove them, first."
        )
        assert "dongle" not in err["error"]
        # For a caller given only another kind, Valley FM, broadcast radio, is no name.
        with pytest.raises(admin.ReceiverRefusal) as other:
            admin.delete_device(r.app, "x", kinds=frozenset({"amateur"}))
        assert other.value.extra["stations"] == [] and str(other.value) == (
            "Receiver X is the receiver of a station: move those stations to another "
            "receiver, or remove them, first."
        )
    finally:
        r.close()


def test_the_command_line_scan_names_the_receiver_that_isnt_plugged_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.radio.test_radio_cli import RX
    from wavescribe.cli import main
    from wavescribe.radio import cli as radio_cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)

    def gone(*_a, **_k):
        raise S.Unplugged()

    monkeypatch.setattr("wavescribe.radio.scan.scan", gone)
    assert main(["radio", "scan", "a", "fm", "--region", "cept"]) == 1
    said = capsys.readouterr().err.splitlines()[-1]
    assert said == f"wavescribe: {RX.name} isn't plugged in: plug it in, then run this again"
