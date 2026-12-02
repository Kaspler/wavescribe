# SPDX-License-Identifier: Apache-2.0
"""Translating stored text afterwards, when the person asks for it.

Lines can be written down without their translation: their station's translation was paused
while the Mac caught up (translate/pauses.py), they waited too long or found no room, no
translation model was there yet, or the station wasn't translated then. Nothing translates them
by itself. The person can ask for a stretch of one station's stored text to be translated now:
the lines heard between two moments (the last 24 hours when no start is given) that have no
translation into one of the station's languages, the newest first, at most ``MAX_LINES`` of them
(found among at most ``SCAN_LINES``).

Live work comes first. Each line is one job on the translation thread at ``LATER_PRIORITY``,
behind every station's line, alert translation, check, question and digest call, and the next is
queued only once it is done, so what is being said now waits at most for the one line under way.
While any station's translation is paused, a request waits (``held``). When the queue is full a
line makes way and is asked again a little later. A request can be stopped at any time; it says
how far it got.

A line translated this way keeps the translation with the flag ``translated:<language>:later``
in place of the one that said why it had none, so the page, the feed and search tell it from one
translated as it was said. The feed, the webhooks and the page's live view carried the line
already when it was said; they don't send it again. A line the model couldn't translate before
for what it said (``NOT_AGAIN``: it declined, wrote a remark, or a reply far too long or empty)
is left as it is: asked again, it says the same. One it can't translate this time keeps its
words, with the flag saying why. Requests and their progress live in memory: a restart forgets
them, and what was translated is in the store.
"""

from __future__ import annotations

import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from wavescribe.config import Station
from wavescribe.languages import same_language, translation_targets
from wavescribe.pipeline import MT_STALE_S
from wavescribe.refusal import Refusal
from wavescribe.translate.checks import NOT_AGAIN, left_out_why

MAX_LINES = 500  # one request translates at most this many lines
SCAN_LINES = 5000  # and looks for them among at most this many untranslated ones
DEFAULT_SPAN_S = 86400.0  # without a start: the last 24 hours
MAX_JOBS = 4  # requests not finished, at most
KEEP_ENDED_S = 600.0  # a finished request is shown this long
KEEP_ENDED = 10  # and at most this many of them
RETRY_S = 5.0  # a line that found no room (other jobs fill the queue) is asked again after this
# A line heard this recently with no translation and no flag saying why may still be waiting for
# live translation (which skips it at MT_STALE_S): it is left to that.
PENDING_S = MT_STALE_S + 60.0
HELD_POLL_S = 2.0  # how often a request held behind paused translation looks again
# Behind live translation and a digest's calls; ahead of an LLM rule's pass only until that has
# waited its minute (rules/llm.py). The order of the LLM's work is listed in pipeline.py.
LATER_PRIORITY = sys.float_info.max * 0.75

MACHINE = "Mac" if sys.platform == "darwin" else "computer"
NO_TRANSLATOR = "No translation model is ready: download one under Settings → Languages"
LOAD_FAILED = "The translation model couldn't be loaded; Settings → Health says what went wrong"
FAILED = "Translating stopped on an error: ask again, and if it stops again, the log says why"


class LaterRefusal(Refusal):
    """A request to translate a stretch that can't be made; ``code`` names why."""


@dataclass(frozen=True)
class Line:
    segment_id: int
    text: str
    language: str
    targets: tuple[str, ...]


@dataclass
class Job:
    id: str
    station_id: str
    station_name: str
    languages: tuple[str, ...]
    since: float
    until: float
    lines: list[Line]
    found: int  # untranslated lines found in the stretch (more than ``lines`` past MAX_LINES)
    skipped: int  # lines the model couldn't translate before for what they say: left as they are
    created_at: float
    state: str = "queued"  # queued, translating, held, done, cancelled, failed
    done: int = 0  # lines translated now
    failed: int = 0  # lines the model couldn't translate this time
    gone: int = 0  # lines no longer stored when their turn came (pruned)
    translated: list[int] = field(default_factory=list)  # segment ids now translated
    ended_at: float | None = None
    reason: str | None = None
    stop: bool = False

    @property
    def ended(self) -> bool:
        return self.state in ("done", "cancelled", "failed")


