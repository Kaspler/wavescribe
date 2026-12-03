# SPDX-License-Identifier: Apache-2.0
"""The hand-tuned receiver for the tests: a stand-in rtl_sdr with two FM carriers near its centre,
what a channel hears, and an app with one receiver on the stand-in."""

import http.client
import os
import stat
import sys
from pathlib import Path

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.sdr import FAKE
from tests.support.wait import wait_for
from wavescribe.sources import sdr


@pytest.fixture
def fake_rtl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`rtl_sdr` on PATH is a stand-in with FM carriers 300 kHz above and 400 kHz below the
    centre; returns the file it logs each start to."""
    exe = tmp_path / "bin" / "rtl_sdr"
    exe.parent.mkdir()
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    spawns = tmp_path / "spawns.txt"
    monkeypatch.setenv("FAKE_RTL_SPAWNS", str(spawns))
    monkeypatch.setenv("FAKE_RTL_STATIONS", "300000:1000,-400000:1500")
    yield spawns
    for serial in list(sdr._devices):
        dev = sdr._devices.pop(serial)
        for ch in dev._snapshot():
            dev.detach(ch)


class Heard:
    def __init__(self) -> None:
        self.chunks: list[np.ndarray] = []

    def __call__(self, samples: np.ndarray) -> None:
        self.chunks.append(samples)

    def last(self, seconds: float) -> np.ndarray:
        audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0)
        return audio[-int(seconds * 16_000) :]


def played(r: Running, audio: str, samples: int) -> np.ndarray:
    """The first ``samples`` of live source ``audio`` as the page's player hears them, from
    ``/audio/<audio>.pcm``."""
    conn = http.client.HTTPConnection(*r.server.server_address, timeout=30)
    try:
        conn.request("GET", f"/audio/{audio}.pcm")
        resp = conn.getresponse()
        assert resp.status == 200
        pcm = resp.read(2 * samples)
    finally:
        conn.close()
    assert len(pcm) == 2 * samples
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32767


@pytest.fixture
def node(tmp_path: Path, fake_rtl: Path):
    r = Running(make_app(tmp_path))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/v1/receivers", dongle)[0] == 200
    yield r
    r.app.live.close_all()
    r.close()


def tuner_read(r: Running, device_id: str, mhz: float) -> None:
    """Receiver ``device_id`` tuned by hand at ``mhz`` and let go, as a person tunes it once: its
    dongle opens on the stand-in rtl_sdr on PATH, which names its tuner (``FAKE_RTL_TUNERS``, an
    R828D otherwise), and that tuner is known from then on."""
    serial = next(d.serial for d in r.app.config.devices if d.id == device_id)
    status, out = r.call("POST", f"/api/v1/radio/hand/{device_id}", {"mhz": mhz})
    if out.get("code") == "acknowledge":  # its kind confirmed by its own call first
        r.may_listen(out["kind"])
        status, out = r.call("POST", f"/api/v1/radio/hand/{device_id}", {"mhz": mhz})
    assert status == 200, out
    wait_for(lambda: sdr.tuner_found(serial)[0], 20)
    assert r.call("DELETE", f"/api/v1/radio/hand/{device_id}")[0] == 200
