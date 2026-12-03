# SPDX-License-Identifier: Apache-2.0
"""`wavescribe doctor`: each check against a fake machine (commands, launchd, disk, models).
Nothing here opens a receiver, runs launchctl or reaches the network."""

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support.agent import CHECK_KEYS, SUMMARY_KEYS
from tests.support.doctor import (
    ALERTS,
    IOREG,
    SAY,
    STATIONS,
    FakeHost,
    outputs,
    registry,
    run,
    status,
    tools,
)
from tests.support.doctor import folder as folder  # a fixture
from tests.support.doctor import no_real_launchd as no_real_launchd  # a fixture
from tests.support.service import FakeLaunchd
from wavescribe import doctor, platform, service
from wavescribe.cli import main
from wavescribe.config import ConfigError, load_stations
from wavescribe.doctor import FAIL, OK, SKIP, WARN, Doctor
from wavescribe.invocation import typed
from wavescribe.platform.mac import parse_voices
from wavescribe.registry import Licenses, ModelEntry, ModelRegistry
from wavescribe.units import GB
from wavescribe.web.server import PortInUseError


def test_an_ffmpeg_that_doesnt_check_certificates_is_said(folder: Path) -> None:
    help_71 = (
        "  -tls_verify        <int>        ED......... Verify the peer certificate "
        "(from 0 to 1) (default 0)\n"
    )
    help_9 = (
        "  -tls_verify        <boolean>    ED......... Verify the peer certificate (default true)\n"
    )
    for text, said in ((help_71, True), (help_9, False)):
        out = {("ffmpeg", "-hide_banner", "-h", "protocol=tls"): text, **outputs()}
        found = run(folder, host=FakeHost(tools(folder), out))
        assert ("https certificates" in found) is said
        if said:
            check = found["https certificates"][0]
            assert check.status == WARN and "ffmpeg 9" in check.summary and check.fix


def test_a_station_in_a_language_no_keyword_rule_has_words_for_is_named(folder: Path) -> None:
    """In the words of Settings → Alerts: keyword alerts can't match there, while a rule in words
    and "station silent" can. Nothing is said while there are no keyword rules at all."""
    bridge = '\n[[rule]]\nid = "bridge"\nterms = { es = ["puente cerrado"] }\nseverity = "high"\n'
    (folder / "config" / "alerts.toml").write_text(ALERTS.format(es_voice="Paulina") + bridge)
    other = '\n[[station]]\nid = "p1"\nname = "Radio Ejemplo"\nlanguage = "sv-SE"\n'
    (folder / "config" / "stations.toml").write_text(
        STATIONS + other + 'stream = "http://radio.test/p1"\n'
    )
    (check,) = run(folder)["keyword words"]
    assert check.status == WARN
    assert check.summary == "No keyword rule matches Swedish yet (Radio Ejemplo)"
    assert "config/keywords/sv.toml" in check.fix and '"station silent"' in check.fix
    assert check.details == {"language": "sv", "stations": ["p1"]}
    (folder / "config" / "alerts.toml").write_text(ALERTS.format(es_voice="Paulina"))
    assert "keyword words" not in run(folder)


def test_a_machine_with_everything_passes(folder: Path) -> None:
    host = FakeHost(tools(folder), outputs())
    found = run(folder, host=host)
    problems = [c for cs in found.values() for c in cs if c.status in (WARN, FAIL)]
    assert problems == [] or all(c.group == "environment" for c in problems), problems
    assert found["ffmpeg"][0].summary.startswith("7.1.1")
    assert found["rtl_sdr"][0].summary.startswith("librtlsdr 2.0.3")
    assert "not started" in found["rtl_sdr"][0].summary
    assert found["speech es-ES"][0].summary == "asr for uno, dos"
    assert found["translation"][0].summary == "mt into en"
    assert "00001234 (RTL-SDR Blog V4L)" in found["usb"][0].summary  # its name, not its strings
    assert "00005678" in found["usb"][0].summary  # plugged in, not used yet
    assert found["receiver a"][0].summary == "serial 00001234 is plugged in, for dos"
    assert (
        status(found, "voice es") == OK and "no severity speaks it" in found["voice en"][0].summary
    )
    assert status(found, "port") == OK and status(found, "service") == SKIP
    assert status(found, "alerts") == OK and status(found, "stations") == OK
    assert "0 keyword, 0 LLM and 0 station rules" in found["alerts"][0].summary
    # Read-only: what was run, and never a receiver tool (FakeHost.run asserts that too).
    assert {c[0] for c in host.ran} <= {"ffmpeg", "ioreg", "say", "lsof", "pmset"}


