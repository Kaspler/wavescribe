# SPDX-License-Identifier: Apache-2.0
"""`wavescribe serve` with three made-up receivers and a made-up sky, for driving the page
without hardware:

    uv run python tests/page_fixture.py --port 8771

Everything lives in a fresh directory (``--dir``, or a temporary one): the stations file, the
page's settings, the store, the world, the models and a Hugging Face cache. Only stand-ins for
rtl_sdr, rtl_test and rtl_power are on the PATH, so no real dongle can be opened. The receivers
have serials no dongle has; their stations are listen only, so no model is loaded. Receiver A
is on the made-up FM band with two of its stations on; B and C are off until something sends
them out, or the page looks at their waterfall. A and B have an R828D tuner and share one
antenna, as through a splitter; C has an E4000 (a gap in what it tunes) and no antenna. Each says
its tuner the first time it is opened.

Receiver A also hears a station that goes off the air a minute after the fixture starts
(``LEAVING``): its mark on the Radio page turns into a ghost about three looks (45 s) later.

``--one`` serves the one-receiver scene instead: one dongle and one antenna, receiver A saved on
the made-up two-metre band (``ONE_CENTRE_MHZ``) with its one station there (``ONE_STARTED``),
which talks now and then, and the same made-up FM band to drag it to. What a person with one
dongle meets: wherever A is lent (to listen, or looked at elsewhere), no other receiver covers
for it.

A dongle can be made to drop out while it runs: write ``missing`` (unplugged), ``busy`` (another
program has it) or ``stall`` (open, sending nothing) into ``plug/<serial>`` in the fixture's
directory, and an empty file to plug it back (``--plug c=missing`` does it from the start).

Alerts are off unless ``--alerts`` is given: then serve runs with the example alert rules
(``alerts.toml`` in the fixture's directory, kept when the directory is), so Settings → Alerts
has something to show. The stations are listen only, so only a test alert sends one. Stand-ins
for osascript, say and afplay are first on the PATH either way (tests/support/fakes/mac.py): what an
alert would show, say or play goes into ``actions.log``, never to the screen or the speakers.
So is one for ioreg: the USB registry lists the made-up dongles as they are plugged in now.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
FAKES = TESTS / "support" / "fakes"  # a script: tests.support.fakes is not importable here
SERIALS = ("SIM00001", "SIM00002", "SIM00003")
STARTED = ("valley", "harbour")
# What librtlsdr says of each dongle's tuner as it opens it ("Found <words> tuner").
TUNERS = (
    f"{SERIALS[0]}=Rafael Micro R828D",
    f"{SERIALS[1]}=Rafael Micro R828D",
    f"{SERIALS[2]}=Elonics E4000",
)

STATIONS = f"""\
[defaults]
language = "es"
translate_to = ["en"]

[[device]]
id = "a"
serial = "{SERIALS[0]}"
center_mhz = 92.0
gain_db = 20

[[device]]
id = "b"
serial = "{SERIALS[1]}"
center_mhz = 446.1
gain_db = 20

[[device]]
id = "c"
serial = "{SERIALS[2]}"
center_mhz = 120.3
gain_db = 20

[[station]]
id = "valley"
name = "Valley FM"
device = "a"
fm_mhz = [92.4]
transcribe = false

[[station]]
id = "harbour"
name = "Harbour Talk"
device = "a"
fm_mhz = [92.9]
transcribe = false
"""

# The one-receiver scene (``--one``): A alone, saved on two metres with a station of its own.
ONE_CENTRE_MHZ = 145.0
ONE_STATION_MHZ = 145.4375
ONE_STARTED = ("relay",)
ONE_STATIONS = f"""\
[defaults]
language = "es"
translate_to = ["en"]

[[device]]
id = "a"
serial = "{SERIALS[0]}"
center_mhz = {ONE_CENTRE_MHZ}
gain_db = 20

[[station]]
id = "relay"
name = "Hilltop Relay"
device = "a"
mhz = [{ONE_STATION_MHZ}]
mode = "nfm"
transcribe = false
"""
ONE_PAGE = """\
[[antenna]]
id = "window-whip"
name = "Window whip"
kind = "whip"
place = "window"
chargers_near = false

[radio.receiver.a]
antenna = "window-whip"
"""
# Its station talks now and then, as a two-metre channel does.
ONE_TRANSMITTER = {"kind": "nfm", "mhz": ONE_STATION_MHZ, "period_s": 25, "on_s": 6, "level": 0.05}

# The page's settings to start from: one antenna that A and B share, none on C.
PAGE = """\
[[antenna]]
id = "window-whip"
name = "Window whip"
kind = "whip"
place = "window"
chargers_near = false

