# SPDX-License-Identifier: Apache-2.0
"""Stations you can add from here: after a look around, or later from everything heard, which
finds the receivers plugged in here can write at once, and a plan for them
(``GET /api/manage/radio/plan``; ``POST`` adds a choice).

A find is a frequency of the heard list (radio/catalog.py). Everything that proposes stations
(this plan and its *Start with these*, ``radio plan`` and its ``--add``, v1's follow, a headless
set-up through them) asks one question, the page's own rule: radio/offers.py's ``add`` for the
find's kind (a kind no band plan has counts as private):
- ruled out by a fact (digital radio's finds are in the heard list, but nothing decodes digital
  radio): never listed, counted or proposed, and adding one is refused with that fact (``fact``);
- waiting for a confirmation not given (``listen``, radio/confirmations.py): counted with what
  it waits for (``asks_first``: ``after``), nothing of them named, never ticked, never started
  (``acknowledge``);
- open, or opened by the person's confirmation: listed, and proposed like any other, except that
  private radio (``NEVER_TICKED``) is never ticked for the person: they tick it themselves.

The plan places the receivers free to move as radio/cover.py places them: the fewest windows,
a centre for each, the antenna that suits them first. Free to move: writing no station, not
covering for another, not tuned by hand, not under the ear, not set aside, not held by a scan
or another program, and not kept for looking around (``role = "look"``); a look's own count as
free, since it lets them go when it ends. A receiver writing kept stations stays where it is,
and a find inside its window is written there with no move: a plan never moves a receiver that
writes a kept station.

The proposal (``RULE``): talk first, then the stations that send no programme type, then music,
the strongest first within each; as many as the free receivers' windows hold, and no more than
this Mac writes at once where that was measured (``App.capacity``). It never proposes a weak find
(heard less than ``WEAK_DB`` over its noise), a find that may not be added now or of private
radio (above), or the same
programme heard more strongly on another frequency (the same programme identification, or the
same name where none was sent).

What isn't in the plan says why: it fits too (``choose`` with nothing given up), it fits in
place of a window's finds (``choose`` with ``instead_of``), or not with this setup, for one
reason (``not``): another receiver is needed, no receiver here tunes it, it is too weak to
write reliably, this Mac writes no more at once, or it is the same programme as another find.

``keep`` follows a choice. It plans again from what is here now (a placement it is sent is never
trusted, and with ``plan`` it refuses, code ``changed``, when the plan is no longer the one the
person saw), moves each window's receiver, and adds each find as a station on any receiver, as
a tune does (``RadioService.tune``), with the same refusals: a kind of radio that asks first
only with its confirmation in the request, never by itself, and a tune's own refusals. It
answers what started, what waits and what wasn't added. Every level of every answer has
``words`` a page shows as they are.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from wavescribe.radio import bandplan, kinds, offers
from wavescribe.radio.bandplan import mhz_text
from wavescribe.radio.catalog import heard_order
from wavescribe.radio.cover import (
    ANTENNA_UNSUITED,
    NO_ANTENNA,
    OUT_OF_RANGE,
    WEAK_DB,
    AntennaRanges,
    Placement,
    cover,
    feasible,
)
from wavescribe.radio.kinds import name as kind_name  # ``kinds`` names what a caller is given
from wavescribe.radio.words import A_STATION, joined, receiver_name

RULE = (
    "Talk first, then stations that don't say what they send, then music; the strongest "
    "first; as many as your free receivers can hold."
)
STRONG_DB = 25.0  # a find this far over its noise is strong; under WEAK_DB, weak
SAME_STATION_HZ = 50_000  # a kept FM station this close to a find is that find
SAME_CHANNEL_HZ = 6_000  # and a narrow one, as Keep matches a frequency to the heard list
NAMED = 3  # finds named in one sentence; the rest counted ("and 4 more")
NONE = "none"  # ``finds=none``: nothing chosen, as against no ``finds`` (the proposal)
AUTO = "auto"  # a station's language told apart by itself
# A kept find's station just after it was made (``keep``).
RUNNING, STARTING, WAITING = "running", "starting", "waiting"

# Why a find isn't in the plan (``not``).
NEEDS_RECEIVER = "needs_receiver"  # another receiver would follow it
# What the plan says when nothing was found: before any look around, and after one.
NOTHING_YET = "Nothing found yet: a look around finds what's on the air near you."
NOTHING_IN_LOOK = "Nothing found in the last look around."
NOTHING_TO_ADD = "Nothing found that can be added as a station."
# Where what was found comes from, when it isn't the last look around.
FROM_HEARD = "No look around has run since Wavescribe started, so this is everything heard so far."
FROM_ALL = "This is everything heard so far, not only the last look around."
OUT_OF_REACH = "out_of_reach"  # no receiver here tunes it
WEAK = "weak"  # too weak to write reliably
MAC_LIMIT = "mac_limit"  # this Mac writes no more at once (measured)
SAME_PROGRAMME = "same_programme"  # the same programme, heard more strongly elsewhere
# A receiver that could follow it heard nothing there in the look around: its antenna, likely.
HEARD_NOTHING = "heard_nothing"
REASONS = (NEEDS_RECEIVER, OUT_OF_REACH, WEAK, MAC_LIMIT, SAME_PROGRAMME, HEARD_NOTHING)

# Programme types (RDS PTY) that mean talk or music in Europe's table and in North America's
# (RBDS) alike (27 and 28, music in Europe's, are unused in North America's), and those that do
# so only in Europe's: in ITU region 2 only the first count.
TALK = frozenset({1, 2, 3, 4, 20, 21, 22, 29, 30, 31})
MUSIC = frozenset({10, 11, 12, 13, 14, 15, 25, 26, 27, 28})
TALK_EUROPE = frozenset({5, 6, 7, 8, 9, 16, 17, 18, 19, 23})
MUSIC_EUROPE = frozenset({24})
_KIND_ORDER = {"talk": 0, None: 1, "music": 2}


def kind(pty: int | None, region: str) -> str | None:
    """``talk`` or ``music`` from a programme type, where the region's table says so; else None
    (none sent, or a type that means one thing in Europe and another in North America)."""
    if not pty:
        return None
    europe = region != "2"
    if pty in TALK or (europe and pty in TALK_EUROPE):
        return "talk"
    if pty in MUSIC or (europe and pty in MUSIC_EUROPE):
        return "music"
    return None


def asks_first(cls: str) -> bool:
    """Whether listening to this kind of radio asks first (a kind no band plan has: as private)."""
    from wavescribe.radio import confirmations

    return cls not in bandplan.POLICIES or confirmations.asks(cls, "listen")


def may_listen(cls: str) -> bool:
    """Whether finds of this kind of radio are named (the marks, the history): a kind that asks
    first only once the person has confirmed listening to it (radio/confirmations.py). Digital
    radio's are named too; whether a find may be added is ``may_add``."""
    from wavescribe.radio import confirmations

    return not asks_first(cls) or confirmations.confirmed(cls, "listen")


