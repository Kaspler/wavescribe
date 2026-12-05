# SPDX-License-Identifier: Apache-2.0
"""How messages name receivers and list what holds them, the way the page words them.

A dongle's USB serial is in no message a user might paste somewhere: messages name a receiver
by its id from the config, and a dongle no receiver uses by a masked serial. The full serial is
under Radio → My setup, in ``wavescribe doctor`` and in the logs, where a dongle has to be
told apart from another.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from typing import Any

from wavescribe.radio import kinds
from wavescribe.radio.bandplan import HEAR_OPEN_DB, kind_given
from wavescribe.radio.marks import Went, places


def receiver_name(device_id: str) -> str:
    """A receiver as the page names it: a one-letter id in capitals ("A"), others as they are."""
    return device_id.upper() if len(device_id) == 1 else device_id


def masked_serial(serial: str) -> str:
    """A dongle's serial with all but its last few characters hidden ("…1234")."""
    keep = min(4, len(serial) // 2)
    return "…" + serial[-keep:] if keep else "…"


def finds_not_kept(went: Iterable[Went]) -> str | None:
    """What a change of region did to what was found (``RadioService.set_region``): each kind
    whose finds aren't kept that it put finds in, with how many places (``marks.places``, as
    Found counts them), and that where they were heard is no longer kept; None when it put
    none there."""
    by_kind: dict[str, list[Went]] = {}
    for w in went:
        by_kind.setdefault(w.kind, []).append(w)
    counts = {kind: places(finds) for kind, finds in sorted(by_kind.items())}
    said = [
        f"{'1 find now counts' if n == 1 else f'{n} finds now count'} as "
        f"{kinds.label(kind).lower()}"
        for kind, n in counts.items()
    ]
    if not said:
        return None
    it = "it was" if sum(counts.values()) == 1 else "they were"
    return f"{joined(said)}; where {it} heard is no longer kept."


def joined(names: Sequence[str], word: str = "and") -> str:
    """Names in a sentence: A; A and B; A, B and C (or ``word`` instead of "and")."""
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} {word} {names[-1]}"


A_STATION = "a station"  # one of a kind of radio the caller isn't given, or several
# While a squelch heard by hand is closed, beside Open the squelch (``HEAR_OPEN_DB``).
SQUELCH_CLOSED = "Quiet: nothing here is strong enough to open the squelch."


def squelch_said(own: bool, opened: bool | None) -> dict[str, Any]:
    """``squelch_words`` and ``squelch_lowest_db`` of what is heard by hand (Hear it, the hand
    tuner): where it demodulates with its own squelch (``own``: not broadcast FM, not a
    station's audio), said while closed, with the level that opens it."""
    return {
        "squelch_words": SQUELCH_CLOSED if own and opened is False else None,
        "squelch_lowest_db": HEAR_OPEN_DB if own else None,
    }


def given_names(stations: Iterable[Any], kinds: Collection[str] | None) -> list[str]:
    """The names of ``stations`` (each with a ``name`` and a ``privacy``) a caller given only
    the kinds of radio ``kinds`` (None: every kind) may be told, for a list: those of another
    kind left out (``bandplan.kind_given``)."""
    return [s.name for s in stations if kind_given(kinds, getattr(s, "privacy", None))]


def told_names(stations: Iterable[Any], kinds: Collection[str] | None) -> list[str]:
    """``given_names``, for a sentence: and, for those of another kind, however many, "a
    station" once at the end, so that no count gives one away."""
    stations = list(stations)
    names = given_names(stations, kinds)
    return names + [A_STATION] * (len(names) < len(stations))


def them(names: Sequence[str]) -> str:
    """The pronoun for what ``names`` lists: "it" for one, else "them"."""
    return "it" if len(names) == 1 else "them"


def sentence(text: str) -> str:
    """A message as the page shows it on its own: a capital letter first and a full stop at the
    end (another program's words, quoted after a colon, stay as they are)."""
    text = text.strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".?!" else text + "."
