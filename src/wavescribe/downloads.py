# SPDX-License-Identifier: Apache-2.0
"""Model downloads started from the page: progress for the page, and a stop.

Each download runs ``wavescribe models fetch <id>`` as a child process: the same licence check
and the rights holder's own repository at the pinned revision, and the only place the network
is used. The server process itself stays offline (``HF_HUB_OFFLINE=1``). Progress is how much
of the model is on disk (``modelfetch.model_bytes``) and the part-files being written: what an
earlier download kept, which this one goes on from, counts as done from the start.

Stopping a download (``stop``, the page's Stop) and stopping ``serve`` both end the child with
SIGTERM, which leaves the same files behind as Ctrl-C on the command line: Wavescribe's own
part-files, which the next download continues and checks against their sha256, stay; the
library's, which nothing continues (each is named after the process that wrote it), go. A child
that hasn't ended STOP_WAIT_S later is killed, and then its library part-files are removed here,
except those that were there before it began (another download's, perhaps).
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from wavescribe import partfiles
from wavescribe.log import event
from wavescribe.modelfetch import (
    DETAIL_PREFIX,
    FINISHED,
    FOR_SERVE_ENV,
    RETRY_ON_PAGE,
    library_parts,
    model_bytes,
    named,
    no_room_on_page,
    remove_parts,
    stopped_on_page,
    target_dir,
)
from wavescribe.registry import RETRY, ModelEntry, ModelRefusal, ModelRegistry
from wavescribe.units import GB

log = logging.getLogger(__name__)

FETCH_TIMEOUT_S = 6 * 3600
STOP_WAIT_S = 5.0  # after asking a download to stop, before it is killed
ERROR_MAX_CHARS = 500  # the longest sentence `models fetch` ends with is under 400
DETAIL_KEEP_CHARS = 2000  # of a download's own error text, for the log
SPEED_WINDOW_S = 20.0  # a download's speed is what arrived over about this long
SPEED_SPAN_S = 2.0  # and is said once two looks this far apart have measured it


NO_DOWNLOADS: dict[str, Any] = {
    "running": 0,
    "done_bytes": 0,
    "total_bytes": 0,
    "percent": None,
    "failed": [],
}


def fetch_command(model_id: str) -> list[str]:
    return [sys.executable, "-m", "wavescribe", "models", "fetch", model_id]


def _why(entry: ModelEntry, output: str) -> tuple[str, str | None]:
    """Why a download failed, for the page, and the error's own text for the log: the sentence
    `models fetch` ended with, where "run the same command again" becomes what the page
    offers; and the ``detail`` line it gave before it. Output that doesn't end with one of its
    sentences (it crashed) reads as something unexpected, the output's tail going to the log."""
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    raw = next(
        (
            line.removeprefix(DETAIL_PREFIX)
            for line in reversed(lines)
            if line.startswith(DETAIL_PREFIX)
        ),
        None,
    )
    if lines and lines[-1].startswith("wavescribe: "):
        line = lines[-1].removeprefix("wavescribe: ")
        if len(line) <= ERROR_MAX_CHARS:
            return line.replace(RETRY, RETRY_ON_PAGE), raw
        raw = raw or line
    return unexpected(entry), raw or "\n".join(lines[-20:])[-DETAIL_KEEP_CHARS:] or None


def unexpected(entry: ModelEntry, why: str = "something unexpected went wrong") -> str:
    return (
        f"Couldn't download {named(entry)}: {why}; the log says what. Nothing is broken; "
        f"{FINISHED}. {RETRY_ON_PAGE[0].upper()}{RETRY_ON_PAGE[1:]}."
    )


def _end(procs: list[subprocess.Popen[str]]) -> None:
    """SIGTERM to each child, and SIGKILL to those still running STOP_WAIT_S later."""
    for proc in procs:
        with contextlib.suppress(OSError):
            proc.terminate()
    deadline = time.monotonic() + STOP_WAIT_S
    for proc in procs:
        try:
            proc.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
            proc.wait()