def ruled_out(cls: str) -> str | None:
    """The fact that keeps finds of this kind of radio from being added as stations, whatever
    is confirmed (digital radio: nothing decodes it), or None: radio/offers.py's ``add``."""
    return offers.offer(cls, "add")["fact"]


def addable(cls: str) -> bool:
    """Whether finds of this kind of radio can be added as stations at all (no fact rules it
    out): only those are listed, counted or proposed by the plan."""
    return ruled_out(cls) is None


def may_add(cls: str) -> bool:
    """Whether a find of this kind of radio may be added now: radio/offers.py's ``add``, the
    rule the page reads (open, or open once listening is confirmed)."""
    return bool(offers.offer(cls, "add")["now"])


@dataclass(frozen=True)
class Find:
    """A frequency of the heard list, as the plan needs it. ``same_as``: the find heard more
    strongly with the same programme."""

    id: str
    freq_hz: int
    mode: str = "wfm"
    privacy: str = "broadcast"
    band: str | None = None
    group: str | None = None
    name: str | None = None
    pi: str | None = None
    pty: int | None = None
    pty_name: str | None = None
    kind: str | None = None
    snr_db: float | None = None
    level_db: float | None = None
    same_as: str | None = None
    listen_first: bool = False  # a signal below 30 MHz, not a station until heard
    sidebands: bool = False  # something seen beside its carrier: higher in the list
    note: str | None = None  # with listen_first: what was seen, and to listen to it
    wide: bool = False  # as wide as the detector notes a wide signal

    @property
    def weak(self) -> bool:
        return self.snr_db is not None and self.snr_db < WEAK_DB

    @property
    def strength(self) -> str | None:
        if self.snr_db is None:
            return None
        return "weak" if self.weak else "strong" if self.snr_db >= STRONG_DB else "fair"

    @property
    def said(self) -> str:
        return self.name or f"{mhz_text(self.freq_hz / 1e6)} MHz"

    @property
    def mhz(self) -> str:
        return f"{mhz_text(self.freq_hz / 1e6)} MHz"

    def kept(self):  # -> writer.Kept
        from wavescribe.radio.writer import Kept

        return Kept(
            self.id,
            (self.freq_hz,),
            self.mode,
            privacy=self.privacy,
            strength_db=self.level_db,
            snr_db=self.snr_db,
        )

    def row(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "freq_hz": self.freq_hz,
            "mhz": round(self.freq_hz / 1e6, 6),
            "band": self.band,
            "group": self.group,
            "class": self.privacy,
            "mode": self.mode,
            "name": self.name,
            "kind": self.kind,
            "pty_name": self.pty_name,
            "snr_db": self.snr_db,
            "strength": self.strength,
            "same_as": self.same_as,
            "asks_first": asks_first(self.privacy),
            "listen_first": self.listen_first,
            "note": self.note,
            "hear_note": offers.hear_note(self.privacy, wide=self.wide, fm=self.mode == "wfm"),
        }

    @property
    def order(self) -> tuple[bool, int]:
        """Where it stands in a list (``catalog.heard_order``)."""
        return heard_order(
            {
                "freq_hz": self.freq_hz,
                "listen_first": self.listen_first,
                "sidebands": self.sidebands,
            }
        )


def finds_of(entries: Iterable[Mapping[str, Any]], region: str) -> list[Find]:
    """The heard list's entries as finds in its order (``catalog.heard_order``: lowest first,
    but among the signals on medium wave and shortwave those with sidebands first), each
    programme heard on several frequencies pointing at the one heard most strongly
    (``same_as``)."""
    out = []
    for e in entries:
        rds = e.get("rds") or {}
        band = e.get("band")
        group = bandplan.band_group(band)
        pty = rds.get("pty") if isinstance(rds.get("pty"), int) else None
        out.append(
            Find(
                str(e["freq_hz"]),
                int(e["freq_hz"]),
                e.get("mode") or "nfm",
                e.get("privacy") or "private",
                band,
                group,
                e.get("user_name") or e.get("name") or rds.get("ps") or None,
                rds.get("pi"),
                pty,
                rds.get("pty_name"),
                kind(pty, region),
                e.get("snr_db"),
                e.get("level_db"),
                listen_first=bool(e.get("listen_first")),
                sidebands=bool(e.get("sidebands")),
                note=e.get("note") if e.get("listen_first") else None,
                wide=bool(e.get("wide")),
            )
        )
    best: dict[tuple[str, str], Find] = {}
    for f in sorted(out, key=lambda f: -(f.snr_db if f.snr_db is not None else -math.inf)):
        key = ("pi", f.pi) if f.pi else ("name", f.name) if f.name and f.mode == "wfm" else None
        if key is not None:
            best.setdefault(key, f)
    same = {}
    for f in out:
        key = ("pi", f.pi) if f.pi else ("name", f.name) if f.name and f.mode == "wfm" else None
        if key is not None and best[key].id != f.id:
            same[f.id] = best[key].id
    return sorted((replace(f, same_as=same.get(f.id)) for f in out), key=lambda f: f.order)


