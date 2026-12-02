# SPDX-License-Identifier: Apache-2.0
"""Antennas per receiver (radio/antennas.py): the one catalogue of kinds, where each is tuned, a
rod's or rabbit ears' by their length, the bands as likely, possible or unlikely in the radio
view and the picker's preview, the legacy reach (what the tuner tunes cut by what the antenna is
made for), the radio view's tuner keys, and the antennas and links of the stations file and the
page, which inform and never forbid."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from tests.radio.test_radio_keeper import radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.config import ConfigError, parse_stations
from wavescribe.radio import service
from wavescribe.radio.antennas import KINDS_PATH, AntennaError, build, catalogue, kinds, reach
from wavescribe.radio.bandplan import R82XX, region_bands
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.reach import QUARTER_WAVE
from wavescribe.sources import sdr

# Kinds made for fixed bands, as the catalogue has them (tuned, near; MHz).
FIXED = {
    "rubber": ([[136, 174], [400, 470]], [[65, 136]]),
    "fm": ([[87.5, 108]], [[60, 250]]),
    "wire": ([[24, 30]], []),
    "loop": ([[24, 30]], []),
    "yagi": ([[470, 694]], [[694, 790]]),
    "lpda": ([], [[400, 1766]]),  # until its printed range is said
    "panel": ([[470, 694]], [[170, 470]]),
    "discone": ([[100, 1000]], [[25, 100], [1000, 1766]]),
    "glass-amateur": ([[140, 150], [420, 450]], []),
    "glass-marine": ([[150, 168]], []),
    "glass-adsb": ([[1040, 1140]], []),
    "glass-868": ([[830, 905]], []),
    "a1090": ([[980, 1200]], []),
    "patch": ([[1520, 1700]], []),
    "helix": ([[136, 139]], []),
    "dish": ([], []),
}
ELEMENTS = ("dipole", "rod", "whip")
BANDS = region_bands("cept")
ROW = {"band", "level", "why", "score", "fit"}
TEXTS = {"tuned", "place"}
# What the radio view has always given of a kind, and still gives as it was.
LEGACY = {"key", "name", "group", "picture", "size", "suits_mhz", "weak_mhz", "note"}
DEVICES = (
    {"id": "a", "serial": "TEST0001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "b", "serial": "TEST0002", "center_mhz": 446.1, "gain_db": 20},
    {"id": "c", "serial": "TEST0003", "center_mhz": 120.3, "gain_db": 20},
)


def file_with(**more: object) -> dict:
    return {
        "defaults": {"language": "es-ES", "translate_to": ["en"]},
        "radio": {"region": "cept", **more.pop("radio", {})},  # type: ignore[dict-item]
        "device": list(DEVICES),
        "station": [{"id": "s", "name": "S", "stream": "http://example.test/s"}],
        **more,
    }


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path, stations=file_with()))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    yield r
    r.close()


def radio(r: Running) -> dict:
    status, view = r.call("GET", "/api/manage/radio")
    assert status == 200, view
    return view


def receiver(view: dict, rid: str) -> dict:
    return next(x for x in view["receivers"] if x["id"] == rid)


def level(rows: list[dict], band: str) -> str:
    return next(r["level"] for r in rows if r["band"] == band)


# -- the kinds -----------------------------------------------------------------------------------


def test_the_kinds_carry_the_catalogue_ranges_pictures_and_groups() -> None:
    k = kinds()
    assert list(k) == ["dipole", "rod", "rubber", "whip", *list(FIXED)[1:]]
    for key, (tuned, near) in FIXED.items():
        view = k[key].view(BANDS)
        assert (view["suits_mhz"], view["weak_mhz"]) == (tuned, near), key
        assert view["size"] is None and view["element"] is None
        assert set(k[key].legacy_view()) == LEGACY
    for key in ELEMENTS:
        view = k[key].view(BANDS)
        assert view["suits_mhz"] is None and view["weak_mhz"] is None  # by its length
        assert view["element"] == ("dipole" if key == "dipole" else "monopole")
    assert [x for x in k if k[x].group == "glass"] == [
        "glass-amateur",
        "glass-marine",
        "glass-adsb",
        "glass-868",
    ]
    # The views give the group's name, as the page compares it, and the catalogue its key too.
    assert k["glass-adsb"].legacy_view()["group"] == "White fibreglass stick"
    assert k["glass-adsb"].view(BANDS)["group_key"] == "glass"
    assert {x: k[x].picture for x in k if k[x].picture != x} == {"glass-amateur": "glass"}
    assert all(k[x].group is None for x in k if not x.startswith("glass-"))
    assert k["dipole"].legacy_view()["size"] == {
        "min_cm": 10,
        "max_cm": 100,
        "step_cm": 1,
        "default_cm": 52,
        "label": "per arm",
    }
    assert k["rod"].legacy_view()["size"]["default_cm"] == 75
    # A whip's length starts at 50 cm on the page, but none is taken until it is said.
    assert k["whip"].legacy_view()["size"] == {
        "min_cm": 5,
        "max_cm": 150,
        "step_cm": 1,
        "default_cm": 50,
        "label": "length",
    }
    assert k["whip"].view(BANDS)["size"]["assumed"] is False
    assert k["rod"].view(BANDS)["size"]["assumed"] is True
    assert k["glass-adsb"].note.startswith("Wavescribe doesn't read aircraft positions")
    assert (k["glass-adsb"].filtered, k["patch"].filtered, k["rod"].filtered) == (
        "maybe",
        "yes",
        "no",
    )
    assert k["wire"].note.startswith("Made for shortwave") and k["glass-868"].note is None
    assert k["lpda"].view(BANDS)["labelled_mhz"] == [[470, 790], [400, 1000], [850, 6500]]


def test_the_server_and_the_catalogue_agree_on_lengths() -> None:
    raw = {x["key"]: x for x in tomllib.loads(KINDS_PATH.read_text("utf-8"))["kind"]}
    assert [x for x in raw if "size" in raw[x]] == list(ELEMENTS)
    for key in ELEMENTS:
        size = raw[key]["size"]
        usual = size["default_cm"] if size.get("assumed", True) else None
        kind = kinds()[key]
        assert kind.view(BANDS)["size"]["default_cm"] == size["default_cm"]
        a = build({"id": "x", "kind": key})
        assert a.size_cm == usual  # an element without a length takes its kind's usual one
        assert a.size_known is (usual is not None)
        assert kind.view(BANDS)["reach"] == a.reach(BANDS)  # the picker's rows are the same
        if usual is not None:  # tuned around what that length is a quarter wave of
            f0 = QUARTER_WAVE / usual
            assert any(
                x["lo"] < f0 < x["hi"] and x["fit"] == "tuned" for x in a.view()["tuned_mhz"]
            ), key


def test_each_kind_gives_a_level_a_line_and_a_score_for_every_band() -> None:
    for key, kind in kinds().items():
        rows = kind.view(BANDS)["reach"]
        assert [r["band"] for r in rows] == [b.id for b in BANDS], key
        for r in rows:
            assert set(r) == ROW and r["level"] in ("likely", "possible", "unlikely")
            assert r["why"] and r["why"].endswith("."), (key, r)
            assert r["score"] is None or isinstance(r["score"], int | float)


@pytest.mark.parametrize(
    ("raw", "code", "words"),
    [
        ({"kind": "umbrella"}, "kind", "there is no kind of antenna 'umbrella'"),
        ({"kind": "dipole", "size_cm": 5}, "size", "rabbit ears are 10 to 100 cm per arm"),
        ({"kind": "rod", "size_cm": 151}, "size", "a telescopic rod is 15 to 150 cm long"),
        ({"kind": "rod", "size_cm": True}, "size", "a telescopic rod is 15 to 150 cm long"),
        (
            {"kind": "rubber", "size_cm": 40},
            "size",
            "a length is only for rabbit ears, a "
            "telescopic rod or a magnetic whip, not a "
            "rubber stick",
        ),
        (
            {"kind": "whip", "place": "attic"},
            "place",
            "'place' is indoors, window, outdoors or roof",
        ),
        (
            {"kind": "rod", "filtered": True},
            "filtered",
            "'filtered' is only for an antenna that may have a filter built in",
        ),
        ({"kind": "a1090", "filtered": "yes"}, "filtered", "'filtered' is true or false"),
        (
            {"kind": "rod", "range_mhz": [400, 1000]},
            "range",
            "a printed range is only for a log-periodic aerial",
        ),
        ({"kind": "lpda", "range_mhz": [1000, 400]}, "range", "low below high"),
        ({"kind": "whip", "colour": "black"}, None, "unknown keys ['colour']"),
    ],
)
def test_an_antenna_that_cant_be_is_refused_with_its_code(raw, code, words) -> None:
    with pytest.raises(AntennaError) as e:
        build({"id": "x", **raw})
    assert e.value.code == code and words in str(e.value)


# -- the legacy reach: the tuner's ranges cut by the antenna's -----------------------------------


def test_reach_is_the_tuner_cut_by_the_antenna() -> None:
    whip = build({"id": "w", "kind": "whip"})  # no length said: nothing known against any band
    assert reach([[24, 1766]], *whip.ranges()) == [{"lo": 24, "hi": 1766, "fit": "weak"}]
    # The E4000's gap stays a gap whatever the antenna.
    discone = build({"id": "d", "kind": "discone"})
    assert reach([[52, 1100], [1250, 2200]], *discone.ranges()) == [
        {"lo": 52, "hi": 100, "fit": "weak"},
        {"lo": 100, "hi": 1000, "fit": "suits"},
        {"lo": 1000, "hi": 1100, "fit": "weak"},
        {"lo": 1250, "hi": 1766, "fit": "weak"},
    ]
    assert reach([[24, 1766]], *build({"id": "s", "kind": "dish"}).ranges()) == []


# -- the radio view and the page's antennas -------------------------------------------------------


def test_the_radio_view_gives_kinds_antennas_tuners_and_reach(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = radio(node)
    assert [k["key"] for k in view["antenna_kinds"]] == list(kinds())
    # The polled view keeps the kinds' old fields only; the catalogue is its own route.
    assert all(set(k) == LEGACY for k in view["antenna_kinds"])
    assert "antenna_groups" not in view
    status, cat = node.call("GET", "/api/manage/radio/antenna_kinds")
    assert (
        status == 200
        and view["antenna_catalogue"] == cat["version"] == catalogue("cept")["version"]
    )
    assert set(cat) == {"version", "region", "antenna_kinds", "antenna_groups", "texts"}
    bands = [b.id for b in BANDS]  # the region's plan, one row a band
    for k in cat["antenna_kinds"]:
        assert [r["band"] for r in k["reach"]] == bands and set(k["texts"]) == {"tuned"}
    rod = next(k for k in cat["antenna_kinds"] if k["key"] == "rod")
    assert level(rod["reach"], "fm") == "likely" and rod["looks"] and rod["picture"] == "rod"
    # The length to set per band: a quarter wave at its middle, as a person sets it (to 5 cm
    # from 30), only where the rod is that long: 13 cm for DVB-T is under its 15 cm.
    assert (rod["set_cm"]["fm"], rod["set_cm"]["2m"], rod["set_cm"]["70cm"]) == (75, 50, 17)
    assert "dvbt" not in rod["set_cm"] and set(rod["set_cm"]) <= set(bands)
    ears = next(k for k in cat["antenna_kinds"] if k["key"] == "dipole")
    assert ears["set_cm"]["dvbt"] == 13 and ears["size"]["label"] == "per arm"  # each arm
    assert all(k["set_cm"] is None for k in cat["antenna_kinds"] if k["size"] is None)
    [glass] = cat["antenna_groups"]
    assert (glass["key"], glass["name"]) == ("glass", "White fibreglass stick")
    assert glass["kinds"] == ["glass-amateur", "glass-marine", "glass-adsb", "glass-868"]
    assert level(glass["reach"], "marine") == level(glass["reach"], "adsb") == "likely"
    assert set(cat["texts"]) == {"strong", "height", "note", "places", "coated"}
    assert set(cat["texts"]["places"]) == {"indoors", "window", "outdoors", "roof", "unsaid"}
    assert catalogue("2")["version"] != cat["version"]  # another plan, another catalogue
    assert view["antennas"] == []
    a = receiver(view, "a")
    keys = (
        "antenna",
        "place",
        "tuner",
        "tuner_checked",
        "tunes_mhz",
        "reach_mhz",
        "reach",
        "tuned_mhz",
        "texts",
    )
    assert {k: a[k] for k in keys} == {
        "antenna": None,
        "place": None,
        "tuner": None,
        "tuner_checked": False,
        "tunes_mhz": [[24, 1766]],
        "reach_mhz": None,
        "reach": None,
        "tuned_mhz": None,
        "texts": None,
    }
    assert a["gains_db"] == list(R82XX.gains_db) and a["gains_db"][:2] == [0.9, 1.4]

    monkeypatch.setitem(sdr._tuners, "TEST0001", "R828D")
    monkeypatch.setitem(sdr._tuners, "TEST0003", "E4000")
    view = radio(node)
    assert receiver(view, "a")["tuner"] == "R828D" and receiver(view, "a")["tuner_checked"]
    c = receiver(view, "c")
    assert c["tuner"] == "E4000" and c["tunes_mhz"] == [[52, 1100], [1250, 2200]]
    assert c["gains_db"][0] == 1.5 and c["gains_db"][-1] == 42.0  # its own steps, above 0 dB


def test_antennas_are_made_changed_linked_and_deleted_on_the_page(node: Running) -> None:
    body = {"name": "On the balcony", "kind": "dipole", "size_cm": 52, "place": "outdoors"}
    status, made = node.call("POST", "/api/manage/radio/antennas", body)
    assert status == 200, made
    antenna = made["antenna"]
    assert {
        k: antenna[k]
        for k in (
            "id",
            "name",
            "kind",
            "size_cm",
            "place",
            "chargers_near",
            "filtered",
            "range_mhz",
            "coated_glass",
            "receivers",
            "origin",
        )
    } == {
        "id": "on-the-balcony",
        "name": "On the balcony",
        "kind": "dipole",
        "size_cm": 52,
        "place": "outdoors",
        "chargers_near": False,
        "filtered": None,
        "range_mhz": None,
        "coated_glass": False,
        "receivers": [],
        "origin": "page",
    }
    assert any(lo < 145 < hi for lo, hi in antenna["suits_mhz"])  # 52 cm an arm: 2 m
    assert [r["band"] for r in antenna["reach"]] == [b.id for b in BANDS]
    assert level(antenna["reach"], "2m") == "likely" and set(antenna["texts"]) == TEXTS
    assert antenna["texts"]["place"].startswith("Outside, no walls") and antenna["size_known"]
    status, other = node.call("POST", "/api/manage/radio/antennas", {"kind": "fm"})
    assert status == 200 and other["antenna"]["id"] == "fm" and other["antenna"]["name"] is None
    again = node.call(
        "POST", "/api/manage/radio/antennas", {"name": "On the balcony", "kind": "whip"}
    )[1]
    assert again["antenna"]["id"] == "on-the-balcony-2"
    for bad, code in (
        ({"kind": "umbrella"}, "kind"),
        ({"kind": "fm", "size_cm": 70}, "size"),
        ({"kind": "rod", "size_cm": 300}, "size"),
    ):
        status, err = node.call("POST", "/api/manage/radio/antennas", bad)
        assert status == 400 and err["code"] == code, err

    # One antenna, two receivers (a splitter): both get the same reach.
    for rid in ("a", "b"):
        status, rx = node.call(
            "POST", f"/api/manage/receivers/{rid}", {"antenna": "on-the-balcony"}
        )
        assert status == 200 and rx["antenna"] == "on-the-balcony", rx
    view = radio(node)
    a, b, c = (receiver(view, x) for x in "abc")
    assert a["antenna"] == b["antenna"] == "on-the-balcony" and c["antenna"] is None
    assert a["reach_mhz"] == b["reach_mhz"] and a["reach"] == b["reach"] == antenna["reach"]
    assert any(x["lo"] < 145 < x["hi"] and x["fit"] == "suits" for x in a["reach_mhz"])
    assert a["tuned_mhz"] == antenna["tuned_mhz"] and a["place"] == "outdoors"
    assert c["reach_mhz"] is None and c["reach"] is None
    assert next(x for x in view["antennas"] if x["id"] == "on-the-balcony")["receivers"] == [
        "a",
        "b",
    ]
    status, err = node.call("POST", "/api/manage/receivers/c", {"antenna": "nope"})
    assert status == 400 and err["code"] == "unknown_antenna"

    # A change keeps its id; a size it no longer takes goes with the kind.
    status, changed = node.call(
        "POST",
        "/api/manage/radio/antennas/on-the-balcony",
        {"kind": "discone", "chargers_near": True},
    )
    assert status == 200, changed
    assert changed["antenna"]["kind"] == "discone" and changed["antenna"]["size_cm"] is None
    assert changed["antenna"]["chargers_near"] and changed["antenna"]["receivers"] == ["a", "b"]
    status, changed = node.call(
        "POST", "/api/manage/radio/antennas/on-the-balcony", {"kind": "rod"}
    )
    assert changed["antenna"]["size_cm"] == 75  # its kind's usual size
    status, err = node.call("POST", "/api/manage/radio/antennas/on-the-balcony", {"size_cm": 500})
    assert status == 400 and err["code"] == "size"
    # Moved indoors, the thin bands go down a level and FM stays.
    moved = node.call(
        "POST", "/api/manage/radio/antennas/on-the-balcony", {"place": "indoors", "size_cm": 52}
    )[1]["antenna"]
    assert level(moved["reach"], "2m") == "possible" and level(moved["reach"], "fm") == "likely"
    # A filter said of a 1090 MHz rod goes when it becomes a kind with none.
    node.call(
        "POST", "/api/manage/radio/antennas/on-the-balcony", {"kind": "a1090", "filtered": True}
    )
    status, changed = node.call("POST", "/api/manage/radio/antennas/on-the-balcony", {"kind": "fm"})
    assert status == 200 and changed["antenna"]["filtered"] is None
    assert node.call("POST", "/api/manage/radio/antennas/nope", {"name": "x"})[0] == 404

    saved = tomllib.loads(node.app.settings.path.read_text())
    assert saved["radio"]["receiver"] == {
        "a": {"antenna": "on-the-balcony"},
        "b": {"antenna": "on-the-balcony"},
    }
    assert [x["id"] for x in saved["antenna"]] == ["on-the-balcony", "fm", "on-the-balcony-2"]

    # Unlinking one; deleting the antenna unlinks the rest.
    assert node.call("POST", "/api/manage/receivers/a", {"antenna": None})[1]["antenna"] is None
    status, gone = node.call("DELETE", "/api/manage/radio/antennas/on-the-balcony")
    assert (status, gone) == (200, {"unlinked": ["b"]})
    view = radio(node)
    assert all(receiver(view, x)["antenna"] is None for x in "abc")
    assert [x["id"] for x in view["antennas"]] == ["fm", "on-the-balcony-2"]
    assert node.call("DELETE", "/api/manage/radio/antennas/on-the-balcony")[0] == 404


def test_linking_an_antenna_retunes_and_restarts_nothing(
    sky: Path,  # noqa: F811 (the fixture, imported above)
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = radio_app(tmp_path, stations(), ["valley", "hill"])
    try:
        wait_for(lambda: r.app.running() == {"valley", "hill"})
        wait_for(lambda: receiver(radio(r), "a")["tuner_checked"])  # its first open said it
        assert receiver(radio(r), "a")["tuner"] == "R828D"  # as the stand-in says
        spawned = len(sky.read_text().splitlines())
        live = {sid: r.app.pipeline._live[sid].source for sid in ("valley", "hill")}

        def no(*a: object, **k: object) -> None:
            raise AssertionError("a link reloaded or reconciled")

        monkeypatch.setattr(r.app, "_reload", no)
        monkeypatch.setattr(r.app.keeper, "reconcile", no)
        made = r.call("POST", "/api/manage/radio/antennas", {"kind": "fm"})[1]["antenna"]
        status, rx = r.call("POST", "/api/manage/receivers/a", {"antenna": made["id"]})
        assert status == 200 and rx["antenna"] == "fm"
        assert r.call("POST", "/api/manage/receivers/a", {"antenna": None})[0] == 200
        assert r.app.running() == {"valley", "hill"}
        assert {sid: r.app.pipeline._live[sid].source for sid in live} == live
        assert len(sky.read_text().splitlines()) == spawned  # rtl_sdr never started again
        assert r.app.config.devices[0].center_hz == 92_000_000
    finally:
        r.close()


def test_tuning_outside_what_the_antenna_is_made_for_is_allowed(node: Running) -> None:
    node.call("POST", "/api/manage/radio/antennas", {"kind": "fm"})
    assert node.call("POST", "/api/manage/receivers/b", {"antenna": "fm"})[0] == 200
    reach_b = receiver(radio(node), "b")["reach_mhz"]
    assert not any(x["lo"] <= 446 <= x["hi"] for x in reach_b)  # FM wire: nothing at 446 MHz
    body = {"device": "b", "mhz": 446.00625, "language": "es-ES", "acknowledge": True}
    status, st = node.call("POST", "/api/manage/radio/tune", body)
    assert status == 200, st


def test_the_picker_previews_an_antenna_before_it_is_saved(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = "/api/manage/radio/antenna_reach"
    status, out = node.call("GET", f"{path}?kind=rod&size_cm=52&place=indoors")
    assert status == 200, out
    assert set(out) == {"antenna", "reach", "tuned_mhz", "texts"} and "id" not in out["antenna"]
    assert out["antenna"]["size_cm"] == 52 and out["antenna"]["place"] == "indoors"
    assert out["antenna"]["size_known"] and set(out["texts"]) == TEXTS
    whip = node.call("GET", f"{path}?kind=whip")[1]  # no length said: none taken
    assert whip["antenna"]["size_cm"] is None and whip["antenna"]["size_known"] is False
    assert whip["tuned_mhz"] == [] and level(whip["reach"], "2m") == "possible"
    assert level(out["reach"], "2m") == "possible" and level(out["reach"], "fm") == "likely"
    assert out["reach"] == build(
        {"id": "x", "kind": "rod", "size_cm": 52, "place": "indoors"}
    ).reach(BANDS)
    plain = node.call("GET", f"{path}?kind=a1090")[1]
    deaf = node.call("GET", f"{path}?kind=a1090&filtered=true")[1]
    assert level(plain["reach"], "fm") == "possible" and level(deaf["reach"], "fm") == "unlikely"
    lpda = node.call("GET", f"{path}?kind=lpda&range_mhz=850-6500")[1]
    assert lpda["antenna"]["range_mhz"] == [850, 6500] and level(lpda["reach"], "adsb") == "likely"
    coated = node.call("GET", f"{path}?kind=rod&size_cm=52&place=window&coated_glass=true")[1]
    assert level(coated["reach"], "2m") == "unlikely"
    # On a receiver's own tuner: the E4000's gap is left out of where it is tuned.
    monkeypatch.setitem(sdr._tuners, "TEST0003", "E4000")
    gap = node.call("GET", f"{path}?kind=discone&receiver=c")[1]
    assert not any(x["lo"] < 1200 < x["hi"] for x in gap["tuned_mhz"])
    assert any(
        x["lo"] < 1200 < x["hi"] for x in node.call("GET", f"{path}?kind=discone")[1]["tuned_mhz"]
    )
    for query, code in (
        ("kind=umbrella", "kind"),
        ("kind=rod&size_cm=long", "size"),
        ("kind=rod&size_cm=500", "size"),
        ("kind=rod&place=attic", "place"),
        ("kind=a1090&filtered=perhaps", "filtered"),
        ("kind=rod&filtered=true", "filtered"),
        ("kind=lpda&range_mhz=wide", "range"),
        ("kind=rod&range_mhz=400-1000", "range"),
    ):
        status, err = node.call("GET", f"{path}?{query}")
        assert status == 400 and err["code"] == code, (query, err)
    assert node.call("GET", f"{path}?kind=rod&receiver=nope")[0] == 404


# -- in the stations file -------------------------------------------------------------------------


def test_a_printed_range_is_written_to_the_hertz_and_the_usual_ones_as_before(
    node: Running,
) -> None:
    """Frequencies are written one way (``bandplan.mhz_text``): the ranges printed on antennas
    read as they always did, and one given to the hertz keeps its last digits."""
    read = token(node, "read")

    def made_for(query: str) -> str:
        status, out, _ = call(node, "GET", f"/radio/antenna_reach?{query}", read)
        assert status == 200, out
        return out["texts"]["tuned"]

    assert made_for("kind=lpda&range_mhz=87.5-108") == "Made for 87.5\u2013108 MHz."
    assert "(such as 470\u2013790, 400\u20131000 or 850\u20136500 MHz)" in made_for("kind=lpda")
    near = made_for("kind=lpda&range_mhz=446.00625-446.19375")
    assert near == "Made for 446.00625\u2013446.19375 MHz.", near


def test_the_stations_file_may_hold_antennas_and_links_and_the_page_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)
    roof = {"id": "roof", "name": "On the roof", "kind": "discone", "place": "roof"}
    links = {"a": {"antenna": "roof"}, "c": {"antenna": "roof"}}
    raw = file_with(antenna=[roof], radio={"receiver": links})
    r = Running(make_app(tmp_path, stations=raw))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    try:
        view = radio(r)
        [roof] = view["antennas"]
        assert roof["origin"] == "file" and roof["receivers"] == ["a", "c"]
        assert receiver(view, "c")["reach_mhz"][0] == {"lo": 25, "hi": 100, "fit": "weak"}
        assert receiver(view, "c")["place"] == "roof"
        # The page's word over the file's: none on C, and the roof antenna renamed.
        assert r.call("POST", "/api/manage/receivers/c", {"antenna": None})[0] == 200
        status, changed = r.call("POST", "/api/manage/radio/antennas/roof", {"name": "Up top"})
        assert status == 200 and changed["antenna"]["name"] == "Up top"
        view = radio(r)
        assert receiver(view, "c")["antenna"] is None and receiver(view, "a")["antenna"] == "roof"
        assert view["antennas"][0]["name"] == "Up top" and view["antennas"][0]["origin"] == "file"
        saved = tomllib.loads(r.app.settings.path.read_text())
        assert saved["radio"]["receiver"] == {"c": {"antenna": ""}}  # "": none, over the file
        # Back to the file's link: nothing of the page's is left for it.
        assert r.call("POST", "/api/manage/receivers/c", {"antenna": "roof"})[0] == 200
        assert "receiver" not in tomllib.loads(r.app.settings.path.read_text()).get("radio", {})
        status, err = r.call("DELETE", "/api/manage/radio/antennas/roof")
        assert status == 400 and "stations.toml" in err["error"]
        # A page antenna on A, over the file's link: deleting it leaves A with none.
        r.call("POST", "/api/manage/radio/antennas", {"name": "Spare", "kind": "whip"})
        assert r.call("POST", "/api/manage/receivers/a", {"antenna": "spare"})[0] == 200
        assert r.call("DELETE", "/api/manage/radio/antennas/spare")[1] == {"unlinked": ["a"]}
        assert receiver(radio(r), "a")["antenna"] is None
    finally:
        r.close()


@pytest.mark.parametrize(
    ("more", "words"),
    [
        ({"antenna": [{"id": "x", "kind": "umbrella"}]}, "no kind of antenna 'umbrella'"),
        (
            {"antenna": [{"id": "x", "kind": "fm"}, {"id": "x", "kind": "whip"}]},
            "duplicate antenna id 'x'",
        ),
        ({"radio": {"receiver": {"a": {"antenna": "nope"}}}}, "no [[antenna]] with id 'nope'"),
        (
            {
                "antenna": [{"id": "x", "kind": "fm"}],
                "radio": {"receiver": {"z": {"antenna": "x"}}},
            },
            "no [[device]] with id 'z'",
        ),
        (
            {
                "antenna": [{"id": "x", "kind": "fm"}],
                "radio": {"receiver": {"a": {"antenna": "x", "gain": 3}}},
            },
            "takes antenna only",
        ),
    ],
)
def test_a_broken_antenna_in_the_stations_file_stops_the_load(more: dict, words: str) -> None:
    with pytest.raises(ConfigError, match=None) as e:
        parse_stations(file_with(**more), Path("stations.toml"))
    assert words in str(e.value)


# -- placing receivers by their antennas (radio/cover.py) -----------------------------------------


def ranges_of(**linked: str | None) -> dict:
    """Each receiver's antenna's ranges as cover takes them, from antennas of these kinds."""
    from wavescribe.radio.antennas import Setup

    made = {k: build({"id": k, "kind": k}) for k in {v for v in linked.values() if v}}
    links = {r: k for r, k in linked.items() if k}
    return Setup(made, dict.fromkeys(made, "page"), links).ranges(linked)


def placed(c) -> dict[str, list[str]]:
    return {p.receiver: p.channels for p in c.placements}


def test_two_receivers_with_different_antennas_get_the_band_that_suits_each() -> None:
    from wavescribe.radio.cover import cover
    from wavescribe.radio.writer import Kept, Receiver

    ham = Kept("ham", (145_500_000,), "nfm")
    fm = Kept("fm", (98_000_000,), "wfm")
    rs = [Receiver("a", 92_000_000), Receiver("b", 446_100_000)]
    assert placed(cover([ham, fm], rs)) == {"a": ["ham"], "b": ["fm"]}  # in order, as before
    c = cover([ham, fm], rs, antennas=ranges_of(a="fm", b="glass-amateur"))
    assert placed(c) == {"a": ["fm"], "b": ["ham"]}
    assert all(p.reason is None and p.better is None for p in c.placements)


def test_a_receiver_with_no_antenna_is_used_last_and_named() -> None:
    from wavescribe.radio.cover import NO_ANTENNA, cover
    from wavescribe.radio.writer import Kept, Receiver

    fm = Kept("fm", (98_000_000,), "wfm")
    ham = Kept("ham", (145_500_000,), "nfm")
    rs = [Receiver("a", 92_000_000), Receiver("b", 446_100_000)]
    c = cover([fm], rs, antennas=ranges_of(a=None, b="fm"))
    assert placed(c) == {"b": ["fm"]} and c.placements[0].reason is None
    c = cover([fm, ham], rs, antennas=ranges_of(a=None, b="fm"))
    assert placed(c) == {"b": ["fm"], "a": ["ham"]}
    by = {p.receiver: p for p in c.placements}
    assert by["a"].reason == NO_ANTENNA and by["b"].reason is None


def test_a_receiver_whose_antenna_isnt_made_for_the_band_names_one_whose_is() -> None:
    from wavescribe.radio.cover import ANTENNA_UNSUITED, cover
    from wavescribe.radio.writer import Kept, Receiver

    ham = Kept("ham", (145_500_000,), "nfm")
    busy = Kept("busy", (430_500_000,), "nfm")  # written by B, which stays where it is
    rs = [Receiver("a", 92_000_000), Receiver("b", 430_250_000)]
    c = cover([ham], rs, kept=[busy], antennas=ranges_of(a="yagi", b="glass-amateur"))
    [p] = c.placements
    assert (p.receiver, p.reason, p.better) == ("a", ANTENNA_UNSUITED, "b")
