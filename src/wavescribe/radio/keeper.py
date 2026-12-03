# SPDX-License-Identifier: Apache-2.0
"""Kept radio stations written by whichever receiver holds them, as receivers move.

A radio station that is switched on is *kept*: it is written whenever a receiver's window holds
it, and otherwise waits, with a reason (radio/writer.py). ``Keeper.reconcile`` makes what runs
match that after anything that may change it: a receiver moved, a station started or stopped,
the config reloaded, a receiver let go by a scan or the hand tuner. A receiver that moves
takes along the stations it still holds (pointed at their place in the new window, so their
speech carries on), stops those it leaves, and starts those it comes to. A stopped station
stays kept: it starts again when a receiver holds it again.

The receiver writing a station keeps it while it still holds it: a move that still hears a
station goes on writing it, and one that comes back (after a scan, say) doesn't take back what
another receiver wrote meanwhile. Only a pin brings a station back to its receiver.

A receiver a scan or the hand tuner has to itself is left to them: nothing on it is started
or stopped here, and no free receiver is sent to cover what they paused. The hand tuner has it
to itself only when it took the dongle somewhere else, or to another gain; listening inside the
window the stations use, it shares it. A scan or the hand tuner claims the receiver (``claim``)
before it looks at what runs there and stops it.
Reconcile decides and stops under the app's lock, lets go of it while the stopped sources end,
and takes it again to start only what is still to start (``reconcile``). While listening is
paused nothing starts; what resume should start is noted instead. Once the keeper is closed
nothing starts at all.

A look around (radio/look.py) holds the receivers it sweeps with, as a scan does, and gives
one up when a kept station needs it (``_ask_look``): a kept station always comes first.

Where a dongle is now is the truth. A receiver lent to Hear it or to be looked at elsewhere
(radio/ear.py) writes the kept stations its window holds where the loan has it (``lent``): they
are placed as heard from there, and the rest wait, its saved place untouched. Nothing sends it
anywhere while it is lent; once the loan ends it writes from its saved place again.

A receiver that can't run (unplugged, held by another program, ending without samples:
``RtlSdrDevice.trouble``) writes nothing: its stations go to one that hears them, or a free
receiver is sent where it hears them (as a move), or they wait with the reason. One another
program holds is covered as an unplugged one is (``_stranded``). It is tried again calmly while
a station waits for it (``_wait_for``), and when it comes back the stations still waiting return
to it; those another receiver already hearing them took over stay there (the writer keeps a
station with the receiver writing it), unless it was sent to cover them (below).

A cover is temporary, and what the keeper moved it puts back. A receiver sent to cover
remembers where it was, whom it covers for and which stations (``covering``, kept in the
settings with its place, so a restart doesn't strand it). Those stations are pinned for the
writer to the receiver they waited for once it runs again (samples since the start, no trouble)
and hears them, so they go home to it (``_homes``); once the covering receiver writes nothing
(they went home, another writes them, or they stopped) it goes back where it was, as a move of
the keeper's (``go_back``). It stays where it is, and forgets, when the person moves it (any
``moved`` that isn't the keeper's), pins one of those stations elsewhere, or keeps a station of
their own there; while a scan, the hand tuner or its own trouble has it, it waits and goes back
after. After a restart nothing is decided until the receiver it covers for is known to run or
not (``_undecided``): meanwhile its stations stay with the covering receiver, and the keeper's
worker looks at that receiver calmly (``_recheck``) until it is known.

Undo is only for the person's moves (``last``): the keeper's own (a cover, a return) neither set
nor clear it. A person's move of a covering receiver is honoured: it isn't sent to cover those
stations again (``moved_off``) until the person next moves it, Undo included, or tunes it by
hand or scans with it (``lift``), or the receivers it covered for run again. Another free
receiver may cover them meanwhile; else they wait, and say why (``words``). It isn't saved.

A receiver the person sets aside for another program (``set_aside``, saved as ``set_aside =
true`` in its overrides, so it outlasts a restart) is never opened while it is: ``held_by``
says SET_ASIDE, so nothing here starts on it, and the dongle layer refuses its serial
(``sdr.set_aside``). Its kept stations are covered as for one another program holds; a station
pinned to it waits, and is never covered. Taken back, it is a receiver like any other: what it
covered for comes home to it as above.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from wavescribe.clock import clock_of, pause
from wavescribe.config import SdrTuning, Station, StationsConfig
from wavescribe.dsp import DEFAULT_CHANNEL_HZ
from wavescribe.log import event
from wavescribe.radio.bandplan import TUNER_RANGE_HZ, logged_centre
from wavescribe.radio.words import receiver_name
from wavescribe.radio.writer import (
    ANY,
    HELD,
    NO_RECEIVER,
    UNPLUGGED,
    Assignment,
    Kept,
    Receiver,
    Waiting,
    Written,
    assign,
    covers,
)
from wavescribe.refusal import said

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.radio.cover import Placement

log = logging.getLogger(__name__)

REST_S = 2.0  # a receiver's place is saved once it has stayed there this long
ANOTHER_PROGRAM = "another program"  # holds a receiver (``Receiver.held_by``)
SET_ASIDE = "set aside"  # for another program, by the person (``Keeper.set_aside``)
# A receiver's cover, saved with its place in the settings ([device_overrides.<id>]).
COVER_KEYS = ("covering_from_mhz", "covering_for", "covering_stations")


@dataclass(frozen=True)
class Cover:
    """A receiver the keeper sent to cover: where it was before (``from_hz``), the receivers
    whose stations it went for (``for_ids``, the first is the one named) and those stations."""

    from_hz: int
    for_ids: tuple[str, ...]
    stations: tuple[str, ...]

    def saved(self) -> dict[str, Any]:
        return {
            "covering_from_mhz": self.from_hz / 1e6,
            "covering_for": list(self.for_ids),
            "covering_stations": list(self.stations),
        }

    @staticmethod
    def read(over: Mapping[str, Any]) -> Cover | None:
        """The cover saved in [device_overrides.<id>], or None (none, or unreadable)."""
        mhz, of, sids = (over.get(k) for k in COVER_KEYS)
        if not isinstance(mhz, int | float) or isinstance(mhz, bool):
            return None
        names = [x for x in (of or []) if isinstance(x, str)]
        return Cover(
            round(mhz * 1e6), tuple(names), tuple(x for x in (sids or []) if isinstance(x, str))
        )


@dataclass(frozen=True)
class MovedOff:
    """A receiver the person moved while it covered (``Keeper.moved``): the receivers it covered
    for and the stations it covered. It isn't sent to cover those stations again until the
    person next moves or uses it (``Keeper.lift``), or those receivers all run again."""

    for_ids: tuple[str, ...]
    stations: tuple[str, ...]


def kept_of(s: Station, on: bool) -> Kept | None:
    """A radio station as the writer places it (None for any other station)."""
    t = s.sdr
    if t is None or s.remote:
        return None
    if t.watch is not None:
        freqs = tuple(t.watch.channels)
    else:
        freqs = tuple(round(f * 1e6) for f in s.mhz or s.fm_mhz) or (t.freq_hz,)
    width = t.channel_hz or (DEFAULT_CHANNEL_HZ[t.mode] if t.watch is not None else None)
    return Kept(
        s.id,
        freqs,
        t.mode,
        width,
        whole=t.watch is not None,
        privacy=s.privacy,
        on=on and not s.disabled,
        pin=s.pinned,
        priority=s.priority,
    )


def moves_with(running: SdrTuning, wanted: SdrTuning) -> bool:
    """Whether a running channel goes on through its dongle's move to ``wanted``: the same
    dongle and channel, at the dongle's new place (or another of the station's frequencies)."""
    if running.device.serial != wanted.device.serial:
        return False
    return replace(running, device=wanted.device, freq_hz=wanted.freq_hz) == wanted


class Keeper:
    def __init__(self, app: App, on: Iterable[str] = ()) -> None:
        self.app = app
        self._clock = clock_of(app)
        # Kept and switched on: started, and not stopped since. Changed and read under the app's
        # lock (``App._lock``, the keeper's ``_lock``).
        self.on: set[str] = set(on)
        self.bound: dict[str, str] = {}  # station id -> the receiver chosen to write it
        self.waiting: dict[str, str] = {}  # station id -> why it isn't written (writer.REASONS)
        self.since: dict[str, float] = {}  # receiver id -> when it came to where it is
        # Receiver id -> where it was before the person's last move of it (for Undo): the
        # keeper's own moves neither set nor clear it.
        self.last: dict[str, int] = {}
        # Receiver id -> the cover the person moved it off, while it isn't to be sent back to
        # those stations (``moved``, ``lift``); never saved: a restart forgets it.
        self.moved_off: dict[str, MovedOff] = {}
        # Receiver id -> its cover, while it is away covering (as saved before a restart).
        saved = app.settings.get("device_overrides") or {}
        self.covering: dict[str, Cover] = {
            rid: c
            for rid, over in saved.items()
            if isinstance(over, dict) and (c := Cover.read(over)) is not None
        }
        # The receivers the person set aside for another program (``set_aside``).
        self.aside: set[str] = {
            rid
            for rid, over in saved.items()
            if isinstance(over, dict) and over.get("set_aside") is True
        }
        self.failed: dict[str, str] = {}  # station id -> why its last start here failed
        self._timer: threading.Timer | None = None
        # The app's: binding rebuilds its config under it, and a reload reconciles under it.
        self._lock = app._lock
        # Receiver id -> what is taking it to itself, as many as claim it at once.
        self.claims: dict[str, list[str]] = {}
        self._claims_lock = threading.Lock()
        self._closed = False
        # A listener on each dongle that can't run while a station waits for it: it keeps the
        # dongle being tried again (serial -> the listener).
        self._waiters: dict[str, Any] = {}
        # A try of a dongle that can't run and that no kept station waits for, for one round
        # of ``_recheck`` (serial -> the listener keeping it on meanwhile).
        self._trying: dict[str, Any] = {}
        self._kick = threading.Event()
        self._worker: threading.Thread | None = None
        # Stopped stations whose sources the worker waits for before it reconciles (``wake``).
        self._ending: set[str] = set()
        # Stations whose start was refused while their old sources still let go: started once
        # those have ended (``start_once_let_go``).
        self._again: set[str] = set()
        # The receivers covers were made for that weren't known to run or not at the last
        # ``bind`` (``_undecided``): the worker reconciles once one of them is.
        self._unknown: set[str] = set()
        from wavescribe.sources import sdr

        self._unlisten = sdr.on_trouble(self._heard)

    # -- what is where ---------------------------------------------------------------------

    def kept(self, config: StationsConfig) -> list[Kept]:
        return [k for s in config.stations if (k := kept_of(s, s.id in self.on)) is not None]

    def writing(self, config: StationsConfig) -> dict[str, str]:
        """Station id -> the receiver writing it now."""
        pipeline = getattr(self.app, "pipeline", None)
        if pipeline is None:
            return {}
        runs = ((s.id, pipeline.tuning(s.id)) for s in config.stations if s.sdr is not None)
        return {sid: run.device.id for sid, run in runs if run is not None}

    def receivers(self, config: StationsConfig) -> list[Receiver]:
        """Each receiver where it is, whether it can run, and where its tuner can be set (its
        own tuner's ranges once the dongle has said which it has). One lent to Hear it or to be
        looked at elsewhere is where the loan has it (``lent``): it writes what its window holds
        there, and nothing sends it anywhere."""
        from wavescribe.sources import sdr

        out = []
        lent = self.lent(config)
        for d in config.devices:
            trouble = self.trouble(d.serial)
            busy = ANOTHER_PROGRAM if trouble == "busy" else None
            tuner = sdr.tuner_for(d.serial)
            tunes = tuner.ranges if tuner is not None else (TUNER_RANGE_HZ,)
            out.append(
                Receiver(
                    d.id,
                    lent.get(d.id, d.center_hz),
                    d.sample_rate,
                    connected=trouble not in ("unplugged", "failed"),
                    held_by=self.held_by(d.id) or busy,
                    since=self.since.get(d.id, 0.0),
                    tunes=tunes,
                    lent=d.id in lent,
                )
            )
        return out

    def lent(self, config: StationsConfig | None = None) -> dict[str, int]:
        """The receivers lent now to Hear it or to be looked at elsewhere (radio/ear.py), and
        where each loan has its dongle (receiver id -> Hz): not while something else has it
        first (a claim, set aside). Where the dongle is now is where its stations are heard
        from: the kept ones its window holds there are written (``effective_config``'s
        ``lent``), the rest wait; its saved place stays as it was."""
        ear, config = getattr(self.app, "_ear", None), config or getattr(self.app, "config", None)
        if ear is None or config is None:  # nothing lent before the app has both
            return {}
        out = {}
        for d in config.devices:
            at = ear.lent_at(d.id)
            if at is not None and self.held_by(d.id) == ear.lent_to(d.id):
                out[d.id] = at
        return out

    @staticmethod
    def trouble(serial: str) -> str | None:
        """What keeps a receiver's dongle from sending samples (``sdr.trouble_of``: kept
        when its device is let go, until a try sends samples)."""
        from wavescribe.sources import sdr

        return sdr.trouble_of(serial)

    def held_by(self, device_id: str) -> str | None:
        """What has a receiver to itself, so that nothing here starts or stops on it: a scan,
        or the hand tuner (``/api/v1/radio/hand``) where it took the dongle out of the window the
        stations use, or Hear it or a look there where they borrowed it (``Ear.lent_to``: such
        a receiver still writes what its window holds there, ``lent``); or one of them about
        to (``claim``); or the person, who set it aside for another program (SET_ASIDE)."""
        if device_id in self.aside:
            return SET_ASIDE
        with self._claims_lock:
            if by := self.claims.get(device_id):
                return by[0]
        radio, live = getattr(self.app, "_radio", None), getattr(self.app, "_live", None)
        if radio is not None and radio.scanning(device_id):
            return "a scan"
        if radio is not None and (by := radio.holding(device_id)):
            return by
        if live is not None and live.holds(device_id):
            return "the hand tuner"
        ear = getattr(self.app, "_ear", None)
        if ear is not None and (lent := ear.lent_to(device_id)):  # to Hear it or to be looked
            return lent  # at elsewhere (radio/ear.py)
        return None

    @property
    def closed(self) -> bool:
        return self._closed

    # -- set aside -------------------------------------------------------------------------

    def set_aside(self, device_id: str, on: bool) -> bool:
        """Set receiver ``device_id`` aside for another program, or take it back; saved at once
        (``set_aside = true`` in its overrides). From now ``held_by`` says SET_ASIDE: nothing
        here starts on it, the dongle layer opens it for nothing (``guard``), and the next
        ``reconcile`` stops or moves what runs there. A dongle kept on for a station waiting
        for it, or tried, is let go now. Taken back, the dongle layer may open it again at once,
        and what last kept it from sending samples is forgotten (``sdr.clear_trouble``): the
        next try says how it is. The caller ends the rest (``admin.set_aside``). True if it
        changed."""
        from wavescribe.sources import sdr

        with self._lock:
            if (device_id in self.aside) == on:
                return False
            serial = next((d.serial for d in self.app.config.devices if d.id == device_id), None)
            if on:
                self.aside.add(device_id)
            else:
                self.aside.discard(device_id)
                if serial is not None:
                    sdr.clear_trouble(serial)
            self.guard()

            def mutate(d: dict[str, Any]) -> None:
                over = d.setdefault("device_overrides", {}).setdefault(device_id, {})
                if on:
                    over["set_aside"] = True
                else:
                    over.pop("set_aside", None)

            self.app.settings.update(mutate)
            for keep in (self._waiters, self._trying):
                if on and serial in keep:
                    keep.pop(serial).close()
        event(log, "receiver_set_aside" if on else "receiver_taken_back", device=device_id)
        return True

    def guard(self) -> None:
        """Tell the dongle layer which dongles are set aside (``sdr.set_aside``): it opens none
        of them."""
        from wavescribe.sources import sdr

        sdr.set_aside(d.serial for d in self.app.config.devices if d.id in self.aside)

    @contextlib.contextmanager
    def claim(self, device_id: str, by: str) -> Iterator[None]:
        """Hold a receiver for ``by`` (a scan, the hand tuner) while it looks at what runs
        there, stops it and takes the dongle: a reconcile deciding or starting finishes first,
        and none starts anything on it until the claim ends (by then, what took it says so
        itself: ``held_by``). Claims on one receiver are counted, not replaced."""
        with self._lock, self._claims_lock:
            self.claims.setdefault(device_id, []).append(by)
        try:
            # A receiver opened only to be looked at is let go (none opens while claimed), and
            # the ear riding it stops (none rides a claimed one).
            views = getattr(self.app, "_views", None)
            if views is not None:
                views.let_go(device_id)
            ear = getattr(self.app, "_ear", None)
            if ear is not None:
                ear.let_go(device_id)
            yield
        finally:
            with self._claims_lock:
                holders = self.claims.get(device_id, [])
                holders.remove(by)
                if not holders:
                    self.claims.pop(device_id, None)

    def assignment(self, config: StationsConfig | None = None) -> dict[str, Assignment]:
        """Who writes each kept station (``writer.assign``), a cover's stations pinned to their
        home for it (``_homes``) unless the person pinned them to a receiver."""
        config = config or self.app.config
        kept, rs = self.kept(config), self.receivers(config)
        homes = self._homes(config, kept, rs)
        aside = {k.id for k in kept if k.pin in self.aside}
        kept = [
            replace(k, pin=homes[k.id]) if k.pin in (None, ANY) and k.id in homes else k
            for k in kept
        ]
        a = assign(kept, rs, writing=self.writing(config))
        for sid in aside:  # pinned to a receiver set aside: it waits for it
            if isinstance(a.get(sid), Written):
                a[sid] = Waiting(HELD)
        return a

    # -- covers ----------------------------------------------------------------------------

    @staticmethod
    def _runs(serial: str) -> bool:
        """Whether a dongle runs: it has sent samples since the start and has no trouble now."""
        from wavescribe.sources import sdr

        return sdr.trouble_of(serial) is None and sdr.has_sent(serial)

    @staticmethod
    def _known(serial: str) -> bool:
        """Whether it is known if a dongle runs: it has sent samples since the start, or a try
        or the USB registry has said what keeps it from running."""
        from wavescribe.sources import sdr

        return sdr.trouble_of(serial) is not None or sdr.has_sent(serial)

    def _undecided(self, config: StationsConfig | None = None) -> set[str]:
        """The receivers covers were made for that aren't known to run or not (after a
        restart, until samples come or a try or the registry says why not)."""
        config = config or self.app.config
        serials = {d.id: d.serial for d in config.devices}
        return {
            f
            for c in list(self.covering.values())
            for f in c.for_ids  # views read it too
            if f in serials and not self._known(serials[f])
        }

    def _homes(
        self, config: StationsConfig, kept: list[Kept], rs: list[Receiver]
    ) -> dict[str, str]:
        """Where each cover's stations are pinned for the writer (station id -> receiver id),
        the oldest cover first: to a receiver it covers for that runs again and hears it (it
        goes home); while one of those isn't known to run or not, to the covering receiver (it
        stays put); else nowhere (it stays with the receiver writing it)."""
        serials = {d.id: d.serial for d in config.devices}
        by_id, ks = {r.id: r for r in rs}, {k.id: k for k in kept}
        unknown = self._undecided(config)
        out: dict[str, str] = {}
        for rid, c in list(self.covering.items()):  # views ask too, without the lock
            for sid in c.stations:
                if sid in out or sid not in ks:
                    continue
                if unknown & set(c.for_ids):
                    out[sid] = rid
                    continue
                home = next(
                    (
                        f
                        for f in c.for_ids
                        if f in by_id and self._runs(serials[f]) and covers(by_id[f], ks[sid])
                    ),
                    None,
                )
                if home is not None:
                    out[sid] = home
        return out

    # -- places ----------------------------------------------------------------------------

    def moved(
        self, device_id: str, was: int, now: float | None = None, *, by_keeper: bool = False
    ) -> None:
        """Receiver ``device_id`` left ``was`` and is somewhere new since ``now``. A move the
        keeper didn't make is the person's: Undo takes it back (``last``; the keeper's own
        moves leave that as it was), and it lifts what their last move of it kept off it
        (``lift``). One sent to cover stays where they put it: its cover is forgotten, and it
        isn't sent to cover those stations again (``moved_off``) until the person next moves
        or uses it, or the receivers it covered for run again (``_end_moved_off``)."""
        with self._lock:
            self.since[device_id] = self._clock() if now is None else now
            if by_keeper:
                return
            self.last[device_id] = was
            self.moved_off.pop(device_id, None)
            c = self.covering.get(device_id)
            if c is not None:
                self.moved_off[device_id] = MovedOff(c.for_ids, c.stations)
                self._forget_cover(device_id)
                event(
                    log,
                    "kept_moved_off",
                    receiver=device_id,
                    covered_for=list(c.for_ids),
                    stations=list(c.stations),
                )

    def lift(self, device_id: str) -> None:
        """The person moved receiver ``device_id`` or used it (the hand tuner, a scan): what
        their move kept off it (``moved_off``) may be asked of it again, as of any free
        receiver."""
        with self._lock:
            self.moved_off.pop(device_id, None)

    def _end_moved_off(self, config: StationsConfig) -> None:
        """Under the lock: forget what a person's move kept off a receiver once the receivers
        it covered for all run again (their stations go home), or are gone from the config."""
        serials = {d.id: d.serial for d in config.devices}
        for rid, off in list(self.moved_off.items()):
            if all(f not in serials or self._runs(serials[f]) for f in off.for_ids):
                del self.moved_off[rid]

    def place(self, device_id: str, center_hz: int) -> None:
        """Where a receiver moved to: in effect at once, written to the settings file once it
        has rested there ``REST_S`` (going from place to place doesn't rewrite it each step).
        Its cover, if it is away covering, is written with it."""

        def mutate(d: dict[str, Any]) -> None:
            over = d.setdefault("device_overrides", {}).setdefault(device_id, {})
            over["center_mhz"] = center_hz / 1e6
            self._write_cover(over, device_id)

        self.app.settings.update(mutate, save=self._closed)  # closing: no timer to wait for
        self._save_soon()

    def _save_soon(self) -> None:
        if self._closed:
            return
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(REST_S, self.save_places)
            self._timer.daemon = True
            self._timer.start()

    def _write_cover(self, over: dict[str, Any], device_id: str) -> None:
        for k in COVER_KEYS:
            over.pop(k, None)
        if (c := self.covering.get(device_id)) is not None:
            over.update(c.saved())

    def _forget_cover(self, device_id: str) -> None:
        """A receiver that was sent to cover stays where it is from now on."""
        with self._lock:
            if self.covering.pop(device_id, None) is None:
                return

            def mutate(d: dict[str, Any]) -> None:
                over = (d.get("device_overrides") or {}).get(device_id)
                if isinstance(over, dict):
                    self._write_cover(over, device_id)

            self.app.settings.update(mutate, save=self._closed)
            self._save_soon()

    def covering_of(self, device_id: str) -> dict[str, Any] | None:
        """A receiver away covering, as the radio views give it: the receiver it covers for,
        and where it goes back to (MHz); None while it isn't."""
        from wavescribe.sources import sdr

        c = self.covering.get(device_id)
        if c is None:
            return None
        serial = next((d.serial for d in self.app.config.devices if d.id == device_id), None)
        if serial is not None and sdr.trouble_of(serial) in sdr.CANT_RUN:
            return None  # covers for nobody while it can't run; kept, so it goes back once it runs
        return {"for": c.for_ids[0] if c.for_ids else None, "back_to_mhz": c.from_hz / 1e6}

    def save_places(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        self.app.settings.save()

    # -- writing ---------------------------------------------------------------------------

    def bind(self) -> dict[str, Assignment]:
        """Decide who writes each kept station, and put each on that receiver in the app's
        config (``effective_config``'s ``bound``)."""
        with self._lock:
            self._end_moved_off(self.app.config)
            a = self.assignment()
            want = {sid: x.receiver for sid, x in a.items() if isinstance(x, Written)}
            stations = {s.id: s for s in self.app.config.stations}
            self.bound = {**{sid: s.sdr.device.id for sid, s in stations.items() if s.sdr}, **want}
            if (
                any(stations[sid].sdr.device.id != rid for sid, rid in want.items())
                or self._misplaced()
            ):
                self.app._rebind()
            self.waiting = {sid: x.reason for sid, x in a.items() if isinstance(x, Waiting)}
            self._unknown = self._undecided()
            return a

    def _misplaced(self) -> bool:
        """Whether a radio station is placed on its receiver other than where the dongle is now
        (a loan began or ended since): then the stations are placed afresh (``bind``)."""
        config = self.app.config
        lent = self.lent(config)
        where = {d.id: lent.get(d.id, d.center_hz) for d in config.devices}
        return any(
            s.sdr.device.center_hz != where.get(s.sdr.device.id, s.sdr.device.center_hz)
            for s in config.stations
            if s.sdr is not None
        )

    def begin(self) -> dict[str, Assignment]:
        """The first ``bind``, at the start. A receiver still away covering from before a
        restart doesn't go back yet: the worker looks at the receiver it covers for until it is
        known to run or not, then reconciles (``_work``)."""
        with self._lock:
            self.guard()
            a = self.bind()
        if self._unknown:
            self._start_worker()
        return a

    def waiting_on(self, a: Mapping[str, Assignment]) -> dict[str, str]:
        """The one receiver each kept station waits for (station id -> receiver id), named
        alike wherever it is shown: the stations' ``waiting_on`` and ``waiting_why``, and the
        receiver Radio lists it under. Of the receivers that would hear it but can't
        run, those the reason is about (held by another program for HELD, else not sending):
        its pin first, then the receiver it was last put on, then the first in config order.
        Any of them that comes back writes it (``assign``); one name keeps the views agreeing.
        """
        config = self.app.config
        stations = {s.id: s for s in config.stations}
        kept = {k.id: k for k in self.kept(config)}
        rs = self.receivers(config)
        out = {}
        for sid, x in a.items():
            if x not in (Waiting(UNPLUGGED), Waiting(HELD)) or sid not in self.on:
                continue
            down = [r for r in rs if not r.free and covers(r, kept[sid])]
            about = [r for r in down if (r.held_by is not None) == (x.reason == HELD)]
            t = stations[sid].sdr
            last = t.device.id if t is not None else None
            order = sorted(about or down, key=lambda r: (r.id != kept[sid].pin, r.id != last))
            if order:
                out[sid] = order[0].id
        return out

    def listed_on(self, running: Iterable[str]) -> dict[str, str]:
        """The receiver each radio station is listed under (station id -> receiver id): the
        one writing it while it runs, the one it waits for (``waiting_on``) while it waits,
        else the one it was last put on."""
        config = self.app.config
        running = set(running)
        waits = {
            sid: rid
            for sid, rid in self.waiting_on(self.assignment(config)).items()
            if sid not in running
        }
        return {s.id: waits.get(s.id, s.sdr.device.id) for s in config.stations if s.sdr}

    def words(self, a: Mapping[str, Assignment]) -> dict[str, str]:
        """Why each kept station waits, in a sentence naming the receiver it waits for
        (``waiting_on``), as that receiver is now; or, for one the person's move of a covering
        receiver left waiting (``moved_off``, the latest move's), that move."""
        config = self.app.config
        stations = {s.id: s for s in config.stations}
        rs = {r.id: r for r in self.receivers(config)}
        on = self.waiting_on(a)
        off = {sid: rid for rid, m in list(self.moved_off.items()) for sid in m.stations}
        out = {}
        for sid, x in a.items():
            if not isinstance(x, Waiting) or sid not in self.on:
                continue
            if x.reason == NO_RECEIVER:
                out[sid] = stations[sid].out_of_reach or (
                    "Waits for a receiver where it is heard: none is there now."
                )
                continue
            if sid not in on:
                continue
            r = rs[on[sid]]
            name = receiver_name(r.id)
            serial = next(d.serial for d in config.devices if d.id == r.id)
            if sid in off:
                out[sid] = (
                    f"Waits for {name}: you moved {receiver_name(off[sid])}, which was "
                    "covering it, elsewhere."
                )
            elif r.held_by == SET_ASIDE:
                out[sid] = f"Receiver {name} is set aside: Wavescribe isn't using it."
            elif r.held_by == ANOTHER_PROGRAM:
                out[sid] = f"Receiver {name} is in use by another program."
            elif r.held_by is not None:
                out[sid] = f"Receiver {name} is used by {r.held_by}."
            elif self.trouble(serial) == "unplugged":
                out[sid] = f"Receiver {name} isn't plugged in."
            else:
                out[sid] = f"Receiver {name} doesn't start."
        return out

    def reconcile(self) -> None:
        """Start, stop and re-point what runs so that it is what is assigned (``bind``).

        It decides and stops under the app's lock, then lets go of it while the stopped
        sources end: a stop or a pause clicked meanwhile answers at once. It takes the lock
        again to start only what is still to start: kept still, written there still, not
        paused meanwhile, its receiver neither held nor claimed, and not started already by
        another reconcile."""
        from wavescribe.sources import sdr

        app = self.app
        with self._lock:
            self.failed = {}
            if self._closed:
                return
            a = self.bind()
            if getattr(app, "pipeline", None) is None or self._hold_for_resume(a):
                return
            sent = self._take_over(a)
            if sent:
                a = self.bind()
            if self.go_back(a, sent):
                a = self.bind()
            config = app.config
            by_id = {s.id: s for s in config.stations}
            self._wait_for(a)
            # A receiver set aside isn't left to anyone: what runs there stops or moves. One lent
            # writes what its window holds where the loan has it, and stops the rest.
            lent = self.lent(config)
            held = {
                d.id
                for d in config.devices
                if d.id not in lent and self.held_by(d.id) not in (None, SET_ASIDE)
            }
            stop, repoint, restart, start = [], [], [], []
            for sid, x in a.items():
                s, run = by_id[sid], app.pipeline.tuning(sid)
                if s.sdr.device.id in held or (run is not None and run.device.id in held):
                    continue
                if not isinstance(x, Written):
                    if run is not None:
                        stop.append(sid)
                elif run is None:
                    start.append(s)
                elif run != s.sdr:
                    moving = sdr.find_device(s.sdr.device.serial)
                    # A channel goes along only where its dongle moves now; else it starts afresh.
                    goes = moving is not None and moving.config != s.sdr.device
                    (repoint if goes and moves_with(run, s.sdr) else restart).append(s)
            for sid in stop:
                app.hub.stop_station(sid)  # stopped, still kept
            # A channel that can't be re-pointed (a band watch) starts afresh instead.
            restart += [s for s in repoint if not app.pipeline.repoint(app._runtime(s))]
            repoint = [s for s in repoint if s not in restart]
            for s in restart:
                app.pipeline.remove_station(s.id)
        # Without the lock: what was stopped (here, or by a page change) lets go of its source.
        app.pipeline.join_sources([*stop, *(s.id for s in [*restart, *start])])
        with self._lock:
            started = self._start([*restart, *start])
        if stop or repoint or started:
            event(
                log,
                "kept_written",
                stopped=stop,
                repointed=[s.id for s in repoint],
                started=started,
            )

    def _start(self, wanted: list[Station]) -> list[str]:
        """Under the lock, after the wait: move the dongles to their places and start those of
        ``wanted`` that are still to start (``reconcile``). Returns their ids. One whose old
        source still hasn't let go is refused, and started once it has (``start_once_let_go``)."""
        from wavescribe.pipeline import StationStopping
        from wavescribe.sources import sdr

        app = self.app
        if self._closed:
            return []
        a = self.bind()
        if self._hold_for_resume(a):  # paused meanwhile: resume starts what is written
            return []
        config = app.config
        held = {d.id for d in config.devices if self.held_by(d.id)}
        for d in config.devices:  # a lent dongle stays where the loan has it
            dev = sdr.find_device(d.serial)
            if dev is None or dev.config == d or d.id in held:
                continue
            if not sdr.forget_device(d.serial):  # still used: moved along with them
                dev.move(d)
        held -= set(self.lent(config))  # it writes what its window holds there
        now = {s.id: s for s in config.stations}
        started, letting_go = [], []
        for sid in dict.fromkeys(s.id for s in wanted):
            s = now.get(sid)
            if (
                s is None
                or s.sdr is None
                or sid not in self.on
                or s.sdr.device.id in held
                or a.get(sid) != Written(s.sdr.device.id)
                or app.pipeline.tuning(sid) is not None
            ):
                continue
            try:
                # Under the lock: what was stopped was waited for outside it (``reconcile``), so
                # a source still letting go now is refused at once, not waited for here.
                app.pipeline.add_station(app._runtime(s), wait_s=0)
                started.append(sid)
            except (StationStopping, ValueError) as e:
                self.failed[sid] = said(e)  # its code beside it: ``stopping`` starts by itself
                log.warning("%s not started on receiver %s: %s", sid, s.sdr.device.id, e)
                if isinstance(e, StationStopping):
                    letting_go.append(sid)
        if letting_go:  # started on the keeper's own thread once their old sources have ended
            self.start_once_let_go(letting_go)
        self._wait_for(a, let_go=True)
        return started

    @staticmethod
    def _stranded(
        a: Mapping[str, Assignment],
        kept: Iterable[Kept],
        rs: list[Receiver],
        aside: Iterable[str] = (),
    ) -> list[Kept]:
        """The kept stations that wait only for receivers that can't run: unplugged, ending
        without samples, held by another program or set aside for one, all alike
        (``_cover_plan`` sends a free receiver to them, ``_ask_look`` has a look give one up).
        Not one that a receiver a scan, the hand tuner or a look holds would hear: a scan or
        the hand tuner pauses it on purpose, briefly, and a look gives that receiver up for it.
        Nor one pinned to a receiver set aside (``aside``): it waits for it."""
        out, aside = [], set(aside)
        for k in kept:
            x = a.get(k.id)
            if k.pin in aside:
                continue
            ours = any(
                r.held_by not in (None, ANOTHER_PROGRAM, SET_ASIDE) for r in rs if covers(r, k)
            )
            if x == Waiting(UNPLUGGED) or (x == Waiting(HELD) and not ours):
                out.append(k)
        return out

    def _cover_plan(self, a: Mapping[str, Assignment]) -> list[tuple[Receiver, Placement]]:
        """Where free receivers are to be sent to hear the kept stations a receiver that can't
        run leaves waiting (``_stranded``; radio/cover.py): each receiver that moves, and its
        placement. A receiver the person moved off covering some of them (``moved_off``) is
        never placed for those: the others are placed first, then each such one for what is
        left that it may take."""
        from wavescribe.radio.cover import cover

        config = self.app.config
        rs = self.receivers(config)
        stranded = self._stranded(a, self.kept(config), rs, self.aside)
        writing = {x.receiver for x in a.values() if isinstance(x, Written)}
        free = [r for r in rs if r.free and r.id not in writing]
        if not stranded or not free:
            return []
        stranded.sort(key=lambda k: (k.pin is None, k.priority, k.id))
        off = dict(self.moved_off)
        plan: list[tuple[Receiver, Placement]] = []
        for pool in ([r for r in free if r.id not in off], *([r] for r in free if r.id in off)):
            barred = {sid for r in pool if r.id in off for sid in off[r.id].stations}
            left = [k for k in stranded if k.id not in barred]
            if not pool or not left:
                continue
            for p in cover(left, pool).placements:
                r = next(r for r in pool if r.id == p.receiver)
                if p.moves and p.centre_hz != r.center_hz:
                    plan.append((r, p))
            placed = {sid for _, p in plan for sid in p.channels}
            stranded = [k for k in stranded if k.id not in placed]
        return plan

    def left_waiting(self, device_id: str) -> list[str]:
        """The stations the person's move of receiver ``device_id`` just left waiting, in the
        stations' order: of those it covered when they moved it (``moved_off``), the ones that
        wait for a receiver that can't run and that no free receiver is to be sent to
        (``_cover_plan``, as ``_take_over`` sends them). Empty unless it was covering. Decided
        from things as they are once the move is made, so it says what then happens: the move's
        reconcile has sent another receiver already, or, while listening is paused, sends it on
        resume."""
        with self._lock:
            off = self.moved_off.get(device_id)
            if off is None:
                return []
            config = self.app.config
            a = self.assignment(config)
            sent = {sid for _, p in self._cover_plan(a) for sid in p.channels}
            return [
                s.id
                for s in config.stations
                if s.id in off.stations
                and s.id not in sent
                and a.get(s.id) in (Waiting(UNPLUGGED), Waiting(HELD))
            ]

    def _take_over(self, a: Mapping[str, Assignment]) -> set[str]:
        """Send free receivers where they hear the kept stations a receiver that can't run
        leaves waiting (``_cover_plan``; a move of the keeper's: the saved place follows it,
        Undo doesn't), each remembering where it was and whom it covers for (``covering``).
        Returns the receivers that went."""
        plan = self._cover_plan(a)
        if plan and self._gone_from_usb(a):
            plan = self._cover_plan(a)  # without those the registry says can't run
        self._ask_look(a, plan)
        if not plan:
            return set()
        waits_on = self.waiting_on(a)
        went = set()
        for r, p in plan:
            # Sent on from one cover to another, it still goes back to where it was first.
            was = self.covering.get(r.id)
            self.covering[r.id] = Cover(
                was.from_hz if was is not None else r.center_hz,
                tuple(dict.fromkeys(waits_on[sid] for sid in p.channels if sid in waits_on)),
                tuple(p.channels),
            )
            self.moved(r.id, r.center_hz, by_keeper=True)
            self.place(r.id, p.centre_hz)
            event(
                log,
                "kept_taken_over",
                receiver=r.id,
                **logged_centre(p.centre_hz, self.app.radio.region()[0]),
                stations=p.channels,
            )
            went.add(r.id)
        if went:
            self.app._rebind()
        return went

    def _gone_from_usb(self, a: Mapping[str, Assignment]) -> bool:
        """Under the lock, before receivers are sent to cover: what macOS's USB registry says of
        those that may be sent, free and writing nothing (``_cover_plan``; radio/holders.py:
        nothing is opened, and one that writes is never asked about). Nothing tries such a
        receiver: one never plugged in, or unplugged or taken by another program while it stood
        idle, would be sent and fail, and another sent after it. Each the registry plainly says
        can't run is noted so (``sdr.note_trouble``), so it isn't free and is looked at again
        until it is back (``_recheck``). True if one was."""
        from wavescribe.radio import holders
        from wavescribe.sources import sdr

        config = self.app.config
        serials = {d.id: d.serial for d in config.devices}
        writing = {x.receiver for x in a.values() if isinstance(x, Written)}
        free = [r.id for r in self.receivers(config) if r.free and r.id not in writing]
        usb = holders.on_usb() if free else None  # a few tens of ms, and only when one is sent
        if usb is None:
            return False
        noted = False
        for rid in free:
            if said := holders.plainly(serials[rid], usb):
                sdr.note_trouble(serials[rid], said, rid)
                noted = True
        return noted

    def _ask_look(
        self, a: Mapping[str, Assignment], plan: list[tuple[Receiver, Placement]]
    ) -> None:
        """A kept station comes first. While kept stations wait for a receiver a look around
        holds, or for a receiver to cover for one that can't run and none is to be sent
        (``plan``), the look gives up one of its receivers (``RadioService.give_up``): one that
        would write or cover them, else, while no receiver is free at all, any. It comes free a
        moment later and wakes the keeper, whose next reconcile sends it."""
        from wavescribe.radio.cover import cover

        radio = getattr(self.app, "_radio", None)
        looking = radio.look_receivers() if radio is not None else []
        if not looking:
            return
        config = self.app.config
        rs = self.receivers(config)
        mine = [r for r in rs if r.id in looking]
        placed = {sid for _, p in plan for sid in p.channels}
        kept = self.kept(config)
        held = [k for k in kept if a.get(k.id) == Waiting(HELD) and k.id in self.on]
        out = [k for k in self._stranded(a, kept, rs, self.aside) if k.id not in placed]
        for r in mine:  # a receiver the look holds would write them where it is
            if wanted := [k.id for k in held if covers(r, k)]:
                radio.give_up(r.id, wanted)
                return
        if not out:
            return
        off = dict(self.moved_off)
        for r in mine:  # one that would cover them, as ``_cover_plan`` sends a free one
            barred = set(off[r.id].stations) if r.id in off else set()
            left = [k for k in out if k.id not in barred]
            if left and cover(left, [replace(r, held_by=None)]).placements:
                radio.give_up(r.id, [k.id for k in left])
                return
        writing = {x.receiver for x in a.values() if isinstance(x, Written)}
        if not any(r.free and r.id not in writing for r in rs):
            radio.give_up(mine[0].id, [k.id for k in out])

    def go_back(self, a: Mapping[str, Assignment], sent: Iterable[str] = ()) -> bool:
        """Under the lock: put each receiver sent to cover (``covering``) back where it was
        once it writes no kept station, as a move of the keeper's; not one just ``sent``, nor
        one whose receiver it covers for isn't known to run or not (``_undecided``). One that
        writes a station it wasn't sent for (nor pinned to a receiver it covers for), or whose
        stations the person pinned elsewhere, has been given that work: it stays, and forgets.
        One that can't run, or that a scan or the hand tuner has, waits. True if one went."""
        config = self.app.config
        rs = {r.id: r for r in self.receivers(config)}
        kept = {k.id: k for k in self.kept(config)}
        writes: dict[str, list[str]] = {}
        for sid, x in a.items():
            if isinstance(x, Written):
                writes.setdefault(x.receiver, []).append(sid)
        live = getattr(self.app, "_live", None)
        stations = {s.id: s for s in config.stations}
        unknown = self._undecided(config)
        sent = set(sent)
        went = False
        for rid, c in list(self.covering.items()):
            r = rs.get(rid)
            if r is None or r.center_hz == c.from_hz:  # gone, or back there already
                self._forget_cover(rid)
                continue
            if rid in sent or unknown & set(c.for_ids):
                continue  # just sent; or, after a restart, not known yet whether it is needed
            pins = {stations[sid].pinned for sid in c.stations if sid in stations}
            if pins - {None, ANY, *c.for_ids}:  # the person pinned one of them elsewhere
                self._forget_cover(rid)
                continue
            if mine := writes.get(rid):
                if any(sid not in c.stations and kept[sid].pin not in c.for_ids for sid in mine):
                    self._forget_cover(rid)  # other work there now
                continue
            if not r.free or (live is not None and live.is_open(rid)):
                continue  # its trouble, a scan or the hand tuner first
            del self.covering[rid]
            self.moved(rid, r.center_hz, by_keeper=True)
            self.place(rid, c.from_hz)  # its saved cover goes with it
            where = logged_centre(c.from_hz, self.app.radio.region()[0])
            event(log, "kept_returned", receiver=rid, **where)
            went = True
        if went:
            self.app._rebind()
        return went

    def _wait_for(self, a: Mapping[str, Assignment], *, let_go: bool = False) -> None:
        """Keep each dongle that can't run being tried while a kept station waits for it (a
        listener on it keeps its rtl_sdr loop going); with ``let_go``, let go of those no
        station waits for any more."""
        from wavescribe.sources import sdr

        config = self.app.config
        kept = {k.id: k for k in self.kept(config)}
        rs = {r.id: r for r in self.receivers(config)}
        waited = {
            r.id
            for sid, x in a.items()
            if x in (Waiting(UNPLUGGED), Waiting(HELD))
            for r in rs.values()
            if not r.free and r.held_by != SET_ASIDE and covers(r, kept[sid])
        }
        for d in config.devices:
            dev = sdr.find_device(d.serial)
            w = self._waiters.get(d.serial)
            needed = d.id in waited and dev is not None and dev.trouble in sdr.CANT_RUN
            if needed and (w is None or w.device is not dev) and not let_go:
                if w is not None:
                    w.close()
                self._waiters[d.serial] = w = sdr.SpectrumMonitor(dev)
                dev.attach(w)  # type: ignore[arg-type]
            elif not needed and let_go:
                if w is not None:
                    self._waiters.pop(d.serial).close()
                # Nothing waits for it: an idle receiver is off. Its trouble stays until a try
                # sends samples (``sdr.trouble_of``), so it never reads as free meanwhile;
                # ``_recheck`` looks at it calmly from now on.
                if dev is not None and dev.trouble in sdr.CANT_RUN:
                    sdr.forget_device(d.serial)

    def tidy(self) -> None:
        """Let go of the dongles no kept station waits for any more (a station stopped)."""
        with self._lock:
            self._wait_for(self.bind(), let_go=True)

    def let_go(self) -> None:
        """Stop trying the dongles that can't run (listening paused, or the app ends)."""
        with self._lock:
            for w in [*self._waiters.values(), *self._trying.values()]:
                w.close()
            self._waiters.clear()
            self._trying.clear()

    # -- a dongle's trouble ------------------------------------------------------------------

    def _heard(self, dev: Any) -> None:
        """A dongle's trouble changed (its own thread): reconcile soon, on the keeper's."""
        pipeline = getattr(self.app, "pipeline", None)
        if self._closed or (pipeline is not None and pipeline.stopped):
            return
        serial = dev.config.serial
        if serial not in {d.serial for d in self.app.config.devices}:
            return
        # Back: what another receiver took over meanwhile stays there (``writing``), unless
        # it was sent to cover (``_homes``).
        self._kick.set()
        self._start_worker()

    def wake(self, stopped: Iterable[str] = ()) -> None:
        """Reconcile soon on the keeper's own thread, not the caller's, once the sources of
        the ``stopped`` stations have let go of their receivers (a receiver sent to cover for
        them may go back then)."""
        if self._closed:
            return
        with self._claims_lock:
            self._ending.update(stopped)
        self._kick.set()
        self._start_worker()

    def start_once_let_go(self, sids: Iterable[str]) -> None:
        """Start these stations on the keeper's own thread once their old sources have ended:
        each start was refused while one still let go (``StationStopping``), here (``_start``)
        or by the app (``App.start_after_old_sources_end``). The wait is outside every lock, as
        ``reconcile``'s is, and ends when the source does; radio then starts in ``reconcile``, a
        stream as the app starts one again. One refused again is asked for again, so each
        starts once its source has ended, unless it was stopped, switched off or paused."""
        if self._closed:
            return
        with self._claims_lock:
            self._ending.update(sids)
            self._again.update(sids)
        self._kick.set()
        self._start_worker()

    def _start_worker(self) -> None:
        with self._claims_lock:  # two dongles at once start one worker
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True, name="keeper")
                self._worker.start()

    def _work(self) -> None:
        from wavescribe.sources import sdr

        while not self._closed:
            # A receiver that can't run, or that a cover waits to know about, is looked at
            # again calmly, whoever looks at the page.
            calm = self._troubled() or self._unknown
            if calm:
                kicked = pause(self._clock, sdr.TROUBLE_RETRY_S, self._kick)
            else:
                kicked = self._kick.wait()
            if self._closed:
                break
            if not kicked:
                try:
                    self._recheck()
                except Exception:
                    log.exception("the keeper couldn't check a receiver again")
                if not self._unknown - self._undecided():
                    continue
                # Known now whether a receiver a cover was made for runs: decide (``go_back``).
            else:
                with self._lock:  # a try that worked lets go first: what needs it opens it
                    self._end_tries()
                self._clock.sleep(0.2)  # a burst of changes (several dongles on one hub) in one go
                self._kick.clear()
            pipeline = getattr(self.app, "pipeline", None)
            if pipeline is None or pipeline.stopped:
                continue
            with self._claims_lock:
                ending, self._ending = self._ending, set()
                again, self._again = self._again, set()
            if ending:  # stopped on the page: they let go of their receivers first
                pipeline.join_sources(ending)
            try:
                self.reconcile()
            except Exception:
                log.exception("the keeper couldn't follow a receiver's trouble")
            self._start_streams_again(again)

    def _start_streams_again(self, sids: Iterable[str]) -> None:
        """The streams among ``sids``, refused while their old sources let go, started as the
        app starts one again, on this thread (``start_once_let_go``): one refused again is
        asked for again there, and its refusal goes no further. None once the keeper is closed:
        serve may have stopped during the wait (and the app checks again under its lock)."""
        from wavescribe.refusal import Refusal

        radio = {s.id for s in self.app.config.stations if s.sdr is not None}
        streams = sorted(set(sids) - radio)
        if not streams or self._closed:
            return
        try:
            self.app.start_after_old_sources_end(streams)
        except Refusal:
            pass  # still letting go: asked for again (``start_once_let_go``)
        except Exception:
            log.exception("the keeper couldn't start a station again")

    def _troubled(self) -> bool:
        from wavescribe.sources import sdr

        return any(sdr.trouble_of(d.serial) in sdr.CANT_RUN for d in self.app.config.devices)

    def _recheck(self) -> None:
        """Look again at each receiver that can't run and that nothing else tries (a kept
        station's waiter, ``_wait_for``, or a view of it), every ``sdr.TROUBLE_RETRY_S``.
        macOS's USB registry says without opening the dongle whether it is there and whether
        another program holds it (radio/holders.py): only one that is there and free is tried,
        kept on until it sends samples or isn't there any more, at the dongle's own calm retry
        pace. Where the registry can't be read, it is tried. Its trouble stays until a try
        sends samples; then the dongle tells the keeper (``_heard``), and a station pinned to
        it comes back. A receiver a cover was made for that isn't known to run or not (after a
        restart: ``_undecided``) is looked at so too, until samples come or it is said why not."""
        from wavescribe.radio import holders
        from wavescribe.sources import sdr

        with self._lock:
            paused = self._end_tries()
            if self._closed or paused:
                return
            views = getattr(self.app, "_views", None)  # not made here: only if the page has
            unknown = self._undecided()
            due = []
            for d in self.app.config.devices:
                dev = sdr.find_device(d.serial)
                elsewhere = dev is not None and d.serial not in self._trying and dev._snapshot()
                looked_at = views is not None and views.looked_at(d.id)  # its view tries it
                ask = sdr.trouble_of(d.serial) in sdr.CANT_RUN or d.id in unknown
                if (
                    ask
                    and d.serial not in self._waiters
                    and not elsewhere
                    and not looked_at
                    and self.held_by(d.id) is None
                ):
                    due.append(d)
        if not due:
            return
        usb = holders.on_usb()  # outside the lock: ioreg takes a few tens of ms
        with self._lock:
            if self._closed:
                return
            for d in due:
                if said := holders.plainly(d.serial, usb):  # unread or unclear: tried
                    self._stop_trying(d.serial)
                    sdr.note_trouble(d.serial, said, d.id)
                elif d.serial not in self._trying and d.serial not in self._waiters:
                    try:
                        dev = sdr.shared_device(d)
                    except ValueError:  # opened meanwhile, elsewhere
                        continue
                    w = sdr.SpectrumMonitor(dev)
                    dev.attach(w)  # type: ignore[arg-type]
                    self._trying[d.serial] = w

    def _end_tries(self) -> bool:
        """Under the lock: end the tries that worked (it isn't kept from running, and has
        sent samples or is said stalled), that a station's waiter or a view has taken over, or
        all of them while listening is paused. True while paused."""
        from wavescribe.sources import sdr

        paused = getattr(self.app, "paused_since", None) is not None
        views = getattr(self.app, "_views", None)
        for serial in list(self._trying):
            d = next((d for d in self.app.config.devices if d.serial == serial), None)
            trouble = sdr.trouble_of(serial)
            worked = trouble not in sdr.CANT_RUN and (trouble is not None or sdr.has_sent(serial))
            if (
                paused
                or d is None
                or worked
                or serial in self._waiters
                or (views is not None and views.looked_at(d.id))
            ):
                self._stop_trying(serial)
        return paused

    def _stop_trying(self, serial: str) -> None:
        from wavescribe.sources import sdr

        if (w := self._trying.pop(serial, None)) is not None:
            w.close()
            sdr.forget_device(serial)  # idle again (False: a station writes with it now)

    def _hold_for_resume(self, a: Mapping[str, Assignment]) -> bool:
        """While paused: what resume should start is every kept radio station written now,
        with the other stations it holds as they were. True when paused."""
        app = self.app
        with app._held_lock:
            if app.paused_since is None:
                return False
            radio = set(a)
            held = [sid for sid in app._held.get("stations", []) if sid not in radio]
            held += [sid for sid, x in a.items() if isinstance(x, Written)]
            app._held["stations"] = held
            return True

    def close(self) -> None:
        self._closed = True
        self._kick.set()
        self._unlisten()
        self.let_go()
        self.save_places()


def claiming(app: Any, device_id: str, by: str) -> contextlib.AbstractContextManager[None]:
    """``Keeper.claim`` where the app keeps stations, else nothing to claim."""
    keeper = getattr(app, "keeper", None)
    return keeper.claim(device_id, by) if keeper is not None else contextlib.nullcontext()


def lift(app: Any, device_id: str) -> None:
    """``Keeper.lift`` where the app keeps stations (the person tuned the receiver by hand, or
    started a scan with it)."""
    keeper = getattr(app, "keeper", None)
    if keeper is not None:
        keeper.lift(device_id)
