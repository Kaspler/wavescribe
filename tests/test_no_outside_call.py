# SPDX-License-Identifier: Apache-2.0
"""A fresh install that nobody has asked anything of reaches nothing outside this Mac: the page
and the first start read, the assistant answers on the built-in model, and the places a model
may run elsewhere (another computer, an online service) stay unused until the person chooses
one. Any socket to an address that isn't this machine's own fails the test, a name looked up
included."""

from __future__ import annotations

import ipaddress
import socket
import threading
from pathlib import Path
from typing import Any

import pytest

from tests.test_app import Running, make_app
from wavescribe.outside.client import Client, Unreachable

# What the page and the first start read before anything is chosen (GET, no query). Not the
# live event stream (it never ends), nor the search of Hugging Face for more models, which the
# page never makes by itself: it is the person's own search, online by its nature.
PAGE = ("/api/state", "/api/hello", "/api/alerts", "/api/catches", "/api/guides",
        "/api/history", "/api/history/days")  # fmt: skip
MANAGE = ("/status", "/node", "/stations", "/home-language", "/setup", "/setup/terms",
          "/setup/where", "/setup/languages", "/setup/kinds", "/setup/receivers", "/setup/ready",
          "/setup/downloads", "/catalog/stations", "/models", "/models/plan",
          "/rules", "/digest/schedule", "/outputs", "/deliveries", "/receivers", "/radio",
          "/radio/confirmations", "/radio/plan", "/jobs", "/guides/videos")  # fmt: skip


def _outside(addr: Any) -> bool:
    """Whether a socket address leads off this machine (a Unix socket's path never does)."""
    if not isinstance(addr, tuple):
        return False
    host = str(addr[0]).split("%")[0]
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host != "localhost"


@pytest.fixture
def no_outside(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every attempt to reach off this machine, refused and kept for the test to read."""
    tried: list[Any] = []
    lock = threading.Lock()
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    sendto = socket.socket.sendto
    getaddrinfo = socket.getaddrinfo

    def keep(what: Any) -> None:
        with lock:
            tried.append(what)

    def guarded_connect(self: socket.socket, addr: Any) -> None:
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return connect(self, addr)

    def guarded_connect_ex(self: socket.socket, addr: Any) -> int:
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return connect_ex(self, addr)

    def guarded_sendto(self: socket.socket, data: bytes, *args: Any) -> int:
        addr = args[-1]
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return sendto(self, data, *args)

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and _outside((host if isinstance(host, str) else host.decode(), 0)):
            keep(("name", host))
            raise socket.gaierror(socket.EAI_NONAME, "a test looked up a name outside this Mac")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    return tried


def test_the_guard_catches_a_call_outside(no_outside: list[Any]) -> None:
    with pytest.raises(Unreachable):
        Client("https://api.example.com/v1").models()
    with pytest.raises(OSError), socket.socket() as s:
        s.connect(("192.0.2.1", 443))
    assert ("name", "api.example.com") in no_outside and ("192.0.2.1", 443) in no_outside


def test_a_fresh_install_reaches_nothing_outside_this_mac(no_outside: list[Any],
                                                           tmp_path: Path) -> None:  # fmt: skip
    r = Running(make_app(tmp_path, stations={}))
    try:
        for path in PAGE:
            status, _ = r.call("GET", path)
            assert status < 500, path
        for path in MANAGE:
            status, _ = r.call("GET", f"/api/manage{path}")
            assert status < 500, path
        jobs = r.call("GET", "/api/manage/jobs")[1]
        assistant = jobs["jobs"]["assistant"]
        assert assistant["where"] == "built_in"  # where it runs until the person chooses
        assert {c for c, row in jobs["classes"].items() if row["online"]} == {"broadcast"}

        # The assistant's jobs run on the built-in model, never anywhere else.
        done = threading.Event()
        got: dict[str, Any] = {}

        def run(llm: Any) -> None:
            got["model"] = llm.model_id
            done.set()

        assert r.app.assistant.request_llm(run, "ask", 0.5)
        assert done.wait(10) and got["model"]
        assert not r.app.assistant.outside()
    finally:
        r.close()
    assert no_outside == []
