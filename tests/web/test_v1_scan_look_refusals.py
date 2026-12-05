# SPDX-License-Identifier: Apache-2.0
"""A scan's, a look around's and a found check's refusals (``POST /api/v1/radio/scan``,
``POST /api/v1/radio/look``, ``POST /api/v1/radio/found/check``): each one the route answers is in
the list it declares (``x-refusals`` in docs/openapi.json), so a program knows every code it may
meet there. Each is brought about as a person would meet it, on two stand-in receivers in the
CEPT countries."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest

from tests.support.app import Running
from tests.support.check import FakeProbe
from tests.support.look import LOOK
from tests.support.look import two as two  # a fixture
from wavescribe.radio import check, service
from wavescribe.web import v1  # noqa: F401 (its modules fill the table)
from wavescribe.web.v1.table import ROUTES

SCAN = "/api/v1/radio/scan"
CHOICE = "/api/v1/radio/look_around"
CHECK = "/api/v1/radio/found/check"
PLACE = 145_500_000  # a place saved by hand, by its id in Found
FM = {"device": "x", "band": "fm"}
AROUND = {"device": "x", "band": "look_around"}
# What a case does first, given the app, the test's monkeypatch and where to put what undoes it;
# it answers the body to send.
Setup = Callable[[Running, pytest.MonkeyPatch, list[Callable[[], object]]], dict[str, Any]]


def _hanging(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> None:
    """Sweeps that say nothing until stopped; both stopped at the end."""
    mp.setenv("FAKE_POWER_HANG", "1")
    later.extend([lambda: r.call("DELETE", SCAN), lambda: r.call("DELETE", LOOK)])


def _scanning(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    _hanging(r, mp, later)
    assert r.call("POST", SCAN, FM)[0] == 200
    return {"device": "y", "band": "fm"}


def _looking(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    _hanging(r, mp, later)
    assert r.call("POST", LOOK, {})[0] == 200
    return FM


def _checking(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    gate = threading.Event()
    probe = FakeProbe(gate=gate)
    mp.setattr(check, "Probe", lambda: probe)
    later.append(gate.set)
    assert r.call("POST", "/api/v1/radio/receivers/x/check")[0] == 200
    return FM


def _paused(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    r.app.pause()
    later.append(r.app.resume)
    return FM


def _not_offered(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    """Weather radio chosen in the Americas, then the region changed to the CEPT countries."""
    r.call("POST", "/api/v1/radio/region", {"region": "2"})
    assert r.call("POST", CHOICE, {"groups": ["weather"]})[0] == 200
    r.call("POST", "/api/v1/radio/region", {"region": "cept"})
    return AROUND


def _unknown_group(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    """A choice kept from before that names a group there is no longer."""
    r.app.settings.update(lambda d: d["radio"].update(look_around={"groups": ["gone"]}))
    return AROUND


def _out_of_band(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
    """No band chosen falls where the receiver tunes."""
    mp.setattr(service, "runs_within", lambda *a, **k: [])
    return AROUND


def _aside(*ids: str) -> Setup:
    def run(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
        for rid in ids:
            assert r.call("POST", f"/api/v1/receivers/{rid}/set-aside", {"on": True})[0] == 200
        return {}

    return run


_set_aside = _aside("x", "y")


def _body(body: dict[str, Any]) -> Setup:
    return lambda r, mp, later: body


def _then(setup: Setup, body: dict[str, Any]) -> Setup:
    """``setup``, then ``body`` sent in place of the one it answers."""

    def run(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
        setup(r, mp, later)
        return body

    return run


def _check(setup: Setup | None = None, **extra: object) -> Setup:
    """A place saved, ``setup``, then a check of that place (``extra`` added to the body)."""

    def run(r: Running, mp: pytest.MonkeyPatch, later: list[Callable[[], object]]) -> dict:
        assert r.call("POST", "/api/v1/radio/found", {"mhz": PLACE / 1e6})[0] == 200
        if setup is not None:
            setup(r, mp, later)
        return {"ids": [PLACE], **extra}

    return run


CASES: list[tuple[str, str, str, Setup]] = [
    ("start_scan", SCAN, "no_receiver", _body({"device": "zz", "band": "fm"})),
    ("start_scan", SCAN, "refused", _body({"device": "x", "band": "nowhere"})),
    (
        "start_scan",
        SCAN,
        "not_reached",
        _body({"device": "x", "start_mhz": 1900, "stop_mhz": 1950}),
    ),
    ("start_scan", SCAN, "paused", _paused),
    ("start_scan", SCAN, "scanning", _scanning),
    ("start_scan", SCAN, "looking", _looking),
    ("start_scan", SCAN, "checking", _checking),
    ("start_scan", SCAN, "not_offered", _not_offered),
    ("start_scan", SCAN, "unknown_group", _unknown_group),
    ("start_scan", SCAN, "out_of_band", _out_of_band),
    ("start_scan", SCAN, "set_aside", _then(_set_aside, FM)),
    ("start_look", LOOK, "not_offered", _body({"groups": ["weather"]})),
    ("start_look", LOOK, "unknown_group", _body({"groups": ["nowhere"]})),
    ("start_look", LOOK, "out_of_band", _then(_out_of_band, {})),
    ("start_look", LOOK, "set_aside", _set_aside),
    ("start_look", LOOK, "bad_receiver", _body({"receivers": ["zz"]})),
    ("start_look", LOOK, "bad_places", _body({"places": [{"mhz": 145.5, "width_khz": -1}]})),
    ("start_look", LOOK, "looking", _then(_looking, {})),
    ("check_found", CHECK, "not_found", _body({"ids": [PLACE]})),  # nothing saved there
    ("check_found", CHECK, "paused", _check(_paused)),
    ("check_found", CHECK, "bad_receiver", _check(receivers=["zz"])),
    ("check_found", CHECK, "looking", _check(_looking)),
    ("check_found", CHECK, "not_offered", _check(_not_offered)),
    ("check_found", CHECK, "unknown_group", _check(_unknown_group)),
    ("check_found", CHECK, "out_of_band", _check(_out_of_band)),
    ("check_found", CHECK, "set_aside", _check(_set_aside)),
    ("check_found", CHECK, "no_receiver", _check(_aside("x"), receivers=["x"])),
]


@pytest.mark.parametrize(
    ("name", "path", "code", "setup"), CASES, ids=[f"{n}-{c}" for n, _, c, _ in CASES]
)
def test_each_refusal_of_a_scan_or_a_look_is_one_it_declares(
    two: Running,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    path: str,
    code: str,
    setup: Setup,
) -> None:
    later: list[Callable[[], object]] = []
    try:
        body = setup(two, monkeypatch, later)
        status, err = two.call("POST", path, body)
        assert (status, err.get("code")) == (404 if code == "not_found" else 409, code), err
    finally:
        for undo in later:
            undo()
    assert code in next(r for r in ROUTES if r.name == name).refusals


@pytest.mark.parametrize(("name", "path"), [("start_look", LOOK), ("choose_look_around", CHOICE)])
def test_no_group_at_all_is_out_of_bounds_not_a_refusal(two: Running, name: str, path: str) -> None:
    """``groups: []`` is the field out of its bounds (at least one), as an empty ``receivers``
    or ``places`` is: ``bad_request`` (400), and no route of these declares ``no_groups``."""
    status, err = two.call("POST", path, {"groups": []})
    assert (status, err.get("code")) == (400, "bad_request"), err
    assert "no_groups" not in next(r for r in ROUTES if r.name == name).refusals


def test_a_found_checks_empty_receivers_is_out_of_bounds(
    two: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``receivers: []`` is out of its bounds (at least one) for a found check as for a look
    around: ``bad_request`` (400), never every receiver; left out or null, every free one."""
    later: list[Callable[[], object]] = [lambda: two.call("DELETE", LOOK)]
    try:
        body = _check(receivers=[])(two, monkeypatch, later)
        status, err = two.call("POST", CHECK, body)
        assert (status, err.get("code")) == (400, "bad_request"), err
    finally:
        for undo in later:
            undo()
