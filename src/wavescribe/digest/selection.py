# SPDX-License-Identifier: Apache-2.0
"""What a digest reads: of each utterance kept in its window, its translation into the reader's
language where there is one, else the words as said (``reading``), less songs, idents, repeats
and lines heard through hiss (``select``); the stations' shares of the prompts
(``plan_prompts``) and each prompt's parts (``in_parts``); the stretches nothing was heard in
(``gaps``, ``unheard``), the stations nothing could be read of (``unread``) and the alerts
announced in it (``alerts``).

Input is bounded. Lines heard as another language than the station's (mostly songs), station
idents and repeats are skipped, and so are lines heard through hiss on a weak FM station
(``weak``, radio/weak.py), which the digest counts and says it left out. Each station then gets
a fair share of ``DIGEST_CHARS``, at most one prompt (``STAGE_CHARS``), sampled evenly over the
window when it said more. The shares are read in as many prompts as they fill, rounded: reading
the prompt is most of a call's time, so a prompt more is worth it for half a prompt more to
read. The stations are spread over the prompts, whole: one station's programme reads coherently,
its words can't be credited to another station within a prompt, and a quiet station keeps its
share next to a chatty one. A single station is sampled rather than given more prompts: news
repeats itself through the hour, and a story that runs for a few minutes is in an even sample of
a fifth of what was said.

A digest also says when nothing was heard for part of its window, and judges that from the
store, not from when this run started: a run started a minute ago reads what an earlier one
wrote down. The store keeps no record of when a station was listened to, only the lines, and
a stretch without lines is a station playing music as often as Wavescribe not running. What
tells them apart is the other stations: while one of them is written down, Wavescribe is
listening, so only a stretch with no line from any station can be one nobody listened in
(``unheard``), and only when it outlasts what a station heard until then is known to do
(``quiet_limits``, from its pauses of the last day that other stations' lines show Wavescribe
listened through). The start of this run is used one way only: from then on Wavescribe was
listening, so a stretch ends there at the latest."""

from __future__ import annotations

import bisect
import itertools
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wavescribe.digest.request import Request
from wavescribe.languages import same_language
from wavescribe.radio.bandplan import narrower
from wavescribe.radio.policies import Policies
from wavescribe.radio.weak import is_weak
from wavescribe.rules.text import NO_SPACES

if TYPE_CHECKING:
    from wavescribe.config import Station
    from wavescribe.radio.bandplan import Exports
    from wavescribe.store import Store


# One prompt's excerpts, as for Ask: about 3k tokens, which a recent Mac reads in about 10 s.
STAGE_CHARS = 12_000
DIGEST_CHARS = 36_000  # every station's excerpts together: at most three prompts
# A part of a prompt asked about on its own: some 15 excerpts, a few stories, so that a few
# notes cover it to its end. Three calls read a prompt in about the time one does.
PART_CHARS = STAGE_CHARS // 3
EXCERPT_CHARS = 600  # per utterance, rarely reached: a cut one invites the model to guess the rest
HEADER_CHARS = 30  # "[12] Deutschlandfunk, 23:05" and the blank line before it
MIN_WORDS = 3  # fewer are greetings and station idents ("Bom dia.", "Rádio Norte.")
FETCH_PER_STATION = 600  # rows read per station, evenly spread, before the budget

ALERT_ROWS = 500  # the newest alerts looked through for those in the window
SAID_KINDS = ("keyword", "llm")  # alerts about what was said, not about a receiver
# Never announced: still being checked or translated, announced by another alert, or only
# logged, as its severity's actions said (no notification, no voice).
UNANNOUNCED = ("pending", "covered", "logged")

# When a stretch without a line counts as one nobody listened in. On a day of three talk and
# news stations, each went from 3 to 25 minutes without a line (music, mostly) several times
# while another was being written down, yet all of them together never for 4 minutes, apart
# from a restart. So a station's limit is its own: half as long again as its longest pause of
# the last day that other stations' lines show Wavescribe listened through.
QUIET_S = 10 * 60.0  # a limit at least, and the least of a window a stretch takes to be named
QUIET_MAX_S = 60 * 60.0  # and at most: the time before a window in which lines are looked for
QUIET_UNKNOWN_S = 30 * 60.0  # of a station with too few such pauses: longer than any seen
QUIET_MARGIN = 1.5
QUIET_PAUSES = 20  # such pauses a station needs before its own limit is believed
QUIET_HISTORY_S = 24 * 3600.0  # before a window's end: the time its stations' pauses are from
PAUSE_S = 60.0  # between two lines of a station, for it to be a pause
WITNESS_S = 5 * 60.0  # another station written down this often through a pause shows it was one


