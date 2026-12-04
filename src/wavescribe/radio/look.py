# SPDX-License-Identifier: Apache-2.0
"""One look around over every free receiver (``POST /api/v1/radio/look``).

A look sweeps the scope's runs (radio/scope.py) with each receiver that is free when it
starts: writing no station, not covering for another, not tuned by hand, not under the ear,
not held by another program or a scan, listening not paused (``RadioService.free_for_look``).
Each receiver takes the longest run left that its tuner reaches, sweeps it with ``rtl_power``
and names its FM stations from RDS itself (``scan.scan_runs`` over that one run), then takes
the next: the receivers end at about the same time. A receiver's tuner is known once an rtl
tool has opened its dongle (``sdr.note_tuner``: rtl_power too); before that, every frequency
the receivers tune is taken to be in reach. A run taken that way and found beyond the tuner
once it said which it is goes back to the pool for another receiver, its sweep dropped, and
is never given to that one again; a run no receiver reaches, as their tuners are known now,
is left out. FM broadcast is always on the air, so a receiver whose sweep of it doesn't hear
it (``hears``) says something about the receiver, its antenna most likely, or the place: its
finds are kept aside, the run is marked ``handed_on`` and a new one for the same stretch goes to
a receiver that hasn't tried it, held or free now, and never to this one. A sweep that hears, or
the last one there is, settles the stretch (``_settle``): a receiver is named (``heard_nothing``,
and the note says to check its antenna) only if it found nothing at all there or another found
clearly more, and a named receiver's sweep is never kept; what the others found is kept, the
best sweep and what the rest found besides, as the stretch's last run, under the best sweep's
receiver, so when all found the same little nobody is named.
A receiver with no run left that its tuner reaches is let go at once, in the step that finds
none, and the keeper woken, so what waits for it (its stations, its picture) goes on; the look
never holds one it has nothing for. What each run finds is kept as a
scan's is (the heard list, a saved scan) and marked (radio/marking.py) as soon as the run is
done, its receiver already on its next or let go.

A kept station always wins. While a kept station waits for a receiver the look holds, or for
a receiver to cover for one that can't run, the keeper asks the look to give one up
(``give_up``, from ``Keeper._take_over``): its run stops at once and goes back to the pool, and
once ``rtl_power`` has let the dongle go the keeper is woken to send it. The look goes on with
the receivers it has left, takes one that comes free (one it gave up only once the stations it
gave it up for wait no more), and waits while it has none. A receiver the person sets aside for
another program (``set_aside``) is let go the same way, at once; the run it was sweeping is
handed on (``handed_on``) and a new one for the same stretch waits for another receiver.

It runs on its own threads: closing the page doesn't stop it; ``cancel`` (``DELETE``) and
pausing listening do. It never waits for ever: once it has waited ``WAIT_MAX_S`` with nothing
swept (counted from the last hop swept or stretch done), it stops waiting and ends, saying what
it didn't look at, so that the one look slot isn't held by a look nobody minds. Nothing here
demodulates but FM broadcast's RDS, as a scan does.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from wavescribe.clock import clock_of, pause
from wavescribe.log import event
from wavescribe.radio import bandplan
from wavescribe.radio import scan as scanner
from wavescribe.radio.job import Job
from wavescribe.radio.keeper import claiming
from wavescribe.radio.words import joined, receiver_name, told_names

if TYPE_CHECKING:
    from wavescribe.radio.receiver import IqLines
    from wavescribe.radio.scope import Run
    from wavescribe.radio.service import LookPlan, RadioService

log = logging.getLogger(__name__)

BY = "a look around"  # what holds its receivers, as the keeper says it
POLL_S = 2.0  # how often it looks for a receiver come free elsewhere while runs wait (its own
# receivers wake it at once: one done, one given up), slow enough to cost nothing on battery
LET_GO_S = 5.0  # how long a receiver taken may take to let go of what had it open
WAIT_MAX_S = 600.0  # how long it waits for a receiver with nothing swept before it stops
# FM broadcast stations a sweep must find, at the scan's own margin (``find_signals``: 8 dB over
# the local floor), for its receiver to count as hearing: one or two strong locals come through
# even with no antenna, and a receiver that hears finds many.
HEARS_MIN = 3
# Or the stations whose RDS names it read, told apart by their PI: a stick with no antenna near
# a strong transmitter can read that one's name, hardly two; a good receiver where stations are
# few still names two.
HEARS_NAMED = 2
# FM stations another receiver must find beyond one's on the same stretch to name that one
# when neither hears: found clearly more, not by chance.
CLEARLY_MORE = 3
# Finds of two receivers this close are the same station: half an FM channel.
SAME_STATION_HZ = 50_000


@dataclass(eq=False)
class Part:
    """One of the look's runs and how far it has got."""

    k: int
    run: Run
    seconds: float  # its sweep, typically (``scan.run_seconds``)
    total: int  # its hops
    # waiting, sweeping, naming, done, left_out, unswept, handed_on
    state: str = "waiting"
    receiver: str | None = None
    done: int = 0  # hops swept
    signals: list[scanner.Signal] = field(default_factory=list)
    spectrum: dict[str, Any] | None = None
    stop: threading.Event | None = None  # set to stop its sweep: given up, cancelled, handed on
    empty: bool = False  # its receiver is named for hearing nothing on FM broadcast here
    barred: tuple[str, ...] = ()  # receivers that didn't hear it here: never given it again
    after: Part | None = None  # the run handed on that this one sweeps again
    # Its sweep of FM broadcast, kept aside until the stretch is settled: receiver, sweep,
    # finds, when.
    aside: tuple[Any, Any, list[scanner.Signal], float] | None = None
    # Its receiver swept FM broadcast here after one named and heard it, or found clearly more:
    # it looked there instead.
    instead: bool = False
    # Naming its FM stations: listens done and listens in all (one per cluster of stations),
    # as ``scan.name_fm`` counts them; and before then, how long naming should take.
    naming: tuple[int, int] | None = None
    naming_s: float = 0.0
    naming_most: bool = False  # naming_s counts every channel, as none was heard here yet

    def left_s(self) -> float:
        """About how long it still takes: its sweep less what is swept, then naming (by the
        listens left once their number is known); nothing once it is over."""
        if self.state == "naming" and self.naming is not None:
            done, total = self.naming
            return max(total - done, 0) * scanner.naming_seconds([0])
        if self.state == "sweeping":
            return self.seconds * (1 - min(self.done / (self.total or 1), 1.0)) + self.naming_s
        return self.seconds + self.naming_s if self.state == "waiting" else 0.0

    def view(self) -> dict[str, Any]:
        return {
            "lo_mhz": self.run.lo_hz / 1e6,
            "hi_mhz": self.run.hi_hz / 1e6,
            "bands": [b.id for b in self.run.bands],
            "state": self.state,
            "receiver": self.receiver,
            "heard_nothing": self.empty,
            "naming": (
                {"done": self.naming[0], "total": self.naming[1]}
                if self.state == "naming" and self.naming
                else None
            ),
        }


