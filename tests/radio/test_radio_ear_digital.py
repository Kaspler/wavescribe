# SPDX-License-Identifier: Apache-2.0
"""Digital radio is heard by hand like any frequency a receiver reaches (docs/RADIO.md,
"Digital signals aren't decoded"): Hear it plays it, as an ordinary radio would, and it sounds
like noise, since nothing here decodes it; the note beside the button says so (``kind_rules``).
A token not given digital radio is refused it (``not_given``), as for any kind. Hear whoever
talks never listens on a digital channel. The receiver is the stand-in rtl_sdr."""

from __future__ import annotations

from pathlib import Path

from tests.support.app import Running
from tests.support.live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import offers

DAB = 225.648  # a DAB block in band III: digital radio


def test_digital_radio_plays_by_hand_with_its_note_beside_hear_it(
    node: Running,  # noqa: F811
    fake_rtl: Path,  # noqa: F811
) -> None:
    every = token(node, "control", all_kept=True)
    rules = call(node, "GET", "/radio/confirmations", every)[1]["kind_rules"]
    hear = rules["digital"]["offers"]["hear"]
    assert (hear["now"], hear["fact"], hear["note"]) == (True, None, offers.DIGITAL_NOTE)

    status, got, _ = call(node, "POST", "/radio/ear", every, body={"mhz": DAB})
    assert status == 200, got
    assert (got["ear"]["privacy"], got["ear"]["mhz"], got["ear"]["stopped"]) == (
        "digital",
        DAB,
        None,
    )
    wait_for(fake_rtl.exists)  # a receiver was started for it
    assert call(node, "DELETE", "/radio/ear", every)[0] == 200

    # A token not given digital radio is refused it, as any kind it isn't given.
    plain = token(node, "control")
    status, got, _ = call(node, "POST", "/radio/ear", plain, body={"mhz": DAB})
    assert (status, got["code"]) == (403, "not_given"), got

    # Hear whoever talks never listens on it: a list of nothing else is refused.
    body = {"freqs_mhz": [DAB, 227.36], "mode": "nfm"}
    status, got, _ = call(node, "POST", "/radio/ear/scan", every, body=body)
    assert status == 409 and got["code"] == "fact" and got["kind"] == "digital", got
    assert call(node, "GET", "/radio/ear", every)[1] == {"ear": None}

    # By hand on the hand tuner it tunes too, and asks nothing.
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": DAB})
    assert status == 200 and st["privacy"] == "digital", st
    assert call(node, "DELETE", "/radio/hand/x", every)[0] == 200
