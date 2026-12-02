# SPDX-License-Identifier: Apache-2.0
"""Digital radio is never played (docs/RADIO.md, "Digital signals aren't decoded"): through
the API, Hear it and Hear whoever talks refuse a digital frequency with a code, as the page never
offers them there, and no receiver is started for it, whatever kinds of radio the token is
given. Tuning one by hand still works and asks nothing, for a token given digital radio: a band
plan can be wrong where you are. The receiver is the stand-in rtl_sdr."""

from __future__ import annotations

from pathlib import Path

from tests.radio.test_live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.app import Running
from tests.support.v1 import call, token

DAB = 225.648  # a DAB block in band III: digital radio


def test_digital_radio_is_refused_by_hear_it_and_nothing_plays(
    node: Running,  # noqa: F811
    fake_rtl: Path,  # noqa: F811
) -> None:
    control = token(node, "control")
    status, got, _ = call(node, "POST", "/radio/ear", control, body={"mhz": DAB})
    assert status == 409 and got["code"] == "fact" and got["kind"] == "digital", got
    assert "doesn't decode digital radio" in got["error"]

    body = {"freqs_mhz": [446.00625, DAB], "mode": "nfm"}
    status, got, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert status == 409 and got["code"] == "fact" and got["kind"] == "digital", got
    assert call(node, "GET", "/radio/ear", control)[1] == {"ear": None}
    assert not fake_rtl.exists()  # no receiver was started for it

    # By hand it tunes, and asks nothing, for a token given digital radio.
    every = token(node, "control", all_kept=True)
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": DAB})
    assert status == 200 and st["privacy"] == "digital", st
    assert call(node, "DELETE", "/radio/hand/x", every)[0] == 200
