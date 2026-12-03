# SPDX-License-Identifier: Apache-2.0
"""What a digest says: its points, each with the moments it rests on, the alerts of its window,
how much it read and what it left out, in its own words when nothing stood out (``Digest``);
and, when none is made, why, in words a person reads (``Unavailable``, ``NoModel``, ``Busy``
with what kept the model busy, ``Failed``, ``Cancelled``)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from wavescribe import platform
from wavescribe.digest.grounding import Point
from wavescribe.digest.prompts import TIME_FORMAT, station_names, window_span
from wavescribe.digest.request import Request
from wavescribe.events import local_time
from wavescribe.languages import same_language
from wavescribe.outside.source import place_fields
from wavescribe.radio.weak import left_out as weak_left_out

# What became of a digest. "points": there are some. "nothing_said": nothing was kept from the
# stations read in the window. "not_read": none of them could be read (radio whose text is
# never kept, or a station not running). "nothing_stood_out": what was read held nothing of
# substance, as the model or the selection found. "unsourced": none of the model's points cited
# what it read, or anything there that shares a word with them, so nothing of it is shown.
OUTCOMES = ("points", "nothing_said", "not_read", "nothing_stood_out", "unsourced")
SAMPLE = 10  # reading fewer than one line in this many, a digest says it read a sample

RETRY_S = 60.0  # after a digest that wasn't made: when asking again is worth it

UNHEARD_NAMED = 3  # stretches named one by one; more are counted, and the longest named


class Unavailable(RuntimeError):
    """No language model can make a digest in this run."""


class NoModel(Unavailable):
    """The language model couldn't be loaded for the digest: why, in plain words (modelload)."""


