# SPDX-License-Identifier: Apache-2.0
"""One receiver, as many people have it, on the stand-in rtl_sdr: where its dongle is now is
the truth. Adding always saves (a station no receiver hears waits, kept, and starts once one is
there); adding or starting a station on a receiver lent elsewhere keeps the loan as its place, or
ends it; a lent receiver writes the kept stations its window holds there; it can't be retuned
from the receivers page while lent; and a start never says ok while nothing runs."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_api_v1 import call, token
from tests.test_app import Running, wait_for
from tests.test_radio_keeper import heard, radio_app, sky, stations, view  # noqa: F401
from wavescribe.radio import ear as ears
from wavescribe.radio.keeper import claiming
from wavescribe.sources import sdr

pytestmark = pytest.mark.usefixtures("sky")  # the stand-in rtl_sdr, from test_radio_keeper

MOVE, LOAN = "/api/manage/receivers/a/move", "/api/manage/receivers/a/loan"
TUNE, ADD = "/api/manage/radio/tune", "/api/manage/stations"
FAR = "Waits for a receiver at 104 MHz: none is tuned there now. Move Receiver A there."


def centre() -> int | None:
    dev = sdr.find_device("SIM00001")
    return dev.config.center_hz if dev is not None else None


def saved(r: Running) -> int:
    return r.app.config.devices[0].center_hz


def loan(r: Running) -> dict | None:
    return r.app.radio.receivers()[0]["loan"]


def look(r: Running, mhz: float, status: int = 200, **body: object) -> dict:
    got_status, got = r.call("POST", MOVE, {"center_mhz": mhz, "look": True, **body})
    assert got_status == status, got
    return got


def lend(r: Running, how: str) -> None:
    """Receiver A, which writes Valley at 92 MHz, lent to 98 MHz: looked at there, or lent to
    Hear it on 98.3 MHz (centred 300 kHz below it). Valley is paused."""
    wait_for(lambda: r.app.running() == {"valley"}, 20)
    if how == "look":
        look(r, 98.0, take=True)
    else:
        status, got = r.call("POST", "/api/manage/ear", {"mhz": 98.3, "take": True})
        assert status == 200 and got["ear"]["loan"]["center_mhz"] == 98.0, got
    assert loan(r)["center_mhz"] == 98.0 and loan(r)["for"] == how
    assert centre() == 98_000_000 and saved(r) == 92_000_000
    wait_for(lambda: "valley" not in r.app.running())


# -- adding always saves ------------------------------------------------------------------------


def test_adding_what_no_receiver_hears_saves_it_and_it_starts_once_one_is_there(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"}, 20)
        far = {"name": "Far", "fm_mhz": [104.0], "device": "any", "language": "de-DE"}
        status, page = r.call("POST", ADD, {**far, "start": True})  # the page's add
        assert status == 200, page
        assert page["receiver"] is None and page["waiting_why"] == FAR and not page["running"]
        assert page["id"] in r.app.keeper.on and saved(r) == 92_000_000  # nothing moved
        control = token(r, "control")
        status, v1, _ = call(r, "POST", "/stations", control,
                             {**far, "name": "Far too", "start": True})  # fmt: skip
        assert status == 200 and v1["receiver"] is None and v1["waiting_why"] == FAR, v1
        status, tuned, _ = call(r, "POST", "/radio/tune", control,
                                {"device": "any", "mhz": 104.0, "name": "Far three"})  # fmt: skip
        assert status == 200 and tuned["receiver"] is None, tuned
        assert tuned["waiting_why"] == FAR and tuned["loan_kept"] is None
        # Stopped, it stays saved and asks nothing more.
        assert r.call("POST", f"{ADD}/{v1['id']}/stop")[0] == 200
        # The receiver goes there: the waiting ones are written, by themselves.
        assert r.call("POST", MOVE, {"center_mhz": 103.8})[0] == 200
        wait_for(lambda: {page["id"], tuned["id"]} <= r.app.running(), 20)
        assert view(r, page["id"])["written_by"] == "a" and view(r, page["id"])["waiting"] is None
        assert v1["id"] not in r.app.running()
    finally:
        r.close()


# -- a lent receiver and the person's act -------------------------------------------------------


@pytest.mark.parametrize("how", ["look", "ear"])
@pytest.mark.parametrize("device", ["a", "any"])
def test_adding_where_a_lent_receiver_hears_keeps_the_loan_as_its_place(
    tmp_path: Path, how: str, device: str
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lend(r, how)
        status, added = r.call("POST", TUNE, {"device": device, "mhz": 98.3, "name": "Bend"})
        assert status == 200, added
        assert added["receiver"] == {"id": "a", "center_mhz": 98.0, "moved": True}
        kept = added["loan_kept"]
        assert kept["words"] == ("Receiver A stays at 98 MHz. Valley stops until a receiver "
                                 "hears it again.")  # fmt: skip
        assert kept["stopped"] == ["Valley"] and kept["moved"]["undo"] == {"center_mhz": 92.0}
        assert kept["moved"]["stopped"] == [{"id": "valley", "name": "Valley"}]
        assert saved(r) == 98_000_000 and loan(r) is None and r.app.keeper.held_by("a") is None
        wait_for(lambda: heard(r, added["id"]) == "RIVER", 20)
        assert "valley" in r.app.keeper.on and "valley" not in r.app.running()
        # Undo from the line (as the page sends it): the receiver goes back, Valley is written.
        status, back = r.call("POST", MOVE, {**kept["moved"]["undo"], "force": True})
        assert status == 200, back
        wait_for(lambda: "valley" in r.app.running(), 20)
    finally:
        r.close()


def test_adding_on_a_lent_receiver_whose_window_doesnt_hear_it_ends_the_loan(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lend(r, "look")
        status, added = r.call("POST", TUNE, {"device": "a", "mhz": 92.9, "name": "Hill too"})
        assert status == 200, added
        assert added["loan_kept"] is None and loan(r) is None
        assert added["receiver"] == {"id": "a", "center_mhz": 92.0, "moved": False}
        wait_for(lambda: {"valley", added["id"]} <= r.app.running(), 20)
        assert saved(r) == 92_000_000 and centre() == 92_000_000
    finally:
        r.close()


# -- writing under a loan -----------------------------------------------------------------------


def test_a_lent_receiver_writes_what_its_window_holds_and_pauses_only_the_rest(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "river"])
    try:
        wait_for(lambda: r.app.running() == {"valley"}, 20)
        assert view(r, "river")["waiting_why"] == (
            "Waits for a receiver at 98.3 MHz: none is tuned there now. Move Receiver A there."
        )
        look(r, 98.0, take=True)
        # River, kept, is written where the loan has the receiver; Valley waits for it.
        wait_for(lambda: r.app.running() == {"river"}, 20)
        wait_for(lambda: heard(r, "river") == "RIVER", 20)
        assert view(r, "river")["written_by"] == "a" and saved(r) == 92_000_000
        assert loan(r)["paused"] == ["Valley"]
        assert view(r, "valley")["waiting_why"] == (
            "Waits for a receiver at 92.4 MHz: none is tuned there now. Move Receiver A there."
        )
        # Looked at further: River was the loan's own, so nothing is asked, and it waits now.
        look(r, 145.0)
        wait_for(lambda: r.app.running() == set(), 20)
        assert loan(r)["paused"] == ["Valley"] and centre() == 145_000_000
        # Sent back: written from its saved place again.
        assert r.call("DELETE", LOAN)[0] == 200
        wait_for(lambda: r.app.running() == {"valley"}, 20)
        assert centre() == 92_000_000 and "river" in r.app.keeper.on
    finally:
        r.close()


def test_a_lent_receivers_place_cant_be_changed_on_the_receivers_page(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lend(r, "look")
        status, err = r.call("POST", "/api/manage/receivers/a", {"center_mhz": 100.0})
        assert (status, err["code"], err["holder"]) == (409, "held", ears.LOOK_BY), err
        assert err["error"] == ("Receiver A is used by a look there just now: move it once that "
                                "is over or stopped.")  # fmt: skip
        assert saved(r) == 92_000_000 and loan(r) is not None
    finally:
        r.close()


# -- starting on a held receiver ----------------------------------------------------------------


def test_starting_what_a_lent_receivers_saved_place_hears_ends_the_loan(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lend(r, "look")
        assert r.call("POST", f"{ADD}/hill/start") == (200, {"ok": True})
        wait_for(lambda: r.app.running() == {"valley", "hill"}, 20)
        assert loan(r) is None and centre() == 92_000_000
    finally:
        r.close()


def test_starting_what_a_lent_receivers_window_hears_keeps_the_loan_as_its_place(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        lend(r, "look")
        status, got = r.call("POST", f"{ADD}/river/start")
        assert status == 200 and got["ok"] is True, got
        assert got["loan_kept"]["words"].startswith("Receiver A stays at 98 MHz.")
        assert saved(r) == 98_000_000 and loan(r) is None
        wait_for(lambda: r.app.running() == {"river"}, 20)
    finally:
        r.close()


def test_starting_on_a_receiver_a_scan_has_says_why_and_changes_nothing(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), ["valley"])
    try:
        wait_for(lambda: r.app.running() == {"valley"}, 20)
        with claiming(r.app, "a", "a scan"):
            status, err = r.call("POST", f"{ADD}/hill/start")
            assert (status, err["code"], err["holder"]) == (409, "held", "a scan"), err
            assert err["error"] == "Receiver A is used by a scan."
            assert "hill" not in r.app.keeper.on
        r.app.keeper.reconcile()  # as what claimed it does as it ends
        wait_for(lambda: r.app.running() == {"valley"}, 20)
    finally:
        r.close()
