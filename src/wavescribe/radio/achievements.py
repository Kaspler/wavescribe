# SPDX-License-Identifier: Apache-2.0
"""Achievements: a few small firsts, noted when Wavescribe itself checks them.

The definitions are in ``achievements.toml``, in the order they are listed. Each is set once,
at the moment of its evidence, by engine code that already runs for its own sake: the store
keeping a line (``Store.add_transcript``) or a translation (``Store.add_translations``), and
Radio reading a station's name (``RadioService.adopt_rds_names`` for running stations, a
scan's names as they go into the catalogue). Nothing else writes one: no page, API route or
command. The store keeps only which were reached and when (table ``achievements``), apart from
the text, so they stay when old text is deleted.

Only radio open to everyone counts: broadcast and amateur, the classes that never ask "I may
receive this" first (``OPEN``). A line of any other class (utility, private, digital, or one
this version doesn't know) counts toward none of them, alone or beside another line, whatever is
kept of it; so does a line another Wavescribe sent, since this machine didn't hear it.

- ``first_words``: a line stored from a station on one of this machine's receivers.
- ``name_off_the_air``: a broadcast station's RDS name, read at least twice
  (``dsp.rds.RdsInfo.name``), on a running station or in a scan.
- ``two_receivers``: lines stored from two receivers that began within ``TOGETHER_S`` of each
  other.
- ``amateurs_talking``: a line stored from an amateur station on a receiver.
- ``first_translation``: a translation stored, of a line from any station of this machine,
  internet stations included.
- ``up_with_the_birds``: a line stored from any station of this machine that began between
  04:00 and 06:00 by this computer's clock (``EARLY_HOURS``).

A line's moment is when it began to be said, so the page can open that moment; a name's is
when it was read.
"""

from __future__ import annotations

import logging
import threading
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe.log import event
from wavescribe.radio.bandplan import class_of

if TYPE_CHECKING:
    from wavescribe.config import Station
    from wavescribe.pipeline import Result
    from wavescribe.radio.scan import Signal

log = logging.getLogger(__name__)

DEFINITIONS_PATH = Path(__file__).with_name("achievements.toml")
# The only classes that may count: radio meant for everyone, which nobody confirms before
# listening to it (radio/confirmations.py). Every other class never counts.
OPEN = ("broadcast", "amateur")
TOGETHER_S = 60.0  # lines of two receivers that began this close were written at once
EARLY_HOURS = (4, 6)  # up with the birds: from four to six in the morning, local time

FIRST_WORDS = "first_words"
NAME_OFF_THE_AIR = "name_off_the_air"
TWO_RECEIVERS = "two_receivers"
AMATEURS_TALKING = "amateurs_talking"
FIRST_TRANSLATION = "first_translation"
UP_WITH_THE_BIRDS = "up_with_the_birds"


@dataclass(frozen=True)
class Achievement:
    id: str
    title: str
    takes: str  # what it needs, in one line, for a tile not reached yet


@cache
def definitions(path: Path = DEFINITIONS_PATH) -> tuple[Achievement, ...]:
    raw = tomllib.loads(path.read_text("utf-8"))
    out = tuple(Achievement(a["id"], a["title"], a["takes"]) for a in raw["achievement"])
    if len({a.id for a in out}) != len(out):
        raise ValueError(f"{path}: an achievement id is used twice")
    return out


def listing(reached: Mapping[str, float]) -> list[dict[str, Any]]:
    """Every achievement in its order, with when it was reached (None: not yet), as
    ``GET /api/manage/radio/achievements`` gives them."""
    return [
        {"id": a.id, "title": a.title, "takes": a.takes, "reached_at": reached.get(a.id)}
        for a in definitions()
    ]


def counts(station: object) -> bool:
    """Whether what is heard on ``station`` may count: a station of this machine (not another
    Wavescribe's) whose class is open to everyone. A class this version doesn't know is
    private (``bandplan.class_of``), so it never counts."""
    if getattr(station, "remote", None) is not None:
        return False
    privacy = getattr(station, "privacy", None)
    return privacy in OPEN and class_of(station) == privacy


def receiver_of(station: object) -> str | None:
    """The id of the receiver a station is heard on; None for an internet station."""
    sdr = getattr(station, "sdr", None)
    return sdr.device.id if sdr is not None else None


class Recorder:
    """Notes the achievements of one store as the engine's events come. ``write(id, at)``
    keeps one, once (a second write of an id changes nothing) and says whether it was new;
    ``reached`` are the ids kept already. A failure here is logged and never stops what
    called it."""

    def __init__(self, write: Callable[[str, float], bool], reached: Iterable[str] = ()) -> None:
        self._write = write
        self._reached = set(reached)
        self._lock = threading.Lock()
        self._last_line: dict[str, float] = {}  # receiver id -> when its newest line began

    # The events.

    def line_stored(self, result: Result) -> None:
        """A line was stored (``Store.add_transcript``)."""
        try:
            self._line(result)
        except Exception:
            log.exception("noting an achievement for a stored line")

    def translation_stored(self, result: Result) -> None:
        """A line's translations were stored (``Store.add_translations``)."""
        try:
            if result.segment_id is not None and result.translations and counts(result.station):
                self._reach(FIRST_TRANSLATION, result.utterance.t_start)
        except Exception:
            log.exception("noting an achievement for a stored translation")

    def names_read(self, stations: Iterable[Station], status: Mapping[str, Any]) -> None:
        """The running stations' RDS, as the pipeline's status gives it (``rds.ps``: the name
        read at least twice)."""
        try:
            for s in stations:
                if receiver_of(s) is None or not counts(s) or class_of(s) != "broadcast":
                    continue
                if _named(((status.get(s.id) or {}).get("rds") or {}).get("ps")):
                    self._reach(NAME_OFF_THE_AIR, time.time())
                    return
        except Exception:
            log.exception("noting an achievement for a station's name")

    def scan_named(self, signals: Iterable[Signal]) -> None:
        """A scan's signals, as they go into the catalogue: a broadcast station's RDS name."""
        try:
            for s in signals:
                if s.spur or s.privacy != "broadcast":
                    continue
                if _named((s.rds or {}).get("ps")):
                    self._reach(NAME_OFF_THE_AIR, time.time())
                    return
        except Exception:
            log.exception("noting an achievement for a scan's names")

    # What they set.

    def _line(self, result: Result) -> None:
        station = result.station
        if result.segment_id is None or not counts(station):
            return
        t = result.utterance.t_start
        if EARLY_HOURS[0] <= time.localtime(t).tm_hour < EARLY_HOURS[1]:
            self._reach(UP_WITH_THE_BIRDS, t)
        receiver = receiver_of(station)
        if receiver is None:
            return  # an internet station: none of the radio ones
        self._reach(FIRST_WORDS, t)
        if class_of(station) == "amateur":
            self._reach(AMATEURS_TALKING, t)
        with self._lock:
            self._last_line[receiver] = max(t, self._last_line.get(receiver, t))
            together = any(
                abs(t - began) <= TOGETHER_S
                for other, began in self._last_line.items()
                if other != receiver
            )
        if together:
            self._reach(TWO_RECEIVERS, t)

    def _reach(self, achievement_id: str, at: float) -> None:
        if achievement_id in self._reached:
            return
        new = self._write(achievement_id, at)
        self._reached.add(achievement_id)
        if new:
            event(log, "achievement_reached", id=achievement_id)


def _named(ps: object) -> bool:
    return isinstance(ps, str) and bool(ps.strip())
