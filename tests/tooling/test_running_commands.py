# SPDX-License-Identifier: Apache-2.0
"""The commands that drive the serve running in this home from the Terminal: ``pause``,
``resume``, ``stop``, ``stations list``, ``stations add``, ``alerts rules``, ``alerts mute``
and ``unmute``, and ``models recheck``. Each runs with ``main`` in this process;
the serve it talks to is a real one in a process of its own, or the app of tests/support/app.py
whose home's lock names its page."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.helpers import free_port
from tests.pipeline.test_pause import STATIONS, EndlessSource
from tests.setup.test_ready import ready_file, start_serve
from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from tests.web.test_agent import PAUSE_KEYS, TOOL_STATION_KEYS, Lines, wavescribe
from wavescribe import home
from wavescribe.agent import DEFAULT_URL, home_cli
from wavescribe.agent.home_cli import example_lists, list_entries, own_url
from wavescribe.cli import main


def run(capsys, h: Path, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(h), *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def lines(out: str) -> list[dict]:
    return [json.loads(line) for line in out.splitlines()]


# -- against a real serve ---------------------------------------------------------------------


def test_a_real_serve_is_found_in_its_home_and_driven_from_the_terminal(
    tmp_path: Path, capsys
) -> None:
    h = tmp_path / "h"
    world = list_entries(example_lists()["world"])
    p, log = start_serve(tmp_path)
    try:
        ready_file(h / "data" / "serve.json", p, log)
        code, out, err = run(capsys, h, "stations")
        assert (code, out) == (0, "") and err.startswith("No stations yet: add one with ")
        assert run(capsys, h, "stations", "list") == (0, out, err)

        # A new home has no language to read in: a list asks for one rather than pick it.
        code, out, err = run(capsys, h, "stations", "add", "--list", "world")
        assert (code, out) == (2, "") and "--translate none" in err
        assert err.startswith("wavescribe: no language to read them in has been chosen ")
        code, out, _ = run(capsys, h, "stations", "add", "--list", "world", "--json")
        assert code == 2 and lines(out)[0]["code"] == "no_language"
        assert (
            run(capsys, h, "stations", "add", "--list", "world", "--translate", "none", "fr")[0]
            == 2
        )  # none goes alone
        code, out, err = run(capsys, h, "stations", "add", "--list", "world", "--translate", "fr")
        n = len(world)
        assert code == 0 and err == "", err
        assert out.startswith(f"Added {n} of the {n} stations of the world list: ")
        assert "None started" in out
        listed = lines(run(capsys, h, "stations", "list", "--json")[1])
        assert [s["id"] for s in listed] == [s["id"] for s in world]
        assert all(set(s) == TOOL_STATION_KEYS and not s["running"] for s in listed)
        assert {s["language"] for s in listed} == {s["language"] for s in world}
        assert {tuple(s["translate_to"]) for s in listed} == {("fr",), ()}  # () in French

        code, out, _ = run(
            capsys, h, "stations", "add", "--list", "world", "--translate", "none"
        )  # once more
        assert code == 0 and out.startswith(f"Added 0 of the {n} stations of the world list.")
        assert f"Skipped {n} already here: " in out

        code, out, _ = run(
            capsys,
            h,
            "stations",
            "add",
            "--url",
            "http://example.test/a.m3u8",
            "--name",
            "Test Radio",
            "--language",
            "es",
            "--no-start",
            "--translate",
            "en",
            "de",
            "--json",
        )
        [added] = lines(out)
        assert code == 0 and set(added) == TOOL_STATION_KEYS
        assert (added["id"], added["language"], added["running"]) == ("test-radio", "es", False)
        assert added["translate_to"] == ["en", "de"]
        code, out, err = run(
            capsys,
            h,
            "stations",
            "add",
            "--url",
            "http://example.test/b",
            "--name",
            "test radio",
            "--language",
            "es",
        )
        assert code == 1 and out == ""  # the server's words, as they are
        assert err == (
            "wavescribe: there is already a station called 'test radio': give this "
            "one another name\n"
        )
        text = run(capsys, h, "stations")[1].splitlines()
        assert text[0].split() == ["ID", "NAME", "LANGUAGE", "STATE"] and len(text) == n + 2
        assert text[-1].split() == ["test-radio", "Test", "Radio", "es", "off"]

        code, out, _ = run(capsys, h, "pause")
        assert code == 0 and out.startswith("Listening paused at ")
        assert out.endswith("; no station was running.\n")
        code, out, _ = run(capsys, h, "pause", "--json")
        [answer] = lines(out)
        assert code == 0 and set(answer) == PAUSE_KEYS and answer["paused"] is True
        code, out, _ = run(capsys, h, "resume")
        assert (code, out) == (0, "Listening again: no station running.\n")
        assert lines(run(capsys, h, "resume", "--json")[1]) == [
            {"paused": False, "since": None, "resumes": []}
        ]
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 143, log.read_text()
    for argv in (
        ["pause"],
        ["resume"],
        ["stop"],
        ["stations"],
        ["stations", "add", "--list", "world"],
    ):
        code, out, err = run(capsys, h, *argv)
        assert (code, out) == (1, "")
        assert err == (
            f"wavescribe: Wavescribe isn't running in this home ({h.resolve()}): "
            "start it with `uv run wavescribe serve`, or open the app\n"
        )


@pytest.mark.parametrize(
    ("argv", "said"), [((), "Wavescribe stopped.\n"), (("--json",), '{"stopping": true}\n')]
)
def test_stop_asks_the_serve_of_this_home_to_stop_and_it_exits_with_code_0(
    tmp_path: Path, capsys, argv: tuple[str, ...], said: str
) -> None:
    """It asks over the page's address, with no signal (a SIGTERM would end serve with 143),
    and says so once serve has let go of the home: its ready file gone, its log saying who
    asked."""
    h = tmp_path / "h"
    p, log = start_serve(tmp_path)
    try:
        ready_file(h / "data" / "serve.json", p, log)
        assert run(capsys, h, "stop", *argv) == (0, said, "")
        assert home.running() is None
        assert p.wait(30) == 0, log.read_text()
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    assert not (h / "data" / "serve.json").exists()
    logged = lines((h / "data" / "logs" / "wavescribe.jsonl").read_text())
    # The command sends this machine's control key: asked by a command, not the page.
    assert [r.get("why") for r in logged if r["msg"] == "serve_stop"] == ["asked by cli"]
    assert [r["status"] for r in logged if r.get("route") == "/api/v1/stop"] == [200]


# -- against an app in this process -------------------------------------------------------


@contextmanager
def held(h: Path, monkeypatch, **lock: object) -> Iterator[None]:
    """``h`` held as a serve holds its home, its lock file saying ``lock`` (url, command)."""
    h.mkdir(exist_ok=True)
    monkeypatch.chdir(h)
    taken = home.hold(str(lock.pop("command", "serve")))
    taken.note(**lock)
    try:
        yield
    finally:
        taken.release()


@pytest.fixture
def node(tmp_path: Path, monkeypatch):
    """Stations a and b running in an app whose page is this home's serve."""
    EndlessSource.opened, EndlessSource.closed = [], []
    app = make_app(tmp_path, stations=STATIONS, start=["a", "b"])
    app.pipeline._source_factory = lambda st: EndlessSource(st.id)
    r = Running(app)
    wait_for(lambda: set(app.pipeline.status()["stations"]) == {"a", "b"})
    with held(tmp_path / "h", monkeypatch, url=f"{r.url}/"):
        yield r
    r.close()


