# SPDX-License-Identifier: Apache-2.0
"""Trials: an internet address heard before anyone keeps it (``/api/manage/hear``).

A trial decodes the address with an ffmpeg subprocess, by the same command and options as a
station's (``StreamSource``, read once), and passes the audio on to the page's player through
``/audio/<id>.pcm``, as the ear does for radio. Nothing else gets it: not the store, the disk,
the rules, the gate or the speech model. It isn't a station: the stations list, the feed and
other machines never see it.

At most ``MAX_TRIALS`` run at once: a new one replaces the oldest that nobody listens to, else
the oldest. Asking again for an address that runs gives the trial that plays it. A trial stops
by itself and says why (``stopped``): ``unheard`` when nobody has listened for ``GRACE_S``
(before the first listener as after the last), ``ended`` when the address ended after it
played, ``failed`` when it never played (``error`` says why, in the words Check gives for the
address: the probe is asked), ``replaced`` by a newer one, ``paused`` when listening pauses. A
stopped trial is kept, to say so, until it is deleted or ``KEPT_STOPPED`` newer stopped ones
push it out.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from wavescribe.log import event
from wavescribe.sources.stream import StreamSource
from wavescribe.web.audio import AudioTap

if TYPE_CHECKING:
    import queue

    from wavescribe.app import App

log = logging.getLogger(__name__)

PREFIX = "trial."  # every trial's id starts so; no station's id has a dot (config._STATION_ID)
MAX_TRIALS = 2  # running at once: a page left open can't pile up ffmpegs
GRACE_S = 5.0  # how long a trial runs with nobody listening
KEPT_STOPPED = 4  # stopped trials kept to say why they stopped
JOIN_S = 3.0  # how long stopping one waits for its thread, once ffmpeg is killed
NAME_MAX = 120
FROM = "internet"
STARTING, PLAYING, STOPPED = "starting", "playing", "stopped"
UNHEARD, ENDED, FAILED, REPLACED, PAUSED = "unheard", "ended", "failed", "replaced", "paused"
CLOSED = "closed"
PAUSED_LINE = "Listening is paused: resume it to hear anything."  # as the ear says it


class TrialTap(AudioTap):
    """A trial's audio for the page's player. Once the trial has stopped, a listener that comes
    late is told the end at once, rather than waiting for audio that won't come."""

    def __init__(self, trial_id: str) -> None:
        super().__init__(trial_id)
        self.ended = False

    def add_listener(self) -> queue.Queue[bytes | None]:
        q = super().add_listener()
        with self._lock:
            if self.ended:
                self._listeners.discard(q)
                q.put_nowait(None)
        return q

    def close(self) -> None:
        with self._lock:
            self.ended = True
        super().close()


@dataclass(eq=False)
class Trial:
    id: str
    url: str
    name: str
    source: StreamSource
    tap: TrialTap
    started: float  # epoch seconds
    unheard_since: float | None  # monotonic: since when nobody has listened
    state: str = STARTING
    stopped: str | None = None  # why, once it has stopped
    error: str | None = None
    thread: threading.Thread | None = None


def plain_name(url: str) -> str:
    """A name for an address nobody named: its host, without ``www.``."""
    host = urlsplit(url).hostname or url
    return host.removeprefix("www.")


