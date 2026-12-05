# SPDX-License-Identifier: Apache-2.0
"""Band plans (``bands.toml``): what a frequency is, how its voice is demodulated, and what
Wavescribe may do with what it hears there (its privacy class; docs/RADIO.md)."""

from __future__ import annotations

import logging
import math
import os
import tomllib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache, cached_property, lru_cache, reduce
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from wavescribe.platform import mac

if TYPE_CHECKING:
    from wavescribe.config import SdrDevice, Station

log = logging.getLogger(__name__)

BANDS_PATH = Path(__file__).with_name("bands.toml")
# The kinds of radio, in the order they are listed: from broadcast radio, made for everyone,
# to digital. It says nothing of which kind is the stricter: for keeping, showing and giving,
# private radio is, and ``stricter_kind`` is the one way code asks.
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


# Open radio: every kind but private and digital. What was caught of it without being kept as a
# station is read in one feed (Read's "Caught on the air"), and private radio's too once its
# words are kept (``caught_classes``); digital radio has no words to catch.
OPEN_CLASSES = ("broadcast", "amateur", "utility")


def where_days(cls: str) -> float | None:
    """``Snapshot.where_days`` (radio/policies.py), by the process's tables."""
    return _now().where_days(cls)


def words_days(cls: str) -> float | None:
    """``Snapshot.words_days`` (radio/policies.py), by the process's tables."""
    return _now().words_days(cls)


def caught_classes() -> tuple[str, ...]:
    """``Snapshot.caught_classes`` (radio/policies.py), by the process's tables."""
    return _now().caught_classes()


def listed_after(a: str, b: str) -> bool:
    """Whether kind ``a`` comes after kind ``b`` in ``PRIVACY``: not which is the stricter
    (``stricter_kind``). Read only where a channel reaches into another band (``_reaching``)."""
    return PRIVACY.index(a) > PRIVACY.index(b)


def stricter_kind(a: str, b: str) -> str:
    """The stricter of two kinds of radio, for keeping, showing and giving: private radio (or a
    kind not known) whenever either is, else the later in ``PRIVACY``. Digital comes after
    private there, but what is found of it is kept and shown as open radio's is (no words, only
    where and when), so it never takes private radio's place. A find takes the stricter of its
    kind and its place's, a station of another machine the stricter of the person's and its
    sender's, a line the stricter of its own and its station's, a range the strictest it
    reaches."""
    if "private" in (a, b) or a not in PRIVACY or b not in PRIVACY:
        return "private"
    return max(a, b, key=PRIVACY.index)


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


def _now() -> Any:
    """The snapshot of the process's tables (radio/policies.py)."""
    from wavescribe.radio import policies

    return policies.process()


def days_in(v: object) -> object:
    """A checked ``text_days`` as a policy holds it: "keep" None, "never" (or an earlier
    version's 0) 0, else its days."""
    return None if v == KEEP else 0 if v == NEVER else v


def policy_of(station: object) -> Policy | None:
    """``Snapshot.policy_of`` (radio/policies.py), by the process's tables."""
    return _now().policy_of(station)


def class_of(station: object) -> str:
    """``Snapshot.class_of`` (radio/policies.py), by the process's tables."""
    return _now().class_of(station)


def exportable(station: object) -> bool:
    """``Snapshot.exportable`` (radio/policies.py), by the process's tables."""
    return _now().exportable(station)


def quotable(station: object) -> bool:
    """``Snapshot.quotable`` (radio/policies.py), by the process's tables."""
    return _now().quotable(station)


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
    """``Snapshot.loggable`` (radio/policies.py), by the process's tables."""
    return _now().loggable(station)


UNQUOTED = "(words not quoted for this kind of radio)"


def logged_text(station: object, text: str, limit: int = 120) -> str:
    """``Snapshot.logged_text`` (radio/policies.py), by the process's tables."""
    return _now().logged_text(station, text, limit)