@dataclass(frozen=True)
class Setup:
    """What the plan places with: the receivers it may use (free ones, and those writing kept
    stations, which stay), the kept stations, the receivers' antennas, the signals heard (for
    saying when a find shares a window with a much stronger one), ``room``: how many more
    stations this Mac writes at once (None: not measured, nothing capped), and ``deaf``: the
    stretches each free receiver heard nothing on in the look around (lowest and highest Hz),
    which the plan never gives it (they are cut from its ``tunes``)."""

    receivers: Sequence[Any]  # writer.Receiver
    kept: Sequence[Any] = ()  # writer.Kept
    writing: frozenset[str] = frozenset()  # receivers writing kept stations
    antennas: Mapping[str, AntennaRanges | None] | None = None
    others: Sequence[tuple[int, float]] = ()
    room: int | None = None
    deaf: Mapping[str, Sequence[tuple[int, int]]] = field(default_factory=dict)

    def deaf_at(self, f: Find) -> list[str]:
        """The free receivers that heard nothing where ``f`` is, in the look around."""
        return sorted(
            r for r, spans in self.deaf.items() if any(lo <= f.freq_hz <= hi for lo, hi in spans)
        )

    def cover(self, finds: Sequence[Find]):  # -> cover.Cover
        return cover(
            [f.kept() for f in finds],
            self.receivers,
            kept=self.kept,
            others=self.others,
            antennas=self.antennas,
        )

    def reaches(self, f: Find) -> bool:
        k = f.kept()
        return any(feasible(k, r) for r in self.receivers)


def _rank(f: Find) -> tuple[int, bool, float, int]:
    return (
        _KIND_ORDER[f.kind],
        f.listen_first and not f.sidebands,
        -(f.snr_db if f.snr_db is not None else -math.inf),
        f.freq_hz,
    )


# Kinds of radio never ticked for the person, even where they may be added: they tick them
# themselves (no pre-tick and no nudge for private or digital radio).
NEVER_TICKED = ("private", "digital")


def _kind(cls: str) -> str:
    """The kind of radio a find is treated as: a kind no band plan has, as private."""
    return cls if cls in bandplan.POLICIES else "private"


def proposable(f: Find) -> bool:
    """Proposed unasked (ticked for the person): a find that may be added now (``may_add``), of
    a kind ticked for them (not ``NEVER_TICKED``; a kind no band plan has counts as private),
    not weak, not a signal on medium wave or shortwave nobody has listened to yet, and not the
    same programme as a stronger find."""
    kind = _kind(f.privacy)
    return (
        may_add(kind)
        and kind not in NEVER_TICKED
        and not f.weak
        and not f.listen_first
        and f.same_as is None
    )


def propose(finds: Sequence[Find], setup: Setup) -> list[str]:
    """The default choice (``RULE``): in its order, each find that still lets every one chosen
    be written, while this Mac has room."""
    chosen: list[Find] = []
    for f in sorted((f for f in finds if proposable(f)), key=_rank):
        if setup.room is not None and len(chosen) >= setup.room:
            break
        if not setup.cover([*chosen, f]).unplaced:
            chosen.append(f)
    return [f.id for f in chosen]


@dataclass(frozen=True)
class Plan:
    windows: list[Placement]
    now: list[str]  # the finds chosen that are written with it, in the order chosen
    choose: dict[str, list[str]]  # a find not chosen that fits -> the finds it would replace
    not_: dict[str, str]  # a find not in it -> why (``REASONS``)
    more: list[list[str]]  # the windows more receivers like these would add, each one's finds


def plan(finds: Sequence[Find], chosen: Sequence[str], setup: Setup) -> Plan:
    """The windows for ``chosen`` (find ids, in the order chosen), and what every other find
    would take."""
    by_id = {f.id: f for f in finds}
    ticked = [by_id[i] for i in dict.fromkeys(chosen) if i in by_id]
    not_: dict[str, str] = {}
    if setup.room is not None and len(ticked) > setup.room:
        not_ |= dict.fromkeys((f.id for f in ticked[setup.room :]), MAC_LIMIT)
        ticked = ticked[: setup.room]
    c = setup.cover(ticked)
    for i, why in c.unplaced.items():
        not_[i] = OUT_OF_REACH if why == OUT_OF_RANGE else NEEDS_RECEIVER
        if setup.deaf_at(by_id[i]):
            not_[i] = HEARD_NOTHING
    written = {i for p in c.placements for i in p.channels}
    placed = [f for f in ticked if f.id in written]
    choose: dict[str, list[str]] = {}
    for f in finds:
        if f.id in written or f.id in not_:
            continue
        why = _why_not(f, placed, c.placements, setup)
        if why in (OUT_OF_REACH, NEEDS_RECEIVER) and setup.deaf_at(f):
            why = HEARD_NOTHING
        if isinstance(why, str):
            not_[f.id] = why
        else:
            choose[f.id] = why
    wanted = sorted((f for f in finds if proposable(f) and setup.reaches(f)), key=_rank)
    return Plan(c.placements, [f.id for f in placed], choose, not_, _more(wanted, setup))


def _why_not(
    f: Find, placed: list[Find], windows: Sequence[Placement], setup: Setup
) -> str | list[str]:
    """Why ``f`` isn't written with ``placed``: a reason, or the finds it would replace (none:
    it fits too)."""
    if f.same_as is not None:
        return SAME_PROGRAMME
    if not setup.reaches(f):
        return OUT_OF_REACH
    if f.weak:
        return WEAK
    if setup.room is not None and len(placed) >= setup.room:
        return MAC_LIMIT
    if not setup.cover([*placed, f]).unplaced:
        return []
    swaps = []
    for p in windows:
        if not p.moves:
            continue
        rest = [g for g in placed if g.id not in p.channels]
        if not setup.cover([*rest, f]).unplaced:
            swaps.append(p.channels)
    return min(swaps, key=len) if swaps else NEEDS_RECEIVER


def _more(wanted: Sequence[Find], setup: Setup) -> list[list[str]]:
    """The windows that receivers like these, as many more as it takes, would add for
    ``wanted``: each one's finds, the first the one more receiver would follow."""
    from wavescribe.radio.writer import Receiver

    if not wanted:
        return []
    like = setup.receivers[0] if setup.receivers else Receiver("", 100_000_000)
    extra = [
        Receiver(
            f"+{n}",
            like.center_hz,
            like.sample_rate,
            tunes=like.tunes,
            since=math.inf,
            switch_hz=like.switch_hz,
        )
        for n in range(1, len(wanted) + 1)
    ]
    more = replace(setup, receivers=[*setup.receivers, *extra], antennas=None)
    if setup.antennas is not None:  # those with an antenna first; the extra have none
        more = replace(
            more, antennas={**setup.antennas, **dict.fromkeys((r.id for r in extra), None)}
        )
    return [p.channels for p in more.cover(list(wanted)).placements if p.receiver.startswith("+")]


