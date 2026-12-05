# SPDX-License-Identifier: Apache-2.0
"""What the page's Settings → Languages, Internet and Radio → My setup need beyond
``App``: views of the model registry with this machine's fit, downloads, the station and model
catalogues, language detection for a new stream, and the SDR dongles.

Everything that touches the network here runs only when someone clicks for it on the
machine itself (ARCHITECTURE.md, "Network use").
"""

from __future__ import annotations

import dataclasses
import logging
import re
import threading
import time
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe import platform
from wavescribe.config import _BCP47, ConfigError, SdrDevice
from wavescribe.dsp import check_tunable, frequency_hz
from wavescribe.home import DATA_DIR
from wavescribe.languages import language_name
from wavescribe.models import backends
from wavescribe.radio.bandplan import kind_given
from wavescribe.radio.words import joined, receiver_name, sentence, them, told_names
from wavescribe.ready import mac_app, tool_missing
from wavescribe.refusal import Refusal
from wavescribe.registry import (
    CATALOG_MODELS_PATH,
    MeasuredSet,
    ModelEntry,
    ModelError,
    ModelRegistry,
    parse_entry,
)
from wavescribe.settings import device_dict, dumps
from wavescribe.units import GB

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.catalog.models import Machine
    from wavescribe.sources.sdr import RtlSdrDevice

log = logging.getLogger(__name__)

STATION_SNAPSHOT = DATA_DIR / "catalog" / "radio-browser.json.gz"


class AdminError(ValueError):
    pass


class ReceiverRefusal(AdminError, Refusal):
    """A refusal about a receiver, with its ``code`` (wavescribe/refusal.py)."""


def refuse_unreached(
    d: SdrDevice,
    center_mhz: Any,  # allowed: as a request gave it; a non-number is the stations file's
    sample_rate: Any = None,  # allowed: as center_mhz
) -> None:
    """ReceiverRefusal ``not_reached`` when receiver ``d``'s own tuner doesn't go to
    ``center_mhz``, and ``path_switch`` when its window there, ``sample_rate`` wide (None: its
    own), would cross its upconverter's switch. A number that isn't a frequency or a rate is
    left to the stations file's own check."""
    from wavescribe.sources import sdr

    try:
        center_hz = frequency_hz(center_mhz)
    except ValueError:
        return
    try:  # this receiver's own tuner, once known
        check_tunable(center_hz, sdr.reach(d.serial), f"Receiver {receiver_name(d.id)}")
    except ValueError as e:
        raise ReceiverRefusal(sentence(str(e)), "not_reached") from e
    rate = sample_rate if sample_rate is not None else d.sample_rate
    if isinstance(rate, int | float) and not isinstance(rate, bool) and rate > 0:
        refuse_across_switch(d, center_hz, int(rate))


def refuse_across_switch(d: SdrDevice, center_hz: int, sample_rate: int | None = None) -> None:
    """ReceiverRefusal ``path_switch`` when receiver ``d`` centred at ``center_hz`` would take
    in both sides of its upconverter's switch, of which it hears only one; its window is
    ``sample_rate`` wide (None: its own)."""
    from wavescribe.radio.bandplan import mhz_text, one_path
    from wavescribe.sources import sdr

    s, half = sdr.reach(d.serial).switch_hz, (sample_rate or d.sample_rate) // 2
    if s is None or one_path(s, center_hz - half, center_hz + half):
        return
    raise ReceiverRefusal(
        f"Receiver {receiver_name(d.id)} at {mhz_text(center_hz / 1e6)} MHz would take in both "
        f"sides of {mhz_text(s / 1e6)} MHz, where it switches between shortwave and the bands "
        f"above, and hears only one: centre it below {mhz_text((s - half) / 1e6)} MHz, or at "
        f"{mhz_text((s + half) / 1e6)} MHz or above.",
        "path_switch",
    )


class UnknownReceiver(ReceiverRefusal):
    """No receiver has that id: 404 with code ``not_found``, as wherever a receiver is named."""

    def __init__(self, device_id: str) -> None:
        super().__init__(f"There is no receiver {device_id!r}.", "not_found", receiver=device_id)


def known_receiver(app: App, device_id: str) -> str:
    """``device_id``, when a receiver has it; else ``UnknownReceiver`` (404 ``not_found``)."""
    if not any(d.id == device_id for d in app.config.devices):
        raise UnknownReceiver(device_id)
    return device_id


# -- models ------------------------------------------------------------------------------------


def models_view(app: App) -> dict[str, Any]:
    from wavescribe.asr.language import AUTO, detects_languages, tells_languages
    from wavescribe.catalog import models as cat

    reg = app.registry
    m = cat.machine()
    plan = app.plan
    status = app.pipeline.status()["models"]
    used: dict[str, list[str]] = {}
    for sid, (entry, _) in plan.asr.items():
        used.setdefault(entry.id, []).append(sid)
    for label, item in (
        ("translation", plan.mt),
        ("voice activity", plan.vad),
        ("music gate", plan.gate),
    ):
        if item is not None:
            used.setdefault(item[0].id, []).append(label)
    chains = reg.chains()
    entries = []
    sizes: dict[str, float | None] = {}
    for e in reg.entries():
        path = reg.local_path(e)
        size = _size(e, path)
        sizes[e.id] = size
        # A speech model removed a moment ago stays in memory until it is let go as idle.
        mt_loaded = status["mt"] is not None and plan.mt is not None and plan.mt[0].id == e.id
        loaded = path is not None and (e.id in status["asr"] or mt_loaded)
        f = cat.fit(e.capability, size, m, backend=e.backend)
        entries.append(
            {
                "id": e.id,
                "name": e.name,
                "summary": e.summary,
                "capability": e.capability,
                "backend": e.backend,
                # "whisper": re-checks lines heard in another language (registry.ModelEntry).
                "family": e.family,
                "tier": e.tier,
                "license": e.license,
                "license_url": e.license_url,
                "languages": list(e.languages),
                "attribution": e.attribution,
                "notes": e.notes,
                "tested": e.tested,
                "origin": e.origin,
                "upstream": e.upstream,
                "revision": e.revision,
                "gated": e.gated,
                "unsafe_targets": list(e.unsafe_targets),
                "installed": path is not None,
                "size_gb": size,
                # Downloaded but not whole on disk: what is wrong, in a few words ("tokenizer.json
                # is missing"); its Download fetches again only that. None otherwise.
                "damaged": reg.damaged.get(e.id),
                # Wavescribe downloaded it, so it can remove it (never a model at a path you gave).
                "removable": e.kind != "local",
                **_room(reg, e, path),
                # Whether it can be the speech model of a station in language "auto" (asr only).
                "detects_languages": detects_languages(e, path),
                # Whether it does, or will once downloaded (a Whisper that knows more than one
                # language): what the page offers a station in language "auto" to download.
                "tells_languages": e.capability == "asr" and tells_languages(e, path),
                "accepted": reg.licenses.accepted(e),
                "fit": dataclasses.asdict(f),
                "speed": cat.speed_hint(e.capability, size, m, backend=e.backend) if size else None,
                "in_use": used.get(e.id, []),
                "loaded": loaded,
                "error": status["errors"].get(e.id),
                "chain_position": (
                    chains.get(e.capability, []).index(e.id) + 1
                    if e.id in chains.get(e.capability, [])
                    else None
                ),
            }
        )
    # What the person's choices need, no more: a speech model for each language written down
    # here (a station only listened to needs none, one another machine writes down neither).
    written = [s for s in app.config.stations if not s.remote and s.transcribe]
    languages = sorted({s.language for s in written})
    # Language "auto" takes a model that tells languages apart and knows each language such a
    # station may be (asr/language.py, plan_detecting), downloaded or not yet.
    maybe = {t for s in written if s.language == AUTO for t in s.languages}
    recommended = {
        lang: [
            {"id": i, "why": why}
            for i, why in speech_picks(lang, reg.chain("asr"), m, sizes, reg.local_path, maybe)[0]
        ]
        for lang in languages
    }
    translators = [
        {"id": i, "why": why}
        for i, why in cat.recommend("translate", "*", reg.chain("translate"), m, sizes)
    ]
    # A translator only once a language was chosen to translate into; until then it is offered
    # as optional, for what else it does (summaries, questions, rules in your words).
    optional: dict[str, list[dict[str, str]]] = {}
    if translation_wanted(app):
        recommended["translation"] = translators
    else:
        optional["translation"] = translators
    return {
        "machine": _machine_view(m),
        "models": entries,
        "chains": chains,
        "downloads": app.downloads.status(),
        "recommended": recommended,
        "optional": optional,
        "llm": writer_model(reg, [t["id"] for t in translators]),
        "loading": status["loading"],
        "recheck": app.recheck_view(),  # Whisper's second opinion (GET /api/v1/recheck)
    }


def speech_picks(
    language: str,
    entries: list[ModelEntry],
    m: Machine,
    sizes: dict[str, float | None],
    path_of: Callable[[ModelEntry], Path | None],
    maybe: Iterable[str] = (),
) -> tuple[list[tuple[str, str]], list[ModelEntry]]:
    """The speech models for ``language`` among ``entries`` (in the order to prefer them), best
    first, each with the reason (``catalog.models.recommend``: those too big for this machine
    left out), and every model that would do were it not too big. A model does if it knows the
    language; for language ``auto``, if it tells languages apart (``tells_languages``, from the
    model on disk once downloaded: ``path_of``) and knows each of ``maybe``, the languages such
    a station may be (``plan_detecting``'s test)."""
    from wavescribe.asr.language import AUTO, tells_languages
    from wavescribe.catalog import models as cat

    hints = tuple(maybe)

    def does(e: ModelEntry) -> bool:
        if language != AUTO:
            return e.supports(language)
        return tells_languages(e, path_of(e)) and all(e.supports(t) for t in hints)

    purpose = "telling languages apart" if language == AUTO else language
    picks = cat.recommend("asr", language, entries, m, sizes, accepts=does, purpose=purpose)
    return picks, [e for e in entries if e.capability == "asr" and does(e)]


def translation_wanted(app: App) -> bool:
    """Whether a choice of the person's needs a translation model: the home's languages (what
    summaries and the reasons rules give are written in, and new stations translated into),
    or a station written down here and translated into a language not its own (its own
    languages, or the home's it follows). Never while the home is ``unset`` or ``none`` and no
    station translates."""
    if app.home_language_view()["state"] == "set":
        return True
    return any(s.translation_targets for s in app.config.stations if not s.remote)


