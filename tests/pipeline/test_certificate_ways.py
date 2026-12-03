# SPDX-License-Identifier: Apache-2.0
"""What a station whose https certificate is refused tells the person to do are ways that
exist: the stations file takes the allowance, and so does an admin token through
``/api/v1``; the page has no switch for it, so the words name none."""

from __future__ import annotations

from pathlib import Path

from tests.support.app import BASE, Running, make_app
from tests.support.v1 import call, token
from wavescribe.config import parse_stations
from wavescribe.sources.stream import certificate_choices


def test_the_ways_a_refused_certificate_names_are_ways_that_exist(tmp_path: Path) -> None:
    assert "accept_invalid_certificate = true" in certificate_choices()

    allowed = {**BASE["station"][0], "accept_invalid_certificate": True}
    stations = parse_stations({**BASE, "station": [allowed]}, tmp_path / "stations.toml")
    assert stations.get("a").accept_invalid_certificate  # the stations file takes it

    r = Running(make_app(tmp_path))
    try:
        allow = {"accept_invalid_certificate": True}
        status, said, _ = call(r, "POST", "/stations/a", token(r, "control"), allow)
        assert status == 403, said  # a control token can't: it needs an admin's
        status, row, _ = call(r, "POST", "/stations/a", token(r, "admin"), allow)
        assert status == 200 and row["accept_invalid_certificate"] is True
    finally:
        r.close()
