# SPDX-License-Identifier: Apache-2.0
"""Alerts: rule hits grouped into alerts, delivered as notifications and speech, kept as CAP.

Detection runs on source-language text the moment ASR finishes (``Alerter.on_transcript``).
Translation is only for the people reading or hearing the alert: delivery asks for it ahead of
the station backlog and waits at most ``translation_wait_s``, then goes out with whatever it has.
A translation that comes back in the wrong language is discarded, and a spoken alert without a
checked translation says the language's fixed fallback phrase instead, so nothing invented is
ever spoken and a voice always has words to say (one that isn't installed speaks nothing: its
action fails, and the delivery is marked partial or failed).

Alert fatigue: an alert is one incident. Repeats of its rule (on any station) fold into it as
mentions and are not announced again, unless the severity rises; once nobody has mentioned it for
``cooldown_minutes`` the incident is over, and the next mention is a new alert (except a line a
station says again within ``REPEAT_S``, which folds into the alert it raised while that stayed
low: a programme broadcast again). While it goes on,
``remind_minutes`` (60 by default, 0 for never) after it was last announced a mention brings one
"still being mentioned" reminder: notified, logged and sent to webhooks, never spoken. One
utterance that trips several rules is announced once, by its most severe alert; the others are
marked ``covered``. Every event handed on (``on_alert``, ``on_delivered``) says what it is in
``change``: ``new``, ``escalated``, ``reminder`` and ``ended`` were announced; ``update`` is
anything else (a mention, a translation, a delivery outcome).

Delivery state follows bandwatch's lesson: an alert is marked delivered only once an action
confirmed it, and each action's outcome is stored next to it.

Delivery never depends on the database: every write to the store is best effort (``_keep``),
and an alert whose delivery could not run is marked failed rather than left pending, so the
rule's next mention announces it. One whose actions ran but reached nobody (notifications
switched off, a missing voice) is tried again at a mention ``RETRY_S`` later, then twice as
long each time, without sending its webhooks again: retrying at every mention announced one
story dozens of times.

Station alerts (a station gone silent, a traffic announcement; ``alerts/watch.py``) take the
same path with text worded by Wavescribe instead of words heard (``on_station``); a silence
says once when it is over (``station_back``).

A muted rule (``alerts/mute.py``) still makes its alerts and keeps them, marked ``muted``, so
what it would have announced can be read; nothing of it is announced or sent while the mute
lasts.
"""

from __future__ import annotations

import collections
import dataclasses
import logging
import queue
import re
import threading
import time
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe.alerts import mute
from wavescribe.alerts import sound as sounds
from wavescribe.alerts.actions import (
    NOBODY,
    TURNED_OFF,
    ActionError,
    Actions,
    Notice,
    platform_actions,
)
from wavescribe.asr.checks import wrong_language
from wavescribe.config import ConfigError
from wavescribe.home import CONFIG_DIR, example, packaged
from wavescribe.languages import same_language
from wavescribe.log import event
from wavescribe.outside.source import place_fields
from wavescribe.radio.policies import Policies
from wavescribe.radio.weak import WEAK
from wavescribe.rules import SEVERITIES, STATION_KINDS, Hit, RuleSet

if TYPE_CHECKING:
    from wavescribe.radio.policies import Snapshot

log = logging.getLogger(__name__)

DEFAULT_ALERTS_PATH = CONFIG_DIR / "alerts.toml"
# An alert held at low because the line was heard through hiss says so (rules.cap_weak)
WEAK_REASON = "weak signal: capped at low"
EXAMPLE_ALERTS_PATH = CONFIG_DIR / "alerts.example.toml"
DEFAULT_KEYWORDS_DIR = CONFIG_DIR / "keywords"
# A line said again on the same station (a programme broadcast again, re-segmented by the
# speech model) that raised an alert which stayed low folds into that alert as a mention for this
# long, instead of opening another: on held-out stations, 6 of 38 low alerts were such repeats,
# 4 to 8 hours apart. Words compared: folded, three letters or more; a repeat shares at least
# ``REPEAT_OVERLAP`` of the shorter line's, and that line has ``REPEAT_MIN_WORDS`` or more.
REPEAT_S = 24 * 3600.0
REPEAT_OVERLAP = 0.6
REPEAT_MIN_WORDS = 8
REPEAT_KEEP = 32  # lines remembered per station and rule
DELIVERY_QUEUE_MAX = 50
MUTED = "muted"  # the status of an alert its muted rule kept without announcing it
# A delivery whose actions ran but reached nobody is tried again at a mention this long after,
# then twice as long each time, up to RETRY_MAX_S.
RETRY_S = 300.0
RETRY_MAX_S = 3600.0
# Station alerts are worded by Wavescribe, in the language of its page; delivery translates
# them like a quote, for the notification and the voices.
STATION_TEXT_LANGUAGE = "en"

# translate(text, source_language, targets, callback(translations, model_id))
TranslateFn = Callable[[str, str, list[str], Callable[[dict[str, str], str | None], None]], None]


@dataclass(frozen=True)
class Voice:
    voice: str
    fallback: str  # spoken when no checked translation is available
    intro: str = ""  # spoken before a translation, e.g. "Attention. The radio reports:"
    summary: str = ""  # what a digest read aloud opens with (digest/speech.py)
    earlier: str = ""  # how it names the alerts of its window


@dataclass(frozen=True)
class AlertConfig:
    rules: RuleSet
    actions: dict[str, tuple[str, ...]]  # severity -> actions
    voices: dict[str, Voice]  # language -> voice
    notify_language: str | None = None
    sound: str = sounds.DEFAULT  # what high and critical alerts sound like (sound.CHOICES)
    # The Mac's own sound that "system" plays when Wavescribe posts the notification itself
    notify_sound: str | None = None
    translation_wait_s: float = 10.0
    cooldown_s: float = 900.0  # a quiet period this long ends an incident
    remind_s: float = 3600.0  # "still being mentioned" at most this often; 0: never
    path: Path | None = None

    def languages_for(self, severity: str, source: str, spoken: bool = True) -> list[str]:
        """Languages to translate an alert into before delivering it (``spoken``: with the
        voices' languages)."""
        actions = self.actions.get(severity, ())
        langs = [self.notify_language] if "notify" in actions and self.notify_language else []
        if spoken:
            langs += [a.split(":", 1)[1] for a in actions if a.startswith("speak:")]
        out: list[str] = []
        for lang in langs:
            if not same_language(lang, source) and lang not in out:
                out.append(lang)
        return out

    def sound_for(self, severity: str | None) -> str | None:
        """The sound a notification of an alert of ``severity`` plays (``sound.for_severity``):
        medium and below, none."""
        return sounds.for_severity(self.sound, severity, self.notify_sound or sounds.SYSTEM)


def resolve_alerts_path(explicit: Path | None = None) -> Path | None:
    """An explicit path, else config/alerts.toml, else the example (the home's, else the one
    that comes with Wavescribe), else None."""
    if explicit is not None:
        return explicit
    if DEFAULT_ALERTS_PATH.exists():
        return DEFAULT_ALERTS_PATH
    return example(EXAMPLE_ALERTS_PATH.name)


