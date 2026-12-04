# SPDX-License-Identifier: Apache-2.0
"""How likely each band is with an antenna where it stands (radio/reach.py), one rule a case:
the quarter wave, odd multiples resonating and even ones not, a loss costing little where
outside noise is loud and nearly all of itself where it isn't, strong broadcast through almost
anything unfiltered, fixed bands kept, a whip by its length, a log-periodic by its printed
range, and the building's loss taking a band with little to spare down a level."""

from __future__ import annotations

import pytest

from wavescribe.radio import antennas, reach
from wavescribe.radio.antennas import build, catalogue, kinds
from wavescribe.radio.bandplan import region_bands
from wavescribe.radio.reach import LIKELY, POSSIBLE, UNLIKELY

BANDS = region_bands("cept")


def levels(raw: dict) -> dict[str, str]:
    """Each band's level with an antenna built from ``raw``."""
    return {r["band"]: r["level"] for r in build({"id": "x", **raw}).reach(BANDS)}


def at(raw: dict, mhz: float, cls: str = "medium", tunes: tuple = (reach.SCALE,)) -> dict:
    """How likely a band of class ``cls`` 1 % wide around ``mhz`` is with that antenna, on a
    receiver that tunes ``tunes`` (MHz ranges)."""
    a = build({"id": "x", **raw})
    return reach.band_reach(
        a.shape,
        mhz * 0.995,
        mhz * 1.005,
        cls,
        None,
        a.place,
        a.coated_glass,
        tunes,
        a.words,
    )


def tuned(raw: dict) -> list[tuple[float, float]]:
    return [
        (x["lo"], x["hi"])
        for x in build({"id": "x", **raw}).view()["tuned_mhz"]
        if x["fit"] == "tuned"
    ]


def covers(ranges: list[tuple[float, float]], mhz: float) -> bool:
    return any(lo <= mhz <= hi for lo, hi in ranges)


# -- the antenna's own loss ---------------------------------------------------------------------


def test_an_element_is_tuned_around_what_it_is_a_quarter_wave_of() -> None:
    assert covers(tuned({"kind": "rod", "size_cm": 75}), 100)  # 7500 / 75: FM
    assert covers(tuned({"kind": "dipole", "size_cm": 52}), 145)  # 2 m
    assert covers(tuned({"kind": "rod", "size_cm": 17}), 433.92)
    # a thin half-wave dipole near resonance is the textbook ~73 ohms
    z, _ = reach.dipole_impedance(1.5, 95.0)
    assert 60 < z.real < 80 and abs(z.imag) < 25


def test_an_element_works_again_near_three_times_and_badly_near_twice() -> None:
    rod = {"kind": "rod", "size_cm": 52}  # a 2 m rod
    assert at(rod, 145)["level"] == LIKELY
    assert at(rod, 435)["level"] == LIKELY  # three times: resonant again
    near_twice = at(rod, 290)
    assert near_twice["level"] == UNLIKELY and near_twice["score"] is None
    assert "near twice that, it matches badly" in near_twice["why"]
    assert reach.point(build({"id": "x", **rod}).shape, 290).twice
    # and the same for rabbit ears: 2 f0 far worse than 3 f0
    assert reach.element_loss_db("dipole", 75, 300) < 3
    assert reach.element_loss_db("dipole", 75, 200) is None
    # past three and a half times nothing is said
    assert reach.element_loss_db("monopole", 75, 500) is None


def test_a_loss_costs_little_where_outside_noise_is_loud_and_nearly_all_where_it_isnt() -> None:
    # ITU-R P.372 residential man-made noise: about 17 dB over thermal at 100 MHz, about 0 at 450
    assert reach.external_noise_db(100) == pytest.approx(17.1, abs=0.1)
    assert abs(reach.external_noise_db(450)) < 1.5
    assert reach.snr_cost_db(10, 100) < 2.5  # 10 dB worse costs FM a couple of dB
    assert reach.snr_cost_db(10, 450) > 8  # and UHF most of it
    # so a 75 cm rod a long way under its frequency is still tuned on FM-ish frequencies but not
    # as far off at UHF: the same ratio below resonance
    rod = build({"id": "x", "kind": "rod", "size_cm": 75}).shape
    assert reach.point(rod, 65).fit == "tuned"  # 0.65 of its frequency, at VHF
    short = build({"id": "x", "kind": "rod", "size_cm": 17}).shape
    assert reach.point(short, 0.65 * 7500 / 17).fit != "tuned"  # 0.65 of it, at UHF


