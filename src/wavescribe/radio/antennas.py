# SPDX-License-Identifier: Apache-2.0
"""Antennas: the kinds a receiver may have (``antennas.toml``, the one catalogue), the ones the
user says they have (``[[antenna]]``), which receiver each feeds (``[radio.receiver.<id>]
antenna``), and what that makes of each band: how likely it is with that antenna where it
stands (radio/reach.py), and where the antenna itself is tuned.

An antenna informs and never forbids: a receiver is tuned anywhere its tuner reaches, whatever
its antenna. Where it stands, whether chargers are near it and whether its windows are
metal-coated are kept as the user said them, never measured. Several receivers may name one
antenna (a splitter feeds them).

The page writes antennas and links to config/ui.toml; the stations file may hold the same, and
the page's entry wins, as for every other setting. The views here give everything a page needs
to draw them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache, lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

from wavescribe.radio import reach as model
from wavescribe.radio.bandplan import Band, Tuner, mhz_text, reach_view, region_bands
from wavescribe.radio.reach import (
    HEIGHT_LINE,
    NEAR,
    NO_LENGTH,
    NOTE_LINE,
    PLACE_LINES,
    QUARTER_WAVE,
    SCALE,
    STRONG_LINE,
    TUNED,
    Shape,
    Words,
)
from wavescribe.refusal import Refusal

log = logging.getLogger(__name__)

KINDS_PATH = Path(__file__).with_name("antennas.toml")
PLACES = model.PLACES
KEYS = (
    "id",
    "name",
    "kind",
    "size_cm",
    "place",
    "chargers_near",
    "filtered",
    "range_mhz",
    "coated_glass",
)
NAME_MAX = 60
RANGE_LIMITS = (1.0, 10_000.0)  # MHz: what a printed range may say
# Above the range printed on a log-periodic it falls off gently: near up to this times its top
# (judgement, no source); below it, sharply (nothing).
LPDA_ABOVE = 1.3
FILTERED = ("no", "maybe", "yes")
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

Range = tuple[float, float]  # MHz


class AntennaError(Refusal):
    """An antenna that can't be: ``code`` is ``kind`` (no such kind), ``size`` (out of its
    kind's range, or given for a kind without one), ``place``, ``filtered`` (said of a kind
    with no filter) or ``range`` (a printed range for a kind without one, or not a range)."""


@dataclass(frozen=True)
class Size:
    """How long an element may be, as the page offers it, and where its length starts
    (``default_cm``). ``assumed``: an antenna saved without a length is taken at ``default_cm``;
    when false (a magnetic whip), it has no length until one is said, and nothing is shown as
    tuned."""

    min_cm: float
    max_cm: float
    step_cm: float
    default_cm: float
    label: str  # "per arm" (rabbit ears) or "length" (a rod or a whip)
    assumed: bool = True
    # The shortest it is usually sold in: with no length said, a band is judged at every length
    # from here to max_cm (None: from min_cm). Any length from min_cm may still be said.
    sold_from_cm: float | None = None

    @property
    def usual_cm(self) -> float | None:
        """The length an antenna saved without one is taken at, if any."""
        return self.default_cm if self.assumed else None


@dataclass(frozen=True)
class Group:
    """Kinds the page shows under one choice, which then asks which one it is."""

    key: str
    name: str
    looks: str = ""


@dataclass(frozen=True)
class Kind:
    key: str
    name: str
    looks: str = ""
    group: str | None = None  # a Group's key
    picture: str = ""
    pointed: bool = False  # it has to point at what it hears
    element: str | None = None  # "dipole" or "monopole": tuned by its length
    size: Size | None = None
    tuned: tuple[Range, ...] = ()
    near: tuple[Range, ...] = ()
    loss_db: float = 0.0
    filtered: str = "no"  # FILTERED
    labelled: tuple[Range, ...] = ()  # ranges commonly printed on it
    cut_for: str | None = None
    note: str | None = None
    deaf_why: str | None = None

    @property
    def said(self) -> str:
        """The kind as said in a sentence: "rabbit ears", "a rubber stick", "a white fibreglass
        stick for boats (marine radio)"."""
        name = self.name[:1].lower() + self.name[1:]
        if self.group is not None and name.startswith("for "):
            g = groups().get(self.group)
            name = f"{(g.name if g else self.group).lower()} {name}"
        if self.plural:
            return name
        return f"{'an' if name[:1] in 'aeiou' else 'a'} {name}"

    @property
    def plural(self) -> bool:
        return self.name.endswith("s") and self.group is None

    def shape(
        self,
        size_cm: float | None = None,
        filtered: bool | None = None,
        range_mhz: Range | None = None,
    ) -> Shape:
        """What decides its tuning, for an antenna of this kind with these answers."""
        is_filtered = self.filtered == "yes" if filtered is None else filtered
        if self.element is not None:
            s = self.size
            usual = s.usual_cm if s else None
            judged = (s.sold_from_cm if s.sold_from_cm is not None else s.min_cm) if s else 0.0
            return Shape(
                element=self.element,
                length_cm=size_cm if size_cm is not None else usual,
                lengths=(judged, s.max_cm, s.step_cm) if s else None,
            )
        if self.labelled:
            if range_mhz is not None:
                lo, hi = range_mhz
                return Shape(tuned=((lo, hi),), near=((hi, hi * LPDA_ABOVE),), filtered=is_filtered)
            spans = [x for r in self.labelled for x in r]
            return Shape(near=((min(spans), max(spans)),), filtered=is_filtered)
        return Shape(
            tuned=self.tuned,
            near=self.near,
            loss_db=self.loss_db,
            filtered=is_filtered,
            deaf=is_filtered and not self.tuned,
        )

    def words(
        self,
        size_cm: float | None = None,
        filtered: bool | None = None,
        range_mhz: Range | None = None,
    ) -> Words:
        """What its sentences say of it (radio/reach.py ``Words``)."""
        maybe = self.filtered == "maybe" and filtered is None
        shape = self.shape(size_cm, filtered, range_mhz)
        if self.element is not None:
            if shape.length_cm is None:
                return Words("Its length isn't said", NO_LENGTH)
            span = (
                model.span_words([(lo, hi) for lo, hi, fit in model.tuning(shape) if fit == TUNED])
                or "nothing this receiver tunes"
            )
            each = " each" if self.element == "dipole" else ""
            return Words(f"At {shape.length_cm:g} cm{each} it suits {span}", f"Suits {span}.")
        if shape.deaf:
            why = self.deaf_why or f"{self.said[:1].upper()}{self.said[1:]} passes nothing."
            return Words(why.rstrip("."), why, deaf_why=self.deaf_why)
        if self.labelled:
            if range_mhz is not None:
                cut_for = f"{mhz_text(range_mhz[0])}\u2013{mhz_text(range_mhz[1])} MHz"
            else:
                printed = [f"{mhz_text(lo)}\u2013{mhz_text(hi)}" for lo, hi in self.labelled]
                cut_for = (
                    f"the range printed on it (such as {', '.join(printed[:-1])} or "
                    f"{printed[-1]} MHz)"
                )
        else:
            cut_for = self.cut_for or model.span_words(self.tuned) or "nothing this receiver tunes"
        return Words(f"This antenna is made for {cut_for}", f"Made for {cut_for}.", maybe)

    def ranges(self, size_cm: float | None = None) -> tuple[tuple[Range, ...], tuple[Range, ...]]:
        """Where an antenna of this kind is tuned and where near, over the scale: the
        ``suits`` and ``weak`` ranges radio/cover.py and the receiver check take."""
        return _legacy(self.shape(size_cm))

    def legacy_view(self) -> dict[str, Any]:
        """As ``GET /api/manage/radio`` gives it (``antenna_kinds``), with the fields it has
        always had: ``group`` is the group's name, as the page compares it; ``suits_mhz`` and
        ``weak_mhz`` are where it is tuned and near (None for an element: by its length)."""
        s = self.size
        g = groups().get(self.group) if self.group else None
        suits, weak = _split(model.tuning(self.shape()))
        return {
            "key": self.key,
            "name": self.name,
            "group": g.name if g else None,
            "picture": self.picture,
            "size": None
            if s is None
            else {
                "min_cm": s.min_cm,
                "max_cm": s.max_cm,
                "step_cm": s.step_cm,
                "default_cm": s.default_cm,
                "label": s.label,
            },
            "suits_mhz": None if self.element else _lists(suits),
            "weak_mhz": None if self.element else _lists(weak),
            "note": self.note,
        }

    def set_cm(self, bands: Sequence[Band]) -> dict[str, int] | None:
        """For a kind whose length is set (rabbit ears each arm, a rod or a whip its whole
        length), the length to set for each of ``bands``: a quarter of the wave at the band's
        middle (``QUARTER_WAVE`` / MHz), to 5 cm from 30 cm and to 1 cm below, as a person sets
        it; only the bands where that is within the lengths it has. None for a kind of fixed
        size."""
        if self.size is None:
            return None
        out = {}
        for b in bands:
            cm = QUARTER_WAVE / ((b.start_hz + b.stop_hz) / 2e6)
            cm = 5 * math.floor(cm / 5 + 0.5) if cm >= 30 else math.floor(cm + 0.5)
            if self.size.min_cm <= cm <= self.size.max_cm:
                out[b.id] = int(cm)
        return out

    def view(self, bands: Sequence[Band]) -> dict[str, Any]:
        """As the catalogue gives it (``GET /api/v1/radio/antenna_kinds``): the fields of
        ``legacy_view``, its group's key, what the picker shows of it, how likely each of
        ``bands`` is with one at its usual length, place not said, and the length to set for
        each band (``set_cm``)."""
        shape, words = self.shape(), self.words()
        old = self.legacy_view()
        if old["size"] is not None:
            old["size"]["assumed"] = self.size.assumed if self.size else True
        return {
            **old,
            "group_key": self.group,
            "looks": self.looks,
            "pointed": self.pointed,
            "element": self.element,
            "filtered": self.filtered,
            "labelled_mhz": _lists(self.labelled) or None,
            "tuned_mhz": model.cut(model.tuning(shape), [SCALE]),
            "reach": (rows := band_reach(shape, words, bands, None, False, (SCALE,))),
            "set_cm": self.set_cm(bands),
            "texts": {"tuned": tuned_line(self, shape, words, rows, bands)},
        }


