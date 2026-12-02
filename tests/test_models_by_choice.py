# SPDX-License-Identifier: Apache-2.0
"""What Wavescribe offers to download is what the person's choices need, no more: a speech model
for each language written down, and a translator only once a language was chosen to translate
into (the home's, or a station's). Until then the translator is offered as optional, for what
else it does, and what needs it says so: rules described in words among them."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from wavescribe.catalog import models as cat
from wavescribe.registry import ModelEntry, ModelRegistry

# The machine is fixed, so that what fits doesn't depend on the one the tests run on.
MACHINE = cat.Machine("Apple M1 Max", 64.0, 32, 8, 2, "27.0.1", 400, 51.8)
SIZES = {"vad-x": 0.0023, "gate-x": 0.004, "speech-x": 2.34, "writer-x": 5.54, "words-x": 2.75}
BACKENDS = {"writer-x": "mlx-lm", "words-x": "ctranslate2-madlad"}
CAPS = {
    "vad-x": "vad",
    "gate-x": "gate",
    "speech-x": "asr",
    "writer-x": "translate",
    "words-x": "translate",
}
CHAINS = {
    "vad": ["vad-x"],
    "gate": ["gate-x"],
    "asr": ["speech-x"],
    "translate": ["writer-x", "words-x"],
}
STREAM = {"stream": "http://example.test/uno", "language": "es-ES"}


def models(*installed: str):
    """A registry like the real one in shape (a writing translator first, one that only
    translates next), with ``installed`` on disk; nothing is ever downloaded."""

    def make(root: Path) -> ModelRegistry:
        entries = [
            ModelEntry(
                i,
                CAPS[i],
                BACKENDS.get(i, "fake"),
                f"url:{i}",
                "u",
                "MIT",
                "u",
                "default",
                False,
                ("*",),
                "",
                size_gb=SIZES[i],
                name=i.title(),
            )
            for i in SIZES
        ]
        reg = ModelRegistry(entries, CHAINS, models_dir=root / "models")
        for i in installed:
            (root / "models" / i).mkdir(parents=True)
            (root / "models" / i / i).write_bytes(b"")
        return reg

    return make


@pytest.fixture(autouse=True)
def same_machine(monkeypatch) -> None:
    monkeypatch.setattr(cat, "machine", lambda: MACHINE)


def offered(r: Running) -> tuple[dict[str, list[str]], dict[str, list[str]], str | None]:
    """``recommended`` and ``optional`` as model ids per job, and the model that writes."""
    status, view = r.call("GET", "/api/manage/models")
    assert status == 200, view
    ids = {k: [p["id"] for p in v] for k, v in view["recommended"].items()}
    opt = {k: [p["id"] for p in v] for k, v in view["optional"].items()}
    return ids, opt, view["llm"]


def download_gb(r: Running) -> float:
    """What "Download what's missing" would fetch (frontend/src/lib/models.ts, neededModels):
    the detector and the filter, then the first choice of each recommended job, if none of
    that job's models is installed."""
    view = r.call("GET", "/api/manage/models")[1]
    by_id = {e["id"]: e for e in view["models"]}
    want = {view["chains"]["vad"][0], view["chains"]["gate"][0]}
    for picks in view["recommended"].values():
        if picks and not any(by_id[p["id"]]["installed"] for p in picks):
            want.add(picks[0]["id"])
    return round(sum(by_id[i]["size_gb"] for i in want if not by_id[i]["installed"]), 2)


def test_no_translator_is_offered_until_a_language_is_chosen_to_translate_into(
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path, stations={}, models=models()))
    try:
        # Never asked, no station: the speech detector and the music filter alone.
        optional = {"translation": ["writer-x", "words-x"]}
        assert offered(r) == ({}, optional, "writer-x")
        assert download_gb(r) == 0.01
        # A station only listened to needs no model at all.
        listened = {"name": "Uno", **STREAM, "transcribe": False}
        assert r.call("POST", "/api/manage/stations", listened)[0] == 200
        assert offered(r) == ({}, optional, "writer-x")
        # Written down in its own words (it names none, and the home has none): its speech
        # model, and still no translator.
        r.call("POST", "/api/manage/stations", {"name": "Dos", **STREAM})
        assert offered(r) == ({"es-ES": ["speech-x"]}, optional, "writer-x")
        assert download_gb(r) == 2.35
        r.call("POST", "/api/manage/home-language", {"translate_to": []})  # None
        assert offered(r) == ({"es-ES": ["speech-x"]}, optional, "writer-x")
        assert download_gb(r) == 2.35

        # A station that translates needs the translator, whatever the home says.
        r.call("POST", "/api/manage/stations", {"name": "Tres", **STREAM, "translate_to": ["de"]})
        wanted = {"es-ES": ["speech-x"], "translation": ["writer-x", "words-x"]}
        assert offered(r) == (wanted, {}, "writer-x")
        assert download_gb(r) == 7.89
        assert r.call("DELETE", "/api/manage/stations/tres")[0] == 200
        assert offered(r) == ({"es-ES": ["speech-x"]}, optional, "writer-x")
        # Translated, into its own language only: nothing to translate.
        r.call("POST", "/api/manage/stations", {"name": "Cuatro", **STREAM, "translate_to": ["es"]})
        assert offered(r)[0] == {"es-ES": ["speech-x"]}

        # The home's languages: Dos follows them, and summaries are written in them.
        r.call("POST", "/api/manage/home-language", {"translate_to": ["fr"]})
        assert offered(r) == (wanted, {}, "writer-x")
    finally:
        r.close()


