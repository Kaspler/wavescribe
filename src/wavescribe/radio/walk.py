# SPDX-License-Identifier: Apache-2.0
"""A walk: after a look around's quick pass (``rtl_power``), its receivers carry their own
sessions (radio/receiver.py) window by window over what it swept, so the page sees a real,
moving waterfall and the session does at each place what it does on any free receiver: its
detector settles and looks (each look, seen or not, goes to the marks: what a place held before
and doesn't now is told by real looks), wide signals are shaped, and a find may be probed.

Which windows (``plan``): every window of a stretch of up to ``ALL_UP_TO`` windows; in a longer
one, only the windows the quick pass found something in. How long at each (``Walker``): until
the detector has settled and looked once, then ``DWELL_S``; longer while a find there is being
listened to for speech or music (its ladder's sound rung waits on a probe), up to
``DWELL_MAX_S``. Looking asks nothing and confirms nothing; the probe keeps its own rules
(radio/ladder.py ``may_probe``). What only real dongles can tell (how soon a moved session
settles, how long finds outside FM need) is set here from the code's constants, unmeasured.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import threading
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wavescribe.clock import REAL, Clock, pause
from wavescribe.dsp import NARROW_MARGIN_HZ
from wavescribe.log import event
from wavescribe.radio.bandplan import AUTO, HF_SWITCH_HZ, logged_centre
from wavescribe.radio.receiver import FIRST_LOOK_S

if TYPE_CHECKING:
    from wavescribe.config import SdrDevice
    from wavescribe.sources.sdr import RtlSdrDevice, SpectrumMonitor

log = logging.getLogger(__name__)

ALL_UP_TO = 16  # a stretch of up to this many windows is walked whole
DWELL_S = 2.0  # at each window once the detector has looked there
DWELL_MAX_S = 20.0  # at most, while a find there is listened to for speech or music
SETTLE_S = 0.5 + FIRST_LOOK_S  # the detector's floors, then its first look (unmeasured)
FIND_S = 8.0  # a window with a find, typically, for the expected time (unmeasured)
TICK_S = 0.25
WAITS_ON_PROBE = ("probing", "next")  # the sound rung's waits that a dwell waits out
NEAR_HZ = 12_500  # a find this close to a place checked again is it, at least


def span_hz(sample_rate: int) -> int:
    """The part of a window the detector reads, clear of the dongle's filter edges."""
    return int(sample_rate - 2 * NARROW_MARGIN_HZ)


def windows(lo_hz: int, hi_hz: int, span: int) -> list[int]:
    """The centres of the fewest windows of ``span`` that cover ``lo_hz``..``hi_hz``, evenly,
    none of them across an upconverter's switch (``HF_SWITCH_HZ``): a stretch across it is
    covered on each side, by windows wholly on that side."""
    s, half = HF_SWITCH_HZ, span // 2
    if lo_hz < s < hi_hz:
        below = [min(c, s - half - 1) for c in windows(lo_hz, s, span)]
        return below + [max(c, s + half) for c in windows(s, hi_hz, span)]
    n = max(1, math.ceil((hi_hz - lo_hz) / span))
    step = (hi_hz - lo_hz) / n
    return [round(lo_hz + step * (k + 0.5)) for k in range(n)]


@dataclass(frozen=True)
class Window:
    center_hz: int
    run: int  # the look's part it is in
    finds: int  # what the quick pass found in it


def plan(stretches: Sequence[tuple[int, int, int, Sequence[int]]], span: int) -> list[Window]:
    """The windows to walk, lowest first: of each stretch (its part, low and high edges, the
    frequencies its quick pass found), every window if it has ``ALL_UP_TO`` or fewer, else only
    those holding a find."""
    out: list[Window] = []
    for k, lo, hi, found in stretches:
        cs = windows(lo, hi, span)
        counted = [sum(c - span / 2 <= f <= c + span / 2 for f in found) for c in cs]
        out += [
            Window(c, k, n) for c, n in zip(cs, counted, strict=True) if len(cs) <= ALL_UP_TO or n
        ]
    return sorted(out, key=lambda w: w.center_hz)


PLACE_GUARD_HZ = 50_000  # a place sits this far inside the window's low edge, at least


def at_places(freqs: Sequence[int], span: int) -> list[Window]:
    """The fewest windows, lowest first, that hold each of ``freqs`` (``run`` -1): one with
    the lowest place not yet held just inside its low edge, and on."""
    out: list[Window] = []
    half, s = span / 2, HF_SWITCH_HZ
    for f in sorted(freqs):
        same = out and (f < s) == (out[-1].center_hz < s)  # never across the switch
        if same and f <= out[-1].center_hz + half - PLACE_GUARD_HZ:
            last = out[-1]
            out[-1] = Window(last.center_hz, last.run, last.finds + 1)
            continue
        c = f + half - PLACE_GUARD_HZ
        c = min(c, s - half - 1) if f < s else max(c, s + half)  # wholly on f's side
        out.append(Window(round(c), -1, 1))
    return out


def expected_s(ws: Sequence[Window], receivers: int) -> float:
    """About how long walking ``ws`` takes with ``receivers`` (unmeasured: from the constants)."""
    each = sum(FIND_S if w.finds else SETTLE_S + DWELL_S for w in ws)
    return round(each / max(1, receivers), 1)


@dataclass
class Walker:
    """One receiver walking: its dongle, the monitor that keeps its session drawing, and where
    it is now."""

    device: SdrDevice
    dev: RtlSdrDevice
    monitor: SpectrumMonitor
    tunes: tuple[tuple[int, int], ...]
    at: Window | None = None
    since: float | None = None  # wall time it got there
    done: int = 0
    finds: list[dict[str, Any]] = field(default_factory=list)

    def view(self) -> dict[str, Any] | None:
        if self.at is None:
            return None
        span = span_hz(self.dev.config.sample_rate)
        return {
            "receiver": self.device.id,
            "center_mhz": self.at.center_hz / 1e6,
            "span_mhz": round(span / 1e6, 3),
            "since": self.since,
            "finds": list(self.finds),
        }


