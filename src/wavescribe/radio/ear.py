# SPDX-License-Identifier: Apache-2.0
"""The Ear: what plays by hand, one at a time for the whole app (``/audio/ear.pcm``).

It rides a receiver whose window holds the frequency, one that runs already or else a free one
opened for it where it is saved (as a waterfall looked at opens one). Where none does, it
borrows one, as the hand tuner does with ``pause``: a receiver that can tune there opens at a
centre of its own for as long as the ear plays, its saved centre untouched, and goes back by
itself when the ear ends (``Loan``). One that writes nothing goes at once; one that would stop
something (stations written or listened to, a watch, the alerts on them) goes only when the call
says ``take`` or the remembered choice (``radio.ear.take``) is "always", else the play is
refused with code ``would_stop`` saying what would stop. What it stops is paused
(``RadioService._pause``) and starts again on every end of the ear: stopped, replaced, nobody
listening, its dongle gone, listening paused (then on resume), serve ending (then at the next
start). A receiver looking around or scanning is never borrowed unasked (``looking``; with
``stop_look`` the look ends first). ``keep`` makes the loan a move of the person's
(``admin.move_receiver``). While lent, a receiver writes the kept stations its window holds
where the loan has it (radio/keeper.py ``lent``): those are the loan's own, so taking the lent
receiver further asks nothing about them, and they aren't among what it paused. Adding or
starting a station on a lent receiver keeps the loan as its place, or ends it
(``end_loan``; radio/service.py). Where a kept station is on the
frequency, its audio is played as it is, with nothing more demodulated. Elsewhere one
demodulator (``LiveReceiver``) sits on the dongle beside the stations, as the hand tuner's does,
and keeps the dongle on while it plays; when it stops, the dongle is let go unless something
else started on it. A new ear replaces the one playing, on the same audio.

Any frequency a receiver reaches plays, as on an ordinary radio: digital radio too, which
sounds like noise, since nothing here decodes it (``offers.DIGITAL_NOTE``, beside Hear it).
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

import dataclasses
import logging
import threading
from collections.abc import Callable, Collection, Iterator
from typing import TYPE_CHECKING, Any, NamedTuple, NoReturn

import numpy as np

from wavescribe.clock import Clock, clock_of, pause
from wavescribe.config import EAR_ID, SdrDevice
from wavescribe.dsp import (
    BAD_MODE,
    MODES,
    OFF_CENTRE_HZ,
    check_tunable,
    frequency_hz,
    in_band,
    off_centre,
)
from wavescribe.log import event
from wavescribe.radio.bandplan import (
    centre_off,
    hear_squelch_db,
    kind_given,
    logged_centre,
    logged_where,
    lookup,
    may_tell_where,
    mhz_text,
    note_at,
    one_path,
)
from wavescribe.radio.hearing import LEVEL_S, NOISE, WFM_HALF_HZ, Hearing, over_floor
from wavescribe.radio.live import (
    LiveError,
    LiveReceiver,
    Scan,
    ScanAsk,
    Tuning,
    _channel_hz,
    band_channel_hz,
    demodulator,
    window_mhz,
)
from wavescribe.radio.service import RadioError, require_listen
from wavescribe.radio.words import (
    A_STATION,
    given_names,
    joined,
    receiver_name,
    sentence,
    squelch_said,
    them,
    told_names,
)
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
BY = "Hear it"  # what has a receiver lent to the ear, as the keeper says it (``held_by``)
TAKE = ("ask", "always")  # ``radio.ear.take``: whether hearing may stop what a receiver runs
GIVE_BACK_S = 5.0  # how long giving a receiver back waits for its dongle to be let go
LOOK_BY = "a look there"  # what has a receiver lent to be looked at elsewhere (``look_there``)
LOOK_IDLE_S = 60.0  # a receiver lent to be looked at goes back this long after the last look
LOOK_EVERY_S = 1.0  # how often the receivers lent to be looked at are checked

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
        with scan.lock:  # read and written at once: a ``drop`` between would be undone
            kept = [
                f
                for f in scan.freqs
                if holds(cfg, Tuning(f, scan.mode, channel_hz=scan.channel_hz))
            ]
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


def _not_digital(ask: ScanAsk, region: str) -> tuple[ScanAsk, int]:
    """``ask`` without its channels of digital radio, and how many there were: nothing here
    decodes it, so nobody is ever heard talking there. Hear it plays one, as any frequency.
    Refused (``fact``) where every channel is digital: there is nothing to listen on."""
    from wavescribe.radio import offers

    kept = tuple(f for f in ask.freqs if _class_of(ask.tuning(f), region)[0] != "digital")
    if not kept:
        raise RadioError(
            f"{SCAN} skips digital radio, and every one of those channels is digital. "
            f"{offers.DIGITAL_NOTE} Press Hear it on one to listen yourself.",
            "fact",
            kind="digital",
        )
    return dataclasses.replace(ask, freqs=kept), len(ask.freqs) - len(kept)


def holds(cfg: SdrDevice, t: Tuning) -> bool:
    """Whether a dongle tuned as ``cfg`` hears ``t``: inside its window, off its centre."""
    return holds_at(cfg.center_hz, cfg.sample_rate, t)


def holds_at(center_hz: int, rate: int, t: Tuning) -> bool:
    return in_band(t.freq_hz, center_hz, rate, t.mode) and off_centre(
        t.freq_hz, center_hz, t.mode, t.channel_hz
    )


class EarOn(NamedTuple):
    """Where Hear it plays now (``Ear.on``)."""

    receiver: str | None  # the receiver it plays on, lent to it or not; None: it doesn't play
    kind: str | None  # the kind of radio it plays
    lent: bool  # the receiver is lent to it: its saved place is elsewhere


class Ear:
    def __init__(self, app: App) -> None:
        self.app = app
        self._clock = clock_of(app)
        self.tap = app.hub.tap(EAR_ID)
        self.kept: str | None = None  # the kept station whose audio is the ear's (Hub.on_audio)
        self._lock = threading.RLock()
        # One play at a time: the same frequency asked again meanwhile (a second click, a
        # request sent twice) waits for it, and is then what plays (``_same``).
        self._one_play = threading.Lock()
        self._acks: set[str] = set()  # classes confirmed for this run
        self._rx: EarReceiver | None = None
        self._state: dict[str, Any] | None = None
        self._unheard_since: float | None = None  # monotonic: since when nobody has listened
        self._closed = threading.Event()
        self._watcher: threading.Thread | None = None
        self._hearing: Hearing | None = None  # what it hears, in words, while it plays
        self._level_at = 0.0
        # The receiver lent to it, while one is: {device, serial, was_hz, center_hz, paused}.
        self._loan: dict[str, Any] | None = None
        # Receivers lent to be looked at elsewhere (``look_there``), by id: as ``_loan``, with
        # the ``monitor`` that keeps the dongle drawing and ``since`` (monotonic).
        self._looks: dict[str, dict[str, Any]] = {}
        self._look_watcher: threading.Thread | None = None

    # -- from the page ------------------------------------------------------------------------

    def play(
        self, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """Hear ``mhz`` (``POST /m/ear``) on the running receiver that holds it (``receiver``:
        only that one), replacing what plays. ``squelch_db``: a fixed level, None for
        automatic, or left out for the band's (``Band.hear_squelch``: open, ``HEAR_OPEN_DB``,
        where an ordinary radio plays hiss); a kept station's audio keeps its own. Refused
        with a code: ``acknowledge`` (its class
        needs confirming), ``no_receiver`` (none running holds it; ``nearest`` is the receiver
        that could go there, or None), ``set_aside`` (only one set aside for another program
        would, or the one asked for is), ``bad_frequency``, ``not_reached``, ``bad_mode``,
        ``bad_squelch``, ``bad_channel``, ``paused``; ``terms`` on a home where the terms of use
        were never accepted (terms.py). ``kinds``: the kinds of radio the caller may be given
        (None: every kind); what it says would stop, and the loan's ``paused``, name only
        stations of those kinds (``words.told_names``)."""
        from wavescribe import terms

        terms.check("receiver", carrying_on=True)
        if self.app.paused_since is not None:
            raise RadioError(PAUSED, "paused")
        region, _ = self.app.radio.region()
        try:
            freq = frequency_hz(raw.get("mhz"))
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_frequency") from e
        try:  # some receiver's reach: which one plays it is found below
            check_tunable(freq)
        except ValueError as e:
            raise RadioError(sentence(str(e)), "not_reached") from e
        band = lookup(freq, region)
        mode = str(raw.get("mode") or (band.mode if band and band.mode else "nfm"))
        if mode not in MODES:
            raise RadioError(sentence(BAD_MODE), "bad_mode")
        squelch = raw.get("squelch_db")
        try:
            squelch_db = float(squelch) if squelch not in (None, "") else None
        except (TypeError, ValueError) as e:
            raise RadioError("The squelch is a level in dB, e.g. -40.", "bad_squelch") from e
        if "squelch_db" not in raw:  # not chosen: the band's own
            squelch_db = hear_squelch_db(band, mode)
        try:
            channel_hz = None if mode == "wfm" else _channel_hz(raw) or band_channel_hz(band, mode)
        except RadioError as e:
            raise RadioError(str(e), "bad_channel") from e
        tuning = Tuning(freq, mode, squelch_db=squelch_db, channel_hz=channel_hz)
        privacy, band = _class_of(tuning, region)  # its class, as wide as it is heard
        wanted = self._wanted(raw.get("receiver"))
        take = bool(raw.get("take")) or self.take() == "always"
        stop_look = bool(raw.get("stop_look"))
        with self._one_play:
            same = self._same(tuning, wanted, kinds)
            if same is not None:
                return same
            receiver, kept, mode = self._play(
                raw, tuning, wanted, take, stop_look, region, privacy, band, squelch_db, kinds
            )
        # Where, only as its class lets the log say (a frequency no band plan lists counts as
        # private radio); that no band plan lists it is said either way.
        where = logged_where(privacy, mhz=freq / 1e6, band=band)
        if band is None:
            where["band"] = None
        event(
            log,
            "ear_on",
            mode=mode,
            receiver=receiver,
            kept=kept,
            privacy=privacy,
            listed=band is not None,
            **where,
        )
        self._publish()
        return self.view(kinds=kinds)

    def _same(
        self, t: Tuning, wanted: str | None, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """What plays, where it plays ``t`` already as asked (on ``wanted``, if said), not going
        round channels: asked again, it goes on as it is, rather than starting afresh (a
        borrowed receiver's dongle would start again). None where something else plays."""
        with self._lock:
            state, rx = self._state, self._rx
            if state is None or state["stopped"] is not None or state["_tuning"] != t:
                return None
            if (rx is not None and rx.scan is not None) or (
                wanted is not None and self._receiver() != wanted
            ):
                return None
            self._unheard_since = self._clock.monotonic()  # the page has as long again to listen
        return self.view(kinds=kinds)

    def _play(
        self,
        raw: dict[str, Any],
        tuning: Tuning,
        wanted: str | None,
        take: bool,
        stop_look: bool,
        region: str,
        privacy: str,
        band: str | None,
        squelch_db: float | None,
        kinds: Collection[str] | None,
    ) -> tuple[str | None, str | None, str]:
        """``play`` from its checks on: the ride or the loan, and the start. The receiver it
        plays on, the kept station whose audio it is, and the mode. ``kinds`` as ``play`` takes
        it."""
        mode = tuning.mode
        for _ in range(2):  # a second time only after a look it was asked to stop has ended
            # Under the keeper's lock: no claim, move or pause between the look and the ride.
            with self.app._lock, self._lock:
                if self.app.paused_since is not None:
                    raise RadioError(PAUSED, "paused")
                kept = self._kept_at(tuning, wanted)
                rx, lend = None, None
                if kept is None:  # what isn't kept is heard only with its class confirmed
                    try:
                        self._check_class(tuning, region, privacy, bool(raw.get("acknowledge")))
                    except RadioError as e:  # what taking a receiver would stop, asked at once
                        if e.code == "acknowledge" and not take:
                            self._also_would_stop(e, tuning, wanted, kinds)
                        raise
                    rx = self._find_ride(tuning, wanted)
                    if rx is None:  # none holds it: one is borrowed, or it is refused why
                        # The receiver for it, set aside for another program, is said first:
                        # none is taken from what it runs in its place.
                        self._refuse_aside(tuning, wanted)
                        lend = self._loan_plan(tuning, wanted, take, stop_look, kinds)
                else:
                    self._acks.add(privacy)  # kept in its class: confirmed when it was kept
                    run = self.app.pipeline.tuning(kept)
                    mode, squelch_db = run.mode, run.squelch_db
                if lend is None:
                    self._begin(rx, kept, tuning, mode, squelch_db, privacy, band)
                    receiver = self._receiver()
                    break
            if lend == "stop_look":  # outside the locks: the look ends, then it is asked again
                self._stop_looking()
                stop_look = False
                continue
            # Outside the locks, as the hand tuner does: what it stops ends meanwhile.
            d, centre = lend
            rx = self._lend(d, centre, tuning, take, privacy, kinds)
            with self.app._lock, self._lock:
                self._begin(rx, None, tuning, mode, squelch_db, privacy, band)
                receiver = self._receiver()
            break
        else:  # the look didn't let it go
            raise RadioError(
                "The look around is still ending: try again in a moment.", "looking", left_s=None
            )
        return receiver, kept, mode

    def scan(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Hear whoever talks (``POST /m/ear/scan``): listen on the channels ``freqs_mhz``
        (``mode``, ``channel_khz``, ``threshold_db``, ``hold_s`` as the hand tuner's scan takes
        them) and play whichever one someone talks on, replacing what plays. It listens on one
        receiver, as it is: the one the ear plays on if its window holds any of them, else the
        one whose window holds the most (``device``: only that one), riding it if it runs or
        opening it where it is saved if it is free, as ``play`` does; never one a kept station
        needs moved, nor one a scan, the hand tuner or a look around has. The channels its window
        doesn't hold, or holds on its centre, are left out and counted (``skipped``), and so are
        its channels of digital radio, wherever they are (``skipped_digital``). Each one's class
        needs confirming as ``play``'s does. Refused with a code: ``band`` (no receiver's
        window holds any; ``nearest`` as ``play``'s ``no_receiver``), ``looking`` (only one a look
        around has does), ``held`` (only one a scan, the hand tuner or another program has),
        ``no_receiver`` (only one that can't run), ``set_aside`` (only one set aside for another
        program), ``acknowledge``, ``fact`` (every channel is digital radio: nobody is heard
        talking there), ``bad_frequency``, ``bad_mode``, ``bad_channel``, ``paused``;
        ``terms`` as ``play``'s."""
        from wavescribe import terms

        terms.check("receiver", carrying_on=True)
        if self.app.paused_since is not None:
            raise RadioError(PAUSED, "paused")
        if not isinstance(raw.get("freqs_mhz"), list) or not raw["freqs_mhz"]:
            raise RadioError(
                "Give the channels to listen to, as a list in MHz, e.g. [446.00625, 446.01875].",
                "bad_frequency",
            )
        try:
            ask = ScanAsk.of(raw, MODES)
        except LiveError as e:
            raise RadioError(str(e), e.code) from e
        region, _ = self.app.radio.region()
        ask, digital = _not_digital(ask, region)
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
            scan = ask.start(
                d.id,
                dev.config if dev is not None else d,
                check=check,
                spurs=self.app.radio.catalog.spurs(d.serial),
                started=self._clock(),
            )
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
            self._state["_digital"] = digital
        event(
            log,
            "ear_scan",
            receiver=d.id,
            mode=ask.mode,
            channels=len(scan.freqs),
            skipped=scan.skipped,
            skipped_digital=digital,
            locked_out=len(scan.locked_out),
        )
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

    def leave_out(self, kind: str) -> tuple[str, bool] | None:
        """Listening to ``kind`` taken back: Hear whoever talks leaves its channels of it out
        at once, so it never stops on one again (``Scan.drop``). Its receiver, and whether the
        scan goes on with its other channels (False: none was left, so it stopped, and the ear
        stays on the channel it is on); None when it had none of them."""
        with self._lock:
            rx, state = self._rx, self._state
            scan = rx.scan if rx is not None else None
            if rx is None or scan is None or state is None:
                return None
            classes = state.get("_classes") or {}
            if not scan.drop(lambda f: classes.get(f, ("private", None))[0] == kind):
                return None
            device_id = rx.device.config.id
            if not scan.freqs:
                rx.scan = None
                event(log, "ear_scan_off", receiver=device_id, why="taken_back")
        self._publish()
        return device_id, bool(scan.freqs)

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

    def view(self, *, kinds: Collection[str] | None = None) -> dict[str, Any] | None:
        """What the ear plays, or played until it stopped by itself (``stopped`` says why)."""
        with self._lock:
            state, rx = self._state, self._rx
            if state is None:
                return None
            out = {k: v for k, v in state.items() if not k.startswith("_")}
            out["receiver"] = self._receiver() if state["stopped"] is None else state.get("_on")
            # Hear whoever talks: as the hand tuner's scan says it, while it runs.
            scan = rx.scan if rx is not None and state["stopped"] is None else None
            out["scan"] = scan.to_dict(self._clock()) if scan is not None else None
            out["skipped"] = scan.skipped if scan is not None else None
            out["skipped_digital"] = state.get("_digital", 0) if scan is not None else None
        live = state["stopped"] is None
        out["retention"] = self._retention(state["kept"] if live else None, kinds)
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
        # Its own squelch, where it demodulates (not a kept station's, which keeps its own):
        # said while closed, with the level that opens it.
        own = live and state["kept"] is None and state["mode"] != "wfm"
        out.update(squelch_said(own, squelch))
        hearing = self._hearing if live else None
        hears = hearing.hears if hearing is not None else None
        # A scan waits on quiet channels: no station is offered meanwhile.
        offer = hears == NOISE and scan is None
        nearest = self._nearest_mark(state["_tuning"], kinds) if offer else None
        level = hearing.level if hearing is not None else None
        out.update(over_floor_db=level, hears=hears, nearest_mark=nearest)
        # Where voice is single sideband: listening in AM gives noise rather than words.
        out["note"] = note_at(round(state["mhz"] * 1e6), self.app.radio.region()[0])
        out["loan"] = self._loan_view(kinds) if live else None
        return out

    def keep(self, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """``POST /api/v1/radio/ear/keep``: the receiver lent to the ear stays where it went, as
        a move of the person's (``admin.move_receiver``, pinned stations included): its saved
        centre is there from now. What the loan paused and the new place hears starts again;
        the rest stops until a receiver hears it, said once (``stopped``, ``words``). Refused
        with code ``no_loan`` when no receiver is lent. ``kinds``: the kinds of radio the caller
        may be given (None: every kind); ``words`` say where it stays only in one of them."""
        from wavescribe.admin import move_receiver

        with self._lock:
            loan = self._loan if self.playing() else None
            if loan is None:
                raise RadioError(
                    "No receiver is lent to Hear it: there is nothing to keep.", "no_loan"
                )
            self._loan = None  # the move is the person's now: nothing gives it back
        try:
            moved = move_receiver(
                self.app, loan["device"], loan["center_hz"] / 1e6, force=True, kinds=kinds
            )
        except Exception:
            with self._lock:
                if self._loan is None and self._receiver() == loan["device"]:
                    self._loan = loan
            raise
        left, words = self._kept(loan, kinds)
        event(log, "ear_loan_kept", receiver=loan["device"], left=len(left))
        self._publish()
        return {"ear": self.view(kinds=kinds), "moved": moved, "stopped": left, "words": words}

    def _kept(
        self, loan: dict[str, Any], kinds: Collection[str] | None = None
    ) -> tuple[list[str], str]:
        """A loan made a move: what it paused and the new place hears starts again; the rest,
        by name, and the sentence that says it once: where it stays only when both the kind at
        its centre and the kind Hear it played there, a fixed offset from it, are of ``kinds``
        (None: every kind; ``may_tell_where``); the stations only of ``kinds`` by name, any
        others as "a station" in the sentence and not at all in the list (``told_names``)."""
        self.app.radio._resume(loan["paused"])
        by_id = {s.id: s for s in self.app.config.stations}
        gone = [
            by_id[sid]
            for sid in (loan["paused"] or {}).get("stations", [])
            if sid in by_id and self.app.pipeline.tuning(sid) is None
        ]
        left, said = given_names(gone, kinds), told_names(gone, kinds)
        name, mhz = receiver_name(loan["device"]), mhz_text(loan["center_hz"] / 1e6)
        region = self.app.radio.region()[0]
        if may_tell_where(kinds, loan["center_hz"], region, loan.get("privacy")):
            words = f"Receiver {name} stays at {mhz} MHz."
        else:
            words = f"Receiver {name} stays where it went."
        if said:
            words += " " + sentence(
                f"{joined(said)} {'stops' if len(said) == 1 else 'stop'} until a receiver "
                f"hears {them(said)} again."
            )
        return left, words

    # -- a receiver lent to be looked at -------------------------------------------------------

    def look_there(
        self,
        device_id: str,
        center_mhz: Any,
        *,
        take: bool = False,
        stop_look: bool = False,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """``POST /m/receivers/<id>/move`` with ``look``: receiver ``device_id`` goes to
        ``center_mhz`` to be looked at, its saved centre untouched, by the ear's rules: what it
        runs pauses, only with ``take`` (or the remembered "always") if it runs anything, else
        RadioError ``would_stop``; it goes back on ``send_back``, when a listen starts on
        another receiver, ``LOOK_IDLE_S`` after the last look at its waterfall, when it is
        unplugged or claimed, on a pause (what it paused then waits for resume) and when serve
        ends (kept as it was for the next start). ``keep_loan`` makes it a move. A loan already
        on it (Hear it's included: it stops) is carried on. Refused with a code: ``not_reached``
        (its tuner can't go there), ``held``, ``set_aside``, ``looking`` (with ``left_s``;
        ``stop_look`` ends the look first), ``paused``, ``bad_frequency``. ``kinds`` as
        ``play`` takes it."""
        from wavescribe.admin import UnknownReceiver
        from wavescribe.radio.keeper import claiming
        from wavescribe.sources import sdr

        d = next((x for x in self.app.config.devices if x.id == device_id), None)
        if d is None:
            raise UnknownReceiver(device_id)
        try:
            centre = frequency_hz(center_mhz)
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_frequency") from e
        name, mhz = receiver_name(d.id), mhz_text(centre / 1e6)
        try:  # this receiver's own tuner, once known
            check_tunable(centre, sdr.reach(d.serial), f"Receiver {name}")
        except ValueError as e:
            raise RadioError(sentence(str(e)), "not_reached", receiver=d.id) from e
        take = take or self.take() == "always"
        for _ in range(2):  # a second time only after a look it was asked to stop has ended
            with self.app._lock, self._lock:
                if self.app.paused_since is not None:
                    raise RadioError(PAUSED, "paused")
                if not self._looking_at_it(d, stop_look):
                    stops = self._asked(d.id)
                    if stops["count"] and not take:
                        raise self._would_stop(d.id, centre, mhz, stops, look=True, kinds=kinds)
                    break
            self._stop_looking()
            stop_look = False
        else:
            raise RadioError(
                "The look around is still ending: try again in a moment.",
                "looking",
                receiver=d.id,
                left_s=None,
            )
        with self._lock:  # carried: nothing gives it back while the claim lets the ear go
            prev = self._looks.pop(d.id, None)
            if prev is None and self.lends(d.id):
                prev, self._loan = self._loan, None
        paused: dict[str, Any] | None = None
        try:
            with claiming(self.app, d.id, LOOK_BY):  # the ear riding it stops (replaced)
                if self.app.paused_since is not None:
                    raise RadioError(PAUSED, "paused")
                stops = self._stops(d.id)
                # Something started there meanwhile; what a loan's window writes is its own.
                if stops["count"] and not take and prev is None:
                    raise self._would_stop(d.id, centre, mhz, stops, look=True, kinds=kinds)
                _close_monitor(prev)
                dev = sdr.find_device(d.serial)
                cfg = dataclasses.replace(dev.config if dev is not None else d, center_hz=centre)
                if stops["count"] or d.id in _monitors():
                    row = next(r for r in self.app.radio.receivers() if r["id"] == d.id)
                    paused = _own_dropped(self.app.radio._pause(d, row), prev)
                else:
                    _forget(d.serial, self._clock)
                paused = _merged(paused, prev, d.id)
                try:
                    dev = sdr.shared_device(cfg)
                except ValueError as e:
                    raise RadioError(sentence(str(e)), "held", receiver=d.id) from e
                if not dev.available:
                    raise cant_run(d, f"Receiver {name}")
                mon = sdr.SpectrumMonitor(dev)
                mon.station_id = f"look:{d.id}"
                dev.attach(mon)  # type: ignore[arg-type]
                loan = {
                    "device": d.id,
                    "serial": d.serial,
                    "for": "look",
                    "was_hz": prev["was_hz"] if prev else d.center_hz,
                    "center_hz": centre,
                    "paused": paused,
                    "monitor": mon,
                    "since": self._clock.monotonic(),
                }
                with self._lock:
                    self._looks[d.id] = loan
                    if self._look_watcher is None or not self._look_watcher.is_alive():
                        self._look_watcher = threading.Thread(
                            target=self._watch_looks, daemon=True, name="look-loans"
                        )
                        self._look_watcher.start()
        except BaseException:
            gone = {
                "device": d.id,
                "serial": d.serial,
                "center_hz": centre,
                "paused": paused or (prev or {}).get("paused"),
            }
            threading.Thread(target=self._give_back, args=(gone,), daemon=True).start()
            raise
        lift(self.app, d.id)
        event(
            log,
            "look_loan",
            receiver=d.id,
            paused=len((paused or {}).get("stations", [])),
            **logged_centre(centre, self.app.radio.region()[0]),
        )
        self.app.keeper.reconcile()  # what its window holds there is written while it is lent
        if prev is not None and prev.get("for") != "look":
            self._publish()  # Hear it stopped
        return {"receiver": d.id, "loan": self.loan_of(d.id, kinds=kinds)}

    def send_back(self, device_id: str) -> dict[str, Any]:
        """``DELETE /m/receivers/<id>/loan``: a receiver lent to be looked at goes back where it
        is saved, and what it paused starts again; one lent to Hear it, which stops. Code
        ``no_loan`` when it isn't lent."""
        with self._lock:
            loan = self._looks.pop(device_id, None)
            ear = loan is None and self.lends(device_id)
        if ear:
            self.stop()
        elif loan is None:
            raise RadioError(
                f"Receiver {receiver_name(device_id)} isn't lent: it is where it is saved.",
                "no_loan",
                receiver=device_id,
            )
        else:
            event(log, "look_loan_ended", receiver=device_id, why="sent_back")
            self._give_back(loan)
        return {"receiver": device_id, "loan": None}

    def keep_loan(self, device_id: str, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """``POST /m/receivers/<id>/loan/keep``: the lent receiver stays where it went, as a
        move of the person's (``keep`` for one lent to Hear it, with its ``kinds``). Code
        ``no_loan`` when it isn't lent."""
        from wavescribe.admin import move_receiver

        if self.lends(device_id):
            return self.keep(kinds=kinds)
        with self._lock:
            loan = self._looks.pop(device_id, None)
        if loan is None:
            raise RadioError(
                f"Receiver {receiver_name(device_id)} isn't lent: there is nothing to keep.",
                "no_loan",
                receiver=device_id,
            )
        _close_monitor(loan)  # the move opens it afresh where it now stays
        try:
            moved = move_receiver(
                self.app, device_id, loan["center_hz"] / 1e6, force=True, kinds=kinds
            )
        except Exception:
            threading.Thread(target=self._give_back, args=(loan,), daemon=True).start()
            raise
        left, words = self._kept(loan, kinds)
        event(log, "look_loan_kept", receiver=device_id, left=len(left))
        return {"receiver": device_id, "moved": moved, "stopped": left, "words": words}

    def loan_of(
        self, device_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """Receiver ``device_id``'s loan, for the radio view: ``was_mhz``, ``center_mhz``,
        ``paused`` (by name; for a caller given only the kinds of radio ``kinds``, None: every
        kind, only stations of those kinds, a station gone counting as private) and what it is
        ``for`` ("look" or "ear"); None when it isn't lent."""
        loan = self._looks.get(device_id) or (self._loan if self.lends(device_id) else None)
        if loan is None:
            return None
        by_id = {s.id: s for s in self.app.config.stations}
        # Those its window writes again, there too, aren't paused any more.
        paused = [
            sid
            for sid in (loan["paused"] or {}).get("stations", [])
            if self.app.pipeline.tuning(sid) is None
            and kind_given(kinds, getattr(by_id.get(sid), "privacy", None))
        ]
        return {
            "was_mhz": loan["was_hz"] / 1e6,
            "center_mhz": loan["center_hz"] / 1e6,
            "paused": [by_id[sid].name if sid in by_id else sid for sid in paused],
            "for": loan.get("for", "ear"),
        }

    def lent_to(self, device_id: str) -> str | None:
        """What receiver ``device_id`` is lent to, as the keeper says it (``held_by``)."""
        if self.lends(device_id):
            return BY
        return LOOK_BY if device_id in self._looks else None

    def lent_at(self, device_id: str) -> int | None:
        """Where a loan has receiver ``device_id`` now (Hz), or None when it isn't lent: the
        keeper writes the kept stations its window holds there (radio/keeper.py)."""
        loan = self._looks.get(device_id) or (self._loan if self.lends(device_id) else None)
        return loan["center_hz"] if loan is not None else None

    def end_loan(self, device_id: str) -> bool:
        """The person's act on receiver ``device_id`` ends its loan, if it is lent: it goes back
        where it is saved now, and what the loan paused starts again, before this returns (Hear
        it on it stops, saying its receiver moved). False if it wasn't lent."""
        with self._lock:
            loan = self._looks.pop(device_id, None)
            if loan is None and self.lends(device_id):
                loan, self._loan = self._loan, None
                self._stop(MOVED)
        if loan is None:
            return False
        event(log, "loan_ended", receiver=device_id, why="act")
        self._give_back(loan)
        self._publish()
        return True

    def _looking_at_it(self, d: SdrDevice, stop_look: bool) -> bool:
        """Under both locks: whether a look around or scan has receiver ``d`` and is to be
        ended first (``stop_look``); RadioError ``looking`` if not to be, or the refusal for
        whatever else has it."""
        from wavescribe.radio.keeper import ANOTHER_PROGRAM
        from wavescribe.radio.keeper import SET_ASIDE as SET_ASIDE_BY
        from wavescribe.radio.look import BY as LOOKING

        live = getattr(self.app, "_live", None)
        by = "the hand tuner" if live is not None and live.is_open(d.id) else None
        if by is None and not self._ours(d.id):
            by = self.app.keeper.held_by(d.id)
        if (
            by is None
            and self.lent_to(d.id) is None
            and self.app.radio.held_elsewhere().get(d.serial)
        ):
            by = ANOTHER_PROGRAM
        name = receiver_name(d.id)
        if by is None:
            return False
        if by == SET_ASIDE_BY:
            self.app.radio.refuse_aside(d.id)
        if by in (LOOKING, "a scan"):
            if stop_look:
                return True
            raise RadioError(
                f"Receiver {name} is looking around just now: stop the look to "
                "look there now, or wait for it.",
                "looking",
                receiver=d.id,
                left_s=self._left_s(),
            )
        raise RadioError(
            f"Receiver {name} is used by {by} just now: move it once that is over or stopped.",
            "held",
            receiver=d.id,
            holder=by,
        )

    def _watch_looks(self) -> None:
        """A receiver lent to be looked at goes back ``LOOK_IDLE_S`` after the last look at its
        waterfall (the page is gone), or once its dongle can't run (unplugged)."""
        from wavescribe.sources import sdr

        while not pause(self._clock, LOOK_EVERY_S, self._closed):
            with self._lock:
                if not self._looks:
                    self._look_watcher = None
                    return
                looks = list(self._looks.values())
            views = getattr(self.app, "_views", None)
            now = self._clock.monotonic()
            for loan in looks:
                dev = sdr.find_device(loan["serial"])
                gone = dev is None or dev.trouble in sdr.CANT_RUN
                seen = views.last_look(loan["device"]) if views is not None else None
                if not gone and now - max(loan["since"], seen or 0.0) < LOOK_IDLE_S:
                    continue
                with self._lock:
                    if self._looks.get(loan["device"]) is not loan:
                        continue
                    del self._looks[loan["device"]]
                event(
                    log,
                    "look_loan_ended",
                    receiver=loan["device"],
                    why="unplugged" if gone else "unseen",
                )
                self._give_back(loan)

    def _give_back_looks(
        self, *, keep: str | None = None, resume: bool = True, wait: bool = False
    ) -> None:
        """Every receiver lent to be looked at but ``keep`` goes back (on threads, unless
        ``wait``)."""
        with self._lock:
            gone = [self._looks.pop(k) for k in list(self._looks) if k != keep]
        for loan in gone:
            event(log, "look_loan_ended", receiver=loan["device"], why="ended")
            if wait:
                self._give_back(loan, resume=resume)
            else:
                threading.Thread(
                    target=self._give_back, args=(loan,), kwargs={"resume": resume}, daemon=True
                ).start()

    def take(self) -> str:
        """The remembered choice (``radio.ear.take``): "ask" (the default) before a receiver
        is taken from what it runs, or "always"."""
        got = ((self.app.settings.get("radio") or {}).get("ear") or {}).get("take")
        return got if got in TAKE else "ask"

    def set_take(self, value: Any, by: str) -> dict[str, Any]:
        """Remember ``value`` ("ask" or "always"), logged with who set it."""
        if value not in TAKE:
            raise RadioError(
                'Say "ask" to be asked before a receiver is taken from what it runs, or "always".',
                "bad_take",
            )

        def mutate(d: dict[str, Any]) -> None:
            d.setdefault("radio", {}).setdefault("ear", {})["take"] = value

        self.app.settings.update(mutate)
        event(log, "ear_take_set", take=value, by=by)
        return {"take": value}

    def lends(self, device_id: str) -> bool:
        """Whether receiver ``device_id`` is lent to the ear now (``lent_to``)."""
        loan = self._loan
        return loan is not None and loan["device"] == device_id

    def on(self) -> EarOn:
        """The receiver Hear it plays on now, lent to it or not (kept where a loan took it, or
        hearing it where it sat), the kind of radio it plays (none said: private), and whether
        that receiver is lent to it. That receiver's place says where Hear it plays as well,
        and, unless it is lent, so does its saved place."""
        with self._lock:
            state = self._state
            if state is None or state["stopped"] is not None:
                return EarOn(None, None, False)
            rid, kind = self._receiver(), state.get("privacy")
        if not rid:
            return EarOn(None, None, False)
        return EarOn(rid, kind or "private", self.lends(rid))

    def feed(self, samples: np.ndarray) -> None:
        """Every chunk of the ear's audio, on the thread it comes on: what it hears is read now
        and then from its receiver's waterfall, it goes out lower while that is only noise,
        and on to the page."""
        hearing, state = self._hearing, self._state
        if hearing is not None and state is not None:
            hearing.listen(samples)
            now = self._clock()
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
            look = self._looks.pop(device_id, None)
        if look is not None:  # claimed: what it paused starts again where it can
            event(log, "look_loan_ended", receiver=device_id, why="claimed")
            self._give_back(look)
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
            look = self._looks.pop(device_id, None)
        if look is not None:
            event(log, "look_loan_ended", receiver=device_id, why="set_aside")
            self._give_back(look)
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
        """Listening pauses: the ear stops, and nothing is left to show; a receiver lent to be
        looked at goes back, and what it paused waits for resume."""
        self._give_back_looks()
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
        """Serve ends: what a loan paused isn't started now, and runs again at the next start
        as it was kept."""
        self._closed.set()
        self._give_back_looks(resume=False, wait=True)
        with self._lock:
            loan, self._loan = self._loan, None
            self._stop(None)
            self._state = None
        if loan is not None:
            self._give_back(loan, resume=False)

    # -- inside --------------------------------------------------------------------------------

    def _watch_listeners(self) -> None:
        """Stop an ear nobody has listened to for ``UNHEARD_S``; done once nothing plays."""
        while not pause(self._clock, min(1.0, UNHEARD_S / 4), self._closed):
            with self._lock:
                if not self.playing():
                    self._watcher = None
                    return
                now = self._clock.monotonic()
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
        # Once per kind, kept for the kind (radio/confirmations.py): taken back, it asks again.
        require_listen(t.freq_hz, t.mode, region, ack, t.width_hz)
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

    def _begin(
        self,
        rx: EarReceiver | None,
        kept: str | None,
        t: Tuning,
        mode: str,
        squelch_db: float | None,
        privacy: str,
        band: str | None,
    ) -> None:
        """Under both locks: from now ``rx`` plays ``t`` (or kept station ``kept``'s audio
        does), replacing what played. The new one first, then the old one goes: a dongle only
        it kept on stays on."""
        old, self._rx, self.kept = self._rx, rx, kept
        if rx is not None:
            rx.device.attach(rx)  # type: ignore[arg-type]
        if old is not None:
            old.close()
        loan = self._loan
        on = rx.device.config.id if rx is not None else None
        if loan is not None and on != loan["device"]:
            self._loan = None  # replaced elsewhere: the lent receiver goes back
            threading.Thread(target=self._give_back, args=(loan,), daemon=True).start()
        self._give_back_looks(keep=on)  # a listen on another receiver: looked at no more
        if self._state is not None and self._state["stopped"] is None:
            event(log, "ear_off", why=REPLACED)
        self._state = {
            "mhz": t.freq_hz / 1e6,
            "mode": mode,
            "squelch_db": squelch_db,
            "kept": kept,
            "privacy": privacy,
            "band": band,
            "started": round(self._clock(), 3),
            "stopped": None,
            "_tuning": t,
        }
        self._unheard_since = self._clock.monotonic()  # the page has as long to start listening
        self._hearing, self._level_at = Hearing(wide=mode == "wfm"), 0.0
        if self._watcher is None or not self._watcher.is_alive():
            self._watcher = threading.Thread(
                target=self._watch_listeners, daemon=True, name="ear-listeners"
            )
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
        self._level_at = self._clock() + LEVEL_S - LEVEL_EVERY_S

    def _scan_on(self, ask: ScanAsk, wanted: str | None) -> tuple[SdrDevice, Any]:
        """The receiver Hear whoever talks listens on, and its dongle if it runs (None: a free
        one, to open where it is saved). Of those the ear may ride or open whose window holds
        any of the channels: the one it plays on, else the one that holds the most, a running
        one before a free one, then the first. Else refused, saying why (``_no_window``)."""
        playing = self._receiver() if self.playing() else None
        found = [(d, dev, len(ask.inside(dev.config))) for d, dev in self._running(wanted)]
        found += [
            (d, None, len(ask.inside(d)))
            for d in self._free(wanted, lambda cfg: bool(ask.inside(cfg)))
        ]
        found = [x for x in found if x[2]]
        if not found:
            self._no_window(ask, wanted)
        order = [d.id for d in self.app.config.devices]
        d, dev, _ = min(
            found, key=lambda x: (x[0].id != playing, -x[2], x[1] is None, order.index(x[0].id))
        )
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
                raise RadioError(
                    f"{sdr.aside_words(name)} Use it again first, for {SCAN} to use it.",
                    "set_aside",
                    receiver=d.id,
                )
            if by == LOOKING:
                raise RadioError(
                    f"Receiver {name} is looking around: {SCAN} can start when the "
                    "look is done or stopped.",
                    "looking",
                    receiver=d.id,
                )
            if by is None and (
                sdr.trouble_of(d.serial) == sdr.BUSY
                or self.app.radio.held_elsewhere().get(d.serial)
            ):
                by = ANOTHER_PROGRAM
            if by is not None:
                raise RadioError(
                    f"Receiver {name} hears those channels, but {by} has it just "
                    f"now: {SCAN} can start once it is free.",
                    "held",
                    receiver=d.id,
                    holder=by,
                )
            raise cant_run(d, f"Receiver {name} hears those channels, but it")
        if not windows:
            raise RadioError(
                "No receiver is set up: add one under Radio → My setup.",
                "no_receiver",
                nearest=None,
            )
        if len(windows) == 1:
            d, cfg = windows[0]
            where = f"what receiver {receiver_name(d.id)} hears now ({window_mhz(cfg)} MHz)"
        else:
            each = ", ".join(f"{receiver_name(d.id)} {window_mhz(cfg)}" for d, cfg in windows)
            where = f"what any receiver hears now ({each} MHz)"
        middle = ask.tuning((ask.freqs[0] + ask.freqs[-1]) // 2)  # where to hear them all
        raise RadioError(
            f"None of those channels is in {where}.", "band", nearest=self._nearest(middle, wanted)
        )

    def _ride(self, t: Tuning, wanted: str | None, *, open_free: bool = True) -> EarReceiver:
        """``_find_ride``, else RadioError ``no_receiver`` with the nearest that could go
        there."""
        rx = self._find_ride(t, wanted, open_free=open_free)
        if rx is not None:
            return rx
        self._refuse_aside(t, wanted)
        raise RadioError(
            f"No receiver holds {mhz_text(t.freq_hz / 1e6)} MHz where it is now: move one "
            "there first.",
            "no_receiver",
            nearest=self._nearest(t, wanted),
        )

    def _find_ride(
        self, t: Tuning, wanted: str | None, *, open_free: bool = True
    ) -> EarReceiver | None:
        """A demodulator, not attached yet, on a running receiver that holds ``t`` (one lent to
        the ear, where it is now, included), else (with ``open_free``, under ``App._lock``) on
        a free one that does where it is saved; else None."""
        for _, dev in self._running(wanted):
            if holds(dev.config, t):
                return self._on(dev, t)
        for d in self._free(wanted, lambda cfg: holds(cfg, t)) if open_free else ():
            rx = self._open(d, t)
            if rx is not None:
                return rx
        return None

    def _ours(self, device_id: str) -> bool:
        """Nothing has the receiver to itself, or only the ear's own loan does."""
        by = self.app.keeper.held_by(device_id)
        return by is None or (by is not None and by == self.lent_to(device_id))

    # -- borrowing a receiver ------------------------------------------------------------------

    def _loan_plan(
        self,
        t: Tuning,
        wanted: str | None,
        take: bool,
        stop_look: bool,
        kinds: Collection[str] | None,
    ) -> tuple[SdrDevice, int] | str:
        """Under both locks: the receiver to borrow for ``t`` and the centre it goes to, of
        those that can tune there and that nothing has (one lent to the ear included): one
        that would stop nothing first, then the one that stops least, then the nearest. One that
        would stop something only with ``take``, else RadioError ``would_stop``. None free but
        one looking around or scanning: ``looking`` (with ``stop_look``: "stop_look", to end the
        look first); set aside: ``set_aside``; another holder: ``held``; none tunes there:
        ``no_receiver``. ``kinds`` as ``play`` takes it."""
        from wavescribe.radio.keeper import ANOTHER_PROGRAM
        from wavescribe.radio.keeper import SET_ASIDE as SET_ASIDE_BY
        from wavescribe.radio.look import BY as LOOKING

        free: list[tuple[Any, int, dict[str, Any]]] = []
        looking, aside, held = [], [], []
        order = [d.id for d in self.app.config.devices]
        serials = {d.id: d.serial for d in self.app.config.devices}
        elsewhere: dict[str, Any] | None = None
        for r in self.app.keeper.receivers(self.app.config):
            if (wanted is not None and r.id != wanted) or not r.connected:
                continue
            centre = within(centre_off(t.freq_hz, OFF_CENTRE_HZ[t.mode], r.switch_hz), r.tunes)
            if not holds_at(centre, r.sample_rate, t) or not one_path(
                r.switch_hz, t.freq_hz, centre
            ):
                continue  # its tuner can't be set where it hears it
            by = None if self._ours(r.id) else r.held_by or self.app.keeper.held_by(r.id)
            if by is None and self.lent_to(r.id) is None:
                if elsewhere is None:
                    elsewhere = self.app.radio.held_elsewhere()
                if elsewhere.get(serials[r.id]):
                    by = ANOTHER_PROGRAM
            if by is None:
                free.append((r, centre, self._asked(r.id)))
            elif by == SET_ASIDE_BY:
                aside.append(r)
            elif by in (LOOKING, "a scan"):
                looking.append(r)
            else:
                held.append((r, by))
        mhz = mhz_text(t.freq_hz / 1e6)
        if free:
            r, centre, stops = min(
                free,
                key=lambda x: (
                    bool(x[2]["count"]),
                    x[2]["count"],
                    abs(x[0].center_hz - t.freq_hz),
                    order.index(x[0].id),
                ),
            )
            if stops["count"] and not take:
                raise self._would_stop(r.id, centre, mhz, stops, kinds=kinds)
            return next(d for d in self.app.config.devices if d.id == r.id), centre
        if looking:
            if stop_look:
                return "stop_look"
            r = looking[0]
            left = self._left_s()
            raise RadioError(
                f"Receiver {receiver_name(r.id)} can hear {mhz} MHz, but it is "
                "looking around just now: stop the look to hear it now, or wait "
                "for it.",
                "looking",
                receiver=r.id,
                left_s=left,
            )
        if aside:
            from wavescribe.sources import sdr

            r = aside[0]
            raise RadioError(
                f"{sdr.aside_words(receiver_name(r.id))} Use it again first, to hear it there.",
                "set_aside",
                receiver=r.id,
            )
        if held:
            r, by = held[0]
            raise RadioError(
                f"Receiver {receiver_name(r.id)} can hear {mhz} MHz, but {by} has "
                "it just now: try again once it is free.",
                "held",
                receiver=r.id,
                holder=by,
            )
        raise RadioError(
            f"No receiver can hear {mhz} MHz: none of them tunes there.",
            "no_receiver",
            nearest=None,
        )

    def _also_would_stop(
        self, e: RadioError, t: Tuning, wanted: str | None, kinds: Collection[str] | None
    ) -> None:
        """The kind's question (``acknowledge``) carries ``would_stop`` too, the refusal's body,
        when hearing ``t`` would also borrow a receiver from what it runs: the page asks both in
        one panel. Nothing is opened to find out. ``kinds`` as ``play`` takes it."""
        if any(holds(dev.config, t) for _, dev in self._running(wanted)):
            return
        if next(self._free(wanted, lambda cfg: holds(cfg, t)), None) is not None:
            return
        try:
            self._loan_plan(t, wanted, False, True, kinds)
        except RadioError as stop:
            if stop.code == "would_stop":
                e.extra["would_stop"] = {"error": str(stop), "code": stop.code, **stop.extra}

    def _stops(self, device_id: str) -> dict[str, Any]:
        """What borrowing receiver ``device_id`` would stop: the stations running on it
        (``stations``), its watches (``watches``), how many in all (``count``), and whether
        alerts can go off on them (``alerts``: one is written down, or a watch catches)."""
        stations: list[Any] = []
        watches: list[Any] = []
        alerts = False
        for s in self.app.config.stations:
            run = self.app.pipeline.tuning(s.id)
            if run is None or run.device.id != device_id:
                continue
            (watches if run.watch is not None else stations).append(s)
            written = (
                s.transcribe
                and s.id not in self.app.listen_only
                and s.id not in self.app.listen_only_run
            )
            alerts = alerts or written or run.watch is not None
        return {
            "stations": stations,
            "watches": watches,
            "alerts": alerts,
            "count": len(stations) + len(watches),
        }

    def _asked(self, device_id: str) -> dict[str, Any]:
        """What borrowing receiver ``device_id`` asks before it stops (``_stops``): nothing while
        it is lent already, since what its window writes then is the loan's own."""
        if self.lent_to(device_id) is not None:
            return {"stations": [], "watches": [], "alerts": False, "count": 0}
        return self._stops(device_id)

    def _would_stop(
        self,
        device_id: str,
        centre: int,
        mhz: str,
        stops: dict[str, Any],
        *,
        look: bool = False,
        kinds: Collection[str] | None = None,
    ) -> RadioError:
        """The refusal (code ``would_stop``) that says what borrowing the receiver stops, for
        as long as the ear plays (``look``: as long as it is looked at there), and how to go
        ahead. For a caller given only the kinds of radio ``kinds`` (None: every kind), the
        stations and watches only of those kinds by name, and any others as "a station" in the
        sentence and not at all in the lists (``told_names``)."""
        stations = given_names(stops["stations"], kinds)
        watches = given_names(stops["watches"], kinds)
        what = [*stations, *(f"the watch {w}" for w in watches)]
        what += [A_STATION] * (len(stations) + len(watches) < stops["count"])
        alerts = ", and no alert can go off on them meanwhile" if stops["alerts"] else ""
        n, name = len(what), receiver_name(device_id)
        again = "It starts" if n == 1 else "They start"
        if look:
            words = (
                f"Looking at {mhz} MHz with receiver {name} stops {joined(what)} while you "
                f"look{alerts}. {again} again when you send it back. Take the receiver, or "
                "look where it is now."
            )
        else:
            words = (
                f"Receiver {name} can hear {mhz} MHz, but going there stops {joined(what)} "
                f"while you listen{alerts}. {again} again when you stop listening. Take the "
                "receiver, or listen to something it hears now."
            )
        return RadioError(
            words,
            "would_stop",
            receiver=device_id,
            center_mhz=centre / 1e6,
            stations=stations,
            watches=watches,
            alerts=stops["alerts"],
        )

    def _left_s(self) -> float | None:
        """How long the look around (or the scan) has left, when it says."""
        look = self.app.radio.look_status()
        if look is not None and look.get("left_s") is not None:
            return look["left_s"]
        return None

    def _stop_looking(self) -> None:
        """``stop_look``: the look around (or the scan) ends, and its receivers are let go."""
        radio = self.app.radio
        if radio.look_status() is not None:
            radio.cancel_look()
            radio.wait_look(10.0)
        if radio.scan_running():
            radio.cancel_scan()
            radio.wait_scan(10.0)
        event(log, "ear_stopped_look")

    def _lend(
        self,
        d: SdrDevice,
        centre: int,
        t: Tuning,
        take: bool,
        privacy: str,
        kinds: Collection[str] | None,
    ) -> EarReceiver:
        """Outside the locks, under the receiver's claim (as the hand tuner moves one): pause
        what runs on ``d`` (asked again if something started meanwhile), open its dongle at
        ``centre``, and lend it to the ear (``_loan``). A loan already on it is carried on, with
        what it paused. What it paused goes back if the dongle can't be opened. ``privacy``:
        the class of ``t``, which decides whether the log says where (``logged_where``).
        ``kinds`` as ``play`` takes it."""
        from wavescribe.radio.keeper import claiming
        from wavescribe.sources import sdr

        with self._lock:  # carried: nothing gives it back while the claim lets the ear go
            prev = self._loan if self.lends(d.id) else self._looks.pop(d.id, None)
            if prev is not None and prev is self._loan:
                self._loan = None
        paused: dict[str, Any] | None = None
        try:
            with claiming(self.app, d.id, BY):
                if self.app.paused_since is not None:
                    raise RadioError(PAUSED, "paused")
                stops = self._stops(d.id)
                # Something started there meanwhile; what a loan's window writes is its own.
                if stops["count"] and not take and prev is None:
                    mhz = mhz_text(t.freq_hz / 1e6)
                    raise self._would_stop(d.id, centre, mhz, stops, kinds=kinds)
                _close_monitor(prev)  # a look's: Hear it has the receiver now
                dev = sdr.find_device(d.serial)
                cfg = dataclasses.replace(dev.config if dev is not None else d, center_hz=centre)
                if stops["count"] or d.id in _monitors():
                    row = next(r for r in self.app.radio.receivers() if r["id"] == d.id)
                    paused = _own_dropped(self.app.radio._pause(d, row), prev)
                else:
                    _forget(d.serial, self._clock)
                paused = _merged(paused, prev, d.id)
                try:
                    dev = sdr.shared_device(cfg)
                except ValueError as e:
                    raise RadioError(sentence(str(e)), "held", receiver=d.id) from e
                if not dev.available:
                    raise cant_run(d, f"Receiver {receiver_name(d.id)}")
                rx = self._on(dev, t)
                with self._lock:
                    self._loan = {
                        "device": d.id,
                        "serial": d.serial,
                        "was_hz": prev["was_hz"] if prev else d.center_hz,
                        "center_hz": centre,
                        "paused": paused,
                        "privacy": privacy,
                    }
        except BaseException:
            loan = {"device": d.id, "serial": d.serial, "center_hz": centre, "paused": paused}
            if prev is not None:
                loan["paused"] = paused or prev["paused"]
            threading.Thread(target=self._give_back, args=(loan,), daemon=True).start()
            raise
        lift(self.app, d.id)  # the person's use of it, as the hand tuner's is
        # The centre sits a fixed offset from what is heard, so it says where as well.
        event(
            log,
            "ear_loan",
            receiver=d.id,
            paused=len((paused or {}).get("stations", [])),
            **logged_where(privacy, center_mhz=centre / 1e6),
        )
        self.app.keeper.reconcile()  # what its window holds there is written while it is lent
        return rx

    def _loan_view(self, kinds: Collection[str] | None = None) -> dict[str, Any] | None:
        loan = self._loan
        view = self.loan_of(loan["device"], kinds=kinds) if loan is not None else None
        if loan is None or view is None:
            return None
        return {"receiver": loan["device"], **{k: v for k, v in view.items() if k != "for"}}

    def _give_back(self, loan: dict[str, Any], *, resume: bool = True) -> None:
        """The ear has let go of a lent receiver: its dongle is dropped once idle (only as the
        loan opened it), so the next station opens it where it is saved, and what the loan
        paused starts again (``RadioService._resume``; while listening is paused, on resume)."""
        from wavescribe.sources import sdr

        _close_monitor(loan)
        deadline = self._clock() + GIVE_BACK_S
        while self._clock() < deadline:
            dev = sdr.find_device(loan["serial"])
            if dev is None or dev.config.center_hz != loan["center_hz"]:
                break
            if sdr.forget_device(loan["serial"]):
                break
            if loan["device"] in self.app.keeper.writing(self.app.config).values():
                break  # its window's stations hold it: the reconcile below moves it with them
            self._clock.sleep(0.05)
        event(
            log,
            "ear_loan_back",
            receiver=loan["device"],
            paused=len((loan["paused"] or {}).get("stations", [])),
            resume=resume,
        )
        if resume:
            try:
                self.app.radio._resume(loan["paused"])
            except Exception:  # what it paused stays kept: the next reconcile starts it
                log.exception("ear: giving receiver %s back", loan["device"])

    def _refuse_aside(self, t: Tuning, wanted: str | None) -> None:
        """RadioError ``set_aside`` when the receiver asked for, or one whose window where it is
        saved holds ``t``, is set aside for another program: no other could take it."""
        from wavescribe.radio.keeper import SET_ASIDE as SET_ASIDE_BY
        from wavescribe.sources import sdr

        for d in self.app.config.devices:
            asked = d.id == wanted or (wanted is None and holds(d, t))
            if asked and self.app.keeper.held_by(d.id) == SET_ASIDE_BY:
                raise RadioError(
                    f"{sdr.aside_words(receiver_name(d.id))} Use it again first, to hear it there.",
                    "set_aside",
                    receiver=d.id,
                )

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
            if self._ours(d.id):
                yield d, dev

    def _free(self, wanted: str | None, fits: Callable[[SdrDevice], bool]) -> Iterator[SdrDevice]:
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
            if not fits(d) or not self._ours(d.id):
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
        writing = {
            run.device.id
            for s in self.app.config.stations
            if (run := self.app.pipeline.tuning(s.id)) is not None
        }
        best: tuple[tuple[bool, int, str], str, int] | None = None
        for r in self.app.keeper.receivers(self.app.config):
            if not r.free or (wanted is not None and r.id != wanted):
                continue
            # Where its tuner can be set: never in a gap between its ranges (an E4000's)
            centre = within(centre_off(t.freq_hz, OFF_CENTRE_HZ[t.mode], r.switch_hz), r.tunes)
            if not holds_at(centre, r.sample_rate, t) or not one_path(
                r.switch_hz, t.freq_hz, centre
            ):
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
        loan, self._loan = self._loan, None
        if loan is not None:  # every end gives it back, on a thread: it takes the app's lock
            threading.Thread(target=self._give_back, args=(loan,), daemon=True).start()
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
        _, lines = session.lines(self._clock() - LEVEL_S)
        half = on[1].config.sample_rate / 2
        return over_floor(
            lines,
            place.center_hz - half,
            place.center_hz + half,
            t.freq_hz,
            WFM_HALF_HZ if t.mode == "wfm" else t.width_hz / 2,
        )

    def _nearest_mark(
        self, t: Tuning, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """While only noise is heard: the nearest mark on the air now in the same receiver's
        window that may be heard (``kind_rules``' ``ear``: a kind that asks first once the
        person has confirmed listening to it; never digital radio, only noise), the frequency
        itself left out; of those the marks give a caller given the kinds of radio ``kinds``
        (None: every kind)."""
        from wavescribe.radio import offers

        on = self._device()
        if on is None:
            return None
        rid, dev = on
        half = dev.config.sample_rate / 2
        lo, hi = dev.config.center_hz - half, dev.config.center_hz + half
        got = self.app.marks.view(lo, hi, rid, kinds=kinds)
        own = WFM_HALF_HZ if t.mode == "wfm" else t.width_hz / 2
        near = [
            m
            for m in got["marks"]
            if m["state"] in ("here", "active")
            and offers.offer(m["privacy"], "ear")["now"]  # the page's rule: kind_rules
            and abs(m["freq_hz"] - t.freq_hz) > own
        ]
        m = min(near, key=lambda m: abs(m["freq_hz"] - t.freq_hz), default=None)
        return {"freq_hz": m["freq_hz"], "name": m["name"]} if m is not None else None

    def _retention(self, kept: str | None, kinds: Collection[str] | None = None) -> str:
        """What keeps what the ear plays: the kept station ``kept`` whose audio it is, named as
        ``words.told_names`` names it for a caller given ``kinds`` (None: every kind), else
        nothing."""
        if kept is not None:
            station = next((s for s in self.app.config.stations if s.id == kept), None)
            if station is None:
                return NOT_KEPT_LINE
            [said] = told_names([station], kinds)
            return f"your station {said}" if said != A_STATION else f"{A_STATION} of yours"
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
CANT_OPEN = (
    "couldn't be opened: unplug it, wait a few seconds and plug it in again, then try again."
)


def cant_run(d: SdrDevice, lead: str) -> RadioError:
    """Receiver ``d`` can't be opened, in a sentence after ``lead`` that says why and what to
    do: code ``no_receiver`` (``nearest`` none: this is the one), with ``trouble``, its trouble
    (``unplugged``, ``busy``, ``failed``, or None when none is known)."""
    from wavescribe.sources import sdr

    trouble = sdr.trouble_of(d.serial)
    said = CANT_RUN.get(trouble or "", CANT_OPEN)
    return RadioError(f"{lead} {said}", "no_receiver", receiver=d.id, nearest=None, trouble=trouble)


def _monitors() -> dict[str, Any]:
    from wavescribe.admin import _monitors as monitors

    return monitors


def _close_monitor(loan: dict[str, Any] | None) -> None:
    """A look loan's monitor lets its dongle go (closing it again changes nothing)."""
    mon = (loan or {}).get("monitor")
    if mon is not None:
        mon.close()


def _own_dropped(paused: dict[str, Any], prev: dict[str, Any] | None) -> dict[str, Any]:
    """What a loan carried on from ``prev`` paused anew: only what isn't the loan's own. The
    stations its window wrote were never the person's to get back; they start again wherever
    a receiver hears them, as kept stations do."""
    return paused if prev is None else {**paused, "stations": []}


def _merged(
    paused: dict[str, Any] | None, prev: dict[str, Any] | None, device_id: str
) -> dict[str, Any] | None:
    """What a loan carried on from ``prev`` has paused: the first loan's list goes on."""
    if prev is None or not prev["paused"]:
        return paused
    was = prev["paused"]
    paused = paused or {"device": device_id, "stations": [], "monitor": False}
    paused["stations"] = sorted({*was["stations"], *paused["stations"]})
    paused["monitor"] = paused["monitor"] or was["monitor"]
    return paused


def _forget(serial: str, clock: Clock) -> None:
    """Drop the dongle's shared device once it is idle, so it opens afresh elsewhere."""
    from wavescribe.sources import sdr

    deadline = clock() + GIVE_BACK_S
    while not sdr.forget_device(serial) and clock() < deadline:
        clock.sleep(0.05)


def lift(app: Any, device_id: str) -> None:
    from wavescribe.radio.keeper import lift as lifted

    lifted(app, device_id)
