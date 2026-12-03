# SPDX-License-Identifier: Apache-2.0
"""``wavescribe service``: run ``wavescribe serve`` in the background, the system's own way.

A ``ServiceManager`` installs it, removes it and says how it is. The one there is so far is
launchd's (``LaunchdService``), and what follows describes it: a launchd LaunchAgent.

A per-user agent (``~/Library/LaunchAgents/<LABEL>.plist``) that starts at login and when it is
installed, and restarts after a crash. What it runs:

    /usr/bin/caffeinate -i <this environment's python> -m wavescribe serve <the serve options>

- **The project's own environment.** The Python that ran ``service install`` (``sys.executable``,
  e.g. ``.venv/bin/python``) runs ``-m wavescribe`` directly, so a restart needs neither uv nor
  the network.
- **It runs in the home** it was installed with (``wavescribe/home.py``), where ``config/`` and
  ``data/`` are: the plist's ``WorkingDirectory``, also named by ``WAVESCRIBE_HOME`` in its
  environment, so the service uses that home whatever launchd's own environment holds.
- **Kept awake.** ``caffeinate -i`` holds an idle-sleep assertion while serve runs. It passes
  SIGTERM on to serve and exits with serve's exit code, so launchd stops it cleanly and sees a
  crash as one. It doesn't stop clamshell sleep: a MacBook with its lid closed still sleeps
  (docs/MEASUREMENTS.md, the 34 h soak), unless ``sudo pmset -a disablesleep 1``.
- **Restarts.** ``KeepAlive`` with ``SuccessfulExit = false``: any exit but 0 starts it again,
  no sooner than ``ThrottleInterval`` after the previous start, so a broken config costs one
  short start every 30 s rather than a busy loop. ``ProcessType = Interactive``: launchd's
  default puts light CPU and I/O limits on agents, and live transcription must keep up.
- **Logs.** launchd sends serve's stdout and stderr (start-up lines, warnings, tracebacks) to
  ``data/logs/service.log``; the full structured log is ``data/logs/wavescribe.jsonl``, rotated
  by serve itself. launchd doesn't rotate service.log: each install moves a big one aside, and
  serve does while it runs (``watch_log``), so it stays bounded without losing a line.

Every ``launchctl`` call goes through the ``Launchd`` interface (platform/mac.py runs the real
one), so the tests use a fake and a temporary home directory and never load a real agent.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import plistlib
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from wavescribe import platform
from wavescribe.files import write_atomic
from wavescribe.home import ENV as HOME_ENV
from wavescribe.home import LOG_DIR
from wavescribe.invocation import typed
from wavescribe.platform import mac
from wavescribe.units import MB

LABEL = "io.github.kaspler.wavescribe"
LOG_NAME = "service.log"
LOG_ROTATE_BYTES = 10 * MB  # moved aside to service.log.1, at install and while it runs
LOG_CHECK_S = 60.0  # how often a running serve looks at service.log's size
THROTTLE_S = 30
EXIT_TIMEOUT_S = 30  # serve closes its workers, receivers and the store on SIGTERM
# Copied into the agent's environment when set at install, so it finds the same models, keeps
# what a download through Xet keeps in the same folder, and reads the same locale (the band
# plan's default region comes from it).
KEPT_ENV = (
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "HF_HOME",
    "HF_HUB_CACHE",
    "HF_XET_CACHE",
    "WAVESCRIBE_MODELS_DIR",
)
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
BREW_PATH = ("/opt/homebrew/bin", "/usr/local/bin")


class ServiceError(RuntimeError):
    """The service can't be installed, removed or read."""


class Launchd(Protocol):
    """The few launchctl operations the service needs (macOS only)."""

    def print_service(self, label: str) -> str | None:
        """``launchctl print`` of the loaded job, or None when it isn't loaded."""
        ...

    def enable(self, label: str) -> None: ...

    def bootstrap(self, plist: Path) -> None: ...

    def bootout(self, label: str) -> None: ...


def default_launchd() -> Launchd:
    if not platform.IS_MAC:
        raise ServiceError("the background service uses launchd, which is macOS only")
    return mac.Launchctl(error=ServiceError)


def plist_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


# -- the job ---------------------------------------------------------------------------------


