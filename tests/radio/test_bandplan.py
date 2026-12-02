# SPDX-License-Identifier: Apache-2.0
from dataclasses import replace

import pytest

from tests.pipeline.test_pipeline import station
from wavescribe.radio import bandplan
from wavescribe.radio.bandplan import (
    BANDS_PATH,
    REGIONS,
    bands,
    exportable,
    lookup,
    mhz_text,
    privacy_of,
    quotable,
    region_bands,
    region_for_country,
)


def test_every_band_is_well_formed() -> None:
    ids = [b.id for b in bands()]
    assert len(ids) == len(set(ids))
    for b in bands():
        assert b.start_hz < b.stop_hz and b.regions, b.id
        assert (b.mode is None) == (b.privacy == "digital"), b.id
        assert all(b.contains(c) for c in b.channels), b.id
    for r in REGIONS:
        assert region_bands(r)


def test_a_band_says_the_one_kind_of_signal_its_plan_has(tmp_path) -> None:
    only = {b.id: b.only for b in bands() if b.only}
    wide = {k: "wide" for k in ("fm", "fm-americas", "fm-japan", "dab", "dvbt")}
    narrow = {k: "narrow" for k in ("airband", "airband-25", "marine", "pmr446")}
    assert only == {**wide, **narrow}
    bad = tmp_path / "bands.toml"
    bad.write_text(BANDS_PATH.read_text("utf-8").replace('only = "wide"', 'only = "medium"', 1))
    with pytest.raises(ValueError, match="unknown only"):
        bands(bad)


def test_the_narrowest_band_names_the_channel() -> None:
    pmr = lookup(446_006_250, "cept")
    assert pmr is not None and pmr.id == "pmr446" and pmr.privacy == "private"
    assert pmr.label(446_006_250) == "PMR446 walkie-talkies, channel 1"
    assert pmr.snap(446_032_000) == 446_031_250  # channel 3
    assert lookup(98_600_000, "cept").id == "fm"
    assert lookup(98_600_000, "2").id == "fm-americas"
    assert lookup(145_500_000, "cept").privacy == "amateur"


def test_airband_snaps_to_the_833_khz_raster() -> None:
    air = lookup(121_503_000, "cept")
    assert air.id == "airband" and air.mode == "am"
    assert air.snap(121_503_000) == 121_500_000
    assert air.snap(118_008_000) == 118_008_333
    us = lookup(121_510_000, "2")  # the Americas keep 25 kHz channels
    assert us.id == "airband-25" and us.snap(121_510_000) == 121_500_000


def test_a_listed_channel_is_snapped_to_only_when_it_is_near() -> None:
    frs = lookup(464_500_000, "2")  # business radio, between the two FRS groups
    assert frs.id == "frs" and frs.snap(464_500_000) == 464_500_000
    assert frs.snap(462_566_000) == 462_562_500  # FRS channel 1
    pmr = lookup(446_007_000, "cept")
    assert pmr.snap(446_007_000) == 446_006_250


def test_amateur_fm_in_the_americas_keeps_its_own_raster() -> None:
    two_m = lookup(146_520_000, "2")
    assert two_m.snap(146_520_000) == 146_520_000  # the calling frequency, not 146.525
    assert two_m.snap(146_940_000) == 146_940_000 and two_m.channel_hz == 25_000
    assert lookup(145_510_000, "cept").snap(145_510_000) == 145_512_500  # 12.5 kHz in Europe


def test_cb_is_fm_in_the_cept_countries_and_am_elsewhere(monkeypatch) -> None:
    from wavescribe.config import default_mode
    from wavescribe.radio import bandplan

    channel_19 = 27_185_000
    assert lookup(channel_19, "cept").mode == "nfm"
    assert [lookup(channel_19, r).mode for r in ("1", "2", "3")] == ["am", "am", "am"]
    assert next(b for b in region_bands("cept") if b.id == "cb").to_dict()["mode"] == "nfm"
    assert default_mode(channel_19, "cept") == "nfm" and default_mode(channel_19, "2") == "am"
    monkeypatch.setattr(bandplan, "default_region", lambda: "cept")
    assert lookup(channel_19, bandplan.AUTO).mode == "nfm"  # the locale's way
    assert bandplan.find("cb").mode == "am"  # the plan's own entry is unchanged