def _split(
    segments: Iterable[tuple[float, float, str]],
) -> tuple[tuple[Range, ...], tuple[Range, ...]]:
    segs = list(segments)
    return (
        tuple((lo, hi) for lo, hi, f in segs if f == TUNED),
        tuple((lo, hi) for lo, hi, f in segs if f == NEAR),
    )


def _legacy(shape: Shape) -> tuple[tuple[Range, ...], tuple[Range, ...]]:
    """``suits`` and ``weak`` as radio/cover.py and the receiver check take them. An element
    whose length isn't said is near everywhere: nothing is known against any band."""
    if shape.element is not None and shape.length_cm is None:
        return (), (SCALE,)
    return _split(model.tuning(shape))


def _lists(ranges: Iterable[Range]) -> list[list[float]]:
    return [[lo, hi] for lo, hi in ranges]


def _ranges(raw: object) -> tuple[Range, ...]:
    return tuple((float(lo), float(hi)) for lo, hi in raw or ())  # type: ignore[attr-defined]


@cache
def _catalogue(path: Path = KINDS_PATH) -> dict[str, Any]:
    return tomllib.loads(path.read_text("utf-8"))


@cache
def groups(path: Path = KINDS_PATH) -> dict[str, Group]:
    return {
        g["key"]: Group(g["key"], g["name"], g.get("looks", ""))
        for g in _catalogue(path).get("group", [])
    }


