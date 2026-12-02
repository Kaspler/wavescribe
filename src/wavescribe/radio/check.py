# SPDX-License-Identifier: Apache-2.0
"""Check my setup: one receiver, from its USB cable to its antenna, step by step, stopping at
the first step that finds a problem, except that a line on one of its stations goes on to the
last step (``/api/manage/radio/receivers/<id>/check``, ``wavescribe doctor --receiver``).

1. **usb**: does macOS see the dongle (its USB registry, nothing opened: radio/holders.py)?
2. **open**: can Wavescribe open it? The first sweep below is the test: another program holding
   it, the tool missing, the tool failing (with the listing's own sentence when rtl_test has
   one, as when a library crashes).
3. **tuner**: which tuner librtlsdr named as it opened, and what it tunes (``bandplan.TUNERS``).
4. **hears**: FM broadcast is always on the air, so a sweep of it at the receiver's own gain
   that finds fewer than ``look.HEARS_MIN`` stations (and can't read ``look.HEARS_NAMED``
   names) says something is wrong: the look around's own rule. A second sweep, at
   ``REF_GAIN_DB`` with ``REF_BIN_HZ`` bins, measures the noise floor against the floor the
   same tuner shows with nothing connected (``OWN_FLOOR_DB``), and says which cause is likeliest.
5. **overload**: a third sweep with ``LOWER_BY_DB`` less gain. In a receiver that isn't
   overloaded, less gain never makes a station clearer (gain can't lower its noise figure);
   in an overloaded one the products of the strong signal fall faster than the stations, so
   they stand clearer and more of them stand out. ``OVERLOAD_SNR_DB`` clearer, or
   ``MORE_AT_LOWER`` more stations, is an overload.
6. **interference**: the receiver's own lines (learnt with the antenna off, crystal and clock
   harmonics) on a station it keeps; how far its floor stands over its own is reported.
7. **shared**: one antenna through a splitter, or one antenna among several receivers: what
   that means for the others.

Each step has an ``id``, a ``state`` (waiting, running, ok, problem, skipped), a ``finding``
code and the ``numbers`` behind it: the page writes the sentences, ``say`` writes them for the
command line. Nothing is demodulated to sound: the sweeps are ``rtl_power``'s, and RDS names
are read (as a scan does) only when a sweep found one or two stations.
"""

from __future__ import annotations

import logging
import math
import shutil
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from wavescribe.log import event
from wavescribe.radio import bandplan, look
from wavescribe.radio import scan as scanner
from wavescribe.radio.bandplan import kind_given
from wavescribe.radio.words import joined, receiver_name

log = logging.getLogger(__name__)

STEPS = ("usb", "open", "tuner", "hears", "overload", "interference", "shared")
WAITING, RUNNING, OK, PROBLEM, SKIPPED = "waiting", "running", "ok", "problem", "skipped"

