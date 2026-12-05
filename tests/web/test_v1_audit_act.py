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


def test_the_pages_own_reads_leave_no_audit_line_but_its_acts_do(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    # The page asks what it shows every second or so; a line each would bury the acts.
    with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
        assert node.call("GET", "/api/v1/radio/ear/take")[0] == 200
        assert node.call("POST", "/api/v1/radio/ear/take", {"take": "ask"})[0] == 200
        status, _, _ = call(node, "GET", "/radio/ear/take", token(node, "read"))
        assert status == 200
        wait_for(lambda: audited(caplog, "POST /api/v1/radio/ear/take 200 token=page"))
        wait_for(lambda: audited(caplog, "GET /api/v1/radio/ear/take 200", "scope=read"))
    assert audited(caplog, "act=ear_take", "token=page")
    [read] = audited(caplog, "GET /api/v1/radio/ear/take")
    assert "token=page" not in read


def test_a_page_read_refused_leaves_an_audit_line(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    # A local program probing with the page's header leaves a trace of each miss.
    with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
        assert node.call("GET", "/api/v1/stations/zz")[0] == 404
        assert node.call("GET", "/api/v1/nowhere")[0] == 404
        wait_for(lambda: audited(caplog, "GET /api/v1/stations/{id} 404 token=page"))
        wait_for(lambda: audited(caplog, "GET (no route) 404"))