@cache
def kinds(path: Path = KINDS_PATH) -> dict[str, Kind]:
    """The kinds, by key, in the file's order."""
    out: dict[str, Kind] = {}
    for k in _catalogue(path)["kind"]:
        filtered = k.get("filtered", "no")
        if filtered not in FILTERED:
            raise ValueError(f"{path}: kind {k['key']}: filtered is one of {FILTERED}")
        if k.get("group") is not None and k["group"] not in groups(path):
            raise ValueError(f"{path}: kind {k['key']}: no [[group]] {k['group']!r}")
        out[k["key"]] = Kind(
            key=k["key"],
            name=k["name"],
            looks=k.get("looks", ""),
            group=k.get("group"),
            picture=k.get("picture", k["key"]),
            pointed=bool(k.get("pointed", False)),
            element=k.get("element"),
            size=Size(**k["size"], sold_from_cm=k.get("sold_from_cm")) if "size" in k else None,
            tuned=_ranges(k.get("tuned")),
            near=_ranges(k.get("near")),
            loss_db=float(k.get("loss_db", 0.0)),
            filtered=filtered,
            labelled=_ranges(k.get("labelled")),
            cut_for=k.get("cut_for"),
            note=k.get("note"),
            deaf_why=k.get("deaf_why"),
        )
    return out


