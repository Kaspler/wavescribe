# SPDX-License-Identifier: Apache-2.0
"""A receiver's session (radio/receiver.py) on the made-up sky: the detector over its window,
settling where it lands, the waterfall ring, and leaving the detector out when the dongle's
thread falls behind."""

from __future__ import annotations

import json
import logging
import stat
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from tests.fake_world import World
from tests.support.session import LANDED, RATE, Dongle
from wavescribe.config import SdrDevice, SdrTuning
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import bandplan
from wavescribe.radio.receiver import LINE_BINS, LINES_PER_S, ReceiverSession
from wavescribe.sources.sdr import RtlSdrDevice, SdrChannelSource

SKY = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
        {"kind": "wfm", "mhz": 92.9, "tone_hz": 1500, "level": 0.1},
        {"kind": "wfm", "mhz": 97.5, "level": 0.1},
        {"kind": "line", "mhz": 91.3, "level": 0.02},
    ]
}


class Sky:
    """Blocks of the made-up sky from wherever the dongle is tuned, with wall times."""

    def __init__(self, session: ReceiverSession, dongle: Dongle, t: float = 1000.0) -> None:
        self.session, self.dongle, self.t = session, dongle, t
        self.tuned = World(SKY).tune(dongle.config.center_hz, RATE)
        self.first = True

    def move(self, center_hz: int) -> None:
        self.dongle.config = replace(self.dongle.config, center_hz=center_hz)
        self.tuned = World(SKY).tune(center_hz, RATE)
        self.first = True
        self.t += 0.8  # rtl_sdr starting again

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds / 0.256)):
            self.t += 0.256
            self.session._feed(iq_from_u8(self.tuned.u8()), self.t, self.first)
            self.first = False


def session_at(mhz: float, **kw: object) -> tuple[ReceiverSession, Sky]:
    dongle = Dongle(round(mhz * 1e6))
    session = ReceiverSession(dongle, region="cept", **kw)  # type: ignore[arg-type]
    return session, Sky(session, dongle)


def test_the_detector_notes_the_wide_stations_in_its_window() -> None:
    session, sky = session_at(92.0)
    sky.run(3.0)
    noted = sorted(e.freq_hz for e in session.events if e.kind == "noted")
    assert noted == [pytest.approx(92_400_000, abs=5_000), pytest.approx(92_900_000, abs=5_000)]
    assert all(1000.0 < e.t_start < sky.t for e in session.events)
    status = session.status()
    assert status["center_hz"] == 92_000_000 and not status["settling"]
    assert len(status["wide"]) == 2  # type: ignore[arg-type]


def test_settling_where_it_lands_and_settled_within_seven_tenths_of_a_second() -> None:
    session, sky = session_at(92.0)
    sky.run(0.512)
    assert session.settling and session.lines()[0].size == 0
    sky.run(0.256)
    assert not session.settling


def test_the_ring_is_bounded_and_empty_after_a_move_until_settled() -> None:
    session, sky = session_at(92.0, ring_s=1.0)
    sky.run(3.0)
    times, lines = session.lines()
    assert len(times) == LINES_PER_S and lines.shape == (LINES_PER_S, LINE_BINS)
    assert np.all(np.diff(times) > 0) and times[-1] <= sky.t
    # The stations' bins stand far over the rest of the line.
    station = round((400_000 + RATE / 2) / RATE * LINE_BINS)
    assert int(lines[-1][station]) - int(np.median(lines[-1])) > 2 * 20  # 0.5 dB a step
    sky.move(98_000_000)
    sky.run(0.512)
    assert session.settling and session.lines()[0].size == 0
    assert [p.center_hz for p in session.places] == [92_000_000, 98_000_000]
    sky.run(1.0)
    after, _ = session.lines()
    assert len(after) > 0 and after[0] > sky.t - 1.5


def test_the_waterfall_has_eight_lines_a_second() -> None:
    """One line per eighth of a second, whatever the detector's frame (0.05 s here): never an
    eighth plus a frame."""
    session, sky = session_at(92.0)
    sky.run(1.024)
    since = sky.t
    sky.run(4.096)
    times, _ = session.lines()
    fresh = times[times > since]
    assert len(fresh) == pytest.approx(4.096 * LINES_PER_S, abs=1)
    assert np.all(np.abs(np.diff(fresh) - 1 / LINES_PER_S) < 0.05 + 1e-6)  # within a frame
    # Blocks dropped for a while (a busy machine): the lines after start afresh, no burst.
    sky.t += 3.0
    gap = sky.t
    sky.run(2.048)
    times, _ = session.lines()
    after = times[times > gap]
    assert len(after) == pytest.approx(2.048 * LINES_PER_S, abs=2)
    assert np.all(np.diff(after) > 1 / LINES_PER_S - 0.05)


