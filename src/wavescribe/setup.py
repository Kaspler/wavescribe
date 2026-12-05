# SPDX-License-Identifier: Apache-2.0
"""The first-run journey: what a newcomer wants Wavescribe for, where they are, and whether it is
ready to work with no internet (docs/GETTING_STARTED.md, *The first run*).

Everything here reads this Mac and ``config/ui.toml`` (``[setup]``) only: nothing is sent
anywhere, and no country or language is ever chosen for the person. A guess from this Mac's own
settings may be offered beside a choice, labelled as a suggestion, never applied.

- **Goals** (``GOALS``): a small set of things the app does today, several allowed, none chosen
  until the person chooses. They decide which steps the journey shows (``STEPS``), which models
  are recommended and in what order, and the screen to open first. No goal is about private or
  digital radio; aircraft and boats (utility radio) is one, and choosing it confirms nothing.
- **Steps** (``STEPS``): one small table of (id, the goals that show it), in order. A step's
  state is ``done``, ``skipped`` or not set; skipping every step leaves today's defaults, since
  only the choices the person makes change anything. The first, ``terms``, is no step to skip:
  it is done when the terms of use are accepted (terms.py), and only then.
- **Where** (``where_view``): the country is the person's choice, from a list of names; this
  Mac's time zone and region setting may suggest one each, the time zone's first. The country
  sets the band plan's region (``bandplan.region_for_country``), through the Radio tab's own
  path, which never makes a station less strict. Wavescribe has no notes of its own for any
  country: the general ones apply (docs/RADIO.md, *The law where you are*).
- **Kinds** (``kinds_view``): each kind of radio in a newcomer's words, the bands of the region
  in it, its rule (open, asks you first, can't be read) and whether it is confirmed now. The
  journey never confirms one: the page uses the Radio tab's confirmation when the person ticks
  it themselves.
- **Ready** (``ready_view``): per goal, whether it works on this Mac now, and with no internet;
  the downloads in the order that makes something useful soonest (``order``), with the first
  set's size and, only while a download measures its speed, how long that takes.
- **Downloads** (``DownloadQueue``): the order's models one after another (the speech detector
  and the music filter together first), each through ``downloads.Downloads``, so the licence
  check, the disk room and the rights holder's repository are as for any download. A model whose
  licence isn't accepted is refused and skipped, never accepted here.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wavescribe import declined as declined_jobs
from wavescribe import platform
from wavescribe.declined import ASSISTANT_JOBS, DECLINABLE
from wavescribe.log import event
from wavescribe.platform import mac
from wavescribe.radio import bandplan
from wavescribe.radio.kinds import KIND_NAMES
from wavescribe.refusal import Refusal
from wavescribe.units import GB, MB

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.downloads import Downloads

log = logging.getLogger(__name__)


class SetupError(Refusal):
    """A journey change that can't be made; ``code`` names it for the page."""


@dataclass(frozen=True)
class Goal:
    id: str
    name: str  # as the person reads it
    words: str  # what it does, in a line
    receiver: bool  # needs a receiver
    internet: bool  # works only while the internet is up
    want: str  # the models it needs, as models_plan's want: read, translate or assist


GOALS = (
    Goal(
        "internet_stations",
        "Internet radio as text",
        "Stations from the internet, written down as they speak. They need the internet: when "
        "it is down, they stop.",
        False,
        True,
        "read",
    ),
    Goal(
        "fm_radio",
        "FM and medium-wave radio near you",
        "Local stations from your own receiver, written down, with no internet at all.",
        True,
        False,
        "read",
    ),
    Goal(
        "amateurs",
        "Radio amateurs",
        "Licensed amateurs talking to each other, open to listeners, from your own receiver.",
        True,
        False,
        "read",
    ),
    Goal(
        "air_sea",
        "Aircraft and boats",
        "Pilots and air traffic control, ships and harbours, from your own receiver. It asks you "
        "first, when you tune one, whether you may receive it where you are.",
        True,
        False,
        "read",
    ),
    Goal(
        "translate",
        "Translated into your languages",
        "What is said, translated into the languages you read.",
        False,
        False,
        "translate",
    ),
    Goal(
        "alerts",
        "Alerts on words you choose",
        "A notification when words you choose are said. A help, never the only warning: an "
        "alert can be missed, late or wrong.",
        False,
        False,
        "read",
    ),
    Goal(
        "summaries",
        "Summaries and questions",
        "Summaries of what was said, and answers to your questions about it.",
        False,
        False,
        "assist",
    ),
)
GOAL_IDS = tuple(g.id for g in GOALS)
BY_GOAL = {g.id: g for g in GOALS}
RECEIVER_GOALS = frozenset(g.id for g in GOALS if g.receiver)
# The screen to open first: the first chosen goal of this list decides. Radio first, since a
# receiver's stations are found there; Read for the rest; Alerts when they are all there is.
FIRST_SCREEN = (
    ("fm_radio", "radio"),
    ("amateurs", "radio"),
    ("air_sea", "radio"),
    ("internet_stations", "read"),
    ("translate", "read"),
    ("summaries", "read"),
    ("alerts", "alerts"),
)


@dataclass(frozen=True)
class Step:
    id: str
    shown_with: frozenset[str] | None = None  # the goals that show it; None: always
    skippable: bool = True  # False: its state is not the journey's (the terms' acceptance)


# The journey's steps, in order. Adding one is a line here; its state is kept like any other's.
STEPS = (
    Step("terms", skippable=False),  # done only by accepting them (terms.py), never skipped
    Step("intro"),
    Step("where"),
    Step("goals"),
    Step("languages"),
    Step("kinds", RECEIVER_GOALS),
    Step("equipment", RECEIVER_GOALS),  # receivers and antennas: My setup's own data
    Step("models", frozenset(GOAL_IDS)),
    Step("stations", frozenset({"internet_stations"})),
    Step("alerts", frozenset({"alerts"})),
    Step("ready"),
    Step("along_the_way"),  # the small firsts (achievements) to look out for
)
STEP_IDS = tuple(s.id for s in STEPS)
SKIPPABLE = tuple(s.id for s in STEPS if s.skippable)
STATES = ("done", "skipped")