@cache
def signals(path: Path = KINDS_PATH) -> dict[str, tuple[str, str | None]]:
    """Each band's class of signal and its line, by band id (``[[signal]]``)."""
    out: dict[str, tuple[str, str | None]] = {}
    for s in _catalogue(path).get("signal", []):
        if s["class"] not in model.CLASSES:
            raise ValueError(f"{path}: signal {s['bands']}: class is one of {model.CLASSES}")
        for b in s["bands"]:
            out[b] = (s["class"], s.get("why"))
    return out


def signal_of(band_id: str) -> tuple[str, str | None]:
    """A band's class and line; a band not listed is medium, with no line of its own."""
    return signals().get(band_id, ("medium", None))


def band_reach(
    shape: Shape,
    words: Words,
    bands: Sequence[Band],
    place: str | None,
    coated: bool,
    tunes: Sequence[Range],
) -> list[dict[str, Any]]:
    """For each band, ``{band, level, why, score, fit}`` (radio/reach.py ``band_reach``)."""
    key = tuple((b.id, b.start_hz, b.stop_hz) for b in bands)
    return [dict(r) for r in _band_reach(shape, words, key, place, coated, tuple(tunes))]


@lru_cache(maxsize=512)
def _band_reach(
    shape: Shape,
    words: Words,
    bands: tuple[tuple[str, int, int], ...],
    place: str | None,
    coated: bool,
    tunes: tuple[Range, ...],
) -> tuple[dict[str, Any], ...]:
    out = []
    for bid, lo, hi in bands:
        cls, why = signal_of(bid)
        out.append(
            {
                "band": bid,
                **model.band_reach(
                    shape, lo / 1e6, hi / 1e6, cls, why, place, coated, tunes, words
                ),
            }
        )
    return tuple(out)


def group_reach(group: str, bands: Sequence[Band]) -> list[dict[str, Any]]:
    """For a group of kinds (the white sticks before saying which), each band at the best any
    of them gives it."""
    members = [k for k in kinds().values() if k.group == group]
    rows = [band_reach(k.shape(), k.words(), bands, None, False, (SCALE,)) for k in members]
    out = []
    for i, b in enumerate(bands):
        best = max(
            (r[i] for r in rows),
            key=lambda x: (
                model.LEVELS.index(x["level"]),
                x["score"] if x["score"] is not None else -1e9,
            ),
        )
        out.append({**best, "band": b.id})
    return out


def tuned_line(
    kind: Kind, shape: Shape, words: Words, rows: Sequence[Mapping[str, Any]], bands: Sequence[Band]
) -> str:
    """What an antenna is tuned for, as said once. For an element whose length isn't said, from
    its ``rows``: what comes in at any length, then what the length would settle; with nothing
    sure at any length, only that its length decides."""
    if shape.element is None or shape.length_cm is not None or not rows:
        return words.tuned
    likely = {r["band"] for r in rows if r["level"] == model.LIKELY}
    named = [b for b in bands if b.id in likely]
    if not named:
        return model.NONE_AT_ANY_LENGTH
    strong = [b for b in named if signal_of(b.id)[0] == "strong"]
    parts = [b.name for b in named if b not in strong]
    if strong:
        such = "FM radio" if any(b.id.startswith("fm") for b in strong) else strong[0].name
        parts.insert(0, f"Strong stations such as {such}")
    what = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    are = "is" if not strong and len(parts) == 1 else "are"
    return model.ANY_LENGTH.format(what=what, are=are, said=kind.said)