def test_pause_and_resume_say_how_many_stations(node: Running, tmp_path: Path, capsys) -> None:
    h = tmp_path / "h"
    code, out, _ = run(capsys, h, "pause")
    assert code == 0 and node.app.paused_since is not None
    assert out.endswith(": 2 stations stopped; `uv run wavescribe resume` starts them again.\n")
    assert "Listening was already paused, since " in run(capsys, h, "pause")[1]
    assert run(capsys, h, "stations")[2].startswith("Listening is paused: ")
    assert run(capsys, h, "resume") == (0, "Listening again: 2 stations running.\n", "")
    assert set(node.app.pipeline.status()["stations"]) == {"a", "b"}
    assert run(capsys, h, "resume")[1] == "Listening wasn't paused: nothing changed.\n"


def test_rules_are_muted_and_the_recheck_switched_from_the_terminal(
    node: Running, tmp_path: Path, capsys
) -> None:
    h = tmp_path / "h"
    code, out, _ = run(capsys, h, "alerts", "rules")
    assert code == 0 and out.splitlines()[0].split() == ["ID", "KIND", "SEVERITY", "STATE"]
    assert "water" in out and out.rstrip().endswith("on")
    code, out, _ = run(capsys, h, "alerts", "mute", "water", "--for", "hour")
    assert (
        code == 0 and out.startswith("water is muted until ") and node.app.alerter.is_muted("water")
    )
    [rule] = [
        r for r in lines(run(capsys, h, "alerts", "rules", "--json")[1]) if r["id"] == "water"
    ]
    assert rule["muted"] is True and rule["muted_until"] > 0
    code, out, _ = run(capsys, h, "alerts", "mute", "water", "--for", "until-unmuted", "--json")
    assert code == 0 and lines(out)[0]["muted_until"] is None
    code, out, err = run(capsys, h, "alerts", "mute", "nope", "--for", "hour")
    assert code == 1 and "no rule called 'nope'" in err
    code, out, _ = run(capsys, h, "alerts", "unmute", "water")
    assert out == "water is on again: its next match is announced as usual.\n"
    assert not node.app.alerter.is_muted("water")

    code, out, _ = run(capsys, h, "models", "recheck")
    assert code == 0 and out.startswith("The Whisper re-check is on")
    code, out, _ = run(capsys, h, "models", "recheck", "off")
    assert out.startswith("The Whisper re-check is off") and node.app.plan.recheck.on is False
    assert lines(run(capsys, h, "models", "recheck", "--json")[1])[0]["on"] is False
    assert run(capsys, h, "models", "recheck", "on")[0] == 0 and node.app.plan.recheck.on