def test_missing_tools_models_and_receiver_each_say_what_to_do(folder: Path) -> None:
    host = FakeHost({"say": "/usr/bin/say"}, outputs(ioreg="+-o Root  <class IORegistryEntry>\n"))
    found = run(folder, host=host, reg=registry(folder, installed=()), free_gb=3)
    expect = {
        "ffmpeg": (FAIL, "brew install ffmpeg"),
        "rtl_sdr": (FAIL, "brew install librtlsdr"),  # station dos listens on a receiver
        "rtl_power": (WARN, "brew install librtlsdr"),
        "speech detector": (FAIL, "wavescribe models fetch vad (2 MB)"),
        "music filter": (WARN, "wavescribe models fetch gate"),
        "speech es-ES": (FAIL, "wavescribe models fetch asr (1.0 GB)"),
        "translation": (FAIL, "wavescribe models fetch mt (5.0 GB)"),
        "usb": (FAIL, "Allow accessories to connect"),
        "receiver a": (FAIL, "Allow accessories to connect"),
        "space": (FAIL, "free some space"),  # 6 GB of models to download, 3 GB free
    }
    for name, (want, fix) in expect.items():
        check = found[name][0]
        assert check.status == want, (name, check)
        assert fix in check.fix, (name, check.fix)
    assert "dos can't run" in found["receiver a"][0].summary
    assert "models to download 6.0 GB" in found["space"][0].summary


def test_the_disk_check_counts_a_gigabyte_as_finder_health_and_the_models_sizes_do(
    folder: Path,
) -> None:
    """2.1 GB free, as Finder and Health say it, holds a 1.0 GB model and the 1 GB to spare."""
    reg = registry(folder, installed=("vad", "gate", "mt"))  # the 1.0 GB speech model is missing
    [space] = run(folder, reg=reg, free_gb=2.1)["space"]
    assert space.status == WARN, space  # room for the model now, not for the limits
    assert space.summary.startswith("2.1 GB free") and space.details["free_gb"] == 2.1


def test_an_opt_in_model_gets_the_command_that_accepts_its_licence(folder: Path) -> None:
    entry = ModelEntry(
        "asr-x",
        "asr",
        "fake",
        f"local:{folder / 'x'}",
        "u",
        "Some-Terms",
        "https://terms",
        "opt-in",
        False,
        ("es",),
        "",
    )

    def load() -> ModelRegistry:
        base = registry(folder)()
        return ModelRegistry(
            [*base.entries(), entry],
            {**base.chains(), "asr": ["asr-x"]},
            folder / "models",
            Licenses(folder / "accepted.json"),
        )

    found = run(folder, reg=load)
    assert status(found, "speech es-ES") == FAIL
    assert "wavescribe models accept asr-x --license 'Some-Terms'" in found["speech es-ES"][0].fix


def test_receivers_are_read_from_the_usb_registry() -> None:
    dongles = doctor.parse_usb_dongles(IOREG.replace("{first}", "00001234"))
    assert [(d["serial"], d["product"], d["usb_id"]) for d in dongles] == [
        ("00001234", "Blog V4L", "0bda:2838"),
        ("00005678", "RTL2838UHIDIR", "0bda:2838"),
    ]


def test_two_dongles_with_one_serial_are_flagged(folder: Path) -> None:
    host = FakeHost(tools(folder), outputs(ioreg=IOREG.replace("{first}", "00005678")))
    found = run(folder, host=host)
    assert status(found, "usb") == WARN and "rtl_eeprom -s" in found["usb"][0].fix
    assert status(found, "receiver a") == FAIL  # 00001234 isn't plugged in, and dos needs it