DELIVERY_KEYS = {
    "notify_language",
    "sound",
    "notify_sound",
    "translation_wait_s",
    "cooldown_minutes",
    "remind_minutes",
}
VOICE_KEYS = {"voice", "fallback", "intro", "summary", "earlier"}


def _check_keys(table: dict[str, Any], allowed: set[str], where: str) -> None:
    """Refuses a key the table doesn't take, naming it: a misspelt setting is otherwise read
    as one left out, and its default runs without a word."""
    unknown = set(table) - allowed
    if unknown:
        raise ConfigError(f"{where}: unknown keys {sorted(unknown)}; it takes {sorted(allowed)}")


def read_alerts(path: Path) -> dict[str, Any]:
    """alerts.toml as written. Its ``[digest]`` keys are checked here, not in ``parse_alerts``:
    by then the page's schedule may stand in its place, and only a serve session with a model
    reads the table (``digest/schedule.py``), so ``alerts check`` would pass a misspelt key."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"{path}: not found") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    digest = raw.get("digest")
    if isinstance(digest, dict):
        from wavescribe.digest.schedule import KEYS

        _check_keys(digest, KEYS, f"{path} [digest]")
    return raw


_SAID_MISSING: set[tuple[str, str, str]] = set()  # missing-pack warnings already logged


def _packs_dirs(path: Path | None, keywords_dir: Path) -> list[Path]:
    """Where keyword packs are looked for, in order: keywords/ beside the alerts file, so a
    config folder kept elsewhere (``--alerts``) brings its own, then config/keywords, then the
    packs that come with Wavescribe, last even when they sit beside the example alerts file. A
    language's pack comes from the first folder that has one (``RuleSet.load``). A folder given
    on purpose is the only one."""
    if keywords_dir != DEFAULT_KEYWORDS_DIR:
        return [keywords_dir]
    looked = [] if path is None else [Path(path).parent / "keywords"]
    looked.append(keywords_dir)
    shipped = packaged(DEFAULT_KEYWORDS_DIR.name)
    out: list[Path] = []
    for d in looked:
        if shipped is not None and d.resolve() == shipped.resolve():
            continue
        if all(d.absolute() != o.absolute() for o in out):
            out.append(d)
    return out if shipped is None else [*out, shipped]


def load_alerts(path: Path, keywords_dir: Path = DEFAULT_KEYWORDS_DIR) -> AlertConfig:
    return parse_alerts(read_alerts(path), path, keywords_dir)


def merge_page(raw: dict[str, Any], page: dict[str, Any]) -> tuple[dict[str, Any], list, tuple]:
    """alerts.toml with the page's changes (``[alerts]`` in config/ui.toml) laid over it: its
    delivery settings, actions and voices per key, the alert sound (``sound``, the file's
    ``[delivery] sound``), its own rules, file rules it switched off, and its digest schedule
    in place of the file's whole (``off = true``: none). Returns (raw, page rules, disabled
    rule ids)."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in raw.items()}
    for key in ("delivery", "actions", "speak"):
        if page.get(key):
            out[key] = {**out.get(key, {}), **page[key]}
    if page.get("sound") is not None:
        out["delivery"] = {**out.get("delivery", {}), "sound": page["sound"]}
    digest = page.get("digest")
    if isinstance(digest, dict):  # digest/schedule.py
        out.pop("digest", None)
        if not digest.get("off"):
            out["digest"] = {k: v for k, v in digest.items() if k != "off"}
    return out, list(page.get("rule", [])), tuple(page.get("disabled_rules", ()))


def parse_alerts(  # noqa: C901 - the alerts file read key by key, each with its own message
    raw: dict[str, Any],
    path: Path | None,
    keywords_dir: Path,
    page_rules: list[dict[str, Any]] | None = None,
    disabled: tuple[str, ...] = (),
) -> AlertConfig:
    where = str(path or "alerts")
    unknown = set(raw) - {"delivery", "speak", "rule", "actions", "digest"}  # digest/schedule.py
    if unknown:
        raise ConfigError(f"{where}: unknown top-level keys {sorted(unknown)}")
    rule = raw.get("rule", [])
    if not isinstance(rule, list) or not all(isinstance(r, dict) for r in rule):
        raise ConfigError(
            f"{where}: rules are written as [[rule]], with double brackets, one block for each"
        )
    for key in ("delivery", "speak", "actions"):
        if not isinstance(raw.get(key, {}), dict):
            raise ConfigError(f"{where}: [{key}] must be a table")
    _check_keys(raw.get("delivery", {}), DELIVERY_KEYS, f"{where} [delivery]")
    looked = _packs_dirs(path, keywords_dir)
    try:
        rules = RuleSet.load(raw, looked, page_rules or [], disabled)
    except (KeyError, ValueError) as e:
        raise ConfigError(f"{where}: {e}") from e
    voices = {}
    for lang, v in raw.get("speak", {}).items():
        if not isinstance(v, dict) or "voice" not in v or "fallback" not in v:
            raise ConfigError(f"{where} [speak.{lang}]: needs 'voice' and 'fallback'")
        _check_keys(v, VOICE_KEYS, f"{where} [speak.{lang}]")
        voices[lang] = Voice(
            v["voice"],
            v["fallback"],
            v.get("intro", ""),
            v.get("summary", ""),
            v.get("earlier", ""),
        )
    actions: dict[str, tuple[str, ...]] = {}
    for severity, names in raw.get("actions", {}).items():
        if severity not in SEVERITIES:
            raise ConfigError(f"{where} [actions]: unknown severity {severity!r}")
        if not isinstance(names, list | tuple) or not all(isinstance(n, str) for n in names):
            raise ConfigError(
                f"{where} [actions]: {severity} must be a list of actions, "
                'e.g. ["notify", "speak:en", "log"]'
            )
        for name in names:
            kind, _, lang = name.partition(":")
            if kind == "speak" and lang not in voices:
                raise ConfigError(f"{where} [actions]: {name!r} needs a [speak.{lang}] voice")
            if kind not in ("notify", "speak", "log") or (kind == "speak") != bool(lang):
                raise ConfigError(f"{where} [actions]: unknown action {name!r}")
        actions[severity] = tuple(names)
    delivery = raw.get("delivery", {})
    system = delivery.get("notify_sound")
    if system is not None and not isinstance(system, str):
        raise ConfigError(
            f"{where} [delivery]: notify_sound must be a sound's name, e.g. "
            '"Glass", or "" for silent notifications'
        )
    sound = delivery.get("sound")
    if sound is None:  # notify_sound alone, as before there was a choice: "" is none
        sound = sounds.DEFAULT if system is None else "none" if system == "" else sounds.SYSTEM
    if sound not in sounds.CHOICES:
        raise ConfigError(
            f"{where} [delivery]: sound is one of {', '.join(sounds.CHOICES)}, not {sound!r}"
        )
    missing: dict[str, list[str]] = {}  # rule id: its topics that no pack has
    for r in rules.rules:
        if r.origin == "page":
            continue
        for topic in r.topics:
            if not any(topic in p.topics for p in rules.packs.values()):
                missing.setdefault(r.id, []).append(topic)
    if missing:  # one line, not one per topic: most often the packs aren't where looked
        topics = list(dict.fromkeys(t for ts in missing.values() for t in ts))
        rules_n = f"{len(missing)} alert rule" + (
            "s, so they match" if len(missing) > 1 else ", so it matches"
        )
        said = (" or ".join(str(d) for d in looked), rules_n, ", ".join(topics))
        if said not in _SAID_MISSING:  # once a run: the page reloads this file on every save
            _SAID_MISSING.add(said)
            log.warning("no keyword pack in %s has the topics of %s nothing: %s", *said)
    return AlertConfig(
        rules=rules,
        actions=actions,
        voices=voices,
        # "" is the page's "the original words" over a language the file names: kept as such
        # in ui.toml, and None to everything that reads it.
        notify_language=delivery.get("notify_language") or None,
        sound=sound,
        notify_sound=system or None,
        translation_wait_s=_amount(delivery, "translation_wait_s", 10, where),
        cooldown_s=_amount(delivery, "cooldown_minutes", 15, where) * 60,
        remind_s=_amount(delivery, "remind_minutes", 60, where) * 60,
        path=path,
    )