@dataclass(frozen=True)
class Line:
    """One utterance as the model reads it, with what a point citing it is checked against:
    its other texts (the words as said, its translations) and whether any of them is in the
    reader's language."""

    id: int
    station: str
    t: float
    text: str
    also: tuple[str, ...] = ()
    readers: bool = True  # ``text`` or one of ``also`` is in the reader's language

    @property
    def size(self) -> int:
        return len(self.text) + HEADER_CHARS


@dataclass
class Selection:
    said: dict[str, int]  # utterances per station in the window
    lines: dict[str, list[Line]]  # what the model may read, per station, oldest first
    rows: dict[int, dict[str, Any]]  # the stored utterances behind the lines
    skipped: int = 0  # songs, idents and repeats among the rows read
    weak: int = 0  # lines heard through hiss among them (radio/weak.py), left out
    # Stations whose lines may not go to a model online, with how many were said: their kind
    # of radio isn't sent online (Policy.online), so they are left out of the prompts.
    kept_here: dict[str, int] = field(default_factory=dict)


def reading(u: Mapping[str, Any], language: str) -> str:
    """What the model reads of an utterance: the words as said when they are in the reader's
    language, else their translation into it, else another translation (it reads the language
    of the stations' translations best), else the words as said."""
    text = u["text"]
    if not same_language(u.get("language") or "", language):
        translations = u.get("translations") or {}
        mine = next((t for lang, t in translations.items() if same_language(lang, language)), "")
        text = mine or next(iter(translations.values()), "") or text
    text = " ".join(text.split())
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1] + "…"


def _song(u: Mapping[str, Any]) -> bool:
    """Heard as another language than the station's: mostly a song's lyrics. A guest who
    speaks another language is lost with them, a smaller harm in a digest than lyrics read as
    news."""
    return any(f.startswith("lang:") for f in u.get("flags") or ())


def _filler(text: str) -> bool:
    """A greeting or a station ident. Scripts written without spaces count by characters, two
    to a word."""
    if NO_SPACES.search(text):
        return len(text) < 2 * MIN_WORDS
    return len(text.split()) < MIN_WORDS


def fair_shares(sizes: Mapping[str, int], total: int, cap: int) -> dict[str, int]:
    """Each station's share of ``total`` characters: all it said when that is less than an
    equal share of what the quieter stations leave, else that share; never above ``cap``."""
    shares: dict[str, int] = {}
    left, budget = dict(sizes), total
    while left:
        each = budget // len(left)
        small = {k: v for k, v in left.items() if min(v, cap) <= each}
        if not small:
            shares.update(dict.fromkeys(left, min(each, cap)))
            break
        for k, v in small.items():
            shares[k] = min(v, cap)
            budget -= shares[k]
            del left[k]
    return shares


def quiet_limits(heard: Sequence[tuple[str, float, float]]) -> dict[str, float]:
    """How long each station can go without a line while Wavescribe listens, from ``heard``
    (the station, start and end of every line of a time, oldest first): ``QUIET_MARGIN`` times
    its longest pause that other stations' lines show Wavescribe listened through, between
    ``QUIET_S`` and ``QUIET_MAX_S``. A pause without such lines may be one nobody listened in,
    and teaches nothing; a station with fewer than ``QUIET_PAUSES`` that do (a new one, or the
    only one) gets ``QUIET_UNKNOWN_S``."""
    starts = [start for _, start, _ in heard]
    last: dict[str, float] = {}
    seen: Counter[str] = Counter()
    longest: dict[str, float] = {}
    for sid, start, end in heard:
        before = last.get(sid)
        if before is not None and start - before > PAUSE_S:
            # The lines within a station's pause are other stations', as it has none there.
            within = starts[bisect.bisect_right(starts, before) : bisect.bisect_left(starts, start)]
            edges = [before, *within, start]
            if within and max(b - a for a, b in itertools.pairwise(edges)) <= WITNESS_S:
                seen[sid] += 1
                longest[sid] = max(longest.get(sid, 0.0), start - before)
        last[sid] = end if before is None else max(before, end)
    return {
        sid: min(QUIET_MAX_S, max(QUIET_S, QUIET_MARGIN * longest[sid]))
        if seen[sid] >= QUIET_PAUSES
        else QUIET_UNKNOWN_S
        for sid in last
    }


