# SPDX-License-Identifier: Apache-2.0
"""Listening by hand, like a scanner radio or an SDR program: one receiver per dongle, tuned
through the API (``/api/v1/radio/hand``), its audio played on the page and never transcribed,
stored or exported.

The receiver rides on the dongle's shared ``rtl_sdr`` process (``sources/sdr.py``), so it sits
beside running stations and tunes anywhere in the band they leave it, at once. A frequency
outside that band, or another gain, moves the dongle, which needs it to itself: its stations
are paused when the user says so, and start again when listening ends.

The waterfall is computed only while the page watches. A scan checks every channel of its list
in one FFT per block (about four times a second) and stops on the strongest one that rises above
the noise, so a whole band of channels is covered at once instead of stepped through. A receiver
that nobody listens to and no page watches closes after a minute (battery).
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import threading
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from wavescribe.clock import clock_of, pause
from wavescribe.config import SdrDevice
from wavescribe.dsp import (
    BAD_MODE,
    DEFAULT_CHANNEL_HZ,
    MAX_CHANNEL_HZ,
    MIN_CHANNEL_HZ,
    MODES,
    OFF_CENTRE_HZ,
    check_tunable,
    frequency_hz,
    in_band,
    off_centre,
)
from wavescribe.dsp.activity import CLIPPING
from wavescribe.dsp.channel import NarrowbandDemodulator, make_demod
from wavescribe.dsp.rds import RdsDecoder
from wavescribe.dsp.wfm import WfmDemodulator
from wavescribe.log import event
from wavescribe.radio.bandplan import (
    HEAR_OPEN_DB,
    Band,
    centre_off,
    device_gain,
    given_gain,
    hear_squelch_db,
    kind_given,
    logged_where,
    lookup,
    mhz_text,
    one_path,
    privacy_of,
    takes_hf,
)
from wavescribe.radio.keeper import claiming, lift
from wavescribe.radio.service import LIVE_HOLDER, RadioError, require_listen, span_mhz
from wavescribe.radio.watch import OVERLOAD_SHOWN_S, overload_report
from wavescribe.radio.words import joined, receiver_name, sentence, squelch_said, them
from wavescribe.ready import tool_missing
from wavescribe.sources import SourceHealth

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.sources.sdr import RtlSdrDevice

log = logging.getLogger(__name__)

LIVE_FFT = 8192  # 293 Hz per bin at 2.4 MS/s: narrow channels show up on the waterfall
LIVE_SEGMENTS = 8  # FFTs averaged per spectrum
SPECTRUM_EVERY_S = 0.25
SPECTRUM_STALE_S = 2.0  # an older spectrum isn't sent: the receiver has stopped hearing
MAX_BINS = 1024  # what one spectrum sends to the page
IDLE_CLOSE_S = 60.0  # nobody listening, no page watching: close
REAP_EVERY_S = 5.0
SCAN_THRESHOLD_DB = 10.0  # a channel this far above the noise floor counts as active
SCAN_HOLD_S = 2.0  # stay on a channel this long after it goes quiet
WFM_WIDTH_HZ = 200_000


def live_id(device_id: str) -> str:
    """The audio id of a dongle's live receiver: ``/audio/live.<device>.pcm``. Station ids
    can't contain a dot, so it never collides with one."""
    return f"live.{device_id}"


@dataclass(frozen=True)
class Tuning:
    freq_hz: int
    mode: str = "wfm"
    squelch_db: float | None = None  # narrowband: a fixed level (dBFS); None: automatic
    channel_hz: float | None = None  # narrowband channel width; None: the mode's default
    deemphasis_us: float = 50.0

    @property
    def width_hz(self) -> float:
        if self.mode == "wfm":
            return WFM_WIDTH_HZ
        return float(self.channel_hz or DEFAULT_CHANNEL_HZ[self.mode])


@dataclass
class Scan:
    freqs: list[int]
    mode: str
    channel_hz: float | None
    threshold_db: float = SCAN_THRESHOLD_DB
    hold_s: float = SCAN_HOLD_S
    locked_out: set[int] = field(default_factory=set)
    holding: int | None = None
    quiet_since: float | None = None
    hits: dict[int, int] = field(default_factory=dict)
    levels: dict[int, float] = field(default_factory=dict)  # dB above the noise, last block
    started: float = field(default_factory=time.time)
    skipped: int = 0  # channels asked for that the receiver's window doesn't hold
    # Held while a step chooses a channel and while channels are left out (``drop``): one left
    # out is never chosen after.
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def width_hz(self) -> float:
        """How wide each channel's level is read (and how near a spur locks one out)."""
        return self.channel_hz or DEFAULT_CHANNEL_HZ.get(self.mode, 12_500)

    def lock_out(self, freq_hz: float, on: bool = True) -> int | None:
        """Skip (or stop skipping) the channel nearest ``freq_hz``: a spur, a busy data link.
        Returns that channel; None when ``drop`` has just left none."""
        with self.lock:
            if not self.freqs:
                return None
            f = min(self.freqs, key=lambda x: abs(x - freq_hz))
            (self.locked_out.add if on else self.locked_out.discard)(f)
            if on and self.holding == f:
                self.holding, self.quiet_since = None, None
        return f

    def drop(self, gone: Callable[[int], bool]) -> bool:
        """Leave out the channels ``gone`` names (listening to their kind was taken back), at
        once: the scan never stops on one again, and forgets what it heard there. One it holds
        is let go; its receiver stays where it is until the scan moves on, or whoever took the
        kind back stops it. Whether any was left out."""
        with self.lock:
            kept = [f for f in self.freqs if not gone(f)]
            if len(kept) == len(self.freqs):
                return False
            self.freqs, self.locked_out = kept, self.locked_out & set(kept)
            self.hits = {f: n for f, n in self.hits.items() if f in kept}
            if self.holding not in kept:
                self.holding, self.quiet_since = None, None
        return True

    def to_dict(self, now: float) -> dict[str, Any]:
        # Copied first (in C, at once): the dongle's thread adds to them meanwhile.
        hits, levels = list(self.hits.items()), list(self.levels.items())
        return {
            "freqs_mhz": [f / 1e6 for f in self.freqs],
            "mode": self.mode,
            "threshold_db": self.threshold_db,
            "hold_s": self.hold_s,
            "holding_mhz": self.holding / 1e6 if self.holding else None,
            "locked_out_mhz": [f / 1e6 for f in sorted(self.locked_out)],
            "hits": {f"{f / 1e6:.5f}": n for f, n in hits},
            "levels": {f"{f / 1e6:.5f}": round(v, 1) for f, v in levels},
            "seconds": round(now - self.started),
        }