TEXTS = {
    "strong": STRONG_LINE,
    "height": HEIGHT_LINE,
    "note": NOTE_LINE,
    "places": {(k or "unsaid"): v for k, v in PLACE_LINES.items()},
    "coated": model.COATED_LINE,
}


def catalogue(region: str) -> dict[str, Any]:
    """The catalogue for ``region`` (``GET /api/v1/radio/antenna_kinds``): every kind and
    group with how likely each band of the region's plan is with one at its usual length, and
    the lines said the same for every antenna. ``version`` changes only with what is in it, so
    a page keeps it until the radio view names another (``antenna_catalogue``)."""
    return dict(_catalogue_for(region))


@lru_cache(maxsize=8)
def _catalogue_for(region: str) -> dict[str, Any]:
    bands = region_bands(region)
    body = {
        "region": region,
        "antenna_kinds": [k.view(bands) for k in kinds().values()],
        "antenna_groups": [
            {
                "key": g.key,
                "name": g.name,
                "looks": g.looks,
                "kinds": [k for k, v in kinds().items() if v.group == g.key],
                "reach": group_reach(g.key, bands),
            }
            for g in groups().values()
        ],
        "texts": TEXTS,
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    return {"version": digest, **body}


def catalogue_version(region: str) -> str:
    return _catalogue_for(region)["version"]


@dataclass(frozen=True)
class Antenna:
    """One antenna the user has. ``size_cm`` is set for an element (rabbit ears, a rod, a whip)
    only; ``filtered`` for a kind that may have a filter built in (None: not said); ``range_mhz``
    for a kind whose range is printed on it; ``coated_glass``: the windows near it are
    metal-coated (energy-saving glass)."""

    id: str
    kind: str
    name: str | None = None
    size_cm: float | None = None
    place: str | None = None  # PLACES, as the user said it
    chargers_near: bool = False
    filtered: bool | None = None
    range_mhz: Range | None = None
    coated_glass: bool = False

    @property
    def shape(self) -> Shape:
        return kinds()[self.kind].shape(self.size_cm, self.filtered, self.range_mhz)

    @property
    def words(self) -> Words:
        return kinds()[self.kind].words(self.size_cm, self.filtered, self.range_mhz)

    def ranges(self) -> tuple[tuple[Range, ...], tuple[Range, ...]]:
        return _legacy(self.shape)

    def reach(
        self, bands: Sequence[Band], tunes: Sequence[Range] = (SCALE,)
    ) -> list[dict[str, Any]]:
        """How likely each of ``bands`` is with it, where it stands, on a tuner that tunes
        ``tunes`` (the common one by default)."""
        return band_reach(self.shape, self.words, bands, self.place, self.coated_glass, tunes)

    @property
    def size_known(self) -> bool | None:
        """Whether its length is known (said, or its kind's usual one); None for a kind without
        a length."""
        return None if kinds()[self.kind].size is None else self.size_cm is not None

    def texts(
        self, rows: Sequence[Mapping[str, Any]] = (), bands: Sequence[Band] = ()
    ) -> dict[str, str]:
        """Its own lines: what it is tuned for (from its ``rows`` over ``bands`` while its length
        isn't said), and what its place costs. The lines said the same for every antenna are the
        catalogue's (``catalogue``)."""
        coated = self.coated_glass and self.place in ("indoors", "window")
        return {
            "tuned": tuned_line(kinds()[self.kind], self.shape, self.words, rows, bands),
            "place": model.COATED_LINE if coated else PLACE_LINES[self.place],
        }

    def entry(self) -> dict[str, Any]:
        """As ``[[antenna]]`` holds it (None: not written)."""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "size_cm": self.size_cm,
            "place": self.place,
            "chargers_near": self.chargers_near,
            "filtered": self.filtered,
            "range_mhz": None if self.range_mhz is None else list(self.range_mhz),
            "coated_glass": self.coated_glass,
        }

    def view(self, receivers: Sequence[str] = (), bands: Sequence[Band] = ()) -> dict[str, Any]:
        """As ``GET /api/manage/radio`` gives it (``antennas``), with the receivers it feeds,
        where it is tuned (``tuned_mhz``), and with ``bands`` how likely each is with it
        (``reach``, on the common tuner)."""
        suits, weak = self.ranges()
        return {
            **self.entry(),
            "suits_mhz": _lists(suits),
            "weak_mhz": _lists(weak),
            "receivers": list(receivers),
            "size_known": self.size_known,
            "tuned_mhz": model.cut(model.tuning(self.shape), [SCALE]),
            "reach": (rows := self.reach(bands) if bands else []),
            "texts": self.texts(rows, bands),
        }