def writer_model(reg: ModelRegistry, fitting: list[str]) -> str | None:
    """The model that writes summaries, answers questions and checks the rules described in
    words (an LLM): the first in the translators' order that is installed, else
    the first of ``fitting`` (the translators that fit this machine, best first) that is one;
    None when no such model fits."""
    llms = [e for e in reg.chain("translate") if writes_words(e)]
    for e in llms:
        if reg.local_path(e) is not None:
            return e.id
    ids = {e.id for e in llms}
    return next((i for i in fitting if i in ids), None)


def writes_words(e: ModelEntry) -> bool:
    """Whether a translator can also write summaries and answers and read rules: an LLM."""
    return backends.writes(e.backend)


def _size(e: ModelEntry, path: Path | None) -> float | None:
    """A model's weights in GB: the registry's size, else what it takes on disk once there."""
    from wavescribe.catalog import models as cat

    return e.size_gb or (cat.installed_size_gb(path) if path else None)


def _machine_view(m: Machine) -> dict[str, Any]:
    machine = dataclasses.asdict(m)
    machine.update(gpu_limit_gb=round(m.gpu_limit_gb, 1), budget_gb=round(m.budget_gb, 1))
    machine["called"] = platform.MACHINE  # what the page calls it, as the plan's sentences do
    if m.unified:
        del machine["gpu_memory_gb"]  # one memory and one budget, as a Mac's view has always been
    else:
        # budget_gb counts both memories, as the plan's total does: each one's is named too.
        machine.update(
            gpu_budget_gb=round(m.budget_for("gpu"), 1),
            cpu_budget_gb=round(m.budget_for("cpu"), 1),
        )
    return machine


PLAN_WANTS = ("read", "translate", "assist")
# What a pick's ``why`` says of the speech detector and the music filter.
ALWAYS_WHY = {
    "vad": "the speech detector: every station written down needs it",
    "gate": "the music filter: it keeps songs from being written down",
}


# The words a translator measured inventing content gets, whatever the language (as the page's).
UNSAFE = "Unsafe: in our tests it invented facts in translation."


@dataclasses.dataclass
class _Job:
    """One job of a plan: the models that do it, in the order to prefer them."""

    key: str  # "speech:<language>", "translation" or "assistant"
    purpose: str  # "Spanish", "telling languages apart", "translating into English"…
    model: str  # how ``cannot`` names the model: "the speech model for Spanish"
    none: str  # why none will do when none knows the language(s)
    models: list[ModelEntry]


# The page's switch for the second listen (frontend lib/recheck.ts RECHECK_LABEL) and where it
# is (manage/Manage.tsx's Languages page, manage/Models.tsx's Speech recognition).
RECHECK_SWITCH = "Listen again to lines heard as another language"
RECHECK_PLACE = "Settings → Languages"


