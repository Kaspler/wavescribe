# SPDX-License-Identifier: Apache-2.0
"""The home's languages, never picked for the person: chosen on the page (or in the stations
file's ``[defaults]``), they fill the stations that name none and are what summaries and rule
reasons are written in. While none is chosen, what needs one asks for it, or keeps the original
words."""

from __future__ import annotations

import tomllib
from pathlib import Path

import tests.support.app as harness
from tests.alerts.test_digest import stocked
from tests.pipeline.test_pipeline import ENTRY
from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from tests.web.test_digest_web import Serving, post
from wavescribe.registry import ModelRegistry

STATION = {"stream": "http://example.test/uno", "language": "es-ES"}


def stations(r: Running) -> dict[str, list[str]]:
    return {
        s["id"]: s["translate_to"] for s in r.call("GET", "/api/manage/stations")[1]["stations"]
    }


def test_the_homes_languages_are_chosen_once_and_fill_the_stations_that_name_none(
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path, stations={}))
    try:
        unset = {"state": "unset", "translate_to": [], "source": None, "following": []}
        assert r.call("GET", "/api/manage/home-language") == (200, unset)
        # Named with no languages (as `stations add --url` adds one): its own words, for now.
        assert r.call("POST", "/api/manage/stations", {"name": "Uno", **STATION})[0] == 200
        r.call("POST", "/api/manage/stations", {"name": "Dos", **STATION, "translate_to": ["de"]})
        r.call("POST", "/api/manage/stations", {"name": "Tres", **STATION, "translate_to": []})
        assert stations(r) == {"uno": [], "dos": ["de"], "tres": []}
        # What a change takes along, said before it is made.
        assert r.call("GET", "/api/manage/home-language")[1]["following"] == ["Uno"]

        status, home = r.call(
            "POST", "/api/manage/home-language", {"translate_to": ["fr", "uk", "fr"]}
        )
        assert (status, home) == (
            200,
            {"state": "set", "translate_to": ["fr", "uk"], "source": "page", "following": ["Uno"]},
        )
        # The one that named none follows; one that chose, languages or none, doesn't change.
        assert stations(r) == {"uno": ["fr", "uk"], "dos": ["de"], "tres": []}
        defaults = r.call("GET", "/api/manage/stations")[1]["defaults"]
        assert (defaults["translate_to"], defaults["translate_state"]) == (["fr", "uk"], "set")

        # None, the original words only, is a choice of its own: kept over a restart, though
        # ui.toml leaves empty lists out.
        status, home = r.call("POST", "/api/manage/home-language", {"translate_to": []})
        assert home == {"state": "none", "translate_to": [], "source": "page", "following": ["Uno"]}
        saved = tomllib.loads((tmp_path / "node" / "ui.toml").read_text())
        assert saved["home"] == {"translate": False}
        assert stations(r)["uno"] == []
        assert r.call("GET", "/api/manage/radio")[1]["defaults"]["translate_state"] == "none"

        status, err = r.call("POST", "/api/manage/home-language", {"translate_to": ["not one"]})
        assert status == 400 and (err["code"], err["field"]) == ("bad_language", "translate_to")
        assert r.call("POST", "/api/manage/home-language", {"translate_to": "fr"})[0] == 400
    finally:
        r.close()


def test_a_station_follows_the_home_unless_it_was_given_its_own_and_can_follow_again(
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path, stations={}))
    try:
        r.call("POST", "/api/manage/home-language", {"translate_to": []})  # first: None
        r.call("POST", "/api/manage/stations", {"name": "Uno", **STATION})  # the home's
        r.call("POST", "/api/manage/stations", {"name": "Dos", **STATION, "translate_to": []})

        def follows() -> dict[str, bool]:
            view = r.call("GET", "/api/manage/stations")[1]["stations"]
            return {s["id"]: s["follows_home"] for s in view}

        assert follows() == {"uno": True, "dos": False}
        # A running station takes its new languages in place (pipeline.update_station, which
        # test_pipeline checks): what the reload hands it is what is checked here.
        handed: list[tuple[str, tuple[str, ...]]] = []
        update = r.app.pipeline.update_station

        def record(station, *args):
            handed.append((station.id, tuple(station.translate_to)))
            return update(station, *args)

        r.app.pipeline.update_station = record  # type: ignore[method-assign]
        # Translate into French, later: the one that follows takes it.
        r.call("POST", "/api/manage/home-language", {"translate_to": ["fr"]})
        assert stations(r) == {"uno": ["fr"], "dos": []}
        assert ("uno", ("fr",)) in handed and not any(sid == "dos" for sid, _ in handed)
        # Its own languages, then the home's again.
        assert r.call("POST", "/api/manage/stations/dos", {"translate_to": None})[0] == 200
        assert follows() == {"uno": True, "dos": True} and stations(r)["dos"] == ["fr"]
        r.call("POST", "/api/manage/stations/uno", {"translate_to": ["de"]})
        assert follows()["uno"] is False and handed[-1] == ("uno", ("de",))
        r.call("POST", "/api/manage/home-language", {"translate_to": ["it"]})
        assert stations(r) == {"uno": ["de"], "dos": ["it"]}  # its own stays its own
    finally:
        r.close()


