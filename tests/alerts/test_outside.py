# SPDX-License-Identifier: Apache-2.0
"""Where the assistant's jobs run (outside/): the client against a small fake server that speaks
the common request format, in-process; the key store; the online gate; falling back. No model
program is started and nothing is downloaded."""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import threading
import time
import urllib.request
from dataclasses import replace
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

import pytest

from tests.support.http_server import LocalHTTPServer
from tests.support.pipeline import result, station
from tests.support.wait import wait_for
from wavescribe import platform
from wavescribe.ask import PLAN_SYSTEM, Asker
from wavescribe.outside import manage, programs
from wavescribe.outside.assistant import Assistant, Unavailable
from wavescribe.outside.client import Client, Limits, Refused, Unreachable, scrub, strip_think
from wavescribe.outside.gate import Gate, under
from wavescribe.outside.keys import Keychain, KeyError_, KeyFile, KeyStore, check_key
from wavescribe.outside.source import JobSource, SourceError, check_address, check_job
from wavescribe.radio import bandplan, confirmations
from wavescribe.sound_input import SoundInput
from wavescribe.store import Store

KEY = "sk-test-0123456789abcdefWXYZ"
HOUR = 3600.0


@pytest.fixture(autouse=True)
def _default_policies():
    bandplan.apply_policies()
    yield
    bandplan.apply_policies()


# -- a fake model server ----------------------------------------------------------------------


