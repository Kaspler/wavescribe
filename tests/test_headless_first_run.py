# SPDX-License-Identifier: Apache-2.0
"""A first run with no screen (docs/API.md, "A first run with no screen"): a fresh home's serve
with a receiver plugged in, then only the command line (``wavescribe token``, ``wavescribe
api``, ``wavescribe terms accept``) or only an agent's MCP tool calls, from the terms of use to
following the radio plan. At each step nothing is accepted or confirmed by itself, as the API
itself says, and a read token is refused what needs more with a refusal that says what it needs.

The serve is this process's own (the test registry: one model for every job, nothing
downloaded; a stream that plays a tone), or a ``wavescribe serve`` of its own with no model, the
walk then stopping short of what needs one. The receivers are the stand-ins either way: the
stand-in rtl_power hears three FM stations. Nothing real is opened and nothing plays."""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import stat
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.fakes import FAKES_DIR
from tests.test_agent import Mcp
from tests.test_radio_look import power_on_path
from tests.test_ready import start_serve
from tests.test_ready import wait_for as ready_file
from tests.test_running_commands import held
from wavescribe import control, setup, terms
from wavescribe.agent.mcp import SCOPE, TERMS
from wavescribe.cli import main
from wavescribe.radio import service
from wavescribe.radio.catalog import Catalog
from wavescribe.sources import sdr
from wavescribe.web.v1 import ROUTES

SERIAL = "SIM00001"
ON_AIR = "98.0:150:25,98.6:150:25,99.2:150:25"  # three FM stations on the stand-in's air
LANGUAGE = "fr-CA"
PATHS = {r.name: re.findall(r"{(\w+)}", r.path) for r in ROUTES}


@dataclass
class Answer:
    ok: bool
    data: Any
    said: str  # the words beside the answer: stderr, or the note an agent is given


@dataclass
class Home:
    url: str
    h: Path
    tokens: dict[str, Path]