def logged_where(privacy: str, **fields: Any) -> dict[str, Any]:
    """``Snapshot.logged_where`` (radio/policies.py), by the process's tables."""
    return _now().logged_where(privacy, **fields)


def logged_centre(hz: float, region: str) -> dict[str, Any]:
    """``Snapshot.logged_centre`` (radio/policies.py), by the process's tables."""
    return _now().logged_centre(hz, region)


def logged_range(
    lo_hz: float, hi_hz: float, region: str, names: tuple[str, str] = ("lo_mhz", "hi_mhz")
) -> dict[str, Any]:
    """``Snapshot.logged_range`` (radio/policies.py), by the process's tables."""
    return _now().logged_range(lo_hz, hi_hz, region, names)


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
    return (kind if kind in PRIVACY else "private") in kinds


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


def outcome(said: Any) -> str:
    """How an action went, without why (which can hold a local path): ``ok``, ``not shown``
    (notifications turned off here) or ``failed``. The feed and the API say it alike."""
    text = str(said)
    return "ok" if text == "ok" else "not shown" if text.startswith("not shown") else "failed"


# What an alert's actions hold that stays here: who showed its notification, as who shows them
# (``notifier``) does, and the alert it was announced with, which may not leave.
ACTIONS_KEPT_HERE = ("shown_by", "covered_by")


def outcomes_only(alert: dict) -> dict:
    """An alert's actions as they may leave: how each went (``outcome``), not why (the error
    text can hold a local path), and none of ``ACTIONS_KEPT_HERE``."""
    actions = alert.get("actions")
    if not actions:
        return alert
    return {
        **alert,
        "actions": {a: outcome(o) for a, o in actions.items() if a not in ACTIONS_KEPT_HERE},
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
    # Below HF_SWITCH_HZ through the receiver's own upconverter (an RTL-SDR Blog V4's, as
    # librtlsdr says when it opens one): medium wave and shortwave.
    hf: bool = False
    known: bool = True  # False: taken to be an R820T until the dongle has said which it has

    def tunes(self, hz: float) -> bool:
        return any(lo <= hz <= hi for lo, hi in self.ranges)

    def holds(self, lo_hz: float, hi_hz: float) -> bool:
        """Whether it tunes all of ``lo_hz``..``hi_hz`` (no gap of its own within)."""
        return any(lo <= lo_hz and hi_hz <= hi for lo, hi in self.ranges)

    @property
    def paths(self) -> tuple[tuple[int, int], ...]:
        """Its ranges, cut where an upconverter is switched in (``HF_SWITCH_HZ``): a window
        the receiver takes in at once lies on one path, never across two."""
        if not self.hf:
            return self.ranges
        out: list[tuple[int, int]] = []
        for lo, hi in self.ranges:
            if lo < HF_SWITCH_HZ < hi:
                out += [(lo, HF_SWITCH_HZ), (HF_SWITCH_HZ, hi)]
            else:
                out.append((lo, hi))
        return tuple(out)

    @property
    def span(self) -> tuple[int, int]:
        """From the lowest frequency it tunes to the highest, gaps and all."""
        return self.ranges[0][0], self.ranges[-1][1]

    @property
    def switch_hz(self) -> int | None:
        """Where its upconverter is switched in (None: it has none): a window centred below
        it takes in the shortwave path, one centred at it or above the direct one."""
        return HF_SWITCH_HZ if self.hf else None

    def split(self, lo_hz: float, hi_hz: float) -> list[tuple[int, int]]:
        """``lo_hz``..``hi_hz`` cut where the receiver changes path: each piece is swept from
        one side of the switch."""
        s = self.switch_hz
        if s is None or not lo_hz < s < hi_hz:
            return [(round(lo_hz), round(hi_hz))]
        return [(round(lo_hz), s), (s, round(hi_hz))]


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
NOT_KNOWN = replace(R82XX, known=False)  # a receiver whose dongle hasn't said yet
# An RTL-SDR Blog V4 has an R828D, a V4 Lite an R820T (as librtlsdr names it), and both an
# upconverter that librtlsdr switches in below 28.8 MHz: two paths, and a window is always on
# one of them. Long wave, below 0.5 MHz, isn't reached; nothing is listened to near 0 Hz.
HF_SWITCH_HZ = 28_800_000
LOWEST_HZ = 500_000
SSB_NOTE = (
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): "
    "you'll hear a garbled hiss, not words."
)
# Medium wave: a receiver's own lines stand there far over the floor, and the spurs it learns
# don't reach so low yet, so nothing a scan finds on it is offered (``scan.offered``): a
# station there is added by hand. MW_NOTE says so, in a scan's warnings and the band's
# ``finds_note``.
UNOFFERED_BANDS = frozenset({"mw", "mw-americas"})
# Below 30 MHz noise is loud between voices, and a station whose language is left to be detected
# writes words out of it: said where the language is chosen (``auto_note``).
AUTO_NOTE_BELOW_HZ = 30_000_000
AUTO_NOTE = "With the language left to be detected, noise can come out as words that weren't said."
# Through its upconverter (below ``HF_SWITCH_HZ`` on a receiver whose tuner has one) a
# receiver's own gain, chosen for the bands above, overloads it: what it takes in there starts at
# the lower of that gain and the bands' measured gain_db (``gain_at``), unless the person gave a
# gain there (a receiver's ``hf_gain_db``). Anywhere else, a receiver without an upconverter
# included, its own gain: the figures were measured on that path.
GAIN_CAP_BELOW_HZ = 30_000_000  # the bands whose measured gain_db stands for HF as a whole
GAIN_CAPPED = "Lower than this receiver's gain, which overloads it on this band."
# Through its upconverter, a receiver that went on overloading at that gain stepped it down by
# itself (radio/gain_step.py): it runs lower until it is tuned elsewhere, its settings change,
# nothing uses it any more, or the program starts again; rtl_sdr restarting by itself keeps it.
GAIN_LOWERED = "Lowered: the receiver was overloading."
# The lowest fixed squelch level in dBFS, the slider's first step above automatic: noise alone
# passes it, so the squelch is open (a band's ``hear_squelch``, and Open the squelch).
HEAR_OPEN_DB = -99.0
MW_NOTE = (
    "Scans don't offer stations on medium wave yet: go to one by its kHz and press Add as a "
    "station."
)