def test_the_homes_language_alone_asks_for_the_translator(tmp_path: Path) -> None:
    page = {"home": {"translate_to": ["sw"]}}
    r = Running(make_app(tmp_path, stations={}, page=page, models=models()))
    try:
        assert offered(r) == ({"translation": ["writer-x", "words-x"]}, {}, "writer-x")
        assert download_gb(r) == 5.55
    finally:
        r.close()


def test_a_translating_station_of_the_stations_file_asks_for_it_too(tmp_path: Path) -> None:
    file = {"station": [{"id": "uno", "name": "Uno", **STREAM, "translate_to": ["it"]}]}
    r = Running(make_app(tmp_path, stations=file, models=models("vad-x", "speech-x", "words-x")))
    try:
        ids, optional, llm = offered(r)
        assert ids == {"es-ES": ["speech-x"], "translation": ["writer-x", "words-x"]}
        # One that only translates is installed, so nothing is missing for translation; what
        # writes summaries is still the first writer that fits.
        assert (optional, llm) == ({}, "writer-x")
        assert download_gb(r) == 0.0
    finally:
        r.close()


def test_the_model_that_writes_is_the_installed_one_else_the_first_that_fits(
    tmp_path: Path,
) -> None:
    from wavescribe.admin import writer_model

    reg = models("words-x")(tmp_path)
    assert writer_model(reg, ["writer-x", "words-x"]) == "writer-x"
    # Too big for this machine (left out of what fits): no model can write here.
    assert writer_model(reg, ["words-x"]) is None
    installed = models("writer-x")(tmp_path / "other")
    assert writer_model(installed, []) == "writer-x"


def test_rules_in_words_say_they_need_the_model_while_none_can_read_them(
    tmp_path: Path,
) -> None:
    from wavescribe.rules.llm import NO_LLM

    app = make_app(tmp_path, stations={}, models=models("vad-x", "speech-x"))
    try:
        # No rule in words: nothing to say on Health (the code is there for the page).
        view = app.rules_view()["llm"]
        assert (view["code"], view["error"]) == ("no_llm", None)
        app.save_rule(
            {"id": "evac", "kind": "llm", "prompt": "people are told to leave", "severity": "high"}
        )
        view = app.rules_view()["llm"]
        assert (view["code"], view["error"]) == ("no_llm", NO_LLM)
        assert app.status_view()["llm_rules"]["code"] == "no_llm"
    finally:
        app.store.close()
    # One that only translates can't read for a rule either.
    app = make_app(tmp_path, "madlad", stations={}, models=models("vad-x", "words-x"))
    try:
        assert app.rules_view()["llm"]["code"] == "no_llm"
    finally:
        app.store.close()
    app = make_app(tmp_path, "writer", stations={}, models=models("vad-x", "writer-x"))
    try:
        view = app.rules_view()["llm"]
        assert (view["code"], view["error"]) == (None, None)
    finally:
        app.store.close()


def test_a_station_that_translates_starts_without_a_translator_and_says_it_waits(
    tmp_path: Path,
) -> None:
    """A home that took only the speech model and chose a language later starts again as it
    ran: the station is written down, untranslated, and says what it waits for."""
    file = {"station": [{"id": "uno", "name": "Uno", **STREAM, "translate_to": ["it"]}]}
    r = Running(make_app(tmp_path, stations=file, models=models("vad-x", "speech-x")))
    try:
        [uno] = r.call("GET", "/api/manage/stations")[1]["stations"]
        assert uno["translate_to_missing"] == ["it"]
        assert uno["reason"].startswith("Not translated into Italian until a translation model")
        assert offered(r)[0] == {"es-ES": ["speech-x"], "translation": ["writer-x", "words-x"]}
    finally:
        r.close()