def models_plan(  # noqa: C901 - one recommendation for each job (speech per language, translation, the assistant), each with its choices
    reg: ModelRegistry,
    want: str | None,
    languages: str | None,
    into: str | None,
    recheck: bool = True,
) -> dict[str, Any]:
    """What to download for what the person wants on this Mac, before any station exists (the
    first start), and the choice behind it: ``want`` is ``read`` (written down), ``translate``
    (also translated into ``into``) or ``assist`` (also summaries and answers); ``languages``
    are those spoken (``auto``: detected), comma-separated, as ``into`` is.

    Each job (speech per language, translation, assistant) recommends one model for this Mac
    and offers every other model that does the job, each with its reason and its cost. The
    recommended models fit this Mac's budget together (``Machine.budget_gb``; with a card,
    each memory its own, ``Machine.budget_for``): the translator
    is placed first, then the model that writes, then speech, each the first in its order that
    fits beside those already placed; if no translator leaves room for every language, speech
    is placed first. The order: the chain's models measured first, then the registry's other
    models of the kind, measured first. A stronger model (an entry's ``stronger_than``) is
    offered where it fits with room beside the others; where none is listed, the job says so.
    With the second listen on (``recheck``), a Whisper downloaded beside a speech model that
    isn't one stays loaded with it, to listen again to its lines heard as another language
    (asr/recheck.py): that Whisper's option counts both, and says so with the way out.
    Reads the registry and the disk, no more: no network, no download, no model loaded."""
    from wavescribe import modelfetch
    from wavescribe.asr.language import AUTO, tells_languages
    from wavescribe.asr.recheck import is_whisper
    from wavescribe.catalog import models as cat
    from wavescribe.invocation import typed
    from wavescribe.registry import hub_cache

    want, spoken, targets = _plan_query(want, languages, into)
    m = cat.machine()
    paths = {e.id: reg.local_path(e) for e in reg.entries()}
    sizes = {e.id: _size(e, paths[e.id]) for e in reg.entries()}

    def alone(e: ModelEntry, beside_gb: float = 0.0) -> Any:
        return cat.fit(e.capability, sizes[e.id], m, other_loaded_gb=beside_gb, backend=e.backend)

    # A measurement is one process's footprint in unified memory, which says nothing of a
    # card's: there each model counts by its estimate.
    measured = reg.measured_memory if m.unified else ()
    sets = sorted(measured, key=lambda ms: -len(ms.models))

    def together(chosen: Iterable[ModelEntry]) -> tuple[float, list[MeasuredSet], bool]:
        """The memory the models need together, each once: models measured loaded together
        (``reg.measured_memory``) by that measurement's peak, the others by their estimate; the
        measurements used; and whether every model was in one (nothing estimated)."""
        left = {e.id: e for e in chosen}
        used = []
        for ms in sets:
            if all(i in left for i in ms.models):
                used.append(ms)
                for i in ms.models:
                    del left[i]
        estimated = sum(alone(e).need_gb or 0.0 for e in left.values())
        return sum(ms.peak_gb for ms in used) + estimated, used, bool(used) and not left

    def gb(chosen: Iterable[ModelEntry]) -> float:
        return together(chosen)[0]

    def sharing(es: Iterable[ModelEntry], e: ModelEntry) -> list[ModelEntry]:
        """Those of ``es`` in the memory ``e`` takes: every one on unified memory; with a card,
        those on the CPU beside one on the CPU, the others beside one on the card."""
        if m.unified:
            return list(es)
        on_cpu = backends.device_of(e.backend) == "cpu"
        return [x for x in es if (backends.device_of(x.backend) == "cpu") == on_cpu]

    def budget(e: ModelEntry) -> float:
        return m.budget_for(backends.device_of(e.backend))

    def fits(chosen: Iterable[ModelEntry]) -> bool:
        """Whether ``chosen`` fit together: each in the budget of its memory, beside those that
        share it."""
        es = list(chosen)
        return all(gb(sharing(es, e)) <= budget(e) + 1e-9 for e in es)

    def beside(others: Iterable[ModelEntry], e: ModelEntry) -> tuple[str, float]:
        """How ``e`` fits beside those of ``others`` that share its memory, judged as ``cat.fit``
        judges one model (the share of the room left that it takes), and the memory they all
        need together."""
        rest = [x for x in sharing(others, e) if x.id != e.id]
        base, total = gb(rest), gb([*rest, e])
        room, need = max(0.0, budget(e) - base), total - base
        level = (
            "too_big" if need > room + 1e-9 else "tight" if need > cat.GOOD_SHARE * room else "good"
        )
        return level, total

    def on(e: ModelEntry) -> str:
        """Where ``e`` takes its room, after "may use": this machine, or with a graphics card the
        card, for a model that computes on it."""
        if _on_card(m, e):
            return f"on this {platform.MACHINE}'s graphics card"
        return f"on this {platform.MACHINE}"

    def of_budget(total: float, chosen: list[ModelEntry]) -> str:
        """What models need of the budget of the last one's memory, after "they need": measured
        where every one of them was measured loaded with the others, else about."""
        room = budget(chosen[-1])
        if together(chosen)[2]:
            return f"{total:.1f} GB, measured at the peak, of the {room:.1f} GB Wavescribe may use"
        return f"about {total:.1f} GB of the {room:.1f} GB Wavescribe may use"

    def ordered(capability: str, does: Callable[[ModelEntry], bool]) -> list[ModelEntry]:
        chain = reg.chain(capability)
        known = {e.id for e in chain}
        rest = [e for e in reg.entries() if e.capability == capability and e.id not in known]
        return [e for e in [*_measured_first(chain), *_measured_first(rest)] if does(e)]

    speech: list[_Job] = []
    for lang in spoken:
        if lang == AUTO:
            speech.append(
                _Job(
                    f"speech:{lang}",
                    "telling languages apart",
                    "the speech model that tells languages apart",
                    "No speech model here tells languages apart.",
                    ordered("asr", lambda e: tells_languages(e, paths.get(e.id))),
                )
            )
        else:
            name = language_name(lang)
            speech.append(
                _Job(
                    f"speech:{lang}",
                    name,
                    f"the speech model for {name}",
                    f"No speech model here knows {name}.",
                    ordered("asr", lambda e, lang=lang: e.supports(lang)),
                )
            )
    translation = assistant = None
    if want != "read":
        # What a translator reads and what it writes: the languages spoken, and those asked for.
        both = list(dict.fromkeys([*(t for t in spoken if t != AUTO), *targets]))

        def knows(e: ModelEntry) -> bool:
            return all(e.supports(t) for t in both)

        chain = reg.chain("translate")
        into_words = f"translating into {joined([language_name(t) for t in targets])}"
        translation = _Job(
            "translation",
            into_words,
            "the translation model",
            _none_knows("No translation model here knows", chain, both),
            ordered("translate", knows),
        )
        if want == "assist":
            llms = [e for e in reg.entries() if e.capability == "translate" and writes_words(e)]
            none = (
                _none_knows("No model here that writes summaries and answers knows", llms, both)
                if llms
                else "No model here writes summaries and answers."
            )
            assistant = _Job(
                "assistant",
                "summaries and answers",
                "the model that writes summaries and answers",
                none,
                ordered("translate", lambda e: writes_words(e) and knows(e)),
            )
    jobs = [*speech, *(j for j in (translation, assistant) if j is not None)]
    # What fits this Mac alone, a model already downloaded first: it is the one that runs.
    fitting = {
        j.key: sorted(
            (e for e in j.models if alone(e).level != "too_big"), key=lambda e: paths[e.id] is None
        )
        for j in jobs
    }

    def place(j: _Job, chosen: dict[str, ModelEntry]) -> None:
        """Give job ``j`` the first of its models that fits beside ``chosen``, if one does."""
        if j is assistant and chosen.get("translation") in fitting[j.key]:
            chosen[j.key] = chosen["translation"]  # the translator writes too: one model
            return
        for e in fitting[j.key]:
            if fits([*chosen.values(), e]):
                chosen[j.key] = e
                return

    def place_speech(chosen: dict[str, ModelEntry]) -> dict[str, ModelEntry]:
        """Speech beside ``chosen``: each language the first of its models that fits; or, when
        that leaves a language out, one model for every language, where one fits."""
        each = dict(chosen)
        for j in speech:
            place(j, each)
        able = [j for j in speech if fitting[j.key]]
        if all(j.key in each for j in able):
            return each
        for e in fitting[able[0].key]:
            if all(e in fitting[j.key] for j in able) and fits([*chosen.values(), e]):
                return {**chosen, **{j.key: e for j in able}}
        return each

    wanted = [j for j in jobs if fitting[j.key]]
    best: dict[str, ModelEntry] | None = None
    if translation is not None and fitting["translation"]:
        for t in fitting["translation"]:
            tried = {"translation": t}
            if assistant is not None:
                place(assistant, tried)
            tried = place_speech(tried)
            if all(j.key in tried for j in wanted):
                best = tried
                break
    if best is None:  # no translator leaves room for every job: speech first
        best = place_speech({})
        for j in (translation, assistant):
            if j is not None:
                place(j, best)

    def names(es: Iterable[ModelEntry]) -> str:
        return joined(list(dict.fromkeys(e.name or e.id for e in es))) or "nothing"

    def twin_words(
        e: ModelEntry, twin: ModelEntry, others: list[ModelEntry], total: float, over: bool
    ) -> str:
        """Why Whisper ``e`` downloaded beside ``twin`` stays loaded with it, what they need with
        the other jobs' models (measured: on which Mac, only where every one was measured on the
        same one), and the one way out."""
        t = twin.name or twin.id
        _, used, every = together([twin, *others, e])
        chips = {x.chip for x in used}
        if every and len(chips) == 1 and "" not in chips:
            [chip] = chips
            a = "an" if chip[:1] in "AEIOU" else "a"
            fig = f"{total:.1f} GB at the peak, measured on {a} {chip}"
        elif every:
            fig = f"{total:.1f} GB at the peak, measured"
        else:
            fig = f"about {total:.1f} GB"
        need = f"with {names(others)} they need {fig}" if others else f"they need {fig}"
        said = (
            f"Downloaded beside {t}, it listens again to lines {t} heard as another "
            f"language, so both stay loaded: {need}"
        )
        where = f"in {RECHECK_PLACE} (or {typed('models recheck off')})"
        if over:
            return (
                f"{said}, more than the {budget(e):.1f} GB Wavescribe may use {on(e)}. "
                f"Switch “{RECHECK_SWITCH}” off {where} first."
            )
        return f"{said}. With “{RECHECK_SWITCH}” off {where}, it isn't loaded beside {t}."

    def job_view(j: _Job) -> dict[str, Any]:
        rec = best.get(j.key)
        others = [e for k, e in best.items() if k != j.key]
        stronger, no_stronger = None, None
        if rec is not None:
            better = [e for e in j.models if rec.id in e.stronger_than]
            roomy = [e for e in better if beside(others, e)[0] == "good"]
            if roomy:
                stronger = roomy[0]
            elif better:
                level, total = beside(others, better[0])
                near = sharing(others, better[0])
                where = " beside the other models" if near else ""
                room = (
                    f"it would only just fit{where}"
                    if level == "tight"
                    else f"this {platform.MACHINE} hasn't the room for it{where}"
                )
                need = "together they need" if near else "it needs"
                spent = of_budget(total, [*near, better[0]])
                no_stronger = (
                    f"{better[0].name or better[0].id} could do this better, but "
                    f"{room}: {need} {spent}."
                )
            else:
                no_stronger = f"Nothing listed does this better than {rec.name or rec.id}."
        first = fitting[j.key][0] if fitting[j.key] else None
        options = []
        for e in j.models:
            f = alone(e)
            # Downloaded beside this job's speech model, a Whisper also re-checks its lines (a
            # station whose language is detected has none to re-check: no Whisper is chosen).
            twin = (
                rec
                if recheck
                and j.key.startswith("speech:")
                and j.key != f"speech:{AUTO}"
                and rec is not None
                and is_whisper(e)
                and not is_whisper(rec)
                else None
            )
            here, total = beside(others if twin is None else [twin, *others], e)
            near = sharing(others, e)
            _, used, _all = together([*others, e])  # in its place: what memory_measured says
            ms = next((x for x in used if e.id in x.models), None)
            role = (
                "recommended"
                if rec is not None and e.id == rec.id
                else "stronger"
                if stronger is not None and e.id == stronger.id
                else "doesnt_fit"
                if f.level == "too_big"
                else "alternative"
            )
            if f.level == "too_big":
                card = "graphics card's " if _on_card(m, e) else ""
                doesnt = (
                    f"Doesn't fit this {platform.MACHINE}: it needs about {f.need_gb:.1f} GB, "
                    f"and Wavescribe may use {f.available_gb:.1f} GB of its {card}"
                    f"{m.memory_for(backends.device_of(e.backend)):g} GB."
                )
            elif twin is not None and here == "too_big":
                doesnt = twin_words(e, twin, near, total, over=True)
            elif here == "too_big" and near:
                doesnt = (
                    f"Fits this {platform.MACHINE}, but not beside {names(near)}: together "
                    "they need "
                    f"{of_budget(total, [*near, e])}."
                )
            else:
                doesnt = None
            if role == "recommended":
                if paths[e.id] is not None:
                    why = (
                        f"Recommended for {j.purpose} on this {platform.MACHINE}: it is already "
                        "downloaded."
                    )
                elif first is not None and first.id != e.id:
                    why = (
                        f"Recommended for {j.purpose} on this {platform.MACHINE}: "
                        f"{first.name or first.id} "
                        f"would come first, but doesn't fit beside {names(others)}; this "
                        "one does."
                    )
                else:
                    why = f"Recommended for {j.purpose} on this {platform.MACHINE}: " + (
                        "the one we tested first for this."
                        if _measured(e)
                        else "none we tested does this."
                    )
                if here == "tight":
                    why += " It fits, but tightly."
            elif role == "stronger":
                why = f"For a {platform.MACHINE} with room: {e.stronger_why or e.summary}."
            elif doesnt is not None:
                why = doesnt
            else:
                why = (
                    f"{_compared(sizes[e.id], sizes[rec.id], rec.name or rec.id)} "
                    if rec is not None
                    else ""
                ) + f"{e.summary or e.id}."
            if twin is not None and doesnt is None:
                why = f"{why} {twin_words(e, twin, near, total, over=False)}"
            options.append(
                {
                    "id": e.id,
                    "name": e.name,
                    "summary": e.summary,
                    "role": role,
                    "fits": f.level != "too_big",
                    "fits_beside": here != "too_big",
                    "size_gb": sizes[e.id],
                    "download_gb": 0.0 if paths[e.id] is not None else sizes[e.id],
                    "memory_gb": None if f.need_gb is None else round(f.need_gb, 1),
                    "memory_measured": _measured_memory(ms, e, reg) if ms else None,
                    "installed": paths[e.id] is not None,
                    "measured": _measured(e),
                    "tested": e.tested,
                    "evidence": _evidence(e),
                    "why": why,
                    "doesnt_fit": doesnt,
                    "unsafe": UNSAFE if j.key == "translation" and e.unsafe_targets else None,
                    "fit": dataclasses.asdict(f),
                    "tier": e.tier,
                    "license": e.license,
                    "accepted": reg.licenses.accepted(e),
                }
            )
        rank = {"recommended": 0, "stronger": 1, "alternative": 2, "doesnt_fit": 3}
        options.sort(key=lambda o: rank[o["role"]])  # stable: each in its order
        if rec is not None:
            cannot = None
        elif fitting[j.key]:
            least = min(fitting[j.key], key=lambda e: beside(others, e)[1])
            total = beside(others, least)[1]
            near = sharing(others, least)
            cannot = (
                f"No room beside {names(near)}: with {j.model} they need "
                f"{of_budget(total, [*near, least])} {on(least)}."
            )
        else:
            cannot = _cannot(m, sizes, j.models, j.none, j.model)
        return {
            "recommended": rec.id if rec else None,
            "options": options,
            "cannot": cannot,
            "stronger": stronger.id if stronger else None,
            "no_stronger": no_stronger,
        }

    always = []
    for capability in ("vad", "gate"):
        # As "Download what's missing" counts them: one installed, else the first in its order.
        chain = reg.chain(capability)
        kind = [*chain, *(e for e in reg.entries() if e.capability == capability)]
        chosen = next((e for e in kind if paths[e.id] is not None), next(iter(chain), None))
        if chosen is not None:
            f = alone(chosen)
            always.append(
                {
                    "id": chosen.id,
                    "name": chosen.name,
                    "summary": chosen.summary,
                    "size_gb": sizes[chosen.id],
                    "installed": paths[chosen.id] is not None,
                    "fit": dataclasses.asdict(f),
                    "why": f"{ALWAYS_WHY[capability]}; {f.reason}",
                    "measured": _measured(chosen),
                    "tested": chosen.tested,
                    "tier": chosen.tier,
                    "license": chosen.license,
                    "accepted": reg.licenses.accepted(chosen),
                }
            )

    views = {j.key: job_view(j) for j in jobs}
    picked = [*(p["id"] for p in always), *(e.id for e in best.values())]
    download = list(dict.fromkeys(i for i in picked if paths[i] is None))
    # Where the downloads go (the Hugging Face cache, or the models folder for a model from a
    # URL); with nothing to download, both. The least free of those disks.
    places = {
        modelfetch.target_dir(reg, reg.get(i)) for i in download if reg.get(i).kind != "local"
    } or {hub_cache(), reg.models_dir}
    free = min(modelfetch.free_bytes(p) for p in places)
    assistant_view = None
    if assistant is not None:
        same = best.get("assistant") is not None and best.get("assistant") == best.get(
            "translation"
        )
        assistant_view = {**views["assistant"], "same_as": "translation" if same else None}
    return {
        "jobs": {
            "speech": [{"language": lang, **views[f"speech:{lang}"]} for lang in spoken],
            "translation": views["translation"] if translation is not None else None,
            "assistant": assistant_view,
        },
        "always": always,
        "download": download,
        "download_gb": round(sum(sizes[i] or 0.0 for i in download), 2),
        "unknown_sizes": [i for i in download if sizes[i] is None],
        "disk_free_gb": round(free / GB, 1),
        # What the recommended models need together, of what Wavescribe may use on this Mac,
        # and the measurements of models loaded together that it counts.
        "memory_gb": round(gb(best.values()), 1),
        "memory_measured": [dataclasses.asdict(ms) for ms in together(best.values())[1]],
        "machine": _machine_view(m),
    }


