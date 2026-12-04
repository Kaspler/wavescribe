# SPDX-License-Identifier: Apache-2.0
"""The first run: goals, steps, where the person is, the kinds of radio, whether it is ready
with no internet, and the downloads in order. Nothing is detected by sending anything, nothing
is chosen for the person, and nothing confirms a kind of radio."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.support import v1
from tests.support.app import Running, make_app
from tests.support.commands import held, run
from tests.support.models import MAC_16, SPEC, models
from tests.support.wait import wait_for
from wavescribe import downloads, modelfetch, platform, setup
from wavescribe.catalog import models as cat
from wavescribe.radio import bandplan
from wavescribe.registry import ModelError
from wavescribe.sources import sdr

REAL_ZONE_COUNTRY, REAL_MAC_LANGUAGES = bandplan.zone_country, setup.mac_languages
REAL_SYSTEM_COUNTRY = bandplan.system_country


@pytest.fixture(autouse=True)
def _this_mac(monkeypatch) -> None:
    """A fixed machine, no dongle and no preferred language read from the Mac the tests run on
    (no time zone and the region setting DE are conftest's)."""
    monkeypatch.setattr(cat, "machine", lambda: MAC_16)
    monkeypatch.setattr(sdr, "list_dongles", lambda *a, **k: [])
    monkeypatch.setattr(setup, "mac_languages", lambda: [])


def mac_set_to(monkeypatch, zone: str | None, locale: str | None) -> None:
    """This Mac's time zone's country and region setting's, made up for a test."""
    monkeypatch.setattr(bandplan, "zone_country", lambda: zone)
    monkeypatch.setattr(bandplan, "system_country", lambda: locale)
    bandplan.assumed_country.cache_clear()
    bandplan.default_region.cache_clear()


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, stations={}, models=models()))
    yield r
    r.close()


def ok(r: Running, method: str, path: str, body: Any = None) -> Any:
    status, out = r.call(method, "/api/v1/setup" + path, body)
    assert status == 200, out
    return out


def by_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {i["id"]: i for i in items}


def test_the_journey_shows_steps_by_goal_and_skipping_changes_nothing_else(node: Running) -> None:
    before = node.app.settings.snapshot()
    j = ok(node, "GET", "")
    assert [s["id"] for s in j["steps"]] == list(setup.STEP_IDS)
    shown = [s["id"] for s in j["steps"] if s["shown"]]
    assert shown == ["terms", "intro", "where", "goals", "languages", "ready", "along_the_way"]
    assert j["next"] == "terms" and j["finished"] is None and j["first_screen"] is None
    assert j["terms"]["accepted"] is False and j["steps"][0]["skippable"] is False
    assert not any(g["chosen"] for g in j["goals"]) and j["country"] is None and not j["in_use"]
    assert not {"private", "digital"} & {g["id"] for g in j["goals"]}

    j = ok(node, "POST", "/goals", {"goals": ["alerts", "air_sea"]})
    assert [g["id"] for g in j["goals"] if g["chosen"]] == ["air_sea", "alerts"]
    assert {s["id"] for s in j["steps"] if s["shown"]} >= {"kinds", "equipment", "models", "alerts"}
    assert j["first_screen"] == "radio"
    j = ok(node, "POST", "/steps/intro", {"state": "done"})
    assert j["next"] == "terms"  # the terms are no step to pass by

    j = ok(node, "POST", "/skip")
    left = [s for s in j["steps"] if s["skippable"] and s["shown"]]
    assert all(s["state"] in ("done", "skipped") for s in left)
    # Skipping never accepts the notice and terms of use.
    assert j["steps"][0]["state"] is None and not j["terms"]["accepted"]
    assert j["finished"] is not None and j["next"] == "terms"
    after = node.app.settings.snapshot()
    assert {k: v for k, v in after.items() if k != "setup"} == before  # nothing else changed
    assert after["radio" if "radio" in after else "setup"] is not None
    assert ((after.get("radio") or {}).get("look_around") or {}).get("confirmed") in (None, [])

    j = ok(node, "POST", "/restart")
    assert j["finished"] is None and all(s["state"] is None for s in j["steps"])
    assert [g["id"] for g in j["goals"] if g["chosen"]] == ["air_sea", "alerts"]  # choices kept
    assert ok(node, "POST", "/goals", {"goals": []})["first_screen"] is None

    for path, body, refused in (  # a body that doesn't fit is the schema's 400
        ("/steps/nope", {"state": "done"}, (404, "not_found")),  # names no step
        ("/steps/intro", {"state": "maybe"}, (400, "bad_request")),
        ("/goals", {"goals": "fm_radio"}, (400, "bad_request")),
        ("/goals", {"goals": ["private_radio"]}, (400, "unknown_goal")),
        ("/steps/terms", {"state": "skipped"}, (409, "terms_step")),
    ):
        status, out = node.call("POST", "/api/v1/setup" + path, body)
        assert (status, out.get("code")) == refused, (path, out)