@dataclass
class Worker:
    """A receiver the look holds, on its own thread."""

    device: Any  # its config.SdrDevice
    cancel: threading.Event = field(default_factory=threading.Event)
    part: Part | None = None
    released: bool = False  # given up for kept stations
    thread: threading.Thread | None = None


def fits(part: Part, tunes: tuple[tuple[int, int], ...]) -> bool:
    """Whether a receiver whose tuner reaches ``tunes`` can sweep the part's run."""
    return any(lo <= part.run.lo_hz and part.run.hi_hz <= hi for lo, hi in tunes)


def on_air(run: Run) -> bool:
    """Whether a run holds FM broadcast, which is always on the air: what a sweep of it finds
    says whether its receiver hears."""
    return any(b.mode == "wfm" and b.privacy == "broadcast" for b in run.bands)


def stations(found: Iterable[scanner.Signal]) -> list[scanner.Signal]:
    """The FM broadcast stations among a sweep's finds: never its receiver's own lines."""
    return [s for s in found if s.mode == "wfm" and s.privacy == "broadcast" and not s.spur]


def hears(found: Iterable[scanner.Signal]) -> bool:
    """Whether a sweep of FM broadcast heard it: ``HEARS_MIN`` stations or more, or the names
    of ``HEARS_NAMED`` stations, distinct by PI (one without a PI by its frequency)."""
    fm = stations(found)
    named = {
        (s.rds or {}).get("pi") or s.freq_hz
        for s in fm
        if isinstance(n := (s.rds or {}).get("ps"), str) and n.strip()
    }
    return len(fm) >= HEARS_MIN or len(named) >= HEARS_NAMED


def _row(rid: str, w: Worker) -> dict[str, Any]:
    """A receiver the look holds, as its view lists it: the run it sweeps (``phase`` sweep,
    or rds while it names FM stations), or ``letting_go`` once it is stopped (given up, the
    look cancelled), until ``rtl_power`` has let the dongle go."""
    p = w.part
    if p is None or w.released or w.cancel.is_set():
        return {
            "id": rid,
            "lo_mhz": None,
            "hi_mhz": None,
            "bands": [],
            "state": None,
            "receiver": rid,
            "phase": "letting_go",
        }
    return {"id": rid, **p.view(), "phase": "rds" if p.state == "naming" else "sweep"}


def schedule(seconds: list[float], receivers: int, *, in_order: bool = False) -> float:
    """How long runs of these lengths take on this many receivers, each taking the longest
    left when it is done with one (as a look does), or the next in ``seconds``' own order."""
    if receivers <= 0:
        return 0.0
    ends = [0.0] * receivers
    for s in seconds if in_order else sorted(seconds, reverse=True):
        k = ends.index(min(ends))
        ends[k] += s
    return max(ends)


Tunes = tuple[tuple[int, int], ...]  # where a receiver's tuner can be set
# Runs in neither total: never to be swept, or handed on to another receiver to sweep again.
UNCOUNTED = ("left_out", "handed_on")