class Fake:
    """What the fake server answers, and everything it was sent."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.models = ["small-model", "big-model"]
        self.answer = "OK"
        self.plan = json.dumps({"terms": [], "stations": [], "hours": 48})
        self.status = 200
        self.fail_times = 0  # answer 503 this many times first
        self.redirect = False
        self.tags: list[dict[str, Any]] | None = None  # Ollama's own model list, when it is one
        self.echo = False  # a refusal repeats the Authorization header it was sent
        self.lock = threading.Lock()

    def reply_for(self, body: dict[str, Any]) -> str:
        first = body["messages"][0]["content"]
        return self.plan if first == PLAN_SYSTEM else self.answer


def serve(fake: Fake) -> tuple[LocalHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def _send(self, code: int, data: Any, headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(data).encode()
            self.send_response(code)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _record(self, body: Any) -> None:
            with fake.lock:
                fake.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "body": body,
                        "headers": dict(self.headers),
                    }
                )

        def do_GET(self) -> None:
            self._record(None)
            if self.path.endswith("/models"):
                self._send(200, {"object": "list", "data": [{"id": m} for m in fake.models]})
            elif self.path == "/api/version":
                self._send(200, {"version": "9.9.9"})
            elif self.path == "/api/tags" and fake.tags is not None:
                self._send(200, {"models": fake.tags})
            else:
                self._send(404, {"error": "no"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))
            self._record(body)
            if fake.redirect:
                self.send_response(302)
                self.send_header("Location", "http://example.invalid/")
                self.end_headers()
                return
            if fake.fail_times > 0:
                fake.fail_times -= 1
                self._send(503, {"error": {"message": "busy"}})
                return
            if fake.status != 200:
                said = self.headers.get("Authorization", "") if fake.echo else KEY
                self._send(fake.status, {"error": {"message": f"nope {said}"}})
                return
            text = fake.reply_for(body)
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                cut = [text[i : i + 4] for i in range(0, len(text), 4)]
                pieces = ["<think>hm", "m</think>", *cut]
                for p in pieces:
                    chunk = {"choices": [{"delta": {"content": p, "reasoning_content": "secret"}}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                end = {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 3},
                }
                self.wfile.write(f"data: {json.dumps(end)}\n\ndata: [DONE]\n\n".encode())
                return
            self._send(
                200,
                {
                    "choices": [
                        {
                            "message": {"content": text, "reasoning": "secret"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 2},
                },
            )

    server = LocalHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


@pytest.fixture(autouse=True)
def _policies_back_to_the_defaults():
    """A test that lets a kind of radio go online leaves the next one the defaults."""
    yield
    bandplan.apply_policies()


def confirm_send_out(kind: str) -> None:
    """The person confirmed they may let ``kind`` leave this Mac (radio/confirmations.py)."""
    confirmations.CONFIRMED.setdefault(kind, {})["send_out"] = confirmations.Given(1.0, "page")


@pytest.fixture
def fake():
    f = Fake()
    server, base = serve(f)
    f.base = base
    f.port = server.server_address[1]
    yield f
    server.shutdown()
    server.server_close()


def no_sleep(_s: float) -> None:
    pass


# -- a job's source, as written -----------------------------------------------------------------


def test_an_address_is_refused_unless_it_is_a_plain_base_address() -> None:
    ok = check_address("http://127.0.0.1:11434/v1/", source="program", plain_http=False)
    assert ok == "http://127.0.0.1:11434/v1"
    bad = [
        ("ftp://127.0.0.1/v1", "program", False),
        ("http://user:pw@127.0.0.1/v1", "program", False),  # a key goes in its own field
        ("http://127.0.0.1/v1?key=1", "program", False),
        ("http://192.168.1.20:8080/v1", "program", False),  # another computer: https
        ("http://api.example.com/v1", "online", True),  # online: always https
        ("http://127.0.0.1/ v1", "program", False),
    ]
    for address, source, plain in bad:
        with pytest.raises(SourceError):
            check_address(address, source=source, plain_http=plain)
    lan = check_address("http://192.168.1.20:8080/v1", source="program", plain_http=True)
    assert lan.startswith("http://192.168")


def test_where_a_source_runs_as_privacy_sees_it() -> None:
    here = check_job(
        "assistant", {"source": "program", "address": "http://[::1]:1234/v1", "model": "m"}
    )
    other = check_job(
        "assistant", {"source": "program", "address": "https://box.lan/v1", "model": "m"}
    )
    own = check_job(
        "assistant",
        {"source": "program", "address": "https://192.168.1.20/v1", "model": "m", "mine": True},
    )
    online = check_job(
        "assistant", {"source": "online", "address": "https://api.example.com/v1", "model": "m"}
    )
    passing_on = check_job(
        "assistant", {"source": "online", "address": "http://127.0.0.1:4000", "model": "m"}
    )
    assert [s.where for s in (here, other, own, online)] == [
        "program",
        "online",
        "program",
        "online",
    ]
    # Only the wording: all but the program on this Mac leave it, and pass the online gate.
    assert [s.leaves for s in (here, other, own, online, passing_on)] == [
        False,
        True,
        True,
        True,
        True,
    ]
    assert check_job("assistant", None) == JobSource("assistant")
    with pytest.raises(SourceError, match="unknown keys"):
        check_job("assistant", {"source": "online", "key": KEY})  # never in the settings
    with pytest.raises(SourceError, match="model name"):
        check_job("assistant", {"source": "program", "address": "http://127.0.0.1:1/v1"})


# -- the client --------------------------------------------------------------------------------


def test_a_chat_answer_whole_and_streamed_without_the_models_thinking(fake: Fake) -> None:
    client = Client(fake.base, key=KEY, program=programs.program("llamacpp"))
    text, stats = client.chat([{"role": "user", "content": "hi"}], model="small-model")
    assert text == "OK" and stats == {
        "finish_reason": "stop",
        "prompt_tokens": 7,
        "generation_tokens": 2,
    }
    fake.answer = "Water is back on."
    pieces: list[str] = []
    text, stats = client.chat(
        [{"role": "user", "content": "hi"}], model="small-model", on_text=pieces.append
    )
    assert text == "Water is back on." and "".join(pieces) == text  # no <think>, no reasoning
    assert stats["generation_tokens"] == 3 and stats["finish_reason"] == "stop"
    sent = fake.requests[-1]
    assert sent["headers"]["Authorization"] == f"Bearer {KEY}"  # the key: in its header only
    assert sent["body"]["temperature"] == 0 and sent["body"]["stream"] is True
    assert sent["body"]["chat_template_kwargs"] == {"enable_thinking": False}  # the quirk
    assert client.models() == ["small-model", "big-model"]
    assert strip_think("<think>x</think> y") == " y" and strip_think("a <think>") == "a <think>"


def test_a_refusal_never_repeats_the_key_and_a_redirect_is_not_followed(fake: Fake) -> None:
    client = Client(fake.base, key=KEY, sleep=no_sleep)
    fake.status = 401
    with pytest.raises(Refused) as e:
        client.chat([{"role": "user", "content": "hi"}], model="m")
    assert "refused the key" in str(e.value) and KEY not in str(e.value)
    fake.status = 400  # its message repeats the key: it is taken out
    with pytest.raises(Refused) as e:
        client.chat([{"role": "user", "content": "hi"}], model="m")
    assert KEY not in str(e.value)
    fake.status, fake.redirect = 200, True
    with pytest.raises(Refused, match="redirect"):
        client.chat([{"role": "user", "content": "hi"}], model="m")


def test_busy_is_tried_again_then_unreachable(fake: Fake) -> None:
    slept: list[float] = []
    client = Client(fake.base, sleep=slept.append, limits=Limits(retries=2))
    fake.fail_times = 2
    assert client.chat([{"role": "user", "content": "hi"}], model="m")[0] == "OK"
    assert len(slept) == 2
    fake.fail_times = 5
    with pytest.raises(Unreachable, match="busy"):
        client.chat([{"role": "user", "content": "hi"}], model="m")
    with pytest.raises(Unreachable, match="can't be reached"):
        Client("http://127.0.0.1:9/v1", sleep=no_sleep).models()


def test_an_answer_too_big_is_refused(fake: Fake) -> None:
    fake.answer = "x" * 5000
    client = Client(fake.base, limits=Limits(max_bytes=1000))
    with pytest.raises(Refused, match="more than 1000 bytes"):
        client.chat([{"role": "user", "content": "hi"}], model="m")


def test_looking_for_programs_asks_only_this_mac_on_the_listed_ports(fake: Fake) -> None:
    asked: list[tuple[str, int]] = []

    def probe(host: str, port: int):
        asked.append((host, port))
        return {"port": port, "name": "x"} if port == 11434 else None

    found = programs.look(probe)
    assert {h for h, _ in asked} == {"127.0.0.1", "::1"}
    assert sorted({p for _, p in asked}) == [p for p, _ in programs.ports()]
    assert found == [{"port": 11434, "name": "x"}]  # once, though both hosts may answer
    one = programs.probe("127.0.0.1", fake.port)
    assert one is not None and one["models"] == ["small-model", "big-model"]
    assert one["tested"] is False and one["address"] == fake.base
    assert programs.probe("127.0.0.1", 9) is None


# -- the key store ------------------------------------------------------------------------------


def test_a_key_file_is_owner_only_and_for_its_host(tmp_path: Path) -> None:
    keys = KeyStore(KeyFile(tmp_path / "keys"))
    keys.set("assistant", "api.example.com", KEY)
    path = tmp_path / "keys" / "assistant.key"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert keys.get("assistant", "api.example.com") == KEY
    assert KeyStore(KeyFile(tmp_path / "keys")).get("assistant", "other.example.com") is None
    shown = keys.status("assistant", "api.example.com")
    assert shown == {"where": "file", "ends": "WXYZ"} and KEY not in json.dumps(shown)
    os.chmod(path, 0o644)
    with pytest.raises(KeyError_, match="read by others"):
        KeyStore(KeyFile(tmp_path / "keys")).get("assistant", "api.example.com")
    keys.forget("assistant", "api.example.com")
    assert not path.exists()
    for bad in ("", "has space", "quote'd", 'q"', "back\\slash", "x" * 600, "ключ"):
        with pytest.raises(KeyError_):
            check_key(bad)


def test_the_environments_key_is_read_once_taken_out_and_goes_to_the_start_host_only(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("WAVESCRIBE_KEY_ASSISTANT", KEY)
    keys = KeyStore.default(tmp_path, ("assistant",), {"assistant": "api.example.com"})
    assert "WAVESCRIBE_KEY_ASSISTANT" not in os.environ  # no program started inherits it
    assert keys.get("assistant", "api.example.com") == KEY
    assert keys.status("assistant", "api.example.com") == {"where": "environment", "ends": "WXYZ"}
    # The address changed after the start: the new host has no key until one is kept for it.
    assert keys.get("assistant", "attacker.example") is None
    assert keys.status("assistant", "attacker.example") is None
    # No address at the start: the environment's key goes nowhere.
    monkeypatch.setenv("WAVESCRIBE_KEY_ASSISTANT", KEY)
    assert KeyStore.default(tmp_path, ("assistant",)).get("assistant", "api.example.com") is None


def test_the_key_file_is_written_through_a_new_file_no_link_can_stand_in_for(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "keys"
    folder.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("unchanged\n")
    real_open = os.open
    seen: list[tuple[str, int]] = []
    planted: list[Path] = []

    def watching_open(path, flags, *a):
        seen.append((str(path), flags))
        if str(path).endswith(".tmp") and not planted:  # a link put where the new file goes
            planted.append(Path(path))
            os.symlink(elsewhere, path)
        return real_open(path, flags, *a)

    with mock.patch.object(os, "open", watching_open):
        KeyFile(folder).set("assistant", "api.example.com", KEY)
    assert elsewhere.read_text() == "unchanged\n"  # never written through: another name is taken
    assert len(seen) == 2 and all(f & os.O_EXCL and f & os.O_NOFOLLOW for _, f in seen)
    planted[0].unlink()
    assert sorted(p.name for p in folder.iterdir()) == ["assistant.key"]
    assert (folder / "assistant.key").read_text() == f"api.example.com\n{KEY}\n"
    assert stat.S_IMODE((folder / "assistant.key").stat().st_mode) == 0o600


def test_the_keychain_gets_the_key_on_standard_input_never_as_an_argument(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    tool = tmp_path / "security"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps({{'argv': sys.argv[1:], "
        "'stdin': sys.stdin.read() if '-i' in sys.argv else ''}) + '\\n')\n"
        "sys.exit(44 if 'find-generic-password' in sys.argv else 0)\n"
    )
    tool.chmod(0o700)
    chain = Keychain(str(tool))
    chain.set("assistant", "api.example.com", KEY)
    assert chain.get("assistant", "api.example.com") is None  # not found: exit status 44
    chain.forget("assistant", "api.example.com")
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert all(KEY not in " ".join(c["argv"]) for c in calls)
    assert calls[0]["argv"] == ["-i"] and KEY in calls[0]["stdin"]
    assert "assistant@api.example.com" in calls[0]["stdin"]
    # A host only ever reads as a host there: a quote in one would add words to the line.
    for host in ("a'-l'x.example", "a b.example", "a\\b", "a\nb", "a$b"):
        with pytest.raises(KeyError_, match="character a host name doesn't have"):
            KeyStore(chain).set("assistant", host, KEY)
        with pytest.raises(KeyError_):
            chain.set("assistant", host, KEY)
    assert len(log.read_text().splitlines()) == len(calls)  # nothing more was run
    for host in ("192.168.1.20", "fd00::5", "box.local", "fe80::1%en0", "bücher.example"):
        KeyStore(chain).set("assistant", host, KEY)


def test_the_keychain_reads_a_kept_key_and_says_plainly_when_it_keeps_none(
    tmp_path: Path,
) -> None:
    tool = tmp_path / "security"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"if 'find-generic-password' in sys.argv: print({KEY!r}); sys.exit(0)\n"
        "sys.stdin.read()\n"
        "print('security: SecKeychainItemCreateFromContent: error', file=sys.stderr)\n"
        "sys.exit(0)\n"  # exit status 0, but it said error: nothing was kept
    )
    tool.chmod(0o700)
    store = KeyStore(Keychain(str(tool)))
    assert store.get("assistant", "api.example.com") == KEY
    with pytest.raises(KeyError_, match="the Keychain didn't keep the key") as said:
        store.set("assistant", "api.example.com", KEY)
    assert KEY not in str(said.value)


# -- what may go online --------------------------------------------------------------------------


def test_only_broadcast_goes_online_by_default_and_others_only_switched_on_and_confirmed() -> None:
    radio = {
        cls: replace(station(cls), privacy=cls)
        for cls in ("broadcast", "amateur", "utility", "private", "digital")
    }
    gate = bandplan.online_exports(radio.values())
    assert gate.stations == {"broadcast"} and gate.classes == {"broadcast"}
    bandplan.apply_policies({"amateur": {"online": True}})
    # Switched on, but not confirmed for leaving this Mac: still here, even past the clamp.
    assert bandplan.online_exports(radio.values()).stations == {"broadcast"}
    confirm_send_out("amateur")
    assert bandplan.online_exports(radio.values()).stations == {"broadcast", "amateur"}
    # Private and digital radio are no different (nothing is hard-forbidden): a file may switch
    # them on, but they stay here until the person confirms that kind may leave this Mac.
    for cls in ("private", "digital"):
        assert bandplan.check_policies({cls: {"online": True}}, "x") == {cls: {"online": True}}
    bandplan.apply_policies({"private": {"online": True}})  # by hand in a file
    assert "private" not in bandplan.online_exports(radio.values()).stations
    assert not bandplan.may_go_online(radio["private"])
    confirm_send_out("private")
    assert "private" in bandplan.online_exports(radio.values()).stations
    assert bandplan.may_go_online(radio["private"])
    confirmations.CONFIRMED["private"].pop("send_out")  # taken back: here again, at once
    assert not bandplan.may_go_online(radio["private"])
    assert "private" not in bandplan.online_exports(radio.values()).stations


# -- the assistant -------------------------------------------------------------------------------


class BuiltIn:
    model_id = "built-in-llm"

    def __init__(self) -> None:
        self.calls = 0
        self.last_stats = {"prompt_tokens": 1}

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        self.calls += 1
        if on_text:
            on_text("built in")
        return "built in"


class FakePipeline:
    """The pipeline's LLM queue: runs each job at once on a thread, as its translation thread
    would."""

    def __init__(self, llm: Any) -> None:
        self.llm = llm
        self.jobs: list[str] = []

    def request_llm(self, run, name="llm", priority=0.5, station=None, given_up=None, **kw):
        self.jobs.append(name)
        if self.llm is None:
            return False
        threading.Thread(target=run, args=(self.llm,), daemon=True).start()
        return True

    def llm_waiting(self, below):
        return False

    def llm_line(self, run):
        return None

    def llm_spent(self, last_s):
        return {}


def assistant_for(settings: dict, *, built_in=True, stations=(), tmp_path=None, clock=None):
    pipeline = FakePipeline(BuiltIn() if built_in else None)
    keys = KeyStore(KeyFile((tmp_path or Path("/nonexistent")) / "keys"))
    a = Assistant(
        pipeline,
        lambda: settings,
        lambda: list(stations),
        keys,
        has_built_in=lambda: built_in,
        client=lambda base, **kw: Client(base, sleep=no_sleep, **kw),
        **({"clock": clock} if clock else {}),
    )
    return a, pipeline


def run_job(
    a: Assistant, name: str = "ask", station: str | None = None, *, gate: Any = "read"
) -> tuple[Any, Any]:
    """One job, its prompt made under the gate read as it runs (as Ask does), or ``gate``."""
    box: dict[str, Any] = {}
    done = threading.Event()

    def run(llm):
        try:
            llm = under(llm, a.gate() if gate == "read" else gate)
            box["text"] = llm.complete([{"role": "user", "content": "q"}], max_tokens=20)
            box["llm"] = llm
        except Exception as e:  # noqa: BLE001 - the thread's answer or error is what the test reads
            box["error"] = e
        finally:
            done.set()

    assert a.request_llm(run, name, 0.5, station)
    assert done.wait(10)
    return box.get("text"), box.get("error") or box.get("llm")


def program_settings(base: str, **more: Any) -> dict:
    return {
        "jobs": {
            "assistant": {"source": "program", "address": base, "model": "small-model", **more}
        }
    }


def test_built_in_every_job_goes_to_the_pipeline_unchanged() -> None:
    a, pipeline = assistant_for({})
    text, _ = run_job(a)
    assert text == "built in" and pipeline.jobs == ["ask"]
    assert a.status()["state"] == "built_in" and a.gate().exports is None


def test_a_program_on_this_mac_answers_the_jobs_and_says_where(fake: Fake, tmp_path) -> None:
    a, pipeline = assistant_for(program_settings(fake.base), tmp_path=tmp_path)
    text, llm = run_job(a)
    assert text == "OK" and pipeline.jobs == []  # not on the built-in model's queue
    assert llm.model_id == "small-model" and llm.where == "program"
    st = a.status()
    assert st["where"] == "program" and st["online"] is False and st["tested"] is False
    assert st["state"] == "ready" and st["answered"] == 1 and a.gate().exports is None
    assert a.brief() == {
        "assistant": {
            "where": "program",
            "online": False,
            "leaves": False,
            "state": "ready",
            "model": "small-model",
        }
    }
    # A kind of job that isn't the assistant's stays on the built-in model.
    text, _ = run_job(a, "later")
    assert text == "built in" and pipeline.jobs == ["later"]


def test_when_it_fails_the_built_in_model_answers_and_it_is_tried_again_later(tmp_path) -> None:
    now = [1000.0]
    a, _ = assistant_for(
        program_settings("http://127.0.0.1:9/v1"), tmp_path=tmp_path, clock=lambda: now[0]
    )
    text, llm = run_job(a)
    assert text == "built in" and llm.where == "built_in"
    st = a.status()
    assert st["state"] == "on_built_in" and "can't be reached" in st["why"] and st["failed"] == 1
    run_job(a)  # within a minute: straight to the built-in model, not tried again
    assert a.status()["failed"] == 1
    now[0] += 61
    run_job(a)
    assert a.status()["failed"] == 2


def test_without_a_built_in_model_a_failure_says_so(tmp_path) -> None:
    a, _ = assistant_for(
        program_settings("http://127.0.0.1:9/v1"), built_in=False, tmp_path=tmp_path
    )
    _, error = run_job(a)
    assert isinstance(error, Unavailable) and "gave no answer" in str(error)
    assert a.status()["state"] == "not_running"
    b, _ = assistant_for(
        program_settings("http://127.0.0.1:9/v1", fallback="none"), tmp_path=tmp_path
    )
    _, error = run_job(b)
    assert isinstance(error, Unavailable)  # fallback none: never the built-in model


# -- no model could take it: one family with a built-in model that couldn't be loaded ------------

NOT_LOADED = (
    "there wasn't enough free memory to load Test LLM: stop a station or close other programs"
)


class NotLoadedPipeline(FakePipeline):
    """The built-in model is set up but couldn't be loaded: each job is told why at once, and a
    rule check it cost is counted against its station, as the pipeline does."""

    def __init__(self) -> None:
        super().__init__(BuiltIn())
        self.lost: list[str | None] = []

    def request_llm(
        self, run, name="llm", priority=0.5, station=None, given_up=None, *, no_model=None, **kw
    ):
        self.jobs.append(name)
        if name == "llm-rules":
            self.lost.append(station)
        threading.Thread(target=no_model, args=(NOT_LOADED,), daemon=True).start()
        return True

    def lost_rule_check(self, station_id):
        self.lost.append(station_id)


def assistant_not_loaded(settings: dict, tmp_path: Path) -> tuple[Assistant, NotLoadedPipeline]:
    pipeline = NotLoadedPipeline()
    a = Assistant(
        pipeline,
        lambda: settings,
        lambda: [station("a")],
        KeyStore(KeyFile(tmp_path / "keys")),
        has_built_in=lambda: True,
        client=lambda base, **kw: Client(base, sleep=no_sleep, **kw),
    )
    return a, pipeline


def asked(a: Assistant, tmp_path: Path) -> dict:
    from tests.support.ask import stocked_store
    from tests.support.digest import STATIONS

    events: list[tuple[str, dict]] = []
    done = threading.Event()

    def emit(name: str, data: dict) -> None:
        events.append((name, data))
        if name in ("error", "done"):
            done.set()

    store = stocked_store(tmp_path)
    try:
        assert Asker(store, list(STATIONS), a.request_llm).ask("water?", [], emit)
        assert done.wait(10)
    finally:
        store.close()
    name, data = events[-1]
    assert name == "error"
    return data


def test_a_question_no_model_could_take_says_why_as_one_not_loaded_does(tmp_path) -> None:
    # Where the assistant runs failed, and the built-in model it falls back to isn't loaded.
    a, _ = assistant_not_loaded(program_settings("http://127.0.0.1:9/v1"), tmp_path)
    began = time.monotonic()
    data = asked(a, tmp_path)
    assert time.monotonic() - began < 8  # told at once, not after the built-in model's wait
    assert data["code"] == "no_model"
    assert data["error"].startswith(f"The question couldn't be answered. T{NOT_LOADED[1:]}")
    # With no falling back: the source's own failure, in the same shape, with what to do.
    b, pipeline = assistant_not_loaded(
        program_settings("http://127.0.0.1:9/v1", fallback="none"), tmp_path
    )
    data = asked(b, tmp_path / "b")
    assert data["code"] == "no_model" and pipeline.jobs == []
    assert data["error"].startswith(
        "The question couldn't be answered. The assistant's model at 127.0.0.1 gave no answer: "
    )
    assert data["error"].endswith("; check that it is running, or change where the assistant runs.")


@pytest.mark.parametrize("fallback", ["built_in", "none"])
def test_a_rule_check_no_model_could_take_is_counted_once(tmp_path, fallback) -> None:
    from wavescribe.rules import LlmRule
    from wavescribe.rules.llm import LlmRuleChecker

    a, pipeline = assistant_not_loaded(
        program_settings("http://127.0.0.1:9/v1", fallback=fallback), tmp_path
    )
    rules = [LlmRule("evacuation", "they tell people to leave an area", "high")]
    checker = LlmRuleChecker(
        lambda: rules,
        a.request_llm,
        lambda r, hits: None,
        interval_s=30,
        max_chars=200,
        clock=lambda: 0.0,
        timer=False,
        has_llm=lambda: True,
    )
    checker.on_transcript(result("a", "Os moradores devem sair da zona.", 100.0))
    checker.flush("a")
    wait_for(lambda: checker.status()["error"])
    said = NOT_LOADED if fallback == "built_in" else "the assistant's model at 127.0.0.1"
    assert checker.status()["error"].startswith(f"rules in words couldn't be checked: {said}")
    time.sleep(0.2)  # nothing else counts it
    assert pipeline.lost == ["a"]  # a possibly missed alert, counted once


def test_a_keyword_check_a_summary_and_suggestions_say_it_as_one_not_loaded_does(tmp_path) -> None:
    from tests.support.alerts import rule as keyword_rule
    from tests.support.digest import NOW, STATIONS, talk
    from wavescribe.digest.answer import NoModel
    from wavescribe.digest.calls import model_of
    from wavescribe.digest.digester import Digester
    from wavescribe.rules import Hit, suggest
    from wavescribe.rules.llm import LlmRuleChecker

    a, _ = assistant_not_loaded(
        program_settings("http://127.0.0.1:9/v1", fallback="none"), tmp_path
    )
    said = "the assistant's model at 127.0.0.1 gave no answer: "
    # A keyword hit's check: unanswered at once, as no_model, with why.
    handed: list = []
    checker = LlmRuleChecker(
        lambda: [],
        a.request_llm,
        lambda r, hits: handed.extend(hits),
        timer=False,
        has_llm=lambda: True,
    )
    checker.verify_timeout_s = 60.0
    hit = Hit("bridge", "high", ["puente cerrado"], [], [], again=True)
    checker.verify(
        result("a", "El puente cerrado desde ayer.", 1.0, "es-ES"), hit, keyword_rule("announce")
    )
    wait_for(lambda: handed)
    assert checker.status()["verify"]["not_run"]["no_model"] == 1
    assert handed[0].reason.startswith(f"not checked by the LLM: {said}")
    # A summary: no_model, as for a model that couldn't be loaded.
    store = Store(tmp_path / "w.db")
    talk(store, "a", NOW - 50 * 60, NOW)
    d = Digester(store, lambda: STATIONS, home=lambda: "en", clock=lambda: NOW, **model_of(a))
    with pytest.raises(NoModel) as e:
        d.run(d.request({"minutes": 60, "language": "en"}))
    assert str(e.value).startswith(f"the digest couldn't be made. {said[:1].upper()}{said[1:]}")
    store.close()
    # Suggested words: each language says why, as no_model.
    out = suggest.suggest(
        lambda run, **how: a.request_llm(run, "suggest", 0.4, **how), ["bridge closed"], ["de"]
    )
    assert out["languages"]["de"]["why"] == "no_model"
    assert out["languages"]["de"]["message"].startswith(said)


def online_settings(base: str) -> dict:
    # An online service's address, served by the fake server on this machine: the test
    # writes the settings as they would be after check_job, which only https would pass.
    return {"jobs": {"assistant": {"source": "online", "address": base, "model": "small-model"}}}


def test_online_a_rule_check_of_radio_that_may_not_go_stays_here(fake: Fake, tmp_path) -> None:
    ham = replace(station("ham"), privacy="amateur")
    fm = station("fm")
    a, pipeline = assistant_for(online_settings(fake.base), stations=(ham, fm), tmp_path=tmp_path)
    assert a.source().online and a.gate().exports.stations == {"fm"}
    text, _ = run_job(a, "llm-rules", "ham")
    assert text == "built in" and pipeline.jobs == ["llm-rules"]
    text, _ = run_job(a, "verify", "fm")
    assert text == "OK" and fake.requests
    alone, _ = assistant_for(
        online_settings(fake.base), stations=(ham,), built_in=False, tmp_path=tmp_path
    )
    assert alone.request_llm(lambda llm: None, "llm-rules", 0.5, "ham") is False
    assert alone.status()["kept_here"] == 1


def test_online_a_microphone_s_words_stay_here_until_it_is_let_out(fake: Fake, tmp_path) -> None:
    """A station on a microphone hears the room: no job sends what it wrote down to a model that
    runs elsewhere (a rule check, an alert's check, Ask, a digest), broadcast radio's kind or
    not, until the person lets it out. The stand-in model online writes down all it was sent."""
    desk = replace(station("desk"), input=SoundInput("Desk Microphone", "microphone"))
    out = replace(desk, microphone_out=True)
    assert not bandplan.may_go_online(desk) and bandplan.may_go_online(out)
    for kind in ("llm-rules", "verify"):
        a, pipeline = assistant_for(online_settings(fake.base), stations=(desk,), tmp_path=tmp_path)
        text, _ = run_job(a, kind, "desk")
        assert text == "built in" and pipeline.jobs == [kind], kind
        assert a.gate().exports.stations == frozenset()  # Ask and digests leave it out too
    assert not [r for r in fake.requests if r["method"] == "POST"]  # nothing was sent
    a, _ = assistant_for(online_settings(fake.base), stations=(out,), tmp_path=tmp_path)
    assert run_job(a, "verify", "desk")[0] == "OK" and a.gate().exports.stations == {"desk"}


def stored(store: Store, st, text: str, t: float, en: str) -> None:
    r = result(st.id, text, t)
    r = replace(r, station=st)
    store.add_transcript(r)
    r.translations["en"] = en
    store.add_translations(r)


def test_online_no_request_carries_radio_that_may_not_go_and_never_the_key(
    fake: Fake, tmp_path: Path, caplog
) -> None:
    now = time.time()
    fm = replace(station("fm"), name="Station One")
    ham = replace(station("ham"), name="Ham Repeater", privacy="amateur")
    pmr = replace(station("pmr"), name="Private Channel", privacy="private")
    store = Store(tmp_path / "w.db")
    stored(store, fm, "Corte de água amanhã no centro", now - HOUR, "Water cut tomorrow")
    stored(store, ham, "Estrada cortada junto à ponte", now - HOUR, "Road closed by the bridge")
    stored(store, pmr, "Encontro às cinco no armazém", now - HOUR, "Meet at five at the store")
    a, _ = assistant_for(online_settings(fake.base), stations=(fm, ham, pmr), tmp_path=tmp_path)
    a.keys.set("assistant", "127.0.0.1", KEY)
    fake.plan = json.dumps({"terms": [], "stations": ["fm", "ham", "pmr"], "hours": 48})
    fake.answer = "Water cut tomorrow [1]."
    asker = Asker(store, [fm, ham, pmr], a.request_llm, gate=a.gate)
    events: list[tuple[str, dict]] = []
    done = threading.Event()

    def emit(name: str, data: dict) -> None:
        events.append((name, data))
        if name in ("done", "error"):
            done.set()

    caplog.set_level(logging.DEBUG)
    asker.ask("What happened?", [("Earlier?", "The road by the bridge was closed.")], emit)
    assert done.wait(10)
    finished = dict(events)["done"]
    assert finished["where"] == "online" and finished["online"] is True
    assert (finished["place"], finished["place_words"], finished["leaves"]) == (
        "online",
        "online",
        True,
    )
    assert finished["left_out"] == ["ham", "pmr"]
    sent = json.dumps([r["body"] for r in fake.requests], ensure_ascii=False)
    assert "Corte de água" in sent or "Water cut" in sent  # broadcast goes
    for words in (
        "Estrada",
        "Road closed",
        "Ham Repeater",
        "Encontro",
        "Meet at five",
        "Private Channel",
        "bridge",
    ):
        assert words not in sent, words
    assert all(
        r["headers"].get("Authorization") == f"Bearer {KEY}"
        for r in fake.requests
        if r["method"] == "POST"
    )
    assert KEY not in sent
    assert KEY not in caplog.text
    assert KEY not in json.dumps(a.status())


def test_a_digest_online_leaves_out_radio_that_may_not_go(fake: Fake, tmp_path: Path) -> None:
    from wavescribe.digest.calls import model_of
    from wavescribe.digest.digester import Digester
    from wavescribe.digest.request import Request

    now = time.time()
    fm = replace(station("fm"), name="Station One")
    ham = replace(station("ham"), name="Ham Repeater", privacy="amateur")
    store = Store(tmp_path / "w.db")
    stored(store, fm, "Corte de água amanhã no centro", now - 600, "Water cut tomorrow")
    stored(store, ham, "Estrada cortada junto à ponte", now - 600, "Road closed by the bridge")
    a, _ = assistant_for(online_settings(fake.base), stations=(fm, ham), tmp_path=tmp_path)
    fake.answer = "- Water will be cut tomorrow [1]."
    digester = Digester(store, lambda: [fm, ham], gate=a.gate, **model_of(a))
    made = digester.run(Request("digest", ("fm", "ham"), now - HOUR, now, "en"), timeout=30)
    sent = json.dumps([r["body"] for r in fake.requests], ensure_ascii=False)
    assert "Estrada" not in sent and "Road closed" not in sent and "Ham Repeater" not in sent
    assert made.unread == {"ham": "its kind of radio isn't sent online"}
    out = made.payload()
    assert out["where"] == "online" and out["counts"]["kept_here"] == 1
    assert "online" in (out["notice"] or "")


# -- the control centre --------------------------------------------------------------------------


class Node:
    """A running Wavescribe, asked through /api/v1 with an admin token, as the person setting
    where the jobs run would be."""

    def __init__(self, tmp_path: Path) -> None:
        from tests.support.app import Running, make_app

        self.running = Running(make_app(tmp_path))
        self.app = self.running.app
        self.admin = self.app.create_token("t", ["admin"])["token"]

    def close(self) -> None:
        self.running.close()


@pytest.fixture
def node(tmp_path: Path):
    n = Node(tmp_path)
    yield n
    n.close()


def call(node: Node, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    return v1(node.running, method, path, node.admin, body)


def confirmed(node: Node, kind: str) -> None:
    """The person confirms they may let ``kind`` leave this Mac, by its own call."""
    assert call(node, "POST", f"/radio/confirmations/{kind}/send_out")[0] == 200


def test_the_control_centre_sets_a_source_keeps_a_key_write_only_and_tests_it(
    fake: Fake, node: Node, caplog
) -> None:
    caplog.set_level(logging.INFO)
    app = node
    status, out = call(app, "GET", "/jobs")
    assert status == 200 and out["jobs"]["assistant"]["where"] == "built_in"
    assert out["classes"]["broadcast"]["online"] is True and not out["classes"]["amateur"]["online"]
    assert {p["id"] for p in out["programs"]} >= {"ollama", "lmstudio", "llamacpp", "generic"}
    status, out = call(
        app,
        "POST",
        "/jobs/assistant",
        {"source": "online", "address": "http://api.example.com/v1", "model": "m"},
    )
    assert status == 400 and out["code"] == "bad_source" and "https" in out["error"]
    status, out = call(app, "POST", "/jobs/assistant/key", {"key": KEY})
    assert status == 409 and out["code"] == "no_source"  # built in: no host to keep it for
    fake.tags = [{"name": "small-model:latest", "model": "small-model:latest"}]  # runs it here
    status, out = call(
        app,
        "POST",
        "/jobs/assistant",
        {"source": "program", "address": fake.base, "model": "small-model", "program": "ollama"},
    )
    assert status == 200 and out["where"] == "program" and out["program_name"] == "Ollama"
    assert "key" not in node.app.settings.path.read_text().lower()
    status, out = call(app, "POST", "/jobs/assistant/key", {"key": KEY})
    assert status == 200 and out == {"key": {"where": "file", "ends": "WXYZ"}}
    status, out = call(app, "GET", "/jobs")
    assert KEY not in json.dumps(out) and out["jobs"]["assistant"]["key"]["ends"] == "WXYZ"
    status, out = call(app, "POST", "/jobs/assistant/test")
    assert status == 200 and out["ok"] and out["model_listed"] and out["answer"] == "OK"
    assert fake.requests[-1]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert "Reply with the word OK" in json.dumps(fake.requests[-1]["body"])  # no radio text
    status, out = call(app, "DELETE", "/jobs/assistant/key")
    assert status == 200 and out == {"key": None}
    assert KEY not in caplog.text and "job_source_set" in caplog.text


def test_a_kind_of_radio_goes_online_only_by_its_own_switch(node: Node) -> None:
    app = node
    confirmed(app, "amateur")
    status, out = call(app, "POST", "/online/amateur", {"on": True})
    assert status == 200 and out["classes"]["amateur"]["online"]
    assert "responsibility" in out["warning"]
    for cls, (status_is, code) in (("broadcast", (409, "fixed")), ("pager", (404, "not_found"))):
        status, out = call(app, "POST", f"/online/{cls}", {"on": True})
        assert (status, out["code"]) == (status_is, code), cls
    status, out = call(app, "POST", "/online/amateur", {"on": False})
    assert status == 200 and not out["classes"]["amateur"]["online"] and "warning" not in out


def test_nothing_goes_to_another_computer_before_the_terms_are_accepted(
    fake: Fake, tmp_path: Path, monkeypatch
) -> None:
    from wavescribe import terms

    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.setattr(terms, "terms_needed", lambda action, **kw: action == "send" or None)
    online = online_settings("https://localhost.invalid/v1")  # never asked
    a, _ = assistant_for(online, tmp_path=tmp_path)
    text, llm = run_job(a)
    assert text == "built in" and llm.where == "built_in" and not fake.requests
    assert a.status()["why"] == "the terms of use aren't accepted yet"
    assert a.test() == {
        "where": "online",
        "host": "localhost.invalid",
        "model": "small-model",
        "remote": False,
        "ok": False,
        "code": "terms",
        "error": "the terms of use aren't accepted yet",
    }
    here, _ = assistant_for(program_settings(fake.base), tmp_path=tmp_path)
    assert run_job(here)[0] == "OK"  # a program on this Mac: nothing leaves it


# -- the API for programs and the agent tools -------------------------------------------------


def v1(node, method: str, path: str, token: str | None = None, body=None):
    import http.client

    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    conn.request(
        method, f"/api/v1{path}", json.dumps(body).encode() if body is not None else None, headers
    )
    resp = conn.getresponse()
    out = resp.read()
    return resp.status, json.loads(out) if out else None


def test_v1_reads_with_read_sets_with_control_and_keys_and_classes_with_admin(
    fake: Fake, tmp_path: Path, caplog
) -> None:
    from tests.support.app import Running, make_app

    caplog.set_level(logging.INFO)
    node = Running(make_app(tmp_path))
    try:
        read, control, admin = (
            node.app.create_token("t", [s])["token"] for s in ("read", "control", "admin")
        )
        assert v1(node, "GET", "/jobs", read)[0] == 200
        source = {"source": "program", "address": fake.base, "model": "small-model"}
        status, out = v1(node, "POST", "/jobs/assistant", control, source)
        assert (status, out["needs"]) == (403, "admin")  # it decides where radio text goes
        status, out = v1(node, "POST", "/jobs/assistant", admin, source)
        assert status == 200 and out["where"] == "program"
        status, out = v1(node, "POST", "/jobs/assistant/test", control)
        assert status == 200 and out["ok"]
        status, out = v1(node, "POST", "/jobs/assistant/key", control, {"key": KEY})
        assert (status, out["needs"]) == (403, "admin")
        status, out = v1(node, "POST", "/jobs/assistant/key", admin, {"key": KEY})
        assert status == 200 and out == {"key": {"where": "file", "ends": "WXYZ"}}
        assert KEY not in json.dumps(v1(node, "GET", "/jobs", admin)[1])
        status, out = v1(node, "POST", "/online/amateur", control, {"on": True})
        assert (status, out["needs"]) == (403, "admin")
        status, out = v1(node, "POST", "/online/amateur", admin, {"on": True})
        assert (status, out["code"], out["act"]) == (409, "unconfirmed", "send_out")
        assert out["says"] == confirmations.says("amateur", "send_out")
        assert "/radio/confirmations/amateur/send_out" in out["confirm"]
        status, _ = v1(node, "POST", "/radio/confirmations/amateur/send_out", admin)
        assert status == 200  # the person's own call, never a side effect of the switch
        status, out = v1(node, "POST", "/online/amateur", admin, {"on": True})
        assert status == 200 and out["classes"]["amateur"]["online"] and out["warning"]
        status, out = v1(node, "POST", "/online/private", admin, {"on": True})
        assert (status, out["code"], out["act"]) == (409, "unconfirmed", "send_out")
        # Not through the policy of what is kept: the online switch is its own call.
        status, out = v1(node, "POST", "/radio/policy/utility", admin, {"online": True})
        assert (status, out["code"]) == (409, "own_switch")
        assert KEY not in caplog.text
        assert "act=job_key" in caplog.text and "act=job_source" in caplog.text
    finally:
        node.close()


def test_no_agent_tool_takes_a_key_and_the_cli_takes_it_only_from_stdin(monkeypatch) -> None:
    from wavescribe import api_cli
    from wavescribe.agent import mcp
    from wavescribe.web.v1 import ROUTES, openapi

    doc = json.loads(openapi.text())
    ops = {o.name: o for o in mcp.operations(doc)}
    assert ops["set_job_key"].secret and not ops["set_job"].secret
    monkeypatch.setattr(
        mcp,
        "send",
        lambda url, method, path, token, body: (
            {"grants": ["read", "control", "admin"]} if path == "/" else doc
        ),
    )
    session = mcp.Session("http://unused", "t")
    session.start()  # an admin token: still no operation that takes a key
    assert "set_job_key" not in session.ops and "set_online_class" in session.ops
    assert "forget_job_key" in session.ops
    read = mcp.Session("http://unused", "t")
    monkeypatch.setattr(
        mcp,
        "send",
        lambda url, method, path, token, body: {"grants": ["read"]} if path == "/" else doc,
    )
    read.start()  # a read token: named as beyond it, but never the call that takes a key
    assert "set_job" in read.beyond and "set_job_key" not in read.beyond
    assert not ops["set_online_class"].core and not ops["set_job"].core
    key_route = next(r for r in ROUTES if r.name == "set_job_key")
    parser = api_cli.operation_parser(key_route)
    assert "--key" not in parser.format_help()
    ns = parser.parse_args(["assistant", "--body", json.dumps({"key": KEY})])
    with pytest.raises(api_cli.Failed, match="from stdin"):
        api_cli.request_for(key_route, ns)


# -- what the security read found -------------------------------------------------------------


def outcome(a: Assistant, name: str, station: str | None, content: str) -> dict[str, Any]:
    """Queue a job whose prompt is ``content`` and return a box that fills when it has run."""
    box: dict[str, Any] = {"done": threading.Event()}

    def run(llm):
        try:
            box["text"] = llm.complete([{"role": "user", "content": content}], max_tokens=20)
        except Exception as e:  # noqa: BLE001 - the thread's answer or error is what the test reads
            box["error"] = e
        finally:
            box["done"].set()

    assert a.request_llm(run, name, 0.5, station)
    return box


def posted(fake: Fake) -> str:
    """What chat requests carried, as one text ("" when none was made)."""
    bodies = [r["body"] for r in fake.requests if r["method"] == "POST"]
    return json.dumps(bodies, ensure_ascii=False) if bodies else ""


def test_a_rule_check_queued_for_this_mac_isnt_sent_online_after_a_switch(
    fake: Fake, tmp_path: Path
) -> None:
    pmr = replace(station("pmr"), name="Private Channel", privacy="private")
    settings = program_settings(fake.base)
    a, _ = assistant_for(settings, stations=(pmr,), built_in=False, tmp_path=tmp_path)
    busy = threading.Event()
    assert a.request_llm(lambda llm: busy.wait(5), "llm-rules", 0.5, "pmr")  # holds the thread
    box = outcome(a, "llm-rules", "pmr", "PMR SECRET WORDS")  # queued for the program here
    settings["jobs"]["assistant"] = online_settings(fake.base)["jobs"]["assistant"]  # by hand
    busy.set()
    assert box["done"].wait(10)
    assert isinstance(box.get("error"), Unavailable) and "PMR SECRET" not in posted(fake)
    assert a.status()["held"] == 1 and a.status()["kept_here"] == 1


def test_a_prompt_made_for_this_mac_or_without_a_gate_isnt_sent_after_a_switch(
    fake: Fake, tmp_path: Path
) -> None:
    settings: dict[str, Any] = {}
    a, _ = assistant_for(settings, tmp_path=tmp_path)
    made_here = a.gate()  # built in: a prompt may hold all the built-in model reads
    settings.update(online_settings(fake.base))
    assert run_job(a, "digest", gate=made_here)[0] == "built in" and not posted(fake)
    assert run_job(a, "ask", gate=None)[0] == "built in" and not posted(fake)
    assert a.status()["held"] == 2
    assert run_job(a, "ask")[0] == "OK"  # made under the gate as it is now: it goes


def test_turning_a_kind_of_radio_off_holds_prompts_made_while_it_was_on(
    fake: Fake, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    ham = replace(station("ham"), privacy="amateur")
    node = Node(tmp_path)
    request.addfinalizer(node.close)
    app = node.app
    app.settings.update(lambda d: d.update(online_settings(fake.base)))
    app.assistant._stations = lambda: [ham, station("fm")]
    # The built-in model a job falls back to: a stand-in that answers "built in".
    app.assistant._pipeline = FakePipeline(BuiltIn())
    app.assistant._has_built_in = lambda: True
    confirmed(node, "amateur")
    assert call(node, "POST", "/online/amateur", {"on": True})[0] == 200
    with_ham = app.assistant.gate()
    assert with_ham.exports.stations == {"ham", "fm"}
    assert call(node, "POST", "/online/amateur", {"on": False})[0] == 200  # the switch: a change
    assert run_job(app.assistant, "digest", gate=with_ham)[0] == "built in" and not posted(fake)
    # Turned off some other way (no change counted): what may go online now is narrower.
    assert call(node, "POST", "/online/amateur", {"on": True})[0] == 200
    with_ham = app.assistant.gate()
    app.radio.set_policy("amateur", {"online": False}, online=True)
    assert run_job(app.assistant, "digest", gate=with_ham)[0] == "built in" and not posted(fake)
    assert app.assistant.status()["held"] == 2


def test_mine_is_for_an_address_on_your_network_and_changes_only_the_wording(
    tmp_path: Path,
) -> None:
    def mine(address: str, source: str = "program") -> JobSource:
        return check_job(
            "assistant", {"source": source, "address": address, "model": "m", "mine": True}
        )

    for address, source in (
        ("https://203.0.113.7/v1", "program"),
        ("https://box.example.com/v1", "program"),
        ("https://192.168.1.20/v1", "online"),
    ):
        with pytest.raises(SourceError, match="own network"):
            mine(address, source)
    for address in (
        "https://10.0.0.5/v1",
        "https://172.20.1.1/v1",
        "https://192.168.1.20/v1",
        "https://[fd00::5]/v1",
        "https://169.254.3.4/v1",
        "https://nas.local/v1",
    ):
        assert mine(address).where == "program" and mine(address).leaves, address
    # Written by hand on a public address, it is online.
    assert JobSource("assistant", "program", "https://203.0.113.7/v1", "m", mine=True).online
    # What it is sent is what may go online: private radio stays here.
    pmr, fm = replace(station("pmr"), privacy="private"), station("fm")
    own = {
        "jobs": {
            "assistant": {
                "source": "program",
                "address": "https://192.168.1.20/v1",
                "model": "m",
                "mine": True,
            }
        }
    }
    a, pipeline = assistant_for(own, stations=(pmr, fm), tmp_path=tmp_path)
    assert a.status()["where"] == "program" and a.status()["leaves"] is True
    assert a.gate().exports.stations == {"fm"}
    assert run_job(a, "llm-rules", "pmr")[0] == "built in" and pipeline.jobs == ["llm-rules"]


def test_plain_http_only_on_your_network_never_with_a_key_and_never_through_a_proxy(
    monkeypatch,
) -> None:
    with pytest.raises(SourceError, match="own network"):
        check_address("http://203.0.113.7:11434/v1", source="program", plain_http=True)
    for address in (
        "http://192.168.1.20:8080/v1",
        "http://[fd00::5]:8080/v1",
        "http://box.local:8080/v1",
    ):
        check_address(address, source="program", plain_http=True)
    assert Client("http://192.168.1.20:8080/v1", key=KEY)._key is None
    assert Client("http://127.0.0.1:8080/v1", key=KEY)._key == KEY
    assert Client("https://api.example.com/v1", key=KEY)._key == KEY
    # The scheme's case changes nothing: plain http is plain however it is typed.
    typed = check_address("HTTP://192.168.1.20:8080/v1", source="program", plain_http=True)
    assert typed == "http://192.168.1.20:8080/v1"
    assert Client("HTTP://192.168.1.20:8080/v1", key=KEY)._key is None
    source = check_job(
        "assistant",
        {
            "source": "program",
            "address": "Http://192.168.1.20/v1",
            "model": "m",
            "plain_http": True,
        },
    )
    assert source.plain
    with pytest.raises(SourceError, match="online service needs https"):
        check_address("HTTP://api.example.com/v1", source="online", plain_http=True)

    monkeypatch.setenv("http_proxy", "http://proxy.invalid:3128")
    monkeypatch.setenv("https_proxy", "http://proxy.invalid:3128")

    def proxied(c: Client) -> bool:
        return any(isinstance(h, urllib.request.ProxyHandler) for h in c._opener.handlers)

    assert not proxied(Client("http://192.168.1.20:8080/v1"))
    assert not proxied(Client("http://127.0.0.1:8080/v1"))
    assert proxied(Client("https://api.example.com/v1"))  # https: the system's proxy


def test_setting_plain_http_says_so_and_the_log_names_mine_and_plain_http(
    node: Node, caplog
) -> None:
    caplog.set_level(logging.INFO)
    app = node
    status, out = call(
        app,
        "POST",
        "/jobs/assistant",
        {
            "source": "program",
            "address": "http://192.168.1.20:8080/v1",
            "model": "m",
            "plain_http": True,
            "mine": True,
        },
    )
    assert status == 200 and "no key is sent" in out["warning"]
    line = next(r for r in caplog.records if r.getMessage() == "job_source_set")
    assert line.fields["mine"] is True and line.fields["plain_http"] is True


def test_an_error_never_repeats_a_piece_of_the_key(fake: Fake) -> None:
    long_key = "sk-proj-" + "A1b2C3d4" * 20
    fake.status, fake.echo = 400, True
    with pytest.raises(Refused) as e:
        Client(fake.base, key=long_key, sleep=no_sleep).chat(
            [{"role": "user", "content": "q"}], model="m"
        )
    text = str(e.value)
    assert "refused the request" in text
    assert not any(long_key[i : i + 8] in text for i in range(len(long_key) - 7)), text
    cut = scrub(f"invalid key {long_key[:30]}… for project", long_key)
    assert cut == "invalid key …… for project"


def test_a_stream_is_read_in_bounded_pieces_and_an_answer_has_a_deadline_in_all() -> None:
    wrote: list[int] = []
    finished = threading.Event()

    class Endless(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self.send_response(200)
            self.end_headers()
            try:
                if body.get("stream"):
                    for _ in range(20):  # 20 MB with no line end
                        self.wfile.write(b"x" * (1 << 20))
                        wrote.append(1)
                else:
                    for _ in range(200):  # a byte at a time, for four seconds
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.02)
            except OSError:
                pass
            finally:
                finished.set()

    server = LocalHTTPServer(("127.0.0.1", 0), Endless)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    q = [{"role": "user", "content": "q"}]
    try:
        with pytest.raises(Refused, match="line longer"):
            Client(base, sleep=no_sleep).chat(q, model="m", on_text=lambda t: None)
        assert finished.wait(10) and len(wrote) < 8  # it stopped reading: the rest wasn't sent
        t0 = time.monotonic()
        with pytest.raises(Unreachable, match="longer than"):
            Client(base, limits=Limits(answer_s=0.5, retries=0), sleep=no_sleep).chat(q, model="m")
        assert time.monotonic() - t0 < 3
    finally:
        server.shutdown()
        server.server_close()


def test_a_model_the_program_runs_elsewhere_counts_as_online(fake: Fake, tmp_path: Path) -> None:
    for name in ("gemma4:cloud", "gpt-oss:120b-cloud"):
        src = check_job(
            "assistant",
            {
                "source": "program",
                "address": "http://127.0.0.1:11434/v1",
                "model": name,
                "program": "ollama",
            },
        )
        assert src.where == "online" and src.leaves, name
    fake.tags = [
        {
            "name": "small-model:latest",
            "model": "small-model:latest",
            "remote_model": "small-model",
            "remote_host": "https://cloud.example:443",
        }
    ]
    pmr, fm = replace(station("pmr"), privacy="private"), station("fm")
    a, pipeline = assistant_for(
        program_settings(fake.base, program="ollama"), stations=(pmr, fm), tmp_path=tmp_path
    )
    # Until the program says the model runs here, it counts as online: the gate is online's.
    unconfirmed = f"couldn't confirm this model runs on this {platform.MACHINE}"
    assert a.status()["remote_why"] == unconfirmed
    assert a.gate().exports.stations == {"fm"}
    assert run_job(a, "llm-rules", "pmr")[0] == "built in" and not posted(fake)
    text, llm = run_job(a)  # its list is asked first; the prompt goes under the online gate
    assert text == "OK" and llm.where == "online"
    st = a.status()
    assert st["where"] == "online" and st["leaves"] and st["remote"] and st["place"] == "online"
    assert st["remote_why"] == "the program says it runs this model elsewhere"
    assert a.gate().exports.stations == {"fm"}
    assert run_job(a, "llm-rules", "pmr")[0] == "built in" and pipeline.jobs[-1] == "llm-rules"
    # A model it runs here: a program on this Mac.
    fake.tags = [{"name": "small-model:latest", "model": "small-model:latest"}]
    b, _ = assistant_for(program_settings(fake.base, program="ollama"), tmp_path=tmp_path)
    assert run_job(b)[0] == "OK" and b.status()["where"] == "program"


def test_a_keyword_check_names_its_station_so_it_can_go_online() -> None:
    from tests.support.alerts import Verifier
    from tests.support.alerts import rule as verify_rule

    v = Verifier("yes")
    seen: list[tuple[str, str | None]] = []
    real = v.submit

    def submit(run, name, priority, station=None, **how):
        seen.append((name, station))
        return real(run, name, priority, station, **how)

    v.checker._submit = submit
    v.verify(verify_rule())
    assert seen == [("verify", "a")]


def test_a_token_is_refused_when_no_wavescribe_answers_and_no_file_is_touched(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A token is for a running Wavescribe, which judges its scope: with none answering, the
    command says so and changes nothing here, never falling back to this home's files, whether
    the token was given or taken from the environment, which the sentence names."""
    import argparse

    from wavescribe.agent import TOKEN_ENV, home_cli
    from wavescribe.invocation import typed
    from wavescribe.outside.cli import add_parser

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.setattr(home_cli, "own_url", lambda: "http://127.0.0.1:9")  # nobody there
    ui = tmp_path / "config" / "ui.toml"
    ui.parent.mkdir()
    ui.write_text("# the person's own\n", encoding="utf-8")
    before = (ui.read_bytes(), ui.stat().st_mtime_ns)
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers())
    built_in = ["set", "assistant", "--source", "built_in"]  # a change the files would take

    def refused(*argv: str) -> str:
        args = parser.parse_args(["jobs", *argv, *built_in])
        assert args.func(args) == 1
        err = capsys.readouterr().err
        assert err.startswith("wavescribe: Nothing answers at http://127.0.0.1:9,"), err
        assert "a token is only for a running server: nothing was changed" in err
        assert f"Start it ({typed('serve')})" in err  # as this install runs it
        assert (ui.read_bytes(), ui.stat().st_mtime_ns) == before  # untouched
        return err

    assert "run this without --token to read" in refused("--token", "t0")
    monkeypatch.setenv(TOKEN_ENV, "t0")  # exported once, maybe long ago
    assert f"without the token in {TOKEN_ENV} (unset it) to read" in refused()
    # Without a token, the person's own files are this home's to change.
    monkeypatch.delenv(TOKEN_ENV)
    args = parser.parse_args(["jobs", "--json", *built_in])
    assert args.func(args) == 0 and json.loads(capsys.readouterr().out)["running"] is False
    assert ui.read_bytes() != before[0]


