# SPDX-License-Identifier: Apache-2.0
"""The assistant's jobs (questions, digests, LLM rules and their checks, rule suggestions), sent
to where the person chose to run them.

``Assistant`` takes the same calls as the pipeline's LLM queue (``request_llm``, ``llm_waiting``,
``llm_line``, ``llm_spent``), so Ask, digests and the rules hand it their jobs as they handed
them to the pipeline. Built in, every job goes to the pipeline unchanged. Outside, a job of a
kind that may go out runs on the assistant's own thread with ``OutsideLlm`` as its model; any
other kind stays on the built-in model.

What may leave this Mac (``JobSource.leaves``: anything but a program on this Mac that runs the
model here): ``gate`` is ``radio.bandplan.online_exports``, which Ask and digests apply where
they choose the lines a prompt holds, as they apply what may leave this machine for a viewer on
another one. An LLM rule or a keyword check is about one station: a station whose kind of radio
may not go online is checked on the built-in model, or not at all when there is none
(``kept_here`` counts those). Only a program on this Mac that runs the model here gets what the
built-in model gets.

Checked again at each call (``_hold``), since the person may switch while a job waits: a prompt
made under a gate that no longer holds (``gate.Gate``: where it runs or what may go online
changed since, ``changed``), or without one, and a rule check whose station may not go online
now, are answered by the built-in model instead, or not at all; never sent.

Falling back: when the outside source fails (it can't be reached, refuses the key, answers
nothing readable), the call is made on the built-in model when there is one and the job says
``fallback = "built_in"``, and the status says so and why; the outside source is tried again
after ``RETRY_S``. Without a built-in model the job says plainly that it isn't running.
"""

from __future__ import annotations

import copy
import itertools
import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

from wavescribe import platform
from wavescribe.log import event
from wavescribe.modelload import CantAnswer
from wavescribe.outside import programs
from wavescribe.outside.client import Client, OutsideError
from wavescribe.outside.gate import Gate
from wavescribe.outside.keys import KeyStore
from wavescribe.outside.source import JobSource, errors_of, jobs_of, place_fields, place_of
from wavescribe.radio import bandplan

log = logging.getLogger(__name__)

JOB = "assistant"
# The kinds of job that may run outside: their prompts are built with the gate (questions,
# digests), are about one station (rules, checks), or hold only the person's own words
# (suggestions). Anything else stays on the built-in model.
OUTSIDE_KINDS = frozenset({"ask", "llm", "digest", "llm-rules", "verify", "suggest"})
STATION_KINDS = frozenset({"llm-rules", "verify"})
OWN_WORDS = frozenset({"suggest"})  # only the person's own words; the others carry a gate
RETRY_S = 60.0
REMOTE_CHECK_S = 300.0  # how long what the program said of its model is trusted
# Why a model a program on this machine runs counts as online; {machine}: platform.MACHINE.
UNCONFIRMED = "couldn't confirm this model runs on this {machine}"
REMOTE_WHY = {
    "name": "its name marks a model the program runs elsewhere",
    "remote": "the program says it runs this model elsewhere",
    "unconfirmed": UNCONFIRMED,
}
QUEUE_MAX = 64
BUILT_IN_WAIT_S = 900.0
SPENT_KEEP = 500


class Unavailable(CantAnswer):
    """Neither the outside source nor the built-in model can answer; the text says why (the
    same family as a built-in model that couldn't be loaded, modelload.py)."""


class _Job:
    __slots__ = ("about", "given_up", "name", "no_model", "priority", "queued", "run", "station")

    def __init__(
        self,
        run: Callable[[Any], None],
        name: str,
        priority: float,
        station: str | None,
        about: tuple[str, ...],
        given_up: Callable[[], None] | None,
        no_model: Callable[[str], None] | None = None,
    ) -> None:
        self.run, self.name, self.priority, self.station = run, name, priority, station
        self.about, self.given_up, self.queued = about, given_up, time.monotonic()
        self.no_model = no_model


