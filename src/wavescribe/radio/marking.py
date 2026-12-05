# SPDX-License-Identifier: Apache-2.0
"""The serve app's marks: every receiver's session feeds one ``Marks`` (radio/marks.py), which
the Radio page reads (``GET /api/v1/radio/marks``) and which is kept in the store.

A receiver's session reports on its dongle's thread what its detector saw, each look once its
window is settled, and each landing; ``MarkKeeper.attach`` wires a session to the marks. The
page's answer adds what only the app knows: which running receivers' windows cover each mark
now (``held_by``), the latest look of each, the steady carriers counted and not drawn, and a
name, the user's or the one a station sends, from the heard catalogue.

What a sweep finds (Look around, a scan of a band: ``RadioService``) is given to the marks
too (``MarkKeeper.swept``): a find outside every receiver's window is a mark at rest that no
receiver holds (``held_by`` empty).

Drawing is not receiving: a mark holds a place, a width, a kind, times and a class, never
sound or words. Private radio is only ``seen`` here until the person has confirmed they may
listen to it (``QUIET_UNTIL_CONFIRMED``): not lit as active, quiet now or a ghost before then.
A digital signal is a find like any other.

Each mark, and each find of the heard list in the radio view (``ladders``), carries its
identification ladder in words (``ladder.view``): the place, the shape the receivers measured
(``on_shape``), the sound where a kept station on it runs (its gate, the language set on it,
its latest line), where a receiver whose window holds it listened for a moment (radio/probe.py:
a free receiver, or one writing stations, with no retune: speech or music, and the language it
sounds like where a Whisper is loaded already; no probe recognises words) or its
programme type says, and a name only the station sends (RDS, from a kept station, a scan or a
probe), or the person gave. Nothing here opens, moves or holds a receiver to find out more.
What to listen to for a moment is chosen on the dongle's thread from what ``_refresh`` keeps,
every ``FREE_S`` on its own thread: the receivers free or writing stations, the kept stations'
places and the kinds of radio that may be listened to. A mark the person ignores stays where
it is and is never called new.

The marks whose class keeps text are written every ``SAVE_S`` and when serve stops, for as long
as their class keeps text (the store's own retention where the class says so); the others,
private and digital radio by default, live for the run only. They are read back at the next
start: seen before, so never new and never "quiet now".
"""

from __future__ import annotations

import logging
import threading
import time
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from wavescribe.clock import clock_of, pause
from wavescribe.dsp import NARROW_MARGIN_HZ, in_band
from wavescribe.log import event
from wavescribe.radio import bandplan, ladder
from wavescribe.radio.ear import EarOn
from wavescribe.radio.ladder import WIDE_HZ
from wavescribe.radio.marks import (  # text_days: read from here too
    GHOST_LOOKS,
    STICKY_HZ,
    WIDE,
    WIDE_STICKY,
    Found,
    Look,
    Mark,
    Marks,
    Went,
    out_of_place,
    text_days,
)
from wavescribe.radio.offers import (
    QUIET_UNTIL_CONFIRMED,  # one list, as kind_rules says it
    hear_note,
)
from wavescribe.radio.probe import Prober, Target

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.config import Station
    from wavescribe.radio.receiver import ReceiverSession, Seen
    from wavescribe.radio.scan import Signal, Sweep
    from wavescribe.store import Store

log = logging.getLogger(__name__)

SAVE_S = 120.0
NAMES_S = 10.0  # the heard catalogue is read again at most this often for names
SWEEPS_MAX = 64  # stretches whose latest sweep's out-of-place wide signals are counted
# What the detector reports that the radio's history notes (radio/history.py): a narrow
# transmission once it has ended, and a wide signal or a carrier once it is noted.
HISTORY_KINDS = ("end", "short", "noted")
LINES_S = 10.0  # a kept station's latest line is read again at most this often
NEAR_WIDE_HZ, NEAR_NARROW_HZ = 50_000, 6_000  # a kept station this close is on the find
FREE_S = 5.0  # the receivers free and the kept places: this fresh
# Receivers busy with this that a probe may still use: its find's channel comes from the window
# they hold anyway, with no retune (``busy`` codes, radio/service.py).
PROBE_ON = ("writing", "covering")
# On the speech model's queue: after every live utterance and every re-check (asr/recheck.py
# ``PRIORITY``), before the marker that stops it (infinity).
IDENTIFY_PRIORITY = 2_000_000.0
IDENTIFY_WAIT_S = 120.0  # a language handed over this long ago and not told: given up on


def news_of(
    news: Sequence[dict[str, Any]],
    marks: Sequence[dict[str, Any]],
    lo_hz: float,
    hi_hz: float,
    receiver: str | None = None,
    quiet: frozenset[int] = frozenset(),
) -> list[dict[str, Any]]:
    """The news (``Marks.news``) of stretches and looks that reach ``lo_hz`` to ``hi_hz`` (of
    one receiver's looks only, with ``receiver``), each list holding only the ids of ``marks``:
    what this answer may say of them. A ``quiet`` mark (its kind quiet until confirmed) is
    only ever still there."""
    ids = {m["id"] for m in marks}
    out = []
    for n in news:
        if n["hi_hz"] < lo_hz or n["lo_hz"] > hi_hz:
            continue
        if receiver is not None and n["by"] == "look" and n["receiver"] != receiver:
            continue
        lists = {
            k: [i for i in n[k] if i in ids and (k == "still" or i not in quiet)]
            for k in ("new", "back", "still", "not_seen")
        }
        lists["still"] += [i for k in ("new", "back") for i in n[k] if i in ids and i in quiet]
        out.append({**n, **lists})
    return out


def _lit(mark: dict[str, Any], facts: dict[str, Any]) -> bool:
    """Whether a mark of this class shows as more than seen now: not quiet until its kind is
    confirmed (``QUIET_UNTIL_CONFIRMED``), or confirmed."""
    cls = mark["privacy"]
    return cls not in QUIET_UNTIL_CONFIRMED or bool(facts["confirmed"].get(cls, False))


