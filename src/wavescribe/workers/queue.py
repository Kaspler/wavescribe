# SPDX-License-Identifier: Apache-2.0
"""The work queue the speech and translation threads take their jobs from (``WorkQueue``, a
bounded priority queue), the translation thread's own jobs (an alert's translation,
``TranslationJob``; the model's own work, ``LlmJob``) and the order the LLM's work is taken in
(``LLM_JOB_PRIORITY`` and the list above it). The pipeline (pipeline.py) builds one queue for
each thread and fills them."""

from __future__ import annotations

import heapq
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wavescribe.translate import Translator


@dataclass(frozen=True)
class TranslationJob:
    """An ad-hoc translation (an alert's text), served ahead of every station's backlog."""

    text: str
    source: str
    targets: tuple[str, ...]
    callback: Callable[[dict[str, str], str | None], None]  # (translations, model id)


@dataclass(frozen=True)
class LlmJob:
    """Work for the translation model itself (answering a question about the transcripts). It
    runs on the translation thread, after alert translations and ahead of station backlogs."""

    run: Callable[[Translator], None]
    name: str = "llm"
    # Whose text it reads: an LLM rule check's, for the drop counts; a stored line translated
    # afterwards ("later"), which that station's own translator translates, if it chose one.
    station: str | None = None
    queued_at: float = field(default_factory=time.time)
    # A job that may make way for any other work when the queue is full (a digest): told here,
    # instead of being counted as dropped work.
    given_up: Callable[[], None] | None = None
    # What it is about, for whoever is told what the model was busy with: the ids of the alert
    # rules a check reads for, a digest's id.
    about: tuple[str, ...] = ()
    # A job that can be put off, but not for ever (an LLM rule's pass, a digest's call): it
    # waits at its own priority until ``urgent_at``, and sorts at ``urgent`` from then on.
    urgent_at: float | None = None
    urgent: float | None = None
    # Told, in plain words (modelload.py), when its translator couldn't be loaded, so it never
    # ran: whoever waits for it says why at once instead of waiting for its time to run out.
    no_model: Callable[[str], None] | None = None


class WorkQueue:
    """A bounded priority queue of ``(priority, tiebreak, item)`` entries, lowest first.

    When it is full, a more urgent entry takes the place of the least urgent one that
    ``evictable`` allows (station work, and a job that may make way; never other jobs, model
    loads or stop markers) instead of
    being turned away, and ``on_evict`` is told, outside the lock. Otherwise it is refused
    (``queue.Full``), as is an entry no more urgent than everything there: among equals the
    newest goes. An LLM rule check or an alert's translation must not be refused because the
    station backlog filled the queue.

    An item with ``urgent_at`` and ``urgent`` (an ``LlmJob`` that can be put off) sorts at its
    ``urgent`` priority once ``clock`` passes ``urgent_at``, among the entries of that priority
    in the order they came: what is put off still gets its turn."""

    def __init__(
        self,
        maxsize: int,
        evictable: Callable[[object], bool],
        on_evict: Callable[[tuple], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.maxsize = maxsize
        self._heap: list[tuple] = []
        self._cond = threading.Condition()
        self._evictable = evictable
        self._on_evict = on_evict
        self._clock = clock
        self._taken = 0  # since it was made: a stop tells a worker that still works by it

    def qsize(self) -> int:
        with self._cond:
            return len(self._heap)

    def taken(self) -> int:
        """How many entries have been taken from it since it was made."""
        with self._cond:
            return self._taken

    def work_left(self) -> int:
        """How many entries wait that are work: the stop markers (no item) left out."""
        with self._cond:
            return sum(1 for e in self._heap if e[2] is not None)

    def put_nowait(self, entry: tuple) -> None:
        evicted = None
        with self._cond:
            if len(self._heap) >= self.maxsize:
                self._age()  # what is due makes way as what it now is
                least = max(
                    (e for e in self._heap if self._evictable(e[2])),
                    key=lambda e: e[:2],
                    default=None,
                )
                if least is None or entry[:2] >= least[:2]:
                    raise queue.Full
                self._heap.remove(least)
                heapq.heapify(self._heap)
                evicted = least
            heapq.heappush(self._heap, entry)
            self._cond.notify_all()
        if evicted is not None:
            self._on_evict(evicted)

    def put(self, entry: tuple, give_up: Callable[[], bool] = lambda: False) -> None:
        """Wait for room (the drained stop marker: the worker is consuming), unless
        ``give_up`` says to stop waiting (``queue.Full``)."""
        with self._cond:
            while len(self._heap) >= self.maxsize:
                if give_up():
                    raise queue.Full
                self._cond.wait(0.2)
            heapq.heappush(self._heap, entry)
            self._cond.notify_all()

    def get(self, timeout: float | None = None) -> tuple:
        with self._cond:
            end = None if timeout is None else time.monotonic() + timeout
            while not self._heap:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    raise queue.Empty
                self._cond.wait(left)
            self._age()
            entry = heapq.heappop(self._heap)
            self._taken += 1
            self._cond.notify_all()  # room for a waiting put
            return entry

    def _age(self) -> None:
        """Entries put off until now sort at their ``urgent`` priority from here on (the caller
        holds the lock)."""
        now: float | None = None
        aged = False
        for i, (priority, tiebreak, item) in enumerate(self._heap):
            at = getattr(item, "urgent_at", None)
            if at is None or item.urgent is None or item.urgent >= priority:
                continue
            now = self._clock() if now is None else now
            if at <= now:
                self._heap[i] = (item.urgent, tiebreak, item)
                aged = True
        if aged:
            heapq.heapify(self._heap)

    def snapshot(self) -> list[tuple]:
        """The entries as they sort now, in no order."""
        with self._cond:
            self._age()
            return list(self._heap)

    def take(self, which: Callable[[tuple], bool]) -> list[tuple]:
        """Remove and return the entries ``which`` picks."""
        with self._cond:
            out = [e for e in self._heap if which(e)]
            if out:
                self._heap = [e for e in self._heap if not which(e)]
                heapq.heapify(self._heap)
                self._cond.notify_all()
            return out


# The one LLM's work, in the order it is taken (lowest first; equals in the order they came):
#   -1    model loads and swaps
#   0     an alert's translation (``request_translation``)
#   0.3   the check of a keyword match (rules/llm.py, VERIFY_PRIORITY): an alert on its way
#   0.4   word suggestions for a rule being written on the page
#   0.5   a question (``LLM_JOB_PRIORITY``)
#   0.7   an LLM rule's pass that has been put off a minute (rules/llm.py, RULES_DUE_PRIORITY)
#   0.8   a call of a digest that has waited its two minutes (digest, DIGEST_DUE_PRIORITY)
#   1...  station lines to translate, by the station's priority
#   big   a digest's call (digest, DIGEST_PRIORITY)
#   bigger  a stored line translated afterwards, on request (translate/later.py, LATER_PRIORITY)
#   max   an LLM rule's pass (rules/llm.py, RULES_PRIORITY)
# So live translation goes before a digest and a digest before the rule passes, and neither a
# digest nor a rule pass waits for ever: the queue moves them up when their time is up
# (``LlmJob.urgent_at``). A digest's call stops between tokens only for what sorts under 0.6
# (digest, GIVE_WAY_BELOW).
LLM_JOB_PRIORITY = 0.5
SPENT_KEPT = 2000  # units of the LLM's work remembered, for saying what kept it busy
# What a job of the translation queue is, in the words the status and a refusal use.
JOB_KINDS = {
    "llm": "question",
    "ask": "question",
    "llm-rules": "rules",
    "verify": "check",
    "digest": "digest",
    "later": "later",
}
