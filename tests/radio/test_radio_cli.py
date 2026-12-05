# SPDX-License-Identifier: Apache-2.0
"""`wavescribe radio` output: what a scan says about the lines it marks and the range it cut."""

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

import wavescribe.cli as cli
from tests.support.agent import HEARD_KEYS
from tests.support.audio import EnergyVad
from tests.support.commands import run
from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.look import power_on_path
from tests.support.pipeline import ENTRY
from tests.support.radio import sky as sky  # a fixture
from tests.support.radio_cli import RX
from wavescribe import pipeline
from wavescribe.cli import main
from wavescribe.config import parse_sdr_source
from wavescribe.invocation import typed
from wavescribe.radio import bandplan, holders, scan
from wavescribe.radio import cli as radio_cli
from wavescribe.sources import sdr

STATIONS = (
    '[[device]]\nid = "a"\nserial = "00001234"\ncenter_mhz = 99.0\ngain_db = 30\n\n'
    '[[station]]\nid = "one"\nlanguage = "es-ES"\nfm_mhz = 99.0\ndevice = "a"\n'
)


def line(**s) -> str:
    return radio_cli._signal_line(
        {"mhz": 122.4, "snr_db": 12.0, "mode": "am", "privacy": "utility", **s}
    )


def test_marked_lines_say_whose_they_probably_are() -> None:
    assert "another receiver's clock, not a transmission" in line(spur=True, clock_hz=2_400_029)
    assert "receiver's own spur" in line(spur=True)
    assert "spur" not in line() and "clock" not in line()


def test_a_scan_says_which_part_of_the_range_it_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    asked = []

    def fake_scan(serial, start, stop, region, **_kw):
        asked.append((start, stop))
        return None, []

    monkeypatch.setattr("wavescribe.radio.scan.scan", fake_scan)
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.record", lambda *_a, **_k: None)
    assert main(["radio", "scan", "a", "20:30"]) == 0
    err = capsys.readouterr().err
    assert asked == [(24_000_000, 30_000_000)]
    assert "scanning 24 to 30 MHz of the 20 to 30 MHz asked for" in err
    assert "below 24 MHz needs a receiver that reaches shortwave" in err


def test_a_scan_from_the_command_line_is_saved_with_its_receiver_and_what_was_scanned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "stations.toml").write_text(
        '[[device]]\nid = "a"\nserial = "00001234"\ncenter_mhz = 98.0\ngain_db = 30\n'
        '[[station]]\nid = "s"\nlanguage = "es"\nstream = "http://example.test/s"\n'
    )

    def no_dongles():
        raise AssertionError("the receiver comes from the config: no dongle is listed")

    monkeypatch.setattr("wavescribe.sources.sdr.list_dongles", no_dongles)
    monkeypatch.setattr("wavescribe.radio.scan.scan", lambda *_a, **_k: (None, []))
    saved = []
    monkeypatch.setattr(
        "wavescribe.radio.catalog.Catalog.record", lambda _self, _signals, **kw: saved.append(kw)
    )
    assert main(["radio", "scan", "a", "144:146", "--config", "stations.toml"]) == 0
    assert (
        main(["radio", "scan", "00001234", "fm", "--region", "cept", "--config", "stations.toml"])
        == 0
    )
    assert [(kw["serial"], kw["device"], kw["what"]) for kw in saved] == [
        ("00001234", "a", "144 to 146 MHz"),
        ("00001234", "a", "FM broadcast"),
    ]


def test_a_scan_shows_the_sweeps_warnings_and_flags_old_spurs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from types import SimpleNamespace

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    sweep = SimpleNamespace(warnings=["the tuner's PLL didn't lock twice during this sweep"])
    monkeypatch.setattr("wavescribe.radio.scan.scan", lambda *_a, **_k: (sweep, []))
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.record", lambda *_a, **_k: None)
    old = {"00001234": {"t": 1.0, "count": 3, "bin_hz": None}}
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.spur_info", lambda _self: old)
    assert main(["radio", "scan", "a", "144:146"]) == 0
    err = capsys.readouterr().err
    assert "# warning: the tuner's PLL didn't lock twice" in err
    assert f"learn them again with `{typed('radio spurs a --learn')}`" in err


