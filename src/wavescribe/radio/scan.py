# SPDX-License-Identifier: Apache-2.0
"""Find what is on the air: sweep a range with ``rtl_power``, pick the signals out of the noise,
say what each one is from the band plan, and name FM stations from their own RDS.

    rtl_power -f START:STOP:BIN   (a GPL tool: run as a separate process, read as CSV)
      ─► one power spectrum for the whole range, each hop's bins placed as rtl_power lays
         them out (the dongle's DC at each hop's centre bridged)
      ─► peaks a margin above the local noise floor, merged per channel, snapped to the raster
      ─► band plan: what it is, how to demodulate it, its privacy class; digital ones skipped
      ─► FM: a few seconds of IQ per ~2 MHz cluster (rtl_sdr), every station in it demodulated
         at once and its RDS decoded: name, programme identification, type, radiotext

A dongle is open to one process at a time, so a scan needs it idle: no station or monitor on it.
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
import shutil
import subprocess
import threading
import time
import weakref
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import numpy as np

from wavescribe.invocation import typed
from wavescribe.log import event
from wavescribe.programs import Program
from wavescribe.radio import holders
from wavescribe.radio.bandplan import (
    AUTO,
    LOWEST_HZ,
    MW_NOTE,
    R82XX,
    UNOFFERED_BANDS,
    V4,
    Band,
    Tuner,
    channel_of,
    channel_width,
    logged_centre,
    logged_range,
    logged_where,
    lookup,
    mhz_text,
    privacy_of,
    region_band,
    region_bands,
    region_text,
    strictest_over,
)
from wavescribe.radio.ladder import WIDE_HZ
from wavescribe.radio.offers import hear_note
from wavescribe.ready import tool_missing
from wavescribe.sources.sdr import (
    claimed,
    device_arg,
    is_set_aside,
    missing,
    note_tuner,
    ppm_args,
    reach,
    rtl_tool,
    tuner_found,
)

if TYPE_CHECKING:
    from wavescribe.radio.scope import Run

log = logging.getLogger(__name__)

SWEEP_LIMITS_HZ = R82XX.span
SPECTRUM_POINTS = 2_000  # what a scan keeps of its spectrum for the page
REFERENCE_HZ = 28_800_000  # the V4/V3 crystal: its harmonics show up as narrow spurs
CLOCK_HZ = 2_400_000  # the sample rate RTL-SDR receivers run at by default (see _clock_lines)
CROP = 0.2  # of each hop's edges, where the dongle's filter rolls off: rtl_power -c
MAX_RATE_HZ = 2_800_000  # the highest sample rate rtl_power gives a hop
# rtl_power prints every hop at once when a sweep ends, so a stall shows as silence. A hop
# (retune, settle, read) takes about 40 ms: the whole tuner range, 778 hops, in about 30 s.
HOP_S = 0.05  # a hop, with room to spare
HOP_TYPICAL_S = 0.04  # a hop, typically (for estimates)
OPEN_TYPICAL_S = 0.5  # rtl_power or rtl_sdr opening the dongle and setting up its tuner, typically
# Naming the FM stations of one cluster (``name_fm``) reads at least 4 s of IQ, until each name
# has been read twice, and 12 s whenever a station in it sends no RDS or is too weak to read. On
# the air a cluster nearly always holds one of those: eight clusters of a real look took 12.5 s
# each (2026-11-29). So the 12 s: a look that ends early is better than a countdown run out.
RDS_CLUSTER_S = 12.0
NAMING_RATE = 2_400_000  # the sample rate naming reads its IQ at
START_S = 10.0  # opening the dongle and setting up the tuner, with room to spare
READ_S = 5.0  # naming: once IQ comes, a wait longer than this for more ends the cluster
# A cluster no IQ came for: its stations stay unnamed, said in a sweep's warnings' words.
NO_IQ_WORDS = (
    "no sound came from the receiver while naming the FM stations at {mhz} MHz, so they stay "
    "unnamed; scanning again may name them"
)
STALL_SWEEPS = 3  # silent for this many sweeps' worth of time: rtl_power has stalled
POLL_S = 0.1  # how often a running sweep looks at its cancel flag
DC_HZ = 3_000  # the dongle's DC offset spreads this far either side of a hop's centre
# At this resolution or finer a narrow carrier fits in the bridged centre, so a second run with
# the hops a quarter of a hop away fills each centre in. rtl_power's shortest interval is 1 s.
FINE_BIN_HZ = 5_000
FILL_INTEGRATE_S = 1.0
# Spurs are learnt at bins of at most 6 kHz: 512-bin FFTs over a whole-range hop (5.47 kHz
# bins), where the 86.8 kHz bins a whole-range sweep gets by default buried a narrow line under
# 12 dB more noise. rtl_power reads the same 16 384 bytes per hop either way, so this costs no
# time, and that is still 16 FFTs averaged per bin in one pass: finer, with fewer, noise makes
# lines (at 2048 bins, 4 FFTs, thousands of them over the whole range).
SPUR_BIN_HZ = 6_000
# librtlsdr's tuner drivers when the tuner can't tune: "[R82XX] PLL not locked!" (no frequency),
# "[R82XX] No valid PLL values for 1770570000 Hz!" (its LO: the hop's centre plus an IF of
# 1-4.57 MHz), "[E4K] PLL not locked for 1150000000 Hz!" (zero IF: the hop's centre itself).
PLL_TROUBLE = re.compile(r"PLL not locked|no valid PLL", re.IGNORECASE)
PLL_HZ = re.compile(r"for (\d+) ?Hz")
IF_MAX_HZ = 4_600_000


class ScanError(RuntimeError):
    """The scan couldn't run: no rtl_power, a busy dongle, a bad range. Messages name no
    dongle: the caller knows which receiver it gave, and a serial has no place in them."""


class NotReached(ScanError):
    """A range or band the receiver's tuner doesn't reach at all (``fit_range``)."""


def _terms_guard() -> None:
    """The last guard before a receiver opens: never before the terms of use were
    accepted (an older version accepted covers what carries on; terms.py)."""
    from wavescribe import terms

    refusal = terms.terms_needed("receiver", carrying_on=True)
    if refusal is not None:
        raise ScanError(str(refusal))


class Busy(ScanError):
    """Another process has the dongle open."""

    def __init__(self) -> None:
        super().__init__(BUSY)


BUSY = "the receiver is busy: another program has it open"


class Unplugged(ScanError):
    """The receiver isn't on USB: the rtl tool found none with its serial, or macOS's USB
    registry says no device has it once the tool gave nothing (pulled out as it swept)."""

    def __init__(self) -> None:
        super().__init__(UNPLUGGED)


UNPLUGGED = "the receiver isn't plugged in: plug it in, then try again"


def _gone(serial: str, said: str) -> bool:
    """Whether a sweep that gave nothing (or stopped giving) did so because the dongle isn't on
    USB: the tool says none has its serial, or the registry, read without opening anything,
    plainly says no device has it (radio/holders.py; where it can't tell: not said)."""
    from wavescribe.radio import holders
    from wavescribe.sources import sdr

    if missing(said):
        return True
    return holders.plainly(serial, holders.on_usb()) == sdr.UNPLUGGED


# Every rtl tool a scan has started (``rtl_power``, and ``rtl_sdr`` to read RDS): what
# ``stop_all`` stops when serve ends and one hasn't stopped by itself.
_tools: weakref.WeakSet[subprocess.Popen[Any]] = weakref.WeakSet()
_tools_lock = threading.Lock()


def _started(proc: subprocess.Popen[Any]) -> subprocess.Popen[Any]:
    with _tools_lock:
        _tools.add(proc)
    return holders.own(proc)


def stop_all(grace_s: float = 2.0) -> int:
    """Stop every rtl tool a scan started that still runs: terminated, then killed after
    ``grace_s`` if it hasn't exited, and reaped. The backstop for serve's end, after a scan
    was cancelled and given time to stop its own. Returns how many were still running."""
    with _tools_lock:
        running = [p for p in _tools if p.poll() is None]
    for p in running:
        with contextlib.suppress(ProcessLookupError):
            p.terminate()
    deadline = time.monotonic() + grace_s
    for p in running:
        try:
            p.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                p.kill()
            p.wait()
    if running:
        log.warning("%d rtl tool(s) of a scan stopped at the end", len(running))
    return len(running)


class Cancelled(ScanError):
    pass


@dataclass
class Sweep:
    start_hz: int
    stop_hz: int
    bin_hz: float
    freqs: np.ndarray  # Hz, ascending
    db: np.ndarray  # power per bin, dB (relative)
    seconds: float
    # Where each of rtl_power's hops after the first begins (bin indices). Every hop is tuned
    # and measured on its own, so its noise level can differ from its neighbours'.
    hop_starts: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=int))
    warnings: list[str] = field(default_factory=list)  # what may be wrong with it, for people
    gaps: list[tuple[float, float]] = field(default_factory=list)  # Hz: no reading, no signals
    # What the warnings say: the stretches with no reading (its second run's too), and how often
    # the tuner's PLL didn't lock where nothing says (``_unlocked``).
    unread: list[tuple[float, float]] = field(default_factory=list)
    unlocked: int = 0
    # Where the upconverter of the receiver that swept it is switched in (``Tuner.switch_hz``;
    # None: it has none): below it, a find in a broadcast band is a signal to hear first.
    switch_hz: int | None = None

    def in_gap(self, hz: float) -> bool:
        return any(lo <= hz <= hi for lo, hi in self.gaps)

    def cropped(self, lo_hz: float, hi_hz: float) -> Sweep:
        """The sweep from ``lo_hz`` to ``hi_hz`` only: its bins, hops and gaps there, and its
        warnings said again of that part alone (no reading only where it has none, and a PLL
        that didn't lock between its own edges)."""
        at = np.flatnonzero((self.freqs >= lo_hz) & (self.freqs <= hi_hz))
        i, j = (int(at[0]), int(at[-1]) + 1) if len(at) else (0, 0)
        hops = self.hop_starts[(self.hop_starts > i) & (self.hop_starts < j)] - i
        start, stop = int(max(self.start_hz, lo_hz)), int(min(self.stop_hz, hi_hz))

        def inside(stretches: list[tuple[float, float]]) -> list[tuple[float, float]]:
            return [
                (max(a, lo_hz), min(b, hi_hz)) for a, b in stretches if b >= lo_hz and a <= hi_hz
            ]

        unread = inside(self.unread)
        words = [unread_words(a, b) for a, b in unread]
        if self.unlocked:
            words.append(unlocked_words(self.unlocked, start, stop))
        return replace(
            self,
            start_hz=start,
            stop_hz=stop,
            freqs=self.freqs[i:j],
            db=self.db[i:j],
            hop_starts=hops,
            gaps=inside(self.gaps),
            unread=unread,
            warnings=list(dict.fromkeys(words)),
        )

    def downsampled(self, points: int = SPECTRUM_POINTS) -> dict[str, Any]:
        """The spectrum for the page: the maximum per slot, so narrow signals survive."""
        n = len(self.db)
        if n <= points:
            db = self.db
        else:
            edges = np.linspace(0, n, points + 1).astype(int)
            db = np.maximum.reduceat(self.db, edges[:-1])
        return {
            "start_mhz": self.start_hz / 1e6,
            "stop_mhz": self.stop_hz / 1e6,
            "db": [round(float(x), 1) for x in db],
            "warnings": list(self.warnings),
        }


