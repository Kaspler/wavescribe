# SPDX-License-Identifier: Apache-2.0
"""Keeping a lent receiver where it went says where it stays only to a caller who may be given
the kind of radio there (radio/ear.py ``Ear.keep``, ``Ear.keep_loan`` with ``kinds``): a
receiver's centre says where as much as what it hears there does. On the stand-in rtl_sdr."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.radio.test_radio_keeper import radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.app import Running
from tests.support.v1 import call, token
from tests.support.wait import wait_for

pytestmark = pytest.mark.usefixtures("sky")

OPEN = frozenset({"broadcast", "amateur", "utility"})  # a caller not given private radio
BUSINESS, SHIPS = 157.6, 157.35  # business radio (private); the ships' channels (utility)
STOPS = " Valley stops until a receiver hears it again."


def started(tmp_path: Path) -> Running:
    """Valley running on receiver A, and private radio confirmed for listening."""
    r = radio_app(tmp_path, stations(), ["valley"])
    assert call(r, "POST", "/radio/confirmations/private/listen", token(r, "admin"))[0] == 200
    wait_for(lambda: r.app.running() == {"valley"})
    return r


def moved(r: Running, **body: object) -> None:
    """Receiver A lent to be looked at where ``body`` says."""
    status, got, _ = call(r, "POST", "/receivers/a/move", token(r, "control"), body=body)
    assert status == 200, got


def test_keeping_says_no_place_unless_both_the_centre_s_kind_and_the_heard_one_may_leave(
    tmp_path: Path,
) -> None:
    """Private radio may leave this Mac and utility radio may not. Hear it on business radio
    just above the ships' channels lends receiver A with its centre among them: kept through
    the API, neither the answer nor its words say where A stays."""
    r = started(tmp_path)
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)
        assert call(r, "POST", "/radio/confirmations/private/send_out", admin)[0] == 200
        assert call(r, "POST", "/radio/policy/private", admin, body={"export": True})[0] == 200
        body = {"mhz": BUSINESS, "take": True}
        status, got, _ = call(r, "POST", "/radio/ear", control, body=body)
        assert status == 200 and got["ear"]["receiver"] == "a", got
        loan = call(r, "GET", "/radio/ear", every)[1]["ear"]["loan"]
        assert loan["center_mhz"] == SHIPS  # utility radio, a fixed offset below
        status, kept, _ = call(r, "POST", "/radio/ear/keep", control)
        assert status == 200, kept
        assert kept["words"] == "Receiver A stays where it went." + STOPS
        assert "center_mhz" not in kept["moved"]["receiver"]
    finally:
        r.close()


def test_keeping_a_look_loan_says_where_it_stays_only_in_a_kind_the_caller_may_have(
    tmp_path: Path,
) -> None:
    r = started(tmp_path)
    try:
        moved(r, center_mhz=446.1, look=True, take=True)
        kept = r.app.ear.keep_loan("a", kinds=OPEN)
        assert kept["words"] == "Receiver A stays where it went." + STOPS
        # In amateur radio, which the caller may have, it says where; and to everyone.
        moved(r, center_mhz=145.0, look=True)
        assert r.app.ear.keep_loan("a", kinds=OPEN)["words"] == "Receiver A stays at 145 MHz."
        moved(r, center_mhz=446.1, look=True)
        assert r.app.ear.keep_loan("a")["words"] == "Receiver A stays at 446.1 MHz."
    finally:
        r.close()
