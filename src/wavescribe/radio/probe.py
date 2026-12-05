# SPDX-License-Identifier: Apache-2.0
"""Listening for a moment: a free receiver staying on a find nobody kept demodulates it for a
few seconds, so that its ladder (radio/ladder.py) can say how it sounds (rung 3) and, on FM,
the name it sends (rung 4) without it being added as a station.

A probe runs inside the receiver's session (radio/receiver.py), on the IQ the receiver takes
already, with the demodulators a kept station uses (``dsp.wfm`` with the RDS decoder, or
``dsp.channel``), until it has ``PROBE_S`` of audio (narrow channels: only while their squelch
is open) or has been fed ``WALL_S`` of IQ. Its audio goes to the speech/music gate's model
alone (YAMNet, the file kept stations use, already on this Mac) and is then let go. One probe
at a time on a receiver, ``GAP_S`` after the last one at least; a place is listened to at most
``TRIES`` times before it waits ``AGAIN_S``. The person may ask for one (radio/moment.py): the
place asked (``Prober.ask``) comes first on a receiver whose window holds it, whenever it was
last listened to, and its ``Moment`` says how that listen goes.

A probe listens to broadcast and amateur radio, and to utility and private radio once the
person has confirmed they may listen to that kind (``ladder.may_probe``); never to digital
radio. Where it heard speech and a speech model that tells languages apart is already running
for the stations (a Whisper), it may say which language the find sounds like: a guess, said
as "sounds like", never as the station's language (radio/marking.py ``_identify``). The log
names that language only on broadcast radio; on any other kind it says a guess was made,
or that it was unsure.

What a probe never does:

- keep words or sound: no audio is written, no text is stored, no utterance is made, nothing
  goes to the feed or leaves this Mac. What it learnt (``Learnt``) is held in memory for this
  run, and whether it heard speech or music, with the language it sounded like, is kept with
  the mark there (``Mark.sound``), as the mark's kind of radio keeps marks;
- play anything;
- run on digital radio, or on a kind of radio that asks first before the person has
  confirmed they may listen to it (``ladder.may_probe``);
- load a model but the gate's (the file the stations use, already on this Mac); a language
  is told only by a speech model already running, never loaded for it;
- take a receiver: it runs only on one that is on already and free (writing no station, not
  tuned by hand, not under the ear, not held by a look around or a scan, listening not paused:
  ``RadioService.free_for_look``). It never opens, moves or holds one, and it stops as soon as
  the receiver moves or its work falls behind (``LOAD_MAX``).
"""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
import time
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from wavescribe.dsp.channel import make_demod
from wavescribe.dsp.rds import RdsDecoder
from wavescribe.dsp.wfm import AUDIO_RATE, WfmDemodulator
from wavescribe.log import event
from wavescribe.radio import bandplan, ladder
from wavescribe.radio.bandplan import logged_where

log = logging.getLogger(__name__)

PROBE_S = 8.0  # audio a probe gathers
WALL_S = 16.0  # IQ a probe is fed at most (a narrow channel heard only now and then)
GAP_S = 10.0  # a receiver listens again no sooner than this after a probe ends
TRIES = 3  # probes of a place that learnt nothing settled, before it waits AGAIN_S
AGAIN_S = 600.0  # a place is listened to again this often
LOAD_MAX = 0.5  # of a block's length spent feeding the receiver's work: no probe
PLACES = 512  # places remembered, the oldest let go first
WINDOW_S = 0.975  # one YAMNet window
SPEECH_SCORE = 0.5  # a window whose speech score is this high has speech
MUSIC_SCORE = 0.3  # one whose music score is this high has music (the gate's own level)
QUEUE = 4  # probes waiting for the gate; more are dropped
WEAK_DB = 10.0  # a find this weak that TRIES probes taught nothing is too weak here...
RISE_DB = 6.0  # ...until it comes in this much stronger
ASK_S = 120.0  # a moment asked for that hasn't been heard by then is missed
MOMENTS = 64  # moments asked for that are remembered, the oldest let go first