def make_tokens(home: Path, url: str, folder: Path) -> dict[str, Path]:
    """The tokens the person makes on this machine, one of each scope the walk uses."""
    tokens = {}
    for scope in ("read", "control", "admin"):
        tokens[scope] = folder / f"{scope}.token"
        made = main(
            [
                "--home",
                str(home),
                "token",
                "make",
                "--url",
                url,
                "--scope",
                scope,
                "--out",
                str(tokens[scope]),
            ]
        )
        assert made == 0
    return tokens


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Home]:
    """A fresh home's serve: no station, the first run not begun, the terms not accepted, one
    receiver plugged in and none set up; and the tokens the person makes on this machine with
    ``wavescribe token make``."""
    power_on_path(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_POWER_SIGNALS", ON_AIR)
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    monkeypatch.setattr(
        sdr,
        "list_dongles",
        lambda: [{"index": "0", "vendor": "V", "product": "P", "serial": SERIAL}],
    )
    monkeypatch.setattr(terms, "ENFORCED", True)  # as shipped
    monkeypatch.delenv(terms.ENV, raising=False)  # nobody accepts through the environment
    app = make_app(tmp_path, stations={})
    app.settings.update(lambda d: (d.get("setup") or {}).pop("terms", None))
    r = Running(app)
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    h = tmp_path / "h"
    r.server.control_key = control.load_key(h / "data", create=True)
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            yield Home(r.url, h, make_tokens(h, r.url, tmp_path))
    finally:
        r.close()


FAKES = {
    "rtl_test": FAKES_DIR / "rtl_test.py",
    "rtl_sdr": Path(__file__).with_name("fake_rtl_sdr.py"),
    "rtl_power": Path(__file__).with_name("fake_rtl_power.py"),
}


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Home]:
    """A ``wavescribe serve`` of its own on a fresh home. Every radio tool it runs is found on
    the PATH, so the stand-ins there go first: rtl_test lists the stand-in dongle, rtl_sdr and
    rtl_power hear the stand-ins' air; and ioreg there fails, so this Mac's USB registry is never
    read for them (can't tell, as for the serve above)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool, fake in FAKES.items():
        (bin_dir / tool).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    (bin_dir / "ioreg").write_text("#!/bin/sh\nexit 1\n")
    for exe in bin_dir.iterdir():
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_SERIALS", SERIAL)
    monkeypatch.setenv("FAKE_POWER_SIGNALS", ON_AIR)
    monkeypatch.delenv(terms.ENV, raising=False)  # its terms as shipped, not accepted
    p, log = start_serve(tmp_path)
    h = tmp_path / "h"
    try:
        url = ready_file(h / "data" / "serve.json", p, log)["url"].rstrip("/")
        monkeypatch.chdir(tmp_path)
        yield Home(url, h, make_tokens(h, url, tmp_path))
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 143, log.read_text()


def flags(op: str, args: dict[str, Any]) -> list[str]:
    """``args`` as ``wavescribe api`` takes them: the path's parts in order, then an option per
    field (a list as its values, true and false as ``--x`` and ``--no-x``), an object in
    ``--body``."""
    args = dict(args)
    out = [str(args.pop(name)) for name in PATHS[op]]
    body = {k: args.pop(k) for k in list(args) if isinstance(args[k], dict)}
    for k, v in args.items():
        opt = "--" + k.replace("_", "-")
        if v is True or v is False:
            out.append(opt if v else "--no-" + opt[2:])
        elif isinstance(v, list):
            out += [opt, *map(str, v)]
        else:
            out += [opt, str(v)]
    return [*out, "--body", json.dumps(body)] if body else out


class Cli:
    """Only the command line, as a person or a program on the Wavescribe machine types it."""

    via = "cli"

    def __init__(self, home: Home, capsys: pytest.CaptureFixture[str]) -> None:
        self.home, self.capsys = home, capsys

    def _run(self, *argv: str) -> Answer:
        code = main(["--home", str(self.home.h), *argv])
        out = self.capsys.readouterr()
        return Answer(code == 0, json.loads(out.out) if out.out.strip() else None, out.err)

    def __call__(self, who: str, op: str, **args: Any) -> Answer:
        return self._run(
            "api",
            "--url",
            self.home.url,
            "--token-file",
            str(self.home.tokens[who]),
            op.replace("_", "-"),
            *flags(op, args),
            "--json",
        )

    def accept_terms(self, shown: dict[str, Any]) -> Answer:
        return self._run("terms", "accept", "--version", shown["version"], "--json")

    def close(self) -> None:
        pass


class Agent:
    """Only an agent's MCP tool calls: ``wavescribe mcp`` with the token the person gave it, its
    default tools where they have the operation, ``call_operation`` for the rest."""

    via = "api"

    def __init__(self, home: Home, cwd: Path) -> None:
        self.home, self.cwd = home, cwd
        self.started: dict[str, tuple[Mcp, set[str]]] = {}

    def _mcp(self, who: str) -> tuple[Mcp, set[str]]:
        if who not in self.started:
            mcp = Mcp(self.home.url, "--token-file", str(self.home.tokens[who]), cwd=self.cwd)
            mcp.request(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            )
            mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            tools = {t["name"] for t in mcp.request("tools/list")["result"]["tools"]}
            self.started[who] = (mcp, tools)
        return self.started[who]

    def __call__(self, who: str, op: str, **args: Any) -> Answer:
        mcp, tools = self._mcp(who)
        if op in tools:
            error, data = mcp.call(op, **args)
        else:
            error, data = mcp.call("call_operation", operation=op, arguments=args)
        return Answer(not error, data, " ".join(c["text"] for c in mcp.content[1:]))

    def accept_terms(self, shown: dict[str, Any]) -> Answer:
        return self("admin", "accept_terms", version=shown["version"], sha256=shown["sha256"])

    def close(self) -> None:
        for mcp, _ in self.started.values():
            mcp.close()


def until(get: Callable[[], Any], timeout: float = 30) -> Any:
    """What ``get`` returns once it is something, asked twice a second."""
    deadline = time.monotonic() + timeout
    while not (got := get()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.5)
    return got


def by_itself(d: Cli | Agent, accepted: bool, confirmed: frozenset = frozenset()) -> None:
    """Nothing accepted or confirmed but by its own call, as the API says: the terms as said,
    and of what each kind of radio asks once, only ``confirmed`` (kind, act)."""
    assert d("read", "get_terms").data["accepted"] is accepted
    kinds = d("control", "list_radio_confirmations").data["kinds"]
    given = {(k, act) for k, v in kinds.items() for act, at in v["acts"].items() if at}
    assert given == confirmed, kinds


def needs(a: Answer, scope: str) -> None:
    """Refused for the token's scope, naming the scope it needs, with words beside it."""
    assert not a.ok and a.data["code"] == "scope" and a.data["needs"] == scope, a
    assert a.said, a