# -- words ------------------------------------------------------------------------------------


def names(fs: Sequence[Find]) -> str:
    said = [f.said for f in fs]
    if len(said) > NAMED + 1:
        said = [*said[:NAMED], f"{len(said) - NAMED} more"]
    return joined(said)


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def window_words(p: Placement, by_id: Mapping[str, Find], writing: frozenset[str]) -> str:
    r = receiver_name(p.receiver)
    fs = [by_id[i] for i in p.channels]
    if p.moves:
        return f"Receiver {r} moves to {mhz_text(p.centre_hz / 1e6)} MHz to write {names(fs)}."
    if p.receiver in writing:
        return f"Receiver {r} writes {names(fs)} too, where it is, beside its stations."
    return f"Receiver {r} writes {names(fs)} where it is."


def window_note(p: Placement, by_id: Mapping[str, Find]) -> str | None:
    """What makes a window worse than it might be, in words, or None."""
    said = []
    r = receiver_name(p.receiver)
    if p.reason == NO_ANTENNA:
        said.append(
            f"No antenna is set for receiver {r} in My setup, so how well it suits "
            "these isn't known."
        )
    elif p.reason == ANTENNA_UNSUITED:
        better = f": receiver {receiver_name(p.better)}'s is, and it is busy" if p.better else ""
        said.append(f"Receiver {r}'s antenna isn't made for these frequencies{better}.")
    if p.weak:
        fs = [by_id[i] for i in p.weak]
        said.append(f"{names(fs)} {'comes' if len(fs) == 1 else 'come'} in weakly.")
    if p.outshone:
        fs = [by_id[i] for i in p.outshone]
        said.append(
            f"{names(fs)} {'shares' if len(fs) == 1 else 'share'} the window with a "
            "much stronger signal, which may drown it out."
        )
    return " ".join(said) or None


def not_words(
    f: Find,
    why: str,
    by_id: Mapping[str, Find],
    free: int,
    capacity: Mapping[str, Any],
    deaf: Sequence[str] = (),
) -> tuple[str, str | None]:
    """Why a find isn't in the plan, and what would change that (None: nothing to do).
    ``deaf``: the free receivers that heard nothing where it is (``HEARD_NOTHING``)."""
    if why == HEARD_NOTHING and deaf:
        return deaf_words(deaf), "Once it hears stations there, look around again."
    if why == SAME_PROGRAMME and f.same_as in by_id:
        other = by_id[f.same_as]
        return (
            f"The same programme as {other.said} on {other.mhz}, heard more strongly there.",
            None,
        )
    if why == OUT_OF_REACH:
        return (
            f"Out of reach: no receiver here tunes {f.mhz}.",
            "A receiver whose tuner reaches it would let you add it.",
        )
    if why == WEAK:
        heard = f": heard {f.snr_db:.0f} dB over the noise" if f.snr_db is not None else ""
        return (
            f"Too weak to write reliably{heard}.",
            "A better antenna, or the same one higher up or outdoors, may bring it in.",
        )
    if why == MAC_LIMIT:
        n = capacity.get("write_max")
        return (
            f"This Mac writes {n} stations at once, as measured, and that many are "
            "chosen or running.",
            "Untick another, or stop a station.",
        )
    if not free:
        return (
            "No receiver is free: each one writes stations or is busy.",
            "Another receiver would let you add it.",
        )
    return (
        "No receiver left: the free ones are placed for the others, too far away on the "
        "dial to hear it too.",
        "Another receiver would let you add it, or untick others.",
    )


def deaf_words(receivers: Sequence[str]) -> str:
    """ "C heard nothing here: check its antenna." for the receivers given."""
    who = joined([receiver_name(r) for r in receivers])
    its = "its antenna" if len(receivers) == 1 else "their antennas"
    return f"{who} heard nothing here in the look around: check {its}."


def choose_words(instead: Sequence[Find]) -> str:
    if not instead:
        return "Fits too: tick it to add it as well."
    return f"Instead of {names(instead)}: too far apart on the dial for one receiver."


def plan_id(p: Plan) -> str:
    """The plan as the person saw it, for ``keep``'s ``plan``: what moves where, and what is
    written."""
    seen = [[w.receiver, w.centre_hz, w.moves] for w in p.windows], sorted(p.now)
    return hashlib.sha1(json.dumps(seen).encode()).hexdigest()[:12]


def answer(
    finds: Sequence[Find],
    p: Plan,
    setup: Setup,
    *,
    free: int,
    capacity: Mapping[str, Any],
    chosen: Sequence[str] | None,
) -> dict[str, Any]:
    """The plan with words at every level: what the page shows first (``words``, ``start``),
    and the detail beneath (``windows``, ``choose``, ``not``, ``capacity``)."""
    by_id = {f.id: f for f in finds}
    windows = [
        {
            "receiver": w.receiver,
            "centre_mhz": round(w.centre_hz / 1e6, 6),
            "moves": w.moves,
            "finds": list(w.channels),
            "antenna": w.reason,
            "better": w.better,
            "weak": list(w.weak),
            "outshone": list(w.outshone),
            "words": window_words(w, by_id, setup.writing),
            "note": window_note(w, by_id),
        }
        for w in p.windows
    ]
    choose = [
        {
            "find": i,
            "instead_of": list(ids),
            "ticked": False,
            "words": choose_words([by_id[x] for x in ids]),
        }
        for i, ids in p.choose.items()
    ]
    not_ = []
    for i, why in p.not_.items():
        said, fix = not_words(by_id[i], why, by_id, free, capacity, setup.deaf_at(by_id[i]))
        not_.append(
            {
                "find": i,
                "reason": why,
                "ticked": chosen is not None and i in chosen,
                "words": said,
                "fix": fix,
            }
        )
    now = [by_id[i] for i in p.now]
    moving = [w for w in p.windows if w.moves]
    if now:
        how = (
            f", moving {joined([f'receiver {receiver_name(w.receiver)}' for w in moving])}"
            if moving
            else ", with no receiver moving"
        )
        said = f"You can add {names(now)} now{how}."
    elif not finds:
        said = "Nothing found to add yet."
    else:
        said = "Nothing more can be added with these receivers now."
    return {
        "rule": RULE,
        "id": plan_id(p),
        "words": said,
        "start": f"Start with these ({len(now)})" if now else None,
        "now": list(p.now),
        "windows": windows,
        "choose": choose,
        "not": not_,
        "more": p.more,
    }