def test_the_libraries_needed_are_this_environments_whatever_the_host_reports(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(platform, "IS_MAC", False)  # this environment isn't a Mac's ...
    [libraries] = run(folder)["libraries"]  # ... though the host reports Apple Silicon
    assert libraries.status == OK, libraries
    assert not {"mlx-lm", "parakeet-mlx", "mlx-audio"} & set(libraries.details["installed"])
    assert "numpy" in libraries.details["installed"]


def test_no_stations_yet_is_said_with_how_to_add_one_not_failed(folder: Path) -> None:
    (folder / "config" / "stations.toml").unlink()  # a new home's: none
    found = run(folder)
    assert status(found, "stations") == OK
    said = found["stations"][0].summary
    assert said.startswith("there are no stations yet: add one on the page (") and (
        "stations.example.toml to config/stations.toml" in said
    )
    assert not [c for cs in found.values() for c in cs if c.status == FAIL], found
    # Stations added on the page count instead.
    (folder / "config" / "ui.toml").write_text(
        '[[station]]\nid = "tres"\nname = "Tres"\nlanguage = "es-ES"\nstream = "http://radio.test/tres"\n'
    )
    found = run(folder)
    assert found["stations"][0].summary == "1 station added on the page, in config/ui.toml"
    # A stations file named on the command line must be there: serve stops without it.
    found = run(folder, "--config", "elsewhere.toml")
    assert status(found, "stations") == FAIL and "elsewhere.toml: not found" in (
        found["stations"][0].summary
    )


def test_a_token_in_a_stations_file_others_can_read_is_warned_of(folder: Path) -> None:
    """A token for following another Wavescribe, written into the stations file, is as private
    as that file: doctor warns while other accounts can read it, naming the station, never the
    token."""
    stations = folder / "config" / "stations.toml"
    stations.write_text(
        STATIONS
        + '\n[[station]]\nid = "far"\nremote = "http://north-node.local:8765"\n'
        + 'remote_station = "radio-example"\nremote_token = "wst_made3up"\n'
    )
    stations.chmod(0o644)
    found = run(folder)
    [check] = found["station tokens"]
    assert check.status == WARN and "far" in check.summary
    assert "chmod 600" in check.fix
    assert not [c for cs in found.values() for c in cs if "wst_made3up" in str(c.to_dict())]
    stations.chmod(0o600)  # the person's alone: nothing to say
    assert "station tokens" not in run(folder)


def test_config_errors_are_the_ones_serve_stops_with(folder: Path) -> None:
    stations = folder / "config" / "stations.toml"
    stations.write_text('[[station]]\nid = "uno"\nlanguage = [\n')
    with pytest.raises(ConfigError) as serve_says:
        load_stations(Path("config/stations.toml"))
    found = run(folder)
    assert status(found, "stations") == FAIL
    assert found["stations"][0].summary == str(serve_says.value)
    assert status(found, "models") == SKIP and status(found, "voices") == SKIP

    stations.write_text(STATIONS)
    (folder / "config" / "ui.toml").write_text("[overrides.uno\n")
    found = run(folder)
    assert status(found, "page changes") == FAIL and "ui.toml" in found["page changes"][0].summary

    (folder / "config" / "ui.toml").write_text("[overrides.dos]\nfm_mhz = [104.0]\n")
    found = run(folder)
    # The page moved dos off its receiver: serve lists it unavailable; nothing failed to apply.
    assert status(found, "page changes") == OK and status(found, "out of reach") == WARN
    assert found["out of reach"][0].summary.startswith("Receiver A doesn't hear dos")

    (folder / "config" / "ui.toml").write_text('[overrides.dos]\nlanguage = "not a tag"\n')
    found = run(folder, "missing")
    assert status(found, "page changes") == WARN  # a change that doesn't check out
    assert (
        status(found, "station") == FAIL
        and "unknown station 'missing'" in found["station"][0].summary
    )

    (folder / "config" / "ui.toml").unlink()
    (folder / "config" / "alerts.toml").write_text('[actions]\ncritical = ["speak:fr"]\n')
    found = run(folder)
    assert status(found, "alerts") == FAIL and "speak.fr" in found["alerts"][0].summary
    assert status(found, "voices") == SKIP
    assert status(run(folder, "--no-alerts"), "alerts") == SKIP


@pytest.mark.parametrize(
    ("ps", "service_pid", "want", "said"),
    [
        ("1 /usr/bin/python3 serve.py", None, FAIL, "python3 serve.py (pid 777)"),
        (
            "4000 /ws/.venv/bin/python /ws/.venv/bin/wavescribe serve",
            None,
            WARN,
            "another Wavescribe",
        ),
        ("4242 /ws/.venv/bin/python -m wavescribe serve", 4242, OK, "background service"),
    ],
)
def test_the_port_says_who_holds_it(folder: Path, ps, service_pid, want, said) -> None:
    host = FakeHost(tools(folder), outputs(lsof="p777\n", ps=ps))
    launchd = FakeLaunchd(starts=service_pid is not None)
    if service_pid:
        job = service.Job(folder, "/ws/.venv/bin/python", (), {})
        service.LaunchdService(launchd, folder / "home", sleep=lambda _s: None).install(job)
    found = run(folder, host=host, launchd=launchd)
    assert status(found, "port") == want and said in found["port"][0].summary


def test_a_port_held_where_lsof_cant_see_is_found_by_serves_own_probe(folder: Path) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))  # an ephemeral port: nothing real is touched
        busy.listen()
        port = busy.getsockname()[1]
        found = run(folder, "--port", str(port), probe=service.port_probe)
    assert status(found, "port") == FAIL
    assert f"port {port} is already in use" in found["port"][0].summary

    def refuse(host: str, port: int) -> None:
        raise PortInUseError(f"port {port} is already in use on {host} by another program")

    found = run(folder, "--lan", "--port", "8793", probe=refuse)
    assert "on 0.0.0.0" in found["port"][0].summary and "--port" in found["port"][0].fix


