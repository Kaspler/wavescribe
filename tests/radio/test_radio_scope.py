# SPDX-License-Identifier: Apache-2.0
"""Where to look around (radio/scope.py, the band plan's groups): what is offered in a region,
what a first look covers, that choosing any group asks nothing, and the stretches a look around
sweeps: never a band outside the scope, and never across a gap."""

from __future__ import annotations

import pytest

from wavescribe.radio import bandplan
from wavescribe.radio.scope import Run, default_groups, offered, scope
from wavescribe.radio.scope import runs as runs_of


def test_every_band_has_one_of_the_groups() -> None:
    ids = [g.id for g in bandplan.groups()]
    assert ids == [
        "broadcast",
        "aircraft",
        "ships",
        "amateur",
        "weather",
        "walkie-talkies",
        "other",
    ]
    assert {b.group for b in bandplan.bands()} == set(ids)
    assert bandplan.find("pmr446").to_dict()["group"] == "walkie-talkies"


def test_a_group_with_nothing_a_receiver_tunes_in_the_region_isnt_offered() -> None:
    cept = {o.group.id: o for o in offered("cept")}
    assert "weather" not in cept  # a weather band only the Americas have
    assert [b.id for b in cept["broadcast"].bands] == ["fm"]  # medium wave is below the tuner
    assert "weather" in {o.group.id for o in offered("2")}


def test_a_first_look_covers_radio_meant_for_everyone() -> None:
    assert default_groups("cept") == ["broadcast", "amateur"]
    assert default_groups("2") == ["broadcast", "amateur", "weather"]


def test_any_group_is_visited_whatever_its_kind_of_radio() -> None:
    """A sweep finds where signals are, never what they carry: choosing where asks nothing."""
    got = scope(["broadcast", "aircraft"], "cept")
    assert [b.id for b in got.bands] == ["fm", "airband"]
    assert got.looked == ("broadcast", "aircraft")
    assert got.not_looked == ("ships", "amateur", "walkie-talkies", "other")
    assert [b.id for b in scope(["aircraft", "ships"], "cept").bands] == ["airband", "marine"]
    assert {b.privacy for b in scope(["other"], "cept").bands} == {"private", "digital"}


def test_a_group_the_region_doesnt_offer_is_an_error() -> None:
    with pytest.raises(ValueError, match="weather"):
        scope(["weather"], "cept")


def mhz(*runs: Run) -> list[tuple[float, float]]:
    return [(r.start_hz / 1e6, r.stop_hz / 1e6) for r in runs]


def test_runs_skip_a_gap_that_holds_a_band_outside_the_scope() -> None:
    # Aircraft and ships, with the 2 m amateur band between them left out: two runs, and the
    # business radio inside the marine band is cut out of it.
    got = runs_of(scope(["aircraft", "ships"], "cept").bands, "cept")
    assert mhz(*got) == [(118.0, 137.0), (156.0, 157.45), (160.6, 162.025)]
    assert all(not (r.lo_hz < 146_000_000 and r.hi_hz > 144_000_000) for r in got)
    marine = got[1]
    assert marine.room == (146_000_000, 157_450_000)  # no further than the band left out
    assert (marine.lo_hz, marine.hi_hz) == (155_987_500, 157_450_000)  # half a channel below
    # With the business radio chosen too, the marine band is one run again.
    both = runs_of(scope(["ships", "walkie-talkies"], "cept").bands, "cept")
    assert (156.0, 162.025) in mhz(*both)


def test_a_band_outside_the_scope_inside_one_of_its_bands_is_never_swept() -> None:
    first = runs_of(scope(default_groups("cept"), "cept").bands, "cept")
    assert mhz(*first) == [(87.5, 108.0), (144.0, 146.0), (430.0, 433.05), (434.79, 440.0)]
    srd = bandplan.find("srd433")
    assert all(r.hi_hz <= srd.start_hz or r.lo_hz >= srd.stop_hz for r in first)
    assert all(r.room[1] <= srd.start_hz or r.room[0] >= srd.stop_hz for r in first)


def test_bands_that_touch_are_one_run() -> None:
    other = runs_of(scope(["other"], "cept").bands, "cept")
    tv = next(r for r in other if r.start_hz == 470_000_000)
    assert tv.stop_hz == 960_000_000 and [b.id for b in tv.bands] == ["dvbt", "cellular"]