def build(raw: Mapping[str, Any], where: str = "") -> Antenna:
    """An antenna from its ``[[antenna]]`` table (or the page's), checked; ``where`` begins
    each refusal when given. An element without a length gets its kind's usual one, where its
    kind has one."""

    def refuse(text: str, code: str | None = None) -> AntennaError:
        return AntennaError(f"{where}: {text}" if where else text, code)

    unknown = set(raw) - set(KEYS)
    if unknown:
        raise refuse(f"unknown keys {sorted(unknown)}; an antenna takes {', '.join(KEYS)}")
    aid = raw.get("id")
    if not isinstance(aid, str) or not _ID.fullmatch(aid):
        raise refuse("'id' must be lowercase letters, digits, '-' or '_'")
    kind = kinds().get(str(raw.get("kind")))
    if kind is None:
        raise refuse(
            f"there is no kind of antenna {raw.get('kind')!r}; the kinds are {', '.join(kinds())}",
            "kind",
        )
    name = raw.get("name")
    if name is not None and (not isinstance(name, str) or len(name) > NAME_MAX):
        raise refuse(f"'name' is text, at most {NAME_MAX} characters")
    size = raw.get("size_cm")
    if size is not None:
        s = kind.size
        if s is None:
            sized = [k.said for k in kinds().values() if k.size is not None]
            listing = f"{', '.join(sized[:-1])} or {sized[-1]}" if len(sized) > 1 else sized[0]
            raise refuse(f"a length is only for {listing}, not {kind.said}", "size")
        if (
            isinstance(size, bool)
            or not isinstance(size, int | float)
            or not (s.min_cm <= size <= s.max_cm)
        ):
            raise refuse(
                f"{kind.said} {'are' if kind.plural else 'is'} {s.min_cm:g} to "
                f"{s.max_cm:g} cm {'long' if s.label == 'length' else s.label}",
                "size",
            )
    elif kind.size is not None:
        size = kind.size.usual_cm
    place = raw.get("place")
    if place is not None and place not in PLACES:
        raise refuse(f"'place' is {', '.join(PLACES[:-1])} or {PLACES[-1]}", "place")
    near = raw.get("chargers_near", False)
    if not isinstance(near, bool):
        raise refuse("'chargers_near' is true or false")
    filtered = raw.get("filtered")
    if filtered is not None:
        if kind.filtered == "no":
            raise refuse(
                f"'filtered' is only for an antenna that may have a filter built in, "
                f"not {kind.said}",
                "filtered",
            )
        if not isinstance(filtered, bool):
            raise refuse("'filtered' is true or false", "filtered")
    span = raw.get("range_mhz")
    if span is not None:
        if not kind.labelled:
            labelled = [k.said for k in kinds().values() if k.labelled]
            raise refuse(
                f"a printed range is only for {' or '.join(labelled)}, not {kind.said}", "range"
            )
        lo_ok, hi_ok = RANGE_LIMITS
        if not (
            isinstance(span, list | tuple)
            and len(span) == 2
            and all(isinstance(x, int | float) and not isinstance(x, bool) for x in span)
            and lo_ok <= span[0] < span[1] <= hi_ok
        ):
            raise refuse(
                "'range_mhz' is [low, high] in MHz, low below high, from "
                f"{mhz_text(lo_ok)} to {mhz_text(hi_ok)}",
                "range",
            )
        span = (float(span[0]), float(span[1]))
    coated = raw.get("coated_glass", False)
    if not isinstance(coated, bool):
        raise refuse("'coated_glass' is true or false")
    named = name.strip() if isinstance(name, str) else ""
    return Antenna(aid, kind.key, named or None, size, place, near, filtered, span, coated)