def test_lines_never_go_back_in_time_when_blocks_come_late_and_together() -> None:
    session, sky = session_at(92.0)
    sky.run(1.0)
    for k in range(40):  # a busy machine: blocks of 0.256 s come 0.01 s apart, then catch up
        sky.t += 0.01 if k % 8 else 0.256 * 8
        session._feed(iq_from_u8(sky.tuned.u8()), sky.t, False)
    times, _ = session.lines()
    assert len(times) > 8 and np.all(np.diff(times) > 0)


def test_the_same_place_after_a_gap_keeps_its_place_and_learns_again() -> None:
    session, sky = session_at(92.0)
    sky.run(1.0)
    sky.first = True  # rtl_sdr came back after a dropout
    sky.run(0.256)
    assert len(session.places) == 1 and session.settling


def test_timing_goes_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    _, sky = session_at(92.0, timing_log_s=1.0)
    with caplog.at_level(logging.INFO, logger="wavescribe.radio.receiver"):
        sky.run(2.0)
    logged = [r for r in caplog.records if r.getMessage() == "receiver_timing"]
    assert logged and logged[0].fields["blocks"] >= 3  # type: ignore[attr-defined]
    assert logged[0].fields["p99_ms"] > 0  # type: ignore[attr-defined]


@pytest.fixture
def fake_rtl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exe = tmp_path / "rtl_sdr"
    fake = Path(__file__).parents[1] / "fake_rtl_sdr.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(SKY))
    return exe


def listen(source: SdrChannelSource, seconds: float) -> float:
    it, got = iter(source), 0.0
    while got < seconds:
        got += next(it).duration
    source.close()
    it.close()
    return got


def test_through_rtl_sdr_beside_a_channel(fake_rtl: Path) -> None:
    dev = RtlSdrDevice(SdrDevice("a", "SIM00001", 92_000_000, 20.0), command=str(fake_rtl))
    session = ReceiverSession(dev, region="cept")
    session.start()
    channel = SdrChannelSource("valley", SdrTuning(dev.config, 92_400_000), device=dev)
    assert listen(channel, 3.0) >= 3.0
    session.close()
    assert channel.health.rds["ps"] == "VALLEY"
    assert sorted(round(e.freq_hz, -5) for e in session.events if e.kind == "noted") == [
        92_400_000,
        92_900_000,
    ]
    assert dev.load > 0


def test_behind_the_detector_skips_blocks_and_the_channels_get_every_sample(
    fake_rtl: Path,
) -> None:
    dev = RtlSdrDevice(SdrDevice("a", "SIM00001", 92_000_000, 20.0), command=str(fake_rtl))
    session = ReceiverSession(dev, region="cept", behind=0.0)  # always behind
    session.start()
    channel = SdrChannelSource("valley", SdrTuning(dev.config, 92_400_000), device=dev)
    assert listen(channel, 2.0) >= 2.0
    session.close()
    assert session.dropped >= 8 and not session.events and session.lines()[0].size == 0
    assert channel.dropped == 0 and channel.health.signal_db is not None


def caught_talking(**untruths: object) -> list[int]:
    """Where the session's detector caught a made-up walkie-talkie between any channels."""
    sky = {
        **untruths,
        "transmitters": [
            {
                "kind": "nfm",
                "mhz": 446.0571,
                "voice": 3,
                "period_s": 6.0,
                "on_s": 3.0,
                "level": 0.01,
            }
        ],
    }
    dongle = Dongle(446_100_000)
    session = ReceiverSession(dongle, region="cept")  # type: ignore[arg-type]
    tuned, t = World(sky).tune(dongle.config.center_hz, RATE), 1000.0
    for i in range(round(12.0 / 0.256)):
        t += 0.256
        session._feed(iq_from_u8(tuned.u8()), t, i == 0)
    return [e.freq_hz for e in session.events if e.kind == "start"]


def test_a_voice_between_channels_is_caught_and_a_raised_floor_hides_it() -> None:
    caught = caught_talking()
    assert caught and all(abs(f - 446_057_100) < 1_500 for f in caught)
    assert caught_talking(noise=0.08) == []


