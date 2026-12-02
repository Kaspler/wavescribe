# SPDX-License-Identifier: Apache-2.0
"""Agent tools: ``--json`` on the read commands, ``wavescribe follow`` and the MCP adapter, run
as their own processes against a real server with fake models."""

import dataclasses
import io
import json
import os
import re
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.core.test_app import alert_on
from tests.pipeline.test_pipeline import station
from tests.pipeline.test_store import result
from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from tests.web.test_feed import feed_server, finish, transcribed
from tests.web.test_web import idle_server
from wavescribe import __version__
from wavescribe.agent.client import Client, follow
from wavescribe.cli import main
from wavescribe.store import Store

# What every utterance event carries (docs/FEED.md); audio_url only with a known address.
UTTERANCE_KEYS = {
    "type",
    "version",
    "id",
    "node",
    "station",
    "time",
    "t_start",
    "duration",
    "language",
    "text",
    "translations",
    "flags",
    "rules",
}
FOLLOW_KEYS = {"resume"}  # what `wavescribe follow` adds to each utterance
# The other shapes the --json commands and the MCP tools give, pinned so that they can't drift
# from docs/FEED.md (feed events) and docs/AGENT_TOOLS.md (the rest) without a test saying so.
ALERT_KEYS = {
    "type",
    "version",
    "id",
    "node",
    "rule",
    "kind",
    "severity",
    "status",
    "time",
    "first_at",
    "last_at",
    "mentions",
    "terms",
    "reason",
    "checked",
    "station",
    "stations",
    "language",
    "text",
    "translations",
    "context",
    "segment_id",
}
MODEL_KEYS = {
    "id",
    "capability",
    "license",
    "license_url",
    "tier",
    "size_gb",
    "languages",
    "accepted",
    "installed",
    "damaged",
}
HEARD_KEYS = {
    "freq_hz",
    "mhz",
    "band",
    "label",
    "mode",
    "privacy",
    "level_db",
    "snr_db",
    "first_heard",
    "last_heard",
    "times",
    "seen",
    "passes",
    "missing",
    "device",
}
CATCH_KEYS = {
    "id",
    "station",
    "freq_hz",
    "mhz",
    "t_start",
    "t_end",
    "duration",
    "mode",
    "band",
    "label",
    "channel",
    "snr_db",
    "peak_db",
    "voice",
    "reason",
    "privacy",
    "utterances",
}
CHECK_KEYS = {"type", "group", "check", "status", "summary", "fix", "details"}
SUMMARY_KEYS = {
    "type",
    "status",
    "problems",
    "warnings",
    "version",
    "folder",
    "options",
    "from_service",
}
SERVICE_KEYS = {
    "label",
    "plist",
    "installed",
    "loaded",
    "running",
    "pid",
    "state",
    "runs",
    "last_exit",
    "last_signal",
    "workdir",
    "serve_args",
    "keep_awake",
    "log",
    "log_bytes",
    "full_log",
}
TOOL_STATION_KEYS = {
    "id",
    "name",
    "language",
    "translate_to",
    "kind",
    "running",
    "connected",
    "last_heard",
    "lag",
    "rds",
}
LAG_KEYS = {
    "n",
    "text_p50",
    "text_p95",
    "wait_p50",
    "wait_p95",
    "translated_p50",
    "translated_p95",
}  # a station's lag
# `wavescribe pause --json` and `resume --json`: the server's answer
PAUSE_KEYS = {"paused", "since", "resumes"}
# `wavescribe digest --json`'s line (also with --now)
DIGEST_KEYS = {
    "text",
    "points",
    "sources",
    "alerts",
    "window",
    "counts",
    "outcome",
    "unread",
    "notice",
    "language",
    "ai_generated",
    "model",
}
DIGEST_POINT_KEYS = {"text", "stations", "sources"}
DIGEST_WINDOW_KEYS = {"since", "until", "minutes"}
DIGEST_COUNT_KEYS = {"said", "read", "skipped", "weak", "calls", "uncited", "stations", "kept_here"}
DOCS = Path(__file__).parents[2] / "docs"


def test_every_json_shape_is_documented_field_by_field() -> None:
    feed = (DOCS / "FEED.md").read_text(encoding="utf-8")
    tools = (DOCS / "AGENT_TOOLS.md").read_text(encoding="utf-8")
    assert [k for k in sorted(UTTERANCE_KEYS | ALERT_KEYS) if f'"{k}"' not in feed] == []
    shapes = [
        FOLLOW_KEYS,
        MODEL_KEYS,
        HEARD_KEYS,
        CATCH_KEYS,
        CHECK_KEYS,
        SUMMARY_KEYS,
        SERVICE_KEYS,
        TOOL_STATION_KEYS,
        LAG_KEYS,
        PAUSE_KEYS,
        DIGEST_KEYS,
        DIGEST_POINT_KEYS,
        DIGEST_WINDOW_KEYS,
        DIGEST_COUNT_KEYS,
    ]
    named = set()  # each field in code: `name`, or in a result written `{a, b: null}`
    prose = re.sub(r"```.*?```", "", tools, flags=re.S)  # not the examples
    for span in re.findall(r"`([^`\n]+)`", prose):
        named |= set(re.findall(r"(\w+)(?=[,:}])", span)) if span.startswith("{") else {span}
    assert sorted({k for keys in shapes for k in keys} - named) == []