NO_NOTES = "We have no notes for this country: the general ones apply."
LAW_GUIDE = "radio#the-law-where-you-are"  # the packaged guide and its heading (guides.py)
CHECKS_NOTHING = (
    "Wavescribe checks nothing: laws on receiving radio differ by country, and you are "
    "responsible for following yours. Nothing here is legal advice."
)


# -- this Mac's own settings, read here and never sent -----------------------------------------

NOT_COUNTRIES = {"EU", "EZ", "UN", "QO", "ZZ", "XA", "XB"}  # CLDR groupings and placeholders


def mac_languages() -> list[str]:
    """This Mac's preferred languages, in its order (``AppleLanguages``), as BCP-47 tags; else
    the language of ``LANG``. Nothing is sent: macOS's own setting, read here."""
    from wavescribe.config import _BCP47

    said = mac.global_setting("AppleLanguages")
    found = re.findall(r'"?([A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*)"?\s*[,)]', said)
    if not found:
        lang = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").split(".")[0]
        found = [lang.replace("_", "-")] if lang and lang not in ("C", "POSIX") else []
    return list(dict.fromkeys(t for t in found if _BCP47.fullmatch(t)))


def countries(lang: str | None = None) -> dict[str, str]:
    """ISO 3166 country codes and their names in ``lang`` (English by default), from CLDR."""
    from babel import Locale, UnknownLocaleError

    try:
        locale = Locale.parse((lang or "en").replace("-", "_"))
    except (UnknownLocaleError, ValueError, TypeError):
        locale = Locale.parse("en")
    return {
        code: name
        for code, name in locale.territories.items()
        if len(code) == 2 and code.isalpha() and code not in NOT_COUNTRIES
    }


def country_suggestions(names: dict[str, str]) -> list[dict[str, Any]]:
    """The countries this Mac's settings suggest, and from which: its time zone first (where it
    is), then its region setting (which stays after a move); one when they agree. Only
    suggestions: never applied."""
    return [
        {"country": code, "name": names[code], "from": bandplan.COUNTRY_FROM[source]}
        for code, source in bandplan.assumed_countries()
        if code in names
    ]


# -- the journey ------------------------------------------------------------------------------


def _table(app: App) -> dict[str, Any]:
    return app.settings.get("setup") or {}


def chosen_goals(app: App) -> list[str]:
    raw = _table(app).get("goals")
    return [g for g in GOAL_IDS if isinstance(raw, list) and g in raw]


def _steps_state(app: App) -> dict[str, str]:
    raw = _table(app).get("steps")
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if k in SKIPPABLE and v in STATES}


def shown(step: Step, goals: Iterable[str]) -> bool:
    return step.shown_with is None or bool(step.shown_with & set(goals))


def first_screen(goals: Iterable[str]) -> str | None:
    have = set(goals)
    return next((screen for g, screen in FIRST_SCREEN if g in have), None)


DETECT = "detect"  # "I don't know yet": the speech model tells the languages apart by itself
DETECT_WORDS = (
    "Told apart by itself: choosing the languages later makes it faster and more accurate."
)


def on_air(app: App) -> dict[str, Any]:
    """The languages on the air, as the person answered: ``state`` ``unset`` (not answered),
    ``detect`` ("I don't know yet") or ``set``, with ``languages``."""
    raw = _table(app).get("on_air")
    if raw == DETECT:
        return {"state": DETECT, "languages": [], "words": DETECT_WORDS}
    tags = [t for t in raw if isinstance(t, str)] if isinstance(raw, list) else []
    return {"state": "set" if tags else "unset", "languages": tags, "words": None}


def _in_use(app: App) -> bool:
    """Whether this home is in use already: a station, or a model on disk."""
    reg = app.registry
    return bool(app.config.stations) or any(reg.local_path(e) is not None for e in reg.entries())


def journey(app: App) -> dict[str, Any]:
    """The journey as it stands (``GET /api/v1/setup``): each step, whether the goals show
    it and its state; the next step to do; the goals offered and those chosen; the country, the
    languages spoken, the screen to open first, and when it was finished (null: not yet)."""
    from wavescribe import terms

    goals = chosen_goals(app)
    states = _steps_state(app)
    agreed = terms.state(app.settings)
    if agreed["accepted"]:
        states["terms"] = "done"
    steps = [
        {"id": s.id, "shown": shown(s, goals), "state": states.get(s.id), "skippable": s.skippable}
        for s in STEPS
    ]
    table = _table(app)
    finished = table.get("finished")
    return {
        "steps": steps,
        "next": next((s["id"] for s in steps if s["shown"] and s["state"] is None), None),
        "goals": [
            {
                "id": g.id,
                "name": g.name,
                "words": g.words,
                "receiver": g.receiver,
                "internet": g.internet,
                "chosen": g.id in goals,
            }
            for g in GOALS
        ],
        "country": table.get("country") if isinstance(table.get("country"), str) else None,
        "on_air": on_air(app),
        "declined": declined(app),
        "first_screen": first_screen(goals),
        "finished": finished if isinstance(finished, int | float) else None,
        "in_use": _in_use(app),
        "terms": agreed,
    }


def _finish_if_done(d: dict[str, Any]) -> None:
    """Mark the journey finished once every step its goals show has a state."""
    table = d.setdefault("setup", {})
    raw = table.get("goals")
    goals = [g for g in raw if g in GOAL_IDS] if isinstance(raw, list) else []
    states = table.get("steps") or {}
    if all(states.get(s.id) in STATES for s in STEPS if s.skippable and shown(s, goals)):
        table.setdefault("finished", int(time.time()))
    else:
        table.pop("finished", None)


def set_step(app: App, step_id: str, state: str | None) -> dict[str, Any]:
    """``done``, ``skipped``, or None (to do again) for one step."""
    if step_id not in STEP_IDS:
        raise SetupError(
            f"There is no step {step_id!r}: the steps are {', '.join(STEP_IDS)}.", "unknown_step"
        )
    if step_id not in SKIPPABLE:
        raise SetupError(
            "The terms of use are never marked done or skipped: read them, then "
            "accept them on the page or with `terms accept` on the command line.",
            "terms_step",
        )
    if state is not None and state not in STATES:
        raise SetupError("A step is done, skipped, or null to do it again.", "bad_state")

    def mutate(d: dict[str, Any]) -> None:
        steps = d.setdefault("setup", {}).setdefault("steps", {})
        if state is None:
            steps.pop(step_id, None)
        else:
            steps[step_id] = state
        _finish_if_done(d)

    app.settings.update(mutate)
    event(log, "setup_step", step=step_id, state=state)
    return journey(app)


