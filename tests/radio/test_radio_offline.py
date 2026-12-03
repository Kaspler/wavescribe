# SPDX-License-Identifier: Apache-2.0
"""A receiver needs no internet: an FM station on the stand-in dongle is heard, named, written and
translated with every attempt to reach off this Mac refused."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.support.elsewhere import no_outside as no_outside  # a fixture
from tests.support.radio import radio_app, stations
from tests.support.radio import sky as sky  # a fixture
from tests.support.wait import wait_for


def test_an_fm_station_is_named_and_written_with_no_way_off_this_mac(
    sky: Path, tmp_path: Path, no_outside: list[Any]
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])

    def rds_name() -> str | None:
        status, got = r.call("GET", "/api/v1/stations/valley/rds")
        assert status == 200, got
        return (got["rds"] or {}).get("ps")

    def lines() -> list[dict]:
        status, got = r.call("GET", "/api/v1/utterances?stations=valley")
        assert status == 200, got
        return got["utterances"]

    try:
        wait_for(lambda: rds_name() == "VALLEY", 20)
        wait_for(lines, 30)
        for u in lines():
            assert u["station"]["id"] == "valley" and u["text"] and u["translations"]["en"], u
    finally:
        r.close()
    assert no_outside == []