def one_path(switch_hz: int | None, *hz: float) -> bool:
    """Whether ``hz`` (a window's centre and what it should hear) lie on one side of an
    upconverter's switch: a window takes in only the path its centre is on (None: no switch)."""
    return switch_hz is None or len({h < switch_hz for h in hz}) <= 1


def centre_off(freq_hz: int, offset_hz: int, switch_hz: int | None) -> int:
    """A centre ``offset_hz`` below ``freq_hz``, clear of the spike at the centre, or as far
    above it where below would be on the other side of the switch."""
    c = freq_hz - offset_hz
    return c if one_path(switch_hz, freq_hz, c) else freq_hz + offset_hz


def reach_view(tuner: Tuner) -> dict[str, Any]:
    """A receiver's ``tuner_reach``: its tuner as librtlsdr names it (None until the dongle has
    said, when it is taken to be an R820T), whether that is known, whether it reaches medium
    wave and shortwave (``hf``: its upconverter), and the paths a window lies on, in MHz,
    lowest first: two at ``HF_SWITCH_HZ`` for an upconverter, gaps where its tuner has one."""
    return {
        "tuner": tuner.name if tuner.known else None,
        "known": tuner.known,
        "hf": tuner.hf,
        "paths_mhz": [[lo / 1e6, hi / 1e6] for lo, hi in tuner.paths],
    }


def with_hf(tuner: Tuner) -> Tuner:
    """``tuner`` behind an upconverter: down to ``LOWEST_HZ``, its top unchanged."""
    return replace(tuner, ranges=((LOWEST_HZ, tuner.span[1]),), hf=True)


