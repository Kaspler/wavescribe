# SPDX-License-Identifier: Apache-2.0
"""The first start asks what the person wants (written down, translated, or summaries and answers
too) and which languages, and plans the models for this Mac: each job recommends one model, the
recommended ones fitting this Mac together, and offers the others with why and what they cost (a
stronger one where there is room, those that don't fit this Mac shown, not hidden); what it would
download and how big that is, and the jobs this Mac can't run, in plain words. It reads the
registry and the disk only."""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.setup.test_models_by_choice import MACHINE
from tests.support.app import Running, make_app
from wavescribe import admin, platform
from wavescribe.catalog import models as cat
from wavescribe.cli import main
from wavescribe.invocation import typed
from wavescribe.registry import MeasuredSet, ModelEntry, ModelError, ModelRegistry

# Fixed machines, so that what fits doesn't depend on the one the tests run on. Wavescribe may
# use 2.0 GB of the 8 GB Mac, 10.0 of the 16 GB one, 21.3 of the 32 GB one and 51.8 of the
# 64 GB one (MACHINE, measured).
MAC_8 = cat.Machine("Apple M2", 8.0, 8, 4, 4, "27.0.1", 100, None)
MAC_16 = cat.Machine("Apple M2 Pro", 16.0, 16, 6, 4, "27.0.1", 200, None)
MAC_32 = cat.Machine("Apple M1 Max", 32.0, 32, 8, 2, "27.0.1", 400, None)
MAC_64 = MACHINE
# A computer whose GPU has 12 GB of its own (a graphics card) beside 16 GB.
CARD_12 = cat.Machine("a desktop", 16.0, None, 8, None, None, None, None, gpu_memory_gb=12.0)

# id: capability, backend, languages, size (GB), what was measured ("": never measured). The
# first speech model in the chain was never measured; the Whisper tells languages apart; the
# writer is an LLM (summaries and answers) too big for 8 GB, the other translator isn't.
SPEC = {
    "vad-x": ("vad", "fake", ("*",), 0.0023, "Every run"),
    "gate-x": ("gate", "fake", ("*",), 0.004, "Every run"),
    "speech-new": ("asr", "fake", ("es", "pt"), 1.0, ""),
    "speech-x": ("asr", "fake", ("es", "pt", "uk"), 1.0, "Bake-off, es: 20x real time"),
    "whisper-x": ("asr", "mlx-audio", ("en", "es", "pt", "uk"), 1.5, "Bake-off, es: 9x real time"),
    "writer-x": ("translate", "mlx-lm", ("*",), 5.54, "es→en: 1.3 s per utterance"),
    "words-x": ("translate", "ctranslate2-madlad", ("*",), 1.0, "es→en: 2.9 s per utterance"),
}
CHAINS = {
    "vad": ["vad-x"],
    "gate": ["gate-x"],
    "asr": ["speech-new", "speech-x", "whisper-x"],
    "translate": ["writer-x", "words-x"],
}


def models(
    *installed: str,
    chains: dict[str, list[str]] | None = None,
    changed: dict[str, dict[str, Any]] | None = None,
    extra: dict[str, tuple] | None = None,
    measured: tuple[MeasuredSet, ...] = (),
):
    """A registry with ``installed`` on disk, ``extra`` entries (in no chain) and ``changed``
    fields of some entries; nothing is ever downloaded."""

    def make(root: Path) -> ModelRegistry:
        entries = []
        for i, (cap, backend, langs, size, tested) in {**SPEC, **(extra or {})}.items():
            e = ModelEntry(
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
                size_gb=size,
                tested=tested,
                name=i.title(),
                summary=f"{i} works",
            )
            entries.append(dataclasses.replace(e, **(changed or {}).get(i, {})))
        reg = ModelRegistry(
            entries, chains or CHAINS, models_dir=root / "models", measured_memory=measured
        )
        for i in installed:
            (root / "models" / i).mkdir(parents=True)
            (root / "models" / i / i).write_bytes(b"")
        return reg

    return make


def plan(tmp_path: Path, monkeypatch, machine: cat.Machine, make=None, **query: str):
    monkeypatch.setattr(cat, "machine", lambda: machine)
    reg = (make or models())(tmp_path)
    q = {"want": "read", "languages": "es", "into": None, **query}
    return admin.models_plan(reg, q["want"], q["languages"], q["into"])


def ids(job: dict[str, Any]) -> list[str]:
    """The models a job offers that fit this Mac, recommended first."""
    return [o["id"] for o in job["options"] if o["fits"]]


def roles(job: dict[str, Any]) -> dict[str, str]:
    return {o["id"]: o["role"] for o in job["options"]}


def option(job: dict[str, Any], model_id: str) -> dict[str, Any]:
    return next(o for o in job["options"] if o["id"] == model_id)


def chosen(p: dict[str, Any]) -> dict[str, str | None]:
    """Each job's recommended model: the speech job by language."""
    jobs = p["jobs"]
    out = {s["language"]: s["recommended"] for s in jobs["speech"]}
    for k in ("translation", "assistant"):
        if jobs[k]:
            out[k] = jobs[k]["recommended"]
    return out


def fits_together(p: dict[str, Any]) -> None:
    """What a plan recommends fits this Mac together, and nothing that doesn't fit is hidden."""
    assert p["memory_gb"] <= p["machine"]["budget_gb"]
    jobs = [
        *p["jobs"]["speech"],
        *(j for j in (p["jobs"]["translation"], p["jobs"]["assistant"]) if j),
    ]
    for j in jobs:
        for o in j["options"]:
            if o["role"] == "recommended":
                assert o["fits"] and o["fits_beside"] and o["doesnt_fit"] is None
            if not o["fits"]:
                assert o["role"] == "doesnt_fit"
                assert o["doesnt_fit"].startswith(
                    f"Doesn't fit this {platform.MACHINE}: it needs about"
                )


