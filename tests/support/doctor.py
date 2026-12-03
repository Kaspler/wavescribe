# SPDX-License-Identifier: Apache-2.0
"""The doctor for the tests: a home with stations, alerts and the tools it looks for, a stand-in
host, no real launchd, and the checks it finds."""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support.service import FakeLaunchd
from wavescribe import doctor, service
from wavescribe.doctor import Doctor
from wavescribe.registry import Licenses, ModelEntry, ModelRegistry
from wavescribe.units import GB

STATIONS = """\
[defaults]
language = "es-ES"
translate_to = ["en"]

[[device]]
id = "a"
serial = "00001234"
center_mhz = 98.0
gain_db = 20

[[station]]
id = "uno"
stream = "http://radio.test/uno"

[[station]]
id = "dos"
device = "a"
fm_mhz = [98.3]
"""

ALERTS = """\
[speak.en]
voice = "Samantha"
fallback = "Attention."

[speak.es]
voice = "{es_voice}"
fallback = "Atención."

[actions]
critical = ["notify", "speak:es", "log"]
"""

# `ioreg -p IOUSB -l -w 0`, shortened: a hub, two RTL-SDR dongles and a keyboard.
IOREG = """\
+-o Root  <class IORegistryEntry, id 0x100000100, retain 30>
  +-o USB2.0 Hub@00100000  <class IOUSBHostDevice, id 0x100001, registered, matched, active>
  | | {
  | |   "idProduct" = 1154
  | |   "USB Product Name" = "USB2.0 Hub"
  | |   "idVendor" = 5296
  | | }
  | +-o Blog V4L@00110000  <class IOUSBHostDevice, id 0x100002, registered, matched, active>
  | |   {
  | |     "idProduct" = 10296
  | |     "iSerialNumber" = 3
  | |     "USB Product Name" = "Blog V4L"
  | |     "kUSBSerialNumberString" = "{first}"
  | |     "USB Vendor Name" = "RTLSDRBlog"
  | |     "IOPowerManagement" = {"DevicePowerState"=2,"CurrentPowerState"=2}
  | |     "idVendor" = 3034
  | |     "USB Serial Number" = "{first}"
  | |   }
  | +-o RTL2838UHIDIR@00120000  <class IOUSBHostDevice, id 0x100003, registered, matched>
  |     {
  |       "idProduct" = 10296
  |       "USB Product Name" = "RTL2838UHIDIR"
  |       "USB Vendor Name" = "Realtek"
  |       "idVendor" = 3034
  |       "USB Serial Number" = "00005678"
  |     }
  +-o Keyboard@00130000  <class IOUSBHostDevice, id 0x100004, registered, matched, active>
      {
        "idProduct" = 615
        "USB Product Name" = "Keyboard"
        "idVendor" = 1452
        "USB Serial Number" = "ABCD0000"
      }
"""

SAY = """\
Samantha            en_US    # Hello! My name is Samantha.
Daniel              en_GB    # Hello! My name is Daniel.
Paulina             es_MX    # Hola, me llamo Paulina.
Eddy (English (UK)) en_GB    # Hello! My name is Eddy.
"""


class FakeHost:
    """Commands answered from a table, keyed by their first words. Receivers are never opened:
    running an rtl tool fails the test."""

    platform = "darwin"
    machine = "arm64"

    def __init__(self, tools: dict[str, str], outputs: dict[tuple[str, ...], str]) -> None:
        self.tools = tools
        self.outputs = outputs
        self.ran: list[list[str]] = []

    def which(self, name: str) -> str | None:
        return self.tools.get(name)

    def run(self, args, timeout: float = 5.0) -> str | None:
        assert Path(args[0]).name not in doctor.NEVER_RUN, args
        self.ran.append(list(args))
        for key, out in self.outputs.items():
            if tuple(args[: len(key)]) == key:
                return out
        return None


