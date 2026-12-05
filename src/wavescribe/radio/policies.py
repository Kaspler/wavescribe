# SPDX-License-Identifier: Apache-2.0
"""What is kept of each kind of radio, and what of it leaves this machine, as the person chose
it and confirmed it: one ``Policies`` an app owns and hands to what reads them.

A reader takes one ``Snapshot`` (``Policies.now``) for what it does, a request, a prune or an
export, and asks it everything: the policies in effect (``bandplan.DEFAULT_POLICIES`` with the
person's changes over them, clamped to what they confirmed: radio/confirmations.py), the
policies as they chose them, the confirmations given and the text held from an earlier
version. A change replaces the snapshot whole, so no reader sees a policy from before a change
beside a confirmation from after it.

Until each reader is handed its own, a snapshot is made from the tables the process keeps
(``bandplan.POLICIES``; ``confirmations.CONFIRMED``, ``HELD`` and ``CHOSEN``), which a change
replaces whole, under the lock ``confirmations.snapshot`` reads them under.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from wavescribe import sound_input
from wavescribe.radio import bandplan, confirmations
from wavescribe.radio.bandplan import UNNOTED, Exports, Policy, SaidFrom
from wavescribe.radio.confirmations import Given, Mutate

if TYPE_CHECKING:
    from wavescribe.config import Station


@dataclass(frozen=True)
class Snapshot:
    """The policies and the confirmations at one moment, whole."""

    policies: Mapping[str, Policy]  # in effect: chosen, clamped to what was confirmed
    chosen: Mapping[str, Policy]  # as the person chose them (empty until a change was made)
    given: Mapping[str, Mapping[str, Given]]  # kind -> act -> when and by whom
    held_text: Mapping[str, float | None]  # kind -> the text days held from an earlier version
    # Since which rows what the store keeps carries the kind its sender said (``Exports``):
    # never, for a snapshot of no store's.
    kinds_said_from: SaidFrom = UNNOTED

    # -- what is kept, and where it is said --------------------------------------------------

    def policy(self, kind: str) -> Policy:
        """``kind``'s policy in effect; one this version doesn't know is private's."""
        return self.policies.get(kind, self.policies["private"])

    def where_days(self, cls: str) -> float | None:
        """How long the frequency and time of each find of ``cls`` are kept (its marks, its
        history, its finds), in days (0: not written; None: as long as the store keeps text):
        its ``text_days``. For digital radio, which gives no words, that is all its days
        mean."""
        return self.policy(cls).text_days

    def words_days(self, cls: str) -> float | None:
        """How long words heard on ``cls`` are kept (0: not at all; None: as long as the store
        keeps text): its ``text_days``; digital radio none, a fact (no decoder gives it
        words)."""
        return 0 if cls == "digital" else self.policy(cls).text_days

    def caught_classes(self) -> tuple[str, ...]:
        """The kinds whose catches Read's *Caught on the air* shows now: open radio, and private
        radio while its words are kept (the person kept more of it: ``keep_more``)."""
        private = self.policies.get("private", bandplan.DEFAULT_POLICIES["private"])
        keeps = private.text_days != 0
        return (*bandplan.OPEN_CLASSES, "private") if keeps else bandplan.OPEN_CLASSES

    def policy_of(self, station: object) -> Policy | None:
        """The policy for a station (anything with a ``privacy``); None for broadcast, which has
        no restrictions beyond the store's own retention."""
        privacy = getattr(station, "privacy", "broadcast")
        return None if privacy == "broadcast" else self.policy(privacy)

    def class_of(self, station: object) -> str:
        """A station's privacy class, as it is kept with what was heard on it; a class this
        version doesn't know counts as private, as it does for the policy."""
        privacy = getattr(station, "privacy", "broadcast")
        return privacy if privacy in self.policies else "private"

    def exportable(self, station: object) -> bool:
        p = self.policy_of(station)
        return p is None or p.export

    def quotable(self, station: object) -> bool:
        """Whether an alert heard on ``station`` carries the words heard, here too: where its
        kind's text is kept at all. An alert is kept, and its words with it, so private radio's
        alerts (nothing kept by default) say only that a rule matched, until the person keeps
        its text, which asks first (radio/confirmations.py)."""
        p = self.policy_of(station)
        return p is None or self.words_days(self.class_of(station)) != 0

    def loggable(self, station: object) -> bool:
        """Whether its words may go into the log file: broadcast only, since the log outlives
        the retention of every other class."""
        return self.policy_of(station) is None

    def logged_text(self, station: object, text: str, limit: int = 120) -> str:
        return text[:limit] if self.loggable(station) else bandplan.UNQUOTED

    def logged_where(self, privacy: str, **fields: Any) -> dict[str, Any]:
        """Fields for the log that say where something is heard (a frequency): none for a class
        that keeps no text, private radio by default, since the log outlives what the class
        keeps and a frequency of it is no less telling than its words."""
        return fields if self.policy(privacy).text_days != 0 else {}

    def logged_centre(self, hz: float, region: str) -> dict[str, Any]:
        """``logged_where`` for a receiver's centre (``center_mhz``): a receiver sitting in a
        band says where as much as what it hears there does."""
        return self.logged_where(bandplan.privacy_of(hz, region), center_mhz=hz / 1e6)

    def logged_range(
        self,
        lo_hz: float,
        hi_hz: float,
        region: str,
        names: tuple[str, str] = ("lo_mhz", "hi_mhz"),
    ) -> dict[str, Any]:
        """``logged_where`` for a range swept or looked at, by the strictest kind of radio in it
        (``strictest_over``): its edges say where it reaches."""
        kind = bandplan.strictest_over(lo_hz, hi_hz, region)[0]
        return self.logged_where(kind, **{names[0]: lo_hz / 1e6, names[1]: hi_hz / 1e6})

    # -- what leaves this machine ------------------------------------------------------------

    def exports(self, stations: Iterable[Station], *, room_too: bool = False) -> Exports:
        """What may leave this machine, with these stations configured: the policies in effect
        and the ``send_out`` confirmations, both of this snapshot. A station whose words stay
        here (``sound_input.stays_here``) is left out, but with ``room_too``: for an admin
        token on this machine, which is given what the page is."""
        stations = list(stations)
        classes = frozenset(cls for cls, policy in self.policies.items() if policy.export)
        silent = frozenset(c for c in confirmations.NOT_PUBLIC if not self.confirmed(c, "send_out"))
        hidden = frozenset(s.id for s in stations if s.privacy in silent)
        room = frozenset() if room_too else self._room(stations)
        exporting = frozenset(s.id for s in stations if self.exportable(s)) - room
        return Exports(
            exporting,
            classes,
            silent,
            hidden,
            self._kinds(stations),
            self._unsaid(stations),
            self.kinds_said_from,
            room=room,
        )

    def kept_but_room(self, stations: Iterable[Station]) -> Exports:
        """Everything kept, of every kind, but what the stations whose words stay here
        (``sound_input.stays_here``) wrote down: for a token below admin that reads all that is
        kept, used on this machine."""
        stations = list(stations)
        room = self._room(stations)
        return Exports(
            frozenset(s.id for s in stations) - room,
            frozenset(self.policies) | {"broadcast"},
            kinds=self._kinds(stations),
            unsaid=self._unsaid(stations),
            kinds_said_from=self.kinds_said_from,
            room=room,
        )

    def online(self, cls: str, policy: Policy) -> bool:
        """Whether ``cls`` radio may go to a model online: its ``online`` switch (off by default
        for every kind but broadcast) and, as for every way out of this Mac, the kind's
        ``send_out`` confirmation (asked here too, not only through the clamp)."""
        return policy.online and self.confirmed(cls, "send_out")

    def may_go_online(self, station: Station) -> bool:
        """Whether what ``station`` says may go to a model online (``Policy.online``): the one
        check every job that sends what was heard to a model elsewhere goes through (rule and
        alert checks, Ask, digests). Never a station whose words stay on this machine
        (``sound_input.stays_here``: a microphone, until the person lets it out)."""
        if sound_input.stays_here(station):
            return False
        p = self.policy_of(station)
        return p is None or self.online(self.class_of(station), p)

    def online_exports(self, stations: Iterable[Station]) -> Exports:
        """What may go to a model online, with these stations configured: broadcast stations,
        and others only where the person allowed their kind and confirmed they may pass it on
        (``send_out``)."""
        stations = list(stations)
        classes = frozenset(cls for cls, p in self.policies.items() if self.online(cls, p))
        room = self._room(stations)
        online = frozenset(s.id for s in stations if self.may_go_online(s))
        return Exports(
            online,
            classes,
            kinds=self._kinds(stations),
            unsaid=self._unsaid(stations),
            kinds_said_from=self.kinds_said_from,
            room=room,
        )

    def given_to(self, stations: Iterable[Station], kinds: Collection[str]) -> Exports:
        """What a caller given the kinds of radio ``kinds`` may be given of what these stations
        said: by each line's kind and its station's now."""
        stations = list(stations)
        return Exports(
            frozenset(s.id for s in stations),
            frozenset(kinds),
            kinds=self._kinds(stations),
            unsaid=self._unsaid(stations),
            kinds_said_from=self.kinds_said_from,
        )

    def _kinds(self, stations: Iterable[Station]) -> frozenset[tuple[str, str]]:
        """Each station's kind now, as ``Exports.kinds`` takes them."""
        return frozenset((s.id, self.class_of(s)) for s in stations)

    def _room(self, stations: Iterable[Station]) -> frozenset[str]:
        """The stations whose words stay on this machine (``Exports.room``)."""
        return frozenset(s.id for s in stations if sound_input.stays_here(s))

    def _unsaid(self, stations: Iterable[Station]) -> frozenset[str]:
        """The stations of another machine classed digital now (``Exports.unsaid``)."""
        return frozenset(s.id for s in stations if s.remote and self.class_of(s) == "digital")

    # -- confirmations -----------------------------------------------------------------------

    def confirmed(self, kind: str, act: str) -> bool:
        """Whether ``act`` on ``kind`` may go ahead: it asks nothing, or the person confirmed
        it."""
        return not confirmations.asks(kind, act) or act in self.given.get(kind, {})

    def needs(self, kind: str, act: str) -> None:
        """Refuse (``confirmations.Unconfirmed``) unless ``act`` on ``kind`` may go ahead."""
        if not self.confirmed(kind, act):
            raise confirmations.Unconfirmed(kind, act)

    def effective(self, kind: str, chosen: Policy) -> Policy:
        """``chosen`` as far as the person has confirmed."""
        return confirmations.effective_by(kind, chosen, self.given, self.held_text)

    def held(self, kind: str) -> dict[str, Any]:
        """What the person chose for ``kind`` that isn't in effect for want of a confirmation,
        and the text kept as chosen while they haven't answered (``text_days_held``)."""
        chosen, now = self.chosen.get(kind), self.policies.get(kind)
        if chosen is None or now is None:
            return {}
        out = {
            k: getattr(chosen, k)
            for k in bandplan.POLICY_KEYS
            if getattr(chosen, k) != getattr(now, k)
        }
        default = bandplan.DEFAULT_POLICIES[kind].text_days
        if (
            kind in self.held_text
            and not self.confirmed(kind, "keep_more")
            and confirmations.longer(chosen.text_days, default)
        ):
            out["text_days_held"] = chosen.text_days
        return out

    def held_view(self, kind: str) -> dict[str, Any]:
        """``held`` as the page and the API show it: its days spelled (``bandplan.days_out``)."""
        return {
            k: bandplan.days_out(v) if k in ("text_days", "text_days_held") else v
            for k, v in self.held(kind).items()
        }

    def lines(self) -> list[dict[str, Any]]:
        """What the person is told about choices waiting for a confirmation: each with its kind,
        the act, and the line (as in the page's What's kept and the log)."""
        out = []
        for kind in sorted(self.chosen, key=bandplan.PRIVACY.index):
            out += confirmations.waiting_lines(kind, self.held(kind))
        return out

    def back_before(self, kind: str, now: float) -> float:
        """The time before which taking back ``kind``'s keep_more removes what was heard: its
        default days back from ``now``, all for a kind that keeps nothing by default; none
        (``-inf``) where it keeps its words as chosen (amateur radio's keep_more is its sound
        alone, and a kind held from an earlier version keeps them until answered)."""
        chosen = self.chosen.get(kind) or self.policies.get(kind)
        default = bandplan.DEFAULT_POLICIES[kind].text_days
        if (
            kind == "amateur"
            or kind in self.held_text
            or chosen is None
            or default is None
            or not confirmations.longer(chosen.text_days, default)
        ):
            return -math.inf
        return math.inf if default == 0 else now - float(default) * 86400

    def taking_back(
        self,
        kind: str,
        act: str,
        *,
        stations: int = 0,
        watches: int = 0,
        removes: Mapping[str, int] | None = None,
    ) -> str:
        """What taking back ``act`` on ``kind`` does, in a sentence (``confirmations.back``):
        one given in the stations file says where to take it out instead."""
        given = self.given.get(kind, {}).get(act)
        in_file = given is not None and given.by == "stations file"
        return confirmations.back(
            kind, act, in_file, stations=stations, watches=watches, removes=removes
        )

    def view(self) -> dict[str, Any]:
        """The confirmations as the page and the API show them: per kind, each act that asks,
        with when and by whom it was given (None: not given), and its sentence; every kind's
        name and warning (``kind_names``, radio/kinds.py), broadcast included; and what may be
        done with each kind now (``kind_rules``, radio/offers.py)."""
        return confirmations.view_of(self.given, self.lines())