def test_the_country_is_chosen_never_detected_and_sets_the_band_plan(
    node: Running, monkeypatch
) -> None:
    w = ok(node, "GET", "/where")
    assert w["country"] is None
    assert w["suggestion"] == {
        "country": "DE",
        "name": "Germany",
        "from": "this Mac's region setting",
    }
    assert w["suggestions"] == [w["suggestion"]]
    assert w["notes"] == {
        "have": False,
        "guide": "radio#the-law-where-you-are",
        "words": setup.NO_NOTES,
    }
    assert setup.NO_NOTES == "We have no notes for this country: the general ones apply."
    codes = {c["code"] for c in w["countries"]}
    assert {"NZ", "PT", "JP", "BR"} <= codes and not {"EU", "ZZ", "UN", "001"} & codes
    assert node.app.settings.get("setup") is None  # a suggestion is never applied
    assert node.app.radio.region()[1] == "locale"

    mac_set_to(monkeypatch, "NZ", None)
    assert ok(node, "GET", "/where")["suggestion"]["from"] == "this Mac's time zone"
    assert ok(node, "GET", "/where?lang=fr")["suggestion"]["name"] == "Nouvelle-Zélande"

    for country, region in (("nz", "3"), ("JP", "jp"), ("BR", "2"), ("PT", "cept")):
        w = ok(node, "POST", "/where", {"country": country})
        assert (w["country"], w["region"], w["region_source"]) == (country.upper(), region, "page")
        assert w["suggestion"] is None and w["suggestions"] == [] and w["bands"]
    assert {b["class"] for b in w["bands"]} >= {"broadcast", "amateur", "utility", "private"}
    w = ok(node, "POST", "/where", {"country": None})
    assert w["country"] is None and w["region"] == "cept"  # the region stays as it was
    status, out = node.call("POST", "/api/v1/setup/where", {"country": "Atlantis"})
    assert (status, out["code"]) == (400, "bad_request")  # two letters, as the schema says
    status, out = node.call("POST", "/api/v1/setup/where", {"country": "XX"})
    assert (status, out["code"]) == (400, "bad_country")  # two letters, but no country


def test_each_kind_of_radio_says_its_rule_and_nothing_confirms_one(node: Running) -> None:
    k = ok(node, "GET", "/kinds")
    assert [x["id"] for x in k["kinds"]] == [
        "broadcast",
        "amateur",
        "utility",
        "digital",
        "private",
    ]  # private radio last
    kinds = by_id(k["kinds"])
    rules = [kinds[c]["rule"] for c in ("broadcast", "amateur", "utility", "digital", "private")]
    assert rules == ["open", "open", "asks_first", "cant_be_read", "asks_first"]
    assert kinds["digital"]["confirmable"] is False and kinds["digital"]["confirmed"] is None
    assert kinds["broadcast"]["confirmed"] is None
    assert kinds["utility"]["confirmed"] == {"listen": False, "stations": []}
    assert kinds["utility"]["asks"] == ["listen", "keep_more", "send_out"]
    assert kinds["broadcast"]["asks"] == [] and kinds["digital"]["asks"] == ["send_out"]
    assert kinds["utility"]["groups"] == ["aircraft", "ships"]
    assert kinds["utility"]["kept"] == {"text_days": 3, "audio": False, "export": False}
    assert "Nothing here is legal advice." in k["words"]
    assert k["notes"]["have"] is False

    # Choosing aircraft and boats, and skipping the whole journey, confirm nothing.
    ok(node, "POST", "/goals", {"goals": ["air_sea"]})
    ok(node, "POST", "/skip")
    assert by_id(ok(node, "GET", "/kinds")["kinds"])["utility"]["confirmed"]["listen"] is False
    # Choosing where to look around confirms nothing either; the person's own confirmation does.
    status, _ = node.call("POST", "/api/v1/radio/look_around", {"groups": ["aircraft"]})
    assert status == 200
    assert by_id(ok(node, "GET", "/kinds")["kinds"])["utility"]["confirmed"]["listen"] is False
    status, _ = node.call("POST", "/api/v1/radio/confirmations/utility/listen")
    assert status == 200
    assert by_id(ok(node, "GET", "/kinds")["kinds"])["utility"]["confirmed"]["listen"] is True