def _measured_memory(ms: MeasuredSet, e: ModelEntry, reg: ModelRegistry) -> str:
    """What a measurement of models loaded together says, in a sentence for the model ``e``."""
    others = [reg.get(i).name or i for i in ms.models if i != e.id]
    steady = f", {ms.steady_gb:g} GB steady" if ms.steady_gb is not None else ""
    if not others:
        return f"Measured by us loaded: {ms.peak_gb:g} GB at the peak{steady}."
    return (
        f"Measured by us loaded with {joined(others)}: {ms.peak_gb:g} GB together at the "
        f"peak{steady}."
    )


def _compared(size: float | None, other: float | None, name: str) -> str:
    """How a model's download compares with the recommended one's, in a few words."""
    if size is None or other is None or not other:
        return ""
    if size < 0.8 * other:
        return f"Smaller than {name} ({size:g} GB against {other:g} GB)."
    if size > 1.25 * other:
        return f"Larger than {name} ({size:g} GB against {other:g} GB)."
    return f"About the size of {name}."


def _evidence(e: ModelEntry) -> str:
    """What a model's place rests on, for someone choosing: our measurement, else its makers'
    word."""
    if _measured(e):
        return f"Tested by us: {e.tested.strip()}."
    if "*" in e.languages:
        return "Not tested by us; its makers say it takes any language."
    n = len(e.languages)
    return f"Not tested by us; its makers list {n} language{'s' if n != 1 else ''}."


def _plan_query(
    want: str | None, languages: str | None, into: str | None
) -> tuple[str, list[str], list[str]]:
    if want not in PLAN_WANTS:
        raise AdminError("want must be read, translate or assist")
    spoken = _tags(languages, "languages", auto=True)
    if not spoken:
        raise AdminError("languages: give the languages spoken, e.g. languages=pt-PT,uk, or auto")
    if want == "read":
        return want, spoken, []
    targets = _tags(into, "into")
    if not targets:
        raise AdminError("into: give the languages to translate into, e.g. into=en")
    return want, spoken, targets


def _tags(raw: str | None, where: str, *, auto: bool = False) -> list[str]:
    """Comma-separated BCP-47 tags, each once, in order (``auto`` too where it is allowed)."""
    from wavescribe.asr.language import AUTO

    tags = list(dict.fromkeys(t.strip() for t in (raw or "").split(",") if t.strip()))
    for tag in tags:
        if not (auto and tag == AUTO) and not _BCP47.fullmatch(tag):
            raise AdminError(
                f"{where}: {tag!r} is not a BCP-47 language tag: write one such as fr, es-MX "
                "or pt-BR"
            )
    return tags


def _measured(e: ModelEntry) -> bool:
    return bool(e.tested.strip())


def _measured_first(entries: list[ModelEntry]) -> list[ModelEntry]:
    """Models we measured first, in their order, then the others: one never measured is never
    recommended ahead of one that was."""
    return sorted(entries, key=lambda e: not _measured(e))


def _none_knows(start: str, models: list[ModelEntry], tags: list[str]) -> str:
    """Why no model of a job will do though some fit: the languages none of them knows, or,
    when each is known by one, that no one model knows them all."""
    unknown = [t for t in tags if not any(e.supports(t) for e in models)]
    if unknown:
        return f"{start} {joined([language_name(t) for t in unknown])}."
    return f"{start} all of {joined([language_name(t) for t in tags])}."


def _cannot(
    m: Machine, sizes: dict[str, float | None], could: list[ModelEntry], none: str, model: str
) -> str:
    """Why a job has no pick, in plain words: no model knows the language (``none``), or each
    that does is too big; then the one that comes closest, with the numbers of its fit."""
    from wavescribe.catalog import models as cat

    fits = [(e, cat.fit(e.capability, sizes[e.id], m, backend=e.backend)) for e in could]
    needs = [(e, f) for e, f in fits if f.need_gb is not None]
    if not needs:
        return none
    e, f = min(needs, key=lambda ef: ef[1].need_gb or 0.0)
    has = (
        f"This {platform.MACHINE}'s graphics card has"
        if _on_card(m, e)
        else f"This {platform.MACHINE} has"
    )
    return (
        f"{has} {m.memory_for(backends.device_of(e.backend)):g} GB; {model} needs about "
        f"{f.need_gb:.1f} GB of the {f.available_gb:.1f} GB Wavescribe may use."
    )


def _on_card(m: Machine, e: ModelEntry) -> bool:
    """Whether ``e`` takes its room in a graphics card's own memory, not the computer's."""
    return not m.unified and backends.device_of(e.backend) != "cpu"


def _room(reg: ModelRegistry, e: ModelEntry, path: Path | None) -> dict[str, Any]:
    """For a model that isn't installed, before anyone clicks: how much of it an earlier
    download kept (``have_bytes``, which the next one goes on from), the bytes still to
    download (``left_bytes``, None with no size known), the library's part-files that no
    download continues (``cut_bytes``), and the free space on the disk it would go to
    (``free_bytes``, and which disk: ``disk``, to add up several models on one)."""
    if path is not None or e.kind == "local":
        return dict.fromkeys(("have_bytes", "left_bytes", "cut_bytes", "free_bytes", "disk"))
    from wavescribe import modelfetch

    folder = modelfetch.target_dir(reg, e)
    return {
        "have_bytes": modelfetch.model_bytes(folder, e.revision),
        "left_bytes": modelfetch.to_download(reg, e),
        "cut_bytes": modelfetch.cut_bytes(folder),
        "free_bytes": modelfetch.free_bytes(folder),
        "disk": str(modelfetch.disk_of(folder)),
    }


def accept_model(app: App, model_id: str, license_id: str, non_commercial: bool) -> None:
    from wavescribe.registry import LicenseError

    entry = app.registry.get(model_id)
    try:
        app.registry.licenses.accept(entry, license_id, non_commercial=non_commercial)
    except LicenseError as e:
        raise AdminError(str(e)) from e


# Searching Hugging Face, or reading a model found there, failed: what the page says, with
# what the machine is called (platform.MACHINE). The library's text (addresses in it) goes to
# the log only.
HF_UNREACHABLE = (
    "Couldn't {what} on Hugging Face: this {machine} couldn't reach it, as when it is offline. "
    "Nothing is broken. Check the internet, then try again."
)


def _waits_for_terms(action: str) -> None:
    """Refused (``terms.TermsNeeded``, 409 ``terms``) on a home where the terms of use were never
    accepted: nothing goes online or listens before then. Where an older version was accepted
    it goes on, as what was set up under it does (terms.py)."""
    from wavescribe import terms

    terms.check(action, carrying_on=True)


def search_models(query: str, capability: str) -> list[dict[str, Any]]:
    from wavescribe.catalog import models as cat

    _waits_for_terms("download")  # Hugging Face, online
    m = cat.machine()
    out = []
    try:
        found = cat.search_hf(query, capability, limit=30)
    except cat.CatalogError as e:
        log.warning("searching Hugging Face failed: %s", e)
        raise AdminError(
            HF_UNREACHABLE.format(what="search for models", machine=platform.MACHINE)
        ) from e
    for r in found:
        d = dataclasses.asdict(r)
        d["fit"] = dataclasses.asdict(cat.fit(capability, r.weights_gb, m, backend=r.backend))
        out.append(d)
    return out


def add_catalog_model(app: App, raw: dict[str, Any], capability: str) -> dict[str, Any]:
    """Add a search result to config/models.catalog.toml (pinned to its commit, tier from its
    licence) and to the running registry, at the end of its chain.

    Only the repo and the commit come from the page. The licence, and with it the tier, is read
    again from the model card at that commit (online, on this click), so whatever sent the
    request can't make a model's licence look more permissive than it is."""
    from wavescribe.catalog import models as cat

    _waits_for_terms("download")  # its model card, read again online
    repo, sha = str(raw.get("repo") or ""), str(raw.get("sha") or "")
    try:
        model = cat.model_at(repo, sha, capability)
    except ValueError as e:  # not a repo and a commit, or not JSON
        raise AdminError(str(e)) from e
    except (OSError, cat.CatalogError) as e:  # URLError, HTTPError and timeouts are OSErrors
        log.warning("reading %s from Hugging Face failed: %s", repo, e)
        raise AdminError(
            HF_UNREACHABLE.format(what=f"read {repo}", machine=platform.MACHINE)
        ) from e
    try:
        entry_raw = cat.to_registry_entry(model, capability)
        if model.weights_gb:
            entry_raw["size_gb"] = round(model.weights_gb, 2)
        entry = dataclasses.replace(parse_entry(entry_raw), origin="catalog")
    except (TypeError, ValueError, ModelError) as e:
        raise AdminError(str(e)) from e
    try:
        app.registry.get(entry.id)
        raise AdminError(f"{entry.id} is already in the registry")
    except ModelError:
        pass
    path = CATALOG_MODELS_PATH
    import tomllib

    existing = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    models = [*existing.get("model", []), entry_raw]
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Models added from the Wavescribe page's online catalogue (machine-written).\n"
        "# Each is pinned to the commit it was found at; delete an entry to remove it.\n\n"
    )
    path.write_text(header + dumps({"model": models}), encoding="utf-8")
    app.registry.add(entry)
    return {"id": entry.id, "tier": entry.tier}


# -- stations: catalogue, playlists, probing ----------------------------------------------------

_refresh: dict[str, Any] = {"state": "idle", "error": None, "count": None, "finished": None}
_refresh_lock = threading.Lock()  # guards _refresh: two requests at once start one refresh