def _up_to(capacity: Mapping[str, Any], job: str) -> str | None:
    """ "up to 6" (more didn't keep up), "at least 14" (not measured higher), or None."""
    if capacity.get(f"{job}_max") is not None:
        return f"up to {capacity[f'{job}_max']}"
    if capacity.get(f"{job}_at_least") is not None:
        return f"at least {capacity[f'{job}_at_least']}"
    return None


def capacity_view(
    setup: Setup,
    p: Plan,
    by_id: Mapping[str, Find],
    *,
    free: Sequence[str],
    capacity: Mapping[str, Any],
    writing: int,
    translating: int,
) -> dict[str, Any]:
    """What else the receivers and this Mac can carry, with words. ``free``: the ids of the
    receivers free to move; one the plan gives finds to is used, whether it moves or not."""
    taken = {w.receiver for w in p.windows}
    deaf = sorted(r for r in setup.deaf if r in free and r not in taken)
    left = [r for r in free if r not in taken and r not in deaf]
    used = len(free) - len(left) - len(deaf)
    short = len(p.more)
    if not short:
        rx = "These receivers can reach everything found that comes in well."
    else:
        first = names([by_id[i] for i in p.more[0]])
        rx = (
            f"One more receiver would also reach {first}."
            if short == 1
            else f"{short} more receivers would reach everything found; one more would also "
            f"reach {first}."
        )
    if capacity.get("measured"):
        t = _up_to(capacity, "translate")
        mac = (
            f"This Mac writes {_up_to(capacity, 'write')} stations at once"
            + (f" and translates {t} of them" if t else "")
            + f", as measured on this kind of Mac; {writing} "
            + ("writes" if writing == 1 else "write")
            + " now."
        )
    else:  # not measured: nothing is capped, and the plan's words say nothing of it
        mac = None
    if deaf:
        rx = f"{rx} {deaf_words(deaf)}"
    return {
        "receivers": {
            "free": len(free),
            "used": used,
            "left_free": len(left),
            "left_free_receivers": [{"receiver": r, "name": receiver_name(r)} for r in left],
            "left_free_words": f"{joined([receiver_name(r) for r in left])} free" if left else None,
            "heard_nothing": [{"receiver": r, "name": receiver_name(r)} for r in deaf],
            "short_by": short,
            "words": rx,
        },
        "mac": {
            **capacity,
            "writing": writing,
            "translating": translating,
            "room": setup.room,
            "words": mac,
        },
    }


# -- the app ----------------------------------------------------------------------------------


def role(app: Any, device_id: str) -> str:
    """What a receiver is for: ``look``, ``stations`` or ``both``, as radio/roles.py keeps it
    (``[radio.receiver.<id>] role``, else its default)."""
    from wavescribe.radio.roles import roles

    found = roles(app).get(device_id)
    return found["role"] if found is not None else "both"


def _looking(app: Any) -> dict[str, Any] | None:
    look = app.radio.look_status()
    running = look is not None and look["phase"] in ("starting", "looking", "waiting")
    return look if running else None