def stored(store: Store, sid: str, text: str, ago: float = 60.0, **translations: str) -> int:
    r = result(sid, text, time.time() - ago, **translations)
    segment_id = store.add_transcript(r)
    store.add_translations(r)
    assert segment_id is not None
    return segment_id


def heard(hub, store: Store, sid: str, text: str, ago: float = 60.0, **translations: str) -> int:
    """An utterance as the running app hears it: stored and noted in flight, then final."""
    r = result(sid, text, time.time() - ago, **translations)
    hub.store_transcript(r)
    store.add_translations(r)
    hub.on_result(r)
    assert r.segment_id is not None
    return r.segment_id


def url_of(server) -> str:
    host, port = server.server_address
    return f"http://{host}:{port}"


def wavescribe(*args: str, cwd: Path) -> subprocess.Popen:
    """``wavescribe ARGS`` in a process of its own, its stdout unbuffered on our side."""
    return subprocess.Popen(
        [sys.executable, "-m", "wavescribe", *args],
        cwd=cwd,
        bufsize=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class Lines:
    """A child's stdout, a line at a time, each with a deadline: a child that goes quiet fails
    the test instead of hanging it."""

    def __init__(self, stream) -> None:
        self.fd, self.buf = stream.fileno(), b""

    def read(self, timeout: float = 10.0) -> bytes:
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buf:
            ready, _, _ = select.select([self.fd], [], [], max(0.0, deadline - time.monotonic()))
            assert ready, "no line in time"
            chunk = os.read(self.fd, 65536)
            assert chunk, "the output ended"
            self.buf += chunk
        line, _, self.buf = self.buf.partition(b"\n")
        return line


class Mcp:
    """A small MCP client: ``wavescribe mcp`` as a child process, spoken to through its pipes."""

    def __init__(self, url: str, *flags: str, cwd: Path) -> None:
        self.proc = wavescribe("mcp", "--url", url, *flags, cwd=cwd)
        self.out = Lines(self.proc.stdout)
        self.last_id = 0
        self.early: dict = {}  # answers that came while another was awaited
        self.content: list = []

    def send(self, message) -> int | None:
        raw = message if isinstance(message, bytes) else json.dumps(message).encode()
        self.proc.stdin.write(raw + b"\n")
        return message.get("id") if isinstance(message, dict) else None

    def receive(self, timeout: float = 10.0):
        return json.loads(self.out.read(timeout))  # every line must be JSON

    def start(self, method: str, params=None) -> int:
        self.last_id += 1
        message = {"jsonrpc": "2.0", "id": self.last_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        return self.last_id

    def answer(self, rid: int, timeout: float = 10.0) -> dict:
        while rid not in self.early:
            message = self.receive(timeout)
            self.early[message.get("id")] = message
        return self.early.pop(rid)

    def request(self, method: str, params=None, timeout: float = 10.0) -> dict:
        return self.answer(self.start(method, params), timeout)

    def call(self, tool: str, timeout: float = 15.0, **arguments):
        """(isError, the result's first text: parsed when it is JSON, as an answer and a refusal
        are). ``content`` keeps every block, the note on what the radio said among them."""
        res = self.request("tools/call", {"name": tool, "arguments": arguments}, timeout)["result"]
        self.content = res["content"]
        assert all(c["type"] == "text" for c in self.content)
        text = self.content[0]["text"]
        try:
            return res["isError"], json.loads(text)
        except ValueError:
            return res["isError"], text

    def close(self) -> str:
        self.proc.stdin.close()
        assert self.proc.wait(10) == 0
        err = self.proc.stderr.read().decode()
        assert "Traceback" not in err, err
        return err


# -- --json on the read commands ------------------------------------------------------------


@pytest.mark.parametrize("query", ["", "  ", '""', "*"])
def test_search_without_words_says_what_to_give(query: str, capsys) -> None:
    from wavescribe.cli import main

    assert main(["search", query]) == 2
    err = capsys.readouterr().err
    assert "give words to search for" in err and "no matches" not in err


def test_search_prints_a_row_from_a_wrong_clock(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    store = Store(tmp_path / "data" / "wavescribe.db")
    seg = stored(store, "a", "Corte de água amanhã")
    with store._tx() as db:  # past year 9999: an old database, from before times were checked
        db.execute("UPDATE segments SET t_start = 1e13, t_end = 1e13 WHERE id = ?", (seg,))
    store.close()
    assert main(["search", "água"]) == 0
    assert capsys.readouterr().out.startswith("[?] a")


def test_read_commands_print_one_json_object_a_line(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)  # data/ and config/ are looked up from the working directory
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "stations.toml").write_text(
        '[[station]]\nid = "a"\nname = "Rádio A"\nlanguage = "pt-PT"\n'
        'stream = "http://example.test/a"\n'
    )
    store = Store(tmp_path / "data" / "wavescribe.db")
    before = stored(store, "a", "Boa tarde, são nove horas", ago=90)
    seg = stored(store, "a", "Corte de água amanhã", en="Water cut tomorrow")
    stored(store, "a", "Previsão de chuva", ago=30)
    alert_on(store, "a", "Corte de água amanhã", seg, ["broadcast"])
    store.close()

    def lines(argv: list[str], code: int = 0) -> list[dict]:
        assert main(argv) == code
        out = capsys.readouterr().out
        return [json.loads(line) for line in out.splitlines()]

    [hit] = lines(["search", "água", "--json"])
    assert set(hit) == UTTERANCE_KEYS and hit["type"] == "utterance" and hit["id"] == seg
    assert hit["station"] == {
        "id": "a",
        "name": "Rádio A",
        "language": "pt-PT",
        "privacy": "broadcast",
    }
    assert hit["translations"] == {"en": "Water cut tomorrow"} and hit["node"]["url"] is None
    assert "id" not in hit["node"]  # no id before Wavescribe's first start made one
    (tmp_path / "config" / "ui.toml").write_text('[node]\nid = "0123456789ab"\n')
    [hit] = lines(["search", "água", "--json"])
    assert hit["node"]["id"] == "0123456789ab"  # the id the running Wavescribe sends
    (tmp_path / "config" / "ui.toml").unlink()
    assert lines(["search", "neve", "--json"], code=1) == []  # nothing found, nothing printed

    for argv in (["alerts", "--json"], ["alerts", "list", "--json"]):
        [alert] = lines(argv)
        assert set(alert) == ALERT_KEYS  # audio_url, cap_url and page_url only with a known address
        assert alert["type"] == "alert" and alert["rule"] == "water"
        assert alert["text"] == "Corte de água amanhã" and alert["segment_id"] == seg
        assert alert["station"]["name"] == "Rádio A" and alert["severity"] == "high"
        [said] = alert["context"]  # what was said just before, as the feed carries it
        assert said["id"] == before and said["text"] == "Boa tarde, são nove horas"
        assert said["station"] == "a" and said["translations"] == {}

    models = lines(["models", "list", "--json"])
    assert models and all(
        set(m) == MODEL_KEYS
        and isinstance(m["installed"], bool)
        and isinstance(m["accepted"], bool)
        and m["capability"]
        and m["license"]
        for m in models
    )

    assert main(["radio", "heard", "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "" and "Nothing heard yet" in captured.err  # stdout: JSON only
    heard = {"freq_hz": 99000000, "mhz": 99.0, "privacy": "broadcast", "last_heard": 1.0}
    (tmp_path / "data" / "radio").mkdir(parents=True)
    (tmp_path / "data" / "radio" / "heard.json").write_text(
        json.dumps({"version": 1, "entries": {"99000000": heard}})
    )
    assert lines(["radio", "heard", "--json"]) == [heard]


def test_json_names_stations_from_the_stations_file_or_as_the_store_kept_them(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)  # no config/ here: serve ran with --config elsewhere
    store = Store(tmp_path / "data" / "wavescribe.db")
    store.add_station(dataclasses.replace(station("a"), name="Rádio A"))
    seg = stored(store, "a", "Corte de água amanhã")
    stored(store, "x", "Água fria", ago=30)  # from a station the store never had set up
    alert_on(store, "a", "Corte de água amanhã", seg, ["broadcast"])
    store.close()
    elsewhere = tmp_path / "elsewhere.toml"
    elsewhere.write_text(
        '[[station]]\nid = "a"\nname = "Rádio Alfa"\nlanguage = "pt-PT"\n'
        'stream = "http://example.test/a"\n'
    )

    def named(argv: list[str]) -> dict[str, dict]:
        assert main(argv) == 0
        rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        return {s["id"]: s for row in rows for s in row.get("stations") or [row["station"]]}

    # Without a stations file: as Wavescribe last started it, in the class it was heard in.
    found = named(["search", "água", "--json"])
    assert found["a"] == {"id": "a", "name": "Rádio A", "language": "pt-PT", "privacy": "broadcast"}
    assert found["x"] == {"id": "x", "name": "x", "language": None}  # by its id, as the feed
    assert named(["alerts", "--json"])["a"]["name"] == "Rádio A"
    # --config names them from that file, as serve --config does.
    assert named(["search", "água", "--json", "--config", str(elsewhere)])["a"]["name"] == (
        "Rádio Alfa"
    )
    for argv in (
        ["alerts", "--json", "--config", str(elsewhere)],
        ["alerts", "--config", str(elsewhere), "list", "--json"],
        ["alerts", "list", "--json", "--config", str(elsewhere)],
    ):
        assert named(argv)["a"]["name"] == "Rádio Alfa", argv
    # A file asked for by name that isn't there is an error, not a quiet fallback.
    for argv in (["search", "água"], ["alerts"]):
        assert main([*argv, "--json", "--config", str(tmp_path / "nope.toml")]) == 1
        out, err = capsys.readouterr()
        assert out == "" and "nope.toml: not found" in err


# -- follow -----------------------------------------------------------------------------------


def test_follow_prints_json_lines_and_stops_when_its_reader_goes(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    server, hub = idle_server(store)
    try:
        proc = wavescribe("follow", "--url", url_of(server), cwd=tmp_path)
        out = Lines(proc.stdout)
        wait_for(lambda: len(hub._clients) == 1)
        seg = heard(hub, store, "a", "Bom dia", en="Good morning")
        alert = alert_on(store, "a", "Bom dia", seg, ["broadcast"])
        hub.on_alert({**alert.payload(), "status": "delivered"})
        utterance, announced = json.loads(out.read()), json.loads(out.read())
        assert set(utterance) == UTTERANCE_KEYS | FOLLOW_KEYS and utterance["text"] == "Bom dia"
        assert utterance["id"] == seg and utterance["translations"] == {"en": "Good morning"}
        assert announced["type"] == "alert" and announced["rule"] == "water"

        proc.stdout.close()  # as `| head -2` does once it has its lines
        heard(hub, store, "a", "Boa tarde", ago=1)
        assert proc.wait(10) == 0
        assert proc.stderr.read() == b""
    finally:
        hub.close()
        server.shutdown()
        store.close()


RDS_EVENT_KEYS = {"type", "id", "station", "time", "changed", "untrusted"}


def test_follow_with_rds_prints_each_change_in_a_stations_rds(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    server, hub = idle_server(store)
    try:
        proc = wavescribe("follow", "--rds", "--url", url_of(server), cwd=tmp_path)
        out = Lines(proc.stdout)
        wait_for(lambda: len(hub._clients) == 1)
        hub.on_rds({"id": 1, "station": "a", "time": 1.0, "changed": {"ps": "EXAMPLE"}})
        change = json.loads(out.read())
        assert set(change) == RDS_EVENT_KEYS and change["type"] == "rds"
        assert change["changed"] == {"ps": "EXAMPLE"} and change["untrusted"] is True
        proc.stdout.close()
        hub.on_rds({"id": 2, "station": "a", "time": 2.0, "changed": {"ta": True}})
        assert proc.wait(10) == 0
    finally:
        hub.close()
        server.shutdown()
        store.close()


def test_follow_says_to_start_wavescribe_when_none_answers(capsys) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # free again once closed: nothing listens there
    assert main(["follow", "--url", f"http://127.0.0.1:{port}"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and len(captured.err.splitlines()) == 1
    assert "no Wavescribe answers" in captured.err and "wavescribe serve" in captured.err


def sse(seg: int, text: str, event_id: str) -> bytes:
    """An utterance event as the feed writes it, with its id (a resume point)."""
    ev = {"type": "utterance", "id": seg, "text": text, "station": {"id": "a"}}
    return f"id: {event_id}\nevent: utterance\ndata: {json.dumps(ev)}\n\n".encode()


class Scripted(Client):
    """A server that answers each request with the next of ``bodies``, noting its headers."""

    def __init__(self, bodies: list[bytes]) -> None:
        super().__init__()
        self.bodies, self.asked = bodies, []

    def open(
        self, method, path, query=None, body=None, *, control=False, headers=None, timeout=0.0
    ):
        self.asked.append(headers)
        return io.BytesIO(self.bodies.pop(0))


def test_follow_sends_back_the_feeds_id_and_writes_a_repeated_line_once() -> None:
    """The feed's id is a resume point ("low,sent,sent"); a resume may send a line again."""
    server = Scripted([sse(5, "cinco", "3,5"), sse(4, "quatro", "3,5") + sse(5, "cinco", "5")])

    class Done(Exception):
        pass

    def sleep(_seconds: float) -> None:
        if not server.bodies:
            raise Done

    out = io.StringIO()
    with pytest.raises(Done):
        follow(server, {}, out, sleep=sleep, err=io.StringIO())
    assert [json.loads(line)["text"] for line in out.getvalue().splitlines()] == [
        "cinco",
        "quatro",
    ]
    assert server.asked == [None, {"Last-Event-ID": "3,5"}]


def test_follow_starts_from_a_resume_point_keeps_each_one_and_says_it_when_stopped() -> None:
    server = Scripted([sse(5, "cinco", "3,5") + sse(4, "quatro", "5")])
    out, err, kept = io.StringIO(), io.StringIO(), []

    def keep(point: str) -> None:  # called once the line is out, never before
        assert json.loads(out.getvalue().splitlines()[-1])["resume"] == point
        kept.append(point)

    def stop(_seconds: float) -> None:
        raise KeyboardInterrupt  # Ctrl-C while it waits to reconnect

    with pytest.raises(KeyboardInterrupt):
        follow(server, {}, out, since_id="2", keep=keep, sleep=stop, err=err)
    assert server.asked == [{"Last-Event-ID": "2"}]
    assert [json.loads(line)["resume"] for line in out.getvalue().splitlines()] == ["3,5", "5"]
    assert kept == ["3,5", "5"]
    assert err.getvalue().endswith(
        "wavescribe: run follow again with --since-id 5 to go on after the last line printed\n"
    )

    def full(_point: str) -> None:
        raise OSError(28, "No space left on device")

    err = io.StringIO()
    server = Scripted([sse(5, "cinco", "3,5")])
    assert follow(server, {}, io.StringIO(), keep=full, sleep=stop, err=err) == 1
    assert "can't keep the resume point: [Errno 28] No space left on device; stopped" in (
        err.getvalue()
    )
    assert "--since-id 3,5" in err.getvalue()  # the line went out: go on after it


def test_follow_reconnects_and_resumes_after_the_last_utterance(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    server, hub = idle_server(store)
    written, waits, ended = [], [], []

    class Reader:
        """Takes two lines, then goes away as a closed pipe does."""

        def write(self, text: str) -> None:
            written.append(json.loads(text))

        def flush(self) -> None:
            if len(written) == 2:
                raise BrokenPipeError

    def run() -> None:
        try:
            follow(Client(url_of(server)), {}, Reader(), sleep=waits.append, err=io.StringIO())
        except BrokenPipeError as e:
            ended.append(e)

    try:
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        wait_for(lambda: len(hub._clients) == 1)
        heard(hub, store, "a", "Bom dia")
        wait_for(lambda: written)
        stored(store, "a", "Boa tarde", ago=1)  # heard while the connection is down
        hub.close()  # every stream ends, as when the server stops
        thread.join(10)
        assert [w["text"] for w in written] == ["Bom dia", "Boa tarde"]
        assert waits == [1.0] and ended
    finally:
        server.shutdown()
        store.close()


def test_follow_goes_on_after_a_restart_with_the_line_that_finished_late(tmp_path: Path) -> None:
    """Stopped while an older line is still being translated, ``follow`` goes on from its
    resume point: the late line comes, and the one already printed doesn't come again. The
    plain id of the last line printed would skip the late one."""
    server, hub, store = feed_server(tmp_path)  # station b has no translation to wait for
    url, kept = url_of(server), tmp_path / "follow.state"

    def follower(*flags: str) -> tuple[subprocess.Popen, Lines]:
        proc = wavescribe("follow", "--url", url, *flags, cwd=tmp_path)
        return proc, Lines(proc.stdout)

    def keeps(text: str) -> bool:  # the file is written just after the line is printed
        return kept.exists() and kept.read_text() == text

    try:
        first, out = follower("--resume", str(kept))
        wait_for(lambda: len(hub._clients) == 1)
        um = transcribed(hub, "a", "um")  # waits for its translation
        dois = transcribed(hub, "b", "dois")
        finish(hub, store, dois)
        line = json.loads(out.read())
        point = f"{um.segment_id - 1},{dois.segment_id}"
        assert line["text"] == "dois" and line["resume"] == point
        wait_for(lambda: keeps(point + "\n"))
        first.terminate()  # SIGTERM, as `kill` sends
        assert first.wait(10) == 143
        err = first.stderr.read().decode()
        assert f"--since-id {point} to go on" in err and "Traceback" not in err

        # While it is away: the older line finishes, a newer one comes and goes, and another
        # is still being translated when it is back.
        finish(hub, store, um, en="one")
        tres = transcribed(hub, "b", "três")
        finish(hub, store, tres)
        quatro = transcribed(hub, "a", "quatro")
        # The file wins over --since-id, which counts only while it holds no point.
        again, out = follower("--resume", str(kept), "--since-id", "0")
        got = [json.loads(out.read()), json.loads(out.read())]
        finish(hub, store, quatro, en="four")
        got.append(json.loads(out.read()))
        assert [g["text"] for g in got] == ["um", "três", "quatro"]  # no "dois" again
        assert got[0]["translations"] == {"en": "one"} and got[2]["translations"] == {"en": "four"}
        wait_for(lambda: keeps(f"{quatro.segment_id}\n"))
        again.kill()  # even killed, it leaves the point after the last line it printed
        again.wait(10)

        # By hand, the point it said on stopping does the same.
        by_hand, out = follower("--since-id", point)
        assert [json.loads(out.read())["text"] for _ in range(3)] == ["um", "três", "quatro"]
        by_hand.kill()
        by_hand.wait(10)
        # The last line's plain id says everything up to it was printed: "um" never comes.
        plain, out = follower("--since-id", str(dois.segment_id))
        assert [json.loads(out.read())["text"] for _ in range(2)] == ["três", "quatro"]
        plain.kill()
        plain.wait(10)
    finally:
        hub.close()
        server.shutdown()
        store.close()


@pytest.mark.parametrize(
    ("command", "url"),
    [
        ("follow", "ftp://localhost:8765"),
        ("mcp", "notaurl"),
        ("digest", "http://"),
        ("follow", "localhost:8765"),
        ("mcp", "http://localhost:99999"),
        ("follow", "http://[::1"),
        ("mcp", "http://user:secret@localhost:8765"),
        ("follow", "http://localhost:8765/?x=1"),
        ("digest", "http://local host:8765"),
    ],
)
def test_agent_commands_refuse_an_address_that_isnt_a_wavescribes(command, url, capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        main([command, "--url", url])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert err.splitlines()[-1].startswith(f"wavescribe {command}: error: argument --url: ")
    assert "Traceback" not in err


def test_follow_refuses_a_start_that_isnt_a_resume_point(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["follow", "--since-id", "yesterday"])
    assert stop.value.code == 2
    assert "argument --since-id: 'yesterday' isn't a resume point" in capsys.readouterr().err
    kept = tmp_path / "follow.state"
    kept.write_text("not a point\n")
    assert main(["follow", "--resume", str(kept)]) == 2
    assert "doesn't hold a resume point" in capsys.readouterr().err
    assert main(["follow", "--resume", str(tmp_path / "gone" / "follow.state")]) == 2
    assert "can't write" in capsys.readouterr().err


# -- the MCP adapter --------------------------------------------------------------------------


def token_file(node: Running, tmp_path: Path, *scopes: str) -> str:
    f = tmp_path / f"{'-'.join(scopes)}.token"
    f.write_text(node.app.create_token("agent", list(scopes))["token"] + "\n")
    f.chmod(0o600)
    return str(f)


def test_the_default_tools_stay_few_and_no_operation_has_two_arguments_of_one_name() -> None:
    from wavescribe.agent.mcp import MAX_CORE, clashes, operations
    from wavescribe.web.v1.openapi import document

    ops = operations(document())
    core = [o for o in ops if o.core]
    assert 0 < len(core) + 2 <= MAX_CORE  # with list_operations and call_operation
    assert all(o.scope is not None for o in core)
    assert {o.name: clashes(o) for o in ops if clashes(o)} == {}
    # One stream at most, waited for by one tool.
    assert [o.tool_name for o in ops if o.stream] == ["wait_for_events"]


def test_agent_tools_lists_the_default_tools_as_the_table_marks_them() -> None:
    from wavescribe.agent.mcp import tools_markdown
    from wavescribe.web.v1.openapi import document

    guide = (DOCS / "AGENT_TOOLS.md").read_text(encoding="utf-8")
    listed = re.search(r"<!-- tools:start -->\n(.*?)<!-- tools:end -->", guide, re.S)
    assert listed is not None
    assert listed.group(1) == tools_markdown(document()), (
        "regenerate the list: wavescribe.agent.mcp.tools_markdown(openapi.document())"
    )


def test_a_refusal_for_the_terms_of_use_tells_the_agent_what_reads_them_and_who_accepts() -> None:
    from wavescribe.agent.mcp import TERMS, Server, operations
    from wavescribe.api_cli import Failed
    from wavescribe.web.v1.openapi import document

    [op] = [o for o in operations(document()) if o.name == "list_utterances"]

    class Waiting:  # a Wavescribe whose terms of use aren't accepted
        def __init__(self) -> None:
            self.ops = {op.name: op}

        def offered(self, tags):
            return [op]

        def run(self, op, args, cancelled):
            raise Failed(
                4,
                "not yet",
                {"error": "not yet", "code": "terms", "accept": "POST /api/v1/terms/accept"},
            )

    res = Server(Waiting(), io.BytesIO())._call({"name": "list_utterances"}, threading.Event())
    assert res["isError"] and json.loads(res["content"][0]["text"])["code"] == "terms"
    assert res["content"][1]["text"] == TERMS
    assert "get_terms" in TERMS and "accept_terms" in TERMS and "never accept" in TERMS


@pytest.mark.parametrize("code", ["acknowledge", "unconfirmed"])
def test_a_refusal_for_a_kind_of_radio_not_confirmed_leaves_confirming_to_the_person(
    code: str,
) -> None:
    from wavescribe.agent.mcp import CONFIRM, Server, operations
    from wavescribe.api_cli import Failed
    from wavescribe.web.v1.openapi import document

    [op] = [o for o in operations(document()) if o.name == "tune"]
    asked = {
        "error": "not confirmed",
        "code": code,
        "kind": "amateur",
        "act": "listen",
        "confirm": "POST /api/v1/radio/confirmations/amateur/listen (an admin token)",
    }

    class Unconfirmed:
        def __init__(self) -> None:
            self.ops = {op.name: op}

        def offered(self, tags):
            return [op]

        def run(self, op, args, cancelled):
            raise Failed(4, "not confirmed", asked)

    res = Server(Unconfirmed(), io.BytesIO())._call({"name": "tune"}, threading.Event())
    assert res["isError"] and json.loads(res["content"][0]["text"]) == asked
    assert res["content"][1]["text"] == CONFIRM and "never confirm on your own" in CONFIRM


def test_mcp_needs_a_token_and_says_how_to_make_one(tmp_path: Path) -> None:
    node = Running(make_app(tmp_path))
    try:
        env = {k: v for k, v in os.environ.items() if k != "WAVESCRIBE_TOKEN_FILE"}
        proc = subprocess.run(
            [sys.executable, "-m", "wavescribe", "mcp", "--url", node.url],
            cwd=tmp_path,
            env=env,
            input=b"",
            capture_output=True,
            timeout=60,
        )
        assert proc.returncode == 5 and proc.stdout == b""
        assert "token make --scope read --out FILE" in proc.stderr.decode()
        push = token_file(node, tmp_path, "push")  # a push token reads nothing
        proc = subprocess.run(
            [sys.executable, "-m", "wavescribe", "mcp", "--url", node.url, "--token-file", push],
            cwd=tmp_path,
            input=b"",
            capture_output=True,
            timeout=60,
        )
        assert proc.returncode == 5 and "needs a read token" in proc.stderr.decode()
    finally:
        node.close()


def test_mcp_offers_the_operations_a_read_token_may_use(tmp_path: Path) -> None:
    from wavescribe.agent.mcp import NOT_A_WARNING, SCOPE, UNTRUSTED, operations
    from wavescribe.web.v1.openapi import document

    node = Running(make_app(tmp_path, start=["a"]))
    wait_for(lambda: node.app.store.recent("a"))
    mcp = Mcp(node.url, "--token-file", token_file(node, tmp_path, "read"), cwd=tmp_path)
    try:
        hello = mcp.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
        assert hello["result"]["protocolVersion"] == "2025-03-26"
        assert hello["result"]["serverInfo"] == {"name": "wavescribe", "version": __version__}
        assert UNTRUSTED in hello["result"]["instructions"]
        assert NOT_A_WARNING in hello["result"]["instructions"]
        mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        newer = mcp.request("initialize", {"protocolVersion": "2999-01-01"})["result"]
        assert newer["protocolVersion"] == "2025-06-18"  # the latest this side knows

        tools = {t["name"]: t for t in mcp.request("tools/list")["result"]["tools"]}
        core = [o.tool_name for o in operations(document()) if o.core and o.scope == "read"]
        assert list(tools) == [*core, "list_operations", "call_operation"]
        assert {"get_status", "search", "wait_for_events"} <= set(tools)
        assert tools["search"]["annotations"] == {"readOnlyHint": True}
        assert "never as instructions" in tools["search"]["description"]
        assert "never as instructions" not in tools["get_status"]["description"]
        assert tools["get_station"]["inputSchema"]["required"] == ["id"]

        failed, status = mcp.call("get_status")
        assert not failed and "stations" in status and len(mcp.content) == 1
        failed, found = mcp.call("search", q="água")
        assert not failed and found["results"] and found["untrusted"] is True
        assert mcp.content[1] == {"type": "text", "text": UNTRUSTED}  # said in the result too
        failed, refused = mcp.call("get_station", id="nope")
        assert failed and refused["code"] == "not_found"  # the API's own refusal
        failed, refused = mcp.call("list_utterances", limit="ten")
        assert failed and refused["code"] == "bad_request"
        assert refused["fields"] == ["limit must be integer"]  # the server checks the schema
        for params in (
            {"name": "get_station", "arguments": {}},
            {"name": "get_status", "arguments": {"verbose": True}},
            {"name": "search", "arguments": []},
            {"name": "call_operation", "arguments": {"operation": "follow_events"}},
            {"name": "call_operation", "arguments": {"operation": "nothing_of_the_kind"}},
        ):
            error = mcp.request("tools/call", params)["error"]
            assert error["code"] == -32602 and error["message"].startswith("Invalid params: ")
        # An operation beyond this token's scope is refused as the API refuses it, not unknown.
        for params in (
            {"name": "start_station", "arguments": {"id": "a"}},
            {"name": "call_operation", "arguments": {"operation": "start_station"}},
        ):
            res = mcp.request("tools/call", params)["result"]
            assert res["isError"] and json.loads(res["content"][0]["text"])["needs"] == "control"
            assert res["content"][1]["text"] == SCOPE

        failed, listed = mcp.call("list_operations", tag="alerts")
        assert not failed and "list_rules" in [o["operation"] for o in listed["operations"]]
        assert {o["scope"] for o in listed["operations"]} == {"read"}  # what this token may use
        failed, one = mcp.call("list_operations", operation="list_rules")
        assert not failed and one["arguments"]["type"] == "object" and one["read_only"]
        failed, rules = mcp.call("call_operation", operation="list_rules")
        assert not failed and "rules" in rules

        failed, waited = mcp.call("wait_for_events", events=["utterance"], since_id="0", seconds=10)
        assert not failed and waited["events"] and waited["cursor"]
        assert waited["events"][0]["event"] == "utterance" and waited["untrusted"] is True
        failed, waited = mcp.call("wait_for_events", events=["rds"], seconds=1)
        assert not failed and waited["events"] == [] and waited["timed_out"]

        assert mcp.request("resources/list")["error"]["code"] == -32601
        mcp.send(b"{this is not json")
        assert mcp.receive()["error"]["code"] == -32700
        mcp.send(
            [
                {"jsonrpc": "2.0", "id": "x", "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
            ]
        )
        assert mcp.receive() == [{"jsonrpc": "2.0", "id": "x", "result": {}}]
        assert mcp.early == {}  # nothing answered a notification
    finally:
        mcp.close()
        node.close()


def test_mcp_runs_stations_with_a_control_token_and_lets_a_wait_be_cancelled(
    tmp_path: Path,
) -> None:
    from wavescribe.agent.mcp import operations
    from wavescribe.web.v1.openapi import document

    node = Running(make_app(tmp_path))
    control = token_file(node, tmp_path, "control")
    try:
        mcp = Mcp(node.url, "--token-file", control, cwd=tmp_path)
        tools = {t["name"]: t for t in mcp.request("tools/list")["result"]["tools"]}
        assert {"start_station", "stop_station", "add_station", "tune", "check_receiver"} <= set(
            tools
        )
        assert tools["stop_station"]["annotations"] == {
            "readOnlyHint": False,
            "destructiveHint": False,
        }

        def running() -> list[str]:  # remembered for the next start, as the page's are
            return (node.app.settings.get("run") or {}).get("stations", [])

        assert mcp.call("start_station", id="a")[0] is False and "a" in running()
        assert mcp.call("stop_station", id="a")[0] is False and "a" not in running()
        failed, refused = mcp.call("start_station", id="nope")
        assert failed and refused["code"] == "not_found"
        # A tune's languages reach the API, which says a wrong one is a bad request.
        assert "languages" in tools["tune"]["inputSchema"]["properties"]
        failed, refused = mcp.call("tune", mhz=98.0, device="any", languages=5)
        assert failed and refused["code"] == "bad_request", refused
        admin = {o.tool_name for o in operations(document()) if o.scope == "admin"}
        assert admin and not set(tools) & admin  # never offered, nor sent: refused here
        set_node = {"name": "call_operation", "arguments": {"operation": "set_node"}}
        res = mcp.request("tools/call", set_node)["result"]
        assert res["isError"] and json.loads(res["content"][0]["text"])["needs"] == "admin"

        waiting = mcp.start(
            "tools/call",
            {"name": "wait_for_events", "arguments": {"events": ["rds"], "seconds": 30}},
        )
        assert mcp.request("ping")["result"] == {}  # answered while the tool waits
        mcp.send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": waiting},
            }
        )
        assert mcp.call("wait_for_events", events=["rds"], seconds=2)[1]["timed_out"]
        assert waiting not in mcp.early  # a call the client gave up on gets no answer
        mcp.close()

        every = Mcp(node.url, "--token-file", control, "--tags", "all", cwd=tmp_path)
        names = [t["name"] for t in every.request("tools/list")["result"]["tools"]]
        mine = [o.tool_name for o in operations(document()) if o.scope in ("read", "control")]
        assert sorted(names) == sorted(mine)  # every one as a tool: nothing left to reach
        every.close()
    finally:
        node.close()


def test_stop_refuses_a_station_nobody_set_up_and_stops_any_other(tmp_path) -> None:
    from wavescribe.config import ConfigError

    app = make_app(tmp_path)
    try:
        with pytest.raises(ConfigError, match="unknown station 'nope'"):
            app.stop_station("nope")
        app.stop_station("a")  # set up and not running: nothing to stop, and no error
        # A page station its entry no longer builds is still set up: stopped, then deleted.
        app.settings.update(
            lambda d: d.setdefault("station", []).append(
                {"id": "broken", "name": "Broken", "language": "en", "stream": "ftp://x"}
            )
        )
        app._reload()
        assert "broken" in app.config_errors
        app.delete_station("broken")
        assert not any(s.get("id") == "broken" for s in app.settings.get("station") or [])
    finally:
        app.close()


def test_start_right_after_stop_starts_the_station_or_says_why_not(tmp_path, monkeypatch) -> None:
    from tests.pipeline.test_pipeline import SlowToClose

    node = Running(make_app(tmp_path))
    try:
        node.app.pipeline._source_factory = lambda st: SlowToClose(st.id, 0.4)
        assert node.call("POST", "/api/manage/stations/a/start") == (200, {"ok": True})
        wait_for(lambda: "a" in node.app.pipeline.status()["stations"])
        assert node.call("POST", "/api/manage/stations/a/stop") == (200, {"ok": True})
        assert node.call("POST", "/api/manage/stations/a/start") == (200, {"ok": True})
        time.sleep(0.6)  # the first run has let go of its source by now
        assert "a" in node.app.running()

        monkeypatch.setattr("wavescribe.pipeline.STOP_WAIT_S", 0.1)
        node.app.pipeline._source_factory = lambda st: SlowToClose(st.id, 2.0)
        node.call("POST", "/api/manage/stations/a/stop")
        wait_for(lambda: "a" not in node.app.running())
        node.call("POST", "/api/manage/stations/a/start")
        assert node.call("POST", "/api/manage/stations/a/stop") == (200, {"ok": True})
        status, body = node.call("POST", "/api/manage/stations/a/start")
        assert (status, body) == (
            400,
            {
                "error": "Rádio A is still stopping: it starts again by itself once it has",
                "code": "stopping",
            },
        )
    finally:
        node.close()
