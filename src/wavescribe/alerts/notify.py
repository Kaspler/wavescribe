# SPDX-License-Identifier: Apache-2.0
"""Notifications shown by a program on this machine that took them over, or by Wavescribe.

A program on this machine (a Mac app around Wavescribe) takes the notifications over by asking
for them on the live feed: ``GET /feed/v1/events?events=…,notify`` with ``X-Wavescribe: 1``
(``web/feed.py``, which lets only this machine ask). The newest such stream holds them, and the
claim ends when its stream closes. While a stream holds them, a notification goes to it as a
``notify`` event (``Notifier.event``), and the program says what became of it:
``POST /api/notify/<id>/shown`` (it showed it) or ``…/failed`` (it couldn't: Wavescribe posts it
at once). Without either within ``ACK_S``, Wavescribe posts it itself and logs
``notify_fallback``. An answer after that is late (``Late``, a 409); one for an id never sent
is ``Unknown`` (a 404). Whichever comes first settles a notification, so it is never shown
twice. Stopping posts every notification still waiting for its answer.

Without a claim nothing changes: the platform's actions post it (``alerts/actions.py``).
``notify`` says who showed each one, ``app`` or ``server``, and the alert keeps it with its
delivery.

A stream from the same program may say instead that the person turned its notifications off
(``X-Wavescribe-Notify: refused``, ``refuse``). While one such stream is open and no stream holds
the notifications, none is posted here and no sound plays: posting another way would go around
the person's choice. ``notify`` then says ``nobody``. A claim goes over a refusal.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from wavescribe.alerts.actions import NOBODY, Actions, Notice
from wavescribe.alerts.sound import on_the_wire
from wavescribe.events import to_json
from wavescribe.log import event

log = logging.getLogger(__name__)

ACK_S = 10.0  # how long the program that holds the notifications has to say it showed one
SETTLED_MAX = 512  # notifications settled, remembered so that a late answer is told so
WHY_MAX = 200  # of the reason a program gives for not showing one, in the log
APP, SERVER, NONE = "app", "server", "none"  # who shows notifications now (``who``)


class Unknown(LookupError):
    """No notification with that id was sent to a program."""


class Late(Exception):
    """The notification was settled already: answered, or posted by Wavescribe."""

    def __init__(self, by: str) -> None:
        super().__init__(f"already shown by the {by}")
        self.by = by


@dataclass
class _Waiting:
    """A notification sent to the program that holds them, until it is settled."""

    title: str
    body: str
    sound: str | None
    notice: Notice
    done: threading.Event = field(default_factory=threading.Event)
    # shown, failed (by the program), gone (its stream ended before it was sent), timeout,
    # or closing (posted by ``close``)
    outcome: str | None = None
    why: str | None = None


class Notifier:
    """The alerts' notifications (``Actions``), shown by the program that took them over when
    one did, else by ``actions``, the platform's; speech passes straight through."""

    def __init__(
        self,
        actions: Actions,
        *,
        page_url: Callable[[int], str | None] | None = None,
        ack_s: float = ACK_S,
    ) -> None:
        self.actions = actions
        self.ack_s = ack_s
        self._page_url = page_url  # an alert's page on this machine, by its id
        self._lock = threading.Lock()
        self._claim: queue.Queue[Any] | None = None
        # The streams that said the person turned notifications off (``refuse``), oldest first
        self._refusing: list[queue.Queue[Any]] = []
        self._waiting: dict[str, _Waiting] = {}
        self._settled: OrderedDict[str, str] = OrderedDict()  # id -> who showed it
        self._closed = False
        # Called when who shows them changes (a claim taken or ended): the status says it at once
        self.on_change: Callable[[], None] | None = None

    @property
    def who(self) -> str:
        """Who shows notifications now: ``app`` while a program holds them, ``none`` while one
        says they are turned off, else ``server``."""
        with self._lock:
            return self._who()

    def _who(self) -> str:
        if self._claim is not None:
            return APP
        return NONE if self._refusing else SERVER

    # -- the claim (web/feed.py) ----------------------------------------------------------------

    def claim(self, q: queue.Queue[Any]) -> None:
        """The live stream that reads ``q`` takes the notifications over, from any before it."""
        with self._lock:
            if self._claim is not None and self._claim is not q:
                log.info("notifications taken over by a newer stream")
            before = self._who()
            self._claim = q
            changed = self._who() != before
        event(log, "notify_claimed")
        if changed:
            self._changed()

    def refuse(self, q: queue.Queue[Any]) -> None:
        """The live stream that reads ``q`` says the person turned the program's notifications
        off: until it ends, none is posted here, unless a stream holds them."""
        with self._lock:
            before = self._who()
            if q not in self._refusing:
                self._refusing.append(q)
            changed = self._who() != before
        event(log, "notify_turned_off")
        if changed:
            self._changed()

    def release(self, q: queue.Queue[Any]) -> None:
        """The stream that read ``q`` ended. If it held the notifications, they are posted here
        again from now on; whatever was queued for it and never sent is posted at once."""
        gone = []
        with self._lock:
            before = self._who()
            released = self._claim is q
            if released:
                self._claim = None
            if q in self._refusing:
                self._refusing.remove(q)
            changed = self._who() != before
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if item and item[0] == "notify":
                    gone.append(json.loads(item[1])["id"])
            for nid in gone:
                w = self._waiting.get(nid)
                if w is not None and w.outcome is None:
                    w.outcome = "gone"
                    w.done.set()
        if released:
            event(log, "notify_released", unsent=len(gone))
        if changed:
            self._changed()

    def answer(self, nid: str, shown: bool, why: str | None = None) -> str:
        """The program's answer about notification ``nid``: shown, or not (``why``). Returns
        who shows it: ``app``, or ``server``, which posts it at once. ``Unknown``: no such id;
        ``Late``: it was settled already."""
        with self._lock:
            w = self._waiting.get(nid)
            if w is None and nid not in self._settled:
                raise Unknown(nid)
            if w is None or w.outcome is not None:
                done = w is not None and w.outcome == "shown"
                raise Late(self._settled.get(nid) or (APP if done else SERVER))
            w.outcome, w.why = ("shown", None) if shown else ("failed", (why or "")[:WHY_MAX])
            w.done.set()
        return APP if shown else SERVER

    # -- Actions ----------------------------------------------------------------------------------

    def notify(
        self, title: str, body: str, *, sound: str | None = None, notice: Notice | None = None
    ) -> str:
        """Shows a notification, through the program that holds them or else here; returns who
        showed it, or ``nobody`` while the person has them turned off (nothing posted, no
        sound). While a program holds them, this waits for its answer, ``ack_s`` at most.
        Raises as the platform's actions do when Wavescribe's own posting fails."""
        notice = notice or Notice()
        nid, w = str(uuid.uuid4()), _Waiting(title, body, sound, notice)
        with self._lock:
            turned_off = self._claim is None and bool(self._refusing)
        if turned_off:
            event(
                log,
                "notify_not_posted",
                kind=notice.kind,
                alert=notice.alert_id,
                why="turned off for Wavescribe",
            )
            return NOBODY
        with self._lock:
            sent = False
            if self._claim is not None and not self._closed:
                text = to_json(self.event(nid, title, body, sound, notice))
                try:  # a feed stream's queue holds (event, text, mark)
                    self._claim.put_nowait(("notify", text, None))
                    sent = True
                except queue.Full:
                    pass
            if sent:
                self._waiting[nid] = w
        if not sent:
            self.actions.notify(title, body, sound=sound, notice=notice)
            return SERVER
        w.done.wait(self.ack_s)
        with self._lock:
            self._waiting.pop(nid, None)
            if w.outcome is None:  # settled here, so an answer from now on is late
                w.outcome = "timeout"
            outcome = w.outcome
            self._settle(nid, APP if outcome == "shown" else SERVER)
        fields = {"id": nid, "kind": notice.kind, "alert": notice.alert_id}
        if outcome == "shown":
            event(log, "notify", by=APP, **fields)
            return APP
        if outcome == "timeout":
            event(log, "notify_fallback", level=logging.WARNING, waited_s=self.ack_s, **fields)
        elif outcome == "failed":
            event(log, "notify_not_shown", level=logging.WARNING, why=w.why, **fields)
        elif outcome == "gone":
            event(log, "notify_unsent", level=logging.WARNING, **fields)
        if outcome != "closing":  # ``close`` posted it
            self.actions.notify(title, body, sound=sound, notice=notice)
        event(log, "notify", by=SERVER, **fields)
        return SERVER

    def speak(self, voice: str, text: str) -> None:
        self.actions.speak(voice, text)

    def speak_until(self, voice: str, text: str, stopped: Callable[[], bool]) -> bool:
        return self.actions.speak_until(voice, text, stopped)

    def voices(self) -> set[str] | None:
        return self.actions.voices()

    # -- the event ------------------------------------------------------------------------------

    def event(
        self, nid: str, title: str, body: str, sound: str | None, notice: Notice
    ) -> dict[str, Any]:
        """A notification as the program that holds them gets it (docs/FEED.md)."""
        page = None
        if notice.alert_id is not None and self._page_url is not None:
            page = self._page_url(notice.alert_id)
        return {
            "type": "notify",
            "id": nid,
            "kind": notice.kind,
            "alert_id": notice.alert_id,
            "severity": notice.severity,
            "rule": notice.rule,
            "title": title,
            "body": body,
            "sound": on_the_wire(sound),
            "page_url": page,
        }

    def close(self) -> None:
        """Stopping: every notification still waiting for an answer is posted now, here, and
        those that come from now on too."""
        with self._lock:
            self._closed = True
            self._claim = None
            left = [(nid, w) for nid, w in self._waiting.items() if w.outcome is None]
            for nid, w in left:
                w.outcome = "closing"
                self._settle(nid, SERVER)
        for nid, w in left:
            event(
                log,
                "notify_fallback",
                level=logging.WARNING,
                id=nid,
                kind=w.notice.kind,
                alert=w.notice.alert_id,
                stopping=True,
            )
            try:
                self.actions.notify(w.title, w.body, sound=w.sound, notice=w.notice)
            except Exception:
                log.exception("notification %s: posting it at stop failed", nid)
            w.done.set()

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                log.exception("could not say who shows the notifications now")

    def _settle(self, nid: str, by: str) -> None:
        """Remember who showed ``nid`` (caller holds the lock)."""
        self._settled[nid] = by
        while len(self._settled) > SETTLED_MAX:
            self._settled.popitem(last=False)