def _amount(delivery: dict[str, Any], key: str, default: float, where: str) -> float:
    """A [delivery] setting that is a length of time: a number, zero or more."""
    value = delivery.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 1e6:
        raise ConfigError(f"{where} [delivery]: {key} must be a number, e.g. {default}")
    return float(value)


@dataclass
class Alert:
    rule_id: str
    severity: str
    station_ids: list[str]
    language: str
    quote: str
    terms: list[str]
    first_at: float
    last_at: float
    segment_ids: list[int] = field(default_factory=list)
    id: int | None = None
    mentions: int = 1
    status: str = "pending"
    delivered_severity: str | None = None
    delivered_at: float | None = None
    actions: dict[str, Any] = field(default_factory=dict)  # action -> "ok"/failure; covered_by
    summaries: dict[str, str] = field(default_factory=dict)  # translations of the quote
    summaries_model: str | None = None
    last_text: str = ""  # the latest mention's text (announced when the severity rises)
    covered_severity: str | None = None  # announced by another alert of the same sentence
    short_lived: bool = False  # from radio whose class keeps text for days: not in the log
    # The privacy classes its stations had when they were heard. Kept with the alert: its words
    # are judged by them later, whatever those station ids mean by then (radio/bandplan.py).
    privacy: list[str] = field(default_factory=list)
    # min_mentions: the severity the hits ask for, and whether enough of them confirmed it
    wanted: str = "low"
    heard: int = 0  # mentions that count towards confirmation (not heard as another language)
    confirmed: bool = True
    kind: str = "keyword"  # or "llm", or a station rule's kind ("silence", "traffic")
    # The LLM's reason, when an LLM rule or check was involved; WEAK_REASON after it while a
    # weak signal holds the alert at low
    reason: str | None = None
    # A rule with `verify`: whether the LLM confirmed the match the alert's severity comes
    # from (True), or that match was raised without its answer (False). None: nothing was
    # checked (the rule has no `verify`), or no answer has come yet.
    checked: bool | None = None
    # Where the words that made the first mention match are in ``quote``: a keyword's, or the
    # exact words the LLM relied on. None of them when the quote isn't the line (private radio).
    spans: list[tuple[int, int]] = field(default_factory=list)
    # A rule in words: True when ``spans`` mark the LLM's exact words, False when it gave none
    # that are in the line. None for other rules and for a quote that isn't the line.
    exact_words: bool | None = None
    # Where the LLM that first made or checked a match was answered (``Hit.place``), kept with
    # the alert as it was then. None when no LLM had a part in it.
    place: str | None = None
    ended: bool = False  # a station alert whose cause is over (the station is back)
    languages: list[str] = field(default_factory=list)  # its stations' alert_languages
    # Deliveries (kept in memory only): the highest severity one ran at, whether or not it
    # reached anybody, and when; how many in a row reached nobody; and when it was last
    # announced, for reminders.
    tried_severity: str | None = None
    tried_at: float = 0.0
    unreached: int = 0
    announced_at: float | None = None

    def payload(self, change: str = "update") -> dict[str, Any]:
        """The alert as observers get it; ``change`` says what this event is: one announced
        (``new``, ``escalated``, ``reminder`` or ``ended``), or ``update``."""
        return {
            "change": change,
            "id": self.id,
            "rule": self.rule_id,
            "severity": self.severity,
            "first_at": round(self.first_at, 2),
            "last_at": round(self.last_at, 2),
            "stations": list(self.station_ids),
            "language": self.language,
            "privacy": list(self.privacy),
            "quote": self.quote,
            "terms": list(self.terms),
            "mentions": self.mentions,
            "segment_id": self.segment_ids[0] if self.segment_ids else None,
            "status": self.status,
            "delivered_at": self.delivered_at,
            "delivered_severity": self.delivered_severity,
            "actions": dict(self.actions),
            "summaries": dict(self.summaries),
            "summaries_model": self.summaries_model,
            "kind": self.kind,
            "reason": self.reason,
            "checked": self.checked,
            "spans": [list(s) for s in self.spans],
            "exact_words": self.exact_words,
            **place_fields(self.place),
        }


def _words(text: str) -> frozenset[str]:
    """A line's words for telling a repeat (``REPEAT_S``): folded, three letters or more."""
    from wavescribe.rules.text import fold

    return frozenset(w for w in re.findall(r"\w+", fold(text)) if len(w) >= 3)


# A line whose text came this long after it was said (a followed machine catching up after
# hours away, a backlog across a sleep) is kept on record at low and never announced: what was
# said then isn't news now.
LATE_S = 3600.0
LATE = "late"


def _late(result: Any) -> bool:
    """Whether ``result``'s text came ``LATE_S`` or more after its words were said. Its times
    can be on a followed machine's clock, which ``clock_ahead_s`` puts on ours."""
    done = getattr(result, "asr_done_at", 0.0) or 0.0
    end = getattr(getattr(result, "utterance", None), "t_end", None)
    if not done or end is None:
        return False
    return done - (end - (getattr(result, "clock_ahead_s", 0.0) or 0.0)) >= LATE_S


def _hold_late(result: Any, hits: list[Hit]) -> None:
    """Hold ``hits`` at low when the line came late (``LATE_S``)."""
    if _late(result):
        for hit in hits:
            hit.severity, hit.capped = "low", LATE


# A clock set back by more than this ends an incident, so the next mention is a new alert and is
# announced, instead of folding unseen into one whose last mention reads as later than now.
CLOCK_BACK_S = 60.0


def _same_incident(now: float, last_at: float, cooldown_s: float) -> bool:
    """The last mention was at most ``cooldown_s`` ago, by the wall clock: a lid closed for
    longer ends the incident, as it should. Small corrections of the clock are let through."""
    return -CLOCK_BACK_S <= now - last_at <= cooldown_s