def offered(s: Signal) -> bool:
    """Whether a find may be offered as a station (never on medium wave yet)."""
    return s.band not in UNOFFERED_BANDS


def unoffered_note(lo_hz: float, hi_hz: float, region: str) -> str | None:
    """What a scan over ``lo_hz`` to ``hi_hz`` says when it takes in medium wave, where
    nothing it finds is offered (``offered``); None where it doesn't. A look around never
    sweeps medium wave (``scope.tunable``)."""
    if not any(
        b.id in UNOFFERED_BANDS and b.start_hz < hi_hz and lo_hz < b.stop_hz
        for b in region_bands(region)
    ):
        return None
    return MW_NOTE


@dataclass
class Signal:
    """One thing found on the air."""

    freq_hz: int
    level_db: float  # peak power, dB (relative to the dongle's full scale, as rtl_power reports)
    snr_db: float  # above the local noise floor
    width_hz: float  # where its power above the floor stays within 6 dB of its peak
    band: str | None = None  # band plan id
    label: str | None = None  # e.g. "PMR446 walkie-talkies, channel 5"
    mode: str | None = None  # how to listen: wfm, nfm, am; None for digital or unknown
    privacy: str = "private"
    spur: bool = False  # probably a receiver's own: a learnt spur, a crystal or clock harmonic
    clock_hz: int | None = None  # the receiver clock it is a harmonic of, when it is one
    # On medium wave and shortwave a find is a signal, not a station, until it is listened to
    # (``listen_first``, with its ``note``): listed, heard by hand, never proposed. ``sidebands``:
    # something 2 to 5 kHz either side of it, which only puts it higher in a list.
    listen_first: bool = False
    sidebands: bool = False
    note: str | None = None
    rds: dict[str, Any] | None = None
    seen: int = 1  # of `passes` sweeps, how many found it (a watch sweeps again and again)
    passes: int = 1

    @property
    def mhz(self) -> float:
        return self.freq_hz / 1e6

    @property
    def wide(self) -> bool:
        return self.width_hz >= WIDE_HZ

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["mhz"] = round(self.mhz, 5)
        d["channel"] = channel_of(self.band, self.freq_hz)  # beside label, for programs
        d["hear_note"] = hear_note(self.privacy, wide=self.wide, fm=self.mode == "wfm")
        return d


@dataclass
class Progress:
    phase: str = "starting"  # sweep, rds, done
    done: int = 0
    total: int = 0
    note: str = ""
    signals: list[Signal] = field(default_factory=list)
    # The picture of the run just swept (``Sweep.downsampled``) and its index among the runs
    # given (``scan_runs``), from the moment it is swept: before any naming.
    spectrum: dict[str, Any] | None = None
    run: int | None = None


ProgressFn = Callable[[Progress], None]


def fit_range(start_hz: float, stop_hz: float, tuner: Tuner | None = None) -> tuple[int, int, str]:
    """The part of a range the tuner reaches (``tuner``: a receiver's own, by default an
    R820T's), and a sentence saying what was left out (empty when nothing was). A range it
    doesn't reach at all is a ScanError worded with the range as asked, not a clamped one,
    which could read "24 to 1.611 MHz"."""
    lo, hi = tuner.span if tuner is not None else SWEEP_LIMITS_HZ
    asked = f"{mhz_text(start_hz / 1e6)} to {mhz_text(stop_hz / 1e6)} MHz"
    below = f"below {mhz_text(lo / 1e6)} MHz " + (
        "isn't received"
        if lo <= LOWEST_HZ
        else "needs a receiver that reaches shortwave, such as an RTL-SDR Blog V4"
    )
    above = f"above {mhz_text(hi / 1e6)} MHz is out of the tuner's reach"
    if start_hz >= stop_hz:
        raise ScanError(f"scan {asked}: give the lower frequency first")
    if stop_hz <= lo or start_hz >= hi:
        tunes = f"{mhz_text(lo / 1e6)} to {mhz_text(hi / 1e6)} MHz"
        why = f"; {below}" if stop_hz <= lo else ""
        raise NotReached(f"{asked} is outside what this receiver tunes ({tunes}){why}")
    start, stop = max(start_hz, lo), min(stop_hz, hi)
    left_out = [w for w, cut in ((below, start_hz < lo), (above, stop_hz > hi)) if cut]
    if not left_out:
        return round(start), round(stop), ""
    note = (
        f"scanning {mhz_text(start / 1e6)} to {mhz_text(stop / 1e6)} MHz of the {asked} asked for: "
    )
    return round(start), round(stop), note + ", and ".join(left_out)


def joined(parts: Sequence[Sweep]) -> Sweep:
    """Sweeps of neighbouring stretches, lowest first, as one: each a run of its own, so each
    begins a hop; a bin both have is the lower one's."""
    freqs, db, hops = [], [], []
    n = 0
    for k, p in enumerate(parts):
        keep = p.freqs > freqs[-1][-1] if n else np.ones(len(p.freqs), dtype=bool)
        drop = int(len(keep) - keep.sum())  # ascending: those dropped are its first
        if k and n:
            hops.append(np.array([n]))
        hops.append(p.hop_starts[p.hop_starts > drop] - drop + n)
        freqs.append(p.freqs[keep])
        db.append(p.db[keep])
        n += int(keep.sum())
    return Sweep(
        parts[0].start_hz,
        parts[-1].stop_hz,
        parts[0].bin_hz,
        np.concatenate(freqs),
        np.concatenate(db),
        sum(p.seconds for p in parts),
        np.concatenate(hops).astype(int),
        warnings=list(dict.fromkeys(w for p in parts for w in p.warnings)),
        gaps=[g for p in parts for g in p.gaps],
        unread=[u for p in parts for u in p.unread],
        unlocked=sum(p.unlocked for p in parts),
        switch_hz=parts[0].switch_hz,
    )


def bin_for(start_hz: float, stop_hz: float, band: Band | None = None) -> float:
    """The sweep's resolution: a fifth of the band's channel (a twentieth for broadcast FM),
    or, for a free range, whatever keeps it under about 25 000 bins."""
    if band is not None:
        target = channel_width(band) / (20 if band.mode == "wfm" else 5)
        return max(b for b in (1_000, 2_500, 5_000, 10_000, 25_000) if b <= max(target, 1_000))
    span = stop_hz - start_hz
    for b in (2_500, 5_000, 10_000, 25_000, 50_000, 100_000, 250_000):
        if span / b <= 25_000:
            return b
    return 250_000