class Trials:
    def __init__(self, app: App, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> None:
        self.app = app
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self._lock = threading.Lock()
        self._trials: OrderedDict[str, Trial] = OrderedDict()  # oldest first
        self._closed = threading.Event()
        self._watcher: threading.Thread | None = None

    # -- from the page ------------------------------------------------------------------------

    def start(self, url: Any, name: Any = None) -> dict[str, Any]:
        """``POST /api/manage/hear``: hear ``url``. ``{"trial": view, "replaced": id or None}``,
        ``replaced`` naming the trial it stopped to stay within ``MAX_TRIALS``. Refused as the
        probe refuses an address that isn't http(s), and with code ``paused`` while listening
        is paused."""
        from wavescribe.admin import stream_url
        from wavescribe.app import ChangeError

        url = stream_url(url)
        if name is not None and not isinstance(name, str):
            raise ChangeError("the name is text", "bad_name", field="name")
        named = " ".join((name or "").split())[:NAME_MAX] or None
        gone: Trial | None = None
        with self._lock:
            if self._closed.is_set():
                raise ChangeError("Wavescribe is stopping.", "closing")
            if self.app.paused_since is not None:
                raise ChangeError(PAUSED_LINE, "paused")
            same = next((t for t in self._live() if t.url == url), None)
            if same is not None:  # asked twice: the one that plays it, with the page's time
                if named is not None:
                    same.name = named
                same.unheard_since = time.monotonic() if not same.tap.listeners else None
                return {"trial": self._view(same), "replaced": None}
            live = self._live()
            if len(live) >= MAX_TRIALS:
                gone = next((t for t in live if not t.tap.listeners), live[0])
                self._stop(gone, REPLACED)
            trial_id = f"{PREFIX}{secrets.token_hex(4)}"
            source = StreamSource(trial_id, url, max_reconnects=0, ffmpeg=self.ffmpeg)
            trial = Trial(
                trial_id,
                url,
                named or plain_name(url),
                source,
                TrialTap(trial_id),
                round(time.time(), 3),
                time.monotonic(),
            )
            self._trials[trial_id] = trial
            trial.thread = threading.Thread(
                target=self._run, args=(trial,), daemon=True, name=f"trial-{trial_id}"
            )
            trial.thread.start()
            if self._watcher is None or not self._watcher.is_alive():
                self._watcher = threading.Thread(
                    target=self._watch, daemon=True, name="trial-listeners"
                )
                self._watcher.start()
            view = self._view(trial)
        if gone is not None:
            event(log, "trial_off", trial=gone.id, why=REPLACED)
            self._join(gone)
        event(log, "trial_on", trial=trial_id, url=url)
        self._publish()
        return {"trial": view, "replaced": gone.id if gone is not None else None}

    def view(self, trial_id: str) -> dict[str, Any]:
        """``GET /api/manage/hear/<id>``: what it plays, or why it stopped."""
        with self._lock:
            return self._view(self._get(trial_id))

    def views(self) -> list[dict[str, Any]]:
        """Every trial running or kept to say why it stopped, oldest first."""
        with self._lock:
            return [self._view(t) for t in self._trials.values()]

    def stop(self, trial_id: str) -> None:
        """``DELETE /api/manage/hear/<id>``: it stops, if it runs, and is forgotten."""
        with self._lock:
            trial = self._get(trial_id)
            live = trial.stopped is None
            if live:
                self._stop(trial, "deleted")
            self._trials.pop(trial_id, None)
        self._join(trial)
        if live:
            event(log, "trial_off", trial=trial_id, why="deleted")
        self._publish()

    def tap(self, trial_id: str) -> TrialTap | None:
        """The audio of trial ``trial_id`` while it runs (``/audio/<id>.pcm``), else None."""
        with self._lock:
            trial = self._trials.get(trial_id)
            return trial.tap if trial is not None and trial.stopped is None else None

    # -- from the app ---------------------------------------------------------------------------

    def pause(self) -> None:
        """Listening pauses: every trial stops (``paused``); ``App.pause`` says so after."""
        self._stop_all(PAUSED)

    def close(self) -> None:
        """serve stops: every trial stops, its ffmpeg with it, and none starts after."""
        self._closed.set()
        self._stop_all(CLOSED)
        with self._lock:
            self._trials.clear()

    # -- inside --------------------------------------------------------------------------------

    def _get(self, trial_id: str) -> Trial:
        from wavescribe.app import NotFound

        trial = self._trials.get(trial_id)
        if trial is None:
            raise NotFound(f"Nothing is heard as {trial_id!r}: it stopped and was forgotten.")
        return trial

    def _live(self) -> list[Trial]:
        return [t for t in self._trials.values() if t.stopped is None]

    def _view(self, t: Trial) -> dict[str, Any]:
        return {
            "id": t.id,
            "url": t.url,
            "name": t.name,
            "from": FROM,
            "written": False,
            "audio_url": f"/audio/{t.id}.pcm",
            "state": t.state,
            "stopped": t.stopped,
            "error": t.error,
            "started": t.started,
            "listeners": t.tap.listeners,
        }

    def _run(self, trial: Trial) -> None:
        """The trial's thread: ffmpeg's audio to the page's player, until the address ends or
        fails, or the trial is stopped."""
        played, error = False, None
        try:
            for chunk in trial.source:
                if not played:
                    played = True
                    with self._lock:
                        if trial.stopped is None:
                            trial.state = PLAYING
                    self._publish()
                trial.tap.feed(chunk.samples)
        except Exception as e:  # noqa: BLE001 - no ffmpeg, or one that couldn't be started
            error = str(e)
        if trial.stopped is not None:
            return
        if error is None:
            error = trial.source.error if played else self._why(trial)
        with self._lock:
            if trial.stopped is not None:  # stopped meanwhile (the probe takes a while)
                return
            self._stop(trial, ENDED if played else FAILED, error)
        if played:
            event(log, "trial_off", trial=trial.id, why=ENDED, error=error)
        else:  # the one line a failure logs (ffmpeg's own words are at debug level)
            event(
                log,
                "trial_failed",
                level=logging.WARNING,
                trial=trial.id,
                url=trial.url,
                error=error,
            )
        self._publish()

    def _why(self, trial: Trial) -> str | None:
        """Why an address never played, in the words the probe (Check) gives for it, since
        ffmpeg and ffprobe word the same trouble differently (ffprobe's "Connection refused" is
        ffmpeg's "Connection to tcp://… failed: Connection refused"); ffmpeg's own, in the same
        wording, when the probe finds nothing wrong."""
        from wavescribe.catalog.stations import probe_stream

        probe = probe_stream(trial.url, ffprobe=self.ffprobe)
        return probe.error if not probe.ok and probe.error else trial.source.error

    def _watch(self) -> None:
        """Stop a trial nobody has listened to for ``GRACE_S``; done once none runs."""
        while not self._closed.wait(min(1.0, GRACE_S / 4)):
            unheard = []
            with self._lock:
                live = self._live()
                if not live:
                    self._watcher = None
                    return
                now = time.monotonic()
                for t in live:
                    if t.tap.listeners:
                        t.unheard_since = None
                    elif t.unheard_since is None:
                        t.unheard_since = now
                    elif now - t.unheard_since >= GRACE_S:
                        self._stop(t, UNHEARD)
                        unheard.append(t)
            for t in unheard:
                event(log, "trial_off", trial=t.id, why=UNHEARD)
                self._join(t)
            if unheard:
                self._publish()

    def _stop(self, trial: Trial, why: str, error: str | None = None) -> None:
        """Under the lock: the trial stops (``why``). Its listeners hear the end, its ffmpeg is
        killed, and the oldest stopped trials past ``KEPT_STOPPED`` are forgotten."""
        trial.state, trial.stopped, trial.error = STOPPED, why, error
        trial.tap.close()
        trial.source.close()
        stopped = [tid for tid, t in self._trials.items() if t.stopped is not None]
        for tid in stopped[: max(0, len(stopped) - KEPT_STOPPED)]:
            del self._trials[tid]

    def _stop_all(self, why: str) -> None:
        with self._lock:
            live = self._live()
            for t in live:
                self._stop(t, why)
        for t in live:
            event(log, "trial_off", trial=t.id, why=why)
            self._join(t)

    def _join(self, trial: Trial) -> None:
        """Wait for the trial's thread, which reaps ffmpeg (not from that thread itself)."""
        thread = trial.thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(JOIN_S)

    def _publish(self) -> None:
        hub = getattr(self.app, "hub", None)
        if hub is not None:
            hub.publish("status", hub.status())
