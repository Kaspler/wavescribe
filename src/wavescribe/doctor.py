# SPDX-License-Identifier: Apache-2.0
"""``wavescribe doctor``: an offline self-check that says what is wrong and what to do about it.

It reads and never changes anything:

- **No network at all.** Models are looked up in the registry and the local caches.
- **No radio receiver is opened.** Dongles are listed from macOS's USB registry (``ioreg``);
  rtl_sdr, rtl_power and rtl_test are never run, since opening a dongle disturbs a Wavescribe
  that is using it (``LocalHost.run`` refuses them). The one exception is asked for by name:
  ``--receiver`` checks a receiver's setup (radio/check.py), through the serve running on this
  machine (which pauses its stations for it and starts them again) or, when none answers,
  by opening it here.
- **No request to the page.** The port is checked with ``lsof`` and serve's own probe bind.
- **The background service** is read through ``service.ServiceManager`` (``launchctl print``).

Each finding is a ``Check``: ok, warn (works, but worth knowing), fail (something won't work;
the exit code is then 1) or skip (doesn't apply here), and every problem comes with its next
step. Commands go through ``Host`` and the service through ``service.ServiceManager``, so the
tests use fakes. Doctor takes serve's options; with none given, it checks the options the installed
background service runs with, so the port, config and limits are the ones that really run.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.metadata
import logging
import os
import re
import shutil
import stat
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from wavescribe import platform
from wavescribe.home import DATA_DIR, current, example
from wavescribe.invocation import typed
from wavescribe.platform import mac
from wavescribe.sources.stream import tls_verify_default
from wavescribe.units import GB, MB, size_text

if TYPE_CHECKING:
    from wavescribe.registry import ModelEntry, ModelRegistry
    from wavescribe.service import ServiceManager

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
# Text, translations and their search index of one busy talk station: the 34 h soak stored
# 31 MB a day for four (docs/MEASUREMENTS.md).
TEXT_MB_PER_STATION_DAY = 31 / 4
HEADROOM_GB = 1.0
SERVICE_LOG_WARN_BYTES = 100 * MB
# USB vendor and product ids of Realtek's RTL2832U; most RTL-SDR dongles use 0bda:2838. Others
# are recognised by name.
RTL_USB_IDS = {(0x0BDA, 0x2832), (0x0BDA, 0x2838)}
# Opening a dongle disturbs a Wavescribe already using it: doctor never runs these.
NEVER_RUN = {"rtl_sdr", "rtl_power", "rtl_test", "rtl_fm", "rtl_tcp", "rtl_eeprom", "rtl_adsb"}
GROUPS = {
    "environment": "Environment",
    "config": "Configuration",
    "tools": "Tools",
    "models": "Models",
    "receivers": "Receivers",
    "disk": "Disk",
    "page": "Web page",
    "voices": "Spoken alerts",
    "unattended": "Running unattended",
    "setup": "Receiver setup (opened to check it)",
}
# How each state of a receiver check's step reads here; a few findings that are fine but worth
# knowing read as warnings.
SETUP_STATUS = {"ok": OK, "problem": FAIL, "skipped": SKIP}
SETUP_WARN = {"unlisted", "unsaid", "only_one"}
SETUP_WAIT_S = 120.0  # a check through serve that hasn't ended in this long is left to run
VOICES_WHERE = "System Settings → Accessibility → Spoken Content → System voice → Manage voices"
ALLOW_ACCESSORY = (
    "allow it when macOS asks (System Settings → Privacy & Security → Allow "
    "accessories to connect), then unplug it and plug it in again"
)


@dataclass
class Check:
    group: str
    name: str
    status: str
    summary: str
    fix: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "check",
            "group": self.group,
            "check": self.name,
            "status": self.status,
            "summary": self.summary,
            "fix": self.fix or None,
            "details": self.details,
        }


class Host(Protocol):
    """The commands doctor reads the machine with. Tests pass a fake."""

    platform: str  # platform.NAME
    machine: str  # platform.architecture()

    def which(self, name: str) -> str | None: ...

    def run(self, args: Sequence[str], timeout: float = 5.0) -> str | None:
        """The command's stdout, or None when it is missing, fails silently or hangs."""
        ...


class LocalHost:
    def __init__(self) -> None:
        self.platform = platform.NAME
        self.machine = platform.architecture()

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def run(self, args: Sequence[str], timeout: float = 5.0) -> str | None:
        if Path(args[0]).name in NEVER_RUN:
            raise ValueError(f"doctor never runs {args[0]}: it would open a radio receiver")
        return platform.output(args, timeout=timeout)


# -- parsers (pure, so the tests feed them sample output) -----------------------------------

_NODE = re.compile(r"\+-o (.+?)@[0-9a-fA-F]+\s+<class (\w+)")
_PROP = re.compile(r'^[\s|]*"([^"]+)" = (.*)$')


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def parse_usb_dongles(text: str) -> list[dict[str, str]]:
    """RTL-SDR dongles in ``ioreg -p IOUSB -l -w 0``: serial, product, vendor, USB id.

    The USB registry lists what is plugged in (and allowed to connect) without opening
    anything, so a dongle in use by Wavescribe is listed and left alone.
    """
    from wavescribe.sources.sdr import display_name

    nodes: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in text.splitlines():
        if m := _NODE.search(line):
            current = {"_name": m[1]}
            nodes.append(current)
        elif current is not None and (p := _PROP.match(line)):
            current.setdefault(p[1], p[2])
    out = []
    for n in nodes:
        try:
            vid, pid = int(n.get("idVendor", "")), int(n.get("idProduct", ""))
        except ValueError:
            continue
        product = _unquote(n.get("USB Product Name") or n.get("kUSBProductString") or n["_name"])
        vendor = _unquote(n.get("USB Vendor Name") or n.get("kUSBVendorString") or "")
        if (vid, pid) not in RTL_USB_IDS and not re.search(
            r"RTL28|RTL-?SDR", product + vendor, re.I
        ):
            continue
        serial = _unquote(n.get("USB Serial Number") or n.get("kUSBSerialNumberString") or "")
        out.append(
            {
                "serial": serial,
                "product": product,
                "vendor": vendor,
                "name": display_name(vendor, product),
                "usb_id": f"{vid:04x}:{pid:04x}",
            }
        )
    return out


