# SPDX-License-Identifier: Apache-2.0
"""A frequency /api/v1 takes is a number of MHz (``center_mhz``) or a list of them (``mhz``,
``fm_mhz``). One sent as a bare number or in a string is refused before anything runs (400
``bad_request``), and the refusal says the shape it wants, with an example. Wavescribe's own
clients never send one so: the page's requests are typed by lib/api-types.ts, which is made from
the same description (docs/openapi.json, held to it by the commit checks), and the commands'
requests are checked here against the same schemas the server checks them with."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, node  # noqa: F401 (the fixture the tests take)
from tests.support.commands import held, run
from wavescribe.agent.client import Client, Refused
from wavescribe.agent.home_cli import example_lists
from wavescribe.web import v1  # noqa: F401 (its modules fill the table)
from wavescribe.web.v1.schema import validate
from wavescribe.web.v1.table import PREFIX, ROUTES


@pytest.mark.parametrize(
    ("path", "body", "said"),
    [
        ("/stations", {"name": "S", "mhz": 145.5}, "body.mhz must be array, e.g. [145.5]"),
        ("/stations", {"name": "S", "mhz": ["145.5"]}, "body.mhz[0] must be number, e.g. 145.5"),
        ("/stations", {"name": "S", "fm_mhz": 98.6}, "body.fm_mhz must be array, e.g. [98.6]"),
        ("/stations/a", {"mhz": "145.5"}, "body.mhz must be array or null, e.g. [145.5]"),
        ("/receivers/a/move", {"center_mhz": "98"}, "body.center_mhz must be number, e.g. 145.5"),
    ],
)
def test_a_frequency_of_another_shape_is_told_the_one_it_takes(
    node: Running,  # noqa: F811 (the fixture, imported above)
    path: str,
    body: dict[str, Any],
    said: str,
) -> None:
    status, err = node.call("POST", f"{PREFIX}{path}", body)
    assert (status, err["code"], err["error"]) == (400, "bad_request", said)


def _route_body(method: str, path: str) -> dict[str, Any] | None:
    """The body schema of the /api/v1 route ``method path`` answers; a KeyError for none."""
    for r in ROUTES:
        if r.method == method and re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", r.path), path):
            return r.body
    raise KeyError(f"{method} {PREFIX}{path}")


class _Read:
    """An answer read as a command reads one: in a ``with``, its body as JSON."""

    def __init__(self, value: Any) -> None:
        self.raw = json.dumps(value).encode()

    def __enter__(self) -> _Read:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self) -> bytes:
        return self.raw


# What a command reads before it sends: a home whose languages are set, and no stations yet.
READS = {"/api/v1/home-language": {"state": "set", "translate_to": ["en"]}, "/feed/v1/stations": []}


@pytest.mark.parametrize(
    "argv",
    [
        ("radio", "move", "a", "145.5"),
        ("radio", "move", "a", "145.5", "--look"),
        ("radio", "hear", "145.5"),
        ("radio", "found", "save", "145.5"),
        *(("stations", "add", "--list", name) for name in sorted(example_lists())),
    ],
    ids=lambda argv: " ".join(argv),
)
def test_what_the_commands_send_is_what_v1_takes(
    argv: tuple[str, ...], tmp_path: Path, capsys, monkeypatch
) -> None:
    """Each command runs against a stand-in for the server that checks what it is sent as the
    server does, and refuses every change once checked, so nothing happens."""
    sent: list[tuple[str, str, list[str]]] = []

    def answer(
        self: Client, method: str, path: str, query: Any = None, body: Any = None, **kw: Any
    ) -> Any:
        if method == "GET":
            return _Read(READS.get(path.split("?", 1)[0], {}))
        at = path.split("?", 1)[0].removeprefix(PREFIX)
        schema = _route_body(method, at)
        wrong = validate(body if body is not None else {}, schema, "body") if schema else []
        sent.append((method, at, wrong))
        raise Refused(409, "a stand-in: nothing was changed", "stand_in")

    monkeypatch.setattr(Client, "open", answer)
    with held(tmp_path / "h", monkeypatch, url="http://127.0.0.1:9/"):
        run(capsys, tmp_path / "h", *argv)
    assert sent, f"{' '.join(argv)} sent nothing"
    assert [(m, p) for m, p, wrong in sent if wrong] == [], sent