def test_the_command_works_through_the_running_wavescribe_by_each_method(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import argparse
    import io

    from tests.support.app import Running, make_app
    from wavescribe.outside.cli import add_parser

    node = Running(make_app(tmp_path))
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers())
    url = f"http://127.0.0.1:{node.server.server_address[1]}"

    def jobs(*argv: str, stdin: str = "") -> tuple[int, Any]:
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        args = parser.parse_args(["jobs", "--url", url, "--json", *argv])
        code = args.func(args)
        return code, json.loads(capsys.readouterr().out or "null")

    try:
        code, out = jobs(
            "set",
            "assistant",
            "--source",
            "program",
            "--address",
            "http://127.0.0.1:9/v1",
            "--model",
            "m",
        )
        assert code == 0 and out["where"] == "program" and "running" not in out
        code, out = jobs("key", "assistant", stdin=KEY + "\n")
        assert code == 0 and out["key"] == {"where": "file", "ends": "WXYZ"}
        code, out = jobs("key", "assistant", "--forget")
        assert code == 0 and out["key"] is None
        monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))  # nothing typed: said, not sent
        args = parser.parse_args(["jobs", "--url", url, "key", "assistant"])
        assert args.func(args) == 1
        assert capsys.readouterr().err == "wavescribe: No key was given, so nothing was changed.\n"
        code, out = jobs("online", "amateur", "on")
        assert code == 1 and out is None  # waits for the kind's send_out: refused, said why
        node.app.radio.confirm("amateur", "send_out", "cli")
        code, out = jobs("online", "amateur", "on")
        assert code == 0 and out["classes"]["amateur"]["online"]
        code, out = jobs("show")
        assert code == 0 and out["jobs"]["assistant"]["model"] == "m"
    finally:
        node.close()