def test_the_gap_in_marine_vhf_is_business_and_public_service_radio(monkeypatch) -> None:
    from wavescribe.radio import bandplan
    from wavescribe.radio.scan import band_range, scanned_band

    for region in ("cept", "1", "2", "3"):
        assert lookup(158_000_000, region).id == "land-mobile-vhf"  # the id stays technical
        # The name is what the page, the command line and a station made there show.
        assert lookup(158_000_000, region).name == "Business and public-service radio (VHF)"
        assert privacy_of(158_000_000, region) == "private"
        assert lookup(156_800_000, region).privacy == "utility"  # channel 16
        assert lookup(157_425_000, region).id == "marine"  # channel 88, the ships' last
        assert lookup(160_625_000, region).id == "marine"  # channel 60, the coast's first
    monkeypatch.setattr(bandplan, "default_region", lambda: "2")
    assert privacy_of(159_000_000, bandplan.AUTO) == "private"
    assert scanned_band(*band_range("marine", "cept"), "cept").id == "marine"


def test_a_band_s_scan_says_the_band_and_sweeps_its_edge_channels_whole() -> None:
    """A band's scan says it covers the band's own edges and sweeps half a channel past each,
    so a station on an edge channel is found. Broadcast FM, the airband and the 2 m band have
    no other listed kind within a signal's reach of their edges: a token given each one's kind
    of radio alone is told its scan."""
    from wavescribe.radio.scan import band_range, band_sweep

    for band_id, edges in (
        ("fm", (87_500_000, 108_000_000)),
        ("airband", (118_000_000, 137_000_000)),
        ("2m", (144_000_000, 146_000_000)),
    ):
        assert band_range(band_id, "cept") == edges, band_id
        lo, hi = band_sweep(band_id, "cept")
        assert lo < edges[0] and hi > edges[1], band_id
        kind = frozenset({bandplan.region_band(band_id, "cept").privacy})
        assert bandplan.may_tell_range(kind, *edges, "cept"), band_id


def test_frequencies_are_written_to_the_hertz() -> None:
    assert mhz_text(446.00625) == "446.00625" and mhz_text(98.6) == "98.6"
    assert mhz_text(462_562_500 / 1e6) == "462.5625" and mhz_text(100.0) == "100"


def test_a_band_any_region_marks_digital_is_digital_everywhere() -> None:
    assert lookup(390_000_000, "cept").privacy == "digital"
    assert lookup(390_000_000, "2").privacy == "digital"  # listed for Europe; refused anywhere
    assert lookup(1_090_000_000, "jp").privacy == "digital"


def test_a_channel_takes_the_strictest_class_its_edges_reach(monkeypatch) -> None:
    from wavescribe.config import radio_policy
    from wavescribe.radio import bandplan

    # A 25 kHz channel at 379.99 MHz reaches the digital services from 380 MHz.
    for region in ("cept", "2", bandplan.AUTO):
        assert privacy_of(379_990_000, region) == "digital", region
    assert privacy_of(379_950_000, "cept") == "private"  # 12.5 kHz short of it
    assert privacy_of(379_998_000, "cept", width_hz=2_000) == "private"  # a narrow one isn't
    # A marine channel's centre with its edge in the land mobile gap: marine's raster and
    # name, the gap's class.
    edge = lookup(160_610_000, "cept")
    assert (edge.id, edge.privacy, edge.mode) == ("marine", "private", "nfm")
    assert lookup(160_625_000, "cept").privacy == "utility"  # channel 60 only touches it
    # Spectrum no plan lists doesn't count: 88.1 MHz is the Americas' first FM channel.
    assert lookup(88_100_000, "2").privacy == "broadcast"
    assert lookup(118_000_000, "cept").privacy == "utility"
    # Every caller gets it, the stations file included.
    assert radio_policy(379_990_000, "nfm", "cept", True, "here") == (
        "digital",
        "digital-emergency",
    )
    monkeypatch.setattr(bandplan, "default_region", lambda: "2")
    assert lookup(379_990_000, bandplan.AUTO).id == "digital-emergency"


