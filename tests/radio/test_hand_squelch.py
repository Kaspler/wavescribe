# SPDX-License-Identifier: Apache-2.0
"""The hand tuner's squelch, as Hear it's: it starts with the band's (open where an ordinary
radio hisses, the band plan's ``hear_squelch``; automatic where people talk in bursts), the
person's choice wins, and a closed one is said with the level that opens it. The receiver is
the stand-in rtl_sdr (``fake_rtl``): nothing real is opened, nothing plays."""

from __future__ import annotations

from typing import Any

from tests.support.app import Running
from tests.support.live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import bandplan, words

DAB = 225.648  # a DAB block: digital, its squelch open
PMR = 446.00625  # a PMR446 channel: walkie-talkies, burst talk
QUIET = 145.9  # a 2 m channel with nothing on it
SW_11M = 25.8  # shortwave broadcasting: its squelch open


def tune(r: Running, **body: object) -> dict[str, Any]:
    status, st = r.call("POST", "/api/v1/radio/hand/x", body)
    assert status == 200 and isinstance(st, dict), st
    return st


def now(r: Running) -> dict[str, Any]:
    st = r.call("GET", "/api/v1/radio/hand/x")[1]
    assert isinstance(st, dict), st
    return st


def test_the_hand_tuner_starts_with_its_bands_squelch_and_the_choice_wins(
    node: Running,  # noqa: F811 (the fixture, by its own name)
) -> None:
    assert tune(node, mhz=DAB)["squelch_db"] == bandplan.HEAR_OPEN_DB
    node.may_listen("private")
    assert tune(node, mhz=PMR)["squelch_db"] is None
    # The person's choice wins: automatic chosen on an open band, a level anywhere.
    assert tune(node, mhz=DAB, squelch_db=None)["squelch_db"] is None
    assert tune(node, mhz=PMR, squelch_db=-40)["squelch_db"] == -40
    # Broadcast FM has no squelch.
    assert tune(node, mhz=99.5)["squelch_db"] is None


def test_a_station_made_from_an_open_squelch_keeps_hiss_from_its_words(
    node: Running,  # noqa: F811 (the fixture, by its own name)
) -> None:
    assert tune(node, mhz=SW_11M)["squelch_db"] == bandplan.HEAR_OPEN_DB
    body = {"name": "Shortwave", "language": "fr-FR", "retune": True}
    status, st = node.call("POST", "/api/v1/radio/hand/x/station", body)
    assert status == 200, st
    made = next(s for s in node.app.config.stations if s.name == "Shortwave")
    assert made.sdr is not None and made.sdr.squelch_db is None  # its own: automatic
    # A level the person set is kept.
    tune(node, mhz=SW_11M, squelch_db=-40)
    body = {"name": "Shortwave too", "language": "fr-FR", "retune": True}
    assert node.call("POST", "/api/v1/radio/hand/x/station", body)[0] == 200
    made = next(s for s in node.app.config.stations if s.name == "Shortwave too")
    assert made.sdr is not None and made.sdr.squelch_db == -40


def test_the_hand_tuner_says_a_closed_squelch_and_one_level_opens_it(
    node: Running,  # noqa: F811 (the fixture, by its own name)
) -> None:
    st = tune(node, mhz=QUIET, mode="nfm")
    assert st["squelch_db"] is None and st["squelch_lowest_db"] == bandplan.HEAR_OPEN_DB
    wait_for(lambda: now(node)["squelch_open"] is False)
    assert now(node)["squelch_words"] == words.SQUELCH_CLOSED
    tune(node, mhz=QUIET, mode="nfm", squelch_db=st["squelch_lowest_db"])
    wait_for(lambda: now(node)["squelch_open"] is True)
    assert now(node)["squelch_words"] is None
    st = tune(node, mhz=99.5)  # broadcast FM: nothing to say, nothing to open
    assert (st["squelch_words"], st["squelch_lowest_db"]) == (None, None)


def test_a_token_not_given_the_kind_isnt_told_its_squelch_is_closed(
    node: Running,  # noqa: F811 (the fixture, by its own name)
) -> None:
    node.may_listen("private")
    tune(node, mhz=PMR, mode="nfm", squelch_db=0.0)  # shut: nothing reaches 0 dBFS
    wait_for(lambda: now(node)["squelch_words"] == words.SQUELCH_CLOSED)
    st = call(node, "GET", "/radio/hand/x", token(node, "control"))[1]
    assert st is not None and "squelch_words" not in st and "squelch_open" not in st
    assert st["squelch_lowest_db"] == bandplan.HEAR_OPEN_DB  # the same everywhere