def skip_all(app: App) -> dict[str, Any]:
    """Skip every step not done yet: nothing else changes, so today's defaults stay."""
    goals = chosen_goals(app)

    def mutate(d: dict[str, Any]) -> None:
        steps = d.setdefault("setup", {}).setdefault("steps", {})
        for s in STEPS:
            if s.skippable and shown(s, goals) and steps.get(s.id) not in STATES:
                steps[s.id] = "skipped"
        _finish_if_done(d)

    app.settings.update(mutate)
    event(log, "setup_skipped")
    return journey(app)


def restart(app: App) -> dict[str, Any]:
    """Run the journey again: every step to do, the choices kept (country, goals, languages)."""

    def mutate(d: dict[str, Any]) -> None:
        table = d.setdefault("setup", {})
        table.pop("steps", None)
        table.pop("finished", None)

    app.settings.update(mutate)
    event(log, "setup_restarted")
    return journey(app)


def set_goals(app: App, goals: object) -> dict[str, Any]:
    """Choose the goals: a list of goal ids, several allowed, [] for none."""
    if not isinstance(goals, list) or not all(isinstance(g, str) for g in goals):
        raise SetupError('Say the goals as a list of their ids, such as ["fm_radio"].', "bad_goals")
    if unknown := [g for g in goals if g not in GOAL_IDS]:
        raise SetupError(
            f"There is no goal {unknown[0]!r}: the goals are {', '.join(GOAL_IDS)}.", "unknown_goal"
        )
    keep = [g for g in GOAL_IDS if g in goals]

    def mutate(d: dict[str, Any]) -> None:
        d.setdefault("setup", {})["goals"] = keep
        if d["setup"].get("steps") or d["setup"].get("finished"):
            _finish_if_done(d)

    app.settings.update(mutate)
    event(log, "setup_goals", goals=keep)
    return journey(app)


# -- where you are ----------------------------------------------------------------------------


def _band(b: bandplan.Band) -> dict[str, Any]:
    return {
        "id": b.id,
        "name": b.name,
        "start_mhz": b.start_hz / 1e6,
        "stop_mhz": b.stop_hz / 1e6,
        "class": b.privacy,
        "group": b.group,
    }


def where_view(app: App, lang: str | None = None) -> dict[str, Any]:
    """Where the person is (``GET /api/v1/setup/where``): the country chosen (null until
    chosen), suggestions from this Mac's settings (its time zone's country first), every
    country by name (in ``lang``), the band plan's region and its bands, and the notes
    Wavescribe has for the country: none."""
    names = countries(lang)
    country = _table(app).get("country")
    country = country if isinstance(country, str) and country in names else None
    region, source = app.radio.region()
    suggestions = [] if country else country_suggestions(names)
    return {
        "country": country,
        "country_name": names.get(country) if country else None,
        "suggestions": suggestions,
        "suggestion": suggestions[0] if suggestions else None,  # the first, for older readers
        "countries": [
            {"code": c, "name": n} for c, n in sorted(names.items(), key=lambda kv: kv[1])
        ],
        "region": region,
        "region_name": bandplan.REGION_NAMES.get(region, region),
        "region_source": source,
        "bands": [_band(b) for b in bandplan.region_bands(region)],
        "notes": {"have": False, "words": NO_NOTES, "guide": LAW_GUIDE},
    }


def set_country(app: App, country: object) -> dict[str, Any]:
    """Choose the country (an ISO 3166 code), or None to clear it. A country also chooses the
    band plan's region, as the Radio tab's region does, and says what that did to what was found
    (``RadioService.set_region``: ``finds_not_kept``, ``says``); clearing it leaves the region
    as it is."""
    names = countries()
    if country is not None:
        if not isinstance(country, str) or country.upper() not in names:
            raise SetupError(
                'Choose a country by its two-letter code, such as "NZ".', "bad_country"
            )
        country = country.upper()

    def mutate(d: dict[str, Any]) -> None:
        table = d.setdefault("setup", {})
        if country is None:
            table.pop("country", None)
        else:
            table["country"] = country

    app.settings.update(mutate)
    went = {"finds_not_kept": 0, "says": None}
    if country is not None:
        went = app.radio.set_region(bandplan.region_for_country(country))
    event(log, "setup_country", country=country)
    return {**where_view(app), **went}


# -- languages --------------------------------------------------------------------------------


def languages_view(app: App) -> dict[str, Any]:
    """The languages (``GET /api/v1/setup/languages``): those spoken on the radio as chosen
    here, those the stations name, this Mac's preferred languages as a suggestion of order (never
    chosen), and the home's languages to read in (``/api/v1/home-language``)."""
    from wavescribe.languages import language_name

    named = [s.language for s in app.config.stations if s.language and s.language != "auto"]
    mac = mac_languages()
    suggestion = None
    if mac:
        suggestion = {
            "languages": [{"tag": t, "name": language_name(t)} for t in mac],
            "from": f"on this {platform.MACHINE}",
        }
    return {
        "on_air": on_air(app),
        "stations_speak": list(dict.fromkeys(named)),
        "suggestion": suggestion,
        "home": app.home_language_view(),
    }


def set_on_air(app: App, answer: object) -> dict[str, Any]:
    """The languages on the air: BCP-47 tags, ``"detect"`` ("I don't know yet"), or None to
    take the answer back (unset)."""
    from wavescribe.config import _BCP47

    if answer == DETECT or answer is None:
        keep: Any = answer
    elif (
        isinstance(answer, list)
        and answer
        and all(isinstance(t, str) and _BCP47.fullmatch(t) for t in answer)
    ):
        keep = list(dict.fromkeys(answer))
    else:
        raise SetupError(
            'Say the languages on the air as BCP-47 tags, such as ["es-MX", "fr"], or "detect" '
            "when you don't know yet.",
            "bad_language",
        )

    def mutate(d: dict[str, Any]) -> None:
        table = d.setdefault("setup", {})
        if keep is None:
            table.pop("on_air", None)
        else:
            table["on_air"] = keep

    app.settings.update(mutate)
    event(log, "setup_on_air", answer=keep)
    return languages_view(app)


