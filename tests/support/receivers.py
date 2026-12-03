# SPDX-License-Identifier: Apache-2.0
"""Receivers for the tests: a third receiver C, a dongle that goes missing, busy or stalls, the USB
listing it is in, plugged out and in again, what the radio says of its receivers, and a stations
file with three receivers."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.radio import stations, view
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
    devices = r.call("GET", "/api/v1/receivers")[1]["devices"]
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


def taken_over(caplog: pytest.LogCaptureFixture) -> list:
    return [rec for rec in caplog.records if rec.getMessage() == "kept_taken_over"]


DEVICES = (
    {"id": "a", "serial": "TEST0001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "b", "serial": "TEST0002", "center_mhz": 446.1, "gain_db": 20},
    {"id": "c", "serial": "TEST0003", "center_mhz": 120.3, "gain_db": 20},
)


def file_with(**more: object) -> dict:
    return {
        "defaults": {"language": "es-ES", "translate_to": ["en"]},
        "radio": {"region": "cept", **more.pop("radio", {})},  # type: ignore[dict-item]
        "device": list(DEVICES),
        "station": [{"id": "s", "name": "S", "stream": "http://example.test/s"}],
        **more,
    }
