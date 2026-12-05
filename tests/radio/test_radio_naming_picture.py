# SPDX-License-Identifier: Apache-2.0
"""A receiver naming FM stations for a look around has no session, its dongle held by the IQ
the names are read from: the waterfall is drawn from that IQ (``receiver.IqLines``), the same
picture a session draws, eight lines a second and a new place per cluster, and naming finds
the same names from the same IQ as without it."""

from __future__ import annotations

import base64
import json
import os
import queue
import stat
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.fake_world import World
from tests.support.app import Running, make_app
from tests.support.fakes.clock import FakeClock
from tests.support.wait import wait_for
from wavescribe.dsp.activity import ActivityDetector
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import receiver, service
from wavescribe.radio import scan as S

RATE = S.NAMING_RATE
FAKE_POWER = Path(__file__).parents[1] / "fake_rtl_power.py"
FAKE_SDR = Path(__file__).parents[1] / "fake_rtl_sdr.py"
WORLD = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
        {"kind": "wfm", "mhz": 98.3, "ps": "RIVER"},
    ]
}
LOOK = "/api/v1/radio/look"
CHUNK = RATE // 4  # a quarter second of IQ, as naming reads it


def iq(center_hz: float, seconds: float) -> np.ndarray:
    tuned = World(WORLD).tune(center_hz, RATE)  # type: ignore[arg-type]
    out = np.concatenate([iq_from_u8(tuned.u8()) for _ in range(round(seconds / 0.256) + 1)])
    return out[: round(seconds * RATE)]


# When the first IQ came, on the wall clock. Each test sets its clock as the dongle's samples
# tell the time: T0 and the IQ fed so far.
T0 = 1_000.0


def test_naming_draws_what_a_session_draws() -> None:
    """The lines from IQ alone are the session's: the detector's frames, cut the same way."""
    center = 92_600_000
    x = iq(center, 3.0)
    clock = FakeClock(now=T0)
    lines = receiver.IqLines(RATE, 30.0, clock=clock)
    for k in range(0, len(x), CHUNK):
        clock.now = T0 + min(k + CHUNK, len(x)) / RATE
        lines.feed(center, x[k : k + CHUNK])
    # The session's way: the detector's own frames into ``LineCut``, timed by their samples.
    ring = receiver.Ring(60.0)
    cut = receiver.LineCut(ring)
    detector = ActivityDetector(RATE, center, [], 12_500, fft=receiver.FFT)
    detector.on_frame = lambda power, start, end: cut.frame(power, T0 + end / RATE)
    for k in range(0, len(x), CHUNK):
        detector.feed(x[k : k + CHUNK])
    t_ours, ours = lines.lines()
    t_theirs, theirs = ring.since(0.0)
    assert len(ours) == len(theirs) == 23  # 3 s, eight a second, the first after an eighth
    np.testing.assert_array_equal(t_ours, t_theirs)
    np.testing.assert_array_equal(ours, theirs)
    # Where it was: the place, from its first IQ; VALLEY stands high over the noise.
    assert lines.place == receiver.Place(center, 30.0, T0)
    at = round((92_400_000 - (center - RATE / 2)) / RATE * receiver.LINE_BINS)
    assert ours[-1][at] > np.median(ours[-1]) + 40  # over 20 dB, in half-dB steps


def test_a_new_centre_is_a_new_place_and_empties_the_lines() -> None:
    clock, fed = FakeClock(now=T0), 0
    lines = receiver.IqLines(RATE, 30.0, clock=clock)
    for center in (92_600_000, 98_300_000):
        for _ in range(8):
            fed += CHUNK
            clock.now = T0 + fed / RATE
            lines.feed(center, np.zeros(CHUNK, dtype=np.complex64))
    assert lines.place is not None and lines.place.center_hz == 98_300_000
    assert lines.place.since == pytest.approx(T0 + 2.0)
    times, _ = lines.lines()
    assert len(times) == 15 and times[0] > lines.place.since  # none from the first place


def test_a_line_is_never_later_than_its_iq_came() -> None:
    """IQ that comes faster than a dongle sends it (it can't, but a clock can jump): a line's
    time is when its IQ came, at the latest, and lines never go back in time."""
    clock = FakeClock(now=T0)
    lines = receiver.IqLines(RATE, 30.0, clock=clock)
    clock.now = T0 + CHUNK / RATE
    for _ in range(8):  # two seconds of IQ, all at the moment the first quarter came
        lines.feed(92_600_000, np.zeros(CHUNK, dtype=np.complex64))
    times, _ = lines.lines()
    assert len(times) >= 1 and times.max() <= clock() + 0.01
    assert np.all(np.diff(times) > 0)


