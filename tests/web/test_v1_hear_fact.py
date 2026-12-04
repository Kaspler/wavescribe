# SPDX-License-Identifier: Apache-2.0
"""Hear whoever talks never listens on digital radio: through the API it is refused with the
code ``fact`` and its kind, and the API's description lists that code, so a program knows to
expect it. Hearing a digital frequency by hand is no fact: it plays, for a token given digital
radio, and the description of hearing a frequency no longer lists ``fact``."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.receivers import file_with
from tests.support.v1 import call, token

TETRA = 390.0  # digital emergency services, where the band plan is CEPT's


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


def test_a_scan_of_digital_radio_is_refused_with_its_fact_and_says_so(
    node: Running,
) -> None:
    control = token(node, "control")
    # By hand: the token's scope answers, as for any kind it isn't given; no fact.
    status, refused, _ = call(node, "POST", "/radio/ear", control, body={"mhz": TETRA})
    assert (status, refused["code"], refused["kind"]) == (403, "not_given", "digital")
    body = {"freqs_mhz": [TETRA, TETRA + 0.025], "mode": "nfm"}
    status, refused, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert (status, refused["code"], refused["kind"]) == (409, "fact", "digital")
    # Without a mode, as on the page: narrowband FM, the same refusal.
    body = {"freqs_mhz": [TETRA, TETRA + 0.025]}
    status, refused, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert (status, refused["code"], refused.get("kind")) == (409, "fact", "digital"), refused
    assert call(node, "GET", "/radio/ear", control)[1]["ear"] is None  # nothing plays

    paths = call(node, "GET", "/openapi.json")[1]["paths"]
    assert "fact" in paths["/api/v1/radio/ear/scan"]["post"]["x-refusals"]
    assert "fact" not in paths["/api/v1/radio/ear"]["post"]["x-refusals"]