# -- jobs declined (declined.py keeps the list) -----------------------------------------------


def declined(app: App) -> list[str]:
    return declined_jobs.jobs(app.settings)


def set_declined(app: App, job: str, value: object) -> dict[str, Any]:
    """Decline a job knowingly, or take it back (``POST /api/v1/setup/jobs/<job>``)."""
    if job not in DECLINABLE:
        raise SetupError(
            f"{job!r} can't be declined: the jobs that can are {', '.join(DECLINABLE)}.",
            "not_declinable",
        )
    if not isinstance(value, bool):
        raise SetupError('Say {"declined": true} or false.', "bad_body")
    declined_jobs.decline(app.settings, [job], value)
    event(log, "setup_declined", job=job, declined=value)
    return journey(app)


def jobs_of_model(entry: Any) -> tuple[str, ...]:
    """The jobs a person may decline that a model does: a translation model translates, and
    one that writes (``admin.writes_words``) does the assistant's jobs too."""
    from wavescribe import admin  # it brings numpy: only when asked

    if entry.capability != "translate":
        return ()
    return ("translation", *ASSISTANT_JOBS) if admin.writes_words(entry) else ("translation",)


def model_chosen(app: App, model_id: str) -> None:
    """A model the person chose to download, outside the first run's own downloads (whose page
    says what is declined itself, model by model): each job it does is wanted again."""
    declined_jobs.want_again(app.settings, jobs_of_model(app.registry.get(model_id)), "model_fetch")


# -- kinds of radio ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    id: str  # the privacy class
    name: str
    words: str
    law: str  # what is said of it in many countries (docs/RADIO.md, The law where you are)


# In the order shown: the open ones, then those that ask first, digital, and private radio last.
# Each kind's title, line and what is said of it in many countries (its warning) come from the
# one table (radio/kinds.py), so the first run says what Settings says; private radio last.
KINDS = tuple(Kind(k, n.label, n.words, n.warning) for k, n in KIND_NAMES.items())


def _rule(cls: str) -> tuple[str, str]:
    if cls == "digital":
        return "cant_be_read", "Can't be read: Wavescribe has no digital decoder."
    if bandplan.POLICIES[cls].needs_ack:
        return "asks_first", "Asks you once, before you first listen to it."
    return "open", "Open: nothing to confirm."


def kinds_view(app: App) -> dict[str, Any]:
    """Each kind of radio (``GET /api/v1/setup/kinds``): what it is, the region's bands in
    it and the groups the Radio tab shows them in, its rule, what is kept of it now, whether
    listening to it is confirmed now (and the stations kept in it), what else it asks once
    (``asks``: radio/confirmations.py), and the general note on it. Nothing here confirms one."""
    from wavescribe.radio import confirmations

    region, _ = app.radio.region()
    bands = bandplan.region_bands(region)
    out = []
    for k in KINDS:
        rule, rule_words = _rule(k.id)
        mine = [b for b in bands if b.privacy == k.id]
        p = bandplan.POLICIES[k.id]
        confirmable = rule == "asks_first"
        stations = [s.name for s in app.config.stations if s.sdr is not None and s.privacy == k.id]
        out.append(
            {
                "id": k.id,
                "name": k.name,
                "words": k.words,
                "rule": rule,
                "rule_words": rule_words,
                "bands": [_band(b) for b in mine],
                "groups": list(dict.fromkeys(b.group for b in mine)),
                "kept": {
                    "text_days": bandplan.days_out(p.text_days),
                    "audio": p.audio,
                    "export": p.export,
                },
                "confirmable": confirmable,
                "confirmed": (
                    {"listen": confirmations.confirmed(k.id, "listen"), "stations": stations}
                    if confirmable
                    else None
                ),
                "asks": [a for a in confirmations.ACTS if confirmations.asks(k.id, a)],
                "law": k.law,
            }
        )
    return {
        "region": region,
        "region_name": bandplan.REGION_NAMES.get(region, region),
        "kinds": out,
        "words": CHECKS_NOTHING,
        "notes": {"have": False, "words": NO_NOTES, "guide": LAW_GUIDE},
    }


# -- ready for offline ------------------------------------------------------------------------

INTERNET_STATIONS = "Internet stations work only while the internet is up."
ALWAYS_NOUN = {"vad": "the speech detector", "gate": "the music filter"}
ALWAYS_WHY = {
    "vad": "finds where someone is speaking",
    "gate": "keeps songs from being written down",
}


@dataclass
class _Need:
    """One model a job needs, or why none can be had."""

    job: str  # vad, gate, speech:<lang>, translation, assistant
    pick: dict[str, Any] | None  # the installed pick, else the plan's first; None: no pick here
    installed: bool
    noun: str  # "the speech model for Portuguese"
    why: str  # "turns speech into text for Portuguese"
    cannot: str | None = None
    picks: list[dict[str, Any]] = field(default_factory=list)  # every pick, first recommended

    @property
    def chosen(self) -> dict[str, Any]:
        """The pick of a need kept for having one (models to download, the download order)."""
        if self.pick is None:
            raise ValueError(f"no model can be had for {self.job}")
        return self.pick


def _plan_inputs(app: App, goals: list[str]) -> tuple[str, list[str], list[str], str]:
    """What models_plan is asked: want, languages on the air, languages to read in, home state.
    Jobs declined still count here, so that what they would need can be said."""
    home = app.home_language_view()
    into = list(home["translate_to"]) if home["state"] == "set" else []
    named = [s.language for s in app.config.stations if s.language and s.language != "auto"]
    langs = list(dict.fromkeys([*on_air(app)["languages"], *named])) or ["auto"]
    wants = {BY_GOAL[g].want for g in goals}
    if "alerts" in goals:
        wants.add("assist")  # rules in your words need the model that writes
    want = "assist" if "assist" in wants else "translate" if "translate" in wants else "read"
    if want != "read" and not into:
        want = "read"  # nothing to translate into yet: the goal says it needs the languages
    return want, langs, into, home["state"]


