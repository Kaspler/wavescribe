# SPDX-License-Identifier: Apache-2.0
"""The Ear: what plays by hand, one at a time for the whole app (``/audio/ear.pcm``).

It rides a receiver whose window holds the frequency, one that runs already or else a free one
opened for it where it is saved (as a waterfall looked at opens one): it never moves a receiver
(moving one is the person's act, ``/receivers/<id>/move``). Where a kept station is on the
frequency, its audio is played as it is, with nothing more demodulated. Elsewhere one
demodulator (``LiveReceiver``) sits on the dongle beside the stations, as the hand tuner's does,
and keeps the dongle on while it plays; when it stops, the dongle is let go unless something
else started on it. A new ear replaces the one playing, on the same audio.

Hearing a frequency that isn't kept needs its class confirmed, as Keep and Listen ask
(``acknowledge``, remembered for the run). Nothing of the ear is written: not its sound, not
its words.

It stops by itself and says why (``stopped``): ``moved`` when its receiver no longer holds the
frequency (the receiver moved, or the kept station it played stopped and no running receiver
holds it), ``unplugged`` when the dongle went away or stopped working, ``replaced`` when a
scan, the hand tuner or another program took the dongle, ``unheard`` when nobody has listened
to its audio for ``UNHEARD_S`` (a page closed while it played keeps nothing running).

Hear whoever talks (``scan``) gives it a list of channels instead of one frequency: the hand
tuner's scan (``live.Scan``, run by ``LiveReceiver`` on every block) over those its receiver's
window holds, the demodulator going to whichever one someone talks on. It lives on the ear's
demodulator, so it ends whenever the ear does, and a new ear replaces it.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any, NoReturn

import numpy as np

from wavescribe.config import EAR_ID, ConfigError, SdrDevice, radio_policy
from wavescribe.dsp import MODES, OFF_CENTRE_HZ, check_tunable, frequency_hz, in_band, off_centre
from wavescribe.log import event
from wavescribe.radio.bandplan import logged_where, lookup, mhz_text
from wavescribe.radio.hearing import LEVEL_S, NOISE, WFM_HALF_HZ, Hearing, over_floor
from wavescribe.radio.live import (
    LiveError,
    LiveReceiver,
    Scan,
    ScanAsk,
    Tuning,
    _band_channel_hz,
    _channel_hz,
    demodulator,
    window_mhz,
)
from wavescribe.radio.service import RadioError
from wavescribe.radio.words import receiver_name, sentence
from wavescribe.radio.writer import within

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.sources.sdr import RtlSdrDevice

log = logging.getLogger(__name__)

KEPT_WITHIN_HZ = 6_000  # a kept station this close to the frequency is the one heard
LET_GO_S = 3.0  # how long letting go waits for rtl_sdr to end, when nothing else holds it
UNHEARD_S = 30.0  # an ear nobody listens to this long stops
LEVEL_EVERY_S = 0.25  # how often what it hears is read from its receiver's waterfall
MOVED, UNPLUGGED, REPLACED, UNHEARD = "moved", "unplugged", "replaced", "unheard"
SET_ASIDE = "set_aside"  # its receiver set aside for another program (``Ear.set_aside``)
NOT_KEPT_LINE = "not kept until you add it"
PAUSED = "Listening is paused: resume it to hear anything."
SCAN = "Hear whoever talks"  # the page's name for the ear's scan

__all__ = ["EAR_ID", "Ear", "EarReceiver", "holds"]


class EarReceiver(LiveReceiver):
    """The ear's demodulator: a ``LiveReceiver`` whose audio goes to the ear, and which lets go
    of the dongle when the frequency leaves its window or the dongle stops working."""

    def __init__(self, ear: Ear, device: RtlSdrDevice, tuning: Tuning) -> None:
        super().__init__(device, tuning, ear.feed)
        self.station_id = EAR_ID  # the device logs levels per consumer
        self.ear = ear

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        if self.closed:
            return
        # Moved and still holding it, the first block there builds the demodulator afresh.
        if not holds(self.device.config, self.tuning):  # the receiver moved away
            self.ear._ended(self, MOVED)
            return
        if first and self.scan is not None:  # moved (or started): the window may be another
            self._refit(self.scan)
        super()._feed(iq, t_end, first)

    def _scan_step(self, power: np.ndarray, now: float) -> None:
        scan = self.scan
        was = scan.holding if scan is not None else None
        super()._scan_step(power, now)
        if scan is not None and scan.holding != was:  # someone talks, or has stopped
            self.ear._scanned(self)

    def _refit(self, scan: Scan) -> None:
        """The scan keeps the channels its receiver's window holds now (a move that still holds
        the one the ear is on); the others are left out and counted, as at the start."""
        cfg = self.device.config
        kept = [f for f in scan.freqs
                if holds(cfg, Tuning(f, scan.mode, channel_hz=scan.channel_hz))]  # fmt: skip
        if len(kept) == len(scan.freqs):
            return
        scan.skipped += len(scan.freqs) - len(kept)
        scan.freqs, scan.locked_out = kept, scan.locked_out & set(kept)
        if scan.holding not in kept:
            scan.holding, scan.quiet_since = None, None

    def _disconnected(self, reconnects: int) -> None:
        from wavescribe.sources import sdr

        super()._disconnected(reconnects)
        trouble = self.device.trouble
        if trouble in sdr.CANT_RUN:
            self.ear._ended(self, REPLACED if trouble == sdr.BUSY else UNPLUGGED)


def _class_of(t: Tuning, region: str) -> tuple[str, str | None]:
    """The privacy class and band of ``t``, as wide as it is heard."""
    heard = lookup(t.freq_hz, region, t.width_hz)
    return (heard.privacy, heard.id) if heard else ("private", None)


def holds(cfg: SdrDevice, t: Tuning) -> bool:
    """Whether a dongle tuned as ``cfg`` hears ``t``: inside its window, off its centre."""
    return holds_at(cfg.center_hz, cfg.sample_rate, t)


def holds_at(center_hz: int, rate: int, t: Tuning) -> bool:
    return in_band(t.freq_hz, center_hz, rate, t.mode) and off_centre(
        t.freq_hz, center_hz, t.mode, t.channel_hz
    )


class Ear:
    def __init__(self, app: App) -> None:
        self.app = app
        self.tap = app.hub.tap(EAR_ID)
        self.kept: str | None = None  # the kept station whose audio is the ear's (Hub.on_audio)
        self._lock = threading.RLock()
        self._acks: set[str] = set()  # classes confirmed for this run
        self._rx: EarReceiver | None = None
        self._state: dict[str, Any] | None = None
        self._unheard_since: float | None = None  # monotonic: since when nobody has listened
        self._closed = threading.Event()
        self._watcher: threading.Thread | None = None
        self._hearing: Hearing | None = None  # what it hears, in words, while it plays
        self._level_at = 0.0

    # -- from the page ------------------------------------------------------------------------

    def play(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Hear ``mhz`` (``POST /m/ear``) on the running receiver that holds it (``receiver``:
        only that one), replacing what plays. Refused with a code: ``acknowledge`` (its class
        needs confirming), ``no_receiver`` (none running holds it; ``nearest`` is the receiver
        that could go there, or None), ``set_aside`` (only one set aside for another program
        would, or the one asked for is), ``bad_frequency``, ``out_of_band``, ``bad_mode``,
        ``bad_squelch``, ``bad_channel``, ``paused``."""
        if self.app.paused_since is not None:
            raise RadioError(PAUSED, "paused")
        region, _ = self.app.radio.region()
        try:
            freq = frequency_hz(raw.get("mhz"))
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_frequency") from e
        try:
            check_tunable(freq)
        except ValueError as e:
            raise RadioError(sentence(str(e)), "out_of_band") from e
        band = lookup(freq, region)
        mode = str(raw.get("mode") or (band.mode if band and band.mode else "nfm"))
        if mode not in MODES:
            raise RadioError(f"The mode is one of {', '.join(MODES)}.", "bad_mode")
        squelch = raw.get("squelch_db")
        try:
            squelch_db = float(squelch) if squelch not in (None, "") else None
        except (TypeError, ValueError) as e:
            raise RadioError("The squelch is a level in dB, e.g. -40.", "bad_squelch") from e
        try:
            channel_hz = None if mode == "wfm" else _channel_hz(raw) or _band_channel_hz(band, mode)
        except RadioError as e:
            raise RadioError(str(e), "bad_channel") from e
        tuning = Tuning(freq, mode, squelch_db=squelch_db, channel_hz=channel_hz)
        privacy, band = _class_of(tuning, region)  # its class, as wide as it is heard
        wanted = self._wanted(raw.get("receiver"))
        # Under the keeper's lock: no claim, move or pause between the look and the ride.
        with self.app._lock, self._lock:
            if self.app.paused_since is not None:
                raise RadioError(PAUSED, "paused")
            kept = self._kept_at(tuning, wanted)
            rx = None
            if kept is None:  # what isn't kept is heard only with its class confirmed
                self._check_class(tuning, region, privacy, bool(raw.get("acknowledge")))
                rx = self._ride(tuning, wanted)
            else:
                self._acks.add(privacy)  # kept in its class: confirmed when it was kept
                run = self.app.pipeline.tuning(kept)
                mode, squelch_db = run.mode, run.squelch_db
            self._begin(rx, kept, tuning, mode, squelch_db, privacy, band)
            receiver = self._receiver()
        event(log, "ear_on", mode=mode, receiver=receiver, kept=kept, privacy=privacy,
              **logged_where(privacy, mhz=freq / 1e6))  # fmt: skip
        self._publish()
        return self.view()

    def scan(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Hear whoever talks (``POST /m/ear/scan``): listen on the channels ``freqs_mhz``
        (``mode``, ``channel_khz``, ``threshold_db``, ``hold_s`` as the hand tuner's scan takes
        them) and play whichever one someone talks on, replacing what plays. It listens on one
        receiver, as it is: the one the ear plays on if its window holds any of them, else the
        one whose window holds the most (``device``: only that one), riding it if it runs or
        opening it where it is saved if it is free, as ``play`` does; never one a kept station
        needs moved, nor one a scan, the hand tuner or a look around has. The channels its window
        doesn't hold, or holds on its centre, are left out and counted (``skipped``). Each one's
        class needs confirming as ``play``'s does. Refused with a code: ``band`` (no receiver's
        window holds any; ``nearest`` as ``play``'s ``no_receiver``), ``looking`` (only one a look
        around has does), ``held`` (only one a scan, the hand tuner or another program has),
        ``no_receiver`` (only one that can't run), ``set_aside`` (only one set aside for another
        program), ``acknowledge``, ``bad_frequency``,
        ``bad_mode``, ``bad_channel``, ``paused``."""
        if self.app.paused_since is not None:
            raise RadioError(PAUSED, "paused")
        if not isinstance(raw.get("freqs_mhz"), list) or not raw["freqs_mhz"]:
            raise RadioError("Give the channels to listen to, as a list in MHz, e.g. "
                             "[446.00625, 446.01875].", "bad_frequency")  # fmt: skip
        try:
            ask = ScanAsk.of(raw, MODES)
        except LiveError as e:
            raise RadioError(str(e), e.code) from e
        region, _ = self.app.radio.region()
        wanted = self._wanted(raw.get("device") or raw.get("receiver"))
        ack, classes = bool(raw.get("acknowledge")), {}

        def check(f: int) -> None:  # once per class, as play asks: remembered for the run
            t = ask.tuning(f)
            classes[f] = _class_of(t, region)
            self._check_class(t, region, classes[f][0], ack)

        with self.app._lock, self._lock:
            if self.app.paused_since is not None:
                raise RadioError(PAUSED, "paused")
            d, dev = self._scan_on(ask, wanted)
            scan = ask.start(d.id, dev.config if dev is not None else d, check=check,
                             spurs=self.app.radio.catalog.spurs(d.serial))  # fmt: skip
            # Where it waits for someone to talk: its first channel not locked out.
            first = next((f for f in scan.freqs if f not in scan.locked_out), scan.freqs[0])
            t = ask.tuning(first)
            rx = self._on(dev, t) if dev is not None else self._open(d, t)
            if rx is None:
                raise cant_run(d, f"Receiver {receiver_name(d.id)}")
            rx.scan = scan  # before it is attached: its first block scans
            self._begin(rx, None, t, ask.mode, None, *classes[first])
            assert self._state is not None
            self._state["_classes"] = classes
        event(log, "ear_scan", receiver=d.id, mode=ask.mode, channels=len(scan.freqs),
              skipped=scan.skipped, locked_out=len(scan.locked_out))  # fmt: skip
        self._publish()
        return self.view()

    def stop_scan(self) -> dict[str, Any] | None:
        """``DELETE /m/ear/scan``: Hear whoever talks ends, and the ear goes on hearing the
        channel it is on."""
        with self._lock:
            rx = self._rx
            if rx is not None and rx.scan is not None:
                rx.scan = None
                event(log, "ear_scan_off", receiver=rx.device.config.id)
        self._publish()
        return self.view()

    def lock_out(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """``POST /m/ear/scan/lockout`` ``{mhz, on}``: skip (``on``, the default) or stop
        skipping the scan's channel nearest ``mhz``. Skipped while the ear is on it, the ear
        goes to the first channel not skipped, to wait there for someone to talk."""
        try:
            freq = frequency_hz(raw.get("mhz"))
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_frequency") from e
        with self._lock:
            rx = self._rx if self.playing() else None
            scan = rx.scan if rx is not None else None
            if rx is None or scan is None:
                raise RadioError(f"{SCAN} isn't on: start it first.", "not_scanning")
            f = scan.lock_out(freq, bool(raw.get("on", True)))
            if f in scan.locked_out and rx.tuning.freq_hz == f:
                other = next((x for x in scan.freqs if x not in scan.locked_out), None)
                if other is not None:
                    rx.tuning = Tuning(other, scan.mode, channel_hz=scan.channel_hz)
                    self._follow(rx)
        self._publish()
        return self.view()

    def stop(self) -> None:
        """``DELETE /m/ear``: nothing plays, nothing is shown."""
        with self._lock:
            self._stop(None)
            self._state = None
        self._publish()

    def view(self) -> dict[str, Any] | None:
        """What the ear plays, or played until it stopped by itself (``stopped`` says why)."""
        with self._lock:
            state, rx = self._state, self._rx
            if state is None:
                return None
            out = {k: v for k, v in state.items() if not k.startswith("_")}
            out["receiver"] = self._receiver() if state["stopped"] is None else state.get("_on")
            # Hear whoever talks: as the hand tuner's scan says it, while it runs.
            scan = rx.scan if rx is not None and state["stopped"] is None else None
            out["scan"] = scan.to_dict() if scan is not None else None
            out["skipped"] = scan.skipped if scan is not None else None
        live = state["stopped"] is None
        out["retention"] = self._retention(state["kept"] if live else None)
        signal = squelch = rds = None
        if live and state["kept"] is not None:
            now = self.app.pipeline.status()["stations"].get(state["kept"]) or {}
            signal, squelch, rds = now.get("signal_db"), now.get("squelch_open"), now.get("rds")
        elif live and rx is not None and rx.health.connected:
            h = rx.health
            signal = round(h.signal_db, 1) if h.signal_db is not None else None
            squelch = h.squelch_open if state["mode"] != "wfm" else None
            rds = h.rds if state["mode"] == "wfm" else None
        out.update(signal_db=signal, squelch_open=squelch, rds=rds)
        hearing = self._hearing if live else None
        hears = hearing.hears if hearing is not None else None
        # A scan waits on quiet channels: no station is offered meanwhile.
        offer = hears == NOISE and scan is None
        nearest = self._nearest_mark(state["_tuning"]) if offer else None
        level = hearing.level if hearing is not None else None
        out.update(over_floor_db=level, hears=hears, nearest_mark=nearest)
        return out

    def feed(self, samples: np.ndarray) -> None:
        """Every chunk of the ear's audio, on the thread it comes on: what it hears is read now
        and then from its receiver's waterfall, it goes out lower while that is only noise,
        and on to the page."""
        hearing, state = self._hearing, self._state
        if hearing is not None and state is not None:
            hearing.listen(samples)
            now = time.time()
            if now - self._level_at >= LEVEL_EVERY_S:
                self._level_at = now
                if hearing.update(self._level(state["_tuning"]), now):
                    threading.Thread(target=self._publish, daemon=True).start()
            samples = hearing.apply(samples)
        self.tap.feed(samples)

    def playing(self) -> bool:
        with self._lock:
            return self._state is not None and self._state["stopped"] is None

    # -- from the app ---------------------------------------------------------------------------

    def let_go(self, device_id: str, *, wait: bool = True) -> None:
        """A scan or the hand tuner takes receiver ``device_id``: if the ear rides it, it stops
        (``replaced``); with ``wait``, until rtl_sdr has let the dongle go, if nothing else
        holds it."""
        with self._lock:
            rx = self._rx
            if rx is None or rx.device.config.id != device_id:
                return
            self._stop(REPLACED)
        if wait and not rx.device.in_use:
            rx.device.wait_closed(LET_GO_S)
        self._publish()

    def set_aside(self, device_id: str) -> bool:
        """Receiver ``device_id`` is set aside for another program: if the ear plays on it (a
        kept station's included), it stops (``set_aside``), until rtl_sdr has let the dongle
        go if nothing else holds it. True if it did."""
        with self._lock:
            if not self.playing() or self._receiver() != device_id:
                return False
            rx = self._rx
            self._stop(SET_ASIDE)
        if rx is not None and not rx.device.in_use:
            rx.device.wait_closed(LET_GO_S)
        self._publish()
        return True

    def pause(self) -> None:
        """Listening pauses: the ear stops, and nothing is left to show."""
        with self._lock:
            rx = self._rx
            self._stop(None)
            self._state = None
        if rx is not None and not rx.device.in_use:
            rx.device.wait_closed(LET_GO_S)

    def kept_stopped(self, station_id: str) -> None:
        """Kept station ``station_id`` stopped (``Hub.stop_station``): if the ear played it, it
        goes on from a running receiver that holds the frequency, else it stops (``moved``)."""
        with self._lock:
            state = self._state
            if self.kept != station_id or state is None or state["stopped"] is not None:
                return
            run = self.app.pipeline.tuning(station_id)
            state["_on"] = run.device.id if run is not None else None
            self.kept = None
            try:
                # Never opens a dongle here: a station stops on a pause, a move, a close.
                rx = self._ride(state["_tuning"], None, open_free=False)
            except RadioError:
                self._stop(MOVED)
            else:
                self._rx = rx
                rx.device.attach(rx)  # type: ignore[arg-type]
                state["kept"] = None
        threading.Thread(target=self._publish, daemon=True).start()

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            self._stop(None)
            self._state = None

    # -- inside --------------------------------------------------------------------------------

    def _watch_listeners(self) -> None:
        """Stop an ear nobody has listened to for ``UNHEARD_S``; done once nothing plays."""
        while not self._closed.wait(min(1.0, UNHEARD_S / 4)):
            with self._lock:
                if not self.playing():
                    self._watcher = None
                    return
                now = time.monotonic()
                if self.tap.listeners:
                    self._unheard_since = None
                    continue
                if self._unheard_since is None:
                    self._unheard_since = now
                if now - self._unheard_since < UNHEARD_S:
                    continue
                self._stop(UNHEARD)
            self._publish()

    def _receiver(self) -> str | None:
        """The receiver the ear rides on now (a kept station's: the one writing it)."""
        if self._rx is not None:
            return self._rx.device.config.id
        if self.kept is not None:
            run = self.app.pipeline.tuning(self.kept)
            return run.device.id if run is not None else None
        return None

    def _check_class(self, t: Tuning, region: str, privacy: str, ack: bool) -> None:
        try:
            # Once per kind, kept for the kind (radio/confirmations.py): taken back, it asks
            # again.
            radio_policy(t.freq_hz, t.mode, region, ack, f"{mhz_text(t.freq_hz / 1e6)} MHz",
                         t.width_hz)  # fmt: skip
        except ConfigError as e:
            said = str(e).split(": ", 1)[-1].replace(" Set acknowledge = true to confirm",
                                                     " Confirm")  # fmt: skip
            raise RadioError(sentence(said), getattr(e, "code", None) or "refused",
                             **{"privacy": privacy, **getattr(e, "extra", {})}) from e  # fmt: skip
        if ack:
            self.app.confirm_listen(privacy, "page")
        self._acks.add(privacy)

    def _kept_at(self, t: Tuning, wanted: str | None) -> str | None:
        """A running kept station on the frequency in the same mode (on ``wanted``, if said):
        its audio is the ear's."""
        for s in self.app.config.stations:
            run = self.app.pipeline.tuning(s.id)
            if run is None or run.watch is not None or run.mode != t.mode:
                continue
            if wanted is not None and run.device.id != wanted:
                continue
            if abs(run.freq_hz - t.freq_hz) <= KEPT_WITHIN_HZ:
                return s.id
        return None

    def _wanted(self, receiver: Any) -> str | None:
        """The receiver asked for (only that one), or None for any; refused if there is none
        such."""
        wanted = str(receiver) if receiver else None
        if wanted is not None and not any(d.id == wanted for d in self.app.config.devices):
            raise RadioError(f"There is no receiver {wanted!r}.", "no_receiver", nearest=None)
        return wanted

    def _begin(self, rx: EarReceiver | None, kept: str | None, t: Tuning, mode: str,
               squelch_db: float | None, privacy: str, band: str | None) -> None:  # fmt: skip
        """Under both locks: from now ``rx`` plays ``t`` (or kept station ``kept``'s audio
        does), replacing what played. The new one first, then the old one goes: a dongle only
        it kept on stays on."""
        old, self._rx, self.kept = self._rx, rx, kept
        if rx is not None:
            rx.device.attach(rx)  # type: ignore[arg-type]
        if old is not None:
            old.close()
        if self._state is not None and self._state["stopped"] is None:
            event(log, "ear_off", why=REPLACED)
        self._state = {
            "mhz": t.freq_hz / 1e6, "mode": mode, "squelch_db": squelch_db,
            "kept": kept, "privacy": privacy, "band": band,
            "started": round(time.time(), 3), "stopped": None, "_tuning": t,
        }  # fmt: skip
        self._unheard_since = time.monotonic()  # the page has as long to start listening
        self._hearing, self._level_at = Hearing(wide=mode == "wfm"), 0.0
        if self._watcher is None or not self._watcher.is_alive():
            self._watcher = threading.Thread(target=self._watch_listeners, daemon=True,
                                             name="ear-listeners")  # fmt: skip
            self._watcher.start()

    def _scanned(self, rx: EarReceiver) -> None:
        """On the dongle's thread: its scan stopped on a channel (the demodulator is on it now)
        or let one go. The page is told; on a new talk, the ear says the channel it is on."""
        with self._lock:
            if rx is not self._rx or not self.playing():
                return
            if rx.scan is not None and rx.scan.holding is not None:
                self._follow(rx)
        threading.Thread(target=self._publish, daemon=True).start()  # not on the dongle's thread

    def _follow(self, rx: EarReceiver) -> None:
        """Under the lock: what the ear says it plays follows its demodulator (``mhz`` and the
        class there), and what it hears there is judged afresh once ``LEVEL_S`` of it has been
        heard: a voice that has just started isn't turned down as the quiet before it was."""
        state = self._state
        if state is None:
            return
        t = rx.tuning
        known = state.get("_classes", {}).get(t.freq_hz)
        privacy, band = known or (state["privacy"], state["band"])
        state.update(mhz=t.freq_hz / 1e6, privacy=privacy, band=band, _tuning=t)
        self._hearing = Hearing(wide=t.mode == "wfm")
        self._level_at = time.time() + LEVEL_S - LEVEL_EVERY_S

    def _scan_on(self, ask: ScanAsk, wanted: str | None) -> tuple[SdrDevice, Any]:
        """The receiver Hear whoever talks listens on, and its dongle if it runs (None: a free
        one, to open where it is saved). Of those the ear may ride or open whose window holds
        any of the channels: the one it plays on, else the one that holds the most, a running
        one before a free one, then the first. Else refused, saying why (``_no_window``)."""
        playing = self._receiver() if self.playing() else None
        found = [(d, dev, len(ask.inside(dev.config))) for d, dev in self._running(wanted)]
        found += [(d, None, len(ask.inside(d)))
                  for d in self._free(wanted, lambda cfg: bool(ask.inside(cfg)))]  # fmt: skip
        found = [x for x in found if x[2]]
        if not found:
            self._no_window(ask, wanted)
        order = [d.id for d in self.app.config.devices]
        d, dev, _ = min(found, key=lambda x: (x[0].id != playing, -x[2], x[1] is None,
                                              order.index(x[0].id)))  # fmt: skip
        return d, dev

    def _no_window(self, ask: ScanAsk, wanted: str | None) -> NoReturn:
        """Why no receiver the ear may take holds any of the channels: one whose window holds
        some is looking around (``looking``), held by a scan, the hand tuner or another program
        (``held``), or can't run (``no_receiver``); else no receiver's window holds any
        (``band``, naming each one's window as it is now, with ``nearest``, the receiver that
        could go there, as ``play``'s ``no_receiver`` gives it)."""
        from wavescribe.radio.keeper import ANOTHER_PROGRAM
        from wavescribe.radio.keeper import SET_ASIDE as SET_ASIDE_BY
        from wavescribe.radio.look import BY as LOOKING
        from wavescribe.sources import sdr

        windows: list[tuple[SdrDevice, SdrDevice]] = []
        for d in self.app.config.devices:
            if wanted is not None and d.id != wanted:
                continue
            dev = sdr.find_device(d.serial)
            cfg = dev.config if dev is not None and dev.in_use else d
            windows.append((d, cfg))
            if not ask.inside(cfg):
                continue
            name, by = receiver_name(d.id), self.app.keeper.held_by(d.id)
            if by == SET_ASIDE_BY:
                raise RadioError(f"{sdr.aside_words(name)} Use it again first, for {SCAN} to "
                                 "use it.", "set_aside", receiver=d.id)  # fmt: skip
            if by == LOOKING:
                raise RadioError(f"Receiver {name} is looking around: {SCAN} can start when the "
                                 "look is done or stopped.", "looking", receiver=d.id)  # fmt: skip
            if by is None and (sdr.trouble_of(d.serial) == sdr.BUSY
                               or self.app.radio.held_elsewhere().get(d.serial)):  # fmt: skip
                by = ANOTHER_PROGRAM
            if by is not None:
                raise RadioError(f"Receiver {name} hears those channels, but {by} has it just "
                                 f"now: {SCAN} can start once it is free.", "held",
                                 receiver=d.id, holder=by)  # fmt: skip
            raise cant_run(d, f"Receiver {name} hears those channels, but it")
        if not windows:
            raise RadioError("No receiver is set up: add one under Radio → My setup.",
                             "no_receiver", nearest=None)  # fmt: skip
        if len(windows) == 1:
            d, cfg = windows[0]
            where = f"what receiver {receiver_name(d.id)} hears now ({window_mhz(cfg)} MHz)"
        else:
            each = ", ".join(f"{receiver_name(d.id)} {window_mhz(cfg)}" for d, cfg in windows)
            where = f"what any receiver hears now ({each} MHz)"
        middle = ask.tuning((ask.freqs[0] + ask.freqs[-1]) // 2)  # where to hear them all
        raise RadioError(f"None of those channels is in {where}.", "band",
                         nearest=self._nearest(middle, wanted))  # fmt: skip

    def _ride(self, t: Tuning, wanted: str | None, *, open_free: bool = True) -> EarReceiver:
        """A demodulator, not attached yet, on a running receiver that holds ``t``, else (with
        ``open_free``, under ``App._lock``) on a free one that does where it is saved; else
        RadioError ``no_receiver`` with the nearest that could go there."""
        for _, dev in self._running(wanted):
            if holds(dev.config, t):
                return self._on(dev, t)
        for d in self._free(wanted, lambda cfg: holds(cfg, t)) if open_free else ():
            rx = self._open(d, t)
            if rx is not None:
                return rx
        self._refuse_aside(t, wanted)
        raise RadioError(
            f"No receiver holds {mhz_text(t.freq_hz / 1e6)} MHz where it is now: move one "
            "there first.", "no_receiver", nearest=self._nearest(t, wanted),
        )  # fmt: skip

    def _refuse_aside(self, t: Tuning, wanted: str | None) -> None:
        """RadioError ``set_aside`` when the receiver asked for, or one whose window where it is
        saved holds ``t``, is set aside for another program: no other could take it."""
        from wavescribe.radio.keeper import SET_ASIDE as SET_ASIDE_BY
        from wavescribe.sources import sdr

        for d in self.app.config.devices:
            asked = d.id == wanted or (wanted is None and holds(d, t))
            if asked and self.app.keeper.held_by(d.id) == SET_ASIDE_BY:
                raise RadioError(f"{sdr.aside_words(receiver_name(d.id))} Use it again first, to "
                                 "hear it there.", "set_aside", receiver=d.id)  # fmt: skip

    def _running(self, wanted: str | None) -> Iterator[tuple[SdrDevice, RtlSdrDevice]]:
        """The receivers running now that the ear may ride (only ``wanted``, if said), with
        their dongles: none in trouble, none the keeper says is held (a scan, the hand tuner,
        a look around)."""
        from wavescribe.sources import sdr

        for d in self.app.config.devices:
            if wanted is not None and d.id != wanted:
                continue
            dev = sdr.find_device(d.serial)
            if dev is None or not dev.in_use or dev.trouble is not None:
                continue
            if self.app.keeper.held_by(d.id) is None:
                yield d, dev

    def _free(self, wanted: str | None,
              fits: Callable[[SdrDevice], bool]) -> Iterator[SdrDevice]:  # fmt: skip
        """The free receivers the ear may open where they are saved (only ``wanted``, if said)
        and whose window there ``fits``: none held by a scan, the hand tuner or a look around,
        by another program, or that can't run."""
        from wavescribe.sources import sdr

        elsewhere: dict[str, Any] | None = None
        for d in self.app.config.devices:
            if wanted is not None and d.id != wanted:
                continue
            dev = sdr.find_device(d.serial)
            if (dev is not None and dev.in_use) or sdr.trouble_of(d.serial) in sdr.CANT_RUN:
                continue
            # The hand tuner has it in use, or claims it (held_by) while it opens it.
            if not fits(d) or self.app.keeper.held_by(d.id) is not None:
                continue
            if elsewhere is None:
                elsewhere = self.app.radio.held_elsewhere()
            if not elsewhere.get(d.serial):
                yield d

    def _open(self, d: SdrDevice, t: Tuning) -> EarReceiver | None:
        """A demodulator, not attached yet, on free receiver ``d`` opened for it where it is
        saved (as ``Views`` opens one to be looked at); None if it can't be opened now."""
        from wavescribe.sources import sdr

        if sdr.find_device(d.serial) is not None:
            sdr.forget_device(d.serial)  # idle, perhaps somewhere else: afresh where saved
        try:
            dev = sdr.shared_device(d)
        except ValueError:  # something opened it meanwhile, elsewhere
            return None
        return self._on(dev, t) if dev.available else None

    def _on(self, dev: RtlSdrDevice, t: Tuning) -> EarReceiver:
        """A demodulator, not attached yet, for ``t`` on running dongle ``dev``."""
        try:
            demodulator(dev.config, t)  # its reason now, not on the dongle's thread
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_channel") from e
        return EarReceiver(self, dev, t)

    def _nearest(self, t: Tuning, wanted: str | None) -> dict[str, Any] | None:
        """The receiver that could go where it hears ``t`` (``/move``, the person's act): one
        that can run and isn't held, writing nothing before one that writes, then the nearest;
        with the centre that holds ``t`` off the spike there."""
        writing = {run.device.id for s in self.app.config.stations
                   if (run := self.app.pipeline.tuning(s.id)) is not None}  # fmt: skip
        best: tuple[tuple[bool, int, str], str, int] | None = None
        for r in self.app.keeper.receivers(self.app.config):
            if not r.free or (wanted is not None and r.id != wanted):
                continue
            # Where its tuner can be set: never in a gap between its ranges (an E4000's)
            centre = within(t.freq_hz - OFF_CENTRE_HZ[t.mode], r.tunes)
            if not holds_at(centre, r.sample_rate, t):
                continue
            key = (r.id in writing, abs(r.center_hz - t.freq_hz), r.id)
            if best is None or key < best[0]:
                best = (key, r.id, centre)
        return None if best is None else {"id": best[1], "center_mhz": best[2] / 1e6}

    def _ended(self, rx: EarReceiver, why: str) -> None:
        """On the dongle's thread: the demodulator can't go on (``why``)."""
        with self._lock:
            if rx is not self._rx:
                rx.close()  # one let go meanwhile: closing it again changes nothing
                return
            self._stop(why)
        threading.Thread(target=self._publish, daemon=True).start()  # not on the dongle's thread

    def _stop(self, why: str | None) -> None:
        """Under the lock: let go of what plays, and end the page's audio. The state, if it
        stays, says ``why`` and the receiver it was on."""
        rx, kept = self._rx, self.kept
        on = rx.device.config.id if rx is not None else self._receiver()
        self._rx, self.kept = None, None
        if rx is not None:
            rx.close()
        self.tap.close()
        state = self._state
        if state is not None and state["stopped"] is None and why is not None:
            state["stopped"] = why
            state.setdefault("_on", on)
            event(log, "ear_off", why=why, receiver=state["_on"], kept=kept)

    def _device(self) -> tuple[str, Any] | None:
        """The receiver the ear rides on now and its dongle, while it runs."""
        from wavescribe.sources import sdr

        rid = self._receiver()
        d = next((x for x in self.app.config.devices if x.id == rid), None)
        dev = sdr.find_device(d.serial) if d is not None else None
        return (d.id, dev) if d is not None and dev is not None and dev.in_use else None

    def _level(self, t: Tuning) -> float | None:
        """dB over its receiver's floor at the frequency, from the last ``LEVEL_S`` of the
        waterfall (``hearing.over_floor``)."""
        on = self._device()
        session = on[1].session if on is not None else None
        place = session.place if session is not None else None
        if place is None:
            return None
        _, lines = session.lines(time.time() - LEVEL_S)
        half = on[1].config.sample_rate / 2
        return over_floor(lines, place.center_hz - half, place.center_hz + half, t.freq_hz,
                          WFM_HALF_HZ if t.mode == "wfm" else t.width_hz / 2)  # fmt: skip

    def _nearest_mark(self, t: Tuning) -> dict[str, Any] | None:
        """While only noise is heard: the nearest mark on the air now in the same receiver's
        window that may be heard (``kind_rules``' ``ear``: a kind that asks first once the
        person has confirmed listening to it; digital radio gives no sound), the frequency
        itself left out."""
        from wavescribe.radio import offers

        on = self._device()
        if on is None:
            return None
        rid, dev = on
        half = dev.config.sample_rate / 2
        got = self.app.marks.view(dev.config.center_hz - half, dev.config.center_hz + half, rid)
        own = WFM_HALF_HZ if t.mode == "wfm" else t.width_hz / 2
        near = [m for m in got["marks"] if m["state"] in ("here", "active")
                and offers.offer(m["privacy"], "ear")["now"]  # the page's rule: kind_rules
                and abs(m["freq_hz"] - t.freq_hz) > own]  # fmt: skip
        m = min(near, key=lambda m: abs(m["freq_hz"] - t.freq_hz), default=None)
        return {"freq_hz": m["freq_hz"], "name": m["name"]} if m is not None else None

    def _retention(self, kept: str | None) -> str:
        if kept is not None:
            station = next((s for s in self.app.config.stations if s.id == kept), None)
            return f"your station {station.name}" if station is not None else NOT_KEPT_LINE
        return NOT_KEPT_LINE  # the ear keeps nothing of any kind; a station keeps by its kind

    def _publish(self) -> None:
        hub = getattr(self.app, "hub", None)
        if hub is not None:
            hub.publish("status", hub.status())


# Why a receiver can't run, as its trouble says (sources/sdr.py), and what to do.
CANT_RUN = {
    "unplugged": "isn't plugged in: plug it in, then try again.",
    "busy": "is open in another program: close it there, then try again.",
}
CANT_OPEN = ("couldn't be opened: unplug it, wait a few seconds and plug it in again, then try "
             "again.")  # fmt: skip


def cant_run(d: SdrDevice, lead: str) -> RadioError:
    """Receiver ``d`` can't be opened, in a sentence after ``lead`` that says why and what to
    do: code ``no_receiver`` (``nearest`` none: this is the one), with ``trouble``, its trouble
    (``unplugged``, ``busy``, ``failed``, or None when none is known)."""
    from wavescribe.sources import sdr

    trouble = sdr.trouble_of(d.serial)
    said = CANT_RUN.get(trouble or "", CANT_OPEN)
    return RadioError(f"{lead} {said}", "no_receiver", receiver=d.id, nearest=None,
                      trouble=trouble)  # fmt: skip
