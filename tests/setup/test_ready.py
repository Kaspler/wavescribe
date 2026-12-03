# SPDX-License-Identifier: Apache-2.0
"""What a program that starts ``wavescribe serve`` relies on: the ready file, written whole once
the page listens and removed whenever serve stops; ``--parent-pid``, which stops serve with exit
code 0 when that process ends; and serve's exit codes.

Each page listens on a port the system hands out (``free_port``), never a fixed one another
program or test run may hold; ``--port auto`` has tests of its own (test_ports.py)."""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import free_port
from tests.support.wait import wait_for
from wavescribe import __version__, platform, ready
from wavescribe.cli import main

# -- the ready file ------------------------------------------------------------------------


def test_the_ready_file_has_its_fields_in_order_and_a_loopback_url() -> None:
    home = Path(".")
    got = ready.fields(host="0.0.0.0", port=8791, started=1_800_000_000.7, home=home, pid=42)
    assert list(got) == ["app", "version", "pid", "host", "port", "url", "home", "started"]
    assert got == {
        "app": "wavescribe",
        "version": __version__,
        "pid": 42,
        "host": "0.0.0.0",
        "port": 8791,
        "url": "http://127.0.0.1:8791/",  # under --lan too: this machine's address
        "home": str(home.resolve()),
        "started": "2027-01-15T08:00:00Z",
    }
    assert ready.fields(host="127.0.0.1", port=8792, started=0, home=home)["pid"] == os.getpid()
    assert ready.fields(host="::1", port=8792, started=0, home=home)["url"] == "http://[::1]:8792/"


def test_the_ready_file_is_written_whole_and_for_its_owner_only(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "data" / "serve.json"
    old = os.umask(0)  # whatever the umask
    try:
        ready.write(path, {"pid": 1, "port": 8790})
    finally:
        os.umask(old)
    assert json.loads(path.read_text()) == {"pid": 1, "port": 8790}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    ready.write(path, {"pid": 2})
    assert json.loads(path.read_text()) == {"pid": 2}

    def interrupted(src: Any, dst: Any) -> None:  # the rename never happens
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", interrupted)
    with pytest.raises(OSError, match="disk full"):
        ready.write(path, {"pid": 3})
    assert json.loads(path.read_text()) == {"pid": 2}  # the old one, whole
    assert sorted(p.name for p in path.parent.iterdir()) == ["serve.json"]  # no temporary left


def test_the_ready_file_is_removed_only_while_it_is_this_process(tmp_path: Path) -> None:
    path = tmp_path / "serve.json"
    ready.write(path, {"pid": os.getpid() + 1})  # another serve's, given the same path since
    ready.remove(path)
    assert path.exists()
    ready.write(path, {"pid": os.getpid()})
    ready.remove(path)
    assert not path.exists()
    ready.remove(path)  # gone already: nothing to do


# -- following a process -------------------------------------------------------------------


def test_alive_is_false_for_a_process_that_ended_even_before_it_is_reaped() -> None:
    assert platform.process_alive(os.getpid())
    child = subprocess.Popen(["sleep", "30"])
    try:
        assert platform.process_alive(child.pid)
    finally:
        child.kill()
    wait_for(lambda: not platform.process_alive(child.pid), 5)  # a zombie: not yet reaped
    child.wait()
    assert not platform.process_alive(child.pid)


@pytest.mark.parametrize("kqueue", [True, False], ids=["kqueue", "polling"])
def test_the_parent_watch_calls_back_once_its_process_ends(kqueue: bool, monkeypatch) -> None:
    if kqueue and not platform.has_kqueue():
        pytest.skip("no kqueue here")
    if not kqueue:
        monkeypatch.setattr(platform, "has_kqueue", lambda: False)
    ended = threading.Event()
    child = subprocess.Popen(["sleep", "30"])
    try:
        ready.watch_parent(child.pid, ended.set, poll_s=0.1)
        assert not ended.wait(0.3)
        t0 = time.monotonic()
        child.kill()
        if not kqueue:  # serve's parent isn't serve's child: its own parent reaps it
            child.wait()
        assert ended.wait(2) and time.monotonic() - t0 < 2
    finally:
        child.kill()
        child.wait()
    again = threading.Event()
    ready.watch_parent(child.pid, again.set, poll_s=0.1)  # ended already: at once
    assert again.wait(1)


# -- serve ---------------------------------------------------------------------------------


def serve_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k != "WAVESCRIBE_HOME"}


def start_serve(
    tmp_path: Path, *extra: str, port: int | None = None
) -> tuple[subprocess.Popen, Path]:
    port = port or free_port()
    log = (tmp_path / "serve.log").open("w")
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(tmp_path / "h"),
            "--port",
            str(port),
            "--no-store",
            "--no-alerts",
            *extra,
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )
    return p, tmp_path / "serve.log"


