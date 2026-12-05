# SPDX-License-Identifier: Apache-2.0
"""Where listening by hand starts with the squelch open, as an ordinary radio plays hiss
between stations (the band plan's ``hear_squelch``): broadcast medium wave and shortwave, where
a weak station is under the hiss; bands whose voice is single sideband, which has no carrier to
open the AM squelch; and digital bands, which sound like noise, as said beside Hear it. Burst
talk on channels (airband, marine, CB, walkie-talkies, amateur FM) starts automatic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support.air import WHERE, air, loud  # noqa: F401 (air: a fixture)
from tests.support.ear import listen, now, play, sound
from tests.support.radio import B, radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio import bandplan, words


def test_each_band_starts_its_squelch_as_its_kind_of_listening_asks() -> None:
    every = {b.id: b for b in bandplan.bands()}
    opened = {i for i, b in every.items() if b.hear_squelch == "open"}
    assert {"mw", "mw-americas", "sw-49m", "sw-11m", "20m", "marine-hf-8", "air-hf-5"} <= opened
    assert {"dab", "dvbt", "digital-emergency"} <= opened
    burst_talk = {"airband", "airband-25", "marine", "cb", "pmr446", "frs", "2m", "70cm"}
    assert not opened & (burst_talk | {"fm", "fm-americas", "fm-japan"})
    for i, b in every.items():  # the rule, band by band
        broadcast_am = b.privacy == "broadcast" and b.mode == "am" and b.start_hz < 30e6
        hissy = broadcast_am or b.voice == "ssb" or b.privacy == "digital"
        assert (i in opened) == hissy, i


@pytest.mark.usefixtures("air")
def test_the_ear_starts_with_its_bands_squelch_and_the_persons_choice_wins(
    tmp_path: Path,
) -> None:
    r = radio_app(tmp_path, stations(devices=(B,)), [])
    try:
        # A digital block: open, so its noise plays, as said beside Hear it.
        got = play(r, mhz=WHERE["digital"])
        assert got["squelch_db"] == bandplan.HEAR_OPEN_DB
        assert loud(sound(listen(r), 1.0)) > 0.01  # noise, never silence
        # Nothing on the air, the squelch open: the receiver's own hiss, turned down, not muted.
        play(r, mhz=145.9, squelch_db=bandplan.HEAR_OPEN_DB)
        assert loud(sound(listen(r), 1.0)) > 0.001
        # Walkie-talkies: burst talk, automatic.
        r.call("POST", "/api/v1/radio/confirmations/private/listen", {})
        assert play(r, mhz=WHERE["private"])["squelch_db"] is None
        # The person's choice wins: automatic chosen on an open band, a level anywhere.
        assert play(r, mhz=WHERE["digital"], squelch_db=None)["squelch_db"] is None
        assert play(r, mhz=WHERE["private"], squelch_db=-40)["squelch_db"] == -40
    finally:
        r.close()


@pytest.mark.usefixtures("air")
def test_a_closed_squelch_is_said_and_one_press_opens_it(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(B,)), [])
    try:
        quiet = 145.9  # nothing on the air there: the automatic squelch stays closed
        got = play(r, mhz=quiet)
        assert got["squelch_db"] is None and got["squelch_lowest_db"] == bandplan.HEAR_OPEN_DB
        wait_for(lambda: now(r)["squelch_open"] is False)
        assert now(r)["squelch_words"] == words.SQUELCH_CLOSED
        # Open the squelch: the same frequency at the lowest fixed level.
        got = play(r, mhz=quiet, squelch_db=got["squelch_lowest_db"])
        assert got["squelch_db"] == bandplan.HEAR_OPEN_DB
        wait_for(lambda: now(r)["squelch_open"] is True)
        assert now(r)["squelch_words"] is None
        assert loud(sound(listen(r), 1.0)) > 0.001  # hiss, not silence
        # Broadcast FM has no squelch: nothing to say, nothing to open.
        got = play(r, mhz=WHERE["broadcast"])
        assert (got["squelch_words"], got["squelch_lowest_db"]) == (None, None)
    finally:
        r.close()


@pytest.mark.usefixtures("air")
def test_the_command_sets_the_squelch_or_leaves_it_to_the_band(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run
    from wavescribe.control import load_key

    r = radio_app(tmp_path, stations(devices=(B,)), [])
    h = tmp_path / "h"
    dab = str(WHERE["digital"])
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            r.server.control_key = load_key(h / "data", create=True)  # run in its home
            said = []
            for more in ([], ["--squelch", "auto"], ["--squelch", "-40"], ["--squelch", "open"]):
                code, out, _ = run(capsys, h, "radio", "hear", dab, *more, "--json")
                assert code == 0, out
                said.append(json.loads(out)["ear"]["squelch_db"])
            assert said == [bandplan.HEAR_OPEN_DB, None, -40, bandplan.HEAR_OPEN_DB]
            with pytest.raises(SystemExit) as stopped:
                run(capsys, h, "radio", "hear", dab, "--squelch", "loud")
            assert stopped.value.code == 2 and "a level in dBFS" in capsys.readouterr().err
            r.call("DELETE", "/api/v1/radio/ear")
    finally:
        r.close()


@pytest.mark.usefixtures("air")
def test_the_api_takes_automatic_chosen_as_null(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(B,)), [])
    try:
        who = token(r, "control", all_kept=True)
        body = {"mhz": WHERE["digital"], "squelch_db": None}
        status, got, _ = call(r, "POST", "/radio/ear", who, body=body)
        assert status == 200 and got["ear"]["squelch_db"] is None, got
        status, got, _ = call(r, "POST", "/radio/ear", who, body={"mhz": WHERE["digital"]})
        assert status == 200 and got["ear"]["squelch_db"] == bandplan.HEAR_OPEN_DB, got
    finally:
        r.close()
