# SPDX-License-Identifier: Apache-2.0
"""Band plans (``bands.toml``): what a frequency is, how its voice is demodulated, and what
Wavescribe may do with what it hears there (its privacy class; docs/RADIO.md)."""

from __future__ import annotations

import logging
import os
import subprocess
import tomllib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wavescribe.config import Station

log = logging.getLogger(__name__)

BANDS_PATH = Path(__file__).with_name("bands.toml")
PRIVACY = ("broadcast", "amateur", "utility", "private", "digital")
REGIONS = ("cept", "1", "2", "3", "jp")
MODES = ("wfm", "nfm", "am")
# No region chosen: bands, rasters and modes come from this machine's locale, but a frequency
# takes the strictest class any region gives it (unlisted counts as private), unless the locale's
# region lists it as broadcast. A locale says how a Mac is set up, not where it is: a Mac in
# Europe set to US English would otherwise call PMR446 walkie-talkies amateur radio.
AUTO = "auto"


@dataclass(frozen=True)
class Policy:
    """What happens to what is heard on a channel of one privacy class."""

    needs_ack: bool  # listening asks first, once per kind (radio/confirmations.py)
    # How long text is kept: None, "keep" (the store's own retention); 0, "never" (days_out).
    text_days: float | None
    audio: bool  # speech audio may be archived
    export: bool  # the text leaves the machine (feed, webhooks, remote followers)
    # Its words may go to a model online (a job the person runs on an online service, or a
    # model program on another computer that isn't theirs: outside/). Off for every kind but
    # broadcast until the person turns it on and confirms that kind's ``send_out``.
    online: bool = False


# The defaults: conservative, because laws on radio that isn't broadcast differ by country. The
# user can change every one but `needs_ack` ([radio.policy.<class>] in the stations file, or the
# page's What's kept); keeping more than the default, or letting a kind other than broadcast
# leave this machine, waits for the person's confirmation (radio/confirmations.py), and what is
# in effect is clamped to it. The person is responsible for what the law where they are allows
# (docs/RADIO.md). Digital radio asks nothing to tune: no decoder exists, it gives noise.
DEFAULT_POLICIES = {
    "broadcast": Policy(False, None, True, True, True),
    "amateur": Policy(False, 7, False, False),
    "utility": Policy(True, 3, False, False),
    "private": Policy(True, 0, False, False),
    # Digital radio gives no words (no decoder): its days are how long the frequency and time of
    # each find are kept, by default as long as broadcast stations' words.
    "digital": Policy(False, None, False, False),
}
# In effect: the defaults with the user's changes over them. Replaced whole (``put_in_effect``),
# never changed in place, so it is read as ``bandplan.POLICIES``, or imported where it is used,
# never kept from import time.
POLICIES = dict(DEFAULT_POLICIES)
# From the least strict to the most. A change of region alone never moves a station down this
# list: it keeps the stricter class until the user confirms the new one (docs/RADIO.md).
STRICTNESS = ("broadcast", "amateur", "utility", "private", "digital")


# Open radio: every kind but private and digital. What was caught of it without being kept as a
# station is read in one feed (Read's "Caught on the air"), and private radio's too once its
# words are kept (``caught_classes``); digital radio has no words to catch.
OPEN_CLASSES = ("broadcast", "amateur", "utility")


def where_days(cls: str) -> float | None:
    """How long the frequency and time of each find of ``cls`` are kept (its marks, its
    history, its finds), in days (0: not written; None: as long as the store keeps text): its
    ``text_days``. For digital radio, which gives no words, that is all its days mean."""
    return POLICIES.get(cls, POLICIES["private"]).text_days


def words_days(cls: str) -> float | None:
    """How long words heard on ``cls`` are kept (0: not at all; None: as long as the store keeps
    text): its ``text_days``; digital radio none, a fact (no decoder gives it words)."""
    return 0 if cls == "digital" else POLICIES.get(cls, POLICIES["private"]).text_days


def caught_classes() -> tuple[str, ...]:
    """The kinds whose catches Read's *Caught on the air* shows now: open radio, and private
    radio while its words are kept (the person kept more of it: ``keep_more``)."""
    keeps = POLICIES.get("private", DEFAULT_POLICIES["private"]).text_days != 0
    return (*OPEN_CLASSES, "private") if keeps else OPEN_CLASSES


def stricter(a: str, b: str) -> bool:
    """Whether class ``a`` is stricter than class ``b``."""
    return STRICTNESS.index(a) > STRICTNESS.index(b)


POLICY_KEYS = ("text_days", "audio", "export", "online")
# A kind's ``text_days`` as people and programs write it, beside a number of days more than 0:
# "keep", as long as the general retention keeps text; "never", none kept (shown live only).
# Inside, a policy holds None and 0 (``Policy.text_days``).
KEEP, NEVER = "keep", "never"
ZERO_DAYS = (
    'Days kept must be more than 0, so nothing was changed. To keep none of it, say "never".'
)
# Read from an earlier version's files and left out, said once in the log: whether alerts carry
# the words follows from whether the kind's text is kept (``quotable``), and whether they leave
# with them from whether it may leave (``Exports.quotes``).
RETIRED_KEYS = ("quote_in_alerts",)