# The gate's scores of some audio: per window, speech and music (``YamnetGate.scores``).
Scorer = Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class Target:
    """What a probe listens to: ``mode`` wfm, nfm or am; ``channel_hz`` a narrow channel's
    width (None: the mode's own). ``privacy``, its kind of radio, decides whether the log says
    where (``logged_where``; the strictest unless given) and isn't compared: a target is where
    and how a probe listens."""

    freq_hz: int
    mode: str
    channel_hz: float | None = None
    privacy: str = field(default="private", compare=False)

    @property
    def fm(self) -> bool:
        return self.mode == "wfm"


class Probe:
    """One probe, fed on the dongle's thread: its demodulator, the audio it has gathered and,
    on broadcast FM, the RDS decoder."""

    def __init__(self, target: Target, rate: int, offset_hz: float) -> None:
        self.target = target
        self.rds: RdsDecoder | None = None
        self.demod = make_demod(rate, offset_hz, target.mode, channel_hz=target.channel_hz)
        if isinstance(self.demod, WfmDemodulator):
            self.rds = RdsDecoder()
            self.demod.on_mpx = self.rds
        self.audio = np.zeros(round(PROBE_S * AUDIO_RATE), np.float32)
        self.heard = 0  # samples of audio gathered
        self.fed = 0  # samples of IQ fed
        self._wall = round(WALL_S * rate)
        self.spent = 0.0  # seconds of CPU

    def feed(self, iq: np.ndarray) -> bool:
        """One block of the receiver's IQ; True once the probe has what it came for."""
        began = time.perf_counter()
        out = self.demod(iq)
        if self.target.fm or self.demod.open:  # a narrow channel: only while it is open
            take = min(len(out), len(self.audio) - self.heard)
            self.audio[self.heard : self.heard + take] = out[:take]
            self.heard += take
        self.fed += len(iq)
        self.spent += time.perf_counter() - began
        return self.heard >= len(self.audio) or self.fed >= self._wall


@dataclass
class Learnt:
    """What probes learnt of one place this run: seconds heard, whether speech or music was,
    and on broadcast FM the name it sends (read twice: ``RdsInfo.name``) and its programme
    type; where it heard speech and a language-telling model was at hand, its probabilities
    by language (``languages``, the surest answer of the run). Never words."""

    freq_hz: int
    fm: bool
    tries: int = 0
    at: float = 0.0  # when the last probe of it ended (the session's clock)
    heard_s: float = 0.0
    speech: bool = False
    music: bool = False
    name: str | None = None
    pty: int | None = None
    pty_name: str | None = None
    listens: int = 0  # probes that ended (``tries`` starts again each round)
    weak_db: float | None = None  # too weak here: how strong it came in when that was said
    languages: dict[str, float] | None = None
    privacy: str = "private"  # its target's kind of radio

    @property
    def quiet(self) -> bool:
        """Listened to long enough, and neither speech nor music: nothing heard."""
        return not (self.speech or self.music) and self.heard_s >= ladder.NOTHING_S

    def taught_nothing(self) -> bool:
        """``TRIES`` probes and nothing learnt: no speech, no music, no name."""
        return self.quiet and self.name is None and self.listens >= TRIES

    def settled(self) -> bool:
        sound = self.speech or self.music or self.quiet
        return sound and (not self.fm or self.name is not None or self.tries >= TRIES)

    def due(self, now: float) -> bool:
        if self.settled() or self.tries >= TRIES:
            return now - self.at >= AGAIN_S
        return True


@dataclass
class Moment:
    """A moment's listening the person asked for at one place (radio/moment.py): ``state``
    ``waiting`` (for the receiver's next chance), ``listening``, ``heard`` (the gate has judged
    it; ``Learnt`` says what), ``missed`` (not heard within ``ASK_S``) or ``taken_back`` (the
    listen confirmation of its kind taken back before it was heard); ``telling``: a
    language-telling model has its speech now. Times on the wall clock."""

    target: Target
    asked_at: float
    state: str = "waiting"
    telling: bool = False


# (target, audio, done) -> whether it will tell the audio's language: ``Prober.identify``.
Identify = Callable[["Target", np.ndarray, Callable[[dict[str, float]], None]], bool]


def _rekinded(target: Target, kind_of: Callable[[int, bool], str]) -> Target:
    kind = bandplan.stricter_kind(target.privacy, kind_of(target.freq_hz, target.fm))
    return replace(target, privacy=kind)