def test_each_job_recommends_one_and_offers_the_others_with_why_and_cost(
    tmp_path: Path, monkeypatch
) -> None:
    p = plan(tmp_path, monkeypatch, MAC_16, languages="es")
    [es] = p["jobs"]["speech"]
    # First in the chain, but never measured: after those that were, in their order.
    assert es["recommended"] == "speech-x" and es["cannot"] is None
    assert ids(es) == ["speech-x", "whisper-x", "speech-new"]
    assert roles(es) == {
        "speech-x": "recommended",
        "whisper-x": "alternative",
        "speech-new": "alternative",
    }
    first = option(es, "speech-x")
    assert set(first) == {
        "id",
        "name",
        "summary",
        "role",
        "fits",
        "fits_beside",
        "size_gb",
        "download_gb",
        "memory_gb",
        "memory_measured",
        "installed",
        "measured",
        "tested",
        "evidence",
        "why",
        "doesnt_fit",
        "unsafe",
        "fit",
        "tier",
        "license",
        "accepted",
    }
    assert first["why"] == "Recommended for Spanish on this Mac: the one we tested first for this."
    assert first["evidence"] == "Tested by us: Bake-off, es: 20x real time."
    assert (first["size_gb"], first["download_gb"], first["memory_gb"]) == (1.0, 1.0, 1.2)
    assert first["fit"]["level"] == "good" and first["installed"] is False
    # The re-check is on by default, so its Whisper is counted beside the speech model.
    assert option(es, "whisper-x")["why"] == (
        "Larger than Speech-X (1.5 GB against 1 GB). whisper-x works. Downloaded beside "
        "Speech-X, it listens again to lines Speech-X heard as another language, so both stay "
        "loaded: they need about 3.0 GB. With “Listen again to lines heard as another "
        "language” off in Settings → Languages (or "
        f"{typed('models recheck off')}), it isn't loaded beside Speech-X."
    )
    new = option(es, "speech-new")
    assert new["why"] == "About the size of Speech-X. speech-new works."
    assert new["evidence"] == "Not tested by us; its makers list 2 languages."
    # Nothing in the registry says it does better than the one recommended: said, not invented.
    assert es["stronger"] is None
    assert es["no_stronger"] == "Nothing listed does this better than Speech-X."
    assert p["memory_gb"] == 1.2

    # A blank line is no measurement either.
    blank = models(changed={"speech-x": {"tested": "  "}, "whisper-x": {"tested": ""}})
    [es] = plan(tmp_path / "blank", monkeypatch, MAC_16, blank, languages="es")["jobs"]["speech"]
    assert ids(es) == ["speech-new", "speech-x", "whisper-x"]
    assert not any(o["measured"] for o in es["options"])
    assert option(es, "speech-new")["why"].endswith("on this Mac: none we tested does this.")


@pytest.mark.parametrize(
    ("machine", "expected"),
    [
        # One Whisper for every language: the two models don't fit together in 2 GB, and the
        # translator doesn't fit beside it.
        (
            MAC_8,
            {
                "es": "whisper-x",
                "uk": "whisper-x",
                "auto": "whisper-x",
                "translation": None,
                "assistant": None,
            },
        ),
        # The writer translates and writes; beside it, one Whisper for every language.
        (
            MAC_16,
            {
                "es": "whisper-x",
                "uk": "whisper-x",
                "auto": "whisper-x",
                "translation": "writer-x",
                "assistant": "writer-x",
            },
        ),
        # Room for each language's first choice beside the writer.
        (
            MAC_32,
            {
                "es": "speech-x",
                "uk": "speech-x",
                "auto": "whisper-x",
                "translation": "writer-x",
                "assistant": "writer-x",
            },
        ),
        (
            MAC_64,
            {
                "es": "speech-x",
                "uk": "speech-x",
                "auto": "whisper-x",
                "translation": "writer-x",
                "assistant": "writer-x",
            },
        ),
    ],
    ids=["8 GB", "16 GB", "32 GB", "64 GB"],
)
def test_what_each_mac_is_recommended_fits_it_together(
    tmp_path: Path, monkeypatch, machine: cat.Machine, expected: dict[str, str | None]
) -> None:
    query = {"want": "assist", "languages": "es,uk,auto", "into": "en,de"}
    p = plan(tmp_path, monkeypatch, machine, **query)
    assert chosen(p) == expected
    fits_together(p)
    picked = {i for i in expected.values() if i}
    assert set(p["download"]) == {"vad-x", "gate-x", *picked}
    # Every model that does a job is offered, whether or not it fits.
    translation = p["jobs"]["translation"]
    assert {o["id"] for o in translation["options"]} == {"writer-x", "words-x"}
    if machine is MAC_8:
        writer = option(translation, "writer-x")
        assert (writer["role"], writer["fits"]) == ("doesnt_fit", False)
        assert writer["doesnt_fit"] == (
            "Doesn't fit this Mac: it needs about 7.4 GB, and "
            "Wavescribe may use 2.0 GB of its 8 GB."
        )
        assert translation["cannot"] == (
            "No room beside Whisper-X: with the translation model they need about 3.1 GB of the "
            "2.0 GB Wavescribe may use on this Mac."
        )
        words = option(translation, "words-x")
        assert words["role"] == "alternative" and words["fits"] and not words["fits_beside"]
        assert words["doesnt_fit"].startswith("Fits this Mac, but not beside Whisper-X:")
    if machine is MAC_16:
        es = p["jobs"]["speech"][0]
        assert option(es, "whisper-x")["why"] == (
            "Recommended for Spanish on this Mac: Speech-X would come first, but doesn't fit "
            "beside Writer-X and Whisper-X; this one does."
        )
        assert option(translation, "writer-x")["why"].endswith(" It fits, but tightly.")
    assert p["jobs"]["assistant"]["same_as"] == ("translation" if expected["assistant"] else None)
    assert (p["machine"]["memory_gb"], p["machine"]["budget_gb"]) == (
        machine.memory_gb,
        round(machine.budget_gb, 1),
    )