def test_a_language_chosen_with_no_translation_model_says_where_to_get_one(
    tmp_path: Path,
) -> None:
    def no_translator(root: Path) -> ModelRegistry:
        reg = ModelRegistry([ENTRY], {"vad": ["m"], "asr": ["m"]}, models_dir=root / "models")
        (root / "models" / "m").mkdir(parents=True)
        (root / "models" / "m" / "x").write_bytes(b"")
        return reg

    r = Running(make_app(tmp_path, stations={}, models=no_translator))
    try:
        r.call("POST", "/api/manage/stations", {"name": "Uno", **STATION})
        r.call("POST", "/api/manage/home-language", {"translate_to": ["fr"]})
        [uno] = r.call("GET", "/api/manage/stations")[1]["stations"]
        assert uno["translate_to"] == ["fr"] and uno["translate_to_missing"] == ["fr"]
        assert uno["reason"].startswith(
            "Not translated into French until a translation model is downloaded: Settings → "
            "Languages (or"
        )
        r.call("POST", "/api/manage/home-language", {"translate_to": []})
        [uno] = r.call("GET", "/api/manage/stations")[1]["stations"]
        assert uno["translate_to_missing"] == [] and uno["reason"] is None
    finally:
        r.close()


TRY = "/api/v1/rules/try"


def test_rules_are_tried_only_in_a_language_given(tmp_path: Path) -> None:
    r = Running(make_app(tmp_path))
    try:
        # as the page asks it, with the language picked, here none
        status, err = r.call("POST", TRY, {"text": "Corte de água", "language": ""})
        assert status == 409 and (err["code"], err["field"]) == ("no_language", "language")
        assert err["error"].startswith("language is needed")
        status, err = r.call("POST", TRY, {"text": "Corte de água"})
        assert (status, err["code"]) == (400, "bad_request") and "body.language" in err["error"]
        tried = r.call("POST", TRY, {"text": "Corte de água", "language": "pt"})
        assert tried[0] == 200
    finally:
        r.close()


def test_a_digest_in_no_language_is_asked_for_one(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    web = Serving(store, home=lambda: None)
    try:
        status, out = post(web.node, {"minutes": 60})
        assert status == 400 and (out["code"], out["field"]) == ("no_language", "language")
        assert web.llm.prompts == []
        assert post(web.node, {"minutes": 60, "language": "uk"})[0] == 200
    finally:
        web.close()
        store.close()


NOTIFY_FR = """
[delivery]
notify_language = "fr"
translation_wait_s = 1
[actions]
high = ["notify", "log"]
"""


def test_notifications_in_the_original_words_are_a_choice_over_the_files(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(harness, "ALERTS", NOTIFY_FR)
    r = Running(make_app(tmp_path))
    try:
        assert r.call("GET", "/api/manage/rules")[1]["delivery"]["notify_language"] == "fr"
        status, view = r.call(
            "POST", "/api/v1/alerts/settings", {"delivery": {"notify_language": ""}}
        )
        assert status == 200 and view["delivery"]["notify_language"] is None
        assert r.app.alerter.config.notify_language is None  # no reader meets ""
        saved = tomllib.loads((tmp_path / "node" / "ui.toml").read_text())
        assert saved["alerts"]["delivery"]["notify_language"] == ""  # the choice, kept
        r.call("POST", "/api/v1/alerts/settings", {"delivery": {"notify_language": "de"}})
        assert r.app.alerter.config.notify_language == "de"
    finally:
        r.close()


SCHEDULE = """
[delivery]
translation_wait_s = 1
[actions]
high = ["log"]
[digest]
every_minutes = 60
"""


def test_a_schedule_in_no_language_waits_for_one_and_says_so(tmp_path: Path, monkeypatch) -> None:
    # Neither the notifications nor the home have a language: it doesn't run in one picked,
    # and Wavescribe still starts.
    monkeypatch.setattr(harness, "ALERTS", SCHEDULE)
    r = Running(make_app(tmp_path, stations={}))
    try:
        view = r.call("GET", "/api/v1/digest/schedule")[1]
        assert view["needs_language"] and not view["running"] and view["language"] is None
        assert view["error_code"] == "no_language"
        status, err = r.call("POST", "/api/v1/digest/schedule", {"every_minutes": 30})
        assert status == 409 and (err["code"], err["field"]) == ("no_language", "language")

        r.call("POST", "/api/manage/home-language", {"translate_to": ["de"]})
        view = r.call("GET", "/api/v1/digest/schedule")[1]
        assert view["running"] and not view["needs_language"] and view["language"] == "de"
        assert view["error"] is None
        status, view = r.call("POST", "/api/v1/digest/schedule", {"every_minutes": 30})
        assert status == 200 and view["schedule"]["language"] == "de"
        wait_for(lambda: r.app.digests is not None)
    finally:
        r.close()