def test_ready_says_per_goal_what_is_missing_and_orders_the_downloads(
    node: Running, monkeypatch
) -> None:
    ok(node, "POST", "/languages", {"on_air": ["es"]})
    ok(node, "POST", "/goals", {"goals": ["internet_stations", "fm_radio", "translate"]})
    r = ok(node, "GET", "/ready")
    goals = by_id(r["goals"])
    assert r["nothing_installed"] is True and r["languages"]["planned"] == ["es"]
    assert goals["internet_stations"]["verdict"] == "needs_download"
    assert goals["internet_stations"]["words"] == (
        "Internet radio as text: needs 1.0 GB more: the speech detector, the music filter and "
        "the speech model for Spanish"
    )
    assert goals["fm_radio"]["verdict"] == "needs_receiver"
    assert goals["fm_radio"]["words"].startswith(
        "FM and medium-wave radio near you: needs a receiver, and 1.0 GB more"
    )
    # No language to read in is chosen for the person: the goal asks for one.
    assert goals["translate"]["verdict"] == "needs_choice"
    assert goals["translate"]["words"] == (
        "Translated into your languages: choose the languages you read first"
    )
    assert [(o["id"], o["batch"], o["unlocks"]) for o in r["order"]] == [
        ("vad-x", 0, []),
        ("gate-x", 0, []),
        ("speech-x", 1, ["internet_stations", "fm_radio"]),
    ]
    assert r["order"][2]["why"] == "turns speech into text for Spanish"
    first = r["first"]
    assert first["ids"] == ["vad-x", "gate-x", "speech-x"] and first["time"] is None
    assert first["words"] == (
        "The first 1.0 GB makes this work: Internet radio as text. With a "
        "receiver, also: FM and medium-wave radio near you."
    )
    assert [n["what"] for n in r["needs_internet"]] == ["internet_stations", "downloads"]
    assert r["receivers"] == {"set_up": [], "found": 0}

    # With the languages chosen, the translator comes after what makes the rest work.
    node.call("POST", "/api/v1/home-language", {"translate_to": ["en"]})
    r = ok(node, "GET", "/ready")
    assert [o["id"] for o in r["order"]] == ["vad-x", "gate-x", "speech-x", "writer-x"]
    assert r["order"][3]["unlocks"] == ["translate"]
    assert r["order"][3]["why"] == "translates into English"
    assert by_id(r["goals"])["translate"]["words"].endswith(
        "the speech detector, the music filter, the speech model for Spanish and the translator"
    )

    # A dongle plugged in, not set up yet, is said; a time only at a measured speed.
    monkeypatch.setattr(sdr, "list_dongles", lambda *a, **k: [{"serial": "77", "name": "x"}])
    fake = {
        "speech-x": {
            "state": "running",
            "bytes": 500_000_000,
            "total_bytes": 1_000_000_000,
            "speed": 2_000_000,
        }
    }
    monkeypatch.setattr(node.app.downloads, "status", lambda: fake)
    r = ok(node, "GET", "/ready")
    assert by_id(r["goals"])["fm_radio"]["words"].startswith(
        "FM and medium-wave radio near you: a receiver is plugged in; set it up"
    )
    assert r["order"][2]["state"] == "downloading" and r["receivers"]["found"] == 1
    assert r["first"]["time"]["seconds"] == round((6_300_000 + 500_000_000) / 2_000_000)
    assert r["first"]["time"]["words"] == "about 4 minutes at the 2.0 MB/s measured now"


def test_ready_offline_and_online_once_the_models_are_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(platform, "MACHINE", "computer")  # as it is called off a Mac
    r = Running(make_app(tmp_path, stations={}, models=models("vad-x", "gate-x", "whisper-x")))
    try:
        ok(r, "POST", "/languages", {"on_air": ["es"]})
        ok(r, "POST", "/goals", {"goals": ["internet_stations", "alerts", "air_sea"]})
        out = ok(r, "GET", "/ready")
        goals = by_id(out["goals"])
        assert goals["internet_stations"]["words"] == (
            "Internet radio as text: ready while the internet is up"
        )
        assert goals["alerts"]["verdict"] == "ready" and goals["air_sea"]["asks_first"] is True
        assert out["order"] == [] and out["first"] is None and out["nothing_installed"] is False
        status, body = r.call("POST", "/api/v1/setup/downloads", {})
        assert (status, body["code"]) == (409, "nothing_to_download")
        assert body["error"] == "Nothing to download: every model chosen is on this computer."
    finally:
        r.close()