def ready_file(path: Path, p: subprocess.Popen, log: Path, timeout: float = 60) -> dict[str, Any]:
    """The ready file serve writes once it listens, read; the test fails with serve's log if
    serve ends first or the file isn't there in time."""
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert p.poll() is None, log.read_text()
        assert time.monotonic() < deadline, log.read_text()
        time.sleep(0.05)
    return json.loads(path.read_text())


@pytest.mark.parametrize(("sig", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_serve_writes_the_ready_file_once_it_listens_and_removes_it_when_it_stops(
    tmp_path: Path, sig: int, code: int
) -> None:
    path = tmp_path / "ready.json"
    p, log = start_serve(tmp_path, "--ready-file", str(path))
    try:
        got = ready_file(path, p, log)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert got["pid"] == p.pid and got["app"] == "wavescribe" and got["host"] == "127.0.0.1"
        port = got["port"]
        assert got["url"] == f"http://127.0.0.1:{port}/" and " ".join(p.args).endswith(
            f"--port {port} --no-store --no-alerts --ready-file {path}"
        )
        assert got["home"] == str((tmp_path / "h").resolve())
        import urllib.error
        import urllib.request

        # It listens once the file is there; healthy (200, not 503) once its run has started,
        # a moment later.
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(got["url"] + "healthz", timeout=5) as r:
                    assert json.loads(r.read())["version"] == __version__
                break
            except urllib.error.HTTPError as e:
                assert e.code == 503 and time.monotonic() < deadline, log.read_text()
                time.sleep(0.1)
    finally:
        p.send_signal(sig)
        assert p.wait(30) == code, log.read_text()
    assert not path.exists()


def test_a_new_home_reaches_ready_with_no_stations(tmp_path: Path) -> None:
    """What the Mac app starts the first time: an empty home, --port auto, a ready file, and
    the store and alerts as serve has them by default. With no stations file there are no
    stations (never the example's), and serve is ready all the same: the page, /api/hello and
    the status event say so."""
    import urllib.request

    from wavescribe.web.ports import AutoPort

    first = free_port()

    h, path = tmp_path / "h", tmp_path / "ready.json"
    log = (tmp_path / "serve.log").open("w")
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(h),
            "--port",
            f"auto:{first}",
            "--ready-file",
            str(path),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )
    try:
        got = ready_file(path, p, tmp_path / "serve.log")
        assert got["home"] == str(h.resolve()) and got["port"] in AutoPort(first).candidates()

        def read(route: str) -> Any:
            ask = urllib.request.Request(got["url"] + route, headers={"X-Wavescribe": "1"})
            with urllib.request.urlopen(ask, timeout=5) as r:
                return json.loads(r.read())

        deadline = time.monotonic() + 30
        while not (hello := read("api/hello"))["ready"]:
            assert time.monotonic() < deadline, hello
            time.sleep(0.1)
        assert hello["state"] == "listening" and hello["listening"] == 0
        assert hello["stations"] == 0  # a new home: the app can tell it from one stopped
        assert hello["problem"] is None and hello["paused"] is False
        state = read("api/state")
        assert state["stations"] == [] and state["manage"] is True and state["status"]["ready"]
        with urllib.request.urlopen(got["url"] + "api/events", timeout=10) as events:
            name = None
            while name != "status":
                line = events.readline().decode()
                assert line, "the events stream ended"
                if line.startswith("event:"):
                    name = line.split(":", 1)[1].strip()
            status = json.loads(events.readline().decode().removeprefix("data:"))
        assert status["ready"] is True and status["stations"] == {}
        assert not (h / "config" / "stations.toml").exists()  # nothing written in its place
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 143, (tmp_path / "serve.log").read_text()
    assert not path.exists()


def test_serve_writes_the_ready_file_in_the_home_by_default(tmp_path: Path) -> None:
    path = tmp_path / "h" / "data" / "serve.json"
    p, log = start_serve(tmp_path)
    try:
        assert ready_file(path, p, log)["pid"] == p.pid
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 143
    assert not path.exists()


def test_serve_stops_with_code_0_within_2_s_once_its_parent_ends(tmp_path: Path) -> None:
    parent = subprocess.Popen(["sleep", "300"])
    path = tmp_path / "ready.json"
    p, log = start_serve(tmp_path, "--ready-file", str(path), "--parent-pid", str(parent.pid))
    try:
        ready_file(path, p, log)
        t0 = time.monotonic()
        parent.kill()
        assert p.wait(10) == 0, log.read_text()
        assert time.monotonic() - t0 < 2
    finally:
        parent.kill()
        parent.wait()
        if p.poll() is None:
            p.kill()
    assert not path.exists()


@pytest.mark.parametrize("stop", ["parent", "sigterm"])
def test_serve_stops_cleanly_when_nobody_reads_its_output_any_more(
    tmp_path: Path, stop: str
) -> None:
    """The program that started serve read its output through pipes; once it is gone they are
    broken, and a write to them fails. Serve still stops as it should, with nothing lost."""
    parent = subprocess.Popen(["sleep", "300"])
    path = tmp_path / "ready.json"
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(tmp_path / "h"),
            "--port",
            str(free_port()),
            "--no-store",
            "--no-alerts",
            "-v",
            "--ready-file",
            str(path),
            "--parent-pid",
            str(parent.pid),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=serve_env(),
    )
    try:
        deadline = time.monotonic() + 60
        while not path.exists():
            assert p.poll() is None and time.monotonic() < deadline, p.stderr.read().decode()
            time.sleep(0.05)
        p.stdout.close()  # the pipes' reading ends go with the program that held them
        p.stderr.close()
        t0 = time.monotonic()
        if stop == "parent":
            parent.kill()
        else:
            p.send_signal(signal.SIGTERM)
        assert p.wait(10) == (0 if stop == "parent" else 143)
        assert time.monotonic() - t0 < 2
    finally:
        parent.kill()
        parent.wait()
        if p.poll() is None:
            p.kill()
            p.wait()
    assert not path.exists()
    logged = (tmp_path / "h" / "data" / "logs" / "wavescribe.jsonl").read_text()
    assert "Traceback" not in logged and "BrokenPipeError" not in logged


