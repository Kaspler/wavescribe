# SPDX-License-Identifier: Apache-2.0
"""One receiver's session: its window, watched for as long as the receiver is on.

A session takes its dongle's IQ beside the channels the dongle writes (``RtlSdrDevice`` feeds
any object with ``_feed``, ``_disconnected`` and ``close``, as it does ``SpectrumMonitor``). The
serve app gives every dongle it opens one, watching (``start(keep_open=False)``): the dongle
runs for its stations, the hand tuner or a monitor, never for its session.
It holds:

- the place: the centre and gain, and the places before it (for Undo and "moved at …");
- the detector over the whole usable window (``ActivityDetector`` with an open range and no
  channels), made afresh wherever the window lands, and "settling" until it has learnt the
  floors there;
- the waterfall: lines cut from the detector's own frames (no FFT of its own), the strongest
  of four bins and of the frames in an eighth of a second, ten minutes of them at most, none
  while settling and none from before a move;
- for whoever keeps the marks (``radio.marks``): each thing the detector reports
  (``on_seen``), a look every ``LOOK_S`` once settled (``on_look``), and each landing
  (``on_land``), all on the dongle's thread;
- the shape of what it sees (``on_shape``, the ladder's rung 2: ``ladder.shape``) from the
  detector's last ``SHAPE_S`` of frames: of each wide signal at each look, and of a narrow one
  when a transmission ends (at most every ``SHAPE_EVERY_S`` at one place);
- a probe (radio/probe.py, rungs 3 and 4), one at a time: at a look, as a narrow
  transmission starts, or as the gap after the last probe ends, it asks ``choose_probe`` what
  to listen to, demodulates that for a few
  seconds from the IQ it takes anyway, and hands the probe to ``on_probe``. It stops when the
  window moves or the dongle's work falls behind (``probe.LOAD_MAX``).

Nothing it demodulates is played or kept: what the detector sees is drawn, and what a probe
hears only tells the ladder whether there was speech or music, and on FM the name sent.

The detector runs in the dongle's thread, after the channels. When feeding a block to
everything on the dongle has come to take most of the block's own length (``BEHIND``), the
session leaves the detector out for that block: the channels get every sample, the detector
and the waterfall fewer. How long each block took, and how many were left out, go to the log.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from scipy import fft as sp_fft

from wavescribe.dsp import NARROW_MARGIN_HZ
from wavescribe.dsp.activity import FFT, FRAME_S, Activity, ActivityDetector
from wavescribe.dsp.openwatch import OpenBand
from wavescribe.log import event
from wavescribe.radio import bandplan, ladder, probe
from wavescribe.radio.marks import Look
from wavescribe.sources import SourceHealth

if TYPE_CHECKING:
    from wavescribe.config import SdrDevice
    from wavescribe.sources.sdr import RtlSdrDevice

log = logging.getLogger(__name__)

RING_S = 600.0  # ten minutes of waterfall
LINES_PER_S = 8
LINE_BINS = 1024
LINE_DB_LO = -120.0  # a line's byte 0; each step up is LINE_DB_STEP more
LINE_DB_STEP = 0.5
NO_LEVEL = 255  # a line's byte for no value: a real level stops one step short
BEHIND = 0.8  # of a block's length spent feeding it: the detector skips the block
TIMING_LOG_S = 60.0
EVENTS_MAX = 500
PLACES_MAX = 50
REFERENCE_RATE = 2_400_000  # the detector's FFT keeps its 586 Hz bins at every rate
LOOK_S = 15.0  # a settled window looks again this often (``radio.marks``)
FIRST_LOOK_S = 1.0  # after the floors are learnt: wide signals are said half a second later
# A window in broadcast FM whose settled looks have held nothing this long likely has no
# antenna: anywhere people live, FM has stations a receiver hears even at low gain. Only with
# this much of the band in the window; never in DAB (few blocks are used in any area) nor
# DVB-T (wider than the window, it raises the floor evenly, with no hump).
HEARS_NOTHING_S = 300.0
SHAPE_S = 4.0  # the detector's frames kept for the shape of what it sees (rung 2)
SHAPE_EVERY_S = 15.0  # a narrow place's shape is measured at most this often
SHAPE_MIN_HZ = 12_500.0  # a narrow signal's shape is measured this far either side, at least
SHAPE_PLACES = 512  # places whose last shaping is remembered, the oldest let go first
SHAPE_FLOOR = 10  # percentile of a shaped slice's bins taken as its floor
FM_BANDS = ("fm", "fm-americas", "fm-japan")
FM_LEAST_HZ = 2_000_000


@dataclass(frozen=True)
class Place:
    center_hz: int
    gain_db: float
    since: float  # when the receiver came here


@dataclass(frozen=True)
class Seen:
    """Something the detector reported, with times on the wall clock."""

    kind: str  # "start", "end", "short", "noted", "gone", "absorbed"
    freq_hz: int
    width_hz: float
    snr_db: float
    t_start: float
    t_end: float | None
    track: int


class Ring:
    """Waterfall lines, oldest first, never more than ``seconds`` of them."""

    def __init__(
        self, seconds: float = RING_S, per_s: int = LINES_PER_S, bins: int = LINE_BINS
    ) -> None:
        self.size = max(1, round(seconds * per_s))
        self.lines = np.zeros((self.size, bins), dtype=np.uint8)
        self.times = np.zeros(self.size)
        self.count = 0  # lines ever added since the last clear
        self._lock = threading.Lock()

    def add(self, t: float, line: np.ndarray) -> None:
        with self._lock:
            i = self.count % self.size
            self.lines[i] = line
            self.times[i] = t
            self.count += 1

    def clear(self) -> None:
        with self._lock:
            self.count = 0

    def since(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        """The times and lines after ``t``, oldest first."""
        with self._lock:
            n = min(self.count, self.size)
            order = (np.arange(self.count - n, self.count)) % self.size
            times, lines = self.times[order], self.lines[order]
        keep = times > t
        return times[keep].copy(), lines[keep].copy()


class LineCut:
    """Frames (power by bin, centre in the middle) into waterfall lines: the strongest of each
    ``LINE_BINS``-th of the bins and of the frames in an eighth of a second, into ``ring``."""

    def __init__(self, ring: Ring) -> None:
        self.ring = ring
        self._slot: float | None = None  # the line being gathered: its start
        self._line_t = 0.0  # the last line's time: lines never go back in time
        self._gathered: np.ndarray | None = None

    def reset(self) -> None:
        """Somewhere new, or after a gap: the next frame starts a line afresh."""
        self._slot = None
        self._gathered = None

    def frame(self, power: np.ndarray, t: float) -> None:
        """One frame, ending at wall time ``t``: into the line being gathered, which goes to
        the ring once its eighth of a second is over."""
        merged = power.reshape(LINE_BINS, -1).max(axis=1)
        if self._slot is None:
            self._slot = t
        if self._gathered is None:
            self._gathered = merged
        else:
            np.maximum(self._gathered, merged, out=self._gathered)
        line = 1 / LINES_PER_S
        if t - self._slot >= line - 1e-6:
            db = 10 * np.log10(self._gathered + 1e-20)
            steps = np.clip((db - LINE_DB_LO) / LINE_DB_STEP, 0, NO_LEVEL - 1)
            # Blocks that came late and together put a later frame a moment before an earlier
            # one: never so for lines, which the page asks for by time (``since``).
            self._line_t = max(t, self._line_t + 1e-3)
            self.ring.add(self._line_t, steps.astype(np.uint8))
            self._gathered = None
            # The next line's eighth starts where this one's ended, not at the next frame
            # (that made each line an eighth and a frame long); after a gap, afresh.
            after = self._slot + line
            self._slot = after if t - after < line else t


class IqLines:
    """Waterfall lines from IQ alone, as a session cuts them from its detector's frames: a
    receiver naming FM stations (``scan.name_fm``) has no session, its dongle held by the IQ
    the names are read from, and this draws that IQ. The frames are the detector's
    (``ActivityDetector``: Hann-windowed FFTs of ``FFT`` bins at ``REFERENCE_RATE``, their power
    averaged over ``FRAME_S``, a full-scale tone at 0 dB), so the picture is the same. Each new
    centre is a new place (``place``, its ``since`` when its first IQ came) and empties the
    lines; a line's time is its last sample's, counted from there, never later than when that
    IQ came. ``feed`` runs on the naming thread; ``place`` and ``lines`` are read from others."""

    def __init__(
        self,
        rate: int,
        gain_db: float,
        *,
        ring_s: float = 60.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.rate = rate
        self.gain_db = gain_db
        self.ring = Ring(ring_s)
        self.place: Place | None = None
        self._clock = clock
        self._cut = LineCut(self.ring)
        self._n = round(FFT * rate / REFERENCE_RATE)
        self._per_frame = max(1, round(FRAME_S * rate / self._n))
        self._window = np.hanning(self._n).astype(np.float32)
        self._norm = float(self._window.sum()) ** 2
        self._pending = np.zeros(0, dtype=np.complex64)
        self._acc = np.zeros(self._n, dtype=np.float64)
        self._count = 0  # FFTs in ``_acc``
        self._samples = 0  # IQ fed at this place, the pending part included

    def feed(self, center_hz: int, iq: np.ndarray) -> None:
        now = self._clock()
        p = self.place
        if p is None or p.center_hz != center_hz:
            self.ring.clear()  # first: lines and the place they are from are read unlocked
            self.place = p = Place(center_hz, self.gain_db, now - len(iq) / self.rate)
            self._cut.reset()
            self._pending = np.zeros(0, dtype=np.complex64)
            self._acc[:] = 0.0
            self._count = self._samples = 0
        start = self._samples - len(self._pending)  # the first sample not in a frame yet
        self._samples += len(iq)
        x = np.concatenate([self._pending, iq]) if len(self._pending) else iq
        whole = len(x) // self._n
        self._pending = x[whole * self._n :].copy()
        if whole == 0:
            return
        rows = x[: whole * self._n].reshape(whole, self._n)
        power = np.abs(sp_fft.fft(rows * self._window, axis=1, workers=1)) ** 2
        k = 0
        while k < whole:
            take = min(whole - k, self._per_frame - self._count)
            self._acc += power[k : k + take].sum(axis=0)
            self._count += take
            k += take
            if self._count == self._per_frame:
                end = start + k * self._n
                t = min(p.since + end / self.rate, now)
                self._cut.frame(np.fft.fftshift(self._acc / (self._per_frame * self._norm)), t)
                self._acc[:] = 0.0
                self._count = 0

    def lines(self, since: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """Lines after ``since`` (wall time), as ``ReceiverSession.lines``."""
        return self.ring.since(since)


def detector_for(config: SdrDevice, region: str = bandplan.AUTO) -> ActivityDetector:
    """The detector over a receiver's whole usable window, with no channels: AM bands, where a
    bare carrier is the signal, have their own rule (``OpenBand(carrier=True)``), and so do
    the bands whose plan has only wide signals (broadcast FM, DAB, DVB-T: ``Band.only``),
    with ``OpenBand(lines_only=True)``: a narrow carrier there is a steady carrier or nothing,
    never a transmission."""
    half = config.sample_rate / 2 - NARROW_MARGIN_HZ
    lo, hi = config.center_hz - half, config.center_hz + half
    bands = [
        OpenBand(
            max(lo, b.start_hz),
            min(hi, b.stop_hz),
            carrier=b.mode == "am",
            lines_only=b.only == "wide",
        )
        for b in bandplan.region_bands(region)
        if (b.mode == "am" or b.only == "wide") and b.start_hz < hi and b.stop_hz > lo
    ]
    fft = round(FFT * config.sample_rate / REFERENCE_RATE)
    return ActivityDetector(
        config.sample_rate,
        config.center_hz,
        [],
        12_500,
        fft=fft,
        open_range=(lo, hi),
        open_bands=bands,
    )


def _fm_part(config: SdrDevice, region: str) -> tuple[float, float] | None:
    """The part of a window centred on ``config.center_hz`` in a broadcast FM band of the
    region, if it is at least ``FM_LEAST_HZ`` wide."""
    half = config.sample_rate / 2 - NARROW_MARGIN_HZ
    lo, hi = config.center_hz - half, config.center_hz + half
    parts = [
        (max(lo, b.start_hz), min(hi, b.stop_hz))
        for b in bandplan.region_bands(region)
        if b.id in FM_BANDS
    ]
    best = max(parts, key=lambda p: p[1] - p[0], default=None)
    return best if best is not None and best[1] - best[0] >= FM_LEAST_HZ else None


class ReceiverSession:
    """The session of one dongle (see the module's words). ``start`` attaches it; ``close``
    lets the dongle go once nothing else holds it."""

    def __init__(
        self,
        device: RtlSdrDevice,
        *,
        region: str = bandplan.AUTO,
        clock: Callable[[], float] = time.time,
        ring_s: float = RING_S,
        behind: float = BEHIND,
        timing_log_s: float = TIMING_LOG_S,
        make_detector: Callable[[SdrDevice, str], ActivityDetector] = detector_for,
        look_s: float | None = None,  # LOOK_S
    ) -> None:
        self.device = device
        self.station_id = f"session:{device.config.id}"
        self.health = SourceHealth()
        self.region = region
        self.ring = Ring(ring_s)
        self.events: deque[Seen] = deque(maxlen=EVENTS_MAX)
        self.places: deque[Place] = deque(maxlen=PLACES_MAX)
        self.dropped = 0  # blocks the detector was left out of
        self._clock = clock
        self._behind = behind
        self._timing_log_s = timing_log_s
        self._make = make_detector
        self._lock = threading.Lock()
        self._detector: ActivityDetector | None = None
        self._settle_samples = 0  # IQ the detector needs before its floors are learnt
        self._anchor = (0.0, 0)  # the wall time of a sample the detector was fed, its index
        self._cut = LineCut(self.ring)  # the detector's frames into waterfall lines
        self._spent: list[float] = []  # seconds per block since the timing was last logged
        self._blocks = 0
        self._next_log = 0.0
        self._look_s = LOOK_S if look_s is None else look_s
        self._first_look = 0  # samples into a landing before the first look there
        self._fm: tuple[float, float] | None = None  # the window's broadcast FM part, if any
        self._empty_since: float | None = None  # the first of the empty looks there since
        self._empty_s = 0.0  # how long they have gone on, the clock stopped while deaf or away
        self._empty_last: float | None = None  # the last of them, unless the clock stopped since
        self.hears_nothing: dict[str, float] | None = None  # {"since": the first}, once said
        self._next_look = 0.0
        # Whoever keeps the marks: each thing seen (receiver id, ``Seen``) and each look, on
        # the dongle's thread.
        self.on_seen: Callable[[str, Seen], None] | None = None
        self.on_look: Callable[[Look], None] | None = None
        # (receiver id, when, the window's lowest and highest Hz)
        self.on_land: Callable[[str, float, float, float], None] | None = None
        # (receiver id, centre Hz, width Hz, wide, its shape): the ladder's rung 2.
        self.on_shape: Callable[[str, float, float, bool, ladder.Shape], None] | None = None
        self._frames: deque[np.ndarray] = deque(maxlen=1)
        self._shaped_at: dict[int, float] = {}  # a narrow place (kHz) -> when last shaped
        # (receiver id, when, the window's lowest and highest Hz, a narrow place starting now
        # or None): what to listen to for a moment, or None (radio/marking.py). The window is
        # the dongle's whole band: how far inside its edges a place must sit for its mode to be
        # heard (``dsp.margin_hz``: broadcast FM farther than a narrow channel) is the chooser's.
        self.choose_probe: (
            Callable[[str, float, float, float, int | None], probe.Target | None] | None
        ) = None
        # (receiver id, its target, the probe or None where it was stopped, when)
        self.on_probe: Callable[[str, probe.Target, probe.Probe | None, float], None] | None = None
        # (receiver id, its target, when): a probe its demodulator wouldn't take, a try of it
        self.on_probe_refused: Callable[[str, probe.Target, float], None] | None = None
        # (receiver id, its target): whether it may go on, the receiver still free and the
        # target's kind still allowed; a probe stops as soon as it may not.
        self.keep_probing: Callable[[str, probe.Target], bool] | None = None
        self._probe: probe.Probe | None = None
        self._probe_after = 0.0  # no probe starts before this (the session's clock)
        self._again = False  # a probe ended: the next may start once the gap after it passes
        self._probe_why: str | None = None  # why none started when one could: said on change
        self._probe_failed = False  # said once in the log

    # The place.

    @property
    def place(self) -> Place | None:
        return self.places[-1] if self.places else None

    @property
    def settling(self) -> bool:
        """Whether the detector is still learning the floors where the window is now: no
        marks, no waterfall yet."""
        d = self._detector
        return d is None or d.samples < self._settle_samples

    def start(self, *, keep_open: bool = True) -> None:
        """Take the dongle's IQ: keeping it on (as a channel does), or only while something
        else does (``RtlSdrDevice.watch``)."""
        if keep_open:
            self.device.attach(self)  # type: ignore[arg-type]
        else:
            self.device.watch(self)

    def close(self) -> None:
        self.device.unwatch(self)
        self.device.detach(self)  # type: ignore[arg-type]

    def lines(self, since: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """Waterfall lines after ``since`` (wall time): their times, and one row of
        ``LINE_BINS`` bytes each (``LINE_DB_LO`` plus ``LINE_DB_STEP`` a step), lowest
        frequency first."""
        return self.ring.since(since)

    def status(self) -> dict[str, object]:
        d = self._detector
        p = self.place
        return {
            "receiver": self.device.config.id,
            "center_hz": p.center_hz if p else None,
            "since": p.since if p else None,
            "settling": self.settling,
            "deaf": d.deaf_reason if d is not None and d.deaf_s is not None else None,
            "wide": [{"freq_hz": f, "width_hz": w} for f, w in d.open.noted]
            if d is not None and d.open is not None
            else [],
            "lines_known": d.open.steady if d is not None and d.open is not None else 0,
            "lines_hz": d.open.steady_hz if d is not None and d.open is not None else [],
            "hears_nothing": self.hears_nothing,
            "dropped": self.dropped,
        }

    def timing(self) -> dict[str, float]:
        """Milliseconds per block spent in the session since the timing was last logged."""
        spent = np.array(self._spent) * 1e3 if self._spent else np.zeros(1)
        return {
            "blocks": float(len(self._spent)),
            "p50_ms": float(np.percentile(spent, 50)),
            "p99_ms": float(np.percentile(spent, 99)),
            "max_ms": float(spent.max()),
            "dropped": float(self.dropped),
        }

    # Called on the dongle's thread.

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        began = time.perf_counter()
        config = self.device.config
        rate = config.sample_rate
        if first or self._detector is None:  # a move starts rtl_sdr again: ``first``
            self._land(config, t_end - len(iq) / rate)
        self.health.connected = True
        self.health.last_data_at = t_end
        d = self._detector
        assert d is not None
        if self.device.load >= self._behind:
            self.dropped += 1
            self._end_probe(t_end, stopped=True)
        else:
            self._anchor = (t_end, d.samples + len(iq))  # the block's last sample, and when
            looked, starting = False, None
            for a in d.feed(iq):
                seen = self._seen(a)
                self.events.append(seen)
                if self.on_seen is not None:
                    self.on_seen(config.id, seen)
                if seen.kind in ("end", "short"):
                    self._shape_narrow(seen.freq_hz, seen.width_hz, t_end)
                elif seen.kind == "start":
                    starting = seen.freq_hz
            if d.samples >= self._first_look and t_end >= self._next_look:
                self._next_look = t_end + self._look_s
                look = self._look(d, config, t_end)
                self._heard(look, d.open.steady_hz if d.open is not None else [])
                if self.on_look is not None:
                    self.on_look(look)
                if not look.deaf:
                    looked = True
                    for f, w in look.wide:
                        self._shape(f, w, True)
            self._listen(iq, t_end, looked, starting)
        self._time(time.perf_counter() - began, t_end)

    def _listen(self, iq: np.ndarray, t_end: float, looked: bool, starting: int | None) -> None:
        """Feed the probe running, or start one at a look or as a narrow transmission starts,
        when ``choose_probe`` names something to listen to. Whatever goes wrong in a probe ends
        it, said once in the log, and none starts for ``probe.AGAIN_S``: it never costs the
        receiver its session, nor the stations on it."""
        try:
            self._listen_now(iq, t_end, looked, starting)
        except Exception:
            rid = self.device.config.id
            if not self._probe_failed:
                self._probe_failed = True
                log.exception(
                    "receiver %s: listening for a moment failed; it waits %g s before trying again",
                    rid,
                    probe.AGAIN_S,
                )
            p, self._probe = self._probe, None
            self._probe_after = t_end + probe.AGAIN_S
            if p is not None and self.on_probe is not None:
                try:
                    self.on_probe(rid, p.target, None, t_end)
                except Exception:
                    log.debug("the probe's end not told", exc_info=True)

    def _listen_now(self, iq: np.ndarray, t_end: float, looked: bool, starting: int | None) -> None:
        p = self._probe
        if p is not None:
            free = self.keep_probing is None or self.keep_probing(self.device.config.id, p.target)
            if self.device.load >= probe.LOAD_MAX or not free:
                self._end_probe(t_end, stopped=True)
            elif p.feed(iq):
                self._end_probe(t_end, stopped=False)
            return
        if (
            self.choose_probe is None
            or not (looked or starting is not None or self._again)
            or t_end < self._probe_after
        ):
            return
        d = self._detector
        if self.settling:
            return self._probe_waits("settling")
        if self.device.load >= probe.LOAD_MAX:
            return self._probe_waits("behind")
        if d is not None and d.deaf_s is not None:
            return self._probe_waits("deaf")  # as a look is: nothing it sees can be trusted
        self._again = False  # asked once as the gap ends; then at looks and transmissions
        config = self.device.config
        half = config.sample_rate / 2  # the whole window: each mode's margin is the chooser's
        target = self.choose_probe(
            config.id, t_end, config.center_hz - half, config.center_hz + half, starting
        )
        if target is None:
            return self._probe_waits("nothing_due")  # or the receiver isn't free
        self._probe_why = None
        try:
            self._probe = probe.Probe(target, config.sample_rate, target.freq_hz - config.center_hz)
        except ValueError:  # what its demodulator can't take here (a place, a sample rate)
            self._refused(target, t_end)

    def _refused(self, target: probe.Target, t_end: float) -> None:
        """A probe its demodulator wouldn't take: counted as a try of that place
        (``on_probe_refused``), and none starts for ``probe.GAP_S``, as after a probe that
        ended. Never asked again at every look."""
        self._probe = None
        self._probe_after = t_end + probe.GAP_S
        self._again = True
        rid = self.device.config.id
        if self.on_probe_refused is not None:
            self.on_probe_refused(rid, target, t_end)
        elif self.on_probe is not None:
            self.on_probe(rid, target, None, t_end)

    def _probe_waits(self, why: str) -> None:
        """No probe started when one could have: why, in the log when it changes."""
        if why != self._probe_why:
            self._probe_why = why
            event(log, "probe_waits", receiver=self.device.config.id, reason=why)

    def _end_probe(self, t_end: float, *, stopped: bool) -> None:
        p, self._probe = self._probe, None
        if p is None:
            return
        self._probe_after = t_end + probe.GAP_S
        self._again = True
        if self.on_probe is not None:
            try:
                self.on_probe(self.device.config.id, p.target, None if stopped else p, t_end)
            except Exception:  # what was learnt is lost; the session goes on
                log.exception("receiver %s: a probe's end not taken", self.device.config.id)

    def _disconnected(self, reconnects: int) -> None:
        self.health.connected = False
        self.health.reconnects = reconnects

    def _land(self, config: SdrDevice, t: float) -> None:
        """The window is somewhere new (or back after a gap): a fresh detector, and from a
        new place an empty waterfall."""
        p = self.place
        if p is None or p.center_hz != config.center_hz:  # a new window: the count starts again
            self._fm = _fm_part(config, self.region)
            self._nothing_yet()
        self._empty_last = None  # back after a gap: the clock stopped meanwhile
        gain = self.device.gain_now()[0]  # as it runs there: a step down is a new place
        if p is None or p.center_hz != config.center_hz or p.gain_db != gain:
            self.ring.clear()  # first: lines and the place they are from are read unlocked
            self.places.append(Place(config.center_hz, gain, t))
        if self.on_land is not None:
            half = config.sample_rate / 2 - NARROW_MARGIN_HZ
            self.on_land(config.id, t, config.center_hz - half, config.center_hz + half)
        self._end_probe(t, stopped=True)  # a probe hears one place, from where it started
        d = self._make(config, self.region)
        self._settle_samples = d.init_samples + 2 * d.frame_samples
        self._frames = deque(maxlen=max(1, round(SHAPE_S * config.sample_rate / d.frame_samples)))
        self._shaped_at.clear()
        d.on_frame = self._frame
        self._first_look = self._settle_samples + round(FIRST_LOOK_S * config.sample_rate)
        self._next_look = 0.0
        self._detector = d
        self._cut.reset()

    def _frame(self, power: np.ndarray, start: int, end: int) -> None:
        """One of the detector's frames (power by bin, centre in the middle): into the line
        being gathered, which goes to the waterfall once its eighth of a second is over."""
        if end < self._settle_samples:
            return
        self._cut.frame(power, self._when(end))
        if self.on_shape is not None:
            self._frames.append(power.astype(np.float32))

    def _shape_narrow(self, freq: float, width: float, t: float) -> None:
        """A narrow transmission ended: its place's shape, unless measured lately."""
        key = round(freq / 1_000)
        if self.on_shape is None or t - self._shaped_at.get(key, -np.inf) < SHAPE_EVERY_S:
            return
        self._shaped_at.pop(key, None)
        self._shaped_at[key] = t
        while len(self._shaped_at) > SHAPE_PLACES:
            del self._shaped_at[next(iter(self._shaped_at))]
        self._shape(freq, max(2 * width, SHAPE_MIN_HZ), False)

    def _shape(self, freq: float, half: float, wide: bool) -> None:
        """The shape of the signal at ``freq`` from the frames kept, ``half`` Hz either side
        (a wide signal's own width: its edges and the floor beside them), to ``on_shape``. The
        floor is the slice's own (``SHAPE_FLOOR`` of its bins, power averaged over the frames):
        the detector's floors take in a station on the air when the window landed."""
        d = self._detector
        if self.on_shape is None or d is None or len(self._frames) < 2:
            return
        config = self.device.config
        n = len(self._frames[-1])
        bin_hz = config.sample_rate / n
        lo = max(0, int(n // 2 + (freq - half - config.center_hz) / bin_hz))
        hi = min(n, int(n // 2 + (freq + half - config.center_hz) / bin_hz) + 1)
        if hi - lo < 3:
            return
        power = np.stack([f[lo:hi] for f in self._frames]) + 1e-20
        floor = np.percentile(10 * np.log10(power.mean(axis=0)), SHAPE_FLOOR)
        shape = ladder.shape(
            10 * np.log10(power),
            np.full(hi - lo, floor),
            bin_hz,
            d.frame_samples / config.sample_rate,
        )
        self.on_shape(config.id, float(freq), float(half if wide else half / 2), wide, shape)

    def _heard(self, look: Look, steady_hz: list[int]) -> None:
        """A settled look, in the window's broadcast FM part: one holding a wide signal or a
        steady carrier there clears ``hears_nothing``; one holding neither counts towards
        ``HEARS_NOTHING_S``, after which it is said; a deaf one stops the clock."""
        if self._fm is None:
            return
        if look.deaf:
            self._empty_last = None
            return
        lo, hi = self._fm
        if any(lo <= f <= hi for f, _ in look.wide) or any(lo <= f <= hi for f in steady_hz):
            self._nothing_yet()
            return
        if self._empty_since is None:
            self._empty_since = look.t
        elif self._empty_last is not None:
            self._empty_s += look.t - self._empty_last
        self._empty_last = look.t
        if self.hears_nothing is None and self._empty_s >= HEARS_NOTHING_S:
            self.hears_nothing = {"since": self._empty_since}
            event(
                log, "receiver_hears_nothing", device=self.device.config.id, since=self._empty_since
            )

    def _nothing_yet(self) -> None:
        if self.hears_nothing is not None:
            event(log, "receiver_hears_nothing", device=self.device.config.id, since=None)
        self.hears_nothing, self._empty_since, self._empty_s = None, None, 0.0
        self._empty_last = None

    def _look(self, d: ActivityDetector, config: SdrDevice, t: float) -> Look:
        half = config.sample_rate / 2 - NARROW_MARGIN_HZ
        noted = d.open.noted if d.open is not None else []
        wide = tuple((float(f), float(w)) for f, w in noted)
        return Look(
            config.id,
            config.center_hz - half,
            config.center_hz + half,
            t,
            wide,
            d.deaf_s is not None,
        )

    def _when(self, index: int) -> float:
        """The wall time of the detector's sample ``index``."""
        t, at = self._anchor
        return t - (at - index) / self.device.config.sample_rate

    def _seen(self, a: Activity) -> Seen:
        end = None if a.end is None else self._when(a.end)
        return Seen(a.kind, a.freq_hz, a.width_hz, a.snr_db, self._when(a.start), end, a.track)

    def _time(self, spent: float, now: float) -> None:
        self._spent.append(spent)
        if now < self._next_log:
            return
        if self._next_log:
            t = self.timing()
            event(
                log,
                "receiver_timing",
                device=self.device.config.id,
                blocks=int(t["blocks"]),
                p50_ms=round(t["p50_ms"], 2),
                p99_ms=round(t["p99_ms"], 2),
                max_ms=round(t["max_ms"], 2),
                dropped=self.dropped,
                load=round(self.device.load, 3),
            )
        self._spent = []
        self._next_log = now + self._timing_log_s
