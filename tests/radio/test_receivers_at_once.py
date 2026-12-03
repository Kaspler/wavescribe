# SPDX-License-Identifier: Apache-2.0
"""Several receivers at once on one antenna: three stand-in dongles hear the same made-up sky, as
through a splitter, and each writes the station it is tuned to, at the same time, from one
rtl_sdr of its own."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support.radio import SKY, radio_app, stations
from tests.support.radio import sky as sky  # a fixture
from tests.support.receivers import spawns
from tests.support.wait import wait_for

THREE = [
    {"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "b", "serial": "SIM00002", "center_mhz": 98.0, "gain_db": 20},
    {"id": "c", "serial": "SIM00003", "center_mhz": 104.0, "gain_db": 20},
]
LAKE = {"id": "lake", "name": "Lake", "fm_mhz": 104.4, "device": "c"}


def test_three_receivers_on_one_sky_each_write_their_own_station_at_once(
    sky: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lake = {"kind": "wfm", "mhz": 104.4, "ps": "LAKE"}
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": [*SKY["transmitters"], lake]}))
    config = stations(LAKE, devices=tuple(THREE))
    pinned = {"valley": "a", "river": "b", "lake": "c"}
    for st in config["station"]:
        st["device"] = pinned.get(st["id"], st["device"])
    r = radio_app(tmp_path, config, list(pinned))

    def names() -> dict[str, str | None]:
        out = {}
        for sid in pinned:
            status, got = r.call("GET", f"/api/v1/stations/{sid}/rds")
            assert status == 200, got
            out[sid] = (got["rds"] or {}).get("ps")
        return out

    try:
        wait_for(lambda: names() == {"valley": "VALLEY", "river": "RIVER", "lake": "LAKE"}, 30)
        for sid, rx in pinned.items():
            status, st = r.call("GET", f"/api/v1/stations/{sid}")
            assert status == 200 and st["running"] and st["written_by"] == rx, st
        # Each receiver is one rtl_sdr process, started once, whatever it writes.
        assert [spawns(sky, d["serial"]) for d in THREE] == [1, 1, 1]
    finally:
        r.close()