def test_unlisted_frequencies_count_as_private() -> None:
    assert privacy_of(300_000_000, "cept") == "private"
    with pytest.raises(ValueError):
        region_bands("mars")


@pytest.mark.parametrize(
    "country,region",
    [
        ("PT", "cept"),
        ("de", "cept"),
        ("US", "2"),
        ("BR", "2"),
        ("JP", "jp"),
        ("AU", "3"),
        ("ZA", "1"),
        ("MN", "1"),
        (None, "1"),
    ],
)
def test_region_from_the_country(country: str | None, region: str) -> None:
    assert region_for_country(country) == region


def test_what_each_class_may_do() -> None:
    broadcast, ham = station("a"), replace(station("b"), privacy="amateur")
    private = replace(station("c"), privacy="private")
    assert exportable(broadcast) and quotable(broadcast)
    assert not exportable(ham) and quotable(ham)
    assert not exportable(private) and not quotable(private)  # its text isn't kept
    assert bandplan.POLICIES["private"].text_days == 0 and not bandplan.POLICIES["private"].audio
    assert bandplan.POLICIES["utility"].needs_ack and not bandplan.POLICIES["amateur"].needs_ack
    assert not bandplan.POLICIES["digital"].needs_ack  # noise: no decoder, nothing to confirm
    assert not exportable(replace(station("d"), privacy="made-up"))  # unknown: as private


def test_out_of_range_frequencies_say_which_way() -> None:
    from wavescribe.dsp import check_tunable

    with pytest.raises(ValueError, match="medium wave and shortwave aren't received"):
        check_tunable(1_000_000)
    with pytest.raises(ValueError, match="1766 MHz, no higher") as above:
        check_tunable(2_400_000_000)
    assert "medium wave" not in str(above.value)


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ("1e303", "the receiver tunes 24 to 1766 MHz, no higher"),  # was an OverflowError
        ("9999", "the receiver tunes 24 to 1766 MHz, no higher"),
        ("5", "the receiver tunes 24 to 1766 MHz; medium wave and shortwave aren't received"),
        ("99999", "99999 looks like kHz; frequencies are in MHz: 99.999"),
        ("x", "'x' isn't one: give a frequency in MHz, e.g. 99.5 or 446.00625"),
    ],
)
def test_a_frequency_no_receiver_tunes_is_refused_in_words(given: str, said: str) -> None:
    from wavescribe.dsp import tunable_hz

    with pytest.raises(ValueError) as e:
        tunable_hz(given)
    assert str(e.value) == said
    assert tunable_hz("446.00625") == 446_006_250


def test_radio_bands_marks_what_the_receiver_cannot_reach(capsys) -> None:
    from wavescribe.cli import main

    assert main(["radio", "bands", "--region", "1"]) == 0
    rows = {r.split()[0]: r for r in capsys.readouterr().out.splitlines() if r[:1] != "#"}
    assert rows["mw"].endswith("(outside the receiver's range)")
    assert "outside" not in rows["fm"]


def test_a_band_named_as_another_region_names_it_finds_this_regions(monkeypatch) -> None:
    """On a computer set to the US, `radio scan a airband` said "no band 'airband' in region
    auto": the Americas' airband, FM, medium wave and amateur bands have ids of their own."""
    from wavescribe.radio import bandplan
    from wavescribe.radio.bandplan import region_band, region_text
    from wavescribe.radio.scan import ScanError, band_range, band_sweep

    pairs = (
        ("airband", "airband-25"),
        ("fm", "fm-americas"),
        ("mw", "mw-americas"),
        ("2m", "2m-wide"),
        ("70cm", "70cm-wide"),
        ("marine", "marine"),
    )
    for asked, there in pairs:
        assert region_band(asked, "2").id == there, asked
        assert region_band(there, "2").id == there
    assert region_band("airband-25", "cept").id == "airband"  # and the other way round
    assert region_band("fm", "jp").id == "fm-japan"
    assert region_band("pmr446", "2") is None and region_band("nonsense", "1") is None
    monkeypatch.setattr(bandplan, "system_country", lambda: "US")
    bandplan.default_region.cache_clear()
    bandplan.assumed_country.cache_clear()
    assert band_sweep("airband", bandplan.AUTO)[0] < 118_000_000  # half a channel past
    with pytest.raises(ScanError) as refused:
        band_range("pmr446", bandplan.AUTO)
    said = str(refused.value)
    assert "ITU Region 2 (the Americas), from this Mac's region setting (US)" in said
    assert "region auto" not in said and "wavescribe radio bands" in said
    assert region_text("cept") == "the CEPT countries (Europe)"