class Walk:
    """Walking ``ws`` with ``walkers``, one thread each, a window taken by the first walker
    free whose tuner reaches it. ``finds(walker)`` reads what is found in a walker's window now,
    each as ``{"mhz", "rung", "waits"}``; ``stop`` ends it between ticks."""

    def __init__(
        self,
        ws: Sequence[Window],
        walkers: Sequence[Walker],
        finds: Callable[[Walker], list[dict[str, Any]]],
        stop: threading.Event,
        places: Sequence[tuple[int, int]] | None = None,
        region: str = AUTO,
        clock: Clock = REAL,
    ) -> None:
        self._clock = clock  # the app's: what the dwell and the times shown go by
        # Places to check again (``RadioService.check_places``): (frequency, width) -> what the
        # visit of its window answered, None until then.
        self.places: dict[tuple[int, int], dict[str, Any] | None] = dict.fromkeys(places or ())
        self.total = len(ws)
        self.expected_s = expected_s(ws, len(walkers))
        self.started = self._clock()
        self.walkers = list(walkers)
        self._todo = deque(ws)
        self._finds = finds
        self._stop = stop
        self._lock = threading.Lock()
        self.skipped = 0  # windows no walker's tuner reaches
        self.region = region  # what kind of radio a window's centre is in, for the log

    def run(self) -> None:
        threads = [
            threading.Thread(target=self._walk, args=(w,), daemon=True, name=f"walk-{w.device.id}")
            for w in self.walkers
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with self._lock:
            self.skipped += len(self._todo)
            self._todo.clear()

    def view(self) -> dict[str, Any]:
        with self._lock:
            done = sum(w.done for w in self.walkers)
            at = [v for w in self.walkers if (v := w.view()) is not None]
            left = len(self._todo)
        spent = self._clock() - self.started
        left_s = round(max(0.0, self.expected_s - spent), 1) if left or at else 0.0
        out = {
            "windows_done": done,
            "windows_total": self.total,
            "expected_s": self.expected_s,
            "left_s": left_s,
            "at": at,
        }
        if self.places:  # each place: seen there on this visit or not, and how far its ladder is
            with self._lock:
                out["places"] = [
                    a or {"mhz": f / 1e6, "seen": None, "rung": None, "waits": None}
                    for (f, _), a in self.places.items()
                ]
        return out

    def _next(self, w: Walker) -> Window | None:
        with self._lock:
            for i, win in enumerate(self._todo):
                if any(lo <= win.center_hz <= hi for lo, hi in w.tunes):
                    del self._todo[i]
                    return win
        return None

    def _walk(self, w: Walker) -> None:
        while not self._stop.is_set():
            win = self._next(w)
            if win is None:
                break
            try:
                self._visit(w, win)
            except Exception:  # its dongle failed: the rest is left to the others
                log.exception("walking receiver %s", w.device.id)
                break
        with self._lock:
            w.at, w.finds = None, []

    def _visit(self, w: Walker, win: Window) -> None:
        if w.dev.config.center_hz != win.center_hz:
            w.dev.move(dataclasses.replace(w.dev.config, center_hz=win.center_hz))
        landed_wall = self._clock()
        with self._lock:
            w.at, w.since, w.finds = win, landed_wall, []
        landed = self._clock.monotonic()
        # Settled there, then its first look: what was there and wasn't is told by it.
        while not self._stop.is_set() and not self._settled(w, win):
            if self._clock.monotonic() - landed > DWELL_MAX_S:
                break
            pause(self._clock, TICK_S, self._stop)
        looked = self._clock.monotonic()
        while not pause(self._clock, TICK_S, self._stop):
            now = self._clock.monotonic()
            if now - landed >= DWELL_MAX_S:
                break
            finds = self._finds(w)
            with self._lock:
                w.finds = finds
            if now - looked >= FIRST_LOOK_S + DWELL_S and not any(
                f.get("waits") in WAITS_ON_PROBE for f in finds
            ):
                break
        self._answer(w, win, landed_wall)
        with self._lock:
            w.done += 1
        event(
            log,
            "walk_window",
            receiver=w.device.id,
            **logged_centre(win.center_hz, self.region),
            seconds=round(self._clock.monotonic() - landed, 1),
            finds=len(w.finds),
        )

    def _answer(self, w: Walker, win: Window, since: float) -> None:
        """Each place in the window: seen there since the walker got there (a find within its
        width, or a narrow channel's reach), with its ladder's rung and what it waits on."""
        if not self.places:
            return
        half = span_hz(w.dev.config.sample_rate) / 2
        with self._lock:
            finds = list(w.finds)
            for f, width in self.places:
                if not win.center_hz - half <= f <= win.center_hz + half:
                    continue
                near = max(width / 2, NEAR_HZ)
                there = [
                    x
                    for x in finds
                    if abs(x["mhz"] * 1e6 - f) <= near and (x.get("last_seen") or 0) >= since
                ]
                best = max(there, key=lambda x: x.get("rung") or 0, default=None)
                self.places[(f, width)] = {
                    "mhz": f / 1e6,
                    "seen": best is not None,
                    "rung": best["rung"] if best else None,
                    "waits": best["waits"] if best else None,
                }

    @staticmethod
    def _settled(w: Walker, win: Window) -> bool:
        s = w.dev.session
        place = s.place if s is not None else None
        return place is not None and place.center_hz == win.center_hz and not s.settling