def test_a_stronger_model_is_offered_where_this_mac_has_room_never_recommended(
    tmp_path: Path, monkeypatch
) -> None:
    big = models(
        extra={"speech-big": ("asr", "fake", ("es", "pt", "uk"), 6.0, "")},
        changed={
            "speech-big": {
                "stronger_than": ("speech-x",),
                "stronger_why": "its makers say it writes more words right",
            }
        },
    )
    # Room for it: offered next to the recommended one, which stays the one we measured.
    p = plan(tmp_path, monkeypatch, MAC_64, big, want="translate", languages="es", into="en")
    [es] = p["jobs"]["speech"]
    assert (es["recommended"], es["stronger"], es["no_stronger"]) == (
        "speech-x",
        "speech-big",
        None,
    )
    assert [o["role"] for o in es["options"]][:2] == ["recommended", "stronger"]
    stronger = option(es, "speech-big")
    assert stronger["why"] == "For a Mac with room: its makers say it writes more words right."
    assert stronger["evidence"] == "Not tested by us; its makers list 3 languages."
    assert (stronger["size_gb"], stronger["memory_gb"]) == (6.0, 7.2)
    assert "speech-big" not in p["download"]

    # Beside the translator on 16 GB there isn't room for it: said, with the numbers.
    p = plan(tmp_path / "16", monkeypatch, MAC_16, big, want="translate", languages="es", into="en")
    [es] = p["jobs"]["speech"]
    assert es["stronger"] is None and es["recommended"] == "speech-x"
    assert es["no_stronger"] == (
        "Speech-Big could do this better, but this Mac hasn't the room for it beside the other "
        "models: together they need about 14.6 GB of the 10.0 GB Wavescribe may use."
    )
    assert option(es, "speech-big")["role"] == "alternative"
    # Alone on 16 GB it would only just fit; on 8 GB it doesn't fit at all.
    alone = plan(tmp_path / "alone", monkeypatch, MAC_16, big, languages="es")
    assert alone["jobs"]["speech"][0]["no_stronger"] == (
        "Speech-Big could do this better, but it would only just fit: it needs about 7.2 GB of "
        "the 10.0 GB Wavescribe may use."
    )
    p = plan(tmp_path / "8", monkeypatch, MAC_8, big, languages="es")
    [es] = p["jobs"]["speech"]
    assert es["no_stronger"] == (
        "Speech-Big could do this better, but this Mac hasn't the room for it: it needs about "
        "7.2 GB of the 2.0 GB Wavescribe may use."
    )
    assert option(es, "speech-big")["role"] == "doesnt_fit"
    assert [o["role"] for o in es["options"]][-1] == "doesnt_fit"


def test_models_measured_loaded_together_count_by_their_measurement(
    tmp_path: Path, monkeypatch
) -> None:
    query = {"want": "translate", "languages": "es,auto", "into": "en"}
    # By the estimates, the writer, Speech-X and Whisper-X need 10.4 GB of the 10.0: one Whisper
    # writes both languages down.
    p = plan(tmp_path, monkeypatch, MAC_16, **query)
    assert chosen(p) == {"es": "whisper-x", "auto": "whisper-x", "translation": "writer-x"}
    assert p["memory_measured"] == []
    # Measured loaded together, the writer and Speech-X take 6.0 GB: room for each first choice.
    pair = MeasuredSet(("speech-x", "writer-x"), 6.0, 5.1, "a test run")
    p = plan(tmp_path / "less", monkeypatch, MAC_16, models(measured=(pair,)), **query)
    assert chosen(p) == {"es": "speech-x", "auto": "whisper-x", "translation": "writer-x"}
    assert p["memory_gb"] == 7.8  # 6.0 measured, 1.8 estimated
    assert p["memory_measured"] == [
        {
            "models": ("speech-x", "writer-x"),
            "peak_gb": 6.0,
            "steady_gb": 5.1,
            "measured": "a test run",
            "chip": "",
        }
    ]
    es = p["jobs"]["speech"][0]
    assert option(es, "speech-x")["memory_measured"] == (
        "Measured by us loaded with Writer-X: 6 GB together at the peak, 5.1 GB steady."
    )
    assert option(p["jobs"]["translation"], "writer-x")["memory_measured"] == (
        "Measured by us loaded with Speech-X: 6 GB together at the peak, 5.1 GB steady."
    )
    assert option(es, "whisper-x")["memory_measured"] is None
    fits_together(p)
    # A measurement above the estimates counts as well.
    heavy = MeasuredSet(("speech-x", "writer-x"), 9.5)
    p = plan(tmp_path / "more", monkeypatch, MAC_16, models(measured=(heavy,)), **query)
    assert chosen(p) == {"es": "whisper-x", "auto": "whisper-x", "translation": "writer-x"}
    assert option(p["jobs"]["speech"][0], "speech-x")["doesnt_fit"] == (
        "Fits this Mac, but not beside Writer-X and Whisper-X: together they need about 11.3 GB "
        "of the 10.0 GB Wavescribe may use."
    )
    # A measurement naming a model the registry doesn't have is refused at load.
    with pytest.raises(ModelError, match="unknown model 'nope'"):
        models(measured=(MeasuredSet(("nope",), 1.0),))(tmp_path / "bad")


