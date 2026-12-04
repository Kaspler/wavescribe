# SPDX-License-Identifier: Apache-2.0
"""``/api/v1/radio/hand``: Radio's hand tuner from a program. It tunes, scans, skips and adds
what it is tuned to as a station; a kind of radio not confirmed for listening is refused with
the call that confirms it and never confirmed as a side effect; a token not given that kind is
refused tuning there (``not_given``) and isn't told whether anyone talks there. The receiver is
fake (``fake_rtl``): nothing real is opened, nothing plays."""

from __future__ import annotations

import json

import pytest

from tests.support.app import Running
from tests.support.live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from wavescribe.radio import bandplan, confirmations
from wavescribe.refusal import Refusal
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.radio import SCAN_BODY, SCAN_MAX
from wavescribe.web.v1.schema import validate
from wavescribe.web.v1.table import MAX_BODY

PMR = 446.00625


def test_tuning_by_hand_waits_for_its_kind_and_tells_activity_only_to_who_may_know(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    every = token(node, "control", all_kept=True)  # given every kind
    status, data, _ = call(
        node, "POST", "/radio/hand/x", every, body={"mhz": PMR, "acknowledge": True}
    )
    assert status == 409 and data["code"] == "acknowledge"  # acknowledge confirms nothing here
    assert data["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
    assert not node.app.live.is_open("x")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    # A token not given private radio: refused, nothing tuned.
    status, data, _ = call(node, "POST", "/radio/hand/x", control, body={"mhz": PMR})
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "private", data
    assert not node.app.live.is_open("x")

    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})
    assert status == 200 and st["open"] and st["mode"] == "nfm" and st["privacy"] == "private"
    route = next(r for r in ROUTES if r.name == "tune_by_hand")
    assert validate(st, route.response) == []
    st = call(node, "GET", "/radio/hand/x", control)[1]
    assert "signal_db" not in st and "squelch_open" not in st  # private radio stays here
    st = call(node, "GET", "/radio/hand/x?lo=445.9&hi=446.2", every)[1]
    assert "signal_db" in st and st["mhz"] == PMR
    listed = call(node, "GET", "/radio/hand", every)[1]["receivers"]
    assert [r["id"] for r in listed] == ["x"] and listed[0]["open"]
    gone = call(node, "GET", "/radio/hand/zz", control)[1]
    assert gone["code"] == "not_found" and "There is no receiver" in gone["error"]

    status, st, _ = call(node, "DELETE", "/radio/hand/x", control)
    assert status == 200 and st["open"] is False and not node.app.live.is_open("x")


def test_a_scan_by_hand_skips_a_channel_and_ends_on_the_one_it_is_on(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    every = token(node, "control", all_kept=True)  # given every kind
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert (
        call(node, "POST", "/radio/hand/x/scan", every, body={"freqs_mhz": [PMR]})[1]["code"]
        == "closed"
    )
    assert call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})[0] == 200
    both = [PMR, 446.09375]
    status, st, _ = call(
        node, "POST", "/radio/hand/x/scan", every, body={"freqs_mhz": both, "mode": "nfm"}
    )
    assert status == 200 and st["scan"]["freqs_mhz"] == both
    seen = call(node, "GET", "/radio/hand/x", control)[1]["scan"]
    assert seen["freqs_mhz"] == [] and "hits" not in seen  # not for a token not given the kind
    status, st, _ = call(node, "POST", "/radio/hand/x/lockout", every, body={"mhz": both[1]})
    assert status == 200 and st["scan"]["locked_out_mhz"] == [both[1]]
    status, data, _ = call(node, "POST", "/radio/hand/x/lockout", control, body={"mhz": PMR})
    assert status == 403 and data["code"] == "not_given", data
    st = call(node, "DELETE", "/radio/hand/x/scan", every)[1]
    assert st["scan"] is None and st["open"]
    call(node, "DELETE", "/radio/hand/x", every)