V4 = with_hf(TUNERS["R828D"])
# What some receiver Wavescribe knows reaches: a frequency no receiver is named for is checked
# against it (a station any receiver may write, a note, a frequency typed in another unit).
REACH_HZ = (LOWEST_HZ, max(t.span[1] for t in TUNERS.values()))


class SaidFrom(NamedTuple):
    """Since which rows the store's rows carry the kind their sender said: the highest line
    (segment) and alert ids at the start that noted it (storage/database.py); a row at or under
    them was kept before. Ids, not times, as a line's time may be its sender's clock. None
    noted (``UNNOTED``), for no store's: then all of it reads as kept before."""

    lines: float = math.inf
    alerts: float = math.inf


UNNOTED = SaidFrom()


@dataclass(frozen=True)
class Exports:
    """What may leave this machine as things stand: the stations that are configured and whose
    class exports, and the classes that export.

    Words that were heard earlier are judged by both. By the class their station had when they
    were heard, which is kept with them, so a station id moved to another frequency doesn't
    take its old words out under its new class. And by their station still being configured and
    exporting, so what a deleted or unknown station left behind stays here. A line is the
    stricter of its own class and its station's now (``stricter_kind``), and that is always one
    of the two: it leaves only where both may (``kinds``), so a line kept under a looser class
    than its station has now never leaves as that class's."""

    stations: frozenset[str]
    classes: frozenset[str]
    # Kinds whose alerts stay here, words or not, until the person confirms they may pass
    # them on (radio/confirmations.py): an alert says that a message was received.
    silent: frozenset[str] = frozenset()
    # The configured stations of those kinds: an alert heard on one of them and on broadcast
    # too leaves without naming them.
    hidden: frozenset[str] = frozenset()
    # Each station's kind now, as (id, kind) pairs (``Snapshot.class_of``): a station not in it
    # is judged by being in ``stations`` alone, as for a caller that names it itself.
    kinds: frozenset[tuple[str, str]] = frozenset()
    # Stations of another machine classed digital now. What an earlier version kept of them
    # with no class, or as digital radio's, may be what their sender said was private: it is
    # read so (``kept_as``). Only what was kept before ``kinds_said_from``: since then every
    # line and alert carries the kind its sender said, so what is kept and raised now on one
    # follows that kind and the station's, as its live lines do.
    unsaid: frozenset[str] = frozenset()
    # Since which rows the store's rows carry the kind their sender said (``SaidFrom``).
    kinds_said_from: SaidFrom = UNNOTED
    # Stations whose words stay on this machine whatever their kind (``sound_input.stays_here``:
    # a microphone, until the person lets it out). Not in ``stations``, so no line of theirs
    # leaves; an alert heard only on them stays, and one heard elsewhere too leaves without
    # words and without naming them.
    room: frozenset[str] = frozenset()

    @cached_property
    def kind_now(self) -> dict[str, str]:
        """``kinds`` by station id."""
        return dict(self.kinds)

    @cached_property
    def leaving(self) -> frozenset[str]:
        """The stations whose words may leave at all: listed, and of a kind that may now."""
        return frozenset(s for s in self.stations if self.kind_now.get(s) in {None, *self.classes})

    def heard(self, station_id: str, privacy: str | None) -> bool:
        """Whether words heard on ``station_id`` under class ``privacy`` may leave: by the
        stricter of that class and the station's now, so by both. None is a class nobody
        recorded (text kept by an earlier version): the station alone decides."""
        return station_id in self.leaving and (privacy is None or privacy in self.classes)

    def kept_as(
        self, station_id: str, privacy: str | None, alert_id: int | None = None
    ) -> str | None:
        """The kind what an alert ``alert_id`` (None: not known, so before) heard on
        ``station_id`` under ``privacy`` counts as when it is read from the store: its own, or
        private radio's for an ``unsaid`` station's kept before ``kinds_said_from`` with no
        kind or as digital radio's. Only read so: the store's rows keep their kinds, and so how
        long they are kept. Lines are read so by the store itself (``store._exports_sql``)."""
        if station_id in self.unsaid and privacy in (None, "digital") and self._before(alert_id):
            return "private"
        return privacy

    def _before(self, alert_id: int | None) -> bool:
        """Whether alert ``alert_id`` was kept before ``kinds_said_from``."""
        return alert_id is None or alert_id <= self.kinds_said_from.alerts

    def hides(self, alert: dict) -> frozenset[str]:
        """The stations an alert heard on a kind that stays here and on broadcast too leaves
        without (``alert``): each of a kind that stays here now (``hidden``), each whose
        words stay here whatever its kind (``room``), and an ``unsaid`` one whose part of it
        reads as such a kind (``kept_as``), as its kinds do."""
        at, kept = alert.get("id"), list(alert.get("privacy") or ()) or [None]
        return frozenset(
            s
            for s in alert.get("stations") or ()
            if s in self.hidden
            or s in self.room
            or (s in self.unsaid and any(self.kept_as(s, c, at) in self.silent for c in kept))
        )

    def utterance(self, utterance: Mapping) -> bool:
        """Whether an utterance (the page's payload shape, live or stored) may leave."""
        return self.heard(utterance.get("station", ""), utterance.get("privacy"))

    def heard_as(self, alert: dict) -> list[str]:
        """The kinds an alert was heard on, as they are now: each its stations had then (its
        ``privacy``) as it reads kept (``kept_as``, as its lines do), made the stricter by each
        station's kind now (``kinds``), so an alert kept as digital radio's on a station that
        is private radio's now is private radio's. One kept with no kinds takes its stations'
        now."""
        stations = list(alert.get("stations") or ())
        kept: list[str | None] = list(alert.get("privacy") or ()) or [None]
        at = alert.get("id")
        was = sorted({k for s in stations or [""] for c in kept if (k := self.kept_as(s, c, at))})
        known = [s for s in stations if s in self.kind_now]
        if not known:
            return was
        if not was:
            return sorted({self.kind_now[s] for s in known})
        now = {stricter_kind(self.kind_now[s], c) for s in known for c in was}
        return sorted(now | set(was) if len(known) < len(stations) else now)

    def quotes(self, alert: dict) -> bool:
        """Whether an alert's words may leave: every station it was heard on may be quoted
        from, and so may every class those stations had then, and have now (both, as for a
        line: ``heard_as`` alone would let the looser of them decide), each as kept
        (``kept_as``, in ``heard_as``)."""
        stations = alert.get("stations") or ()
        classes = {*self.heard_as(alert), *(alert.get("privacy") or ())}
        return all(s in self.leaving for s in stations) and all(c in self.classes for c in classes)

    def stays(self, alert: dict) -> bool:
        """Whether an alert stays on this machine altogether: heard only on kinds whose alerts
        don't leave until confirmed (``silent``). Heard on broadcast too, it leaves, without
        words (``quotes``)."""
        stations = alert.get("stations") or ()
        if stations and all(s in self.room for s in stations):
            return True
        classes = self.heard_as(alert)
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
        classes = self.heard_as(alert)
        heard_on = alert.get("stations") or ()
        if any(c in self.silent for c in classes) or any(s in self.room for s in heard_on):
            hides = self.hides(alert)
            return {
                **redact_alert(alert),
                "privacy": [c for c in classes if c not in self.silent],
                "stations": [s for s in heard_on if s not in hides],
            }
        return alert if self.quotes(alert) else redact_alert(alert)