def test_a_whisper_beside_the_speech_model_it_rechecks_counts_both_and_says_the_way_out(
    tmp_path: Path, monkeypatch
) -> None:
    pair = MeasuredSet(("speech-x", "writer-x"), 6.0, 5.1, "a test run")
    trio = MeasuredSet(
        ("speech-x", "whisper-x", "writer-x"), 10.1, 8.5, "a test run", "Apple M9 Max"
    )
    query = {"want": "translate", "languages": "es", "into": "en"}
    make = models(measured=(pair, trio))
    said = (
        "Downloaded beside Speech-X, it listens again to lines Speech-X heard as another "
        "language, so both stay loaded: with Writer-X they need 10.1 GB at the peak, "
        "measured on an Apple M9 Max"
    )
    # 16 GB: the three are over the budget, said before the person downloads it.
    p = plan(tmp_path, monkeypatch, MAC_16, make, **query)
    [es] = p["jobs"]["speech"]
    assert es["recommended"] == "speech-x"
    whisper = option(es, "whisper-x")
    assert not whisper["fits_beside"] and whisper["doesnt_fit"] == whisper["why"] == (
        f"{said}, more than the 10.0 GB Wavescribe may use on this Mac. Switch “Listen again "
        f"to lines heard as another language” off in Settings → Languages (or "
        f"{typed('models recheck off')}) first."
    )
    # Its memory line still says what it needs in Speech-X's place (no measured pair here).
    assert whisper["memory_measured"] is None
    # With room, it fits, and the same breath says how to have Speech-X alone.
    p = plan(tmp_path / "64", monkeypatch, MAC_64, make, **query)
    whisper = option(p["jobs"]["speech"][0], "whisper-x")
    assert whisper["fits_beside"] and whisper["doesnt_fit"] is None
    assert whisper["why"].endswith(
        f"{said}. With “Listen again to lines heard as another "
        "language” off in Settings → Languages (or "
        f"{typed('models recheck off')}), it isn't loaded beside "
        "Speech-X."
    )
    # Without a translator nothing was measured together: an estimate, no Mac named.
    p = plan(tmp_path / "read", monkeypatch, MAC_64, make, want="read", languages="es")
    why = option(p["jobs"]["speech"][0], "whisper-x")["why"]
    assert "so both stay loaded: they need about " in why
    assert "measured" not in why.split("they need")[1]
    # A station whose language is detected has nothing re-checked: judged alone.
    p = plan(tmp_path / "auto", monkeypatch, MAC_16, make, **{**query, "languages": "auto"})
    assert all("listens again" not in o["why"] for o in p["jobs"]["speech"][0]["options"])
    # The second listen switched off: Whisper is judged as the speech model alone, as before.
    reg = make(tmp_path / "off")
    monkeypatch.setattr(cat, "machine", lambda: MAC_16)
    p = admin.models_plan(reg, "translate", "es", "en", recheck=False)
    whisper = option(p["jobs"]["speech"][0], "whisper-x")
    assert whisper["fits_beside"] and "listens again" not in whisper["why"]
    # The switch is named as the page names it, and is where the sentence says.
    src = Path(__file__).parents[2] / "frontend" / "src"
    page = (src / "lib" / "recheck.ts").read_text(encoding="utf-8")
    assert f'RECHECK_LABEL = "{admin.RECHECK_SWITCH}"' in page
    area, tab = admin.RECHECK_PLACE.split(" → ")
    manage = (src / "manage" / "Manage.tsx").read_text(encoding="utf-8")
    assert f'label: "{area}"' in manage and f'"{tab}", "languages", () => <Models' in manage
    shown = (src / "manage" / "Models.tsx").read_text(encoding="utf-8")
    assert "<Switch label={RECHECK_LABEL}" in shown and "<Recheck m={m}" in shown


def test_a_translator_that_invented_facts_says_so_whatever_the_language(
    tmp_path: Path, monkeypatch
) -> None:
    unsafe = models(changed={"words-x": {"unsafe_targets": ("uk",)}})
    p = plan(tmp_path, monkeypatch, MAC_16, unsafe, want="translate", languages="es", into="de")
    translation = p["jobs"]["translation"]
    assert option(translation, "words-x")["unsafe"] == (
        "Unsafe: in our tests it invented facts in translation."
    )
    assert option(translation, "writer-x")["unsafe"] is None
    assert option(translation, "words-x")["why"].startswith(
        "Smaller than Writer-X (1 GB against 5.54 GB)."
    )