def test_a_translator_named_for_the_run_and_missing_still_stops_it(tmp_path: Path) -> None:
    from wavescribe.config import parse_stations
    from wavescribe.pipeline import plan_available
    from wavescribe.registry import ModelError

    file = {"station": [{"id": "uno", "name": "Uno", **STREAM, "translate_to": ["it"]}]}
    stations = list(parse_stations(file, tmp_path / "stations.toml").stations)
    reg = models("vad-x", "speech-x")(tmp_path)
    plan, _ = plan_available(reg, stations, translate=True)
    assert plan.mt is None and "uno" in plan.asr
    with pytest.raises(ModelError):
        plan_available(reg, stations, translate=True, mt_model="writer-x")


# -- a station in language "auto": a model that tells languages apart ---------------------------

# Like the real registry, no model says "*": one that knows two languages, a Whisper that knows
# three, and one that knows English only (as an English-only Whisper does).
DETECT = {
    "words-only": ("asr", "fake", ("es", "pt")),
    "whisper-many": ("asr", "mlx-audio", ("en", "es", "pt")),
    "whisper-en": ("asr", "mlx-audio", ("en",)),
    "vad-x": ("vad", "fake", ("*",)),
    "gate-x": ("gate", "fake", ("*",)),
}


def detecting_models(root: Path) -> ModelRegistry:
    entries = [
        ModelEntry(
            i,
            cap,
            backend,
            f"url:{i}",
            "u",
            "MIT",
            "u",
            "default",
            False,
            langs,
            "",
            size_gb=1.0,
            name=i.title(),
        )
        for i, (cap, backend, langs) in DETECT.items()
    ]
    chains = {
        "vad": ["vad-x"],
        "gate": ["gate-x"],
        "asr": ["words-only", "whisper-en", "whisper-many"],
    }
    for i in ("vad-x", "gate-x"):  # the speech detector and the music filter are here
        (root / "models" / i).mkdir(parents=True)
        (root / "models" / i / i).write_bytes(b"")
    return ModelRegistry(entries, chains, models_dir=root / "models")


def download(root: Path, model_id: str, vocab: int) -> None:
    """A Whisper on disk as a download leaves it: its config says how many tokens it knows
    (an English-only one 51,864, a multilingual one more)."""
    folder = root / "node" / "models" / model_id  # make_app's folder
    folder.mkdir(parents=True)
    (folder / model_id).write_bytes(b"")
    (folder / "config.json").write_text(f'{{"model_type": "whisper", "n_vocab": {vocab}}}')


def test_a_station_whose_language_is_detected_is_offered_a_whisper_that_tells_languages_apart(
    tmp_path: Path,
) -> None:
    r = Running(make_app(tmp_path, stations={}, models=detecting_models))
    try:
        auto = {"name": "Uno", **STREAM, "language": "auto", "languages": ["es", "pt"]}
        assert r.call("POST", "/api/manage/stations", auto)[0] == 200
        view = r.call("GET", "/api/manage/models")[1]
        tells = {e["id"]: e["tells_languages"] for e in view["models"] if e["capability"] == "asr"}
        # Not downloaded: the Whisper that knows several languages will; the others won't.
        assert tells == {"words-only": False, "whisper-many": True, "whisper-en": False}
        picks = view["recommended"]["auto"]
        assert [p["id"] for p in picks] == ["whisper-many"]
        assert picks[0]["why"].startswith("first choice for telling languages apart")
        # Downloaded, the model on disk says: one that turns out English-only is no longer
        # offered, and nothing else is.
        download(tmp_path, "whisper-many", 51_864)
        view = r.call("GET", "/api/manage/models")[1]
        assert view["recommended"]["auto"] == []
        assert not {e["id"]: e for e in view["models"]}["whisper-many"]["tells_languages"]
    finally:
        r.close()


def test_a_kept_station_whose_language_is_detected_writes_once_its_whisper_has_downloaded(
    tmp_path: Path,
) -> None:
    """What Keep promises: the station starts at once, waits for its model, and is written down
    with the Whisper as soon as the page's download of it finishes."""
    r = Running(make_app(tmp_path, stations={}, models=detecting_models))
    try:
        auto = {"name": "Uno", **STREAM, "language": "auto", "languages": ["es", "pt"]}
        assert r.call("POST", "/api/manage/stations", auto)[0] == 200
        app = r.app
        assert "uno" not in app.plan.asr
        assert "tells languages apart" in app.listen_only["uno"]
        download(tmp_path, "whisper-many", 51_866)
        app.models_changed("whisper-many")  # what a finished download from the page calls
        assert app.plan.asr["uno"][0].id == "whisper-many"
        assert "uno" not in app.listen_only
    finally:
        r.close()
