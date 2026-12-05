# SPDX-License-Identifier: Apache-2.0
"""A close look at part of a running receiver's window, for the page's close-up: fine bins
over a span (``dsp/zoom.py``), cut from the IQ the receiver delivers anyway.

``CloseUps.ask`` answers ``GET /api/v1/receivers/<id>/closeup``: the span's lines after
``since``, in the waterfall's shape (``radio/views.py``: rows of bytes, ``floor_db`` plus
``step_db`` a step, 255 no value). A span starts being worked out at its first ask and stops
by itself ``ASKED_S`` after its last: the receiver's next block finds it unasked and lets it
go. It taps the receiver (``RtlSdrDevice.watch``), which neither starts the dongle nor keeps it
on: nothing is tuned, started, kept or sent for it, and a receiver nothing runs on is refused
(``closed``). A span outside the window is refused (``outside_window``); one partly outside, or
too close to the window's edge, where the dongle's own filter rolls off, is cut to what the
window holds, and the answer says what it gives (``lo_hz``, ``hi_hz``, ``bins``, ``bin_hz``).

Bounded: at most ``MAX_SPANS`` spans a receiver (two pages zoomed at once; a third takes the
place of the one asked least recently), each keeping ``KEEP_S`` of lines. What it costs is
logged every ``TIMING_LOG_S`` (``closeup_timing``: ms of CPU per second of IQ), and counts in
the receiver's own load, as everything fed from it does."""

from __future__ import annotations

import base64
import logging
import math
import threading
import time
from collections import deque
from typing import TYPE_CHECKING

import numpy as np

from wavescribe.clock import clock_of
from wavescribe.dsp import NARROW_MARGIN_HZ
from wavescribe.dsp.zoom import LINE_S, MAX_BINS, ZoomSpectrum
from wavescribe.log import event
from wavescribe.radio.bandplan import mhz_text
from wavescribe.radio.receiver import LINE_DB_LO, LINE_DB_STEP, NO_LEVEL
from wavescribe.radio.words import receiver_name
from wavescribe.refusal import Refusal

if TYPE_CHECKING:
    from wavescribe.clock import Clock
    from wavescribe.sources.sdr import RtlSdrDevice

log = logging.getLogger(__name__)

ASKED_S = 3.0  # a span is worked out this long after it was last asked for
MAX_SPANS = 2  # a receiver's spans worked out at once
KEEP_S = 30.0  # the most of a span's lines kept, and given in one answer
MIN_SPAN_HZ = 10_000  # a narrower span asked for is widened to this, round its middle
TIMING_LOG_S = 60.0


class Tap:
    """One span of one receiver, fed its IQ while asked for (``asked``)."""

    def __init__(
        self, device: RtlSdrDevice, lo_hz: float, hi_hz: float, bins: int, clock: Clock
    ) -> None:
        cfg = device.config
        self.device, self.clock = device, clock
        self.center_hz, self.rate = cfg.center_hz, cfg.sample_rate
        self.zoom = ZoomSpectrum(cfg.sample_rate, cfg.center_hz, lo_hz, hi_hz, bins)
        self.asked_bins = bins
        self.asked_until = 0.0
        self.gone = False
        self.failed = False  # its spectrum couldn't be worked out: said once, never fed again
        self._lines: deque[tuple[float, bytes]] = deque(maxlen=math.ceil(KEEP_S / LINE_S))
        self._lock = threading.Lock()
        self._spent = self._fed_s = 0.0  # CPU, and IQ in seconds, since the last log
        self._next_log = clock.monotonic() + TIMING_LOG_S

    def same(self, lo_hz: float, hi_hz: float, bins: int) -> bool:
        cfg = self.device.config
        return (
            not self.gone
            and (cfg.center_hz, cfg.sample_rate) == (self.center_hz, self.rate)
            and (self.zoom.lo_hz, self.zoom.hi_hz, self.asked_bins) == (lo_hz, hi_hz, bins)
        )

    def ask(self) -> None:
        self.asked_until = self.clock.monotonic() + ASKED_S

    def rows(self, after: float) -> list[list[object]]:
        with self._lock:
            lines = list(self._lines)
        return [[t, base64.b64encode(b).decode("ascii")] for t, b in lines if t > after]

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        cfg = self.device.config
        now = self.clock.monotonic()
        if self.gone or now >= self.asked_until or cfg.center_hz != self.center_hz:
            self.stop()  # unasked, or the receiver moved: its window is elsewhere
            return
        began = time.thread_time()  # CPU, this thread's: not time waited
        try:
            lines = self.zoom.feed(iq)
        except Exception:  # said once here; asked again, it stays as it is (``CloseUps._tap``)
            log.exception("receiver %s: a close-up failed", receiver_name(cfg.id))
            self.failed = True
            self.device.unwatch(self)
            return
        for db in lines:
            steps = np.clip((db - LINE_DB_LO) / LINE_DB_STEP, 0, NO_LEVEL - 1).astype(np.uint8)
            with self._lock:
                self._lines.append((round(t_end, 3), steps.tobytes()))
        self._spent += time.thread_time() - began
        self._fed_s += len(iq) / self.rate
        if now >= self._next_log:
            self._log_timing(now)

    def _disconnected(self, reconnects: int) -> None:
        pass  # the receiver's next samples go on into the same lines

    def _log_timing(self, now: float) -> None:
        event(
            log,
            "closeup_timing",
            device=self.device.config.id,
            span_hz=round(self.zoom.hi_hz - self.zoom.lo_hz),
            bins=self.zoom.bins,
            taps=self.zoom.taps,
            ms_per_s=round(1000 * self._spent / max(self._fed_s, 1e-9), 2),
        )
        self._spent = self._fed_s = 0.0
        self._next_log = now + TIMING_LOG_S

    def stop(self) -> None:
        self.gone = True
        self.device.unwatch(self)