def test_port_auto_says_which_port_serve_would_take(folder: Path) -> None:
    asked = []

    def choose(host: str, auto) -> int:
        asked.append((host, str(auto)))
        return 8791

    found = run(folder, "--port", "auto:8790", choice=choose)
    assert status(found, "port") == OK and asked == [("127.0.0.1", "auto:8790")]
    assert found["port"][0].summary == "--port auto:8790: serve would take 8791 (8790 is taken)"

    def none(host: str, auto) -> int:
        raise PortInUseError(f"no free port for the page on {host}")

    found = run(folder, "--lan", "--port", "auto:8790", choice=none)
    assert status(found, "port") == FAIL and "on 0.0.0.0" in found["port"][0].summary


SERVE_8793 = "/ws/.venv/bin/python /ws/.venv/bin/wavescribe serve --port 8793"
OTHER_THAN = "port 8793 is already in use on 127.0.0.1 by another program"


@pytest.mark.parametrize(
    ("lsof", "ps", "service_pid", "said"),
    [
        (
            "p777\nf4\nn127.0.0.1:8793\n",
            f"4000 {SERVE_8793}",
            None,
            "Wavescribe is already running at http://localhost:8793/ (pid 777); use its page, stop "
            "it first, or start this one with another --port",
        ),
        (
            "p777\nf4\nn*:8793\n",
            "1 /ws/.venv/bin/python -m wavescribe serve --lan",
            777,
            "Wavescribe is already running at http://localhost:8793/ as the background service "
            "(pid 777); use its page, stop it first ({uninstall}), or start this one with another "
            "--port",
        ),
        (
            "p777\nf4\nn[::1]:8793\n",
            f"4000 {SERVE_8793}",
            4000,
            "Wavescribe is already running at http://localhost:8793/ as the background service",
        ),
        (
            "p777\nf4\nn192.168.1.20:8793\n",
            "1 uv run wavescribe serve --host 192.168.1.20",
            None,
            "Wavescribe is already running at http://192.168.1.20:8793/ (pid 777)",
        ),
        (
            "p777\nf4\nn127.0.0.1:8793\n",
            "1 /usr/bin/python3 serve.py",
            None,
            f"{OTHER_THAN}, python3 serve.py (pid 777); choose another with --port, or stop that "
            "program",
        ),
        # A folder named wavescribe doesn't make what runs in it Wavescribe.
        (
            "p777\n",
            "1 /Users/x/wavescribe/.venv/bin/python -m http.server 8793",
            None,
            f"{OTHER_THAN}, python -m http.server 8793 (pid 777)",
        ),
        # lsof can't see it (another user's, or no lsof): only that the port is taken.
        (None, None, None, "port 8793 is already in use on 127.0.0.1; choose another with --port"),
    ],
)
def test_a_taken_port_says_whether_wavescribe_holds_it_and_where_its_page_is(
    folder: Path, lsof, ps, service_pid, said
) -> None:
    host = FakeHost(tools(folder), outputs(lsof=lsof, ps=ps))
    found = doctor.port_taken(8793, "127.0.0.1", host=host, service_pid=lambda: service_pid)
    assert found.startswith(said.format(uninstall=typed("service uninstall")))
    host.platform = "linux"  # lsof and ps are read on macOS only
    assert doctor.port_taken(8793, "127.0.0.1", host=host).endswith("; choose another with --port")


