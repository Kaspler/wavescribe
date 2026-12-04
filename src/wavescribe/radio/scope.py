# SPDX-License-Identifier: Apache-2.0
"""Where to look around: the groups of bands a person chose, as the bands a scan visits.

The band plan puts every band in a plain group ("Aircraft", "Walkie-talkies and business
radio"; ``bandplan.groups``). A group is offered where the region has a band of it that a
receiver can tune. Choosing one asks nothing, whatever its kind of radio: a sweep finds where
signals are, never what they carry (radio/confirmations.py); hearing a find asks. A first look
covers the groups of radio meant for everyone. What wasn't looked at is said by name.

A look around sweeps the scope's bands in ``runs``: bands that touch or overlap are swept in
one go, and nothing outside the scope is swept, not even a band inside one of the scope's (the
433 MHz devices inside the 70 cm amateur band).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

from wavescribe.radio import bandplan
from wavescribe.radio.bandplan import HF_SWITCH_HZ, R82XX, Band, Group, channel_width


@dataclass(frozen=True)
class Offer:
    """A group as the region has it: the bands a receiver can tune, and their classes."""

    group: Group
    bands: tuple[Band, ...]
    classes: tuple[str, ...]


@dataclass(frozen=True)
class Scope:
    """The bands to visit, lowest first, and the groups offered that won't be looked at."""

    bands: tuple[Band, ...]
    looked: tuple[str, ...]
    not_looked: tuple[str, ...]


def tunable(band: Band) -> bool:
    """Whether a look around may sweep ``band``: one an R820T reaches, never one whose voice
    isn't demodulated (single sideband), and shortwave broadcasting only from a receiver that
    reaches below 24 MHz, which a look doesn't choose yet."""
    lo, hi = R82XX.span
    hf_broadcast = band.privacy == "broadcast" and band.stop_hz <= HF_SWITCH_HZ
    reached = band.stop_hz >= lo and band.start_hz <= hi
    return reached and band.voice is None and not hf_broadcast


def offered(region: str) -> list[Offer]:
    """The groups to choose from in ``region``, in the band plan's order: each with a band a
    receiver can tune there."""
    here = [b for b in bandplan.region_bands(region) if tunable(b)]
    out = []
    for g in bandplan.groups():
        mine = tuple(sorted((b for b in here if b.group == g.id), key=lambda b: b.start_hz))
        if not mine:
            continue
        classes = tuple(sorted({b.privacy for b in mine}, key=bandplan.STRICTNESS.index))
        out.append(Offer(g, mine, classes))
    return out


# What a first look around covers: radio meant for everyone. Any other group is the person's
# to add, and asks nothing.
OPEN = frozenset({"broadcast", "amateur"})


def default_groups(region: str) -> list[str]:
    """What a first look around covers: every offered group of radio meant for everyone
    (``OPEN``)."""
    return [o.group.id for o in offered(region) if set(o.classes) <= OPEN]


def scope(groups: Iterable[str], region: str) -> Scope:
    """The bands the chosen ``groups`` hold, lowest first, and the offered groups not looked
    at. A group the region doesn't offer is an error."""
    chosen = set(groups)
    offers = offered(region)
    missing = chosen - {o.group.id for o in offers}
    if missing:
        raise ValueError(f"no group {sorted(missing)[0]!r} to look at in region {region!r}")
    visit: list[Band] = []
    looked: list[str] = []
    not_looked: list[str] = []
    for o in offers:
        mine = list(o.bands)
        if o.group.id in chosen and mine:
            visit += mine
            looked.append(o.group.id)
        else:
            not_looked.append(o.group.id)
    return Scope(tuple(sorted(visit, key=lambda b: b.start_hz)), tuple(looked), tuple(not_looked))


@dataclass(frozen=True)
class Run:
    """One stretch a look around sweeps in one go: bands of the scope that touch or overlap.
    ``start_hz`` to ``stop_hz`` is theirs (what is found outside it is left out); ``lo_hz`` to
    ``hi_hz`` is what is swept, half a channel wider where nothing borders it, as a band's own
    scan is (``scan.band_range``); ``room`` is how far a sweep of it may reach either way
    without reaching a band outside the scope."""

    start_hz: int
    stop_hz: int
    lo_hz: int
    hi_hz: int
    room: tuple[int, int]
    bands: tuple[Band, ...]


def runs(visit: Iterable[Band], region: str) -> list[Run]:
    """The stretches a look around at the bands ``visit`` sweeps, lowest first. At each
    frequency the narrowest band of the region that holds it decides, as ``bandplan.lookup``
    does: a stretch of a band in ``visit`` is swept, one of a band outside it never is, even
    inside a band that is. Bands are swept together only where they touch or overlap, never
    across a gap."""
    chosen = {b.id: b for b in visit}
    here = {b.id: b for b in bandplan.region_bands(region) if tunable(b)} | chosen
    cuts = sorted({e for b in here.values() for e in (b.start_hz, b.stop_hz)})
    lo, hi = R82XX.span
    # Between two cuts every frequency is in the same bands: the narrowest owns the stretch.
    parts: list[tuple[int, int, Band | None]] = []
    for a, z in pairwise(cuts):
        inside = [b for b in here.values() if b.contains((a + z) / 2)]
        parts.append((a, z, min(inside, key=lambda b: b.width_hz) if inside else None))

    def ours(k: int) -> bool:
        owner = parts[k][2] if 0 <= k < len(parts) else None
        return owner is not None and owner.id in chosen

    out: list[Run] = []
    k = 0
    while k < len(parts):
        if not ours(k):
            k += 1
            continue
        first = k
        while ours(k + 1):
            k += 1
        bands = tuple(dict.fromkeys(p[2] for p in parts[first : k + 1] if p[2] is not None))
        start, stop = parts[first][0], parts[k][1]
        # A free stretch beside it is room to spare; a band outside the scope beside it is none.
        below = parts[first - 1] if first > 0 else None
        above = parts[k + 1] if k + 1 < len(parts) else None
        room_lo = lo if below is None else below[0] if below[2] is None else start
        room_hi = hi if above is None else above[1] if above[2] is None else stop
        room_lo, room_hi = max(min(room_lo, start), lo), min(max(room_hi, stop), hi)
        pad_lo, pad_hi = channel_width(parts[first][2]) / 2, channel_width(parts[k][2]) / 2
        out.append(
            Run(
                start,
                stop,
                max(room_lo, round(start - pad_lo)),
                min(room_hi, round(stop + pad_hi)),
                (room_lo, room_hi),
                bands,
            )
        )
        k += 1
    return out