def station_catalog(
    query: str, language: str | None, country: str | None, online: bool
) -> dict[str, Any]:
    from wavescribe.catalog import stations as cat

    if online:  # the copy saved on this Mac is searched whatever the terms say
        _waits_for_terms("download")
        results = cat.search_online(query, language=language, country=country, limit=50)
        source = "online"
    elif STATION_SNAPSHOT.exists():
        results = cat.search(STATION_SNAPSHOT, query, language=language, country=country, limit=50)
        source = "snapshot"
    else:
        results, source = [], "none"
    stamp = STATION_SNAPSHOT.stat().st_mtime if STATION_SNAPSHOT.exists() else None
    with _refresh_lock:
        refresh = dict(_refresh)
    return {
        "results": [dataclasses.asdict(r) for r in results],
        "source": source,
        "snapshot_at": stamp,
        "refresh": refresh,
    }


def refresh_station_catalog() -> dict[str, Any]:
    from wavescribe.catalog import stations as cat

    _waits_for_terms("download")
    with _refresh_lock:
        if _refresh["state"] == "running":
            return dict(_refresh)
        _refresh["state"] = "running"
        started = dict(_refresh)

    def run() -> None:
        ended: dict[str, Any]
        try:
            ended = {
                "count": cat.refresh_snapshot(STATION_SNAPSHOT),
                "state": "done",
                "error": None,
            }
        except Exception as e:  # noqa: BLE001 - the refresh runs in its own thread: whatever stops it is shown as its error
            ended = {"state": "failed", "error": str(e)[:300]}
        with _refresh_lock:
            _refresh.update(ended, finished=time.time())

    threading.Thread(target=run, daemon=True, name="station-catalog").start()
    return started


def import_playlist(text: str | None, url: str | None) -> list[dict[str, Any]]:
    from wavescribe.catalog import stations as cat

    if url:
        if not url.startswith(("http://", "https://")):
            raise AdminError("a playlist URL starts with http:// or https://")
        _waits_for_terms("download")  # pasted text is read here, whatever the terms say
        entries = cat.fetch_playlist(url)
    elif text:
        entries = cat.parse_playlist(text)
    else:
        raise AdminError("paste a playlist or give its URL")
    return [dataclasses.asdict(e) for e in entries[:500]]


def stream_url(url: Any) -> str:
    """``url`` as the probe and a trial (trials.py) take it: an http(s) address, the only kind
    ffmpeg opens for them; AdminError otherwise."""
    url = str(url or "").strip()
    if not re.match(r"^https?://[^\s/]+", url, re.I):  # as the stations file takes it
        raise AdminError("a stream URL starts with http:// or https://")
    return url


def probe(app: App, url: str, detect: bool) -> dict[str, Any]:
    """Check a stream URL: what it carries, and (with ``detect``) which language it speaks,
    from 20 s of audio through Whisper's language identification."""
    from wavescribe.catalog import stations as cat

    url = stream_url(url)
    _waits_for_terms("listen")  # it opens the stream
    p = cat.probe_stream(url)
    out: dict[str, Any] = {"probe": dataclasses.asdict(p)}
    if p.ok and detect:
        out["detected"] = detect_language(app, url)
    return out


def detect_language(app: App, url: str, seconds: float = 20.0) -> dict[str, Any]:
    from wavescribe.catalog import stations as cat

    reg = app.registry
    whisper = next(
        (e for e in reg.chain("asr") if e.family == "whisper" and reg.local_path(e) is not None),
        None,
    )
    if whisper is None:
        return {"error": "language detection needs a Whisper model; fetch whisper-large-v3-turbo"}
    try:
        samples = cat.sample_audio(url, seconds)
    except Exception as e:  # noqa: BLE001 - a sample that couldn't be recorded is said back, whatever stopped it
        return {"error": f"could not record a sample: {e}"[:300]}
    samples, music_s = speech_only(reg, samples)
    if samples is None:
        return {
            "error": f"heard only music for {seconds:.0f} s (a song's language says nothing "
            "about the station's): try again later, or set the language yourself",
            "music": True,
        }
    path = reg.local_path(whisper)
    done = threading.Event()
    box: dict[str, Any] = {}

    def run(get: Any) -> None:
        try:
            t = get(whisper, path)
            heard = t.detect_language(samples) if hasattr(t, "detect_language") else None
            if heard is None:
                box["error"] = f"{whisper.id} can't identify languages"
            else:
                box.update(language=heard.language, text=heard.text[:400], model=whisper.id)
        except Exception as e:  # noqa: BLE001 - runs on the speech worker: whatever the model raises is said back, not lost there
            box["error"] = str(e)[:300]
        finally:
            done.set()

    if not app.pipeline.request_asr(run):
        return {"error": "the speech model is busy; try again"}
    if not done.wait(120):
        return {"error": "no answer from the speech model in time"}
    if music_s:
        box["music_skipped_s"] = music_s
    if "language" in box:
        from wavescribe.languages import language_name

        try:
            box["language_name"] = language_name(box["language"])
        except Exception:  # noqa: BLE001 - a language CLDR can't name is shown by its tag
            box["language_name"] = box["language"]
    return box


def speech_only(reg: Any, samples: Any, chunk_s: float = 4.0) -> tuple[Any, float]:
    """The sample with its music taken out, by the music gate in 4 s pieces, so a song in
    English on a Portuguese station doesn't decide the station's language. ``(None, s)`` when
    it was all music; the sample unchanged when no gate is installed."""
    import numpy as np

    from wavescribe.audio import SAMPLE_RATE

    try:
        from wavescribe.gate.yamnet import YamnetGate

        _, path = reg.resolve("gate")
        gate = YamnetGate(path)
    except Exception:  # noqa: BLE001 - without a music gate the sample is kept whole
        return samples, 0.0
    step = int(chunk_s * SAMPLE_RATE)
    keep, music = [], 0.0
    for i in range(0, len(samples), step):
        piece = samples[i : i + step]
        if len(piece) < SAMPLE_RATE:
            continue
        if gate.classify(piece).kind == "music":
            music += len(piece) / SAMPLE_RATE
        else:
            keep.append(piece)
    if not keep:
        return None, music
    return np.concatenate(keep), music


# -- receivers ---------------------------------------------------------------------------------

# Receiver id → its spectrum monitor (``monitor``). Other threads read it without the lock, so
# it is replaced whole under _monitors_lock; _opening (receiver id → the request opening one)
# is only read under it.
_monitors: dict[str, Any] = {}
_opening: dict[str, object] = {}
_monitors_lock = threading.Lock()


def receivers_view(app: App, scan: bool = False) -> dict[str, Any]:
    from wavescribe.radio import roles as receiver_roles
    from wavescribe.radio.bandplan import reach_view
    from wavescribe.radio.service import reach_center_mhz, spans
    from wavescribe.settings import DEVICE_OVERRIDE_KEYS
    from wavescribe.sources import sdr

    status = app.pipeline.status()["stations"]
    page_devices = {d.get("id") for d in app.settings.get("device") or []}
    page_stations = {s.get("id") for s in app.settings.get("station") or []}
    overrides = app.settings.get("device_overrides") or {}
    links = antenna_setup(app).links
    roles, order = receiver_roles.roles(app), receiver_roles.colour_order(app)
    listed = app.keeper.listed_on(status)  # a waiting station: the receiver it waits for
    devices = []
    for d in app.config.devices:
        dev = sdr.find_device(d.serial)
        stations = [s for s in app.config.stations if s.sdr and listed.get(s.id) == d.id]
        devices.append(
            {
                **device_dict(d),
                # The gain it runs at where it is tuned now, and why lower than its own: below
                # 30 MHz the band's cap (``bandplan.gain_at``) or a step down while overloading.
                **_gain_now(dev.config if dev is not None else d, dev),
                "origin": "page" if d.id in page_devices else "file",
                "overridden": sorted(
                    k for k in overrides.get(d.id, {}) if k in DEVICE_OVERRIDE_KEYS
                ),
                # what it takes in now and at its saved place, [lo, hi], as every view gives them
                **spans(app, d),
                "running": dev is not None and dev.connected,
                # Why it sends nothing now: unplugged, busy (another program), stalled, failed.
                "trouble": sdr.trouble_of(d.serial),  # kept until a try sends samples
                # Sent to cover for another receiver: {"for", "back_to_mhz"}; None otherwise.
                "covering": app.keeper.covering_of(d.id),
                "reconnects": dev.reconnects if dev else 0,
                "clipped": dev.clipped if dev else None,
                # Where it can be tuned: its tuner once it has said, medium wave and shortwave
                # with an upconverter, and the paths a window lies on (bandplan.reach_view).
                "tuner_reach": reach_view(sdr.reach(d.serial)),
                "monitoring": d.id in _monitors,
                "antenna": links.get(d.id),  # the antenna that feeds it, or None
                # What it is for (radio/roles.py): look, stations or both; and whether by default.
                **roles[d.id],
                "colour_order": order.index(d.id),
                # In broadcast FM, nothing heard for a while: {"since": ...} (likely no antenna).
                "hears_nothing": dev.session.hears_nothing
                if dev is not None and dev.in_use and dev.session is not None
                else None,
                "stations": [
                    {
                        "id": s.id,
                        "name": s.name,
                        "mhz": s.sdr.freq_hz / 1e6,
                        "running": s.id in status,
                        "signal_db": status.get(s.id, {}).get("signal_db"),
                        "clipped": status.get(s.id, {}).get("clipped"),
                        # Why the receiver, tuned as it is, doesn't hear it; None when it does.
                        "out_of_reach": None if s.disabled else s.out_of_reach,  # as /api/state
                        "reach_center_mhz": reach_center_mhz(s, app.config.stations, status),
                    }
                    for s in stations
                ],
                # The stations whose own receiver it is, wherever they run or wait now (``stations``
                # lists those under it): removing it is refused while any is left (delete_device).
                "assigned": [
                    {
                        "id": s.id,
                        "name": s.name,
                        "origin": "page" if s.id in page_stations else "file",
                    }
                    for s in app.config.stations
                    if s.sdr and s.receiver == d.id
                ],
            }
        )
    # mac_app: the app carries its own tools, so one missing there means reinstalling
    out: dict[str, Any] = {"devices": devices, "rtl_sdr": _which("rtl_sdr"), "mac_app": mac_app()}
    if scan:
        out["dongles"] = sdr.recent_dongles()
        out |= app.radio.usb_words(out["dongles"])  # why none is listed, and what macOS sees
    return out


def _which(cmd: str) -> bool:
    import shutil

    return shutil.which(cmd) is not None