def _needs(plan: dict[str, Any], into: list[str], reg: Any) -> dict[str, list[_Need]]:
    """Each kind of job's needs from the plan: ``base`` (what any text needs: the speech
    detector, the music filter and a speech model per language), ``translation`` and
    ``assistant`` (the model that writes: summaries, and rules in your words)."""
    from wavescribe.languages import language_name
    from wavescribe.radio.words import joined

    needs: dict[str, list[_Need]] = {"base": [], "translation": [], "assistant": []}
    for a in plan["always"]:
        cap = reg.get(a["id"]).capability
        # A capability these words don't know yet (a model added later) is named as it is.
        noun = ALWAYS_NOUN.get(cap) or a.get("name") or a["id"]
        why = ALWAYS_WHY.get(cap) or a.get("summary") or "needed for any text"
        needs["base"].append(_Need(cap, a, a["installed"], noun, why, picks=[a]))
    for job in plan["jobs"]["speech"]:
        lang = job["language"]
        if lang == "auto":
            noun, why = "the speech model", "turns speech into text and tells languages apart"
        else:
            noun = f"the speech model for {language_name(lang)}"
            why = f"turns speech into text for {language_name(lang)}"
        needs["base"].append(_job_need(f"speech:{lang}", job, noun, why))
    tr = plan["jobs"]["translation"]
    if tr is not None:
        into_words = joined([language_name(t) for t in into])
        needs["translation"].append(
            _job_need("translation", tr, "the translator", f"translates into {into_words}")
        )
    a = plan["jobs"]["assistant"]
    if a is not None:
        why = "writes summaries, answers questions and reads rules in your words"
        if a.get("same_as"):
            needs["assistant"] = [
                _Need(
                    "assistant",
                    n.pick,
                    n.installed,
                    n.noun,
                    f"{n.why}; it also {why}",
                    n.cannot,
                    n.picks,
                )
                for n in needs["translation"]
            ]
        else:
            needs["assistant"].append(_job_need("assistant", a, "the model that writes", why))
    return needs


def _job_need(job: str, j: dict[str, Any], noun: str, why: str) -> _Need:
    """A job's need from its plan (``admin.models_plan``): the model installed that can do it,
    else the recommended one; ``picks``, the models it may take, the recommended first (those
    that don't fit this Mac left out)."""
    picks = [o for o in j["options"] if o["role"] != "doesnt_fit"]
    have = next((p for p in picks if p["installed"]), None)
    rec = next((p for p in picks if p["id"] == j["recommended"]), None)
    if have is None and rec is None:
        return _Need(job, None, False, noun, why, j["cannot"])
    return _Need(job, have or rec, have is not None, noun, why, picks=picks)


def _goal_needs(goal: Goal, needs: dict[str, list[_Need]]) -> list[_Need]:
    out = list(needs["base"])
    if goal.want == "translate":
        out += needs["translation"]
    if goal.want == "assist":
        out += needs["assistant"]
    return out


# A goal a declined job switches off.
DECLINED_GOAL = {"translate": "translation", "summaries": "summaries"}


def _gb(sizes: Iterable[float | None]) -> tuple[float, bool]:
    """The sum of the sizes known, and whether one wasn't known."""
    sizes = list(sizes)
    return round(sum(s or 0.0 for s in sizes), 2), any(s is None for s in sizes)


def _gb_words(gb: float, unknown: bool) -> str:
    """A size as said: "2.1 GB", "under 0.1 GB"; with a size unknown, "at least …"."""
    said = "under 0.1 GB" if gb < 0.05 else f"{gb:.1f} GB"
    if unknown:
        return f"at least {said}" if gb else "a download of unknown size"
    return said


def _receivers(app: App) -> dict[str, Any]:
    from wavescribe.sources import sdr

    set_up = [d.id for d in app.config.devices]
    try:
        found = [d["serial"] for d in sdr.recent_dongles()]
    except Exception:  # noqa: BLE001 - a listing that fails says nothing found; the Radio tab says why
        found = []
    known = {d.serial for d in app.config.devices}
    return {"set_up": set_up, "found": len([s for s in found if s not in known])}


def receivers_view(app: App) -> dict[str, Any]:
    """The first run's receiver step (``GET /api/v1/setup/receivers``): per receiver set up,
    in the order the page colours them (``colour_order``), whether it is plugged in and free,
    what holds it, its antenna and the antenna's place, and what it is for (``role``, with
    ``role_default`` and ``role_when_default``; set with
    ``POST /api/v1/receivers/<id>/role``); and the dongles plugged in but not set up
    (``found``)."""
    from wavescribe import admin
    from wavescribe.radio import roles as receiver_roles
    from wavescribe.sources import sdr

    try:
        listed = sdr.recent_dongles()
    except Exception:  # noqa: BLE001 - a listing that fails says nothing found; the Radio tab says why
        listed = []
    plugged = {d.get("serial") for d in listed}
    rows = {r["id"]: r for r in app.radio.receivers()}
    free = {d.id for d in app.radio.free_for_look(prefer=False)}
    antennas = admin.antenna_setup(app)
    out = []
    for d in app.config.devices:
        r = rows[d.id]
        dev = sdr.find_device(d.serial)
        a = antennas.of(d.id)
        out.append(
            {
                "id": d.id,
                "serial": d.serial,
                "colour_order": r["colour_order"],
                "plugged_in": d.serial in plugged or (dev is not None and dev.connected),
                "free": d.id in free,
                "busy": r["busy"],
                "busy_code": r["busy_code"],
                "trouble": r["trouble"],
                "set_aside": r["state"] == "set_aside",
                "antenna": None
                if a is None
                else {"id": a.id, "name": a.name, "kind": a.kind, "place": a.place},
                "role": r["role"],
                "role_default": r["role_default"],
                "role_when_default": r["role_when_default"],
                "stations": [s["name"] for s in r["stations"]],
            }
        )
    known = {d.serial for d in app.config.devices}
    return {
        "receivers": out,
        "found": [d for d in listed if d.get("serial") not in known],
        "roles": list(receiver_roles.ROLES),
        "colour_order": receiver_roles.colour_order(app),
    }