class Busy(RuntimeError):
    """No digest for now: the line of digests is full, the model didn't get to it in time, its
    call kept making way for alerts, or Wavescribe is closing. ``reason`` says which, and the
    message adds when to ask again ("…; try again in a minute"), which ``retry_after_s`` is
    in seconds. ``waited_s`` is how long this one waited, and ``busy_with`` what the model did
    meanwhile (``kept_busy``), when it waited."""

    def __init__(
        self,
        reason: str,
        *,
        retry_after_s: float = RETRY_S,
        again: bool = False,
        waited_s: float | None = None,
        busy_with: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        super().__init__(f"{reason}; try again in {wait_words(retry_after_s)}" if again else reason)
        self.reason = reason
        self.retry_after_s = retry_after_s
        self.waited_s = waited_s
        self.busy_with = [dict(b) for b in busy_with]


class Failed(RuntimeError):
    """The model failed while making the digest; ``__cause__`` is why."""


class Cancelled(RuntimeError):
    """The digest was cancelled by its id (``Digester.cancel``) before it was made."""


CANCELLED = "the digest was cancelled"


# Of the kinds of the model's work (pipeline.py, ``work_kind``): those whose names are worth
# saying (a station's, an alert rule's), and those a digest's call under way stops for.
NAMED = ("translation", "rules", "check")
STOPPED_FOR = ("alert", "check", "question", "other", "model")


def kept_busy(
    spent: Mapping[tuple[str, tuple[str, ...]], float], *, own: str = "", named: bool = True
) -> list[dict[str, Any]]:
    """What the model spent a digest's wait on, the most first: ``{"kind", "names",
    "seconds"}`` per kind of work, from the seconds ``Pipeline.llm_spent`` gives. ``names`` are
    the stations translated or the alert rules read for, those that took longest first, when
    ``named``: another machine learns no name. The calls of the digest ``own`` aren't counted,
    and of the rest only what took a tenth of the time or more, three kinds at most."""
    seconds: dict[str, float] = {}
    names: dict[str, dict[str, float]] = {}
    for (kind, about), s in spent.items():
        if kind == "digest" and about == (own,):
            continue
        seconds[kind] = seconds.get(kind, 0.0) + s
        for name in about if kind in NAMED else ():
            of = names.setdefault(kind, {})
            of[name] = of.get(name, 0.0) + s
    total = sum(seconds.values())
    rows = [
        {
            "kind": kind,
            "names": sorted(names.get(kind, {}), key=lambda n: -names[kind][n]) if named else [],
            "seconds": round(s, 1),
        }
        for kind, s in sorted(seconds.items(), key=lambda kv: -kv[1])
        if s > 0 and s >= total / 10
    ]
    return rows[:3]


def busy_words(row: Mapping[str, Any]) -> str:
    """One row of ``kept_busy`` in words: "live translation of A and B", "the alert rule
    'x'"."""
    kind, names = row["kind"], list(row["names"])
    shown = names[:3] + (["others"] if len(names) > 3 else [])
    rules = listed_words([f"'{n}'" for n in names[:3]] + (["others"] if len(names) > 3 else []))
    plural = "s" if len(names) > 1 else ""
    if kind == "translation":
        return "live translation" + (f" of {listed_words(shown)}" if shown else "")
    if kind == "rules":
        return f"the alert rule{plural} {rules}" if names else "alert rules"
    if kind == "check":
        if names:
            return f"checks of what the alert rule{plural} {rules} matched"
        return "checks of keyword matches"
    return {
        "alert": "alerts being translated",
        "question": "questions",
        "digest": "other digests",
        "later": "stored text being translated on request",
    }.get(kind, "other requests")


def listed_words(items: Sequence[str]) -> str:
    """One, "a and b" or "a, b and c"; nothing for none."""
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def wait_words(seconds: float) -> str:
    """A wait in round words: "20 seconds", "a minute", "4 minutes"."""
    if seconds < 50:
        return "a second" if seconds < 1.5 else f"{round(seconds)} seconds"
    minutes = round(seconds / 60)
    return "a minute" if minutes <= 1 else f"{minutes} minutes"


# A digest that failed for any reason but a model that couldn't answer: the same words here and
# on another machine.
FAILED = (
    "the digest couldn't be made: something unexpected went wrong, and the log on the "
    "Wavescribe machine says what; ask for it again"
)


def not_made(why: str) -> str:
    """A digest no model could make, and why (a plain sentence, modelload.py): two sentences,
    never a second colon after the first."""
    why = why.strip().rstrip(".")
    return f"the digest couldn't be made. {why[:1].upper()}{why[1:]}"


@dataclass
class Digest:
    request: Request
    names: dict[str, str]
    said: dict[str, int]
    skipped: int
    alerts: list[dict[str, Any]]
    rows: dict[int, dict[str, Any]]
    read: int = 0  # utterances the model read
    calls: int = 0  # to the model
    points: list[Point] = field(default_factory=list)
    uncited: int = 0  # points the model gave without a source it was given, left out
    nothing: bool = False  # every reply said nothing of substance was said
    note: str | None = None  # why there are no points otherwise
    unread: dict[str, str] = field(default_factory=dict)  # station -> why it wasn't read
    model: str | None = None
    # Where the model ran: built_in, program (on this Mac, or the person's own computer) or
    # online (outside/); and ``place``, which of those, as it is kept with the summary
    # (``outside.source.PLACES``: built_in, this_mac, own_computer, online).
    where: str = "built_in"
    place: str = "built_in"
    kept_here: int = 0  # lines said on radio that isn't sent online, left out of the prompts
    timings: dict[str, int] = field(default_factory=dict)
    gaps: list[tuple[float, float]] = field(default_factory=list)  # nothing was heard in them
    music: list[str] = field(default_factory=list)  # stations whose music was dropped in it
    weak: int = 0  # lines heard through hiss, left out (radio/weak.py)

    def carries(self) -> tuple[list[str], set[str]]:
        """Every station whose name or words it carries (its own, its alerts' that carry
        words) and the classes those words were heard under: who may read it, or hear it read
        aloud, follows from them, as for those lines."""
        named = list(self.request.stations)
        classes = {u.get("privacy") for u in self.rows.values()}
        for a in self.alerts:
            named += a.get("stations") or []
            if any(a.get(k) for k in ("quote", "terms", "reason", "summaries")):
                classes.update(a.get("privacy") or ())
        return named, {c for c in classes if c}

    def stations_of(self, point: Point) -> list[str]:
        """The stations a point's sources were heard on."""
        return list(dict.fromkeys(self.rows[i]["station"] for i in point.ids))

    def heard_on(self, point: Point) -> str:
        """Who said it, as a point starts: "Deutschlandfunk: ", and nothing for "now", which is
        about one station."""
        if self.request.kind == "now":
            return ""
        english = same_language(self.request.language, "en")
        return f"{station_names(self.stations_of(point), self.names, english)}: "

    def numbered(self) -> dict[int, int]:
        """Utterance id -> its number among the sources, in the order the points cite them."""
        out: dict[int, int] = {}
        for p in self.points:
            for i in p.ids:
                out.setdefault(i, len(out) + 1)
        return out

    @property
    def outcome(self) -> str:
        if self.points:
            return "points"
        if not sum(self.said.values()):
            return "not_read" if len(self.unread) == len(self.request.stations) else "nothing_said"
        if not self.calls and self.kept_here:  # what was said may not go to the model online
            return "not_read"
        return "nothing_stood_out" if self.nothing or not self.calls else "unsourced"

    def coverage(self) -> str:
        """How much of what was said the model read: "all 12 lines", "92 of 417 lines", "a
        sample: 252 of 259,200 lines"."""
        said = sum(self.said.values())
        if self.read >= said:
            return f"all {_lines(said)}"
        sample = "a sample: " if self.read * SAMPLE < said else ""
        return f"{sample}{self.read:,} of {_lines(said)}"

    def sampled(self) -> bool:
        """Whether the model read only some of what was said, beyond the songs, idents,
        repeats and weak-signal lines left out: an even sample of each station over the
        window."""
        return self.read + self.skipped + self.weak + self.kept_here < sum(self.said.values())

    def notice(self) -> str | None:
        """Who wrote the digest, from what: None when the model wasn't asked. With the
        weak-signal lines it left out, and ``unheard``, when nothing was heard for part of the
        window."""
        if not self.calls:
            return None
        heard = ", spread evenly" if self.sampled() else " heard"
        model = self.model or "a model"
        by = {
            "built_in": "the local model",
            "this_mac": f"{model} in a model program on this {platform.MACHINE}",
            "own_computer": f"{model} on another computer of yours",
            "online": f"{model} online",
        }.get(self.place, "the local model")
        written = (
            f"Written by {by} from {self.coverage()}{heard} "
            f"{_clock_span(self.request)}; it can miss things or get them wrong."
        )
        weak = f"{weak_left_out(self.weak)}." if self.weak else None
        return " ".join(s for s in (written, weak, self.unheard()) if s)

    def unheard(self) -> str | None:
        """That nothing was heard for part of the window, when the store says so (``gaps``):
        the window's length says nothing of how long anything listened."""
        r = self.request
        if not self.gaps:
            return None
        if self.gaps[0][0] <= r.since and self.gaps[0][1] >= r.until:
            return (
                "Nothing was written down from any station in that time: Wavescribe may not "
                "have been listening."
            )
        day = datetime.fromtimestamp(r.since).date() != datetime.fromtimestamp(r.until).date()
        fmt = f"{'%a ' if day else ''}{TIME_FORMAT}"

        def named(a: float, b: float) -> str:
            if a <= r.since:
                return f"before {local_time(b, fmt)}"
            if b >= r.until:
                return f"after {local_time(a, fmt)}"
            return f"between {local_time(a, fmt)} and {local_time(b, fmt)}"

        if len(self.gaps) > UNHEARD_NAMED:
            minutes = round(sum(b - a for a, b in self.gaps) / 60)
            took = (
                f"{minutes} min" if minutes < 120 else f"{minutes // 60} h {minutes % 60:02d} min"
            )
            longest = max(self.gaps, key=lambda gap: gap[1] - gap[0])
            return (
                f"Nothing was heard for {took} of that time, in {len(self.gaps)} stretches, the "
                f"longest {named(*longest)}."
            )
        parts = [named(a, b) for a, b in self.gaps]
        listed = f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else parts[0]
        return f"Nothing was heard {listed}."

    def text(self) -> str:
        """The digest as plain text: a point a line with the numbers of its sources, or the
        sentences that say why there are none, in words of Wavescribe's own (and, when the
        model wasn't asked and so there is no notice, ``unheard``)."""
        if self.outcome == "points":
            n = self.numbered()
            return "\n".join(
                f"- {self.heard_on(p)}{p.text} [{', '.join(str(n[i]) for i in p.ids)}]"
                for p in self.points
            )
        unheard = None if self.calls else self.unheard()
        return " ".join(s for s in (self._none(), unheard) if s)

    def _none(self) -> str:
        """Why there are no points."""
        outcome = self.outcome
        said = sum(self.said.values())
        unread = ", ".join(f"{self.names.get(s, s)} ({why})" for s, why in self.unread.items())
        unread = f"Not read: {unread}." if unread else ""
        if outcome == "nothing_said":
            heard = [s for s in self.request.stations if s not in self.unread]
            when = (
                _clock_span(self.request)
                if self.request.past
                else f"in the last {self.request.minutes:.0f} minutes"
            )
            where = f"{station_names(heard, self.names)} {when}"
            if not self.music:
                return f"Nothing was said on {where}. {unread}".strip()
            # Not "nothing was said": a voice over a song goes with the song.
            who = ("it" if len(heard) == 1 else "they") if self.music == heard else None
            who = who or station_names(self.music, self.names)
            return (
                f"Nothing said was written down from {where}: {who} played music, which isn't "
                f"transcribed. {unread}"
            ).strip()
        if outcome == "not_read":
            return unread
        if outcome == "nothing_stood_out" and not self.calls and self.weak:
            rest = ", the rest music, station idents and repeats" if self.skipped else ""
            return (
                f"Nothing to read among the {_lines(said)} said: {weak_left_out(self.weak)}{rest}."
            )
        if outcome == "nothing_stood_out" and not self.calls:
            return f"Only music, station idents and repeats among the {_lines(said)} said."
        if outcome == "nothing_stood_out":
            return f"Nothing stood out in the {_lines(self.read)} read of {said:,} said."
        return self.note or ""

    def payload(self) -> dict[str, Any]:
        n = self.numbered()
        r = self.request
        return {
            "id": r.id,
            "kind": r.kind,
            "language": r.language,
            "stations": list(r.stations),
            "names": {sid: self.names.get(sid, sid) for sid in r.stations},
            "window": {
                "since": round(r.since),
                "until": round(r.until),
                "minutes": round(r.minutes, 1),
            },
            "counts": {
                "said": sum(self.said.values()),
                "read": self.read,
                "skipped": self.skipped,
                "weak": self.weak,
                "kept_here": self.kept_here,
                "calls": self.calls,
                "uncited": self.uncited,
                "stations": {sid: self.said.get(sid, 0) for sid in r.stations},
            },
            "alerts": [
                {**a, "names": [self.names.get(s, s) for s in a["stations"]]} for a in self.alerts
            ],
            "points": [
                {"text": p.text, "stations": self.stations_of(p), "sources": [n[i] for i in p.ids]}
                for p in self.points
            ],
            "sources": [
                {"n": k, **self.rows[i], "name": self.names.get(self.rows[i]["station"])}
                for i, k in n.items()
            ],
            "outcome": self.outcome,
            "unread": dict(self.unread),
            "notice": self.notice(),
            "text": self.text(),
            # Made by an AI model, for programs: true once the model wrote any of it (``model``
            # names it); false when the model wasn't asked and the words are Wavescribe's own.
            "ai_generated": self.calls > 0,
            "model": self.model,
            "where": self.where,
            "online": self.where == "online",
            **place_fields(self.place),
            "timings": self.timings,
        }


def _lines(n: int) -> str:
    return f"{n} line" if n == 1 else f"{n:,} lines"


def _clock_span(request: Request) -> str:
    """The window for people: "between 22:05 and 23:05", with the days when it spans two."""
    span = window_span(request)
    return span.split(" on ")[0] if " on " in span else span