SPECTRUM_FRESH_S = 2.0  # a spectrum older than this isn't handed out


def spectrum(app: App, device_id: str) -> dict[str, Any] | None:
    from wavescribe.sources import sdr

    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        raise UnknownReceiver(device_id)
    dev = sdr.find_device(d.serial)
    if dev is None:
        return None
    now = time.time()
    dev.spectrum_wanted_until = now + 3.0
    # The dongle stops working it out when nobody asks, and keeps the last one: after a pause
    # that one is old, and drawn as now it would put past signals on the page.
    last = dev.spectrum
    if last is None or now - float(last.get("t", 0.0)) > SPECTRUM_FRESH_S:
        return None
    return last


def monitor(app: App, device_id: str, on: bool, *, force: bool = False) -> None:
    """Keep a dongle running with no station, to watch its spectrum (antenna and gain). While
    listening is paused it starts or stops with resume, unless ``force`` (pause itself). A
    receiver has one monitor however many requests ask for it at once."""
    global _monitors
    from wavescribe.sources import sdr

    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        raise UnknownReceiver(device_id)
    if not force and app.hold_monitor(device_id, on):
        return
    if not on:
        with _monitors_lock:
            _opening.pop(device_id, None)  # a monitor still opening closes itself once open
            mon = _monitors.get(device_id)
            _monitors = {k: v for k, v in _monitors.items() if k != device_id}
        if mon is not None:
            mon.close()
        return
    ticket = object()
    with _monitors_lock:
        if device_id in _monitors or device_id in _opening:
            return
        _opening[device_id] = ticket
    mon = None
    try:
        try:
            dev = sdr.shared_device(d)
        except ValueError as e:
            raise AdminError(str(e)) from e
        if not dev.available:
            raise AdminError(tool_missing("rtl_sdr"))
        opened = sdr.SpectrumMonitor(dev)
        dev.attach(opened)  # type: ignore[arg-type]
        mon = opened
    finally:
        with _monitors_lock:
            kept = _opening.get(device_id) is ticket
            if kept:
                del _opening[device_id]
                if mon is not None:
                    _monitors = {**_monitors, device_id: mon}
    if mon is not None and not kept:
        mon.close()  # switched off while it was opening


def watched() -> list[str]:
    """The receivers with a spectrum monitor open or still opening: what a pause or a set-aside
    switches off, so that one still opening doesn't keep its receiver on once it is open."""
    with _monitors_lock:
        return [*_monitors, *(d for d in _opening if d not in _monitors)]


SET_ASIDE_LET_GO_S = 5.0  # how long setting a receiver aside waits for rtl_sdr to let it go


def set_aside(app: App, device_id: str, on: Any) -> dict[str, Any]:
    """Set receiver ``device_id`` aside for another program, or take it back
    (``POST /api/v1/receivers/{id}/set-aside``, radio/keeper.py). Saved, so it outlasts a
    restart. Set aside, Wavescribe ends what it runs there and doesn't open it again until it
    is taken back: a look around hands the stretch it sweeps on to another receiver, the ear
    stops (``stopped`` ``set_aside``), the hand tuner, the spectrum monitor, a scan and the
    receiver's picture end, and its kept stations are written by another receiver that hears
    them, one is sent where it does, or they wait (a station pinned to it waits). The answer is
    the receiver as the radio view lists it (``state`` ``set_aside``), and ``stopped``: what it
    ended there, of ``look``, ``hear``, ``watch`` (a band watch), ``station``, ``live`` (the hand
    tuner), ``monitor``, ``scan`` and ``check`` (Check my setup). Setting aside one set aside,
    or taking back one that
    isn't, changes nothing."""
    from wavescribe.sources import sdr

    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        raise AdminError(f"There is no receiver {device_id!r}.")
    if not isinstance(on, bool):
        raise AdminError("on must be true or false")
    keeper, stopped = app.keeper, []
    if not on:
        if keeper.set_aside(device_id, False):
            keeper.reconcile()  # its stations come back, and what covered for it goes home
        return {"receiver": app.radio.receiver_row(device_id), "stopped": stopped}
    running = [
        s
        for s in app.config.stations
        if s.sdr is not None
        and (run := app.pipeline.tuning(s.id)) is not None
        and run.device.id == device_id
    ]
    if keeper.set_aside(device_id, True):  # nothing starts on it from here
        ear = getattr(app, "_ear", None)
        if ear is not None and ear.set_aside(device_id):
            stopped.append("hear")
        stopped += app.radio.set_aside(device_id)  # look, scan
        live = getattr(app, "_live", None)
        if live is not None and live.is_open(device_id):
            live.close(device_id)
            stopped.append("live")
        if device_id in watched():
            monitor(app, device_id, False, force=True)
            stopped.append("monitor")
        views = getattr(app, "_views", None)
        if views is not None:
            views.let_go(device_id, wait=False)
        keeper.reconcile()  # its stations stop, or go to another receiver
        stopped += ["watch" if s.sdr.watch is not None else "station" for s in running]
        dev = sdr.find_device(d.serial)
        if dev is not None:
            # Stopped as a station stops, so its sources see an end, not a dropout. Ended
            # only if something still holds it once all of that has let go.
            if dev.in_use or not dev.wait_closed(SET_ASIDE_LET_GO_S):
                log.warning(
                    "receiver %s still held after %.0f s of letting go: rtl_sdr ended",
                    device_id,
                    SET_ASIDE_LET_GO_S,
                )
                dev.halt()
                dev.wait_closed(SET_ASIDE_LET_GO_S)
            sdr.forget_device(d.serial)
    return {"receiver": app.radio.receiver_row(device_id), "stopped": list(dict.fromkeys(stopped))}


def retunes(app: App, device_id: str, b: dict[str, object]) -> bool:
    """Whether a change to receiver ``device_id`` gives it a new centre or sample rate (the
    page sends both with every change, as they are when unchanged): a new start, which waits
    for the terms of use as they are now. A gain, ppm or antenna only adjusts what runs, so an
    overloading receiver can be turned down before a changed text is read."""
    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        return False  # refused as unknown where it is changed
    centre, rate = b.get("center_mhz"), b.get("sample_rate")
    moved = isinstance(centre, int | float) and round(centre * 1e6) != d.center_hz
    return moved or (isinstance(rate, int | float) and round(rate) != d.sample_rate)


def update_device(
    app: App,
    device_id: str,
    changes: dict[str, Any],
    *,
    retune: bool = False,
    kinds: Collection[str] | None = None,
) -> dict[str, Any]:
    """New centre, gain, sample rate or frequency correction for a dongle (Settings →
    Receivers, the stations file's tools): saved at once, and the dongle goes there with the
    stations it still hears (``Keeper.reconcile``).

    Stations the new tuning doesn't hear (``heard_by``) stop; they stay kept, and start again
    when a receiver hears them. Before it does that it asks (``retune_question``, code
    ``retune``), naming them, running or not; ``retune`` is the yes. A switched-off station,
    or one already out of reach, is never asked about. ``move_receiver`` is the move that
    doesn't ask, and says afterwards what it changed.

    ``antenna`` (an antenna's id, or None) says which antenna feeds it (``link_antenna``):
    a note, saved once the rest of the change is made, that retunes and restarts nothing.

    A change that retunes it is refused as a move is (``refuse_held``): set aside (code
    ``set_aside``), or held by the hand tuner, a scan, a look around, Hear it or a look there
    (code ``held``). ``kinds``: the kinds of radio the caller may be given (None: every kind):
    the question names, in its sentence and its ``holders``, only stations of those kinds."""
    from wavescribe.radio.service import retune_question
    from wavescribe.settings import DEVICE_OVERRIDE_KEYS

    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        raise UnknownReceiver(device_id)
    if "antenna" in changes:
        rest = {k: v for k, v in changes.items() if k != "antenna"}
        _check_link(app, changes["antenna"])  # before the rest is made
        if rest:
            update_device(app, device_id, rest, retune=retune, kinds=kinds)
        link_antenna(app, device_id, changes["antenna"])
        return next(x for x in receivers_view(app)["devices"] if x["id"] == device_id)
    bad = set(changes) - DEVICE_OVERRIDE_KEYS
    if bad:
        raise AdminError(f"can't change {', '.join(sorted(bad))} here")
    if changes.get("center_mhz") is not None or changes.get("sample_rate") is not None:
        # at the centre and width asked for: a wider window alone may cross the switch
        refuse_unreached(
            d, changes.get("center_mhz") or d.center_hz / 1e6, changes.get("sample_rate")
        )

    def mutate(data: dict[str, Any]) -> None:
        over = data.setdefault("device_overrides", {}).setdefault(device_id, {})
        for k, v in changes.items():
            if v is None:
                over.pop(k, None)
            else:
                over[k] = v

    draft = app.settings.snapshot()
    mutate(draft)
    config, errors = app._effective(draft)
    on_device = [s for s in app.config.stations if s.sdr and s.sdr.device.id == device_id]
    bad_stations = {
        k: v
        for k, v in errors.items()
        if k == f"device:{device_id}"
        or (any(s.id == k for s in on_device) and k not in app.config_errors)
    }
    if bad_stations:
        raise AdminError(next(iter(bad_stations.values())))
    after = {s.id: s for s in config.stations}
    unfit = [
        s
        for s in on_device
        if not s.disabled and not s.out_of_reach and s.id in after and after[s.id].out_of_reach
    ]
    running = {s.id for s in on_device if s.id in app.running()}
    moved = next(x for x in config.devices if x.id == device_id)
    if _tuning(moved) != _tuning(d):  # a change that retunes it, not one that leaves it as it is
        refuse_held(app, device_id)
    if unfit and not retune:
        raise retune_question(device_id, moved.center_hz, unfit, running, kinds=kinds)
    if moved.center_hz != d.center_hz:
        app.keeper.moved(device_id, d.center_hz)
    app.settings.update(mutate)
    try:
        app._reload()  # the dongle moves, its stations with it (``Keeper.reconcile``)
    except ConfigError as e:
        raise AdminError(str(e)) from e
    return next(x for x in receivers_view(app)["devices"] if x["id"] == device_id)