def unheard(
    heard: Sequence[tuple[str, float, float]],
    since: float,
    until: float,
    *,
    started: float | None = None,
) -> list[tuple[float, float]]:
    """The stretches of the window from ``since`` to ``until`` in which nothing was heard, as
    far as ``heard`` tells (the station, start and end of every line of the window and the
    time before it, oldest first): those with no line from any station that last longer than
    the shortest ``quiet_limits`` of the stations heard until then (a station silent for
    longer than its limit already says nothing more), or that no line came before at all.
    Each is cut to the window and kept when it takes over ``QUIET_S`` of it.

    ``started`` is when this run of Wavescribe started, when known. It has listened since, so
    a stretch ends there at the latest: one without lines after it is silence, music, or a
    station that dropped, which only the status tells apart."""
    limits = quiet_limits(heard)
    last: dict[str, float] = {}  # station -> the end of its last line so far
    edge: float | None = None  # the end of the last line of any station so far
    out = []
    for sid, start, end in [*heard, ("", until, until)]:
        stop = start if started is None else min(start, started)
        a, b = (since if edge is None else max(since, edge)), min(until, stop)
        if b - a > QUIET_S:
            if edge is None:  # nothing heard yet, so no station had stopped
                out.append((a, b))
            else:
                heard_then = [limits[s] for s, t in last.items() if edge - t <= limits[s]]
                if stop - edge > min(heard_then):
                    out.append((a, b))
        if sid:
            last[sid] = max(end, last.get(sid, end))
        edge = end if edge is None else max(edge, end)
    return out