# The floor sweep: at this gain and with bins this wide (rtl_power gives 128-point FFTs, about
# 20 kHz bins, over any FM broadcast band at its 20 % crop), so that its floor can be held
# against ``OWN_FLOOR_DB``.
REF_GAIN_DB = 40.0
REF_BIN_HZ = 25_000
# The noise floor (``floor_db``: the band's 30th percentile) with nothing connected, at
# ``REF_GAIN_DB`` and ``REF_BIN_HZ``. Measured on an RTL-SDR Blog V4 (R828D) on 2026-11-25:
# -38.5 dB in each of three passes over 87.5-108 MHz, flat to 0.4 dB; on 2026-11-29 two more
# units read -38.4 and -38.6 dB, with Homebrew's rtl_power and a packaged build's alike. The
# R820T and R820T2 are the same tuner family and take the same figure (borrowed, not measured);
# other tuners have no reference, and the cause of a deaf receiver is then read from its setup
# alone.
OWN_FLOOR_DB = {"R828D": -38.5, "R820T": -38.5, "R820T2": -38.5}
FLOOR_PERCENTILE = 30  # of the band's bins: the noise between stations, even in a busy band
# A floor within this of the receiver's own: it hears only itself (nothing connected, or a
# broken cable). Measured on 2026-11-29: three V4s with nothing connected within 0.2 dB of the
# reference, sweep to sweep within 0.05 dB, the same with the rtl_power a packaged build
# carries; one with an antenna 21 dB over it. The margin is for other units and temperature.
OWN_NOISE_DB = 3.0
# A deaf receiver's floor this far over its own: noise drowns the stations. Estimate: a
# receiver with an antenna that heard 30 stations stood 21 dB over (measured), and most of that
# is weak stations; a deaf one has none, so so much is noise. A receiver that hears isn't told
# its place is noisy from this floor: with an antenna it is mostly the weak stations.
NOISY_DB = 30.0
LOWER_BY_DB = 12.0  # the overload test's gain step (estimate: well clear of sweep-to-sweep noise)
MIN_STEP_DB = 6.0  # a smaller step than this says nothing: the test is skipped
# The strongest ``TOP`` stations with less gain (ranked there: at the receiver's own gain the
# strongest left are the ones the overload hurt least) this much clearer: an overload. Measured
# on one receiver with an antenna: -2.4, -2.0 and -1.4 dB going down from 29.7 dB (linear);
# +6.3 dB from 49.6 dB, where it heard 23 to 26 stations against 31 or 32 at 37.2 dB.
OVERLOAD_SNR_DB = 3.0
TOP = 3
# Or this many more stations with less gain (at least the count, or the share of the stations
# at its own gain): a linear receiver never finds more. Measured: the same gain found 30, 30 and
# 33 stations, and 23 and 26; 29.7 to 16.6 dB lost 5 to 8 (linear); 49.6 to 37.2 dB gained 5 to 9.
MORE_AT_LOWER = (4, 0.25)
STATION_HALF_HZ = look.SAME_STATION_HZ  # a station's level is its peak within this
# A splitter's share of the signal: 10·log10(n) for an ideal one, and about a dB more for a
# real one (textbook; estimate for the extra dB).
SPLITTER_EXTRA_DB = 1.0
# The time the check takes besides its three sweeps: closing what ran and starting it again.
# Measured on 2026-11-29: the whole hold took 7.9 to 12.8 s against an estimate of 14 s, sweeps
# 2.7 to 4.5 s each, the paused station writing again 1 s after; reading two RDS names adds 5.5 s.
RESTORE_S = 3.0


@dataclass(frozen=True)
class Subject:
    """What the check needs to know of a receiver and of the setup around it."""

    id: str
    serial: str
    gain_db: float
    ppm: int = 0
    region: str = bandplan.AUTO
    antenna: Any = None  # radio.antennas.Antenna, as the person said it; None: none said
    sharing: tuple[str, ...] = ()  # the other receivers the same antenna feeds
    others: tuple[str, ...] = ()  # every other receiver
    others_without_antenna: tuple[str, ...] = ()
    # The stations kept on it: (name, Hz, kind of radio). A kind not said ("") is private to a
    # caller given only some kinds (``bandplan.kind_given``).
    kept: tuple[tuple[str, int, str], ...] = ()
    spurs: tuple[int, ...] = ()  # its own lines, learnt with the antenna off (Hz)
    spurs_learnt: int | None = None  # how many; None: never learnt
    heard_by: Mapping[str, bool] = field(default_factory=dict)  # others' last checks: heard FM
    running_overload: bool = False  # its detector said overload while its stations ran


class Probe:
    """The world the check looks at: macOS's USB registry and the rtl tools. Tests give their
    own."""

    def usb(self) -> dict[str, Any] | None:
        from wavescribe.radio import holders

        return holders.on_usb()

    def usb_seen(self) -> int | None:
        from wavescribe.radio import holders

        return holders.held_elsewhere().seen

    def held(self, serial: str) -> dict[str, Any] | None:
        from wavescribe.radio import holders

        return holders.held_elsewhere().get(serial)

    def tool(self) -> bool:
        return shutil.which("rtl_power") is not None

    def mac_app(self) -> bool:
        from wavescribe.ready import mac_app

        return mac_app()

    def listing(self) -> dict[str, str] | None:
        from wavescribe.sources import sdr

        sdr.list_dongles()
        return sdr.last_listing_error()

    def tuner(self, serial: str) -> tuple[bool, str | None]:
        from wavescribe.sources import sdr

        return sdr.tuner_found(serial)

    def sweep(
        self,
        serial: str,
        lo: int,
        hi: int,
        *,
        gain_db: float,
        bin_hz: float,
        ppm: int,
        cancel: threading.Event,
    ) -> scanner.Sweep:
        return scanner.sweep(
            serial,
            lo,
            hi,
            gain_db=gain_db,
            ppm=ppm,
            bin_hz=bin_hz,
            fill_centres=False,
            cancel=cancel,
        )

    def name(
        self,
        serial: str,
        found: list[scanner.Signal],
        *,
        gain_db: float,
        ppm: int,
        cancel: threading.Event,
    ) -> None:
        scanner.name_fm(serial, found, gain_db=gain_db, ppm=ppm, cancel=cancel)


class Stop(Exception):
    """A step found a problem: the check ends there."""


