# SPDX-License-Identifier: Apache-2.0
"""How likely each band is with an antenna where it stands: one of three levels (likely,
possible, unlikely), one line on why, and the number behind it.

What is heard depends on what is on the air near you, the path to it (distance, height, a
clear view, walls), the antenna and the noise around it. This estimates the parts a person can
say: the antenna's kind and length, and where it stands. It is not a measurement: the dongle,
its cable and the room move everything here by several dB, so the levels are coarse on purpose.

Per band, at the best point inside it:

1. **The antenna's loss**, in dB below an antenna made for that frequency:
   - an element of known length (rabbit ears, a telescopic rod, a whip): its mismatch to the
     receiver's input, from the impedance of a thin wire (the induced-EMF method). It works
     again near three times the frequency it is cut for and badly near twice (odd multiples of
     a half wave resonate, even ones don't), and nothing is said past three and a half times;
   - an element whose length isn't said: every usual length of its kind is tried, and a band
     is likely only when even the worst of them leaves it likely;
   - a kind made for fixed bands: none inside them (or its own figure), and no number outside.
2. **What that loss costs in signal to noise.** Below about 200 MHz the noise that comes in from
   outside (man-made, ITU-R P.372) is louder than the receiver's own, so a loss lowers signal
   and noise alike and costs little; at UHF the receiver's own noise dominates and a loss costs
   nearly all of itself. So how far off its frequency an antenna can be depends on the band.
3. **The building**, by where it stands: a loss in dB (Report ITU-R P.2346, ITU-R P.2109).
4. **The band's signals**: strong (broadcast, mobile networks), medium, weak (satellites) or
   local (low-power radios), each with the margin an antenna made for it has outside.

``margin = headroom(class) - cost(antenna loss, f) - building loss(place, f)``: likely at
``LIKELY_DB`` or more, possible from 0, unlikely below. Where the antenna's loss has no number,
the level comes from how it fits (near, off, deaf) and the band's class alone, and the score is
None. Strong broadcast is never below possible unless a filter or a dish keeps it out.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

import numpy as np
from scipy.special import sici

Range = tuple[float, float]  # MHz

LIKELY, POSSIBLE, UNLIKELY = "likely", "possible", "unlikely"
LEVELS = (UNLIKELY, POSSIBLE, LIKELY)  # worst first
_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}
# How an antenna fits a frequency: made for it (tuned), hears it less well (near), not made for
# it (off), kept out by a filter (deaf), or its length not said yet (unknown).
TUNED, NEAR, OFF, DEAF, UNKNOWN = "tuned", "near", "off", "deaf", "unknown"
_FIT_RANK = {DEAF: 0, OFF: 1, UNKNOWN: 2, NEAR: 3, TUNED: 4}
CLASSES = ("strong", "medium", "weak", "local")

SCALE: Range = (24.0, 1766.0)  # what the common R820T-family tuner tunes, MHz

# -- 1. the antenna's own loss -------------------------------------------------------------------

QUARTER_WAVE = 7500  # cm x MHz: a quarter wave in free space is 7500 / f cm (c / 4)
_C = 299.792458  # the speed of light, m x MHz: a wavelength in metres is this over f in MHz
_ETA0 = 376.730  # the impedance of free space, ohms
_EULER = 0.5772156649
RECEIVER_OHMS = 50.0  # the receiver's nominal input impedance
# A telescopic section or whip is a 3-6 mm tube: judgement, no source, 2 mm radius; the
# impedance changes only with its logarithm.
ELEMENT_RADIUS_M = 0.002
# Past three and a half times the frequency it is cut for, an element's pattern breaks into
# lobes its impedance doesn't show: nothing is said there (judgement, no source).
MAX_MULTIPLE = 3.5
# Near twice that frequency the closed form below runs off to many kilohms; the real figure
# depends on the wire and the cable and needs measuring, so none is given where sin^2(kl/2) is
# below this, about 10 % either side of twice (judgement, no source).
ANTI_RESONANCE_SIN2 = 0.1


def dipole_impedance(
    total_m: float, f_mhz: float, radius_m: float = ELEMENT_RADIUS_M
) -> tuple[complex, float]:
    """The feed-point impedance of a thin centre-fed dipole ``total_m`` long at ``f_mhz``, by
    the induced-EMF method with a sinusoidal current: the closed form in sine and cosine
    integrals for its resistance and reactance at the current maximum (as in C. A. Balanis,
    *Antenna Theory*, ch. 8), referred to the feed by dividing by sin^2(kl/2). Also returns
    that sin^2, which is near 0 where the form stops being usable (even multiples of a half
    wave, where the feed sits at a current minimum)."""
    k = 2 * math.pi * f_mhz / _C
    kl = k * total_m
    si1, ci1 = sici(kl)
    si2, ci2 = sici(2 * kl)
    _, cia = sici(2 * k * radius_m * radius_m / total_m)
    r = (
        _ETA0
        / (2 * math.pi)
        * (
            _EULER
            + math.log(kl)
            - ci1
            + 0.5 * math.sin(kl) * (si2 - 2 * si1)
            + 0.5 * math.cos(kl) * (_EULER + math.log(kl / 2) + ci2 - 2 * ci1)
        )
    )
    x = (
        _ETA0
        / (4 * math.pi)
        * (2 * si1 + math.cos(kl) * (2 * si1 - si2) - math.sin(kl) * (2 * ci1 - ci2 - cia))
    )
    s2 = math.sin(kl / 2) ** 2
    return complex(float(r), float(x)) / max(s2, 1e-12), s2


def mismatch_loss_db(z: complex, z0: float = RECEIVER_OHMS) -> float:
    """The power lost to reflection when ``z`` feeds an input of ``z0``: -10 log10(1 - |G|^2),
    with G = (z - z0) / (z + z0)."""
    g = abs((z - z0) / (z + z0)) ** 2
    return -10 * math.log10(max(1 - g, 1e-12))


def element_loss_db(element: str, length_cm: float, f_mhz: float) -> float | None:
    """How far below a matched antenna an element ``length_cm`` long delivers at ``f_mhz``:
    rabbit ears (``dipole``, each arm that long) or a rod or whip (``monopole``, which over its
    other half has half the impedance of a dipole twice its length, by image theory). None where
    no number can be given: near twice the frequency it is cut for, and past ``MAX_MULTIPLE``."""
    multiple = f_mhz * length_cm / QUARTER_WAVE
    if multiple > MAX_MULTIPLE:
        return None
    z, s2 = dipole_impedance(2 * length_cm / 100, f_mhz)
    if multiple > 1 and s2 < ANTI_RESONANCE_SIN2:
        return None
    return mismatch_loss_db(z / 2 if element == "monopole" else z)


# -- 2. what a loss costs in signal to noise -----------------------------------------------------

# ITU-R P.372-18, section 6.1, Table 1: the median external noise figure is
# Fa = c - d log10(f MHz), in dB over thermal noise (kT0b). Residential areas: c = 72.5,
# d = 27.7, given for 0.3-250 MHz and carried on above it, where it falls under the receiver's
# own noise either way; galactic noise: c = 52.0, d = 23.0. The larger counts. Residential is
# the middle of the table's places: in a city a loss costs less, in quiet countryside more.
RESIDENTIAL = (72.5, 27.7)
GALACTIC = (52.0, 23.0)
# The receiver's own noise figure: judgement, 6 dB, between the 3.5 dB of the R820T family's
# datasheet (as its maker quotes it) and about 8 dB measured informally on an RTL-SDR Blog V4.
RECEIVER_NF_DB = 6.0


def external_noise_db(f_mhz: float) -> float:
    """The median external noise figure at ``f_mhz``, dB over thermal (P.372, as above)."""
    lg = math.log10(f_mhz)
    return max(RESIDENTIAL[0] - RESIDENTIAL[1] * lg, GALACTIC[0] - GALACTIC[1] * lg)


def snr_cost_db(loss_db: float, f_mhz: float) -> float:
    """What a loss of ``loss_db`` before the receiver costs in signal to noise at ``f_mhz``.
    A loss in the antenna lowers the signal and the outside noise alike and leaves the
    receiver's own noise as it was: with noise factors fa (outside) and fr (the receiver), the
    system's noise referred to the antenna goes from fa + fr - 1 to fa + l (fr - 1), l the loss
    as a ratio (the operating noise factor as P.372 defines it)."""
    fa = 10 ** (external_noise_db(f_mhz) / 10)
    fr = 10 ** (RECEIVER_NF_DB / 10)
    lr = 10 ** (loss_db / 10)
    return 10 * math.log10((fa + lr * (fr - 1)) / (fa + fr - 1))


# -- 3. the building -----------------------------------------------------------------------------

PLACES = ("indoors", "window", "outdoors", "roof")
# Building entry loss, dB below outside at the same height (as ITU-R P.2040 defines it):
# - by a window, on the side facing out: 5 dB. ITU-R Report P.2346 (broadcast measurements in UK
#   homes): rooms on the transmitter's side lost 5.4 dB at the median, 10.3 dB on the far side;
#   ordinary glass itself takes well under 1 dB (P.2040, Table 3).
# - inside: 9 dB below 300 MHz, 8 dB from 300 MHz. P.2346: medians of 9.1 dB at 220 MHz in
#   German homes and 8.1 dB at UHF in UK homes (7.0-8.5 dB in Germany). Rooms on the far side
#   lose 10-18 dB, and P.2109's model of ordinary ("traditional") buildings gives about 14 dB.
# - metal-coated (energy-saving) glass or foil-backed insulation, inside or by a window: 20 dB
#   more. P.2109's model of "thermally efficient" buildings sits about 17-27 dB over its
#   traditional one, and P.2346 reports 20-30 dB in a metallised office.
# The lines below say "roughly 7-15 dB" for walls (the medians above up to P.2109's traditional
# figure) and "20-40 dB" behind metal-coated glass (P.2346's 20-30 dB, and P.2109's thermally
# efficient median, about 31 dB at 1 GHz and 40 dB at 100 MHz); the figures taken are the lower,
# so that a band is not marked down for a loss it may not have.
# Outside and on a roof: 0 by definition. Height gains about as much as walls lose (P.2346), but
# by how much depends on the floor and the view, so no figure is given for it.
WINDOW_DB = 5.0
INDOORS_DB = ((300.0, 9.0), (math.inf, 8.0))  # (below this MHz, dB)
COATED_DB = 20.0


def building_loss_db(place: str | None, f_mhz: float, coated_glass: bool = False) -> float:
    """The loss of standing ``place`` (None: not said, counted as outside) at ``f_mhz``."""
    if place == "window":
        loss = WINDOW_DB
    elif place == "indoors":
        loss = next(db for below, db in INDOORS_DB if f_mhz < below)
    else:
        return 0.0
    return loss + (COATED_DB if coated_glass else 0.0)


# -- 4. the band's signals, and the levels -------------------------------------------------------

# How far a band's signals typically stand over what is needed, with an antenna made for them,
# outside: the margin a lossy antenna and walls eat into.
# - strong, 40 dB. Measured 2026-11-29 with the receiver check's reference sweep (an RTL-SDR Blog
#   V4 at 40 dB gain, its kit whip indoors): the strongest FM stations stood 38-41 dB over the
#   noise floor. Measured indoors with a whip, so it errs low; taken for TV, digital radio and
#   mobile networks too (judgement, no source).
# - medium 13 dB and weak 7 dB: judgement, no source, set so that the building losses above take
#   a band its antenna is made for from likely to possible inside (medium) or by a window (weak).
# - local: as medium, and never above possible: low-power radios are heard by how near they are,
#   which no antenna changes.
HEADROOM_DB = {"strong": 40.0, "medium": 13.0, "weak": 7.0, "local": 13.0}
LIKELY_DB = 6.0  # judgement, no source: this much margin is likely; from 0 to it, possible
# Tuned and near, as an antenna's own fit: within 3 dB of signal to noise of an antenna made for
# the frequency (the half-power convention), within 10 dB (judgement, no source).
TUNED_DB = 3.0
NEAR_DB = 10.0


@dataclass(frozen=True)
class Shape:
    """What decides an antenna's tuning: an element of a length (None: not said), or the fixed
    ranges it is made for, the loss it keeps inside them, and whether a filter keeps everything
    else out (``deaf``: it passes nothing the receiver can use by itself)."""

    element: str | None = None  # "dipole" (each arm) or "monopole"
    length_cm: float | None = None
    # The usual lengths of an element of its kind, in the page's steps (from, to, step, cm):
    # what a band is judged over while its length isn't said.
    lengths: tuple[float, float, float] | None = None
    tuned: tuple[Range, ...] = ()
    near: tuple[Range, ...] = ()
    loss_db: float = 0.0
    filtered: bool = False
    deaf: bool = False


@dataclass(frozen=True)
class Point:
    """How an antenna fits one frequency: its fit, the signal-to-noise cost of its loss (None:
    no number), and ``twice`` near twice the frequency an element is cut for."""

    fit: str
    cost_db: float | None
    twice: bool = False


def _inside(f: float, ranges: Iterable[Range]) -> bool:
    return any(lo <= f <= hi for lo, hi in ranges)


def point(shape: Shape, f_mhz: float) -> Point:
    """How ``shape`` fits ``f_mhz``."""
    if shape.deaf:
        return Point(DEAF, None)
    if shape.element is not None:
        if shape.length_cm is None:
            return Point(UNKNOWN, None)
        loss = element_loss_db(shape.element, shape.length_cm, f_mhz)
        if loss is None:
            return Point(OFF, None, twice=f_mhz * shape.length_cm / QUARTER_WAVE < MAX_MULTIPLE)
        cost = snr_cost_db(loss, f_mhz)
        return Point(TUNED if cost <= TUNED_DB else NEAR if cost <= NEAR_DB else OFF, cost)
    if _inside(f_mhz, shape.tuned):
        return Point(TUNED, snr_cost_db(shape.loss_db, f_mhz))
    if shape.filtered:
        return Point(DEAF, None)
    return Point(NEAR if _inside(f_mhz, shape.near) else OFF, None)


# Where a fit has no number: the level by fit and class (rows), before the class's rules.
_COARSE = {
    NEAR: {"strong": LIKELY, "medium": POSSIBLE, "local": POSSIBLE, "weak": UNLIKELY},
    UNKNOWN: {"strong": POSSIBLE, "medium": POSSIBLE, "local": POSSIBLE, "weak": UNLIKELY},
    OFF: {"strong": POSSIBLE, "medium": UNLIKELY, "local": UNLIKELY, "weak": UNLIKELY},
    DEAF: {"strong": UNLIKELY, "medium": UNLIKELY, "local": UNLIKELY, "weak": UNLIKELY},
}


def level(fit: str, cost_db: float | None, cls: str, place_db: float) -> tuple[str, float | None]:
    """The level and its score (the margin in dB; None where the antenna's loss has no number)
    for a fit with that cost, in a band of class ``cls``, behind ``place_db`` of building."""
    if cost_db is not None:
        margin = HEADROOM_DB[cls] - cost_db - place_db
        lvl = LIKELY if margin >= LIKELY_DB else POSSIBLE if margin >= 0 else UNLIKELY
        score: float | None = round(margin, 1)
    else:
        lvl, score = _COARSE.get(fit, _COARSE[OFF])[cls], None
    if cls == "strong" and fit != DEAF and _RANK[lvl] < _RANK[POSSIBLE]:
        lvl = POSSIBLE  # strong broadcast comes through almost anything unfiltered
    if cls == "local" and _RANK[lvl] > _RANK[POSSIBLE]:
        lvl = POSSIBLE  # heard by how near they are, whatever the antenna
    return lvl, score


# Below it, an antenna not made for the band has brought a strong station in, but none has been
# measured to do it every time: possible at best.
HF_MHZ = 30.0


def _level_at(p: Point, f_mhz: float, cls: str, place_db: float) -> tuple[str, float | None]:
    """``level`` for point ``p`` at ``f_mhz``, held at possible below ``HF_MHZ`` unless tuned."""
    lvl, score = level(p.fit, p.cost_db, cls, place_db)
    if f_mhz < HF_MHZ and p.fit != TUNED and lvl == LIKELY:
        lvl = POSSIBLE
    return lvl, score


def samples(lo: float, hi: float, n: int = 7) -> list[float]:
    """Where a band is tried: its middle, or for one more than 5 % wide the middles of ``n``
    equal stretches across it (never its very edges, which it shares with its neighbours)."""
    if hi <= lo * 1.05:
        return [math.sqrt(lo * hi)]
    step = math.log(hi / lo) / n
    return [lo * math.exp((i + 0.5) * step) for i in range(n)]


# -- the words -----------------------------------------------------------------------------------

STRONG_LINE = "Strong stations such as FM come in on almost any antenna."
HEIGHT_LINE = (
    "Height and a clear view toward the transmitters matter about as much as walls, "
    "and more than the antenna's type."
)
NOTE_LINE = (
    "An estimate from the antenna's kind, length and place, not a measurement: what is "
    "on the air near you, the walls and the height decide the rest. A look around "
    "shows what it really hears."
)
PLACE_LINES = {
    "indoors": "Inside a brick or concrete home, signals are much weaker than outside (roughly "
    "7\u201315 dB less); energy-saving windows with a metal coating can block nearly "
    "all of them (20\u201340 dB).",
    "window": "By a window on the side facing the transmitters, signals are a little weaker "
    "than outside (a few dB); glass with a metal coating can block nearly all of "
    "them (20\u201340 dB).",
    "outdoors": "Outside, no walls are in the way; buildings and hills around still block what "
    "is behind them.",
    "roof": "On the roof, higher and in the open: that helps more than a better antenna.",
    None: "Where it stands isn't said. Inside a brick or concrete home, signals are much "
    "weaker than outside (roughly 7\u201315 dB less).",
}
COATED_LINE = (
    "Windows with a metal coating block nearly all of the signal (20\u201340 dB): "
    "an open window or outside does far better."
)
UNTUNED = "Outside what this receiver tunes."
NO_LENGTH = "Its length decides which bands it suits: give its length to see them."
GENERIC_BAND = "What is on the air near you decides the rest."
SOME_LENGTHS = "Some lengths suit this band and some don't: give its length to see."
# What it suits while its length isn't said: what comes in at any length, then what the length
# would settle; or, with nothing sure at any length, only the second.
ANY_LENGTH = (
    "{what} {are} likely on {said} of any usual length. Give its length to see which "
    "other bands it suits."
)
NONE_AT_ANY_LENGTH = "Which bands it suits depends on its length: give its length to see them."


@dataclass(frozen=True)
class Words:
    """What an antenna's sentences say of it: ``lead`` ("This antenna is made for 1090 MHz",
    "At 52 cm each it suits about 120-170 and 400-460 MHz"), ``tuned`` (the headline, "Made
    for 1090 MHz.", "Suits about 120-170 MHz."), whether a filter may be built in, and a dish's
    own reason."""

    lead: str
    tuned: str
    filter_maybe: bool = False
    deaf_why: str | None = None


def _place_why(place: str | None, coated: bool) -> str:
    if coated and place in ("indoors", "window"):
        return (
            "Metal-coated windows take 20\u201340 dB, and this band has little to spare: an "
            "open window or outside helps."
        )
    if place == "window":
        return "A window costs a few dB, and this band has little to spare: outside helps."
    return (
        "Walls take roughly 7\u201315 dB, and this band has little to spare: by a window or "
        "outside helps."
    )


def _antenna_why(p: Point, cls: str, words: Words) -> str:
    if p.fit == UNKNOWN:
        return NO_LENGTH
    if p.fit == DEAF:
        return words.deaf_why or f"{words.lead}, and its filter keeps everything else out."
    if cls == "strong":
        unless = ", unless it has a filter built in" if words.filter_maybe else ""
        return f"{words.lead}; strong signals such as these often come through anyway{unless}."
    if p.fit == TUNED:
        return f"{words.lead}, but it hears a few dB less than an antenna made for this band."
    if p.fit == NEAR:
        return f"{words.lead}; it hears this band, less well."
    if p.twice:
        return f"{words.lead}; near twice that, it matches badly."
    return f"{words.lead}; this band is outside it."


def band_reach(
    shape: Shape,
    lo: float,
    hi: float,
    cls: str,
    band_why: str | None,
    place: str | None,
    coated: bool,
    tunes: Sequence[Range],
    words: Words,
) -> dict[str, Any]:
    """How likely a band from ``lo`` to ``hi`` MHz is: ``level``, ``why`` (one line), ``score``
    (the margin in dB, or None) and ``fit`` (how the antenna fits it; None outside the tuner),
    at the best point of the band the tuner reaches."""
    tried = [f for f in samples(lo, hi) if _inside(f, tunes)]
    if not tried:
        return {"level": UNLIKELY, "why": UNTUNED, "score": None, "fit": None}
    if shape.element is not None and shape.length_cm is None and shape.lengths is not None:
        return _any_length(shape, tried, cls, band_why, place, coated)
    best: tuple[tuple[int, int, float], str, float | None, Point, float] | None = None
    for f in tried:
        p = point(shape, f)
        lvl, score = _level_at(p, f, cls, building_loss_db(place, f, coated))
        key = (_RANK[lvl], _FIT_RANK[p.fit], -math.inf if score is None else score)
        if best is None or key > best[0]:
            best = (key, lvl, score, p, f)
    assert best is not None
    _, lvl, score, p, f = best
    # What holds it back: the antenna (not made for the band, or worse than one that is), else
    # the place; a strong band that comes in anyway, and one held back by neither, say the
    # band's own line.
    as_made = level(TUNED, 0.0, cls, building_loss_db(place, f, coated))[0]
    outside = _level_at(p, f, cls, 0.0)[0]
    not_made = p.fit in (DEAF, UNKNOWN) or (
        p.fit == OFF and not (cls == "strong" and lvl == LIKELY)
    )
    if not_made or _RANK[as_made] > _RANK[lvl]:
        why = _antenna_why(p, cls, words)
    elif _RANK[outside] > _RANK[lvl]:
        why = _place_why(place, coated)
    else:
        why = band_why or GENERIC_BAND
    return {"level": lvl, "why": why, "score": score, "fit": p.fit}


def _any_length(
    shape: Shape,
    tried: Sequence[float],
    cls: str,
    band_why: str | None,
    place: str | None,
    coated: bool,
) -> dict[str, Any]:
    """A band with an element whose length isn't said, judged at every usual length of its kind
    (``Shape.lengths``): likely when even the worst length leaves it likely, possible when some
    lengths do or leave it possible, unlikely when none does. ``score`` is the worst length's,
    or None when some length has no number. ``fit`` stays unknown."""
    lo, hi, step = shape.lengths or (0.0, 0.0, 1.0)

    def at_each(place_db: Callable[[float], float]) -> list[tuple[str, float | None]]:
        out = []
        for i in range(round((hi - lo) / step) + 1):
            s = replace(shape, length_cm=lo + i * step)
            best: tuple[tuple[int, float], str, float | None] | None = None
            for f in tried:
                p = point(s, f)
                lvl, score = _level_at(p, f, cls, place_db(f))
                key = (_RANK[lvl], -math.inf if score is None else score)
                if best is None or key > best[0]:
                    best = (key, lvl, score)
            assert best is not None
            out.append((best[1], best[2]))
        return out

    here = at_each(lambda f: building_loss_db(place, f, coated))
    ranks = [_RANK[lvl] for lvl, _ in here]
    if min(ranks) == _RANK[LIKELY]:
        lvl, why = LIKELY, band_why or GENERIC_BAND
    elif max(ranks) == _RANK[LIKELY]:
        lvl, why = POSSIBLE, SOME_LENGTHS
    else:
        lvl = POSSIBLE if max(ranks) == _RANK[POSSIBLE] else UNLIKELY
        outside = max(_RANK[x] for x, _ in at_each(lambda f: 0.0))
        why = _place_why(place, coated) if outside > max(ranks) else band_why or GENERIC_BAND
    scores = [score for _, score in here]
    worst = None if any(x is None for x in scores) else min(x for x in scores if x is not None)
    return {"level": lvl, "why": why, "score": worst, "fit": UNKNOWN}


# -- the finer curve: where the antenna itself is tuned ------------------------------------------

_GRID = np.geomspace(SCALE[0], SCALE[1], 512)


def _sig(x: float) -> float:
    return float(f"{x:.3g}")


@lru_cache(maxsize=256)
def tuning(shape: Shape) -> tuple[tuple[float, float, str], ...]:
    """Where ``shape`` is tuned or near over the scale, lowest first, as (lo, hi, fit): from its
    fixed ranges, or for an element by trying the scale every 0.8 % (edges to 3 figures)."""
    if shape.deaf:
        return ()
    if shape.element is None:
        out: list[tuple[float, float, str]] = []
        for fit, ranges in ((TUNED, shape.tuned), (NEAR, () if shape.filtered else shape.near)):
            out += [
                (max(lo, SCALE[0]), min(hi, SCALE[1]), fit)
                for lo, hi in ranges
                if hi > SCALE[0] and lo < SCALE[1]
            ]
        return tuple(sorted(out))
    if shape.length_cm is None:
        return ()
    fits = [point(shape, float(f)).fit for f in _GRID]
    out = []
    start = 0
    for i in range(1, len(fits) + 1):
        if i == len(fits) or fits[i] != fits[start]:
            if fits[start] in (TUNED, NEAR):
                lo = SCALE[0] if start == 0 else math.sqrt(_GRID[start - 1] * _GRID[start])
                hi = SCALE[1] if i == len(fits) else math.sqrt(_GRID[i - 1] * _GRID[i])
                out.append((_sig(lo), _sig(hi), fits[start]))
            start = i
    return tuple(out)


def cut(
    segments: Iterable[tuple[float, float, str]], tunes: Sequence[Range]
) -> list[dict[str, Any]]:
    """``segments`` within what a tuner tunes, as ``{lo, hi, fit}``, lowest first."""
    out = []
    for lo, hi, fit in segments:
        for tlo, thi in tunes:
            a, b = max(lo, tlo), min(hi, thi)
            if b > a:
                out.append({"lo": a, "hi": b, "fit": fit})
    return sorted(out, key=lambda x: (x["lo"], x["hi"]))


def mhz_words(f: float) -> str:
    """A frequency as a person says it, rounded to what an estimate is worth: 27.1, 88, 120,
    1090."""
    if f >= 100:
        return str(round(f / 10) * 10)
    if f >= 30:
        return str(round(f))
    return f"{f:.1f}".rstrip("0").rstrip(".")


def span_words(ranges: Sequence[Range]) -> str | None:
    """Ranges as said in a sentence ("about 120-170 and 400-460 MHz"); None for none."""
    if not ranges:
        return None
    parts = [f"{mhz_words(lo)}\u2013{mhz_words(hi)}" for lo, hi in ranges]
    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"about {joined} MHz"