def _gain_now(c: SdrDevice, dev: RtlSdrDevice | None) -> dict[str, object]:
    """The gain a receiver tuned as ``c`` runs at, why it is lower than its own, and whether
    it stepped down by itself (``dev``: its dongle, while one is open)."""
    from wavescribe.radio.bandplan import device_gain

    lowered = dev.lowered_db if dev is not None else None
    gain, capped = device_gain(c, lowered)
    return {"gain_in_use_db": gain, "gain_capped": capped, "gain_lowered": lowered is not None}


def _tuning(d: Any) -> tuple[Any, ...]:
    return d.center_hz, d.gain_db, d.sample_rate, d.ppm, d.hf_gain_db


def refuse_held(app: App, device_id: str) -> None:
    """RadioError when receiver ``device_id`` can't be moved or retuned now: set aside for
    another program (code ``set_aside``), or held (409, code ``held``, with ``holder``) by the
    hand tuner, even sharing the window, a scan, a look around, a check of its setup, or a loan
    to Hear it or to be looked at elsewhere (Keep it here, or sending it back, ends that)."""
    from wavescribe.radio.service import RadioError

    app.radio.refuse_aside(device_id)  # code ``set_aside``
    live = getattr(app, "_live", None)
    holder = "the hand tuner" if live is not None and live.is_open(device_id) else None
    if (holder := holder or app.keeper.held_by(device_id)) is not None:
        raise RadioError(
            f"Receiver {receiver_name(device_id)} is used by {holder} just now: "
            "move it once that is over or stopped.",
            "held",
            holder=holder,
        )


def move_receiver(
    app: App,
    device_id: str,
    center_mhz: Any,
    *,
    force: bool = False,
    kinds: Collection[str] | None = None,
) -> dict[str, Any]:
    """Move a receiver (``POST /api/v1/receivers/{id}/move``): it goes, and the answer
    says what that changed, for one line with Undo: the kept stations it stopped writing
    (they stay kept, and start again when a receiver hears them), those it started writing,
    those another receiver writes now (``handed``, with ``to``), those that should have
    started and didn't (``failed``, with ``why``), and a free receiver that could take over
    what it stopped (``instead``: its id and centre). What it still hears it goes on writing.
    ``undo`` is where it was; ``paused``: listening is paused, and what it starts waits for
    resume. ``waiting``: the ids of the stations the move left waiting for a receiver that
    can't run, when it moved a receiver the server had sent to cover them and no other is to
    take them (``Keeper.left_waiting``; empty otherwise). A move that would leave a pinned
    station unwritten is refused
    with code ``pinned`` (``pinned`` names them) unless ``force``; one set aside for another
    program, with code ``set_aside``. The place is saved once the receiver has rested there
    (``Keeper.place``). ``kinds``: the kinds of radio the caller may be given (None: every
    kind): the refusal and the answer name only stations of those kinds, the refusal's
    sentence saying the others "a station" (``words.told_names``)."""
    from wavescribe.radio import writer
    from wavescribe.radio.service import RadioError

    d = next((x for x in app.config.devices if x.id == device_id), None)
    if d is None:
        raise UnknownReceiver(device_id)
    try:
        center_hz = frequency_hz(center_mhz)
    except ValueError as e:
        raise AdminError(sentence(str(e))) from e  # the words every frequency gets
    refuse_unreached(d, center_mhz)
    refuse_held(app, device_id)
    with app._lock:
        config = app.config
        names = {s.id: s.name for s in config.stations}
        by_id = {s.id: s for s in config.stations}

        def given(sid: str) -> bool:
            return kind_given(kinds, getattr(by_id.get(sid), "privacy", None))

        m = writer.move(
            app.keeper.kept(config),
            app.keeper.receivers(config),
            device_id,
            center_hz,
            now=time.time(),
            force=force,
            writing=app.keeper.writing(config),
        )
        instead = {"id": m.instead[0], "center_mhz": m.instead[1] / 1e6} if m.instead else None
        if m.refused:
            pinned = told_names([by_id[sid] for sid in m.refused], kinds)
            raise RadioError(
                f"Receiver {receiver_name(device_id)} stays where it is: moving it stops "
                f"{joined(pinned)}, pinned to it. Move it anyway, or unpin "
                f"{them(pinned)} first.",
                "pinned",
                pinned=[{"id": sid, "name": names[sid]} for sid in m.refused if given(sid)],
                instead=instead,
            )
        if m.to != d.center_hz:
            draft = app.settings.snapshot()
            draft.setdefault("device_overrides", {}).setdefault(device_id, {})["center_mhz"] = (
                m.to / 1e6
            )
            _, errors = app._effective(draft)
            if f"device:{device_id}" in errors:
                raise AdminError(errors[f"device:{device_id}"])
            app.keeper.moved(device_id, d.center_hz)
            app.keeper.place(device_id, m.to)
    moved = m.to != d.center_hz
    if moved:  # outside the lock: the keeper lets go of it while what it stopped ends
        app._reload()
    failed = {sid: why for sid, why in app.keeper.failed.items() if moved and sid in names}
    # After the move's reconcile: another receiver sent for them already, or due on resume.
    waiting = app.keeper.left_waiting(device_id) if moved else []
    return {
        "receiver": {"id": device_id, "center_mhz": m.to / 1e6, "moved": m.to != d.center_hz},
        "stopped": [{"id": sid, "name": names[sid]} for sid in m.stopped if given(sid)],
        "started": [{"id": sid, "name": names[sid]} for sid in m.started if given(sid)],
        "handed": [{"id": sid, "name": names[sid], "to": to} for sid, to in m.handed if given(sid)],
        "failed": [
            {"id": sid, "name": names[sid], "why": why} for sid, why in failed.items() if given(sid)
        ],
        "instead": instead,
        "undo": {"center_mhz": d.center_hz / 1e6} if m.to != d.center_hz else None,
        "paused": app.paused_since is not None,  # then what it starts waits for resume
        "waiting": [sid for sid in waiting if given(sid)],
    }


def undo_move(app: App, device_id: str) -> dict[str, Any]:
    """Put a receiver back where it was before the person's last move of it
    (``move_receiver``'s Undo; the server's own moves, a cover and its return, aren't undone):
    what that move stopped is written again. Nothing pinned refuses it: it was there. It is a
    move of the person's, so one covering stays where Undo puts it (``Keeper.moved``)."""
    was = app.keeper.last.get(device_id)
    if was is None:
        raise AdminError(f"Receiver {receiver_name(device_id)} has no move of yours to undo")
    return move_receiver(app, device_id, was / 1e6, force=True)


def add_device(app: App, raw: dict[str, Any]) -> dict[str, Any]:
    """A dongle added on the page (``[[device]]`` in config/ui.toml), or through the API: the
    receiver's row, with ``warning`` and ``guide`` while another dongle on USB has its serial
    (``RadioService.shared_warning``): the add succeeds, said as the page says it."""
    from wavescribe.config import build_device

    raw = {k: v for k, v in raw.items() if v not in (None, "")}
    device_id = build_device(raw, "new dongle").id  # nothing broken is ever saved
    if any(d.id == device_id for d in app.config.devices):
        raise ReceiverRefusal(
            f"There is already a receiver {receiver_name(device_id)}: choose another id.",
            "exists",
            receiver=device_id,
        )
    draft = app.settings.snapshot()
    draft.setdefault("device", []).append(raw)
    _, errors = app._effective(draft)
    bad = [v for k, v in errors.items() if k in (f"device:{device_id}", "device:", device_id)]
    if bad:
        raise AdminError(bad[0])
    app.settings.update(lambda d: d.setdefault("device", []).append(raw))
    app._reload()
    row = next(x for x in receivers_view(app)["devices"] if x["id"] == device_id)
    return {**row, **app.radio.shared_warning(device_id)}


def delete_device(app: App, device_id: str, *, kinds: Collection[str] | None = None) -> None:
    """Remove a receiver set up on the page. Refused while a station uses it (``in_use``),
    naming the stations as ``words.told_names`` does for a caller given ``kinds`` (None:
    every kind), and listing only those of these kinds."""
    name = receiver_name(device_id)
    if not any(d.get("id") == device_id for d in app.settings.get("device") or []):
        if not any(d.id == device_id for d in app.config.devices):
            raise UnknownReceiver(device_id)
        raise ReceiverRefusal(
            f"Receiver {name} is set up in the stations file, not on this "
            "page: remove it from that file.",
            "in_file",
            receiver=device_id,
        )
    if users := [s for s in app.config.stations if s.sdr and s.receiver == device_id]:
        names = joined(told_names(users, kinds))
        raise ReceiverRefusal(
            f"Receiver {name} is the receiver of {names}: move those stations "
            "to another receiver, or remove them, first.",
            "in_use",
            receiver=device_id,
            stations=[s.id for s in users if kind_given(kinds, s.privacy)],
        )
    monitor(app, device_id, False)
    app.keeper.set_aside(device_id, False)  # one added again under its id starts afresh

    def mutate(d: dict[str, Any]) -> None:
        d["device"] = [x for x in d.get("device", []) if x.get("id") != device_id]
        ((d.get("radio") or {}).get("receiver") or {}).pop(device_id, None)  # its antenna

    app.settings.update(mutate)
    app._reload()


# -- antennas (radio/antennas.py) ---------------------------------------------------------------


def antenna_setup(app: App) -> Any:
    """The antennas and links in effect: the stations file's, with the page's over them."""
    from wavescribe.radio import antennas

    radio = app.settings.get("radio") or {}
    return antennas.setup(
        app.base.antennas,
        app.base.antenna_links,
        app.settings.get("antenna"),
        radio.get("receiver"),
    )


def antennas_view(app: App, setup: Any = None, region: str | None = None) -> dict[str, Any]:
    """What ``GET /api/v1/radio`` shows of antennas and tuners: the kinds there are
    (``antenna_kinds``, the fields they have always had), the version of the catalogue that
    goes with them (``antenna_catalogue``: ``GET /api/v1/radio/antenna_kinds`` gives it),
    the antennas with the receivers each feeds (``antennas``), and per receiver id its antenna,
    tuner, what it tunes, the gains it takes and how likely each band of the region's plan is
    on it (``radio.antennas.receiver_view``). ``region``: the radio view's, else the one in
    effect."""
    from wavescribe.radio import antennas
    from wavescribe.radio.bandplan import region_bands
    from wavescribe.sources import sdr

    setup = setup or antenna_setup(app)
    region = region or app.radio.region()[0]
    bands = region_bands(region)
    ids = [d.id for d in app.config.devices]
    receivers = {}
    for d in app.config.devices:
        checked, _ = sdr.tuner_found(d.serial)
        tuner = sdr.reach(d.serial)  # medium wave and shortwave too, with an upconverter
        receivers[d.id] = antennas.receiver_view(tuner, checked, setup.of(d.id), bands)
    return {
        "antenna_kinds": [k.legacy_view() for k in antennas.kinds().values()],
        "antenna_catalogue": antennas.catalogue_version(region),
        "antennas": [
            {**a.view(setup.fed(a.id, ids), bands), "origin": setup.origin[a.id]}
            for a in setup.antennas.values()
        ],
        "receivers": receivers,
    }


