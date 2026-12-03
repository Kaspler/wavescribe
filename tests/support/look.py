# SPDX-License-Identifier: Apache-2.0
"""The radio look for the tests: the stand-in rtl_power on the PATH and the starts it logs, an app
with two free receivers X and Y, an app with receiver X that reads RDS too, and a look waited
out."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.radio import service

LOOK = "/api/manage/radio/look"
FAKE = Path(__file__).parents[1] / "fake_rtl_power.py"


def power_on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in rtl_power on the PATH, logging each start to the file returned."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    exe = bin_dir / "rtl_power"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    if str(bin_dir) not in os.environ["PATH"].split(os.pathsep):
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    starts = tmp_path / "starts.txt"
    monkeypatch.setenv("FAKE_POWER_STARTS", str(starts))
    monkeypatch.delenv("FAKE_POWER_SIGNALS", raising=False)
    return starts


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A serve app in the CEPT countries with receivers X and Y, both free."""
    power_on_path(tmp_path, monkeypatch)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    for rid, serial in (("x", "SN0042"), ("y", "SN0043")):
        body = {"id": rid, "serial": serial, "center_mhz": 445.85, "gain_db": 30}
        assert r.call("POST", "/api/v1/receivers", body)[0] == 200
    yield r
    r.close()


def starts(tmp_path: Path) -> list[tuple[str, int, int]]:
    """Each rtl_power start: its dongle and range."""
    path = tmp_path / "starts.txt"
    out = []
    for line in path.read_text().splitlines() if path.exists() else []:
        a = line.split()
        lo, hi, _ = a[a.index("-f") + 1].split(":")
        out.append((a[a.index("-d") + 1], int(lo), int(hi)))
    return out


def done(r: Running, timeout: float = 60) -> dict:
    wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] in ("done", "error"), timeout)
    return r.call("GET", LOOK)[1]["look"]


FAKE_SDR = Path(__file__).parents[1] / "fake_rtl_sdr.py"


@pytest.fixture
def radio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A serve app in the CEPT countries with receiver X, and the stand-in rtl_power on the
    PATH logging each start to ``starts.txt`` (and the stand-in rtl_sdr, to read RDS)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, fake in (("rtl_power", FAKE), ("rtl_sdr", FAKE_SDR)):
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_POWER_STARTS", str(tmp_path / "starts.txt"))
    monkeypatch.delenv("FAKE_POWER_SIGNALS", raising=False)
    monkeypatch.delenv("FAKE_RTL_WORLD", raising=False)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/v1/receivers", dongle)[0] == 200
    yield r
    r.close()