def exports(stations: Iterable[Station]) -> Exports:
    """``Snapshot.exports`` (radio/policies.py), by the process's tables."""
    return _now().exports(stations)


def given_to(stations: Iterable[Station], kinds: Collection[str]) -> Exports:
    """``Snapshot.given_to`` (radio/policies.py), by the process's tables."""
    return _now().given_to(stations, kinds)


def may_go_online(station: Station) -> bool:
    """``Snapshot.may_go_online`` (radio/policies.py), by the process's tables."""
    return _now().may_go_online(station)


def online_exports(stations: Iterable[Station]) -> Exports:
    """``Snapshot.online_exports`` (radio/policies.py), by the process's tables."""
    return _now().online_exports(stations)


def narrower(a: Exports | None, b: Exports | None) -> Exports | None:
    """What both let through (None lets everything through)."""
    if a is None or b is None:
        return b if a is None else a
    return Exports(
        a.stations & b.stations,
        a.classes & b.classes,
        kinds=a.kinds | b.kinds,
        unsaid=a.unsaid | b.unsaid,
        kinds_said_from=SaidFrom(*map(max, a.kinds_said_from, b.kinds_said_from)),
        room=a.room | b.room,
    )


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
    # "ssb": its voice is mostly single sideband, which isn't demodulated (``SSB_NOTE``)
    voice: str | None = None
    gain_db: float | None = None  # a receiver's gain there that doesn't clip, as measured
    # "open": listening by hand starts with the squelch open, hiss and all (``HEAR_OPEN_DB``);
    # None: automatic
    hear_squelch: str | None = None

    @property
    def note(self) -> str | None:
        """What a person listening here should know first: ``SSB_NOTE`` where voice is single
        sideband."""
        return SSB_NOTE if self.voice == "ssb" else None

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

    def _reach_note(self, reaches: Mapping[str, Tuner] | None) -> str:
        """Why no receiver here reaches all of the band, said of the band: what kind of
        receiver does, and which here haven't said their tuner yet (``Tuner.known``)."""
        from wavescribe.radio.words import joined, receiver_name, sentence

        none = "none here does" if reaches else "none is set up here"
        if self.start_hz < R82XX.span[0]:
            reaches_what = (
                "medium wave and shortwave" if self.id in UNOFFERED_BANDS else "shortwave"
            )
            what = (
                f"{self.name} needs a receiver that reaches {reaches_what}, such as an RTL-SDR "
                f"Blog V4, and {none}"
            )
        else:  # past the top, or a tuner's gap
            what = f"No receiver here tunes all of {self.name}"
        quiet = [rid for rid, t in (reaches or {}).items() if not t.known]
        if quiet:
            one = len(quiet) == 1
            names = joined([f"Receiver {receiver_name(r)}" for r in quiet])
            said = (
                "hasn't said which tuner it has" if one else "haven't said which tuners they have"
            )
            what += f" ({names} {said} yet: a check of the setup reads it)"
        return sentence(what)

    def label(self, hz: float) -> str:
        n = self.channel_number(hz)
        return f"{self.name}, channel {n}" if n else self.name

    def to_dict(self, reaches: Mapping[str, Tuner] | None = None) -> dict[str, object]:
        """The band for the page and the API. ``reaches``: the receivers here, by id, each with
        its tuner's reach (``sources.sdr.reach``). ``tunable``: some receiver here reaches all
        of it (``tunable_by``: which, by id); with no receiver here, whether one taken to be an
        R820T would. ``reach_note``: why none does, said of the band; None when one does.
        ``note``: what a listener should know first (single sideband). ``finds_note``: why a
        scan offers nothing found there (medium wave, ``MW_NOTE``); None elsewhere.
        ``auto_note``: what leaving the language to be detected does there (below 30 MHz,
        ``AUTO_NOTE``); None elsewhere."""
        by = [rid for rid, t in (reaches or {}).items() if t.holds(self.start_hz, self.stop_hz)]
        tunable = bool(by) if reaches else NOT_KNOWN.holds(self.start_hz, self.stop_hz)
        return {
            "id": self.id,
            "name": self.name,
            "start_mhz": self.start_hz / 1e6,
            "tunable": tunable,
            "tunable_by": by,
            "reach_note": None if tunable else self._reach_note(reaches),
            "finds_note": MW_NOTE if self.id in UNOFFERED_BANDS else None,
            "auto_note": AUTO_NOTE if self.stop_hz <= AUTO_NOTE_BELOW_HZ else None,
            "stop_mhz": self.stop_hz / 1e6,
            "mode": self.mode,
            "privacy": self.privacy,
            "step_khz": self.step_hz / 1e3 if self.step_hz else None,
            "channel_khz": self.channel_hz / 1e3 if self.channel_hz else None,
            "channels_mhz": [c / 1e6 for c in self.channels],
            "regions": list(self.regions),
            "group": self.group,
            "voice": self.voice,
            "note": self.note,
            "gain_db": self.gain_db,
        }