def new_id(name: str | None, kind: str | None, taken: Iterable[str]) -> str:
    """An id for a new antenna, from its name ("On the balcony" -> "on-the-balcony"), else
    from its kind, unique among ``taken``."""
    from wavescribe.rules.text import fold

    def slug(text: str | None) -> str:
        return re.sub(r"[^a-z0-9]+", "-", fold(text or "")).strip("-")[:40].strip("-")

    base = slug(name) or slug(kind) or "antenna"
    taken = set(taken)
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def from_file(
    entries: Sequence[tuple[str, Mapping[str, Any]]],
    receivers: object,
    where: str,
    devices: Iterable[str],
) -> tuple[tuple[Antenna, ...], dict[str, str]]:
    """The stations file's ``[[antenna]]`` blocks (each with where it is) and its
    ``[radio.receiver.<id>]`` links, checked: a link names an antenna of the file and a
    receiver of the file's ``[[device]]``s. AntennaError otherwise."""
    antennas: dict[str, Antenna] = {}
    for at, entry in entries:
        a = build(entry, at)
        if a.id in antennas:
            raise AntennaError(f"{at}: duplicate antenna id {a.id!r}")
        antennas[a.id] = a
    if not isinstance(receivers, Mapping):
        raise AntennaError(
            f"{where} [radio.receiver]: one table per receiver, e.g. "
            '[radio.receiver.a] with antenna = "balcony"'
        )
    known, links = set(devices), {}
    for rid, entry in receivers.items():
        at = f"{where} [radio.receiver.{rid}]"
        if rid not in known:
            raise AntennaError(f"{at}: there is no [[device]] with id {rid!r}")
        if not isinstance(entry, Mapping) or set(entry) - {"antenna"}:
            raise AntennaError(f'{at}: a receiver takes antenna only, e.g. antenna = "balcony"')
        aid = entry.get("antenna")
        if aid in (None, ""):
            continue
        if aid not in antennas:
            raise AntennaError(f"{at}: there is no [[antenna]] with id {aid!r}")
        links[rid] = str(aid)
    return tuple(antennas.values()), links


@dataclass(frozen=True)
class Setup:
    """The antennas and links in effect: the stations file's with the page's over them."""

    antennas: dict[str, Antenna]
    origin: dict[str, str]  # antenna id -> "file" (also when the page changed it) or "page"
    links: dict[str, str]  # receiver id -> antenna id
    errors: dict[str, str] = field(default_factory=dict)  # page entries skipped, and why

    def of(self, receiver: str) -> Antenna | None:
        aid = self.links.get(receiver)
        return None if aid is None else self.antennas.get(aid)

    def fed(self, antenna: str, receivers: Iterable[str]) -> list[str]:
        """Which of ``receivers`` the antenna feeds."""
        return [r for r in receivers if self.links.get(r) == antenna]

    def ranges(
        self, receivers: Iterable[str]
    ) -> dict[str, tuple[tuple[Range, ...], tuple[Range, ...]] | None]:
        """Where each receiver's antenna is tuned and where near (None: it has none), as
        ``radio.cover.cover`` takes them."""
        return {r: (a.ranges() if (a := self.of(r)) is not None else None) for r in receivers}


def setup(
    file_antennas: Iterable[Antenna],
    file_links: Mapping[str, str],
    page_antennas: object,
    page_receivers: object,
) -> Setup:
    """The file's antennas and links with the page's laid over them (``[[antenna]]`` and
    ``[radio.receiver]`` of config/ui.toml): a page antenna replaces the file's with its id, and
    a page link replaces the file's for its receiver ("" there: none). A page entry that
    doesn't check out is skipped and logged, never fatal. A link to an antenna that isn't
    there is no antenna."""
    antennas = {a.id: a for a in file_antennas}
    origin = dict.fromkeys(antennas, "file")
    errors: dict[str, str] = {}
    for raw in page_antennas if isinstance(page_antennas, list) else []:
        where = f"page antenna {raw.get('id') if isinstance(raw, Mapping) else raw!r}"
        try:
            if not isinstance(raw, Mapping):
                raise AntennaError(f"{where}: not a table")
            a = build(raw, where)
        except AntennaError as e:
            errors[where] = str(e)
            log.warning("ignoring %s", e)
            continue
        antennas[a.id] = a
        origin.setdefault(a.id, "page")
    links = dict(file_links)
    for rid, entry in (page_receivers or {}).items() if isinstance(page_receivers, Mapping) else ():
        if isinstance(entry, Mapping) and "antenna" in entry:
            if entry["antenna"]:
                links[rid] = str(entry["antenna"])
            else:
                links.pop(rid, None)
    links = {r: a for r, a in links.items() if a in antennas}
    return Setup(antennas, origin, links, errors)