class Downloads:
    def __init__(
        self,
        registry: ModelRegistry,
        on_done: Callable[[str], None] | None = None,
        command: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.registry = registry
        self.on_done = on_done  # called with the model id after a download succeeds
        # The child that downloads it: ``models fetch <id>``, unless another is given (the guide
        # videos' own command, guide_videos.py).
        self.command = command
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen[str]] = {}
        self._threads: dict[str, threading.Thread] = {}
        # The library's part-files in each download's folder when it began: not its own.
        self._before: dict[str, frozenset[Path]] = {}
        # (when, bytes) each time a running download was measured, for its speed.
        self._samples: dict[str, deque[tuple[float, int]]] = {}
        self.clock: Callable[[], float] = time.monotonic
        self._closed = False

    def start(self, model_id: str) -> dict[str, Any]:
        """Start downloading a model, after its licence and the room on its disk are settled:
        a refusal is a ``ModelError`` with the sentence (``ModelRefusal`` with code ``no_room``
        when the disk can't take it), before a byte is fetched; until the terms of use are
        accepted, ``terms.TermsNeeded``."""
        from wavescribe import terms

        terms.check("download")
        entry = self.registry.get(model_id)
        self.registry.check_license(entry)  # fail now, on the page, not in the thread
        with self._lock:
            job = self._jobs.get(model_id)
            if job is not None and job["state"] in ("running", "stopping"):
                return dict(job)
        with self._lock:  # what the downloads already running still have to write counts too
            running = [
                self.registry.get(m)
                for m, j in self._jobs.items()
                if j["state"] in ("running", "stopping") and m != model_id
            ]
        refusal = no_room_on_page(self.registry, entry, running)
        if refusal:
            raise ModelRefusal(refusal, "no_room")
        with self._lock:
            job = self._jobs.get(model_id)
            if job is not None and job["state"] in ("running", "stopping"):
                return dict(job)
            self._samples[model_id] = deque()
            target = target_dir(self.registry, entry)
            job = {
                "model": model_id,
                "state": "running",
                "started": time.time(),
                "error": None,
                "note": None,
                "total_bytes": int(entry.size_gb * GB) if entry.size_gb else None,
            }
            self._jobs[model_id] = job
            self._before[model_id] = library_parts(target)
            thread = threading.Thread(
                target=self._run, args=(entry, job), daemon=True, name=f"fetch-{model_id}"
            )
            self._threads[model_id] = thread
        thread.start()
        event(log, "model_fetch", model=model_id, source=entry.source)
        return dict(job)

    def _run(self, entry: ModelEntry, job: dict[str, Any]) -> None:
        env = {k: v for k, v in os.environ.items() if k != "HF_HUB_OFFLINE"}
        env[FOR_SERVE_ENV] = "1"  # the error's own text for the log; the settings left to serve
        proc = None
        raw: str | None = None
        try:
            with self._lock:  # close() and stop() end every child they can see: none after
                if self._closed:
                    raise OSError("Wavescribe stopped before the download began")
                if job["state"] == "stopping":  # stopped before it began
                    raise _StoppedFirst
                command = (self.command or fetch_command)(entry.id)
                proc = subprocess.Popen(
                    command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                )
                self._procs[entry.id] = proc
            try:
                out, err = proc.communicate(timeout=FETCH_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
            finally:
                with self._lock:
                    self._procs.pop(entry.id, None)
            if proc.returncode == 0:
                job["state"] = "done"
            elif self._closed:
                job["state"], job["error"] = "failed", "stopped when Wavescribe stopped"
            elif job["state"] == "stopping":
                self._stopped(entry, job)
            else:
                why, raw = _why(entry, err or out or "")
                job["state"], job["error"] = "failed", why
        except _StoppedFirst:
            self._stopped(entry, job)
        except subprocess.TimeoutExpired as e:
            job["state"], raw = "failed", f"{type(e).__name__}: {e}"
            job["error"] = unexpected(entry, f"it took longer than {FETCH_TIMEOUT_S // 3600} hours")
        except (OSError, subprocess.SubprocessError) as e:
            job["state"], raw = "failed", f"{type(e).__name__}: {e}"
            job["error"] = (
                f"Couldn't download {named(entry)}: Wavescribe stopped before it began. Nothing "
                f"is broken. {RETRY_ON_PAGE[0].upper()}{RETRY_ON_PAGE[1:]}."
                if self._closed
                else unexpected(entry, "the download couldn't be started")
            )
        if job["state"] == "failed":
            log.warning("download of %s failed: %s", entry.id, job["error"])
            if raw:
                log.warning("download of %s failed, in its own words: %s", entry.id, raw)
        job["finished"] = time.time()
        event(log, "model_fetched", model=entry.id, state=job["state"], error=job["error"])
        if job["state"] == "done" and self.on_done is not None and not self._closed:
            try:
                self.on_done(entry.id)
            except Exception:
                log.exception("applying the downloaded %s failed", entry.id)

    def _stopped(self, entry: ModelEntry, job: dict[str, Any]) -> None:
        """After the child ended on a stop: the library's part-files it left go (it removes
        them itself on SIGTERM, but not when it had to be killed); Wavescribe's own stay."""
        folder = target_dir(self.registry, entry)
        remove_parts(folder, keep=self._before.get(entry.id, frozenset()))
        job["state"], job["note"] = "stopped", stopped_on_page(folder, entry.revision)

    def stop(self, model_id: str) -> dict[str, Any]:
        """Stop a download that is running, as Ctrl-C stops `models fetch`, and return how it
        ended: "stopped", or "done" when it finished first. A download that has ended already
        is returned as it ended."""
        with self._lock:
            job = self._jobs.get(model_id)
            if job is None:
                raise ModelRefusal(
                    f"{model_id} isn't being downloaded: there is nothing to stop",
                    "not_downloading",
                )
            if job["state"] == "running":
                job["state"] = "stopping"
            proc = self._procs.get(model_id)
            thread = self._threads.get(model_id)
        if proc is not None:
            _end([proc])
        if thread is not None and thread is not threading.current_thread():
            thread.join(STOP_WAIT_S + 5)
        event(log, "model_fetch_stopped", model=model_id, state=job["state"])
        return self.status().get(model_id, dict(job))

    def forget(self, model_id: str) -> None:
        """Drop a download that has ended from the list (its model was removed since)."""
        with self._lock:
            job = self._jobs.get(model_id)
            if job is not None and job["state"] not in ("running", "stopping"):
                del self._jobs[model_id]

    def close(self) -> None:
        """Stop the downloads still running (``App.close``). Each is a child process, which
        would otherwise go on downloading after ``serve`` has stopped."""
        with self._lock:
            self._closed = True
            procs = list(self._procs.values())
        _end(procs)

    def status(self) -> dict[str, dict[str, Any]]:
        """Every download since the start, by model id. A running one has its ``bytes`` so
        far, its ``percent``, and from the second look on, SPEED_SPAN_S or more apart, its
        ``speed`` (bytes a second over the last SPEED_WINDOW_S) and ``eta_s``, the seconds
        left at that speed (None while nothing arrives, or with no size known)."""
        out = {}
        with self._lock:
            jobs = {k: dict(v) for k, v in self._jobs.items()}
        for model_id, job in jobs.items():
            if job["state"] in ("running", "stopping"):
                done = self._done(self.registry.get(model_id))
                job["bytes"] = done
                total = job.get("total_bytes")
                if total and done > total:  # the registry's size is rounded: never "2.4 of 2.3"
                    job["total_bytes"] = total = done
                job["percent"] = min(99.0, round(100 * done / total, 1)) if total else None
                job["speed"] = speed = self._speed(model_id, done)
                left = max(0, total - done) if total else None
                job["eta_s"] = round(left / speed) if left is not None and speed else None
            out[model_id] = job
        return out

    def summary(self) -> dict[str, Any]:
        """The downloads in one place, for ``/api/hello`` and the status event (docs/FEED.md):
        how many run, their bytes so far and in all, the percent of those that have a known
        size, and the downloads that failed and haven't been started again or removed since."""
        jobs = self.status()
        running = [j for j in jobs.values() if j["state"] in ("running", "stopping")]
        sized = [j for j in running if j.get("total_bytes")]
        total = sum(j["total_bytes"] for j in sized)
        done = sum(min(j.get("bytes") or 0, j["total_bytes"]) for j in sized)
        failed = [j for j in jobs.values() if j["state"] == "failed"]
        return {
            "running": len(running),
            "done_bytes": sum(j.get("bytes") or 0 for j in running),
            "total_bytes": total,
            "percent": round(min(100.0, 100 * done / total), 1) if total else None,
            "failed": [
                {"model": j["model"], "error": j["error"] or "the download failed"} for j in failed
            ],
        }

    def _done(self, entry: ModelEntry) -> int:
        """How much of a model is on disk while it downloads: what is there for good (what an
        earlier download kept included, which this one goes on from) and the library's
        part-files this download is writing."""
        folder = target_dir(self.registry, entry)
        before = self._before.get(entry.id, frozenset())
        writing = [p for p in library_parts(folder) if p not in before]
        return model_bytes(folder, entry.revision) + partfiles.size(writing)

    def _speed(self, model_id: str, done: int) -> int | None:
        """Bytes a second over the last SPEED_WINDOW_S of looks at a download, or None until
        two looks SPEED_SPAN_S apart have measured it."""
        now = self.clock()
        with self._lock:
            samples = self._samples.setdefault(model_id, deque())
            samples.append((now, done))
            while len(samples) > 2 and now - samples[1][0] >= SPEED_WINDOW_S:
                samples.popleft()
            then, before = samples[0]
        if now - then < SPEED_SPAN_S:
            return None
        return max(0, round((done - before) / (now - then)))


class _StoppedFirst(Exception):
    """A download stopped before its child process began."""