def _said(result: Any, snap: Snapshot) -> str:
    """The words an alert may carry: none from private radio (docs/RADIO.md)."""
    from wavescribe.radio.bandplan import UNQUOTED

    return result.transcript.text if snap.quotable(result.station) else UNQUOTED


def _reason(hit: Hit, station: Any, snap: Snapshot) -> str | None:
    """The LLM's reason sums up what was said, so it goes only where a quote may. A hit on a
    line heard through hiss (radio/weak.py) says why it is low, in Wavescribe's words, after
    it."""
    said = hit.reason if snap.quotable(station) else None
    if hit.capped != WEAK:
        return said
    return f"{said}; {WEAK_REASON}" if said else WEAK_REASON


def _heard_clearly(reason: str | None) -> str | None:
    """An alert's reason once it is raised above low by a line heard clearly: without the note
    that a weak signal held it at low."""
    if reason is None or not reason.endswith(WEAK_REASON):
        return reason
    return reason.removesuffix(WEAK_REASON).removesuffix("; ") or None


def _short_lived(station: Any, snap: Snapshot) -> bool:
    policy = snap.policy_of(station)
    return policy is not None and policy.text_days is not None


def _add_languages(alert: Alert, station: Any) -> None:
    """The languages a station wants its alerts in (``alert_languages``), added to an alert it
    is part of."""
    for lang in getattr(station, "alert_languages", ()):
        if lang not in alert.languages:
            alert.languages.append(lang)


def _rank(severity: str | None) -> int:
    return -1 if severity is None else SEVERITIES.index(severity)


def _checked(alert: Alert, severity: str) -> bool | None:
    """``alert.checked`` for an announcement at ``severity``. It is about the highest severity
    the alert's matches asked for, so an announcement below that says nothing either way: an
    alert the LLM confirmed, then raised higher by a match it didn't check, may still be
    announcing the confirmed one, and a low alert may be on its way out while its check
    comes back."""
    return alert.checked if _rank(severity) >= _rank(alert.wanted) else None


def _unchecked(alert: Alert, severity: str) -> str:
    """What a notification's title says after the severity of an alert whose rule asked for
    the LLM's check and didn't get its answer ("HIGH, not checked")."""
    return ", not checked" if _checked(alert, severity) is False else ""