def test_on_a_small_computer_what_it_cant_do_calls_it_a_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a machine that isn't a Mac, with 8 GB, the model that writes summaries doesn't fit:
    the goal and its job say so, and call the machine a computer."""
    monkeypatch.setattr(platform, "MACHINE", "computer")
    small = cat.Machine("a desktop", 8.0, None, 4, None, None, None, None)
    monkeypatch.setattr(cat, "machine", lambda: small)
    r = Running(make_app(tmp_path, stations={}, models=models("vad-x", "gate-x", "whisper-x")))
    try:
        ok(r, "POST", "/languages", {"on_air": ["es"]})
        assert r.call("POST", "/api/v1/home-language", {"translate_to": ["en"]})[0] == 200
        ok(r, "POST", "/goals", {"goals": ["summaries"]})
        out = ok(r, "GET", "/ready")
        said = (
            "Summaries and questions: this computer can't. This computer has 8 GB; the model that "
            "writes summaries and answers needs about 7.4 GB of the 2.0 GB Wavescribe may use."
        )
        goal, job = by_id(out["goals"])["summaries"], by_id(out["jobs"])["summaries"]
        assert (goal["verdict"], goal["words"]) == ("cant", said)
        assert (job["state"], job["words"]) == ("cant", said)
    finally:
        r.close()


def test_ready_reports_only_on_the_goals_chosen(node: Running, monkeypatch, capsys) -> None:
    """With no goal chosen the downloads step isn't shown, so Ready says nothing is missing and
    sends the person to no download, through the API and on the command line; once goals are
    chosen, it reports on those alone."""
    from wavescribe.agent import setup_cli
    from wavescribe.cli import main
    from wavescribe.invocation import typed

    control = v1.token(node, "control")

    def api(method: str, path: str, body: Any = None) -> Any:
        status, out, _ = v1.call(node, method, "/setup" + path, control, body)
        assert status == 200, out
        return out

    api("POST", "/languages", {"on_air": ["es"]})
    assert not by_id(api("GET", "")["steps"])["models"]["shown"]
    r = api("GET", "/ready")
    assert (r["goals"], r["jobs"], r["order"], r["first"]) == ([], [], [], None)
    assert r["nothing_installed"] is True and r["languages"]["planned"] == ["es"]
    monkeypatch.setattr(setup_cli, "server", lambda: None)
    monkeypatch.setattr(
        setup_cli, "ask", lambda _c, m, path, body=None: node.call(m, path, body)[1]
    )
    assert main(["setup", "ready"]) == 0
    [line] = capsys.readouterr().out.splitlines()  # no goal's words, no download to make
    assert typed("setup goals") in line

    api("POST", "/goals", {"goals": ["internet_stations", "alerts"]})
    r = api("GET", "/ready")
    assert [g["id"] for g in r["goals"]] == ["internet_stations", "alerts"]
    assert all(g["chosen"] for g in r["goals"])
    assert by_id(r["goals"])["internet_stations"]["verdict"] == "needs_download"
    assert {o["id"] for o in r["order"]} >= {"vad-x", "gate-x", "speech-x"}
    assert "summaries" not in by_id(r["jobs"]) and "translation" not in by_id(r["jobs"])


class FakeDownloads:
    """Downloads that end when told: what started, in which order, and a licence refusal."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.started: list[str] = []
        self.lock = threading.Lock()

    def start(self, model_id: str) -> dict[str, Any]:
        if model_id == "opt-in-x":
            raise ModelError("opt-in-x needs its licence accepted first")
        with self.lock:
            self.started.append(model_id)
            self.jobs[model_id] = {"model": model_id, "state": "running"}
        return dict(self.jobs[model_id])

    def end(self, model_id: str, state: str = "done") -> None:
        with self.lock:
            self.jobs[model_id]["state"] = state

    def status(self) -> dict[str, dict[str, Any]]:
        with self.lock:
            return {k: dict(v) for k, v in self.jobs.items()}

    def stop(self, model_id: str) -> dict[str, Any]:
        self.end(model_id, "stopped")
        return self.status()[model_id]


def test_the_queue_downloads_one_batch_after_another(monkeypatch) -> None:
    monkeypatch.setattr(setup.DownloadQueue, "POLL_S", 0.01)
    d = FakeDownloads()
    q = setup.DownloadQueue(d)  # type: ignore[arg-type]
    q.start([["vad-x", "gate-x"], ["opt-in-x"], ["speech-x"], ["writer-x"]])
    wait_for(lambda: d.started == ["vad-x", "gate-x"])  # the two small ones together
    with pytest.raises(setup.SetupError, match="already going"):
        q.start([["writer-x"]])
    d.end("vad-x")
    time.sleep(0.05)
    assert d.started == ["vad-x", "gate-x"]  # the next waits for the whole batch
    d.end("gate-x", "failed")
    wait_for(lambda: d.started[-1:] == ["speech-x"])
    s = q.status()
    assert s["refused"] == [
        {"model": "opt-in-x", "error": "opt-in-x needs its licence accepted first"}
    ]
    assert s["done"] == ["vad-x"] and s["failed"][0]["model"] == "gate-x"
    assert s["current"] == ["speech-x"]
    s = q.stop()
    assert s["state"] == "stopped" and "writer-x" not in d.started
    assert d.jobs["speech-x"]["state"] == "stopped"