def sdr_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    exe = tmp_path / "rtl_sdr"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_SDR}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    monkeypatch.delenv("FAKE_RTL_PACE", raising=False)
    return str(exe)


def signals() -> list[S.Signal]:
    return [
        S.Signal(
            f, level_db=-20.0, snr_db=30.0, width_hz=150_000.0, mode="wfm", privacy="broadcast"
        )
        for f in (92_400_000, 98_300_000)
    ]


def test_naming_finds_the_same_names_from_the_same_iq_with_its_picture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = sdr_command(tmp_path, monkeypatch)
    said: list[float] = []  # each cluster's seconds of IQ read, as ``scan_rds`` says them
    monkeypatch.setattr(
        S, "event", lambda log, name, **f: name == "scan_rds" and said.append(f["seconds"])
    )
    plain, drawn = signals(), signals()
    S.name_fm("SN0042", plain, command=command)
    read_plain, said[:] = list(said), []
    lines = receiver.IqLines(RATE, 30.0)
    fed: dict[int, int] = {}

    def feed(center_hz: int, x: np.ndarray) -> None:
        fed[center_hz] = fed.get(center_hz, 0) + len(x)
        lines.feed(center_hz, x)

    S.name_fm("SN0042", drawn, command=command, on_iq=feed)
    assert [s.rds and s.rds.get("ps") for s in plain] == ["VALLEY", "RIVER"]
    # The same fields from the same IQ; ``seen`` is when each was last heard, on the wall clock.
    same = lambda rds: rds and {k: v for k, v in rds.items() if k != "seen"}  # noqa: E731
    assert [same(s.rds) for s in drawn] == [same(s.rds) for s in plain]
    assert said == read_plain and len(read_plain) == 2  # two clusters, each read as long
    assert [round(n / RATE, 1) for n in fed.values()] == read_plain  # every quarter drawn
    assert lines.place is not None and lines.place.center_hz == list(fed)[-1]


def test_a_dongle_slow_to_open_still_names_its_stations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its first IQ comes 6 s after rtl_sdr starts (a slow open, inside START_S): naming waits
    for it rather than giving the cluster up. The stand-in's delay: a wait shorter than that
    sees nothing, with no real sleep."""
    command = sdr_command(tmp_path, monkeypatch)
    first: list[float] = []  # each cluster's first wait

    class SlowOpen(S.Capture):
        opened = False

        def read(self, timeout_s: float) -> bytes | None:
            if not self.opened:
                self.opened = True
                first.append(timeout_s)
                if timeout_s < 6.0:
                    return None  # nothing yet: the dongle is still opening
            return super().read(timeout_s)

    monkeypatch.setattr(S, "Capture", SlowOpen)
    found = signals()
    assert S.name_fm("SN0042", found, command=command) == []
    assert [s.rds and s.rds.get("ps") for s in found] == ["VALLEY", "RIVER"]
    assert first == [S.START_S, S.START_S]


def test_naming_that_gets_no_iq_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """rtl_sdr starts but sends nothing: the cluster stays unnamed, the log says no_iq, and
    naming says it in words a scan's answer carries."""
    command = sdr_command(tmp_path, monkeypatch)
    logged: list[dict] = []
    monkeypatch.setattr(S, "event", lambda log, name, **f: name == "scan_rds" and logged.append(f))

    class Silent(S.Capture):
        def read(self, timeout_s: float) -> bytes | None:
            return None

    monkeypatch.setattr(S, "Capture", Silent)
    found = signals()
    said = S.name_fm("SN0042", found, command=command)
    assert [s.rds for s in found] == [None, None]
    assert [(f["named"], f["no_iq"]) for f in logged] == [(0, True), (0, True)]
    assert said == [
        (92_400_000, S.NO_IQ_WORDS.format(mhz="92.4")),
        (98_300_000, S.NO_IQ_WORDS.format(mhz="98.3")),
    ]


def test_a_scans_answer_says_which_stations_no_iq_came_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """The words join the warnings of the scan's sweep, and of a look's run the stations are in,
    which the answers carry (``spectrum``, ``spectra``)."""
    from wavescribe.radio.scope import default_groups, runs, scope

    def sweep(serial, lo, hi, **kw):
        f = np.arange(lo, hi, kw["bin_hz"])
        db = np.where(np.abs(f - 98.3e6) < 75e3, -10.0, -40.0)  # one FM station
        return S.Sweep(int(lo), int(hi), kw["bin_hz"], f, db, 1.0)

    words = S.NO_IQ_WORDS.format(mhz="98.3")
    monkeypatch.setattr(S, "sweep", sweep)
    monkeypatch.setattr(S, "name_fm", lambda serial, found, **kw: [(found[0].freq_hz, words)])
    held, found = S.scan("SN0042", 97e6, 99e6, "cept")
    assert found and words in held.warnings
    plan = runs(scope(default_groups("cept"), "cept").bands, "cept")
    out = S.scan_runs("SN0042", plan, "cept")
    [run] = [sw for sw, f in out if f and f[0].mode == "wfm"]
    assert run.warnings[-1] == words
    assert all(words not in sw.warnings for sw in (s for s, _ in out) if sw is not run)