def antenna_catalogue(app: App) -> dict[str, Any]:
    """The catalogue of antennas for the region in effect (``GET
    /api/v1/radio/antenna_kinds``): every kind and group with how likely each band is with
    one, and the lines said the same for every antenna (``radio.antennas.catalogue``). It
    changes only with the region and Wavescribe's version: ``version`` says which it is, and the
    radio view's ``antenna_catalogue`` names the one that goes with it."""
    from wavescribe.radio import antennas

    return antennas.catalogue(app.radio.region()[0])


def antenna_reach(app: App, query: dict[str, str]) -> dict[str, Any]:
    """What an antenna not saved yet would give (``GET /api/v1/radio/antenna_reach``): the
    picker's preview while a kind, a length or a place is chosen. ``kind`` and, where they
    apply, ``size_cm``, ``place``, ``filtered`` (true or false), ``range_mhz`` ("470-790") and
    ``coated_glass`` (true or false); ``receiver``: on that receiver's tuner (default: the
    common one). Refused as saving it would be (``kind``, ``size``, ``place``, ``filtered``,
    ``range``), and ``not_found`` for a receiver that isn't there."""
    from wavescribe.app import ChangeError, NotFound
    from wavescribe.radio import antennas
    from wavescribe.radio.bandplan import R82XX, region_bands
    from wavescribe.sources import sdr

    def flag(key: str) -> bool | None:
        v = query.get(key, "")
        if v in ("", None):
            return None
        if v.lower() in ("true", "1", "yes"):
            return True
        if v.lower() in ("false", "0", "no"):
            return False
        raise ChangeError(f"'{key}' is true or false.", "filtered" if key == "filtered" else None)

    def number(text: str, key: str, code: str) -> float:
        try:
            return float(text)
        except ValueError:
            raise ChangeError(
                f"'{key}' is a number of {'cm' if key == 'size_cm' else 'MHz'}.", code
            ) from None

    raw: dict[str, Any] = {"kind": query.get("kind")}
    if query.get("size_cm"):
        raw["size_cm"] = number(query["size_cm"], "size_cm", "size")
    if query.get("place"):
        raw["place"] = query["place"]
    if (f := flag("filtered")) is not None:
        raw["filtered"] = f
    if query.get("range_mhz"):
        lo, _, hi = query["range_mhz"].partition("-")
        raw["range_mhz"] = [number(lo, "range_mhz", "range"), number(hi, "range_mhz", "range")]
    if flag("coated_glass"):
        raw["coated_glass"] = True
    tuner = R82XX
    if rid := query.get("receiver"):
        device = next((d for d in app.config.devices if d.id == rid), None)
        if device is None:
            raise NotFound(f"There is no receiver {rid!r}.", "not_found")
        tuner = sdr.reach(device.serial)  # medium wave and shortwave too, with an upconverter
    tunes = [(lo / 1e6, hi / 1e6) for lo, hi in tuner.ranges]
    try:
        return antennas.preview(raw, region_bands(app.radio.region()[0]), tunes)
    except antennas.AntennaError as e:
        raise _antenna_refused(e) from e


def _antenna_view(app: App, antenna_id: str) -> dict[str, Any]:
    view = antennas_view(app)
    return next(a for a in view["antennas"] if a["id"] == antenna_id)


def _antenna_refused(e: Exception) -> Exception:
    from wavescribe.app import ChangeError

    return ChangeError(sentence(str(e)), getattr(e, "code", None))


def add_antenna(app: App, raw: dict[str, Any]) -> dict[str, Any]:
    """A new antenna (``POST /api/v1/radio/antennas``), saved as an ``[[antenna]]`` of
    config/ui.toml: its id is made from its name (or its kind) and stays. Refused with code
    ``kind`` (no such kind), ``size`` (out of its kind's range, or given for a kind without one),
    ``place``, ``filtered`` (said of a kind with no filter) or ``range`` (a printed range for a
    kind without one, or not a range)."""
    from wavescribe.radio import antennas

    if "id" in raw:
        raise AdminError("An antenna's id is made from its name: leave it out.")
    name, kind = raw.get("name"), raw.get("kind")
    aid = antennas.new_id(
        name if isinstance(name, str) else None,
        kind if isinstance(kind, str) else None,
        antenna_setup(app).antennas,
    )
    try:
        a = antennas.build({**raw, "id": aid})
    except antennas.AntennaError as e:
        raise _antenna_refused(e) from e
    app.settings.update(lambda d: d.setdefault("antenna", []).append(a.entry()))
    return {"antenna": _antenna_view(app, aid)}


def change_antenna(app: App, antenna_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Change any of an antenna's name, kind, size, place, chargers_near, filtered, range_mhz
    and coated_glass (``POST /api/v1/radio/antennas/<id>``); its id stays. A size left out
    is kept where the kind still takes it, and set to the kind's usual one otherwise;
    ``size_cm: null`` is the usual one. A filter or a printed range left out goes when the new
    kind takes none. One from the stations file is changed here, over the file's. Nothing is
    retuned."""
    from wavescribe.app import NotFound
    from wavescribe.radio import antennas

    setup = antenna_setup(app)
    now = setup.antennas.get(antenna_id)
    if now is None:
        raise NotFound(f"There is no antenna {antenna_id!r}.", "not_found")
    if "id" in raw and raw["id"] != antenna_id:
        raise AdminError("An antenna's id stays as it was made.")
    entry = {**now.entry(), **{k: v for k, v in raw.items() if k != "id"}}
    kind = antennas.kinds().get(str(entry.get("kind")))
    if "size_cm" not in raw and kind is not None and kind.key != now.kind:
        size = kind.size
        if size is None or not size.min_cm <= (now.size_cm or 0) <= size.max_cm:
            entry["size_cm"] = None  # the new kind's usual size, or none
    if kind is not None and kind.key != now.kind:
        if "filtered" not in raw and kind.filtered == "no":
            entry["filtered"] = None
        if "range_mhz" not in raw and not kind.labelled:
            entry["range_mhz"] = None
    try:
        a = antennas.build(entry)
    except antennas.AntennaError as e:
        raise _antenna_refused(e) from e

    def mutate(d: dict[str, Any]) -> None:
        page = d.setdefault("antenna", [])
        at = next((i for i, x in enumerate(page) if x.get("id") == antenna_id), None)
        if at is None:
            page.append(a.entry())
        else:
            page[at] = a.entry()

    app.settings.update(mutate)
    return {"antenna": _antenna_view(app, antenna_id)}


def delete_antenna(app: App, antenna_id: str) -> dict[str, Any]:
    """Delete an antenna the page added (``DELETE /api/v1/radio/antennas/<id>``); the
    receivers it fed have none from then on (``unlinked``). Nothing is retuned."""
    from wavescribe.app import ChangeError, NotFound

    setup = antenna_setup(app)
    if antenna_id not in setup.antennas:
        raise NotFound(f"There is no antenna {antenna_id!r}.", "not_found")
    if setup.origin[antenna_id] == "file":
        raise ChangeError(
            f"The antenna {antenna_id!r} comes from the stations file (stations.toml), so it "
            "is removed there: edit that file.",
            "from_file",
        )
    unlinked = setup.fed(antenna_id, [d.id for d in app.config.devices])
    file = app.base.antenna_links

    def mutate(d: dict[str, Any]) -> None:
        d["antenna"] = [x for x in d.get("antenna", []) if x.get("id") != antenna_id]
        for rid, entry in ((d.get("radio") or {}).get("receiver") or {}).items():
            if entry.get("antenna") != antenna_id:
                continue
            if rid in file:  # none from now on, over the file's link too
                entry["antenna"] = ""
            else:
                entry.pop("antenna")

    app.settings.update(mutate)
    return {"unlinked": unlinked}


def _check_link(app: App, antenna_id: Any) -> None:
    from wavescribe.app import ChangeError

    if antenna_id is not None and (
        not isinstance(antenna_id, str) or antenna_id not in antenna_setup(app).antennas
    ):
        raise ChangeError(f"There is no antenna {antenna_id!r}.", "unknown_antenna")


def link_antenna(app: App, device_id: str, antenna_id: Any) -> None:
    """Say which antenna feeds a receiver (``antenna`` of ``POST /api/v1/receivers/<id>``),
    or that none does (None). It is a note: nothing is retuned, restarted or reloaded."""
    _check_link(app, antenna_id)
    file = app.base.antenna_links.get(device_id)

    def mutate(d: dict[str, Any]) -> None:
        receivers = d.setdefault("radio", {}).setdefault("receiver", {})
        if antenna_id == file:  # as the stations file has it: nothing of the page's
            receivers.get(device_id, {}).pop("antenna", None)
        else:  # "": none, over the file's
            receivers.setdefault(device_id, {})["antenna"] = antenna_id or ""

    app.settings.update(mutate)


def remote_stations(url: str, token: str | None) -> dict[str, Any]:
    """What another Wavescribe offers (its /feed/v1/node and /stations), fetched from here
    because the page can't read another origin."""
    import urllib.error
    import urllib.request

    from wavescribe import httpclient, jsonsafe

    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise AdminError("the address starts with http:// or https://")
    _waits_for_terms("listen")  # the first step to following it
    headers = {"Accept": "application/json", "User-Agent": "wavescribe"}
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    out: dict[str, Any] = {}
    for key in ("node", "stations"):
        req = urllib.request.Request(f"{url}/feed/v1/{key}", headers=headers)
        try:
            # A redirect isn't followed: the token would go wherever it points.
            with httpclient.opener().open(req, timeout=10) as resp:
                out[key] = jsonsafe.loads(resp.read(2_000_000))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise AdminError("that Wavescribe needs a feed token (read scope)") from e
            raise AdminError(f"{url} answered {e.code}") from e
        except (OSError, ValueError) as e:
            raise AdminError(f"couldn't reach {url}: {e}") from e
    return out