def test_a_station_added_by_its_address_starts_unless_told_not_to(
    node: Running, tmp_path: Path, capsys
) -> None:
    h = tmp_path / "h"
    code, out, _ = run(
        capsys,
        h,
        "stations",
        "add",
        "--url",
        "http://example.test/n",
        "--name",
        "Radio N",
        "--language",
        "es",
        "--mode",
        "transcribe",
    )
    assert (code, out) == (0, "Added Radio N as radio-n (es), running.\n")
    assert "radio-n" in node.app.pipeline.status()["stations"]
    station = node.app.config.get("radio-n")
    assert station.stream == "http://example.test/n" and not station.translate
    run(
        capsys,
        h,
        "stations",
        "add",
        "--url",
        "http://example.test/m",
        "--name",
        "Radio M",
        "--language",
        "es",
        "--mode",
        "listen",
        "--no-start",
    )
    assert "radio-m" not in node.app.pipeline.status()["stations"]
    assert not node.app.config.get("radio-m").transcribe


def test_start_with_a_list_starts_its_stations_also_those_already_here(
    node: Running, tmp_path: Path, capsys, monkeypatch
) -> None:
    h = tmp_path / "h"
    (h / "config").mkdir()
    (h / "config" / "stations.mine.example.toml").write_text(
        '[defaults]\nlanguage = "es"\ntranslate_to = ["fr"]\n'
        '[[station]]\nid = "a"\nname = "Radio A"\nstream = "http://example.test/a"\n'
        '[[station]]\nid = "x"\nname = "Radio X"\nstream = "http://example.test/x"\n'
        '[[station]]\nid = "y"\nname = "Radio Y"\nstream = "http://example.test/y"\n'
    )
    assert "mine" in example_lists()  # the home's own lists count too
    run(capsys, h, "stations", "add", "--list", "mine")
    assert node.app.config.get("y").translation_targets == ("fr",)  # the list's [defaults]
    assert "x" not in node.app.pipeline.status()["stations"]  # a list's: only added
    node.app.stop_station("a")
    code, out, err = run(capsys, h, "stations", "add", "--list", "mine", "--start")
    assert (code, err) == (0, "")
    assert out == (
        "Added 0 of the 3 stations of the mine list.\n"
        "Skipped 3 already here: a, x, y.\nStarted 3 stations: a, x, y.\n"
    )
    assert set(node.app.pipeline.status()["stations"]) == {"a", "b", "x", "y"}


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["--list", "world", "--url", "http://example.test/a"], "--url can't go with it"),
        (["--url", "http://example.test/a"], "give --url, --name and --language"),
        (["--list", "../stations"], "there is no station list called '../stations' (the lists: "),
    ],
)
def test_stations_add_says_what_it_needs_before_asking_anything(
    argv: list[str], said: str, tmp_path: Path, capsys
) -> None:
    code, out, err = run(capsys, tmp_path / "h", "stations", "add", *argv)
    assert (code, out) == (2, "") and said in err


def test_stations_translate_translates_what_was_left_untranslated(
    node: Running, tmp_path: Path, capsys, monkeypatch
) -> None:
    import time

    from tests.pipeline.test_store import result

    monkeypatch.setattr("wavescribe.agent.home_cli.POLL_S", 0.05)
    h = tmp_path / "h"
    for text, ago in (("Corte de agua", 3 * 3600), ("Hace dos días", 2 * 86400)):
        r = result("a", text, time.time() - ago, lang="es")
        r.flags = ("untranslated:en:busy",)
        node.app.store.add_transcript(r)
    code, out, err = run(capsys, h, "stations", "translate", "a", "--hours", "4")
    assert (code, out) == (0, "Translated 1 line of Radio A.\n")
    assert err == "Translating behind what is being said now: 0 of 1 line.\n"
    code, out, _ = run(capsys, h, "stations", "translate", "a", "--hours", "72", "--json")
    [request] = lines(out)
    assert (code, request["state"], request["done"]) == (0, "done", 1)
    code, out, err = run(capsys, h, "stations", "translate", "a")
    assert (code, out) == (1, "")
    assert err == "wavescribe: Every line of Radio A in that stretch has its translation already\n"
    assert run(capsys, h, "stations", "translate", "a", "--hours", "0")[0] == 2
    said = {u["text"]: u for u in node.app.store.recent("a")}
    assert said["Corte de agua"]["flags"] == ["translated:en:later"]
    assert said["Hace dos días"]["translations"] == {"en": "en:Hace dos días"}