VOICE_MODES = ("nfm", "am")  # what a scan by hand stops on


@dataclass(frozen=True)
class ScanAsk:
    """A scan of channels as it is asked for (``freqs_mhz``, ``mode``, ``channel_khz``,
    ``threshold_db``, ``hold_s``), checked: the hand tuner's and the ear's alike."""

    freqs: tuple[int, ...]  # lowest first, each once
    mode: str
    channel_hz: float | None
    threshold_db: float = SCAN_THRESHOLD_DB
    hold_s: float = SCAN_HOLD_S

    @classmethod
    def of(cls, raw: dict[str, Any], modes: tuple[str, ...] = VOICE_MODES) -> ScanAsk:
        """``raw`` checked; LiveError with a code (``bad_frequency``, ``bad_mode``,
        ``bad_channel``) for what can't be scanned."""
        try:
            freqs = sorted({frequency_hz(f) for f in raw.get("freqs_mhz") or []})
        except (TypeError, ValueError) as e:
            raise LiveError(sentence(f"the channels to scan, in MHz: {e}"), "bad_frequency") from e
        mode = str(raw.get("mode") or "nfm")
        if mode not in modes:
            said = (
                "A scan stops on voice channels: choose NFM or AM."
                if modes == VOICE_MODES
                else sentence(BAD_MODE)
            )
            raise LiveError(said, "bad_mode")
        try:
            channel = None if mode == "wfm" else _channel_hz(raw)
        except LiveError as e:
            raise LiveError(str(e), "bad_channel") from e
        return cls(
            tuple(freqs),
            mode,
            channel,
            threshold_db=float(raw.get("threshold_db") or SCAN_THRESHOLD_DB),
            hold_s=float(raw.get("hold_s") or SCAN_HOLD_S),
        )

    def tuning(self, freq_hz: int) -> Tuning:
        """How a channel of the scan is heard."""
        return Tuning(freq_hz, self.mode, channel_hz=self.channel_hz)

    def inside(self, cfg: SdrDevice) -> list[int]:
        """The channels a receiver tuned as ``cfg`` hears: in its window, off its centre, or
        the scan would stop there for good, and on its centre's side of an upconverter's
        switch."""
        from wavescribe.sources.sdr import reach

        switch = reach(cfg.serial).switch_hz
        return [
            f
            for f in self.freqs
            if in_band(f, cfg.center_hz, cfg.sample_rate, self.mode)
            and off_centre(f, cfg.center_hz, self.mode, self.channel_hz)
            and one_path(switch, f, cfg.center_hz)
        ]

    def start(
        self,
        device_id: str,
        cfg: SdrDevice,
        *,
        check: Callable[[int], None],
        spurs: Iterable[int],
        started: float,
        then: str = "",
    ) -> Scan:
        """The scan on receiver ``device_id`` tuned as ``cfg``, over the channels it hears
        (``inside``; the others are counted in ``skipped``): each one's privacy class goes
        through ``check`` (which remembers a class once it is confirmed), and one on a spur of
        the receiver's is locked out. LiveError ``band`` when it hears none of them, naming its
        window (and ``then``, what to do)."""
        inside = self.inside(cfg)
        if not inside:
            name = receiver_name(device_id)
            raise LiveError(
                f"None of those channels is in what receiver {name} hears now "
                f"({window_mhz(cfg)} MHz){then}.",
                "band",
            )
        for f in inside:
            check(f)
        scan = Scan(
            inside,
            self.mode,
            self.channel_hz,
            threshold_db=self.threshold_db,
            hold_s=self.hold_s,
            skipped=len(self.freqs) - len(inside),
            started=started,
        )
        spurs = set(spurs)
        scan.locked_out = {f for f in inside if any(abs(f - s) <= scan.width_hz / 2 for s in spurs)}
        return scan


def kind_of(freq_hz: int, region: str, width_hz: float | None = None) -> str:
    """The kind of radio a scan's channel is confirmed as (private where no band says)."""
    band = lookup(freq_hz, region, width_hz)
    return band.privacy if band else "private"


def window_mhz(cfg: SdrDevice) -> str:
    """What a receiver tuned as ``cfg`` takes in, in words: "444.800 to 447.200"."""
    lo = (cfg.center_hz - cfg.sample_rate / 2) / 1e6
    hi = (cfg.center_hz + cfg.sample_rate / 2) / 1e6
    return f"{lo:.3f} to {hi:.3f}"