class Assistant:
    def __init__(
        self,
        pipeline: Any,
        settings: Callable[[], dict[str, Any]],
        stations: Callable[[], Iterable[Any]],
        keys: KeyStore,
        *,
        has_built_in: Callable[[], bool],
        client: Callable[..., Client] = Client,
        clock: Callable[[], float] = time.monotonic,
        retry_s: float = RETRY_S,
    ) -> None:
        self._pipeline = pipeline
        self._settings = settings
        self._stations = stations
        self.keys = keys
        self._has_built_in = has_built_in
        self._client = client
        self._clock = clock
        self.retry_s = retry_s
        self._lock = threading.Lock()
        self._q: queue.PriorityQueue = queue.PriorityQueue(QUEUE_MAX)
        self._tie = itertools.count()
        self._queued: dict[int, _Job] = {}
        self._thread: threading.Thread | None = None
        self._closed = threading.Event()
        self._spent: deque[tuple[float, float, str, tuple[str, ...]]] = deque(maxlen=SPENT_KEEP)
        self._doing: _Job | None = None
        self._local = threading.local()
        self.state = "ready"  # ready, on_built_in, not_running
        self.why: str | None = None
        self.since: float | None = None
        self._down_until = 0.0
        self.last: dict[str, Any] | None = None
        self.kept_here = 0  # rule checks of radio that may not go online, with no built-in model
        self.answered = 0
        self.failed = 0
        self.held = 0  # calls not sent: made under a gate that no longer held
        self._epoch = 0  # changes to where it runs and what may go online (``changed``)
        # (address, model): "local", "remote" or "unconfirmed", as the program's list said, and
        # when it was asked (``_check_remote``).
        self._remote: dict[tuple[str, str], tuple[str, float]] = {}

    # -- the job's source ------------------------------------------------------------------------

    def _set(self) -> JobSource:
        """The source as it is set, before what its program says of the model."""
        return jobs_of(self._settings(), set(programs.table()))[JOB]

    def source(self) -> JobSource:
        """The source, ``remote`` unless a program on this Mac that can say where it runs a
        model (``Program.remote_list``) said this one runs here: until then it leaves."""
        src = self._set()
        if not _confirmable(src):
            return src
        with self._lock:
            seen = self._remote.get((src.address, src.model))
        return src if seen is not None and seen[0] == "local" else replace(src, remote=True)

    def _remote_why(self, src: JobSource) -> str | None:
        if src.remote:
            return REMOTE_WHY["name"]
        if not _confirmable(src):
            return None
        with self._lock:
            seen = self._remote.get((src.address, src.model))
        state = seen[0] if seen is not None else "unconfirmed"
        why = REMOTE_WHY.get(state)
        return why.format(machine=platform.MACHINE) if why is not None else None

    def gate(self) -> Gate:
        """What a prompt may hold now, and when that was read: everything the built-in model may
        read (``exports`` None) unless what it is sent leaves this Mac, then
        ``bandplan.online_exports``. Carried to each call (``gate.under``)."""
        with self._lock:
            epoch = self._epoch
        if not self.source().leaves:
            return Gate(None, epoch)
        return Gate(bandplan.online_exports(list(self._stations())), epoch)

    def changed(self) -> None:
        """Where it runs or what may go online changed: a prompt made before isn't sent."""
        with self._lock:
            self._epoch += 1

    def outside(self) -> bool:
        return self.source().where != "built_in"

    def available(self) -> bool:
        """Whether a job can be answered (as far as is known before trying)."""
        return self.outside() or self._has_built_in()

    @property
    def translator_planned(self) -> bool:
        return self.available()

    def reset(self) -> None:
        """The source changed: forget how the last one fared."""
        with self._lock:
            self.state, self.why, self.since, self._down_until = "ready", None, None, 0.0
            self.last = None
            self._remote.clear()
        self.changed()

    # -- the pipeline's calls ------------------------------------------------------------------

    def request_llm(
        self,
        run: Callable[[Any], None],
        name: str = "llm",
        priority: float = 0.5,
        station: str | None = None,
        given_up: Callable[[], None] | None = None,
        *,
        about: Iterable[str] = (),
        put_off_s: float | None = None,
        urgent: float | None = None,
        no_model: Callable[[str], None] | None = None,
    ) -> bool:
        """Queue ``run(model)``: on the pipeline as before when the assistant is built in, or
        for a kind that stays here; else on the assistant's own thread. ``no_model`` is told
        why, in plain words, when no model could take it (modelload.py), wherever it ran; an
        LLM rule's check lost that way counts against its station, as the pipeline's do."""
        src = self.source()
        here = src.where == "built_in" or name not in OUTSIDE_KINDS
        if not here and name in STATION_KINDS and src.leaves and not self._may_go(station):
            here = True
            if not self._has_built_in():
                with self._lock:
                    self.kept_here += 1
                event(log, "outside_kept_here", job=JOB, kind=name, station=station)
                return False
        if here:
            return bool(
                self._pipeline.request_llm(
                    run,
                    name,
                    priority,
                    station,
                    given_up,
                    about=about,
                    put_off_s=put_off_s,
                    urgent=urgent,
                    no_model=no_model,
                )
            )
        job = _Job(run, name, priority, station, tuple(about), given_up, no_model)
        with self._lock:
            self._start()
            seq = next(self._tie)
            try:
                self._q.put_nowait((priority, seq, job))
            except queue.Full:
                if job.given_up:
                    job.given_up()
                return False
            self._queued[seq] = job
        return True

    def llm_waiting(self, below: float) -> bool:
        if not self.outside():
            return bool(self._pipeline.llm_waiting(below))
        with self._lock:
            return any(j.priority < below for j in self._queued.values())

    def llm_line(self, run: Callable[[Any], None]) -> dict[str, Any] | None:
        with self._lock:
            mine = next(((s, j) for s, j in self._queued.items() if j.run is run), None)
            if mine is not None:
                ahead = [
                    j
                    for s, j in self._queued.items()
                    if (j.priority, s) < (mine[1].priority, mine[0])
                ]
                kinds = [_kind(j.name) for j in ahead]
                if self._doing is not None:
                    kinds.append(_kind(self._doing.name))
                order = sorted(set(kinds), key=lambda k: -kinds.count(k))
                return {"behind": len(kinds), "kinds": order}
        return self._pipeline.llm_line(run)

    def llm_spent(self, last_s: float) -> dict[tuple[str, tuple[str, ...]], float]:
        out = dict(self._pipeline.llm_spent(last_s) or {})
        now = self._clock()
        for ended, seconds, kind, about in list(self._spent):
            if ended > now - last_s:
                out[kind, about] = out.get((kind, about), 0.0) + seconds
        return out

    def music_heard(self) -> dict[str, float]:
        return self._pipeline.music_heard()

    # -- the assistant's thread ----------------------------------------------------------------

    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, daemon=True, name="outside")
            self._thread.start()

    def _work(self) -> None:
        model = OutsideLlm(self)
        while not self._closed.is_set():
            try:
                _, seq, job = self._q.get(timeout=1.0)
            except queue.Empty:
                continue
            with self._lock:
                self._queued.pop(seq, None)
                self._doing = job
            self._local.job = job
            t0 = self._clock()
            try:
                job.run(model)
            except CantAnswer as e:  # said, never a traceback: the same as a model not loaded
                event(
                    log,
                    "assistant_unanswered",
                    level=logging.WARNING,
                    job=JOB,
                    kind=job.name,
                    station=job.station,
                    why=str(e),
                )
                if job.name == "llm-rules" and not e.counted:
                    self._pipeline.lost_rule_check(job.station)
                if job.no_model is not None:
                    job.no_model(str(e))
            except Exception:
                log.exception("an assistant job (%s) failed", job.name)
            finally:
                with self._lock:
                    self._doing = None
                    self._spent.append(
                        (self._clock(), self._clock() - t0, _kind(job.name), job.about)
                    )
                self._local.job = None

    def close(self) -> None:
        self._closed.set()

    # -- one call ------------------------------------------------------------------------------

    def complete(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        on_text: Callable[[str], None] | None,
        gate: Gate | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """One call: outside unless it failed less than ``retry_s`` ago, else (or when it fails)
        on the built-in model where the job allows it. ``gate``: the one its prompt was made
        under; one that no longer holds keeps it here (``_hold``)."""
        src = self.source()
        if src.where == "built_in":
            return self._built_in(messages, max_tokens, on_text)
        src = self._check_remote()
        held = self._hold(src, gate)
        if held is not None:  # never sent: the built-in model, whatever ``fallback`` says
            job: _Job | None = getattr(self._local, "job", None)
            with self._lock:
                self.held += 1
                if not self._has_built_in() and job is not None and job.name in STATION_KINDS:
                    self.kept_here += 1
            event(
                log,
                "outside_held",
                job=JOB,
                kind=job.name if job else None,
                station=job.station if job else None,
                where=src.where,
                why=held,
            )
            if self._has_built_in():
                return self._built_in(messages, max_tokens, on_text)
            raise Unavailable(f"not sent to {src.host}: {held}")
        if self._clock() < self._down_until and self._may_fall_back(src):
            return self._built_in(messages, max_tokens, on_text)
        held = _terms_hold(src)
        if held is not None:  # nothing leaves this computer before the terms are accepted
            self._failed(src, held)
            if self._may_fall_back(src):
                return self._built_in(messages, max_tokens, on_text)
            raise Unavailable(f"the assistant's model at {src.host} wasn't asked: {held}")
        said = [False]

        def shown(text: str) -> None:
            said[0] = True
            if on_text is not None:
                on_text(text)

        t0 = self._clock()
        try:
            key = self.keys.get(JOB, src.host)
            client = self._client(src.address, key=key, program=programs.program(src.program))
            text, stats = client.chat(
                messages,
                model=src.model,
                max_tokens=max_tokens,
                on_text=shown if on_text is not None else None,
            )
        except (OutsideError, OSError, ValueError) as e:
            why = str(e) if isinstance(e, OutsideError) else f"{src.host}: {type(e).__name__}"
            self._failed(src, why)
            if not said[0] and self._may_fall_back(src):
                return self._built_in(messages, max_tokens, on_text)
            raise Unavailable(
                f"the assistant's model at {src.host} gave no answer: {why}; check that it is "
                "running, or change where the assistant runs"
            ) from None
        ms = round((self._clock() - t0) * 1000)
        with self._lock:
            self.state, self.why, self.since = "ready", None, None
            self.answered += 1
            self.last = {
                "at": time.time(),
                "ms": ms,
                "model": src.model,
                "where": src.where,
                "place": place_of(src),
            }
        event(
            log,
            "outside_answer",
            job=JOB,
            where=src.where,
            host=src.host,
            model=src.model,
            ms=ms,
            **{k: v for k, v in stats.items() if isinstance(v, int)},
        )
        return text, {
            "model": src.model,
            "where": src.where,
            "place": place_of(src),
            "ms": ms,
            **stats,
        }

    def _may_fall_back(self, src: JobSource) -> bool:
        return src.fallback == "built_in" and self._has_built_in()

    def _failed(self, src: JobSource, why: str) -> None:
        with self._lock:
            self.failed += 1
            self._down_until = self._clock() + self.retry_s
            self.state = "on_built_in" if self._may_fall_back(src) else "not_running"
            self.why = why
            self.since = self.since or time.time()
        event(
            log,
            "outside_failed",
            level=logging.WARNING,
            job=JOB,
            where=src.where,
            host=src.host,
            model=src.model,
            why=why,
            state=self.state,
        )

    def _built_in(
        self, messages: list[dict[str, str]], max_tokens: int, on_text: Callable[[str], None] | None
    ) -> tuple[str, dict[str, Any]]:
        """The same call on the built-in model, on the translation thread, waited for."""
        if not self._has_built_in():
            raise Unavailable(
                "no built-in model can answer: install one, or set where the assistant runs"
            )
        job: _Job | None = getattr(self._local, "job", None)
        box: queue.Queue = queue.Queue(1)

        def run(llm: Any) -> None:
            try:
                if not hasattr(llm, "complete"):
                    raise Unavailable(
                        f"this run translates with {llm.model_id}, which can't answer"
                    )
                text = llm.complete(messages, max_tokens=max_tokens, on_text=on_text)
                box.put(
                    (
                        text,
                        {
                            "model": llm.model_id,
                            "where": "built_in",
                            "place": "built_in",
                            **dict(getattr(llm, "last_stats", {}) or {}),
                        },
                    )
                )
            except BaseException as e:  # noqa: BLE001 - handed to the waiting caller through the box
                box.put(e)

        def no_model(why: str) -> None:  # the built-in model couldn't be loaded: why, at once
            box.put(Unavailable(why, anywhere=True, counted=True))  # the pipeline counted it

        queued = self._pipeline.request_llm(
            run,
            job.name if job else "llm",
            job.priority if job else 0.5,
            job.station if job else None,
            about=job.about if job else (),
            no_model=no_model,
        )
        if not queued:
            raise Unavailable("the built-in model can't take it now (its queue is full)")
        try:
            got = box.get(timeout=BUILT_IN_WAIT_S)
        except queue.Empty:
            raise Unavailable("the built-in model didn't answer in time") from None
        if isinstance(got, BaseException):
            raise got
        return got

    def _may_go(self, station_id: str | None) -> bool:
        if station_id is None:
            return False
        station = next((s for s in self._stations() if s.id == station_id), None)
        return station is not None and bandplan.may_go_online(station)

    def _hold(self, src: JobSource, gate: object) -> str | None:
        """Why this call mustn't go to ``src`` now, or None. Only what leaves this Mac is held:
        a rule check by its station's kind of radio as it is now, a prompt by the gate it was
        made under, which must still hold; the person's own words (suggestions) always go."""
        if not src.leaves:
            return None
        job: _Job | None = getattr(self._local, "job", None)
        kind = job.name if job is not None else None
        if job is not None and kind in STATION_KINDS:
            if self._may_go(job.station):
                return None
            return f"its station's kind of radio doesn't leave this {platform.MACHINE}"
        if kind in OWN_WORDS:
            return None
        if not isinstance(gate, Gate):
            return f"it was made without the check of what may leave this {platform.MACHINE}"
        with self._lock:
            epoch = self._epoch
        if gate.epoch != epoch:
            return "where the assistant runs, or what may go online, changed while it was made"
        if gate.exports is None:
            return f"it was made for a model on this {platform.MACHINE}"
        now = bandplan.online_exports(list(self._stations()))
        if not (gate.exports.stations <= now.stations and gate.exports.classes <= now.classes):
            return "what may go online changed while it was made"
        return None

    def _check_remote(self, *, force: bool = False) -> JobSource:
        """The source, after asking a program on this Mac whether it runs the model here (its
        own list: ``Program.remote_list``; Ollama marks a cloud model there). Only a program on
        this Mac is asked: anything else already leaves, and asking it would be sending before
        the terms allow. A model it doesn't list as its own, and a list that can't be read,
        leave it unconfirmed, so it leaves (``source``). Asked at most every
        ``REMOTE_CHECK_S``; a model that stops being confirmed counts as a change."""
        src = self._set()
        if not _confirmable(src):
            return self.source()
        k = (src.address, src.model)
        with self._lock:
            seen = self._remote.get(k)
        if seen is not None and not force and self._clock() - seen[1] < REMOTE_CHECK_S:
            return self.source()
        prog = programs.program(src.program)
        said: bool | None = None
        try:
            ask = getattr(self._client(src.address, program=prog), "remote", None)
            answer = ask(src.model) if callable(ask) else None  # Client.remote: bool | None
            said = answer if isinstance(answer, bool) else None
        except (OutsideError, OSError, ValueError):
            said = None
        state = "unconfirmed" if said is None else "remote" if said else "local"
        with self._lock:
            self._remote[k] = (state, self._clock())
        if state != "local":
            event(
                log, "outside_remote_model", job=JOB, program=prog.id, model=src.model, state=state
            )
        if seen is not None and seen[0] == "local" and state != "local":
            self.changed()
        return self.source()

    def check_where(self) -> None:
        """Ask now (the person just set the source), so the status is right at once."""
        self._check_remote(force=True)

    # -- status --------------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Where the assistant runs and how it fares, for the page, the API and the CLI. The key
        is only said to be set, where, and its last four characters."""
        src = self.source()
        settings = self._settings()
        prog = programs.program(src.program)
        remote_why = self._remote_why(self._set()) if src.remote else None  # takes the lock
        with self._lock:
            out: dict[str, Any] = {
                "job": JOB,
                **src.to_dict(),
                "where": src.where,
                "online": src.online,
                "leaves": src.leaves,
                "remote": src.remote,
                "remote_why": remote_why,
                **place_fields(place_of(src)),
                "tested": None if src.where == "built_in" else False,
                "program_name": prog.name if src.where != "built_in" else None,
                "note": prog.context if src.where != "built_in" else None,
                "key": self.keys.status(JOB, src.host) if src.address else None,
                "state": "built_in" if src.where == "built_in" else self.state,
                "why": None if src.where == "built_in" else self.why,
                "since": None if src.where == "built_in" else self.since,
                "built_in_available": self._has_built_in(),
                "last": self.last,
                "answered": self.answered,
                "failed": self.failed,
                "held": self.held,
                "queued": len(self._queued),
                "kept_here": self.kept_here,
                "error": errors_of(settings, set(programs.table())).get(JOB),
            }
        return out

    def brief(self) -> dict[str, Any]:
        """What the page's header needs for its mark: where it runs and how it stands (no
        address: another machine may see the status)."""
        src = self.source()
        with self._lock:
            state = "built_in" if src.where == "built_in" else self.state
        return {
            JOB: {
                "where": src.where,
                "online": src.online,
                "leaves": src.leaves,
                "state": state,
                "model": src.model or None,
            }
        }

    def test(self) -> dict[str, Any]:
        """One small request, holding no radio text: whether the source answers, with the key it
        has, and knows the model."""
        src = self.source()
        if src.where == "built_in":
            return {"ok": self._has_built_in(), "where": "built_in"}
        src = self._check_remote(force=True)
        out: dict[str, Any] = {
            "where": src.where,
            "host": src.host,
            "model": src.model,
            "remote": src.remote,
        }
        held = _terms_hold(src)
        if held is not None:
            return {**out, "ok": False, "error": held, "code": "terms"}
        t0 = self._clock()
        try:
            client = self._client(
                src.address, key=self.keys.get(JOB, src.host), program=programs.program(src.program)
            )
            models = client.models()
            out["models"] = len(models)
            out["model_listed"] = src.model in models
            text, _ = client.chat(
                [{"role": "user", "content": "Reply with the word OK."}],
                model=src.model,
                max_tokens=8,
            )
            out.update(ok=True, answer=text[:40], ms=round((self._clock() - t0) * 1000))
        except (OutsideError, OSError, ValueError) as e:
            out.update(ok=False, error=str(e) if isinstance(e, OutsideError) else type(e).__name__)
        return out


class OutsideLlm:
    """The assistant's model as Ask, digests and the rules see it (``ask.Llm``): each call goes
    through ``Assistant.complete``. ``model_id`` and ``last_stats`` are those of the last call,
    ``where`` where it ran."""

    def __init__(self, assistant: Assistant) -> None:
        self._assistant = assistant
        self.model_id = assistant.source().model or "outside"
        self.where = assistant.source().where
        self.place = place_of(assistant.source())  # where the last call was answered
        self.last_stats: dict[str, Any] = {}
        self.last_finish_reason: str | None = None
        self._gate: Gate | None = None

    def under(self, gate: Gate | None) -> OutsideLlm:
        """This model, for prompts made under ``gate`` (``gate.under``)."""
        bound = copy.copy(self)
        bound._gate = gate
        return bound

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 512,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        text, stats = self._assistant.complete(messages, max_tokens, on_text, self._gate)
        self.model_id = str(stats.pop("model", self.model_id))
        self.where = str(stats.pop("where", self.where))
        self.place = str(stats.pop("place", self.place))
        self.last_finish_reason = stats.pop("finish_reason", None)
        self.last_stats = {**stats, "where": self.where, "place": self.place}
        return text


def _confirmable(src: JobSource) -> bool:
    """A program on this Mac that says in its own list where it runs a model, set without a
    name that already marks it as running elsewhere."""
    return (
        src.source == "program"
        and src.loopback
        and not src.remote
        and bool(programs.program(src.program).remote_list)
    )


def _terms_hold(src: JobSource) -> str | None:
    """Why nothing may be sent to ``src`` now: another computer or an online service is
    something leaving this one (the terms of use's ``send``, terms.py); a program on this Mac
    that runs the model here isn't. An older acceptance lets what was set up carry on, as for
    the other outputs."""
    if not src.leaves:
        return None
    from wavescribe import terms

    if terms.terms_needed("send", carrying_on=True) is None:
        return None
    return "the terms of use aren't accepted yet"


def _kind(name: str) -> str:
    from wavescribe.workers.queue import JOB_KINDS

    return JOB_KINDS.get(name, "other")