# -- the band's class ----------------------------------------------------------------------------


def test_fm_is_at_least_possible_on_any_unfiltered_antenna() -> None:
    for key, k in kinds().items():
        if k.filtered == "yes":
            continue
        raw = {"kind": key, **({"size_cm": 20} if key == "whip" else {})}
        assert levels(raw)["fm"] in (LIKELY, POSSIBLE), key
    assert levels({"kind": "rubber"})["fm"] == LIKELY  # handhelds hear FM on this stub
    assert levels({"kind": "rod", "size_cm": 25, "place": "indoors"})["fm"] == LIKELY


def test_the_1090_rod_on_fm_unfiltered_the_broadcast_rule_wins_filtered_the_filter() -> None:
    plain = at({"kind": "a1090"}, 98, "strong")
    assert plain["level"] == POSSIBLE and plain["fit"] == "off"
    assert plain["why"] == (
        "This antenna is made for 1090 MHz; strong signals such as these "
        "often come through anyway, unless it has a filter built in."
    )
    filtered = at({"kind": "a1090", "filtered": True}, 98, "strong")
    assert filtered["level"] == UNLIKELY and filtered["fit"] == "deaf"
    assert levels({"kind": "a1090", "filtered": True})["adsb"] == LIKELY
    assert levels({"kind": "dish"})["fm"] == UNLIKELY  # nothing comes through a dish


def test_low_power_radio_is_never_more_than_possible() -> None:
    assert levels({"kind": "rod", "size_cm": 17, "place": "outdoors"})["pmr446"] == POSSIBLE
    assert levels({"kind": "glass-amateur"})["pmr446"] == POSSIBLE


def test_satellite_navigation_needs_open_sky() -> None:
    assert levels({"kind": "patch", "place": "outdoors"})["gnss"] == LIKELY
    assert levels({"kind": "patch", "place": "window"})["gnss"] == POSSIBLE
    assert levels({"kind": "patch", "place": "indoors"})["gnss"] == UNLIKELY


# -- kinds made for fixed bands ------------------------------------------------------------------


def test_fixed_band_antennas_keep_their_bands() -> None:
    assert levels({"kind": "glass-marine"})["marine"] == LIKELY
    assert levels({"kind": "glass-marine"})["2m"] == UNLIKELY
    assert levels({"kind": "glass-adsb"})["adsb"] == LIKELY
    assert levels({"kind": "glass-adsb"})["airband"] == UNLIKELY
    assert levels({"kind": "helix"})["airband"] == UNLIKELY  # 137 MHz from the sky, not airband
    out = at({"kind": "glass-adsb"}, 127.5)
    assert out["why"] == "This antenna is made for 1090 MHz; this band is outside it."


def test_tv_aerials_are_tuned_for_470_to_694() -> None:
    for key in ("yagi", "panel"):
        assert tuned({"kind": key}) == [(470, 694)], key
        assert levels({"kind": key})["dvbt"] == LIKELY
    yagi = build({"id": "x", "kind": "yagi"}).view()["tuned_mhz"]
    assert {"lo": 694, "hi": 790, "fit": "near"} in yagi  # older aerials still reach 790


def test_a_magnetic_whip_goes_by_its_length_and_wants_metal_under_it() -> None:
    assert covers(tuned({"kind": "whip", "size_cm": 17}), 433.92)
    assert covers(tuned({"kind": "whip", "size_cm": 52}), 145)
    unknown = build({"id": "x", "kind": "whip"})
    assert unknown.size_cm is None and unknown.view()["tuned_mhz"] == []
    assert (
        unknown.texts()["tuned"]
        == "Its length decides which bands it suits: give its length to see them."
    )
    likely = {r["band"] for r in unknown.reach(BANDS) if r["level"] == LIKELY}
    assert likely == {"fm"}  # at any usual length; the rest waits for its length
    assert "metal surface" in kinds()["whip"].note


def row(rows: list[dict], band: str) -> dict:
    return next(r for r in rows if r["band"] == band)


