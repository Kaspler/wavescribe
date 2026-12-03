# SPDX-License-Identifier: Apache-2.0
"""A radio app for the tests: receivers A and B on the stand-in rtl_sdr, the made-up sky it hears, a
stand-in rtl_power beside it, stations on them, and what a station shows and heard."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from tests.support.alerts import pack
from tests.support.app import ALERTS, Running, registry
from tests.support.audio import EnergyVad
from tests.support.fakes.clock import FakeClock
from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.pipeline import FakeTranslator
from wavescribe.app import App
from wavescribe.config import parse_stations
from wavescribe.radio import service
from wavescribe.radio.catalog import Catalog
from wavescribe.settings import Settings
from wavescribe.sources import sdr
from wavescribe.store import Store

SKY = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
        {"kind": "wfm", "mhz": 92.9, "ps": "HILL"},
        {"kind": "wfm", "mhz": 98.3, "ps": "RIVER"},
    ]
}
A = {"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20}
B = {"id": "b", "serial": "SIM00002", "center_mhz": 145.0, "gain_db": 20}


def stations(*more: dict, devices: tuple[dict, ...] = (A,)) -> dict:
    """Valley and Hill where receiver A is, River where it isn't: all on any receiver."""
    return {
        "defaults": {"language": "de-DE", "translate_to": ["en"]},
        "radio": {"region": "cept"},
        "device": list(devices),
        "station": [
            {"id": "valley", "name": "Valley", "fm_mhz": 92.4, "device": "any"},
            {"id": "hill", "name": "Hill", "fm_mhz": 92.9, "device": "any"},
            {"id": "river", "name": "River", "fm_mhz": 98.3, "device": "any"},
            *more,
        ],
    }


@pytest.fixture
def sky(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in rtl_sdr on PATH, hearing SKY from wherever it is tuned, as fast as it is
    read (a test of what is judged as it plays asks for a dongle's pace, ``FAKE_RTL_PACE``);
    returns the file it logs each start to."""
    exe = tmp_path / "bin" / "rtl_sdr"
    exe.parent.mkdir()
    fake = Path(__file__).parents[1] / "fake_rtl_sdr.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(SKY))
    spawns = tmp_path / "spawns.txt"
    monkeypatch.setenv("FAKE_RTL_SPAWNS", str(spawns))
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)
    yield spawns
    for serial in list(sdr._devices):
        dev = sdr._devices.pop(serial)
        for ch in dev._snapshot():
            dev.detach(ch)


def radio_app(
    tmp_path: Path,
    raw: dict,
    start: list[str],
    clock: FakeClock | None = None,
    **pipeline: object,
) -> Running:
    """A serve on the stand-in receivers. ``clock``: the app's, so its radio, its dongles and
    its pipeline go by a time the test moves (``wait.ticking``); by default the real one."""
    root = tmp_path / "node"
    root.mkdir(exist_ok=True)  # a test may lay the page's settings there first
    (root / "alerts.toml").write_text(ALERTS)
    app = App(
        parse_stations(raw, root / "stations.toml"),
        Settings(root / "ui.toml"),
        registry(root),
        store=Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=start,
        pipeline_kwargs={  # the sources are the real ones: rtl_sdr and the demodulators
            "vad_factory": lambda _p: EnergyVad(),
            "transcriber_factory": lambda _e, _p: SpeakingTranscriber(),
            "translator_factory": lambda _e, _p: FakeTranslator(),
            **pipeline,
        },
        **({"clock": clock} if clock is not None else {}),
    )
    # Its radio's heard catalogue in the test's folder before it starts, never the checkout's
    # data/radio, which App would make it on.
    app._radio = service.RadioService(app, Catalog(tmp_path / "radio"))
    return Running(app)


def view(r: Running, sid: str) -> dict:
    return next(s for s in r.app.stations_view() if s["id"] == sid)


def heard(r: Running, sid: str) -> str | None:
    """The RDS name the running station's source decodes: the station it really hears."""
    live = r.app.pipeline._live.get(sid)
    return ((live.source.health.rds or {}).get("ps")) if live is not None else None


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