class Look(Job):
    def __init__(
        self,
        service: RadioService,
        plan: LookPlan,
        region: str,
        *,
        rds: bool,
        estimate: tuple[float, str] | None,
        tunes: dict[str, Tunes],
        only: list[str] | None = None,
        walk: bool = False,
        places: list[tuple[int, int]] | None = None,
    ) -> None:
        self.svc = service
        self.only = set(only) if only else None  # the receivers chosen for it, if any
        # After the quick pass, its receivers' own sessions carried window by window over what
        # it swept (radio/walk.py): ``walking`` holds them meanwhile.
        self.walk_wanted = walk or places is not None
        # Places to check again (``RadioService.check_places``): no sweep, a walk over the
        # windows that hold them, each answered (``walk.places``).
        self.places = places
        self.walk: Any = None  # the ``walk.Walk`` once it begins
        self.walkers: dict[str, Any] = {}
        self.app = service.app
        self._clock = clock_of(self.app)
        self.plan = plan
        self.region = region
        self.rds = rds
        # As said before it started: seconds, and "about" or "at_most" (``look_estimate``).
        self.estimate_s, self.estimate_kind = estimate or (None, None)
        self.parts = (
            [] if places is not None else [self._part(k, r) for k, r in enumerate(plan.runs)]
        )
        for p in self.parts:  # no receiver here reaches it: said, never waited for
            if not any(fits(p, t) for t in tunes.values()):
                p.state = "left_out"
        self.workers: dict[str, Worker] = {}  # the receivers it holds, each with a run
        # Receiver id -> the picture of the IQ it names FM stations from, while it sweeps or
        # names a run with FM in it (``looking``).
        self.lines: dict[str, IqLines] = {}
        self._threads: list[threading.Thread] = []  # every worker's, joined before it ends
        self._keeping = 0  # runs done whose finds are being kept (and marked) still
        self.gave_up: list[dict[str, Any]] = []
        self.given: dict[str, tuple[str, ...]] = {}  # receiver -> the stations it went for
        # Receiver -> why it couldn't sweep, as a code of ``FAILED`` (the tool's own words
        # go to the log): not taken again in this look.
        self.failed: dict[str, str] = {}
        self.phase, self.error = "starting", None
        # The note's sentences; None where it says why it gave a receiver up, said in ``view``
        # for whoever reads it, from the stations as they are then.
        self._said: list[str | None] = []
        # Said when no receiver set to look around was free and it took others (roles.py).
        self.fallback: str | None = None
        self.started, self.ended = self._clock(), None
        self.looked, self.not_looked = list(plan.looked), list(plan.not_looked)
        if places is not None:  # no groups looked in: places checked again
            self.looked, self.not_looked = [], []
        self.progressed = self._clock.monotonic()  # the last hop swept or stretch done
        self.stopped_waiting = False
        self.stopped_failed = False  # stopped because only receivers that failed reach the rest
        self.cancelled = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()

    # -- from the service and the keeper ------------------------------------------------------

    def start(self, first: list[Any]) -> None:
        """Begin with the receivers ``first`` (free just now), on the look's own thread."""
        for d in first:
            self._take(d)
        self.start_thread(self._supervise, name="radio-look")

    def holds(self, device_id: str) -> bool:
        with self._lock:
            return self.running and (device_id in self.workers or device_id in self.walkers)

    def looking(self, device_id: str) -> tuple[str | None, IqLines | None]:
        """What it does with receiver ``device_id`` now: "sweeping" or "naming" (else None),
        and while naming, the picture of the IQ the names are read from (``IqLines``)."""
        with self._lock:
            if self.running and device_id in self.walkers:  # its own session draws
                return "walking", None
            w = self.workers.get(device_id) if self.running else None
            p = w.part if w is not None and not w.cancel.is_set() else None
            if p is None or p.receiver != device_id or p.state not in ("sweeping", "naming"):
                return None, None
            return p.state, self.lines.get(device_id) if p.state == "naming" else None

    def held(self) -> list[str]:
        """The receivers it holds now, none of them being given up already (nor let go: set
        aside)."""
        with self._lock:
            if not self.running or any(w.released for w in self.workers.values()):
                return []
            return [i for i, w in self.workers.items() if not w.cancel.is_set()]

    def set_aside(self, device_id: str) -> bool:
        """Receiver ``device_id`` is set aside for another program: let go at once, as one given
        up is, and the run it sweeps handed on (``handed_on``, in neither total): a new one for
        the same stretch waits for another receiver, which the look takes as one comes free.
        The look goes on. True if it held it."""
        with self._lock:
            w = self.workers.get(device_id)
            if w is None or w.cancel.is_set():
                return False
            w.cancel.set()
            p = w.part
            if p is not None and p.receiver == device_id and p.state in ("sweeping", "naming"):
                if p.stop is not None:
                    p.stop.set()
                p.state, p.signals = "handed_on", []
                k = max(q.k for q in self.parts) + 1
                # Not barred from it: taken back, it may sweep the stretch after all.
                again = Part(
                    k,
                    p.run,
                    p.seconds,
                    p.total,
                    barred=p.barred,
                    after=p.after,
                    naming_s=p.naming_s,
                    naming_most=p.naming_most,
                )
                self.parts = sorted([*self.parts, again], key=lambda q: (q.run.lo_hz, q.k))
                where = bandplan.logged_range(p.run.lo_hz, p.run.hi_hz, self.region)
            else:
                where = {}
        event(log, "look_set_aside", receiver=device_id, **where)
        self._wake.set()
        return True

    def give_up(self, device_id: str, stations: list[str]) -> bool:
        """Let receiver ``device_id`` go for the kept ``stations`` (the keeper, under its
        lock: this only asks). Its run goes back to the pool; once ``rtl_power`` has let the
        dongle go, the keeper is woken. One at a time. True if it is being let go."""
        with self._lock:
            w = self.workers.get(device_id)
            if w is None or w.released or any(x.released for x in self.workers.values()):
                return False
            w.released = True
            w.cancel.set()
            if w.part is not None and w.part.stop is not None:
                w.part.stop.set()
            self.given[device_id] = tuple(stations)
            self.gave_up.append({"receiver": device_id, "for": list(stations), "at": self._clock()})
        event(log, "look_gave_up", receiver=device_id, stations=stations)
        self._wake.set()  # said at once
        return True

    def cancel(self) -> None:
        self.cancelled.set()
        with self._lock:
            for w in self.workers.values():
                w.cancel.set()
                if w.part is not None and w.part.stop is not None:
                    w.part.stop.set()
        self._wake.set()

    def view(self, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """The look as ``GET /api/v1/radio/look`` gives it. ``kinds``: the kinds of radio
        the caller may be given (None: every kind): where it gave a receiver up to write
        stations, ``gave_up`` holds only those of these kinds, and ``note`` says the others
        "a station" (``words.told_names``)."""
        with self._lock:
            parts = list(self.parts)
            # Every receiver it holds, as ``holds`` reads them: the two never disagree.
            looking = [_row(rid, w) for rid, w in self.workers.items()] if self.running else []
            gave_up = [dict(g) for g in self.gave_up]
            said = list(self._said)
        note = " ".join(
            self._gave_up_words(gave_up[-1], kinds) if s is None else s
            for s in said
            if s is not None or gave_up
        )
        if kinds is not None:
            for g in gave_up:
                g["for"] = [
                    s.id
                    for s in self.svc.stations_of(g["for"])
                    if bandplan.kind_given(kinds, s.privacy)
                ]
        failed = self._failed_listed()
        counted = [p for p in parts if p.state not in UNCOUNTED]
        held = len(looking)
        left_s = (
            round(schedule([p.left_s() for p in counted], held), 1)
            if self.running and held
            else None
        )
        total = sum(p.total for p in counted) or 1
        done = sum(p.total if p.state == "done" else p.done for p in counted)
        signals = sorted((s for p in parts for s in p.signals), key=lambda s: s.freq_hz)
        found: dict[str, int] = dict.fromkeys(self.looked, 0)
        for s in signals:
            g = bandplan.band_group(s.band)
            if g is not None:
                found[g] = found.get(g, 0) + 1
        return {
            "phase": self.phase,
            "error": self.error,
            "what": self.plan.what,
            "looked": list(self.looked),
            "not_looked": list(self.not_looked),
            "started": self.started,
            "seconds": round((self.ended or self._clock()) - self.started),
            "estimate_s": self.estimate_s,
            "estimate_kind": self.estimate_kind,
            # What is left of it now, as the look learns it (naming once its listens are
            # counted, a stretch handed on to another receiver): null while none is held.
            "left_s": left_s,
            # "at_most" while a stretch whose stations no one has counted yet is to be named.
            "left_kind": "at_most"
            if any(p.naming_most and p.state in ("waiting", "sweeping") for p in counted)
            else "about",
            "swept": round(min(done / total, 1.0), 3),
            "runs_done": sum(p.state == "done" for p in parts),
            "runs_total": len(counted),
            "runs": [p.view() for p in parts],
            # The receivers whose sweep of FM broadcast heard nothing in this look.
            "heard_nothing": sorted({p.receiver for p in parts if p.empty and p.receiver}),
            "receivers": looking,
            # The receivers the person chose for it ("look around with this one alone"), or
            # null: any free one.
            "chosen": sorted(self.only) if self.only else None,
            "found": found,
            "signals": [s.to_dict() for s in signals],
            "spectra": [p.spectrum for p in parts],
            # The walk after the quick pass (radio/walk.py ``Walk.view``: windows_done,
            # windows_total, expected_s, left_s, at), or null.
            "walk": self.walk.view() if self.walk is not None else None,
            "gave_up": gave_up,
            # The receivers that couldn't look around, each with why (``FAILED``'s codes) in a
            # sentence that says what to do.
            "failed": [
                {"receiver": rid, "code": code, "said": failed_words([rid], code)}
                for rid, code in failed
            ],
            "note": note,
            "fallback": self.fallback,
        }

    # -- inside --------------------------------------------------------------------------------

    def _part(self, k: int, run: Run) -> Part:
        """A stretch to sweep, with how long naming its FM stations should take when FM is
        named (``RadioService.naming_guess``): what is left of it counts that until naming
        starts (``Part.left_s``)."""
        naming_s, most = self.svc.naming_guess(run) if self.rds else (0.0, False)
        return Part(
            k,
            run,
            scanner.run_seconds(run),
            scanner.run_hops(run),
            naming_s=naming_s,
            naming_most=most,
        )

    def _supervise(self) -> None:
        try:
            while not self.cancelled.is_set():
                self._unreached()
                with self._lock:
                    waiting = [p for p in self.parts if p.state == "waiting"]
                    working = bool(self.workers) or self._keeping > 0
                if not waiting and not working:
                    break
                if waiting:
                    for d in self._comes_free():
                        self._take(d)
                with self._lock:
                    working = bool(self.workers) or self._keeping > 0
                if not working and self._clock.monotonic() - self.progressed >= WAIT_MAX_S:
                    self._stop_waiting()
                    break
                if waiting and not working and self._only_failed_reach():
                    self.stopped_failed = True  # none that could sweep the rest will come
                    self._stop_waiting()
                    break
                self.phase = "looking" if working else "waiting"
                self._said = self._words(working)
                pause(self._clock, POLL_S, self._wake)
                self._wake.clear()
            with self._lock:
                workers = list(self.workers.values())
            for w in workers:  # cancelled: each lets its dongle go before the look ends
                w.cancel.set()
            self._join(list(self._threads))  # and what was found is kept, or not, by then
            if self.walk_wanted and not self.cancelled.is_set():
                self._walk()
            self._end()
        except Exception as e:
            log.exception("a look around failed")
            self.error, self.phase = str(e), "error"
        finally:
            self.ended = self.ended or self._clock()
            keeper = getattr(self.app, "keeper", None)
            if keeper is not None:
                keeper.wake()  # its receivers are free again: what waited for them goes on

    def _unreached(self) -> None:
        """Runs waiting that no receiver here reaches, now that a tuner has said which it is
        (learnt from a sweep): left out, as those none reached at the start are. A run handed
        on that no receiver held or free now may take any more (each that could didn't hear it
        there) is dropped, and its stretch settled by the sweeps it had (``_settle``)."""
        tunes = {d.id: self.svc.tunes(d.id) for d in self.app.config.devices}
        with self._lock:
            again = any(p.state == "waiting" and p.barred for p in self.parts)
        could = self._could_take() if again else set()
        keep = []
        with self._lock:
            for p in list(self.parts):
                if p.state != "waiting":
                    continue
                if not any(fits(p, t) for t in tunes.values()):
                    p.state = "left_out"
                    where = bandplan.logged_range(p.run.lo_hz, p.run.hi_hz, self.region)
                    event(log, "look_left_out", **where)
                elif p.after is not None and not any(
                    fits(p, tunes[i]) for i in could - set(p.barred) if i in tunes
                ):
                    keep.append(self._drop_retry(p))
        for kept in keep:
            if kept:
                self._keep(*kept)

    def _drop_retry(self, p: Part) -> tuple[Any, ...] | None:
        """Under the lock: run ``p``, handed on, that no receiver will sweep, dropped; its
        stretch is settled by the sweeps it had. What to keep, counted until it is kept."""
        self.parts = [q for q in self.parts if q is not p]
        kept = self._settle(p.after) if p.after is not None else None
        if kept:
            self._keeping += 1
        return kept

    def _could_take(self) -> set[str]:
        """The receivers that could take a run now: those the look holds (none being let go)
        and those free for it."""
        free = {d.id for d in self._comes_free()}
        with self._lock:
            held = {i for i, x in self.workers.items() if not x.released and not x.cancel.is_set()}
        return (free | held) - set(self.failed)

    def _join(self, threads: list[threading.Thread]) -> None:
        for t in threads:
            t.join(30)

    def _end(self) -> None:
        if self.cancelled.is_set():
            self.phase, self.error = "error", "cancelled"
            return
        signals = [s for p in self.parts for s in p.signals]
        store = getattr(self.app, "store", None)
        if store is not None:
            store.achievements.scan_named(signals)
        left = [p for p in self.parts if p.state == "left_out"]
        said: list[str | None] = [w] if (w := self._failed_words()) else []  # first: to do
        if heard_nothing := self._heard_nothing_words():
            said.append(heard_nothing)
        if self.stopped_waiting:
            unswept = dict.fromkeys(
                b.name for p in self.parts if p.state == "unswept" for b in p.run.bands
            )
            lead = "" if self.stopped_failed else "Stopped waiting: no receiver came free. "
            if unswept or not self.stopped_failed:
                said.append(f"{lead}Not looked at: {', '.join(unswept)}.")
        if self.gave_up:
            said.append(None)  # why it gave a receiver up: said in ``view``
        if left:
            said.append(
                f"{len(left)} of its stretches no receiver here tunes: "
                f"{', '.join(_names(p.run) for p in left)}."
            )
        self._said = said
        self.phase = "done"
        event(
            log,
            "look_done",
            runs=len(self.parts),
            signals=len(signals),
            seconds=round(self._clock() - self.started, 1),
            gave_up=len(self.gave_up),
        )

    def _only_failed_reach(self) -> bool:
        """Whether every receiver here that reaches a run still waiting couldn't sweep in this
        look (unplugged, held by another program, failing): none that could will come free, so
        waiting for one is pointless."""
        tunes = {d.id: self.svc.tunes(d.id) for d in self.app.config.devices}
        with self._lock:
            if not self.failed:
                return False
            waiting = [p for p in self.parts if p.state == "waiting"]
            return bool(waiting) and all(
                i in self.failed
                for p in waiting
                for i, t in tunes.items()
                if fits(p, t) and i not in p.barred
            )

    def _stop_waiting(self) -> None:
        """Waited long enough with nothing swept: the stretches still waiting are left
        unswept, and their groups that had nothing swept elsewhere weren't looked at; one
        handed on is settled by the sweeps it had."""
        keep = []
        with self._lock:
            for p in list(self.parts):
                if p.state == "waiting" and p.after is not None:
                    keep.append(self._drop_retry(p))
                elif p.state == "waiting":
                    p.state = "unswept"
            swept = {b.group for p in self.parts if p.state == "done" for b in p.run.bands}
            unswept = {b.group for p in self.parts if p.state == "unswept" for b in p.run.bands}
            gone = [g for g in self.looked if g in unswept and g not in swept]
            self.looked = [g for g in self.looked if g not in gone]
            self.not_looked = sorted({*self.not_looked, *gone}, key=_order)
            self.stopped_waiting = True
        event(
            log,
            "look_stopped_waiting",
            unswept=sum(p.state == "unswept" for p in self.parts),
            not_looked=gone,
        )
        for kept in keep:
            if kept:
                self._keep(*kept)

    def _comes_free(self) -> list[Any]:
        """The receivers free now that the look doesn't hold and may take: not one that
        couldn't sweep, nor one it gave up while the stations it went for still wait."""
        waiting = self.svc.waiting_stations()
        out = []
        for d in self.svc.free_for_look(prefer=self.only is None):
            if d.id in self.workers or d.id in self.failed:
                continue
            if self.only is not None and d.id not in self.only:
                continue
            if set(self.given.get(d.id, ())) & waiting:
                continue
            out.append(d)
        return out

    def _take(self, d: Any) -> None:
        """Take receiver ``d`` if a waiting run fits it, as a scan takes one: claimed while
        what had it open (a view, the ear) lets go."""
        from wavescribe.sources import sdr

        tunes = self.svc.tunes(d.id)
        with self._lock:
            if not any(
                p.state == "waiting" and fits(p, tunes) and d.id not in p.barred for p in self.parts
            ):
                return
        with claiming(self.app, d.id, BY):
            if d.id not in {x.id for x in self.svc.free_for_look(claimed=d.id)}:
                return
            deadline = self._clock.monotonic() + LET_GO_S  # a clock set back never lengthens it
            while not sdr.forget_device(d.serial):  # a view or a try still has it
                if self._clock.monotonic() > deadline:
                    return
                self._clock.sleep(0.1)
            w = Worker(d)
            with self._lock:
                first = self._pick(w, tunes)  # held with its run, never idle
                if first is None:  # another took the last one meanwhile
                    return
                self.workers[d.id] = w
                self.given.pop(d.id, None)
                w.thread = threading.Thread(
                    target=self._work, args=(w, first), daemon=True, name=f"radio-look-{d.id}"
                )
                self._threads.append(w.thread)
        w.thread.start()

    def _pick(self, w: Worker, tunes: Tunes) -> Part | None:
        """Under the lock: the longest waiting run that ``tunes`` reach, now worker ``w``'s;
        None when it has none to do (nor while it is being stopped)."""
        if w.cancel.is_set() or self.cancelled.is_set():
            return None
        me = w.device.id
        fit = [
            p for p in self.parts if p.state == "waiting" and fits(p, tunes) and me not in p.barred
        ]
        if not fit:
            return None
        p = self._first(fit, me)
        p.state, p.receiver, p.done = "sweeping", w.device.id, 0
        p.stop = threading.Event()
        w.part = p
        return p

    def _first(self, fit: list[Part], me: str) -> Part:
        """Under the lock: the run to sweep next of ``fit``: the first in the person's order
        (the longest of those), as long as sweeping it first makes the whole look no longer
        than the longest-first order would (with one receiver it never does); else the longest,
        as a look always took."""
        longest = max(fit, key=lambda p: (p.seconds, -p.k))
        first = min(fit, key=lambda p: (self.plan.rank(p.run), -p.seconds, p.k))
        if first is longest:
            return first
        held = {i for i, x in self.workers.items() if not x.released} | {me}
        waiting = [p.seconds for p in self.parts if p.state == "waiting"]
        rest = sorted(waiting, reverse=True)
        rest.remove(first.seconds)
        ordered = schedule([first.seconds, *rest], len(held), in_order=True)
        return first if ordered <= schedule(waiting, len(held)) + 0.5 else longest

    def _next(self, w: Worker) -> Part | None:
        """Worker ``w``'s next run, within its tuner as known now; with none, it is let go in
        the same step, so the look never holds a receiver it has nothing for."""
        tunes = self.svc.tunes(w.device.id)  # a tuner said since it was taken counts
        with self._lock:
            p = self._pick(w, tunes)
            dropped = p is None and self._drop(w)
        if dropped:
            self._freed()
        return p

    def _drop(self, w: Worker) -> bool:
        """Under the lock: worker ``w`` no longer held (its run, if it was sweeping it, back to
        the pool). True if it was held until now."""
        p = w.part
        if p is not None and p.receiver == w.device.id and p.state in ("sweeping", "naming"):
            p.state, p.receiver, p.done, p.signals = "waiting", None, 0, []
        w.part = None
        if self.workers.get(w.device.id) is not w:
            return False
        del self.workers[w.device.id]
        return True

    def _freed(self) -> None:
        """A receiver let go: the keeper sends what waits for it, and the look goes on."""
        keeper = getattr(self.app, "keeper", None)
        if keeper is not None:
            keeper.wake()
        self._wake.set()

    def _work(self, w: Worker, p: Part | None) -> None:
        try:
            while p is not None:
                swept = self._sweep(w, p)
                p = self._next(w) if swept is not None else None
                if swept:  # kept with the receiver on its next run, or let go already
                    self._keep(*swept)
        finally:
            with self._lock:
                dropped = self._drop(w)
            if dropped:
                self._freed()

    def _keep(
        self,
        d: Any,
        plan: LookPlan,
        k: int,
        run: Run,
        sw: Any,
        found: list[scanner.Signal],
        now: float,
    ) -> None:
        try:
            self.svc.keep_finds(d, plan, k, run, sw, found, now)
        except Exception:
            log.exception("a look around couldn't keep what receiver %s found", d.id)
        finally:
            with self._lock:
                self._keeping -= 1
            self._wake.set()

    def _sweep(self, w: Worker, p: Part) -> tuple[Any, ...] | None:
        """Sweep part ``p`` with worker ``w``'s receiver: what to keep of it (empty when it
        was handed on), or None when the receiver is done (given up, cancelled, failing)."""
        d = w.device

        def progress(prog: scanner.Progress) -> None:
            with self._lock:
                if p.receiver != d.id or p.state not in ("sweeping", "naming"):
                    return
                done = min(prog.done, p.total) if prog.phase == "sweep" else p.total
                if done > p.done:
                    self.progressed = self._clock.monotonic()
                p.done = done
                if prog.spectrum is not None:  # shown at once: FM's may be settled again
                    p.spectrum = prog.spectrum  # (``_settle``); final once the run is done
                if prog.phase == "rds":
                    p.state = "naming"
                    p.naming = (prog.done, prog.total)
                if prog.signals:
                    p.signals = list(prog.signals)

        lines = None
        if self.rds:  # imported here: the receiver's numerics load only once a look names FM
            from wavescribe.radio.receiver import IqLines

            lines = IqLines(scanner.NAMING_RATE, bandplan.device_gain(d)[0], clock=self._clock)
        with self._lock:
            if lines is not None:
                self.lines[d.id] = lines
        try:
            [(sw, found)] = scanner.scan_runs(
                d.serial,
                [p.run],
                self.region,
                # its own, capped through its upconverter (``bandplan.gain_at``)
                gain_db=bandplan.gain_at(
                    d.gain_db,
                    p.run.lo_hz,
                    p.run.hi_hz,
                    d.hf_gain_db,
                    bandplan.switch_of(d.serial),
                )[0],
                ppm=d.ppm,
                rds=self.rds,
                spurs=self.svc.catalog.spurs(d.serial),
                on_progress=progress,
                cancel=p.stop,
                on_iq=lines.feed if lines is not None else None,
            )
        except scanner.Cancelled:
            if w.cancel.is_set():  # given up, or the look cancelled: this receiver is done
                self._back(p)
                return None
            return ()  # handed on: on to the next
        except scanner.ScanError as e:  # busy, rtl_power missing or failing: not this one
            if self._beyond(w, p):  # or failing beyond its tuner: on to the next
                return ()
            self._back(p)
            with self._lock:
                self.failed[d.id] = failed_code(e)
            log.warning("receiver %s couldn't look around: %s", d.id, e)
            return None
        finally:  # named or not: no picture of it left
            with self._lock:
                self.lines.pop(d.id, None)
        if self._beyond(w, p):
            return ()
        if on_air(p.run):
            return self._fm(w, p, sw, found)
        now = self._clock()
        with self._lock:
            if p.state == "handed_on":  # as it ended: nothing of it is kept
                return ()
            p.signals, p.spectrum, p.state, p.done = found, sw.downsampled(), "done", p.total
            self.progressed = self._clock.monotonic()
            self._keeping += 1  # the look ends once they are kept
            return (d, self.plan, p.k, p.run, sw, found, now)

    def _beyond(self, w: Worker, p: Part) -> bool:
        """Whether the receiver's tuner, said as the sweep opened its dongle, doesn't reach the
        run after all (it was taken while the tuner wasn't known): the run goes back to the
        pool, nothing of its sweep kept, for another receiver; ``_next`` reads the tuner, so it
        never comes back to this one, and with none that reaches it, it is left out."""
        if fits(p, self.svc.tunes(w.device.id)):
            return False
        self._back(p)
        event(
            log,
            "look_beyond_tuner",
            receiver=w.device.id,
            **bandplan.logged_range(p.run.lo_hz, p.run.hi_hz, self.region),
        )
        self._wake.set()
        return True

    def _fm(self, w: Worker, p: Part, sw: Any, found: list[scanner.Signal]) -> tuple[Any, ...]:
        """A sweep of FM broadcast, which is always on the air: one that doesn't hear it
        (``hears``) is about the receiver, its antenna most likely, or the place. Its finds are
        kept aside, the run handed on (``handed_on``, in neither total) and a new one for the
        same stretch waits for a receiver that hasn't tried it, held by the look or free now.
        A sweep that hears, or the last there is, settles the stretch (``_settle``)."""
        rid, now = w.device.id, self._clock()
        could = set() if hears(found) else self._could_take()
        tunes = {i: self.svc.tunes(i) for i in could}
        with self._lock:
            if p.state == "handed_on":  # its receiver set aside
                return ()
            p.aside, p.done = (w.device, sw, found, now), p.total
            self.progressed = self._clock.monotonic()
            barred = (*p.barred, rid)
            others = (
                []
                if hears(found)
                else sorted(i for i in could if i not in barred and fits(p, tunes[i]))
            )
            if not others:
                kept = self._settle(p)
                if kept:
                    self._keeping += 1  # the look ends once they are kept
                return kept or ()
            p.state, p.signals = "handed_on", []
            k = max(q.k for q in self.parts) + 1
            again = Part(
                k,
                p.run,
                p.seconds,
                p.total,
                barred=barred,
                after=p,
                naming_s=p.naming_s,
                naming_most=p.naming_most,
            )
            self.parts = sorted([*self.parts, again], key=lambda q: (q.run.lo_hz, q.k))
        event(
            log,
            "look_handed_on",
            receiver=rid,
            **bandplan.logged_range(p.run.lo_hz, p.run.hi_hz, self.region),
            found=len(stations(found)),
            handed_to=others,
        )
        self._wake.set()
        return ()

    def _settle(self, last: Part) -> tuple[Any, ...] | None:
        """Under the lock: the stretch of FM broadcast that run ``last`` swept last, after the
        runs it was handed on from, is settled by their sweeps. A receiver is named (``empty``)
        only if it found no station there, or another found clearly more: heard it where this
        one didn't, or ``CLEARLY_MORE`` stations more. A named receiver's sweep is never kept.
        The best of the others' is, with the stations the rest of them found besides, as the
        stretch's last run, done: the best sweep's own, moved last (it takes the last one's
        ``k``), every other try ``handed_on``. When every receiver found the same little,
        that's the place, not their antennas, and nobody is named; when all are named, the last
        sweep is the run, with nothing found. What to keep, or None."""
        chain = [last]
        while chain[0].after is not None:
            chain.insert(0, chain[0].after)
        swept = [(q, q.aside) for q in chain if q.aside is not None]

        def more(a: tuple[Any, ...], than: tuple[Any, ...]) -> bool:  # heard it, or clearly more
            n = len(stations(than[2]))
            return hears(a[2]) or len(stations(a[2])) >= n + CLEARLY_MORE

        for i, (q, a) in enumerate(swept):
            n = len(stations(a[2]))
            q.empty = not hears(a[2]) and (
                n == 0 or any(more(b, a) for o, b in swept if o is not q)
            )
            # Only one that swept after a named one, and heard it or found clearly more.
            q.instead = not q.empty and any(o.empty and more(a, b) for o, b in swept[:i])
            q.state, q.signals, q.spectrum = "handed_on", [], None
        heard = [(q, a) for q, a in swept if not q.empty]
        event(
            log,
            "look_fm_settled",
            **bandplan.logged_range(last.run.lo_hz, last.run.hi_hz, self.region),
            swept=[q.receiver for q, _ in swept],
            named=[q.receiver for q, _ in swept if q.empty],
            found=[len(stations(a[2])) for _, a in swept],
        )
        for q, _ in swept:
            q.aside = None
        if not heard:
            last.state = "done"
            return None
        # The most stations; of equals, the latest, so the runs stay in the order swept.
        top, best = max(reversed(heard), key=lambda h: len(stations(h[1][2])))
        if top is not last:  # the kept run comes last, as the page shows a stretch by its last
            top.k, last.k = last.k, top.k
            self.parts.sort(key=lambda q: (q.run.lo_hz, q.k))
        d, sw, found, now = best
        found = list(found)
        for _, a in heard:
            if a is not best:
                found += [
                    s
                    for s in stations(a[2])
                    if all(abs(s.freq_hz - t.freq_hz) >= SAME_STATION_HZ for t in found)
                ]
        found.sort(key=lambda s: s.freq_hz)
        top.state, top.signals, top.spectrum = "done", found, sw.downsampled()
        return (d, self.plan, top.k, top.run, sw, found, now)

    # -- the walk ---------------------------------------------------------------------------

    def _walk(self) -> None:
        """Carry the free receivers' own sessions window by window over what was swept
        (radio/walk.py), each held by the look meanwhile; let go after."""
        from wavescribe.radio import walk as W

        stretches = [
            (p.k, p.run.lo_hz, p.run.hi_hz, [s.freq_hz for s in p.signals if not s.spur])
            for p in self.parts
            if p.state == "done"
        ]
        free = [
            d
            for d in self.svc.free_for_look(prefer=self.only is None)
            if (self.only is None or d.id in self.only) and d.id not in self.failed
        ]
        if (not stretches and self.places is None) or not free:
            return
        span = W.span_hz(free[0].sample_rate)
        ws = (
            W.at_places([f for f, _ in self.places], span)
            if self.places is not None
            else W.plan(stretches, span)
        )
        walkers = [w for d in free if (w := self._walker(d)) is not None]
        if not ws or not walkers:
            for w in walkers:
                self._let_walker_go(w)
            return
        walk = W.Walk(
            ws,
            walkers,
            self._walk_finds,
            self.cancelled,
            places=self.places,
            region=self.region,
            clock=self._clock,
        )
        with self._lock:
            self.walk = walk
        self.phase = "walking"
        event(
            log,
            "walk_start",
            windows=walk.total,
            receivers=len(walkers),
            expected_s=walk.expected_s,
        )
        try:
            walk.run()
        finally:
            for w in walkers:
                self._let_walker_go(w)
        event(
            log,
            "walk_done",
            windows=sum(w.done for w in walkers),
            skipped=walk.skipped,
            seconds=round(self._clock() - walk.started, 1),
        )

    def _walker(self, d: Any) -> Any:
        """Take free receiver ``d`` to walk with, its session drawing (a monitor holds it)."""
        from wavescribe.radio import walk as W
        from wavescribe.sources import sdr

        with claiming(self.app, d.id, BY):
            if d.id not in {x.id for x in self.svc.free_for_look(claimed=d.id, prefer=False)}:
                return None
            deadline = self._clock.monotonic() + LET_GO_S
            while not sdr.forget_device(d.serial):  # a view or a try still has it
                if self._clock.monotonic() > deadline:
                    return None
                self._clock.sleep(0.1)
            try:
                dev = sdr.shared_device(d)
            except ValueError:
                return None
            if not dev.available:
                return None
            mon = sdr.SpectrumMonitor(dev)
            mon.station_id = f"walk:{d.id}"
            dev.attach(mon)  # type: ignore[arg-type]
            w = W.Walker(d, dev, mon, self.svc.tunes(d.id))
            with self._lock:
                self.walkers[d.id] = w
        return w

    def _let_walker_go(self, w: Any) -> None:
        from wavescribe.sources import sdr

        w.monitor.close()
        deadline = self._clock.monotonic() + LET_GO_S
        while not sdr.forget_device(w.device.serial) and self._clock.monotonic() < deadline:
            self._clock.sleep(0.05)
        with self._lock:
            self.walkers.pop(w.device.id, None)

    def _walk_finds(self, w: Any) -> list[dict[str, Any]]:
        """What the marks hold in walker ``w``'s window now: each find's frequency, how far its
        ladder has got (``rung``) and what its sound rung waits on (``waits``)."""
        from wavescribe.radio import walk as W

        marking = getattr(self.app, "marks", None)
        if marking is None or w.at is None:
            return []
        half = W.span_hz(w.dev.config.sample_rate) / 2
        c = w.at.center_hz
        out = []
        for m in marking.view(c - half, c + half)["marks"]:
            rungs = (m.get("ladder") or {}).get("rungs") or []
            waits = rungs[2].get("waits") if len(rungs) > 2 else None
            out.append(
                {
                    "mhz": m["freq_hz"] / 1e6,
                    "rung": m["rung"],
                    "waits": waits["reason"] if waits else None,
                    "last_seen": m.get("last_seen"),
                }
            )
        return out

    def _back(self, p: Part) -> None:
        with self._lock:
            if p.state != "handed_on":
                p.state, p.receiver, p.done, p.signals = "waiting", None, 0, []

    def _words(self, working: bool) -> list[str | None]:
        """The sentences on how the look goes, for the page; none while all is plain. None
        stands where it says why it gave a receiver up (``view`` says it)."""
        said: list[str | None] = [w] if (w := self._failed_words()) else []
        if self.gave_up:
            said.append(None)
        if not said:
            return [] if working else ["Waiting for a receiver to come free."]
        with self._lock:
            others = [rid for rid, x in self.workers.items() if not x.released]
        if others:
            return [*said, f"The look goes on with {_receivers(others)}."]
        return [*said, "The look waits for a receiver to come free."]

    def _heard_nothing_words(self) -> str:
        """What the look says of the receivers named for hearing nothing on FM broadcast
        (``_settle``): to check their antennas, and who looked there instead (after them, and
        heard it or found clearly more), or, when every receiver that tried found nothing at
        all, that none heard anything."""
        tried = [p for p in self.parts if p.empty and p.receiver]
        if not tried:
            return ""
        deaf = sorted({p.receiver for p in tried if p.receiver})
        heard = sorted(
            {p.receiver for p in self.parts if p.instead and p.receiver and p.receiver not in deaf}
        )
        who = _receivers(deaf)
        said = (
            f"{who[0].upper()}{who[1:]} heard nothing on FM radio, where stations are always "
            f"on: check {'its antenna' if len(deaf) == 1 else 'their antennas'}."
        )
        if heard:
            instead = _receivers(heard)
            return f"{said} {instead[0].upper()}{instead[1:]} looked there instead."
        reach = {
            d.id
            for d in self.app.config.devices
            if any(fits(p, self.svc.tunes(d.id)) for p in tried)
        }
        found = any(p.signals for p in self.parts if on_air(p.run))
        if len(deaf) > 1 and reach <= set(deaf) and not found:
            return (
                "No receiver heard anything on FM radio, where stations are always on: "
                "check the antennas."
            )
        return said

    def _failed_listed(self) -> list[tuple[str, str]]:
        """``failed`` in the order receivers are listed, not the order their sweeps failed in:
        the same state always reads the same."""
        order = [d.id for d in self.app.config.devices]
        with self._lock:
            failed = dict(self.failed)
        return sorted(
            failed.items(), key=lambda f: (order.index(f[0]) if f[0] in order else len(order), f[0])
        )

    def _failed_words(self) -> str:
        """The receivers that couldn't look around, grouped by why, each with what to do."""
        by: dict[str, list[str]] = {}
        for rid, code in self._failed_listed():
            by.setdefault(code, []).append(rid)
        return " ".join(failed_words(ids, code) for code, ids in by.items())

    def _gave_up_words(self, g: dict[str, Any], kinds: Collection[str] | None = None) -> str:
        """Why the look gave a receiver up (``g``, one of ``gave_up``), naming the stations as
        ``words.told_names`` does for a caller given ``kinds`` (None: every kind)."""
        names = told_names(self.svc.stations_of(g["for"]), kinds)
        return (
            f"Receiver {receiver_name(g['receiver'])} stopped looking around to write "
            f"{joined(names) or 'one of your stations'}: your stations come "
            "first."
        )


def _order(group_id: str) -> int:
    """Where a group comes in the band plan's order (as ``scope.offered`` lists them)."""
    ids = [g.id for g in bandplan.groups()]
    return ids.index(group_id) if group_id in ids else len(ids)


def _names(run: Run) -> str:
    return ", ".join(dict.fromkeys(b.name for b in run.bands))


def _receivers(ids: list[str]) -> str:
    names = [receiver_name(i) for i in ids]
    return f"receiver {names[0]}" if len(names) == 1 else f"receivers {joined(names)}"


# Why a receiver couldn't look around, and what to do, for one receiver and for more.
FAILED = {
    "unplugged": (
        "{Who} isn't plugged in: plug it in, then look around again.",
        "{Who} aren't plugged in: plug them in, then look around again.",
    ),
    "busy": (
        "Another program has {who} open: close it, then look around again.",
        "Other programs have {who} open: close them, then look around again.",
    ),
    "failed": (
        "{Who} couldn't look around: unplug it, wait a few seconds and plug it in "
        "again, then look around again.",
        "{Who} couldn't look around: unplug them, wait a few seconds and plug them in "
        "again, then look around again.",
    ),
}


def failed_code(e: Exception) -> str:
    """``FAILED``'s code for a sweep's error: the tool's own words are for the log."""
    if isinstance(e, scanner.Unplugged):
        return "unplugged"
    return "busy" if isinstance(e, scanner.Busy) else "failed"


def failed_words(ids: list[str], code: str) -> str:
    who = _receivers(ids)
    one, more = FAILED.get(code, FAILED["failed"])
    return (one if len(ids) == 1 else more).format(who=who, Who=who[0].upper() + who[1:])