def landing_on(transmitters: list[dict], seconds: float) -> list:
    """What the session saw of ``transmitters``, all on the air before its window landed."""
    tuned = World({"transmitters": transmitters}).tune(446_100_000, RATE)
    session = ReceiverSession(Dongle(446_100_000), region="cept")  # type: ignore[arg-type]
    for i in range(round(seconds / 0.256)):
        session._feed(iq_from_u8(tuned.u8()), 1000.0 + 0.256 * (i + 1), i == 0)
    return [e for e in session.events if e.kind in ("start", "short")]


@pytest.mark.parametrize(("level", "snr_db"), [(0.0026, 8), (0.0057, 15), (0.032, 30)])
def test_a_voice_already_talking_when_the_window_lands_is_caught(level: float, snr_db: int) -> None:
    talking = {"kind": "nfm", "mhz": LANDED, "voice": 3, "voice_s": 20.0, "level": level}
    (caught,) = landing_on([talking], 3.0)
    assert caught.kind == "start" and abs(caught.freq_hz - LANDED * 1e6) < 1_500
    assert caught.t_start < 1000.0 + 1.5
    assert caught.snr_db == pytest.approx(snr_db, abs=2.5)


@pytest.mark.parametrize(
    "transmitters",
    [
        [{"kind": "line", "mhz": LANDED, "level": 0.003}],
        [{"kind": "line", "mhz": LANDED, "level": 0.1}],
        [
            {"kind": "line", "mhz": LANDED, "level": 0.02},
            {"kind": "line", "mhz": LANDED + 0.0006, "level": 0.015},
        ],
        [{"kind": "nfm", "mhz": LANDED, "tone_hz": 1, "deviation_hz": 1, "level": 0.02}],
        [{"kind": "nfm", "mhz": LANDED, "tone_hz": 100, "deviation_hz": 300, "level": 0.02}],
        [{"kind": "nfm", "mhz": LANDED, "tone_hz": 1000, "level": 0.02}],
        [{"kind": "am", "mhz": LANDED, "level": 0.02}],
    ],
    ids=[
        "weak line",
        "strong line",
        "two lines beating",
        "silent key",
        "sub-audible tone",
        "steady tone",
        "am tone",
    ],
)
def test_what_was_there_when_the_window_landed_and_doesnt_talk_starts_nothing(
    transmitters: list[dict],
) -> None:
    assert landing_on(transmitters, 6.0) == []


def test_the_shape_of_each_wide_station_is_measured_at_each_look() -> None:
    session, sky = session_at(92.0, look_s=1.0)
    shapes: list[tuple[float, bool, object]] = []
    session.on_shape = lambda _r, f, _w, wide, s: shapes.append((f, wide, s))
    sky.run(5.0)
    valley = [s for f, wide, s in shapes if wide and abs(f - 92_400_000) < 20_000]
    assert valley and valley[-1].kind == "wide_fm" and valley[-1].steady  # type: ignore[attr-defined]
    assert len(session._frames) <= session._frames.maxlen <= 81  # four seconds of frames


def test_the_shape_of_a_voice_now_and_then_is_measured_when_it_ends() -> None:
    sky = {
        "transmitters": [
            {
                "kind": "nfm",
                "mhz": 446.0571,
                "voice": 3,
                "period_s": 6.0,
                "on_s": 3.0,
                "level": 0.01,
            }
        ]
    }
    session = ReceiverSession(Dongle(446_100_000), region="cept")  # type: ignore[arg-type]
    shapes: list = []
    session.on_shape = lambda _r, f, _w, wide, s: shapes.append((f, wide, s))
    tuned, t = World(sky).tune(446_100_000, RATE), 1000.0
    for i in range(round(14.0 / 0.256)):
        t += 0.256
        session._feed(iq_from_u8(tuned.u8()), t, i == 0)
    [(f, wide, shape)] = shapes  # once: its place is measured at most every SHAPE_EVERY_S
    assert abs(f - 446_057_100) < 1_500 and not wide
    # A quiet FM voice's carrier stands out between its words: narrow, either way not steady.
    assert shape.kind in ("narrow_fm", "am") and not shape.steady and shape.width_hz < 25_000


def test_a_place_below_30_mhz_is_labelled_with_the_gain_it_runs_at() -> None:
    session, sky = session_at(6.0)  # 49 m, a receiver at 30 dB
    from wavescribe.sources import sdr

    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner(sky.dongle.config.serial, said)  # a V4: through its upconverter
    sky.run(0.512)
    band = bandplan.device_gain(sky.dongle.config)[0]
    assert band < 30 and [p.gain_db for p in session.places] == [band]
    sky.dongle.config = replace(sky.dongle.config, hf_gain_db=20.0)  # given there alone
    sky.first = True
    sky.run(0.256)
    assert [p.gain_db for p in session.places] == [band, 20.0]