def _mhz(x: float) -> int:
    return round(x * 1e6)


@dataclass(frozen=True)
class Group:
    """A handful of bands a person thinks of together ("Aircraft"), for looking around."""

    id: str
    name: str


def through_hf(switch_hz: int | None, lo_hz: float, hi_hz: float) -> bool:
    """Whether a receiver whose upconverter is switched in below ``switch_hz`` (None: it has
    none, ``Tuner.switch_hz``) takes ``lo_hz`` to ``hi_hz`` in through it, by the middle of the
    range: a window, on one side of the switch, wholly; a scan across the switch runs at one
    gain, that of the side most of its range lies on."""
    return switch_hz is not None and (lo_hz + hi_hz) / 2 < switch_hz


def gain_at(
    gain_db: float,
    lo_hz: float,
    hi_hz: float,
    given_db: float | None = None,
    switch_hz: int | None = None,
) -> tuple[float, str | None]:
    """The gain to take in ``lo_hz`` to ``hi_hz`` at, for a receiver whose own gain is
    ``gain_db`` and whose upconverter is switched in below ``switch_hz`` (None: it has none),
    and why it is lower (``GAIN_CAPPED``) or None. Through its upconverter (``through_hf``):
    the gain the person gave there (``given_db``), else the lower of its own and the lowest
    ``gain_db`` of the bands it takes in (of every band below 30 MHz where it takes in none).
    Anywhere else its own gain, as at 27 MHz on a receiver without an upconverter, or on a V4
    tuned from 28.8 MHz up."""
    if not through_hf(switch_hz, lo_hz, hi_hz):
        return gain_db, None
    if given_db is not None:
        return given_db, None
    measured = [b for b in bands() if b.gain_db is not None]
    caps = [b.gain_db for b in measured if b.start_hz < hi_hz and b.stop_hz > lo_hz] or [
        b.gain_db for b in measured if b.stop_hz <= GAIN_CAP_BELOW_HZ
    ]
    cap = min((c for c in caps if c is not None), default=gain_db)
    return (cap, GAIN_CAPPED) if cap < gain_db else (gain_db, None)