def test_the_total_counts_only_what_isnt_installed(tmp_path: Path, monkeypatch) -> None:
    p = plan(tmp_path, monkeypatch, MAC_16, want="translate", languages="es,uk", into="en")
    # The detector and the filter, then each job's recommended model, each once.
    assert [a["id"] for a in p["always"]] == ["vad-x", "gate-x"]
    assert p["download"] == ["vad-x", "gate-x", "writer-x", "speech-x"]
    assert p["download_gb"] == 6.55 and p["unknown_sizes"] == []
    assert p["memory_gb"] == 8.6

    # A model already downloaded that does the job and fits is the one recommended: it runs.
    have = models("vad-x", "whisper-x", "words-x")
    p = plan(
        tmp_path / "have", monkeypatch, MAC_16, have, want="translate", languages="es", into="en"
    )
    assert chosen(p) == {"es": "whisper-x", "translation": "words-x"}
    assert option(p["jobs"]["speech"][0], "whisper-x")["why"] == (
        "Recommended for Spanish on this Mac: it is already downloaded."
    )
    assert option(p["jobs"]["speech"][0], "whisper-x")["download_gb"] == 0.0
    assert p["download"] == ["gate-x"] and p["download_gb"] == 0.0
    assert [a["installed"] for a in p["always"]] == [True, False]

    # A size the registry doesn't give is left out of the sum, and named.
    unsized = models("vad-x", "gate-x", changed={"writer-x": {"size_gb": None}})
    p = plan(
        tmp_path / "unsized",
        monkeypatch,
        MAC_16,
        unsized,
        want="translate",
        languages="es",
        into="en",
    )
    assert p["download"] == ["writer-x", "speech-x"]
    assert (p["download_gb"], p["unknown_sizes"]) == (1.0, ["writer-x"])


def test_the_assistant_is_the_translator_when_the_model_that_writes_is_its_first_pick(
    tmp_path: Path, monkeypatch
) -> None:
    p = plan(tmp_path, monkeypatch, MAC_16, want="assist", languages="es", into="en")
    assistant = p["jobs"]["assistant"]
    assert (assistant["recommended"], assistant["same_as"]) == ("writer-x", "translation")
    assert ids(p["jobs"]["translation"]) == ["writer-x", "words-x"]
    assert p["download"].count("writer-x") == 1
    assert p["download_gb"] == 6.55

    # One that only translates is first: the assistant is a job of its own, counted once.
    words_first = {**CHAINS, "translate": ["words-x", "writer-x"]}
    p = plan(
        tmp_path / "words",
        monkeypatch,
        MAC_16,
        models(chains=words_first),
        want="assist",
        languages="es",
        into="en",
    )
    assistant = p["jobs"]["assistant"]
    assert ids(assistant) == ["writer-x"] and assistant["cannot"] is None
    assert assistant["same_as"] is None
    assert option(assistant, "writer-x")["why"].startswith(
        "Recommended for summaries and answers on this Mac"
    )
    assert p["download"] == ["vad-x", "gate-x", "words-x", "writer-x", "speech-x"]
    fits_together(p)

    # The translator installed translates; the writer still has to come, for the assistant.
    p = plan(
        tmp_path / "half",
        monkeypatch,
        MAC_16,
        models("words-x"),
        want="assist",
        languages="es",
        into="en",
    )
    assert chosen(p) == {"es": "speech-x", "translation": "words-x", "assistant": "writer-x"}
    assert p["download"] == ["vad-x", "gate-x", "writer-x", "speech-x"]


def test_an_8_gb_mac_writes_down_and_says_why_it_cant_translate(
    tmp_path: Path, monkeypatch
) -> None:
    p = plan(tmp_path, monkeypatch, MAC_8, want="assist", languages="es,kl", into="en")
    jobs = p["jobs"]
    es, kl = jobs["speech"]
    assert es["recommended"] == "speech-x" and es["cannot"] is None
    assert kl == {
        "language": "kl",
        "recommended": None,
        "options": [],
        "cannot": "No speech model here knows Kalaallisut.",
        "stronger": None,
        "no_stronger": None,
    }
    assert jobs["translation"]["recommended"] is None
    assert jobs["translation"]["cannot"] == (
        "No room beside Speech-X: with the translation model they need about 2.5 GB of the 2.0 "
        "GB Wavescribe may use on this Mac."
    )
    assert jobs["assistant"]["recommended"] is None
    assert jobs["assistant"]["cannot"] == (
        "This Mac has 8 GB; the model that writes summaries and answers needs about 7.4 GB of "
        "the 2.0 GB Wavescribe may use."
    )
    assert roles(jobs["assistant"]) == {"writer-x": "doesnt_fit"}
    assert p["download"] == ["vad-x", "gate-x", "speech-x"]
    fits_together(p)


def test_a_job_says_why_it_cant_run_in_plain_words(tmp_path: Path, monkeypatch) -> None:
    # Too big: the one that comes closest, with the numbers of its fit.
    big = models(changed={"whisper-x": {"size_gb": 3.0}, "words-x": {"size_gb": 4.0}})
    p = plan(tmp_path, monkeypatch, MAC_8, big, want="translate", languages="auto", into="en")
    [auto] = p["jobs"]["speech"]
    assert auto["cannot"] == (
        "This Mac has 8 GB; the speech model that tells languages apart "
        "needs about 3.6 GB of the 2.0 GB Wavescribe may use."
    )
    assert roles(auto) == {"whisper-x": "doesnt_fit"}
    assert p["jobs"]["translation"]["cannot"] == (
        "This Mac has 8 GB; the translation model needs about 5.2 GB of the 2.0 GB Wavescribe "
        "may use."
    )
    assert p["download"] == ["vad-x", "gate-x"]
    # None knows the language: the translators listed theirs, and the model that writes
    # isn't there at all.
    listed = models(
        changed={
            "writer-x": {"backend": "fake", "languages": ("es", "en")},
            "words-x": {"languages": ("es", "en")},
        }
    )
    p = plan(
        tmp_path / "listed", monkeypatch, MAC_64, listed, want="assist", languages="es", into="uk"
    )
    translation = p["jobs"]["translation"]
    assert (translation["recommended"], translation["options"]) == (None, [])
    assert translation["cannot"] == "No translation model here knows Ukrainian."
    assert p["jobs"]["assistant"]["cannot"] == "No model here writes summaries and answers."
    # No speech model tells languages apart.
    one = models(
        chains={**CHAINS, "asr": ["speech-x"]}, changed={"whisper-x": {"capability": "vad"}}
    )
    p = plan(tmp_path / "none", monkeypatch, MAC_64, one, languages="auto")
    assert p["jobs"]["speech"][0]["cannot"] == "No speech model here tells languages apart."