def _verdict(
    goal: Goal,
    needs: list[_Need],
    receivers: dict[str, Any],
    home_state: str,
    downloading: set[str],
    off: list[str],
) -> dict[str, Any]:
    from wavescribe.radio.words import joined

    missing: list[dict[str, Any]] = []
    cannot = [n for n in needs if n.pick is None]
    wants_languages = goal.want in ("translate", "assist") and home_state != "set"
    no_receiver = goal.receiver and not receivers["set_up"]
    models = list({n.pick["id"]: n for n in needs if n.pick and not n.installed}.values())
    for n in cannot:
        missing.append({"kind": "cannot", "job": n.job, "words": n.cannot})
    if wants_languages:
        missing.append({"kind": "languages"})
    if no_receiver:
        missing.append({"kind": "receiver", "found": receivers["found"]})
    for n in models:
        missing.append(
            {
                "kind": "model",
                "id": n.chosen["id"],
                "name": n.chosen["name"],
                "size_gb": n.chosen["size_gb"],
                "noun": n.noun,
                "downloading": n.chosen["id"] in downloading,
            }
        )
    gb, unknown = _gb(n.chosen["size_gb"] for n in models)
    if DECLINED_GOAL.get(goal.id) in off:
        verdict, words = "declined", f"{goal.name}: switched off by you"
        if models:
            words += f": needs {_gb_words(gb, unknown)}"
    elif cannot:
        verdict, words = "cant", f"{goal.name}: this {platform.MACHINE} can't. {cannot[0].cannot}"
    elif wants_languages:
        verdict = "needs_choice"
        if home_state == "unset":
            words = f"{goal.name}: choose the languages you read first"
        else:
            words = f"{goal.name}: you chose the original words only; choose languages to read in"
    elif no_receiver:
        verdict = "needs_receiver"
        words = (
            f"{goal.name}: a receiver is plugged in; set it up"
            if receivers["found"]
            else f"{goal.name}: needs a receiver"
        )
        if models:
            words += f", and {_gb_words(gb, unknown)} more: {joined([n.noun for n in models])}"
    elif models:
        verdict = "needs_download"
        words = (
            f"{goal.name}: needs {_gb_words(gb, unknown)} more: {joined([n.noun for n in models])}"
        )
    elif goal.internet:
        verdict, words = "ready_online", f"{goal.name}: ready while the internet is up"
    else:
        verdict, words = "ready", f"{goal.name}: ready"
    return {
        "id": goal.id,
        "name": goal.name,
        "verdict": verdict,
        "words": words,
        "missing": missing,
        "needs_gb": gb,
        "size_unknown": unknown,
        "internet": goal.internet,
        "asks_first": goal.id == "air_sea",
    }


def _order(
    seq: list[_Need],
    goals: list[Goal],
    needs: dict[str, list[_Need]],
    states: dict[str, dict[str, Any]],
    reg: Any,
    blocked: set[str],
    queued: list[str],
) -> list[dict[str, Any]]:
    """The models to download, smallest useful set first: the speech detector and the music
    filter together (batch 0), then the speech models, the translator and the model that writes,
    each on its own (``seq``, recommended). ``unlocks``: the goals whose last missing model it
    is. After them, the models queued or downloading that weren't recommended (``queued``), each
    in a batch of its own, ``recommended`` false."""
    # A goal this Mac can't run, waiting for a choice (the languages to read in) or switched off
    # by the person is unlocked by no download.
    pending = {
        g.id: {n.pick["id"] for n in _goal_needs(g, needs) if n.pick and not n.installed}
        for g in goals
        if g.id not in blocked
    }
    picks = {p["id"]: (p, n) for group in needs.values() for n in group for p in n.picks}
    extras = [i for i in queued if i not in {n.pick["id"] for n in seq if n.pick}]
    out, cumulative, batch = [], 0.0, 0
    rows = [(n.pick, n, True) for n in seq] + [
        (picks[i][0] if i in picks else None, picks[i][1] if i in picks else None, False)
        for i in extras
    ]
    for k, (pick, n, recommended) in enumerate(rows):
        pid = pick["id"] if pick else extras[k - len(seq)]
        entry = reg.get(pid)
        if k and not (
            recommended and n is not None and n.job in ALWAYS_NOUN and seq[k - 1].job in ALWAYS_NOUN
        ):
            batch += 1
        unlocks = []
        for gid, left in pending.items():
            if pid in left:
                left.discard(pid)
                if not left:
                    unlocks.append(gid)
        size = pick["size_gb"] if pick else entry.size_gb
        cumulative += size or 0.0
        job = states.get(pid) or {}
        state = (
            "downloading"
            if job.get("state") in ("running", "stopping")
            else "failed"
            if job.get("state") == "failed"
            else "missing"
        )
        out.append(
            {
                "id": pid,
                "name": pick["name"] if pick else entry.name,
                "size_gb": size,
                "why": n.why if n else entry.summary,
                "batch": batch,
                "unlocks": unlocks,
                "recommended": recommended,
                "state": state,
                "bytes": job.get("bytes"),
                "total_bytes": job.get("total_bytes"),
                "error": job.get("error") if state == "failed" else None,
                "cumulative_gb": round(cumulative, 2),
                "tier": entry.tier,
                "license": entry.license,
                "accepted": pick["accepted"] if pick else None,
            }
        )
    return out


def _sequence(goals: list[Goal], needs: dict[str, list[_Need]], off: list[str]) -> list[_Need]:
    """The recommended downloads for the goals, in order, each model once: what any text needs,
    the translator, the model that writes; nothing a declined job alone would need, and nothing
    at all with no goal chosen."""
    ids = {g.id for g in goals}
    use = {"base"} if ids else set()
    if "translate" in ids and "translation" not in off:
        use.add("translation")
    if ("summaries" in ids and "summaries" not in off) or (
        "alerts" in ids and "rules_in_words" not in off
    ):
        use.add("assistant")
    seq: list[_Need] = []
    for group in ("base", "translation", "assistant"):
        if group not in use:
            continue
        for n in needs[group]:
            if n.pick is None or n.installed:
                continue
            if all(s.chosen["id"] != n.pick["id"] for s in seq):
                seq.append(n)
    return seq


JOB_NAMES = {
    "listening": "Finding speech, skipping songs",
    "translation": "Translation",
    "rules_in_words": "Alerts described in your words",
    "summaries": "Summaries and questions",
}


def job_sources(job: str) -> tuple[str, ...]:
    """Where a job can run: ``built_in`` (a model on this Mac), and for the assistant's jobs a
    model program or an online service too (``outside.SOURCES``). The page offers another way
    only where this names more than one."""
    from wavescribe.outside import SOURCES

    return SOURCES if job in ASSISTANT_JOBS else ("built_in",)