def first_run(d: Cli | Agent, *, models: bool = True) -> None:
    """The walk; with no ``models`` (a serve with none downloaded) it adds no internet station,
    reads no lines, and follows the finds as stations that play without text."""
    # What the first run shows and the terms of use, with a read token.
    j = d("read", "get_setup").data
    assert j["next"] == "terms" and j["finished"] is None
    shown = d("read", "get_terms").data
    assert shown["accepted"] is False and shown["required"] is True
    a = d("read", "list_utterances")
    assert not a.ok and a.data["code"] == "terms" and a.said, a
    assert a.data["accept"] == "POST /api/v1/terms/accept"
    needs(d("read", "accept_terms", version=shown["version"], sha256=shown["sha256"]), "admin")

    # The country chooses the band plan's region: an admin token's call, which accepts nothing.
    needs(d("control", "set_setup_where", country="IE"), "admin")
    assert d("admin", "set_setup_where", country="IE").data["country"] == "IE"
    by_itself(d, accepted=False)

    # The terms: the person's own decision, in their own call.
    assert d.accept_terms(shown).ok
    got = d("read", "get_terms").data
    assert got["accepted"] is True and got["via"] == d.via

    # The first run's choices, with a control token.
    assert d("control", "set_setup_goals", goals=["internet_stations", "fm_radio"]).ok
    said = d("control", "set_setup_languages", on_air="detect").data  # "I don't know yet"
    assert said["on_air"]["state"] == "detect"
    said = d("control", "set_setup_languages", on_air=LANGUAGE).data  # one tag, as typed
    assert said["on_air"] == {"state": "set", "languages": [LANGUAGE], "words": None}
    for job in setup.DECLINABLE:
        assert d("control", "set_setup_job", job=job, declined=True).ok
    assert d("read", "get_setup").data["declined"] == list(setup.DECLINABLE)
    assert d("read", "get_setup_kinds").ok
    needs(d("read", "get_setup_receivers"), "control")  # it names the serials
    [found] = d("control", "get_setup_receivers").data["found"]
    assert found["serial"] == SERIAL
    added = d("control", "add_receiver", id="a", serial=SERIAL, center_mhz=98.6, gain_db=30)
    assert added.ok, added
    assert d("control", "set_receiver_role", id="a", role="both").data["role"] == "both"
    assert d("read", "get_setup_ready").ok
    if models:  # a stream by its address (the catalogue is empty until fetched online)
        st = d(
            "control",
            "add_station",
            name="Evening news",
            stream="http://example.test/news",
            language=LANGUAGE,
        ).data
    for step in ("intro", "where", "goals", "languages", "kinds", "equipment", "stations"):
        assert d("control", "set_setup_step", id=step, state="done").ok
    terms = d("control", "set_setup_step", id="terms", state="done")  # only accepting does it
    assert not terms.ok and terms.data["code"] == "terms_step", terms
    assert terms.data["accept"] == "POST /api/v1/terms/accept" and terms.data["error"], terms
    j = d("control", "skip_setup").data  # what is left: the models, as no download was made
    assert j["finished"] is not None and j["next"] is None
    by_itself(d, accepted=True)

    if models:  # what the station says, read with a read token
        assert d("control", "start_station", id=st["id"]).ok
        lines = until(lambda: d("read", "list_utterances").data["utterances"])
        assert lines[0]["station"]["id"] == st["id"]

    # The radio plan, after a look around with the receiver on the stand-in's air.
    needs(d("read", "get_radio_plan"), "control")
    assert d("control", "choose_look_around", groups=["broadcast"]).ok
    assert d("control", "start_look", rds=False).ok
    until(lambda: d("control", "get_look").data["look"]["phase"] in ("done", "error"), 60)
    p = d("control", "get_radio_plan").data["plan"]
    assert len(p["now"]) == 3, p
    kept = d(
        "control",
        "follow_radio_plan",
        finds=p["now"],
        plan=p["id"],
        languages={f: LANGUAGE for f in p["now"]},
    ).data
    assert kept["refused"] == [] and len(kept["started"]) + len(kept["waiting"]) == 3, kept
    # Kept as stations on the receiver; one still starting when the answer came says "waiting".
    made = {row["station"] for row in kept["started"] + kept["waiting"]}
    stations = {s["id"]: s for s in d("read", "list_stations").data["stations"]}
    assert made <= set(stations), stations
    assert all(stations[i]["available"] for i in made), stations
    if not models:  # they play, and say they write nothing until a speech model is downloaded
        assert all("without text" in stations[i]["reason"] for i in made), stations
    by_itself(d, accepted=True)

    # Confirming what a kind of radio asks: never a control token's, an admin token's own call.
    needs(d("control", "confirm_radio_kind", kind="utility", act="listen"), "admin")
    by_itself(d, accepted=True)
    given = d("admin", "confirm_radio_kind", kind="utility", act="listen").data
    assert given["given"] is True and given["kinds"]["utility"]["acts"]["listen"]["by"].startswith(
        "token "
    )
    by_itself(d, accepted=True, confirmed=frozenset({("utility", "listen")}))