def check_policies(
    raw: object, where: str, *, zero_is_never: bool = False
) -> dict[str, dict[str, object]]:
    """``{class: {text_days, audio, export}}`` as the user wrote it, checked. ``text_days`` is a
    number of days more than 0, "keep" (as long as the general retention) or "never" (none
    kept). ``zero_is_never``: a file an earlier version wrote, or a person, where 0 was how
    "never" was written; it still means that there (``old_never``). Given anywhere else, 0 is
    refused: a number of days is never taken to mean something else."""
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: policy must be a table per class")
    out: dict[str, dict[str, object]] = {}
    for cls, changes in raw.items():
        if cls not in DEFAULT_POLICIES or cls == "broadcast":
            raise ValueError(
                f"{where}: {cls!r} isn't one of amateur, utility, private, digital "
                "(broadcast radio is kept like any station)"
            )
        if not isinstance(changes, dict):
            raise ValueError(f"{where}.{cls}: expected a table")
        retired = set(changes) & set(RETIRED_KEYS)
        if retired:
            _say_retired(where, retired)
            changes = {k: v for k, v in changes.items() if k not in retired}
        bad = set(changes) - set(POLICY_KEYS)
        if bad:
            raise ValueError(
                f"{where}.{cls}: unknown keys {sorted(bad)} (known: {', '.join(POLICY_KEYS)})"
            )
        for k, v in changes.items():
            if k == "text_days":
                if _zero(v) and not zero_is_never:
                    raise ValueError(ZERO_DAYS)
                ok = v in (KEEP, NEVER) or (_number(v) and v >= 0)  # type: ignore[operator]
                if not ok:
                    raise ValueError(
                        f'{where}.{cls}.text_days: a number of days more than 0, "keep" or "never"'
                    )
            elif not isinstance(v, bool):
                raise ValueError(f"{where}.{cls}.{k}: true or false")
        out[cls] = dict(changes)
    return out