def test_a_scan_by_hand_takes_every_channel_of_the_widest_band_heard_by_ear(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    """The 70 cm band's 2,401 channels at 12.5 kHz, a body near 26 KB: the list and its body
    are as large as a scan may be (``SCAN_MAX``, ``SCAN_BODY``), and one channel more is not."""
    every, admin = token(node, "control", all_kept=True), token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})[0] == 200
    freqs = [round(420 + k * 0.0125, 5) for k in range(SCAN_MAX)]
    body = {"freqs_mhz": freqs, "mode": "nfm"}
    assert MAX_BODY < len(json.dumps(body)) <= SCAN_BODY
    status, st, _ = call(node, "POST", "/radio/hand/x/scan", every, body=body)
    assert status == 200 and st["scan"]["freqs_mhz"], st  # those its window holds
    body["freqs_mhz"] = [*freqs, 450.0125]
    status, data, _ = call(node, "POST", "/radio/hand/x/scan", every, body=body)
    assert (status, data["code"]) == (400, "bad_request"), data
    call(node, "DELETE", "/radio/hand/x", every)


def test_adding_what_is_tuned_never_confirms_its_kind(
    node: Running,  # noqa: F811 - the fixture, by its own name
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = token(node, "admin")
    every, everything = token(node, "control", all_kept=True), token(node, "admin", all_kept=True)
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})[0] == 200
    add = {"does": "listen", "language": "fr-FR", "retune": True, "acknowledge": True}
    with monkeypatch.context() as m:  # no longer confirmed, though the receiver stays tuned
        m.setitem(confirmations.CONFIRMED, "private", {})
        status, data, _ = call(node, "POST", "/radio/hand/x/station", everything, body=add)
        assert status == 409 and data["code"] == "acknowledge", data
        assert data["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
        assert not confirmations.confirmed("private", "listen")
    assert not any(s.sdr is not None for s in node.app.config.stations)
    status, st, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert status == 200 and st["transcribe"] is False, st
    assert not node.app.live.is_open("x")  # let go once the station is made


MARINE = 157.4375  # a channel of the marine band: utility radio at the band's width


def test_a_station_from_the_hand_tuner_confirms_nothing_and_is_judged_as_wide_as_it_is_made(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    """Adding what is tuned confirms no kind, not even the one its station is made in when
    the receiver was tuned in another; and a station is judged as wide as it is made: one as
    wide as broadcast FM that reaches private radio is private radio, never made for a caller
    not given that kind."""
    admin, every = token(node, "admin"), token(node, "control", all_kept=True)
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    # Tuned 30 kHz wide it is private radio; its station is made as wide as the band's
    # channels, utility radio, which nobody has confirmed.
    hand = {"mhz": MARINE, "mode": "nfm", "channel_khz": 30}
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body=hand)
    assert status == 200 and st["privacy"] == "private", st
    add = {"does": "listen", "language": "fr-FR", "retune": True}
    status, data, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert status == 409 and data["code"] == "acknowledge", data
    assert data["confirm"].startswith("POST /api/v1/radio/confirmations/utility/listen")
    assert not confirmations.confirmed("utility", "listen")
    call(node, "DELETE", "/radio/hand/x", every)

    assert call(node, "POST", "/radio/confirmations/utility/listen", admin)[0] == 200
    wide = {"device": "x", "mhz": MARINE, "mode": "wfm", "language": "fr-FR", "retune": True}
    with pytest.raises(Refusal) as refused:
        node.app.radio.tune(wide, kinds=frozenset({"broadcast", "utility"}))
    assert refused.value.code == "not_given" and refused.value.extra["kind"] == "private"
    assert not any(s.sdr is not None for s in node.app.config.stations)


EDGE = 157.44  # by the marine band's top: utility radio 12.5 kHz wide, private at its channels'


def test_a_station_s_kind_refusal_names_that_kind_and_no_frequency(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    """A station goes by the kind of radio it would be made in, and a token not given that kind
    is refused by a sentence naming the kind and no frequency (docs/API.md): one tuned as wide
    as broadcast FM on a marine channel, and one made from the hand tuner as wide as its band's
    channels, are private radio where the frequency alone is utility radio, which the token is
    given."""
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/send_out", admin)[0] == 200
    assert call(node, "POST", "/radio/policy/utility", admin, body={"export": True})[0] == 200
    assert call(node, "POST", "/radio/confirmations/utility/listen", admin)[0] == 200
    control = token(node, "control")  # given broadcast and utility radio, not private

    def refused(data: dict) -> bool:
        return data.get("code") == "not_given" and data.get("kind") == "private"

    wide = {"device": "x", "mhz": MARINE, "mode": "wfm", "language": "fr-FR", "retune": True}
    status, data, _ = call(node, "POST", "/radio/tune", control, body=wide)
    assert status == 403 and refused(data), data
    assert "157" not in json.dumps(data), data
    hand = {"mhz": EDGE, "mode": "nfm", "channel_khz": 12.5}
    status, st, _ = call(node, "POST", "/radio/hand/x", control, body=hand)
    assert status == 200 and st["privacy"] == "utility", st
    add = {"does": "listen", "language": "fr-FR", "retune": True}
    status, data, _ = call(node, "POST", "/radio/hand/x/station", control, body=add)
    assert status == 403 and refused(data), data
    assert "157" not in json.dumps(data), data
    assert not any(s.sdr is not None for s in node.app.config.stations)
    call(node, "DELETE", "/radio/hand/x", control)


def test_a_watch_s_kind_refusal_names_that_kind_and_no_frequency(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    """A watch goes by the strictest kind of radio in the range it watches, and a token not
    given that kind is refused by the sentence naming the kind and no frequency (docs/API.md):
    not where in the range that kind is, which the request never sent. Here a range from the
    marine band, utility radio, which the token is given, into business radio, private."""
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/send_out", admin)[0] == 200
    assert call(node, "POST", "/radio/policy/utility", admin, body={"export": True})[0] == 200
    control = token(node, "control")  # given broadcast and utility radio, not private
    lo, hi = 157.3, 157.6
    kind, at = bandplan.strictest_over(lo * 1e6, hi * 1e6, "cept")
    assert kind == "private" and bandplan.privacy_of(lo * 1e6, "cept") == "utility"
    body = {"name": "Harbour", "device": "x", "watch": [lo, hi], "language": "fr-FR"}
    status, data, _ = call(node, "POST", "/stations", control, body=body)
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "private", data
    assert bandplan.mhz_text(at / 1e6) not in json.dumps(data), data
    assert not any(s.sdr is not None for s in node.app.config.stations)


def test_a_wrong_mode_is_bad_mode_whatever_kinds_the_caller_is_given(
    node: Running,  # noqa: F811 - the fixture, by its own name
) -> None:
    """A mode there is none of is the same bad request for every caller: ``bad_mode`` from the
    hand tuner, and from a station tuned before whether the caller is given the kind of radio
    it would be made in (private radio here)."""
    control, every = token(node, "control"), token(node, "control", all_kept=True)
    for who in (control, every):
        status, data, _ = call(node, "POST", "/radio/hand/x", who, body={"mhz": PMR, "mode": "ssb"})
        assert status == 409 and data["code"] == "bad_mode", data
        assert data["error"].startswith("The mode is one of wfm"), data
    assert not node.app.live.is_open("x")
    body = {"device": "x", "mhz": PMR, "mode": "ssb", "language": "fr-FR", "retune": True}
    for kinds in (frozenset({"broadcast", "utility"}), None):
        with pytest.raises(Refusal) as refused:
            node.app.radio.tune(body, kinds=kinds)
        assert refused.value.code == "bad_mode", refused.value
    assert not any(s.sdr is not None for s in node.app.config.stations)