def test_a_length_not_said_is_judged_at_every_length_and_likely_only_if_the_worst_is() -> None:
    # An element with a rod's lengths, 15 to 150 cm, none said, by a window.
    shape = reach.Shape(element="monopole", lengths=(15, 150, 1))
    words = reach.Words("", reach.NO_LENGTH)
    rows = antennas.band_reach(shape, words, BANDS, "window", False, (reach.SCALE,))
    each = [
        row(build({"id": "x", "kind": "rod", "size_cm": cm, "place": "window"}).reach(BANDS), "fm")
        for cm in range(15, 151)
    ]
    fm = row(rows, "fm")
    assert fm["level"] == LIKELY and fm["fit"] == "unknown"
    assert fm["score"] == min(x["score"] for x in each)  # the worst length's
    assert fm["why"] == "Strong stations such as FM come in on almost any antenna."
    # 2 m: some lengths are tuned for it, and near twice their frequency some have no number.
    two = row(rows, "2m")
    assert (two["level"], two["score"], two["why"]) == (POSSIBLE, None, reach.SOME_LENGTHS)
    assert antennas.tuned_line(kinds()["rod"], shape, words, rows, BANDS) == (
        "Strong stations such as FM radio are likely on a telescopic rod of any usual length. "
        "Give its length to see which other bands it suits."
    )


def whip_fm(place: str, cm: int | None = None) -> dict:
    return row(
        build({"id": "x", "kind": "whip", "place": place, **({"size_cm": cm} if cm else {})}).reach(
            BANDS
        ),
        "fm",
    )


def test_a_whip_with_no_length_is_judged_over_the_lengths_whips_are_sold_in() -> None:
    assert kinds()["whip"].size.sold_from_cm == 10 and kinds()["whip"].size.min_cm == 5
    assert all(
        k.size.sold_from_cm is None for key, k in kinds().items() if k.size and key != "whip"
    )
    # By a window: likely at the worst of 10 to 150 cm, and said so.
    window = build({"id": "x", "kind": "whip", "place": "window"})
    rows = window.reach(BANDS)
    fm = row(rows, "fm")
    assert (fm["level"], fm["fit"]) == (LIKELY, "unknown")
    assert fm["score"] == min(whip_fm("window", cm)["score"] for cm in range(10, 151))
    assert window.texts(rows, BANDS)["tuned"] == (
        "Strong stations such as FM radio are likely on a magnetic whip of any usual length. "
        "Give its length to see which other bands it suits."
    )
    assert row(rows, "airband")["level"] == POSSIBLE  # some lengths are tuned for it
    assert row(rows, "airband")["why"] == reach.SOME_LENGTHS
    # Indoors the shortest usual whips leave FM possible, and the line says the length decides.
    indoors = build({"id": "x", "kind": "whip", "place": "indoors"})
    rows = indoors.reach(BANDS)
    assert row(rows, "fm")["level"] == POSSIBLE and whip_fm("indoors", 10)["level"] == POSSIBLE
    assert not any(r["level"] == LIKELY for r in rows)
    line = indoors.texts(rows, BANDS)["tuned"]
    assert line == reach.NONE_AT_ANY_LENGTH  # that its length decides, never that nothing works
    assert "Nothing is likely" not in " ".join([line, *(r["why"] for r in rows)])


def test_a_short_whip_said_is_accepted_and_judged_at_its_own_length() -> None:
    seven = build({"id": "x", "kind": "whip", "size_cm": 7, "place": "window"})
    assert seven.size_cm == 7 and seven.size_known
    rows = seven.reach(BANDS)
    assert (row(rows, "adsb")["level"], row(rows, "adsb")["fit"]) == (LIKELY, "tuned")
    fm = row(rows, "fm")
    assert fm["level"] == POSSIBLE and fm["fit"] != "unknown" and fm["score"] is not None
    assert seven.texts(rows, BANDS)["tuned"].startswith("Suits about")


def test_a_log_periodic_takes_the_range_printed_on_it() -> None:
    wide = {"kind": "lpda", "range_mhz": [850, 6500]}
    assert tuned(wide) == [(850, 1766)]
    assert levels(wide)["adsb"] == LIKELY and levels(wide)["2m"] == UNLIKELY
    assert levels({"kind": "lpda", "range_mhz": [470, 790]})["dvbt"] == LIKELY
    # not said: nothing is tuned, the usual printed ranges are near
    unsaid = build({"id": "x", "kind": "lpda"})
    assert tuned({"kind": "lpda"}) == [] and unsaid.view()["tuned_mhz"]
    assert "range printed on it" in unsaid.texts()["tuned"]