def setup_of(
    app: Any, entries: Sequence[Mapping[str, Any]]
) -> tuple[Setup, list[str], dict[str, Any], int, int]:
    """The setup here now, the receivers free to move (ids), this Mac's capacity, and how many
    stations write and translate now."""
    from wavescribe.admin import antenna_setup
    from wavescribe.settings import home_languages

    keeper, config = app.keeper, app.config
    free = {d.id for d in app.radio.free_for_look(prefer=False)}
    if _looking(app) is not None:
        free |= set(app.radio.look_receivers())
    free -= {d.id for d in config.devices if role(app, d.id) == "look"}
    writing = frozenset(keeper.writing(config).values())
    rs = [
        replace(r, held_by=None) if r.id in free else r
        for r in keeper.receivers(config)
        if r.id in free or r.id in writing
    ]
    antennas = antenna_setup(app).ranges([r.id for r in rs])
    others = [
        (int(e["freq_hz"]), float(e["level_db"])) for e in entries if e.get("level_db") is not None
    ]
    capacity = app.capacity()
    rows = [v for v in app.stations_view() if v.get("running") and v.get("transcribe", True)]
    writes = len(rows)
    translates = sum(bool(v.get("translate", True)) for v in rows)
    _state, home, _source = home_languages(app.settings.get("home") or {}, app.base.defaults)
    rooms = []
    if capacity.get("write_max") is not None:
        rooms.append(capacity["write_max"] - writes)
    if capacity.get("translate_max") is not None and home:
        rooms.append(capacity["translate_max"] - translates)
    room = max(min(rooms), 0) if rooms else None
    deaf = {r: spans for r, spans in _deaf(app).items() if r in free and r not in writing}
    # No centre from which its window would reach there: the stretch, and half a window more.
    rs = [
        replace(
            r,
            tunes=_cut(
                r.tunes,
                [(lo - r.sample_rate // 2, hi + r.sample_rate // 2) for lo, hi in deaf[r.id]],
            ),
        )
        if r.id in deaf
        else r
        for r in rs
    ]
    s = Setup(rs, keeper.kept(config), writing, antennas, others, room, deaf)
    return s, sorted(free), capacity, writes, translates


def _deaf(app: Any) -> dict[str, list[tuple[int, int]]]:
    """The stretches each receiver heard nothing on in this run's look around (its
    ``heard_nothing``: FM broadcast, where stations are always on), lowest and highest Hz."""
    look = app.radio.look_status()
    out: dict[str, list[tuple[int, int]]] = {}
    for run in (look or {}).get("runs") or ():
        if run.get("heard_nothing") and run.get("receiver"):
            span = (round(run["lo_mhz"] * 1e6), round(run["hi_mhz"] * 1e6))
            out.setdefault(run["receiver"], []).append(span)
    return out


def _cut(
    tunes: Sequence[tuple[int, int]], spans: Sequence[tuple[int, int]]
) -> tuple[tuple[int, int], ...]:
    """A tuner's ranges without ``spans``."""
    out = list(tunes)
    for lo, hi in spans:
        out = [
            p for a, b in out for p in ((a, min(b, lo - 1)), (max(a, hi + 1), b)) if p[0] <= p[1]
        ]
    return tuple(out)


def _kept_already(
    app: Any, finds: Sequence[Find], kinds: Collection[str] | None = None
) -> dict[str, dict[str, str]]:
    """The finds a station already keeps: find id -> that station's id and name. For a caller
    given only the kinds of radio ``kinds`` (None: every kind), a station of another kind is
    only "a station", without its id (as ``told_names`` says it)."""
    from wavescribe.radio.keeper import kept_of

    out = {}
    for s in app.config.stations:
        k = kept_of(s, True)
        if k is None or k.whole:
            continue
        for f in finds:
            near = SAME_STATION_HZ if f.mode == "wfm" else SAME_CHANNEL_HZ
            if f.id not in out and any(abs(x - f.freq_hz) <= near for x in k.freqs):
                given = bandplan.kind_given(kinds, s.privacy)
                out[f.id] = {"station": s.id, "name": s.name} if given else {"name": A_STATION}
    return out


def _ids(raw: Any) -> list[str] | None:
    """The finds chosen: None when not given (the proposal), [] for ``none`` (nothing chosen;
    ``,`` says the same), else their ids."""
    if raw is None or raw == "":
        return None
    if (isinstance(raw, str) and raw.strip().lower() == NONE) or raw == [NONE]:
        return []
    if isinstance(raw, str):
        return [x.strip() for x in raw.split(",") if x.strip()]
    if isinstance(raw, list) and all(isinstance(x, (str, int)) for x in raw):
        return [str(x) for x in raw]
    from wavescribe.radio.service import RadioError

    raise RadioError("finds must be a list of find ids, as the plan gives them.", "bad_finds")


def _group_names() -> dict[str, str]:
    return {g.id: g.name for g in bandplan.groups()}


def view(
    app: Any, query: Mapping[str, Any], *, classes: frozenset[str] | None = None
) -> dict[str, Any]:
    """``GET /api/manage/radio/plan``: what was found and the plan for it. From the last look
    around's finds (heard since it started), or everything heard with ``all``, or when there
    was no look since Wavescribe started. ``finds`` (ids) asks the plan for that choice instead
    of the proposal, changing nothing. ``classes``: only finds of these kinds of radio (an API
    token that may be given only some)."""
    radio = app.radio
    region, _ = radio.region()
    look = radio.look_status()
    every = str(query.get("all", "")).lower() in ("1", "true", "yes") or look is None
    entries = [
        e
        for e in radio.catalog.entries()
        if not e.get("missing") and (every or e.get("last_heard", 0) >= look["started"])
    ]
    if classes is not None:
        entries = [e for e in entries if bandplan.kind_given(classes, e.get("privacy"))]
    # A find a fact rules out (digital radio) isn't one to add: no row and no tick, only said
    # (``seen_only``), so the plan doesn't contradict the scale.
    all_finds = finds_of(entries, region)
    every_find = [f for f in all_finds if addable(f.privacy)]
    seen_only: dict[str, int] = {}
    for f in all_finds:
        if not addable(f.privacy):
            seen_only[_kind(f.privacy)] = seen_only.get(_kind(f.privacy), 0) + 1
    kept = _kept_already(app, every_find, classes)
    listed = [f for f in every_find if may_add(f.privacy)]
    rows = [f for f in listed if f.id not in kept]
    setup, free_ids, capacity, writes, translates = setup_of(app, entries)
    free = len(free_ids)
    chosen = _ids(query.get("finds"))
    if chosen is not None:
        known = {f.id for f in rows}
        chosen = [i for i in chosen if i in known]
    p = plan(rows, chosen if chosen is not None else propose(rows, setup), setup)
    by_id = {f.id: f for f in rows}
    out = answer(rows, p, setup, free=free, capacity=capacity, chosen=chosen)
    found = found_view(every_find, listed, kept, _shorts(app, entries, listed, classes))
    found["seen_only"] = [
        {"class": k, "count": n, "fact": ruled_out(k)} for k, n in sorted(seen_only.items())
    ]
    if not all_finds:  # nothing at all: one line, with the way forward
        found["words"] = out["words"] = NOTHING_YET if look is None else NOTHING_IN_LOOK
    elif not every_find:
        found["words"] = NOTHING_TO_ADD
    elif every:  # where the list comes from, when it isn't the last look around's
        found["words"] = f"{FROM_HEARD if look is None else FROM_ALL} {found['words']}"
    found["words"] = " ".join([found["words"], *more_words(found)])
    return {
        "from": "heard" if every else "look",
        "look": None
        if every
        else {
            "started": look["started"],
            "phase": look["phase"],
            "looked": look["looked"],
            "not_looked": look["not_looked"],
        },
        "found": found,
        "plan": out,
        "capacity": capacity_view(
            setup,
            p,
            by_id,
            free=free_ids,
            capacity=capacity,
            writing=writes,
            translating=translates,
        ),
        "words": out["words"],
    }


def found_view(
    every: Sequence[Find],
    listed: Sequence[Find],
    kept: Mapping[str, Mapping[str, str]],
    shorts: Mapping[str, str | None] | None = None,
) -> dict[str, Any]:
    """What was found, grouped as the look's groups are: the finds listed by name, the kept
    ones marked, and the kinds that ask first only counted until they are confirmed."""
    names_of = _group_names()
    shown = {f.id for f in listed}
    groups: dict[str, dict[str, Any]] = {}
    for f in listed:
        g = groups.setdefault(
            f.group or "other",
            {
                "group": f.group or "other",
                "name": names_of.get(f.group or "", "Other"),
                "count": 0,
                "talk": 0,
                "music": 0,
            },
        )
        g["count"] += 1
        if f.kind:
            g[f.kind] += 1
    for g in groups.values():
        parts = [
            x
            for x in (
                g["talk"] and f"{g['talk']} talk",
                g["music"] and f"{g['music']} mostly music",
            )
            if x
        ]
        g["words"] = f"{g['name']}: {g['count']}" + (f" ({joined(parts)})" if parts else "")
    hidden: dict[tuple[str, str], int] = {}
    for f in every:
        if f.id not in shown:
            key = (f.group or "other", _kind(f.privacy))
            hidden[key] = hidden.get(key, 0) + 1
    asks = [
        {
            "group": g,
            "name": names_of.get(g, "Other"),
            "class": cls,
            "count": n,
            "after": "listen",
            "words": f"{names_of.get(g, 'Other')}: {_count(n, 'find')} not shown: "
            f"listening to {kinds.name(cls)} asks you first.",
        }
        for (g, cls), n in sorted(hidden.items())
    ]
    total = len(listed)
    said = (
        f"Found {total}. " + ". ".join(g["words"] for g in groups.values()) + "."
        if total
        else "Nothing found to list."
    )
    return {
        "finds": [
            {**f.row(), "kept": kept.get(f.id), "short": (shorts or {}).get(f.id)} for f in listed
        ],
        "groups": list(groups.values()),
        "asks_first": asks,
        "words": said,
    }


def more_words(found: Mapping[str, Any]) -> list[str]:
    """What the plan doesn't list but the scale shows, a sentence each: finds waiting for a
    confirmation, said as the condition they wait for and where it is asked (never as an
    instruction: that would be a nudge), then those a fact rules out, with the fact. Each kind
    by its one name (``kind_names``' label, inside a sentence)."""
    waiting: dict[str, int] = {}
    for a in found.get("asks_first") or ():
        waiting[a["class"]] = waiting.get(a["class"], 0) + a["count"]
    out = []
    for k, n in sorted(waiting.items()):
        label = kinds.label(k)
        name = label[:1].lower() + label[1:]
        appear = "It appears" if n == 1 else "They appear"
        out.append(
            f"Not shown: {_count(n, 'find')} on {name}. {appear} here once you have "
            f"confirmed listening to {name}, which is asked on its bands on Radio."
        )
    for row in found.get("seen_only") or ():
        what = "digital signal" if row["class"] == "digital" else f"{kinds.name(row['class'])} find"
        out.append(f"Also seen: {_count(row['count'], what)}. {row['fact']}")
    return out


def _shorts(
    app: Any,
    entries: Sequence[Mapping[str, Any]],
    listed: Sequence[Find],
    classes: frozenset[str] | None,
) -> dict[str, str | None]:
    """Each listed find's ``short`` (radio/marking.py ``shorts``), by its id, as a caller
    given ``classes`` (None: every kind) may read it."""
    by_id = {str(e["freq_hz"]): e for e in entries}
    rows = [dict(by_id[f.id]) for f in listed if f.id in by_id]
    shorts = app.marks.shorts(rows, kinds=classes)
    return {str(r["freq_hz"]): x for r, x in zip(rows, shorts, strict=True)}


def keep(  # noqa: C901 - every refusal of following the finds, each with its own code
    app: Any, body: Mapping[str, Any], *, kinds: Collection[str] | None = None
) -> dict[str, Any]:
    """``POST /api/manage/radio/plan``: follow the finds chosen (``finds``), each in the language
    given for it (``languages``: id -> BCP-47; else ``_on_air``); ``acknowledge``, a list of
    kinds of radio that ask first, is the person confirming, as they follow them, that they may
    listen to those kinds (kept for each kind, ``by``: the page or the CLI). Refused as a whole
    while listening is paused (``paused``), while a look around runs (``looking``), for a find
    not heard here (``unknown_find``), and with ``plan`` when the plan changed since
    (``changed``, with the plan as it stands).

    ``kinds``: the kinds of radio the caller may be given (None: every kind). A find of another
    kind is answered as one not heard here, and the plan as it stands holds none; where a
    receiver moved from and to is said only as ``bandplan.may_tell_where`` allows, with the kind
    Hear it played on that receiver before (``Ear.on``): to judge where it went, and, unless
    the receiver was lent to it, where it came from."""
    from wavescribe.admin import AdminError, move_receiver
    from wavescribe.radio import confirmations
    from wavescribe.radio.service import RadioError

    if app.paused_since is not None:
        raise RadioError("Listening is paused: resume it, then add these.", "paused")
    if _looking(app) is not None:
        raise RadioError("A look around is running: add these once it ends.", "looking")
    chosen = _ids(body.get("finds"))
    if not chosen:
        raise RadioError("Choose at least one find to add.", "no_finds")
    ack = body.get("acknowledge") or []
    if not isinstance(ack, list) or any(
        not isinstance(c, str) or c not in bandplan.POLICIES or not asks_first(c) for c in ack
    ):
        raise RadioError(
            "acknowledge is a list of the kinds of radio that ask first "
            "(utility, private) that you confirm.",
            "bad_acknowledge",
        )
    for c in dict.fromkeys(ack):  # the person's own act, at the moment they follow them
        app.confirm_listen(c, "cli" if body.get("by") == "cli" else "page")
    languages = body.get("languages") or {}
    if not isinstance(languages, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in languages.items()
    ):
        raise RadioError(
            "languages maps a find's id to the language spoken there (BCP-47).", "bad_languages"
        )
    radio = app.radio
    region, _ = radio.region()
    entries = [
        e
        for e in radio.catalog.entries()
        if not e.get("missing") and bandplan.kind_given(kinds, e.get("privacy"))
    ]
    finds = finds_of(entries, region)
    by_id = {f.id: f for f in finds}
    unknown = [i for i in chosen if i not in by_id]
    if unknown:
        raise RadioError(
            f"Not heard here: {joined(unknown)}. Choose from the plan's finds.",
            "unknown_find",
            finds=unknown,
        )
    kept = _kept_already(app, finds, kinds)
    refused: list[dict[str, Any]] = []

    def refuse(f: Find, code: str, said: str) -> None:
        refused.append({"find": f.id, "name": f.said, "code": code, "error": said})

    wanted = []
    for i in dict.fromkeys(chosen):
        f = by_id[i]
        if i in kept:
            named = f", as {kept[i]['name']}" if "station" in kept[i] else ""
            refuse(f, "kept", f"{f.said} is already one of your stations{named}.")
        elif (fact := ruled_out(f.privacy)) is not None:  # whatever is confirmed
            refuse(f, "fact", f"{f.said}: {fact}")
            refused[-1].update(kind=f.privacy)
        elif not may_add(f.privacy):
            k = _kind(f.privacy)
            refuse(
                f,
                "acknowledge",
                f"{f.said}: confirm first that you may listen to {kind_name(k)} where you are.",
            )
            refused[-1].update(
                kind=k,
                act="listen",
                says=confirmations.says(k, "listen"),
                confirm=confirmations.route(k, "listen"),
            )
        else:
            wanted.append(f)
    setup, free_ids, capacity, _w, _t = setup_of(app, entries)
    free = len(free_ids)
    p = plan(wanted, [f.id for f in wanted], setup)
    if body.get("plan") is not None and body["plan"] != plan_id(p):
        raise RadioError(
            "The receivers changed since this plan was made: here it is as it stands now.",
            "changed",
            plan=view(
                app,
                {"all": "1", "finds": [f.id for f in wanted]},
                classes=None if kinds is None else frozenset(kinds),
            )["plan"],
        )
    for f in wanted:
        if f.id in p.not_:
            said, _fix = not_words(f, p.not_[f.id], by_id, free, capacity)
            refuse(f, p.not_[f.id], said)
    moved, failed = [], set()
    was = {r.id: r.center_hz for r in setup.receivers}
    ear = getattr(app, "_ear", None)  # none plays before the app has an ear
    on = ear.on() if ear is not None else None
    for w in p.windows:
        if not w.moves:
            continue
        try:
            done = move_receiver(app, w.receiver, w.centre_hz / 1e6, kinds=kinds)
        except (RadioError, AdminError) as e:
            failed.update(w.channels)
            for i in w.channels:
                refuse(by_id[i], getattr(e, "code", None) or "move", str(e))
            continue
        to = done["receiver"]["center_mhz"]
        row = {"receiver": w.receiver, "from_mhz": was[w.receiver] / 1e6, "to_mhz": to}
        heard = on.kind if on is not None and on.receiver == w.receiver else None
        if not bandplan.may_tell_where(
            kinds, was[w.receiver], region, None if on is not None and on.lent else heard
        ):
            del row["from_mhz"]
        name = receiver_name(w.receiver)
        if bandplan.may_tell_where(kinds, round(to * 1e6), region, heard):
            row["words"] = f"Receiver {name} moved to {mhz_text(to)} MHz."
        else:
            del row["to_mhz"]
            row["words"] = f"Receiver {name} moved."
        moved.append(row)
    started, waiting = [], []
    spoken, likely = _on_air(app)
    for i in p.now:
        if i in failed:
            continue
        f = by_id[i]
        raw: dict[str, Any] = {
            "device": "any",
            "mhz": f.freq_hz / 1e6,
            "mode": f.mode,
            "language": languages.get(i) or spoken,
        }
        if raw["language"] == AUTO and i not in languages and likely:
            raw["languages"] = likely
        try:
            v = radio.tune(raw, kinds=kinds)
        except RadioError as e:
            refuse(f, e.code or "refused", str(e))
            continue
        row = _kept_row(i, v, v.get("name") or f.said)
        (waiting if row["state"] == WAITING else started).append(row)
    return {
        "started": started,
        "waiting": waiting,
        "moved": moved,
        "refused": refused,
        "words": _kept_words(started, waiting, refused),
    }


def _on_air(app: Any) -> tuple[str, list[str]]:
    """The language a kept find is given when ``languages`` names none: the one the person said
    is on the air at the first run (``[setup] on_air``), else ``auto``, told apart by itself;
    with several, ``auto`` narrowed to them (the station's ``languages``). "I don't know yet"
    (``detect``) is ``auto``."""
    from wavescribe.setup import on_air

    air = on_air(app)
    tags = list(air["languages"]) if air["state"] == "set" else []
    return (tags[0], []) if len(tags) == 1 else (AUTO, tags)


def _kept_row(find: str, v: Mapping[str, Any], name: str) -> dict[str, Any]:
    """A kept find's station as it stands just after it was made: ``running``; ``starting``
    (made and given a receiver, not yet running: a moment, never stuck); or ``waiting``, with
    the station's own reason (``reason``: the receivers' code, or ``not_started`` with what
    starting it said). ``station_reason`` is the station's own line, as the stations list says
    it (it plays without text until a model is there, say), whatever its state."""
    own = v.get("reason")
    row: dict[str, Any] = {
        "find": find,
        "station": v["id"],
        "name": name,
        "receiver": v.get("written_by"),
        "station_reason": own,
    }
    note = f" {own}" if own else ""
    if v.get("running"):
        return {
            **row,
            "state": RUNNING,
            "reason": None,
            "words": f"{name} added, running now.{note}",
        }
    why = v.get("start_error") or v.get("waiting_why")
    if why or v.get("waiting"):
        code = "not_started" if v.get("start_error") else v.get("waiting") or "waiting"
        said = f"{name} added, waiting: {why}" if why else f"{name} added, waiting."
        return {**row, "state": WAITING, "reason": code, "words": f"{said}{note}"}
    return {**row, "state": STARTING, "reason": None, "words": f"{name} added, starting.{note}"}


def _kept_words(
    started: Sequence[Mapping[str, Any]],
    waiting: Sequence[Mapping[str, Any]],
    refused: Sequence[Mapping[str, Any]],
) -> str:
    def said(rows: Sequence[Mapping[str, Any]]) -> str:
        ns = [str(r["name"]) for r in rows]
        if len(ns) > NAMED + 1:
            ns = [*ns[:NAMED], f"{len(ns) - NAMED} more"]
        return joined(ns)

    out = []
    running = [r for r in started if r.get("state") != STARTING]
    starting = [r for r in started if r.get("state") == STARTING]
    if running:
        out.append(f"Added and running: {said(running)}.")
    if starting:
        out.append(f"Added, starting: {said(starting)}.")
    if waiting:
        out.append(f"Added, waiting: {said(waiting)}.")
    if refused:
        out.append(f"Not added: {said(refused)}.")
    return " ".join(out) or "Nothing was added."