def _where(privacy: str, freq_hz: int) -> dict[str, Any]:
    """Where a probe listens, for the log: nothing on a kind whose frequency the log never
    says (private radio by default), since probes run there once listening is confirmed."""
    return logged_where(privacy, freq_mhz=freq_hz / 1e6)


def heard_in(speech: np.ndarray, music: np.ndarray) -> tuple[bool, bool]:
    """Whether the gate's window scores hold speech (``ladder.SPEECH_S`` of windows with
    speech) and music (``ladder.MUSIC_SHARE`` of them with music)."""
    n = len(speech)
    talk = float((speech >= SPEECH_SCORE).sum()) * WINDOW_S >= ladder.SPEECH_S
    tune = n > 0 and float((music >= MUSIC_SCORE).sum()) / n >= ladder.MUSIC_SHARE
    return talk, tune


class Prober:
    """What probes learnt, which places are listened to now, and the gate's model, which a
    worker thread runs on each probe's audio. ``gate_path``: the gate model's file, or None
    where it isn't on this Mac (then only FM's names are learnt); ``scorer``: makes the gate's
    scorer from it (``YamnetGate``), once."""

    def __init__(
        self, gate_path: Callable[[], Path | None], scorer: Callable[[Path], Scorer] | None = None
    ) -> None:
        self._gate_path = gate_path
        self._make = scorer or _yamnet
        self._scorer: Scorer | None = None
        self._lock = threading.Lock()
        self._learnt: dict[int, Learnt] = {}  # by frequency, the oldest first
        # Probes refused at a place (``refused``), by frequency: (how many this round, the last)
        self._refusals: dict[int, tuple[int, float]] = {}
        self.now: dict[str, Target] = {}  # receiver -> what it listens to now
        self._moments: dict[int, Moment] = {}  # asked for, by frequency, the oldest first
        self._q: queue.Queue[tuple[Learnt, Target, np.ndarray] | None] = queue.Queue(QUEUE)
        self._worker: threading.Thread | None = None
        self.probes = 0  # this run
        self.spent = 0.0  # seconds of CPU on the dongles' threads, this run
        self.dropped = 0  # probes whose audio the gate couldn't take in time
        # Told what a place has been heard to be after each probe the gate judged: its target,
        # whether speech, and music, were heard there this run, and the language it sounds like
        # or None (radio/marking.py keeps it with the mark). Called outside the lock, on the
        # gate's thread or, after a language, the speech model's.
        self.on_heard: Callable[[Target, bool, bool, str | None], None] | None = None
        # Asked to tell the language of a probe's audio where the gate heard speech: (target,
        # audio, done) -> whether it will; ``done(probabilities)`` is called later, on the
        # speech model's thread (radio/marking.py: only with a model already loaded there).
        self.identify: Identify | None = None

    def ask(self, target: Target, now: float) -> Moment:
        """The person asks for a moment's listening at ``target``: it comes first on the next
        receiver whose window holds it (``asked_in``), whenever the place was last heard."""
        with self._lock:
            self._moments.pop(target.freq_hz, None)
            moment = self._moments[target.freq_hz] = Moment(target, now)
            while len(self._moments) > MOMENTS:
                del self._moments[next(iter(self._moments))]
            return replace(moment)

    def rekind(self, kind_of: Callable[[int, bool], str]) -> None:
        """Each place's kind of radio as ``kind_of(freq_hz, fm)`` says it is now, where that is
        stricter (``bandplan.stricter_kind``: a new region): what was learnt there, a moment
        asked for there, and what a receiver listens to there now, which its end is logged
        by."""
        with self._lock:
            for got in self._learnt.values():
                got.privacy = bandplan.stricter_kind(got.privacy, kind_of(got.freq_hz, got.fm))
            for m in self._moments.values():
                m.target = _rekinded(m.target, kind_of)
            self.now = {r: _rekinded(t, kind_of) for r, t in self.now.items()}

    def asked_in(self, lo_hz: float, hi_hz: float, now: float) -> list[Target]:
        """The places asked for between ``lo_hz`` and ``hi_hz`` still waiting, the first asked
        first."""
        with self._lock:
            return [
                m.target
                for m in self._moments.values()
                if m.state == "waiting"
                and now - m.asked_at < ASK_S
                and lo_hz <= m.target.freq_hz <= hi_hz
            ]

    def moment(self, freq_hz: int, now: float) -> Moment | None:
        """How the moment asked for at ``freq_hz`` goes, as of ``now`` (a copy), or None."""
        with self._lock:
            m = self._moments.get(freq_hz)
            if m is None:
                return None
            late = now - m.asked_at >= ASK_S
            if late and m.state in ("waiting", "listening"):
                return replace(m, state="missed")
            return replace(m, telling=m.telling and not late)

    def taken_back(self, freq_hz: int) -> None:
        """The moment asked for at ``freq_hz``, not heard yet, ends: listening to its kind
        was taken back. Confirmed again, it isn't listened to unless asked again."""
        with self._lock:
            m = self._moments.get(freq_hz)
            if m is not None:
                self._moment_is(m.target, "taken_back", was=("waiting", "listening"))

    def _moment_is(self, target: Target, state: str, *, was: tuple[str, ...]) -> None:
        """Under the lock: the moment asked at ``target`` goes to ``state`` from one of
        ``was``."""
        m = self._moments.get(target.freq_hz)
        if m is not None and m.state in was:
            m.state = state

    def _moment_is_telling(self, target: Target, telling: bool) -> None:
        m = self._moments.get(target.freq_hz)
        if m is not None:
            m.telling = telling

    def can_hear(self) -> bool:
        """Whether a probe can tell speech and music here (the gate's model is on this Mac)."""
        try:
            path = self._gate_path()
        except Exception:  # noqa: BLE001 - no gate model to find: a probe can't hear
            return False
        return path is not None and Path(path).exists()

    def learnt(self, freq_hz: float, near: float) -> Learnt | None:
        """What was learnt at the place nearest ``freq_hz`` within ``near``."""
        with self._lock:
            places = sorted(self._learnt)
            lo, hi = bisect_left(places, freq_hz - near), bisect_right(places, freq_hz + near)
            at = min(places[lo:hi], key=lambda f: abs(f - freq_hz), default=None)
            return self._learnt[at] if at is not None else None

    def listening_to(self, freq_hz: float, near: float) -> bool:
        with self._lock:
            return any(abs(t.freq_hz - freq_hz) <= near for t in self.now.values())

    def due(self, freq_hz: float, near: float, now: float) -> bool:
        if self.listening_to(freq_hz, near) or self._refused_now(freq_hz, near, now):
            return False
        got = self.learnt(freq_hz, near)
        return got is None or got.due(now)

    def refused(self, receiver: str, target: Target, t: float, near: float) -> None:
        """A probe its demodulator wouldn't take (a place or a sample rate it can't hear):
        nothing learnt, but a try of that place. A place refused ``TRIES`` times waits
        ``AGAIN_S``, as one probes taught nothing does; it is never asked again at every
        look."""
        with self._lock:
            self.now.pop(receiver, None)
            f = target.freq_hz
            at = min(
                (x for x in self._refusals if abs(x - f) <= near),
                key=lambda x: abs(x - f),
                default=f,
            )
            tries, last = self._refusals.pop(at, (0, t))
            if tries >= TRIES and t - last >= AGAIN_S:
                tries = 0  # a new round
            self._refusals[at] = (tries + 1, t)
            while len(self._refusals) > PLACES:
                del self._refusals[next(iter(self._refusals))]
        event(
            log,
            "probe_ended",
            receiver=receiver,
            **_where(target.privacy, target.freq_hz),
            outcome="refused",
            mode=target.mode,
            tries=tries + 1,
        )

    def _refused_now(self, freq_hz: float, near: float, now: float) -> bool:
        """Whether the place at ``freq_hz`` was refused ``TRIES`` times less than ``AGAIN_S``
        ago."""
        with self._lock:
            near_by = [v for f, v in self._refusals.items() if abs(f - freq_hz) <= near]
        return any(n >= TRIES and now - at < AGAIN_S for n, at in near_by)

    def too_weak(self, freq_hz: float, near: float, strength_db: float) -> bool:
        """Whether the find at ``freq_hz``, coming in at ``strength_db``, is too weak here to
        tell what it is: ``TRIES`` probes taught it nothing, under ``WEAK_DB``. It stays so,
        and isn't listened to, until it comes in ``RISE_DB`` stronger than when that was said
        (then what was learnt is let go and it is heard afresh) or a receiver lands on it
        (``forget_weak``)."""
        got = self.learnt(freq_hz, near)
        if got is None or not got.taught_nothing():
            return False
        with self._lock:
            if got.weak_db is None:
                if strength_db >= WEAK_DB:
                    return False  # strong and nothing heard: quiet, listened to now and then
                got.weak_db = strength_db
            if strength_db < got.weak_db + RISE_DB:
                return True
            self._learnt.pop(got.freq_hz, None)
        event(
            log,
            "probe_stronger",
            **_where(got.privacy, got.freq_hz),
            was_db=got.weak_db,
            now_db=round(strength_db, 1),
        )
        return False

    def forget_weak(self, lo_hz: float, hi_hz: float) -> None:
        """A receiver landed on ``lo_hz``..``hi_hz`` (moved there, as Stay here does): what was
        too weak there is heard afresh."""
        with self._lock:
            for f in [
                f for f, g in self._learnt.items() if lo_hz <= f <= hi_hz and g.weak_db is not None
            ]:
                del self._learnt[f]

    def started(self, receiver: str, target: Target) -> None:
        with self._lock:
            self.now[receiver] = target
            got = self._learnt.get(target.freq_hz)
            self._moment_is(target, "listening", was=("waiting",))
        event(
            log,
            "probe_started",
            receiver=receiver,
            **_where(target.privacy, target.freq_hz),
            mode=target.mode,
            tries=got.tries if got is not None else 0,
        )

    def done(
        self, receiver: str, target: Target, probe: Probe | None, t: float, near: float
    ) -> None:
        """A probe ended (``probe``) or was stopped (None: nothing learnt, nothing counted)."""
        with self._lock:
            listened = self.now.pop(receiver, None)
            if listened is not None and listened == target:  # its kind now (``rekind``)
                target = listened
            if probe is None:  # asked for: at the receiver's next chance
                self._moment_is(target, "waiting", was=("listening",))
        if probe is None:  # the receiver was needed, moved or fell behind
            event(
                log,
                "probe_ended",
                receiver=receiver,
                **_where(target.privacy, target.freq_hz),
                outcome="stopped",
            )
            return
        self.probes += 1
        self.spent += probe.spent
        got = self.learnt(target.freq_hz, near)
        with self._lock:
            if got is None:
                got = Learnt(target.freq_hz, target.fm, privacy=target.privacy)
                self._learnt[target.freq_hz] = got
                while len(self._learnt) > PLACES:
                    del self._learnt[next(iter(self._learnt))]
            if got.due(t) and (got.settled() or got.tries >= TRIES):
                got.tries = 0  # a new round, AGAIN_S after the last
            got.tries += 1
            got.listens += 1
            got.at = t
            info = probe.rds.info if probe.rds is not None else None
            if info is not None:
                got.name = info.name or got.name
                if info.pty is not None:
                    got.pty, got.pty_name = info.pty, info.to_dict().get("pty_name")
        heard = probe.audio[: probe.heard].copy()
        event(
            log,
            "probe_ended",
            receiver=receiver,
            **_where(target.privacy, target.freq_hz),
            outcome="listened",
            mode=target.mode,
            heard_s=round(len(heard) / AUDIO_RATE, 1),
            cpu_ms=round(probe.spent * 1e3),
            named=bool(got.name),
            tries=got.tries,
        )
        if len(heard) == 0 or not self.can_hear():
            with self._lock:
                got.heard_s += len(heard) / AUDIO_RATE
                self._moment_is(target, "heard", was=("listening",))  # nothing to judge
            return
        self._start()
        try:
            self._q.put_nowait((got, target, heard))
        except queue.Full:
            self.dropped += 1
            with self._lock:
                self._moment_is(target, "waiting", was=("listening",))

    def close(self) -> None:
        if self._worker is not None:
            with contextlib.suppress(queue.Full):
                self._q.put_nowait(None)

    def view(self) -> dict[str, Any]:
        """How much probing cost this run, for the log and the measurement."""
        return {
            "probes": self.probes,
            "cpu_s": round(self.spent, 3),
            "dropped": self.dropped,
            "places": len(self._learnt),
        }

    def _start(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._run, daemon=True, name="probe-gate")
            self._worker.start()

    def _run(self) -> None:
        while (job := self._q.get()) is not None:
            got, target, audio = job
            # Of the kind its place is now: a new region may have made it stricter meanwhile.
            target = replace(target, privacy=bandplan.stricter_kind(target.privacy, got.privacy))
            if self._taken_back(target):
                continue
            began = time.perf_counter()
            try:
                if self._scorer is None:
                    path = self._gate_path()
                    if path is None:
                        continue
                    self._scorer = self._make(Path(path))
                speech, music = self._scorer(audio)
            except Exception:
                log.exception("the probe's gate failed")
                with self._lock:
                    self._moment_is(target, "missed", was=("listening",))
                continue
            talk, tune = heard_in(speech, music)
            if self._taken_back(target):  # while the gate scored it (or loaded its model)
                continue
            with self._lock:
                got.heard_s += len(audio) / AUDIO_RATE
                got.speech = got.speech or talk
                got.music = got.music or tune
                said = (got.speech, got.music, ladder.sounds_like(got.languages))
            event(
                log,
                "probe_heard",
                **_where(target.privacy, target.freq_hz),
                speech=talk,
                music=tune,
                gate_ms=round((time.perf_counter() - began) * 1e3),
            )
            self._tell(target, said)
            identify = self.identify
            asks = talk and identify is not None
            with self._lock:  # before the language is asked: it may come at once
                m = self._moments.get(target.freq_hz)
                if m is not None and m.state == "listening":
                    m.state, m.telling = "heard", asks
            telling = False
            if asks and identify is not None:
                try:
                    telling = identify(
                        target,
                        audio,
                        lambda probs, got=got, target=target: self._identified(got, target, probs),
                    )
                except Exception:
                    log.exception("telling the language a probe heard failed")
            if asks and not telling:
                with self._lock:
                    self._moment_is_telling(target, False)

    def _taken_back(self, target: Target) -> bool:
        """Whether listening to ``target``'s kind was taken back since its probe ended
        (``ladder.may_probe``, read now): then nothing it heard is kept, its moment says so, and
        the log says only that it was dropped, without where."""
        if ladder.may_probe(target.privacy) is not None:
            return False
        with self._lock:
            self._moment_is(target, "taken_back", was=("listening",))
        event(log, "probe_dropped", privacy=target.privacy, reason="taken_back")
        return True

    def _tell(self, target: Target, said: tuple[bool, bool, str | None]) -> None:
        if self.on_heard is not None and (said[0] or said[1]):
            try:
                self.on_heard(target, *said)
            except Exception:
                log.exception("what a probe heard not kept with its find")

    def _identified(self, got: Learnt, target: Target, probs: dict[str, float]) -> None:
        """A language-telling model's answer for a probe's speech: kept where it is surer than
        the run's earlier answer there, logged with how sure, and told (``on_heard``); dropped
        where listening to its kind was taken back meanwhile."""
        with self._lock:
            self._moment_is_telling(target, False)
        if not probs or ladder.may_probe(target.privacy) is None:
            return
        p = max(probs.values())
        with self._lock:
            if got.languages is None or p > max(got.languages.values()):
                got.languages = dict(probs)
            said = (got.speech, got.music, ladder.sounds_like(got.languages))
        best = max(probs, key=probs.__getitem__)
        sure = p >= ladder.SOUNDS_P
        where = _where(target.privacy, target.freq_hz)
        if target.privacy == "broadcast":
            language = best if sure else "unsure"
            event(log, "probe_language", **where, language=language, p=round(p, 2))
        else:  # on any other kind only that a guess was made, never which language
            event(log, "probe_language", **where, guess="made" if sure else "unsure", p=round(p, 2))
        self._tell(target, said)


def _yamnet(path: Path) -> Scorer:
    from wavescribe.gate.yamnet import YamnetGate

    return YamnetGate(path, model_id="yamnet-probe").scores
