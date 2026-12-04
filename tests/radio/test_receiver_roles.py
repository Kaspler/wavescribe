# SPDX-License-Identifier: Apache-2.0
"""What each receiver is for (radio/roles.py): look around, write stations, or both; a default
the person can change, a preference a look around follows without making it a wall, and the
first run's receiver step."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support.commands import held, run
from tests.support.radio import A, B, radio_app, stations
from tests.support.v1 import call, token
from wavescribe.radio import roles, service
from wavescribe.sources import sdr

C = {"id": "c", "serial": "SIM00003", "center_mhz": 446.0, "gain_db": 20}
ON_A = {"id": "x", "name": "X", "fm_mhz": 92.4, "device": "a"}


@pytest.fixture(autouse=True)
def _no_usb_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)
    monkeypatch.setattr(
        sdr,
        "list_dongles",
        lambda *a, **k: [
            {"index": "0", "serial": "SIM00001", "name": "RTL"},
            {"index": "1", "serial": "NEW00009", "name": "RTL"},
        ],
    )


def test_a_lone_receiver_does_both(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        assert roles.roles(r.app) == {
            "a": {"role": "both", "role_default": True, "role_when_default": "both"}
        }
    finally:
        r.close()


def test_with_several_one_with_stations_writes_them_the_rest_do_both_and_it_can_change(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B, C)), [])
    try:
        app = r.app
        got = {k: (v["role"], v["role_default"]) for k, v in roles.roles(app).items()}
        assert got == {"a": ("stations", True), "b": ("both", True), "c": ("both", True)}
        assert roles.colour_order(app) == ["a", "b", "c"]

        status, v = r.call("POST", "/api/v1/receivers/c/role", {"role": "look"})
        assert status == 200 and (v["role"], v["role_default"]) == ("look", False)
        assert app.settings.get("radio")["receiver"]["c"]["role"] == "look"
        got = {k: v["role"] for k, v in roles.roles(app).items()}
        assert got == {"a": "stations", "b": "both", "c": "look"}
        from wavescribe.radio import plan

        assert plan.role(app, "c") == "look"  # the plan reads the same place
        for body, status_code, code in (({"role": "watch"}, 400, "bad_request"),):
            status, out = r.call("POST", "/api/v1/receivers/c/role", body)
            assert (status, out["code"]) == (status_code, code)
        status, out = r.call("POST", "/api/v1/receivers/z/role", {"role": "look"})
        assert (status, out["code"]) == (404, "not_found")

        status, v = r.call("POST", "/api/v1/receivers/c/role", {"role": None})
        assert (v["role"], v["role_default"]) == ("both", True)  # the default again
        kept = (app.settings.get("radio") or {}).get("receiver") or {}
        assert "role" not in kept.get("c", {})  # nothing kept for it in config/ui.toml

        rows = {x["id"]: x for x in r.app.radio.receivers()}
        assert (rows["b"]["role"], rows["b"]["role_default"], rows["b"]["colour_order"]) == (
            "both",
            True,
            1,
        )
    finally:
        r.close()


def test_the_command_sets_a_receivers_role_and_takes_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``radio role`` against the serve that holds this home, as the page sets it."""
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B, C)), [])
    h = tmp_path / "h"
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            said = (0, "Receiver C looks around. Nothing was stopped or retuned.\n", "")
            assert run(capsys, h, "radio", "role", "c", "look") == said
            assert r.app.settings.get("radio")["receiver"]["c"]["role"] == "look"
            code, out, err = run(capsys, h, "radio", "role", "A", "both", "--json")
            assert (code, err) == (0, "")
            v = json.loads(out)
            assert (v["id"], v["role"], v["role_default"]) == ("a", "both", False)
            assert v["role_when_default"] == "stations"
            assert {k: v["role"] for k, v in roles.roles(r.app).items()} == {
                "a": "both",
                "b": "both",
                "c": "look",
            }
            said = (0, "Receiver C does both (the default). Nothing was stopped or retuned.\n", "")
            assert run(capsys, h, "radio", "role", "c", "default") == said
            kept = (r.app.settings.get("radio") or {}).get("receiver") or {}
            assert "role" not in kept.get("c", {})
            code, out, err = run(capsys, h, "radio", "role", "z", "look")
            assert (code, out) == (1, "") and err.startswith("wavescribe: "), err
    finally:
        r.close()