def test_a_place_is_told_only_when_its_centre_and_what_it_hears_are_both_given() -> None:
    from wavescribe.radio.bandplan import may_tell_where

    ham = 145_000_000  # the 2 m amateur band
    assert privacy_of(ham, "cept") == "amateur"
    given = {"broadcast", "utility"}
    assert not may_tell_where(given, ham, "cept", "utility")  # it hears utility radio there
    assert not may_tell_where(given, 98_000_000, "cept", "amateur")  # a broadcast centre
    assert may_tell_where(given, 98_000_000, "cept", "utility")
    assert may_tell_where(given, 98_000_000, "cept")  # it hears nothing
    assert may_tell_where(given, None, "cept", "broadcast", None)  # no centre to say
    assert not may_tell_where(given, 158_000_000, "cept", "utility")  # business radio: private
    assert may_tell_where(None, ham, "cept", "private")  # every kind given


def test_a_thing_is_given_only_in_a_kind_given_and_an_unknown_kind_counts_as_private() -> None:
    from wavescribe.radio.bandplan import AUTO, kind_given, may_tell_where

    given = {"broadcast", "amateur"}
    assert kind_given(given, "broadcast") and kind_given(given, "amateur")
    assert not kind_given(given, "private") and not kind_given(given, "utility")
    assert not kind_given(given, "pager") and not kind_given(given, None)  # private, both
    assert kind_given(given | {"private"}, "pager") and kind_given(given | {"private"}, None)
    assert kind_given(None, "digital") and kind_given(None, None)  # every kind given
    assert not kind_given(set(), "broadcast")
    # Where a receiver sits is judged the same way: what it hears of a kind not known is private.
    assert not may_tell_where(given, None, AUTO, "pager")
    assert may_tell_where(given | {"private"}, None, AUTO, "pager", "broadcast")


def test_a_range_is_told_only_when_every_kind_anywhere_in_it_is_given() -> None:
    from wavescribe.radio.bandplan import STRICTNESS, may_tell_range, strictest_over

    fm = (88_000_000, 107_000_000)  # broadcast FM, whole
    two_m = (144_100_000, 145_900_000)  # amateur, inside the 2 m band
    past = (145_500_000, 146_500_000)  # from the 2 m band into spectrum no plan lists
    given = {"broadcast", "amateur"}
    assert may_tell_range(given, *fm, "cept") and may_tell_range(given, *two_m, "cept")
    assert not may_tell_range(given, *past, "cept")  # private past the band's edge
    assert not may_tell_range({"broadcast"}, *two_m, "cept")
    assert may_tell_range(given | {"private"}, *past, "cept")
    assert may_tell_range(None, *past, "cept")  # every kind given
    assert not may_tell_range(given, 146_200_000, 146_200_000, "cept")  # one point, private
    # One walk with the log's: a range is told just when its strictest kind is given.
    for lo, hi in (fm, two_m, past, (87_400_000, 88_000_000), (443_000_000, 447_000_000)):
        worst = STRICTNESS.index(strictest_over(lo, hi, "cept")[0])
        assert may_tell_range(set(STRICTNESS[: worst + 1]), lo, hi, "cept"), (lo, hi)
        assert not may_tell_range(set(STRICTNESS[:worst]), lo, hi, "cept"), (lo, hi)