def test_serve_says_wavescribe_is_already_running_on_its_port(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    # No background service: launchd's stand-in has none loaded.
    monkeypatch.setattr(service, "default_launchd", lambda: FakeLaunchd())
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))  # an ephemeral port: nothing real is touched
        busy.listen()
        port = busy.getsockname()[1]
        holder = doctor.PortHolder(
            4000, 3999, f"/ws/.venv/bin/wavescribe serve --port {port}", f"127.0.0.1:{port}"
        )
        monkeypatch.setattr(doctor, "port_holder", lambda *_a, **_k: holder)
        assert main(["serve", "--port", str(port), "--no-store", "--no-alerts"]) == 4
        assert capsys.readouterr().err == (
            f"wavescribe: Wavescribe is already running at http://localhost:{port}/ (pid 4000); "
            "use its page, stop it first, or start this one with another --port\n"
        )
        monkeypatch.setattr(doctor, "port_holder", lambda *_a, **_k: None)
        assert main(["serve", "--port", str(port), "--no-store", "--no-alerts"]) == 4
        assert capsys.readouterr().err == (
            f"wavescribe: port {port} is already in use on 127.0.0.1; choose another with --port\n"
        )
    assert not (folder / "data" / "wavescribe.db").exists()  # it stopped before loading anything


def test_a_spoken_voice_that_isnt_installed_fails_with_the_ones_that_are(folder: Path) -> None:
    (folder / "config" / "alerts.toml").write_text(ALERTS.format(es_voice="Mónica"))
    found = run(folder)
    check = found["voice es"][0]
    assert check.status == FAIL and "'Mónica' isn't installed" in check.summary
    assert "installed for es: Paulina" in check.summary and "Manage voices" in check.fix
    assert status(found, "voice en") == OK  # installed; no severity speaks it


def test_names_from_say_match_what_alerts_accept() -> None:
    assert parse_voices(SAY) <= set(doctor.parse_voice_list(SAY))
    assert doctor.parse_voice_list(SAY)["Paulina"] == "es_MX"


def test_the_disk_is_weighed_against_the_limits(folder: Path) -> None:
    # Two stations: ~5.5 GB of text over 365 days, 2 GB of speech audio, 1 GB to spare.
    assert status(run(folder, free_gb=50), "space") == OK
    assert status(run(folder, free_gb=6), "space") == WARN
    assert status(run(folder, free_gb=0.5), "space") == FAIL
    assert status(run(folder, "--no-store", free_gb=2), "space") == OK
    (folder / "config" / "ui.toml").write_text('[retention]\ntext_days = "keep"\n')
    found = run(folder, free_gb=50)
    assert status(found, "space") == WARN and "no age limit" in found["space"][0].summary
    assert '(text days "keep")' in found["space"][0].summary
    assert found["space"][0].details["text_days"] == "keep"
    # An earlier version's 0, not yet written "keep" by serve: read as it meant
    (folder / "config" / "ui.toml").write_text("[retention]\ntext_days = 0\n")
    assert run(folder, free_gb=50)["space"][0].summary == found["space"][0].summary
    # Speech audio "never": its cap isn't counted, as with an earlier 0
    (folder / "config" / "ui.toml").write_text('[retention]\naudio_days = "never"\n')
    assert run(folder, free_gb=50)["space"][0].details["audio_max_gb"] == 0
    assert "will be created" in found["data folder"][0].summary
    (folder / "data").mkdir()
    assert run(folder)["data folder"][0].summary.endswith("is writable")


