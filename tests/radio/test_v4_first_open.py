# SPDX-License-Identifier: Apache-2.0
"""A V4 whose tuner isn't kept yet (a new dongle, a new home) says what it is on its first open.
Tuned through its upconverter (below 28.8 MHz), it runs at the capped gain from then on: its
rtl_sdr starts again at once at that gain, as a move does, rather than at its own gain until a
restart. A plain receiver isn't started again. The receiver is the stand-in rtl_sdr."""

from __future__ import annotations

import logging
import stat
import sys
from pathlib import Path

import pytest

from tests.support.sdr import FAKE
from tests.support.wait import wait_for
from wavescribe.config import SdrDevice, SdrTuning
from wavescribe.radio.bandplan import V4, gain_at
from wavescribe.sources.sdr import RtlSdrDevice, SdrChannelSource

CB = 27_185_000  # a CB channel: through a V4's upconverter
OWN_DB = 30.0
SERIAL = "00004444"


@pytest.fixture
def spawns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exe = tmp_path / "rtl_sdr"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "spawns.txt"
    monkeypatch.setenv("FAKE_RTL_SPAWNS", str(out))
    monkeypatch.setenv("FAKE_RTL_STATIONS", "100000:1000")
    return out


def listen(tmp_path: Path) -> tuple[SdrChannelSource, RtlSdrDevice]:
    config = SdrDevice("a", SERIAL, CB - 100_000, OWN_DB)
    dev = RtlSdrDevice(config, command=str(tmp_path / "rtl_sdr"), backoff_initial=0.01)
    return SdrChannelSource("cb", SdrTuning(config, CB, mode="am"), device=dev), dev


def gains(spawns: Path) -> list[float]:
    lines = spawns.read_text().splitlines() if spawns.exists() else []
    return [float(line.split(" -g ")[1].split()[0]) for line in lines]


def ended(records: list[logging.LogRecord]) -> list[str]:
    """Why each rtl_sdr run ended, as its ``source_disconnect`` says."""
    ends = [rec for rec in records if rec.getMessage() == "source_disconnect"]
    return [getattr(rec, "fields", {})["reason"] for rec in ends]


def test_a_v4_not_kept_yet_takes_the_cap_on_its_first_open(
    tmp_path: Path, spawns: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="wavescribe.sources.sdr")
    half = 1_200_000
    capped = gain_at(OWN_DB, CB - 100_000 - half, CB - 100_000 + half, None, V4.switch_hz)[0]
    assert capped < OWN_DB
    ch, dev = listen(tmp_path)
    it = iter(ch)
    try:
        next(it)
        wait_for(lambda: gains(spawns)[-1:] == [capped], what="no rtl_sdr at the capped gain")
        assert gains(spawns) == [OWN_DB, capped]  # its own once, before it said; then capped
        for _ in range(4):  # it goes on hearing, and isn't started again
            next(it)
        assert gains(spawns) == [OWN_DB, capped]
        assert ended(caplog.records) == ["gain_capped"]  # its own reason, not a move's
        assert dev.reconnects == 0  # started again on purpose: not a dropout
    finally:
        ch.close()
        it.close()


def test_a_plain_receiver_not_kept_yet_isnt_started_again(
    tmp_path: Path, spawns: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_PLAIN", SERIAL)  # an R828D with no upconverter
    ch, dev = listen(tmp_path)
    it = iter(ch)
    try:
        for _ in range(6):
            next(it)
        assert gains(spawns) == [OWN_DB]
        assert dev.reconnects == 0
    finally:
        ch.close()
        it.close()