def test_jobs_below_admin_says_what_it_wasnt_shown_never_a_false_fact(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A token without admin isn't given a job's address, its key or why it fails: the
    command says so, and never prints what it wasn't given as a fact (None, no key)."""
    import argparse

    from tests.support.app import Running, make_app
    from wavescribe.agent import TOKEN_ENV
    from wavescribe.outside.cli import NOT_SHOWN, add_parser

    node = Running(make_app(tmp_path))
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers())
    url = f"http://127.0.0.1:{node.server.server_address[1]}"

    def jobs(*argv: str) -> tuple[int, str, str]:
        args = parser.parse_args(["jobs", "--url", url, *argv])
        code = args.func(args)
        said = capsys.readouterr()
        return code, said.out, said.err

    try:
        read, control, admin = (
            node.app.create_token("t", [s])["token"] for s in ("read", "control", "admin")
        )
        source = {"source": "program", "address": "http://127.0.0.1:9/v1", "model": "m"}
        assert v1(node, "POST", "/jobs/assistant", admin, source)[0] == 200
        assert v1(node, "POST", "/jobs/assistant/key", admin, {"key": KEY})[0] == 200
        monkeypatch.setenv(TOKEN_ENV, read)  # in the environment, as an agent's may be
        code, out, _ = jobs("show")
        assert code == 0 and NOT_SHOWN in out, out
        assert "None" not in out and "no key" not in out and "127.0.0.1:9" not in out
        assert "assistant: m in a model program on this " in out  # where, in words
        monkeypatch.setenv(TOKEN_ENV, control)
        code, out, _ = jobs("test", "assistant")
        assert code == 1 and "this token doesn't show why" in out, out
        assert "no built-in model" not in out
        monkeypatch.setenv(TOKEN_ENV, admin)  # the whole of it, to an admin
        code, out, _ = jobs("show")
        assert code == 0 and "at http://127.0.0.1:9/v1" in out and "ending WXYZ" in out
        assert NOT_SHOWN not in out
        code, out, _ = jobs("test", "assistant")
        assert code == 1 and "It doesn't answer: " in out and "show why" not in out
    finally:
        node.close()