def test_each_receiver_says_which_role_its_default_is_once_another_is_chosen(
    tmp_path: Path,
) -> None:
    """``role_when_default`` beside ``role`` and ``role_default``: with a role chosen, the page can
    still tell a choice from "back to the default", and send null for the latter."""
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B, C)), [])
    try:
        control = token(r, "control")
        status, v, _ = call(r, "POST", "/receivers/a/role", control, body={"role": "look"})
        assert status == 200, v
        assert (v["role"], v["role_default"], v["role_when_default"]) == ("look", False, "stations")
        rows = call(r, "GET", "/receivers", control)[1]["devices"]
        assert {x["id"]: (x["role"], x["role_when_default"]) for x in rows} == {
            "a": ("look", "stations"),
            "b": ("both", "both"),
            "c": ("both", "both"),
        }
        status, v, _ = call(r, "POST", "/receivers/a/role", control, body={"role": None})
        assert (v["role"], v["role_default"], v["role_when_default"]) == (
            "stations",
            True,
            "stations",
        )
    finally:
        r.close()


def test_a_look_around_prefers_receivers_set_to_look_and_says_when_it_takes_others(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B, C)), [])
    try:
        a, b, c = (SimpleNamespace(id=i) for i in "abc")
        # By default a look takes every free receiver but the one writing stations.
        assert roles.prefer_for_look(r.app, [a, b, c], set()) == ([b, c], False)
        roles.set_role(r.app, "c", "stations")
        assert roles.prefer_for_look(r.app, [a, b, c], set()) == ([b], False)
        # B is busy and the look doesn't hold it: it takes what is free, and says so.
        assert roles.prefer_for_look(r.app, [a, c], set()) == ([a, c], True)
        # The look holds B already: the receivers set to write stations stay theirs.
        assert roles.prefer_for_look(r.app, [a, c], {"b"}) == ([], False)
        roles.set_role(r.app, "c", "look")
        assert roles.prefer_for_look(r.app, [a, c], set()) == ([c], False)
    finally:
        r.close()


def test_the_first_runs_receiver_step(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B)), [])
    try:
        status, v = r.call("GET", "/api/v1/setup/receivers")
        assert status == 200 and v["colour_order"] == ["a", "b"]
        assert v["roles"] == ["look", "stations", "both"]
        rows = {x["id"]: x for x in v["receivers"]}
        assert rows["a"]["plugged_in"] is True and rows["b"]["plugged_in"] is False
        assert (rows["a"]["role"], rows["b"]["role"]) == ("stations", "both")
        assert rows["a"]["antenna"] is None and "X" in rows["a"]["stations"]
        assert rows["a"]["colour_order"] == 0 and rows["b"]["colour_order"] == 1
        assert [d["serial"] for d in v["found"]] == ["NEW00009"]
    finally:
        r.close()


def test_the_first_runs_receiver_step_says_which_role_each_default_is(tmp_path: Path) -> None:
    """The first run's receivers say ``role_when_default`` too, as the Radio tab's do: with a
    role chosen there, the step can still tell it from the default and send null for that."""
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B)), [])
    try:
        control = token(r, "control")
        assert call(r, "POST", "/receivers/a/role", control, body={"role": "look"})[0] == 200
        status, v, _ = call(r, "GET", "/setup/receivers", control)
        assert status == 200, v
        got = {
            x["id"]: (x["role"], x["role_default"], x["role_when_default"]) for x in v["receivers"]
        }
        assert got == {"a": ("look", False, "stations"), "b": ("both", True, "both")}
    finally:
        r.close()