def test_downloads_start_from_the_ready_order(node: Running, monkeypatch) -> None:
    started: list[str] = []

    def start(i: str) -> dict[str, Any]:
        started.append(i)
        return {"model": i, "state": "running"}

    monkeypatch.setattr(node.app.downloads, "start", start)
    monkeypatch.setattr(node.app.setup_downloads, "POLL_S", 0.01)
    ok(node, "POST", "/languages", {"on_air": ["es"]})
    ok(node, "POST", "/goals", {"goals": ["internet_stations"]})
    q = ok(node, "POST", "/downloads", {})
    assert q["batches"] == [["vad-x", "gate-x"], ["speech-x"]]
    wait_for(lambda: started == ["vad-x", "gate-x", "speech-x"])
    wait_for(lambda: node.call("GET", "/api/v1/setup/downloads")[1]["state"] == "done")
    q = ok(node, "POST", "/downloads", {"ids": ["speech-x", "gate-x"]})
    assert q["batches"] == [["gate-x"], ["speech-x"]]
    status, out = node.call("POST", "/api/v1/setup/downloads", {"ids": "speech-x"})
    assert (status, out["code"]) == (400, "bad_request")


def test_what_the_page_ticks_is_what_the_server_downloads(node: Running, monkeypatch) -> None:
    """Walked in order (the languages, then the goals), the first start's Downloads step ticks,
    as the page does (journey/words.ts, startPicks), each job's recommended model that isn't
    here and whose licence is settled; the server's own ready order downloads the same, the
    speech model included, not only the two helpers."""
    monkeypatch.setattr(node.app.downloads, "start", lambda i: {"model": i, "state": "running"})
    monkeypatch.setattr(node.app.setup_downloads, "POLL_S", 0.01)
    ok(node, "POST", "/languages", {"on_air": ["es"]})
    ok(node, "POST", "/goals", {"goals": ["internet_stations"]})
    jobs = ok(node, "GET", "/ready")["jobs"]
    ticked = {
        m["id"]
        for j in jobs
        if not j["declined"]
        for m in j["models"]
        if m["recommended"] and not m["installed"] and m["accepted"]
    }
    speech = next(j for j in jobs if j["id"] == "speech:es")
    assert [m["id"] for m in speech["models"] if m["recommended"]] == ["speech-x"]  # one of three
    batches = ok(node, "POST", "/downloads", {})["batches"]
    assert {i for b in batches for i in b} == ticked == {"vad-x", "gate-x", "speech-x"}


def test_languages_are_suggested_in_this_macs_order_never_chosen(
    node: Running, monkeypatch, capsys
) -> None:
    """Where they come from calls the machine what it is: here one that isn't a Mac, on the
    page's answer and on the command line, which asks this running Wavescribe."""
    import os

    from wavescribe import home
    from wavescribe.cli import main

    monkeypatch.setattr(platform, "MACHINE", "computer")
    monkeypatch.setattr(setup, "mac_languages", lambda: ["fr-CA", "sw"])
    v = ok(node, "GET", "/languages")
    assert v["on_air"] == {"state": "unset", "languages": [], "words": None}
    assert v["home"]["state"] == "unset"
    assert v["suggestion"] == {
        "from": "on this computer",
        "languages": [
            {"tag": "fr-CA", "name": "French (Canada)"},
            {"tag": "sw", "name": "Swahili"},
        ],
    }
    serving = {"url": node.url, "command": "serve", "pid": os.getpid()}
    monkeypatch.setattr(home, "running", lambda: serving)  # the home's lock file, as serve writes
    assert main(["setup", "languages"]) == 0
    out = capsys.readouterr().out
    assert "On this computer: French (Canada) (fr-CA), Swahili (sw)\n" in out
    v = ok(node, "POST", "/languages", {"on_air": ["sw", "sw", "fr"]})
    assert v["on_air"]["languages"] == ["sw", "fr"] and v["on_air"]["state"] == "set"
    status, out = node.call("POST", "/api/v1/setup/languages", {"on_air": ["sw_KE"]})
    assert (status, out["code"]) == (400, "bad_language")  # never a tag
    for bad, refused in (
        ([], (400, "bad_language")),
        ("maybe", (400, "bad_language")),
        (["sw", 3], (400, "bad_request")),  # not a string: the schema's
    ):
        status, out = node.call("POST", "/api/v1/setup/languages", {"on_air": bad})
        assert (status, out["code"]) == refused, bad
    # "I don't know yet" is an answer: the speech model that tells languages apart is planned.
    v = ok(node, "POST", "/languages", {"on_air": "detect"})
    assert v["on_air"]["state"] == "detect" and "faster and more accurate" in v["on_air"]["words"]
    ok(node, "POST", "/goals", {"goals": ["internet_stations"]})
    r = ok(node, "GET", "/ready")
    assert r["languages"]["planned"] == ["auto"] and r["languages"]["on_air"]["state"] == "detect"
    assert [j["id"] for j in r["jobs"]][:2] == ["listening", "speech:auto"]
    assert ok(node, "POST", "/languages", {"on_air": None})["on_air"]["state"] == "unset"


