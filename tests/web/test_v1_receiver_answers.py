# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``'s answers about receivers and stations, each in one shape and by one rule: a
station added from the hand tuner is given as one made by tuning is; where a cover goes back to
is told by its own kind of radio; setting a receiver aside answers its ``/receivers`` row. The
receivers are stand-ins: the one tuned by hand is the stand-in rtl_sdr, and nothing plays."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.live import fake_rtl as fake_rtl  # a fixture
from tests.support.receivers import file_with
from tests.support.v1 import call, token
from wavescribe import admin

HAM, PRIVATE = 145.5, 146.5  # amateur radio (the 2 m band ends at 146), then private radio
# A thread that fails while the app closes (a receiver it can't close) fails the test that left it.
pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


def amateur_leaves(node: Running) -> tuple[str, str, str]:
    """Amateur radio may leave this machine, private radio may not: an admin token, a control
    token given amateur radio but not private, and one given every kind."""
    adm = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/amateur/send_out", adm)[0] == 200
    assert call(node, "POST", "/radio/policy/amateur", adm, body={"export": True})[0] == 200
    return adm, token(node, "control"), token(node, "control", all_kept=True)


def test_a_station_added_from_the_hand_tuner_tells_no_place_a_station_made_by_tuning_wouldn_t(
    fake_rtl: Path, node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, some, every = amateur_leaves(node)
    made = {
        "id": "talk",
        "name": "Talk",
        "running": True,
        "waiting_why": None,
        # Its receiver moved to hear it, onto a window centred on private radio.
        "receiver": {"id": "a", "center_mhz": PRIVATE, "moved": True},
        "loan_kept": None,
    }
    # Tuned by hand on receiver a, on the stand-in rtl_sdr; the station is made as tuning
    # makes one, for the kinds of radio its caller may be given, which say what a loan it
    # keeps may say.
    hand = {"mhz": HAM, "mode": "nfm"}
    status, tuned = node.call("POST", "/api/v1/radio/hand/a", hand)
    assert status == 200 and tuned["privacy"] == "amateur", tuned
    asked: list[Any] = []

    def tune(raw: dict[str, Any], *, kinds: Any = None, gain_db: Any = None) -> dict[str, Any]:
        asked.append(kinds)
        return dict(made)

    monkeypatch.setattr(node.app.radio, "tune", tune)

    status, out, _ = call(node, "POST", "/radio/hand/a/station", some, body={"name": "Talk"})
    assert status == 200 and out["id"] == "talk"
    assert out["receiver"] == {"id": "a", "moved": True}
    out = call(node, "POST", "/radio/hand/a/station", every, body={"name": "Talk"})[1]
    assert out["receiver"]["center_mhz"] == PRIVATE
    assert "private" not in asked[0] and "amateur" in asked[0] and asked[1] is None


def test_where_a_cover_goes_back_to_is_told_by_its_own_kind_of_radio(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, some, every = amateur_leaves(node)
    rows = [
        # Covering on amateur radio, back to private radio afterwards.
        {"id": "a", "center_mhz": HAM, "covering": {"for": "b", "back_to_mhz": PRIVATE}},
        # Covering on private radio, back to amateur radio afterwards.
        {"id": "b", "center_mhz": PRIVATE, "covering": {"for": "a", "back_to_mhz": HAM}},
    ]
    monkeypatch.setattr(admin, "receivers_view", lambda app, scan=False: {"devices": rows})

    def seen(who: str) -> dict[str, dict[str, Any]]:
        return {d["id"]: d for d in call(node, "GET", "/receivers", who)[1]["devices"]}

    a, b = seen(some)["a"], seen(some)["b"]
    assert a["center_mhz"] == HAM and a["covering"] == {"for": "b"}
    assert "center_mhz" not in b and b["covering"] == {"for": "a", "back_to_mhz": HAM}
    assert seen(every)["a"]["covering"]["back_to_mhz"] == PRIVATE


def test_setting_a_receiver_aside_answers_its_receivers_row(node: Running) -> None:
    adm = token(node, "admin")
    status, out, _ = call(node, "POST", "/receivers/c/set-aside", adm, body={"on": True})
    assert status == 200, out
    row = call(node, "GET", "/receivers/c", adm)[1]
    assert set(out["receiver"]) == set(row) and out["receiver"]["id"] == "c"
    assert out["receiver"]["state"] == row["state"] == "set_aside"
    status, out, _ = call(node, "POST", "/receivers/c/set-aside", adm, body={"on": False})
    assert status == 200 and set(out["receiver"]) == set(call(node, "GET", "/receivers/c", adm)[1])
    assert out["receiver"]["state"] is None


def test_naming_a_frequency_the_scans_didn_t_find_is_a_refusal_the_route_lists(
    node: Running,
) -> None:
    from wavescribe.web.v1 import ROUTES

    adm = token(node, "admin", all_kept=True)  # given amateur radio, as 145.5 MHz is
    status, out, _ = call(node, "POST", "/radio/heard/145500000", adm, body={"name": "Club"})
    assert (status, out["code"]) == (404, "not_found")
    [r] = [r for r in ROUTES if (r.method, r.path) == ("POST", "/radio/heard/{freq}")]
    assert "not_found" in r.refusals