class Policies:
    """The policies and confirmations an app goes by: read as a whole (``now``), changed whole
    (``put_in_effect``, ``record``, ``withdraw``, ``drop_held``)."""

    # Since which rows what its store keeps carries the kind its sender said: set by the store
    # as it opens (``Store``), never for policies of no store's.
    kinds_said_from: SaidFrom = UNNOTED

    def now(self) -> Snapshot:
        """The policies and confirmations now, whole: what a reader asks for what it does,
        with since which rows its store's rows carry the kind their sender said."""
        now = confirmations.snapshot()
        if self.kinds_said_from == UNNOTED:
            return now
        return replace(now, kinds_said_from=self.kinds_said_from)

    def put_in_effect(
        self,
        file: Mapping[str, Any],
        page: Mapping[str, Any],
        *layers: dict[str, dict[str, object]] | None,
    ) -> None:
        """What the person confirmed (``file`` and ``page``, the stations file's and the page's)
        and the policies they chose (``layers``), in effect in one step, clamped."""
        confirmations.put_in_effect(file, page, *layers)

    def record(self, update: Mutate, kind: str, act: str, by: str) -> bool:
        """Save a confirmation the person gave; False when it was given already."""
        return confirmations.record(update, kind, act, by)

    def withdraw(self, update: Mutate, kind: str, act: str, by: str) -> bool:
        """Take a confirmation back; False when it wasn't given."""
        return confirmations.withdraw(update, kind, act, by)

    def drop_held(self, update: Mutate, kind: str | None = None) -> None:
        """The person answered what was held: held no more."""
        confirmations.drop_held(update, kind)


def process() -> Snapshot:
    """The snapshot the process's tables make now, without waiting for a change: each table is
    replaced whole, never changed in place, so each read here is whole, but two may be of either
    side of a change. What a change itself reads (``confirmations.clamp``) asks here, as it
    holds the lock; a reader asks ``Policies.now``, whose tables are of one moment."""
    return Snapshot(
        bandplan.POLICIES, confirmations.CHOSEN, confirmations.CONFIRMED, confirmations.HELD
    )
