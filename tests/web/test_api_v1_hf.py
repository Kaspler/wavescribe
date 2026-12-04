# SPDX-License-Identifier: Apache-2.0
"""Medium wave and shortwave are the receiver's to reach: an RTL-SDR Blog V4 says so when
librtlsdr opens it (its upconverter, below 28.8 MHz), and is tuned there by hand; a receiver
without one is refused with what reaches lower. The receiver is the stand-in (``fake_rtl``):
nothing real is opened, nothing plays."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running
from tests.support.live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import bandplan
from wavescribe.sources import sdr

PMR = 446.00625
SW = 6.07  # a 49 m broadcast frequency


def opened(node: Running, every: str) -> None:  # noqa: F811 (the fixture)
    """Tuned once where it is: librtlsdr names its tuner as it opens the dongle."""
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    assert call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})[0] == 200
    wait_for(lambda: sdr.tuner_found("SN0042")[0])


def test_a_v4_says_so_as_it_opens_and_is_tuned_by_hand_to_shortwave(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)
    assert sdr.tuner_for("SN0042") == bandplan.V4  # "RTL-SDR Blog V4 Detected"
    assert bandplan.V4.ranges == ((500_000, 1_766_000_000),)
    assert bandplan.V4.paths == ((500_000, 28_800_000), (28_800_000, 1_766_000_000))
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": SW, "mode": "am"})
    assert status == 200, st
    assert st["mhz"] == SW and st["mode"] == "am"
    # Tuned there, the band says so: a receiver here reaches it, this one.
    band = st["band"]
    assert (band["id"], band["tunable"], band["tunable_by"], band["reach_note"]) == (
        "sw-49m",
        True,
        ["x"],
        None,
    )
    bands = {b["id"]: b for b in call(node, "GET", "/radio", every)[1]["bands"]}
    assert bands["mw"]["tunable"] and bands["sw-49m"]["tunable_by"] == ["x"]
    call(node, "DELETE", "/radio/hand/x", every)
    # A scan of a shortwave band is within its reach.
    status, out, _ = call(
        node, "POST", "/radio/scan", every, body={"device": "x", "band": "sw-49m"}
    )
    assert status == 200 and (out["scan"]["start_mhz"], out["scan"]["stop_mhz"]) == (5.9, 6.2)
    call(node, "DELETE", "/radio/scan", every)
    # Long wave isn't reached, by any receiver.
    status, err, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": 0.2, "mode": "am"})
    assert (status, err["code"]) == (409, "not_reached"), err
    assert err["error"] == (
        "Receiver X's R828D tuner tunes 0.5 to 1766 MHz, no lower: long wave isn't received."
    )
    call(node, "DELETE", "/radio/hand/x", every)


def test_a_receiver_without_an_upconverter_is_refused_with_what_reaches_lower(
    node: Running,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    every = token(node, "control", all_kept=True)
    lower = (
        "Receiver X tunes 24 to 1766 MHz, no lower: below 24 MHz needs a receiver that reaches "
        "shortwave, such as an RTL-SDR Blog V4"
    )
    status, err, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": SW, "mode": "am"})
    assert (status, err["code"]) == (409, "not_reached"), err
    assert err["error"] == (
        f"{lower} (this one hasn't said which tuner it has yet: a check of its setup reads it)."
    )
    monkeypatch.setenv("FAKE_RTL_PLAIN", "SN0042")  # an R828D that says nothing more
    opened(node, every)
    assert sdr.tuner_for("SN0042") is bandplan.TUNERS["R828D"]
    status, err, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": SW, "mode": "am"})
    assert (status, err["code"], err["error"]) == (409, "not_reached", f"{lower}."), err
    # No receiver here reaches shortwave: each band says what would.
    bands = {b["id"]: b for b in call(node, "GET", "/radio", every)[1]["bands"]}
    assert (bands["sw-49m"]["tunable"], bands["sw-49m"]["tunable_by"]) == (False, [])
    assert bands["sw-49m"]["reach_note"] == (
        "Shortwave broadcast, 49 m needs a receiver that reaches shortwave, such as an RTL-SDR "
        "Blog V4, and none here does."
    )
    assert bands["fm"]["tunable_by"] == ["x"] and bands["fm"]["reach_note"] is None
    assert bands["mw"]["reach_note"].startswith(
        "Medium wave (AM broadcast) needs a receiver that reaches medium wave and shortwave"
    )
    # Medium wave says, before any scan, that scans offer nothing found there yet.
    assert bands["mw"]["finds_note"] == bandplan.MW_NOTE
    assert bands["sw-49m"]["finds_note"] is None and bands["fm"]["finds_note"] is None
    call(node, "DELETE", "/radio/hand/x", every)
    # A scan of a shortwave band is refused by this one, in its own numbers.
    body = {"device": "x", "band": "sw-49m"}
    status, err, _ = call(node, "POST", "/radio/scan", every, body=body)
    assert (status, err["code"]) == (409, "not_reached") and err["error"] == (
        "What to scan: 5.9 to 6.2 MHz is outside what this receiver tunes (24 to 1766 MHz); "
        "below 24 MHz needs a receiver that reaches shortwave, such as an RTL-SDR Blog V4."
    ), err


def tuner_reaches(node: Running, every: str) -> list[dict]:  # noqa: F811 (the fixture)
    """``tuner_reach`` of receiver x as each view gives it: the receivers, one receiver, the
    radio view's receivers and the antennas' view of it."""
    rx = call(node, "GET", "/receivers", every)[1]["devices"]
    one = call(node, "GET", "/receivers/x", every)[1]
    radio = call(node, "GET", "/radio", every)[1]["receivers"]
    antennas = call(node, "GET", "/radio/antennas", every)[1]["receivers"]
    return [
        next(r for r in rx if r["id"] == "x")["tuner_reach"],
        one["tuner_reach"],
        next(r for r in radio if r["id"] == "x")["tuner_reach"],
        antennas["x"]["tuner_reach"],
    ]


def test_each_view_of_a_receiver_gives_its_tuner_reach_with_the_paths_a_window_lies_on(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    unknown = {"tuner": None, "known": False, "hf": False, "paths_mhz": [[24.0, 1766.0]]}
    assert tuner_reaches(node, every) == [unknown] * 4
    opened(node, every)
    v4 = {"tuner": "R828D", "known": True, "hf": True, "paths_mhz": [[0.5, 28.8], [28.8, 1766.0]]}
    assert tuner_reaches(node, every) == [v4] * 4
    # What it reaches stays merged: the switch at 28.8 MHz shows only in paths_mhz.
    antennas = call(node, "GET", "/radio/antennas", every)[1]["receivers"]
    assert antennas["x"]["tunes_mhz"] == [[0.5, 1766.0]]
    call(node, "DELETE", "/radio/hand/x", every)


def test_a_tuner_not_listed_reads_as_not_known_in_every_view(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    sdr.note_tuner("SN0042", "Found FCI 2580 tuner")  # as librtlsdr names one it can open
    unknown = {"tuner": None, "known": False, "hf": False, "paths_mhz": [[24.0, 1766.0]]}
    assert tuner_reaches(node, every) == [unknown] * 4
    antennas = call(node, "GET", "/radio/antennas", every)[1]["receivers"]
    assert (antennas["x"]["tuner"], antennas["x"]["tuner_checked"]) == (None, False)


def test_10_m_is_heard_one_side_of_the_switch_at_a_time_and_no_move_crosses_it(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)
    # By hand just above the switch: the window is centred above it too, not below.
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": 28.9, "mode": "am"})
    assert status == 200 and st["center_mhz"] >= 28.8, st
    # A scan of 10 m from there takes the channels on its own side; the rest are skipped.
    freqs = [28.5, 28.7, 28.9, 29.1]
    body = {"freqs_mhz": freqs, "mode": "am"}
    status, out, _ = call(node, "POST", "/radio/hand/x/scan", every, body=body)
    assert status == 200, out
    assert out["scan"]["freqs_mhz"] == [28.9, 29.1], out["scan"]
    call(node, "DELETE", "/radio/hand/x", every)
    # A centre whose window takes in both sides is refused; one wholly on a side isn't.
    admin = token(node, "admin")
    status, err, _ = call(node, "POST", "/receivers/x/move", admin, body={"center_mhz": 28.5})
    assert (status, err["code"]) == (409, "path_switch"), err
    assert err["error"] == (
        "Receiver X at 28.5 MHz would take in both sides of 28.8 MHz, where it switches between "
        "shortwave and the bands above, and hears only one: centre it below 27.6 MHz, or at 30 "
        "MHz or above."
    )
    status, out, _ = call(node, "POST", "/receivers/x/move", admin, body={"center_mhz": 30})
    assert status == 200, out
    # A change of its centre is held to the same.
    body = {"center_mhz": 28.5}
    status, err, _ = call(node, "POST", "/receivers/x", admin, body=body)
    assert (status, err["code"]) == (409, "path_switch"), err
    # A wider window is checked at the width asked for, alone or with a centre: from 30 MHz,
    # 2.88 MHz wide reaches down to 28.56, across the switch.
    status, err, _ = call(node, "POST", "/receivers/x", admin, body={"sample_rate": 2_880_000})
    assert (status, err["code"]) == (409, "path_switch"), err
    body = {"center_mhz": 30.1, "sample_rate": 2_880_000}
    status, err, _ = call(node, "POST", "/receivers/x", admin, body=body)
    assert (status, err["code"]) == (409, "path_switch"), err
    status, out, _ = call(node, "POST", "/receivers/x", admin, body={"center_mhz": 6.1})
    assert status == 200 and out["center_mhz"] == 6.1, out


def test_a_receiver_without_an_upconverter_keeps_its_centre_out_of_shortwave(
    node: Running,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    every = token(node, "control", all_kept=True)
    monkeypatch.setenv("FAKE_RTL_PLAIN", "SN0042")
    opened(node, every)
    call(node, "DELETE", "/radio/hand/x", every)
    admin = token(node, "admin")
    status, err, _ = call(node, "POST", "/receivers/x", admin, body={"center_mhz": 6})
    assert (status, err["code"]) == (409, "not_reached"), err
    assert err["error"].startswith("Receiver X tunes 24 to 1766 MHz, no lower")


def test_a_number_no_receiver_reaches_in_mhz_is_told_as_the_unit_it_looks_like(
    node: Running,  # noqa: F811 (the fixture)
    tmp_path: Path,
) -> None:
    every = token(node, "control", all_kept=True)
    status, err, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": 6070, "mode": "am"})
    assert (status, err["code"]) == (409, "bad_frequency"), err
    assert err["error"] == "6070 looks like kHz; frequencies are in MHz: 6.07."
    # Within what some receiver reaches, a number is MHz, as given.
    status, err, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": 1440, "mode": "am"})
    assert err["code"] == "acknowledge" and err["error"].startswith("1440 MHz is"), err


def test_an_amateur_hf_station_is_saved_with_the_note_and_never_swept(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    from wavescribe.radio import scope

    control = token(node, "control", all_kept=True)
    opened(node, control)  # a V4: a station on any receiver at 14.2 MHz needs one that reaches it
    body = {"device": "any", "mhz": 14.2, "mode": "am", "language": "en"}
    status, made, _ = call(node, "POST", "/radio/tune", control, body=body)
    assert status == 200, made
    note = bandplan.SSB_NOTE
    assert (made["band"], made["privacy"], made["note"]) == ("20m", "amateur", note)
    listed = {s["id"]: s for s in call(node, "GET", "/stations", control)[1]["stations"]}
    assert listed[made["id"]]["note"] == note and listed["a"]["note"] is None
    # A look around never sweeps it: its voice isn't demodulated.
    assert "20m" not in [b.id for b in scope.scope(["amateur"], "cept").bands]
    # Heard by hand, or through the ear, it says so too.
    every = token(node, "control", all_kept=True)
    opened(node, every)
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": 14.2, "mode": "am"})
    assert status == 200 and st["note"] == note, st
    call(node, "DELETE", "/radio/hand/x", every)
    status, ear, _ = call(node, "POST", "/radio/ear", every, body={"mhz": 14.2, "mode": "am"})
    assert status == 200 and ear["ear"]["note"] == note, ear
    assert call(node, "GET", "/radio/ear", every)[1]["ear"]["note"] == note
    call(node, "DELETE", "/radio/ear", every)


def test_a_station_kept_from_hand_runs_at_the_gain_it_was_heard_at(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)  # a V4, at the receiver's own 30 dB
    body = {"mhz": SW, "mode": "am", "gain_db": 19.7}
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body=body)
    assert status == 200 and st["gain_db"] == 19.7, st
    add = {"does": "listen", "language": "en", "retune": True}
    status, made, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert status == 200 and made["receiver"]["moved"], made
    # The receiver the station is written on opens its capture at the gain it was heard at:
    # its gain below 30 MHz, given there; its own stays for the bands above.
    rx = call(node, "GET", "/receivers/x", every)[1]
    assert (rx["gain_db"], rx["hf_gain_db"], rx["gain_in_use_db"]) == (30, 19.7, 19.7), rx
    assert rx["gain_capped"] is None
    kept = next(s for s in node.app.config.stations if s.id == made["id"])
    assert kept.sdr is not None and kept.sdr.device.hf_gain_db == 19.7
    assert made["receiver"]["gain_db"] == 19.7
    assert made["receiver"]["gain_words"] == (
        "Receiver X now runs at 19.7 dB, the gain this was heard at."
    )


def test_a_gain_heard_by_hand_is_asked_for_where_other_stations_run(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)
    body = {"device": "x", "mhz": SW, "mode": "am", "language": "en", "retune": True}
    status, first, _ = call(node, "POST", "/radio/tune", every, body=body)
    assert status == 200 and "gain_db" not in first["receiver"], first
    body = {"mhz": 6.1, "mode": "am", "gain_db": 19.7}
    assert call(node, "POST", "/radio/hand/x", every, body=body)[0] == 200
    add = {"does": "listen", "language": "en"}
    status, ask, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert (status, ask["code"], ask["gain_db"]) == (409, "retune", 19.7), ask
    assert [s["id"] for s in ask["gain_stations"]] == [first["id"]]
    assert ask["error"] == (
        "This was heard at 19.7 dB, and Receiver X runs at 8.7 dB. Adding it sets Receiver X to "
        "19.7 dB, and 6.07 MHz runs at that gain too."
    )
    rx = call(node, "GET", "/receivers/x", every)[1]
    assert (rx["gain_db"], rx["hf_gain_db"]) == (30, None)  # nothing saved changed
    status, made, _ = call(
        node, "POST", "/radio/hand/x/station", every, body=add | {"retune": True}
    )
    assert status == 200 and made["receiver"]["gain_db"] == 19.7, made
    assert made["receiver"]["gain_words"] == (
        "Receiver X now runs at 19.7 dB, the gain this was heard at, and 6.07 MHz runs at it too."
    )


def test_long_wave_is_refused_with_one_code_whether_tuned_or_added(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    control = token(node, "control", all_kept=True)
    body = {"device": "any", "mhz": 0.2, "mode": "am", "language": "en"}
    status, err, _ = call(node, "POST", "/radio/tune", control, body=body)
    assert (status, err["code"]) == (409, "not_reached"), err
    # Below every band plan: private radio, confirmed here so that the reach is what speaks.
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    body = {"name": "Far", "device": "x", "mhz": [0.2], "mode": "am", "language": "en"}
    status, err, _ = call(node, "POST", "/stations", control, body=body)
    assert (status, err["code"]) == (409, "not_reached"), err


def test_a_move_that_also_changes_the_gain_says_both_in_one_question(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)
    body = {"device": "x", "mhz": SW, "mode": "am", "language": "en", "retune": True}
    status, first, _ = call(node, "POST", "/radio/tune", every, body=body)
    assert status == 200, first
    body = {"mhz": 9.6, "mode": "am", "gain_db": 14.4, "pause": True}
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body=body)
    assert status == 200, st
    add = {"does": "listen", "language": "en"}
    status, ask, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert (status, ask["code"], ask["gain_db"]) == (409, "retune", 14.4), ask
    # A move's question: its unfit stations, the gain in a sentence, and no gain_stations.
    assert [s["id"] for s in ask["unfit"]] == [first["id"]] and "gain_stations" not in ask
    assert ask["error"].endswith(
        "Receiver X also takes 14.4 dB, the gain this was heard at, for every station it runs."
    )


def test_cept_hears_41_m_broadcast_where_the_americas_have_40_m(
    node: Running,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No region chosen: the one the time zone gives, CEPT here. Another region's amateur band
    # doesn't replace its broadcast band, though it stays amateur there.
    node.app.settings.update(lambda d: d["radio"].pop("region"))
    monkeypatch.setattr(bandplan, "default_region", lambda: "cept")
    assert node.app.radio.region()[0] == bandplan.AUTO
    assert bandplan.lookup(7_250_000, "2").id == "40m-americas"
    every = token(node, "control", all_kept=True)
    opened(node, every)
    for mhz, band, privacy, note in (
        (7.25, "sw-41m", "broadcast", None),  # inside both bands, clear of their edges
        (7.3, "sw-41m", "broadcast", None),
        (7.15, "40m", "amateur", bandplan.SSB_NOTE),
    ):
        body = {"mhz": mhz, "mode": "am"}
        status, st, _ = call(node, "POST", "/radio/hand/x", every, body=body)
        assert status == 200 and (st["band"]["id"], st["note"]) == (band, note), st
        add = {"does": "listen", "language": "en", "retune": True, "name": f"At {mhz}"}
        status, made, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
        assert status == 200, made
        assert (made["band"], made["privacy"], made["note"]) == (band, privacy, note), made


def test_below_30_mhz_the_language_is_asked_and_auto_is_warned(
    node: Running,  # noqa: F811 (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)  # a V4: a station on any receiver at 6.035 MHz needs one that reaches it
    body = {"device": "any", "mhz": 6.035, "mode": "am"}  # made up
    # With no language for the home, it is asked, as anywhere.
    monkeypatch.delitem(node.app.base.defaults, "language")
    status, err, _ = call(node, "POST", "/radio/tune", every, body=body)
    assert (status, err["code"]) == (409, "language"), err
    added = {"name": "Far", "device": "x", "mhz": [6.035], "mode": "am"}
    status, err, _ = call(node, "POST", "/stations", every, body=added)
    assert (status, err["code"]) == (409, "language"), err
    bands = {b["id"]: b for b in call(node, "GET", "/radio", every)[1]["bands"]}
    note = "With the language left to be detected, noise can come out as words that weren't said."
    assert bands["sw-49m"]["auto_note"] == note and bands["mw"]["auto_note"] == note
    assert bands["fm"]["auto_note"] is None
    # An explicit auto stands.
    status, made, _ = call(node, "POST", "/radio/tune", every, body=body | {"language": "auto"})
    assert status == 200 and made["language"] == "auto", made


def test_below_30_mhz_a_30_db_receiver_starts_at_the_bands_gain(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)  # a V4, at the receiver's own 30 dB
    capped = "Lower than this receiver's gain, which overloads it on this band."
    band = bandplan.region_band("sw-49m", "cept")
    assert band is not None and band.gain_db is not None and band.gain_db < 30

    def now() -> tuple[float, str | None]:
        rx = call(node, "GET", "/receivers/x", every)[1]
        return rx["gain_in_use_db"], rx["gain_capped"]

    # By hand: the band's gain, unless one is given; back above 30 MHz, its own again.
    body = {"mhz": SW, "mode": "am"}
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body=body)
    assert status == 200 and st["gain_db"] == band.gain_db, st
    assert now() == (band.gain_db, capped)
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body=body | {"gain_db": 20})
    assert status == 200 and st["gain_db"] == 20 and now() == (20, None), st
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": PMR})
    assert status == 200 and st["gain_db"] == 30 and now() == (30, None), st
    call(node, "DELETE", "/radio/hand/x", every)
    # A scan of a shortwave band, unless a gain is given.
    scan = {"device": "x", "band": "sw-49m"}
    status, out, _ = call(node, "POST", "/radio/scan", every, body=scan)
    assert status == 200 and out["scan"]["gain_db"] == band.gain_db, out
    call(node, "DELETE", "/radio/scan", every)
    wait_for(lambda: node.app.keeper.held_by("x") is None)
    status, out, _ = call(node, "POST", "/radio/scan", every, body=scan | {"gain_db": 20})
    assert status == 200 and out["scan"]["gain_db"] == 20, out
    call(node, "DELETE", "/radio/scan", every)
    wait_for(lambda: node.app.keeper.held_by("x") is None)
    # Moved there, and back.
    move = {"center_mhz": 6.0, "retune": True}
    status, out, _ = call(node, "POST", "/receivers/x/move", every, body=move)
    assert status == 200 and now() == (band.gain_db, capped), out
    move = {"center_mhz": 445.85, "retune": True}
    status, out, _ = call(node, "POST", "/receivers/x/move", every, body=move)
    assert status == 200 and now() == (30, None), out


def test_pause_and_resume_keep_a_shortwave_tune_at_the_gain_it_ran_at(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)  # a V4, at the receiver's own 30 dB
    band = bandplan.region_band("sw-49m", "cept")
    assert band is not None and band.gain_db is not None and band.gain_db < 30

    def now() -> float:
        return call(node, "GET", "/receivers/x", every)[1]["gain_in_use_db"]

    def around_a_pause() -> None:
        assert call(node, "POST", "/pause", every)[0] == 200
        assert call(node, "POST", "/resume", every)[0] == 200
        wait_for(lambda: call(node, "GET", "/radio/hand/x", every)[1].get("mhz") == SW)

    body = {"mhz": SW, "mode": "am"}
    assert call(node, "POST", "/radio/hand/x", every, body=body)[0] == 200
    around_a_pause()
    assert now() == band.gain_db  # none given there: the band's again, not its own 30
    assert call(node, "POST", "/radio/hand/x", every, body=body | {"gain_db": 20})[0] == 200
    around_a_pause()
    assert now() == 20  # a gain given there is honoured


def test_a_station_kept_below_30_mhz_with_no_gain_given_runs_at_the_bands(
    node: Running,  # noqa: F811 (the fixture)
) -> None:
    every = token(node, "control", all_kept=True)
    opened(node, every)  # a V4, at the receiver's own 30 dB
    band = bandplan.region_band("sw-49m", "cept")
    assert band is not None and band.gain_db is not None and band.gain_db < 30
    status, st, _ = call(node, "POST", "/radio/hand/x", every, body={"mhz": SW, "mode": "am"})
    assert status == 200 and st["gain_db"] == band.gain_db, st
    add = {"does": "listen", "language": "en", "retune": True}
    status, made, _ = call(node, "POST", "/radio/hand/x/station", every, body=add)
    assert status == 200, made
    rx = call(node, "GET", "/receivers/x", every)[1]
    assert (rx["gain_db"], rx["hf_gain_db"], rx["gain_in_use_db"]) == (30, None, band.gain_db)
    kept = next(s for s in node.app.config.stations if s.id == made["id"])
    assert kept.sdr is not None and kept.sdr.device.hf_gain_db is None


def test_a_station_on_any_receiver_needs_one_that_reaches_it(
    node: Running,  # noqa: F811
) -> None:
    """``device: "any"`` at 7.2 MHz, with no receiver here known to reach it, is refused as
    before shortwave, not kept waiting for a receiver none of them is."""
    control = token(node, "control", all_kept=True)
    body = {"device": "any", "mhz": 7.2, "mode": "am", "language": "en"}
    status, err, _ = call(node, "POST", "/radio/tune", control, body=body)
    assert (status, err["code"]) == (409, "not_reached") and "no lower" in err["error"], err
    opened(node, control)  # a V4: it reaches 7.2 MHz
    status, made, _ = call(node, "POST", "/radio/tune", control, body=body)
    assert status == 200, made
