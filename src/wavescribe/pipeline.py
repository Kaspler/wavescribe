# SPDX-License-Identifier: Apache-2.0
"""The listen pipeline: sources -> VAD -> one ASR worker -> one translation worker -> output.

Threads, not processes: ffmpeg runs in its own process already, and onnxruntime, MLX and
CTranslate2 all release the GIL while they compute. Queues are bounded, so memory stays bounded
when a stage falls behind; overflow is dropped and counted rather than blocking the sources.

Overload is shown, not hidden. When a queue is full, more urgent work (an LLM rule check, an
alert's translation, a more important station's speech) takes the place of the least urgent
station work instead of being turned away; a station translation that waited longer than
``MT_STALE_S`` is skipped, since it would only push everything else later. Before it comes to
that, translation gives way one station at a time: once a line has waited
``pauses.PAUSE_AFTER_S``, the least important station's translation is paused until the
translator has caught up (translate/pauses.py); its words are still written down. Every drop is
counted per station over ten minutes and logged once a minute, and ``status()`` says how far
behind each station's text and translation are, which station's translation is paused, and
whether the machine keeps up (``load``).
"""

from __future__ import annotations

import contextlib
import gc
import heapq
import itertools
import logging
import queue
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from wavescribe import mlxmem, modelload, platform
from wavescribe.asr import Transcriber, Transcript, load_transcriber
from wavescribe.asr.checks import check_transcript
from wavescribe.asr.language import AUTO, plan_detecting, transcribe_any
from wavescribe.asr.recheck import Rechecker
from wavescribe.audio import AudioChunk
from wavescribe.clock import Clock
from wavescribe.config import SdrTuning, Station
from wavescribe.gate import Gate, Verdict
from wavescribe.gate.yamnet import YamnetGate
from wavescribe.invocation import typed
from wavescribe.languages import same_language
from wavescribe.log import event
from wavescribe.radio.policies import Policies
from wavescribe.radio.rds_changes import RdsChanges
from wavescribe.radio.weak import WEAK, heard_weak, hiss_of, is_weak
from wavescribe.radio.words import A_STATION
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry
from wavescribe.retry import Backoff
from wavescribe.segment import Utterance
from wavescribe.segment.vad import FrameVad, SileroVad, VadSegmenter
from wavescribe.sources import AudioSource, open_source
from wavescribe.translate import Translator, load_translator, unsupported_targets
from wavescribe.translate.checks import (
    BUSY,
    FAILED,
    NO_MODEL,
    check_reply,
    left_out_flag,
    without_flag,
)
from wavescribe.translate.pauses import Backlog, Pauses, paused_reason

log = logging.getLogger(__name__)

ASR_QUEUE_MAX = 200  # ~1 h of speech for one station; beyond this we are hopelessly behind
MT_QUEUE_MAX = 200
HEALTH_INTERVAL_S = 60.0
LAG_WINDOW_S = 600.0  # lag percentiles cover the last ten minutes
# Keeping up (``status()["load"]``). Text is behind when speech has waited this long for the ASR,
# translation when a transcript has waited this long for the translator. A station translation
# that waited MT_STALE_S is skipped: shown untranslated, counted, never translated late by
# itself (the person can ask for it afterwards: translate/later.py).
TEXT_BEHIND_S = 30.0
TEXT_OVERLOAD_S = 120.0
MT_BEHIND_S = 120.0
MT_STALE_S = 300.0
RULES_OVERLOAD_S = 120.0  # an LLM rule check waiting this long: alerts come late
DROP_WINDOW_S = 600.0  # drops are counted per station over the last ten minutes
DROP_LOG_S = 60.0  # and logged at most this often, with how many
# Why work was dropped: "full" (no room in its queue, or displaced by more urgent work) and
# "stale" (a translation too late to be useful) are the machine not keeping up; "paused" a line
# of a station whose translation gave way (translate/pauses.py), which the load says on its own;
# "failed" is a model that raised (its own log line says so), "no_llm" an LLM rule with no LLM to
# check it.
CAPACITY = ("full", "stale")
GIVE_WAY_EVERY_S = 1.0  # how often the run loop asks whether a station's translation gives way
ASR_IDLE_UNLOAD_S = 300.0  # an ASR model no running station uses is unloaded after this
# A model call that raises costs one utterance. After this many in a row for the same station or
# target language the status reports the model as failing, next to the load errors.
FAILURES_BEFORE_ERROR = 20
# A station whose capture raises (its source, its VAD, loading the VAD or the gate) is restarted
# after a delay that doubles with each failure in a row, as the stream sources back off, so one
# broken station neither ends the others nor spins.
RESTART_INITIAL_S = 1.0
RESTART_MAX_S = 60.0
RESTART_STEADY_S = 30.0  # a run this long without failing starts the delay afresh
STOP_WAIT_S = 10.0  # a station started while it stops waits this long for the stop to finish
# Sentinel priorities: STOP_NOW sorts before every queued job, STOP_DRAINED after all of them.
_STOP_NOW = float("-inf")
_STOP_DRAINED = float("inf")
_CONTROL = -1.0  # model loads and swaps: ahead of every utterance, behind STOP_NOW


@dataclass(frozen=True)
class _LoadAsr:
    entry: ModelEntry
    path: Path


@dataclass(frozen=True)
class _AsrJob:
    run: Callable[[Callable[[ModelEntry, Path], Transcriber]], None]


def _let_go() -> None:
    """After a model is dropped: its memory back to the system, MLX's cache of freed buffers
    included (only if MLX is already in use)."""
    gc.collect()
    mlxmem.clear_cache()


@dataclass(frozen=True)
class _SwapMt:
    mt: tuple[ModelEntry, Path] | None


@dataclass
class Result:
    """Everything known about one utterance once it has been through the pipeline."""

    station: Station
    utterance: Utterance
    transcript: Transcript
    translations: dict[str, str] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)  # milliseconds per stage
    hits: list = field(default_factory=list)  # keyword rule hits (rules.Hit), set by the Alerter
    asr_done_at: float = 0.0
    # How far the clock its times are on runs ahead of ours (negative: behind): a followed
    # machine's (remote.py); ours, 0, for a line heard here
    clock_ahead_s: float = 0.0
    # The monotonic clock when its text was ready: what its wait for translation is timed by, so
    # a clock set forward, or a lid closed for the night, doesn't make it stale
    text_ready: float = 0.0
    translations_model: str | None = None
    segment_id: int | None = None  # set by the store when it keeps the utterance
    # From the ASR checks, e.g. ("lang:es",); "weak" for a wide FM line heard through hiss
    # (radio/weak.py); and one per translation that was left out and why, e.g.
    # "untranslated:en:remark" (translate/checks.py).
    flags: tuple[str, ...] = ()
    # Whisper is to listen again (asr/recheck.py): what judges the words waits for on_rechecked.
    rechecking: bool = False

    @property
    def freq_hz(self) -> int | None:
        """Where it was heard: the channel a watch caught it on, or a radio station's own
        frequency; None for a stream or another machine's station (``segments.freq_hz``)."""
        sdr = self.station.sdr
        own = sdr.freq_hz if sdr is not None and sdr.watch is None else None
        return self.utterance.freq_hz or own


def fan_out(*callbacks: Callable[..., object] | None) -> Callable[..., None]:
    """One observer that calls several in order; one failing never stops the others."""
    active = [c for c in callbacks if c is not None]

    def call(*args: object) -> None:
        for callback in active:
            try:
                callback(*args)
            except Exception:
                log.exception("observer %r failed", callback)

    return call


@dataclass(frozen=True)
class TranslationJob:
    """An ad-hoc translation (an alert's text), served ahead of every station's backlog."""

    text: str
    source: str
    targets: tuple[str, ...]
    callback: Callable[[dict[str, str], str | None], None]  # (translations, model id)


@dataclass(frozen=True)
class LlmJob:
    """Work for the translation model itself (answering a question about the transcripts). It
    runs on the translation thread, after alert translations and ahead of station backlogs."""

    run: Callable[[Translator], None]
    name: str = "llm"
    # Whose text it reads: an LLM rule check's, for the drop counts; a stored line translated
    # afterwards ("later"), which that station's own translator translates, if it chose one.
    station: str | None = None
    queued_at: float = field(default_factory=time.time)
    # A job that may make way for any other work when the queue is full (a digest): told here,
    # instead of being counted as dropped work.
    given_up: Callable[[], None] | None = None
    # What it is about, for whoever is told what the model was busy with: the ids of the alert
    # rules a check reads for, a digest's id.
    about: tuple[str, ...] = ()
    # A job that can be put off, but not for ever (an LLM rule's pass, a digest's call): it
    # waits at its own priority until ``urgent_at``, and sorts at ``urgent`` from then on.
    urgent_at: float | None = None
    urgent: float | None = None
    # Told, in plain words (modelload.py), when its translator couldn't be loaded, so it never
    # ran: whoever waits for it says why at once instead of waiting for its time to run out.
    no_model: Callable[[str], None] | None = None