@pytest.fixture
def held_naming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A serve app in the CEPT countries with receiver X, the stand-in rtl tools playing
    WORLD, and naming that stops after two seconds of each cluster until the test goes on:
    ``(running, arrived, go)``, each cluster's centre put on ``arrived`` as it stops there."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, fake in (("rtl_power", FAKE_POWER), ("rtl_sdr", FAKE_SDR)):
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(WORLD))
    monkeypatch.setenv("FAKE_POWER_STARTS", str(tmp_path / "starts.txt"))
    for name in ("FAKE_POWER_SIGNALS", "FAKE_RTL_PACE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    arrived: queue.Queue[int] = queue.Queue()
    go = threading.Semaphore(0)

    class Held(receiver.IqLines):
        def __init__(self, rate: int, gain_db: float, **_: object) -> None:
            self.t0, self.fed = time.time(), 0
            self.clock = FakeClock(now=self.t0)
            super().__init__(rate, gain_db, clock=self.clock)
            self.quarters: dict[int, int] = {}

        def feed(self, center_hz: int, x: np.ndarray) -> None:
            self.fed += len(x)
            self.clock.now = self.t0 + self.fed / RATE
            super().feed(center_hz, x)
            n = self.quarters[center_hz] = self.quarters.get(center_hz, 0) + 1
            if n == 8:
                arrived.put(center_hz)
                assert go.acquire(timeout=30)

    monkeypatch.setattr(receiver, "IqLines", Held)  # look.py imports it when a look names
    r = Running(make_app(tmp_path))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/v1/receivers", dongle)[0] == 200
    yield r, arrived, go
    for _ in range(4):
        go.release()
    r.close()


def rows(answer: dict) -> tuple[list[float], list[bytes]]:
    return ([t for t, _ in answer["rows"]], [base64.b64decode(line) for _, line in answer["rows"]])


def test_while_a_look_names_stations_its_waterfall_draws_the_iq_they_are_read_from(
    held_naming: tuple[Running, queue.Queue[int], threading.Semaphore],
) -> None:
    r, arrived, go = held_naming
    url = "/api/v1/receivers/x/waterfall"
    assert r.call("GET", url)[1]["looking"] is None
    assert r.call("POST", LOOK, {"groups": ["broadcast"], "rds": True})[0] == 200
    places = []
    for _ in range(2):  # two clusters: VALLEY's and RIVER's
        center = arrived.get(timeout=60)
        status, w = r.call("GET", url)
        assert status == 200, w
        assert (w["looking"], w["center_hz"], w["sample_rate"]) == ("naming", center, RATE)
        assert (w["lo_hz"], w["hi_hz"]) == (center - RATE // 2, center + RATE // 2)
        assert w["viewing"] is False and w["trouble"] is None  # the look has it, not a view
        times, lines = rows(w)
        assert 14 <= len(times) <= 16  # two seconds, eight lines a second
        assert all(len(line) == receiver.LINE_BINS for line in lines)
        assert (times[-1] - times[0]) / (len(times) - 1) == pytest.approx(0.125, abs=0.01)
        assert times[0] > w["moved_at"]  # every line is from this place
        places.append(w["moved_at"])
        later = r.call("GET", f"{url}?since={times[-1]}")[1]
        assert later["rows"] == [] and later["moved_at"] == w["moved_at"]
        go.release()
    assert places[1] > places[0]
    wait_for(lambda: r.call("GET", LOOK)[1]["look"]["phase"] in ("done", "error"), 60)
    job = r.call("GET", LOOK)[1]["look"]
    assert job["phase"] == "done", job
    named = sorted((s.get("rds") or {}).get("ps") for s in job["signals"])
    assert named == ["RIVER", "VALLEY"]
    assert r.app.radio.looking("x") == (None, None)
    # Past the surface on purpose: no route says whether the look still holds the IQ
    # picture, and one kept after naming is memory that never comes back.
    assert r.app.radio._look_job.lines == {}  # no picture kept once naming is over