class LaterTranslations:
    """The person's requests to translate stored text afterwards, one after another, on a
    thread of its own that hands the translation thread one line at a time."""

    def __init__(self, pipeline: Any, store: Any, clock: Callable[[], float] = time.time) -> None:
        self._pipeline = pipeline
        self._store = store
        self._clock = clock
        self._cond = threading.Condition()
        self._jobs: dict[str, Job] = {}
        self._worker: threading.Thread | None = None
        self._closed = False

    # -- requests -----------------------------------------------------------------------------

    def start(
        self,
        station: Station,
        since: float | None = None,
        until: float | None = None,
        limit: int = MAX_LINES,
    ) -> dict[str, Any]:
        """Translate the untranslated lines of ``station`` heard between ``since`` and ``until``
        (epoch seconds; now, and 24 hours before it, when not given), the newest first, at most
        ``limit``. The request as ``view`` shows it, or a ``LaterRefusal``."""
        now = self._clock()
        until = now if until is None else float(until)
        since = until - DEFAULT_SPAN_S if since is None else float(since)
        if since >= until:
            raise LaterRefusal("the start must come before the end", "bad_range")
        if not 1 <= limit <= MAX_LINES:
            raise LaterRefusal(f"limit must be 1 to {MAX_LINES} lines", "bad_limit")
        targets = translation_targets(station.language, station.translate_to)
        if not targets:
            raise LaterRefusal(
                f"{station.name} isn't translated into any language: choose one under Translate "
                "into first",
                "no_languages",
            )
        if not self._pipeline.translator_planned:
            raise LaterRefusal(NO_TRANSLATOR, "no_translator")
        lines, skipped = self._lines(station, targets, since, until, now - PENDING_S)
        if not lines:
            more = f" ({skipped} the model couldn't translate before)" if skipped else ""
            raise LaterRefusal(
                f"Every line of {station.name} in that stretch has its translation already{more}",
                "nothing_untranslated",
                skipped=skipped,
            )
        job = Job(
            secrets.token_hex(4),
            station.id,
            station.name,
            targets,
            since,
            until,
            lines[:limit],
            len(lines),
            skipped,
            now,
        )
        with self._cond:
            self._prune(now)
            if self._closed:
                raise LaterRefusal("Wavescribe is stopping", "stopping")
            if sum(not j.ended for j in self._jobs.values()) >= MAX_JOBS:
                raise LaterRefusal(
                    f"{MAX_JOBS} stretches are waiting to be translated already: let one finish, "
                    "or stop one",
                    "too_many",
                )
            if not any(not j.ended for j in self._jobs.values()):
                job.state = "translating"  # nothing asked for before it: its turn now
            self._jobs[job.id] = job
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, name="later", daemon=True)
                self._worker.start()
            self._cond.notify_all()
            return self._view(job)

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        """Stop a request: the line under way finishes, no other starts. None when there is no
        such request."""
        with self._cond:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if not job.ended:
                job.stop = True
                if job.state == "queued":
                    self._end(job, "cancelled")
                self._cond.notify_all()
            return self._view(job)

    def view(self) -> list[dict[str, Any]]:
        """Every request not finished, and those finished in the last ten minutes, oldest
        first."""
        with self._cond:
            self._prune(self._clock())
            return [self._view(j) for j in self._jobs.values()]

    def close(self) -> None:
        """Stop every request (Wavescribe is stopping)."""
        with self._cond:
            self._closed = True
            for job in self._jobs.values():
                job.stop = True
            self._cond.notify_all()

    def _lines(
        self, station: Station, targets: tuple[str, ...], since: float, until: float, live: float
    ) -> tuple[list[Line], int]:
        """The lines to translate, and how many the model couldn't translate before for what
        they say; a line heard after ``live`` that no flag explains is left to live
        translation."""
        lines, skipped = [], 0
        for row in self._store.untranslated(station.id, targets, since, until, SCAN_LINES):
            missing = [t for t in row["missing"] if not same_language(t, row["language"])]
            whys = {t: left_out_why(row["flags"], t) for t in missing}
            if row["t_start"] > live:
                missing = [t for t in missing if whys[t] is not None]
            want = tuple(t for t in missing if whys[t] not in NOT_AGAIN)
            if want:
                lines.append(Line(row["id"], row["text"], row["language"], want))
            elif missing:
                skipped += 1
        return lines, skipped

    # -- the work -----------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            with self._cond:
                job = next((j for j in self._jobs.values() if not j.ended), None)
                if job is None or self._closed:
                    if job is not None:
                        self._end(job, "cancelled")
                    self._worker = None
                    return
                job.state = "translating"
            self._run(job)

    def _run(self, job: Job) -> None:
        for line in job.lines:
            # Live translation first: while a station's translation is paused, wait.
            while self._pipeline.translations_paused() and not self._stopping(job):
                self._set(job, "held")
                with self._cond:
                    self._cond.wait(HELD_POLL_S)
            if self._stopping(job):
                break
            self._set(job, "translating")
            if not self._one(job, line):
                break
        with self._cond:
            if job.ended:
                return
            if job.stop:
                self._end(job, "cancelled")
            elif job.state != "failed":
                self._end(job, "done")

    def _one(self, job: Job, line: Line) -> bool:
        """Translate one line through the translation thread; False when the request ends."""
        while True:
            outcome = self._attempt(job, line)
            if outcome is None:  # stopped while it waited for its turn
                return False
            if outcome.get("no_model"):  # why, in plain words (modelload.py)
                why = str(outcome["no_model"])
                return self._fail(job, why[:1].upper() + why[1:] if why else LOAD_FAILED)
            if outcome.get("error"):
                return self._fail(job, FAILED)
            if outcome.get("again"):  # no room in the queue: asked again in a moment
                if not self._pipeline.translator_planned:
                    return self._fail(job, NO_TRANSLATOR)
                with self._cond:
                    self._cond.wait(RETRY_S)
                if self._stopping(job):
                    return False
                continue
            with self._cond:
                if "got" not in outcome:  # stopped as its turn came
                    return False
                if outcome["kept"]:
                    job.done += 1
                    job.translated.append(line.segment_id)
                elif outcome["got"]:
                    job.gone += 1  # pruned meanwhile, or translated meanwhile
                else:
                    job.failed += 1
            return True

    def _attempt(self, job: Job, line: Line) -> dict[str, Any] | None:
        """One try at translating ``line`` on the translation thread, behind live work: what
        came of it, or None when the request was stopped while it waited."""
        done = threading.Event()
        outcome: dict[str, Any] = {}

        def run(translator: Any) -> None:
            try:
                if job.stop:
                    return
                got, left = {}, {}
                for target in line.targets:
                    text, why = self._pipeline.translate_text(
                        translator, line.text, line.language, target
                    )
                    if text is not None:
                        got[target] = text
                    else:
                        left[target] = why
                kept = self._store.add_later_translations(
                    line.segment_id, got, translator.model_id, left
                )
                outcome.update(got=got, kept=kept)
            except Exception:
                outcome["error"] = True
                raise  # the translation thread logs it
            finally:
                done.set()

        def made_way() -> None:
            outcome["again"] = True
            done.set()

        def no_model(why: str) -> None:
            outcome["no_model"] = why or LOAD_FAILED
            done.set()

        if not self._pipeline.request_llm(
            run,
            "later",
            LATER_PRIORITY,
            job.station_id,
            made_way,
            about=(job.station_name,),
            no_model=no_model,
        ):
            return {"again": True}
        while not done.wait(0.5):
            if self._stopping(job):
                return None  # its job, when its turn comes, does nothing
        return outcome

    def _fail(self, job: Job, reason: str) -> bool:
        with self._cond:
            job.reason = reason
            self._end(job, "failed")
        return False

    # -- bookkeeping (under the lock, except _stopping, _set and _fail) -------------------------

    def _stopping(self, job: Job) -> bool:
        return job.stop or self._closed

    def _set(self, job: Job, state: str) -> None:
        with self._cond:
            if not job.ended:
                job.state = state

    def _end(self, job: Job, state: str) -> None:
        job.state = state
        job.ended_at = self._clock()

    def _prune(self, now: float) -> None:
        ended = [j for j in self._jobs.values() if j.ended]
        for j in ended[: max(0, len(ended) - KEEP_ENDED)]:
            del self._jobs[j.id]
        for j in [j for j in self._jobs.values() if j.ended]:
            if now - (j.ended_at or now) >= KEEP_ENDED_S:
                del self._jobs[j.id]

    def _view(self, job: Job) -> dict[str, Any]:
        total = len(job.lines)
        return {
            "id": job.id,
            "station": job.station_id,
            "languages": list(job.languages),
            "since": round(job.since, 1),
            "until": round(job.until, 1),
            "state": job.state,
            "total": total,
            "done": job.done,
            "failed": job.failed,
            "gone": job.gone,
            "found": job.found,
            "skipped": job.skipped,
            "translated": list(job.translated),
            "created_at": round(job.created_at, 1),
            "ended_at": None if job.ended_at is None else round(job.ended_at, 1),
            "message": _message(job, total),
        }


def _message(job: Job, total: int) -> str:
    """The request's state in a sentence."""
    of = f"{job.done} of {total} line{'' if total == 1 else 's'}"
    if job.state == "queued":
        return f"Waiting for the stretch asked for before it: {total} lines of {job.station_name}"
    if job.state == "held":
        return (
            f"Waiting: this {MACHINE} is catching up with live translation first ({of} translated)"
        )
    if job.state == "translating":
        return f"Translating behind what is being said now: {of}"
    if job.state == "cancelled":
        return f"Stopped after {of}"
    if job.state == "failed":
        return f"{job.reason or FAILED} ({of} translated)"
    said = f"Translated {job.done} line{'' if job.done == 1 else 's'} of {job.station_name}"
    if job.failed:
        said += f"; the model couldn't translate {job.failed}"
    if job.found > total:
        said += f"; {job.found - total} more in that stretch: ask again for them"
    return said
