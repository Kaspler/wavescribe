# SPDX-License-Identifier: Apache-2.0
"""The API's audit line names what a request did (``act``) in its text as its fields are written:
quoted when it is more than one word, so the line still splits back into its key=value pairs."""

from __future__ import annotations

import logging
import shlex
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def test_an_act_of_more_than_one_word_is_quoted_in_the_audit_line(
    node: Running, monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing goes online: the directory's answer is made up here.
    monkeypatch.setattr(
        "wavescribe.admin.station_catalog", lambda *a: {"results": [], "source": "online"}
    )
    route = "GET /api/v1/catalog/stations 200"
    with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
        status, _, _ = call(node, "GET", "/catalog/stations?online=true", token(node, "control"))
        wait_for(lambda: audited(caplog, route))
    assert status == 200
    [line] = audited(caplog, route)
    assert 'act="searching online"' in line
    pairs = dict(p.split("=", 1) for p in shlex.split(line) if "=" in p)
    assert pairs["act"] == "searching online" and pairs["from"] == "loopback"