def parse_voice_list(listing: str) -> dict[str, str]:
    """``say -v ?`` as {voice name: locale}, e.g. {"Daniel": "en_GB"}. The names are the ones
    ``platform.mac.parse_voices`` reads."""
    out: dict[str, str] = {}
    for line in listing.splitlines():
        parts = line.split("#", 1)[0].rstrip().rsplit(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[a-z]{2,3}_\w+", parts[1]):
            out[parts[0].strip()] = parts[1]
            if m := re.fullmatch(r"(.+?) \(.*\)", parts[0].strip()):
                out[m[1]] = parts[1]  # "Eddy (English (UK))" is also accepted as "Eddy"
    return out


def program(command: str) -> str:
    """A command line with its program's path dropped: "Python serve.py"."""
    exe, _, rest = command.strip().partition(" ")
    return f"{Path(exe).name} {rest}".strip()


def short(path: str | Path | None) -> str:
    if path is None:
        return "-"
    text, home = str(path), str(Path.home())
    return "~" + text[len(home) :] if text.startswith(home + os.sep) else text


# -- who holds a port: doctor's port check, and serve and service install when theirs is taken --


@dataclass(frozen=True)
class PortHolder:
    """The process listening on a TCP port, from ``lsof`` and ``ps``."""

    pid: int
    ppid: int | None
    command: str
    address: str | None = None  # where it listens, as lsof says: 127.0.0.1:8765, *:8765

    @property
    def wavescribe(self) -> bool:
        """A ``wavescribe serve``, however it was started (uv run, its script, python -m)."""
        from wavescribe.radio.holders import SERVE

        return SERVE.search(self.command) is not None

    def url(self, port: int) -> str:
        """Its page's address on this machine."""
        host = (self.address or "").rpartition(":")[0].strip("[]")
        if host in ("", "*", "0.0.0.0", "::", "127.0.0.1", "::1"):
            host = "localhost"
        elif ":" in host:
            host = f"[{host}]"
        return f"http://{host}:{port}/"


def parse_lsof_listener(text: str | None) -> tuple[int, str | None] | None:
    """The first process in ``lsof -F pn`` output, and the address it listens on."""
    pid = None
    for line in (text or "").splitlines():
        if re.fullmatch(r"p\d+", line):
            if pid is not None:
                break
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            return pid, line[1:]
    return None if pid is None else (pid, None)


def port_holder(port: int, host: Host | None = None) -> PortHolder | None:
    """What listens on ``port`` on this machine. None when nothing this user can see does, and
    where that can't be told (lsof and ps are read on macOS only)."""
    host = host or LocalHost()
    if host.platform != "darwin":
        return None
    found = parse_lsof_listener(
        host.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpn"], timeout=10)
    )
    if found is None:
        return None
    pid, address = found
    out = (host.run(["ps", "-o", "ppid=,command=", "-p", str(pid)]) or "").strip()
    ppid, _, command = out.partition(" ")
    return PortHolder(pid, int(ppid) if ppid.isdigit() else None, command.strip(), address)


def _service_pid(home: Path | None = None) -> int | None:
    """The background service's pid while it runs; None otherwise, and where launchd can't be
    read. It only words a message, so nothing it meets is worth a traceback."""
    from wavescribe import service

    try:
        return service.service_manager(home).status()["pid"]
    except Exception:  # noqa: BLE001 - it only words a message: a launchd that can't be read is no pid
        return None


def port_taken(
    port: int,
    bind: str,
    *,
    installing: bool = False,
    host: Host | None = None,
    service_pid: Callable[[], int | None] | None = None,
) -> str:
    """What ``serve`` (or ``service install``) says when ``port`` on ``bind`` is taken: that
    Wavescribe is already running there, with its page's address, when it is; that another
    program has it only when it is another program; else only that the port is in use."""
    holder = port_holder(port, host)
    if holder is None:
        return f"port {port} is already in use on {bind}; choose another with --port"
    if not holder.wavescribe:
        said = program(holder.command)[:60]
        who = f"another program, {said}" if said else "another program"
        return (
            f"port {port} is already in use on {bind} by {who} (pid {holder.pid}); choose "
            "another with --port, or stop that program"
        )
    url = holder.url(port)
    if installing:
        return (
            f"Wavescribe is already running at {url} (pid {holder.pid}); stop it first "
            "(Ctrl-C in its Terminal), or install with another --port"
        )
    if (service_pid or _service_pid)() in (holder.pid, holder.ppid):
        return (
            f"Wavescribe is already running at {url} as the background service (pid "
            f"{holder.pid}); use its page, stop it first ({typed('service uninstall')}), "
            "or start this one with another --port"
        )
    return (
        f"Wavescribe is already running at {url} (pid {holder.pid}); use its page, stop it "
        "first, or start this one with another --port"
    )


# -- the checks ------------------------------------------------------------------------------


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message not in self.messages:
            self.messages.append(message)


@contextlib.contextmanager
def _captured_warnings() -> Iterator[list[str]]:
    """What the code doctor calls logs at WARNING or above, to show it as a check rather than
    on stderr."""
    logger = logging.getLogger("wavescribe")
    handler = _Collect()
    propagate = logger.propagate
    logger.addHandler(handler)
    logger.propagate = False
    try:
        yield handler.messages
    finally:
        logger.removeHandler(handler)
        logger.propagate = propagate


class Doctor:
    """Runs every check against ``serve``, a namespace of serve's options."""

    def __init__(
        self,
        serve: argparse.Namespace,
        *,
        host: Host | None = None,
        registry: Callable[[], ModelRegistry] | None = None,
        services: ServiceManager | None = None,
        home: Path | None = None,
        port_probe: Callable[[str, int], None] | None = None,
        port_choice: Callable[[str, Any], int] | None = None,
        disk_usage: Callable[[Path], Any] = shutil.disk_usage,
        workdir: Path | None = None,
    ) -> None:
        from wavescribe import service
        from wavescribe.registry import ModelRegistry
        from wavescribe.web import ports

        self.serve = serve
        self.host = host or LocalHost()
        self.registry_factory = registry or (lambda: ModelRegistry.load())
        self._services = services
        self.home = home
        self.port_probe = port_probe or (lambda h, p: service.port_probe(h, p))
        self.port_choice = port_choice or ports.choose  # --port auto: the port serve would take
        self.disk_usage = disk_usage
        self.workdir = workdir or Path.cwd()
        self.data_dir = self.workdir / DATA_DIR
        self.checks: list[Check] = []
        self.config: Any = None  # the stations with the page's changes, once they load
        self.settings: dict[str, Any] = {}
        self.alert_config: Any = None
        self.missing: dict[str, float] = {}  # models to download: id -> GB
        self._service: dict[str, Any] | bool | None = False  # False: not read yet

    def add(
        self, group: str, name: str, status: str, summary: str, fix: str = "", **details: Any
    ) -> Check:
        check = Check(group, name, status, summary, fix, details)
        self.checks.append(check)
        return check

    def run(self) -> list[Check]:
        for group, step in (
            ("environment", self.check_environment),
            ("config", self.check_config),
            ("tools", self.check_tools),
            ("models", self.check_models),
            ("receivers", self.check_receivers),
            ("disk", self.check_disk),
            ("page", self.check_port),
            ("voices", self.check_voices),
            ("unattended", self.check_unattended),
        ):
            with _captured_warnings() as logged:
                try:
                    step()
                except Exception as e:  # noqa: BLE001 - one broken check mustn't hide the others
                    self.add(
                        group,
                        "doctor",
                        FAIL,
                        f"couldn't check this: {type(e).__name__}: {e}",
                        "please report it, with this line",
                    )
            for message in logged:
                self.add(group, "log", WARN, message)
        return self.checks

    # -- environment ---------------------------------------------------------------------

    def check_environment(self) -> None:
        g = "environment"
        v = sys.version_info
        ver = f"{v.major}.{v.minor}.{v.micro}"
        own = (self.workdir / ".venv").resolve()
        if (v.major, v.minor) != (3, 12):
            self.add(
                g,
                "python",
                WARN,
                f"Python {ver}: Wavescribe is built and tested on 3.12",
                "in the Wavescribe folder, `uv sync` installs 3.12 there; then run "
                "commands as `uv run wavescribe …`",
            )
        elif sys.prefix == sys.base_prefix:
            self.add(
                g,
                "python",
                WARN,
                f"Python {ver} outside a virtual environment ({sys.executable})",
                "run it from the Wavescribe folder as `uv run wavescribe doctor`",
            )
        elif own.is_dir() and Path(sys.prefix).resolve() != own:
            self.add(
                g,
                "python",
                WARN,
                f"Python {ver} from {short(sys.prefix)}, not this folder's .venv",
                "run `uv run wavescribe doctor` inside the folder",
            )
        else:
            self.add(
                g, "python", OK, f"Python {ver} in {short(sys.prefix)}", executable=sys.executable
            )

        apple = self.host.platform == "darwin" and self.host.machine == "arm64"
        if apple:
            mac = platform.macos_version() or ""
            self.add(g, "platform", OK, f"macOS {mac} on Apple Silicon".replace("  ", " "))
        elif self.host.platform == "darwin":
            self.add(
                g,
                "platform",
                WARN,
                "an Intel Mac: transcription and translation run on Apple Silicon only (MLX)",
                "listening works; for text, use a Mac with Apple Silicon",
            )
        else:
            self.add(
                g,
                "platform",
                WARN,
                f"{self.host.platform}: Wavescribe supports macOS on "
                "Apple Silicon for now; transcription, translation and spoken alerts "
                "won't work here",
                "use a Mac with Apple Silicon",
            )

        try:
            requires = importlib.metadata.requires("wavescribe") or []
        except importlib.metadata.PackageNotFoundError:
            self.add(
                g,
                "libraries",
                WARN,
                "Wavescribe isn't installed in this environment",
                "in the Wavescribe folder: uv sync",
            )
        else:
            # The libraries are read from this environment, so what it needs is this
            # environment's too: the MLX ones on Apple Silicon only, whatever the host reports.
            here = platform.IS_MAC and platform.architecture() == "arm64"
            missing, found = [], {}
            for line in requires:
                spec, _, marker = line.partition(";")
                if "extra ==" in marker:
                    continue
                if ("sys_platform" in marker or "platform_machine" in marker) and not here:
                    continue
                name = re.match(r"[A-Za-z0-9._-]+", spec.strip())
                if name is None:
                    continue
                try:
                    found[name[0]] = importlib.metadata.version(name[0])
                except importlib.metadata.PackageNotFoundError:
                    missing.append(name[0])
            if missing:
                self.add(
                    g,
                    "libraries",
                    FAIL,
                    f"missing: {', '.join(missing)}",
                    "in the Wavescribe folder: uv sync",
                    installed=found,
                )
            else:
                self.add(g, "libraries", OK, f"all {len(found)} installed", installed=found)

        where = self.workdir.resolve()
        if (self.workdir / "config").is_dir():
            self.add(g, "folder", OK, f"home {where}: config/ and data/ are here", home=str(where))
        elif current().named:  # a new home, named by --home or WAVESCRIBE_HOME
            self.add(
                g,
                "folder",
                OK,
                f"home {where}: no config/ yet, so no stations until you "
                "add some, and the example alert rules apply",
                home=str(where),
            )
        else:
            self.add(
                g,
                "folder",
                WARN,
                f"no config/ folder in {where}: Wavescribe keeps its "
                "settings and data in its home, the folder it is started in unless --home "
                "or WAVESCRIBE_HOME names another",
                "cd into the Wavescribe folder, or give it with --home",
                home=str(where),
            )

    # -- configuration -------------------------------------------------------------------

    def check_config(self) -> None:  # noqa: C901 - one check for each config file and each kind of mistake in it
        from wavescribe.alerts import (
            DEFAULT_KEYWORDS_DIR,
            merge_page,
            parse_alerts,
            read_alerts,
            resolve_alerts_path,
        )
        from wavescribe.config import (
            EXAMPLE_STATIONS_PATH,
            ConfigError,
            no_stations_hint,
            read_stations,
            resolve_stations_path,
        )
        from wavescribe.settings import Settings, effective_config

        g = "config"
        base = None
        path = resolve_stations_path(self.serve.config)
        counted = None  # the stations, said again below when the page added some
        try:
            base = read_stations(self.serve.config)
        except ConfigError as e:
            copy = example(EXAMPLE_STATIONS_PATH.name) or EXAMPLE_STATIONS_PATH
            # As serve does: it starts beside a file that is there, and refuses one that isn't.
            meanwhile = (
                "until then serve starts without the stations and receivers it lists"
                if path.exists()
                else "serve stops with this message"
            )
            self.add(
                g,
                "stations",
                FAIL,
                str(e),
                f"correct it ({meanwhile}), or start again from a copy of {copy}",
            )
        else:
            n, d = len(base.stations), len(base.devices)
            summary = f"{path}: {n} station{'s' * (n != 1)}"
            summary += f", {d} receiver{'s' * (d != 1)}" if d else ""
            if path.name == EXAMPLE_STATIONS_PATH.name:  # the home's, or the one shipped
                summary += " (the example list: copy it to config/stations.toml to make your own)"
            if path.exists():
                self.add(g, "stations", OK, summary, path=str(path))
            else:  # a new home: no stations yet, which is no fault
                counted = self.add(g, "stations", OK, no_stations_hint(), path=None)
            from wavescribe.radio.bandplan import old_never

            # The file is the person's, never rewritten: 0 still means never there.
            if kinds := old_never(base.radio_policies):
                listed = ", ".join(f"[radio.policy.{k}]" for k in kinds)
                self.add(
                    g,
                    "radio rules",
                    OK,
                    f"{path}: text_days = 0 under {listed} still means its text is never "
                    'kept; it is written text_days = "never" now',
                    'write text_days = "never" there',
                    kinds=kinds,
                )
            self._tokens_shown(path, base.stations)

        settings_path = Path(self.serve.settings)
        try:
            settings = Settings(settings_path)
        except ConfigError as e:
            self.add(
                g,
                "page changes",
                FAIL,
                str(e),
                f"correct {settings_path} or delete it: "
                "it holds only what was changed on the page; deleting it undoes that",
            )
            return
        self.settings = settings.data
        if base is None:
            return
        config, errors = effective_config(base, settings.data)
        self.config = config
        if counted is not None and config.stations:  # no stations file, stations from the page
            n = len(config.stations)
            counted.summary = f"{n} station{'s' * (n != 1)} added on the page, in {settings_path}"
        if errors:
            listed = "; ".join(f"{k}: {v}" for k, v in list(errors.items())[:2])
            more = f" (and {len(errors) - 2} more)" if len(errors) > 2 else ""
            self.add(
                g,
                "page changes",
                WARN,
                f"{len(errors)} not applied: {listed}{more}",
                f"change them again on the page, or remove them from {settings_path}",
                errors=errors,
            )
        elif settings_path.exists():
            self.add(g, "page changes", OK, f"{settings_path}: they apply cleanly")
        else:
            self.add(g, "page changes", OK, f"none yet ({settings_path} doesn't exist)")
        policy = (settings.data.get("radio") or {}).get("policy") or {}
        if policy:
            from wavescribe.radio.bandplan import check_policies

            try:
                check_policies(policy, f"{settings_path} [radio.policy]", zero_is_never=True)
            except ValueError as e:
                again = "set them again under Settings → Storage and privacy (What's kept)"
                self.add(g, "radio rules", WARN, f"ignored: {e}", again)
        for sid in self.serve.stations:
            try:
                config.get(sid)
            except ConfigError as e:
                self.add(g, "station", FAIL, str(e), "correct the station id on the command line")
        silent = [
            s.id
            for s in config.stations
            if not (s.remote or s.disabled or s.sdr or s.stream or s.stream_hls or s.input)
        ]
        if silent:
            self.add(
                g,
                "sources",
                WARN,
                f"no receiver or stream URL for: {', '.join(silent)}",
                "give each a stream URL, or a [[device]] that can hear its frequency "
                "(docs/RADIO.md)",
            )
        # Not a page change that failed: the station is kept, and serve lists it unavailable.
        unheard = [s for s in config.stations if s.out_of_reach and not s.disabled]
        if unheard:
            more = f" (and {len(unheard) - 1} more)" if len(unheard) > 1 else ""
            self.add(
                g,
                "out of reach",
                WARN,
                f"{unheard[0].out_of_reach}{more}",
                "retune the receiver under Radio → My setup, or change its center_mhz; "
                "until then serve lists the station as unavailable",
                stations={s.id: s.out_of_reach for s in unheard},
            )

        if self.serve.no_alerts:
            self.add(g, "alerts", SKIP, "off (--no-alerts)")
            return
        apath = resolve_alerts_path(self.serve.alerts)
        if apath is None:
            self.add(
                g,
                "alerts",
                SKIP,
                "off: there is no config/alerts.toml (copy "
                "config/alerts.example.toml to turn them on)",
            )
            return
        stops = f"correct {apath} (serve stops with this message), or run serve with --no-alerts"
        try:
            written = read_alerts(apath)
        except (ConfigError, ValueError) as e:
            # As serve does: the example's rules stand in for a file that is there but can't
            # be read, unless that file is the example itself.
            stand_in = example("alerts.example.toml")
            fix = (
                f"correct {apath} (until then serve uses the example's alert rules in its "
                "place), or run serve with --no-alerts"
                if isinstance(e, ConfigError)
                and apath.exists()
                and stand_in is not None
                and apath != stand_in
                else stops
            )
            self.add(g, "alerts", FAIL, str(e), fix)
            return
        try:
            raw, rules, disabled = merge_page(written, settings.data.get("alerts") or {})
            alerts = parse_alerts(raw, apath, DEFAULT_KEYWORDS_DIR, rules, disabled)
        except (ConfigError, ValueError) as e:
            self.add(g, "alerts", FAIL, str(e), stops)
            return
        self.alert_config = alerts
        packs = ", ".join(sorted(alerts.rules.packs)) or "none"
        self.add(
            g,
            "alerts",
            OK,
            f"{apath}: {len(alerts.rules.rules)} keyword, "
            f"{len(alerts.rules.llm_rules)} LLM and {len(alerts.rules.station_rules)} "
            f"station rules; keyword packs: {packs}",
        )
        self._uncovered(alerts)

    def _tokens_shown(self, path: Path, stations: Sequence[Any]) -> None:
        """A token for following another Wavescribe, written into the stations file, is as
        private as that file, which is the person's and never changed here: warned of while
        other accounts can read it. The page keeps such a token in the settings file, which
        only its owner reads."""
        holding = [s.id for s in stations if s.remote_token]
        if not holding or not path.exists():
            return
        if not path.stat().st_mode & (stat.S_IRGRP | stat.S_IROTH):
            return
        named = ", ".join(holding[:3]) + (
            f" and {len(holding) - 3} more" if len(holding) > 3 else ""
        )
        self.add(
            "config",
            "station tokens",
            WARN,
            f"{path} holds a token for following another Wavescribe ({named}), and other "
            f"accounts on this {platform.MACHINE} can read it",
            f"make the file yours alone (chmod 600 {path}), or follow from the page instead, "
            "which keeps the token where only you can read it",
            stations=holding,
        )

    def _uncovered(self, alerts: Any) -> None:
        """Each language of a station written down that no keyword rule has words for, in the
        words Settings → Alerts uses (``uncovered`` in the rules view): keyword alerts can't
        match there, while a rule in words and the "station silent" alert still work. Said only
        while there are keyword rules: without any, no station is missing words."""
        from wavescribe.config import transcribed_languages
        from wavescribe.languages import language_name

        if not alerts.rules.rules:
            return
        heard: list[tuple[str, str]] = []
        for s in self._stations(transcribed=True):
            langs = transcribed_languages(s)  # language auto: those it is narrowed to, or none
            heard += [(s.id, lang) for lang in (langs if langs is not None else [s.language])]
        names = {s.id: s.name or s.id for s in self._stations()}
        for code, ids in sorted(alerts.rules.uncovered(heard).items()):
            name = language_name(code)
            more = f", and {len(ids) - 1} more" if len(ids) > 1 else ""
            self.add(
                "config",
                "keyword words",
                WARN,
                f"No keyword rule matches {name} yet ({names.get(ids[0], ids[0])}{more})",
                f"add words in {name} (config/keywords/{code}.toml, or under Settings → "
                'Alerts), or use a rule in words; the "station silent" alert works there '
                "already",
                language=code,
                stations=ids,
            )

    def _stations(self, *, transcribed: bool = False) -> list[Any]:
        if self.config is None:
            return []
        out = [s for s in self.config.stations if not s.disabled and not s.remote]
        return [s for s in out if s.transcribe] if transcribed else out

    # -- tools ---------------------------------------------------------------------------

    def check_tools(self) -> None:
        g = "tools"
        ffmpeg = self.host.which("ffmpeg")
        if not ffmpeg:
            self.add(
                g,
                "ffmpeg",
                FAIL,
                "not found: internet stations, the speech archive and replay need it",
                "brew install ffmpeg",
            )
        else:
            out = self.host.run(["ffmpeg", "-hide_banner", "-version"], timeout=10)
            m = re.search(r"ffmpeg version (\S+)", out or "")
            if out is None:
                self.add(g, "ffmpeg", FAIL, f"{ffmpeg} doesn't run", "brew reinstall ffmpeg")
            else:
                self.add(g, "ffmpeg", OK, f"{m[1] if m else 'runs'} ({ffmpeg})")
                tls = self.host.run(["ffmpeg", "-hide_banner", "-h", "protocol=tls"], timeout=10)
                if tls_verify_default(tls or "") is False:
                    self.add(
                        g,
                        "https certificates",
                        WARN,
                        f"ffmpeg {m[1] if m else ''} plays an https station even when its "
                        "certificate isn't valid; ffmpeg 9 and later check it",
                        "install ffmpeg 9 or later, or use the Mac app, which carries its own",
                    )

        devices = self.config.devices if self.config is not None else ()
        on_air = any(s.sdr for s in self._stations())
        for name, missing, purpose in (
            ("rtl_sdr", FAIL if on_air else WARN if devices else SKIP, "listening on a receiver"),
            ("rtl_power", WARN if devices else SKIP, "scanning bands (Radio → Look around)"),
        ):
            path = self.host.which(name)
            if not path:
                hint = "" if devices else ", only with a radio receiver"
                self.add(
                    g,
                    name,
                    missing,
                    f"not installed: needed for {purpose}{hint}",
                    "brew install librtlsdr",
                )
                continue
            real = os.path.realpath(path)
            if not os.path.isfile(real) or not os.access(real, os.X_OK):
                self.add(
                    g,
                    name,
                    FAIL,
                    f"{path} is broken (it leads to {real})",
                    "brew reinstall librtlsdr",
                )
                continue
            m = re.search(r"/Cellar/([^/]+)/([^/]+)/", real)
            version = f"{m[1]} {m[2]}" if m else "installed"
            self.add(g, name, OK, f"{version} ({path}); not started, as that would open a receiver")

    # -- models --------------------------------------------------------------------------

    def _fix_for(
        self, registry: ModelRegistry, capability: str, language: str, chosen: str | None
    ) -> str:
        """The next step for a capability with nothing usable, and what it would download."""
        from wavescribe.registry import ModelError, accept_command

        if chosen:
            try:
                entry = registry.get(chosen)
            except ModelError:
                return f"{chosen} isn't in the registry: choose another model on the page"
            if not entry.supports(language):
                return f"{chosen} doesn't know {language}: choose another model on the page"
        else:
            candidates = [e for e in registry.chain(capability) if e.supports(language)]
            if not candidates:
                return (
                    f"no registered model knows {language}: see docs/MODELS.md, or add one "
                    "in config/models.local.toml"
                )
            accepted = [e for e in candidates if registry.licenses.accepted(e)]
            entry = (accepted or candidates)[0]
        if not registry.licenses.accepted(entry):
            return f"{accept_command(entry)}, then: {typed('models fetch ' + entry.id)}"
        self.missing[entry.id] = entry.size_gb or 0.0
        size = f" ({size_text(entry.size_gb * GB)})" if entry.size_gb else ""
        return (
            f"{typed('models fetch ' + entry.id)}{size}, or download it under Settings → Languages"
        )

    @staticmethod
    def _model(entry: ModelEntry) -> str:
        return entry.id + (" (non-commercial use only)" if entry.tier == "restricted" else "")

    def check_models(self) -> None:
        from wavescribe.pipeline import plan_station
        from wavescribe.registry import ModelError
        from wavescribe.translate import unsupported_targets

        g = "models"
        if self.config is None:
            self.add(g, "models", SKIP, "not checked: the configuration doesn't load")
            return
        try:
            registry = self.registry_factory()
        except (ModelError, OSError, ValueError) as e:
            self.add(
                g,
                "registry",
                FAIL,
                f"the model registry doesn't load: {e}",
                "correct config/models.local.toml or config/models.catalog.toml",
            )
            return
        for cap, ids in (self.settings.get("models") or {}).items():  # the page's model order
            known = [i for i in ids if any(e.id == i for e in registry.entries())]
            with contextlib.suppress(ModelError):
                registry.set_chain(cap, known)
        installed = [e.id for e in registry.entries() if registry.local_path(e) is not None]
        where = [short(registry.models_dir.resolve())]
        with contextlib.suppress(ImportError):
            from huggingface_hub import constants

            where.append(short(constants.HF_HUB_CACHE))
        self.add(
            g,
            "installed",
            OK,
            f"{len(installed)} of {len(registry.entries())} registered "
            f"models, in {' and '.join(where)}",
            installed=installed,
        )

        transcribed = self._stations(transcribed=True)
        if not transcribed:
            self.add(g, "speech", SKIP, "no station is transcribed: listening needs no models")
            return
        for cap, label, missing, why in (
            ("vad", "speech detector", FAIL, "every transcribed station needs it"),
            ("gate", "music filter", WARN, "without it, songs are transcribed too"),
        ):
            if cap == "gate" and self.serve.no_gate:
                self.add(g, label, SKIP, "off (--no-gate)")
                continue
            try:
                entry, _ = registry.resolve(cap)
            except ModelError:
                fix = self._fix_for(registry, cap, "*", None)
                self.add(g, label, missing, f"not installed: {why}", fix)
            else:
                self.add(g, label, OK, self._model(entry))

        groups: dict[tuple[str, str | None], list[Any]] = {}
        for s in transcribed:
            groups.setdefault((s.language, self.serve.asr or s.asr_model), []).append(s)
        for (language, chosen), stations in groups.items():
            ids = ", ".join(s.id for s in stations)
            try:
                entry, _ = plan_station(registry, stations[0], self.serve.asr)
            except ModelError as e:
                fix = self._fix_for(registry, "asr", language, chosen)
                said = f"{chosen} isn't usable" if chosen else "no speech model installed"
                self.add(g, f"speech {language}", FAIL, f"{said} for {ids}", fix, error=str(e))
            else:
                self.add(g, f"speech {language}", OK, f"{self._model(entry)} for {ids}")

        targets = sorted({t for s in transcribed for t in s.translation_targets})
        if self.serve.no_translate or not targets:
            why = "off (--no-translate)" if self.serve.no_translate else "no station is translated"
            self.add(g, "translation", SKIP, why)
            return
        try:
            mt = self.serve.translator
            entry, path = registry.installed(mt) if mt else registry.resolve("translate")
        except ModelError as e:
            fix = self._fix_for(registry, "translate", "*", self.serve.translator)
            self.add(
                g,
                "translation",
                FAIL,
                f"no translator installed, for {', '.join(targets)}",
                fix,
                error=str(e),
            )
        else:
            self.add(g, "translation", OK, f"{self._model(entry)} into {', '.join(targets)}")
            unknown = unsupported_targets(entry, path, targets)
            if unknown:
                self.add(
                    g,
                    "translation",
                    WARN,
                    f"{entry.id} can't translate into {', '.join(unknown)}",
                    "choose another translator, or correct translate_to",
                )
        for s in transcribed:
            if s.mt_model and not self.serve.translator:
                try:
                    registry.installed(s.mt_model)
                except ModelError as e:
                    self.add(
                        g,
                        f"translation {s.id}",
                        WARN,
                        f"{s.id}'s own translator isn't usable, so the shared one is used: {e}",
                        self._fix_for(registry, "translate", "*", s.mt_model),
                    )

    # -- receivers -----------------------------------------------------------------------

    def check_receivers(self) -> None:
        g = "receivers"
        devices = list(self.config.devices) if self.config is not None else []
        users = {
            d.id: [s.id for s in self._stations() if s.sdr and s.sdr.device.id == d.id]
            for d in devices
        }
        if self.host.platform != "darwin":
            self.add(
                g, "usb", SKIP, "can't list receivers without opening them here (macOS's ioreg can)"
            )
            return
        out = mac.ioreg("-p", "IOUSB", "-l", "-w", "0", run=lambda a: self.host.run(a, timeout=10))
        if out is None:
            self.add(g, "usb", WARN, "couldn't read the USB device list (ioreg)")
            return
        dongles = parse_usb_dongles(out)
        serials = [d["serial"] for d in dongles]
        configured = {d.serial for d in devices}
        if not dongles:
            if devices:
                self.add(
                    g, "usb", FAIL, "no RTL-SDR receiver on USB", f"plug it in; {ALLOW_ACCESSORY}"
                )
            else:
                self.add(
                    g,
                    "usb",
                    SKIP,
                    "no RTL-SDR receiver on USB (only needed for radio without the internet)",
                )
        else:
            listed = ", ".join(f"{d['serial'] or 'no serial'} ({d['name']})" for d in dongles)
            summary = f"{len(dongles)} RTL-SDR on USB: {listed}"
            spare = [s for s in dict.fromkeys(serials) if s not in configured]
            if spare and devices:
                summary += f"; not used yet: {', '.join(spare)} (Radio → My setup adds it)"
            shared = sorted({s for s in serials if serials.count(s) > 1})
            if shared:
                self.add(
                    g,
                    "usb",
                    WARN,
                    f"{summary}; {', '.join(shared)} is the serial of more "
                    "than one, so Wavescribe can't tell them apart",
                    "give each its own serial: with Wavescribe stopped and only that dongle "
                    "plugged in, rtl_eeprom -s 00001234 (any 8 digits), then replug it",
                    dongles=dongles,
                )
            else:
                self.add(g, "usb", OK, summary, dongles=dongles)
        for d in devices:
            used = users[d.id]
            if d.serial in serials:
                who = f"for {', '.join(used)}" if used else "no station uses it yet"
                self.add(g, f"receiver {d.id}", OK, f"serial {d.serial} is plugged in, {who}")
            else:
                cost = f": {', '.join(used)} can't run" if used else ""
                self.add(
                    g,
                    f"receiver {d.id}",
                    FAIL if used else WARN,
                    f"serial {d.serial} isn't on USB{cost}",
                    f"plug it in and {ALLOW_ACCESSORY}; the usb line lists the serials macOS sees",
                )

    def check_setup(
        self, wanted: Sequence[str], *, client: Any = None, probe: Any = None
    ) -> list[Check]:
        """``--receiver``: check these receivers' setup step by step (radio/check.py), ``all``
        for every one. The only check here that opens a receiver: a serve running on this
        machine does it (``client``), pausing that receiver's stations; when none answers, it
        is opened here (``probe``: the rtl tools, as radio/check.py's ``Probe``)."""
        from wavescribe.agent.client import Refused, Unreachable

        g = "setup"
        before = len(self.checks)
        devices = list(self.config.devices) if self.config is not None else []
        ids = [d.id for d in devices] if "all" in wanted else list(dict.fromkeys(wanted))
        if not ids:
            self.add(g, "receivers", SKIP, "no receiver is set up to check")
        client = client or self._serve_client()
        heard: dict[str, bool] = {}
        for rid in ids:
            d = next((x for x in devices if x.id == rid), None)
            if d is None:
                known = ", ".join(x.id for x in devices) or "none"
                self.add(
                    g, rid, FAIL, f"there is no receiver {rid!r}", f"the receivers set up: {known}"
                )
                continue
            try:
                view = self._setup_via_serve(client, rid)
            except Unreachable:
                view = self._setup_here(d, devices, heard, probe)
            except Refused as e:
                self.add(
                    g,
                    rid,
                    FAIL,
                    f"the running Wavescribe can't check it now: {e.message}",
                    "do what it says, then check again",
                )
                continue
            if view is None:
                self.add(
                    g,
                    rid,
                    WARN,
                    f"the check didn't end within {SETUP_WAIT_S:.0f} s",
                    "see how it ended on the page",
                )
                continue
            self._setup_lines(rid, view)
            hears = next((s for s in view["steps"] if s["id"] == "hears"), {}).get("state")
            if hears in ("ok", "problem"):
                heard[rid] = hears == "ok"
        return self.checks[before:]

    @staticmethod
    def _serve_client() -> Any:
        """The serve running in this home, at the address its page has (as ``follow`` finds
        it)."""
        from wavescribe.agent.client import Client
        from wavescribe.agent.home_cli import own_url

        return Client(own_url())

    @staticmethod
    def _setup_via_serve(client: Any, rid: str) -> dict[str, Any] | None:
        import time

        path = f"/api/v1/radio/receivers/{rid}/check"  # as the person on this machine
        client.post(path, {})
        deadline = time.monotonic() + SETUP_WAIT_S
        while time.monotonic() < deadline:
            run = client.manage(path)["check"]
            if run is not None and run["state"] != "running" and run.get("restored", True):
                return run
            time.sleep(1.0)
        return None

    def _setup_here(
        self, d: Any, devices: Sequence[Any], heard: dict[str, bool], probe: Any
    ) -> dict[str, Any]:
        """A receiver checked here, with no serve running: what radio/check.py needs, read
        from the stations file and the page's changes as serve would."""
        from wavescribe.radio import antennas
        from wavescribe.radio.bandplan import AUTO
        from wavescribe.radio.catalog import Catalog
        from wavescribe.radio.check import Check, Subject

        radio = self.settings.get("radio") or {}
        setup = antennas.setup(
            getattr(self.config, "antennas", ()),
            getattr(self.config, "antenna_links", {}),
            self.settings.get("antenna"),
            radio.get("receiver"),
        )
        others = tuple(x.id for x in devices if x.id != d.id)
        antenna = setup.of(d.id)
        catalog = Catalog(self.data_dir / "radio")
        info = catalog.spur_info().get(d.serial)
        subject = Subject(
            id=d.id,
            serial=d.serial,
            gain_db=d.gain_db,
            ppm=d.ppm,
            region=radio.get("region") or self.config.radio_region or AUTO,
            antenna=antenna,
            sharing=tuple(setup.fed(antenna.id, others)) if antenna is not None else (),
            others=others,
            others_without_antenna=tuple(r for r in others if setup.of(r) is None),
            kept=tuple(
                (s.name, s.sdr.freq_hz, s.privacy or "")
                for s in self._stations()
                if s.sdr and s.sdr.device.id == d.id
            ),
            spurs=tuple(catalog.spurs(d.serial)),
            spurs_learnt=None if info is None else int(info["count"]),
            heard_by=dict(heard),
        )
        check = Check(subject, probe)
        check.run()
        return check.view()

    def _setup_lines(self, rid: str, view: dict[str, Any]) -> None:
        from wavescribe.radio.check import say

        for step in view["steps"]:
            if step["state"] == "skipped" and step["finding"] is None:
                continue  # after a problem: nothing to say
            status = SETUP_STATUS.get(step["state"], WARN)
            if status == OK and step["finding"] in SETUP_WARN:
                status = WARN
            summary, fix = say(step)
            self.add(
                "setup",
                f"{rid} {step['id']}",
                status,
                summary,
                fix,
                finding=step["finding"],
                numbers=step["numbers"],
            )
        if view.get("state") == "error" and view.get("error"):
            self.add(
                "setup",
                rid,
                FAIL,
                f"the check stopped: {view['error']}",
                "please report it, with this line",
            )

    # -- disk ----------------------------------------------------------------------------

    def check_disk(self) -> None:
        from wavescribe.system import tree_bytes

        g = "disk"
        data = self.data_dir
        probe = data
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent  # not created yet: the filesystem it will be on
        free = self.disk_usage(probe).free
        from wavescribe.retention import audio_on as records
        from wavescribe.retention import days_in, stored

        # The page's settings over serve's options, each in the store's terms: 0 days for
        # "never" (speech audio) and "keep" (text), as for an earlier version's 0
        r = stored(self.settings.get("retention"))
        s = self.serve
        audio_on = not s.no_store and records(s.audio_days) and s.audio_max_gb > 0
        audio_on = audio_on and records(r.get("audio_days", s.audio_days))
        max_gb: float = s.audio_max_gb  # serve's option, a float with its default
        audio_cap = float(r.get("audio_max_gb", max_gb)) * GB
        text_days = r.get("text_days", days_in("text_days", s.text_days) or 0.0)
        stations = len(self._stations(transcribed=True))
        audio_now = tree_bytes(data / "audio") or 0
        db_now = sum(p.stat().st_size for p in data.glob("wavescribe.db*") if p.is_file())
        audio_more = max(0.0, audio_cap - audio_now) if audio_on else 0.0
        text_more: float | None = 0.0
        if not s.no_store and stations:
            rate = TEXT_MB_PER_STATION_DAY * stations * MB
            text_more = max(0.0, rate * text_days - db_now) if text_days > 0 else None
        models_more = sum(self.missing.values()) * GB
        need_now = models_more + HEADROOM_GB * GB
        need_all = need_now + audio_more + (text_more or 0.0)
        parts = []
        if audio_more:
            parts.append(f"speech audio {size_text(audio_more)}")
        if text_more:
            parts.append(
                f"text ~{size_text(text_more)} over {text_days:g} days for "
                f"{stations} station{'s' * (stations != 1)}"
            )
        if models_more:
            parts.append(f"models to download {size_text(models_more)}")
        room = f"; up to {size_text(need_all - HEADROOM_GB * GB)} more by the limits ("
        room = room + ", ".join(parts) + ")" if parts else ""
        details = {
            "free_gb": round(free / GB, 2),
            "audio_mb": round(audio_now / MB, 1),
            "db_mb": round(db_now / MB, 1),
            "text_days": text_days or "keep",
            "audio_max_gb": round(audio_cap / GB, 2) if audio_on else 0,
        }
        head = f"{free / GB:.1f} GB free"
        if free < need_now:
            self.add(
                g,
                "space",
                FAIL,
                f"only {head}{room}",
                "free some space first (Wavescribe needs 1 GB to spare), or download fewer models",
                **details,
            )
        elif free < need_all:
            self.add(
                g,
                "space",
                WARN,
                f"{head}, not enough for the limits{room}",
                "free some "
                "space, or lower the limits under Settings → Storage and privacy (How "
                "long it's kept)",
                **details,
            )
        elif text_more is None:
            self.add(
                g,
                "space",
                WARN,
                f"{head}; text is kept with no age limit (text days "
                '"keep"), so it grows without bound',
                "set how long text is kept under Settings → Storage and privacy",
                **details,
            )
        else:
            self.add(g, "space", OK, head + room, **details)

        bad = [
            p
            for p in (data, data / "logs", data / "audio", data / "wavescribe.db")
            if p.exists() and not os.access(p, os.W_OK)
        ]
        if not data.exists():
            parent_ok = os.access(data.parent, os.W_OK)
            self.add(
                g,
                "data folder",
                OK if parent_ok else FAIL,
                f"{short(data)} will be created at the first start"
                if parent_ok
                else f"{short(data.parent)} isn't writable, so data/ can't be created",
                "" if parent_ok else "run Wavescribe from a folder you own",
            )
        elif bad:
            self.add(
                g,
                "data folder",
                FAIL,
                f"can't write to {', '.join(map(short, bad))}",
                f"they should be yours: ls -ld {short(bad[0])}",
            )
        else:
            self.add(g, "data folder", OK, f"{short(data)} is writable")

    # -- the page's port -----------------------------------------------------------------

    def check_port(self) -> None:
        from wavescribe.web.server import PortInUseError

        g = "page"
        host = "0.0.0.0" if self.serve.lan else self.serve.host
        port = self.serve.port
        if not isinstance(port, int):  # --port auto
            try:
                chosen = self.port_choice(host, port)
            except OSError as e:
                self.add(
                    g,
                    "port",
                    FAIL,
                    f"--port {port}: no free port on {host} ({e})",
                    "give a fixed --port",
                )
            else:
                taken = "" if chosen == port.start else f" ({port.start} is taken)"
                self.add(g, "port", OK, f"--port {port}: serve would take {chosen}{taken}")
            return
        owner = port_holder(port, self.host)
        if owner is not None:
            pid, command = owner.pid, owner.command
            service = self.service_status()
            if owner.wavescribe:
                if service and service.get("pid") in (pid, owner.ppid):
                    self.add(
                        g,
                        "port",
                        OK,
                        f"{port}: the background service serves the page "
                        f"at {owner.url(port)} (pid {pid})",
                    )
                else:
                    self.add(
                        g,
                        "port",
                        WARN,
                        f"{port} is in use by another Wavescribe (pid "
                        f"{pid}), so a second serve on it won't start",
                        "that one is "
                        f"already running: use its page at {owner.url(port)}, stop it, or "
                        "start this one with another --port",
                        pid=pid,
                        command=command,
                    )
            else:
                said = program(command)[:60] or "another program"
                self.add(
                    g,
                    "port",
                    FAIL,
                    f"{port} is in use by {said} (pid {pid}), so serve won't start",
                    "choose another port with --port, or stop that program",
                    pid=pid,
                    command=command,
                )
            return
        try:
            self.port_probe(host, port)
        except PortInUseError as e:
            self.add(g, "port", FAIL, str(e), "choose another port with --port")
        except OSError as e:
            self.add(
                g,
                "port",
                FAIL,
                f"can't use port {port} on {host}: {e}",
                "choose another port with --port",
            )
        else:
            where = " on every network interface (--lan)" if self.serve.lan else ""
            self.add(g, "port", OK, f"{port} is free{where}")

    # -- spoken alerts -------------------------------------------------------------------

    def check_voices(self) -> None:
        g = "voices"
        alerts = self.alert_config
        if alerts is None:
            self.add(g, "voices", SKIP, "alerts are off or don't load")
            return
        if not alerts.voices:
            self.add(
                g,
                "voices",
                SKIP,
                "no spoken alerts set up (Settings → Alerts, Voices for spoken alerts)",
            )
            return
        spoken = {
            a.split(":", 1)[1]
            for acts in alerts.actions.values()
            for a in acts
            if a.startswith("speak:")
        }
        if self.host.platform != "darwin" or not self.host.which("say"):
            self.add(
                g,
                "voices",
                WARN if spoken else SKIP,
                "spoken alerts need macOS's `say`",
                "use notifications or webhooks here instead" if spoken else "",
            )
            return
        listing = mac.voice_list(run=lambda a: self.host.run(a, timeout=15))
        if not listing:
            self.add(g, "voices", WARN, "couldn't list the installed voices (say -v ?)")
            return
        voices = parse_voice_list(listing)
        for lang, voice in sorted(alerts.voices.items()):
            unused = "" if lang in spoken else " (no severity speaks it yet)"
            if voice.voice in voices:
                self.add(g, f"voice {lang}", OK, f"{voice.voice} is installed{unused}")
                continue
            primary = lang.split("-")[0].lower()
            same = sorted(
                {n for n, loc in voices.items() if loc.split("_")[0] == primary and "(" not in n}
            )
            hint = f"; installed for {lang}: {', '.join(same[:5])}" if same else ""
            self.add(
                g,
                f"voice {lang}",
                FAIL if lang in spoken else WARN,
                f"{voice.voice!r} isn't installed, so spoken {lang} alerts would fail"
                f"{unused}{hint}",
                f"download it in {VOICES_WHERE}, or choose an installed "
                "voice under Settings → Alerts",
            )

    # -- running unattended --------------------------------------------------------------

    def service_status(self) -> dict[str, Any] | None:
        """The background service's status, read once; None where there is no launchd."""
        if self._service is False:
            from wavescribe import service

            self._service = None
            if self._services is not None or self.host.platform == "darwin":
                try:
                    services = self._services or service.service_manager(self.home)
                    self._service = services.status()
                except service.ServiceError:
                    self._service = None
        return self._service  # type: ignore[return-value]

    def check_unattended(self) -> None:
        g = "unattended"
        st = self.service_status()
        if st is None:
            self.add(g, "service", SKIP, "the background service needs macOS (launchd)")
        elif not st["installed"] and not st["loaded"]:
            self.add(
                g,
                "service",
                SKIP,
                f"not installed: `{typed('service install')}` runs "
                "serve in the background, restarts it after a crash, keeps the Mac awake",
            )
        elif st["running"]:
            args = " ".join(st["serve_args"] or [])
            runs = st["runs"] or 0
            restarted = f", started {runs} times since it was loaded" if runs > 1 else ""
            self.add(
                g,
                "service",
                OK,
                f"running (pid {st['pid']}){restarted}: serve {args}".rstrip(),
                log=st["log"],
            )
        elif st["loaded"]:
            last = st["last_exit"] or "unknown"
            self.add(
                g,
                "service",
                FAIL,
                f"installed but not running (last exit {last})",
                f"read {short(st['log'])}, fix what it says, then run "
                f"`{typed('service install')}` again",
                log=st["log"],
            )
        else:
            self.add(
                g,
                "service",
                FAIL,
                "installed but not loaded, so it won't start",
                typed("service install"),
            )
        if st and st["workdir"] and Path(st["workdir"]).resolve() != self.workdir.resolve():
            self.add(
                g,
                "service folder",
                WARN,
                f"the service runs in {short(st['workdir'])}, "
                "not in this folder, so these checks are of another setup",
                f"run doctor in {short(st['workdir'])}",
            )
        if st and (st["log_bytes"] or 0) > SERVICE_LOG_WARN_BYTES:
            self.add(
                g,
                "service log",
                WARN,
                f"{short(st['log'])} is {st['log_bytes'] / MB:.0f} MB",
                f"`{typed('service install')}` moves it aside",
            )

        if self.host.platform != "darwin":
            return
        settings = mac.pmset("-g", run=self.host.run) or ""
        laptop = "InternalBattery" in (mac.pmset("-g", "batt", run=self.host.run) or "")
        installed = bool(st and st["installed"])
        if re.search(r"^\s*SleepDisabled\s+1\b", settings, re.M):
            self.add(
                g,
                "sleep",
                OK,
                "switched off (pmset disablesleep): the Mac stays on, even with the lid closed",
            )
        elif laptop and installed:
            self.add(
                g,
                "sleep",
                WARN,
                "a closed lid puts this MacBook to sleep, and "
                "Wavescribe with it; the service only prevents idle sleep",
                "keep the lid open, or, for a Mac that is always on: sudo pmset -a "
                "disablesleep 1 (sudo pmset -a disablesleep 0 undoes it)",
            )
        elif laptop:
            self.add(
                g,
                "sleep",
                OK,
                "the background service keeps the Mac from idle sleep "
                "while it runs (by hand: caffeinate -i); a closed lid still sleeps",
            )
        else:
            self.add(
                g, "sleep", OK, "the background service keeps the Mac from idle sleep while it runs"
            )


# -- output ----------------------------------------------------------------------------------


def verdict(checks: Sequence[Check]) -> dict[str, Any]:
    problems = sum(c.status == FAIL for c in checks)
    warnings = sum(c.status == WARN for c in checks)
    status = FAIL if problems else WARN if warnings else OK
    return {"type": "summary", "status": status, "problems": problems, "warnings": warnings}


_COLOURS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[1;31m", SKIP: "\033[2m"}


def render(checks: Sequence[Check], *, tty: bool = False) -> list[str]:
    lines: list[str] = []
    width = max((len(c.name) for c in checks), default=0) + 2
    group = None
    for c in checks:
        if c.group != group:
            group = c.group
            lines += ["", GROUPS.get(group, group)]
        word = (c.status.upper() if c.status == FAIL else c.status).ljust(4)
        if tty:
            word = f"{_COLOURS[c.status]}{word}\033[0m"
        lines.append(f"  {word}  {c.name.ljust(width)}{c.summary}")
        if c.fix and c.status in (WARN, FAIL):
            lines.append(f"  {'':4}  {'':{width}}→ {c.fix}")
    v = verdict(checks)
    lines.append("")
    if v["problems"]:
        warned = f", and {v['warnings']} warning{'s' * (v['warnings'] != 1)}"
        warned = warned if v["warnings"] else ""
        lines.append(
            f"{v['problems']} problem{'s' * (v['problems'] != 1)} to fix (FAIL)"
            f"{warned}: each has its next step under it."
        )
    elif v["warnings"]:
        lines.append(
            f"Nothing broken; {v['warnings']} warning{'s' * (v['warnings'] != 1)} worth a look."
        )
    else:
        lines.append("All good: nothing to fix.")
    return lines


def options_to_check(args: argparse.Namespace, home: Path | None = None) -> tuple[list[str], bool]:
    """The serve options to check: those given, else the installed service's (when it runs in
    this home), else serve's defaults. Returns (options, whether they are the service's)."""
    from wavescribe import service

    given = service.serve_argv(args.serve_parser, args)
    if given or not platform.IS_MAC:
        return given, False
    workdir, theirs = service.service_manager(home).installed()
    if theirs is None or not workdir or Path(workdir).resolve() != Path.cwd().resolve():
        return given, False
    return theirs, True


def cmd_doctor(args: argparse.Namespace) -> int:
    from wavescribe import __version__, service
    from wavescribe.events import to_json

    options, from_service = options_to_check(args)
    try:
        serve = service.check_serve_args(options)
    except SystemExit:  # an installed service with options serve no longer takes
        print(
            f"wavescribe: the background service's options don't parse: {' '.join(options)}",
            file=sys.stderr,
        )
        options, from_service = [], False
        serve = service.check_serve_args([])
    doctor = Doctor(serve)
    checks = doctor.run()
    if args.receiver:
        doctor.check_setup(args.receiver)
        checks = doctor.checks
    summary = verdict(checks)
    home = current().path  # absolute and resolved, for people and other programs alike
    if args.json:
        for c in checks:
            print(to_json(c.to_dict()))
        print(
            to_json(
                {
                    **summary,
                    "version": __version__,
                    "folder": str(home),
                    "options": options,
                    "from_service": from_service,
                }
            )
        )
    else:
        print(f"Wavescribe {__version__} doctor, home {home}")
        if from_service:
            print(f"Checking the background service's options: serve {' '.join(options)}".rstrip())
        elif options:
            print(f"Checking: serve {' '.join(options)}")
        print("\n".join(render(checks, tty=sys.stdout.isatty())))
    return 1 if summary["problems"] else 0


def add_parser(sub: Any) -> None:
    """``doctor``. It takes serve's options (copied from serve's parser, which must already be
    on ``sub``), to check what ``serve`` with them needs."""
    serve = sub.choices["serve"]
    p = sub.add_parser(
        "doctor",
        parents=[serve],
        conflict_handler="resolve",
        help="check what Wavescribe needs, offline, and say what to fix",
        description="Check tools, Python, models, receivers, disk, configuration, the page's "
        "port, voices and the background service, offline and without opening any receiver "
        "(unless --receiver asks for one). Takes serve's options, to check what `serve` with "
        "them needs; with none, checks the options of the installed background service. Exit "
        "code 1 when something is broken.",
    )
    p.add_argument(
        "--receiver",
        action="append",
        metavar="ID",
        help="also check this receiver's setup (docs/RADIO.md#checking-a-receivers-setup), from "
        "its USB cable to its antenna (repeat it, or `all`). It opens the receiver for about 15 "
        "seconds: the `serve` running in this home does it, pausing that receiver's stations and "
        "starting them again; with none running, doctor opens it itself",
    )
    from wavescribe.cli import add_json_arg  # cli is loaded: it is building its parser

    add_json_arg(p)  # a line per check, then a summary
    p.set_defaults(func=cmd_doctor, serve_parser=serve)
