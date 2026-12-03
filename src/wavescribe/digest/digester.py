# SPDX-License-Identifier: Apache-2.0
"""The Digester: digests asked for wait in line for a turn at the model, a few at once
(``MAX_RUNNING``), each made by reading the store (selection.py) and calling the model
(calls.py), and answered within ``TIMEOUT_S`` or refused with what kept the model busy.

Each request has an ``id`` (the asker's, or one made for it), which its answer carries.
``Digester.cancel`` drops a digest by it: one still queued for the model never reaches it, and
one being written stops at the next token, as when it gives way, and isn't queued again. The
last few answers are kept in memory by it (``Digester.kept``), so that one can be read aloud
again without being made again. Every digest made, asked for or on a schedule, is also kept in
the store (``Store.add_digest``) for the list of past ones, as long as the text it was made
from."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wavescribe.digest.answer import (
    CANCELLED,
    FAILED,
    RETRY_S,
    STOPPED_FOR,
    Busy,
    Cancelled,
    Digest,
    Failed,
    NoModel,
    Unavailable,
    busy_words,
    kept_busy,
    listed_words,
    not_made,
    wait_words,
)
from wavescribe.digest.calls import PUT_OFF_S, DigestCalls
from wavescribe.digest.request import Request, RequestError, parse_request
from wavescribe.digest.selection import (
    Selection,
    alerts,
    gaps,
    in_parts,
    plan_prompts,
    select,
    unread,
)
from wavescribe.log import event
from wavescribe.modelload import CantAnswer
from wavescribe.outside.gate import exports_of
from wavescribe.radio.policies import Policies

if TYPE_CHECKING:
    from wavescribe.config import Station
    from wavescribe.radio.bandplan import Exports
    from wavescribe.store import Store

log = logging.getLogger(__name__)


# From asked to made, at most: its turn among digests, PUT_OFF_S behind live translation, then
# nine parts of notes and the choice with the rule passes and alerts that come between them.
TIMEOUT_S = 600.0
MAX_RUNNING = 2  # digests whose calls take turns at the model at once
MAX_WAITING = 4  # more wait in line for a turn, each holding a connection; another is refused
POLL_S = 0.25  # how often a digest that waits looks whether it was cancelled or is late
# A digest asked for within this long of one that wasn't made, for lack of time or for making
# way too often, is owed its turn: its calls wait BETWEEN_S at most behind live translation
# from the first, and stop only for an alert's translation (GIVE_WAY_OWED_BELOW). So the time
# a refusal names for trying again is one at which the digest is made. Until one is made.
OWED_S = 15 * 60.0
KEPT = 8  # answers kept in memory by id, to be read aloud again without being made again


@dataclass(eq=False)
class _Live:
    """A digest asked for and not made yet: what cancels it, whether this machine asked for
    it, when and until when it is waited for (on the digester's timer), and its calls once it
    has read the store."""

    cancel: threading.Event
    here: bool
    request: Request
    asked: float
    deadline: float
    job: DigestCalls | None = None


class Digester:
    """Makes digests from the store with the pipeline's LLM.

    ``submit(call, given_up)`` queues one call for the model (a ``Call``: its ``put_off_s`` and
    ``about`` are for the queue) and says whether it was queued; ``given_up`` is called if it
    later makes way for other work. ``ahead`` says whether a job a call stops for is waiting
    (``ahead_owed``: for the calls of a digest that is owed its turn; ``ahead`` when not
    given), ``line(call)`` where a queued call stands (``Pipeline.llm_line``) and
    ``spent(seconds)`` what the model did in the last seconds (``Pipeline.llm_spent``).
    ``timer`` measures the waits (seconds, from any start); ``clock`` is the time of day the
    windows are cut by. A digest that waits looks every ``poll_s`` whether it was cancelled or
    is late (``polls`` counts the looks)."""

    def __init__(
        self,
        store: Store,
        stations: Callable[[], Iterable[Station]],
        submit: Callable[[Callable[[Any], None], Callable[[], None]], bool],
        *,
        clock: Callable[[], float] = time.time,
        running: Callable[[], Collection[str]] | None = None,
        ahead: Callable[[], bool] | None = None,
        started: float | None = None,
        music: Callable[[], Mapping[str, float]] | None = None,
        line: Callable[[Any], Mapping[str, Any] | None] | None = None,
        spent: Callable[[float], Mapping[tuple[str, tuple[str, ...]], float]] | None = None,
        timer: Callable[[], float] = time.monotonic,
        timeout_s: float = TIMEOUT_S,
        ahead_owed: Callable[[], bool] | None = None,
        poll_s: float = POLL_S,
        home: Callable[[], str | None] = lambda: None,
        gate: Callable[[], Exports | None] | None = None,
        policies: Policies | None = None,
    ) -> None:
        self.store = store
        # Which kinds of radio keep words to read (radio/policies.py): the store's, unless given.
        self.policies = policies or getattr(store, "policies", None) or Policies()
        # What a prompt may hold when the model runs online (Assistant.gate); None: all.
        self._gate = gate
        self._home = home  # the home's language, None when none was chosen (App.home_language)
        self.timeout_s = timeout_s  # from asked to made, at most
        self.poll_s = poll_s
        self.polls = 0
        self._ahead_owed = ahead_owed or ahead
        self._line_of = line
        self._spent = spent
        self._timer = timer
        # The digests asked for and not made yet, in the order they came: the first
        # MAX_RUNNING are being made, the others wait for a turn.
        self._line: list[_Live] = []
        self._owed_until: float | None = None  # until then, a digest is owed its turn (OWED_S)
        # When this run of Wavescribe started: it has listened since, which is all a digest
        # takes from it. What was heard before, the lines of earlier runs say (``gaps``).
        self.started = started
        self._music = music  # when each running station last had a song dropped, when known
        self._ahead = ahead  # a job that goes first waits for the model (GIVE_WAY_BELOW)
        self._stations = stations  # read each time: the page adds and removes stations
        self._running_now = running  # the stations running, when known
        self._submit = submit
        self._clock = clock
        self._lock = threading.Lock()
        self._turn = threading.Condition(self._lock)  # a place among those being made is free
        self._live: dict[str, _Live] = {}  # id -> a digest being made
        self._kept: OrderedDict[str, tuple[Digest, bool]] = OrderedDict()  # id -> (it, here)

    def stations(self, exports: Exports | None = None) -> dict[str, Station]:
        """The stations a digest may cover: all of them on this machine, and for another
        machine (or anything said aloud unprompted) those ``exports`` lets leave."""
        return {s.id: s for s in self._stations() if exports is None or s.id in exports.stations}

    def language(self) -> str | None:
        """The reader's language when none is asked for: the home's; None when none was
        chosen, and then a digest must be asked for in one."""
        return self._home()

    def request(
        self, body: Mapping[str, Any], exports: Exports | None = None, *, remote: bool = False
    ) -> Request:
        """A request from JSON, against the stations ``exports`` lets leave (``parse_request``).
        A ``remote`` request (another machine's) covers ``REMOTE_MINUTES`` at most."""
        return parse_request(
            body,
            self.store,
            self.stations(exports),
            now=self._clock(),
            default_language=self.language,
            running=self._running_now,
            exports=exports,
            remote=remote,
        )

    def cancel(self, request_id: str, *, here: bool = True) -> str | None:
        """Drop the digest being made under ``request_id``: "cancelled" (still queued for the
        model, it never reaches it; being written, it stops at the next token, and its answer
        is ``Cancelled``), "finished" when it was made already, None when no digest has that
        id. Another machine (``here`` false) reaches only the digests other machines asked
        for, as if those of this one had no id."""
        with self._lock:
            live = self._live.get(request_id)
            if live is not None and (here or not live.here):
                live.cancel.set()
                return "cancelled"
            kept = self._kept.get(request_id)
            if kept is not None and (here or not kept[1]):
                return "finished"
        return None

    def kept(self, request_id: str) -> Digest | None:
        """One of the last ``KEPT`` digests made, by its id, for this machine to read aloud
        again; None when it is unknown or no longer kept."""
        with self._lock:
            kept = self._kept.get(request_id)
        return kept[0] if kept is not None else None

    def status(self) -> list[dict[str, Any]]:
        """The digests asked for and not made yet, in the order they came, for a page that
        waits for one: its ``id`` and ``kind``, whether this machine asked for it (``here``),
        how long ago (``waited_s``), and where it stands. ``state`` is "in_line" (others are
        being made: ``behind`` is how many must be done before its turn), "waiting" (its call
        is queued for the model: ``behind`` is how many units of the model's work go before it
        as things are, and ``behind_what`` their kinds, as ``Pipeline.llm_line`` says them) or
        "writing" (the model is on its call). ``turn_in_s``, while "waiting", is how long at
        most until its call goes ahead of the station lines (0: it is ahead of them; alerts,
        questions and a rule's pass that is due still go first). ``call`` of ``calls`` is the
        call it waits for or is on, once it has read the store; ``gives_up_in_s`` is how long
        until it is refused as not made in time."""
        now = self._timer()
        with self._lock:
            line = list(self._line)
        out = []
        for i, live in enumerate(line):
            job = live.job
            row: dict[str, Any] = {
                "id": live.request.id,
                "kind": live.request.kind,
                "here": live.here,
                "state": "waiting",
                "waited_s": round(max(0.0, now - live.asked), 1),
                "behind": 0,
                "behind_what": [],
                "turn_in_s": None,
                "call": None,
                "calls": None,
                "gives_up_in_s": round(max(0.0, live.deadline - now), 1),
            }
            if i >= MAX_RUNNING:
                row.update(state="in_line", behind=i - MAX_RUNNING + 1, behind_what=["digest"])
            elif job is not None:
                row.update(call=min(job.calls + 1, job.total), calls=job.total)
                call = job.call
                where = self._line_of(call) if self._line_of and call is not None else None
                if job.running:
                    row["state"] = "writing"
                else:
                    row["turn_in_s"] = round(max(0.0, job.due_at - now), 1)
                    if where is not None:
                        row.update(behind=where["behind"], behind_what=list(where["kinds"]))
            out.append(row)
        return out

    def _take_turn(self, live: _Live, stop: threading.Event | None) -> None:
        """Wait for a place among the digests being made, in the order asked. ``Busy`` at once
        when ``MAX_WAITING`` already wait, with about when a place in the line comes free."""
        with self._turn:
            if len(self._line) >= MAX_RUNNING + MAX_WAITING:
                left = [w.job.left_s() for w in self._line[:MAX_RUNNING] if w.job is not None]
                after = min(max(RETRY_S / 2, min(left, default=RETRY_S)), self.timeout_s)
                raise Busy(
                    f"{len(self._line)} digests are already being made or waiting for their turn",
                    retry_after_s=after,
                    again=True,
                )
            self._line.append(live)
            try:
                while self._line.index(live) >= MAX_RUNNING:
                    self._check(live, stop)
                    self._turn.wait(self.poll_s)
            except BaseException:
                self._line.remove(live)
                self._turn.notify_all()
                raise

    def _leave(self, live: _Live) -> None:
        with self._turn:
            self._line.remove(live)
            self._turn.notify_all()

    def _check(self, live: _Live, stop: threading.Event | None) -> None:
        """Raise when the digest is no longer to be waited for: cancelled by its id (a call
        still queued is then skipped), the app closing, or not made in time."""
        self.polls += 1
        if live.cancel.is_set():
            raise Cancelled(CANCELLED)
        if stop is not None and stop.is_set():
            live.cancel.set()
            raise Busy("Wavescribe is closing")
        if self._timer() > live.deadline:
            live.cancel.set()
            raise self._crowded(live, "late")

    def _wait(self, live: _Live, job: DigestCalls, stop: threading.Event | None) -> DigestCalls:
        job.next()
        while not job.done.wait(self.poll_s):
            self._check(live, stop)
            job.requeue()  # a call that found the queue full, or made way in it: once more
        if job.crowded is not None:
            raise self._crowded(live, job.crowded)
        if job.error is None and not job.finished:  # it stopped short: cancelled meanwhile
            raise Cancelled(CANCELLED)
        return job

    def _crowded(self, live: _Live, why: str) -> Busy:
        """The refusal of a digest that wasn't made in time ("late"), or whose call made way
        for alerts and questions once too often ("alerts"): what kept the model busy while it
        waited, by name on this machine, and when to ask again. The digest asked for next,
        within ``OWED_S``, is owed its turn (``_run``), so the time named is a true one."""
        now = self._timer()
        waited = max(0.0, now - live.asked)
        spent = self._spent(waited) if self._spent is not None else {}
        busy = kept_busy(spent, own=live.request.id, named=live.here)
        self._owed_until = now + OWED_S
        if why == "alerts":
            busy = [b for b in busy if b["kind"] in STOPPED_FOR]
            what = listed_words([busy_words(b) for b in busy]) or "alerts and questions"
            said = f"{what} kept the model busy"
        else:
            what = listed_words([busy_words(b) for b in busy])
            said = (
                f"{what} kept the model busy for {wait_words(waited)}"
                if what
                else f"the model was busy for {wait_words(waited)}"
            ) + ", so no digest was made in time"
        event(
            log,
            "digest_crowded",
            level=logging.WARNING,
            id=live.request.id,
            why=why,
            waited_s=round(waited),
            busy=",".join(f"{b['kind']}:{round(b['seconds'])}" for b in busy),
        )
        return Busy(said, retry_after_s=RETRY_S, again=True, waited_s=waited, busy_with=busy)

    # -- reading the store -----------------------------------------------------------------

    def select(
        self, request: Request, exports: Exports | None = None, gate: Exports | None = None
    ) -> Selection:
        """What was said in the window, as lines the model may read (``selection.select``)."""
        return select(self.store, request, exports, gate)

    # -- making one ---------------------------------------------------------------------------

    def run(
        self,
        request: Request,
        exports: Exports | None = None,
        *,
        timeout: float | None = None,
        stop: threading.Event | None = None,
        scheduled: bool = False,
    ) -> Digest:
        """The digest, once the model has made it. While ``MAX_RUNNING`` others are being made
        it waits in line for its turn, and its calls wait for the model behind live
        translation, for ``PUT_OFF_S`` in all at most. Raises ``Unavailable``, ``Busy`` (the
        line is full, or no digest within ``timeout``, by default ``timeout_s``: it says what
        kept the model busy), ``Failed``, ``Cancelled`` (by its id, meanwhile: ``cancel``) or
        ``RequestError`` (a digest with the same id is being made). With nothing said in the
        window it answers without the model. ``stop`` (the app closing) cancels it: ``Busy``
        again, and what is still queued is skipped. The digest made is kept by its id
        (``kept``), and in the store as asked for or ``scheduled`` (``keep``)."""
        here = exports is None
        asked = self._timer()
        deadline = asked + (self.timeout_s if timeout is None else timeout)
        live = _Live(threading.Event(), here, request, asked, deadline)
        with self._lock:
            if request.id in self._live:
                raise RequestError(
                    "a digest with this id is already being made: give each its own", "id_in_use"
                )
            if request.id:
                self._live[request.id] = live
        made: Digest | None = None
        try:
            # A turn is taken before the store is read: reading a day of many stations holds
            # the store's read lock for a second, which callers queueing here mustn't multiply.
            self._take_turn(live, stop)
            try:
                made = self._run(request, exports, stop, live)
            finally:
                self._leave(live)
        finally:
            with self._lock:
                self._live.pop(request.id, None)
                if made is not None and request.id:
                    self._kept[request.id] = (made, here)
                    self._kept.move_to_end(request.id)
                    while len(self._kept) > KEPT:
                        self._kept.popitem(last=False)
        assert made is not None  # else it raised
        self.keep(made, scheduled=scheduled)
        return made

    def keep(self, digest: Digest, *, scheduled: bool = False) -> None:
        """Keep a digest made in the store, for the list of past ones (``Store.add_digest``),
        with every station whose name or words it carries and the classes those words were
        heard under: the lines it read, and its alerts that carry words. They decide, as for
        those lines, who may read it and how long it is kept. A digest that can't be kept (a
        full disk, the store closing) is still answered."""
        named, classes = digest.carries()
        try:
            self.store.add_digest(
                digest.payload(),
                made_at=self._clock(),
                scheduled=scheduled,
                heard_on=named,
                privacy=classes,
            )
        except sqlite3.Error:
            log.exception("keeping a digest in the store failed")

    def _run(
        self,
        request: Request,
        exports: Exports | None,
        stop: threading.Event | None,
        live: _Live,
    ) -> Digest:
        t0 = time.perf_counter()
        cancel = live.cancel
        names = {sid: s.name for sid, s in self.stations(exports).items()}
        gate = self._gate() if self._gate else None
        selection = self.select(request, exports, exports_of(gate))
        digest = Digest(
            request,
            names,
            selection.said,
            selection.skipped,
            alerts(self.store, request, exports),
            selection.rows,
        )
        digest.weak = selection.weak
        digest.unread = unread(
            request, selection.said, self.stations(), self._running_now, self.policies
        )
        for sid in selection.kept_here:
            digest.unread[sid] = "its kind of radio isn't sent online"
        digest.kept_here = sum(selection.kept_here.values())
        digest.gaps = gaps(self.store, request, exports, started=self.started)
        if self._music is not None and not sum(selection.said.values()):
            played = self._music()
            digest.music = [
                sid
                for sid in request.stations
                if request.since <= played.get(sid, -1.0) <= request.until
            ]
        if cancel.is_set():  # while the store was read
            raise Cancelled(CANCELLED)
        prompts = plan_prompts(selection.lines)
        if request.kind == "digest":  # "now" is about the last excerpts: one call reads them
            prompts = [part for prompt in prompts for part in in_parts(prompt)]
        if not prompts:
            return digest
        # Its calls wait behind live translation for PUT_OFF_S in all, less what it waited for
        # its turn among digests. Soon after one that wasn't made, it is owed its turn: no
        # such wait, and its calls stop only for an alert's translation.
        now = self._timer()
        owed = self._owed_until is not None and now < self._owed_until
        put_off = 0.0 if owed else max(0.0, PUT_OFF_S - (now - live.asked))
        job = DigestCalls(
            self._submit,
            request,
            prompts,
            names,
            self._ahead_owed if owed else self._ahead,
            cancel,
            timer=self._timer,
            deadline=live.deadline,
            put_off_s=put_off,
            gate=gate,
        )
        live.job = job
        job = self._wait(live, job, stop)
        if job.error is None:
            self._owed_until = None  # the model made a digest: the next waits as usual
        if job.error is not None:
            if isinstance(job.error, Unavailable | Busy):
                raise job.error
            if isinstance(job.error, CantAnswer):  # no model could take it: as one not loaded
                elsewhere = "no model could make it; the Wavescribe machine's page says why"
                why = str(job.error) if exports is None or job.error.anywhere else elsewhere
                raise NoModel(not_made(why)) from job.error
            # What went wrong is in the log ("digest failed"), never here: it may name folders.
            raise Failed(FAILED) from job.error
        digest.read = sum(len(p) for p in prompts)
        digest.calls = job.calls
        digest.points = job.points
        digest.uncited = job.uncited
        digest.nothing = not job.points and job.nones == len(prompts)
        if not job.points and not digest.nothing:
            digest.note = (
                "The model's reply cited none of the lines it read, or none that backs what it "
                "wrote, so it isn't shown: it may have missed things. Try again, or read the "
                "transcript."
            )
        digest.model = job.model
        digest.where = job.where
        digest.place = job.place
        digest.timings = {
            "model_ms": round(job.model_s * 1000),
            "total_ms": round((time.perf_counter() - t0) * 1000),
            # For its turns: in line behind other digests, then each call for the model.
            "waited_ms": round((now - live.asked + job.waited_s) * 1000),
        }
        event(
            log,
            "digest",
            kind=request.kind,
            stations=",".join(request.stations),
            minutes=round(request.minutes),
            said=sum(selection.said.values()),
            read=digest.read,
            calls=job.calls,
            gave_way=job.gave_way_in_all,
            points=len(job.points),
            outcome=digest.outcome,
            **digest.timings,
        )
        return digest