def test_language_auto_takes_a_model_that_tells_languages_apart(
    tmp_path: Path, monkeypatch
) -> None:
    p = plan(tmp_path, monkeypatch, MAC_16, languages="es,auto")
    _, auto = p["jobs"]["speech"]
    assert ids(auto) == ["whisper-x"]
    assert option(auto, "whisper-x")["why"] == (
        "Recommended for telling languages apart on this Mac: the one we tested first for this."
    )
    assert p["download"] == ["vad-x", "gate-x", "speech-x", "whisper-x"]
    assert p["jobs"]["translation"] is None and p["jobs"]["assistant"] is None


def test_free_space_is_that_of_the_disk_the_models_go_to(tmp_path: Path, monkeypatch) -> None:
    asked: list[Path] = []

    def usage(path: Path):
        asked.append(Path(path))
        return SimpleNamespace(total=500_000_000_000, used=289_600_000_000, free=210_400_000_000)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    p = plan(tmp_path, monkeypatch, MAC_16, languages="es")
    assert p["disk_free_gb"] == 210.4
    # The models folder (these models come from URLs), or the nearest folder of it there is.
    assert asked and all((tmp_path / "models").is_relative_to(a) for a in asked)


def real(root: Path) -> ModelRegistry:
    return ModelRegistry.load(
        root / "models", local=None, catalog=None, ledger=root / "licenses.json"
    )


def test_the_real_registry_on_16_and_64_gb(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ModelRegistry, "local_path", lambda self, e: None)  # none installed
    query = {"want": "assist", "languages": "pt-PT,auto", "into": "en"}
    p = plan(tmp_path, monkeypatch, MAC_16, real, **query)
    # Measured at the peak: Parakeet, Whisper turbo and the 9B model together 10.1 GB, more than
    # a 16 GB Mac's 10.0; Whisper turbo and the 9B model 8.4 GB. Detecting the language needs
    # Whisper turbo, so it writes Portuguese too: two models, not three.
    assert chosen(p) == {
        "pt-PT": "whisper-large-v3-turbo",
        "auto": "whisper-large-v3-turbo",
        "translation": "qwen3.5-9b",
        "assistant": "qwen3.5-9b",
    }
    assert p["download"] == ["silero-vad-v6", "yamnet", "qwen3.5-9b", "whisper-large-v3-turbo"]
    assert p["memory_gb"] == 8.4
    assert [x["models"] for x in p["memory_measured"]] == [("whisper-large-v3-turbo", "qwen3.5-9b")]
    pt, auto = p["jobs"]["speech"]
    assert option(pt, "parakeet-tdt-0.6b-v3")["why"] == (
        "Fits this Mac, but not beside Qwen3.5 9B and Whisper large-v3 turbo: together they need "
        "10.1 GB, measured at the peak, of the 10.0 GB Wavescribe may use."
    )
    assert option(pt, "parakeet-tdt-0.6b-v3")["memory_measured"] == (
        "Measured by us loaded with Whisper large-v3 turbo and Qwen3.5 9B: 10.1 GB together at "
        "the peak, 8.5 GB steady."
    )
    assert option(auto, "whisper-large-v3-turbo")["memory_measured"] == (
        "Measured by us loaded with Qwen3.5 9B: 8.4 GB together at the peak, 7.3 GB steady."
    )
    fits_together(p)
    translation = p["jobs"]["translation"]
    assert option(translation, "madlad400-3b-ct2")["unsafe"] == (
        "Unsafe: in our tests it invented facts in translation."
    )
    assert translation["no_stronger"] == "Nothing listed does this better than Qwen3.5 9B."
    assert auto["no_stronger"] == (
        "Whisper large-v3 could do this better, but this Mac hasn't the room for it beside the "
        "other models: together they need about 11.8 GB of the 10.0 GB Wavescribe may use."
    )

    # Every language named, and Parakeet knows it: Parakeet and the 9B model, 7.9 GB measured.
    named = {"want": "translate", "languages": "pt-PT", "into": "en"}
    p = plan(tmp_path / "named", monkeypatch, MAC_16, real, **named)
    assert chosen(p) == {"pt-PT": "parakeet-tdt-0.6b-v3", "translation": "qwen3.5-9b"}
    assert p["memory_gb"] == 7.9
    [pt] = p["jobs"]["speech"]
    assert option(pt, "parakeet-tdt-0.6b-v3")["memory_measured"] == (
        "Measured by us loaded with Qwen3.5 9B: 7.9 GB together at the peak, 6.6 GB steady."
    )
    fits_together(p)

    p = plan(tmp_path / "64", monkeypatch, MAC_64, real, **query)
    assert chosen(p) == {
        "pt-PT": "parakeet-tdt-0.6b-v3",
        "auto": "whisper-large-v3-turbo",
        "translation": "qwen3.5-9b",
        "assistant": "qwen3.5-9b",
    }
    pt, auto = p["jobs"]["speech"]
    assert auto["stronger"] == "whisper-large-v3"
    assert option(auto, "whisper-large-v3")["why"].startswith(
        "For a Mac with room: Whisper turbo is this model with its decoder cut"
    )
    assert pt["stronger"] is None
    assert pt["no_stronger"] == "Nothing listed does this better than Parakeet TDT 0.6B v3."
    fits_together(p)
    picks = [o for s in p["jobs"]["speech"] for o in s["options"] if o["role"] == "recommended"]
    assert all(o["measured"] for o in [*picks, *p["always"]])