@pytest.mark.parametrize(
    ("found", "said"),
    [
        ([], "# 0 signals in 0 s; kept in data/radio/heard.json"),
        (
            ["clock"] * 4,
            "# 0 signals in 0 s, and 4 lines that are probably another receiver's "
            "clock; kept in data/radio/heard.json",
        ),
        (
            ["real", "clock", "spur", "spur"],
            "# 1 signal in 0 s, and 1 line that is probably "
            "another receiver's clock and 2 of the receiver's own spurs; kept in "
            "data/radio/heard.json",
        ),
    ],
)
def test_a_scan_counts_clock_lines_and_spurs_apart_from_signals(
    found: list[str], said: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An airband scan said "4 signals", all four another receiver's clock."""
    from wavescribe.radio.scan import Signal

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    signals = [
        Signal(
            122_400_000 + i * 2_400_000,
            -30.0,
            12.0,
            2_000.0,
            mode="am",
            spur=kind != "real",
            clock_hz=2_400_029 if kind == "clock" else None,
        )
        for i, kind in enumerate(found)
    ]
    monkeypatch.setattr("wavescribe.radio.scan.scan", lambda *_a, **_k: (None, signals))
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.record", lambda *_a, **_k: None)
    monkeypatch.setattr(radio_cli.time, "time", lambda: 1_000.0)
    assert main(["radio", "scan", "a", "airband"]) == 0
    out, err = capsys.readouterr()
    assert err.splitlines()[-1] == said
    assert len(out.splitlines()) == len(found)  # each still listed, and marked


def test_spurs_learnt_at_the_new_resolution_need_no_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    new = {"00001234": {"t": 1.0, "count": 1, "bin_hz": 5_468.75}}
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.spur_info", lambda _self: new)
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.spurs", lambda _self, _s: [144_500_000])
    assert main(["radio", "spurs", "a"]) == 0
    out = capsys.readouterr()
    assert "144.50000 MHz" in out.out and "learn them again" not in out.err


def test_no_output_names_a_dongle_by_its_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from wavescribe.radio.catalog import Catalog
    from wavescribe.radio.scan import Signal

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "stations.toml").write_text(STATIONS)
    heard = Signal(
        freq_hz=99_000_000,
        level_db=-40.0,
        snr_db=20.0,
        width_hz=1e5,
        band="fm",
        label="FM",
        mode="wfm",
        privacy="broadcast",
    )
    Catalog().record([heard], serial="00001234", start_hz=88e6, stop_hz=108e6)
    Catalog().record(
        [dataclasses.replace(heard, freq_hz=101_000_000)],
        serial="00009876",
        start_hz=100e6,
        stop_hz=102e6,
    )
    assert main(["radio", "heard", "--json"]) == 0
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [r.get("device") for r in rows] == ["a", "…9876"]  # no receiver uses it any more
    assert all(set(r) == HEARD_KEYS for r in rows)
    assert not any("serial" in r for r in rows)

    monkeypatch.setattr("wavescribe.radio.scan.scan", lambda *_a, **_k: (None, []))
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.record", lambda *_a, **_k: None)
    assert main(["radio", "scan", "a", "fm", "--region", "cept"]) == 0
    assert main(["radio", "spurs", "a"]) == 0
    assert main(["radio", "spurs", "a", "--forget"]) == 0
    out = capsys.readouterr()
    assert "on receiver A at 30 dB gain" in out.err and "No spurs learnt for receiver A" in out.out
    assert "Forgot receiver A's spurs." in out.out
    assert "1234" not in out.out + out.err

    monkeypatch.setattr("wavescribe.sources.sdr.list_dongles", lambda: [{"serial": "00004321"}])
    assert main(["radio", "spurs", "b"]) == 1
    err = capsys.readouterr().err
    assert "plugged in: …4321; Radio → My setup and" in err and "00004321" not in err
    assert radio_cli.resolve_receiver("00004321", None).name == "the dongle …4321"


