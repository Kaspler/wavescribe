# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from wavescribe import __version__
from wavescribe.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_the_version_is_pyprojects() -> None:
    """pyproject.toml holds the version alone: the package says the one installed from it."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert __version__ == project["version"]


def test_a_test_build_says_its_own_version_not_the_releases() -> None:
    # What macos/scripts/build-python.sh writes into a test build's package, as it is imported.
    code = (
        "import sys, types; built = types.ModuleType('wavescribe._test_build'); "
        "built.VERSION = '0.1.0a2+g1a2b3c4d'; sys.modules[built.__name__] = built; "
        "import wavescribe, wavescribe.ready; "
        "print(wavescribe.__version__, wavescribe.ready.fields(host='127.0.0.1', port=1, "
        "started=0, home='.')['version'])"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert out.stdout.split() == ["0.1.0a2+g1a2b3c4d", "0.1.0a2+g1a2b3c4d"], out.stderr


def test_building_the_commands_loads_no_radio_numerics() -> None:
    """Every command builds the whole parser first, `--help` and `--version` too: scipy, which
    only receiving radio needs, isn't loaded for it (it alone took about 140 ms of each start).
    In a fresh interpreter, since other tests load scipy."""
    code = (
        "import sys\n"
        "from wavescribe.cli import build_parser\n"
        "build_parser()\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'scipy'))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines()[-1] == "[]"


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: wavescribe" in capsys.readouterr().out


def test_every_command_and_option_says_what_it_is_for() -> None:
    import argparse

    from wavescribe.cli import build_parser

    missing = []

    def walk(parser: argparse.ArgumentParser, path: str) -> None:
        if not parser.description:
            missing.append(path)
        for a in parser._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, child in a.choices.items():
                    walk(child, f"{path} {name}")
            elif not a.help:
                missing.append(f"{path} {'/'.join(a.option_strings) or a.dest}")

    walk(build_parser(), "wavescribe")
    assert missing == []


@pytest.mark.parametrize("limit", ["0", "-1", "ten"])
def test_a_limit_below_one_is_refused(limit: str, capsys: pytest.CaptureFixture[str]) -> None:
    for command in (["search", "water"], ["alerts", "list"]):
        with pytest.raises(SystemExit) as exc:
            main([*command, "--limit", limit])
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert f"argument --limit: give a whole number from 1 up, not '{limit}'" in err


def test_signals_stop_the_process_even_when_sigint_was_inherited_ignored() -> None:
    import signal
    import subprocess
    import sys
    import time

    code = (
        "import signal, sys, time\n"
        "from wavescribe.cli import install_stop_signals\n"
        "install_stop_signals()\n"
        "try:\n"
        "    print('ready', flush=True)  # inside: the signal may come before print returns\n"
        "    time.sleep(30)\n"
        "except KeyboardInterrupt:\n"
        "    print('interrupted', flush=True)\n"
    )
    for sig, expect in ((signal.SIGINT, "interrupted"), (signal.SIGTERM, None)):
        # Start it the way a background job from a non-interactive shell starts: SIGINT ignored.
        def ignore_sigint() -> None:
            signal.signal(signal.SIGINT, signal.SIG_IGN)

        cmd = [sys.executable, "-c", code]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, preexec_fn=ignore_sigint)
        assert p.stdout.readline().strip() == "ready"
        t0 = time.monotonic()
        p.send_signal(sig)
        out, _ = p.communicate(timeout=10)
        assert time.monotonic() - t0 < 5
        if expect:
            assert expect in out and p.returncode == 0
        else:
            assert p.returncode == 143


def test_listen_explains_stations_it_cannot_transcribe(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)  # settings and data are looked up from the working directory
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[[station]]\nid = "far"\nlanguage = "pt-PT"\n'
        'remote = "http://attic.local:8765"\nremote_station = "antena1"\n'
        '[[station]]\nid = "music"\nlanguage = "pt-PT"\n'
        'stream = "https://example.org/a.mp3"\ntranscribe = false\n'
        '[[device]]\nid = "a"\nserial = "00000001"\ncenter_mhz = 100.0\ngain_db = 30\n'
        '[[station]]\nid = "ham"\nlanguage = "en"\ndevice = "a"\nmhz = 145.5\nmode = "nfm"\n'
    )
    cases = (
        ("far", "another Wavescribe"),
        ("music", "transcribe = false"),
        ("ham", "doesn't hear"),
    )
    for station, why in cases:
        assert main(["listen", station, "--config", str(stations), "--no-store"]) == 1
        err = capsys.readouterr().err
        assert err.startswith(f"wavescribe: station '{station}'") and why in err
        assert "Traceback" not in err and "KeyError" not in err


def test_listen_in_a_home_with_no_stations_says_how_to_add_one(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)  # a new home: no config/stations.toml, nothing from the page
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: pytest.fail("loaded"))
    assert main(["listen", "news", "--no-store"]) == 2  # cli.USAGE, as for a bad file
    err = capsys.readouterr().err
    assert err.startswith("wavescribe: there are no stations yet: add one on the page (")
    assert err.endswith("to config/stations.toml and edit it\n") and err.count("\n") == 1
    # A stations file named on the command line must be there.
    assert main(["listen", "news", "--config", str(tmp_path / "mine.toml"), "--no-store"]) == 1
    assert "mine.toml: not found" in capsys.readouterr().err


def test_listen_finds_a_station_added_on_the_page(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)  # no stations file: the page's station is the only one
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # stops before any model loads
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "ui.toml").write_text(
        '[[station]]\nid = "news"\nname = "News"\nlanguage = "es-ES"\n'
        'stream = "https://example.org/a.mp3"\n'
    )
    assert main(["listen", "news", "--no-store"]) == 1
    err = capsys.readouterr().err
    assert "ffmpeg isn't installed" in err, err  # it got as far as the station's source


@pytest.fixture
def receiver(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """A stand-in `rtl_sdr` first on the PATH and a stations file with receiver "a"; returns
    the arguments for it and the file each start of rtl_sdr is logged to."""
    import stat
    import sys
    from pathlib import Path

    exe = tmp_path / "bin" / "rtl_sdr"
    exe.parent.mkdir()
    fake = Path(__file__).parents[1] / "fake_rtl_sdr.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(exe.parent))
    monkeypatch.setenv("FAKE_RTL_SPAWNS", str(tmp_path / "spawns.txt"))
    monkeypatch.chdir(tmp_path)  # no page settings from wherever the tests run
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[defaults]\nlanguage = "pt-PT"\n\n[[device]]\nid = "a"\nserial = "00001234"\n'
        "center_mhz = 99.0\ngain_db = 20\nppm = 52\n\n"
        '[[station]]\nid = "one"\nfm_mhz = 99.0\ndevice = "a"\n'
    )
    return ["a", "99.0", "--seconds", "1", "--config", str(stations)], tmp_path / "spawns.txt"


def test_radio_rds_starts_rtl_sdr_with_the_receivers_settings(
    receiver, capsys: pytest.CaptureFixture[str]
) -> None:
    args, spawns = receiver
    assert main(["radio", "rds", *args]) == 0
    assert spawns.read_text().splitlines() == [
        "-d 00001234 -f 98700000 -s 2400000 -g 20 -p 52 -n 2400000 -"
    ]
    assert "# 0 groups" in capsys.readouterr().err  # the stand-in's station sends no RDS
    assert main(["radio", "rds", *args, "--ppm", "-3"]) == 0
    assert "-g 20 -p -3 -n" in spawns.read_text().splitlines()[-1]


def test_radio_rds_prints_the_stations_name_type_and_radiotext(
    receiver, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args, _spawns = receiver
    station = {"kind": "wfm", "mhz": 99.0, "ps": "VALLEY", "pi": "0x1234", "pty": 10, "ta": 0}
    station["rt"] = "Water cut tomorrow"
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": [station]}))
    assert main(["radio", "rds", "a", "99.0", "--seconds", "4", *args[-2:]]) == 0
    out, err = capsys.readouterr()
    # a line each time something changes, after its time; the last has it all, and no TA
    last = out.splitlines()[-1].split()[1:]
    assert " ".join(last) == "PI 1234 VALLEY Pop music Water cut tomorrow", out
    assert ", 0 bad blocks" in err and "# 0 groups" not in err


@pytest.mark.parametrize(
    ("trouble", "message"),
    [
        ("FAKE_RTL_BUSY", "receiver A is busy: another program has it open"),
        ("FAKE_RTL_MISSING", "rtl_sdr gave no samples: No matching devices found."),
        ("PATH", "rtl_sdr isn't installed"),
    ],
)
def test_radio_rds_says_why_it_heard_nothing(
    receiver,
    trouble: str,
    message: str,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(trouble, str(tmp_path))  # as PATH: a folder with no rtl_sdr in it
    monkeypatch.setattr("wavescribe.radio.holders.held_elsewhere", dict)  # nothing it can tell
    assert main(["radio", "rds", *receiver[0]]) == 1
    err = capsys.readouterr().err
    assert message in err and "groups" not in err


def test_listen_says_which_tool_is_missing_before_loading_models(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # neither ffmpeg nor rtl_sdr
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: pytest.fail("loaded"))
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[[station]]\nid = "news"\nlanguage = "es-ES"\nstream = "https://example.org/a.mp3"\n'
    )
    assert main(["listen", "news", "--config", str(stations), "--no-store"]) == 1
    err = capsys.readouterr().err
    assert "ffmpeg isn't installed" in err and "brew install ffmpeg" in err


def test_listen_keeps_the_store_pruned_while_nothing_is_said(tmp_path, monkeypatch) -> None:
    """Pruning on writes alone keeps nothing in check on a quiet station or overnight."""
    from pathlib import Path

    from tests.support.pipeline import ENTRY
    from wavescribe.pipeline import Plan
    from wavescribe.store import Store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
    plan = Plan(vad=(ENTRY, Path()), asr={"news": (ENTRY, Path())}, mt=None)
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: plan)

    class Pipeline:
        def __init__(self, *_a, **_k) -> None:
            pass

        def run(self, duration=None) -> None:
            pass

    monkeypatch.setattr("wavescribe.pipeline.Pipeline", Pipeline)
    pruning: list[Store] = []
    monkeypatch.setattr(Store, "keep_pruned", lambda store, *_a, **_k: pruning.append(store))
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[[station]]\nid = "news"\nlanguage = "es-ES"\nstream = "https://example.org/a.mp3"\n'
    )
    args = ["listen", "news", "--config", str(stations), "--no-alerts", "--audio-days", "never"]
    assert main(args) == 0
    assert len(pruning) == 1


def test_no_program_listen_starts_inherits_a_key_given_in_the_environment(
    tmp_path, monkeypatch
) -> None:
    """SECURITY.md: a key given as WAVESCRIBE_KEY_<JOB> is taken out of the environment at the
    start, so no program started afterwards inherits it."""
    from pathlib import Path

    from tests.support.pipeline import ENTRY
    from wavescribe.pipeline import Plan

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WAVESCRIBE_KEY_ASSISTANT", "sk-test-ABCDWXYZ")
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
    plan = Plan(vad=(ENTRY, Path()), asr={"news": (ENTRY, Path())}, mt=None)
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: plan)
    seen: list[str] = []

    class Pipeline:  # starts a program, as the real one does (a decoder, a receiver's tool)
        def __init__(self, *_a, **_k) -> None:
            pass

        def run(self, duration=None) -> None:
            read = "import os; print(os.environ.get('WAVESCRIBE_KEY_ASSISTANT', 'none'))"
            child = subprocess.run([sys.executable, "-c", read], capture_output=True, text=True)
            seen.append(child.stdout.strip())

    monkeypatch.setattr("wavescribe.pipeline.Pipeline", Pipeline)
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[[station]]\nid = "news"\nlanguage = "es-ES"\nstream = "https://example.org/a.mp3"\n'
    )
    assert main(["listen", "news", "--config", str(stations), "--no-store", "--no-alerts"]) == 0
    assert seen == ["none"]


def test_listen_from_a_file_on_a_radio_station_is_not_heard_on_its_receiver(
    tmp_path, monkeypatch
) -> None:
    """A recording replayed through a radio station's settings keeps its class, but its lines
    carry no receiver and no frequency, so they don't read as heard on the air here."""
    from pathlib import Path

    from tests.support.pipeline import ENTRY
    from wavescribe.pipeline import Plan

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
    plan = Plan(vad=(ENTRY, Path()), asr={"pmr": (ENTRY, Path())}, mt=None)
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: plan)
    ran: list = []

    class Pipeline:
        def __init__(self, stations, *_a, source_factory=None, **_k) -> None:
            ran.append((stations, source_factory))

        def run(self, duration=None) -> None:
            pass

    monkeypatch.setattr("wavescribe.pipeline.Pipeline", Pipeline)
    stations = tmp_path / "stations.toml"
    stations.write_text(
        '[[device]]\nid = "a"\nserial = "SIMA0001"\ncenter_mhz = 446.1\ngain_db = 20\n\n'
        '[[station]]\nid = "pmr"\nlanguage = "es-ES"\nmhz = 446.00625\ndevice = "a"\n'
        "acknowledge = true\n"
    )
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"")
    args = [
        "listen",
        "pmr",
        "--config",
        str(stations),
        "--source",
        str(clip),
        "--no-store",
        "--no-alerts",
    ]
    assert main(args) == 0
    [([station], factory)] = ran
    assert station.sdr is None and station.receiver is None and station.privacy == "private"
    assert factory is not None and factory(station).url == str(clip)