def test_the_dish_and_the_active_patch_say_what_they_need_to_work_at_all() -> None:
    assert "13" in kinds()["dish"].note and "950" in kinds()["dish"].note
    assert "bias tee" in kinds()["patch"].note
    dish = build({"id": "x", "kind": "dish"}).reach(BANDS)
    assert all(r["level"] == UNLIKELY for r in dish)
    assert next(r for r in dish if r["band"] == "fm")["why"].startswith("A dish hears only")


# -- the building --------------------------------------------------------------------------------


def test_building_losses_by_place_and_frequency() -> None:
    assert reach.building_loss_db("outdoors", 100) == reach.building_loss_db("roof", 900) == 0
    assert reach.building_loss_db(None, 100) == 0  # not said
    assert reach.building_loss_db("window", 145) == 5
    assert reach.building_loss_db("indoors", 145) == 9
    assert reach.building_loss_db("indoors", 600) == 8
    assert reach.building_loss_db("indoors", 600, coated_glass=True) == 28


def test_inside_takes_a_band_with_little_to_spare_down_a_level_and_leaves_fm_alone() -> None:
    rod = {"kind": "rod", "size_cm": 52}
    outside, window, inside = (
        levels({**rod, "place": p}) for p in ("outdoors", "window", "indoors")
    )
    assert outside["2m"] == window["2m"] == LIKELY and inside["2m"] == POSSIBLE
    assert outside["fm"] == inside["fm"] == LIKELY
    row = at({**rod, "place": "indoors"}, 145)
    assert row["why"].startswith("Walls take roughly 7")
    assert levels({"kind": "glass-adsb", "place": "window"})["adsb"] == LIKELY
    assert levels({"kind": "glass-adsb", "place": "indoors"})["adsb"] == POSSIBLE
    coated = levels({**rod, "place": "window", "coated_glass": True})
    assert coated["2m"] == UNLIKELY and coated["fm"] == LIKELY


def test_the_lines_follow_the_place_and_those_said_alike_are_the_catalogues() -> None:
    a = build({"id": "x", "kind": "dipole", "place": "indoors"})
    t = a.texts()
    assert set(t) == {"tuned", "place"} and t["tuned"].startswith("Suits about")
    assert "7\u201315 dB" in t["place"]
    alike = catalogue("cept")["texts"]
    assert alike["strong"] == "Strong stations such as FM come in on almost any antenna."
    assert "Height" in alike["height"] and alike["places"]["indoors"] == t["place"]
    said = [
        *t.values(),
        alike["strong"],
        alike["height"],
        alike["note"],
        alike["coated"],
        *alike["places"].values(),
    ]
    assert not any("should" in x or "will " in x for x in said)  # no promises
    coated = build({"id": "x", "kind": "dipole", "place": "window", "coated_glass": True})
    assert coated.texts()["place"] == alike["coated"]


# A receiver that reaches medium wave and shortwave: from 0.5 MHz up.
DOWN_TO_MW = ((0.5, 1766.0),)


@pytest.mark.parametrize("mhz", [1.0, 6.0, 25.0])
@pytest.mark.parametrize("kind", ["wire", "loop"])
def test_a_long_wire_and_a_loop_are_made_for_medium_wave_and_shortwave(kind, mhz) -> None:
    got = at({"kind": kind}, mhz, "strong", DOWN_TO_MW)
    assert (got["fit"], got["level"]) == ("tuned", LIKELY)


@pytest.mark.parametrize("kind", sorted(set(kinds()) - {"wire", "loop", "glass"}))
def test_every_other_kind_says_how_it_hears_shortwave(kind) -> None:
    """Not made for below 30 MHz: a strong station is possible, never likely, as an antenna for
    higher bands has brought one in but none has been measured to do it every time; a filter
    keeps them out, and the line says that instead."""
    sized = [{"kind": kind, "size_cm": 75}] if kinds()[kind].element is not None else []
    for raw in [{"kind": kind}, *sized]:
        got = at(raw, 6.0, "strong", DOWN_TO_MW)
        assert got["fit"] != "tuned" and got["why"]
        assert got["level"] == (UNLIKELY if got["fit"] == "deaf" else POSSIBLE)