def test_jobs_online_shows_each_kind_and_turns_one_on_with_its_warning_first(
    tmp_path, monkeypatch, capsys
) -> None:
    """What the page's What may go online does, from the command line: each kind as it stands;
    a kind turned on prints its warning before it takes effect, and waits for the kind's
    send_out confirmation (exit 1, naming the command that gives it, never giving it itself);
    digital radio says the fact."""
    import argparse

    from tests.support.app import Running, make_app
    from wavescribe.invocation import typed
    from wavescribe.outside.cli import add_parser
    from wavescribe.outside.manage import online_warning
    from wavescribe.radio import confirmations

    node = Running(make_app(tmp_path))
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers())
    url = f"http://127.0.0.1:{node.server.server_address[1]}"

    def jobs(*argv: str) -> tuple[int, str, str]:
        args = parser.parse_args(["jobs", "--url", url, *argv])
        code = args.func(args)
        got = capsys.readouterr()
        return code, got.out, got.err

    try:
        code, out, _ = jobs("online")
        lines = out.splitlines()
        assert code == 0
        assert lines[0] == (
            "Broadcast radio: sent online when a job runs there; always, it isn't a setting."
        )
        assert any(
            line.startswith(
                "Radio amateurs: stays on this Mac; turning it on waits until "
                "you confirm you may pass it on"
            )
            for line in lines
        )
        assert f"({typed('jobs online amateur on')})." in out
        digital = "  Wavescribe has no digital decoder, so there is nothing of it to send today."
        assert digital in lines
        assert not confirmations.confirmed("amateur", "send_out")

        code, out, err = jobs("online", "amateur", "on")
        assert code == 1 and out == ""
        warned, refused = err.index(str(online_warning("amateur"))), err.index("it waits until")
        assert warned < refused  # the warning first, then why nothing changed
        assert typed("radio confirm amateur send-out") in err
        assert not confirmations.confirmed("amateur", "send_out")  # never confirmed by itself

        node.app.radio.confirm("amateur", "send_out", "cli")
        code, out, err = jobs("online", "amateur", "on")
        assert code == 0 and err.count(str(online_warning("amateur"))) == 1
        assert out.startswith("Sent online when a job runs there: ")
        code, out, _ = jobs("online", "amateur")
        assert (code, out) == (
            0,
            f"Radio amateurs: sent online when a job runs there.\n  {online_warning('amateur')}\n",
        )
        code, out, _ = jobs("online", "amateur", "--json")  # --json after the kind, too
        assert code == 0 and json.loads(out)["classes"]["amateur"]["online"] is True
        node.app.radio.withdraw_confirmation("amateur", "send_out", "cli")  # taken back
        code, out, _ = jobs("online", "amateur")
        confirm = typed("radio confirm amateur send-out")
        assert out.startswith(
            "Radio amateurs: turned on, and it waits until you confirm you may "
            f"pass it on: {confirm}\n"
        )
        code, _, err = jobs("online", "broadcast", "off")
        assert code == 1 and "isn't a setting" in err
    finally:
        node.close()