class LiveReceiver:
    """A consumer of one dongle's IQ, like a station's channel, but retuned in place and with
    its audio going only to the page's player."""

    def __init__(self, device: RtlSdrDevice, tuning: Tuning, on_audio: Any) -> None:
        self.device = device
        self.clock = clock_of(device)  # the dongle's, which is the app's
        self.station_id = live_id(device.config.id)  # the device logs levels per consumer
        self.health = SourceHealth()
        self.tuning = tuning
        self.scan: Scan | None = None
        self._applied: Tuning | None = None
        self._demod: WfmDemodulator | NarrowbandDemodulator | None = None
        self._rds: RdsDecoder | None = None
        self._on_audio = on_audio
        self._power: np.ndarray | None = None  # the band's power, LIVE_FFT bins, linear
        self._power_t = 0.0
        self.overloaded_at: float | None = None  # when the converter last clipped hard
        self._next_spectrum = 0.0
        # Watching, the next spectrum, idleness and the scanner's hold go by time.monotonic: a
        # clock set back must not keep a receiver nobody watches from its stations.
        self.watched_until = 0.0
        self.last_seen = self.clock.monotonic()
        self.closed = False
        self.error: str | None = None  # why it stopped, when the device dropped it
        self.started = self.clock()

    # Called on the device thread.

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        if self.closed:
            return
        try:
            self._receive(iq, t_end, first)
        except Exception as e:
            # The device logs it and drops this receiver. The page is told why, and tuning
            # again opens a new one (LiveService.tune).
            self.error = str(e) or type(e).__name__
            raise

    def _receive(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        h = self.health
        h.connected, h.last_data_at = True, t_end  # before the spectrum, which says it's live
        now, tick = self.clock(), self.clock.monotonic()
        if self.scan is not None or (tick < self.watched_until and tick >= self._next_spectrum):
            self._next_spectrum = tick + SPECTRUM_EVERY_S
            self._power = band_power(iq)
            self._power_t = now
            if self.scan is not None:
                self._scan_step(self._power, tick)
        want = self.tuning
        if first or self._demod is None or want != self._applied:
            self._build(want)
        assert self._demod is not None
        audio = self._demod(iq)
        h.signal_db = self._demod.power_db
        h.clipped = self.device.clipped
        if (h.clipped or 0.0) >= CLIPPING:  # a transmitter close by: Listen says what to do
            self.overloaded_at = now
        if isinstance(self._demod, NarrowbandDemodulator):
            h.squelch_open = self._demod.open
        if self._rds is not None and self._rds.info.groups:
            h.rds = self._rds.info.to_dict()
        if len(audio):
            self._on_audio(audio)

    def _disconnected(self, reconnects: int) -> None:
        self.health.connected = False
        self.health.reconnects = reconnects

    def _build(self, t: Tuning) -> None:
        demod = demodulator(self.device.config, t)
        if isinstance(demod, WfmDemodulator):
            # A new station has a new name: RDS starts over after a retune.
            same = self._applied is not None and self._applied.freq_hz == t.freq_hz
            if self._rds is None or not same:
                self._rds = RdsDecoder()
                self.health.rds = None
            demod.on_mpx = self._rds
        else:
            self._rds = None
            self.health.rds = None
        self._demod, self._applied = demod, t

    def _scan_step(self, power: np.ndarray, now: float) -> None:  # now: self.clock.monotonic()
        scan = self.scan
        if scan is None:
            return
        with scan.lock:
            self._scan_locked(scan, power, now)

    def _scan_locked(self, scan: Scan, power: np.ndarray, now: float) -> None:
        cfg = self.device.config
        noise = float(np.median(power)) + 1e-20
        width = scan.width_hz
        levels: dict[int, float] = {}
        for f in scan.freqs:
            if abs(f - cfg.center_hz) >= cfg.sample_rate / 2:
                continue  # off the window (the receiver moved): no level, rather than an edge's
            lo, hi = bin_range(f - width / 2, f + width / 2, cfg.center_hz, cfg.sample_rate)
            levels[f] = 10 * np.log10(float(power[lo:hi].mean()) / noise)
        scan.levels = levels
        if scan.holding is not None:
            open_now = isinstance(self._demod, NarrowbandDemodulator) and self._demod.open
            active = open_now or levels.get(scan.holding, -99) >= scan.threshold_db - 3
            if active:
                scan.quiet_since = None
                return
            if scan.quiet_since is None:
                scan.quiet_since = now
                return
            if now - scan.quiet_since < scan.hold_s:
                return
            scan.holding, scan.quiet_since = None, None
        busy = {
            f: v for f, v in levels.items() if v >= scan.threshold_db and f not in scan.locked_out
        }
        if not busy:
            return
        f = max(busy, key=lambda k: busy[k])
        scan.holding, scan.quiet_since = f, None
        scan.hits[f] = scan.hits.get(f, 0) + 1
        self.tuning = dataclasses.replace(
            self.tuning, freq_hz=f, mode=scan.mode, channel_hz=scan.channel_hz
        )

    # Called from the page's threads.

    def spectrum(self, lo_hz: float | None = None, hi_hz: float | None = None) -> dict | None:
        """The band's power between ``lo_hz`` and ``hi_hz`` (default: all of it), in at most
        MAX_BINS bins; each bin keeps the strongest of the FFT bins it covers, so a narrow
        signal stays visible when zoomed out. None when there is no recent one: a picture that
        no longer changes would pass for a quiet band."""
        power = self._power
        if power is None or self.clock() - self._power_t > SPECTRUM_STALE_S:
            return None
        cfg = self.device.config
        start, stop = cfg.center_hz - cfg.sample_rate / 2, cfg.center_hz + cfg.sample_rate / 2
        lo_hz = max(start, lo_hz if lo_hz is not None else start)
        hi_hz = min(stop, hi_hz if hi_hz is not None else stop)
        lo, hi = bin_range(lo_hz, hi_hz, cfg.center_hz, cfg.sample_rate)
        part = power[lo:hi]
        if len(part) == 0:
            return None
        group = max(1, -(-len(part) // MAX_BINS))
        usable = len(part) - len(part) % group
        if usable == 0:
            usable, group = len(part), 1
        merged = part[:usable].reshape(-1, group).max(axis=1)
        db = 10 * np.log10(merged + 1e-20)
        bin_hz = cfg.sample_rate / LIVE_FFT
        return {
            "t": round(self._power_t, 2),
            "start_hz": round(start + lo * bin_hz),
            "stop_hz": round(start + (lo + usable) * bin_hz),
            "noise_db": round(float(10 * np.log10(np.median(power) + 1e-20)), 1),
            "db": [round(float(x), 1) for x in db],
        }

    def close(self) -> None:
        self.closed = True
        self.health.connected = False
        self.device.detach(self)  # type: ignore[arg-type]


def demodulator(cfg: SdrDevice, t: Tuning) -> WfmDemodulator | NarrowbandDemodulator:
    """The demodulator for ``t`` on a dongle set up as ``cfg``; ValueError if they don't fit."""
    return make_demod(
        cfg.sample_rate,
        t.freq_hz - cfg.center_hz,
        t.mode,
        deemphasis_us=t.deemphasis_us,
        channel_hz=t.channel_hz,
        squelch_db=t.squelch_db,
    )


def band_channel_hz(band: Band | None, mode: str) -> float | None:
    """The band plan's channel width for a narrowband mode, if it is one such a channel can
    have. The raster of a broadcast band (100 or 200 kHz) says nothing about an NFM or AM signal
    someone listens for inside it: that gets the mode's default width."""
    if band is None or mode == "wfm":
        return None
    width = band.channel_hz or band.step_hz
    return width if width and MIN_CHANNEL_HZ <= width <= MAX_CHANNEL_HZ else None


def _channel_hz(raw: dict[str, Any]) -> float | None:
    """The channel width asked for, checked here: a bad one would fail on the dongle's thread."""
    channel = raw.get("channel_khz")
    if channel in (None, ""):
        return None
    try:
        hz = float(channel) * 1e3
    except (TypeError, ValueError):
        hz = -1.0
    if not MIN_CHANNEL_HZ <= hz <= MAX_CHANNEL_HZ:
        raise LiveError(
            f"A channel is {MIN_CHANNEL_HZ / 1e3:g} to {MAX_CHANNEL_HZ / 1e3:g} kHz "
            "wide, e.g. 12.5 or 25."
        )
    return hz


def band_power(iq: np.ndarray) -> np.ndarray:
    """Average power per frequency across the block, LIVE_FFT bins, centre in the middle."""
    n = LIVE_FFT
    count = len(iq) // n
    if count == 0:
        iq = np.pad(iq, (0, n - len(iq)))
        count = 1
    picks = np.linspace(0, count - 1, min(LIVE_SEGMENTS, count)).astype(int)
    window = np.hanning(n).astype(np.float32)
    acc = np.zeros(n, dtype=np.float64)
    for k in picks:
        acc += np.abs(np.fft.fft(iq[k * n : (k + 1) * n] * window)) ** 2
    return np.fft.fftshift(acc / len(picks)) / float(window.sum()) ** 2


def bin_range(lo_hz: float, hi_hz: float, center_hz: float, rate: int) -> tuple[int, int]:
    def k(hz: float) -> int:
        return int(np.clip(round((hz - center_hz + rate / 2) * LIVE_FFT / rate), 0, LIVE_FFT))

    return k(lo_hz), max(k(lo_hz) + 1, k(hi_hz))


class LiveError(RadioError):
    """What the page asked for can't be done; ``code`` tells the page what to offer."""


class LiveService:
    """The live receivers of a ``wavescribe serve`` session, one per dongle at most."""

    def __init__(self, app: App) -> None:
        self.app = app
        self._clock = clock_of(app)
        self._rx: dict[str, LiveReceiver] = {}
        self._paused: dict[str, dict[str, Any]] = {}  # device id -> what was paused for it
        self._acks: dict[str, set[str]] = {}  # device id -> privacy classes acknowledged
        # device id -> the page view it was last tuned from ("find" or "listen"), when it said
        self._views: dict[str, str] = {}
        self._lock = threading.RLock()
        self._reaper: threading.Thread | None = None

    def is_open(self, device_id: str) -> bool:
        return device_id in self._rx

    def open_ids(self) -> list[str]:
        return list(self._rx)

    def tuned(self, device_id: str) -> dict[str, Any]:
        """How the receiver is tuned, as ``tune`` takes it: to tune it so again on resume."""
        rx = self._rx[device_id]
        t = rx.tuning
        return {
            "mhz": t.freq_hz / 1e6,
            "mode": t.mode,
            "squelch_db": t.squelch_db,
            "channel_khz": t.channel_hz / 1e3 if t.channel_hz else None,
            # What was given there (``bandplan.given_gain``): none below 30 MHz takes the
            # band's gain again on resume.
            "gain_db": given_gain(rx.device.config),
            "from": self._views.get(device_id),
            "acknowledge": True,
        }

    def carry(self, device_id: str, paused: dict[str, Any]) -> None:
        """What the receiver had stopped when it was tuned by hand, to start again when
        listening there ends (after resume tunes it again)."""
        with self._lock:
            self._paused[device_id] = paused

    def centre(self, device_id: str) -> int | None:
        """Where the dongle is tuned for its hand-tuned receiver, if one is open."""
        rx = self._rx.get(device_id)
        return rx.device.config.center_hz if rx is not None else None

    def paused_ids(self, device_id: str) -> list[str]:
        """The stations paused while the receiver is tuned by hand, which start again after."""
        return list((self._paused.get(device_id) or {}).get("stations", []))

    def holds(self, device_id: str) -> str | None:
        """Why a station can't start on this dongle now, or None."""
        rx = self._rx.get(device_id)
        d = self._config(device_id, missing_ok=True)
        if rx is None or d is None or rx.device.config == d:
            return None
        mhz, name = mhz_text(rx.tuning.freq_hz / 1e6), receiver_name(device_id)
        return f"Receiver {name} is tuned by hand to {mhz} MHz: let it go on Radio first."

    def tune(
        self, device_id: str, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """Open the dongle's live receiver, or retune it. ``from`` says which page view tunes
        it ("find" or "listen"), for messages that tell the user where to let it go. ``kinds``:
        the kinds of radio the caller may be given (None: every kind), for what its refusal and
        its answer name as running there (``state``)."""
        if self.app.paused_since is not None:
            raise LiveError("Listening is paused: resume it to listen here.", "paused")
        d = self._config(device_id)
        view = raw.get("from")
        if view not in (None, "find", "listen"):
            raise LiveError("'from' is the view that tunes the receiver: find or listen.")
        region, _ = self.app.radio.region()
        from wavescribe.sources.sdr import reach

        try:
            freq = frequency_hz(raw.get("mhz"))
        except ValueError as e:
            raise LiveError(sentence(str(e)), "bad_frequency") from e
        try:  # its own tuner's reach, once known
            check_tunable(freq, reach(d.serial), f"Receiver {receiver_name(d.id)}")
        except ValueError as e:
            raise LiveError(sentence(str(e)), "not_reached") from e
        band = lookup(freq, region)
        mode = str(raw.get("mode") or (band.mode if band and band.mode else "nfm"))
        if mode not in MODES:
            raise LiveError(sentence(BAD_MODE), "bad_mode")
        squelch = raw.get("squelch_db")
        try:
            squelch_db = float(squelch) if squelch not in (None, "") else None
        except (TypeError, ValueError) as e:
            raise LiveError("The squelch is a level in dB, e.g. -40.") from e
        if "squelch_db" not in raw:  # not chosen: the band's own, as Hear it's
            squelch_db = hear_squelch_db(band, mode)
        channel_hz = None if mode == "wfm" else _channel_hz(raw) or band_channel_hz(band, mode)
        tuning = Tuning(freq, mode, squelch_db=squelch_db, channel_hz=channel_hz)
        self._check_ack(d.id, freq, mode, region, bool(raw.get("acknowledge")), tuning.width_hz)
        gain, pause = raw.get("gain_db"), bool(raw.get("pause"))
        claimed = False
        try:
            while True:
                # A tuning that moves the dongle takes the receiver from its stations: it is
                # claimed first, outside the hand tuner's lock, so that waiting for the keeper holds
                # up no other receiver's tuning. Inside the window, nothing is claimed.
                held = claiming(self.app, d.id, "the hand tuner")
                with held if claimed else contextlib.nullcontext(), self._lock:
                    if self._tune(d, tuning, gain, pause, view, claimed=claimed, kinds=kinds):
                        break
                claimed = True
        except Exception:
            if claimed:  # the claim is over: what a failed reopen stopped there goes back
                with self._lock:
                    gone = d.id not in self._rx
                    paused = self._paused.pop(d.id, None) if gone else None
                if gone:
                    self.app.radio._resume(paused)
            raise
        lift(self.app, d.id)  # the person's use of it: a cover they moved it off may be asked again
        self._start_reaper()
        return self.state(d.id, kinds=kinds)

    def _tune(
        self,
        d: SdrDevice,
        tuning: Tuning,
        gain: Any,
        pause: bool,
        view: str | None,
        *,
        claimed: bool,
        kinds: Collection[str] | None = None,
    ) -> bool:
        """Tune the dongle's receiver so, under the lock. False, with nothing done, when that
        moves the dongle and the receiver isn't claimed yet."""
        self._refuse_while_scanning(d.id)
        rx = self._rx.get(d.id)
        dev_cfg = self._current_config(d)
        freq, mode, channel_hz = tuning.freq_hz, tuning.mode, tuning.channel_hz
        try:
            want_gain = float(gain) if gain not in (None, "") else dev_cfg.gain_db
        except (TypeError, ValueError) as e:
            raise LiveError("The gain is a number in dB, e.g. 30.") from e
        if not 0 < want_gain <= 60:  # rtl_sdr takes 0 as automatic gain: never wanted here
            raise LiveError("The gain is a number of dB above 0, e.g. 30.")
        from wavescribe.sources.sdr import reach

        switch = reach(d.serial).switch_hz  # a window takes in one side of it
        fits = (
            in_band(freq, dev_cfg.center_hz, dev_cfg.sample_rate, mode)
            and off_centre(freq, dev_cfg.center_hz, mode, channel_hz)
            and one_path(switch, freq, dev_cfg.center_hz)
        )
        centre = dev_cfg.center_hz if fits else centre_off(freq, OFF_CENTRE_HZ[mode], switch)
        cfg = dataclasses.replace(dev_cfg, center_hz=round(centre))
        if gain not in (None, ""):  # given: below 30 MHz its own there, else the receiver's
            field = "hf_gain_db" if takes_hf(cfg) else "gain_db"
            cfg = dataclasses.replace(cfg, **{field: want_gain})
        try:
            # Built here once, where the page gets the reason. The receiver builds its own
            # on the dongle's thread, and a failure there could only detach it.
            demodulator(cfg, tuning)
        except ValueError as e:
            raise LiveError(sentence(f"can't listen to that: {e}")) from e
        if cfg == dev_cfg:
            if rx is not None and not rx.closed:  # closed: the device dropped it
                rx.scan = None  # a frequency chosen by hand ends a scan
                rx.tuning = tuning
            else:
                self._open(d, dev_cfg, tuning)
        elif not claimed:
            return False
        else:
            self._move(d, cfg, tuning, pause, kinds=kinds)
        if view is not None:
            self._views[d.id] = view
        return True

    def close(self, device_id: str, *, resume: bool = True) -> dict[str, Any] | None:
        """Stop listening: the dongle goes back to its stations, which start again if they
        were paused for it, with any kept station that waited for the receiver meanwhile
        (with ``resume=False``, what was paused is returned instead)."""
        from wavescribe.sources import sdr

        with self._lock:
            rx = self._rx.pop(device_id, None)
            paused = self._paused.pop(device_id, None)
            self._acks.pop(device_id, None)
            self._views.pop(device_id, None)
            if rx is not None:
                rx.close()
                self.app.hub.tap(rx.station_id).close()
                d = self._config(device_id, missing_ok=True)
                if d is not None and rx.device.config != d:
                    deadline = self._clock() + 5
                    while not sdr.forget_device(d.serial) and self._clock() < deadline:
                        self._clock.sleep(0.05)
                event(log, "live_close", device=device_id, s=round(self._clock() - rx.started))
        if resume:  # also when it was already gone: what waited for the receiver starts
            self.app.radio._resume(paused)
            return None
        return paused

    def close_all(self, *, resume: bool = True) -> None:
        """Stop listening on every receiver; ``resume=False`` (the app ends): nothing that was
        paused for them starts again."""
        for device_id in list(self._rx):
            self.close(device_id, resume=resume)

    def state(
        self,
        device_id: str,
        *,
        lo_mhz: Any = None,
        hi_mhz: Any = None,
        watch: bool = False,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """The hand tuner on a receiver. ``kinds``: the kinds of radio the caller may be given
        (None: every kind): ``holders`` names what runs there as the radio view's ``busy``
        does, and ``paused`` only stations of those kinds."""
        d = self._config(device_id)
        rx = self._rx.get(d.id)
        cfg = rx.device.config if rx else self._current_config(d)
        out: dict[str, Any] = {
            "id": d.id,
            "device": d.id,
            "open": rx is not None,
            "center_mhz": cfg.center_hz / 1e6,
            "span_mhz": span_mhz(cfg),
            # as it runs there: a step down while it overloads included (``gain_now``)
            "gain_db": rx.device.gain_now()[0] if rx else device_gain(cfg)[0],
            "holders": self._holders(d.id, kinds),
            "paused": self._names((self._paused.get(d.id) or {}).get("stations", []), kinds),
        }
        if rx is None:
            return out
        if watch:
            rx.watched_until = self._clock.monotonic() + 3.0
            rx.last_seen = self._clock.monotonic()
        region, _ = self.app.radio.region()
        t, h = rx.tuning, rx.health
        band = lookup(t.freq_hz, region, t.width_hz)  # its class, as wide as it's heard
        lo = float(lo_mhz) * 1e6 if lo_mhz not in (None, "") else None
        hi = float(hi_mhz) * 1e6 if hi_mhz not in (None, "") else None
        out.update(
            {
                "mhz": t.freq_hz / 1e6,
                "mode": t.mode,
                "squelch_db": t.squelch_db,
                "channel_khz": t.width_hz / 1e3,
                "signal_db": _r(h.signal_db) if h.connected else None,
                "squelch_open": h.squelch_open if t.mode != "wfm" else None,
                **squelch_said(t.mode != "wfm", h.squelch_open if h.connected else None),
                "connected": h.connected,
                "reconnects": h.reconnects,
                "clipped": h.clipped,
                "overload": self._overload(rx),
                "error": rx.error,
                "rds": h.rds if t.mode == "wfm" else None,
                # Tunable as the receivers here reach it (this one is tuned there).
                "band": band.to_dict(self.app.radio.reaches()) if band else None,
                "note": band.note if band else None,  # where voice is single sideband
                "privacy": band.privacy if band else "private",
                "scan": rx.scan.to_dict(self._clock()) if rx.scan else None,
                "audio": rx.station_id,
                "listeners": self.app.hub.tap(rx.station_id).listeners,
                "spectrum": rx.spectrum(lo, hi) if watch else None,
            }
        )
        return out

    @staticmethod
    def _overload(rx: LiveReceiver) -> dict[str, object] | None:
        """The receiver's last overload, as a watch's status gives it (``overload_report``),
        while its converter clips hard and for ``OVERLOAD_SHOWN_S`` after; the channel on top
        isn't known here, so ``freq_hz`` is None."""
        at = rx.overloaded_at
        if at is None or rx.clock() - at > OVERLOAD_SHOWN_S:
            return None
        return overload_report(at, None, f"Receiver {receiver_name(rx.device.config.id)}")

    def start_scan(self, device_id: str, raw: dict[str, Any]) -> dict[str, Any]:
        """Scan a list of channels in the band the dongle hears now, stopping on activity."""
        d = self._config(device_id)
        rx = self._rx.get(d.id)
        if rx is None or rx.closed:
            raise LiveError("Tune the receiver first: the scan uses the band it hears.", "closed")
        region, _ = self.app.radio.region()
        ask = ScanAsk.of(raw)
        ack = bool(raw.get("acknowledge"))
        rx.scan = ask.start(  # once per privacy class: the answer is remembered
            d.id,
            rx.device.config,
            then=": tune near them first",
            check=lambda f: self._check_ack(d.id, f, ask.mode, region, ack),
            spurs=self.app.radio.catalog.spurs(d.serial),
            started=self._clock(),
        )
        event(log, "live_scan", device=d.id, channels=len(rx.scan.freqs), skipped=rx.scan.skipped)
        return self.state(d.id)

    def stop_scan(self, device_id: str) -> dict[str, Any]:
        rx = self._rx.get(device_id)
        if rx is not None:
            rx.scan = None
        return self.state(device_id)

    def leave_out(self, kind: str) -> tuple[list[str], list[str]]:
        """Listening to ``kind`` taken back: what was confirmed of it is forgotten, and each
        scan's channels of it are left out at once, so none stops on one again
        (``Scan.drop``). The receivers whose scans go on with their other channels, and those
        whose scans had none left and stopped, each staying on the channel it is on."""
        region, _ = self.app.radio.region()
        narrowed: list[str] = []
        stopped: list[str] = []
        with self._lock:
            for acks in self._acks.values():
                acks.discard(kind)
            for device_id, rx in self._rx.items():
                scan = rx.scan
                if scan is None or not scan.drop(lambda f: kind_of(f, region) == kind):
                    continue
                if scan.freqs:
                    narrowed.append(device_id)
                else:
                    rx.scan = None
                    stopped.append(device_id)
        for device_id in stopped:
            event(log, "live_scan_off", device=device_id, why="taken_back")
        return narrowed, stopped

    def lock_out(self, device_id: str, mhz: Any, on: bool = True) -> dict[str, Any]:
        """Skip (or stop skipping) a channel in the running scan: a spur, a busy data link."""
        rx = self._rx.get(device_id)
        scan = rx.scan if rx is not None else None
        if scan is None or scan.lock_out(float(mhz) * 1e6, on) is None:
            raise LiveError(f"No scan is running on receiver {receiver_name(device_id)}.", "closed")
        return self.state(device_id)

    def make_station(
        self, device_id: str, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """Add what is tuned as a station (listened to, transcribed, or also translated), as a
        tune adds one on the air (``RadioService.tune``): the receiver is let go once the
        station is made, and stays tuned by hand while the page asks about a retune. ``kinds``:
        the kinds of radio the caller may be given (None: every kind), as ``tune`` takes them."""
        rx = self._rx.get(device_id)
        if rx is None:
            raise LiveError(f"Nothing is tuned on receiver {receiver_name(device_id)}.", "closed")
        t = rx.tuning
        tune: dict[str, Any] = {
            "device": device_id,
            "mhz": t.freq_hz / 1e6,
            "mode": t.mode,
            "retune": bool(raw.get("retune")),
            # languages: those language "auto" may be, as /radio/tune takes them; acknowledge
            # only as the caller gives it: tuned here, its kind is confirmed already, and making
            # the station never confirms one (a station made wider may be of another kind)
            **{k: raw[k] for k in ("name", "language", "languages", "acknowledge") if raw.get(k)},
        }
        if isinstance(raw.get("translate_to"), list):  # none included: the home's otherwise
            tune["translate_to"] = raw["translate_to"]
        if t.squelch_db not in (None, HEAR_OPEN_DB):  # open is for listening: hiss isn't words
            tune["squelch_db"] = t.squelch_db
        does = raw.get("does", "translate")
        if does == "listen":
            tune["transcribe"] = False
        elif does == "transcribe":
            tune["translate"] = False
        # The receiver takes only a gain the person gave (``given_gain``: in the hand tuner or
        # saved earlier), never a step down it took by itself: that is the open dongle's.
        return self.app.radio.tune(tune, kinds=kinds, gain_db=given_gain(rx.device.config))

    # -- internals ------------------------------------------------------------------------

    def _config(self, device_id: str, missing_ok: bool = False) -> SdrDevice:
        d = next((x for x in self.app.config.devices if x.id == device_id), None)
        if d is None and not missing_ok:
            raise LiveError(f"There is no receiver {device_id!r}.")
        return d  # type: ignore[return-value]

    def _names(self, station_ids: list[str], kinds: Collection[str] | None = None) -> list[str]:
        """Stations as the user knows them: by name; only those of ``kinds`` (None: every kind;
        a station gone counts as private)."""
        by_id = {s.id: s for s in self.app.config.stations}
        return [
            by_id[sid].name if sid in by_id else sid
            for sid in station_ids
            if kind_given(kinds, getattr(by_id.get(sid), "privacy", None))
        ]

    def _current_config(self, d: SdrDevice) -> SdrDevice:
        from wavescribe.sources import sdr

        rx = self._rx.get(d.id)
        if rx is not None:
            return rx.device.config
        dev = sdr.find_device(d.serial)
        return dev.config if dev is not None and dev._snapshot() else d

    def _holders(self, device_id: str, kinds: Collection[str] | None = None) -> list[str]:
        rx = next((r for r in self.app.radio.receivers(kinds=kinds) if r["id"] == device_id), None)
        return [h for h in (rx["busy"] if rx else []) if h != LIVE_HOLDER]

    def _check_ack(
        self,
        device_id: str,
        freq: int,
        mode: str,
        region: str,
        ack: bool,
        width_hz: float | None = None,
    ) -> None:
        privacy = kind_of(freq, region, width_hz)
        known = self._acks.setdefault(device_id, set())
        # Once per kind, kept for the kind (radio/confirmations.py).
        require_listen(freq, mode, region, ack, width_hz, LiveError)
        if ack:
            self.app.confirm_listen(privacy, "page")
        known.add(privacy)

    def _refuse_while_scanning(self, device_id: str) -> None:
        """Refused while a scan or a look around has the receiver, or it is set aside."""
        from wavescribe.radio.keeper import SET_ASIDE
        from wavescribe.sources.sdr import aside_words

        if self.app.keeper.held_by(device_id) == SET_ASIDE:
            raise LiveError(
                f"{aside_words(receiver_name(device_id))} Use it again first.", "set_aside"
            )
        if self.app.radio.scanning(device_id):
            raise LiveError(
                f"Receiver {receiver_name(device_id)} is scanning the band: wait for "
                "it, or stop the scan.",
                "scanning",
            )
        if self.app.radio.holding(device_id) is not None:
            raise LiveError(
                f"Receiver {receiver_name(device_id)} is looking around: wait for "
                "the look, or stop it.",
                "looking",
            )

    def _on_audio(self, sid: str):
        tap = self.app.hub.tap(sid)
        return tap.feed

    def _open(self, d: SdrDevice, cfg: SdrDevice, tuning: Tuning) -> None:
        from wavescribe.sources import sdr

        try:
            device = sdr.shared_device(cfg)
        except ValueError as e:
            raise LiveError(sentence(str(e))) from e
        if not device.available:
            raise LiveError(sentence(tool_missing("rtl_sdr")), "tools")
        rx = LiveReceiver(device, tuning, self._on_audio(live_id(d.id)))
        device.attach(rx)  # type: ignore[arg-type]
        self._rx[d.id] = rx
        privacy = privacy_of(tuning.freq_hz, self.app.radio.region()[0], tuning.width_hz)
        # The centre too: it sits a fixed offset from the frequency, so it says where as well.
        event(
            log,
            "live_open",
            device=d.id,
            mode=tuning.mode,
            gain_db=device.gain_now()[0],
            privacy=privacy,
            **logged_where(privacy, mhz=tuning.freq_hz / 1e6, center_mhz=cfg.center_hz / 1e6),
        )

    def _move(
        self,
        d: SdrDevice,
        cfg: SdrDevice,
        tuning: Tuning,
        pause: bool,
        *,
        kinds: Collection[str] | None = None,
    ) -> None:
        """Reopen the dongle with another centre or gain; it needs it to itself. The caller
        holds the receiver's claim, so no kept station starts there between this look at what
        runs there and the reopen. The refusal names what runs as ``state(kinds=kinds)``."""
        from wavescribe.sources import sdr

        holders = self._holders(d.id)
        if holders and not pause:
            told = self._holders(d.id, kinds)
            raise LiveError(
                f"Receiver {receiver_name(d.id)} is running {joined(told)}. That frequency or "
                f"gain needs the receiver to itself: pause {them(told)} while you listen, or "
                "use another receiver.",
                "busy",
                holders=told,
            )
        old = self._rx.pop(d.id, None)
        if old is not None:  # first, or pausing the stations waits for it to let go
            old.close()
        if holders:
            rx_view = next(r for r in self.app.radio.receivers() if r["id"] == d.id)
            paused = self.app.radio._pause(d, rx_view)
            prev = self._paused.get(d.id)
            if prev:  # already paused once: keep the first list
                paused["stations"] = sorted({*prev["stations"], *paused["stations"]})
                paused["monitor"] = paused["monitor"] or prev["monitor"]
            self._paused[d.id] = paused
        deadline = self._clock() + 5
        while not sdr.forget_device(d.serial) and self._clock() < deadline:
            self._clock.sleep(0.05)
        self._open(d, cfg, tuning)

    def _start_reaper(self) -> None:
        if self._reaper is not None and self._reaper.is_alive():
            return
        self._reaper = threading.Thread(target=self._reap, daemon=True, name="live-reaper")
        self._reaper.start()

    def _reap(self) -> None:
        while self._rx:
            pause(self._clock, REAP_EVERY_S)
            for device_id, rx in list(self._rx.items()):
                idle = self._clock.monotonic() - rx.last_seen > IDLE_CLOSE_S
                if idle and self.app.hub.tap(rx.station_id).listeners == 0:
                    event(log, "live_idle", device=device_id)
                    with contextlib.suppress(Exception):
                        self.close(device_id)


def _r(x: float | None) -> float | None:
    return round(x, 1) if x is not None else None
