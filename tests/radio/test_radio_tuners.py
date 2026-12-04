# SPDX-License-Identifier: Apache-2.0
"""Each receiver's tuner (sources/sdr.py, radio/bandplan.py): read from the "Found … tuner" line
of the first rtl_sdr that opens its dongle, kept by serial, never asked otherwise; what it tunes,
gaps and all, is checked wherever that receiver is tuned, in the tuner's own words."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.live import fake_rtl as fake_rtl  # a fixture
from tests.support.live import tuner_read
from tests.support.wait import wait_for
from wavescribe.config import SdrDevice
from wavescribe.dsp import check_tunable
from wavescribe.radio import service
from wavescribe.radio.bandplan import NOT_KNOWN, TUNERS
from wavescribe.sources import sdr

DEVICES = (
    {"id": "a", "serial": "TEST0001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "c", "serial": "TEST0003", "center_mhz": 120.3, "gain_db": 20},
)


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    raw = {
        "defaults": {"language": "es-ES", "translate_to": ["en"]},
        "radio": {"region": "cept"},
        "device": list(DEVICES),
        "station": [{"id": "s", "name": "S", "stream": "http://example.test/s"}],
    }
    r = Running(make_app(tmp_path, stations=raw))
    yield r
    r.close()


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("Found Rafael Micro R828D tuner", (True, "R828D")),
        ("Found Rafael Micro R820T tuner", (True, "R820T")),
        ("Found Elonics E4000 tuner", (True, "E4000")),
        ("Found Fitipower FC0012 tuner", (True, "FC0012")),
        ("Found Fitipower FC0013 tuner", (True, "FC0013")),
        ("Found FCI 2580 tuner", (True, None)),  # one not listed: not checked
        ("Found 1 device(s):", (False, None)),
        ("No E4000 tuner found, aborting.", (False, None)),
    ],
)
def test_the_tuner_is_read_from_librtlsdrs_found_line(line: str, said: tuple) -> None:
    assert sdr.tuner_said(line) == said


def stand_in_dongle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tuners: str
) -> sdr.RtlSdrDevice:
    exe = tmp_path / "rtl_sdr"
    fake = Path(__file__).parents[1] / "fake_rtl_sdr.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_RTL_TUNERS", tuners)
    monkeypatch.setenv("FAKE_RTL_MAX_BYTES", "200000")  # it ends, as an unplugged dongle does
    config = SdrDevice("c", "TEST0003", 120_300_000, 20.0)
    return sdr.RtlSdrDevice(config, command=str(exe), backoff_initial=0.05)


class Nothing:
    def _feed(self, *a: object) -> None:
        pass

    def _disconnected(self, *a: object) -> None:
        pass


def opened(dev: sdr.RtlSdrDevice, times: int = 1) -> None:
    """Run the dongle until rtl_sdr has started ``times`` times (each run ends by itself)."""
    nothing = Nothing()
    dev.attach(nothing)  # type: ignore[arg-type]
    try:
        wait_for(lambda: dev.reconnects >= times, 20)
    finally:
        dev.detach(nothing)  # type: ignore[arg-type]


def test_the_first_open_says_which_tuner_a_dongle_has_and_it_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dev = stand_in_dongle(tmp_path, monkeypatch, "TEST0003=Elonics E4000")
    assert sdr.tuner_found("TEST0003") == (False, None)  # not opened yet: not checked
    opened(dev)
    assert sdr.tuner_found("TEST0003") == (True, "E4000")
    assert sdr.tuner_for("TEST0003") is TUNERS["E4000"]
    # Each open says it again, and a later one that says otherwise is the dongle there now (a
    # serial two dongles have).
    monkeypatch.setenv("FAKE_RTL_TUNERS", "TEST0003=Rafael Micro R820T")
    opened(dev, 2)
    assert sdr.tuner_found("TEST0003") == (True, "R820T")


def test_an_unknown_tuner_line_reads_as_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dev = stand_in_dongle(tmp_path, monkeypatch, "TEST0003=FCI 2580")
    opened(dev)
    assert sdr.tuner_found("TEST0003") == (False, None) and sdr.tuner_for("TEST0003") is None
    # A later run naming a tuner that is listed says which it is.
    monkeypatch.setenv("FAKE_RTL_TUNERS", "TEST0003=Elonics E4000")
    opened(dev, 2)
    assert sdr.tuner_found("TEST0003") == (True, "E4000")


def test_a_v4_lite_says_r820t_and_reaches_shortwave_through_its_upconverter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As one measured says it: "Found Rafael Micro R820T tuner", "RTL-SDR Blog V4 Lite Detected".
    opened(stand_in_dongle(tmp_path, monkeypatch, "TEST0003=Rafael Micro R820T"))
    tuner = sdr.tuner_for("TEST0003")
    assert sdr.tuner_found("TEST0003") == (True, "R820T") and tuner is not None
    assert (tuner.name, tuner.hf, tuner.ranges) == ("R820T", True, ((500_000, 1_766_000_000),))
    assert tuner.paths == ((500_000, 28_800_000), (28_800_000, 1_766_000_000))
    sdr.forget_tuners()
    monkeypatch.setenv("FAKE_RTL_PLAIN", "TEST0003")  # an R820T and nothing more: no upconverter
    opened(stand_in_dongle(tmp_path, monkeypatch, "TEST0003=Rafael Micro R820T"))
    assert sdr.tuner_for("TEST0003") is TUNERS["R820T"]


# -- the E4000's gap ------------------------------------------------------------------------------


def test_the_e4000s_gap_refuses_with_the_tuners_words() -> None:
    e4000 = TUNERS["E4000"]
    with pytest.raises(ValueError) as e:
        check_tunable(1_175_000_000, e4000)
    assert str(e.value) == (
        "the receiver's E4000 tuner doesn't tune 1100 to 1250 MHz: it tunes "
        "52 to 1100 and 1250 to 2200 MHz"
    )
    check_tunable(1_100_000_000, e4000)
    check_tunable(2_000_000_000, e4000)  # above what an R820T reaches, within the E4000's
    with pytest.raises(ValueError, match="tunes 52 to 1100 and 1250 to 2200 MHz, no lower"):
        check_tunable(40_000_000, e4000)
    with pytest.raises(ValueError, match="the receiver tunes 24 to 1766 MHz, no higher"):
        check_tunable(2_000_000_000, NOT_KNOWN)  # not known: the R820T's range, as before
    with pytest.raises(ValueError, match="tunes 24 to 1766 MHz, no lower: below 24 MHz"):
        check_tunable(10_000_000, TUNERS["R828D"])  # most dongles: the same words, known or not


def test_a_receiver_with_an_e4000_refuses_its_gap_everywhere_it_is_tuned(
    fake_rtl: Path, node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_TUNERS", "TEST0003=Elonics E4000")
    tuner_read(node, "c", 120.3)
    words = "doesn't tune 1100 to 1250 MHz: it tunes 52 to 1100 and 1250 to 2200 MHz"
    body = {"device": "c", "mhz": 1175, "language": "en"}
    status, err = node.call("POST", "/api/v1/radio/tune", body)
    assert status == 409 and err["code"] == "not_reached"
    assert err["error"] == f"The receiver's E4000 tuner {words}."
    status, err = node.call("POST", "/api/v1/radio/hand/c", {"mhz": 1175})
    assert status == 409 and words in err["error"]
    status, err = node.call(
        "POST", "/api/manage/radio/scan", {"device": "c", "start_mhz": 1150, "stop_mhz": 1160}
    )
    assert status == 400 and words in err["error"]
    status, err = node.call("POST", "/api/manage/receivers/c/move", {"center_mhz": 1175})
    assert status == 400 and err["error"] == f"Receiver C's E4000 tuner {words}."
    # Receiver A's tuner isn't known yet: the R820T's range, as before.
    status, err = node.call("POST", "/api/manage/receivers/a/move", {"center_mhz": 2000})
    assert status == 400 and err["error"] == "Receiver A tunes 24 to 1766 MHz, no higher."


@pytest.mark.usefixtures("kept_tuners")
def test_a_kept_v4_is_corrected_by_the_next_open_of_its_serial(tmp_path: Path) -> None:
    """Kept as a V4, a serial another dongle has too (a stock 00000001) is the dongle opened
    last: a plain one's open names its tuner and no upconverter, and 7.2 MHz is refused again,
    kept so. A V4 says it again on each open."""
    from wavescribe.radio import tuners
    from wavescribe.radio.bandplan import V4

    tuners.keep_in(tmp_path)
    v4 = ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected", "Tuned to 100000000 Hz.")
    for line in v4:
        sdr.note_tuner("00000001", line)
    assert sdr.tuner_for("00000001") == V4
    for line in ("Found Rafael Micro R820T tuner", "Tuned to 100000000 Hz."):
        sdr.note_tuner("00000001", line)
    with pytest.raises(ValueError, match="no lower"):
        check_tunable(7_200_000, sdr.reach("00000001"))
    sdr.forget_tuners()  # the next command reads what was kept
    tuners.keep_in(tmp_path)
    assert sdr.tuner_for("00000001") == TUNERS["R820T"]
    for line in v4:
        sdr.note_tuner("00000001", line)
    assert sdr.tuner_for("00000001") == V4