def test_a_home_held_without_a_page_or_by_a_serve_that_doesnt_answer(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    h = tmp_path / "h"
    with held(h, monkeypatch, command="listen"):
        code, _, err = run(capsys, h, "pause")
        assert code == 1 and "`uv run wavescribe listen` runs in this home (pid " in err
    with held(h, monkeypatch):  # a serve still starting: no page yet
        assert "Wavescribe is starting in this home" in run(capsys, h, "resume")[2]
    gone = f"http://127.0.0.1:{free_port()}/"  # nothing listens there
    with held(h, monkeypatch, url=gone):
        code, _, err = run(capsys, h, "stations")
        assert code == 1 and err == (
            f"wavescribe: Wavescribe runs in this home at "
            f"{gone.rstrip('/')} but doesn't answer: try again in a "
            "moment\n"
        )


def test_stop_says_so_when_the_serve_still_holds_the_home_after_it_was_asked(
    node: Running, tmp_path: Path, capsys, monkeypatch
) -> None:
    """The app stops, but the home stays held (here by the test): asked, and still running
    once the wait is over, it says what to do, and exits with code 1."""
    monkeypatch.setattr(home_cli, "STOP_WAIT_S", 0.3)
    code, out, err = run(capsys, tmp_path / "h", "stop")
    pid = os.getpid()  # the holder the lock file names
    assert (code, out) == (1, "")
    assert err == (
        f"wavescribe: Wavescribe was asked to stop and still runs in this home (pid {pid}) "
        "after 0.3 s: it may still be closing a receiver or a download. Ask again in a moment, "
        f"or stop it with `kill {pid}`\n"
    )
    wait_for(lambda: not node.runner.is_alive())  # asked: the app stopped


# -- follow, digest and mcp find the serve of this home ---------------------------------------


def test_mcp_without_url_reaches_the_serve_running_in_its_home(tmp_path: Path) -> None:
    """The serve isn't on the default port (as under the Mac app, with --port auto), and mcp is
    given no --url: it goes to the address in the home's lock file."""
    h = tmp_path / "h"
    p, log = start_serve(tmp_path)
    try:
        url = ready_file(h / "data" / "serve.json", p, log)["url"]
        port = urllib.parse.urlsplit(url).port
        assert port != 8765
        token = tmp_path / "agent.token"  # made on this machine, as the guide says
        made = subprocess.run(
            [
                sys.executable,
                "-m",
                "wavescribe",
                "token",
                "make",
                "--home",
                str(h),
                "--url",
                url,
                "--out",
                str(token),
            ],
            cwd=tmp_path,
            capture_output=True,
            timeout=60,
        )
        assert made.returncode == 0, made.stderr
        mcp = wavescribe("mcp", "--home", str(h), "--token-file", str(token), cwd=tmp_path)
        call = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_status", "arguments": {}},
        }
        mcp.stdin.write(json.dumps(call).encode() + b"\n")
        mcp.stdin.flush()
        result = json.loads(Lines(mcp.stdout).read(20))["result"]
        mcp.stdin.close()
        assert mcp.wait(10) == 0
        err = mcp.stderr.read().decode()
        assert err.startswith(f"wavescribe mcp: tools for http://localhost:{port}/\n"), err
        assert result["isError"] is False, result
        assert "stations" in json.loads(result["content"][0]["text"])
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 143, log.read_text()


def test_follow_digest_and_mcp_go_to_the_serve_of_this_home_unless_told(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    h = tmp_path / "h"
    there, given = (f"http://127.0.0.1:{free_port()}" for _ in range(2))  # nothing listens
    (h / "data").mkdir(parents=True)
    monkeypatch.chdir(h)
    assert own_url() == DEFAULT_URL  # nothing runs here, and no ready file
    ready = h / "data" / "serve.json"
    ready.write_text(json.dumps({"pid": os.getpid(), "url": f"{there}/"}))
    assert own_url() == f"{there}/"  # the ready file, while what wrote it runs
    gone = subprocess.Popen(["true"])
    gone.wait()
    ready.write_text(json.dumps({"pid": gone.pid, "url": f"{there}/"}))
    assert own_url() == DEFAULT_URL  # one a crash left behind
    with held(h, monkeypatch, url=f"{there}/"):
        assert own_url() == f"{there}/"  # the lock file of the serve that holds the home
        code, _, err = run(capsys, h, "digest")
        assert code == 1 and f"no Wavescribe answers at {there} " in err
        code, _, err = run(capsys, h, "digest", "--url", given)  # --url wins
        assert code == 1 and f"no Wavescribe answers at {given} " in err