def test_the_time_zone_says_where_the_mac_is_before_its_region_setting(
    node: Running, monkeypatch, capsys, tmp_path: Path
) -> None:
    """A Region setting says how someone writes dates and money and stays after a move; the
    time zone says where the Mac is. Each is suggested, the time zone's first, and it is the
    one the band plan follows until a country is chosen; nothing is applied."""
    from tests.support.commands import held
    from wavescribe.cli import main

    zone = {"country": "JP", "name": "Japan", "from": "this Mac's time zone"}
    locale = {"country": "FR", "name": "France", "from": "this Mac's region setting"}

    def where() -> tuple[list[dict], dict | None, str, str]:
        """The suggestions, and the band plan the Radio tab shows and where it came from."""
        w = ok(node, "GET", "/where")
        status, radio = node.call("GET", "/api/manage/radio")
        assert status == 200 and radio["region_source"] == w["region_source"]
        return w["suggestions"], w["suggestion"], radio["region"], w["region_source"]

    # They differ (a Region setting of France on a Mac in Tokyo's time zone): both, the zone's
    # first, and the band plan is Japan's, said to come from the time zone.
    mac_set_to(monkeypatch, "JP", "FR")
    assert where() == ([zone, locale], zone, "jp", "zone")
    assert bandplan.region_text(bandplan.AUTO) == "Japan, from this Mac's time zone (JP)"
    assert node.app.settings.get("setup") is None  # suggested, never applied
    with held(tmp_path / "h", monkeypatch, url=f"{node.url}/"):  # as serve holds its home
        assert main(["setup", "where"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line.split(":")[0] for line in out[1:3]] == [
        "Suggested from this Mac's time zone",
        "Suggested from this Mac's region setting",
    ]
    (tmp_path / "empty").mkdir()
    monkeypatch.chdir(tmp_path / "empty")  # a home with no stations file
    assert main(["radio", "bands"]) == 0
    assert "band plan for region jp, from this Mac's time zone (JP);" in capsys.readouterr().out

    # They agree: one.
    mac_set_to(monkeypatch, "FR", "FR")
    assert where() == (
        [locale | {"from": "this Mac's time zone"}],
        locale | {"from": "this Mac's time zone"},
        "cept",
        "zone",
    )
    # Only one is known: that one, from where it came.
    mac_set_to(monkeypatch, None, "FR")
    assert where() == ([locale], locale, "cept", "locale")
    mac_set_to(monkeypatch, "JP", None)
    assert where() == ([zone], zone, "jp", "zone")
    # Neither: nothing suggested, and the band plan is said to come from no country.
    mac_set_to(monkeypatch, None, None)
    assert where() == ([], None, "1", "none")
    assert bandplan.region_text(bandplan.AUTO).endswith(", with no country known")
    # A country chosen wins over both, and nothing is suggested beside it.
    mac_set_to(monkeypatch, "JP", "FR")
    ok(node, "POST", "/where", {"country": "BR"})
    assert where() == ([], None, "2", "page")


def test_this_macs_settings_are_read_from_its_own_files(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    tab = tmp_path / "zone.tab"
    tab.write_text(
        "# comment\nNZ\t-3652+17446\tPacific/Auckland\nKE\t-0117+03649\tAfrica/Nairobi\n"
    )
    monkeypatch.setattr(bandplan, "ZONE_TAB", tab)
    monkeypatch.setenv("TZ", ":Pacific/Auckland")
    assert REAL_ZONE_COUNTRY() == "NZ"
    monkeypatch.setenv("TZ", "Mars/Olympus")
    assert REAL_ZONE_COUNTRY() is None
    # No TZ: what /etc/localtime points at, by its name under zoneinfo/.
    monkeypatch.delenv("TZ")
    localtime = tmp_path / "localtime"
    monkeypatch.setattr(bandplan, "LOCALTIME", localtime)
    assert REAL_ZONE_COUNTRY() is None  # no link there
    localtime.symlink_to(tmp_path / "db" / "zoneinfo" / "Africa" / "Nairobi")
    assert REAL_ZONE_COUNTRY() == "KE"
    localtime.unlink()
    localtime.symlink_to(tmp_path / "db" / "zoneinfo" / "Etc" / "Old-Link")
    assert REAL_ZONE_COUNTRY() is None  # a name zone.tab doesn't list: none, not a guess

    def run(cmd, *a, **k):
        return subprocess.CompletedProcess(cmd, 0, '(\n    "fr-CA",\n    sw,\n    "en"\n)\n', "")

    monkeypatch.setattr(subprocess, "run", run)
    assert REAL_MAC_LANGUAGES() == ["fr-CA", "sw", "en"]

    def region(cmd, *a, **k):
        return subprocess.CompletedProcess(cmd, 0, "en_NZ\n" if "AppleLocale" in cmd else "", "")

    monkeypatch.setattr(subprocess, "run", region)
    assert REAL_SYSTEM_COUNTRY() == "NZ"

    def missing(cmd, *a, **k):  # another system: no defaults to read them with
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "run", missing)
    monkeypatch.setenv("LC_ALL", "pt_BR.UTF-8")
    assert REAL_SYSTEM_COUNTRY() == "BR"
    monkeypatch.delenv("LC_ALL")
    monkeypatch.setenv("LANG", "sw_KE.UTF-8")
    assert REAL_MAC_LANGUAGES() == ["sw-KE"]


def test_a_job_declined_knowingly_is_said_and_left_out_of_the_downloads(
    node: Running, monkeypatch
) -> None:
    ok(node, "POST", "/languages", {"on_air": ["es"]})
    node.call("POST", "/api/v1/home-language", {"translate_to": ["en"]})
    ok(node, "POST", "/goals", {"goals": ["translate", "alerts", "summaries"]})
    r = ok(node, "GET", "/ready")
    jobs = by_id(r["jobs"])
    assert list(jobs) == ["listening", "speech:es", "translation", "rules_in_words", "summaries"]
    assert {j["source"] for j in r["jobs"]} == {"built_in"}
    # Only what works here: the assistant's jobs may run in a model program or online too.
    assert {j["id"]: j["sources"] for j in r["jobs"]} == {
        "listening": ["built_in"],
        "speech:es": ["built_in"],
        "translation": ["built_in"],
        "rules_in_words": ["built_in", "program", "online"],
        "summaries": ["built_in", "program", "online"],
    }
    assert [j["declinable"] for j in r["jobs"]] == [False, False, True, True, True]
    tr = jobs["translation"]
    assert tr["state"] == "needs_download" and tr["words"].startswith("Translation: needs 5.5 GB")
    assert [(m["id"], m["recommended"]) for m in tr["models"]] == [
        ("writer-x", True),
        ("words-x", False),
    ]
    assert [o["id"] for o in r["order"]] == ["vad-x", "gate-x", "speech-x", "writer-x"]

    j = ok(node, "POST", "/jobs/summaries", {"declined": True})
    assert j["declined"] == ["summaries"]
    r = ok(node, "GET", "/ready")
    summaries = by_id(r["goals"])["summaries"]
    assert summaries["verdict"] == "declined"
    assert summaries["words"] == "Summaries and questions: switched off by you: needs 6.5 GB"
    assert by_id(r["jobs"])["summaries"]["state"] == "declined"
    assert r["order"][-1]["id"] == "writer-x"  # still the translator's

    ok(node, "POST", "/jobs/translation", {"declined": True})
    ok(node, "POST", "/jobs/rules_in_words", {"declined": True})
    r = ok(node, "GET", "/ready")
    assert [o["id"] for o in r["order"]] == ["vad-x", "gate-x", "speech-x"]
    assert by_id(r["goals"])["translate"]["verdict"] == "declined"
    assert ok(node, "POST", "/jobs/translation", {"declined": False})["declined"] == [
        "rules_in_words",
        "summaries",
    ]
    for path, body, refused in (
        ("/jobs/speech", {"declined": True}, (404, "not_found")),  # can't be declined
        ("/jobs/summaries", {"declined": "yes"}, (400, "bad_request")),
    ):
        status, out = node.call("POST", "/api/v1/setup" + path, body)
        assert (status, out["code"]) == refused, path

    # A model chosen beside the recommended one is listed after them, not recommended.
    running = {"words-x": {"state": "running", "bytes": 1, "total_bytes": 10, "speed": None}}
    monkeypatch.setattr(node.app.downloads, "status", lambda: running)
    r = ok(node, "GET", "/ready")
    extra = r["order"][-1]
    assert (extra["id"], extra["recommended"], extra["state"]) == ("words-x", False, "downloading")
    assert all(o["recommended"] for o in r["order"][:-1])


def test_a_model_always_needed_of_a_kind_the_words_dont_know_is_named_as_it_is() -> None:
    from types import SimpleNamespace

    reg = SimpleNamespace(get=lambda _id: SimpleNamespace(capability="x"))
    plan = {
        "always": [{"id": "fake", "name": "Fake", "installed": True, "size_gb": 0.1}],
        "jobs": {"speech": [], "translation": None, "assistant": None},
    }
    [need] = setup._needs(plan, [], reg)["base"]
    assert (need.job, need.noun, need.installed) == ("x", "Fake", True)


def test_with_no_region_chosen_the_band_plans_line_names_every_region(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lines call the machine what it is: here one that isn't a Mac."""
    monkeypatch.setattr(platform, "MACHINE", "computer")
    assert node.app.radio.region()[0] == "auto"  # none chosen, none in the config
    r = ok(node, "GET", "/ready")
    lines = {x["what"]: x["words"] for x in r["on_this_mac"]}
    assert lines["band_plans"] == "The band plans for every region are on this computer."
    assert lines["guides"] == "The guides are on this computer: they open with no internet."
    node.app.radio.set_region("cept")
    r = ok(node, "GET", "/ready")
    [line] = [x["words"] for x in r["on_this_mac"] if x["what"] == "band_plans"]
    assert line == "The band plan for the CEPT countries (Europe) is on this computer."


def test_setup_refusals_are_said_in_the_command_words_not_routes(
    node: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """What the server says of a route or a request's body, the command says of itself and of
    what was typed; the terms' step points at the command that accepts them."""
    from wavescribe import home
    from wavescribe.cli import main
    from wavescribe.invocation import typed

    there = tmp_path / "home"
    there.mkdir()
    monkeypatch.chdir(there)
    monkeypatch.setenv("WAVESCRIBE_HOME", str(there))
    held = home.hold("serve")

    def said(*argv: str) -> str:
        assert main(["setup", *argv]) == 1
        err = capsys.readouterr().err
        assert "/api/" not in err and "body." not in err, err
        return err

    try:
        held.note(url=node.url + "/")
        assert "There is no step 'foo': `" in said("step", "foo", "done")
        assert f"accept them with `{typed('terms accept')}`" in said("step", "terms", "done")
        assert "There is no country 'NZL': " in said("where", "NZL")
        assert 'such as "NZ"' in said("where", "XX")  # the domain's own sentence
    finally:
        held.release()


def test_a_home_command_is_the_same_with_a_read_token_in_the_env(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A command that reaches only this home's own serve (``setup`` here) goes as the person on
    this machine and sends no token: one left in the environment, which ``jobs`` and
    ``follow`` do send, changes nothing it does."""
    from wavescribe import home
    from wavescribe.agent import TOKEN_ENV
    from wavescribe.cli import main

    node = Running(make_app(tmp_path))
    there = tmp_path / "home"
    there.mkdir()
    monkeypatch.chdir(there)
    monkeypatch.setenv("WAVESCRIBE_HOME", str(there))
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    held = home.hold("serve")
    try:
        held.note(url=node.url + "/")
        assert main(["setup", "goals", "alerts"]) == 0  # a change: control, as the person
        without = capsys.readouterr()
        monkeypatch.setenv(TOKEN_ENV, node.app.create_token("t", ["read"])["token"])
        assert main(["setup", "goals", "alerts"]) == 0
        assert capsys.readouterr() == without
    finally:
        held.release()
        node.close()


def test_setup_download_gets_what_the_choices_need_and_only_once(
    node: Running, tmp_path: Path, monkeypatch, capsys
) -> None:
    """``setup download`` on the command line, in a home whose serve is this one: each download
    a stand-in child process (no network) writing the model where it is kept."""
    kept = tmp_path / "node" / "models"
    writes = (
        "import sys, pathlib; f = pathlib.Path(sys.argv[1]); f.parent.mkdir(parents=True); "
        "f.touch()"
    )
    fetched: list[str] = []

    def fetch(mid: str) -> list[str]:
        fetched.append(mid)
        return [sys.executable, "-c", writes, str(kept / mid / mid)]

    monkeypatch.setattr(downloads, "fetch_command", fetch)
    monkeypatch.setattr(modelfetch, "free_bytes", lambda _path: 10**12)
    monkeypatch.setattr(node.app.setup_downloads, "POLL_S", 0.01)
    h = tmp_path / "h"

    def setup_(*argv: str) -> str:
        code, out, err = run(capsys, h, "setup", *argv)
        assert (code, err) == (0, ""), err
        return out

    def queue() -> dict[str, Any]:
        return node.call("GET", "/api/v1/setup/downloads")[1]

    with held(h, monkeypatch, url=f"{node.url}/"):
        setup_("languages", "--on-air", "es")
        setup_("goals", "internet_stations")
        said = setup_("download")
        assert said.startswith("Downloading, one after another: vad-x and gate-x then speech-x. ")
        wait_for(lambda: queue()["state"] == "done", what="the downloads didn't end")
        assert (queue()["done"], queue()["failed"]) == (["vad-x", "gate-x", "speech-x"], [])
        assert sorted(fetched) == ["gate-x", "speech-x", "vad-x"]  # nothing else the plan has
        assert {m for m in SPEC if (kept / m / m).exists()} == {"gate-x", "speech-x", "vad-x"}
        # Downloaded once: asked again, nothing is fetched.
        said = (
            f"wavescribe: Nothing to download: every model chosen is on this {platform.MACHINE}.\n"
        )
        assert run(capsys, h, "setup", "download") == (1, "", said)
    assert len(fetched) == 3
