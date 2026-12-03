# SPDX-License-Identifier: Apache-2.0
"""Digital radio is never played, by hearing a frequency or by hearing whoever talks: through
the API it is refused with the code ``fact`` and its kind, and the API's description lists that
code for both operations, so a program knows to expect it."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.radio.test_radio_antennas import file_with
from tests.support.app import Running, make_app
from tests.support.v1 import call, token

TETRA = 390.0  # digital emergency services, where the band plan is CEPT's


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


def test_digital_radio_is_refused_with_its_fact_and_the_description_says_so(
    node: Running,
) -> None:
    control = token(node, "control")
    status, refused, _ = call(node, "POST", "/radio/ear", control, body={"mhz": TETRA})
    assert (status, refused["code"], refused["kind"]) == (409, "fact", "digital")
    body = {"freqs_mhz": [TETRA, TETRA + 0.025], "mode": "nfm"}
    status, refused, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert (status, refused["code"], refused["kind"]) == (409, "fact", "digital")
    # Without a mode, as on the page: narrowband FM, the same refusal.
    body = {"freqs_mhz": [TETRA, TETRA + 0.025]}
    status, refused, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert (status, refused["code"], refused.get("kind")) == (409, "fact", "digital"), refused
    assert call(node, "GET", "/radio/ear", control)[1]["ear"] is None  # nothing plays

    paths = call(node, "GET", "/openapi.json")[1]["paths"]
    for path in ("/api/v1/radio/ear", "/api/v1/radio/ear/scan"):
        assert "fact" in paths[path]["post"]["x-refusals"], path