@pytest.mark.parametrize("driver", ["command line", "mcp"])
def test_a_first_run_with_no_screen_from_the_terms_to_following_the_radio_plan(
    driver: str,
    home: Home,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    d = Cli(home, capsys) if driver == "command line" else Agent(home, tmp_path)
    try:
        with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
            first_run(d)
    finally:
        d.close()
    acts = {
        m.group(1) for rec in caplog.records if (m := re.search(r"\bact=(\w+)", rec.getMessage()))
    }
    # The country, the terms when the agent's admin token accepted them, the one confirmation.
    assert acts == ({"region", "confirm"} if d.via == "cli" else {"region", "terms", "confirm"})


def test_an_agent_refused_for_its_token_is_told_what_it_needs_and_who_makes_one(
    home: Home, tmp_path: Path
) -> None:
    agent = Agent(home, tmp_path)
    try:
        mcp, tools = agent._mcp("read")
        assert "accept_terms" not in tools
        args = {"version": "1", "sha256": "0" * 64}
        for direct in (False, True):  # through call_operation, and by the operation's name
            if direct:
                error, data = mcp.call("accept_terms", **args)
            else:
                error, data = mcp.call("call_operation", operation="accept_terms", arguments=args)
            assert error and data == {
                "error": "this needs an admin token; this one is read",
                "code": "scope",
                "needs": "admin",
            }
            assert mcp.content[1]["text"] == SCOPE and "`token make --scope <needs>`" in SCOPE
        a = agent("read", "list_utterances")
        assert not a.ok and a.data["code"] == "terms" and a.said == TERMS
        assert agent("read", "get_terms").data["accepted"] is False
    finally:
        agent.close()


@pytest.mark.parametrize("driver", ["command line", "mcp"])
def test_the_same_walk_against_a_serve_of_its_own_with_no_model(
    driver: str, served: Home, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = Cli(served, capsys) if driver == "command line" else Agent(served, tmp_path)
    try:
        first_run(d, models=False)
    finally:
        d.close()