def _number(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _zero(v: object) -> bool:
    return _number(v) and v == 0


def old_never(policies: Mapping[str, object] | None) -> list[str]:
    """The kinds whose ``text_days`` is written 0, as an earlier version wrote "never", in
    ``policies`` (``[radio.policy]`` as a dict)."""
    return [
        cls
        for cls, changes in (policies or {}).items()
        if isinstance(changes, Mapping) and _zero(changes.get("text_days"))
    ]


def spell_never(d: dict[str, object]) -> bool:
    """In ``d`` (config/ui.toml as a dict), each kind's ``text_days`` written 0 by an earlier
    version, written "never", which is what it meant. Whether anything changed."""
    policy = (d.get("radio") or {}).get("policy") or {}  # type: ignore[union-attr]
    kinds = old_never(policy)
    for cls in kinds:
        policy[cls]["text_days"] = NEVER
    return bool(kinds)


def days_out(days: float | None) -> float | str:
    """A kind's ``text_days`` as people and programs see and write it: a number of days,
    "keep" or "never" (inside, None and 0)."""
    if days is None:
        return KEEP
    return NEVER if days == 0 else days


def policy_view(policy: Policy) -> dict[str, object]:
    """A policy as the page and the API show it, ``text_days`` spelled (``days_out``)."""
    return {**vars(policy), "text_days": days_out(policy.text_days)}


def apply_policies(*layers: dict[str, dict[str, object]] | None) -> None:
    """Put the user's changes into effect as they are, not clamped to what was confirmed
    (``confirmations.put_in_effect`` clamps them in the same step), as a new table."""
    put_in_effect(chosen_policies(*layers))


def chosen_policies(*layers: dict[str, dict[str, object]] | None) -> dict[str, Policy]:
    """The defaults with the user's changes over them, each layer over the one before (the
    stations file, then the page)."""
    merged = {cls: vars(p).copy() for cls, p in DEFAULT_POLICIES.items()}
    for layer in layers:
        for cls, changes in (layer or {}).items():
            for k, v in changes.items():
                if k in RETIRED_KEYS:  # an earlier version's, no longer used
                    continue
                merged[cls][k] = days_in(v) if k == "text_days" else v
    return {cls: Policy(**d) for cls, d in merged.items()}  # type: ignore[arg-type]


def put_in_effect(table: Mapping[str, Policy]) -> None:
    """``table`` in effect as ``POLICIES``, replacing the one before whole. What reads the
    policies on another thread (the store's prunes) holds the table it took: the one before the
    change or the one after, never one half emptied or half filled."""
    global POLICIES
    POLICIES = dict(table)


def days_in(v: object) -> object:
    """A checked ``text_days`` as a policy holds it: "keep" None, "never" (or an earlier
    version's 0) 0, else its days."""
    return None if v == KEEP else 0 if v == NEVER else v


def policy_of(station: object) -> Policy | None:
    """The policy for a station (anything with a ``privacy``); None for broadcast or unknown,
    which have no restrictions beyond the store's own retention."""
    privacy = getattr(station, "privacy", "broadcast")
    return None if privacy == "broadcast" else POLICIES.get(privacy, POLICIES["private"])


def class_of(station: object) -> str:
    """A station's privacy class, as it is kept with what was heard on it; a class this version
    doesn't know counts as private, as it does for the policy."""
    privacy = getattr(station, "privacy", "broadcast")
    return privacy if privacy in POLICIES else "private"


def exportable(station: object) -> bool:
    p = policy_of(station)
    return p is None or p.export


def quotable(station: object) -> bool:
    """Whether an alert heard on ``station`` carries the words heard, here too: where its
    kind's text is kept at all. An alert is kept, and its words with it, so private radio's
    alerts (nothing kept by default) say only that a rule matched, until the person keeps its
    text, which asks first (radio/confirmations.py)."""
    p = policy_of(station)
    return p is None or words_days(class_of(station)) != 0


_RETIRED_SAID: set[str] = set()


def _say_retired(where: str, keys: set[str]) -> None:
    if where in _RETIRED_SAID:
        return
    _RETIRED_SAID.add(where)
    log.info(
        "%s: %s is no longer used and is left out (alerts carry the words where the kind "
        "may leave this machine)",
        where,
        ", ".join(sorted(keys)),
    )


def loggable(station: object) -> bool:
    """Whether its words may go into the log file: broadcast only, since the log outlives the
    retention of every other class."""
    return policy_of(station) is None


UNQUOTED = "(words not quoted for this kind of radio)"


def logged_text(station: object, text: str, limit: int = 120) -> str:
    return text[:limit] if loggable(station) else UNQUOTED


def logged_where(privacy: str, **fields: Any) -> dict[str, Any]:
    """Fields for the log that say where something is heard (a frequency): none for a class
    that keeps no text, private radio by default, since the log outlives what the class keeps
    and a frequency of it is no less telling than its words."""
    return fields if POLICIES.get(privacy, POLICIES["private"]).text_days != 0 else {}


def logged_centre(hz: float, region: str) -> dict[str, Any]:
    """``logged_where`` for a receiver's centre (``center_mhz``): a receiver sitting in a band
    says where as much as what it hears there does."""
    return logged_where(privacy_of(hz, region), center_mhz=hz / 1e6)


def logged_range(
    lo_hz: float, hi_hz: float, region: str, names: tuple[str, str] = ("lo_mhz", "hi_mhz")
) -> dict[str, Any]:
    """``logged_where`` for a range swept or looked at, by the strictest kind of radio in it
    (``strictest_over``): its edges say where it reaches."""
    kind = strictest_over(lo_hz, hi_hz, region)[0]
    return logged_where(kind, **{names[0]: lo_hz / 1e6, names[1]: hi_hz / 1e6})


def may_tell_where(
    kinds: Collection[str] | None, center_hz: float | None, region: str, *heard: str | None
) -> bool:
    """Whether a caller given the kinds of radio ``kinds`` (None: every kind) may be told where
    a receiver sits: only when the kind at its centre (``privacy_of``: spectrum no plan lists
    counts as private) and each kind it hears (None: nothing) are all among them. Its centre
    says where as much as what it hears does, which sits a fixed offset from it, so one kind
    not given is enough to leave the place out. Each kind is judged by ``kind_given``: one this
    version doesn't know counts as private."""
    if kinds is None:
        return True
    if center_hz is not None and not kind_given(kinds, privacy_of(center_hz, region)):
        return False
    return all(kind_given(kinds, h) for h in heard if h is not None)


NOT_GIVEN = "not_given"  # the code of a refusal of a thing of a kind not given (``kind_given``)


def kind_given(kinds: Collection[str] | None, kind: str | None) -> bool:
    """Whether a caller given the kinds of radio ``kinds`` (None: every kind) may have a thing
    of kind ``kind``: a station it sees and runs only so, as a find or a mark of that kind. A
    kind this version doesn't know, or none, counts as private, as for the policy
    (``class_of``)."""
    if kinds is None:
        return True
    return (kind if kind in STRICTNESS else "private") in kinds


def may_tell_range(kinds: Collection[str] | None, lo_hz: float, hi_hz: float, region: str) -> bool:
    """Whether a caller given the kinds of radio ``kinds`` (None: every kind) may be told a range
    swept or looked at, ``lo_hz`` to ``hi_hz``: by ``may_tell_where``, the range hearing every
    kind of a signal anywhere in it (``kinds_over``, as the log judges a range), since its
    edges say where it reaches."""
    if kinds is None:
        return True
    lo, hi = min(lo_hz, hi_hz), max(lo_hz, hi_hz)
    return may_tell_where(kinds, None, region, *(k for k, _ in kinds_over(lo, hi, region)))


def redact_alert(alert: dict) -> dict:
    """An alert as it may leave the machine when it was heard on radio that stays here: which
    rule, when and where, but no words, matched terms, LLM reason or audio."""
    return {**alert, "quote": "", "summaries": {}, "terms": [], "segment_id": None, "reason": None}


def mhz_text(mhz: float) -> str:
    """A frequency in MHz as people write it, to the hertz: 446.00625, 98.6 (``:g`` would make
    the first 446.006, which is no PMR446 channel)."""
    return f"{mhz:.6f}".rstrip("0").rstrip(".")


def outcomes_only(alert: dict) -> dict:
    """An alert's actions as they may leave: whether each worked, not how it failed (the error
    text can hold a local path). Who showed its notification (``shown_by``) stays here, as who
    shows them (``notifier``) does."""
    actions = alert.get("actions")
    if not actions:
        return alert
    return {
        **alert,
        "actions": {
            a: "ok" if o == "ok" else "failed" for a, o in actions.items() if a != "shown_by"
        },
    }


@dataclass(frozen=True)
class Tuner:
    """The tuner chip beside a dongle's RTL2832U, as librtlsdr names it when it opens the
    dongle ("Found Elonics E4000 tuner"): the ranges it tunes, lowest first (the E4000 has a
    gap), and the gains it can be set to, in dB, as ``rtl_test`` lists them ("Supported gain
    values"); those of 0 dB and below are left out, since a receiver's gain is above 0 (0 is
    automatic gain to the rtl tools, and Wavescribe uses none)."""

    name: str
    ranges: tuple[tuple[int, int], ...]
    gains_db: tuple[float, ...]

    def tunes(self, hz: float) -> bool:
        return any(lo <= hz <= hi for lo, hi in self.ranges)

    @property
    def span(self) -> tuple[int, int]:
        """From the lowest frequency it tunes to the highest, gaps and all."""
        return self.ranges[0][0], self.ranges[-1][1]


def _tuner(name: str, ranges_mhz: tuple[tuple[float, float], ...], tenths: str) -> Tuner:
    gains = tuple(int(g) / 10 for g in tenths.split() if int(g) > 0)
    return Tuner(name, tuple((round(lo * 1e6), round(hi * 1e6)) for lo, hi in ranges_mhz), gains)


_R82XX_GAINS = (
    "0 9 14 27 37 77 87 125 144 157 166 197 207 229 254 280 297 328 338 364 372 386 "
    "402 421 434 439 445 480 496"
)
# Every tuner librtlsdr recognises that Wavescribe knows the reach of. Another (the FC2580) is
# taken to be an R820T, as a receiver is until it has been opened once (sources/sdr.py).
TUNERS: dict[str, Tuner] = {
    t.name: t
    for t in (
        _tuner("R828D", ((24, 1766),), _R82XX_GAINS),
        _tuner("R820T", ((24, 1766),), _R82XX_GAINS),
        _tuner("R820T2", ((24, 1766),), _R82XX_GAINS),
        _tuner(
            "E4000",
            ((52, 1100), (1250, 2200)),
            "-10 15 40 65 90 115 140 165 190 215 240 290 340 420",
        ),
        _tuner("FC0012", ((22, 948),), "-99 -40 71 179 192"),
        _tuner(
            "FC0013",
            ((22, 1100),),
            "-99 -73 -65 -63 -60 -58 -54 58 61 63 65 67 68 70 71 179 181 182 184 186 188 191 197",
        ),
    )
}
R82XX = TUNERS["R820T"]  # what a receiver is taken to have while its tuner isn't known
TUNER_RANGE_HZ = R82XX.ranges[0]  # what an RTL-SDR's R820T/R828D tuner reaches


@dataclass(frozen=True)
class Exports:
    """What may leave this machine as things stand: the stations that are configured and whose
    class exports, and the classes that export.

    Words that were heard earlier are judged by both. By the class their station had when they
    were heard, which is kept with them, so a station id moved to another frequency doesn't
    take its old words out under its new class. And by their station still being configured and
    exporting, so what a deleted or unknown station left behind stays here."""

    stations: frozenset[str]
    classes: frozenset[str]
    # Kinds whose alerts stay here, words or not, until the person confirms they may pass
    # them on (radio/confirmations.py): an alert says that a message was received.
    silent: frozenset[str] = frozenset()
    # The configured stations of those kinds: an alert heard on one of them and on broadcast
    # too leaves without naming them.
    hidden: frozenset[str] = frozenset()

    def heard(self, station_id: str, privacy: str | None) -> bool:
        """Whether words heard on ``station_id`` under class ``privacy`` may leave. None is a
        class nobody recorded (text kept by an earlier version): the station alone decides."""
        return station_id in self.stations and (privacy is None or privacy in self.classes)

    def utterance(self, utterance: Mapping) -> bool:
        """Whether an utterance (the page's payload shape, live or stored) may leave."""
        return self.heard(utterance.get("station", ""), utterance.get("privacy"))

    def quotes(self, alert: dict) -> bool:
        """Whether an alert's words may leave: every station it was heard on may be quoted
        from, and so may every class those stations had then."""
        stations = alert.get("stations") or ()
        classes = alert.get("privacy") or ()
        return all(s in self.stations for s in stations) and all(c in self.classes for c in classes)

    def stays(self, alert: dict) -> bool:
        """Whether an alert stays on this machine altogether: heard only on kinds whose alerts
        don't leave until confirmed (``silent``). Heard on broadcast too, it leaves, without
        words (``quotes``)."""
        classes = alert.get("privacy") or ()
        return bool(classes) and all(c in self.silent for c in classes)

    def alert(self, alert: dict) -> dict | None:
        """An alert as it may leave: None when it stays here (``stays``), whole when
        ``quotes`` allows it, otherwise without its words. Heard on a kind that stays here
        and on broadcast too, it leaves as heard on broadcast: without words, and without the
        stations and the kinds that stay here, so nothing says they heard it. Either way an
        action that failed says only that it failed."""
        if self.stays(alert):
            return None
        alert = outcomes_only(alert)
        classes = list(alert.get("privacy") or ())
        if any(c in self.silent for c in classes):
            return {
                **redact_alert(alert),
                "privacy": [c for c in classes if c not in self.silent],
                "stations": [s for s in alert.get("stations") or () if s not in self.hidden],
            }
        return alert if self.quotes(alert) else redact_alert(alert)


def exports(stations: Iterable[Station]) -> Exports:
    """What may leave this machine, with these stations configured and the policies in effect
    (clamped to what the person confirmed: radio/confirmations.py)."""
    from wavescribe.radio.confirmations import NOT_PUBLIC, confirmed

    stations = list(stations)
    classes = frozenset(cls for cls, policy in POLICIES.items() if policy.export)
    silent = frozenset(c for c in NOT_PUBLIC if not confirmed(c, "send_out"))
    hidden = frozenset(s.id for s in stations if s.privacy in silent)
    return Exports(frozenset(s.id for s in stations if exportable(s)), classes, silent, hidden)


def _online(cls: str, policy: Policy) -> bool:
    """Whether ``cls`` radio may go to a model online: its ``online`` switch (off by default for
    every kind but broadcast) and, as for every way out of this Mac, the kind's ``send_out``
    confirmation (radio/confirmations.py; asked here too, not only through ``clamp``)."""
    from wavescribe.radio.confirmations import confirmed

    return policy.online and confirmed(cls, "send_out")


def may_go_online(station: object) -> bool:
    """Whether what ``station`` says may go to a model online (``Policy.online``)."""
    p = policy_of(station)
    return p is None or _online(class_of(station), p)


def online_exports(stations: Iterable[Station]) -> Exports:
    """What may go to a model online, with these stations configured and the policies in
    effect: broadcast stations, and others only where the person allowed their kind and
    confirmed they may pass it on (``send_out``)."""
    classes = frozenset(cls for cls, policy in POLICIES.items() if _online(cls, policy))
    return Exports(frozenset(s.id for s in stations if may_go_online(s)), classes)


def narrower(a: Exports | None, b: Exports | None) -> Exports | None:
    """What both let through (None lets everything through)."""
    if a is None or b is None:
        return b if a is None else a
    return Exports(a.stations & b.stations, a.classes & b.classes)


@dataclass(frozen=True)
class Band:
    id: str
    name: str
    start_hz: int
    stop_hz: int
    privacy: str
    regions: tuple[str, ...]
    mode: str | None = None  # None for digital bands
    step_hz: float | None = None
    channel_hz: float | None = None
    channels: tuple[int, ...] = ()
    region_modes: tuple[tuple[str, str], ...] = ()  # (region, mode) where it isn't `mode`
    group: str = "other"  # where a person finds it when choosing where to look around
    only: str | None = None  # "wide" or "narrow": the one kind of signal its plan has

    @property
    def width_hz(self) -> int:
        return self.stop_hz - self.start_hz

    def contains(self, hz: float) -> bool:
        return self.start_hz <= hz <= self.stop_hz

    def snap(self, hz: float) -> int:
        """The nearest channel: from the channel list when one is within a step, otherwise on
        the raster from the band's start (a band can span a gap between its channel groups)."""
        if self.channels:
            nearest = min(self.channels, key=lambda c: abs(c - hz))
            if abs(nearest - hz) <= (self.step_hz or 12_500):
                return nearest
        if not self.step_hz:
            return round(hz)
        n = round((hz - self.start_hz) / self.step_hz)
        return round(self.start_hz + n * self.step_hz)

    def channel_number(self, hz: float, tolerance_hz: float = 2_000) -> int | None:
        """1-based number in the channel list, when ``hz`` is on one."""
        for i, c in enumerate(self.channels):
            if abs(c - hz) <= tolerance_hz:
                return i + 1
        return None

    def label(self, hz: float) -> str:
        n = self.channel_number(hz)
        return f"{self.name}, channel {n}" if n else self.name

    def to_dict(self) -> dict[str, object]:
        lo, hi = TUNER_RANGE_HZ
        return {
            "id": self.id,
            "name": self.name,
            "start_mhz": self.start_hz / 1e6,
            "tunable": lo <= self.start_hz and self.stop_hz <= hi,
            "stop_mhz": self.stop_hz / 1e6,
            "mode": self.mode,
            "privacy": self.privacy,
            "step_khz": self.step_hz / 1e3 if self.step_hz else None,
            "channel_khz": self.channel_hz / 1e3 if self.channel_hz else None,
            "channels_mhz": [c / 1e6 for c in self.channels],
            "regions": list(self.regions),
            "group": self.group,
        }


def _mhz(x: float) -> int:
    return round(x * 1e6)


@dataclass(frozen=True)
class Group:
    """A handful of bands a person thinks of together ("Aircraft"), for looking around."""

    id: str
    name: str


@cache
def groups(path: Path = BANDS_PATH) -> tuple[Group, ...]:
    raw = tomllib.loads(path.read_text("utf-8"))
    return tuple(Group(g["id"], g["name"]) for g in raw["group"])


@cache
def bands(path: Path = BANDS_PATH) -> tuple[Band, ...]:
    raw = tomllib.loads(path.read_text("utf-8"))
    known = {g["id"] for g in raw["group"]}
    out = []
    for b in raw["band"]:
        if b["privacy"] not in PRIVACY:
            raise ValueError(f"{path}: band {b['id']}: unknown privacy {b['privacy']!r}")
        if b.get("group") not in known:
            raise ValueError(f"{path}: band {b['id']}: unknown group {b.get('group')!r}")
        step = b.get("step_khz")
        width = b.get("channel_khz")
        modes = b.get("region_mode", {})
        for r, m in modes.items():
            if r not in REGIONS or m not in MODES:
                raise ValueError(f"{path}: band {b['id']}: region_mode {r} = {m!r}")
        if b.get("only") not in (None, "wide", "narrow"):
            raise ValueError(f"{path}: band {b['id']}: unknown only {b.get('only')!r}")
        out.append(
            Band(
                id=b["id"],
                name=b["name"],
                start_hz=_mhz(b["start"]),
                stop_hz=_mhz(b["stop"]),
                privacy=b["privacy"],
                regions=tuple(b.get("regions", ())),
                mode=b.get("mode"),
                step_hz=step * 1e3 if step else None,
                channel_hz=width * 1e3 if width else None,
                channels=tuple(_mhz(c) for c in b.get("channels", ())),
                region_modes=tuple(modes.items()),
                group=b["group"],
                only=b.get("only"),
            )
        )
    return tuple(out)


def _wider(region: str) -> tuple[str, ...]:
    """A region and the ITU region it is part of: CEPT's bands are Region 1's and its own."""
    return {"cept": ("cept", "1"), "jp": ("jp", "3")}.get(region, (region,))


def _in_region(band: Band, region: str) -> bool:
    if region == "jp" and band.id == "fm":
        return False  # Japan's FM band is its own
    return bool(set(_wider(region)) & set(band.regions))


def _as_in(band: Band, region: str) -> Band:
    """A band as it is used in a region: its mode there, when the region's differs (CB is FM in
    the CEPT countries and AM elsewhere), the region's own entry before its ITU region's."""
    modes = dict(band.region_modes)
    mode = next((modes[r] for r in _wider(region) if r in modes), None)
    return replace(band, mode=mode) if mode and mode != band.mode else band


def region_bands(region: str) -> list[Band]:
    if region == AUTO:
        region = default_region()
    if region not in REGIONS:
        raise ValueError(f"unknown radio region {region!r} (one of {', '.join(REGIONS)})")
    return [_as_in(b, region) for b in bands() if _in_region(b, region)]


def region_band(band_id: str, region: str) -> Band | None:
    """The band ``band_id`` names, as ``region`` uses it: that band where the region has it,
    else the region's band of the same family (the id before its first "-"), so "airband" is
    the Americas' "airband-25" and "fm" their "fm-americas"; None when the region has neither."""
    here = region_bands(region)
    family = band_id.split("-")[0]
    return next((b for b in here if b.id == band_id), None) or next(
        (b for b in here if b.id.split("-")[0] == family), None
    )


REGION_NAMES = {
    "cept": "the CEPT countries (Europe)",
    "1": "ITU Region 1 (Europe, Africa, the Middle East)",
    "2": "ITU Region 2 (the Americas)",
    "3": "ITU Region 3 (Asia and the Pacific)",
    "jp": "Japan",
}


def region_text(region: str) -> str:
    """A region as a person reads it; with none chosen, the one this Mac's settings give and
    which of them gave it."""
    if region != AUTO:
        return REGION_NAMES.get(region, f"region {region}")
    return f"{REGION_NAMES[default_region()]}, {assumed_words()}"


UNLISTED_CHANNEL_HZ = 25_000  # a channel where no plan says: as wide as narrowband FM gets


def channel_width(band: Band | None) -> float:
    """How wide one channel of a band is, for its edges: 200 kHz for broadcast FM, else the
    band's channel width or raster; 25 kHz where no plan lists one, or for digital services."""
    if band is None or band.mode is None:
        return UNLISTED_CHANNEL_HZ
    if band.mode == "wfm":
        return 200_000
    return band.channel_hz or band.step_hz or 12_500


def lookup(hz: float, region: str, width_hz: float | None = None) -> Band | None:
    """The narrowest band of the region that contains ``hz``. Digital services of other regions
    count too. With no region chosen (``AUTO``), see ``_lookup_auto``.

    A channel there reaches ``width_hz / 2`` either side (by default ``channel_width`` of that
    band): its class is the strictest of every band its edges reach, so a 25 kHz channel at
    379.99 MHz, beside digital services from 380 MHz, is digital. The band keeps its raster,
    mode and name; a frequency no plan lists takes the stricter band it reaches. Spectrum that
    no plan lists doesn't count at the edges (bands like FM end on their outermost channel's
    centre, not its edge)."""
    if region == AUTO:
        return _lookup_auto(hz, width_hz)
    here = region_bands(region)
    inside = [b for b in here if b.contains(hz)]
    band = min(inside, key=lambda b: b.width_hz) if inside else None
    digital = [b for b in bands() if b.privacy == "digital" and b.id not in {x.id for x in here}]
    if band is None:
        inside = [b for b in digital if b.contains(hz)]
        band = min(inside, key=lambda b: b.width_hz) if inside else None
    return _reaching(band, hz, width_hz, here + digital)


def _reaching(
    band: Band | None, hz: float, width_hz: float | None, candidates: Iterable[Band]
) -> Band | None:
    """``band`` with the strictest class of the candidates a channel at ``hz`` overlaps."""
    half = (width_hz or channel_width(band)) / 2
    own = band.privacy if band is not None else "private"
    reached = [
        b
        for b in candidates
        if b.start_hz < hz + half and hz - half < b.stop_hz and stricter(b.privacy, own)
    ]
    if not reached:
        return band
    worst = max(reached, key=lambda b: (STRICTNESS.index(b.privacy), -b.width_hz))
    return replace(band, privacy=worst.privacy) if band is not None else worst


def _lookup_auto(hz: float, width_hz: float | None = None) -> Band | None:
    """The locale's band (its raster, mode and name), with the strictest class of any region.
    FM broadcast in the locale's region stays broadcast: Japan doesn't list 95-108 MHz, and FM
    elsewhere mustn't become private because of it. Other broadcast (US weather radio) doesn't:
    its frequencies are land mobile and marine elsewhere."""
    base = lookup(hz, default_region(), width_hz)
    strictest = max((privacy_of(hz, r, width_hz) for r in REGIONS), key=STRICTNESS.index)
    fm = base is not None and base.privacy == "broadcast" and base.mode == "wfm"
    if base is not None and (base.privacy == strictest or (fm and strictest != "digital")):
        return base
    named = [
        _as_in(b, default_region()) for b in bands() if b.contains(hz) and b.privacy == strictest
    ]
    if named:  # e.g. PMR446 for a Mac in Europe set to US English, not the US 70 cm band
        return min(named, key=lambda b: b.width_hz)
    if base is not None:
        return replace(base, privacy=strictest)
    # Nothing here in the locale's plan: the band of that class another region's channel reached.
    return _reaching(None, hz, width_hz, [b for b in bands() if b.privacy == strictest])


def channel_of(band_id: str | None, hz: float | None) -> int | None:
    """The 1-based channel number of ``hz`` in band ``band_id``'s channel list, else None: what
    a program shows beside a ``label`` without reading the label's words."""
    if not band_id or not hz:
        return None
    try:
        return find(band_id).channel_number(hz)
    except KeyError:  # a band no longer in the plan
        return None


@lru_cache(maxsize=4096)  # bounded: a page of history asks for the same few channels
def channel_place(hz: int | None, region: str) -> tuple[str | None, str | None, int | None]:
    """``channel_label``, with the band's id and the channel number beside it."""
    band = lookup(hz, region) if hz else None
    if band is None or not hz:
        return None, None, None
    return band.label(hz), band.id, band.channel_number(hz)


@lru_cache(maxsize=4096)  # bounded: a page of history asks for the same few channels
def channel_label(hz: int | None, region: str) -> str | None:
    """What a frequency is called, as a watch's catches name it: its band's name, with the
    channel number where the band has a channel list ("PMR446, channel 1"). None for no
    frequency (a stream) and for one no band plan lists."""
    band = lookup(hz, region) if hz else None
    return band.label(hz) if band is not None and hz else None


EDGE_HZ = 15_000.0  # how far past a range's edge a narrowband signal centred inside it reaches


def stretches(
    lo_hz: float, hi_hz: float, region: str, cuts: Iterable[float] = ()
) -> list[tuple[float, float, Band | None]]:
    """``lo_hz`` to ``hi_hz`` cut at every band edge inside it (and at ``cuts``), each stretch
    with the band a narrow signal at its middle is in (``lookup``; None: no plan lists it).
    Between two cuts every frequency is in the same bands, so one look at its middle does. The
    one walk over a range's band edges: ``kinds_over`` (the log's ``strictest_over``, the API's
    ``may_tell_range``), the API's power slots and a saved scan's flattening
    (``catalog.private_points``) read it."""
    edges = {e for b in bands() for e in (b.start_hz, b.stop_hz) if lo_hz < e < hi_hz}
    inner = {c for c in cuts if lo_hz < c < hi_hz}
    points = sorted({lo_hz, hi_hz} | edges | inner)
    return [(a, b, lookup((a + b) / 2, region, 1.0)) for a, b in pairwise(points)]


def slots_reached(
    spans: Sequence[tuple[float, float]], start_hz: float, stop_hz: float, n: int
) -> list[bool]:
    """Of ``n`` equal slots from ``start_hz`` to ``stop_hz``, those that one of ``spans`` (in
    Hz, in order of both ends) reaches into (True)."""
    step = (stop_hz - start_hz) / n if n else 0.0
    out, k = [], 0
    for i in range(n):
        lo, hi = start_hz + i * step, start_hz + (i + 1) * step
        while k < len(spans) and spans[k][1] <= lo:
            k += 1
        out.append(k < len(spans) and spans[k][0] < hi)
    return out


def kinds_over(
    lo_hz: float, hi_hz: float, region: str, reach_hz: float = EDGE_HZ
) -> list[tuple[str, int]]:
    """The privacy class of a signal anywhere from ``lo_hz`` to ``hi_hz`` that reaches
    ``reach_hz`` either side of its centre, each with the frequency in the range where it is
    (``privacy_of`` that frequency at ``2 * reach_hz`` gives the same class), the middle's
    last. Spectrum no plan lists is private inside the range and counts for nothing past its
    edges, as at a channel's (``lookup``). It walks the range's band edges as ``stretches``
    does: the log's ``strictest_over`` and the API's ``may_tell_range`` both read it."""
    lo, hi = lo_hz - reach_hz, hi_hz + reach_hz
    places = [((a + b) / 2, band) for a, b, band in stretches(lo, hi, region, (lo_hz, hi_hz))]
    middle = (lo_hz + hi_hz) / 2
    places.append((middle, lookup(middle, region, 1.0)))
    out = []
    for hz, band in places:
        if band is None and not lo_hz <= hz <= hi_hz:
            continue
        kind = band.privacy if band is not None else "private"
        out.append((kind, round(min(max(hz, lo_hz), hi_hz))))
    return out


def strictest_over(
    lo_hz: float, hi_hz: float, region: str, reach_hz: float = EDGE_HZ
) -> tuple[str, int]:
    """The strictest privacy class of a signal anywhere from ``lo_hz`` to ``hi_hz`` that
    reaches ``reach_hz`` either side of its centre, and the frequency in the range where it
    is (``kinds_over``)."""
    worst, where = -1, round((lo_hz + hi_hz) / 2)
    for kind, at in kinds_over(lo_hz, hi_hz, region, reach_hz):
        rank = STRICTNESS.index(kind)
        if rank > worst:
            worst, where = rank, at
    return STRICTNESS[worst], where


def privacy_of(hz: float, region: str, width_hz: float | None = None) -> str:
    """The privacy class of a channel at ``hz`` (``lookup``); a frequency no plan lists, and
    no stricter band reaches, counts as private."""
    band = lookup(hz, region, width_hz)
    return band.privacy if band else "private"


def find(band_id: str) -> Band:
    for b in bands():
        if b.id == band_id:
            return b
    raise KeyError(band_id)


def band_group(band_id: str | None) -> str | None:
    """The group of the band ``band_id`` (None: no band, or none by that id)."""
    if not band_id:
        return None
    try:
        return find(band_id).group
    except KeyError:
        return None


# The region a machine is in, from its locale's country, when the config doesn't say.
_CEPT = set(
    [
        "AL",
        "AD",
        "AT",
        "AZ",
        "BE",
        "BA",
        "BG",
        "HR",
        "CY",
        "CZ",
        "DK",
        "EE",
        "FI",
        "FR",
        "GE",
        "DE",
        "GR",
        "HU",
        "IS",
        "IE",
        "IT",
        "LV",
        "LI",
        "LT",
        "LU",
        "MT",
        "MD",
        "MC",
        "ME",
        "NL",
        "MK",
        "NO",
        "PL",
        "PT",
        "RO",
        "SM",
        "RS",
        "SK",
        "SI",
        "ES",
        "SE",
        "CH",
        "TR",
        "UA",
        "GB",
        "VA",
    ]
)
_REGION2 = set(
    [
        "AG",
        "AR",
        "BS",
        "BB",
        "BZ",
        "BO",
        "BR",
        "CA",
        "CL",
        "CO",
        "CR",
        "CU",
        "DM",
        "DO",
        "EC",
        "SV",
        "GD",
        "GL",
        "GT",
        "GY",
        "HT",
        "HN",
        "JM",
        "MX",
        "NI",
        "PA",
        "PY",
        "PE",
        "PR",
        "KN",
        "LC",
        "VC",
        "SR",
        "TT",
        "US",
        "UY",
        "VE",
    ]
)
# Mongolia isn't here: the Radio Regulations put it in Region 1, with the former Soviet Union.
_REGION3 = set(
    [
        "AF",
        "AU",
        "BD",
        "BN",
        "BT",
        "CN",
        "FJ",
        "HK",
        "ID",
        "IN",
        "IR",
        "KH",
        "KP",
        "KR",
        "LA",
        "LK",
        "MM",
        "MO",
        "MV",
        "MY",
        "NP",
        "NZ",
        "PG",
        "PH",
        "PK",
        "SG",
        "TH",
        "TL",
        "TW",
        "VN",
    ]
)


def region_for_country(country: str | None) -> str:
    c = (country or "").upper()
    if c == "JP":
        return "jp"
    if c in _CEPT:
        return "cept"
    if c in _REGION2:
        return "2"
    if c in _REGION3:
        return "3"
    return "1"


ZONE_TAB = Path("/usr/share/zoneinfo/zone.tab")
LOCALTIME = Path("/etc/localtime")


def zone_country() -> str | None:
    """The country of this Mac's time zone, from the time zone database on disk (``zone.tab``,
    one country per zone): ``TZ`` when set, else what ``/etc/localtime`` points at. A zone
    ``zone.tab`` doesn't list (an old link name, ``UTC``) gives none rather than a guess."""
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        try:
            name = os.readlink(LOCALTIME)
        except OSError:
            return None
    name = name.split("zoneinfo/", 1)[-1]
    try:
        for line in ZONE_TAB.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and not line.startswith("#") and parts[2] == name:
                return parts[0]
    except OSError:
        return None
    return None


def system_country() -> str | None:
    """The country part of the machine's locale (macOS's AppleLocale, else $LANG)."""
    try:
        done = subprocess.run(
            ["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=2
        )
        loc = done.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        loc = ""
    loc = loc or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    part = loc.split(".")[0].split("@")[0].replace("-", "_").split("_")
    return part[1] if len(part) > 1 and len(part[1]) == 2 else None


# Where a country is assumed when none is chosen, in this order: the time zone says where the
# Mac is; the region setting says how its person writes dates and money, and stays after a move.
COUNTRY_FROM = {"zone": "this Mac's time zone", "locale": "this Mac's region setting"}


def assumed_countries() -> list[tuple[str, str]]:
    """The countries this Mac's settings suggest, each with the setting it came from
    (``COUNTRY_FROM``), time zone first: one when they agree, none when neither names one.
    Read afresh each time; nothing is sent anywhere."""
    found: list[tuple[str, str]] = []
    for source, read in (("zone", zone_country), ("locale", system_country)):
        code = (read() or "").upper()
        if len(code) == 2 and code.isalpha() and code not in (c for c, _ in found):
            found.append((code, source))
    return found


@cache
def assumed_country() -> tuple[str | None, str]:
    """The country assumed while none is chosen, and its source: ``zone``, ``locale``, or
    ``none`` when neither setting names one. Read once a run, as the band plan it gives is."""
    found = assumed_countries()
    return found[0] if found else (None, "none")


def assumed_words() -> str:
    """Where the assumed country comes from, as a person reads it after a region's name."""
    country, source = assumed_country()
    return f"from {COUNTRY_FROM[source]} ({country})" if country else "with no country known"


@cache
def default_region() -> str:
    return region_for_country(assumed_country()[0])
