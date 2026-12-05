# SPDX-License-Identifier: Apache-2.0
"""The radio probe for the tests: a station in the valley, a gate that scores speech and music, the
probe run, and the marks it keeps and chooses."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from tests.support.wait import wait_for
from wavescribe.config import Station, StationsConfig
from wavescribe.dsp.wfm import AUDIO_RATE
from wavescribe.radio import confirmations, probe
from wavescribe.radio.marking import MarkKeeper
from wavescribe.radio.marks import Mark
from wavescribe.radio.probe import Learnt, Prober, Target
from wavescribe.store import Store

VALLEY = 92_400_000


def gate_file(tmp_path: Path) -> Path:
    path = tmp_path / "gate.tflite"
    path.write_bytes(b"stands for the gate's model")
    return path


def scorer(speech: float, music: float) -> Any:
    def scores(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = max(1, round(len(audio) / AUDIO_RATE))
        return np.full(n, speech), np.full(n, music)

    return lambda _path: scores


def listening_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Listening to utility and private radio confirmed, as the gate needs to keep what a
    probe of them heard (``ladder.may_probe``, read again as it judges)."""
    given = {"listen": confirmations.Given(1.0, "page")}
    monkeypatch.setattr(confirmations, "CONFIRMED", {"utility": given, "private": given})


def run_probe(
    prober: Prober, target: Target, seconds: float = probe.PROBE_S, name: str | None = None
) -> Learnt:
    p = SimpleNamespace(
        audio=np.ones(round(seconds * AUDIO_RATE), np.float32),
        heard=round(seconds * AUDIO_RATE),
        spent=0.5,
        rds=SimpleNamespace(info=SimpleNamespace(name=name, pty=None)) if name else None,
    )
    prober.started("a", target)
    prober.done("a", target, p, time.time(), 6_000)  # type: ignore[arg-type]
    wait_for(prober._q.empty)
    time.sleep(0.05)
    got = prober.learnt(target.freq_hz, 6_000)
    assert got is not None
    return got


def keeper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    free: tuple[str, ...] = ("a",),
    stations: tuple[Station, ...] = (),
) -> MarkKeeper:
    store = Store(tmp_path / "store.db")
    radio = SimpleNamespace(free_for_look=lambda prefer=True: [SimpleNamespace(id=i) for i in free])
    gate = gate_file(tmp_path)
    app = SimpleNamespace(
        store=store,
        _radio=radio,
        config=StationsConfig(stations=tuple(stations), path=tmp_path / "stations.toml"),
        pipeline=SimpleNamespace(gate_path=lambda: gate),
    )
    k = MarkKeeper(app, "cept")  # type: ignore[arg-type]
    k.probes = Prober(lambda: gate, scorer(speech=0.9, music=0.0))
    k._refresh()
    return k


def mark(freq: int, privacy: str, kind: str = "narrow", **kw: Any) -> Mark:
    return Mark(
        id=1,
        freq_hz=freq,
        kind=kind,
        width_hz=200_000 if kind == "wide" else 12_500,
        privacy=privacy,
        band=None,
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=20.0,
        held_by={"a"},
        **kw,
    )


def chosen(k: MarkKeeper, m: Mark, receiver: str = "a") -> Target | None:
    k.marks.between = lambda lo, hi, **_: [m]  # type: ignore[method-assign]
    return k._choose(receiver, time.time(), 0.0, 1e10, m.freq_hz)