def hop_count(start_hz: float, stop_hz: float) -> int:
    """How many hops rtl_power cuts a range into (``frequency_range`` in rtl_power.c): the
    fewest equal ones whose sample rate, the cropped edges included, stays within 2.8 MHz. The
    rate therefore follows the range (2.64 MHz for the airband, 2.08 MHz for 121 to 126 MHz)."""
    span = int(stop_hz) - int(start_hz)
    return next(n for n in range(1, 1500) if int(span // n / (1 - CROP)) <= MAX_RATE_HZ)


def integration_s(hops: int) -> float:
    """How long a sweep of this many hops averages: enough for a steady spectrum, quick for
    wide sweeps."""
    return 1.0 if hops > 50 else max(2.0, 0.3 * hops)


def sweep_seconds(start_hz: float, stop_hz: float, bin_hz: float) -> float:
    """How long ``sweep`` typically takes over a range: each ``rtl_power`` run opens the
    dongle, then sweeps every hop again and again until its interval (whole seconds) has
    passed; at ``FINE_BIN_HZ`` or finer a second run, of a second, fills in the hops' centres."""
    start, stop, _ = fit_range(start_hz, stop_hz, V4)  # the widest reach: an estimate
    hops = hop_count(start, stop)
    once = hops * HOP_TYPICAL_S

    def run(interval: float) -> float:
        return OPEN_TYPICAL_S + max(1, math.ceil(max(1, round(interval)) / once)) * once

    return run(integration_s(hops)) + (run(FILL_INTEGRATE_S) if bin_hz <= FINE_BIN_HZ else 0.0)


def naming_seconds(freqs: Sequence[int]) -> float:
    """How long naming FM stations at ``freqs`` from their RDS typically takes (``name_fm``):
    each cluster of them in turn."""
    return len(clusters(list(freqs))) * (OPEN_TYPICAL_S + RDS_CLUSTER_S)


def _refuse_aside(serial: str) -> None:
    """ScanError for a dongle the person set aside for another program: no rtl tool opens it
    (``sdr.set_aside``)."""
    if is_set_aside(serial):
        raise ScanError("This receiver is set aside: Wavescribe isn't using it.")


def sweep(
    serial: str,
    start_hz: float,
    stop_hz: float,
    *,
    gain_db: float = 30.0,
    ppm: int = 0,
    bin_hz: float | None = None,
    integrate_s: float | None = None,
    command: str = "rtl_power",
    on_progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    stall_s: float | None = None,
    fill_centres: bool | None = None,
    room: tuple[int, int] | None = None,
    region: str = AUTO,
) -> Sweep:
    """One pass of ``rtl_power`` over the part of the range the tuner reaches (``fit_range``).
    ``on_progress(hops_done, hops_total)``. ``cancel`` stops it at once. A run silent for
    ``stall_s`` (by default a few sweeps' worth of time) has stalled: it is killed and the
    sweep fails.

    Each hop's centre holds the dongle's DC offset, bridged over ``DC_HZ`` either side, and a
    carrier there would be lost. ``fill_centres`` (by default at ``FINE_BIN_HZ`` or finer,
    where a narrow carrier fits in that bridge) runs ``rtl_power`` a second time, for a second,
    with the hops a quarter of a hop away, and fills each centre in from it. That second run
    stays within ``room`` (by default what the tuner reaches): where neither a quarter of a hop
    higher nor lower fits, the centres stay bridged.

    ``region``: the band plan the range's kinds of radio are taken from, for whether the log
    may say where it is (by default the strictest of any region's)."""
    _refuse_aside(serial)
    tuner = reach(serial)
    start_hz, stop_hz, _ = fit_range(start_hz, stop_hz, tuner)
    if shutil.which(command) is None:
        raise ScanError(tool_missing("rtl_power"))
    bin_hz = bin_hz or bin_for(start_hz, stop_hz)
    fill = bin_hz <= FINE_BIN_HZ if fill_centres is None else fill_centres
    runs = 2 if fill else 1
    pieces = tuner.split(start_hz, stop_hz)
    if len(pieces) > 1:  # across the switch: one run on each side, never a hop across it
        totals = [hop_count(a, b) * runs for a, b in pieces]

        def part(i: int) -> Callable[[int, int], None] | None:
            told = on_progress
            if told is None:
                return None
            return lambda d, _t: told(sum(totals[:i]) + d, sum(totals))

        def path_room(a: int, b: int) -> tuple[int, int]:
            p = next(p for p in tuner.paths if p[0] <= a and b <= p[1])
            return (max(p[0], room[0]), min(p[1], room[1])) if room is not None else p

        return joined(
            [
                sweep(
                    serial,
                    a,
                    b,
                    gain_db=gain_db,
                    ppm=ppm,
                    bin_hz=bin_hz,
                    integrate_s=integrate_s,
                    command=command,
                    on_progress=part(i),
                    cancel=cancel,
                    stall_s=stall_s,
                    fill_centres=fill,
                    room=path_room(a, b),
                    region=region,
                )
                for i, (a, b) in enumerate(pieces)
            ]
        )
    total = hop_count(start_hz, stop_hz)
    if integrate_s is None:
        integrate_s = integration_s(total)

    def run(lo: float, hi: float, k: int, integrate: float) -> tuple[list[Row], list[str]]:
        # -c crops each hop's edges, where the dongle's filter rolls off; -1 is a single pass.
        cmd = [
            command,
            "-d",
            device_arg(serial),
            "-f",
            f"{int(lo)}:{int(hi)}:{int(bin_hz)}",
            "-g",
            f"{gain_db:g}",
            *ppm_args(ppm),
            "-c",
            f"{CROP:.0%}",
            "-i",
            f"{integrate:g}",
            "-1",
            "-",
        ]
        stall = stall_s or START_S + STALL_SWEEPS * max(integrate, total * HOP_S)

        def hops(d: int, t: int) -> None:
            if on_progress is not None:
                on_progress(k * total + min(d, total), runs * total)

        return _run(cmd, serial, total, stall, hops, cancel)

    t0 = time.time()
    event(
        log,
        "scan_sweep",
        serial=serial,
        **logged_range(start_hz, stop_hz, region, ("start_mhz", "stop_mhz")),
        bin_hz=bin_hz,
        hops=total,
        runs=runs,
    )
    rows, err = run(start_hz, stop_hz, 0, integrate_s)
    text = "\n".join(err)
    if not rows:
        if claimed(text):
            raise Busy()
        if _gone(serial, text):
            raise Unplugged()
        raise ScanError(f"rtl_power found nothing to report: {text.strip()[-300:] or 'no output'}")
    sw = _assemble(rows, start_hz, stop_hz, bin_hz, 0.0)
    _unlocked(sw, err, rows)
    swept = (start_hz, stop_hz)  # all that the warnings may speak of, the second run's too
    if fill:
        shift = (stop_hz - start_hz) // total / 4  # the same hops, a quarter of one higher
        lo, hi = tuner.span
        if room is not None:
            lo, hi = max(lo, room[0]), min(hi, room[1])
        lo2, hi2 = start_hz + shift, stop_hz + shift
        if hi2 > hi:
            lo2, hi2 = start_hz - shift, stop_hz - shift
        if lo2 >= lo:
            rows2, err2 = run(lo2, hi2, 1, FILL_INTEGRATE_S)
            swept = (min(start_hz, lo2), max(stop_hz, hi2))
            if rows2:
                second = _assemble(rows2, lo2, hi2, bin_hz, 0.0)
                _unlocked(second, err2, rows2)
                filled = _fill(sw, rows, second, rows2)
                sw.warnings += [w for w in second.warnings if w not in sw.warnings]
                sw.unread += [g for g in second.unread if g not in sw.unread]
                sw.unlocked += second.unlocked
                event(log, "scan_centres", serial=serial, hops=len(rows), filled=filled)
    sw.seconds = time.time() - t0
    # For the log: the command line and the page say them themselves. Each says where, so by
    # the strictest kind of radio in all that was swept, as ``scan_sweep``'s range is.
    kind = strictest_over(*swept, region)[0]
    for w in sw.warnings:
        event(log, "scan_warning", serial=serial, **logged_where(kind, warning=w))
    sw.switch_hz = reach(serial).switch_hz  # what it said as it swept
    return sw


def _dc_bins(n: int, step: float) -> tuple[int, int]:
    """The bins ``[a, b)`` of a hop of ``n`` bins that the dongle's DC offset covers, about its
    centre bin n / 2 (``_assemble``); they are bridged when the hop has bins either side."""
    c, w = n // 2, round(DC_HZ / step)
    return c - w, c + w + 1


def _nearest(freqs: np.ndarray, hz: np.ndarray) -> np.ndarray:
    i = np.clip(np.searchsorted(freqs, hz), 1, len(freqs) - 1)
    return np.where(np.abs(freqs[i] - hz) < np.abs(freqs[i - 1] - hz), i, i - 1)


def _fill(sw: Sweep, rows: list[Row], second: Sweep, rows2: list[Row]) -> int:
    """Fill each hop's bridged centre in from a second sweep whose hops sit elsewhere, matched
    in level to the readings either side. How many centres were filled."""
    if len(second.freqs) < 2:
        return 0
    centres2 = np.array([(lo + hi) / 2 for lo, hi, _, _ in rows2])
    filled = 0
    for lo, hi, step, vals in rows:
        n = len(vals) // 2 * 2  # the repeated last bin dropped, as _assemble does
        a, b = _dc_bins(n, step)
        if a <= 0 or b >= n:
            continue  # not bridged
        centre = (lo + hi) / 2
        f_lo, f_hi = centre + (a - n // 2) * step, centre + (b - 1 - n // 2) * step
        if np.min(np.abs(centres2 - centre)) <= (b - a + 4) * step:
            continue  # the second run's own centre is here too
        if sw.in_gap(centre) or second.in_gap(f_lo) or second.in_gap(f_hi):
            continue
        i0 = int(np.searchsorted(sw.freqs, f_lo - step / 2))
        i1 = int(np.searchsorted(sw.freqs, f_hi + step / 2))
        if i1 <= i0:
            continue
        j = _nearest(second.freqs, sw.freqs[i0:i1])
        if np.max(np.abs(second.freqs[j] - sw.freqs[i0:i1])) > step:
            continue  # the second run doesn't reach it
        side = np.r_[max(0, i0 - 4) : i0, i1 : min(len(sw.db), i1 + 4)]
        offset = (
            float(np.median(sw.db[side] - second.db[_nearest(second.freqs, sw.freqs[side])]))
            if len(side)
            else 0.0
        )
        sw.db[i0:i1] = second.db[j] + offset
        filled += 1
    return filled


def _unlocked(sw: Sweep, err: list[str], rows: list[Row]) -> None:
    """Where the tuner's PLL didn't lock, a hop's readings come from wherever the tuner ended
    up. librtlsdr says so on stderr, but rtl_power prints every hop at once when its pass ends
    and reports no progress hop by hop, so neither the order nor the timing of the message says
    which hop it was. A message that names a frequency gives the hops it can be: they become
    gaps, with no reading and no signals. The usual "[R82XX] PLL not locked!" names none, so
    the sweep says its whole range may be wrong. Messages before the gain is set come from the
    tuner's own filter calibration while it starts up (at 56 MHz), not from the sweep."""
    gain = next((i for i, line in enumerate(err) if "tuner gain" in line.lower()), -1)
    trouble = [line for line in err[gain + 1 :] if PLL_TROUBLE.search(line)]
    unnamed = 0
    gaps: list[tuple[float, float]] = []
    for line in trouble:
        m = PLL_HZ.search(line)
        if m is None:
            unnamed += 1
            continue
        hz = int(m.group(1))  # the hop's centre, or its centre plus the IF
        gaps += [(lo, hi) for lo, hi, _, _ in rows if hz - IF_MAX_HZ <= (lo + hi) / 2 <= hz]
    for lo, hi in sorted(set(gaps)):
        if sw.gaps and lo <= sw.gaps[-1][1] + sw.bin_hz:
            sw.gaps[-1] = (sw.gaps[-1][0], max(hi, sw.gaps[-1][1]))
        else:
            sw.gaps.append((lo, hi))
    for lo, hi in sw.gaps:
        a = int(np.searchsorted(sw.freqs, lo))
        b = int(np.searchsorted(sw.freqs, hi, side="right"))
        if a >= b:
            continue
        if a > 0 and b < len(sw.db):  # a straight line between the readings either side
            sw.db[a:b] = np.linspace(sw.db[a - 1], sw.db[b], b - a + 2)[1:-1]
        else:  # at the sweep's edge: the floor of what is left
            rest = np.delete(sw.db, np.s_[a:b])
            sw.db[a:b] = float(np.percentile(rest, 20)) if len(rest) else -100.0
        sw.unread.append((lo, hi))
        sw.warnings.append(unread_words(lo, hi))
    if unnamed:
        sw.unlocked += unnamed
        sw.warnings.append(unlocked_words(unnamed, sw.start_hz, sw.stop_hz))


def unread_words(lo_hz: float, hi_hz: float) -> str:
    """The warning of a stretch with no reading."""
    # The edges are a sweep's bins, not channels: to the kHz, the hertz would be noise;
    # outward, so the words cover all that wasn't read.
    a_khz, b_khz = math.floor(lo_hz / 1e3), math.ceil(hi_hz / 1e3)
    return (
        f"no reading from {mhz_text(a_khz / 1e3)} to {mhz_text(b_khz / 1e3)} MHz: the tuner "
        "couldn't tune there"
    )


def unlocked_words(times: int, start_hz: float, stop_hz: float) -> str:
    """The warning of a sweep from ``start_hz`` to ``stop_hz`` during which the tuner's PLL
    didn't lock ``times`` times where nothing says."""
    said = "once" if times == 1 else f"{times} times"
    return (
        f"the tuner's PLL didn't lock {said} during this sweep, and rtl_power doesn't say "
        f"where: what was found from {mhz_text(start_hz / 1e6)} to {mhz_text(stop_hz / 1e6)} "
        "MHz may be misplaced or missing. Sweep again"
    )


Row = tuple[float, float, float, list[float]]  # one hop: low and high column, bin, power per bin


def _row(line: bytes) -> Row | None:
    parts = line.strip().split(b",")
    if len(parts) < 7:
        return None
    try:
        return float(parts[2]), float(parts[3]), float(parts[4]), [float(v) for v in parts[6:]]
    except ValueError:
        return None


def _run(
    cmd: list[str],
    serial: str,
    total: int,
    stall_s: float,
    on_progress: Callable[[int, int], None] | None,
    cancel: threading.Event | None,
) -> tuple[list[Row], list[str]]:
    """Run one ``rtl_power`` and read its rows, with a deadline: the hops and its stderr."""
    _terms_guard()
    rows: list[Row] = []
    pending = b""
    heard = time.monotonic()
    # librtlsdr names the tuner as rtl_power opens the dongle.
    with Program(cmd, lambda line: note_tuner(serial, line), own=_started) as cap:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled("scan cancelled")
            data = cap.read(POLL_S)
            if data is None:
                if time.monotonic() - heard > stall_s:
                    if _gone(serial, cap.text):  # pulled out as it swept
                        raise Unplugged()
                    raise ScanError(
                        f"rtl_power stopped reporting (nothing for "
                        f"{stall_s:.0f} s), so it was stopped. Try again; if it keeps "
                        "happening, unplug the dongle and plug it in again"
                    )
                continue
            if not data:
                break
            heard = time.monotonic()
            *lines, pending = (pending + data).split(b"\n")
            for line in lines:
                if (row := _row(line)) is not None:
                    rows.append(row)
                    if on_progress is not None:
                        on_progress(min(len(rows), total), total)
        if (row := _row(pending)) is not None:
            rows.append(row)
        with contextlib.suppress(subprocess.TimeoutExpired):
            cap.proc.wait(timeout=5)  # it reported; if it doesn't let go of the dongle, it's killed
    if rows and on_progress is not None:
        on_progress(total, total)
    return rows, list(cap.said)


def _assemble(
    rows: list[Row], start_hz: float, stop_hz: float, bin_hz: float, seconds: float
) -> Sweep:
    """One spectrum from rtl_power's rows, one row per hop, read the way ``csv_dbm`` in
    rtl_power.c writes them. A hop's bins lie about its tuned centre, (low + high) / 2, one
    more below it than above, so of n bins the centre is bin n / 2; the low and high columns
    are rounded and are not the first and last bin's frequencies. The last bin is written
    twice, so a row with an odd count ends in a repeat, which would otherwise land one bin past
    the hop's edge, among the next hop's bins."""
    freqs, db, hop = [], [], []
    top = -np.inf
    for k, (lo, hi, step, vals) in enumerate(sorted(rows, key=lambda r: r[0])):
        v = np.array(vals[: len(vals) // 2 * 2], dtype=np.float64)
        n = len(v)
        if n == 0:
            continue
        f = (lo + hi) / 2 + step * (np.arange(n) - n // 2)
        # rtl_power copies a neighbour into the centre bin, but the dongle's DC offset can
        # spread a few kHz around it at fine resolution: bridge those bins from either side.
        # A carrier right on a hop's centre goes with them, unless `sweep` fills it in.
        a, b = _dc_bins(n, step)
        if a > 0 and b < n:
            v[a:b] = np.linspace(v[a - 1], v[b], b - a + 2)[1:-1]
        new = f > top  # neighbouring hops can overlap by a bin
        freqs.append(f[new])
        db.append(v[new])
        hop.append(np.full(int(new.sum()), k))
        top = max(top, f[-1])
    f_all, d_all, h_all = np.concatenate(freqs), np.concatenate(db), np.concatenate(hop)
    keep = np.isfinite(d_all) & (f_all >= start_hz) & (f_all <= stop_hz)
    starts = np.flatnonzero(np.diff(h_all[keep])) + 1
    return Sweep(int(start_hz), int(stop_hz), bin_hz, f_all[keep], d_all[keep], seconds, starts)


def parse_csv(text: str, start_hz: float, stop_hz: float) -> Sweep:
    """An ``rtl_power`` CSV (for tests and saved sweeps)."""
    rows = []
    for line in text.splitlines():
        parts = line.split(",")
        if len(parts) >= 7:
            rows.append(
                (float(parts[2]), float(parts[3]), float(parts[4]), [float(v) for v in parts[6:]])
            )
    step = rows[0][2] if rows else 1.0
    return _assemble(rows, start_hz, stop_hz, step, 0.0)


def spur_tolerance(bin_hz: float) -> float:
    return max(2.5 * bin_hz, 4_000)


def _floor(sw: Sweep, bin_hz: float) -> np.ndarray:
    """The noise floor under each bin: a low percentile over about 2 MHz, so a crowded FM band
    doesn't lift it, taken within each hop. Every hop is tuned and measured on its own and its
    noise can sit well above its neighbours' (the V4 switches to its HF input below 28.8 MHz,
    and a hop the tuner didn't settle on reads high throughout); a floor that reached into a
    quieter hop would turn the louder hop's noise into signals."""
    from scipy.ndimage import percentile_filter  # here: importing the scanner stays light

    floor = np.empty_like(sw.db)
    for a, b in pairwise([0, *sw.hop_starts, len(sw.db)]):
        window = int(min(b - a, max(31, 2e6 / bin_hz))) | 1
        floor[a:b] = percentile_filter(sw.db[a:b], 20, size=window, mode="nearest")
    return floor


def find_signals(
    sw: Sweep, region: str, min_snr_db: float = 8.0, spurs: list[int] | tuple[int, ...] = ()
) -> list[Signal]:
    """Peaks a margin above the local noise floor, one per channel, with what the band plan
    says about each. ``spurs``: this receiver's own signals, learnt with no antenna."""
    from scipy.ndimage import uniform_filter1d  # here: importing the scanner stays light

    if len(sw.db) < 5:
        return []
    bin_hz = float(np.median(np.diff(sw.freqs)))
    floor = _floor(sw, bin_hz)
    # At fine resolution a signal spans several bins: average three, so noise can't make peaks.
    # In power, not decibels: a carrier one bin wide then keeps all but 4.8 dB of its margin,
    # where averaging decibels would cut it to a third. At coarse resolution (whole-range
    # sweeps) every bin stands alone.
    smooth = sw.db
    if bin_hz <= 10_000:
        smooth = 10 * np.log10(uniform_filter1d(10 ** (sw.db / 10), 3, mode="nearest"))
    excess = smooth - floor
    peaks = (
        np.flatnonzero(
            (excess[1:-1] >= min_snr_db)
            & (smooth[1:-1] >= smooth[:-2])
            & (smooth[1:-1] >= smooth[2:])
        )
        + 1
    )
    out: list[Signal] = []
    thin: list[tuple[Signal, float]] = []  # the narrow lines, with their centres
    taken = np.zeros(len(sw.db), dtype=bool)
    for i in sorted(peaks, key=lambda k: -excess[k]):
        if taken[i]:
            continue
        f0 = float(sw.freqs[i])
        if sw.in_gap(f0):
            continue  # no reading there: the tuner couldn't tune
        band = lookup(f0, region)
        half = channel_width(band) / 2
        lo = int(np.searchsorted(sw.freqs, f0 - half))
        hi = int(np.searchsorted(sw.freqs, f0 + half))
        if taken[lo:hi].any():
            continue  # inside a stronger signal's channel
        # Width and centre: the run where the power above the floor stays within 6 dB of its
        # peak, on a spectrum smoothed to a tenth of the band's channel (a raw FM spectrum is
        # spiky), power-weighted. Above the floor, because a carrier thinner than that, smoothed,
        # can sit less than 6 dB over the noise and its run would spread across the channel.
        k = max(1, round(2 * half / 10 / bin_hz))
        above = 10 ** (sw.db[lo:hi] / 10) - 10 ** (floor[lo:hi] / 10)
        seg = uniform_filter1d(above, k, mode="nearest")  # the window holds the peak's own bin
        j = int(np.argmax(seg))
        a = b = j
        while a > 0 and seg[a - 1] >= seg[j] / 4:
            a -= 1
        while b < len(seg) - 1 and seg[b + 1] >= seg[j] / 4:
            b += 1
        a, b = a + lo, b + lo
        p = 10 ** (sw.db[a : b + 1] / 10)
        centre = float(np.sum(sw.freqs[a : b + 1] * p) / np.sum(p))
        width = float(sw.freqs[b] - sw.freqs[a] + bin_hz)
        taken[lo:hi] = True
        freq = band.snap(centre) if band is not None and band.contains(centre) else round(centre)
        narrow = width <= (k + 2) * bin_hz  # the smoothing widens a line to k bins
        harmonic = abs(f0 - round(f0 / REFERENCE_HZ) * REFERENCE_HZ) <= max(3 * bin_hz, 5_000)
        tol = spur_tolerance(bin_hz)
        learnt = any(abs(f0 - x) <= tol or abs(centre - x) <= tol for x in spurs)
        top = int(np.argmax(sw.db[a : b + 1])) + a
        if not stands_out(sw, top, band):
            continue  # part of a wide raised block, not a station
        first = _hf_am(band, sw.switch_hz)
        out.append(
            Signal(
                freq_hz=int(freq),
                level_db=round(float(np.max(sw.db[a : b + 1])), 1),
                snr_db=round(float(excess[i]), 1),
                width_hz=round(width),
                band=band.id if band else None,
                label=band.label(freq) if band else None,
                mode=band.mode if band and band.privacy != "digital" else None,
                privacy=band.privacy if band else "private",
                spur=bool(learnt or (harmonic and narrow)),
                listen_first=first,
                sidebands=first and sidebands(sw, floor, top),
                note=signal_note(int(freq)) if first else None,
            )
        )
        if narrow:
            thin.append((out[-1], centre))
    if bin_hz <= 10_000:  # in a whole-range sweep's wide bins every channel looks thin
        for s, clock in _clock_lines(thin, bin_hz):
            s.spur, s.clock_hz = True, round(clock)
    out.sort(key=lambda s: s.freq_hz)
    return out


# Sidebands: on medium wave and shortwave, a find whose power SIDE_DB or more over the floor
# spans SIDE_SPAN_HZ or more, or with a bin SIDE_HZ either side of it that far over the floor.
# Judged on a sweep's own readings (rtl_power's mean per bin), never a watch's peak-hold, where
# sound beside a carrier comes and goes; bins of a kHz or finer only. A bare carrier has shown
# them too, so they only order a list: what a signal carries is heard, not seen.
SIDE_DB = 3.0
SIDE_SPAN_HZ = 3_000
SIDE_HZ = (2_000, 5_000)


def signal_note(freq_hz: int) -> str:
    """What a find on medium wave or shortwave says: a signal, which only listening tells."""
    return f"A signal at {freq_hz / 1e3:g} kHz. Listen to find out whether it carries speech."


# On medium wave and shortwave a find must also stand LOCAL_DB over its own surroundings: the
# LOCAL_PERCENTILE of the sweep from LOCAL_HZ[0] to LOCAL_HZ[1] either side of it. A wide
# raised block (a radar's, a noisy appliance's) stands over the window's floor but not over
# itself, and is no station. A low percentile, not the median: in a crowded band, stations
# every 5 kHz fill much of that stretch, and it stays the noise while about 70 % is taken.
LOCAL_DB = 6.0
LOCAL_HZ = (2_000, 20_000)
LOCAL_PERCENTILE = 25


READ_S = 5.0  # how long opening a receiver to read its tuner may take


def read_tuner(serial: str, set_aside: bool = False) -> Tuner:
    """Where receiver ``serial`` can be tuned (``reach``), reading its tuner first where it
    isn't known yet: rtl_sdr opens it for a moment, and librtlsdr names its tuner and any
    upconverter as it does (``note_tuner``). A receiver that can't be opened now (none on USB,
    another program has it, no rtl_sdr, the terms not accepted) stays not known; what it is
    asked to do says why. One the person set aside for another program (``set_aside``, as
    saved: ``settings.set_aside_receivers``) is never opened, not even for this."""
    if tuner_found(serial)[0] or set_aside or is_set_aside(serial):
        return reach(serial)
    if shutil.which("rtl_sdr") is None:
        return reach(serial)
    try:
        _terms_guard()  # not opened before the terms are accepted: what it's asked says so
    except ScanError:
        return reach(serial)
    if serial in holders.held_elsewhere():  # another program has it: never taken from it
        return reach(serial)
    cmd = ["rtl_sdr", "-d", device_arg(serial), "-f", "100000000", "-s", "1024000"]
    cmd += ["-n", "16384", "-"]
    with contextlib.suppress(OSError), rtl_tool(cmd, lambda line: note_tuner(serial, line)) as cap:
        until = time.monotonic() + READ_S
        while time.monotonic() < until and not tuner_found(serial)[0]:
            if cap.read(POLL_S) == b"":  # it ended
                break
    return reach(serial)


def _hf_am(band: Band | None, switch_hz: int | None) -> bool:
    """A medium-wave or shortwave broadcast band taken in through an upconverter switched in
    below ``switch_hz`` (None: none), where the carrier rules apply: a carrier there looks the
    same with speech or without. Never CB, AM outside CEPT, nor 11 m's broadcast band on a
    receiver without an upconverter: those are found and offered as any other band is."""
    return (
        band is not None
        and switch_hz is not None
        and band.privacy == "broadcast"
        and band.mode == "am"
        and band.stop_hz <= switch_hz
    )


def stands_out(sw: Sweep, i: int, band: Band | None) -> bool:
    """Whether the find peaking at bin ``i`` of ``sw`` stands ``LOCAL_DB`` over its own
    surroundings (``LOCAL_HZ``) on each side, so that a raised block's edge, noise on one side
    and the block on the other, doesn't; anywhere but medium wave and shortwave taken in
    through an upconverter, always."""
    if not _hf_am(band, sw.switch_hz):
        return True
    off = sw.freqs - sw.freqs[i]
    floors = [
        float(np.percentile(sw.db[side], LOCAL_PERCENTILE))
        for side in (
            (off <= -LOCAL_HZ[0]) & (off >= -LOCAL_HZ[1]),
            (off >= LOCAL_HZ[0]) & (off <= LOCAL_HZ[1]),
        )
        if side.any()
    ]
    return not floors or bool(sw.db[i] - max(floors) >= LOCAL_DB)


def sidebands(sw: Sweep, floor: np.ndarray, i: int) -> bool:
    """Whether the find at bin ``i`` of ``sw`` shows something beside its carrier (``SIDE_HZ``),
    swept at a kHz or finer; False where the sweep is too coarse to tell."""
    bin_hz = float(np.median(np.diff(sw.freqs)))
    if bin_hz > 1_000:
        return False
    over = sw.db - floor >= SIDE_DB
    a = b = i
    while a > 0 and over[a - 1]:
        a -= 1
    while b < len(over) - 1 and over[b + 1]:
        b += 1
    if (b - a + 1) * bin_hz >= SIDE_SPAN_HZ:
        return True
    gap = np.abs(sw.freqs - sw.freqs[i])
    return bool(over[(gap >= SIDE_HZ[0]) & (gap <= SIDE_HZ[1])].any())


WIDE_SMOOTH_HZ = 10_000  # what a wide signal's extent is measured on: its spikes smoothed away
SKIRT_DB = 3.0  # a wide signal reaches as far as it stands over the floor by the margin less this


@dataclass(frozen=True)
class WideFind:
    """A wide signal a sweep saw whole, and how far it reaches either side: as far as it stands
    over the floor by the margin less ``SKIRT_DB`` (its skirts, where a peak over the margin is
    still part of it)."""

    signal: Signal
    lo_hz: float
    hi_hz: float


def wide_signals(sw: Sweep, region: str, min_snr_db: float = 8.0) -> list[WideFind]:
    """The wide signals in a sweep, wherever they are: each a stretch whose power over the
    floor stays within 6 dB of its peak, on a spectrum smoothed to ``WIDE_SMOOTH_HZ``, at least
    ``ladder.WIDE_HZ`` wide (as the detector notes them). ``find_signals`` measures each signal
    within its band's channel, so in a band of narrow channels a wide one shows there as narrow
    ones side by side; this sees it whole. A sweep too coarse to tell (bins over a quarter of
    ``WIDE_HZ``) has none. Each has the class of the strictest band it reaches."""
    from scipy.ndimage import uniform_filter1d  # here: importing the scanner stays light

    if len(sw.db) < 5:
        return []
    bin_hz = float(np.median(np.diff(sw.freqs)))
    if bin_hz > WIDE_HZ / 4:
        return []
    floor = _floor(sw, bin_hz)
    under = 10 ** (floor / 10)
    above = np.maximum(10 ** (sw.db / 10) - under, 0.0)
    seg = uniform_filter1d(above, max(1, round(WIDE_SMOOTH_HZ / bin_hz)), mode="nearest")
    excess = 10 * np.log10(1 + seg / under)
    taken = np.zeros(len(seg), dtype=bool)
    out: list[WideFind] = []
    over = np.flatnonzero(excess >= min_snr_db)
    for j in over[np.argsort(-seg[over], kind="stable")]:
        if taken[j]:
            continue
        a = b = lo = hi = int(j)
        while a > 0 and seg[a - 1] >= seg[j] / 4:
            a -= 1
        while b < len(seg) - 1 and seg[b + 1] >= seg[j] / 4:
            b += 1
        while lo > 0 and excess[lo - 1] >= min_snr_db - SKIRT_DB and not taken[lo - 1]:
            lo -= 1
        while hi < len(seg) - 1 and excess[hi + 1] >= min_snr_db - SKIRT_DB and not taken[hi + 1]:
            hi += 1
        taken[lo : hi + 1] = True
        width = float(sw.freqs[b] - sw.freqs[a] + bin_hz)
        if width < WIDE_HZ or any(sw.in_gap(f) for f in (sw.freqs[a], sw.freqs[b])):
            continue
        p = above[a : b + 1] + 1e-30
        centre = float(np.sum(sw.freqs[a : b + 1] * p) / np.sum(p))
        band = lookup(centre, region, width)
        signal = Signal(
            freq_hz=round(centre),
            level_db=round(float(np.max(sw.db[a : b + 1])), 1),
            snr_db=round(float(excess[j]), 1),
            width_hz=round(width),
            band=band.id if band else None,
            label=band.label(centre) if band else None,
            privacy=privacy_of(centre, region, width),
        )
        out.append(WideFind(signal, float(sw.freqs[lo]), float(sw.freqs[hi])))
    out.sort(key=lambda w: w.signal.freq_hz)
    return out


def _clock_lines(lines: list[tuple[Signal, float]], bin_hz: float) -> list[tuple[Signal, float]]:
    """Which of these narrow lines are harmonics of a receiver's 2.4 MHz sample clock, each
    with the clock it fits.

    A receiver streaming at 2.4 MHz (28.8 MHz / 12, what RTL-SDR software runs at by default)
    puts a comb of steady lines on the receivers near it at multiples of its clock, the odd
    ones strongest: in the airband at 117.6, 122.4, 127.2, 132 and 136.8 MHz, the same for
    any range and any sample rate of the receiver that scans. That clock runs off its own
    crystal, a few ppm to 100 ppm from nominal, so the lines are taken as harmonics of one
    clock within 100 ppm of 2.4 MHz when two or more agree on it to a couple of bins, and a
    line on its own when it lies within 30 ppm. A station that happens to sit on such a line
    is marked with it, not hidden: the mark says "probably"."""
    near = []
    for s, f in lines:
        n = round(f / CLOCK_HZ)
        if n and abs(f / n - CLOCK_HZ) <= 100e-6 * CLOCK_HZ:
            near.append((s, f, n))
    if not near:
        return []
    clock = float(np.median([f / n for _, f, n in near]))
    agree = [(s, n) for s, f, n in near if abs(f - n * clock) <= 2 * bin_hz]
    if len({n for _, n in agree}) >= 2:  # two harmonics, not two lines beside one
        return [(s, clock) for s, _ in agree]
    return [(s, f / n) for s, f, n in near if abs(f - n * CLOCK_HZ) <= max(30e-6 * f, bin_hz)]


def clusters(
    freqs: list[int], rate: int = 2_400_000, margin: int = 140_000
) -> list[tuple[int, list[int]]]:
    """Group frequencies into dongle-sized windows: (centre, members). The centre avoids sitting
    on a member (DC) and keeps everyone ``margin`` inside the band edge."""
    span = rate - 2 * margin
    out: list[tuple[int, list[int]]] = []
    group: list[int] = []
    for f in sorted(freqs):
        if group and f - group[0] > span:
            out.append((_centre(group, rate, margin), group))
            group = []
        group.append(f)
    if group:
        out.append((_centre(group, rate, margin), group))
    return out


def _centre(group: list[int], rate: int, margin: int) -> int:
    c = (group[0] + group[-1]) // 2
    reach = rate // 2 - margin
    for shift in (0, 60_000, -60_000, 120_000, -120_000, 30_000, -30_000):
        cc = c + shift
        if all(abs(f - cc) >= 40_000 and abs(f - cc) <= reach for f in group):
            return cc
    return c


def name_fm(
    serial: str,
    signals: list[Signal],
    *,
    gain_db: float = 30.0,
    ppm: int = 0,
    seconds: float = 12.0,
    rate: int = NAMING_RATE,
    command: str = "rtl_sdr",
    on_progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    on_iq: Callable[[int, np.ndarray], None] | None = None,
    region: str = AUTO,
) -> list[tuple[int, str]]:
    """Decode RDS from every FM signal: a few seconds of IQ per cluster, all its stations
    demodulated at once, filling ``signal.rds``; a cluster ends early once each has a stable
    name. ``on_iq`` gets each decoded quarter second of IQ and its centre (``receiver.IqLines``).
    ``region``: as ``sweep``'s. Returns each cluster no IQ came for (``_no_iq``)."""
    _refuse_aside(serial)
    from wavescribe.dsp.rds import RdsDecoder
    from wavescribe.dsp.wfm import WfmDemodulator, iq_from_u8

    if shutil.which(command) is None:
        raise ScanError(tool_missing("rtl_sdr"))
    fm = {s.freq_hz: s for s in signals if s.mode == "wfm" and not s.spur}
    groups = clusters(list(fm), rate)
    unnamed: list[tuple[int, str]] = []
    for k, (centre, members) in enumerate(groups):
        if cancel is not None and cancel.is_set():
            raise Cancelled("scan cancelled")
        if on_progress is not None:
            on_progress(k, len(groups))
        demods = {f: WfmDemodulator(rate, f - centre) for f in members}
        decoders = {f: RdsDecoder() for f in members}
        cmd = _naming_cmd(command, serial, centre, rate, gain_db, ppm, seconds)
        _terms_guard()
        chunk = 2 * rate // 4  # 0.25 s of 8-bit IQ
        buf = bytearray()
        got = 0
        # The tuner, as librtlsdr names it opening the dongle.
        with Program(cmd, lambda line: note_tuner(serial, line), own=_started) as cap:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled("scan cancelled")
                data = cap.read(READ_S if got or buf else START_S)
                if not data:
                    break
                buf += data
                while len(buf) >= chunk:
                    iq = iq_from_u8(np.frombuffer(bytes(buf[:chunk]), dtype=np.uint8))
                    del buf[:chunk]
                    got += chunk
                    for f in members:
                        decoders[f](demods[f].mpx(iq))
                    if on_iq is not None:
                        on_iq(centre, iq)
                if got >= 4 * rate and all(_settled(d.info) for d in decoders.values()):
                    break
        if got == 0:
            unnamed.append(_no_iq(serial, members, cap.text))
        for f in members:
            info = decoders[f].info
            if info.pi is not None or info.groups:
                fm[f].rds = info.to_dict()
        event(
            log,
            "scan_rds",
            serial=serial,
            **logged_centre(centre, region),
            stations=len(members),
            named=sum(1 for f in members if fm[f].rds and fm[f].rds.get("ps")),
            seconds=round(got / 2 / rate, 1),
            no_iq=got == 0,
        )
    if on_progress is not None:
        on_progress(len(groups), len(groups))
    return unnamed


def _no_iq(serial: str, members: list[int], said: str) -> tuple[int, str]:
    """A cluster no IQ came for, from what rtl_sdr ``said``: another program holding the
    receiver (``Busy``), the receiver pulled out (``Unplugged``: the rest can't be named), else
    its lowest station and the words a scan's warnings say, the dongle slow or silent."""
    if claimed(said):
        raise Busy()
    if _gone(serial, said):
        raise Unplugged()
    at = ", ".join(mhz_text(f / 1e6) for f in sorted(members))
    return min(members), NO_IQ_WORDS.format(mhz=at)


def _warned(out: list[tuple[Sweep, list[Signal]]], notes: Sequence[tuple[int, str | None]]) -> str:
    """Each note (``_no_iq``'s) joins the warnings of the sweep its station is in, else the
    last, once; every sweep's warnings, as a scan's note says them."""
    for hz, words in notes:
        sw = next((sw for sw, f in out if any(s.freq_hz == hz for s in f)), out[-1][0])
        if words and words not in sw.warnings:
            sw.warnings.append(words)
    return "; ".join(dict.fromkeys(w for sw, _ in out for w in sw.warnings))


def _naming_cmd(
    command: str, serial: str, centre: int, rate: int, gain_db: float, ppm: int, seconds: float
) -> list[str]:
    """rtl_sdr reading ``seconds`` of 8-bit IQ at ``centre`` for naming, to stdout."""
    return [
        command,
        "-d",
        device_arg(serial),
        "-f",
        str(centre),
        "-s",
        str(rate),
        "-g",
        f"{gain_db:g}",
        *ppm_args(ppm),
        "-n",
        str(int(seconds * rate)),
        "-",
    ]


def _settled(info: Any) -> bool:
    return bool(info.names) and max(info.names.values()) >= 2 and info.pi is not None


def scan(
    serial: str,
    start_hz: float,
    stop_hz: float,
    region: str,
    *,
    gain_db: float = 30.0,
    ppm: int = 0,
    rds: bool = True,
    rds_seconds: float = 12.0,
    min_snr_db: float = 8.0,
    watch_s: float = 0.0,
    spurs: list[int] | tuple[int, ...] = (),
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    sweep_range: tuple[int, int] | None = None,
) -> tuple[Sweep, list[Signal]]:
    """Sweep, find, classify and (for FM) name. With ``watch_s``, sweep again and again for
    that long: walkie-talkies, aircraft and amateurs talk now and then, so one sweep rarely
    catches them. The spectrum returned is then the maximum each bin reached. A range that
    reaches past the tuner is scanned where it can be, and the first progress note says so.
    ``sweep_range``: sweep that instead (a band's ``band_sweep``), so that a station on an
    edge channel is found; only what is found in the range and the sweep of the range are
    returned. A find within a bin (the sweep's own resolution) past an edge is on that edge's
    channel, and takes it (``_on_edge``)."""
    prog = Progress()

    def report(phase: str, done: int, total: int, note: str = "") -> None:
        prog.phase, prog.done, prog.total, prog.note = phase, done, total, note
        if on_progress is not None:
            on_progress(prog)

    start_hz, stop_hz, cut = fit_range(start_hz, stop_hz, reach(serial))
    if cut:
        event(log, "scan_range_cut", note=cut)
    report("sweep", 0, 1, cut)
    band = scanned_band(start_hz, stop_hz, region)
    bin_hz = bin_for(start_hz, stop_hz, band)
    lo_hz, hi_hz = (start_hz, stop_hz) if sweep_range is None else sweep_range
    t0 = time.monotonic()
    hold: Sweep | None = None
    found: list[Signal] = []
    passes = 0
    while True:

        def hops(d: int, t: int, n: int = passes + 1) -> None:
            if watch_s > 0:
                report("watch", int(time.monotonic() - t0), int(watch_s), f"sweep {n}")
            else:
                report("sweep", d, t)

        sw = sweep(
            serial,
            min(lo_hz, start_hz),
            max(hi_hz, stop_hz),
            gain_db=gain_db,
            ppm=ppm,
            cancel=cancel,
            bin_hz=bin_hz,
            on_progress=hops,
            region=region,
        )
        passes += 1
        if hold is None or len(hold.db) != len(sw.db):
            hold = sw
        else:
            hold = replace(
                sw,
                db=np.maximum(hold.db, sw.db),
                seconds=hold.seconds + sw.seconds,
                warnings=list(dict.fromkeys(hold.warnings + sw.warnings)),
                gaps=[g for g in hold.gaps if g in sw.gaps],
                unread=list(dict.fromkeys(hold.unread + sw.unread)),
                unlocked=hold.unlocked + sw.unlocked,
            )
        got = [s for s in find_signals(sw, region, min_snr_db, spurs) if offered(s)]
        if sweep_range is not None:  # what lies past the range is only swept, never found
            got = [
                _on_edge(s, start_hz, stop_hz, band)
                for s in got
                if start_hz - bin_hz <= s.freq_hz <= stop_hz + bin_hz
            ]
        _merge(found, got, bin_hz)
        prog.signals = found
        if watch_s <= 0 or time.monotonic() - t0 >= watch_s:
            break
    for s in found:
        s.passes = passes
    found.sort(key=lambda s: s.freq_hz)
    unnamed: list[tuple[int, str]] = []
    if rds and any(s.mode == "wfm" and not s.spur for s in found):
        report("rds", 0, 1)
        unnamed = name_fm(
            serial,
            found,
            gain_db=gain_db,
            ppm=ppm,
            seconds=rds_seconds,
            cancel=cancel,
            on_progress=lambda d, t: report("rds", d, t),
            region=region,
        )
    assert hold is not None
    if sweep_range is not None:
        hold = hold.cropped(start_hz, stop_hz)
    _warned([(hold, [])], [(0, unoffered_note(start_hz, stop_hz, region)), *unnamed])
    report("done", 1, 1, "; ".join(hold.warnings))
    return hold, found


def run_hops(run: Run) -> int:
    """The hops a look around's run takes, its second run filling in the centres included."""
    lo, hi, _ = fit_range(run.lo_hz, run.hi_hz)
    return hop_count(lo, hi) * (2 if run_bin(run) <= FINE_BIN_HZ else 1)


def run_seconds(run: Run) -> float:
    """How long sweeping a look around's run typically takes (``sweep_seconds``)."""
    return sweep_seconds(run.lo_hz, run.hi_hz, run_bin(run))


def run_bin(run: Run) -> float:
    """A look around run's resolution: the finest its bands want (``bin_for``)."""
    return min(bin_for(b.start_hz, b.stop_hz, b) for b in run.bands)


def scan_runs(
    serial: str,
    runs: Sequence[Run],
    region: str,
    *,
    gain_db: float = 30.0,
    ppm: int = 0,
    rds: bool = True,
    rds_seconds: float = 12.0,
    min_snr_db: float = 8.0,
    spurs: list[int] | tuple[int, ...] = (),
    keep: Callable[[Signal], bool] = lambda s: True,
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    on_iq: Callable[[int, np.ndarray], None] | None = None,
) -> list[tuple[Sweep, list[Signal]]]:
    """Look around: one sweep per run (``scope.runs``), lowest first, each at the resolution
    its bands want and with its hop centres filled in only within its room; of each, the
    signals inside its bands' edges that ``keep`` keeps; then the FM ones named from their RDS.
    Progress counts the hops of every run (``done`` of ``total``), the note says which run,
    and ``spectrum`` is each run's picture as soon as it is swept (``run`` says which).
    ``cancel`` stops it between runs and within one; ``on_iq`` gets naming's IQ (``name_fm``).
    Each run's sweep with its signals."""
    prog = Progress()

    def report(phase: str, done: int, total: int, note: str = "") -> None:
        prog.phase, prog.done, prog.total, prog.note = phase, done, total, note
        if on_progress is not None:
            on_progress(prog)

    plans = [(r, run_bin(r), run_hops(r)) for r in runs]
    total = sum(hops for *_, hops in plans)
    done = 0
    out: list[tuple[Sweep, list[Signal]]] = []
    for k, (r, bin_hz, hops) in enumerate(plans):
        if cancel is not None and cancel.is_set():
            raise Cancelled("scan cancelled")
        note = f"{k + 1} of {len(plans)}: {', '.join(dict.fromkeys(b.name for b in r.bands))}"

        def hop(d: int, t: int, base: int = done, n: int = hops, note: str = note) -> None:
            report("sweep", base + min(d, n), total, note)

        report("sweep", done, total, note)
        sw = sweep(
            serial,
            r.lo_hz,
            r.hi_hz,
            gain_db=gain_db,
            ppm=ppm,
            bin_hz=bin_hz,
            cancel=cancel,
            on_progress=hop,
            room=r.room,
            region=region,
        )
        found = [
            s
            for s in find_signals(sw, region, min_snr_db, spurs)
            if r.start_hz <= s.freq_hz <= r.stop_hz and keep(s) and offered(s)
        ]
        out.append((sw, found))
        done += hops
        prog.signals = sorted((s for _, f in out for s in f), key=lambda s: s.freq_hz)
        prog.spectrum, prog.run = sw.downsampled(), k  # shown now, not after naming
        report("sweep", done, total, note)
    found = [s for _, f in out for s in f]
    unnamed: list[tuple[int, str]] = []
    if rds and any(s.mode == "wfm" and not s.spur for s in found):
        report("rds", 0, 1)
        unnamed = name_fm(
            serial,
            found,
            gain_db=gain_db,
            ppm=ppm,
            seconds=rds_seconds,
            cancel=cancel,
            on_progress=lambda d, t: report("rds", d, t),
            on_iq=on_iq,
            region=region,
        )
    report("done", total, total, _warned(out, unnamed))
    return out


def _on_edge(s: Signal, start_hz: int, stop_hz: int, band: Band | None) -> Signal:
    """A find of a range's scan placed in the range: one past an edge (its centre measured
    just outside, as a station on the edge channel's can be) is on that edge, the band's edge
    channel, and named as that channel. Its kind of radio stays as found."""
    if start_hz <= s.freq_hz <= stop_hz:
        return s
    edge = start_hz if s.freq_hz < start_hz else stop_hz
    return replace(s, freq_hz=edge, label=band.label(edge) if band is not None else s.label)


def _merge(into: list[Signal], new: list[Signal], bin_hz: float) -> None:
    """Fold one sweep's signals into those of earlier sweeps: the same channel counts once,
    with how often it was heard and its strongest reading."""
    for s in new:
        tol = max(3 * bin_hz, 3_000)
        m = next((x for x in into if abs(x.freq_hz - s.freq_hz) <= tol), None)
        if m is None:
            into.append(s)
            continue
        m.seen += 1
        m.spur, m.clock_hz = m.spur or s.spur, m.clock_hz or s.clock_hz
        if s.snr_db > m.snr_db:
            m.level_db, m.snr_db, m.width_hz = s.level_db, s.snr_db, s.width_hz


def scanned_band(start_hz: float, stop_hz: float, region: str) -> Band | None:
    """The band a range is, when it is (mostly) one: it sets the sweep's resolution."""
    return next(
        (
            b
            for b in region_bands(region)
            if b.mode
            and b.start_hz >= start_hz - 200_000
            and b.stop_hz <= stop_hz + 200_000
            and b.width_hz >= 0.5 * (stop_hz - start_hz)
        ),
        None,
    )


def learn_spurs(
    serial: str,
    start_hz: float = SWEEP_LIMITS_HZ[0],
    stop_hz: float = SWEEP_LIMITS_HZ[1],
    *,
    gain_db: float = 30.0,
    ppm: int = 0,
    min_snr_db: float = 6.0,
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
) -> tuple[Sweep, list[int]]:
    """The receiver's own signals: sweep with the antenna disconnected, so whatever shows up
    comes from the dongle and the computer (clock harmonics, USB noise). Two passes at
    ``SPUR_BIN_HZ``, and only lines in both count. (The hops' centres aren't filled in: they
    are 0.5% of the range, and a scan's hops fall elsewhere.)"""
    start_hz, stop_hz, cut = fit_range(start_hz, stop_hz, reach(serial))
    prog = Progress(note=cut)
    seen: list[list[int]] = []
    sw: Sweep | None = None
    for k in range(2):

        def hops(d: int, t: int, k: int = k) -> None:
            prog.phase, prog.done, prog.total = "sweep", k * t + d, 2 * t
            if on_progress is not None:
                on_progress(prog)

        sw = sweep(
            serial,
            start_hz,
            stop_hz,
            gain_db=gain_db,
            ppm=ppm,
            cancel=cancel,
            bin_hz=SPUR_BIN_HZ,
            fill_centres=False,
            on_progress=hops,
        )
        seen.append([round(f) for f in _lines(sw, min_snr_db)])
    assert sw is not None
    tol = spur_tolerance(sw.bin_hz)
    both = [f for f in seen[0] if any(abs(f - g) <= tol for g in seen[1])]
    return sw, both


def _lines(sw: Sweep, min_snr_db: float) -> list[float]:
    """Every local peak a margin above the floor, at its own bin (no band plan, no channels)."""
    excess = sw.db - _floor(sw, float(np.median(np.diff(sw.freqs))))
    peaks = (
        np.flatnonzero(
            (excess[1:-1] >= min_snr_db) & (sw.db[1:-1] >= sw.db[:-2]) & (sw.db[1:-1] >= sw.db[2:])
        )
        + 1
    )
    return [float(sw.freqs[i]) for i in peaks if not sw.in_gap(float(sw.freqs[i]))]


def band_range(band_id: str, region: str, tuner: Tuner | None = None) -> tuple[int, int]:
    """A band's own edges: the range a scan of the band says it covers. It sweeps past them
    (``band_sweep``) to find a station on an edge channel, and the sweep it keeps stops at
    them, so a token is told a band's scan as it is told any range
    (``bandplan.may_tell_range``): its kind of radio alone does for a band with no other
    listed kind within a signal's reach of it, such as broadcast FM, the airband or the 2 m
    band. Unlike its sweep, the edges aren't held to the tuner's limits, so that ``scan`` can
    say what it leaves out. ``tuner``: the receiver's own reach (by default an R820T's)."""
    b = _band_of(band_id, region, tuner)
    return b.start_hz, b.stop_hz


def band_sweep(band_id: str, region: str, tuner: Tuner | None = None) -> tuple[int, int]:
    """How far a sweep of a band reaches: its edges and half a channel past each, within the
    tuner's limits (``tuner``: the receiver's own reach, by default an R820T's), so that a
    station on an edge channel is swept whole and found (a peak needs the spectrum either
    side of it)."""
    b = _band_of(band_id, region, tuner)
    pad = int(channel_width(b) / 2)
    lo, hi = tuner.span if tuner is not None else SWEEP_LIMITS_HZ
    return max(min(b.start_hz, lo), b.start_hz - pad), min(max(b.stop_hz, hi), b.stop_hz + pad)


def _band_of(band_id: str, region: str, tuner: Tuner | None = None) -> Band:
    """The band ``band_id`` in ``region``, refused (ScanError) when there is none or the tuner
    (``tuner``, by default an R820T's) doesn't reach it at all."""
    b = region_band(band_id, region)
    if b is None:
        raise ScanError(
            f"no band {band_id!r} in {region_text(region)}: `{typed('radio bands')}` lists those "
            'there, and [radio] region in the stations file (e.g. region = "2") or '
            "Radio → My setup on the page sets the region"
        )
    fit_range(b.start_hz, b.stop_hz, tuner)  # refuses a band the tuner doesn't reach at all
    return b
