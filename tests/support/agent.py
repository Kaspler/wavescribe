# SPDX-License-Identifier: Apache-2.0
"""The agent for the tests: the keys each of its answers carries, lines put in a store, its command
in a process of its own and the MCP client on it, and a token kept in a file."""

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

from tests.support.app import Running
from tests.support.pipeline import result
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
    "listen_first",
    "sidebands",
    "note",
    "wide",
    "hear_note",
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


def stored(store: Store, sid: str, text: str, ago: float = 60.0, **translations: str) -> int:
    r = result(sid, text, time.time() - ago, **translations)
    segment_id = store.add_transcript(r)
    store.add_translations(r)
    assert segment_id is not None
    return segment_id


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


def token_file(node: Running, tmp_path: Path, *scopes: str) -> str:
    f = tmp_path / f"{'-'.join(scopes)}.token"
    f.write_text(node.app.create_token("agent", list(scopes))["token"] + "\n")
    f.chmod(0o600)
    return str(f)
