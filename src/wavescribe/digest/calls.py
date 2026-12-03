# SPDX-License-Identifier: Apache-2.0
"""How a digest's calls reach the model: one call per part of the window and one for the choice
(``DigestCalls``), each queued once the previous one is done, behind live translation and then
ahead of it, giving way to alerts and questions, through the queue the pipeline's language
model shares (``model_of``).

What the model writes isn't spread as evenly as what it reads: asked for five points from
fifty excerpts, oldest first, a small model writes about the first stories it reads and stops,
or lists them all in order. So a digest asks about the window a part at a time: each prompt
is cut by time into parts of about ``PART_CHARS``, as many as it fills, rounded, and each part
gives a few notes with their sources. A window that fills one part is the digest, written in
one call. Otherwise a last, short call chooses the notes that matter most. It answers with
the notes' numbers rather than rewriting them: asked to rewrite many notes into a few, a small
model repeats them all, in order; asked for numbers, it chooses. It favours the notes it reads
first, so they are shown a part at a time, one note from each in turn, the latest part first:
neither the start of the window nor one station has the digest to itself, and what was said
last, which someone who missed it most needs, comes first. It joins the notes of one story
with "+", so the story is chosen once; the point is the first of them, with its own sources,
as the joins are too often wrong to take the others' on their word. When it chooses fewer
than asked, the digest has fewer points: it left the others out on purpose (advertising, a
station's trailers). Only when its reply names no note do the notes stand in, in the order
shown. A part's notes are bounded (``NOTE_KEPT``), spread over the model's list, so that a
model that lists every excerpt doesn't make the choice's prompt long.

Each call logs one line (``digest_call``): its part or the choice, how many points the model
gave, how many were kept and why the others weren't, the span of time the kept ones cite, and
how long it took. No words of what was said: enough to tell, of a digest whose points all come
from one end of its window, whether the model wrote it so or the points were lost here.

The model is the translation LLM, shared with live translation, alerts and Ask. Each call of a
digest is a job of its own at ``DIGEST_PRIORITY``, behind every station's backlog, queued only
once the previous call is done: live translation runs between the calls, and a digest waits
while there is a backlog rather than holding it up. It doesn't wait for ever: once its calls
have waited ``PUT_OFF_S`` in all, each call it has left waits ``BETWEEN_S`` at most and then
goes ahead of the station lines, so the digest and live translation take turns. A call under
way stops for an alert on its way or a question, never for an LLM rule's pass over recent
speech, which comes after it. A digest asked for while others are being made waits in line for
its turn, and one that isn't made within ``TIMEOUT_S`` says what the model was busy with
(``kept_busy``) and when to ask again; the one asked for next doesn't wait behind live
translation, and its calls stop only for an alert's translation (``OWED_S``).
``Digester.status`` says where each one waiting stands."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wavescribe.digest.answer import NoModel, Unavailable, not_made
from wavescribe.digest.grounding import (
    Point,
    evenly_spaced,
    in_turn,
    merged,
    parse_choice,
    parse_points,
    pick,
    sourced,
)
from wavescribe.digest.prompts import (
    ANSWER_TOKENS,
    CHOICE_TOKENS,
    POINTS,
    choice_messages,
    excerpt_messages,
)
from wavescribe.digest.request import Request
from wavescribe.digest.selection import Line
from wavescribe.log import event
from wavescribe.outside.gate import under

if TYPE_CHECKING:
    from wavescribe.ask import Llm

log = logging.getLogger(__name__)


# Behind the translations of every station, whatever priority a station has (a positive
# integer), and ahead of the LLM rules' passes over recent speech (the order of the model's
# work is listed in workers/queue.py, above LLM_JOB_PRIORITY).
DIGEST_PRIORITY = sys.float_info.max / 2
# Live translation goes first, but not for ever: once a digest's calls have waited PUT_OFF_S
# for their turns in all, each call it has left waits BETWEEN_S at most behind the station
# lines and then goes ahead of them. So with a backlog that never ends, the digest and live
# translation take turns, a call and then about as long of translating.
DIGEST_DUE_PRIORITY = 0.8
PUT_OFF_S = 120.0
BETWEEN_S = 10.0
# A digest's call stops between tokens for a job that sorts under this waiting for the model:
# an alert's translation, the check of a keyword match, a question. Not for a station's
# translation (priority 1 and up), or a busy radio would never let a digest finish; and not
# for an LLM rule's pass, which is queued every 45 s for each station and takes its turn
# between a digest's calls: stopping for those, a digest of three stations was never made.
GIVE_WAY_BELOW = 0.6
# The calls of a digest asked for soon after one that wasn't made (OWED_S) stop only for what
# sorts under this: an alert's translation, a model being loaded, Wavescribe stopping. A check
# or a question then waits for the call under way, some ten seconds, as a rule's pass does.
GIVE_WAY_OWED_BELOW = 0.3
# For one call; then the digest gives up, rather than start the same call again and again.
GIVE_WAY_TIMES = 3
NOTE_POINTS = 3  # asked for per part of the window when there are several; more are kept
NOTE_KEPT = 2 * NOTE_POINTS  # of a part at most: what bounds the choice's prompt, not a filter
MAX_JOIN = 3  # notes of one story in a choice; a longer "join" lumps unrelated notes together

CALL_S = 15.0  # about what a call takes, live translation between calls included: an estimate


def model_of(pipeline: Any) -> dict[str, Any]:
    """What a ``Digester`` takes from the pipeline whose LLM it shares, as keyword arguments:
    ``submit`` queues a ``Call`` behind live translation for as long as it says and ahead of
    it after that, ``ahead`` says whether a job a call stops for is waiting (``ahead_owed``:
    for a digest that is owed its turn), ``line`` where a queued call stands and ``spent`` what
    the model did lately."""

    def submit(call: Any, given_up: Callable[[], None]) -> bool:
        return pipeline.request_llm(
            call,
            "digest",
            DIGEST_PRIORITY,
            given_up=given_up,
            about=getattr(call, "about", ()),
            put_off_s=getattr(call, "put_off_s", None),
            urgent=DIGEST_DUE_PRIORITY,
            no_model=getattr(call, "no_model", None),
        )

    return {
        "submit": submit,
        "ahead": lambda: pipeline.llm_waiting(GIVE_WAY_BELOW),
        "ahead_owed": lambda: pipeline.llm_waiting(GIVE_WAY_OWED_BELOW),
        "line": pipeline.llm_line,
        "spent": pipeline.llm_spent,
    }


class _GiveWay(Exception):
    """A job that goes first waits for the model, or the digest was cancelled or is no longer
    waited for: the call stops, to start again after that job, or not at all."""


@dataclass(frozen=True, eq=False)
class Call:
    """One call of a digest as the model's queue takes it: ``call(llm)`` makes it. ``put_off_s``
    is how much longer it may wait behind live translation before it goes ahead of it,
    ``about`` the digest's id, and ``no_model`` is told why when the model couldn't be loaded
    for it."""

    run: Callable[[Any], None]
    put_off_s: float
    about: tuple[str, ...] = ()
    no_model: Callable[[str], None] | None = None

    def __call__(self, llm: Any) -> None:
        self.run(llm)


class DigestCalls:
    """One digest's calls to the model, each queued once the previous one is done. Runs on the
    LLM's thread; ``done`` is set when it has finished (``finished``), failed (``error``),
    wasn't made in time or kept making way (``crowded``: "late" or "alerts"), or been
    cancelled (none of them). ``cancel``: cancelled by its id, or no longer waited for.

    A call that finds the model's queue full, or makes way in it for other work, isn't lost:
    ``requeue``, which whoever waits for the digest calls now and then, queues it again.
    ``put_off_s`` is how long the calls may wait behind live translation in all, on ``timer``;
    each call is queued with what is left of it, ``BETWEEN_S`` at least (``Call.put_off_s``)."""

    def __init__(
        self,
        submit: Callable[[Callable[[Any], None], Callable[[], None]], bool],
        request: Request,
        prompts: list[list[Line]],
        names: Mapping[str, str],
        ahead: Callable[[], bool] | None = None,
        cancel: threading.Event | None = None,
        *,
        timer: Callable[[], float] = time.monotonic,
        deadline: float = float("inf"),
        put_off_s: float = PUT_OFF_S,
        gate: Any = None,
    ) -> None:
        self._submit = submit
        self.gate = gate  # what its prompts were made under (outside/gate.py)
        self._ahead = ahead or (lambda: False)
        self._timer = timer
        self.deadline = deadline
        self.put_off_s = put_off_s
        self.waited_s = 0.0  # its calls, for the model
        self._waited = 0.0  # the call being made
        self.crowded: str | None = None
        self.running = False  # the model is on one of its calls
        self.call: Call | None = None  # the one queued or being made
        self.total = 1 if len(prompts) == 1 else len(prompts) + 1  # calls, the choice included
        self._queued_at = 0.0
        self.due_at = 0.0  # when the call queued goes ahead of the station lines, on ``timer``
        self._unqueued = False  # its call isn't in the queue: no room, or it made way
        self._n = 0  # the number of the call queued last: an older one that turns up is skipped
        self._queueing = threading.RLock()
        self.gave_way = 0  # the call being made, so far
        self.gave_way_in_all = 0
        self.request = request
        self.prompts = prompts
        self.names = names
        self._lines = {line.id: line for lines in prompts for line in lines}
        self.done = threading.Event()
        self.finished = False
        self.cancel = cancel if cancel is not None else threading.Event()
        self.error: Exception | None = None
        self.notes: list[list[Point]] = []  # of each part of the window, in the order read
        self.points: list[Point] = []
        self.nones = 0  # replies that said nothing of substance was said
        self.uncited = 0
        self.model: str | None = None
        self.where = "built_in"
        self.place = "built_in"
        self.calls = 0
        self.model_s = 0.0
        self._told: dict[str, Any] = {}  # what the call being made says of itself in the log

    def next(self) -> None:
        """Queue the next call, or the same one again after it gave way."""
        self._queued_at = self._timer()
        self._queue()

    def requeue(self) -> None:
        """Queue the call again if it isn't in the queue (it found no room, or made way)."""
        if self._unqueued and not self.done.is_set():
            self._queue()

    def left_s(self) -> float:
        """About how long until it is made: the calls it has left, at what its calls took so
        far or ``CALL_S`` each."""
        each = max(CALL_S, self.model_s / self.calls) if self.calls else CALL_S
        return max(1, self.total - self.calls) * each

    def _queue(self) -> None:
        with self._queueing:
            self._n += 1
            n = self._n
            # Behind live translation for what is left of the digest's time to wait, and
            # BETWEEN_S at least, counted from when the call was first queued.
            now = self._timer()
            left = max(self.put_off_s - self.waited_s, BETWEEN_S) - (now - self._queued_at)
            left = max(0.0, left)
            self.due_at = now + left
            call = Call(
                lambda llm: self._step(llm, n),
                left,
                (self.request.id,),
                lambda why: self._no_model(n, why),
            )
            self.call = call
            self._unqueued = False
            queued = self._submit(call, lambda: self._given_up(n))
            if not queued and n == self._n:
                self._unqueued = True

    def _given_up(self, n: int) -> None:
        """More urgent work needed the queue's room, and the first thing to make way is a
        digest's call: it is queued again (``requeue``)."""
        if n == self._n:
            self._unqueued = True

    def _no_model(self, n: int, why: str) -> None:
        """The model couldn't be loaded for this call: the digest ends now, saying why."""
        if n == self._n:
            self._fail(NoModel(not_made(why)))

    def _fail(self, error: Exception) -> None:
        self.error = error
        self.done.set()

    def _step(self, llm: Any, n: int) -> None:
        if n != self._n:  # a call queued again while this one was on its way: made once
            return
        if self.cancel.is_set():  # cancelled, or no longer waited for: don't spend the model
            self.done.set()
            return
        now = self._timer()
        self._waited = max(0.0, now - self._queued_at)
        self.waited_s += self._waited
        if now > self.deadline:  # too late to begin a call: whoever waited has gone, or goes
            self.crowded = "late"
            self.done.set()
            return
        if not hasattr(llm, "complete"):
            self._fail(
                Unavailable(
                    f"summaries need a language model that answers; this run translates "
                    f"with {llm.model_id}, which only translates"
                )
            )
            return
        self.running = True
        try:
            if self._ahead():
                raise _GiveWay
            finished = self._call(llm)
        except _GiveWay:
            self.running = False
            if self.cancel.is_set():  # the call stopped for good: the model is free at once
                self.done.set()
                return
            # From the start again, behind the job that goes first: the model's partial reply
            # can't be resumed.
            self.gave_way += 1
            self.gave_way_in_all += 1
            if self.gave_way > GIVE_WAY_TIMES:
                self.crowded = "alerts"
                self.done.set()
            else:
                self.next()
            return
        except Exception as e:
            self.running = False
            log.exception("digest failed")
            self._fail(e)
            return
        self.running = False
        self.gave_way = 0
        if finished:
            self.finished = True
            self.done.set()
        elif self.cancel.is_set():  # between two calls: the next one is never queued
            self.done.set()
        else:
            self.next()

    def _call(self, llm: Llm) -> bool:
        """One call to the model; True when it was the last. It logs one line of what came of
        it (``digest_call``), with no word of what was said."""
        llm = under(llm, self.gate)  # an outside model checks at each call that it still holds
        self.model = llm.model_id
        self.where = getattr(llm, "where", "built_in")
        self._told = {}
        t0 = time.perf_counter()
        try:
            finished = self._stage(llm)
        finally:
            taken = time.perf_counter() - t0
            self.model_s += taken
            # Where it was answered (an outside model's failure may fall back to this Mac's).
            self.where = getattr(llm, "where", "built_in")
            self.place = getattr(llm, "place", "built_in")
        self.calls += 1  # not for a call that gave way: it is made again
        event(
            log,
            "digest_call",
            id=self.request.id,
            **self._told,
            seconds=round(taken, 2),
            waited=round(self._waited, 2),  # for the model, since it was queued
            gave_way=self.gave_way,  # times it was begun and stopped for an alert or a question
        )
        return finished

    def _tell(self, stage: str, kept: Sequence[Point], **counts: Any) -> None:
        """What the log says of the call being made: its stage, the points kept of those the
        model gave, and the span of time (seconds since 1970) of the lines they cite."""
        times = [self._lines[i].t for p in kept for i in p.ids]
        self._told.update(
            stage=stage,
            kept=len(kept),
            **counts,
            cited_since=round(min(times)) if times else None,
            cited_until=round(max(times)) if times else None,
        )

    def _stage(self, llm: Llm) -> bool:
        r = self.request
        if len(self.prompts) == 1:
            lines = self.prompts[0]
            messages = excerpt_messages(r, lines, self.names, points=POINTS[r.kind])
            points = self._reply(llm, messages, lines)
            self.points = pick(points, POINTS[r.kind], self._station)
            self._tell("part 1 of 1", self.points, over=len(points) - len(self.points))
            return True
        if self.calls < len(self.prompts):  # the first stage: notes on one part of the window
            lines = self.prompts[self.calls]
            messages = excerpt_messages(r, lines, self.names, points=NOTE_POINTS)
            given = self._reply(llm, messages, lines)
            # A model that lists every excerpt gives a dozen: some of them, from the first to
            # the last, keep the choice's prompt short. Which matter is the choice's to say.
            self.notes.append(evenly_spaced(given, NOTE_KEPT))
            stage = f"part {self.calls + 1} of {len(self.prompts)}"
            self._tell(stage, self.notes[-1], over=len(given) - len(self.notes[-1]))
            noted = [note for notes in self.notes for note in notes]
            if self.calls + 1 < len(self.prompts) or len(noted) > 1:
                return False
            self.points = noted  # nothing to choose from
            return True
        notes = self._to_choose()
        messages = choice_messages(r, notes, self.names, self._stations_of, when=self._when)
        reply = llm.complete(messages, max_tokens=CHOICE_TOKENS, on_text=self._give_way)
        groups = parse_choice(reply, len(notes), POINTS["digest"])
        chosen = [g[0] for g in groups]
        # The notes it left out, it left out on purpose (advertising, a trailer): fewer chosen
        # is fewer points. Not so those of a "join" too long to be one story, which it named:
        # they follow, each a point of its own. A reply that names no note chose nothing, and
        # the notes stand in, in the order shown.
        lumped = [n for g in groups if len(g) > MAX_JOIN for n in g[1:]]
        numbers = chosen + lumped if groups else list(range(1, len(notes) + 1))
        self.points = [notes[n - 1] for n in numbers][: POINTS["digest"]]
        self._tell("choice", self.points, given=len(notes), readable=bool(groups))
        return True

    def _reply(
        self, llm: Llm, messages: list[dict[str, str]], lines: Sequence[Line]
    ) -> list[Point]:
        """The points of the model's reply that what they cite can back, each set of sources
        once; those dropped for citing nothing given, or nothing that backs them, counted."""
        reply = llm.complete(messages, max_tokens=ANSWER_TOKENS, on_text=self._give_way)
        parsed = parse_points(reply, len(lines))
        why: Counter[str] = Counter()
        points, unsourced = sourced(parsed.points, lines, names=self.names, why=why)
        self.nones += parsed.none
        self.uncited += parsed.uncited + unsourced
        kept = merged(points)
        self._told.update(
            given=len(parsed.points) + parsed.uncited,
            none=parsed.none,
            uncited=parsed.uncited,
            no_word=why["no_word"],
            no_name=why["no_name"],
            no_number=why["no_number"],
            same_sources=len(points) - len(kept),
        )
        return kept

    def _to_choose(self) -> list[Point]:
        """The notes to choose from: one from each part of the window in turn, the latest part
        first, each part's in the order the model gave them. A small model favours the first
        notes it reads: in the order written, the start of the window (or the first station)
        would have the digest to itself."""
        latest = sorted(range(len(self.notes)), key=lambda i: -self.prompts[i][-1].t)
        part = {id(note): i for i, notes in enumerate(self.notes) for note in notes}
        return in_turn([n for i in latest for n in self.notes[i]], lambda n: part[id(n)])

    def _when(self, point: Point) -> float:
        """When the last of the moments a point rests on was heard."""
        return max(self._lines[i].t for i in point.ids)

    def _give_way(self, _text: str) -> None:
        if self.cancel.is_set() or self._ahead():
            raise _GiveWay

    def _stations_of(self, ids: Iterable[int]) -> list[str]:
        return list(dict.fromkeys(self._lines[i].station for i in ids))

    def _station(self, point: Point) -> str:
        return self._lines[point.ids[0]].station