def tools(root: Path) -> dict[str, str]:
    """ffmpeg, and rtl tools linked from a Homebrew-like Cellar, as files that exist."""
    out = {"say": "/usr/bin/say", "ffmpeg": str(root / "bin" / "ffmpeg")}
    (root / "bin").mkdir(parents=True, exist_ok=True)
    for name in ("rtl_sdr", "rtl_power"):
        real = root / "Cellar" / "librtlsdr" / "2.0.3" / "bin" / name
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_text("#!/bin/sh\nexit 99\n")
        real.chmod(0o755)
        link = root / "bin" / name
        link.unlink(missing_ok=True)
        link.symlink_to(real)
        out[name] = str(link)
    return out


def outputs(
    *,
    ioreg: str | None = None,
    say: str = SAY,
    lsof: str | None = None,
    ps: str | None = None,
    sleep_disabled: bool = False,
) -> dict:
    return {
        ("ffmpeg",): "ffmpeg version 7.1.1 Copyright (c) 2000-2025 the FFmpeg developers\n",
        ("ioreg",): IOREG.replace("{first}", "00001234") if ioreg is None else ioreg,
        ("say",): say,
        ("lsof",): lsof,
        ("ps",): ps,
        ("pmset", "-g", "batt"): " -InternalBattery-0 (id=1)\t100%; charged; present: true\n",
        ("pmset", "-g"): f" sleep  1\n SleepDisabled\t\t{int(sleep_disabled)}\n",
    }


def registry(root: Path, installed=("vad", "gate", "asr", "mt"), log: str | None = None):
    def entry(mid: str, capability: str, languages=("*",), size: float = 1.0) -> ModelEntry:
        return ModelEntry(
            mid,
            capability,
            "fake",
            f"local:{root / 'models' / mid}",
            "u",
            "MIT",
            "u",
            "default",
            False,
            languages,
            "",
            size_gb=size,
        )

    entries = [
        entry("vad", "vad", size=0.002),
        entry("gate", "gate", size=0.004),
        entry("asr", "asr", ("es", "en")),
        entry("mt", "translate", size=5.0),
    ]
    for e in entries:
        if e.id in installed:
            Path(e.location).mkdir(parents=True, exist_ok=True)
    chains = {"vad": ["vad"], "gate": ["gate"], "asr": ["asr"], "translate": ["mt"]}

    def load() -> ModelRegistry:
        if log:
            logging.getLogger("wavescribe.registry").warning(log)
        return ModelRegistry(entries, chains, root / "models", Licenses(root / "accepted.json"))

    return load


@pytest.fixture(autouse=True)
def no_real_launchd(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("a test tried to reach the real launchd")

    monkeypatch.setattr(service, "default_launchd", refuse)


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Wavescribe folder with two stations (a stream, and one on receiver a) and alerts."""
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "stations.toml").write_text(STATIONS)
    (tmp_path / "config" / "alerts.toml").write_text(ALERTS.format(es_voice="Paulina"))
    (tmp_path / "home").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


def run(
    root: Path,
    *serve: str,
    host=None,
    reg=None,
    launchd=None,
    probe=None,
    choice=None,
    free_gb: float = 500.0,
) -> dict[str, list[doctor.Check]]:
    checks = Doctor(
        service.check_serve_args(list(serve)),
        host=host or FakeHost(tools(root), outputs()),
        registry=reg or registry(root),
        services=service.LaunchdService(launchd or FakeLaunchd(), root / "home"),
        home=root / "home",
        port_probe=probe or (lambda _h, _p: None),
        port_choice=choice,
        disk_usage=lambda _p: SimpleNamespace(free=free_gb * GB, total=1000 * GB),
        workdir=root,
    ).run()
    by_name: dict[str, list[doctor.Check]] = {}
    for c in checks:
        by_name.setdefault(c.name, []).append(c)
    return by_name


def status(found: dict[str, list[doctor.Check]], name: str) -> str:
    return found[name][0].status