def switch_of(serial: str) -> int | None:
    """Where receiver ``serial``'s upconverter is switched in, as its dongle said
    (radio/tuners.py ``reach``), or None: it has none, or hasn't said."""
    from wavescribe.radio.tuners import reach  # here: tuners.py builds on this module

    return reach(serial).switch_hz


def takes_hf(c: SdrDevice) -> bool:
    """Whether a receiver tuned as ``c`` (a ``config.SdrDevice``) takes its window in through
    its upconverter (``through_hf``), where its gain given there (``hf_gain_db``) applies
    (``gain_at``)."""
    half = c.sample_rate / 2
    return through_hf(switch_of(c.serial), c.center_hz - half, c.center_hz + half)


def given_gain(c: SdrDevice) -> float | None:
    """The gain given for where a receiver tuned as ``c`` is: through its upconverter its
    ``hf_gain_db`` (None: none given there), else its own."""
    return c.hf_gain_db if takes_hf(c) else c.gain_db


def device_gain(c: SdrDevice, lowered_db: float | None = None) -> tuple[float, str | None]:
    """The gain a receiver tuned as ``c`` (a ``config.SdrDevice``) runs at, and why it is
    lower than its own (``gain_at``): its tuner and what its window takes in decide.
    ``lowered_db``: the gain it stepped down to by itself there, overloading
    (``GAIN_LOWERED``), which only a window taken in through its upconverter with no gain given
    there (``hf_gain_db``) runs at. An open dongle's is read through its
    ``RtlSdrDevice.gain_now`` (sources/sdr.py), which hands in the step it took, and a
    receiver's by its tuning alone through ``sdr.gain_now(c)``, which finds the dongle open
    there."""
    if lowered_db is not None and c.hf_gain_db is None and takes_hf(c):
        return lowered_db, GAIN_LOWERED
    half = c.sample_rate / 2
    lo, hi = c.center_hz - half, c.center_hz + half
    return gain_at(c.gain_db, lo, hi, c.hf_gain_db, switch_of(c.serial))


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
        if b.get("voice") not in (None, "ssb"):
            raise ValueError(f"{path}: band {b['id']}: unknown voice {b.get('voice')!r}")
        if b.get("hear_squelch") not in (None, "open"):
            raise ValueError(
                f"{path}: band {b['id']}: unknown hear_squelch {b.get('hear_squelch')!r}"
            )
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
                voice=b.get("voice"),
                gain_db=b.get("gain_db"),
                hear_squelch=b.get("hear_squelch"),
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