class _WorkQueue:
    """A bounded priority queue of ``(priority, tiebreak, item)`` entries, lowest first.

    When it is full, a more urgent entry takes the place of the least urgent one that
    ``evictable`` allows (station work, and a job that may make way; never other jobs, model
    loads or stop markers) instead of
    being turned away, and ``on_evict`` is told, outside the lock. Otherwise it is refused
    (``queue.Full``), as is an entry no more urgent than everything there: among equals the
    newest goes. An LLM rule check or an alert's translation must not be refused because the
    station backlog filled the queue.

    An item with ``urgent_at`` and ``urgent`` (an ``LlmJob`` that can be put off) sorts at its
    ``urgent`` priority once ``clock`` passes ``urgent_at``, among the entries of that priority
    in the order they came: what is put off still gets its turn."""

    def __init__(
        self,
        maxsize: int,
        evictable: Callable[[object], bool],
        on_evict: Callable[[tuple], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.maxsize = maxsize
        self._heap: list[tuple] = []
        self._cond = threading.Condition()
        self._evictable = evictable
        self._on_evict = on_evict
        self._clock = clock

    def qsize(self) -> int:
        with self._cond:
            return len(self._heap)

    def put_nowait(self, entry: tuple) -> None:
        evicted = None
        with self._cond:
            if len(self._heap) >= self.maxsize:
                self._age()  # what is due makes way as what it now is
                least = max(
                    (e for e in self._heap if self._evictable(e[2])),
                    key=lambda e: e[:2],
                    default=None,
                )
                if least is None or entry[:2] >= least[:2]:
                    raise queue.Full
                self._heap.remove(least)
                heapq.heapify(self._heap)
                evicted = least
            heapq.heappush(self._heap, entry)
            self._cond.notify_all()
        if evicted is not None:
            self._on_evict(evicted)

    def put(self, entry: tuple, give_up: Callable[[], bool] = lambda: False) -> None:
        """Wait for room (the drained stop marker: the worker is consuming), unless
        ``give_up`` says to stop waiting (``queue.Full``)."""
        with self._cond:
            while len(self._heap) >= self.maxsize:
                if give_up():
                    raise queue.Full
                self._cond.wait(0.2)
            heapq.heappush(self._heap, entry)
            self._cond.notify_all()

    def get(self, timeout: float | None = None) -> tuple:
        with self._cond:
            end = None if timeout is None else time.monotonic() + timeout
            while not self._heap:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    raise queue.Empty
                self._cond.wait(left)
            self._age()
            entry = heapq.heappop(self._heap)
            self._cond.notify_all()  # room for a waiting put
            return entry

    def _age(self) -> None:
        """Entries put off until now sort at their ``urgent`` priority from here on (the caller
        holds the lock)."""
        now: float | None = None
        aged = False
        for i, (priority, tiebreak, item) in enumerate(self._heap):
            at = getattr(item, "urgent_at", None)
            if at is None or item.urgent is None or item.urgent >= priority:
                continue
            now = self._clock() if now is None else now
            if at <= now:
                self._heap[i] = (item.urgent, tiebreak, item)
                aged = True
        if aged:
            heapq.heapify(self._heap)

    def snapshot(self) -> list[tuple]:
        """The entries as they sort now, in no order."""
        with self._cond:
            self._age()
            return list(self._heap)

    def take(self, which: Callable[[tuple], bool]) -> list[tuple]:
        """Remove and return the entries ``which`` picks."""
        with self._cond:
            out = [e for e in self._heap if which(e)]
            if out:
                self._heap = [e for e in self._heap if not which(e)]
                heapq.heapify(self._heap)
                self._cond.notify_all()
            return out


class _Recent:
    """Counts per key over the last ``window_s``, in one-minute buckets: bounded memory."""

    def __init__(self, window_s: float = DROP_WINDOW_S, bucket_s: float = 60.0) -> None:
        self.window_s, self.bucket_s = window_s, bucket_s
        self._counts: dict[tuple, deque[list[float]]] = {}
        self._lock = threading.Lock()

    def add(self, key: tuple, now: float, n: int = 1) -> None:
        bucket = now // self.bucket_s
        keep = int(self.window_s // self.bucket_s) + 1
        with self._lock:
            rows = self._counts.setdefault(key, deque(maxlen=keep))
            if rows and rows[-1][0] == bucket:
                rows[-1][1] += n
            else:
                rows.append([bucket, n])

    def totals(self, now: float) -> dict[tuple, int]:
        oldest = (now - self.window_s) // self.bucket_s
        out: dict[tuple, int] = {}
        with self._lock:
            for key, rows in list(self._counts.items()):
                n = sum(int(c) for b, c in rows if b > oldest)
                if n:
                    out[key] = n
                elif not rows or rows[-1][0] <= oldest:
                    del self._counts[key]  # nothing recent: forget it
        return out


# The one LLM's work, in the order it is taken (lowest first; equals in the order they came):
#   -1    model loads and swaps
#   0     an alert's translation (``request_translation``)
#   0.3   the check of a keyword match (rules/llm.py, VERIFY_PRIORITY): an alert on its way
#   0.4   word suggestions for a rule being written on the page
#   0.5   a question (``LLM_JOB_PRIORITY``)
#   0.7   an LLM rule's pass that has been put off a minute (rules/llm.py, RULES_DUE_PRIORITY)
#   0.8   a call of a digest that has waited its two minutes (digest, DIGEST_DUE_PRIORITY)
#   1...  station lines to translate, by the station's priority
#   big   a digest's call (digest, DIGEST_PRIORITY)
#   bigger  a stored line translated afterwards, on request (translate/later.py, LATER_PRIORITY)
#   max   an LLM rule's pass (rules/llm.py, RULES_PRIORITY)
# So live translation goes before a digest and a digest before the rule passes, and neither a
# digest nor a rule pass waits for ever: the queue moves them up when their time is up
# (``LlmJob.urgent_at``). A digest's call stops between tokens only for what sorts under 0.6
# (digest, GIVE_WAY_BELOW).
LLM_JOB_PRIORITY = 0.5
SPENT_KEPT = 2000  # units of the LLM's work remembered, for saying what kept it busy
# What a job of the translation queue is, in the words the status and a refusal use.
JOB_KINDS = {
    "llm": "question",
    "ask": "question",
    "llm-rules": "rules",
    "verify": "check",
    "digest": "digest",
    "later": "later",
}


def work_kind(item: object) -> str:
    """What a unit of the LLM's work is: "translation" (a station's line), "alert" (an alert's
    translation), "check" (of a keyword match), "rules" (an LLM rule's pass), "question",
    "digest", "later" (a stored line translated afterwards, on request), "model" (a load or a
    swap) or "other"."""
    if isinstance(item, Result):
        return "translation"
    if isinstance(item, TranslationJob):
        return "alert"
    if isinstance(item, LlmJob):
        return JOB_KINDS.get(item.name, "other")
    return "model"


@dataclass
class Plan:
    """Which model serves each station, resolved from the registry. Models load when a running
    station first needs them, so planning every configured station costs nothing."""

    vad: tuple[ModelEntry, Path] | None  # None: not downloaded; only listening works
    asr: dict[str, tuple[ModelEntry, Path]]  # station id -> (entry, path)
    mt: tuple[ModelEntry, Path] | None  # the shared translator
    gate: tuple[ModelEntry, Path] | None = None  # speech/music; None transcribes songs too
    # Stations that chose their own translator on the page: station id -> (entry, path).
    mt_station: dict[str, tuple[ModelEntry, Path]] = field(default_factory=dict)
    recheck: Rechecker | None = None  # Whisper's second opinion on lines in another language

    def translator_for(self, station: Station) -> tuple[ModelEntry, Path] | None:
        return self.mt_station.get(station.id) or self.mt

    def noncommercial(self) -> list[str]:
        """Restricted-tier (non-commercial) models in this plan, which the app must announce."""
        used = [self.vad, self.mt, self.gate, *self.asr.values(), *self.mt_station.values()]
        return sorted({e.id for e, _ in filter(None, used) if e.tier == "restricted"})


def plan_available(
    registry: ModelRegistry,
    stations: list[Station],
    translate: bool,
    *,
    asr_model: str | None = None,
    mt_model: str | None = None,
    use_gate: bool = True,
    recheck: bool = True,
) -> tuple[Plan, dict[str, str]]:
    """Resolve models per station; stations whose language has no installed model are returned
    separately with the reason, instead of failing the whole plan. Stations that are only
    listened to need no model at all, so they work before any model is downloaded. ``recheck``
    switches Whisper's second opinion on lines in another language on or off (asr/recheck.py)."""
    try:
        vad: tuple[ModelEntry, Path] | None = registry.resolve("vad")
    except ModelError as e:
        vad = None
        log.info("no speech detector yet, so stations can only be listened to: %s", e)
    asr: dict[str, tuple[ModelEntry, Path]] = {}
    mt_station: dict[str, tuple[ModelEntry, Path]] = {}
    unavailable: dict[str, str] = {}
    for s in stations:
        if s.remote or not s.transcribe:  # transcribed elsewhere, or only listened to
            continue
        if vad is None:
            unavailable[s.id] = NO_VAD
            continue
        try:
            asr[s.id] = plan_station(registry, s, asr_model)
        except ModelError as e:
            unavailable[s.id] = str(e)
            continue
        if s.mt_model and translate and not mt_model:
            try:
                mt_station[s.id] = registry.installed(s.mt_model)
            except ModelError as e:
                log.warning(
                    "station %s: its translator isn't usable, the shared one is: %s", s.id, e
                )
    mt = None
    # The translator loads only when a running station needs it, or for a question or an LLM
    # rule; resolving it here costs nothing.
    if translate:
        try:
            mt = registry.installed(mt_model) if mt_model else registry.resolve("translate")
        except ModelError as e:
            waiting = [s.id for s in stations if s.id in asr and s.translation_targets]
            if waiting and mt_model:  # named for this run: it says how to get it
                raise
            # None downloaded yet (it is offered once a language is chosen): the stations play
            # and are written down, untranslated, and each says so (App._check_translations).
            if waiting:
                log.warning(
                    "no translator yet: stations %s are written down untranslated "
                    "until one is downloaded (%s)",
                    ", ".join(waiting),
                    e,
                )
            else:
                log.info("no translator: %s", e)
    for s in stations:
        chosen = mt_station.get(s.id) or mt
        if s.id not in asr or chosen is None:
            continue
        missing = unsupported_targets(*chosen, s.translation_targets)
        if missing:
            log.warning(
                "station %s: %s can't translate into %s, so those translations will be "
                "missing; choose another translator for it or correct translate_to",
                s.id,
                chosen[0].id,
                ", ".join(missing),
            )
    gate = None
    if use_gate:
        try:
            gate = registry.resolve("gate")
        except ModelError as e:
            log.warning("no speech/music gate, so songs will be transcribed too: %s", e)
    rechecker = Rechecker.plan(registry, stations, asr, on=recheck)
    plan = Plan(vad=vad, asr=asr, mt=mt, gate=gate, mt_station=mt_station, recheck=rechecker)
    return plan, unavailable


MT_IDLE_UNLOAD_S = 900.0  # a station's own translator is dropped after 15 min unused
# A language model that has finished nothing and written no word for this long is stuck inside
# a call Python can't interrupt: the status says so, and only a restart frees it.
STUCK_S = 300.0

NO_VAD = (
    "transcribing needs the speech detector (Silero VAD): download it under Settings → "
    f"Languages (or {typed('models fetch silero-vad-v6')}); listening works "
    "without it"
)


def plan_station(
    registry: ModelRegistry, station: Station, asr_model: str | None = None
) -> tuple[ModelEntry, Path]:
    """The ASR model for one station: the one named on the command line, else the station's
    own choice (made on the page), else the first installed model of the chain for its
    language."""
    if station.language == AUTO:
        return plan_detecting(registry, station, asr_model)
    chosen = asr_model or station.asr_model
    if chosen:
        return registry.installed(chosen, station.language)
    return registry.resolve("asr", station.language)


def plan_models(
    registry: ModelRegistry,
    stations: list[Station],
    translate: bool,
    *,
    asr_model: str | None = None,
    mt_model: str | None = None,
    use_gate: bool = True,
    recheck: bool = True,
) -> Plan:
    """Resolve models from the registry chains, or use the ones named explicitly."""
    plan, unavailable = plan_available(
        registry,
        stations,
        translate,
        asr_model=asr_model,
        mt_model=mt_model,
        use_gate=use_gate,
        recheck=recheck,
    )
    if unavailable:
        raise ModelError(next(iter(unavailable.values())))
    return plan


class StationStopping(RuntimeError):
    """A station was started again while its last run is still letting go of its source.
    ``code`` names it where the refusal is kept as its sentence (``refusal.said``)."""

    code = "stopping"


@dataclass
class _Live:
    """A running station: its source, its segmenter and the latest audio level."""

    station: Station
    source: AudioSource
    segmenter: VadSegmenter | None = None
    level: float = 0.0  # RMS of the latest chunk, 0..1
    stopping: bool = False
    started_at: float = field(default_factory=time.time)
    last_speech_at: float | None = None  # when the VAD last heard speech (epoch seconds)
    last_talk_at: float | None = None  # when an utterance last passed the gate
    last_music_at: float | None = None  # when the gate last dropped an utterance as music
    # After its capture raised: why, until it hears audio again; when it is tried again
    # (monotonic); failures in a row and the delay; restarts in all, shown as reconnects.
    error: str | None = None
    retry_at: float = 0.0
    backoff: Backoff = field(default_factory=lambda: Backoff(RESTART_INITIAL_S, RESTART_MAX_S))
    restarts: int = 0
    rds: dict[str, Any] | None = None  # the source's RDS reading last looked at for changes


class Pipeline:
    def __init__(
        self,
        stations: list[Station],
        plan: Plan,
        on_result: Callable[[Result], None],
        *,
        on_transcript: Callable[[Result], None] | None = None,
        on_filtered: Callable[[Result, str], None] | None = None,
        on_rechecked: Callable[[Result], None] | None = None,
        on_audio: Callable[[str, AudioChunk], None] | None = None,
        on_rds: Callable[[dict[str, Any]], None] | None = None,
        source_factory: Callable[[Station], AudioSource] | None = None,
        vad_factory: Callable[[Path], FrameVad] = SileroVad,
        gate_factory: Callable[[Path], Gate] = YamnetGate,
        transcriber_factory: Callable[[ModelEntry, Path], Transcriber] = load_transcriber,
        translator_factory: Callable[[ModelEntry, Path], Translator] | None = None,
        mt_threads: int = 4,
        clock: Clock | None = None,
        policies: Policies | None = None,
    ) -> None:
        """
        Args:
            on_result: called once per utterance when it is fully processed.
            on_transcript: called as soon as the source-language text exists, before
                translation (for live views). The same ``Result`` later reaches ``on_result``.
            on_filtered: called with an utterance the ASR checks dropped and the reason
                (``Check.drop``). It reaches neither of the above: this is for the alert rules,
                which must not lose a warning to a mistake of the filter.
            on_rechecked: called with a line that reached ``on_transcript`` with ``rechecking``
                set, once Whisper has listened again (asr/recheck.py): its text may be new.
                Then it goes on to translation and ``on_result``.
            on_audio: called with every audio chunk, from the station's source thread.
            on_rds: called with each change in a station's RDS (radio/rds_changes.py), from
                the station's source thread.
            clock: the wall clock, the monotonic clock and the sleep everything here goes
                by (``wavescribe.clock.Clock``): the real ones unless a test gives its own.
            policies: what the log may quote and place of each kind of radio, here, in a
                re-check and in a watch's catches (radio/policies.py).
        """
        self._clock = clock or Clock()
        self.policies = policies or Policies()
        self._stations = stations
        self._plan = plan
        self._on_result = on_result
        self._on_transcript = on_transcript
        self._on_filtered = on_filtered
        self._on_rechecked = on_rechecked
        self._on_audio = on_audio
        self._on_rds = on_rds
        self.rds_changes = RdsChanges(clock=self._clock)
        self._source_factory = source_factory or (lambda st: open_source(st, self.policies))
        self._vad_factory = vad_factory
        self._gate_factory = gate_factory
        self._music_s = 0.0  # seconds of music the gate kept away from ASR
        self._music_at: dict[str, float] = {}  # station -> when the gate last dropped a song
        self._transcriber_factory = transcriber_factory
        self._translator_factory = translator_factory or (
            lambda entry, path: load_translator(entry, path, threads=mt_threads)
        )
        self._stop = threading.Event()
        # A station's speech, or its transcript waiting for translation, can make way for more
        # urgent work; jobs (rule checks, alert translations, questions, re-checks), model
        # loads and the stop markers never do.
        self._asr_q = _WorkQueue(
            ASR_QUEUE_MAX,
            lambda item: isinstance(item, tuple),  # (station, utterance)
            lambda e: self._drop("asr", e[2][0].id, "full"),
        )
        self._mt_q = _WorkQueue(
            MT_QUEUE_MAX,
            lambda item: isinstance(item, Result) or getattr(item, "given_up", None) is not None,
            self._made_way,
            self._clock,
        )
        # What the LLM is on, and what it did lately as (when it ended, seconds, kind, about):
        # for a digest that waits, and for one that wasn't made in time (``llm_spent``).
        self._llm_doing: tuple[str, tuple[str, ...]] | None = None
        # The model the LLM is on: its id, its name, when it began (monotonic, which doesn't
        # run while the Mac sleeps) and the model itself, for its last word (``stuck``).
        self._llm_on: tuple[str, str, float, Any] | None = None
        self._spent: deque[tuple[float, float, str, tuple[str, ...]]] = deque(maxlen=SPENT_KEPT)
        self._tiebreak = itertools.count()
        self._lock = threading.Lock()
        # Station id -> its run, until its source worker ends; guarded by _lock.
        self._live: dict[str, _Live] = {}
        self._threads: list[threading.Thread] = []  # guarded by _lock
        self._dropped = {"asr": 0, "mt": 0, "rules": 0, "filter": 0}  # since the start
        self._dropped_why: Counter[tuple[str, str]] = Counter()  # (stage, why) since the start
        self._recent_drops = _Recent()  # (stage, why, station) over DROP_WINDOW_S
        self._drop_lock = threading.Lock()
        self._unlogged: Counter[tuple[str, str, str]] = Counter()  # drops since the last log
        self._drops_logged_at = float("-inf")
        self._asr_doing: tuple[str, float] | None = None  # (station, ready_at) being heard
        self._mt_doing: tuple[str, float] | None = None  # (station, text_ready) translating
        self._mt_swept_at = 0.0
        self._busy: dict[str, deque[tuple[float, float]]] = {
            "asr": deque(maxlen=2000),
            "mt": deque(maxlen=2000),
        }
        self._asr_ready = threading.Event()
        self._drain = False
        self._errors: list[BaseException] = []
        # One model load at a time: two backends importing at once from two threads race on
        # half-initialised modules (mlx-audio and mlx-lm both import transformers).
        self._load_lock = threading.Lock()
        self._asr_models: dict[str, float] = {}  # loaded ASR model id -> last used (epoch s)
        self._model_errors: dict[str, str] = {}  # model id -> why it failed to load or run
        # When a model that failed to load is tried again, and why it failed in plain words
        # (modelload.py): never once per line or utterance that wants it.
        self.model_backoff = modelload.LoadRetry(self._clock.monotonic)
        self._failures: dict[tuple[str, str], int] = {}  # (model id, work) -> failures in a row
        self._loading: str | None = None  # the model being loaded right now
        self._mt_model: str | None = None  # the translator's id once it is loaded
        self._mt_started = False
        # Stations whose translation gave way (translate/pauses.py). How far behind translation
        # is counts from when a translator last finished loading, never during a load.
        self._pauses = Pauses(self._clock)
        self._mt_loading = False
        self._mt_ready_at = 0.0
        self._gave_way_at = float("-inf")  # monotonic
        self._give_way_failed = False
        # (when, end of speech to text, hand-over to text, end of speech to translations)
        self._lag: dict[str, deque[tuple[float, float, float, float | None]]] = {}
        # While listening is paused (App.pause): no station runs, and no model is let go.
        self.keep_models = False

    # -- lifecycle ----------------------------------------------------------------------------

    def start(self) -> None:
        self._spawn("asr", self._asr_worker)
        if self._plan.mt is not None:
            self._start_mt()
        for station in self._stations:
            self.add_station(station)

    def _start_mt(self) -> None:
        with self._lock:
            if self._mt_started:
                return
            self._mt_started = True
        self._spawn("mt", self._mt_worker)

    def add_station(
        self,
        station: Station,
        asr: tuple[ModelEntry, Path] | None = None,
        *,
        wait_s: float | None = None,
    ) -> None:
        """Start listening to a station (no-op if it is already running). ``asr`` plans its
        model, for a station added after the start; its model loads before its first
        utterance. A run of it still stopping is waited for ``wait_s`` seconds (by default
        ``STOP_WAIT_S``), then refused (``StationStopping``): a caller that holds a lock waits
        outside it first (``join_sources``) and passes 0."""
        if asr is not None:
            self._plan.asr[station.id] = asr
            self.model_backoff.forget()  # a model chosen or downloaded since: try at once
        planned = self._plan.asr.get(station.id)
        if planned is None and station.transcribe:
            raise ValueError(f"no ASR model was planned for station {station.id!r}")
        # Stopped a moment ago (Stop, then Start): its source may still be letting go. Started
        # now, it would count as running and then end with the old run.
        wait_s = STOP_WAIT_S if wait_s is None else wait_s
        self._join_source(station.id, wait_s, only_stopping=True)
        with self._lock:
            old = self._live.get(station.id)
            if old is not None and old.stopping:
                raise StationStopping(f"{station.name} is still stopping")
            if old is not None:
                return
            live = _Live(station, self._source_factory(station), started_at=self._clock.wall())
            self._live[station.id] = live
            self._threads = [t for t in self._threads if t.is_alive()]
        if planned and station.transcribe and self._asr_ready.is_set():  # not if listened to
            for model in self._models_for(station):
                if model[0].id not in self._asr_models:
                    self._control(self._asr_q, _LoadAsr(*model))
        if station.translation_targets and self._plan.translator_for(station) is not None:
            self._start_mt()
        self._spawn(f"source-{station.id}", self._source_worker, live)

    def remove_station(self, station_id: str, *, wait: float = 0.0) -> None:
        """Stop a station; utterances already queued are still transcribed. ``wait`` seconds
        for its source to close (before restarting it)."""
        with self._lock:
            live = self._live.get(station_id)
        if live is None:
            return
        live.stopping = True
        live.source.close()
        self.model_backoff.forget(memory_only=True)  # what it held is let go
        if wait:
            self._join_source(station_id, wait)

    def _join_source(self, station_id: str, wait: float, *, only_stopping: bool = False) -> None:
        """Wait up to ``wait`` seconds for the station's source worker to end (with
        ``only_stopping``, only when the station is being stopped)."""
        with self._lock:
            live = self._live.get(station_id)
        if live is None or (only_stopping and not live.stopping):
            return
        deadline = self._clock.monotonic() + wait
        for t in list(self._threads):
            if t.name == f"source-{station_id}":
                t.join(timeout=max(0.0, deadline - self._clock.monotonic()))

    def join_sources(self, station_ids: Iterable[str], timeout: float | None = None) -> None:
        """Wait, ``timeout`` seconds in all (by default as long as a start waits for a stop,
        ``STOP_WAIT_S``), for these stopped stations' sources to end: their receivers and
        streams are let go then."""
        timeout = STOP_WAIT_S if timeout is None else timeout
        deadline = self._clock.monotonic() + timeout
        for sid in station_ids:
            self._join_source(sid, max(0.0, deadline - self._clock.monotonic()), only_stopping=True)

    def update_station(self, station: Station, asr: tuple[ModelEntry, Path] | None = None) -> bool:
        """Apply a changed station. Name, language, priority and translation languages change
        in place for the next utterance. A new source (URL, device, frequency) stops it, and
        True says so: it is to be started again (``add_station``) once its old source has let
        go (``join_sources``), a wait the caller makes outside any lock it holds."""
        if asr is not None:
            self._plan.asr[station.id] = asr
            self.model_backoff.forget()
        with self._lock:
            live = self._live.get(station.id)
        if live is None:
            return False
        if _source_key(live.station) != _source_key(station):
            self.remove_station(station.id)
            return True
        live.station = station  # transcribe/translate switches apply from the next chunk
        if station.transcribe and self._asr_ready.is_set():
            for model in self._models_for(station):
                if model[0].id not in self._asr_models:
                    self._control(self._asr_q, _LoadAsr(*model))
        if station.translation_targets and self._plan.translator_for(station) is not None:
            self._start_mt()
        return False

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def tuning(self, station_id: str) -> SdrTuning | None:
        """What a running radio station listens to (None when it isn't running, is stopping,
        or isn't radio)."""
        with self._lock:
            live = self._live.get(station_id)
        return None if live is None or live.stopping else live.station.sdr

    def repoint(self, station: Station) -> bool:
        """Hear a running radio station at its dongle's next place (``RtlSdrDevice.move``)
        without stopping it: its voice detection and queued speech carry on. False when it
        isn't running or its source can't be re-pointed (a band watch): restart it then."""
        with self._lock:
            live = self._live.get(station.id)
        source = live.source if live is not None and not live.stopping else None
        if station.sdr is None or not hasattr(source, "repoint"):
            return False
        source.repoint(station.sdr)  # type: ignore[union-attr]
        live.station = station  # type: ignore[union-attr]
        return True

    def forget_station(self, station_id: str) -> None:
        """Stop a station and drop its plan (it was deleted)."""
        self.remove_station(station_id)
        self._plan.asr.pop(station_id, None)
        self._pauses.forget(station_id)

    def set_translator(self, mt: tuple[ModelEntry, Path] | None) -> None:
        """Use another translator from the next job on (None switches translation off)."""
        self._plan.mt = mt
        self.model_backoff.forget()
        if self._mt_started:
            self._control(self._mt_q, _SwapMt(mt))
        elif mt is not None and (
            any(live.station.translation_targets for live in list(self._live.values()))
        ):
            self._start_mt()

    def ingest(self, result: Result) -> None:
        """A transcript made elsewhere (another Wavescribe's feed): store, rules and page see it
        like our own; it is translated here only into languages it doesn't already carry."""
        result.asr_done_at = result.asr_done_at or self._clock.wall()
        result.text_ready = self._clock.monotonic() - max(
            0.0, self._clock.wall() - result.asr_done_at
        )
        self._notify(self._on_transcript, result)
        missing = [t for t in result.station.translation_targets if t not in result.translations]
        if missing and self._plan.translator_for(result.station) and result.transcript.text:
            if self._pauses.paused(result.station.id):
                self._untranslated(result, "paused")
                return
            self._start_mt()
            try:
                self._mt_q.put_nowait((result.station.priority, next(self._tiebreak), result))
            except queue.Full:
                self._untranslated(result, "full")
            return
        self._finish(result)

    def loaded_asr(self) -> frozenset[str]:
        """The speech models loaded on the ASR thread now, by id."""
        return frozenset(self._asr_models)

    def request_asr(
        self,
        run: Callable[[Callable[[ModelEntry, Path], Transcriber]], None],
        priority: float = _CONTROL,
    ) -> bool:
        """Run ``run(get)`` on the ASR thread, ahead of utterances (or at ``priority``, which
        sorts with station priorities); ``get(entry, path)`` gives a loaded transcriber
        (loading it if needed). For one-off work such as detecting the language of a stream
        someone is adding."""
        try:
            self._asr_q.put_nowait((priority, next(self._tiebreak), _AsrJob(run)))
        except queue.Full:
            return False
        return True

    def _control(self, q: _WorkQueue, item: object) -> None:
        with contextlib.suppress(queue.Full):
            q.put_nowait((_CONTROL, next(self._tiebreak), item))

    @property
    def ready(self) -> bool:
        """The models the starting stations need are loaded."""
        return self._asr_ready.is_set()

    def run(self, duration: float | None = None, *, until_idle: bool = True) -> None:
        """Run until Ctrl-C, ``duration`` seconds, or (with ``until_idle``) every source ends."""
        self.start()
        deadline = None if duration is None else self._clock.monotonic() + duration
        next_health = self._clock.monotonic() + HEALTH_INTERVAL_S
        drain = False  # on Ctrl-C or a crash, stop at once; otherwise finish queued work
        try:
            while True:
                if self._errors:
                    raise RuntimeError("a pipeline worker failed") from self._errors[0]
                if self._stop.is_set():  # stop() was called from another thread
                    break
                if deadline is not None and self._clock.monotonic() >= deadline:
                    drain = True
                    break
                if until_idle and not self._live:
                    drain = True
                    break
                self._log_drops()
                self._give_way()
                if self._clock.monotonic() >= next_health:
                    self._log_health()
                    next_health += HEALTH_INTERVAL_S
                self._clock.sleep(0.2)
        finally:
            self.stop(drain=drain)
            self._log_drops(force=True)

    def end(self) -> None:
        """Ask ``run`` to end as Ctrl-C ends it, without finishing the queued utterances: its
        loop sees it within a beat and stops everything (``stop``) on the thread ``run`` runs
        on. Returns at once; asked before ``run`` starts, ``run`` ends as soon as it has
        started."""
        self._stop.set()

    def stop(self, *, drain: bool = False) -> None:
        """Stop the sources; with ``drain``, finish the queued utterances first."""
        self._drain = drain
        if not drain:
            self._stop.set()
        for live in list(self._live.values()):
            live.stopping = True  # also ends a station's wait to restart after a failure
            live.source.close()
        for t in self._listed():
            if t.name.startswith("source-"):
                t.join(timeout=10)
        self._put_sentinel(self._asr_q, wait=self._alive("asr"))  # a dead one's never empties
        for t in self._listed():
            t.join(timeout=None if drain else 10)
        self._stop.set()

    def gate_path(self) -> Path | None:
        """The speech/music gate's model file, where it is on this Mac (radio/probe.py)."""
        return self._plan.gate[1] if self._plan.gate else None

    def sounds(self) -> dict[str, tuple[float | None, float | None]]:
        """Each running station's gate, for the ladder's rung 3 (radio/marking.py): when an
        utterance last passed it as speech, and when it last dropped one as music."""
        return {
            sid: (live.last_talk_at, live.last_music_at) for sid, live in list(self._live.items())
        }

    def status(self) -> dict:
        """A snapshot for health views: per-station state, queue depths, how busy each stage is,
        how far behind each station is and what was dropped (``behind_s``, ``dropped``), and
        whether the machine keeps up (``load``)."""
        # Translation waits go by the second, the monotonic clock.
        now, tick = self._clock.wall(), self._clock.monotonic()
        text_since, mt_since, rules_since = self._waiting()
        drops = self._recent_drops.totals(now)
        stations = {}
        for sid, live in list(self._live.items()):
            h = live.source.health
            # Why its capture failed, else why its source is down and retrying on its own.
            error = live.error or getattr(h, "error", None)
            in_speech = bool(live.segmenter and live.segmenter.in_speech)
            music = (
                live.last_music_at is not None
                and live.last_music_at > (live.last_talk_at or 0)
                and (in_speech or now - live.last_music_at < 60)
            )
            stations[sid] = {
                # Down after a failure until it hears audio again, whatever its source last said.
                "connected": h.connected and error is None,
                "reconnects": h.reconnects + live.restarts,
                "last_data_age": round(now - h.last_data_at, 1) if h.last_data_at else None,
                "in_speech": in_speech,
                # The last utterance was a song (and it's still playing or just ended).
                "music": music,
                # Seconds since the last utterance worth transcribing.
                "quiet_s": round(now - (live.last_talk_at or live.started_at)),
                "level": round(live.level, 4),
                "stopping": live.stopping,
                # How long its oldest unfinished speech has waited for text, and its oldest
                # transcript for translation (None: nothing waits).
                "behind_s": {
                    "text": _age(now, text_since.get(sid)),
                    "translation": _age(tick, mt_since.get(sid)),
                },
                # Work of this station dropped in the last ten minutes: speech never written
                # down, lines left untranslated, LLM rule checks that couldn't run.
                "dropped": {
                    stage: sum(n for (st, _, s), n in drops.items() if st == stage and s == sid)
                    for stage in ("asr", "mt", "rules")
                },
            }
            if error is not None:  # why its capture failed, and when it is tried again
                stations[sid]["error"] = error
                if getattr(h, "certificate", None) and live.error is None:
                    # Its https certificate wasn't accepted: what was wrong with it.
                    stations[sid]["certificate"] = h.certificate
                retry_at = live.retry_at if live.error is not None else h.retry_at or 0.0
                stations[sid]["retry_in_s"] = round(max(0.0, retry_at - self._clock.monotonic()), 1)
            if h.signal_db is not None:  # SDR sources: signal strength and overload
                stations[sid]["signal_db"] = round(h.signal_db, 1)
                stations[sid]["clipped"] = h.clipped
            if h.rds is not None:
                stations[sid]["rds"] = h.rds
            if h.squelch_open is not None:
                stations[sid]["squelch_open"] = h.squelch_open
            if h.warning is not None:
                stations[sid]["warning"] = h.warning
            if h.deaf is not None:  # a watch: why it is deaf, "overload" or "interference"
                stations[sid]["deaf"] = h.deaf
            if h.overload is not None:  # a watch: its last overload, {t, freq_hz, message}
                stations[sid]["overload"] = h.overload
            # Its translation gave way while the translator catches up (translate/pauses.py).
            paused = self._pauses.view(sid) if live.station.translation_targets else None
            if paused is not None:
                stations[sid]["translation_paused"] = paused
        return {
            "ready": self.ready,
            "stations": stations,
            "asr_queue": self._asr_q.qsize(),
            "mt_queue": self._mt_q.qsize(),
            "dropped": dict(self._dropped),
            # The same since the start by stage and why: lost to load (CAPACITY: "full",
            # "stale"), or not (a reply that wasn't a translation, a model that raised, …).
            "dropped_why": self._dropped_why_view(),
            "rechecks": self._plan.recheck.status() if self._plan.recheck else None,
            "music_skipped_s": round(self._music_s),
            "asr_busy": round(self._busy_fraction("asr", now), 3),
            "mt_busy": round(self._busy_fraction("mt", now), 3),
            "models": {
                "asr": sorted(self._asr_models),
                "mt": self._mt_model,
                "loading": self._loading,
                "errors": dict(self._model_errors),
                # Models that failed to load: why in plain words, and when each is tried again.
                "retry": self.model_backoff.status(),
                "stuck": self.stuck(),
            },
            "lag": self.lag(now),
            "load": self._load(now, tick, text_since, mt_since, rules_since, drops),
        }

    def _waiting(self) -> tuple[dict[str, float], dict[str, float], float | None]:
        """Since when the oldest unfinished work of each station has waited: speech for text
        (from when it was cut), transcripts for translation (from when their text was ready),
        and the oldest LLM rule check waiting for the LLM."""
        text: dict[str, float] = {}
        mt: dict[str, float] = {}
        rules: float | None = None

        def oldest(into: dict[str, float], sid: str, t: float) -> None:
            into[sid] = min(t, into.get(sid, t))

        for _, _, item in self._asr_q.snapshot():
            if isinstance(item, tuple):
                oldest(text, item[0].id, item[1].ready_at)
        for _, _, item in self._mt_q.snapshot():
            if isinstance(item, Result):
                oldest(mt, item.station.id, item.text_ready)
            elif isinstance(item, LlmJob) and item.name == "llm-rules":
                rules = item.queued_at if rules is None else min(rules, item.queued_at)
        for into, doing in ((text, self._asr_doing), (mt, self._mt_doing)):
            if doing is not None:
                oldest(into, *doing)
        return text, mt, rules

    def load(self, hide: Collection[str] = ()) -> dict[str, str | None]:
        """Whether the machine keeps up, as ``status()["load"]`` says it, with each station of
        ``hide`` (ids) named "a station", once."""
        now, tick = self._clock.wall(), self._clock.monotonic()
        text_since, mt_since, rules_since = self._waiting()
        drops = self._recent_drops.totals(now)
        return self._load(now, tick, text_since, mt_since, rules_since, drops, hide)

    def _load(
        self,
        now: float,
        tick: float,
        text_since: dict[str, float],
        mt_since: dict[str, float],
        rules_since: float | None,
        drops: dict[tuple[str, str, str], int],
        hide: Collection[str] = (),
    ) -> dict[str, str | None]:
        """Whether the machine keeps up: ``ok``, ``behind`` (text or translation late, or a
        station's translation paused while it catches up) or ``overloaded`` (speech or rule
        checks lost, text or rule checks minutes late, or translations too late to be made),
        with a plain sentence saying the worst of it; a station of ``hide`` is "a station"."""

        def lost(stage: str, whys: tuple[str, ...] = CAPACITY) -> int:
            return sum(n for (st, why, _), n in drops.items() if st == stage and why in whys)

        def worst(since: dict[str, float], at: float) -> tuple[float, str]:
            if not since:
                return 0.0, ""
            sid = min(since, key=since.__getitem__)
            live = self._live.get(sid)
            if sid in hide:
                return at - since[sid], A_STATION
            return at - since[sid], live.station.name if live else sid

        text_s, text_where = worst(text_since, now)
        mt_s, _ = worst(mt_since, tick)
        rules_s = self._clock.wall() - rules_since if rules_since is not None else 0.0
        machine = f"this {platform.MACHINE}"
        many = f"Too many stations for {machine}: "
        if n := lost("rules"):
            return _state(
                "overloaded",
                f"{many}{_count(n, 'LLM rule check')} couldn't run in "
                "the last 10 minutes, so alerts may be missed",
            )
        if n := lost("asr"):
            return _state(
                "overloaded",
                f"{many}{_count(n, 'utterance')} went unwritten in the last 10 minutes",
            )
        if text_s >= TEXT_OVERLOAD_S:
            return _state("overloaded", f"{many}text is {_span(text_s)} behind on {text_where}")
        if rules_s >= RULES_OVERLOAD_S:
            return _state(
                "overloaded",
                f"{many}LLM rule checks are {_span(rules_s)} behind, so alerts come late",
            )
        if mt_s >= MT_STALE_S:
            return _state("overloaded", f"{many}translation is {_span(mt_s)} behind")
        if n := lost("mt", ("stale",)):
            return _state(
                "overloaded",
                f"{many}{_count(n, 'line')} waited over "
                f"{_span(MT_STALE_S)} for translation in the last 10 minutes and "
                "stayed untranslated",
            )
        if text_s >= TEXT_BEHIND_S:
            return _state("behind", f"Text is {_span(text_s)} behind on {text_where}")
        if mt_s >= MT_BEHIND_S:
            return _state("behind", f"Translation is {_span(mt_s)} behind")
        if paused := self._paused_names(hide):
            return _state("behind", paused_reason(paused))
        if n := lost("mt", ("full",)):
            return _state(
                "behind",
                f"{_count(n, 'line')} stayed untranslated in the last 10 "
                "minutes: the translation queue was full",
            )
        return _state("ok", None)

    # -- drops ------------------------------------------------------------------------------

    def _drop(self, stage: str, station_id: str | None, why: str) -> None:
        """Count work that was dropped: in the totals, per station over the last ten minutes,
        and in the log once a minute (``_log_drops``), never once per item."""
        now = self._clock.wall()
        with self._drop_lock:
            self._dropped[stage] = self._dropped.get(stage, 0) + 1
            self._dropped_why[stage, why] += 1
            if why != "failed":  # a model that raised has logged it already
                self._unlogged[stage, why, station_id or "-"] += 1
        if station_id is not None:
            self._recent_drops.add((stage, why, station_id), now)
        self._log_drops()

    def _made_way(self, entry: tuple) -> None:
        """A translation queue entry that more urgent work took the place of."""
        item = entry[2]
        if isinstance(item, LlmJob) and item.given_up is not None:
            item.given_up()  # not dropped station work: the job says so to whoever waits
        else:
            self._untranslated(item, "full")

    def _untranslated(self, result: Result, why: str) -> None:
        """A transcript that won't be translated (no room, too late, or its station's
        translation paused): counted, marked as left out because the machine was busy, and
        finished with the text alone, so it is stored and shown all the same."""
        self._left_out(result, self._current(result.station).translation_targets, BUSY)
        self._drop("mt", result.station.id, why)
        if why == "paused":
            self._pauses.count(result.station.id)
        self._finish(result)

    def _current(self, station: Station) -> Station:
        """The station as it is now (its translation languages, its translator), for work
        queued before a change; as it was, once it has stopped. The language stays the one the
        line was heard in (a station that hears any language, or one changed meanwhile)."""
        live = self._live.get(station.id)
        if live is None:
            return station
        return replace(live.station, language=station.language)

    def _skip_stale(self) -> None:
        """Take every station transcript that waited ``MT_STALE_S`` for translation out of the
        queue, at most every few seconds (translation thread): it is shown untranslated now
        rather than translated late, after more important stations' lines."""
        now = self._clock.monotonic()
        if now - self._mt_swept_at < 5:
            return
        self._mt_swept_at = now
        stale = self._mt_q.take(
            lambda e: isinstance(e[2], Result) and now - e[2].text_ready >= MT_STALE_S
        )
        for _, _, result in stale:
            self._untranslated(result, "stale")

    def _give_way(self) -> None:
        """Pause one station's translation, or resume one, as the translation backlog says
        (translate/pauses.py). From the run loop, every ``GIVE_WAY_EVERY_S``; never while a
        translator loads. A failure here is logged, never the end of the run."""
        now_m = self._clock.monotonic()
        if now_m - self._gave_way_at < GIVE_WAY_EVERY_S or self._mt_loading:
            return
        self._gave_way_at = now_m
        try:
            decided = self._pauses.step(self._backlogs(self._clock.monotonic()))
        except Exception:
            if not self._give_way_failed:
                log.exception("translation give-way failed")
            self._give_way_failed = True
            return
        if decided is None:
            return
        what, pause = decided
        if what == "resume":
            event(
                log,
                "translation_resumed",
                station=pause.station_id,
                paused_s=round(self._clock.wall() - pause.since),
                lines=pause.lines,
            )
            return
        # Its lines waiting now are left untranslated at once, so they don't wait for a turn
        # only to be skipped; one already being translated finishes.
        sid = pause.station_id
        waiting = self._mt_q.take(lambda e: isinstance(e[2], Result) and e[2].station.id == sid)
        event(
            log,
            "translation_paused",
            level=logging.WARNING,
            station=sid,
            behind_s=round(pause.behind_s, 1),
            hold_s=round(pause.hold_s),
            lines=len(waiting),
        )
        for _, _, result in waiting:
            self._untranslated(result, "paused")

    def _paused_names(self, hide: Collection[str] = ()) -> list[str]:
        """The stations whose translation is paused, as the load names them: those that run and
        are translated, and another machine's followed here. One stopped, or no longer
        translated, isn't named: it resumes on its own as the others do. Those of ``hide`` are
        "a station", once, after the others."""
        names, hidden = [], False
        for p in self._pauses.all():
            live = self._live.get(p.station_id)
            named = live is not None and bool(live.station.translation_targets)
            if not named and not (live is None and p.remote):
                continue
            if p.station_id in hide:
                hidden = True
            else:
                names.append(live.station.name if live is not None else p.name)
        return names + [A_STATION] * hidden

    def _backlogs(self, now: float) -> list[Backlog]:
        """The translated stations that have lines waiting for translation and aren't paused:
        how long the oldest has waited since the translator could work on it (the line being
        translated included), and how each ranks: priority number, then the order stations were
        started in (another machine's station, followed here, after them)."""
        oldest: dict[str, tuple[float, Station]] = {}
        for _, _, item in self._mt_q.snapshot():
            if isinstance(item, Result):
                sid = item.station.id
                if sid not in oldest or item.text_ready < oldest[sid][0]:
                    oldest[sid] = (item.text_ready, item.station)
        live = dict(self._live)
        doing = self._mt_doing
        if doing is not None:
            sid, at = doing
            known = oldest.get(sid, (at, live[sid].station if sid in live else None))
            if known[1] is not None:
                oldest[sid] = (min(at, known[0]), known[1])
        order = {sid: i for i, sid in enumerate(live)}
        out = []
        for sid, (at, st) in oldest.items():
            if self._pauses.paused(sid):
                continue
            st = live[sid].station if sid in live else st  # its priority as it is now
            rank = (float(st.priority), float(order.get(sid, len(order))))
            behind = max(0.0, now - max(at, self._mt_ready_at))
            out.append(Backlog(sid, st.name, behind, rank, bool(st.remote)))
        return out

    def _log_drops(self, force: bool = False) -> None:
        """One warning per stage and reason for the drops since the last one, at most every
        ``DROP_LOG_S``: the first drop after a quiet spell is logged at once."""
        now = self._clock.monotonic()
        with self._drop_lock:
            if not self._unlogged or (not force and now - self._drops_logged_at < DROP_LOG_S):
                return
            pending, self._unlogged = self._unlogged, Counter()
            self._drops_logged_at = now
        grouped: dict[tuple[str, str], Counter[str]] = {}
        for (stage, why, sid), n in pending.items():
            grouped.setdefault((stage, why), Counter())[sid] += n
        for (stage, why), per in grouped.items():
            event(
                log,
                "drop",
                level=logging.WARNING,
                stage=stage,
                why=why,
                n=sum(per.values()),
                stations=",".join(f"{s}:{n}" for s, n in per.items()),
                next_log_in_s=DROP_LOG_S,
            )

    def child_pids(self) -> dict[str, int]:
        """The helper processes our sources run (ffmpeg, rtl_sdr), by station."""
        out = {}
        for sid, live in list(self._live.items()):
            proc = getattr(live.source, "_proc", None) or getattr(
                getattr(live.source, "_device", None), "_proc", None
            )
            pid = getattr(proc, "pid", None)
            if isinstance(pid, int):
                out[sid] = pid
        return out

    def _dropped_why_view(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        with self._drop_lock:
            for (stage, why), n in sorted(self._dropped_why.items()):
                out.setdefault(stage, {})[why] = n
        return out

    def lag(self, now: float | None = None) -> dict[str, dict[str, float | int | None]]:
        """Per station over the last ten minutes: seconds from the end of an utterance to its
        text (``text_*``) and to its translations (``translated_*``), and from when the
        segmenter handed it over to its text (``wait_*``: the queue and recognition, the part
        that grows with load; long speech waits for a pause before it is handed over, at any
        load), median and 95th percentile. Streams also lag the broadcast by their own
        buffering, which no one can measure from here."""
        now = self._clock.wall() if now is None else now
        out: dict[str, dict[str, float | int | None]] = {}
        for sid, rows in list(self._lag.items()):
            recent = [r for r in list(rows) if r[0] > now - LAG_WINDOW_S]
            text = sorted(r[1] for r in recent)
            wait = sorted(r[2] for r in recent)
            done = sorted(r[3] for r in recent if r[3] is not None)
            out[sid] = {
                "n": len(recent),
                "text_p50": _pct(text, 0.5),
                "text_p95": _pct(text, 0.95),
                "wait_p50": _pct(wait, 0.5),
                "wait_p95": _pct(wait, 0.95),
                "translated_p50": _pct(done, 0.5),
                "translated_p95": _pct(done, 0.95),
            }
        return out

    def request_translation(
        self,
        text: str,
        source: str,
        targets: list[str] | tuple[str, ...],
        callback: Callable[[dict[str, str], str | None], None],
    ) -> None:
        """Translate ``text`` ahead of the queue and call back from the translation thread.

        For alerts: detection never waits for this; delivery waits a bounded time. Calls back
        with {} when there is no translator or the queue is full.
        """
        unsafe = self._plan.mt[0].unsafe_targets if self._plan.mt else ()
        wanted = tuple(
            t
            for t in targets
            if not same_language(t, source) and not any(same_language(t, u) for u in unsafe)
        )
        if self._plan.mt is None or not wanted:
            callback({}, None)
            return
        self._start_mt()  # no station may translate, and an alert still needs the worker
        try:  # priority 0: ahead of every station (station priorities start at 1)
            self._mt_q.put_nowait(
                (0, next(self._tiebreak), TranslationJob(text, source, wanted, callback))
            )
        except queue.Full:  # only jobs in the queue, none of them station lines
            self._drop("mt", None, "full")
            callback({}, None)

    def request_llm(
        self,
        run: Callable[[Translator], None],
        name: str = "llm",
        priority: float = LLM_JOB_PRIORITY,
        station: str | None = None,
        given_up: Callable[[], None] | None = None,
        *,
        about: Iterable[str] = (),
        put_off_s: float | None = None,
        urgent: float | None = None,
        no_model: Callable[[str], None] | None = None,
    ) -> bool:
        """Queue ``run(translator)`` on the translation thread. False if there is no translator
        or its queue is full of other jobs (station lines make way for it). An LLM rule check
        (``name`` "llm-rules") that can't be queued is counted against its ``station``: it is
        a possibly missed alert. A job with ``given_up`` makes way for any other work when the
        queue is full, and is told so.

        With ``put_off_s`` and ``urgent``, the job waits at ``priority`` for at most that long
        and sorts at ``urgent`` from then on; with nothing left to wait, it is queued at
        ``urgent``, where it takes the place of a station line when the queue is full. A rule
        check that finds the queue full at its own priority is queued at ``urgent`` at once:
        it is never refused for a backlog of station lines. ``about`` names what the job is
        for (rule ids, a digest's id), for ``llm_spent``. ``no_model`` is told, with a plain
        sentence (``modelload``), when the translator couldn't be loaded for the job; an LLM
        rule check that couldn't run for that reason is counted against its station, as a
        possibly missed alert."""
        rules = name == "llm-rules"
        if self._plan.mt is None:
            if rules:
                self._drop("rules", station, "no_llm")
            return False
        self._start_mt()
        now = self._clock.wall()
        due = None if put_off_s is None or urgent is None else now + max(0.0, put_off_s)
        job = LlmJob(run, name, station, now, given_up, tuple(about), due, urgent, no_model)
        if due is not None and due <= now:
            tries = [urgent]
        elif rules and due is not None:
            tries = [priority, urgent]
        else:
            tries = [priority]
        for at in tries:
            try:
                self._mt_q.put_nowait((at, next(self._tiebreak), job))
                return True
            except queue.Full:
                continue
        if rules:
            self._drop("rules", station, "full")
        elif given_up is None:  # a job that makes way says so itself to whoever waits for it
            event(log, "drop", level=logging.WARNING, stage="mt", station=name)
        return False

    @property
    def translator_planned(self) -> bool:
        """Whether this run has a translator to ask (loaded, or loaded when first needed)."""
        return self._plan.mt is not None

    def translations_paused(self) -> bool:
        """Whether any station's translation is paused while the translator catches up
        (translate/pauses.py): what waits for it, on request, waits meanwhile."""
        return bool(self._pauses.all())

    def translate_text(
        self, translator: Translator, text: str, source: str, target: str
    ) -> tuple[str | None, str]:
        """One translation with the checks a station's line gets (translation thread, inside a
        job's ``run``): the text, or None and why there is none (translate/checks.py)."""
        return self._translate(translator, text, source, target)

    def music_heard(self) -> dict[str, float]:
        """When the gate last dropped an utterance of each station as music in this run (epoch
        seconds): a digest of a window with nothing written down says it was music."""
        return dict(self._music_at)

    def llm_waiting(self, below: float) -> bool:
        """Whether a job of priority under ``below`` waits for the translation thread: what a
        long job of lower priority gives way to (a digest's call)."""
        return any(entry[0] < below for entry in self._mt_q.snapshot())

    def llm_line(self, run: Callable[[Translator], None]) -> dict[str, Any] | None:
        """Where the queued job whose ``run`` this is stands: ``behind``, how many units of
        work go before it as things are (the one the LLM is on included), and ``kinds``, what
        they are (``work_kind``), the most frequent first. None when it isn't queued: it is
        being run, or was never queued. Lines said meanwhile still go before a digest."""
        entries = self._mt_q.snapshot()
        mine = next((e for e in entries if isinstance(e[2], LlmJob) and e[2].run is run), None)
        if mine is None:
            return None
        kinds = Counter(work_kind(e[2]) for e in entries if e[:2] < mine[:2] and e[2] is not None)
        doing = self._llm_doing
        if doing is not None:
            kinds[doing[0]] += 1
        return {"behind": sum(kinds.values()), "kinds": [k for k, _ in kinds.most_common()]}

    def llm_spent(self, last_s: float) -> dict[tuple[str, tuple[str, ...]], float]:
        """What the LLM spent the last ``last_s`` seconds on, in seconds per kind of work
        (``work_kind``) and what it was about: a station's name for its lines, the ids of the
        alert rules for a pass or a check, a digest's id."""
        now = self._clock.wall()
        out: dict[tuple[str, tuple[str, ...]], float] = {}
        for ended, seconds, kind, about in list(self._spent):
            if ended > now - last_s:
                out[kind, about] = out.get((kind, about), 0.0) + seconds
        return out

    def _did(self, kind: str, about: tuple[str, ...], since: float) -> None:
        """A unit of the LLM's work is done (translation thread)."""
        now = self._clock.wall()
        self._spent.append((now, max(0.0, now - since), kind, about))
        self._llm_doing = None
        self._llm_on = None

    def llm_loading(self) -> str | None:
        """The name of the shared language model while it is being loaded, else None: what a
        question waits for before it begins (the first one after a start, often)."""
        mt = self._plan.mt
        if mt is None or self._loading != mt[0].id:
            return None
        return mt[0].name or mt[0].id

    def stuck(self) -> dict[str, Any] | None:
        """The language model, when it has finished nothing and written no word for STUCK_S:
        stuck inside a call that can't be interrupted, so what waits for it (translations,
        questions, summaries, rules in words) waits until Wavescribe is restarted. Its ``id``,
        ``name``, ``for_s`` and ``says``, the plain sentence; None while it answers."""
        on = self._llm_on
        if on is None:
            return None
        model_id, name, began, model = on
        alive = max(began, float(getattr(model, "alive_at", 0.0) or 0.0))
        quiet = self._clock.monotonic() - alive
        if quiet < STUCK_S:
            return None
        return {
            "id": model_id,
            "name": name,
            "for_s": round(quiet),
            "says": modelload.stuck(name, quiet),
        }

    def _busy_fraction(self, stage: str, now: float, window: float = 60.0) -> float:
        return min(1.0, sum(d for t, d in list(self._busy[stage]) if t > now - window) / window)

    def _alive(self, name: str) -> bool:
        return any(t.name == name and t.is_alive() for t in list(self._threads))

    def _put_sentinel(self, q: _WorkQueue, wait: bool = True, drained: bool | None = None) -> None:
        """Tell a worker to finish: after its queued work (``drained``, by default when the
        stop drains) or at once."""
        if (self._drain if drained is None else drained) and wait:
            # The worker is consuming, so room will appear; unless a stop that doesn't drain
            # comes meanwhile and the worker ends without taking it.
            with contextlib.suppress(queue.Full):
                q.put((_STOP_DRAINED, 0, None), give_up=self._stop.is_set)
        else:
            with contextlib.suppress(queue.Full):  # a busy worker sees _stop after this item
                q.put_nowait((_STOP_NOW, 0, None))

    def _listed(self) -> list[threading.Thread]:
        with self._lock:
            return list(self._threads)

    def _spawn(self, name: str, target: Callable, *args: object) -> None:
        def guarded() -> None:
            try:
                target(*args)
            except BaseException as e:
                log.exception("worker %s crashed", name)
                self._errors.append(e)

        t = threading.Thread(target=guarded, name=name, daemon=True)
        # Started before it is listed, and both under the lock: add_station drops the threads
        # that aren't alive, and stop joins the listed ones, which one not started yet refuses.
        with self._lock:
            t.start()
            self._threads.append(t)

    def _notify(self, callback: Callable | None, *args: object) -> None:
        # Observers (views) must never take a worker down with them.
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:
            log.exception("observer %r failed", callback)

    def _failed(self, stage: str, model_id: str, work: str, error: Exception) -> None:
        """A model call raised (call this from the ``except`` block). It costs the one item,
        never the worker: a single utterance a model chokes on must not end the listening.

        ``work`` says what was being done ("station tsf", "into uk"). Failures are counted in a
        row per model and work, so a target language that never works isn't hidden by the
        ones that do.
        """
        n = self._failures[model_id, work] = self._failures.get((model_id, work), 0) + 1
        # The traceback once per run of failures, one line for each failure after it.
        fields = {
            "stage": stage,
            "model": model_id,
            "work": work,
            "in_a_row": n,
            "error": str(error)[:200],
        }
        log.error("model_call_failed", exc_info=n == 1, extra={"fields": fields})
        if n >= FAILURES_BEFORE_ERROR:
            self._model_errors[model_id] = f"failed {n} times in a row ({work}): {error}"[:300]

    def _worked(self, model_id: str, work: str) -> None:
        if self._failures.pop((model_id, work), 0) >= FAILURES_BEFORE_ERROR:
            self._model_errors.pop(model_id, None)

    # -- workers ------------------------------------------------------------------------------

    def _source_worker(self, live: _Live) -> None:
        station = live.station
        try:
            # Don't queue audio while the models are still loading (a station that is only
            # listened to needs none, and starts at once).
            while live.station.transcribe and not self.ready:
                if self._clock.sleep(0.2, self._stop) or self._errors or live.stopping:
                    return
            while not (live.stopping or self._stop.is_set()):
                started = self._clock.monotonic()
                try:
                    self._capture(live)
                    return  # the source ended: it was closed, or a file was played to its end
                except Exception as e:  # noqa: BLE001 - any source failure restarts the station after its wait
                    self._station_failed(live, e, self._clock.monotonic() - started)
                # In short steps, so that stopping the station or the pipeline stays prompt.
                while (left := live.retry_at - self._clock.monotonic()) > 0 and not live.stopping:
                    if self._clock.sleep(min(left, 0.2), self._stop):
                        break
        finally:
            with self._lock:
                if self._live.get(station.id) is live:
                    del self._live[station.id]

    def _station_failed(self, live: _Live, error: Exception, ran_s: float) -> None:
        """The station's capture raised (call this from the ``except`` block). Like a model call
        in ``_failed``, it is counted in a row and logged with its traceback once per run of
        failures; the station is tried again after a delay that doubles each time."""
        if ran_s >= RESTART_STEADY_S:
            live.backoff.worked()
        delay = live.backoff.failed()
        live.restarts += 1
        live.retry_at = self._clock.monotonic() + delay
        live.error = (str(error) or type(error).__name__)[:300]
        fields = {
            "station": live.station.id,
            "in_a_row": live.backoff.failures,
            "retry_in_s": round(delay, 1),
            "error": live.error[:200],
        }
        log.error("station_failed", exc_info=live.backoff.failures == 1, extra={"fields": fields})

    def _capture(self, live: _Live) -> None:
        """Read the station's source until it ends, cutting its audio into utterances. Each run
        makes its own VAD and gate: after a failure, the old ones may be what raised."""
        station = live.station
        gate: Gate | None = None
        live.segmenter = None
        chunks = iter(live.source)
        try:
            for chunk in chunks:
                if self._stop.is_set():
                    break
                live.error = None  # it hears audio, so it is up
                live.level = float(np.sqrt(np.mean(chunk.samples**2))) if len(chunk.samples) else 0
                self._notify(self._on_audio, station.id, chunk)
                rds = live.source.health.rds
                if rds is not live.rds:  # a new reading: what changed in it, if anything
                    live.rds = rds
                    if (change := self.rds_changes.observe(station.id, rds)) is not None:
                        self._notify(self._on_rds, change)
                if not live.station.transcribe or self._plan.vad is None:
                    if live.segmenter is not None:  # switched off: finish what was being said
                        for utt in live.segmenter.flush():
                            self._gate_and_enqueue(live, gate, utt)
                        live.segmenter = None
                    continue
                if live.segmenter is None:
                    live.segmenter = VadSegmenter(
                        station.id, self._vad_factory(self._plan.vad[1]), clock=self._clock
                    )
                    # One gate per station: LiteRT interpreters aren't thread-safe (~4 MB each).
                    if gate is None and self._plan.gate:
                        gate = self._gate_factory(self._plan.gate[1])
                if (checked := getattr(live.source, "checked", None)) is not None:
                    checked(chunk)  # a watch tells a catch nobody spoke in from one unchecked
                for utt in live.segmenter.feed(chunk):
                    self._gate_and_enqueue(live, gate, utt)
                if live.segmenter.in_speech:
                    live.last_speech_at = self._clock.wall()
            if live.segmenter is not None:
                for utt in live.segmenter.flush():
                    self._gate_and_enqueue(live, gate, utt)
        finally:
            # A source holds its ffmpeg or its dongle until its iterator is closed, and the
            # traceback of a failure would keep this frame, and so the iterator, alive.
            close = getattr(chunks, "close", None)
            if close is not None:
                close()

    def _gate_and_enqueue(self, live: _Live, gate: Gate | None, utt: Utterance) -> None:
        if gate is not None:
            t0 = time.perf_counter()
            try:
                verdict = gate.classify(utt.samples)
            except Exception as e:  # noqa: BLE001 - a gate that fails gives no verdict
                # No verdict: transcribe it. A song in the transcript costs less than lost speech.
                self._failed("gate", gate.model_id, f"station {live.station.id}", e)
                verdict = Verdict("speech", 0.0, 0.0)
            else:
                self._worked(gate.model_id, f"station {live.station.id}")
            if verdict.kind == "music":
                live.last_music_at = self._music_at[live.station.id] = self._clock.wall()
                self._music_s += utt.duration
                event(
                    log,
                    "gated",
                    station=live.station.id,
                    kind="music",
                    s=round(utt.duration, 1),
                    speech=verdict.speech,
                    music=verdict.music,
                    ms=_ms(t0),
                )
                return
            # Passes too, at debug level: what tuning the thresholds needs.
            event(
                log,
                "gated",
                level=logging.DEBUG,
                station=live.station.id,
                kind="speech",
                s=round(utt.duration, 1),
                speech=verdict.speech,
                music=verdict.music,
                ms=_ms(t0),
            )
        # Wide FM has no squelch: how hissy the utterance is says whether it was heard through
        # hiss (radio/weak.py). Measured here, once, and carried with it to the stored line,
        # whose ``utterance`` log line says it.
        if (hiss := hiss_of(live.station, utt.samples)) is not None:
            utt = replace(utt, hiss_db=hiss)
        live.last_talk_at = self._clock.wall()
        speech = getattr(live.source, "speech", None)  # a watch notes which catches had speech
        if speech is not None:
            speech(utt)
        self._enqueue_asr(live.station, utt)

    def _enqueue_asr(self, station: Station, utt: Utterance) -> None:
        try:
            self._asr_q.put_nowait((station.priority, next(self._tiebreak), (station, utt)))
        except queue.Full:
            self._drop("asr", station.id, "full")

    def _models_for(self, station: Station) -> list[tuple[ModelEntry, Path]]:
        """The speech models a station needs loaded: its own, and the Whisper that re-checks
        its lines heard in another language (asr/recheck.py), if one is installed."""
        planned = self._plan.asr.get(station.id)
        if planned is None:
            return []
        recheck = self._plan.recheck if self._on_rechecked is not None else None
        second = recheck.model_for(station, planned[0]) if recheck is not None else None
        return [planned] if second is None else [planned, second]

    def models_in_use(self) -> dict[str, list[str]]:
        """The models the running stations use now, as model id -> station ids: a station
        written down uses its speech model, the Whisper that re-checks its lines, the speech
        detector and the music filter, and its translator when it is translated. A station
        only listened to uses none; one still stopping still finishes its last words."""
        with self._lock:
            running = [live.station for live in self._live.values()]
        used: dict[str, list[str]] = {}
        for station in running:
            if not station.transcribe or self._plan.vad is None:
                continue
            models = [*self._models_for(station), self._plan.vad, self._plan.gate]
            if station.translation_targets:
                models.append(self._plan.translator_for(station))
            for model in models:
                if model is not None and station.id not in used.get(model[0].id, []):
                    used.setdefault(model[0].id, []).append(station.id)
        return used

    def _load_asr(self, loaded: dict[str, Transcriber], entry: ModelEntry, path: Path) -> None:
        """Load an ASR model (ASR thread). One that failed lately raises ``modelload.NotNow``
        until it is due again (``model_backoff``); a failure is kept there and raised."""
        if entry.id in loaded:
            self._asr_models[entry.id] = self._clock.wall()  # in use again: not idle
            return
        if self.model_backoff.wait_s(entry.id, path) is not None:
            raise modelload.NotNow(self.model_backoff.says(entry.id, path) or entry.id)
        with self._load_lock:
            self._loading = entry.id
            try:
                # MLX's cache is emptied before a load, so the load never stacks on it, and
                # after: Parakeet's weights arrive in float32 and are cast to bfloat16, and
                # what that freed stayed cached (docs/MEASUREMENTS.md).
                mlxmem.clear_cache()
                t0 = time.perf_counter()
                loaded[entry.id] = self._transcriber_factory(entry, path)
                event(log, "model_loaded", model=entry.id, ms=_ms(t0))
                mlxmem.clear_cache()
            except Exception as e:
                self._model_errors[entry.id] = str(e)[:300]
                self.model_backoff.failed(entry.id, entry.name or entry.id, e, path)
                raise
            finally:
                self._loading = None
        self._asr_models[entry.id] = self._clock.wall()
        self._model_errors.pop(entry.id, None)
        self.model_backoff.worked(entry.id)

    def _try_load_asr(self, loaded: dict[str, Transcriber], entry: ModelEntry, path: Path) -> bool:
        """``_load_asr``, and whether the model is loaded: a failure is logged (once per try,
        never once per utterance) and kept, and the run goes on without it."""
        try:
            self._load_asr(loaded, entry, path)
        except modelload.NotNow:
            return False
        except Exception:
            log.exception("loading %s failed", entry.id)
            return False
        return True

    def _unload_idle(self, loaded: dict[str, Transcriber]) -> None:
        """Free ASR models no running station uses (Whisper alone holds ~1.6 GB)."""
        if self.keep_models:
            return
        with self._lock:
            running = [live.station for live in self._live.values()]
        wanted = {entry.id for s in running for entry, _ in self._models_for(s)}
        now = self._clock.wall()
        idle = [
            m
            for m in loaded
            if m not in wanted and now - self._asr_models.get(m, 0) > ASR_IDLE_UNLOAD_S
        ]
        for model_id in idle:
            del loaded[model_id]
            self._asr_models.pop(model_id, None)
            event(log, "model_unloaded", model=model_id)
        if idle:
            _let_go()
            self.model_backoff.forget(memory_only=True)

    def _asr_worker(self) -> None:
        try:
            self._asr_work()
        finally:
            # However it ended, a crash included: the translation worker is told to finish,
            # and nothing waits for this one to be ready. A drained stop joins every worker
            # without a timeout, so it would otherwise wait forever. Unless the run is stopping
            # at once, it finishes the lines already waiting for translation first: a crash
            # here must not lose what was heard before it.
            self._asr_ready.set()
            self._put_sentinel(self._mt_q, wait=self._alive("mt"), drained=not self._stop.is_set())

    def _asr_work(self) -> None:
        # Models load in this thread (MLX arrays are thread-bound): the starting stations'
        # models now, any other when its station first needs it.
        # A station only listened to this run loads nothing, even with a model planned.
        loaded: dict[str, Transcriber] = {}
        writing = [s for s in self._stations if s.transcribe]
        for station in writing:  # one that fails is said in the status; the run goes on
            if station.id in self._plan.asr:
                self._try_load_asr(loaded, *self._plan.asr[station.id])
        if self._plan.recheck is not None and self._on_rechecked is not None:
            self._plan.recheck.preload(
                writing, self._plan.asr, lambda e, p: self._load_asr(loaded, e, p)
            )
        self._asr_ready.set()
        last_sweep = self._clock.monotonic()

        while True:
            if self._clock.monotonic() - last_sweep > 60:
                self._unload_idle(loaded)
                last_sweep = self._clock.monotonic()
            try:
                _, _, item = self._asr_q.get(timeout=60)
            except queue.Empty:
                continue
            if item is None or self._stop.is_set():
                break
            if isinstance(item, _AsrJob):
                try:
                    item.run(lambda e, p: (self._load_asr(loaded, e, p), loaded[e.id])[1])
                except Exception:
                    log.exception("ASR job failed")
                continue
            if isinstance(item, _LoadAsr):
                self._try_load_asr(loaded, item.entry, item.path)
                continue
            station, utt = item
            planned = self._plan.asr.get(station.id)
            if planned is None:  # the station was deleted while this waited
                continue
            self._asr_doing = (station.id, utt.ready_at)
            try:
                self._hear(loaded, station, utt, planned)
            finally:
                self._asr_doing = None

    def _hear(
        self,
        loaded: dict[str, Transcriber],
        station: Station,
        utt: Utterance,
        planned: tuple[ModelEntry, Path],
    ) -> None:
        """Transcribe one utterance and hand it on (ASR thread)."""
        if planned[0].id not in loaded and not self._try_load_asr(loaded, *planned):
            self._drop("asr", station.id, "no_model")  # the status says why, and when it's tried
            return
        self._asr_models[planned[0].id] = self._clock.wall()
        started = self._clock.wall()
        t0 = time.perf_counter()
        transcriber = loaded[planned[0].id]
        try:
            if station.language == AUTO:
                transcript = transcribe_any(transcriber, utt.samples, station.languages)
                # From here on, the utterance is one of a station in the language heard.
                station = replace(station, language=transcript.language)
            else:
                transcript = transcriber.transcribe(utt.samples, station.language)
            asr_ms = _ms(t0)
            check = check_transcript(transcript.text, utt.duration, station.language)
        except Exception as e:  # noqa: BLE001 - a failed transcription drops the utterance and is counted
            self._drop("asr", station.id, "failed")
            self._failed("asr", planned[0].id, f"station {station.id}", e)
            return
        self._worked(planned[0].id, f"station {station.id}")
        if check.drop:
            self._dropped["filter"] += 1
            event(
                log,
                "filtered",
                station=station.id,
                reason=check.drop,
                chars=len(transcript.text),
                s=round(utt.duration, 1),
                text=self.policies.now().logged_text(station, transcript.text, 80),
            )
            self._notify(self._on_filtered, Result(station, utt, transcript), check.drop)
            return
        weak = (WEAK,) if heard_weak(utt.hiss_db) else ()
        result = Result(station, utt, transcript, flags=(*check.flags, *weak))
        result.timings.update(
            segment_wait_ms=(utt.ready_at - utt.t_end) * 1000,
            asr_queue_ms=(started - utt.ready_at) * 1000,
            asr_ms=asr_ms,
            asr_rtf=asr_ms / (utt.duration * 1000),
        )
        result.asr_done_at, result.text_ready = self._clock.wall(), self._clock.monotonic()
        self._busy["asr"].append((result.asr_done_at, asr_ms / 1000))
        if check.flags and self._plan.recheck and self._on_rechecked:
            result.rechecking = self._plan.recheck.offer(
                result, planned[0], self.request_asr, self._rechecked, self.policies
            )
        if transcript.text:
            self._notify(self._on_transcript, result)
        if not result.rechecking:
            self._translate_or_finish(result)

    def _rechecked(self, result: Result) -> None:
        """Whisper has listened to a flagged line again (asr/recheck.py), on the ASR thread:
        its text is final, so it is judged and translated now."""
        result.rechecking = False
        self._busy["asr"].append((self._clock.wall(), result.timings.get("recheck_ms", 0.0) / 1000))
        self._notify(self._on_rechecked, result)
        self._translate_or_finish(result)

    def _translate_or_finish(self, result: Result) -> None:
        station = result.station
        translate = station.translation_targets and self._plan.translator_for(station)
        if translate and result.transcript.text:
            if self._pauses.paused(station.id):  # gave way while the translator catches up
                self._untranslated(result, "paused")
                return
            self._start_mt()
            try:
                self._mt_q.put_nowait((station.priority, next(self._tiebreak), result))
            except queue.Full:
                self._untranslated(result, "full")
        else:
            if station.translation_targets and result.transcript.text:
                self._left_out(result, station.translation_targets, NO_MODEL)
            self._finish(result)

    @staticmethod
    def _left_out(result: Result, targets: Iterable[str], why: str) -> None:
        """Mark the line's translations into ``targets`` as left out, and why (the page says
        it: a line without one never looks like one the reader overlooked)."""
        flags = result.flags
        for t in targets:
            if t not in result.translations:
                flags = (*without_flag(flags, t), left_out_flag(t, why))
        result.flags = flags

    def _load_mt(self, mt: tuple[ModelEntry, Path] | None = None) -> Translator | None:
        mt = mt or self._plan.mt
        if mt is None:
            return None
        entry, path = mt
        if self.model_backoff.wait_s(entry.id, path) is not None:
            return None  # it failed lately: tried again later, and jobs are told why meanwhile
        self._mt_loading = True  # lines wait meanwhile, but no station gives way for it
        with self._load_lock:
            self._loading = entry.id
            try:
                mlxmem.clear_cache()  # before and after, as for an ASR model
                t0 = time.perf_counter()
                translator = self._translator_factory(entry, path)
                event(log, "model_loaded", model=entry.id, ms=_ms(t0))
                mlxmem.clear_cache()
            except Exception as e:
                log.exception("loading %s failed", entry.id)
                self._model_errors[entry.id] = str(e)[:300]
                self.model_backoff.failed(entry.id, entry.name or entry.id, e, path)
                return None
            finally:
                self._loading = None
                self._mt_ready_at = self._clock.monotonic()
                self._mt_loading = False
        self._model_errors.pop(entry.id, None)
        self.model_backoff.worked(entry.id)
        if self._plan.mt is not None and entry.id == self._plan.mt[0].id:
            self._mt_model = translator.model_id
        return translator

    def lost_rule_check(self, station_id: str | None) -> None:
        """An LLM rule's check no model could take (where the assistant runs failed, and
        nothing answered for it): counted against its station, as a possibly missed alert."""
        self._drop("rules", station_id, "no_model")

    def _no_model_why(self, chosen: tuple[ModelEntry, Path] | None) -> str:
        """Why a job's translator isn't there, in plain words (``modelload``)."""
        if chosen is None:
            return "no language model is set up in this run"
        entry, path = chosen
        name = entry.name or entry.id
        return self.model_backoff.says(entry.id, path) or f"{name} couldn't be loaded"

    def _mt_worker(self) -> None:  # noqa: C901 - the translation worker's loop: load, take, translate, give way, unload
        # Load after the starting stations' ASR models, never alongside them (see _load_lock).
        while not self._asr_ready.wait(0.2):
            if self._stop.is_set() or self._errors:
                return
        # The shared translator, plus any a station chose on the page; those load when first
        # needed and are dropped after MT_IDLE_UNLOAD_S unused (each can take gigabytes).
        loaded: dict[str, Translator] = {}
        last_used: dict[str, float] = {}

        def get(mt: tuple[ModelEntry, Path] | None) -> Translator | None:
            if mt is None:
                return None
            t = loaded.get(mt[0].id)
            if t is None:
                t = self._load_mt(mt)
                if t is None:
                    return None
                loaded[mt[0].id] = t
            last_used[mt[0].id] = self._clock.wall()
            return t

        def unload_idle() -> None:
            if self.keep_models:
                return
            shared = self._plan.mt[0].id if self._plan.mt else None
            for mid in [m for m, t in last_used.items() if m != shared]:
                if self._clock.wall() - last_used[mid] > MT_IDLE_UNLOAD_S:
                    loaded.pop(mid, None)
                    last_used.pop(mid, None)
                    _let_go()
                    self.model_backoff.forget(memory_only=True)
                    event(log, "model_unloaded", model=mid)

        if any(s.translation_targets for s in self._stations):
            get(self._plan.mt)

        translator: Translator | None = None
        while True:
            # Held only for the job at hand: a model swapped or unloaded meanwhile is let go
            # before another loads, never two of them in memory at once.
            translator = None
            try:
                _, _, result = self._mt_q.get(timeout=60)
            except queue.Empty:
                unload_idle()
                continue
            if result is None or self._stop.is_set():
                break
            self._skip_stale()
            if (
                isinstance(result, Result)
                and self._clock.monotonic() - result.text_ready >= MT_STALE_S
            ):
                self._untranslated(result, "stale")
                continue
            if isinstance(result, Result) and self._pauses.paused(result.station.id):
                self._untranslated(result, "paused")  # queued just as its station gave way
                continue
            if isinstance(result, _SwapMt):
                loaded.clear()
                last_used.clear()
                self._mt_model = None
                _let_go()
                continue
            # A station line is translated as its station is now: languages removed while it
            # waited are left out, and with none left it goes on with its text alone.
            current = self._current(result.station) if isinstance(result, Result) else None
            if current is not None and not [
                t for t in current.translation_targets if t not in result.translations
            ]:
                self._finish(result)
                continue
            chosen = self._plan.mt if current is None else self._plan.translator_for(current)
            if isinstance(result, LlmJob) and result.name == "later" and result.station:
                chosen = self._plan.mt_station.get(result.station) or chosen
            translator = get(chosen)
            if translator is None:  # no translator, or it failed to load: pass work through
                if isinstance(result, TranslationJob):
                    self._notify(result.callback, {}, None)
                elif isinstance(result, LlmJob):
                    if result.name == "llm-rules":  # a possibly missed alert: counted
                        self._drop("rules", result.station, "no_model")
                    self._notify(result.no_model, self._no_model_why(chosen))
                elif isinstance(result, Result):
                    targets = current.translation_targets if current is not None else ()
                    self._left_out(result, targets, NO_MODEL if chosen is None else FAILED)
                    self._finish(result)
                continue
            began = self._clock.wall()
            about = (current.name,) if current is not None else getattr(result, "about", ())
            self._llm_doing = (work_kind(result), about)
            if chosen is not None:
                entry = chosen[0]
                self._llm_on = (
                    entry.id,
                    entry.name or entry.id,
                    self._clock.monotonic(),
                    translator,
                )
            if isinstance(result, TranslationJob):
                self._run_job(translator, result)
                self._did("alert", about, began)
                continue
            if isinstance(result, LlmJob):
                t0 = time.perf_counter()
                try:
                    result.run(translator)
                except Exception:
                    log.exception("%s job failed", result.name)
                self._busy["mt"].append((self._clock.wall(), _ms(t0) / 1000))
                self._did(work_kind(result), about, began)
                continue
            queued_ms = (self._clock.monotonic() - result.text_ready) * 1000
            t0 = time.perf_counter()
            self._mt_doing = (result.station.id, result.text_ready)
            try:
                for target in current.translation_targets:
                    if target in result.translations:  # it came with this one (another node's)
                        continue
                    text, why = self._translate(
                        translator,
                        result.transcript.text,
                        result.station.language,
                        target,
                        result.station.id,
                    )
                    # A flag of the machine the line came from is replaced by ours.
                    result.flags = without_flag(result.flags, target)
                    if text is not None:
                        result.translations[target] = text
                    else:  # the line keeps its words alone, and says why
                        result.flags = (*result.flags, left_out_flag(target, why))
            finally:
                self._mt_doing = None
                self._did("translation", about, began)
            mt_ms = _ms(t0)
            result.translations_model = translator.model_id
            result.timings.update(mt_queue_ms=queued_ms, mt_ms=mt_ms)
            self._busy["mt"].append((self._clock.wall(), mt_ms / 1000))
            self._finish(result)
            unload_idle()

    def _translate(
        self,
        translator: Translator,
        text: str,
        source: str,
        target: str,
        station_id: str | None = None,
    ) -> tuple[str | None, str]:
        """One translation, or None and why there is none: the model raised, or its reply
        wasn't a translation (the model's own remark about the text, its fixed reply for text
        it can't translate: translate/checks.py). The utterance or alert then goes on without
        this language; the model is never asked again."""
        try:
            out = translator.translate(text, source, target)
        except Exception as e:  # noqa: BLE001 - a failed translation goes on without this language
            with self._drop_lock:
                self._dropped["mt"] += 1
                self._dropped_why["mt", FAILED] += 1
            self._failed("mt", translator.model_id, f"into {target}", e)
            return None, FAILED
        self._worked(translator.model_id, f"into {target}")
        reply = check_reply(out, text)
        if reply.text is None:
            self._drop("mt", station_id, reply.why or FAILED)
            return None, reply.why or FAILED
        return reply.text, ""

    def _run_job(self, translator: Translator, job: TranslationJob) -> None:
        t0 = time.perf_counter()
        out: dict[str, str] = {}
        for target in job.targets:
            text, _ = self._translate(translator, job.text, job.source, target)
            if text is not None:
                out[target] = text
        self._busy["mt"].append((self._clock.wall(), _ms(t0) / 1000))
        event(log, "translation_job", targets=",".join(job.targets), ms=_ms(t0))
        self._notify(job.callback, out, translator.model_id)

    def _finish(self, result: Result) -> None:
        u = result.utterance
        now = self._clock.wall()
        result.timings["total_ms"] = (now - u.t_end) * 1000
        lag = self._lag.setdefault(result.station.id, deque(maxlen=500))
        text_at = result.asr_done_at or now
        lag.append(
            (
                now,
                text_at - u.t_end,
                max(0.0, text_at - u.ready_at),
                (now - u.t_end) if result.translations else None,
            )
        )
        hiss = (
            {}
            if u.hiss_db is None
            else {"hiss_db": round(u.hiss_db, 1), "weak": is_weak(result.flags)}
        )
        event(
            log,
            "utterance",
            station=result.station.id,
            seq=u.seq,
            t_start=round(u.t_start, 3),
            audio_s=round(u.duration, 2),
            asr_model=result.transcript.model,
            chars=len(result.transcript.text),
            **{k: round(v, 3 if k.endswith("rtf") else 1) for k, v in result.timings.items()},
            **hiss,
        )
        self._notify(self._on_result, result)

    def _log_health(self) -> None:
        sources = {
            sid: {
                "connected": live.source.health.connected,
                "reconnects": live.source.health.reconnects,
                **(
                    {"signal_db": round(live.source.health.signal_db, 1)}
                    if live.source.health.signal_db is not None
                    else {}
                ),
            }
            for sid, live in list(self._live.items())
        }
        usage = platform.own_usage()
        event(
            log,
            "health",
            peak_rss_mb=round(usage.peak_rss_bytes / 2**20) if usage is not None else None,
            asr_queue=self._asr_q.qsize(),
            mt_queue=self._mt_q.qsize(),
            dropped=dict(self._dropped),
            translation_paused=[p.station_id for p in self._pauses.all()],
            sources=sources,
        )


def _source_key(s: Station) -> tuple:
    """What a station listens to: when it changes, its source restarts."""
    return (s.stream, s.stream_hls, s.accept_invalid_certificate, s.sdr, s.remote, s.remote_station)


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    return round(values[min(len(values) - 1, int(q * len(values)))], 1)


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def _age(now: float, since: float | None) -> float | None:
    return None if since is None else round(max(0.0, now - since), 1)


def _state(state: str, reason: str | None) -> dict[str, str | None]:
    return {"state": state, "reason": reason}


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _span(seconds: float) -> str:
    """A wait in words: "40 s", "6 minutes", "1.5 hours"."""
    if seconds < 90:
        return f"{max(1, round(seconds))} s"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{seconds / 3600:.1f} hours"