class Alerter:
    """Pipeline observer: evaluates rules on each transcript and delivers alerts."""

    def __init__(
        self,
        config: AlertConfig,
        *,
        store: Any = None,  # wavescribe.store.Store
        actions: Actions | None = None,
        station_names: dict[str, str] | None = None,
        on_alert: Callable[[dict[str, Any]], None] | None = None,
        clock: Callable[[], float] = time.time,
        muted: Mapping[str, float | None] | None = None,
        policies: Policies | None = None,
    ) -> None:
        self.config = config
        self.store = store
        # What may be quoted and kept of each kind of radio (radio/policies.py): the store's,
        # unless given, read once for each line.
        self.policies = policies or getattr(store, "policies", None) or Policies()
        self.actions = actions if actions is not None else platform_actions()
        self.station_names = station_names or {}
        self.on_alert = on_alert
        self.translate: TranslateFn | None = None
        # Called once an alert went out, with (payload, severity, text, checked translations):
        # webhooks and feed pushes (wavescribe.outputs).
        self.on_delivered: Callable[[dict[str, Any], str, str, dict[str, str]], None] | None = None
        # verify(result, hit, rule): ask the LLM whether a keyword hit is real; it answers by
        # calling on_hits with a confirmed copy, or with one marked as not checked when the
        # check didn't answer (wavescribe.rules.llm).
        self.verify: Callable[[Any, Hit, Any], None] | None = None
        self._clock = clock
        self._lock = threading.Lock()
        self._open: dict[str, Alert] = {}  # rule id -> its alert while inside the cooldown
        # Muted rules (alerts/mute.py): rule id -> when the mute ends, None until switched back
        # on. Replaced whole by ``mute``, so it is read without the lock.
        self._muted: dict[str, float | None] = dict(muted or {})
        # (station, rule) -> the latest lines that raised its alerts: (when, words, alert)
        self._lines: dict[tuple[str, str], collections.deque] = {}
        self._min_mentions = {
            r.id: r.min_mentions for r in [*config.rules.rules, *config.rules.llm_rules]
        }
        self._deliveries: queue.Queue[tuple | None] = queue.Queue(maxsize=DELIVERY_QUEUE_MAX)
        self._watch: Any = None  # alerts/watch.py, once ``watch`` starts it
        self._voices = self.actions.voices()
        for lang, v in config.voices.items():
            if self._voices is not None and v.voice not in self._voices:
                log.warning(
                    "voice %r for %s is not installed; spoken %s alerts will fail "
                    "(System Settings > Accessibility > Spoken Content)",
                    v.voice,
                    lang,
                    lang,
                )
        self._worker = threading.Thread(target=self._deliver_loop, daemon=True, name="alerts")
        self._worker.start()

    def reconfigure(self, config: AlertConfig) -> None:
        """New rules or delivery settings (from the page) from the next utterance on."""
        with self._lock:
            self.config = config
            every = [*config.rules.rules, *config.rules.llm_rules]
            self._min_mentions = {r.id: r.min_mentions for r in every}

    def mute(self, muted: Mapping[str, float | None]) -> None:
        """The rules muted from now on (alerts/mute.py): rule id -> when the mute ends, None
        until switched back on."""
        self._muted = dict(muted)

    def is_muted(self, rule_id: str) -> bool:
        return mute.is_muted(self._muted, rule_id, self._clock())

    def attach(self, translate: TranslateFn | None) -> None:
        """Give the alerter a way to translate (``Pipeline.request_translation``)."""
        self.translate = translate

    def watch(
        self,
        status: Callable[[], dict[str, Any]],
        stations: Callable[[], Any],
        interval_s: float | None = None,
    ) -> Any:  # -> StationWatch
        """Check the station rules every few seconds on ``status()``, the pipeline's status
        snapshot (``Pipeline.status``); ``stations()`` lists the configured stations."""
        from wavescribe.alerts.watch import INTERVAL_S, StationWatch

        self._watch = StationWatch(
            self, status, stations, interval_s=interval_s or INTERVAL_S, clock=self._clock
        )
        self._watch.start()
        return self._watch

    def close(self, timeout: float = 5.0) -> None:
        if self._watch is not None:
            self._watch.close()
        try:
            self._deliveries.put(None, timeout=timeout)
        except queue.Full:
            return
        self._worker.join(timeout)

    # -- detection (ASR thread) ---------------------------------------------------------------

    def on_transcript(self, result: Any) -> None:  # wavescribe.pipeline.Result
        text = result.transcript.text
        # A line heard in another language that Whisper is about to hear again: the rules read
        # it once, when it comes back through on_rechecked (asr/recheck.py). Until then it
        # could raise only a low alert, which is never announced.
        if not text or getattr(result, "rechecking", False):
            return
        rules = self.config.rules
        hits = rules.evaluate(text, result.station.language, result.flags, result.station.id)
        _hold_late(result, hits)
        result.hits = hits
        to_verify = []
        for hit in hits:
            rule = rules.get(hit.rule_id)
            verify = getattr(rule, "verify", False) and self.verify is not None
            if verify and hit.capped is None and _rank(hit.severity) > 0:
                to_verify.append((dataclasses.replace(hit, again=True), rule))
                hit.severity, hit.capped = "low", "unverified"
        snap = self.policies.now()
        self._handle(result, hits, _said(result, snap), snap)
        for confirmed, rule in to_verify:
            try:
                self.verify(result, confirmed, rule)  # type: ignore[misc]
            except Exception:
                log.exception("verification request failed")

    def on_filtered(self, result: Any, reason: str) -> None:
        """An utterance the ASR checks dropped; it is not stored, shown or translated.

        Only a repetition loop is read here: that drop is a judgement, and a loop of a rule's
        own word ("evacuate, evacuate, evacuate, evacuate") is what a decoder invents over
        music as well as what a loudspeaker van says. Its keyword hits are kept as a low
        alert: on record with the words heard, never announced, and never counted towards
        ``min_mentions``. A real warning is repeated in a sentence that isn't a loop.
        """
        if reason != "repetition" or not result.transcript.text:
            return
        station = result.station
        hits = self.config.rules.evaluate(result.transcript.text, station.language, (), station.id)
        for hit in hits:
            hit.severity, hit.capped = "low", reason
        result.hits = hits
        snap = self.policies.now()
        self._handle(result, hits, _said(result, snap), snap)

    def on_hits(self, result: Any, hits: list[Hit]) -> None:
        """Hits found after the fact: LLM rules, or keyword hits the LLM confirmed."""
        _hold_late(result, hits)
        if hits:
            result.hits = [*result.hits, *hits]
            snap = self.policies.now()
            self._handle(result, hits, _said(result, snap), snap)

    def _handle(self, result: Any, hits: list[Hit], text: str, snap: Snapshot) -> None:
        now: list[Alert] = []  # to announce
        later: list[Alert] = []  # got more serious while a delivery is in flight
        remind: list[Alert] = []  # still being mentioned, long after it was announced
        for hit in hits:
            event(
                log,
                "rule_hit",
                station=result.station.id,
                rule=hit.rule_id,
                severity=hit.severity,
                terms=",".join(hit.terms),
                capped=hit.capped,
                text=snap.logged_text(result.station, text),
            )
            alert, wants = self._add(hit, result, snap)
            if wants is not None:
                {"now": now, "later": later, "remind": remind}.get(wants, []).append(alert)
        # A muted rule's alert is kept, never announced, and speaks for no other: an alert it
        # would have covered goes out on its own. One with a delivery in flight is held when
        # that delivery comes to it (_deliver).
        for alert in [a for a in now if self.is_muted(a.rule_id)]:
            now.remove(alert)
            self._hold_muted(alert, alert.severity, "announce")
        later = [a for a in later if not self.is_muted(a.rule_id)]
        remind = [a for a in remind if not self.is_muted(a.rule_id)]
        if not now and not later:
            # One reminder for a sentence, by its most severe alert; with an announcement, none.
            if remind:
                lead = max(remind, key=lambda a: _rank(a.severity))
                self._dispatch(lead, lead.severity, text, kind="reminder")
            return
        # One sentence, one announcement: the most severe alert speaks for the others.
        lead = max(now + later, key=lambda a: _rank(a.severity))
        covered_by = lead.id if lead.id is not None else lead.rule_id  # the lead's id, if stored
        for other in now + later:
            if other is lead:
                continue
            with self._lock:
                if other in later:  # its in-flight delivery must not announce it again
                    other.covered_severity = other.severity
                    continue
                other.status = "covered"
                other.delivered_severity = other.severity
                other.announced_at = self._clock()
                other.actions = {"covered_by": covered_by}
            self._keep("update_delivery", other)
            self._publish(other)
        if lead in now:  # else its in-flight delivery announces it when it finishes
            self._dispatch(lead, lead.severity, text, [o.rule_id for o in now if o is not lead])

    def _add(self, hit: Hit, result: Any, snap: Snapshot) -> tuple[Alert, str | None]:
        """Fold a hit into its rule's open alert or open a new one.

        Returns the alert and whether it wants announcing: "now", "later" (it got more serious
        while a delivery is in flight, which re-announces it when done), "remind" (still being
        mentioned ``remind_s`` after it was announced), or None.
        """
        now = self._clock()
        station = result.station
        deliver = False
        wants = None
        with self._lock:
            alert = self._open.get(hit.rule_id)
            if alert is not None and _same_incident(now, alert.last_at, self.config.cooldown_s):
                if not hit.again:  # a confirmation of an utterance already counted
                    alert.mentions += 1
                alert.last_at = now
                alert.last_text = _said(result, snap)
                # The reason is shown beside the quote, so it stays the first one given. An
                # alert of a rule with `verify` opens before the LLM has answered and gets
                # its reason here, with the confirmation. A weak signal's note goes only on an
                # alert it holds at low.
                if alert.reason is None and not (hit.capped == WEAK and _rank(alert.severity) > 0):
                    alert.reason = _reason(hit, station, snap)
                if alert.place is None:
                    alert.place = hit.place
                if station.id not in alert.station_ids:
                    alert.station_ids.append(station.id)
                if snap.class_of(station) not in alert.privacy:
                    alert.privacy.append(snap.class_of(station))
                # Words from radio kept only for days stay out of the log, whichever station
                # opened the alert.
                alert.short_lived = alert.short_lived or _short_lived(station, snap)
                _add_languages(alert, station)
                alert.terms += [t for t in hit.terms if t not in alert.terms]
                if result.segment_id is not None:
                    alert.segment_ids.append(result.segment_id)
                self._confirm(alert, hit)
                target = alert.wanted if alert.confirmed else "low"
                if _rank(target) > _rank(alert.severity):
                    alert.severity = target
                if _rank(alert.severity) > 0:
                    alert.reason = _heard_clearly(alert.reason)
                # Announce again only when it got more serious than what was announced, or
                # when nobody was reached and it is time to try again.
                if _rank(alert.severity) > _rank(alert.delivered_severity):
                    if alert.status == "pending":
                        wants = "later"
                    elif self._may_try(alert, now):
                        deliver = True
                elif self._reminder_due(alert, now):
                    alert.announced_at = now  # one reminder, whatever else is said meanwhile
                    wants = "remind"
                self._keep("add_mention", alert, result.segment_id, hit)
            elif (
                earlier := self._repeat_of(hit, station.id, _said(result, snap), now)
            ) is not None:
                # Said before on this station and never more than low: the same alert, quietly.
                alert = earlier
                if not hit.again:
                    alert.mentions += 1
                if result.segment_id is not None:
                    alert.segment_ids.append(result.segment_id)
                self._keep("add_mention", alert, result.segment_id, hit)
            else:
                quote = _said(result, snap)
                quoted = quote == result.transcript.text  # the line itself, not a placeholder
                alert = Alert(
                    rule_id=hit.rule_id,
                    severity="low",
                    station_ids=[station.id],
                    language=station.language,
                    quote=quote,
                    terms=list(hit.terms),
                    first_at=now,
                    last_at=now,
                    segment_ids=[result.segment_id] if result.segment_id is not None else [],
                    confirmed=False,
                    kind=hit.kind,
                    reason=_reason(hit, station, snap),
                    short_lived=_short_lived(station, snap),
                    privacy=[snap.class_of(station)],
                    spans=list(hit.spans) if quoted else [],
                    exact_words=hit.exact_words if quoted else None,
                    place=hit.place,
                )
                _add_languages(alert, station)
                self._confirm(alert, hit)
                alert.severity = alert.wanted if alert.confirmed else "low"
                self._open[hit.rule_id] = alert
                self._keep("add_mention", alert, result.segment_id, hit)
                deliver = True
            if deliver:
                alert.status = "pending"
                wants = "now"
            if not hit.again:
                lines = self._lines.setdefault(
                    (station.id, hit.rule_id), collections.deque(maxlen=REPEAT_KEEP)
                )
                lines.append((now, _words(_said(result, snap)), alert))
        self._publish(alert)
        return alert, wants

    def _repeat_of(self, hit: Hit, station_id: str, text: str, now: float) -> Alert | None:
        """The alert of ``hit``'s rule that this station's line repeats, said within
        ``REPEAT_S`` and never raised above low; None when it isn't a repeat (caller holds the
        lock)."""
        lines = self._lines.get((station_id, hit.rule_id))
        words = _words(text)
        if not lines or not words:
            return None
        for at, before, alert in reversed(lines):
            if now - at > REPEAT_S:
                break
            shorter = min(len(words), len(before))
            if (
                shorter >= REPEAT_MIN_WORDS
                and len(words & before) >= REPEAT_OVERLAP * shorter
                and _rank(alert.severity) == 0
            ):
                return alert
        return None

    def _may_try(self, alert: Alert, now: float) -> bool:
        """Whether a mention may announce an alert nobody was told about at its severity (caller
        holds the lock). At once when no delivery ran at that severity (it couldn't run, or the
        severity rose); after a delivery that reached nobody, only ``RETRY_S`` later, then twice
        as long each time: a notification that times out must not make every mention a new
        announcement."""
        if _rank(alert.severity) > _rank(alert.tried_severity):
            return True
        wait = min(RETRY_MAX_S, RETRY_S * 2 ** max(0, alert.unreached - 1))
        return now - alert.tried_at >= wait

    def _reminder_due(self, alert: Alert, now: float) -> bool:
        """An announced alert (above low) still being mentioned ``remind_s`` after it was last
        announced (caller holds the lock)."""
        return (
            self.config.remind_s > 0
            and alert.status != "pending"
            and alert.announced_at is not None
            and _rank(alert.delivered_severity) > 0
            and now - alert.announced_at >= self.config.remind_s
        )

    # -- station alerts (alerts/watch.py) -----------------------------------------------------

    def on_station(self, rule: Any, station: Any, text: str) -> Alert:
        """A station rule fired (``rules.StationRule``): one alert through the usual path, with
        ``text`` worded by Wavescribe and no words heard. While the rule's alert is open and
        within the cooldown, another station firing it folds in unannounced: when the network
        goes down every stream goes quiet at once, and that is one alert."""
        snap = self.policies.now()
        now = self._clock()
        hit = Hit(rule.id, rule.severity, [], [], [], kind=rule.kind)
        with self._lock:
            alert = self._open.get(rule.id)
            fold = (
                alert is not None
                and alert.kind == rule.kind
                and not alert.ended
                and _same_incident(now, alert.last_at, self.config.cooldown_s)
            )
            if fold:
                assert alert is not None
                alert.mentions += 1
                alert.last_at = now
                alert.last_text = text
                if station.id not in alert.station_ids:
                    alert.station_ids.append(station.id)
                if snap.class_of(station) not in alert.privacy:
                    alert.privacy.append(snap.class_of(station))
                _add_languages(alert, station)
            else:
                alert = Alert(
                    rule_id=rule.id,
                    severity=rule.severity,
                    station_ids=[station.id],
                    language=STATION_TEXT_LANGUAGE,
                    quote=text,
                    terms=[],
                    first_at=now,
                    last_at=now,
                    kind=rule.kind,
                    privacy=[snap.class_of(station)],
                    wanted=rule.severity,
                    heard=1,
                )
                _add_languages(alert, station)
                self._open[rule.id] = alert
                alert.status = "pending"
            self._keep("add_mention", alert, None, hit)
        event(
            log,
            "station_alert",
            rule=rule.id,
            kind=rule.kind,
            station=station.id,
            folded=fold,
            text=text,
        )
        self._publish(alert)
        if not fold:
            self._dispatch(alert, alert.severity, text)
        return alert

    def station_back(self, alert: Alert, text: str | None) -> None:
        """A station alert's cause is over. With ``text`` ("audio is back on …") it is said
        once, through the notification, log and webhooks but never spoken: nobody needs to stop
        what they are doing for it. Without, it ends quietly (the station was stopped). Either
        way the alert closes, so the next time is a new alert."""
        hit = Hit(alert.rule_id, alert.severity, [], [], [], kind=alert.kind)
        with self._lock:
            if alert.ended:
                return
            alert.ended = True
            if self._open.get(alert.rule_id) is alert:
                del self._open[alert.rule_id]
            if text is None:
                return
            alert.last_at = self._clock()
            alert.reason = text
            alert.status = "pending"
            self._keep("add_mention", alert, None, hit)
        event(log, "station_back", rule=alert.rule_id, alert=alert.id, text=text)
        self._publish(alert)
        self._dispatch(alert, alert.severity, text, kind="back")

    def _keep(self, write: str, alert: Alert, *args: Any) -> None:
        """Call the store's ``write(alert, *args)``, best effort. A full disk or a locked
        database costs the record, never the announcement. An alert the store hasn't taken yet
        (its first write failed) is added first, so it is on record once the store recovers."""
        if self.store is None:
            return
        from wavescribe.store import DiskFull  # (the store imports this module's types)

        try:
            if alert.id is None:
                self.store.add_alert(alert)
            getattr(self.store, write)(alert, *args)
        except DiskFull:
            pass  # the store says that once (Store.cant_keep); the alert goes out all the same
        except Exception:
            log.exception("alert %s (%s): the store's %s failed", alert.id, alert.rule_id, write)

    def _confirm(self, alert: Alert, hit: Hit) -> None:
        """Count a hit towards its rule's min_mentions (caller holds the lock)."""
        if hit.checked is not None:
            # ``checked`` is about the match the alert's severity comes from: a hit that asks
            # for more brings its own, and at the same severity one the LLM confirmed counts.
            rank, top = _rank(hit.severity), _rank(alert.wanted)
            if alert.checked is None or rank > top or (hit.checked and rank == top):
                alert.checked = hit.checked
        if _rank(hit.severity) > _rank(alert.wanted):
            alert.wanted = hit.severity
        if hit.capped is not None:  # another language, a loop, unverified: never confirms
            return
        alert.heard += 1
        if alert.heard >= self._min_mentions.get(alert.rule_id, 1) or hit.places:
            alert.confirmed = True

    # -- delivery ---------------------------------------------------------------------------

    def _dispatch(
        self,
        alert: Alert,
        severity: str,
        text: str,
        covers: list[str] | None = None,
        kind: str = "announce",
    ) -> None:
        """Ask for translations of ``text``, then queue delivery when they arrive or the wait
        runs out. ``kind``: ``announce``; ``back``, a station alert saying it is over; or
        ``reminder``, still being mentioned (it says what was translated already, at once)."""
        if self.is_muted(alert.rule_id):  # nothing to translate for: nothing goes out
            self._hold_muted(alert, severity, kind)
            return
        back = kind == "back"
        langs = (
            []
            if kind == "reminder"
            else self.config.languages_for(severity, alert.language, spoken=not back)
        )
        fired = threading.Event()
        lock = threading.Lock()

        def finish(translations: dict[str, str], model: str | None) -> None:
            with lock:
                late = fired.is_set()
                fired.set()
            if late:
                if translations and text == alert.quote:  # too late to announce; still shown
                    self._keep_summaries(alert, translations, model)
                return
            timer.cancel()
            try:
                item = (alert, severity, text, covers or [], translations, model, kind)
                self._deliveries.put_nowait(item)
            except queue.Full:
                event(log, "alert_dropped", level=logging.WARNING, alert=alert.id)
                if kind == "announce":
                    self._undelivered(alert)

        timer = threading.Timer(self.config.translation_wait_s, finish, args=({}, None))
        timer.daemon = True
        if not langs or self.translate is None:
            finish({}, None)
        else:
            timer.start()
            try:
                self.translate(text, alert.language, langs, finish)
            except Exception:
                log.exception("alert translation request failed")
                finish({}, None)
        if kind == "announce":  # queued behind the delivery's own translations
            self._translate_quote(alert, severity, skip=langs if text == alert.quote else [])

    def _translate_quote(self, alert: Alert, severity: str, skip: list[str]) -> None:
        """The quote in its stations' ``alert_languages``, once the alert is above low: for the
        page, CAP and webhooks, whoever is notified. Asked for after the delivery's own
        translations (``skip``), and never waited for."""
        from wavescribe.radio.bandplan import UNQUOTED

        if _rank(severity) < 1 or self.translate is None or alert.quote == UNQUOTED:
            return
        langs = [
            lang
            for lang in alert.languages
            if lang not in skip
            and lang not in alert.summaries
            and not same_language(lang, alert.language)
        ]
        if not langs:
            return

        def keep(translations: dict[str, str], model: str | None) -> None:
            if translations:
                self._keep_summaries(alert, translations, model)

        try:
            self.translate(alert.quote, alert.language, langs, keep)
        except Exception:
            log.exception("alert translation request failed")

    def _keep_summaries(
        self, alert: Alert, translations: dict[str, str], model: str | None, keep: bool = True
    ) -> dict[str, str]:
        """The translations that are really in their target language; kept as the alert's
        summaries when they translate its quote."""
        checked = {}
        for lang, text in translations.items():
            other = wrong_language(text, lang) if text.strip() else "empty"
            if other:
                event(
                    log,
                    "alert_translation_rejected",
                    level=logging.WARNING,
                    alert=alert.id,
                    lang=lang,
                    heard_as=other,
                    text="(not logged)" if alert.short_lived else text[:120],
                )
                continue
            checked[lang] = text.strip()
        if checked and keep:
            alert.summaries.update(checked)
            alert.summaries_model = model
            self._keep("add_alert_summaries", alert, checked, model or "unknown")
            self._publish(alert)
        return checked

    def _deliver_loop(self) -> None:
        while True:
            item = self._deliveries.get()
            if item is None:
                self._deliveries.task_done()
                return
            try:
                self._deliver(*item)
            except Exception:
                log.exception("alert delivery failed")
                self._undelivered(item[0])
            finally:
                self._deliveries.task_done()

    def _undelivered(self, alert: Alert) -> None:
        """A delivery that could not run. Nothing else would ever move the alert out of
        "pending", and a pending alert holds its rule's later mentions back; marked failed,
        the next mention announces it."""
        with self._lock:
            if alert.status != "pending":
                return
            alert.status = "failed"
        self._keep("update_delivery", alert)
        self._publish(alert)

    def drain(self) -> None:
        """Wait until every queued delivery is done (replays and tests)."""
        self._deliveries.join()

    def _deliver(  # noqa: C901 - every kind of delivery (announce, reminder, back, muted) in one order
        self,
        alert: Alert,
        severity: str,
        text: str,
        covers: list[str],
        translations: dict[str, str],
        model: str | None,
        what: str = "announce",
    ) -> None:
        if self.is_muted(alert.rule_id):  # muted while its translations were awaited
            self._hold_muted(alert, severity, what)
            return
        if what == "reminder":
            self._remind(alert, severity)
            return
        back = what == "back"
        with self._lock:
            if back:
                change = "ended"
            elif _rank(severity) > _rank(alert.tried_severity):
                change = "new" if alert.tried_severity is None else "escalated"
            else:
                change = "update"  # tried again: the last delivery reached nobody
        checked = self._keep_summaries(alert, translations, model, keep=text == alert.quote)
        names = [self.station_names.get(s, s) for s in alert.station_ids]
        # who showed the notification: the app, Wavescribe, or nobody (turned off for the app)
        shown: list[str | None] = []

        def act(action: str) -> str:
            kind, _, lang = action.partition(":")
            try:
                if kind == "notify":
                    lang_ = self.config.notify_language
                    body = checked.get(lang_, "") if lang_ else ""
                    rules = alert.rule_id + (f" + {', '.join(covers)}" if covers else "")
                    label = "BACK" if back else severity.upper() + _unchecked(alert, severity)
                    title = f"{label} · {rules} · {', '.join(names)}"
                    # The sound marks an alert: news that it is over comes without one.
                    sound = None if back else self.config.sound_for(severity)
                    notice = Notice("alert", alert.id, severity, alert.rule_id)
                    shown.append(
                        self.actions.notify(title, body or text, sound=sound, notice=notice)
                    )
                    if shown[-1] == NOBODY:  # turned off: it reached nobody
                        return f"not shown: {TURNED_OFF}"
                elif kind == "speak":
                    self._speak(lang, alert, text, checked)
                elif kind == "log":
                    # The log is kept longer than such radio's text: its words stay out.
                    words = "(not logged: kept only for days)" if alert.short_lived else text
                    event(
                        log,
                        "alert",
                        alert=alert.id,
                        rule=alert.rule_id,
                        severity=severity,
                        checked=_checked(alert, severity),
                        covers=",".join(covers),
                        stations=",".join(alert.station_ids),
                        text=words[:200],
                    )
                return "ok"
            except Exception as e:  # noqa: BLE001 - a failed action (ActionError, OSError, a timeout) is logged, and the others still run
                event(
                    log,
                    "alert_action_failed",
                    level=logging.ERROR,
                    alert=alert.id,
                    action=action,
                    error=str(e)[:200],
                )
                return f"failed: {e}"[:200]

        todo = [
            a for a in self.config.actions.get(severity, ()) if not (back and a.startswith("speak"))
        ]
        done: dict[str, str] = {}
        # A notification may wait for the program that shows them to answer (notify.ACK_S):
        # it goes on beside the other actions, so a voice never waits behind it.
        beside = None
        if "notify" in todo:
            beside = threading.Thread(
                target=lambda: done.__setitem__("notify", act("notify")),
                name="alert-notify",
                daemon=True,
            )
            beside.start()
        for action in todo:
            if action != "notify":
                done[action] = act(action)
        if beside is not None:
            beside.join()
        outcomes = {a: done[a] for a in todo}  # in the order the actions are set
        shown_by = shown[0] if shown else None
        # A notification the person turned off (shown_by "nobody") is their choice, not a
        # failure: the delivery is judged by the other actions, as if it weren't asked for.
        judged = {a: o for a, o in outcomes.items() if not (a == "notify" and shown_by == NOBODY)}
        ok = [a for a, o in judged.items() if o == "ok"]
        reaching = [a for a in ok if a != "log"]  # log alone reaches nobody
        with self._lock:
            alert.actions.update(outcomes)
            if shown_by:
                alert.actions["shown_by"] = shown_by  # kept with the delivery: app, server, nobody
            elif "notify" in outcomes:
                alert.actions.pop("shown_by", None)  # an earlier delivery's
            if not judged or set(judged) == {"log"}:
                alert.status = "logged"
            elif len(ok) == len(judged):
                alert.status = "delivered"
            elif reaching:
                alert.status = "partial"
            else:
                alert.status = "failed"
            now = self._clock()
            if reaching:
                alert.delivered_at = now
                alert.delivered_severity = severity
            elif alert.status == "logged":
                alert.delivered_severity = severity
            if not back:
                if _rank(severity) > _rank(alert.tried_severity):
                    alert.tried_severity = severity
                alert.tried_at = now
                told = bool(reaching) or alert.status == "logged"
                alert.unreached = 0 if told else alert.unreached + 1
                if told:
                    alert.announced_at = now
        self._keep("update_delivery", alert)
        event(
            log,
            "alert_delivered",
            alert=alert.id,
            rule=alert.rule_id,
            severity=severity,
            status=alert.status,
            change=change,
            translated=",".join(checked),
            shown_by=shown_by,
        )
        self._publish(alert, change)
        # Webhooks get each announcement once: not a try again of one that reached nobody here.
        if self.on_delivered is not None and change != "update":
            try:
                self.on_delivered(alert.payload(change), severity, text, checked)
            except Exception:
                log.exception("alert outputs failed")
        with self._lock:  # it got more serious while this delivery was in flight
            reached = max(_rank(severity), _rank(alert.covered_severity))
            # Pending again already: the mention that made it more serious came after this
            # delivery's outcome was recorded above, and was sent to be announced itself.
            again = not back and _rank(alert.severity) > reached and alert.status != "pending"
            if again:
                alert.status = "pending"
        if again:
            self._dispatch(alert, alert.severity, alert.last_text or alert.quote)

    def _hold_muted(self, alert: Alert, severity: str, kind: str) -> None:
        """A muted rule's alert: kept and shown as ``muted``, sent nowhere. Nothing counts as
        tried or announced, so a mention after the mute ends announces it at once."""
        with self._lock:
            if alert.status == "pending":
                alert.status = MUTED
        self._keep("update_delivery", alert)
        event(log, "alert_muted", alert=alert.id, rule=alert.rule_id, severity=severity, kind=kind)
        self._publish(alert)

    def _remind(self, alert: Alert, severity: str) -> None:
        """Still being mentioned, long after it was announced: one notification, a log line
        and the webhooks, saying how often and since when, with what was translated already.
        Never spoken, and the alert's delivery state stays as its announcement left it."""
        names = [self.station_names.get(s, s) for s in alert.station_ids]
        lang = self.config.notify_language
        said = (alert.summaries.get(lang) if lang else None) or alert.quote
        since = time.strftime("%H:%M", time.localtime(alert.first_at))
        body = f"Mentioned {alert.mentions} times since {since}: {said}"
        failed = []
        for action in self.config.actions.get(severity, ()):
            try:
                if action == "notify":
                    label = f"STILL {severity.upper()}{_unchecked(alert, severity)}"
                    title = f"{label} · {alert.rule_id} · {', '.join(names)}"
                    notice = Notice("alert", alert.id, severity, alert.rule_id)
                    self.actions.notify(
                        title, body, sound=self.config.sound_for(severity), notice=notice
                    )
                elif action == "log":
                    words = "(not logged: kept only for days)" if alert.short_lived else said
                    event(
                        log,
                        "alert",
                        alert=alert.id,
                        rule=alert.rule_id,
                        severity=severity,
                        checked=_checked(alert, severity),
                        change="reminder",
                        mentions=alert.mentions,
                        stations=",".join(alert.station_ids),
                        text=words[:200],
                    )
            except Exception as e:  # noqa: BLE001 - as for an announcement: a failed action is logged
                failed.append(action)
                event(
                    log,
                    "alert_action_failed",
                    level=logging.ERROR,
                    alert=alert.id,
                    action=action,
                    error=str(e)[:200],
                )
        event(
            log,
            "alert_reminded",
            alert=alert.id,
            rule=alert.rule_id,
            severity=severity,
            mentions=alert.mentions,
            failed=",".join(failed),
        )
        self._publish(alert, "reminder")
        if self.on_delivered is not None:
            try:
                self.on_delivered(
                    alert.payload("reminder"), severity, alert.quote, dict(alert.summaries)
                )
            except Exception:
                log.exception("alert outputs failed")

    def _speak(self, lang: str, alert: Alert, text: str, checked: dict[str, str]) -> None:
        voice = self.config.voices[lang]
        if self._voices is not None and voice.voice not in self._voices:
            raise ActionError(f"voice {voice.voice!r} is not installed")
        # The intro ("the radio reports:") is for words heard, in the voice's language or
        # translated into it: without it, they would sound like the radio itself.
        if same_language(lang, alert.language):
            said = text if alert.kind in STATION_KINDS else f"{voice.intro} {text}".strip()
        elif lang in checked and alert.kind in STATION_KINDS:
            said = checked[lang]
        elif lang in checked:
            said = f"{voice.intro} {checked[lang]}".strip()
        else:
            said = voice.fallback
        self.actions.speak(voice.voice, said)

    def _publish(self, alert: Alert, change: str = "update") -> None:
        if self.on_alert is not None:
            try:
                self.on_alert(alert.payload(change))
            except Exception:
                log.exception("alert observer failed")