def test_the_background_service_and_sleep(folder: Path) -> None:
    launchd = FakeLaunchd()
    found = run(folder, launchd=launchd)
    assert status(found, "service") == SKIP and status(found, "sleep") == OK
    job = service.Job(folder, "/ws/.venv/bin/python", ("--lan",), {})
    service.LaunchdService(launchd, folder / "home", sleep=lambda _s: None).install(job)
    found = run(folder, launchd=launchd)
    assert status(found, "service") == OK and "serve --lan" in found["service"][0].summary
    assert status(found, "sleep") == WARN and "disablesleep 1" in found["sleep"][0].fix
    launchd.pid, launchd.last_exit = None, "1"
    found = run(folder, launchd=launchd)
    assert status(found, "service") == FAIL and "service.log" in found["service"][0].fix
    host = FakeHost(tools(folder), outputs(sleep_disabled=True))
    assert status(run(folder, host=host, launchd=launchd), "sleep") == OK


def test_warnings_logged_by_a_check_and_a_check_that_breaks_show_up(folder: Path) -> None:
    found = run(folder, reg=registry(folder, log="config/models.catalog.toml: odd entry"))
    assert found["log"][0].status == WARN and "odd entry" in found["log"][0].summary

    def broken() -> ModelRegistry:
        raise RuntimeError("boom")

    found = run(folder, reg=broken)
    assert status(found, "doctor") == FAIL and "RuntimeError: boom" in found["doctor"][0].summary
    assert status(found, "port") == OK  # the other checks still ran


def test_the_real_host_never_runs_receiver_tools() -> None:
    for tool in ("rtl_test", "rtl_sdr", "/opt/homebrew/bin/rtl_power"):
        with pytest.raises(ValueError, match="never runs"):
            doctor.LocalHost().run([tool, "-d", "0"])


def test_the_report_and_its_verdict() -> None:
    checks = [
        doctor.Check("tools", "ffmpeg", FAIL, "not found", "brew install ffmpeg"),
        doctor.Check("disk", "space", WARN, "low", "free some"),
        doctor.Check("disk", "data folder", OK, "writable"),
    ]
    lines = doctor.render(checks)
    assert "Tools" in lines and "Disk" in lines
    assert any("FAIL" in line and "not found" in line for line in lines)
    assert any("→ brew install ffmpeg" in line for line in lines)
    assert lines[-1].startswith("1 problem to fix (FAIL), and 1 warning")
    assert doctor.verdict(checks)["status"] == FAIL
    assert doctor.render(checks[2:])[-1] == "All good: nothing to fix."