SERVE_HOLDS = {
    "pid": 4001,
    "program": "rtl_sdr",
    "other_wavescribe": True,
    "wavescribe_pid": 4000,
    "serve": True,
}


@pytest.mark.parametrize(
    ("held", "said"),
    [
        (
            SERVE_HOLDS,
            "receiver A is busy: Wavescribe itself has it open (serve, process 4000). "
            "Do it from the page instead: Radio → Look around, which uses the receivers that "
            "write no station. Or stop serve, or use another receiver",
        ),
        (
            {**SERVE_HOLDS, "serve": False},
            "receiver A is busy: another Wavescribe command has it open (process 4000). Wait for "
            "it to end or stop it, or use another receiver",
        ),
        (
            {
                "pid": 3001,
                "program": "sdrpp",
                "other_wavescribe": False,
                "wavescribe_pid": None,
                "serve": False,
            },
            "receiver A is busy: sdrpp (process 3001) has it open. Close it, or use another "
            "receiver",
        ),
        # Not known for sure (not macOS, or the registry didn't say): nothing is named.
        (
            None,
            "receiver A is busy: another program has it open (Wavescribe's serve, an SDR "
            "program, or another rtl_ tool). Close it, or use another receiver; if it is "
            "serve, do it from the page instead: Radio → Look around, which uses the "
            "receivers that write no station",
        ),
    ],
)
def test_a_busy_receiver_names_what_holds_it_and_only_that(
    held, said, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from wavescribe.radio.scan import Busy

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    # Another serve runs on this machine, but it isn't what holds this receiver.
    others = {"00009999": SERVE_HOLDS}
    monkeypatch.setattr(holders, "held_elsewhere", lambda: {"00001234": held} if held else others)

    def holds(*_a, **_k):
        raise Busy()

    monkeypatch.setattr("wavescribe.radio.scan.scan", holds)
    assert main(["radio", "scan", "a", "fm", "--region", "cept"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == f"wavescribe: {said}"


@pytest.mark.parametrize(
    ("command", "found"),
    [
        ("/x/.venv/bin/python /x/.venv/bin/wavescribe serve --port 8795", True),
        ("uv run wavescribe serve", True),
        ("/usr/bin/caffeinate -s /x/python -m wavescribe serve --lan", True),
        ("uv run wavescribe radio scan a fm", False),
        ("vim wavescribe-serve.md", False),
    ],
)
def test_a_running_serve_is_found_however_it_was_started(command, found) -> None:
    assert bool(holders.SERVE.search(command)) is found


def test_messages_name_and_list_things_as_the_page_does() -> None:
    from wavescribe.radio.words import joined, masked_serial, receiver_name, sentence, them

    assert receiver_name("a") == "A" and receiver_name("roof") == "roof"
    assert joined(["FM 1"]) == "FM 1" and joined(["FM 1", "FM 2", "the monitor"]) == (
        "FM 1, FM 2 and the monitor"
    )
    assert them(["FM 1"]) == "it" and them(["FM 1", "FM 2"]) == "them"
    assert sentence("which language?") == "Which language?" and sentence("a b") == "A b."
    assert masked_serial("00001234") == "…1234" and masked_serial("12") == "…2"


def test_spurs_are_learnt_on_shortwave_by_a_receiver_that_reaches_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner(RX.serial, said)
    asked: list[tuple[float, float]] = []

    def learn(serial: str, start: float, stop: float, **_: object):
        asked.append((start, stop))
        return scan.Sweep(int(start), int(stop), 1000.0, np.zeros(0), np.zeros(0), 0), []

    monkeypatch.setattr(scan, "learn_spurs", learn)
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.save_spurs", lambda *_a, **_k: None)
    assert main(["radio", "spurs", "a", "sw-49m", "--learn"]) == 0
    assert asked and asked[0][0] < 6_000_000 and "outside" not in capsys.readouterr().err
    # Everything is 24 MHz and up, and says so: shortwave is scanned by its bands.
    assert radio_cli._parse_range("all", "cept", sdr.reach(RX.serial)) == (
        24_000_000,
        1_766_000_000,
        "24 to 1766 MHz",
    )


def test_tuning_shortwave_asks_the_language_and_warns_of_auto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner(RX.serial, said)
    listened: list[str] = []
    monkeypatch.setattr(cli, "cmd_listen", lambda args: listened.append(args.source) or 0)
    with pytest.raises(SystemExit):  # no language: asked, as anywhere
        main(["radio", "tune", "a", "6.035", "--mode", "am"])  # made up
    assert "--language" in capsys.readouterr().err
    said = "With the language left to be detected, noise can come out as words that weren't said."
    assert main(["radio", "tune", "a", "6.035", "--mode", "am", "--language", "auto"]) == 0
    assert listened and said in capsys.readouterr().err
    assert main(["radio", "tune", "a", "6.035", "--mode", "am", "--language", "es"]) == 0
    assert said not in capsys.readouterr().err


def test_below_30_mhz_the_command_line_runs_at_the_bands_gain_unless_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)  # at 30 dB
    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner(RX.serial, said)
    band = bandplan.region_band("sw-49m", "cept")
    assert band is not None and band.gain_db is not None and band.gain_db < 30
    gains: list[float] = []

    def swept(*_a, gain_db: float, **_k):
        gains.append(gain_db)
        return scan.Sweep(5_900_000, 6_200_000, 1000.0, np.zeros(0), np.zeros(0), 0), []

    monkeypatch.setattr(scan, "scan", lambda *a, gain_db, **k: (swept(gain_db=gain_db)[0], []))
    monkeypatch.setattr(scan, "learn_spurs", swept)
    monkeypatch.setattr("wavescribe.radio.catalog.Catalog.save_spurs", lambda *_a, **_k: None)
    for cmd, more in (("scan", []), ("spurs", ["--learn"])):
        at = ["radio", cmd, "a", "--region", "cept", *more]
        assert main([*at[:3], "sw-49m", *at[3:]]) == 0
        assert main([*at[:3], "sw-49m", *at[3:], "--gain", "20"]) == 0
        assert main([*at[:3], "fm", *at[3:]]) == 0  # above 30 MHz: its own
    assert gains == [band.gain_db, 20, 30] * 2
    # A tune: the band's below 30 MHz, a gain given there honoured, its own above.
    tuned: list[sdr.SdrDevice] = []

    def listen(args) -> int:
        tuned.append(args.tuned_stations[0].sdr.device)
        return 0

    monkeypatch.setattr(cli, "cmd_listen", listen)
    lang = ["--language", "es", "--region", "cept"]
    assert main(["radio", "tune", "a", "6.07", "--mode", "am", *lang]) == 0
    assert main(["radio", "tune", "a", "6.07", "--mode", "am", "--gain", "20", *lang]) == 0
    assert main(["radio", "tune", "a", "98.0", *lang]) == 0
    capsys.readouterr()
    assert [bandplan.device_gain(d)[0] for d in tuned] == [band.gain_db, 20, 30]
    assert [d.hf_gain_db for d in tuned] == [None, 20, None]
    # A source given to listen: its gain, given below 30 MHz, is honoured there.
    given = parse_sdr_source("sdr:00001234/6.07?gain=20&mode=am", "cept").device
    assert bandplan.device_gain(given) == (20, None)
    none = parse_sdr_source("sdr:00001234/6.07?mode=am", "cept").device
    assert bandplan.device_gain(none)[0] == band.gain_db


class Opened(Exception):
    """Stands in for the pipeline: the source it would run is built, and nothing more."""


def test_a_tune_reaches_the_receiver_at_its_own_gain_under_the_bands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from types import SimpleNamespace

    from wavescribe import build, pipeline

    monkeypatch.chdir(tmp_path)
    low = RX._replace(gain_db=5.0)  # its own is under the band's figure
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: low)
    for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
        sdr.note_tuner(RX.serial, said)
    band = bandplan.region_band("sw-49m", "cept")
    assert band is not None and band.gain_db is not None and band.gain_db > 5.0
    opened: list[sdr.SdrDevice] = []

    def source(_sid: str, tuning) -> None:
        opened.append(tuning.device)

    def pipeline_of(stations, *_a, source_factory, **_k):
        source_factory(stations[0])
        raise Opened

    plan = SimpleNamespace(asr={"tuned": [SimpleNamespace(id="asr")]}, mt=None)
    monkeypatch.setattr(pipeline, "plan_models", lambda *_a, **_k: plan)
    monkeypatch.setattr(cli, "warn_noncommercial", lambda _p: [])
    monkeypatch.setattr(cli, "open_store", lambda *_a, **_k: None)
    monkeypatch.setattr(cli, "open_alerter", lambda *_a, **_k: None)
    monkeypatch.setattr(build, "open_pipeline", pipeline_of)
    monkeypatch.setattr(sdr, "SdrChannelSource", source)
    monkeypatch.setattr("shutil.which", lambda tool: f"/bin/{tool}")
    lang = ["--language", "es", "--region", "cept"]
    for more in ([], ["--gain", "20"]):
        with pytest.raises(Opened):
            main(["radio", "tune", "a", "6.07", "--mode", "am", *more, *lang])
    capsys.readouterr()
    assert [bandplan.device_gain(d)[0] for d in opened] == [5.0, 20]
    assert [(d.gain_db, d.hf_gain_db) for d in opened] == [(5.0, None), (20, 20)]


@pytest.mark.parametrize(
    "argv",
    [
        ["scan", "a", "sw-49m"],
        ["spurs", "a", "sw-49m", "--learn"],
        ["tune", "a", "6.07", "--language", "es"],
        ["rds", "a", "98.0"],
        ["watch", "a", "5.95:6.15", "--language", "es"],
    ],
)
@pytest.mark.parametrize("gain", ["0", "-3", "nan"])
def test_every_radio_command_refuses_a_gain_of_0_or_below(
    argv: list[str], gain: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """0 would be rtl_sdr's automatic gain to one command and a manual 0 dB to another."""
    with pytest.raises(SystemExit) as e:
        main(["radio", *argv, "--gain", gain])
    assert e.value.code == 2
    assert "argument --gain: must be above 0 dB, e.g. 30" in capsys.readouterr().err


@pytest.fixture
def two_metres(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with receiver A, the stand-in rtl_power on the PATH; returns the home."""
    power_on_path(tmp_path, monkeypatch)
    monkeypatch.setattr(holders, "held_elsewhere", dict)  # never this machine's dongles
    h = tmp_path / "h"
    (h / "config").mkdir(parents=True)
    (h / "config" / "stations.toml").write_text(
        '[radio]\nregion = "cept"\n\n'
        '[[device]]\nid = "a"\nserial = "00001234"\ncenter_mhz = 98.0\ngain_db = 30\n'
    )
    return h


def found(out: str) -> list[tuple[str, float, str]]:
    """Each line of a scan: its frequency, its strength and what is said after it."""
    return [
        (line.split()[0], float(line.split()[2]), line.partition(" · ")[2])
        for line in out.splitlines()
    ]


def test_a_watch_sweeps_again_and_lists_lowest_first_with_strength(
    two_metres: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "145.5:12:20,144.8:12:30")
    argv = ("radio", "scan", "a", "144:146", "--no-rds", "--watch", "0.02")
    code, out, err = run(capsys, two_metres, *argv)
    assert code == 0, err
    got = found(out)
    assert [mhz for mhz, _db, _said in got] == ["144.80000", "145.50000"]  # lowest first
    assert got[0][1] > got[1][1] > 8  # each with its strength over the noise
    sweeps = {said for _mhz, _db, said in got}
    assert len(sweeps) == 1 and sweeps.pop().startswith("heard in ")
    n = int(got[0][2].split()[2])
    assert n >= 2 and got[0][2] == f"heard in {n} of {n} sweeps"  # swept again and again
    assert "# 2 signals in " in err


def test_spurs_learnt_with_no_antenna_are_marked_and_kept_out_of_heard(
    two_metres: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    own = "145.2:5:15"
    monkeypatch.setenv("FAKE_POWER_SIGNALS", own)  # no antenna: only its own line
    code, out, err = run(capsys, two_metres, "radio", "spurs", "a", "144:146", "--learn")
    assert code == 0 and "scans with receiver A will flag them" in err, err
    [learnt] = out.split()[::2]
    assert abs(float(learnt) - 145.2) < 0.005
    assert run(capsys, two_metres, "radio", "spurs", "a")[1] == out  # kept

    monkeypatch.setenv("FAKE_POWER_SIGNALS", f"{own},144.8:12:30")  # the antenna back on
    code, out, err = run(capsys, two_metres, "radio", "scan", "a", "144:146", "--no-rds")
    assert code == 0, err
    said = {mhz: said for mhz, _db, said in found(out)}
    assert said == {"144.80000": "", "145.20000": "probably the receiver's own spur"}
    assert "1 signal in " in err and "1 of the receiver's own spurs" in err
    heard = run(capsys, two_metres, "radio", "heard")[1]
    assert [line.split()[0] for line in heard.splitlines()] == ["144.80000"]

    code, out, _ = run(capsys, two_metres, "radio", "spurs", "a", "--forget")
    assert (code, out) == (0, "Forgot receiver A's spurs.\n")
    assert run(capsys, two_metres, "radio", "spurs", "a")[1].startswith("No spurs learnt for ")


def test_radio_tune_transcribes_what_is_said_on_a_frequency(
    sky: Path, two_metres: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``radio tune``: the stand-in receiver hears a transmitter keyed now and then on 2 m;
    the line it says (stand-in speech and voice models) is printed, and nothing is added."""
    keyed = {"kind": "nfm", "mhz": 145.5, "tone_hz": 1000, "period_s": 2.048, "on_s": 1.024}
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": [keyed]}))
    plan = pipeline.Plan(vad=(ENTRY, Path()), asr={"tuned": (ENTRY, Path())}, mt=None)
    monkeypatch.setattr(pipeline, "plan_models", lambda *_a, **_k: plan)
    real = pipeline.Pipeline

    def stand_ins(*a, **k) -> pipeline.Pipeline:
        k.update(vad_factory=lambda _p: EnergyVad())
        return real(*a, transcriber_factory=lambda _e, _p: SpeakingTranscriber(), **k)

    monkeypatch.setattr(pipeline, "Pipeline", stand_ins)
    argv = ("radio", "tune", "a", "145.5", "--language", "pt-PT", "--no-gate", "--no-alerts")
    code, out, err = run(capsys, two_metres, *argv, "--no-store", "--duration", "6")
    assert code == 0, err
    assert "# 145.5 MHz nfm on receiver A: " in err
    assert "Corte de água amanhã" in out, (out, err)
    assert not (two_metres / "config" / "ui.toml").exists()  # no station was added


def test_radio_rds_opens_at_the_gain_every_command_runs_at(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``radio rds`` takes its gain from the one home the other commands do: the receiver's
    own, capped only through an upconverter, or ``--gain`` as given."""
    gains: list[str] = []

    class Opened(Exception):
        pass

    def capture(cmd: list[str], *_a: object, **_k: object) -> None:
        gains.append(cmd[cmd.index("-g") + 1])
        raise Opened

    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)  # at 30 dB
    monkeypatch.setattr("shutil.which", lambda _n: "/bin/rtl_sdr")
    monkeypatch.setattr("wavescribe.terms.terms_needed", lambda *_a: None)
    monkeypatch.setattr(sdr, "rtl_tool", capture)
    for argv in (["27.185"], ["6.07"], ["6.07", "--gain", "20"], ["98.0"]):
        if argv[0] == "6.07" and not sdr.tuner_found(RX.serial)[0]:
            for said in ("Found Rafael Micro R828D tuner", "RTL-SDR Blog V4 Detected"):
                sdr.note_tuner(RX.serial, said)
        with pytest.raises(Opened):
            main(["radio", "rds", "a", *argv])
    capsys.readouterr()
    sw = bandplan.region_band("sw-49m", "cept")
    assert sw is not None and sw.gain_db is not None
    assert gains == ["30", f"{sw.gain_db:g}", "20", "30"]  # CB on a plain receiver: its own


@pytest.mark.usefixtures("kept_tuners")
def test_a_v4_scans_shortwave_from_a_fresh_command_and_its_tuner_is_kept(
    sky: Path, two_metres: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``radio scan a sw-49m`` as RADIO.md shows it: in a process that never opened the V4,
    the command opens it to read its tuner, then scans; what it read is kept in the home and
    read back by the next command, which opens nothing to know it."""
    from wavescribe.radio import tuners

    monkeypatch.setenv("FAKE_POWER_SIGNALS", "6.07:4:30")
    monkeypatch.setenv("FAKE_RTL_TUNERS", "00001234=Rafael Micro R828D")  # a V4 to rtl_power too
    monkeypatch.setenv("FAKE_RTL_V4", "00001234")
    assert not sdr.tuner_found("00001234")[0]
    code, _out, err = run(capsys, two_metres, "radio", "scan", "a", "sw-49m", "--no-rds")
    assert code == 0, err
    assert "below 24 MHz" not in err and sdr.tuner_for("00001234") == bandplan.V4
    assert json.loads((two_metres / "data" / tuners.KEPT).read_text()) == {
        "00001234": {"tuner": "R828D", "hf": True}
    }
    sdr.forget_tuners()  # a fresh process
    monkeypatch.setenv("PATH", "/nonexistent")  # nothing can be opened now
    tuners.keep_in(two_metres / "data")
    assert sdr.tuner_for("00001234") == bandplan.V4


def test_a_receiver_not_known_to_reach_shortwave_is_never_tuned_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``radio tune a 7.2`` and ``listen sdr:<serial>/7.2`` on a plain receiver, or one that
    hasn't said which tuner it has, are refused in its tuner's words: nothing opens it there."""
    from wavescribe.config import ConfigError

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))  # no rtl tool to read its tuner with
    monkeypatch.setattr(radio_cli, "resolve_receiver", lambda *_a: RX)
    listened: list[str] = []
    monkeypatch.setattr(cli, "cmd_listen", lambda args: listened.append(args.source) or 0)
    for said in ((), ("Found Rafael Micro R820T tuner",)):
        for line in said:
            sdr.note_tuner(RX.serial, line)
        with pytest.raises(ConfigError) as e:
            parse_sdr_source(f"sdr:{RX.serial}/7.2", "cept")
        assert e.value.code == "not_reached" and "no lower" in str(e.value), said
        assert main(["radio", "tune", "a", "7.2", "--mode", "am", "--language", "es"]) != 0
        assert "no lower" in capsys.readouterr().err and not listened, said
    sdr.note_tuner(RX.serial, "RTL-SDR Blog V4 Lite Detected")  # its upconverter
    assert parse_sdr_source(f"sdr:{RX.serial}/7.2", "cept").freq_hz == 7_200_000


def test_a_receiver_set_aside_is_never_opened_to_read_its_tuner(
    sky: Path, two_metres: Path, capsys
) -> None:
    """Set aside for another program (saved with the page's settings), receiver A isn't
    opened even for a moment: ``radio bands`` reads no tuner of it. Used again, it is read."""
    settings = two_metres / "config" / "ui.toml"
    settings.write_text("[device_overrides.a]\nset_aside = true\n")
    code, _out, err = run(capsys, two_metres, "radio", "bands")
    assert code == 0, err
    assert not sky.exists() and not sdr.tuner_found("00001234")[0]
    settings.write_text("")
    code, _out, err = run(capsys, two_metres, "radio", "bands")
    assert code == 0 and sky.exists() and sdr.tuner_found("00001234")[0], err
