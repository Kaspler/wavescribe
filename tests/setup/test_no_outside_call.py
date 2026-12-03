# SPDX-License-Identifier: Apache-2.0
"""A fresh install that nobody has asked anything of reaches nothing outside this Mac: the page
and the first start read, the assistant answers on the built-in model, and the places a model
may run elsewhere (another computer, an online service) stay unused until the person chooses
one. Any socket to an address that isn't this machine's own fails the test, a name looked up
included."""

from __future__ import annotations

import socket
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.elsewhere import no_outside  # noqa: F401 (a fixture)
from wavescribe.outside.client import Client, Unreachable

# What the page and the first start read before anything is chosen (GET, no query). Not the
# live event stream (it never ends), nor the search of Hugging Face for more models, which the
# page never makes by itself: it is the person's own search, online by its nature.
PAGE = (
    "/api/state",
    "/api/hello",
    "/api/alerts",
    "/api/catches",
    "/api/guides",
    "/api/history",
)
MANAGE = (
    "/status",
    "/stations",
    "/home-language",
    "/setup",
    "/setup/terms",
    "/setup/where",
    "/setup/languages",
    "/setup/kinds",
    "/setup/receivers",
    "/setup/ready",
    "/setup/downloads",
    "/models",
    "/models/plan",
    "/rules",
    "/outputs",
    "/deliveries",
    "/receivers",
    "/radio",
    "/radio/confirmations",
    "/radio/plan",
    "/jobs",
)
# What the page reads from /api/v1 (as the page on this machine, with no token).
V1 = (
    "/digest/schedule",
    "/utterances/days",
    "/digests",
    "/catalog/stations",
    "/outputs",
    "/node",
    "/tokens",
    "/stations",
    "/rules",
    "/health",
    "/guides/videos",
)


def test_the_guard_catches_a_call_outside(
    no_outside: list[Any],  # noqa: F811 (the fixture, imported above)
) -> None:
    assert urllib.request.getproxies() == {"no": "*"}  # no proxy, the system's neither
    with pytest.raises(Unreachable):
        Client("https://api.example.com/v1").models()
    with pytest.raises(OSError), socket.socket() as s:
        s.connect(("192.0.2.1", 443))
    assert ("name", "api.example.com") in no_outside and ("192.0.2.1", 443) in no_outside


def test_a_fresh_install_reaches_nothing_outside_this_mac(
    no_outside: list[Any],  # noqa: F811 (the fixture, imported above)
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path, stations={}))
    try:
        for path in PAGE:
            status, _ = r.call("GET", path)
            assert status < 500, path
        for path in MANAGE:
            status, _ = r.call("GET", f"/api/manage{path}")
            assert status < 500, path
        for path in V1:
            status, _ = r.call("GET", f"/api/v1{path}")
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