class CloseUpRefusal(Refusal):
    """A close-up that can't be given; ``code`` says why (``closed``, ``outside_window``)."""


def fit(lo_hz: float, hi_hz: float, center_hz: float, rate: int) -> tuple[float, float] | None:
    """The span ``lo_hz`` to ``hi_hz`` as the window centred on ``center_hz``, ``rate`` wide,
    holds it: clear of the window's edges (``NARROW_MARGIN_HZ``), at least ``MIN_SPAN_HZ`` wide.
    None when none of it is inside."""
    edge_lo = center_hz - rate / 2 + NARROW_MARGIN_HZ
    edge_hi = center_hz + rate / 2 - NARROW_MARGIN_HZ
    lo, hi = max(lo_hz, edge_lo), min(hi_hz, edge_hi)
    if hi <= lo:
        return None
    if hi - lo < MIN_SPAN_HZ:
        middle = min(max((lo + hi) / 2, edge_lo + MIN_SPAN_HZ / 2), edge_hi - MIN_SPAN_HZ / 2)
        lo, hi = middle - MIN_SPAN_HZ / 2, middle + MIN_SPAN_HZ / 2
    return lo, hi


class CloseUps:
    """The close-ups of every receiver: at most ``MAX_SPANS`` taps each, the one asked most
    recently last."""

    def __init__(self, app: object) -> None:
        self._clock = clock_of(app)
        self._taps: dict[str, list[Tap]] = {}
        self._lock = threading.Lock()

    def ask(
        self,
        device_id: str,
        device: RtlSdrDevice | None,
        lo_hz: float,
        hi_hz: float,
        bins: int = MAX_BINS,
        since: float | None = None,
    ) -> dict[str, object]:
        """The close-up of ``lo_hz`` to ``hi_hz`` on receiver ``device_id`` (``device``: its
        dongle, None when it has none open), its lines after ``since``; worked out from now on
        while asked."""
        name = receiver_name(device_id)
        if device is None or not device.in_use:
            raise CloseUpRefusal(
                f"Nothing runs on receiver {name} now: start a station on it, or tune it by "
                "hand, to look closer at what it takes in.",
                "closed",
                receiver=device_id,
            )
        cfg = device.config
        span = fit(lo_hz, hi_hz, cfg.center_hz, cfg.sample_rate)
        if span is None:
            lo, hi = cfg.center_hz - cfg.sample_rate / 2, cfg.center_hz + cfg.sample_rate / 2
            raise CloseUpRefusal(
                f"Receiver {name} doesn't take that in: it takes in {mhz_text(lo / 1e6)} to "
                f"{mhz_text(hi / 1e6)} MHz now.",
                "outside_window",
                receiver=device_id,
            )
        tap = self._tap(device, *span, bins)
        after = max(since if since is not None else 0.0, self._clock() - KEEP_S)
        z = tap.zoom
        return {
            "receiver": cfg.id,
            "center_hz": cfg.center_hz,
            "sample_rate": cfg.sample_rate,
            "lo_hz": round(z.lo_hz),
            "hi_hz": round(z.hi_hz),
            "bins": z.bins,
            "bin_hz": round(z.bin_hz, 2),
            "floor_db": LINE_DB_LO,
            "step_db": LINE_DB_STEP,
            "rows": tap.rows(after),
        }

    def _tap(self, device: RtlSdrDevice, lo: float, hi: float, bins: int) -> Tap:
        rid = device.config.id
        with self._lock:
            taps = [t for t in self._taps.get(rid, []) if not t.gone]
            tap = next((t for t in taps if t.device is device and t.same(lo, hi, bins)), None)
            if tap is not None:
                taps.remove(tap)
            else:
                tap = Tap(device, lo, hi, bins, self._clock)
            tap.ask()
            taps.append(tap)
            dropped, taps = taps[:-MAX_SPANS], taps[-MAX_SPANS:]
            self._taps[rid] = taps
        for old in dropped:
            old.stop()
        if not tap.failed:
            device.watch(tap)
        return tap

    def spans(self, device_id: str) -> list[tuple[float, float]]:
        """The spans of receiver ``device_id`` worked out now, the one asked least recently
        first."""
        with self._lock:
            taps = list(self._taps.get(device_id, []))
        return [(t.zoom.lo_hz, t.zoom.hi_hz) for t in taps if not t.gone]

    def close_all(self) -> None:
        with self._lock:
            taps = [t for ts in self._taps.values() for t in ts]
            self._taps.clear()
        for t in taps:
            t.stop()