def fm_band(region: str) -> bandplan.Band | None:
    """The region's FM broadcast band: always on the air, so what a sweep of it finds says
    whether a receiver hears."""
    return next(
        (b for b in bandplan.region_bands(region) if b.mode == "wfm" and b.privacy == "broadcast"),
        None,
    )


def floor_db(sw: scanner.Sweep, lo: float, hi: float) -> float:
    """The noise floor of a sweep between ``lo`` and ``hi`` Hz: the ``FLOOR_PERCENTILE`` of its
    bins there, the noise between stations even where they fill half the band."""
    inside = sw.db[(sw.freqs >= lo) & (sw.freqs <= hi)]
    return float(np.percentile(inside if len(inside) else sw.db, FLOOR_PERCENTILE))


def over_floor(sw: scanner.Sweep, hz: float, floor: float) -> float | None:
    """How far the peak within ``STATION_HALF_HZ`` of ``hz`` stands over ``floor``."""
    a = int(np.searchsorted(sw.freqs, hz - STATION_HALF_HZ))
    b = int(np.searchsorted(sw.freqs, hz + STATION_HALF_HZ, side="right"))
    return None if a >= b else float(np.max(sw.db[a:b])) - floor


def nearest_gain(gains: Sequence[float], want: float) -> float:
    """The gain librtlsdr sets when asked for ``want``: the nearest the tuner takes."""
    return min(gains, key=lambda g: abs(g - want)) if gains else want


def fm_fit(antenna: Any, band: bandplan.Band) -> str | None:
    """What an antenna the person said they have is for FM broadcast: suits, weak or none;
    None when they said none."""
    if antenna is None:
        return None
    suits, weak = antenna.ranges()
    mid = (band.start_hz + band.stop_hz) / 2e6
    if any(lo <= mid <= hi for lo, hi in suits):
        return "suits"
    return "weak" if any(lo <= mid <= hi for lo, hi in weak) else "none"


def split_loss_db(n: int) -> float:
    """What each of ``n`` receivers on one antenna loses to the splitter."""
    return round(10 * math.log10(n) + SPLITTER_EXTRA_DB, 1) if n > 1 else 0.0


def deaf_cause(
    *,
    above_own_db: float | None,
    hears_at_ref: bool,
    gain_db: float,
    ref_gain_db: float,
    same_antenna_heard: Sequence[str],
    antenna: Any,
    fit: str | None,
) -> tuple[str, str]:
    """Why a receiver that doesn't hear FM broadcast is deaf, likeliest first: the finding and
    what it rests on (``basis``: measured, other_receiver, floor, setup or usual)."""
    if hears_at_ref and gain_db < ref_gain_db - 1:
        return "gain_too_low", "measured"
    if hears_at_ref and gain_db > ref_gain_db + 1:  # deafened by a strong signal at its gain
        return "gain_too_high", "measured"
    if same_antenna_heard:
        return "cable_or_splitter", "other_receiver"
    place = getattr(antenna, "place", None)
    if above_own_db is not None:
        if above_own_db < OWN_NOISE_DB:
            return "not_connected", "floor"
        if above_own_db >= NOISY_DB:
            return "drowned_by_noise", "floor"
        if fit == "none":
            return "wrong_antenna", "setup"
        if place == "indoors":
            return "indoors", "setup"
        return "weak_antenna", "floor"
    if antenna is None:
        return "not_connected", "setup"
    if fit == "none":
        return "wrong_antenna", "setup"
    if place == "indoors":
        return "indoors", "setup"
    return "not_connected", "usual"  # the most common reason, with nothing to tell it by


def estimate_s(region: str) -> float:
    """How long a check typically keeps the receiver: three sweeps of FM broadcast, and what
    ran on it stopped and started again (RDS names, read only for a nearly deaf receiver,
    aren't counted)."""
    band = fm_band(region)
    if band is None:
        return RESTORE_S
    lo, hi = scanner.band_sweep(band.id, region)
    own = scanner.sweep_seconds(lo, hi, scanner.bin_for(lo, hi, band))
    return 2 * own + scanner.sweep_seconds(lo, hi, REF_BIN_HZ) + RESTORE_S


