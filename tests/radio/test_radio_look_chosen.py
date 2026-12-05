# SPDX-License-Identifier: Apache-2.0
"""A look around with only the receivers chosen (``receivers`` of /api/v1/radio/look: a
receiver's own "look around with this one alone"), on the stand-in rtl_power; and each
stretch's picture shown while the look runs."""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.look import LOOK, done, starts, two  # noqa: F401 (a fixture)
from tests.support.wait import wait_for


def test_only_the_receivers_chosen_look_and_pictures_show_at_once(
    two: Running,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status, err = two.call("POST", LOOK, {"receivers": ["zz"]})
    assert (status, err["code"]) == (409, "bad_receiver")
    for body in ({"receivers": []}, {"receivers": "y"}):  # none, or not a list: the schema's
        status, err = two.call("POST", LOOK, body)
        assert (status, err["code"]) == (400, "bad_request"), body
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "98.0:150:25,145.5:8:20,435.0:8:20")
    monkeypatch.setenv("FAKE_POWER_TIMING", "0.2,0.04")
    status, got = two.call("POST", LOOK, {"rds": False, "receivers": ["Y"]})
    assert status == 200 and got["look"]["chosen"] == ["y"], got
    early: list[dict] = []

    def pictured() -> bool:  # a stretch pictured while others are still to be swept
        job = two.call("GET", LOOK)[1]["look"]
        if job["phase"] == "looking" and any(job["spectra"]):
            early.append(job)
            return True
        return False

    wait_for(pictured, 30)
    # Pictured while it ran: the runs still to come take no time (rtl_power's own, slowed down
    # above so that some were still to come).
    monkeypatch.delenv("FAKE_POWER_TIMING")
    assert early[0]["runs_done"] < early[0]["runs_total"]
    job = done(two)
    assert job["phase"] == "done" and job["chosen"] == ["y"]
    assert {serial for serial, *_ in starts(tmp_path)} == {"SN0043"}  # Y alone looked


def test_none_chosen_free_says_why(two: Running) -> None:  # noqa: F811
    from wavescribe.radio.keeper import claiming

    with claiming(two.app, "x", "a scan"):
        status, err = two.call("POST", LOOK, {"receivers": ["x"]})
    assert (status, err["code"], err["receivers"]) == (409, "no_receiver", ["x"])
    assert err["error"].startswith("No receiver you chose is free to look around: receiver X ")
    assert two.call("GET", LOOK)[1]["look"] is None  # none started


def test_the_command_line_looks_with_the_receivers_named(
    two: Running,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    from wavescribe.agent import home_cli
    from wavescribe.agent.client import Refused
    from wavescribe.radio import cli as radio_cli

    def ask(client, method, path, body=None):
        status, got = two.call(method, path, body)
        if status >= 400:
            raise Refused(status, got.get("error", ""), got.get("code"))
        return got

    monkeypatch.setattr(home_cli, "ask", ask)
    monkeypatch.setattr(home_cli, "server", lambda: None)
    monkeypatch.setenv("FAKE_POWER_HANG", "1")
    look = argparse.Namespace(receiver=["y"], no_names=True, walk=False, stop=False, json=False)
    assert radio_cli.cmd_look(look) == 0
    assert "Looking around with receiver Y" in capsys.readouterr().out
    assert radio_cli.cmd_look(argparse.Namespace(**{**vars(look), "stop": True})) == 0
    wait_for(lambda: two.call("GET", LOOK)[1]["look"]["phase"] in ("done", "error"), 30)