def _jobs(
    goals: list[str], needs: dict[str, list[_Need]], home_state: str, off: list[str]
) -> list[dict[str, Any]]:
    """Each job of the downloads step: what it is, whether it is declined, ready, waits for a
    download or a choice, or can't run here, and the models that can do it (the recommended
    first). ``source`` is where it runs: ``built_in`` (a model on this Mac). None with no goal
    chosen: the downloads step shows only for the goals chosen."""
    from wavescribe.languages import language_name
    from wavescribe.radio.words import joined

    if not goals:
        return []
    jobs: list[tuple[str, str, list[_Need]]] = [
        ("listening", JOB_NAMES["listening"], [n for n in needs["base"] if n.job in ALWAYS_NOUN])
    ]
    for n in needs["base"]:
        if n.job.startswith("speech:"):
            lang = n.job.split(":", 1)[1]
            name = (
                "Speech to text, languages told apart"
                if lang == "auto"
                else f"Speech to text: {language_name(lang)}"
            )
            jobs.append((n.job, name, [n]))
    if "translate" in goals:
        jobs.append(("translation", JOB_NAMES["translation"], needs["translation"]))
    if "alerts" in goals:
        jobs.append(("rules_in_words", JOB_NAMES["rules_in_words"], needs["assistant"]))
    if "summaries" in goals:
        jobs.append(("summaries", JOB_NAMES["summaries"], needs["assistant"]))
    out = []
    for jid, name, ns in jobs:
        missing = list({n.pick["id"]: n for n in ns if n.pick and not n.installed}.values())
        gb, unknown = _gb(n.chosen["size_gb"] for n in missing)
        cannot = next((n.cannot for n in ns if n.pick is None), None)
        if jid in off:
            state, words = "declined", f"{name}: switched off by you"
            if missing:
                words += f": needs {_gb_words(gb, unknown)}"
        elif not ns and jid in DECLINABLE:  # no plan for it: no languages to read in yet
            state = "needs_choice"
            words = f"{name}: choose the languages you read first"
        elif cannot:
            state, words = "cant", f"{name}: this {platform.MACHINE} can't. {cannot}"
        elif missing:
            state = "needs_download"
            words = f"{name}: needs {_gb_words(gb, unknown)}: {joined([n.noun for n in missing])}"
        else:
            state, words = "ready", f"{name}: ready"
        models = []
        for n in ns:
            for p in n.picks:
                if all(m["id"] != p["id"] for m in models):
                    models.append(
                        {
                            "id": p["id"],
                            "name": p["name"],
                            "size_gb": p["size_gb"],
                            "installed": p["installed"],
                            "recommended": p.get("role", "recommended") == "recommended",
                            "tier": p["tier"],
                            "accepted": p["accepted"],
                        }
                    )
        out.append(
            {
                "id": jid,
                "name": name,
                "declinable": jid in DECLINABLE,
                "declined": jid in off,
                "state": state,
                "words": words,
                "needs_gb": gb,
                "models": models,
                "source": "built_in",
                "sources": list(job_sources(jid)),
            }
        )
    del home_state
    return out


def _first(
    order: list[dict[str, Any]], states: dict[str, dict[str, Any]], waiting: dict[str, str]
) -> dict[str, Any] | None:
    """The first set that makes something work: the order up to the first batch that unlocks a
    goal; and how long it takes, only at a speed a running download has measured."""
    from wavescribe.radio.words import joined

    if not order:
        return None
    until = next((o["batch"] for o in order if o["unlocks"]), order[-1]["batch"])
    items = [o for o in order if o["batch"] <= until]
    unlocks = [g for o in items for g in o["unlocks"]]
    gb, unknown = _gb(o["size_gb"] for o in items)
    names = [BY_GOAL[g].name for g in unlocks if g not in waiting]
    later = [BY_GOAL[g].name for g in unlocks if waiting.get(g) == "needs_receiver"]
    size = _gb_words(gb, unknown)
    if names:
        words = f"The first {size} makes {'this' if len(names) == 1 else 'these'} work: "
        words += "; ".join(names) + "."
    else:  # what it serves needs something more first (a receiver), or this Mac can't run it
        words = f"The first {size}: {joined([o['why'] for o in items])}."
    if later:
        words += " With a receiver, also: " + "; ".join(later) + "."
    speed = sum(
        j.get("speed") or 0 for j in states.values() if j.get("state") in ("running", "stopping")
    )
    timing = None
    if speed and not unknown:
        left = 0
        for o in items:
            total = o["total_bytes"] or int((o["size_gb"] or 0) * GB)
            left += max(0, total - (o["bytes"] or 0))
        seconds = round(left / speed)
        timing = {
            "seconds": seconds,
            "speed_bytes_s": int(speed),
            "words": f"about {_duration(seconds)} at the {speed / MB:.1f} MB/s measured now",
        }
    return {
        "ids": [o["id"] for o in items],
        "gb": gb,
        "size_unknown": unknown,
        "unlocks": unlocks,
        "words": words,
        "time": timing,
    }


def _duration(seconds: int) -> str:
    if seconds < 90:
        return "a minute"
    minutes = round(seconds / 60)
    if minutes < 90:
        return f"{minutes} minutes"
    hours = seconds / 3600
    return f"{hours:.1f} hours"