def spread(lines: Sequence[Line], budget: int) -> list[Line]:
    """An even sample of ``lines`` (oldest first) that fits in ``budget`` characters: one from
    the middle of each equal stretch of the window."""
    if sum(line.size for line in lines) <= budget:
        return list(lines)
    k = max(1, len(lines) * budget // sum(line.size for line in lines))
    while k > 0:
        step = len(lines) / k
        picked = [lines[int((i + 0.5) * step)] for i in range(k)]
        if sum(line.size for line in picked) <= budget:
            return picked
        k -= 1
    return []


def plan_prompts(
    lines: Mapping[str, Sequence[Line]], *, stage: int = STAGE_CHARS, total: int = DIGEST_CHARS
) -> list[list[Line]]:
    """The excerpts of each prompt of ``stage`` characters at most, oldest first.

    Each station's fair share of ``total`` (never more than a prompt) is what it would ideally
    have read. The shares make as many prompts as they fill, rounded: a prompt more (and with
    it the second stage's choice) for at least half a prompt more to read. The stations are
    spread over the prompts by their shares, whole, the largest first, each to the prompt
    with the least so far; within a prompt each gets its fair share of it, sampled evenly
    over the window."""
    sizes = {sid: sum(line.size for line in ls) for sid, ls in lines.items() if ls}
    if not sizes:
        return []
    shares = fair_shares(sizes, total, stage)
    wanted = sum(shares.values())
    count = max(1, int(wanted / stage + 0.5))
    groups: list[list[str]] = [[] for _ in range(count)]
    load = [0] * count
    for sid in sorted(sizes, key=lambda s: -shares[s]):
        i = load.index(min(load))
        groups[i].append(sid)
        load[i] += shares[sid]
    prompts = []
    for group in groups:
        inner = fair_shares({sid: sizes[sid] for sid in group}, stage, stage)
        sample = (line for sid in group for line in spread(lines[sid], inner[sid]))
        prompts.append(sorted(sample, key=lambda x: x.t))
    return [p for p in prompts if p]


def in_parts(lines: Sequence[Line], size: int = PART_CHARS) -> list[list[Line]]:
    """A prompt's excerpts (``lines``, oldest first) as consecutive stretches of the window of
    about ``size`` characters each, as many as they fill, rounded, each excerpt in the part its
    middle falls in. Each part is asked about on its own, so that what the model writes covers
    the whole window, not the stories it read first."""
    total = sum(line.size for line in lines)
    count = max(1, int(total / size + 0.5))
    parts: list[list[Line]] = [[] for _ in range(count)]
    done = 0
    for line in lines:
        parts[min(count - 1, int((done + line.size / 2) * count / total))].append(line)
        done += line.size
    return [p for p in parts if p]


def _announced(alert: Mapping[str, Any], request: Request) -> float | None:
    """When ``alert`` was announced in the window, as near as the store can say: its last
    delivery that reached somebody (the first, or a rise in severity), else its first mention
    (when that delivery came after the window, or none reached anybody: the store keeps a time
    only for one that did); None when that is outside the window, or it wasn't announced
    (still pending, announced by another alert, or only logged)."""
    if alert["status"] in UNANNOUNCED:
        return None
    delivered = alert.get("delivered_at")
    for at in (alert["first_at"],) if delivered is None else (delivered, alert["first_at"]):
        if request.since <= at <= request.until and (delivered is None or at <= delivered):
            return float(at)
    return None


def select(
    store: Store, request: Request, exports: Exports | None = None, gate: Exports | None = None
) -> Selection:
    """What was said in the window, as lines the model may read, per station. ``gate``:
    what may go to the model (it runs online), the rest counted in ``kept_here``."""
    span = {"since": request.since, "until": request.until, "exports": exports}
    said = store.count(station_ids=list(request.stations), **span)
    out = Selection(said, {}, {})
    sent = {**span, "exports": narrower(exports, gate)}
    for sid in request.stations:
        if not said.get(sid):
            continue
        if gate is not None and sid not in gate.stations:
            out.kept_here[sid] = said[sid]
            continue
        seen: set[str] = set()
        lines = []
        for u in store.window(station_ids=[sid], limit=FETCH_PER_STATION, **sent):
            if is_weak(u.get("flags")):  # heard through hiss: its words may be guesses
                out.weak += 1
                continue
            text = reading(u, request.language)
            key = " ".join(text.lower().split())
            if _song(u) or _filler(text) or key in seen:
                out.skipped += 1
                continue
            seen.add(key)
            translations = u.get("translations") or {}
            lines.append(
                Line(
                    u["id"],
                    sid,
                    u["t_start"],
                    text,
                    (u["text"], *translations.values()),
                    any(
                        same_language(lang, request.language)
                        for lang in (u.get("language") or "", *translations)
                    ),
                )
            )
            out.rows[u["id"]] = u
        out.lines[sid] = lines
    return out


def gaps(
    store: Store,
    request: Request,
    exports: Exports | None = None,
    *,
    started: float | None = None,
) -> list[tuple[float, float]]:
    """The stretches of the window nothing was heard in (``unheard``): judged from the
    lines of every station the asker may see, whichever the digest is about, since a line
    from any of them shows that Wavescribe was listening. ``started``: when this run
    of Wavescribe started, when known."""
    if request.until - request.since <= QUIET_S:
        return []  # "now": too short for any stretch of it to be named
    since = min(request.since - QUIET_MAX_S, request.until - QUIET_HISTORY_S)
    heard = store.heard(since=since, until=request.until, exports=exports)
    return unheard(heard, request.since, request.until, started=started)


def unread(
    request: Request,
    said: Mapping[str, int],
    stations: Mapping[str, Station],
    running: Callable[[], Collection[str]] | None,
    policies: Policies,
) -> dict[str, str]:
    """The stations of ``request`` that said nothing because nothing of them could be read,
    with why: radio whose text is never kept, or a station that isn't running."""
    running_now = running() if running is not None else None
    snap = policies.now()
    out = {}
    for sid in request.stations:
        if said.get(sid) or sid not in stations:
            continue
        policy = snap.policy_of(stations[sid])
        if policy is not None and snap.words_days(snap.class_of(stations[sid])) == 0:
            out[sid] = "its kind of radio keeps no text"
        elif running_now is not None and sid not in running_now:
            out[sid] = "isn't running"
    return out


def alerts(store: Store, request: Request, exports: Exports | None = None) -> list[dict[str, Any]]:
    """The alerts announced in the window, oldest first, as the store has them, with when
    (``announced_at``): each incident once, about what was said on one of its stations, at
    medium severity or above, whether or not its delivery reached anybody. Not one
    announced before the window and only mentioned or recalled in it, nor one only logged
    (its severity's actions tell nobody), nor a station's own alert (no audio, a traffic
    announcement), whose end the store doesn't keep. For another machine, without the words
    of radio that stays here."""
    out = []
    wanted = set(request.stations)
    for a in store.alerts(limit=ALERT_ROWS):
        at = _announced(a, request)
        if at is None or a["severity"] in ("low", None) or a["kind"] not in SAID_KINDS:
            continue
        if not wanted & set(a["stations"]):
            continue
        if exports is not None:  # radio that stays here: no words, and not even its name
            shown = exports.alert(a)
            if shown is None:  # nor the alert, until its kind may leave
                continue
            a = {**shown, "stations": [s for s in a["stations"] if s in wanted]}
        out.append({**a, "announced_at": at})
    return sorted(out, key=lambda a: a["announced_at"])