class Check:
    """One run of the check on one receiver. ``run`` on a thread of its own; ``view`` at any
    time; ``cancel`` stops it at the next sweep's poll."""

    def __init__(
        self,
        subject: Subject,
        probe: Probe | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self.subject = subject
        self.probe = probe or Probe()
        self.on_change = on_change
        self.cancel = threading.Event()
        self.steps: list[dict[str, Any]] = [
            {"id": s, "state": WAITING, "finding": None, "numbers": {}} for s in STEPS
        ]
        self.state = "running"
        self.error: str | None = None
        self.started = time.time()
        self.ended: float | None = None
        # What the steps hand on: the sweeps, what they found, the tuner.
        self._band: bandplan.Band | None = None
        self._own: scanner.Sweep | None = None
        self._ref: scanner.Sweep | None = None
        self._found: list[scanner.Signal] = []
        self._gains: tuple[float, ...] = bandplan.R82XX.gains_db
        self._tuner: str | None = None
        self._above_own: float | None = None
        # The stations its own lines sit on: each one's name, kind of radio and those lines.
        self._spur_on: list[tuple[str, str, list[int]]] = []

    # -- running -------------------------------------------------------------------------

    def run(self) -> None:
        current: dict[str, Any] | None = None
        try:
            for step in self.steps:
                current = step
                step["state"] = RUNNING
                self._changed()
                getattr(self, f"_step_{step['id']}")(step)
                if step["state"] == RUNNING:
                    step["state"] = OK
                self._changed()
            self.state = "done"
        except Stop:
            self.state = "done"
        except scanner.Cancelled:
            self.state = "cancelled"
            if current is not None:
                current["state"] = SKIPPED
        except Exception as e:  # a sweep failing midway, or pulled out: said on its step
            gone = isinstance(e, scanner.Unplugged)
            if gone:
                log.warning("receiver check stopped: %s", e)
            else:
                log.exception("receiver check failed")
            self.state, self.error = "error", str(e)
            if current is not None and current["state"] == RUNNING:
                current.update(
                    state=PROBLEM,
                    finding="not_found" if gone else "tool_failed",
                    numbers={"detail": str(e)[-300:]},
                )
        finally:
            for step in self.steps:
                if step["state"] == WAITING:
                    step["state"] = SKIPPED
            self.ended = time.time()
            event(
                log,
                "receiver_check",
                device=self.subject.id,
                state=self.state,
                steps={s["id"]: s["finding"] for s in self.steps if s["finding"]},
                seconds=round(self.ended - self.started, 1),
            )
            self._changed()

    def view(self, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """The run as it stands. ``kinds``: the kinds of radio the caller may be given (None:
        every kind): where its own lines sit on stations, it names only those of these kinds,
        and their lines; with none of them left, it reads as clear of its stations."""
        steps = [{**s, "numbers": dict(s["numbers"])} for s in self.steps]
        if kinds is not None:
            for s in steps:
                if s["finding"] == "spur_on_station":
                    self._spur_told(s, kinds)
        return {
            "receiver": self.subject.id,
            "state": self.state,
            "started": self.started,
            "ended": self.ended,
            "error": self.error,
            "steps": steps,
        }

    def _spur_told(self, step: dict[str, Any], kinds: Collection[str]) -> None:
        """The interference step, as a caller given only ``kinds`` is told it (``view``)."""
        on = [(name, lines) for name, kind, lines in self._spur_on if kind_given(kinds, kind)]
        n = step["numbers"]
        if on:
            n["stations"] = [name for name, _ in on]
            n["spurs_mhz"] = sorted({round(x / 1e6, 4) for _, lines in on for x in lines})
            return
        n.pop("stations", None)
        n.pop("spurs_mhz", None)
        step.update(state=OK, finding="clean")

    def hears(self) -> bool | None:
        """Whether this run found the receiver hearing FM broadcast (None: it didn't get
        there)."""
        step = self.steps[STEPS.index("hears")]
        return {OK: True, PROBLEM: False}.get(step["state"])

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    @staticmethod
    def _problem(step: dict[str, Any], finding: str, **numbers: Any) -> None:
        step.update(state=PROBLEM, finding=finding)
        step["numbers"].update(numbers)
        raise Stop

    @staticmethod
    def _ok(step: dict[str, Any], finding: str, state: str = OK, **numbers: Any) -> None:
        step.update(state=state, finding=finding)
        step["numbers"].update(numbers)

    def _sweep(self, lo: int, hi: int, gain_db: float, bin_hz: float) -> scanner.Sweep:
        return self.probe.sweep(
            self.subject.serial,
            lo,
            hi,
            gain_db=gain_db,
            bin_hz=bin_hz,
            ppm=self.subject.ppm,
            cancel=self.cancel,
        )

    # -- the steps -----------------------------------------------------------------------

    def _step_usb(self, step: dict[str, Any]) -> None:
        from wavescribe.radio import holders
        from wavescribe.sources import sdr

        s = self.subject
        usb = self.probe.usb()
        if usb is None:
            return self._ok(step, "unknown", SKIPPED)
        seen = self.probe.usb_seen()
        if sdr.index_only(s.serial):
            return self._ok(step, "index", usb_seen=seen)
        if holders.plainly(s.serial, usb) == sdr.UNPLUGGED:
            self._problem(step, "not_seen", usb_seen=seen)
        self._ok(step, "seen", usb_seen=seen)

    def _step_open(self, step: dict[str, Any]) -> None:
        s = self.subject
        if not self.probe.tool():
            self._problem(step, "tool_missing", tool="rtl_power", mac_app=self.probe.mac_app())
        held = self.probe.held(s.serial)
        if held:
            self._held(step, held)
        self._band = band = fm_band(s.region)
        if band is None:  # no region lacks one; said rather than assumed
            self._problem(step, "no_fm_band", region=s.region)
        lo, hi = scanner.band_sweep(band.id, s.region)
        t0 = time.monotonic()
        try:
            self._own = self._sweep(lo, hi, s.gain_db, scanner.bin_for(lo, hi, band))
        except scanner.Busy:
            self._held(step, self.probe.held(s.serial) or {})
        except scanner.Cancelled:
            raise
        except scanner.ScanError as e:
            from wavescribe.sources import sdr

            text = str(e)
            gone = isinstance(e, scanner.Unplugged) or sdr.missing(text)
            finding = "not_found" if gone else "tool_failed"
            self._problem(step, finding, detail=text[-300:], listing=self.probe.listing())
        self._ok(step, "opened", seconds=round(time.monotonic() - t0, 1))

    def _held(self, step: dict[str, Any], held: Mapping[str, Any]) -> None:
        self._problem(
            step,
            "held_elsewhere",
            program=held.get("program"),
            pid=held.get("pid"),
            serve=bool(held.get("serve")),
            other_wavescribe=bool(held.get("other_wavescribe")),
        )

    def _step_tuner(self, step: dict[str, Any]) -> None:
        checked, name = self.probe.tuner(self.subject.serial)
        tuner = bandplan.TUNERS[name] if checked and name in bandplan.TUNERS else None
        shown = tuner or bandplan.R82XX
        self._gains = shown.gains_db
        self._tuner = tuner.name if tuner is not None else None
        numbers = {
            "tuner": self._tuner,
            "ranges_mhz": [[lo / 1e6, hi / 1e6] for lo, hi in shown.ranges],
            "gains": len(shown.gains_db),
        }
        band = self._band
        assert band is not None
        if not (shown.tunes(band.start_hz) and shown.tunes(band.stop_hz)):
            self._problem(
                step, "no_fm", band_mhz=[band.start_hz / 1e6, band.stop_hz / 1e6], **numbers
            )
        if tuner is None:
            return self._ok(step, "unlisted", assumed=shown.name, **numbers)
        self._ok(step, "known", **numbers)

    def _step_hears(self, step: dict[str, Any]) -> None:
        s, band, own = self.subject, self._band, self._own
        assert band is not None and own is not None
        lo, hi = band.start_hz, band.stop_hz
        found = scanner.find_signals(own, s.region, spurs=s.spurs)
        fm = look.stations(found)
        named = None
        if 0 < len(fm) < look.HEARS_MIN:  # a name or two may still say it hears
            self.probe.name(s.serial, found, gain_db=s.gain_db, ppm=s.ppm, cancel=self.cancel)
            named = sum(1 for f in fm if ((f.rds or {}).get("ps") or "").strip())
        self._found = found
        heard = look.hears(found)
        floor = floor_db(own, lo, hi)
        ref_gain = nearest_gain(self._gains, REF_GAIN_DB)
        pad_lo, pad_hi = scanner.band_sweep(band.id, s.region)
        self._ref = ref = self._sweep(pad_lo, pad_hi, ref_gain, REF_BIN_HZ)
        ref_floor = floor_db(ref, lo, hi)
        own_floor = OWN_FLOOR_DB.get(self._tuner or "")
        self._above_own = None if own_floor is None else round(ref_floor - own_floor, 1)
        hears_at_ref = look.hears(scanner.find_signals(ref, s.region, spurs=s.spurs))
        fit = fm_fit(s.antenna, band)
        same = sorted(r for r in s.sharing if s.heard_by.get(r))
        reference = {
            "gain_db": ref_gain,
            "floor_db": round(ref_floor, 1),
            "own_db": own_floor,
            "above_own_db": self._above_own,
            "tuner": self._tuner,
        }
        antenna = (
            None
            if s.antenna is None
            else {"kind": s.antenna.kind, "place": s.antenna.place, "fm_fit": fit}
        )
        numbers = {
            "band_mhz": [lo / 1e6, hi / 1e6],
            "gain_db": nearest_gain(self._gains, s.gain_db),
            "stations": len(fm),
            "named": named,
            "strongest_snr_db": max((f.snr_db for f in fm), default=None),
            "floor_db": round(floor, 1),
            "reference": reference,
            "hears_at_ref_gain": hears_at_ref,
            "antenna": antenna,
            "same_antenna_heard": same,
            "warnings": list(own.warnings),
        }
        if heard:
            return self._ok(step, "hears", **numbers)
        cause, basis = deaf_cause(
            above_own_db=self._above_own,
            hears_at_ref=hears_at_ref,
            gain_db=s.gain_db,
            ref_gain_db=ref_gain,
            same_antenna_heard=same,
            antenna=s.antenna,
            fit=fit,
        )
        self._problem(step, cause, basis=basis, **numbers)

    def _step_overload(self, step: dict[str, Any]) -> None:
        s, band, own = self.subject, self._band, self._own
        assert band is not None and own is not None
        gain = nearest_gain(self._gains, s.gain_db)
        lower = nearest_gain([g for g in self._gains if g < gain] or [gain], gain - LOWER_BY_DB)
        numbers: dict[str, Any] = {
            "gain_db": gain,
            "lower_gain_db": lower,
            "running_overload": s.running_overload,
        }
        if gain - lower < MIN_STEP_DB and not s.running_overload:
            return self._ok(step, "gain_already_low", SKIPPED, **numbers)
        lo, hi = band.start_hz, band.stop_hz
        at_gain = len(look.stations(self._found))
        clearer = floor_drop = at_lower = None
        found_low: list[scanner.Signal] = []
        if gain - lower >= MIN_STEP_DB:
            pad_lo, pad_hi = scanner.band_sweep(band.id, s.region)
            low = self._sweep(pad_lo, pad_hi, lower, own.bin_hz)
            f_own, f_low = floor_db(own, lo, hi), floor_db(low, lo, hi)
            found_low = look.stations(scanner.find_signals(low, s.region, spurs=s.spurs))
            top = sorted(found_low, key=lambda f: -f.snr_db)[:TOP]
            gains = [
                b - a
                for st in top
                if (a := over_floor(own, st.freq_hz, f_own)) is not None
                and (b := over_floor(low, st.freq_hz, f_low)) is not None
            ]
            clearer = round(float(np.median(gains)), 1) if gains else None
            floor_drop = round(f_own - f_low, 1)
            at_lower = len(found_low)
        more = at_lower is not None and at_lower - at_gain >= max(
            MORE_AT_LOWER[0], MORE_AT_LOWER[1] * at_gain
        )
        overloaded = (
            s.running_overload or more or (clearer is not None and clearer >= OVERLOAD_SNR_DB)
        )
        numbers.update(
            snr_gain_db=clearer,
            floor_drop_db=floor_drop,
            stations_at_gain=at_gain,
            stations_at_lower=at_lower,
        )
        if overloaded:
            hears_lower = len(found_low) >= look.HEARS_MIN
            self._problem(
                step, "overloaded", suggest_gain_db=lower if hears_lower else None, **numbers
            )
        self._ok(step, "not_overloaded", **numbers)

    def _step_interference(self, step: dict[str, Any]) -> None:
        s, band = self.subject, self._band
        assert band is not None
        seen = [
            f.freq_hz for f in self._found if f.spur and band.start_hz <= f.freq_hz <= band.stop_hz
        ]
        lines = [*s.spurs, *seen]
        spur_on = []
        for name, hz, kind in s.kept:
            half = bandplan.channel_width(bandplan.lookup(hz, s.region)) / 2
            near = [x for x in lines if abs(hz - x) <= half]
            if near:
                spur_on.append((name, kind, near))
        self._spur_on = spur_on  # whole, once: ``view`` reads it from another thread
        numbers = {
            "spurs_learnt": s.spurs_learnt,
            "spurs_in_band_mhz": [round(f / 1e6, 4) for f in seen],
            "above_own_db": self._above_own,
        }
        if spur_on:
            # A problem to act on, but not one that stops the check: the next step still runs,
            # so a caller told nothing of these stations sees a whole check (``view``).
            step.update(state=PROBLEM, finding="spur_on_station")
            step["numbers"].update(
                stations=[name for name, _, _ in spur_on],
                spurs_mhz=sorted({round(x / 1e6, 4) for *_, near in spur_on for x in near}),
                **numbers,
            )
            return
        self._ok(step, "clean", **numbers)

    def _step_shared(self, step: dict[str, Any]) -> None:
        s = self.subject
        numbers: dict[str, Any] = {"receivers_total": 1 + len(s.others)}
        if not s.others:
            return self._ok(step, "alone", **numbers)
        if s.antenna is None:
            return self._ok(step, "unsaid", **numbers)
        deaf = sorted(r for r in s.sharing if s.heard_by.get(r) is False)
        n = 1 + len(s.sharing)
        numbers.update(
            sharing=list(s.sharing),
            split_loss_db=split_loss_db(n),
            others_without_antenna=list(s.others_without_antenna),
        )
        if deaf:
            self._problem(step, "others_deaf_on_shared", others_deaf=deaf, **numbers)
        if s.sharing:
            return self._ok(step, "shared", **numbers)
        if s.others_without_antenna:
            numbers["split_loss_db"] = split_loss_db(1 + len(s.others_without_antenna))
            return self._ok(step, "only_one", **numbers)
        self._ok(step, "own_each", **numbers)


# -- the command line's words ------------------------------------------------------------------


def _mhz(ranges: Sequence[Sequence[float]]) -> str:
    return " and ".join(f"{bandplan.mhz_text(lo)} to {bandplan.mhz_text(hi)}" for lo, hi in ranges)


def _names(ids: Sequence[str]) -> str:
    return joined([f"receiver {receiver_name(r)}" for r in ids])


def say(step: Mapping[str, Any]) -> tuple[str, str]:  # noqa: C901 - one sentence for each finding a receiver check can give
    """A step's result in words, for ``wavescribe doctor --receiver``: what it found, and what
    to do (empty when nothing). The page writes its own from the same codes and numbers."""
    f, n = step.get("finding"), step.get("numbers") or {}
    gain_room = "in the receiver's settings"
    if step.get("state") == SKIPPED and f is None:
        return "not checked: an earlier step found a problem", ""
    if f == "seen":
        return "the Mac sees it on USB", ""
    if f == "unknown":
        return "the USB list couldn't be read here; opening it tells", ""
    if f == "index":
        return "it is set by its place on USB, not its serial; opening it tells", ""
    if f == "not_seen":
        others = n.get("usb_seen") or 0
        if others:
            return (
                f"the Mac doesn't see it on USB, but sees {others} other receiver"
                f"{'s' * (others != 1)}",
                "a different receiver may be plugged in: the "
                "receivers list shows the serials the Mac sees",
            )
        return (
            "the Mac doesn't see it on USB",
            "plug it in firmly, straight into the Mac or a powered hub; try another port or cable",
        )
    if f == "tool_missing":
        from wavescribe.ready import tool_missing

        return "the radio tool rtl_power is missing", tool_missing("rtl_power")
    if f == "held_elsewhere":
        if n.get("serve"):
            return (
                "Wavescribe's own server has it open",
                "check it from the page instead, or stop serve",
            )
        if n.get("other_wavescribe"):
            return ("another Wavescribe command has it open", "wait for it to end, or stop it")
        who = n.get("program") or "another program"
        return f"{who} has it open", f"close {who}, then check again"
    if f in ("not_found", "tool_failed"):
        listing = n.get("listing") or {}
        why = listing.get("error") or (n.get("detail") or "").strip()
        lost = (
            "the radio tool couldn't find it"
            if f == "not_found"
            else ("the radio tool couldn't open it")
        )
        return (
            f"{lost}: {why}" if why else lost,
            "unplug it, wait a few seconds and plug it "
            "in again; if it keeps failing, restart the Mac",
        )
    if f == "no_fm_band":
        return "the band plan has no FM broadcast band here", "set the region on the Radio tab"
    if f in ("known", "unlisted"):
        tunes = f"tunes {_mhz(n.get('ranges_mhz') or [])} MHz, {n.get('gains')} gain steps"
        if f == "known":
            return f"tuner {n.get('tuner')}: {tunes}", ""
        return f"its tuner isn't one Wavescribe knows; taken as an {n.get('assumed')}: {tunes}", ""
    if f == "no_fm":
        return "its tuner doesn't reach FM broadcast, so it can't be tested by listening", ""
    if f == "hears":
        return f"it hears FM broadcast: {n.get('stations')} stations at {n.get('gain_db')} dB", ""
    heard = f"it hears {n.get('stations', 0)} FM station{'s' * (n.get('stations') != 1)}"
    if f == "gain_too_low":
        ref = (n.get("reference") or {}).get("gain_db")
        return (
            f"{heard} at its gain of {n.get('gain_db')} dB, but many at {ref} dB",
            f"raise its gain to about {ref} dB {gain_room}",
        )
    if f == "gain_too_high":
        ref = (n.get("reference") or {}).get("gain_db")
        return (
            f"{heard} at its gain of {n.get('gain_db')} dB, but many at {ref} dB: a strong "
            "signal nearby overloads it at its own gain",
            f"lower its gain to about {ref} dB {gain_room}",
        )
    if f == "cable_or_splitter":
        return (
            f"{heard}, though {_names(n.get('same_antenna_heard') or [])} hears through the "
            "same antenna",
            "check the cable from the splitter to this receiver and its "
            "plugs; swap the splitter's outputs to find a bad one",
        )
    if f == "not_connected":
        return (
            f"{heard}: only its own noise reaches it",
            "connect an antenna, or check that "
            "it is screwed on and that its cable and adapters aren't broken",
        )
    if f == "drowned_by_noise":
        above = (n.get("reference") or {}).get("above_own_db")
        return (
            f"{heard}: noise {above} dB over its own drowns them",
            "move the antenna away "
            "from computers, chargers, screens and USB hubs; at a window or outdoors if "
            "you can",
        )
    if f == "wrong_antenna":
        return (
            f"{heard}: its antenna isn't made for FM broadcast",
            "use an antenna made for "
            "FM: a telescopic rod pulled out to about 75 cm, or an FM dipole",
        )
    if f == "indoors":
        return f"{heard}: its antenna is indoors", "move it to a window or outdoors; higher helps"
    if f == "weak_antenna":
        return (
            f"{heard}: an antenna seems connected but picks up little",
            "put it higher, at a "
            "window or outdoors; pull a telescopic one fully out; check its cable",
        )
    if f == "gain_already_low":
        return f"its gain is already low ({n.get('gain_db')} dB): overload not tested", ""
    if f == "not_overloaded":
        return "no sign of overload", ""
    if f == "overloaded":
        clearer = n.get("snr_gain_db")
        less = round(n["gain_db"] - n["lower_gain_db"], 1)
        how = ""
        if clearer is not None and clearer >= OVERLOAD_SNR_DB:
            how = f": with {less} dB less gain the stations stand {clearer} dB clearer"
        elif n.get("stations_at_lower") is not None:
            how = (
                f": with {less} dB less gain it hears {n['stations_at_lower']} stations "
                f"instead of {n.get('stations_at_gain')}"
            )
        to = (
            f"lower its gain to about {n['suggest_gain_db']} dB {gain_room}"
            if n.get("suggest_gain_db") is not None
            else f"lower its gain {gain_room}"
        )
        return (
            f"a very strong signal nearby overloads it{how}",
            f"{to}; move the antenna away "
            "from the nearby transmitter; if the strong signal is outside the bands you "
            "listen to, a filter that blocks its band helps",
        )
    if f == "clean":
        above = n.get("above_own_db")
        noise = (
            ""
            if above is None
            else (f"; its floor stands {above} dB over its own (weak stations and noise)")
        )
        never = (
            (
                "; its own signals were never learnt (learn them with the antenna off, so they "
                "aren't taken for stations)"
            )
            if n.get("spurs_learnt") is None
            else ""
        )
        return f"its own interference is clear of its stations{noise}{never}", ""
    if f == "spur_on_station":
        return (
            f"its own interference sits on {joined(n.get('stations') or [])}",
            "move "
            "those stations to another receiver; a short USB extension that keeps the "
            "receiver away from the Mac can help",
        )
    if f == "alone":
        return "it is the only receiver", ""
    if f == "unsaid":
        return (
            "Wavescribe doesn't know which antenna feeds it",
            "say which in the receiver's settings, so checks can compare receivers on one antenna",
        )
    if f == "own_each":
        return "every receiver has its own antenna", ""
    if f == "shared":
        return (
            f"its antenna also feeds {_names(n.get('sharing') or [])} through a splitter: "
            f"each gets about {n.get('split_loss_db')} dB less signal, fine for strong "
            "stations; weak ones need an antenna of their own",
            "",
        )
    if f == "only_one":
        bare = _names(n.get("others_without_antenna") or [])
        return (
            f"only this receiver has an antenna: {bare} hear only very strong signals",
            "connect an antenna to each, or share this one through a splitter (each share "
            f"loses about {n.get('split_loss_db')} dB)",
        )
    if f == "others_deaf_on_shared":
        return (
            f"the antenna works here, but {_names(n.get('others_deaf') or [])} on the same "
            "antenna heard nothing in their checks",
            "check the cables from the splitter to them and the splitter's outputs",
        )
    return str(f), ""