def test_the_page_asks_for_it_and_bad_input_is_a_400(tmp_path: Path, monkeypatch) -> None:
    from wavescribe.web.server import Handler

    monkeypatch.setattr(cat, "machine", lambda: MAC_8)
    r = Running(make_app(tmp_path, stations={}, models=models("vad-x")))
    try:
        status, p = r.call("GET", "/api/manage/models/plan?want=assist&languages=es,auto&into=en")
        assert status == 200, p
        assert set(p) == {
            "jobs",
            "always",
            "download",
            "download_gb",
            "unknown_sizes",
            "disk_free_gb",
            "memory_gb",
            "memory_measured",
            "machine",
        }
        assert chosen(p) == {
            "es": "whisper-x",
            "auto": "whisper-x",
            "translation": None,
            "assistant": None,
        }
        assert p["jobs"]["assistant"]["cannot"].startswith("This Mac has 8 GB;")
        assert p["machine"]["memory_gb"] == 8.0 and p["machine"]["budget_gb"] == 2.0
        assert p["download"] == ["gate-x", "whisper-x"]

        bad = {
            "": "want must be read, translate or assist",
            "want=fly&languages=es": "want must be read, translate or assist",
            "want=read": "languages: give the languages spoken",
            "want=read&languages=,": "languages: give the languages spoken",
            "want=read&languages=es_ES": "languages: 'es_ES' is not a BCP-47 language tag",
            "want=translate&languages=es": "into: give the languages to translate into",
            "want=translate&languages=es&into=auto": "into: 'auto' is not a BCP-47",
        }
        for query, error in bad.items():
            status, body = r.call("GET", f"/api/manage/models/plan?{query}")
            assert status == 400 and body["error"].startswith(error), (query, body)
        # The same rules as the rest of the controls: only on this machine.
        monkeypatch.setattr(Handler, "_is_local", lambda self: False)  # as if from the LAN
        assert r.call("GET", "/api/manage/models/plan?want=read&languages=es")[0] == 403
    finally:
        r.close()


def test_with_a_graphics_card_the_models_go_in_its_memory_and_the_machine_reads_as_before(
    tmp_path: Path, monkeypatch
) -> None:
    """The card's memory is budgeted beside the computer's: its 12 GB and 10 of the computer's
    16 (16 GB of unified memory would give 10.0 in all). What the models' views say of the
    machine has a Mac's keys, and names the card's memory and each memory's budget."""
    monkeypatch.setattr(cat, "machine", lambda: CARD_12)
    r = Running(make_app(tmp_path, stations={}, models=models("vad-x")))
    try:
        status, p = r.call("GET", "/api/v1/models/plan?want=read&languages=es")
        assert status == 200, p
        assert p["machine"]["budget_gb"] == 22.0 and p["machine"]["gpu_limit_gb"] == 12.0
        fits_together(p)
        status, view = r.call("GET", "/api/v1/models")
        assert status == 200 and view["machine"] == p["machine"]
        monkeypatch.setattr(cat, "machine", lambda: MAC_32)
        mac = r.call("GET", "/api/v1/models")[1]["machine"]
        assert mac["budget_gb"] == 21.3
        card = {"gpu_memory_gb": 12.0, "gpu_budget_gb": 12.0, "cpu_budget_gb": 10.0}
        assert set(p["machine"]) == set(mac) | set(card)
        assert {k: p["machine"][k] for k in card} == card
    finally:
        r.close()


def test_with_a_graphics_card_models_measured_together_count_by_their_estimates(
    tmp_path: Path, monkeypatch
) -> None:
    """A measurement is one process's footprint in unified memory, which says nothing of a
    card's: there the writer and Speech-X count by their estimates, as models never measured."""
    pair = MeasuredSet(("speech-x", "writer-x"), 6.0, 5.1, "a test run")
    url = "/api/v1/models/plan?want=translate&languages=es,auto&into=en"
    monkeypatch.setattr(cat, "machine", lambda: CARD_12)
    r = Running(make_app(tmp_path, stations={}, models=models(measured=(pair,))))
    try:
        status, p = r.call("GET", url)
        assert status == 200, p
        assert chosen(p) == {"es": "speech-x", "auto": "whisper-x", "translation": "writer-x"}
        assert p["memory_gb"] == 10.4 and p["memory_measured"] == []  # the estimates
        jobs = [*p["jobs"]["speech"], p["jobs"]["translation"]]
        assert all(o["memory_measured"] is None for job in jobs for o in job["options"])
        monkeypatch.setattr(cat, "machine", lambda: MAC_16)  # on a Mac, the measurement counts
        p = r.call("GET", url)[1]
        assert p["memory_gb"] == 7.8 and [ms["models"] for ms in p["memory_measured"]] == [
            ["speech-x", "writer-x"]
        ]
    finally:
        r.close()