def test_serve_whose_parent_has_ended_exits_0_before_loading_anything(
    tmp_path: Path, capsys
) -> None:
    gone = subprocess.Popen(["true"])
    gone.wait()
    h = tmp_path / "h"
    argv = ["serve", "--home", str(h), "--port", str(free_port()), "--parent-pid", str(gone.pid)]
    assert main(argv) == 0
    assert f"process {gone.pid} (--parent-pid) has ended; not starting" in capsys.readouterr().err
    assert not h.exists()


@pytest.mark.parametrize(
    ("file", "text", "extra", "said"),
    [
        # (A stations file or ui.toml that can't be read doesn't stop it: test_damaged_files.)
        ("alerts.toml", "[[rule]]\nid = 3\n", [], "alerts.toml"),
        (None, None, ["nope"], "unknown station 'nope'"),
        (None, None, ["--config", "missing.toml"], "missing.toml: not found"),  # asked for
    ],
)
def test_serve_exits_2_when_a_file_or_a_station_named_cant_be_used(
    tmp_path: Path, monkeypatch, capsys, file, text, extra, said
) -> None:
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    h = tmp_path / "h"
    (h / "config").mkdir(parents=True)
    if file:
        (h / "config" / file).write_text(text, encoding="utf-8")
    argv = ["serve", "--home", str(h), "--port", str(free_port()), "--no-store", *extra]
    assert main(argv) == 2
    err = capsys.readouterr().err
    assert err.startswith("wavescribe: ") and said in err
    assert not (h / "data" / "serve.json").exists()


def test_serve_exits_1_when_it_cant_write_its_ready_file(tmp_path: Path) -> None:
    folder = tmp_path / "ready.json"
    folder.mkdir()  # a folder where the file would go
    p, log = start_serve(tmp_path, "--ready-file", str(folder))
    assert p.wait(60) == 1
    assert f"wavescribe: can't write the ready file {folder}" in log.read_text()


def test_a_missing_receiver_tool_is_installed_or_in_the_app_reinstalled(monkeypatch) -> None:
    from wavescribe.ready import tool_missing

    monkeypatch.delenv("WAVESCRIBE_APP", raising=False)
    assert tool_missing("rtl_power") == "rtl_power isn't installed (brew install librtlsdr)"
    monkeypatch.setenv("WAVESCRIBE_APP", "1")  # the app carries its own: no brew there
    said = tool_missing("rtl_sdr")
    assert said.startswith("rtl_sdr couldn't be found among the app's own receiver tools")
    assert "reinstall Wavescribe" in said and "brew" not in said


def test_a_missing_ffmpeg_on_a_station_names_no_brew_command_in_the_app(monkeypatch) -> None:
    from wavescribe.sources.stream import StreamSource

    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("WAVESCRIBE_APP", raising=False)
    with pytest.raises(RuntimeError, match=r"ffmpeg isn't installed \(brew install ffmpeg\)"):
        next(iter(StreamSource("s", "http://example.test/a")))
    monkeypatch.setenv("WAVESCRIBE_APP", "1")
    with pytest.raises(RuntimeError) as said:
        next(iter(StreamSource("s", "http://example.test/a")))
    assert "the app's own tools: reinstall Wavescribe" in str(said.value)
    assert "brew" not in str(said.value)
