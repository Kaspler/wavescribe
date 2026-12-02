# SPDX-License-Identifier: Apache-2.0
"""Where a receiver sits, and the range a sweep or a look covers, say where as much as what is
heard there: in private radio they stay out of the log by default, as its frequencies do
(``bandplan.logged_where``). A receiver opened to be looked at, a scan, and a receiver back
from covering for another, on the stand-in programs."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tests.radio.test_radio_claims import power  # noqa: F401 (fixture)
from tests.radio.test_radio_dropouts import plug, plug_in, returned, unplug, usb, written_by  # noqa: F401
from tests.radio.test_radio_keeper import A, B, heard, radio_app, sky, stations  # noqa: F401
from tests.radio.test_radio_look_around import radio  # noqa: F401 (fixture)
from tests.radio.test_radio_private_finds import json_log  # noqa: F401 (fixture)
from tests.support.app import Running
from tests.support.v1 import call, token
from tests.support.wait import wait_for

PMR = (446.00625, 446.19375)  # the walkie-talkie channels: private radio
PARKED = 446.1  # a receiver left among them


def said(path: Path, name: str) -> list[dict]:
    lines = path.read_text("utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e.get("msg") == name]


def test_a_receiver_looked_at_and_a_scan_in_private_radio_say_where_only_outside_it(
    radio: Running,  # noqa: F811
    json_log: Path,  # noqa: F811
) -> None:
    control = token(radio, "control")
    # Receiver X sits at 445.85 MHz, beside the walkie-talkies: its picture opens it there.
    status, out, _ = call(radio, "GET", "/receivers/x/waterfall", control)
    assert status == 200, out
    wait_for(lambda: said(json_log, "receiver_view_open"))
    radio.app.views.let_go("x")
    # A scan of the walkie-talkie channels, then one of broadcast FM.
    for lo, hi in (PMR, (88.0, 90.0)):
        body = {"device": "x", "start_mhz": lo, "stop_mhz": hi}
        status, got, _ = call(radio, "POST", "/radio/scan", control, body=body)
        assert status == 200, got
        radio.app.radio.wait_scan(30.0)
        scan = call(radio, "GET", "/radio/scan", control)[1]["scan"]
        assert scan["phase"] == "done", scan

    assert "center_mhz" not in said(json_log, "receiver_view_open")[0]
    sweeps = said(json_log, "scan_sweep")
    assert [(e.get("start_mhz"), e.get("stop_mhz")) for e in sweeps] == [(None, None), (88.0, 90.0)]
    text = json_log.read_text("utf-8")
    for trace in ("445.85", "445850000", *map(str, PMR), "446006250", "446193750"):
        assert trace not in text, trace


def test_a_receiver_back_from_covering_says_where_it_went_back_to_only_outside_private_radio(
    plug,  # noqa: F811
    usb: dict,  # noqa: F811
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """B, parked among the walkie-talkies, covers for A while A is unplugged: where it goes, in
    broadcast FM, is said; where it goes back to isn't."""
    parked = {**B, "center_mhz": PARKED}
    r = radio_app(tmp_path, stations(devices=(A, parked)), ["valley", "hill"])
    try:
        wait_for(lambda: heard(r, "valley") == "VALLEY", 20)
        with caplog.at_level(logging.INFO):
            unplug(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, "b", "valley", "hill"), 20)
            plug_in(plug, usb, "SIM00001")
            wait_for(lambda: written_by(r, "a", "valley", "hill"), 20)
            wait_for(lambda: returned(caplog), 20)
    finally:
        r.close()
    taken = [rec.fields for rec in caplog.records if rec.getMessage() == "kept_taken_over"]
    assert taken and 91.5 < taken[0]["center_mhz"] < 93.5, taken
    assert returned(caplog) == [{"receiver": "b"}]