def agent_path(which: Callable[[str], str | None] = shutil.which) -> str:
    """PATH for the agent: launchd's default lacks Homebrew, where ffmpeg and the rtl tools
    live. The folders they were found in come first, then Homebrew's and the system's."""
    dirs: list[str] = []
    for tool in ("ffmpeg", "rtl_sdr"):
        found = which(tool)
        if found:
            dirs.append(str(Path(found).parent))
    dirs += [d for d in BREW_PATH if Path(d).is_dir()]
    dirs += SYSTEM_PATH
    return ":".join(dict.fromkeys(dirs))


@dataclass(frozen=True)
class Job:
    """What the agent runs, and where."""

    workdir: Path
    python: str
    serve_args: tuple[str, ...]
    env: dict[str, str]
    keep_awake: bool = True

    @property
    def log_path(self) -> Path:
        return self.workdir / LOG_DIR / LOG_NAME

    @property
    def command(self) -> list[str]:
        command = [self.python, "-m", "wavescribe", "serve", *self.serve_args]
        return mac.kept_awake(command) if self.keep_awake else command


def build_plist(job: Job, label: str = LABEL) -> dict[str, Any]:
    log = str(job.log_path)
    return {
        "Label": label,
        "ProgramArguments": job.command,
        "WorkingDirectory": str(job.workdir),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", **job.env, HOME_ENV: str(job.workdir)},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": THROTTLE_S,
        "ExitTimeOut": EXIT_TIMEOUT_S,
        "ProcessType": "Interactive",
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def job_env(
    environ: dict[str, str] | None = None, which: Callable[[str], str | None] = shutil.which
) -> dict[str, str]:
    environ = dict(os.environ) if environ is None else environ
    env = {"PATH": agent_path(which)}
    env.update({k: environ[k] for k in KEPT_ENV if environ.get(k)})
    return env


def _write_plist(path: Path, data: dict[str, Any]) -> None:
    write_atomic(path, plistlib.dumps(data), mode=0o644)  # launchd refuses one others can write


def _rotate_log(log: Path) -> None:
    try:
        if log.stat().st_size > LOG_ROTATE_BYTES:
            log.replace(log.with_name(log.name + ".1"))
    except FileNotFoundError:
        pass


def _writes_to(fd: int, st: os.stat_result) -> bool:
    try:
        own = os.fstat(fd)
    except OSError:
        return False
    return (own.st_dev, own.st_ino) == (st.st_dev, st.st_ino)


def rotate_open_log(log: Path, fds: Sequence[int] = (1, 2), limit: int | None = None) -> bool:
    """Move ``log`` aside to ``<log>.1`` once it is over ``limit`` bytes (LOG_ROTATE_BYTES),
    when it is the file this process's ``fds`` write to, as service.log is serve's stdout and
    stderr under launchd: the file is renamed and a new one is put in place of it under those
    descriptors (``dup2``), so every line lands in one file or the other, the last ones before
    a crash included. Returns whether it was moved."""
    from wavescribe.log import FD_LOCK

    limit = LOG_ROTATE_BYTES if limit is None else limit
    try:
        st = log.stat()
    except FileNotFoundError:
        return False
    ours = [fd for fd in fds if _writes_to(fd, st)]
    if not ours or st.st_size <= limit:
        return False
    with FD_LOCK:  # not while native_stderr holds descriptor 2 elsewhere (log.py)
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                stream.flush()
        log.replace(log.with_name(log.name + ".1"))
        new = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            note = f"{stamp} {log.name} passed {st.st_size // MB} MB; earlier lines are in "
            os.write(new, f"{note}{log.name}.1\n".encode())
            for fd in ours:
                os.dup2(new, fd)
        finally:
            os.close(new)
    return True


def watch_log(log: Path, interval_s: float = LOG_CHECK_S) -> threading.Thread | None:
    """Keep service.log bounded while serve runs as the service: every ``interval_s`` it is
    moved aside once over LOG_ROTATE_BYTES (``rotate_open_log``). Nothing is started when
    stderr isn't that file (serve run by hand, or by another program)."""
    try:
        if not _writes_to(2, log.stat()):
            return None
    except OSError:
        return None

    def run() -> None:
        import logging

        from wavescribe.log import event

        said = False
        while True:
            time.sleep(interval_s)
            try:
                size = log.stat().st_size
                if rotate_open_log(log):
                    event(logging.getLogger(__name__), "service_log_rotated", bytes=size)
            except OSError as e:
                if not said:  # once: the next look may work, and the log mustn't fill with it
                    logging.getLogger(__name__).warning("service.log can't be rotated: %s", e)
                    said = True

    thread = threading.Thread(target=run, daemon=True, name="service-log")
    thread.start()
    return thread


def _wait(check: Callable[[], bool], timeout: float, sleep: Callable[[float], None]) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(0.2)


def install(
    job: Job,
    launchd: Launchd,
    home: Path | None = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Write the agent's plist and (re)load it; a loaded one is stopped first. Returns status."""
    path = plist_path(home)
    if launchd.print_service(LABEL) is not None:
        launchd.bootout(LABEL)
        if not _wait(lambda: launchd.print_service(LABEL) is None, 40, sleep):
            raise ServiceError("the running service didn't stop within 40 s; try again")
    job.log_path.parent.mkdir(parents=True, exist_ok=True)
    _rotate_log(job.log_path)
    _write_plist(path, build_plist(job))
    launchd.enable(LABEL)
    try:
        launchd.bootstrap(path)
    except ServiceError:
        # launchd sometimes still holds the job it just booted out ("Input/output error").
        sleep(1.0)
        launchd.bootstrap(path)
    _wait(lambda: status(launchd, home)["pid"] is not None, 3, sleep)
    return status(launchd, home)


def uninstall(launchd: Launchd, home: Path | None = None) -> dict[str, bool]:
    """Stop the agent and remove its plist. The logs stay."""
    path = plist_path(home)
    loaded = launchd.print_service(LABEL) is not None
    if loaded:
        launchd.bootout(LABEL)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return {"was_loaded": loaded, "removed": existed}


# -- status ----------------------------------------------------------------------------------


def parse_print(text: str) -> dict[str, Any]:
    """The job's own fields from ``launchctl print``: state, pid, runs and the last exit.

    Only lines indented by exactly one tab belong to the job; nested blocks (endpoints,
    resource coalitions) have their own ``state`` lines.
    """
    fields = dict(re.findall(r"^\t([a-z][a-z ]*?) = (.*)$", text, re.M))
    pid = fields.get("pid", "")
    runs = fields.get("runs", "")
    last = fields.get("last exit code")
    return {
        "state": fields.get("state"),
        "pid": int(pid) if pid.isdigit() else None,
        "runs": int(runs) if runs.isdigit() else None,
        "last_exit": None if last in (None, "(never exited)") else last,
        "last_signal": fields.get("last terminating signal"),
    }


def read_plist(home: Path | None = None) -> dict[str, Any] | None:
    try:
        with plist_path(home).open("rb") as f:
            data = plistlib.load(f)
    except (FileNotFoundError, plistlib.InvalidFileException, ValueError):
        return None
    return data if isinstance(data, dict) else None


def serve_args_of(plist: dict[str, Any] | None) -> list[str] | None:
    """The serve options an installed agent runs with (what follows ``serve``)."""
    args = (plist or {}).get("ProgramArguments") or []
    for i in range(len(args) - 1):
        if args[i] == "wavescribe" and args[i + 1] == "serve":
            return [str(a) for a in args[i + 2 :]]
    return None


def status(launchd: Launchd, home: Path | None = None) -> dict[str, Any]:
    path = plist_path(home)
    plist = read_plist(home)
    printed = launchd.print_service(LABEL)
    job = parse_print(printed) if printed else {}
    workdir = (plist or {}).get("WorkingDirectory")
    log = (plist or {}).get("StandardErrorPath")
    log_bytes = None
    if log:
        with contextlib.suppress(OSError):
            log_bytes = Path(log).stat().st_size
    return {
        "label": LABEL,
        "plist": str(path),
        "installed": path.exists(),
        "loaded": printed is not None,
        "running": job.get("pid") is not None,
        "pid": job.get("pid"),
        "state": job.get("state"),
        "runs": job.get("runs"),
        "last_exit": job.get("last_exit"),
        "last_signal": job.get("last_signal"),
        "workdir": workdir,
        "serve_args": serve_args_of(plist),
        "keep_awake": bool(plist)
        and (plist.get("ProgramArguments") or [None])[0] == mac.CAFFEINATE,
        "log": log,
        "log_bytes": log_bytes,
        "full_log": str(Path(workdir) / LOG_DIR / "wavescribe.jsonl") if workdir else None,
    }


# -- serve's options -------------------------------------------------------------------------


class ServiceManager(Protocol):
    """Runs serve in the background the system's own way: started at login and again after a
    crash, in the home it was installed with. Each raises ServiceError for what the system
    refuses, or where it has no such service."""

    def definition(self, job: Job) -> tuple[Path, bytes]:
        """Where install writes the service's definition, and what it writes there."""
        ...

    def loaded(self) -> bool:
        """Whether the system has the service loaded (it then holds its own port)."""
        ...

    def install(self, job: Job) -> dict[str, Any]:
        """Writes the definition and (re)loads it, stopping a loaded one first: its ``status``."""
        ...

    def uninstall(self) -> dict[str, bool]:
        """Stops it and removes its definition, the logs staying: ``was_loaded``, ``removed``."""
        ...

    def status(self) -> dict[str, Any]:
        """How it is: whether it is installed, runs and in which home, its pid, log and options."""
        ...

    def installed(self) -> tuple[str | None, list[str] | None]:
        """The installed service's home and serve options; None for what isn't there."""
        ...


class LaunchdService:
    """The service as a launchd LaunchAgent (this module's description), in the home directory
    ``home`` (the user's unless said), through ``launchd`` (launchctl, on macOS alone, unless
    said: asked for only when it is needed)."""

    def __init__(
        self,
        launchd: Launchd | None = None,
        home: Path | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._launchd, self.home, self._sleep = launchd, home, sleep

    def _ctl(self) -> Launchd:
        return self._launchd or default_launchd()

    def definition(self, job: Job) -> tuple[Path, bytes]:
        return plist_path(self.home), plistlib.dumps(build_plist(job))

    def loaded(self) -> bool:
        return self._ctl().print_service(LABEL) is not None

    def install(self, job: Job) -> dict[str, Any]:
        return install(job, self._ctl(), self.home, sleep=self._sleep)

    def uninstall(self) -> dict[str, bool]:
        return uninstall(self._ctl(), self.home)

    def status(self) -> dict[str, Any]:
        return status(self._ctl(), self.home)

    def installed(self) -> tuple[str | None, list[str] | None]:
        plist = read_plist(self.home)
        return (plist or {}).get("WorkingDirectory"), serve_args_of(plist)


def service_manager(home: Path | None = None) -> ServiceManager:
    """This system's service manager: launchd's, the one there is so far (refusing elsewhere
    when it is asked to do something)."""
    return LaunchdService(home=home)


def serve_argv(serve: argparse.ArgumentParser, ns: argparse.Namespace) -> list[str]:
    """``serve``'s options in ``ns`` back as a command line: only those that differ from their
    defaults, in their long form, positionals last."""
    out: list[str] = []
    positionals: list[str] = []
    for action in serve._actions:
        if isinstance(action, argparse._HelpAction) or action.dest in (argparse.SUPPRESS, "home"):
            continue  # the home goes in the plist by itself (build_plist)
        value = getattr(ns, action.dest, action.default)
        if not action.option_strings:
            positionals += [str(v) for v in value or []]
            continue
        if value == action.default:
            continue
        flag = max(action.option_strings, key=len)
        if action.nargs == 0:  # store_true and store_false
            out.append(flag)
        elif action.nargs is None or action.nargs == "?":
            out += [flag, str(value)]
        else:
            out += [flag, *(str(v) for v in value)]
    return out + positionals


def check_serve_args(args: Sequence[str]) -> argparse.Namespace:
    """Parse a serve command line with serve's own parser: mistakes show at install, not in a
    restart loop."""
    from wavescribe.cli import build_parser

    return build_parser().parse_args(["serve", *args])


def preflight(
    ns: argparse.Namespace, workdir: Path, port_probe: Callable[[str, int], None] | None
) -> None:
    """What would stop serve straight away, checked before anything is installed."""
    from wavescribe import home
    from wavescribe.alerts import (
        DEFAULT_KEYWORDS_DIR,
        merge_page,
        parse_alerts,
        read_alerts,
        resolve_alerts_path,
    )
    from wavescribe.config import ConfigError, read_stations
    from wavescribe.settings import Settings, effective_config

    named = home.current().named  # by --home or WAVESCRIBE_HOME: a new home is a home too
    if (
        not named
        and not (workdir / "config").is_dir()
        and not (workdir / "pyproject.toml").is_file()
    ):
        raise ServiceError(
            f"{workdir} isn't a Wavescribe folder (no config/): run "
            f"`{typed('service install')}` in the folder you run it in, or give "
            "that folder with --home"
        )
    if ns.parent_pid is not None:
        raise ServiceError(
            "--parent-pid doesn't apply to a background service: it runs until "
            f"`{typed('service uninstall')}`"
        )
    if not isinstance(ns.port, int):
        raise ServiceError(
            f"--port {ns.port} doesn't apply to a background service: give it a "
            "fixed --port, so its page keeps one address"
        )
    if ns.open:
        raise ServiceError(
            "--open doesn't apply to a background service: open the page "
            f"yourself at http://localhost:{ns.port}"
        )
    try:
        base = read_stations(ns.config)  # none in a new home: the page adds them
        settings = Settings(ns.settings)
        config, _ = effective_config(base, settings.data)  # with the page's stations
        for sid in ns.stations:
            config.get(sid)
        path = None if ns.no_alerts else resolve_alerts_path(ns.alerts)
        if path is not None:
            raw, rules, disabled = merge_page(read_alerts(path), settings.get("alerts") or {})
            parse_alerts(raw, path, DEFAULT_KEYWORDS_DIR, rules, disabled)
    except (ConfigError, ValueError) as e:
        raise ServiceError(f"serve would stop at start: {e}") from e
    if port_probe is not None:
        holder = home.running()  # a serve on this home would stop the service at every start
        if holder is not None:
            raise ServiceError(home.in_use(holder, installing=True))
        from wavescribe.doctor import port_taken
        from wavescribe.web.server import PortInUseError

        host = "0.0.0.0" if ns.lan else ns.host
        try:
            port_probe(host, ns.port)
        except PortInUseError as e:
            raise ServiceError(port_taken(ns.port, host, installing=True)) from e


# -- the command -----------------------------------------------------------------------------


def _short(path: str | Path | None, home: Path | None = None) -> str:
    if path is None:
        return "-"
    text, h = str(path), str(home or Path.home())
    return "~" + text[len(h) :] if text.startswith(h + "/") else text


def describe(st: dict[str, Any], home: Path | None = None) -> list[str]:
    """``service status`` for people."""
    lines = [f"Wavescribe service ({st['label']})"]
    if not st["installed"] and not st["loaded"]:
        return [
            *lines,
            f"  not installed: `{typed('service install')}` runs `serve` in the "
            "background, starts it at login and restarts it after a crash",
        ]
    lines.append(
        f"  plist:     {_short(st['plist'], home)}"
        + ("" if st["installed"] else " (missing, but the job is still loaded)")
    )
    if not st["loaded"]:
        lines.append(f"  loaded:    no (run `{typed('service install')}` to load it again)")
    elif st["running"]:
        runs = f", started {st['runs']} times since it was loaded" if (st["runs"] or 0) > 1 else ""
        lines.append(f"  loaded:    yes, running (pid {st['pid']}){runs}")
    else:
        again = (
            (
                f"it exited cleanly, so launchd leaves it stopped; `{typed('service install')}` "
                "starts it again"
            )
            if st["last_exit"] == "0"
            else ("launchd tries again within 30 s; the log says why it stopped")
        )
        lines.append(f"  loaded:    yes, NOT running: {again}")
    if st["last_exit"] or st["last_signal"]:
        exit_ = st["last_exit"] or "-"
        sig = f", signal {st['last_signal']}" if st["last_signal"] else ""
        lines.append(f"  last exit: {exit_}{sig}")
    if st["serve_args"] is not None:
        lines.append(f"  runs:      serve {' '.join(st['serve_args'])}".rstrip())
        lines.append(f"  home:      {_short(st['workdir'], home)}")
        if st["keep_awake"]:
            lines.append(
                "  awake:     caffeinate -i keeps the Mac from idle sleep while it "
                "runs (a closed lid still sleeps a MacBook)"
            )
    if st["log"]:
        size = f" ({st['log_bytes'] / MB:.1f} MB)" if st["log_bytes"] else ""
        lines.append(f"  logs:      {_short(st['log'], home)}{size}: start-up, warnings, crashes")
        lines.append(f"             {_short(st['full_log'], home)}: everything (JSON lines)")
    return lines


def port_probe(host: str, port: int) -> None:
    """Serve's own check that no other program holds the port (raises PortInUseError)."""
    from wavescribe.web.server import check_port

    check_port(host, port)


def cmd_install(args: argparse.Namespace) -> int:
    from wavescribe import home

    workdir = home.current().path
    serve_args = serve_argv(args.serve_parser, args)
    try:
        ns = check_serve_args(serve_args)
    except SystemExit:  # argparse has printed what's wrong
        return 2
    job = Job(
        workdir=workdir,
        python=sys.executable,
        serve_args=tuple(serve_args),
        env=job_env(),
        keep_awake=mac.can_keep_awake(),
    )
    try:
        manager = service_manager()
        if args.dry_run:
            preflight(ns, workdir, None)
            where, text = manager.definition(job)
            print(f"# would write {where} and load it", file=sys.stderr)
            sys.stdout.write(text.decode())
            return 0
        # The installed service holds its own port; any other holder would make the new one
        # fail at every start.
        preflight(ns, workdir, None if manager.loaded() else port_probe)
        st = manager.install(job)
    except ServiceError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    print(
        f"Installed and {'started' if st['running'] else 'loaded'} the Wavescribe service. "
        "It starts again at login and after a crash."
    )
    for line in describe(st)[1:]:
        print(line)
    if not st["running"]:
        print(f"It isn't running yet: see {_short(st['log'])}", file=sys.stderr)
    where = "localhost" if not ns.lan else "<this Mac's name>.local"
    print(
        f"The page: http://{where}:{ns.port}. `{typed('service status')}` shows how it's "
        f"doing; `{typed('doctor')}` checks what it needs."
    )
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    try:
        done = service_manager().uninstall()
    except ServiceError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    if not done["was_loaded"] and not done["removed"]:
        print("The Wavescribe service isn't installed: nothing to do.")
        return 0
    what = "Stopped and removed" if done["was_loaded"] else "Removed"
    print(f"{what} the Wavescribe service. Its logs stay in data/logs/.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    try:
        st = service_manager().status()
    except ServiceError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    if args.json:
        from wavescribe.events import to_json

        print(to_json(st))
    else:
        print("\n".join(describe(st)))
    return 0 if st["running"] else 3  # like an init script's status: 3 is "not running"


def add_parser(sub: Any) -> None:
    """``service install|uninstall|status``. ``install`` takes every ``serve`` option, copied
    from serve's parser, which must already be on ``sub``."""
    serve = sub.choices["serve"]
    service = sub.add_parser("service", help="run `serve` in the background (macOS launchd)")
    ssub = service.add_subparsers(dest="service_command", metavar="ACTION", required=True)
    p = ssub.add_parser(
        "install",
        parents=[serve],
        conflict_handler="resolve",
        help="start `serve` now and at every login, restarted after a crash; takes serve's "
        "options (run it from the Wavescribe folder, or give its home with --home)",
        description="Install a launchd LaunchAgent that runs `wavescribe serve` with these "
        "options in this home, keeps the Mac from idle sleep while it runs, restarts it "
        "after a crash and starts it at login. Run it again to change the options.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="print the LaunchAgent's file without installing it",
    )
    p.set_defaults(func=cmd_install, serve_parser=serve)
    p = ssub.add_parser("uninstall", help="stop the background service and remove it")
    p.set_defaults(func=cmd_uninstall)
    from wavescribe.cli import add_json_arg  # cli is loaded: it is building its parser

    p = ssub.add_parser("status", help="installed? running? its pid, last exit and logs")
    add_json_arg(p)
    p.set_defaults(func=cmd_status)