def note_at(hz: float, region: str) -> str | None:
    """What a person listening at ``hz`` should know first (``Band.note``): where voice is single
    sideband, that it isn't demodulated."""
    band = lookup(hz, region)
    return band.note if band is not None else None


def hear_squelch_db(band: Band | None, mode: str) -> float | None:
    """The squelch listening by hand (Hear it, the hand tuner) starts with where the person
    chose none: open (``HEAR_OPEN_DB``) on a band whose ``hear_squelch`` is "open", where an
    ordinary radio plays hiss; else automatic (None). Broadcast FM has none."""
    opened = mode != "wfm" and band is not None and band.hear_squelch == "open"
    return HEAR_OPEN_DB if opened else None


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
        if b.start_hz < hz + half and hz - half < b.stop_hz and listed_after(b.privacy, own)
    ]
    if not reached:
        return band
    worst = max(reached, key=lambda b: (PRIVACY.index(b.privacy), -b.width_hz))
    return replace(band, privacy=worst.privacy) if band is not None else worst


def _lookup_auto(hz: float, width_hz: float | None = None) -> Band | None:
    """The locale's band (its raster, mode and name), with the strictest class of any region.
    FM broadcast in the locale's region stays broadcast: Japan doesn't list 95-108 MHz, and FM
    elsewhere mustn't become private because of it. Other broadcast (US weather radio) doesn't:
    its frequencies are land mobile and marine elsewhere."""
    base = lookup(hz, default_region(), width_hz)
    strictest = reduce(stricter_kind, (privacy_of(hz, r, width_hz) for r in REGIONS))
    fm = base is not None and base.privacy == "broadcast" and base.mode == "wfm"
    if base is not None and (base.privacy == strictest or (fm and strictest != "digital")):
        return base
    # Open radio another region has there doesn't replace the locale's own band: 7.2 to 7.3 MHz
    # is 41 m broadcast in Europe and 40 m amateur in the Americas.
    if base is not None and strictest in OPEN_CLASSES:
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
    is (``kinds_over``), by ``stricter_kind``: a range reaching private and digital radio is
    private radio's."""
    worst, where = None, round((lo_hz + hi_hz) / 2)
    for kind, at in kinds_over(lo_hz, hi_hz, region, reach_hz):
        if worst is None or (kind != worst and stricter_kind(kind, worst) == kind):
            worst, where = kind, at
    return worst or "private", where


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
    loc = mac.global_setting("AppleLocale").strip()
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