[radio.receiver.a]
antenna = "window-whip"

[radio.receiver.b]
antenna = "window-whip"
"""

# Made-up transmitters across what the receivers can reach. A dongle's edges give way and it
# has a spike at its centre, as real ones do.
WORLD: dict[str, object] = {
    "clock": "wall",
    "pace": True,
    "rolloff_db": 6,
    "dc": 0.01,
    "transmitters": [
        {"kind": "wfm", "mhz": 91.3, "tone_hz": 700, "level": 0.1},
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY", "rt": "Valley FM: music all day"},
        {"kind": "wfm", "mhz": 92.9, "tone_hz": 1500, "ps": "HARBOUR", "level": 0.15},
        {"kind": "wfm", "mhz": 97.5, "ps": "RIVER", "level": 0.1},
        {"kind": "wfm", "mhz": 98.3, "tone_hz": 400, "level": 0.05},
        {"kind": "nfm", "mhz": 446.03125, "period_s": 20, "on_s": 4, "level": 0.05},
        {"kind": "nfm", "mhz": 446.08125, "period_s": 33, "on_s": 6, "start_s": 7, "level": 0.02},
        {"kind": "am", "mhz": 120.5, "tone_hz": 800, "period_s": 15, "on_s": 3, "level": 0.05},
        {"kind": "line", "mhz": 433.92, "level": 0.02},
        {"kind": "block", "mhz": 211.648, "width_khz": 1536, "level": 0.03},
    ],
}
# On the air from the fixture's start for LEAVES_AFTER_S, in A's window (the world's clock is
# the wall's, so the end is a time of day, written when the fixture starts).
LEAVING = {"kind": "wfm", "mhz": 91.7, "tone_hz": 300, "level": 0.1}
LEAVES_AFTER_S = 60


@dataclass
class Fixture:
    url: str
    directory: Path
    process: subprocess.Popen[bytes]


def prepare(
    directory: Path,
    *,
    pace: bool = True,
    plug: dict[str, str] | None = None,
    alerts: bool = False,
    terms: bool = True,
    one: bool = False,
) -> dict[str, str]:
    """Writes the stations file, the world and the stand-ins into ``directory``, and the
    example alert rules when ``alerts``; returns the environment to run serve in. ``plug``
    gives what a receiver's dongle does from the start (receiver id -> ``missing``, ``busy`` or
    ``stall``). ``terms``: the terms of use accepted at the start (``WAVESCRIBE_ACCEPT_TERMS``),
    so the page opens past them; False leaves them for the page to show. ``one``: the
    one-receiver scene (one dongle on USB, receiver A saved on two metres)."""
    serials, tuners = (SERIALS[:1], TUNERS[:1]) if one else (SERIALS, TUNERS)
    directory.mkdir(parents=True, exist_ok=True)
    plugs = directory / "plug"
    plugs.mkdir(exist_ok=True)
    for rid, what in (plug or {}).items():
        (plugs / SERIALS["abc".index(rid)]).write_text(what)
    (directory / "stations.toml").write_text(ONE_STATIONS if one else STATIONS)
    if not (directory / "ui.toml").exists():  # a directory kept from before keeps its changes
        (directory / "ui.toml").write_text(ONE_PAGE if one else PAGE)
    if alerts and not (directory / "alerts.toml").exists():
        (directory / "alerts.toml").write_text(
            (ROOT / "config" / "alerts.example.toml").read_text()
        )
    leaving = {**LEAVING, "until_s": round(time.time()) + LEAVES_AFTER_S}
    extra = [ONE_TRANSMITTER] if one else []
    sky = [*WORLD["transmitters"], leaving, *extra]  # type: ignore[misc]
    world = WORLD | {"pace": pace, "transmitters": sky}
    (directory / "world.json").write_text(json.dumps(world, indent=1))
    bin_dir = directory / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool, script in (
        ("rtl_sdr", TESTS / "fake_rtl_sdr.py"),
        ("rtl_test", FAKES / "rtl_test.py"),
        ("rtl_power", TESTS / "fake_rtl_power.py"),
    ):
        exe = bin_dir / tool
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    # Nothing on the screen or the speakers, and the made-up dongles in the USB registry, never
    # this Mac's (platform.output looks in /usr/sbin too: these come first on the PATH).
    for tool in ("osascript", "say", "afplay", "ioreg"):
        exe = bin_dir / tool
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES / "mac.py"}" {tool} "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    # The directory is serve's home: a WAVESCRIBE_HOME in the shell would take it elsewhere.
    env = {
        k: v for k, v in os.environ.items() if not k.startswith("FAKE_") and k != "WAVESCRIBE_HOME"
    }
    env |= {
        "PATH": os.pathsep.join([str(bin_dir), "/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "FAKE_RTL_WORLD": str(directory / "world.json"),
        "FAKE_RTL_SERIALS": ",".join(serials),
        "FAKE_RTL_TUNERS": ",".join(tuners),
        "FAKE_RTL_PLUG": str(plugs),  # what each dongle does now: plugged, missing, busy, stall
        "FAKE_MAC_LOG": str(directory / "actions.log"),
        # A Hugging Face cache of its own: what the page downloads or removes never touches
        # the one on this Mac.
        "HF_HOME": str(directory / "hf"),
        "HF_HUB_CACHE": str(directory / "hf" / "hub"),
        # Offline for the Hugging Face libraries. Serve sets HF_HUB_OFFLINE itself and drops it
        # for the page's download, but huggingface_hub reads TRANSFORMERS_OFFLINE as well, so a
        # download started from the page fails here instead of going online.
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    env.pop("WAVESCRIBE_ACCEPT_TERMS", None)
    if terms:
        env["WAVESCRIBE_ACCEPT_TERMS"] = "1"
    return env


@contextmanager
def running(
    port: int,
    directory: Path | None = None,
    *,
    pace: bool = True,
    start: tuple[str, ...] = STARTED,
    timeout: float = 60.0,
    plug: dict[str, str] | None = None,
    alerts: bool = False,
    terms: bool = True,
    one: bool = False,
) -> Iterator[Fixture]:
    """``wavescribe serve`` on ``port`` with the made-up receivers, until the block ends;
    ``one``: the one-receiver scene, its station started unless ``start`` says otherwise."""
    if one and start == STARTED:
        start = ONE_STARTED
    with tempfile.TemporaryDirectory(prefix="wavescribe-page-") as tmp:
        # absolute, so the stand-ins on serve's PATH are found whatever directory it runs in
        where = (directory or Path(tmp)).resolve()
        env = prepare(where, pace=pace, plug=plug, alerts=alerts, terms=terms, one=one)
        log = (where / "serve.log").open("wb")
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "wavescribe",
                "serve",
                "--config",
                "stations.toml",
                "--settings",
                "ui.toml",
                "--port",
                str(port),
                *(["--alerts", "alerts.toml"] if alerts else ["--no-alerts"]),
                "--parent-pid",
                str(os.getpid()),
                *start,
            ],  # it stops when this script does
            cwd=where,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        url = f"http://127.0.0.1:{port}/"
        try:
            _wait_for(url + "api/state", process, timeout, where / "serve.log")
            yield Fixture(url, where, process)
        finally:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            log.close()


def _wait_for(url: str, process: subprocess.Popen[bytes], timeout: float, log: Path) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"serve ended ({process.returncode}):\n{log.read_text()[-3000:]}")
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"serve didn't answer within {timeout:g} s:\n{log.read_text()[-3000:]}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--port", type=int, default=8771)
    p.add_argument("--dir", type=Path, help="keep everything here (default: a temporary one)")
    p.add_argument(
        "--no-pace", action="store_true", help="let the stand-in rtl_sdr run as fast as it is read"
    )
    p.add_argument(
        "--plug",
        action="append",
        default=[],
        metavar="RECEIVER=WHAT",
        help="a receiver's dongle from the start: a=missing, b=busy or c=stall (again for another)",
    )
    p.add_argument(
        "--alerts",
        action="store_true",
        help="the example alert rules, so Settings → Alerts has them",
    )
    p.add_argument(
        "--one",
        action="store_true",
        help="one receiver, saved on two metres with a station there, and one antenna",
    )
    p.add_argument(
        "--terms-unaccepted",
        action="store_true",
        help="leave the terms of use for the page to show (default: accepted)",
    )
    args = p.parse_args()
    plug = dict(x.split("=", 1) for x in args.plug)
    ids = "a" if args.one else "abc"
    if any(
        k not in ids or len(k) != 1 or v not in ("missing", "busy", "stall", "")
        for k, v in plug.items()
    ):
        p.error(
            f"--plug takes {' or '.join(ids)}, then missing, busy or stall: e.g. "
            f"--plug {ids[-1]}=missing"
        )
    with running(
        args.port,
        args.dir,
        pace=not args.no_pace,
        plug=plug,
        alerts=args.alerts,
        terms=not args.terms_unaccepted,
        one=args.one,
    ) as f:
        print(f"{f.url}  (files in {f.directory}; Ctrl-C stops it)", flush=True)
        with suppress(KeyboardInterrupt):
            f.process.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
