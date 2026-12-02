# SPDX-License-Identifier: Apache-2.0
"""Private radio's frequency never reaches the log, once the person has confirmed they may
listen to it (docs/RADIO.md, "What is found of private radio"): the log says the hand tuner, a
receiver lent to be looked at and a probe are on private radio, never on which frequency, nor
at which centre the receiver sits for it. The log is the one serve writes; the receiver is the
stand-in rtl_sdr hearing a made-up sky."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from tests.alerts.test_rules import pack
from tests.pipeline.test_pipeline import ENTRY, FakeTranslator
from tests.pipeline.test_segmenter import EnergyVad
from tests.radio.test_radio_private_finds import json_log  # noqa: F401 (fixture)
from tests.support.app import ALERTS, Running
from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.app import App
from wavescribe.config import parse_stations
from wavescribe.radio import marking, service
from wavescribe.radio.bandplan import apply_policies, mhz_text
from wavescribe.radio.catalog import Catalog
from wavescribe.registry import ModelRegistry
from wavescribe.settings import Settings
from wavescribe.sources import sdr
from wavescribe.store import Store

PMR1 = 446.00625  # PMR446 channel 1: private radio
LOOKED_AT = 446.1  # a centre in PMR446
# Someone talking on walkie-talkie channel 1 for 3 s every 6 s, and a broadcast station.
WORLD = {
    "transmitters": [
        {"kind": "nfm", "mhz": PMR1, "voice": 3, "period_s": 6.0, "on_s": 3.0, "level": 0.03},
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
    ]
}
STATIONS = {
    "defaults": {"language": "de-DE"},
    "radio": {"region": "cept"},
    "device": [{"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20}],
}


@pytest.fixture(autouse=True)
def default_policies():
    yield
    apply_policies()


@pytest.fixture
def sky(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The stand-in rtl_sdr on PATH, hearing WORLD from wherever it is tuned."""
    exe = tmp_path / "bin" / "rtl_sdr"
    exe.parent.mkdir()
    fake = Path(__file__).parents[1] / "fake_rtl_sdr.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    # What a probe may hear is looked at again at once, not every few seconds: the probe starts
    # as soon as the look holds the receiver, and the test waits for it, not for a clock.
    monkeypatch.setattr(marking, "FREE_S", 0.2)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    yield
    for serial in list(sdr._devices):
        dev = sdr._devices.pop(serial)
        for ch in dev._snapshot():
            dev.detach(ch)


def serve(tmp_path: Path) -> Running:
    """Serve with one receiver at the FM band and the speech/music gate's model on this Mac,
    so a probe may listen to narrow channels; no station runs."""
    root = tmp_path / "node"
    root.mkdir()
    (root / "alerts.toml").write_text(ALERTS, encoding="utf-8")
    models = ModelRegistry(
        [ENTRY],
        {"vad": ["m"], "asr": ["m"], "translate": ["m"], "gate": ["m"]},
        models_dir=root / "models",
    )
    (root / "models" / "m").mkdir(parents=True)
    (root / "models" / "m" / "x").write_bytes(b"")
    app = App(
        parse_stations(STATIONS, root / "stations.toml"),
        Settings(root / "ui.toml"),
        models,
        store=Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=[],
        pipeline_kwargs={
            "vad_factory": lambda _p: EnergyVad(),
            "transcriber_factory": lambda _e, _p: SpeakingTranscriber(),
            "translator_factory": lambda _e, _p: FakeTranslator(),
        },
    )
    r = Running(app)
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    return r


def logged(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def said(path: Path, name: str) -> list[dict]:
    return [e for e in logged(path) if e.get("msg") == name]


def test_private_radio_s_frequency_never_reaches_the_log(
    tmp_path: Path,
    sky: None,
    json_log: Path,  # noqa: F811
) -> None:
    r = serve(tmp_path)
    try:
        # A token given private radio, which it tunes and looks at.
        admin, control = token(r, "admin"), token(r, "control", all_kept=True)
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200

        # By hand: the receiver leaves the FM band for a centre near the walkie-talkies.
        status, st, _ = call(r, "POST", "/radio/hand/a", control, body={"mhz": PMR1})
        assert status == 200 and st["privacy"] == "private", st
        tuned_at = st["center_mhz"]
        assert abs(tuned_at - PMR1) < 1
        wait_for(lambda: said(json_log, "source_connect"))
        assert call(r, "DELETE", "/radio/hand/a", control)[0] == 200

        # Lent to be looked at in PMR446, where a probe listens to channel 1 for a moment.
        body = {"center_mhz": LOOKED_AT, "look": True}
        status, out, _ = call(r, "POST", "/receivers/a/move", control, body=body)
        assert status == 200, out
        wait_for(lambda: said(json_log, "probe_ended"), 20)
        assert call(r, "DELETE", "/receivers/a/loan", control)[0] == 200
    finally:
        r.close()

    assert said(json_log, "live_open")[0]["privacy"] == "private"
    assert said(json_log, "look_loan") and said(json_log, "probe_started")
    text = json_log.read_text("utf-8")
    # In MHz as the radio's lines would write it, and in Hz as the receiver's own would (rtl_sdr
    # says "Tuned to … Hz." where the hand tuner and the look put it).
    traces = ("446.00625", "446.006", mhz_text(tuned_at), mhz_text(LOOKED_AT))
    for trace in (*traces, "446006250", str(round(tuned_at * 1e6)), str(round(LOOKED_AT * 1e6))):
        assert trace not in text, trace
    # No field of any line places anything in PMR446.
    for e in logged(json_log):
        for k, v in e.items():
            if isinstance(v, int | float) and not isinstance(v, bool):
                mhz = v / 1e6 if k.endswith("_hz") else v if k.endswith("mhz") else None
                assert mhz is None or not 445.5 < mhz < 446.7, (e["msg"], k, v)