def reach(
    tunes_mhz: Sequence[Sequence[float]], suits: Iterable[Range], weak: Iterable[Range]
) -> list[dict[str, Any]]:
    """The tuner's ranges cut by its antenna's: each stretch the antenna is tuned for
    (``suits``) or near (``weak``), lowest first. What it is neither is left out."""
    suits, weak = list(suits), list(weak)

    def inside(x: float, ranges: list[Range]) -> bool:
        return any(lo <= x <= hi for lo, hi in ranges)

    out: list[dict[str, Any]] = []
    for lo, hi in tunes_mhz:
        cuts = sorted({lo, hi} | {x for r in (*suits, *weak) for x in r if lo < x < hi})
        for a, b in pairwise(cuts):
            mid = (a + b) / 2
            fit = "suits" if inside(mid, suits) else "weak" if inside(mid, weak) else None
            if fit is None:
                continue
            if out and out[-1]["fit"] == fit and out[-1]["hi"] == a:
                out[-1]["hi"] = b
            else:
                out.append({"lo": a, "hi": b, "fit": fit})
    return out


def receiver_view(
    tuner: Tuner, checked: bool, antenna: Antenna | None, bands: Sequence[Band] = ()
) -> dict[str, Any]:
    """What ``GET /api/manage/radio`` adds to a receiver: its antenna and where it stands, its
    tuner (None and not ``checked`` until the dongle has been opened once, or when librtlsdr
    named a tuner not listed; it is then taken as an R820T), what it tunes and the gains it
    takes; and with an antenna, how likely each of ``bands`` is on it (``reach``), where the
    antenna is tuned within what the tuner tunes (``tuned_mhz``, and as before ``reach_mhz``)
    and its own lines (``texts``). None of these with no antenna."""
    tunes = [[lo / 1e6, hi / 1e6] for lo, hi in tuner.ranges]
    ranges = [(lo, hi) for lo, hi in tunes]
    rows = None if antenna is None else antenna.reach(bands, ranges)
    return {
        "antenna": antenna.id if antenna is not None else None,
        "place": antenna.place if antenna is not None else None,
        "tuner": tuner.name if checked else None,
        "tuner_checked": checked,
        "tunes_mhz": tunes,
        "tuner_reach": reach_view(tuner),
        "gains_db": list(tuner.gains_db),
        "reach_mhz": None if antenna is None else reach(tunes, *antenna.ranges()),
        "reach": rows,
        "tuned_mhz": None if antenna is None else model.cut(model.tuning(antenna.shape), ranges),
        "texts": None if antenna is None else antenna.texts(rows or (), bands),
    }


def preview(
    raw: Mapping[str, Any], bands: Sequence[Band], tunes: Sequence[Range] = (SCALE,)
) -> dict[str, Any]:
    """What an antenna not saved yet would give (the picker's preview, ``GET
    /api/v1/radio/antenna_reach``): the same fields a saved one has, from ``kind`` and any
    of ``size_cm``, ``place``, ``filtered``, ``range_mhz`` and ``coated_glass``. AntennaError
    as for a saved one."""
    a = build({**{k: v for k, v in raw.items() if k != "id"}, "id": "preview"})
    entry = {**{k: v for k, v in a.entry().items() if k != "id"}, "size_known": a.size_known}
    rows = a.reach(bands, tunes)
    return {
        "antenna": entry,
        "reach": rows,
        "tuned_mhz": model.cut(model.tuning(a.shape), tunes),
        "texts": a.texts(rows, bands),
    }