# -- the security read's second pass ----------------------------------------------------------


class Recording:
    """A client that sends nothing: it notes what it was asked, and its model list says
    ``said`` (or fails, when ``said`` is an exception)."""

    said: Any = None
    answer = "OK"
    asked: ClassVar[list[str]] = []

    def __init__(self, base: str, **kw: Any) -> None:
        self.base = base

    def remote(self, model: str) -> bool | None:
        Recording.asked.append(f"remote {self.base}")
        if isinstance(Recording.said, type):
            raise Recording.said("its list can't be read")
        return Recording.said

    def models(self) -> list[str]:
        Recording.asked.append(f"models {self.base}")
        return []

    def chat(self, messages, **kw: Any) -> tuple[str, dict]:
        Recording.asked.append(f"chat {self.base} {json.dumps(messages)}")
        return Recording.answer, {}


def recording_assistant(settings: dict, stations=(), built_in: bool = True) -> Assistant:
    Recording.asked, Recording.said, Recording.answer = [], None, "OK"
    return Assistant(
        FakePipeline(BuiltIn() if built_in else None),
        lambda: settings,
        lambda: list(stations),
        KeyStore(KeyFile(Path("/nonexistent"))),
        has_built_in=lambda: built_in,
        client=Recording,
    )


def test_only_a_program_on_this_mac_is_asked_where_it_runs_a_model(monkeypatch) -> None:
    from wavescribe import terms

    monkeypatch.setattr(terms, "terms_needed", lambda action, **kw: action == "send" or None)
    lan = {
        "jobs": {
            "assistant": {
                "source": "program",
                "program": "ollama",
                "model": "q",
                "address": "http://192.168.1.5:11434/v1",
                "mine": True,
                "plain_http": True,
            }
        }
    }
    a = recording_assistant(lan)
    assert run_job(a, "digest")[0] == "built in"  # the terms hold it
    assert a.test()["code"] == "terms"
    assert Recording.asked == []  # not even its model list, before the terms allow sending