def test_the_command_checks_the_installed_services_options_and_speaks_json(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setattr(platform, "IS_MAC", True)
    launchd, probed = FakeLaunchd(), []
    job = service.Job(folder, "/ws/.venv/bin/python", ("--port", "8793", "--no-alerts"), {})
    service.LaunchdService(launchd, None, sleep=lambda _s: None).install(
        job
    )  # into the temporary HOME
    monkeypatch.setattr(service, "default_launchd", lambda: launchd)
    monkeypatch.setattr(service, "port_probe", lambda h, p: probed.append((h, p)))
    monkeypatch.setattr(doctor, "LocalHost", lambda: FakeHost(tools(folder), outputs()))
    monkeypatch.setattr(ModelRegistry, "load", staticmethod(registry(folder)))

    code = main(["doctor", "--json"])
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    *checks, summary = lines
    assert set(summary) == SUMMARY_KEYS and all(set(c) == CHECK_KEYS for c in checks)
    assert summary["type"] == "summary" and summary["from_service"] is True
    assert summary["options"] == ["--port", "8793", "--no-alerts"]
    assert code == (1 if summary["problems"] else 0)
    assert all(c["type"] == "check" and c["status"] in (OK, WARN, FAIL, SKIP) for c in checks)
    port = next(c for c in checks if c["check"] == "port")
    assert port["status"] == OK and probed == [("127.0.0.1", 8793)]
    assert next(c for c in checks if c["check"] == "alerts")["status"] == SKIP

    # Options given on the command line win over the service's.
    assert main(["doctor", "--port", "8794"]) in (0, 1)
    out = capsys.readouterr().out
    assert "Checking: serve --port 8794" in out and probed[-1] == ("127.0.0.1", 8794)


# -- --receiver: a receiver's setup, opened to check it (radio/check.py) ------------------------


def setup_doctor(root: Path) -> Doctor:
    d = Doctor(
        service.check_serve_args([]),
        host=FakeHost(tools(root), outputs()),
        registry=registry(root),
        services=service.LaunchdService(FakeLaunchd(), root / "home"),
        home=root / "home",
        port_probe=lambda _h, _p: None,
        workdir=root,
        disk_usage=lambda _p: SimpleNamespace(free=500 * GB, total=1000 * GB),
    )
    d.run()
    return d


class NoServe:
    def post(self, path, body):
        from wavescribe.agent.client import Unreachable

        raise Unreachable("no Wavescribe answers")


def test_with_no_serve_the_receiver_is_checked_here(folder: Path) -> None:
    from tests.support.check import FakeProbe, deaf

    probe = FakeProbe(deaf(0.5), usb={"00001234": None})
    probe.serial = "00001234"
    d = setup_doctor(folder)
    lines = {c.name: c for c in d.check_setup(["a"], client=NoServe(), probe=probe)}
    assert [n for n in lines] == ["a usb", "a open", "a tuner", "a hears"]  # stops at a problem
    assert lines["a usb"].status == OK and lines["a hears"].status == FAIL
    assert lines["a hears"].details["finding"] == "not_connected"
    assert lines["a hears"].summary == "it hears 0 FM stations: only its own noise reaches it"
    assert "connect an antenna" in lines["a hears"].fix
    assert d.check_setup(["zz"], client=NoServe())[0].status == FAIL  # no such receiver


def test_with_serve_running_it_does_the_check(folder: Path) -> None:
    from wavescribe.agent.client import Refused

    steps = [
        {"id": s, "state": "ok", "finding": f, "numbers": {}}
        for s, f in (("usb", "seen"), ("open", "opened"))
    ]

    class Serve:
        def __init__(self) -> None:
            self.posted: list[str] = []

        def post(self, path, body):
            self.posted.append(path)

        def manage(self, path):
            return {"check": {"state": "done", "restored": True, "steps": steps}}

    serve = Serve()
    lines = setup_doctor(folder).check_setup(["all"], client=serve)
    assert serve.posted == ["/api/v1/radio/receivers/a/check"]
    assert [(c.name, c.status) for c in lines] == [("a usb", OK), ("a open", OK)]

    class Busy(Serve):
        def post(self, path, body):
            raise Refused(409, "Receiver A is looking around: wait for the look.", "looking")

    (line,) = setup_doctor(folder).check_setup(["a"], client=Busy())
    assert line.status == FAIL and "looking around" in line.summary


def test_a_stations_files_0_days_still_means_never_and_doctor_says_how_it_is_written(
    folder: Path,
) -> None:
    """The stations file is the person's and never rewritten: an earlier ``text_days = 0``
    keeps meaning that the kind's text is never kept, and doctor says once how it is written."""
    path = folder / "config" / "stations.toml"
    path.write_text(STATIONS + "\n[radio.policy.utility]\ntext_days = 0\n")
    (check,) = run(folder)["radio rules"]
    assert check.status == OK and check.details["kinds"] == ["utility"]
    assert "[radio.policy.utility]" in check.summary and '"never"' in check.summary
    assert path.read_text().endswith("text_days = 0\n")  # never rewritten
    path.write_text(STATIONS + '\n[radio.policy.utility]\ntext_days = "never"\n')
    assert "radio rules" not in run(folder)
