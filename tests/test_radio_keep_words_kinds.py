# SPDX-License-Identifier: Apache-2.0
"""Keeping a lent receiver where it went says where it stays only to a caller who may be given
the kind of radio there (radio/ear.py ``Ear.keep``, ``Ear.keep_loan`` with ``kinds``): a
receiver's centre says where as much as what it hears there does. On the stand-in rtl_sdr."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.test_radio_keeper import radio_app, sky, stations  # noqa: F401 (sky: a fixture)

pytestmark = pytest.mark.usefixtures("sky")

OPEN = frozenset({"broadcast", "amateur", "utility"})  # a caller not given private radio
PMR1 = 446.00625  # walkie-talkie channel 1: private radio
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


def test_keeping_hear_it_s_receiver_among_walkie_talkies_leaves_the_place_out(
    tmp_path: Path,
) -> None:
    r = started(tmp_path)
    try:
        control = token(r, "control")
        body = {"mhz": PMR1, "take": True}
        status, got, _ = call(r, "POST", "/radio/ear", control, body=body)
        assert status == 200 and got["ear"]["receiver"] == "a", got
        kept = r.app.ear.keep(kinds=OPEN)
        assert kept["words"] == "Receiver A stays where it went." + STOPS
        call(r, "DELETE", "/radio/ear", control)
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