def test_with_a_graphics_card_each_model_goes_in_the_memory_it_computes_in(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """With a card, the models on the GPU share its memory and those on the CPU (MADLAD) the
    computer's: a 2 GB card holds Speech-X, and the computer the translator beside it, where one
    budget of 2 GB would hold only one of the two. What the plan says they need and what it
    says Wavescribe may use both count the two memories, each one's share is said, and a model
    too big for the card is told against the card's memory. A machine that isn't a Mac is
    called a computer."""
    card = dataclasses.replace(CARD_12, gpu_memory_gb=2.0)
    monkeypatch.setattr(cat, "machine", lambda: card)
    monkeypatch.setattr(platform, "MACHINE", "computer")
    r = Running(make_app(tmp_path, stations={}, models=models()))
    try:
        status, p = r.call("GET", "/api/v1/models/plan?want=translate&languages=es&into=en")
        assert status == 200, p
        assert chosen(p) == {"es": "speech-x", "translation": "words-x"}
        assert p["memory_gb"] == 2.5 and p["machine"]["budget_gb"] == 12.0  # 2 + 10
        assert p["machine"]["gpu_budget_gb"] == 2.0 and p["machine"]["cpu_budget_gb"] == 10.0
        fits_together(p)
        words = option(p["jobs"]["translation"], "words-x")
        assert words["fit"]["level"] == "good" and words["fit"]["available_gb"] == 10.0
        writer = option(p["jobs"]["translation"], "writer-x")
        assert writer["doesnt_fit"].startswith("Doesn't fit this computer") and not writer["fits"]
        assert writer["doesnt_fit"].endswith(
            "Wavescribe may use 2.0 GB of its graphics card's 2 GB."
        )
        assert option(p["jobs"]["speech"][0], "speech-x")["why"].startswith(
            "Recommended for Spanish on this computer: "
        )
        assert "Mac" not in json.dumps(p)
    finally:
        r.close()
    registry = models()(tmp_path / "cli")
    monkeypatch.setattr(ModelRegistry, "load", classmethod(lambda cls, *a, **k: registry))
    assert main(["models", "plan", "--want", "translate", "--languages", "es", "--into", "en"]) == 0
    assert capsys.readouterr().out.startswith(
        "This computer: 16 GB, and a graphics card with 2 GB; Wavescribe may use 12 GB for models "
        "(2 GB on the card, 10 GB of its own), and the recommended ones need about 2.5 GB together."
    )


def test_off_a_mac_the_machine_is_a_computer_with_no_graphics_card_known(
    tmp_path: Path, monkeypatch
) -> None:
    """Off a Mac nothing reads a graphics card's own memory yet, so the computer's memory is the
    one budget, as on a Mac; the models' view calls the machine a computer and names no card."""
    monkeypatch.setattr(platform, "IS_MAC", False)
    monkeypatch.setattr(platform, "MACHINE", "computer")
    cat.machine.cache_clear()
    r = Running(make_app(tmp_path, stations={}, models=models()))
    try:
        mc = r.call("GET", "/api/v1/models")[1]["machine"]
    finally:
        r.close()
        cat.machine.cache_clear()
    assert (mc["called"], mc["macos"]) == ("computer", None)
    assert not {"gpu_memory_gb", "gpu_budget_gb", "cpu_budget_gb"} & set(mc)


def test_the_command_line_gives_the_same_plan(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cat, "machine", lambda: MAC_64)
    monkeypatch.setattr(ModelRegistry, "local_path", lambda self, e: None)
    registry = real(tmp_path)
    monkeypatch.setattr(ModelRegistry, "load", classmethod(lambda cls, *a, **k: registry))
    assert main(["models", "plan", "--want", "read", "--languages", "es-ES,auto"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("This Mac: 64 GB; Wavescribe may use 51.8 GB for models")
    assert "\nSpeech, auto\n  recommended  whisper-large-v3-turbo (1.5 GB)\n" in out
    assert "  stronger     whisper-large-v3 (2.87 GB)\n" in out
    assert "Tested by us: Bake-off, pt-PT: 11" in out
    assert "To download: silero-vad-v6, yamnet, parakeet-tdt-0.6b-v3" in out

    assert main(["models", "plan", "--want", "read", "--languages", "es-ES", "--json"]) == 0
    p = json.loads(capsys.readouterr().out)
    assert chosen(p) == {"es-ES": "parakeet-tdt-0.6b-v3"}
    assert main(["models", "plan", "--want", "translate", "--languages", "es-ES"]) == 2
    assert capsys.readouterr().err.startswith(
        "wavescribe: into: give the languages to translate into"
    )


@pytest.mark.parametrize("machine", [MAC_8, MAC_64])
def test_models_view_recommends_as_before(tmp_path: Path, monkeypatch, machine) -> None:
    """``models_view`` and the plan share how speech models are chosen; what it recommended
    for a station is unchanged (the chain's order, those too big left out)."""
    monkeypatch.setattr(cat, "machine", lambda: machine)
    big = models(changed={"speech-new": {"size_gb": 3.0}})
    r = Running(make_app(tmp_path, stations={}, models=big))
    try:
        stream = {"stream": "http://example.test/uno", "language": "es-ES", "name": "Uno"}
        assert r.call("POST", "/api/manage/stations", stream)[0] == 200
        view = r.call("GET", "/api/manage/models")[1]
        got = [p["id"] for p in view["recommended"]["es-ES"]]
        whys = [p["why"] for p in view["recommended"]["es-ES"]]
        if machine is MAC_64:
            assert got == ["speech-new", "speech-x", "whisper-x"]
            assert whys[0].startswith("first choice for es-ES; fits")
        else:
            assert got == ["speech-x", "whisper-x"]
            assert whys[0].startswith("first choice for es-ES; instead of speech-new (too big")
        assert view["machine"]["budget_gb"] == round(machine.budget_gb, 1)
    finally:
        r.close()