def ready_view(app: App) -> dict[str, Any]:
    """Whether Wavescribe is ready for what the person wants, on this Mac and with no internet
    (``GET /api/v1/setup/ready``). Reads the registry, the disk and the downloads running:
    no network, no download, no model loaded. It reports only on the goals the person chose, as
    the steps show only for them: with none, no goal, job or download is said to be missing."""
    from wavescribe import admin

    goals = chosen_goals(app)
    off = declined(app)
    want, langs, into, home_state = _plan_inputs(app, goals)
    from wavescribe.asr.recheck import wanted

    plan = admin.models_plan(
        app.registry,
        want,
        ",".join(langs),
        ",".join(into) or None,
        recheck=wanted({"asr": app.settings.get("asr")}),
    )
    needs = _needs(plan, into, app.registry)
    states = app.downloads.status()
    downloading = {k for k, j in states.items() if j["state"] in ("running", "stopping")}
    receivers = _receivers(app)
    verdicts = [
        {
            **_verdict(g, _goal_needs(g, needs), receivers, home_state, downloading, off),
            "chosen": g.id in goals,
        }
        for g in GOALS
        if g.id in goals
    ]
    waiting = {
        v["id"]: v["verdict"]
        for v in verdicts
        if v["verdict"] in ("needs_receiver", "needs_choice")
    }
    ordered_goals = [BY_GOAL[g] for g in goals]  # the order follows the goals chosen
    blocked = {v["id"] for v in verdicts if v["verdict"] in ("cant", "needs_choice", "declined")}
    queue = app.setup_downloads.status()
    queued = [i for b in queue["batches"] for i in b if queue["state"] == "running"]
    queued += sorted(downloading - set(queued))
    seq = _sequence(ordered_goals, needs, off)
    order = _order(seq, ordered_goals, needs, states, app.registry, blocked, queued)
    reg = app.registry
    nothing = not any(reg.local_path(e) is not None for e in reg.entries())
    region, _ = app.radio.region()
    region_name = bandplan.REGION_NAMES.get(region)  # None while no region is chosen ("auto")
    here = f"on this {platform.MACHINE}"
    plans = (
        f"The band plan for {region_name} is {here}."
        if region_name
        else f"The band plans for every region are {here}."
    )
    return {
        "goals": verdicts,
        "jobs": _jobs(goals, needs, home_state, off),
        "order": order,
        "first": _first(order, states, waiting),
        "nothing_installed": nothing,
        "on_this_mac": [
            {"what": "guides", "words": f"The guides are {here}: they open with no internet."},
            {"what": "band_plans", "words": plans},
        ],
        "needs_internet": [
            {"what": "internet_stations", "words": INTERNET_STATIONS},
            {"what": "downloads", "words": "Downloading models needs the internet, once."},
        ],
        "receivers": receivers,
        "languages": {
            "on_air": on_air(app),
            "planned": langs,
            "into": into,
            "into_state": home_state,
        },
        "disk_free_gb": plan["disk_free_gb"],
        "queue": queue,
    }


# -- downloads, one after another -------------------------------------------------------------


class DownloadQueue:
    """The journey's downloads, one batch after another (``POST /api/v1/setup/downloads``).
    Each model goes through ``Downloads.start``, which checks its licence and the disk first: a
    refusal is kept with its sentence and the queue goes on with the next."""

    POLL_S = 1.0

    def __init__(self, downloads: Downloads) -> None:
        self.downloads = downloads
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "state": "idle",
            "batches": [],
            "current": [],
            "done": [],
            "failed": [],
            "refused": [],
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {k: (list(v) if isinstance(v, list) else v) for k, v in self._state.items()}

    def start(self, batches: list[list[str]]) -> dict[str, Any]:
        batches = [b for b in batches if b]
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise SetupError(
                    "The downloads are already going: stop them first to change the list.",
                    "downloads_running",
                )
            if not batches:
                raise SetupError(
                    f"Nothing to download: every model chosen is on this {platform.MACHINE}.",
                    "nothing_to_download",
                )
            self._stop.clear()
            self._state = {
                "state": "running",
                "batches": batches,
                "current": [],
                "done": [],
                "failed": [],
                "refused": [],
            }
            self._thread = threading.Thread(
                target=self._run, args=(batches,), daemon=True, name="setup-downloads"
            )
            self._thread.start()
        event(log, "setup_downloads", batches=batches)
        return self.status()

    def _run(self, batches: list[list[str]]) -> None:
        from wavescribe.registry import ModelError

        for batch in batches:
            if self._stop.is_set():
                break
            started = []
            for model_id in batch:
                try:
                    self.downloads.start(model_id)
                    started.append(model_id)
                except ModelError as e:
                    with self._lock:
                        self._state["refused"].append({"model": model_id, "error": str(e)})
            with self._lock:
                self._state["current"] = list(started)
            while started and not self._stop.wait(self.POLL_S):
                jobs = self.downloads.status()
                if all(
                    jobs.get(m, {}).get("state") not in ("running", "stopping") for m in started
                ):
                    break
            jobs = self.downloads.status()
            with self._lock:
                for m in started:
                    job = jobs.get(m, {})
                    if job.get("state") == "done":
                        self._state["done"].append(m)
                    elif job.get("state") in ("failed", "stopped"):
                        self._state["failed"].append(
                            {"model": m, "state": job["state"], "error": job.get("error")}
                        )
                self._state["current"] = []
        with self._lock:
            self._state["state"] = "stopped" if self._stop.is_set() else "done"
            ended = dict(self._state)
        refused = [r["model"] for r in ended["refused"]]
        event(
            log, "setup_downloads_ended", state=ended["state"], done=ended["done"], refused=refused
        )

    def stop(self) -> dict[str, Any]:
        """Stop the queue, and the downloads of its batch now running (what they kept stays,
        for the next download to go on from)."""
        self._stop.set()
        with self._lock:
            current = list(self._state["current"])
            thread = self._thread
        for m in current:
            with contextlib.suppress(Exception):
                self.downloads.stop(m)
        if thread is not None:
            thread.join(10)
        return self.status()

    def close(self) -> None:
        self._stop.set()


def queue_batches(app: App, ids: object) -> list[list[str]]:
    """The batches to download: the ready order's missing models (not downloading already), or
    only ``ids`` among them, in that order; an id not in the order gets a batch of its own."""
    view = ready_view(app)
    order = [o for o in view["order"] if o["state"] != "downloading"]
    if ids is None:
        wanted = [o["id"] for o in order if o["recommended"]]
    elif isinstance(ids, list) and all(isinstance(i, str) for i in ids):
        for i in ids:
            app.registry.get(i)  # ModelError for one that isn't a model
        wanted = list(dict.fromkeys(ids))
    else:
        raise SetupError(
            "Say the models as a list of ids, or nothing for the ready order's.", "bad_ids"
        )
    batches: dict[int, list[str]] = {}
    for o in order:
        if o["id"] in wanted:
            batches.setdefault(o["batch"], []).append(o["id"])
    out = [batches[k] for k in sorted(batches)]
    placed = {i for b in out for i in b}
    out += [[i] for i in wanted if i not in placed]
    return out


def start_downloads(app: App, ids: object = None) -> dict[str, Any]:
    from wavescribe import terms

    terms.check("download")
    return app.setup_downloads.start(queue_batches(app, ids))
