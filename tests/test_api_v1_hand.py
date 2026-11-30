# SPDX-License-Identifier: Apache-2.0
"""``/api/v1/radio/hand``: Radio's hand tuner from a program. It tunes, scans, skips and adds
what it is tuned to as a station; a kind of radio not confirmed for listening is refused with
the call that confirms it and never confirmed as a side effect; a token that reads only what may
leave isn't told whether anyone talks there. The receiver is fake (``fake_rtl``): nothing real is
opened, nothing plays."""

from __future__ import annotations

import pytest

from tests.test_api_v1 import call, token
from tests.test_app import Running
from tests.test_live import fake_rtl, node  # noqa: F401 (fixtures)
from wavescribe.radio import confirmations
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate

PMR = 446.00625


def test_tuning_by_hand_waits_for_its_kind_and_tells_activity_only_to_who_may_know(
    node: Running,  # noqa: F811
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    status, data, _ = call(node, "POST", "/radio/hand/x", control,
                           body={"mhz": PMR, "acknowledge": True})  # fmt: skip
    assert status == 409 and data["code"] == "acknowledge"  # acknowledge confirms nothing here
    assert data["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
    assert not node.app.live.is_open("x")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200

    status, st, _ = call(node, "POST", "/radio/hand/x", control, body={"mhz": PMR})
    assert status == 200 and st["open"] and st["mode"] == "nfm" and st["privacy"] == "private"
    route = next(r for r in ROUTES if r.name == "tune_by_hand")
    assert validate(st, route.response) == []
    assert "signal_db" not in st and "squelch_open" not in st  # private radio stays here
    every = token(node, "control", all_kept=True)
    st = call(node, "GET", "/radio/hand/x?lo=445.9&hi=446.2", every)[1]
    assert "signal_db" in st and st["mhz"] == PMR
    listed = call(node, "GET", "/radio/hand", every)[1]["receivers"]
    assert [r["id"] for r in listed] == ["x"] and listed[0]["open"]
    gone = call(node, "GET", "/radio/hand/zz", control)[1]
    assert gone["code"] == "not_found" and "GET /api/v1/receivers lists them" in gone["error"]

    status, st, _ = call(node, "DELETE", "/radio/hand/x", control)
    assert status == 200 and st["open"] is False and not node.app.live.is_open("x")


def test_a_scan_by_hand_skips_a_channel_and_ends_on_the_one_it_is_on(
    node: Running,  # noqa: F811
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert call(node, "POST", "/radio/hand/x/scan", control,
                body={"freqs_mhz": [PMR]})[1]["code"] == "closed"  # fmt: skip
    assert call(node, "POST", "/radio/hand/x", control, body={"mhz": PMR})[0] == 200
    both = [PMR, 446.09375]
    status, st, _ = call(node, "POST", "/radio/hand/x/scan", control,
                         body={"freqs_mhz": both, "mode": "nfm"})  # fmt: skip
    assert status == 200 and st["scan"]["freqs_mhz"] == both
    assert "hits" not in st["scan"]  # which channel talks: not for a token reading what leaves
    status, st, _ = call(node, "POST", "/radio/hand/x/lockout", control, body={"mhz": both[1]})
    assert status == 200 and st["scan"]["locked_out_mhz"] == [both[1]]
    st = call(node, "DELETE", "/radio/hand/x/scan", control)[1]
    assert st["scan"] is None and st["open"]
    call(node, "DELETE", "/radio/hand/x", control)


def test_adding_what_is_tuned_never_confirms_its_kind(
    node: Running,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert call(node, "POST", "/radio/hand/x", control, body={"mhz": PMR})[0] == 200
    add = {"does": "listen", "language": "fr-FR", "retune": True, "acknowledge": True}
    with monkeypatch.context() as m:  # no longer confirmed, though the receiver stays tuned
        m.setitem(confirmations.CONFIRMED, "private", {})
        status, data, _ = call(node, "POST", "/radio/hand/x/station", admin, body=add)
        assert status == 409 and data["code"] == "acknowledge", data
        assert data["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
        assert not confirmations.confirmed("private", "listen")
    assert not any(s.sdr is not None for s in node.app.config.stations)
    status, st, _ = call(node, "POST", "/radio/hand/x/station", control, body=add)
    assert status == 200 and st["transcribe"] is False, st
    assert not node.app.live.is_open("x")  # let go once the station is made