def too_weak_words(listens: int) -> str:
    """Rung 3 of a find too weak here (``Prober.too_weak``): what was done, the outcome as a
    fact, and what may help."""
    return (
        f"Listened {listens} times: too weak here to tell what it is. A better antenna or "
        "place may help, and Hear it lets you judge by ear; it's listened to again if it "
        "comes in stronger."
    )


UNHEARD = ("data_bursts", "flat_block")  # shapes a probe has nothing to listen to in


def _may_now() -> dict[str, str | None]:
    """What a probe may take from each kind of radio, read now (``ladder.may_probe``: the
    listen confirmations in effect), so taking one back stops the next probe at once; a kind
    whose ladder can't be read gives nothing."""
    may: dict[str, str | None] = {}
    for cls in bandplan.POLICIES:
        try:
            may[cls] = ladder.may_probe(cls)
        except Exception:  # noqa: BLE001 - a kind whose ladder can't be read is left unknown
            may[cls] = None
    return may


def restored(store: Store | None, region: str, now: float | None = None) -> Marks:
    """The marks kept in ``store``, without those their class no longer keeps."""
    marks = Marks.restore(store.marks() if store is not None else [], region=region)
    marks.drop_unkept(time.time() if now is None else now, text_days(store))
    return marks


class MarkKeeper:
    def __init__(self, app: App, region: str) -> None:
        self.app = app
        self._clock = clock_of(app)
        self.store: Store | None = getattr(app, "store", None)
        self.marks = restored(self.store, region, self._clock())
        self._looks: dict[str, Look] = {}
        # The latest sweep of each stretch swept (lo_hz, hi_hz), with the wide signals out of
        # place it found there (centre, width): counted in ``wide_ignored``.
        self._sweeps: list[tuple[float, float, tuple[tuple[float, float], ...]]] = []
        self._lock = threading.Lock()
        self._names: tuple[float, dict[int, dict[str, Any]]] = (0.0, {})
        self._lines: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._closed = threading.Event()
        self.probes = Prober(self._gate_path)
        self.probes.on_heard = self._heard
        self.probes.identify = self._identify
        # One language at a time on the speech model's queue: when the waiting one was handed
        # over (monotonic), or None; one that never ran (the pipeline stopped) frees it after
        # ``IDENTIFY_WAIT_S``.
        self._identifying: float | None = None
        # What a probe is chosen from on a dongle's thread, refreshed off it (``_refresh``):
        # the receivers free, the kept stations' places, and whether speech and music can be
        # told apart here. The kinds that may be heard are read as it chooses (``_may_now``):
        # a listen confirmation taken back stops the next probe at once.
        self._free: frozenset[str] = frozenset()  # free, or writing stations (``PROBE_ON``)
        self._kept_at: tuple[int, ...] = ()
        self._can_hear = False
        self._refresher: threading.Thread | None = None
        self._saver: threading.Thread | None = None
        if self.store is not None:
            self._saver = threading.Thread(
                target=self._save_now_and_then, daemon=True, name="marks-saver"
            )
            self._saver.start()

    # -- the sessions, on their dongles' threads -------------------------------------------

    def attach(self, session: ReceiverSession) -> None:
        session.on_seen = self._seen
        session.on_look = self._look
        session.on_land = self._land
        session.on_shape = self._shape
        session.choose_probe = self._choose
        session.on_probe = self._probed
        session.on_probe_refused = self._probe_refused
        session.keep_probing = self._still_free
        with self._lock:  # read on its own thread: here, a dongle's lock may be held
            if self._refresher is None:
                self._refresher = threading.Thread(
                    target=self._refresh_now_and_then, daemon=True, name="marks-probes"
                )
                self._refresher.start()

    # -- listening for a moment (radio/probe.py) ---------------------------------------------

    def _still_free(self, receiver: str, target: Target) -> bool:
        """Whether a running probe goes on: its receiver free, or writing stations
        (``PROBE_ON``), and its kind still one a probe may hear (``_may_now``): a listen
        confirmation taken back stops it at its next block, and what it heard isn't kept."""
        return receiver in self._free and _may_now().get(target.privacy) is not None

    def _choose(
        self, receiver: str, t: float, lo_hz: float, hi_hz: float, starting: int | None
    ) -> Target | None:
        """What receiver ``receiver`` listens to for a moment now, if anything: on its dongle's
        thread, from what ``_refresh`` keeps and the marks alone. ``lo_hz``..``hi_hz`` is its
        dongle's whole window: a place is listened to only as far inside its edges as its mode
        is heard (``dsp.in_band``: broadcast FM farther than a narrow channel)."""
        if receiver not in self._free:
            return None
        may = _may_now()  # once a choice: what may be heard as it chooses
        centre, rate = (lo_hz + hi_hz) / 2, int(hi_hz - lo_hz)
        for asked in self.probes.asked_in(lo_hz, hi_hz, self._clock()):  # the person's, first
            # As it may be heard now: a kind's listening confirmation taken back meanwhile.
            again = self._target(asked.freq_hz, asked.fm, self._mark_at(asked), may)
            if again is not None and in_band(asked.freq_hz, centre, rate, asked.mode):
                self.probes.started(receiver, again)  # of the kind it is now
                return again
        picks = []
        for m in self.marks.between(lo_hz, hi_hz):
            wide = m.kind == WIDE
            near = NEAR_WIDE_HZ if wide else NEAR_NARROW_HZ
            # Every wide mark in the window, as its ladder says "next": also one the detector
            # missed in the last look (a weak station seen now and then, never a ghost) or
            # one gone for now (it is heard as nothing). The least tried first; of those, the
            # ones held now, then those missed, then those gone.
            if not wide and not (
                (starting is not None and abs(m.freq_hz - starting) <= near) or m.steady
            ):
                continue  # a narrow channel: as a transmission starts, or one on the air all along
            target = self._target(m.freq_hz, wide, m, may)
            if target is None or any(abs(k - m.freq_hz) <= near for k in self._kept_at):
                continue
            if not in_band(target.freq_hz, centre, rate, target.mode):
                continue  # too near the window's edge for its demodulator to hear it
            if self.probes.too_weak(m.freq_hz, near, m.strength_db):
                continue  # until it comes in stronger, or a receiver lands on it
            if not self.probes.due(m.freq_hz, near, t):
                continue
            got = self.probes.learnt(m.freq_hz, near)
            now = starting is not None and abs(m.freq_hz - starting) <= near
            picks.append(
                (
                    not now,
                    got.tries if got else 0,
                    receiver not in m.held_by,
                    m.ghost,
                    -m.first_snr_db,
                    m.freq_hz,
                    target,
                )
            )
        if not picks:
            return None
        target = min(picks, key=lambda p: p[:6])[6]
        self.probes.started(receiver, target)
        return target

    def now(self) -> float:
        """The time on the app's clock, as the moments asked for are timed (radio/moment.py)."""
        return self._clock()

    def kept_at(self, freq_hz: float, near: float) -> bool:
        """Whether one of the person's stations is within ``near`` of ``freq_hz``."""
        return any(abs(k - freq_hz) <= near for k in self._kept_at)

    def moment_at(self, freq_hz: int) -> tuple[Mark | None, Target | None, list[str]]:
        """What asking for a moment at ``freq_hz`` meets (radio/moment.py): the mark there, if
        any (the nearest, wide where a wide one holds it); what a probe would listen to there,
        read now (``_target``: None where it may not or can't); and the running receivers whose
        windows take it in, for that target's mode."""
        wide = self.marks.between(freq_hz - NEAR_WIDE_HZ, freq_hz + NEAR_WIDE_HZ, dismissed=True)
        near = [x for x in wide if x.kind == WIDE or abs(x.freq_hz - freq_hz) <= NEAR_NARROW_HZ]
        m = min(near, key=lambda x: abs(x.freq_hz - freq_hz), default=None)
        band = bandplan.lookup(freq_hz, self.marks.region)
        is_wide = m.kind == WIDE if m is not None else band is not None and band.mode == "wfm"
        target = self._target(freq_hz, is_wide, m, can_hear=self.probes.can_hear())
        mode = target.mode if target is not None else "wfm" if is_wide else "am"
        covering = [
            rid
            for rid, (lo, hi, _) in self._windows().items()
            if in_band(freq_hz, (lo + hi) / 2, round(hi - lo) + 2 * NARROW_MARGIN_HZ, mode)
        ]
        return m, target, covering

    def _target(
        self,
        freq: int,
        wide: bool,
        m: Mark | None,
        may: dict[str, str | None] | None = None,
        can_hear: bool | None = None,
    ) -> Target | None:
        """What a probe would listen to at a find, or None where it may not or can't: digital
        radio, a kind that asks first and isn't confirmed (``ladder.may_probe``), a shape with
        no sound in it, a band whose voice is single sideband (heard as AM it is noise, taken
        for speech: ``bandplan.SSB_NOTE``), a wide signal outside broadcast FM, or a narrow one
        where speech and music can't be told apart here. ``may`` and ``can_hear``: as an
        answer read them (the dongles' threads take ``_refresh``'s); ``may``, unless given, is
        read now (``_may_now``)."""
        may = _may_now() if may is None else may
        can_hear = self._can_hear if can_hear is None else can_hear
        cls = (
            m.privacy
            if m is not None
            else bandplan.privacy_of(freq, self.marks.region, WIDE_HZ if wide else None)
        )
        if may.get(cls) is None or (m is not None and m.looks_like in UNHEARD):
            return None
        band = bandplan.lookup(freq, self.marks.region, WIDE_HZ if wide else None)
        if band is not None and band.voice == "ssb":
            return None
        if wide:
            fm = band is not None and band.mode == "wfm" and cls == "broadcast"
            return Target(freq, "wfm", privacy=cls) if fm else None
        if not can_hear:
            return None
        mode = (
            band.mode
            if band is not None and band.mode in ("nfm", "am")
            else ("am" if m is not None and m.kind == "am" else "nfm")
        )
        return Target(freq, mode, band.channel_hz if band is not None else None, cls)

    def _probed(self, receiver: str, target: Target, probe: Any, t: float) -> None:
        near = NEAR_WIDE_HZ if target.fm else NEAR_NARROW_HZ
        self.probes.done(receiver, target, probe, t, near)

    def _probe_refused(self, receiver: str, target: Target, t: float) -> None:
        near = NEAR_WIDE_HZ if target.fm else NEAR_NARROW_HZ
        self.probes.refused(receiver, target, t, near)

    def _heard(
        self, target: Target, speech: bool, music: bool, language: str | None = None
    ) -> None:
        """What probes heard at a place (``Prober.on_heard``), kept with the mark there too
        (``Mark.sound``), so it outlives this run as the mark does: speech before music, with
        the language it sounds like."""
        m = self._mark_at(target)
        if m is not None:
            sound = ladder.Sound("speech", language) if speech else ladder.Sound("music")
            self.marks.describe(m.id, sound=sound)

    def _mark_at(self, target: Target) -> Mark | None:
        near = NEAR_WIDE_HZ if target.fm else NEAR_NARROW_HZ
        f = target.freq_hz
        at = self.marks.between(f - near, f + near, dismissed=True)
        return min(at, key=lambda m: abs(m.freq_hz - f)) if at else None

    def _identify(
        self,
        target: Target,
        audio: Any,
        done: Callable[[dict[str, float]], None],
    ) -> bool:
        """Tell the language of a probe's speech (``Prober.identify``): with a Whisper the
        speech model's thread has loaded already (never loading or downloading one, so it
        costs no memory more), at the lowest priority there, one at a time, and only on a
        kind of radio a probe may hear now (as ``_target``: never digital, utility and
        private only once listening to them is confirmed)."""
        from wavescribe.asr.recheck import is_whisper

        m = self._mark_at(target)
        cls = (
            m.privacy
            if m is not None
            else bandplan.privacy_of(
                target.freq_hz, self.marks.region, WIDE_HZ if target.fm else None
            )
        )
        if cls == "digital" or ladder.may_probe(cls) is None:
            return False
        pipeline = getattr(self.app, "pipeline", None)
        registry = getattr(self.app, "registry", None)
        since = self._identifying
        waiting = since is not None and self._clock.monotonic() - since < IDENTIFY_WAIT_S
        if pipeline is None or registry is None or waiting:
            return False
        loaded = pipeline.loaded_asr()
        entry = next((e for e in registry.entries() if e.id in loaded and is_whisper(e)), None)
        path = registry.local_path(entry) if entry is not None else None
        if entry is None or path is None:
            return False

        def run(get: Any) -> None:
            try:
                if entry.id not in pipeline.loaded_asr():  # let go meanwhile: not loaded again
                    return
                t = get(entry, path)
                probs = t.identify_language(audio) if hasattr(t, "identify_language") else None
                if probs:
                    done(probs)
            finally:
                self._identifying = None

        self._identifying = self._clock.monotonic()
        if not pipeline.request_asr(run, IDENTIFY_PRIORITY):
            self._identifying = None
            return False
        return True

    def _gate_path(self) -> Any:
        pipeline = getattr(self.app, "pipeline", None)
        return pipeline.gate_path() if pipeline is not None else None

    def _refresh(self) -> None:
        """What a probe is chosen from, read off the dongles' threads: the receivers free now
        (``RadioService.free_for_look``: none while listening is paused) and those a walk or a
        look there carries (``RadioService.looked_with``: they write nothing), the kept
        stations' places, and whether the gate's model is here. Which kinds of radio a probe
        may hear is read as it chooses (``_may_now``), never kept here."""
        from wavescribe.radio.keeper import kept_of

        radio = getattr(self.app, "_radio", None)
        try:
            free = frozenset(d.id for d in radio.free_for_look(prefer=False)) if radio else None
            busy = radio.busy() if radio is not None and hasattr(radio, "busy") else {}
            writing = frozenset(r for r, (code, _) in busy.items() if code in PROBE_ON)
            free = free | writing if free is not None else None
        except Exception:
            log.debug("free receivers not read", exc_info=True)
            free = None
        looked_with = getattr(radio, "looked_with", None)
        if free is not None and looked_with is not None:
            try:
                free |= looked_with()
            except Exception:  # those free stay free
                log.debug("receivers looked with not read", exc_info=True)
        config = getattr(self.app, "config", None)
        kept = []
        for s in config.stations if config is not None else ():
            k = kept_of(s, True)
            if k is not None and not k.whole:
                kept.extend(k.freqs)
        self._kept_at = tuple(int(f) for f in kept)
        self._can_hear = self.probes.can_hear()
        self._free = free if free is not None else frozenset()

    def _refresh_now_and_then(self) -> None:
        while not self._closed.is_set():
            try:
                self._refresh()
            except Exception:  # never the end of it: no receiver is free meanwhile
                self._free = frozenset()
                log.exception("what a probe may listen to was not read")
            pause(self._clock, FREE_S, self._closed)

    def _shape(
        self, receiver: str, freq_hz: float, width_hz: float, wide: bool, shape: ladder.Shape
    ) -> None:
        self.marks.shaped(freq_hz, width_hz, wide, shape)

    def _seen(self, receiver: str, seen: Seen) -> None:
        self.marks.take(receiver, seen)
        history = getattr(self.app, "history", None)
        if history is not None and seen.kind in HISTORY_KINDS:
            done = seen.kind != "noted"  # a transmission that started and ended
            history.seen(
                seen.t_start,
                seen.freq_hz,
                seen.width_hz,
                t_end=seen.t_end,
                receiver=receiver,
                transmission=done,
            )

    def _look(self, look: Look) -> None:
        with self._lock:
            self._looks[look.receiver] = look
        self.marks.look(look)
        history = getattr(self.app, "history", None)
        if history is not None and not look.deaf:
            for f, w in look.wide:
                history.seen(look.t, f, w, WIDE, receiver=look.receiver)

    def _land(self, receiver: str, t: float, lo_hz: float, hi_hz: float) -> None:
        with self._lock:
            self._looks.pop(receiver, None)
        self.marks.landed(receiver, t, lo_hz, hi_hz)
        self.probes.forget_weak(lo_hz, hi_hz)  # another receiver or place: heard afresh

    # -- a sweep's finds ---------------------------------------------------------------------

    def swept(
        self,
        sw: Sweep,
        signals: Sequence[Signal],
        lo_hz: float,
        hi_hz: float,
        *,
        keep: Callable[[Signal], bool] | None = None,
        t: float | None = None,
    ) -> None:
        """What a sweep found between ``lo_hz`` and ``hi_hz``, as marks (``Marks.swept``): the
        wide signals it saw whole (``scan.wide_signals``), and the signals ``find_signals``
        picked out beside them (one within a wide signal's reach is part of it). Only those ``keep``
        takes; a spur is the receiver's own, never a mark. The wide signals out of place there
        are counted in the view's ``wide_ignored`` until the next sweep of that stretch."""
        from wavescribe.radio.scan import wide_signals

        region = self.marks.region
        take = keep or (lambda _s: True)
        wide = wide_signals(sw, region)
        humps = [w.signal for w in wide if lo_hz <= w.signal.freq_hz <= hi_hz and take(w.signal)]
        finds = [(h.freq_hz, float(h.width_hz), h.snr_db, True) for h in humps]
        for s in signals:
            if s.spur or not lo_hz <= s.freq_hz <= hi_hz or not take(s):
                continue
            if any(w.lo_hz <= s.freq_hz <= w.hi_hz for w in wide):
                continue  # part of a wide signal (even one outside the stretch, or not kept)
            finds.append((s.freq_hz, float(s.width_hz), s.snr_db, s.width_hz >= WIDE_HZ))
        ignored = tuple((f, w) for f, w, _, wide in finds if wide and out_of_place(f, w, region))
        at = self._clock() if t is None else t
        self.marks.swept([Found(*x) for x in finds], at, lo_hz, hi_hz)
        history = getattr(self.app, "history", None)
        if history is not None:
            for f, w, _, is_wide in finds:
                history.seen(at, f, w, WIDE if is_wide else None)
        with self._lock:
            kept = [x for x in self._sweeps if x[1] <= lo_hz or x[0] >= hi_hz]
            self._sweeps = [*kept, (lo_hz, hi_hz, ignored)][-SWEEPS_MAX:]
            self._names = (0.0, {})  # what the sweep named is in the catalogue now

    # -- the page --------------------------------------------------------------------------

    def view(
        self,
        lo_hz: float,
        hi_hz: float,
        receiver: str | None = None,
        *,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """``GET /api/v1/radio/marks``: the marks between ``lo_hz`` and ``hi_hz`` (those
        receiver ``receiver``'s window covers now, if given), lowest first; the steady carriers
        the windows there hold, counted, and the wide signals out of place in each receiver's
        latest look there (``marks.out_of_place``), counted, with those the latest sweep found
        where no running receiver looks; each running receiver's latest look there; and what
        the latest sweep stretches and looks there brought (``news``: ``Marks.news``, each id
        one of ``marks``).

        ``kinds``: the kinds of radio the caller may be given (None: every kind). Then only
        marks of those kinds, and only those counted; a receiver's window, a place, only as
        ``bandplan.may_tell_where`` allows (``_away``): its look without its edges, no news of
        it, no mark said to be held by it, nothing asked of that receiver alone; a stretch
        swept only as ``bandplan.may_tell_range`` allows."""
        region = self.marks.region
        windows = self._windows()
        away = self._away(windows, kinds, region)
        if receiver is not None:
            windows = {k: v for k, v in windows.items() if k == receiver and k not in away}
        names = self._named(kinds)
        facts = self._facts(kinds)
        marks = []
        for m in self.marks.between(lo_hz, hi_hz):
            if not bandplan.kind_given(kinds, m.privacy):
                continue
            half = m.width_hz / 2
            held = sorted(
                k
                for k, (lo, hi, _) in windows.items()
                if k not in away and lo <= m.freq_hz - half and m.freq_hz + half <= hi
            )
            if receiver is not None and not held:
                continue
            marks.append(self._mark(m, held, names, facts))

        def given(f: float, w: float | None = None) -> bool:
            return bandplan.kind_given(kinds, bandplan.privacy_of(f, region, w))

        def lines(status: Mapping[str, object]) -> int:  # the steady lines of kinds given
            hz = status.get("lines_hz")
            return sum(given(f) for f in hz) if isinstance(hz, list) else 0

        looks, steady, wide = [], 0, 0
        for k, (lo, hi, session) in sorted(windows.items()):
            if hi < lo_hz or lo > hi_hz:
                continue
            status = session.status()
            steady += int(status.get("lines_known") or 0) if kinds is None else lines(status)
            with self._lock:
                last = self._looks.get(k)
            if last is not None and not last.deaf:
                wide += sum(
                    lo_hz <= f <= hi_hz and out_of_place(f, w, region) and given(f, w)
                    for f, w in last.wide
                )
            place = session.place
            look = {
                "receiver": k,
                "lo_hz": last.lo_hz if last else lo,
                "hi_hz": last.hi_hz if last else hi,
                "t": last.t if last else (place.since if place else self._clock()),
                "settled": not session.settling,
                "deaf": status.get("deaf") is not None,
            }
            # The edges it gives are its last look's, which may be elsewhere: judged too.
            mid = (look["lo_hz"] + look["hi_hz"]) / 2
            if k in away or not bandplan.may_tell_where(kinds, mid, region):
                del look["lo_hz"], look["hi_hz"]
            looks.append(look)
        if receiver is None:
            with self._lock:
                sweeps = list(self._sweeps)
            wide += sum(
                lo_hz <= f <= hi_hz
                and not any(lo <= f <= hi for lo, hi, _ in windows.values())
                and given(f, w)
                for _, _, ignored in sweeps
                for f, w in ignored
            )
        quiet = frozenset(m["id"] for m in marks if not _lit(m, facts))

        def told(n: dict[str, Any]) -> bool:
            if n["by"] != "look":  # a stretch swept
                return bandplan.may_tell_range(kinds, n["lo_hz"], n["hi_hz"], region)
            mid = (n["lo_hz"] + n["hi_hz"]) / 2  # the receiver's centre then
            return n["receiver"] not in away and bandplan.may_tell_where(kinds, mid, region)

        news = [
            n for n in news_of(self.marks.news(), marks, lo_hz, hi_hz, receiver, quiet) if told(n)
        ]
        return {
            "marks": marks,
            "steady_ignored": steady,
            "wide_ignored": wide,
            "looks": looks,
            "let_go": self.marks.let_go,
            "ghost_looks": GHOST_LOOKS,
            "news": news,
        }

    def dismiss(self, mark_id: int, *, kinds: Collection[str] | None = None) -> bool:
        """Forget mark ``mark_id`` until it is on the air again; whether there was one. For a
        caller given only the kinds of radio ``kinds`` (None: every kind), a mark of another
        kind is none, and stays."""
        return self._given(mark_id, kinds) and self.marks.dismiss(mark_id)

    def ignore(
        self, mark_id: int, on: bool = True, *, kinds: Collection[str] | None = None
    ) -> bool:
        """Ignore mark ``mark_id``, or take that back; whether there was one, as ``dismiss``
        says it for ``kinds``."""
        return self._given(mark_id, kinds) and self.marks.ignore(mark_id, on)

    def _given(self, mark_id: int, kinds: Collection[str] | None) -> bool:
        """Whether mark ``mark_id`` is one a caller given ``kinds`` may have (or there is
        none: then the mark's own call says so)."""
        m = self.marks.marks.get(mark_id)
        return m is None or bandplan.kind_given(kinds, m.privacy)

    def shorts(
        self, rows: Sequence[dict[str, Any]], *, kinds: Collection[str] | None = None
    ) -> list[str | None]:
        """``ladder.short`` for each find of a look or a plan (each with ``freq_hz``, ``mode``
        and ``privacy``), from the heard catalogue's entry at its place (the name it sends or
        you gave it, its programme type) and the mark there; None for a kind of radio not
        confirmed for listening: counted, never named (``plan.may_listen``). ``kinds`` as
        ``ladders`` takes it."""
        from wavescribe.radio import plan

        names = self._named(kinds)
        places = sorted(names)
        entries = []
        for r in rows:
            f = int(r["freq_hz"])
            near = NEAR_WIDE_HZ if r.get("mode") == "wfm" else NEAR_NARROW_HZ
            there = places[bisect_left(places, f - near) : bisect_right(places, f + near)]
            at = min(there, key=lambda x: abs(x - f), default=None)
            e = names[at] if at is not None else {}
            entries.append({**r, **{k: e[k] for k in ("rds", "name", "user_name") if k in e}})
        return [
            lad["short"] if plan.may_listen(str(r.get("privacy") or "private")) else None
            for r, lad in zip(rows, self.ladders(entries, kinds=kinds), strict=True)
        ]

    def ladders(
        self, entries: Sequence[dict[str, Any]], *, kinds: Collection[str] | None = None
    ) -> list[dict[str, Any]]:
        """The ladder of each find of the heard list (the radio view's ``heard``), with the
        mark at its place where there is one. ``kinds``: the kinds of radio the caller may be
        given (None: every kind); a station of another kind is none to these ladders
        (``_facts``)."""
        windows = self._windows()
        facts = self._facts(kinds)
        marks = self.marks.between(0.0, float("inf"), dismissed=True)  # lowest first
        places = [m.freq_hz for m in marks]
        out = []
        for e in entries:
            f = int(e["freq_hz"])
            wide = e.get("mode") == "wfm"
            near = NEAR_WIDE_HZ if wide else NEAR_NARROW_HZ
            there = marks[bisect_left(places, f - near) : bisect_right(places, f + near)]
            m = min(
                (x for x in there if (x.kind == WIDE) == wide),
                key=lambda x: abs(x.freq_hz - f),
                default=None,
            )
            covering = [k for k, (lo, hi, _) in windows.items() if lo <= f <= hi]
            out.append(self._ladder(f, wide, m, e, covering, facts))
        return out

    def close(self) -> None:
        """The marks written as they are now, last: a save the saver thread is making ends
        first, so none lands after this one, over newer marks or on a store closed since."""
        self._closed.set()
        self.probes.close()
        if self._saver is not None:
            self._saver.join()
        self.save()

    def set_region(self, region: str) -> set[Went]:
        """The band plan chosen anew: every find placed in it, a stricter kind its place has
        there taking over at once (``Marks.reregion``), with what probes hold of each place
        (``Prober.rekind``), and written so: a find that is private radio now leaves the store
        unless private radio's finds are kept. Those finds, as ``Marks.reregion`` gives them."""
        went = self.marks.reregion(region)
        self.probes.rekind(lambda hz, fm: bandplan.privacy_of(hz, region, WIDE_HZ if fm else None))
        self.save()
        return went

    def save(self) -> None:
        if self.store is None:
            return
        try:
            self.store.save_marks(self.marks.rows(self._clock(), text_days(self.store)))
        except Exception:  # a full disk, a closed store: the marks are still here this run
            log.exception("marks not saved")

    # -- inside ----------------------------------------------------------------------------

    def _away(
        self,
        windows: dict[str, tuple[float, float, ReceiverSession]],
        kinds: Collection[str] | None,
        region: str,
    ) -> set[str]:
        """The receivers of ``windows`` whose place a caller given ``kinds`` may not be told
        (``bandplan.may_tell_where``): by the kind at the centre, and, for the one Hear it plays
        on, the kind it plays, which its window holds. None of them when every kind is given."""
        if kinds is None:
            return set()
        ear = getattr(self.app, "_ear", None)  # none plays before the app has an ear
        on = ear.on() if ear is not None else EarOn(None, None, False)
        return {
            k
            for k, (lo, hi, _) in windows.items()
            if not bandplan.may_tell_where(
                kinds, (lo + hi) / 2, region, on.kind if k == on.receiver else None
            )
        }

    def _windows(self) -> dict[str, tuple[float, float, ReceiverSession]]:
        """Each running receiver's window now (where its channels are heard), with its
        session."""
        from wavescribe.sources import sdr

        out = {}
        for d in self.app.config.devices:
            dev = sdr.find_device(d.serial)
            session = dev.session if dev is not None else None
            if session is None or not dev.in_use or dev.trouble is not None:
                continue
            half = dev.config.sample_rate / 2 - NARROW_MARGIN_HZ
            out[d.id] = (dev.config.center_hz - half, dev.config.center_hz + half, session)
        return out

    def _mark(
        self, m: Mark, held: list[str], names: dict[int, dict[str, Any]], facts: dict[str, Any]
    ) -> dict:
        entry = self._entry(m, names)
        lad = self._ladder(m.freq_hz, m.kind == WIDE, m, entry, held, facts)
        lit = _lit({"privacy": m.privacy}, facts)
        band = bandplan.lookup(m.freq_hz, self.marks.region, m.width_hz)
        fm = band is not None and band.mode == "wfm"
        return {
            "id": m.id,
            "freq_hz": m.freq_hz,
            "kind": m.kind,
            "width_hz": m.width_hz,
            "privacy": m.privacy,
            "band": m.band,
            "state": m.state if lit else "seen",
            "rung": lad["rung"],
            "steady": m.steady,
            "first_seen": m.first_seen,
            "last_seen": m.last_seen,
            "last_active": m.last_active,
            "seen_looks": m.seen_looks,
            "missed_looks": m.missed_looks,
            "name": m.name or self._name(m, names),
            "held_by": held,
            "new": m.new and lit and not m.ignored,
            "appeared": m.appeared and lit and not m.ignored,
            "ignored": m.ignored,
            "misses": m.miss_run,
            "ladder": lad,
            "hear_note": hear_note(m.privacy, wide=m.kind == WIDE, fm=fm),
        }

    def _entry(self, m: Mark, names: dict[int, dict[str, Any]]) -> dict[str, Any] | None:
        """The heard catalogue's entry at a mark's place (``_name``'s reach), if any."""
        near = WIDE_STICKY * m.width_hz if m.kind == WIDE else STICKY_HZ
        found = [e for f, e in names.items() if abs(f - m.freq_hz) <= near]
        return min(found, key=lambda e: abs(e["freq_hz"] - m.freq_hz)) if found else None

    def _facts(self, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """What every ladder of one answer reads: the kept radio stations (with their places)
        and which run, and each running one's gate. Only the stations of the kinds of radio
        the caller may be given (``kinds``; None: every kind): of another, a ladder neither
        quotes what it said nor says it is there. And of those, a line only where it was heard
        under a kind given (``_line``)."""
        from wavescribe.radio.keeper import kept_of

        app = self.app
        kept = []
        config = getattr(app, "config", None)
        for s in config.stations if config is not None else ():
            if not bandplan.kind_given(kinds, s.privacy):
                continue
            k = kept_of(s, True)
            if k is not None and not k.whole:
                kept.append((s, k.freqs))
        try:
            running = app.running()
            sounds = app.pipeline.sounds()
        except Exception:  # noqa: BLE001 - an app without a pipeline (tests, a stopped serve)
            running, sounds = set(), {}
        may = _may_now()
        radio = getattr(app, "_radio", None)
        try:  # why each receiver isn't free, as of now (the probes' own list is 5 s old)
            busy = radio.busy() if radio is not None else None
        except Exception:
            log.debug("busy receivers not read", exc_info=True)
            busy = None
        return {
            "kept": kept,
            "running": running,
            "sounds": sounds,
            "confirmed": {},
            "may": may,
            "can_hear": self.probes.can_hear(),
            "busy": busy,
            "kinds": kinds,
        }

    def _ladder(
        self,
        freq: int,
        wide: bool,
        m: Mark | None,
        entry: dict[str, Any] | None,
        covering: Sequence[str],
        facts: dict[str, Any],
    ) -> dict[str, Any]:
        """One find's ladder (``ladder.view``) from its mark, its heard entry, what runs and
        what probes learnt; ``covering``: the running receivers whose windows hold it."""
        from wavescribe.radio import plan

        region = self.marks.region
        width = (m.width_hz if m is not None else WIDE_HZ) if wide else None
        place = (
            m.place if m is not None and m.place is not None else ladder.place(freq, region, width)
        )
        band = bandplan.lookup(freq, region, width)
        cls = place.privacy
        confirmed = facts["confirmed"]
        if cls not in confirmed:
            confirmed[cls] = plan.may_listen(cls)
        near = NEAR_WIDE_HZ if wide else NEAR_NARROW_HZ
        station = next(
            (s for s, fs in facts["kept"] if any(abs(x - freq) <= near for x in fs)), None
        )
        listening = station is not None and station.id in facts["running"]
        heard = self._station_heard(station, cls, facts) if listening and station else None
        rds = (entry or {}).get("rds") or {}
        covered = bool(covering)
        target = self._target(freq, wide, m, facts.get("may"), facts.get("can_hear"))
        # What a free receiver staying on it would add: its name too, its sound, a voice, or
        # only its shape where a probe can't or may not listen.
        stay = "shape" if target is None else "name" if target.fm else "sound"
        busy = facts.get("busy")

        def free(r: str) -> bool:  # free, or writing stations: a probe takes no retune
            if busy is None:
                return r in self._free
            return r not in busy or busy[r][0] in PROBE_ON

        probe_wait, learnt, quiet_words = None, None, None
        if not listening:
            learnt = self.probes.learnt(freq, near)
            if heard is None and learnt is not None and (learnt.speech or learnt.music):
                heard = ladder.Heard(
                    speech=learnt.speech,
                    music=learnt.music,
                    sounds_like=ladder.sounds_like(learnt.languages),
                )
            elif heard is None and learnt is None and m is not None and m.sound is not None:
                kept = m.sound  # what a short listen heard before this run
                heard = ladder.Heard(
                    speech=kept.kind == "speech",
                    music=kept.kind == "music",
                    sounds_like=kept.language,
                )
            if cls == "broadcast" and learnt is not None and learnt.pty and not rds.get("pty"):
                rds = {"pty": learnt.pty, "pty_name": learnt.pty_name}
            weak = (
                m is not None
                and learnt is not None
                and self.probes.too_weak(freq, near, m.strength_db)
            )
            if covered and self.probes.listening_to(freq, near):
                probe_wait = ladder.PROBING
            elif weak and learnt is not None:  # said wherever it is, as a fact
                probe_wait = ladder.QUIET
                quiet_words = too_weak_words(learnt.listens)
            elif any(free(r) for r in covering) and target is not None:
                probe_wait = ladder.QUIET if learnt is not None and learnt.quiet else ladder.NEXT
        keep_words = None
        if covered and not listening and probe_wait is None:
            keep_words = self._keep_words(wide, target, covering, busy, facts.get("can_hear"), band)
        shape = m.shape if m is not None else None
        looks_like = m.looks_like if m is not None else None
        steady = (
            shape.steady if shape is not None else (m.steady if m is not None and wide else None)
        )
        swept = None
        if looks_like is None and (m is None or m.swept):
            swept = "wide" if wide else "narrow"
        station_name = None
        if cls == "broadcast" and wide:
            station_name = (
                (m.name if m is not None else None)
                or (entry or {}).get("name")
                or (learnt.name if learnt is not None else None)
            )
        lad = ladder.view(
            place=place,
            band_name=band.name if band is not None else None,
            looks_like=looks_like,
            steady=steady,
            bursts=shape.bursts if shape else 0,
            swept_kind=swept,
            covered=covered,
            listen_confirmed=confirmed[cls],
            heard=heard,
            listening=listening,
            probe=probe_wait,
            keep_words=keep_words,
            stay_teaches=stay,
            quiet_words=quiet_words,
            talk_or_music=plan.kind(rds.get("pty"), region),
            pty_name=rds.get("pty_name"),
            station_name=station_name,
            your_name=(entry or {}).get("user_name"),  # the person's own: always theirs to see
            ignored=m.ignored if m is not None else False,
        )
        lad["offer"] = ladder.offer(heard, kept=station is not None)  # what adding it offers
        return lad

    def _station_heard(self, station: Station, cls: str, facts: dict[str, Any]) -> ladder.Heard:
        """What one of the person's stations running on a find gave: its gate's speech and
        music, the language set on it (never a guess), and its latest line with a translation."""
        talk, music = facts["sounds"].get(station.id, (None, None))
        line = self._line(station, facts.get("kinds")) if cls != "digital" else None
        tr = next(iter((line or {}).get("translations", {}).items()), (None, None))
        return ladder.Heard(
            speech=talk is not None,
            music=music is not None,
            language=station.language if station.language not in (None, "", "auto") else None,
            line=(line or {}).get("text") or None,
            translated=tr[1] if isinstance(tr[1], str) else None,
            into=tr[0],
        )

    @staticmethod
    def _keep_words(
        wide: bool,
        target: Target | None,
        covering: Sequence[str],
        busy: dict[str, tuple[str, str]] | None,
        can_hear: bool | None,
        band: bandplan.Band | None = None,
    ) -> str | None:
        """Why a covered find isn't listened to for a moment, and the ways out, in the person's
        words (``ladder.NEEDS_KEEPING``); None: the ladder's own words. Where its ``band``'s
        voice is single sideband, adding it wouldn't make it heard either: the band's note."""
        if band is not None and band.voice == "ssb":
            return bandplan.SSB_NOTE
        if target is None:
            if not wide and not can_hear:
                return (
                    "Not listened to by itself: that needs the music filter (Settings → "
                    "Languages). Press Hear it to listen yourself."
                )
            if wide:
                return (
                    "Not listened to by itself: among wide signals only FM radio gets that. "
                    "Press Hear it to listen yourself."
                )
            return None
        held = [(r, busy[r]) for r in covering if busy is not None and r in busy]
        if not held:
            return None
        rid, (code, doing) = next(((r, w) for r, w in held if w[0] == "writing"), held[0])
        from wavescribe.radio.words import receiver_name

        name = receiver_name(rid)
        if code == "paused":
            return "Listening is paused: resume it, and a receiver here listens to it for a moment."
        return (
            f"Receiver {name} {doing}, so it can't listen to it by itself now. Press Hear it "
            "to listen yourself, or free a receiver."
        )

    def _line(
        self, station: Station, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """A kept station's latest line, read at most every ``LINES_S``; to a caller given the
        kinds of radio ``kinds`` (None: every kind), only where it may be given it by the kind
        it was heard under and the station's now (``Exports.heard``), as every other line read
        out: one heard while the station was kept at home stays unquoted after its kind
        changes, and one heard before it was kept at home too."""
        station_id = station.id
        at, line = self._lines.get(station_id, (0.0, None))
        if not at or self._clock.monotonic() - at >= LINES_S:
            try:
                got = self.store.latest(station_ids=[station_id], limit=1) if self.store else []
            except Exception:  # noqa: BLE001 - a store that can't be read now shows no line, and is read again later
                got = []
            line = got[-1] if got else None
            self._lines[station_id] = (self._clock.monotonic(), line)
        if line is None or kinds is None:
            return line
        leaving = bandplan.given_to([station], kinds)
        return line if leaving.heard(station_id, line.get("privacy")) else None

    def _name(self, m: Mark, names: dict[int, dict[str, Any]]) -> str | None:
        """The user's name for the place, else the one a station sends (RDS), from the heard
        catalogue: within a quarter of a wide mark's width, or 2 kHz of a narrow one."""
        near = WIDE_STICKY * m.width_hz if m.kind == WIDE else STICKY_HZ
        found = [e for f, e in names.items() if abs(f - m.freq_hz) <= near]
        if not found:
            return None
        e = min(found, key=lambda e: abs(e["freq_hz"] - m.freq_hz))
        return e.get("user_name") or (e.get("name") if m.kind == WIDE else None)

    def _named(self, kinds: Collection[str] | None) -> dict[int, dict[str, Any]]:
        """``_catalogue`` as a caller given only the kinds of radio ``kinds`` (None: every
        kind) may read it: a find of another kind, or a name given to a place of another kind
        (spectrum no plan lists counts as private), is none to it, so no mark or find beside
        it takes its name."""
        names = self._catalogue()
        if kinds is None:
            return names
        region = self.marks.region
        return {
            f: e
            for f, e in names.items()
            if bandplan.kind_given(kinds, e.get("privacy") or bandplan.privacy_of(f, region))
        }

    def _catalogue(self) -> dict[int, dict[str, Any]]:
        """The heard catalogue by frequency with the names the user gave (``Catalog.notes``),
        read at most every ``NAMES_S``; its broadcast FM stations are the marks' ``known``."""
        at, names = self._names
        if self._clock.monotonic() - at < NAMES_S and at:
            return names
        try:
            catalog = self.app.radio.catalog
            entries, notes = catalog.entries(), catalog.notes()
        except Exception:  # noqa: BLE001 - a catalogue that can't be read now gives no names, and is read again later
            entries, notes = [], {}
        names = {int(e["freq_hz"]): dict(e) for e in entries if "freq_hz" in e}
        for f, n in notes.items():  # a name given to a place nothing was heard on yet
            if n.get("name"):
                names.setdefault(int(f), {"freq_hz": int(f)})["user_name"] = n["name"]
        self.marks.known = tuple(
            f
            for f, e in names.items()
            if e.get("privacy") == "broadcast" and e.get("mode") == "wfm"
        )
        self._names = (self._clock.monotonic(), names)
        return names

    def _save_now_and_then(self) -> None:
        while not pause(self._clock, SAVE_S, self._closed):
            t0 = time.perf_counter()  # how long the work took: real time
            self.save()
            event(
                log,
                "marks_saved",
                marks=len(self.marks.marks),
                ms=round((time.perf_counter() - t0) * 1000),
            )