def test_an_ollama_model_not_confirmed_local_counts_as_online(
    fake: Fake, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it says calls the machine what it is: here one that isn't a Mac."""
    monkeypatch.setattr(platform, "MACHINE", "computer")
    pmr, fm = replace(station("pmr"), privacy="private"), station("fm")
    here = {
        "jobs": {
            "assistant": {
                "source": "program",
                "program": "ollama",
                "model": "mymodel",
                "address": "http://127.0.0.1:11434/v1",
            }
        }
    }
    for said in (Refused, None):  # its list can't be read; it doesn't list the model
        a = recording_assistant(here, stations=(pmr, fm), built_in=False)
        Recording.said = said
        a.check_where()
        assert Recording.asked == ["remote http://127.0.0.1:11434/v1"], said
        # A rule check of private radio stays here (no built-in model: not made at all).
        assert a.request_llm(lambda llm: None, "llm-rules", 0.5, "pmr") is False
        # A prompt made as for this Mac isn't sent.
        _, error = run_job(a, "digest", gate=Gate(None, a.gate().epoch))
        assert isinstance(error, Unavailable) and not any(
            x.startswith("chat") for x in Recording.asked
        ), said
        assert str(error).endswith(": it was made for a model on this computer")
        st = a.status()
        assert st["leaves"] and st["where"] == "online" and st["place"] == "online"
        assert st["remote_why"] == "couldn't confirm this model runs on this computer"
        assert a.gate().exports.stations == {"fm"}
    # Confirmed by its own list: a program on this Mac, which gets what the built-in model gets.
    fake.tags = [{"name": "small-model:latest", "model": "small-model:latest"}]
    b, _ = assistant_for(program_settings(fake.base, program="ollama"), tmp_path=tmp_path)
    b.check_where()
    assert b.status()["place"] == "this_mac" and b.status()["remote_why"] is None
    assert b.gate().exports is None
    # Its list stops answering: unconfirmed again, and that counts as a change.
    before = b.gate()
    fake.tags = None
    b.check_where()
    assert b.status()["leaves"] and b.gate().epoch == before.epoch + 1


def test_the_metadata_address_and_a_number_with_a_dot_after_it_are_refused() -> None:
    for host in ("169.254.169.254", "[fd00:ec2::254]"):
        with pytest.raises(SourceError, match="own network"):
            check_address(f"http://{host}/v1", source="program", plain_http=True)
        with pytest.raises(SourceError, match="own network"):
            check_job(
                "assistant",
                {"source": "program", "address": f"https://{host}/v1", "model": "m", "mine": True},
            )
    assert check_address("http://169.254.3.4/v1", source="program", plain_http=True)
    for address in (
        "http://10.0.0.5./v1",
        "https://192.168.1.20./v1",
        "https://8.8.8.8./v1",
        "http://127.0.0.1./v1",
    ):
        with pytest.raises(SourceError, match="dot after its number"):
            check_address(
                address, source="online" if "8.8" in address else "program", plain_http=True
            )
    check_address("https://nas.local./v1", source="program", plain_http=False)  # a name


def test_a_token_without_admin_reads_where_in_words_never_the_address_or_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The words call the machine what it is: here one that isn't a Mac."""
    from tests.support.app import Running, make_app

    monkeypatch.setattr(platform, "MACHINE", "computer")
    node = Running(make_app(tmp_path))
    try:
        read, control, admin = (
            node.app.create_token("t", [s])["token"] for s in ("read", "control", "admin")
        )
        source = {"source": "program", "address": "http://127.0.0.1:9/v1", "model": "small-model"}
        assert v1(node, "POST", "/jobs/assistant", admin, source)[0] == 200
        assert v1(node, "POST", "/jobs/assistant/key", admin, {"key": KEY})[0] == 200
        for token in (read, control):
            status, out = v1(node, "GET", "/jobs", token)
            job = out["jobs"]["assistant"]
            assert status == 200 and job["place"] == "this_mac"
            assert job["place_words"] == "in a model program on this computer"
            assert job["model"] == "small-model" and job["state"] == "ready"
            assert "address" not in job and "key" not in job
            assert "127.0.0.1" not in json.dumps(out) and "WXYZ" not in json.dumps(out)
        status, out = v1(node, "POST", "/jobs/assistant/test", control)
        assert status == 200 and not out["ok"] and "127.0.0.1" not in json.dumps(out)
        job = v1(node, "GET", "/jobs", admin)[1]["jobs"]["assistant"]
        assert job["address"] == "http://127.0.0.1:9/v1" and job["key"]["ends"] == "WXYZ"
    finally:
        node.close()


# -- one confirmation per kind for every way out of this Mac ----------------------------------


def test_a_kind_goes_online_only_once_the_person_confirmed_it_may_leave_this_mac(
    node: Node,
) -> None:
    app = node
    status, out = call(app, "POST", "/online/amateur", {"on": True})
    assert status == 409 and (out["code"], out["kind"], out["act"]) == (
        "unconfirmed",
        "amateur",
        "send_out",
    )
    assert out["says"] == confirmations.says("amateur", "send_out")
    assert out["confirm"] == "POST /api/v1/radio/confirmations/amateur/send_out (an admin token)"
    assert "online" not in ((app.app.settings.data.get("radio") or {}).get("policy") or {}).get(
        "amateur", {}
    )  # nothing changed
    view = call(app, "GET", "/jobs")[1]
    rows = view["classes"]
    assert rows["amateur"] == {
        "online": False,
        "switchable": True,
        "confirmed": False,
        "waits": False,
        "warning": manage.online_warning("amateur"),
        "note": None,
    }
    # What going online means, in Wavescribe's words, before anything is switched on.
    assert "responsibility" in view["online_warning"]
    assert not any(n in view["online_warning"] for n in confirmations.NAMES.values())
    assert rows["broadcast"]["online"] and rows["broadcast"]["confirmed"]
    assert call(app, "POST", "/online/amateur", {"on": False})[0] == 200  # off never waits
    # Nothing is hard-forbidden: private and digital radio wait for their own confirmation as
    # every kind does, each with plain words beside its switch.
    for cls in ("private", "digital"):
        assert rows[cls]["switchable"] and not rows[cls]["online"]  # off by default
        status, out = call(app, "POST", f"/online/{cls}", {"on": True})
        assert (status, out["code"], out["act"]) == (409, "unconfirmed", "send_out"), cls
        assert out["says"] == confirmations.says(cls, "send_out")
    assert rows["private"]["warning"].startswith(
        "What Wavescribe hears on walkie-talkies, business radio and unlisted frequencies will "
        "be sent to the assistant's model online"
    )
    assert "fine for your own radios" in rows["private"]["warning"]
    assert (
        "other people's conversations is against the law in many countries: check yours"
        in (rows["private"]["warning"])
    )
    assert rows["digital"]["note"] == (
        "Wavescribe has no digital decoder, so there is nothing of it to send today."
    )
    assert rows["digital"]["warning"] == manage.ONLINE_WARNING.format(name="digital radio")
    assert "decoder" not in rows["digital"]["warning"]  # the fact is said once, in the note
    assert not any("never" in str(rows[c]["warning"]) for c in rows)
    assert rows["broadcast"]["warning"] is None and not rows["broadcast"]["switchable"]
    confirmed(app, "private")
    status, out = call(app, "POST", "/online/private", {"on": True})
    assert status == 200 and out["classes"]["private"]["online"]
    assert out["warning"] == manage.online_warning("private")
    assert call(app, "POST", "/online/private", {"on": False})[0] == 200
    confirmed(app, "amateur")
    status, out = call(app, "POST", "/online/amateur", {"on": True})
    assert status == 200 and out["classes"]["amateur"]["online"]
    assert out["warning"].startswith("What Wavescribe hears on radio amateurs will be sent")
    # Taken back: switched on as the person chose, but it waits again, and says so.
    confirmations.CONFIRMED["amateur"].pop("send_out")
    confirmations.clamp()
    rows = call(app, "GET", "/jobs")[1]["classes"]
    assert rows["amateur"] == {
        "online": False,
        "switchable": True,
        "confirmed": False,
        "waits": True,
        "warning": manage.online_warning("amateur"),
        "note": None,
    }
    assert [w["line"] for w in confirmations.lines() if w["kind"] == "amateur"] == [
        "What Wavescribe hears on radio amateurs no longer goes to the assistant's model online "
        "until you confirm you may pass it on."
    ]


def test_a_send_out_taken_back_mid_queue_sends_nothing_of_that_kind(
    fake: Fake, tmp_path: Path
) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    try:
        app = node.app
        admin = app.create_token("t", ["admin"])["token"]
        ham = replace(station("ham"), privacy="amateur")
        app.assistant._stations = lambda: [ham, station("fm")]
        source = online_settings(fake.base)["jobs"]["assistant"]
        assert v1(node, "POST", "/jobs/assistant", admin, source)[0] == 200
        assert node.call("POST", "/api/v1/radio/confirmations/amateur/send_out")[0] == 200
        assert v1(node, "POST", "/online/amateur", admin, {"on": True})[0] == 200
        with_ham = app.assistant.gate()
        assert with_ham.exports.stations == {"ham", "fm"}
        # A rule check of the amateur station and a digest made with its lines wait in the
        # queue behind a job that holds it; the person takes send_out back meanwhile.
        hold, release = threading.Event(), threading.Event()
        app.assistant.request_llm(lambda llm: (hold.set(), release.wait(10)), "ask")
        assert hold.wait(10)
        rule = outcome(app.assistant, "llm-rules", "ham", "HAM SECRET WORDS")
        digest: dict[str, Any] = {"done": threading.Event()}

        def made_with_ham(llm):
            try:
                digest["out"] = under(llm, with_ham).complete(
                    [{"role": "user", "content": "HAM DIGEST WORDS"}]
                )
            except Exception as e:  # noqa: BLE001 - the thread's answer or error is what the test reads
                digest["error"] = e
            digest["done"].set()

        app.assistant.request_llm(made_with_ham, "digest")
        status, out = node.call("DELETE", "/api/v1/radio/confirmations/amateur/send_out")
        assert status == 200 and out["withdrawn"] and out["stopped"] == {"leaving": True}
        assert app.assistant.gate().epoch > with_ham.epoch  # counted as a change
        release.set()
        assert rule["done"].wait(10) and digest["done"].wait(10)
        assert "HAM" not in posted(fake)  # neither went out
        assert app.assistant.status()["held"] >= 1
        assert "ham" not in app.assistant.gate().exports.stations
        classes = v1(node, "GET", "/jobs", admin)[1]["classes"]
        assert classes["amateur"]["waits"] and not classes["amateur"]["online"]
    finally:
        node.close()


# -- where an answer was made, kept with it ---------------------------------------------------


def test_each_answer_keeps_where_it_was_made_never_the_address(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.digest.calls import model_of
    from wavescribe.digest.digester import Digester
    from wavescribe.digest.request import Request

    now = time.time()
    fm = replace(station("fm"), name="Station One")
    store = Store(tmp_path / "w.db")
    stored(store, fm, "Corte de água amanhã no centro", now - 600, "Water cut tomorrow")
    # A program on this Mac: Ask says so, and nothing left this Mac.
    a, _ = assistant_for(program_settings(fake.base), stations=(fm,), tmp_path=tmp_path)
    fake.plan = json.dumps({"terms": [], "stations": ["fm"], "hours": 2})
    fake.answer = "Water cut tomorrow [1]."
    events: dict[str, dict] = {}
    done = threading.Event()
    Asker(store, [fm], a.request_llm, gate=a.gate).ask(
        "What happened?",
        [],
        lambda n, d: (events.update({n: d}), n in ("done", "error") and done.set()),
    )
    assert done.wait(10)
    assert (events["done"]["place"], events["done"]["leaves"]) == ("this_mac", False)
    assert events["done"]["place_words"] == f"in a model program on this {platform.MACHINE}"
    # Another computer of yours: a summary keeps it, and says it in its foot.
    lan = {
        "jobs": {
            "assistant": {
                "source": "program",
                "model": "lan-model",
                "mine": True,
                "address": "http://192.168.1.5:11434/v1",
                "plain_http": True,
            }
        }
    }
    b = recording_assistant(lan, stations=(fm,))
    Recording.answer = "- Water will be cut tomorrow [1]."
    made = Digester(store, lambda: [fm], gate=b.gate, **model_of(b)).run(
        Request("digest", ("fm",), now - HOUR, now, "en"), timeout=30
    )
    out = made.payload()
    assert (out["place"], out["place_words"], out["leaves"]) == (
        "own_computer",
        "on another computer of yours",
        True,
    )
    assert "lan-model on another computer of yours" in out["notice"]
    # A program on this machine: its summary's foot calls the machine what it is.
    monkeypatch.setattr(platform, "MACHINE", "computer")
    here = recording_assistant(
        {
            "jobs": {
                "assistant": {
                    "source": "program",
                    "address": "http://127.0.0.1:9/v1",
                    "model": "here-model",
                }
            }
        },
        stations=(fm,),
    )
    made_here = Digester(store, lambda: [fm], gate=here.gate, **model_of(here)).run(
        Request("digest", ("fm",), now - HOUR, now, "en"), timeout=30
    )
    out_here = made_here.payload()
    assert out_here["place_words"] == "in a model program on this computer"
    assert "here-model in a model program on this computer" in out_here["notice"]
    kept = store.add_digest(out, made_at=now)
    lan["jobs"]["assistant"] = {"source": "built_in"}  # where it runs now changes nothing kept
    again = store.digest(kept)
    assert (again["place"], again["leaves"]) == ("own_computer", True)
    assert "192.168.1.5" not in json.dumps(again) and "192.168.1.5" not in json.dumps(out)
    # Falling back to the built-in model is said as such.
    c = recording_assistant(
        {
            "jobs": {
                "assistant": {"source": "program", "address": "http://127.0.0.1:9/v1", "model": "m"}
            }
        }
    )
    Recording.said = None

    def down(self, messages, **kw):
        raise Unreachable("127.0.0.1 can't be reached")

    with mock.patch.object(Recording, "chat", down):
        text, llm = run_job(c, "digest")
    assert text == "built in" and llm.place == "built_in"


def test_an_alert_a_model_raised_or_checked_keeps_where_and_a_keyword_one_says_nothing(
    tmp_path: Path,
) -> None:
    from tests.support.alerts import FakeLlm, checker
    from wavescribe.alerts import Alert
    from wavescribe.rules import Hit, LlmRule

    llm = FakeLlm(json.dumps([{"rule": "evac", "line": 1, "reason": "leave the area"}]))
    llm.place = "online"
    seen: list = []
    now = [0.0]
    c, _ = checker(
        llm, [LlmRule("evac", "they tell people to leave", "high")], seen, clock=lambda: now[0]
    )
    c.on_transcript(result("a", "Saiam todos da zona junto ao rio, já.", 10.0))
    now[0] = 31.0
    c.tick()
    [(_r, [hit])] = seen
    assert hit.place == "online"
    store = Store(tmp_path / "w.db")
    judged = Alert(
        "evac",
        "high",
        ["a"],
        "pt-PT",
        "Saiam",
        [],
        1.0,
        1.0,
        kind="llm",
        reason="leave the area",
        place=hit.place,
    )
    store.add_alert(judged)
    row = store.alert(judged.id)
    assert (row["place"], row["place_words"], row["leaves"]) == ("online", "online", True)
    assert judged.payload()["place"] == "online"
    judged.mentions += 1
    store.add_mention(judged, None, Hit("evac", "high", [], [], []))
    assert store.alert(judged.id)["place"] == "online"
    plain = Alert("flood", "low", ["a"], "pt-PT", "cheia", [], 2.0, 2.0)
    store.add_alert(plain)
    assert "place" not in store.alert(plain.id) and "place" not in plain.payload()


def test_alerts_from_before_schema_17_get_a_place_column_and_claim_nothing(
    tmp_path: Path,
) -> None:
    import sqlite3

    Store(tmp_path / "w.db").close()
    old = sqlite3.connect(tmp_path / "w.db")
    old.execute("ALTER TABLE alerts DROP COLUMN place")
    old.execute(
        "INSERT INTO alerts (rule_id, severity, first_at, last_at, stations, language, quote, "
        "terms, kind, reason) VALUES ('evac', 'high', 1, 1, 'a', 'pt-PT', 'x', '[]', 'llm', 'r')"
    )
    old.execute("PRAGMA user_version = 16")
    old.commit()
    old.close()
    store = Store(tmp_path / "w.db")
    [row] = store.alerts()
    assert "place" not in row  # from before it was kept: nothing is claimed
    store.close()


def test_a_programs_answer_nested_too_deeply_is_refused_not_a_crash() -> None:
    import contextlib

    deep = b"[" * 200_000 + b"]" * 200_000
    client = Client("http://127.0.0.1:9/v1")
    client._open = lambda *a, **k: contextlib.nullcontext(None)
    client._pieces = lambda resp, deadline: iter([deep])
    with pytest.raises(Refused, match="isn't JSON"):
        client._json("GET", "/models", None, 1.0)
