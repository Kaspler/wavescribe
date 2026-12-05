# SPDX-License-Identifier: Apache-2.0
"""SDR sources: an RTL-SDR read through an ``rtl_sdr`` subprocess, demodulated in numpy/scipy.

librtlsdr and its tools are GPL, so they only ever run as a separate process connected by a pipe
(the same boundary as ffmpeg). ``rtl_sdr`` writes raw 8-bit IQ to stdout; ``RtlSdrDevice`` owns
that process, restarts it with backoff when it dies or stalls (a dongle unplugged, a USB hiccup),
and hands each block of IQ to every station tuned on it. Each ``SdrChannelSource`` mixes its
station down, demodulates it (``wavescribe.dsp.wfm``) and yields 16 kHz PCM like any other
``AudioSource``.

One device serves several stations as long as they fit in its band (2.4 MS/s covers about
±1 MHz around the centre). The device runs while at least one of its stations is iterated.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import IO, Any

import numpy as np

from wavescribe import platform
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.clock import REAL, Clock, pause
from wavescribe.config import SdrDevice, SdrTuning
from wavescribe.dsp.channel import NarrowbandDemodulator, make_demod
from wavescribe.dsp.rds import RdsDecoder
from wavescribe.dsp.wfm import WfmDemodulator, iq_from_u8
from wavescribe.log import event
from wavescribe.radio.bandplan import device_gain as gain_in_use
from wavescribe.radio.bandplan import mhz_text, takes_hf
from wavescribe.radio.gain_step import GainSteps, step_below
from wavescribe.radio.tuners import (  # noqa: F401 - where every caller reads them
    HF_LINE,
    TUNER_LINE,
    forget_tuners,
    note_tuner,
    reach,
    said_whole,
    tuner_for,
    tuner_found,
    tuner_said,
)
from wavescribe.radio.words import receiver_name
from wavescribe.ready import mac_app, tool_missing
from wavescribe.retry import Backoff
from wavescribe.sources import SourceHealth

log = logging.getLogger(__name__)

LEVEL_LOG_S = 30.0  # how often each device logs its signal levels
SPECTRUM_BINS = 512  # what the page draws
SPECTRUM_FFT = 2048
SPECTRUM_EVERY_S = 0.4
LOAD_SMOOTHING = 0.2  # of each block's share in ``RtlSdrDevice.load``
STALL_S = 5.0  # a dongle that sends nothing this long is restarted
# A dongle that can't run, or stalls, is tried again at most this far apart: calm, and back soon
# after it is plugged in again or let go.
TROUBLE_RETRY_S = 10.0
STILL_S = 3600.0  # while a dongle's trouble lasts, the log says it again this often

# What keeps a dongle from sending samples (``RtlSdrDevice.trouble``).
UNPLUGGED = "unplugged"  # rtl_sdr doesn't find it
BUSY = "busy"  # another program has it open
STALLED = "stalled"  # it was open and sent nothing for STALL_S: its pipe is restarted
FAILED = "failed"  # rtl_sdr ended without samples, for another reason
CANT_RUN = (UNPLUGGED, BUSY, FAILED)  # troubles its stations can't run through

# What dongles go by: the wall clock their blocks and troubles are stamped with, the monotonic
# clock their tries are timed by, and the wait between tries. The app sets its own while it runs
# (``App.clock``), so a test's clock reaches each dongle made meanwhile.
clock: Clock = REAL


def _going_by() -> Clock:
    """The clock a dongle made now goes by (``clock``)."""
    return clock


_listeners: list[Callable[[RtlSdrDevice], None]] = []
_level_listeners: list[Callable[[RtlSdrDevice, float], None]] = []
# Those told of each step down of a gain (``on_gain_lowered``), as the level listeners are.
_lowered_listeners: list[Callable[[RtlSdrDevice, float], None]] = []  # allowed: as on_level's
# Each dongle's trouble that keeps it from running (CANT_RUN), by serial, since when: kept when
# its device is let go (``forget_device``) and cleared only when samples come, so a receiver
# that can't run never reads as free until a try has worked (``trouble_of``).
_troubles: dict[str, tuple[str, float]] = {}
_troubles_lock = threading.Lock()
# The dongles that have sent samples since the start, by serial (``has_sent``).
_sent: set[str] = set()
# The dongles the person set aside for another program, by serial (``set_aside``): never
# opened, by rtl_sdr or a scan's rtl tools, while they are.
_aside: frozenset[str] = frozenset()


def set_aside(serials: Iterable[str]) -> None:
    """The dongles set aside now (radio/keeper.py, ``Keeper.set_aside``): none is opened from
    here, and a device of one doesn't start rtl_sdr again. One still running isn't ended: the
    keeper stops what runs there, and the caller waits for it to let go (``admin.set_aside``;
    ``RtlSdrDevice.halt`` only as a last resort)."""
    global _aside
    _aside = frozenset(serials)


def clear_trouble(serial: str) -> None:
    """Forget what last kept a dongle from sending samples (``trouble_of``), as when it is
    taken back from another program: what happened while it was let go says nothing of now,
    and the next try says how it is."""
    with _troubles_lock:
        _troubles.pop(serial, None)
        _spells.pop(serial, None)


def is_set_aside(serial: str) -> bool:
    return serial in _aside


def aside_words(name: str) -> str:
    """Why a receiver set aside isn't opened, in a sentence."""
    return f"Receiver {name} is set aside: Wavescribe isn't using it."


@dataclass
class _Spell:
    """A dongle's spell of trouble as the log tells it (by serial, whichever device tries it):
    said when it starts, changes and ends (``receiver_trouble``, ``receiver_back``), and once
    every ``STILL_S`` while it lasts (``receiver_still``), never at each try."""

    trouble: str
    since: float  # wall clock
    told: float  # monotonic: when the log last said it
    tries: int = 0  # rtl_sdr runs that gave nothing since it began
    looks: int = 0  # times the USB registry said it still can't run (nothing opened)


_spells: dict[str, _Spell] = {}  # under _troubles_lock, as is:
_said_last: dict[str, frozenset[str]] = {}  # each dongle's last run's words on stderr


def trouble_of(serial: str) -> str | None:
    """What keeps a dongle from sending samples now: its device's trouble, else the one it
    last had that no try has cleared yet (a device let go keeps it). None: it works, or
    nothing has tried it."""
    with _devices_lock:
        device = _devices.get(serial)
    if device is not None and device.trouble is not None:
        return device.trouble
    with _troubles_lock:
        known = _troubles.get(serial)
    return known[0] if known else None


def has_sent(serial: str) -> bool:
    """Whether the dongle has sent samples since the start: with no trouble now
    (``trouble_of``), it runs; a USB-registry reading alone never says so."""
    with _troubles_lock:
        return serial in _sent


def note_trouble(serial: str, trouble: str, device: str | None = None) -> None:
    """Note why a dongle can't run, learnt without opening it (macOS's USB registry: it is
    gone, or another program holds it). Never clears one: only samples do. Said when it is new
    or another than before; the same again is counted, and said once every ``STILL_S``."""
    if trouble not in CANT_RUN:
        raise ValueError(trouble)
    with _troubles_lock:
        known = _troubles.get(serial)
        if known is None or known[0] != trouble:
            _troubles[serial] = (trouble, clock.monotonic())
        spell = was = _spells.get(serial)
        same = spell is not None and spell.trouble == trouble
        if not same:
            spell = _spells[serial] = _Spell(trouble, clock(), clock.monotonic())
        spell.looks += 1
    if same:
        _still(serial, device)
        return
    before = was.trouble if was is not None else known[0] if known else None
    event(
        log,
        "receiver_trouble",
        level=logging.INFO,
        **_named(serial, device),
        trouble=trouble,
        was=before,
        seen="usb",
    )


def _named(serial: str, device: str | None) -> dict[str, str]:
    """How a log line names a dongle: by its receiver's id where it is known (the log shows
    no serial then), else by its serial (which it shows masked)."""
    return {"serial": serial} if device is None else {"device": device, "serial": serial}


def _still(serial: str, device: str | None) -> None:
    """A dongle whose trouble lasts was looked at again: the log says so once every
    ``STILL_S`` (``receiver_still``: how many tries and looks since when), not at each one."""
    now = clock.monotonic()
    with _troubles_lock:
        spell = _spells.get(serial)
        if spell is None or now - spell.told < STILL_S:
            return
        spell.told = now
        said = {
            "trouble": spell.trouble,
            "tries": spell.tries,
            "looks": spell.looks,
            "since": round(spell.since, 3),
        }
    event(log, "receiver_still", **_named(serial, device), **said)


def _counted(serial: str, device: str | None, *, tried: bool) -> None:
    """One more try (an rtl_sdr run that gave nothing) or look (the registry said it still
    can't run) in a dongle's spell of trouble."""
    with _troubles_lock:
        spell = _spells.get(serial)
        if spell is not None:
            if tried:
                spell.tries += 1
            else:
                spell.looks += 1
    _still(serial, device)


def on_level(callback: Callable[[RtlSdrDevice, float], None]) -> Callable[[], None]:
    """Call ``callback(device, clipped_max)`` at the end of each of a dongle's level periods
    (``LEVEL_LOG_S``), with the largest share of its samples clipped in it, on its own thread:
    it must return at once. Returns the way to stop."""
    _level_listeners.append(callback)
    return lambda: _level_listeners.remove(callback) if callback in _level_listeners else None


def on_gain_lowered(callback: Callable[[RtlSdrDevice, float], None]) -> Callable[[], None]:
    """Call ``callback(device, gain_db)`` each time a dongle steps its gain down by itself,
    overloading through its upconverter (radio/gain_step.py), with the gain it goes down to,
    on its own thread: it must return at once. Returns the way to stop."""
    _lowered_listeners.append(callback)
    return lambda: _lowered_listeners.remove(callback) if callback in _lowered_listeners else None


def on_trouble(callback: Callable[[RtlSdrDevice], None]) -> Callable[[], None]:
    """Call ``callback(device)`` whenever a dongle's ``trouble`` changes (on its own thread:
    it must return at once). Returns the way to stop."""
    _listeners.append(callback)
    return lambda: _listeners.remove(callback) if callback in _listeners else None


class RtlSdrDevice:
    """One dongle and its ``rtl_sdr`` process, shared by the stations tuned on it."""

    def __init__(
        self,
        config: SdrDevice,
        *,
        command: str = "rtl_sdr",
        chunk_seconds: float = 0.256,
        stall_timeout: float | None = None,
        backoff_initial: float = 1.0,
        backoff_max: float = 30.0,
        clock: Clock | None = None,
        command_line: bool = False,
    ) -> None:
        """A dongle that gives nothing when first started (another program has it, it isn't
        plugged in) is tried again with backoff, as a server must. ``command_line`` is for a
        command that says itself what goes wrong (``radio watch``): such a dongle stops the
        device instead, its stations end, and ``unopened`` says what rtl_sdr said; rtl_sdr's
        words and the reconnects go to the log, not to the terminal."""
        self.config = config
        self._command = command
        self._command_line = command_line
        self._trouble_level = logging.INFO if command_line else logging.WARNING
        # Whole 16 kHz output samples per block, so every station's audio comes out in step.
        per_out = config.sample_rate // SAMPLE_RATE
        self._chunk_bytes = 2 * per_out * max(1, round(chunk_seconds * SAMPLE_RATE))
        self._stall_timeout = STALL_S if stall_timeout is None else stall_timeout
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self.clock = clock if clock is not None else _going_by()
        self._lock = threading.Lock()
        self._channels: list[SdrChannelSource] = []
        # Fed after the channels, but never what keeps the dongle on (``watch``).
        self._watchers: list[Any] = []
        self.session: Any = None  # the receiver's session (radio/receiver.py), if it has one
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None
        self.connected = False
        self.reconnects = 0
        self.heard_at: float | None = None  # when the dongle first sent anything
        self.said: deque[str] = deque(maxlen=20)  # rtl_sdr's last words on stderr, this run's
        self.unopened: str | None = None  # what rtl_sdr said when it gave up (command_line)
        self.clipped: float | None = None  # share of IQ samples at the ADC's limits (overload)
        # The share of a block's length spent handing it to everything on the dongle,
        # smoothed: near 1, the thread is falling behind the dongle.
        self.load = 0.0
        # Why rtl_sdr was stopped to start again at once, the reason its run's end gives
        # ("moved", "gain_capped", "gain_lowered"); None: not. No reconnect is counted for it.
        self._moving: str | None = None
        # The gain it stepped down to by itself, overloading through its upconverter, with the
        # settings it did so at: it holds while they do (``gain_now``), in memory only. Replaced
        # whole, under _lock; read without it. The steps' timing is its own thread's.
        self._lowered: tuple[SdrDevice, float] | None = None
        self._steps = GainSteps()
        # Why it sends no samples now (UNPLUGGED, BUSY, STALLED, FAILED), since when; None
        # while samples come. Said once when it starts and once when it ends, not at each try.
        self.trouble: str | None = None
        self.trouble_since: float | None = None
        self._cleared = False  # samples have come since it was made (a kept trouble is over)
        # The spectrum is computed only while someone looks at it (the receivers panel asks
        # again every half second), so a dongle nobody watches costs nothing extra.
        self.spectrum_wanted_until = 0.0
        self.spectrum: dict[str, object] | None = None
        self._next_spectrum = 0.0

    @property
    def available(self) -> bool:
        return shutil.which(self._command) is not None

    @property
    def lowered_db(self) -> float | None:
        """The gain it stepped down to by itself where it is tuned now (radio/gain_step.py),
        or None: it hasn't there, or it was tuned elsewhere or retuned since."""
        lowered = self._lowered
        return lowered[1] if lowered is not None and lowered[0] == self.config else None

    def gain_now(self) -> tuple[float, str | None]:
        """The gain it runs at now, and why it is lower than its own (``bandplan.device_gain``):
        a band's cap through its upconverter, or a step down while it overloaded there."""
        return gain_in_use(self.config, self.lowered_db)

    def command(self) -> list[str]:
        c = self.config
        return [
            self._command,
            "-d",
            device_arg(c.serial),
            "-f",
            str(c.center_hz),
            "-s",
            str(c.sample_rate),
            "-g",
            f"{self.gain_now()[0]:g}",
            *ppm_args(c.ppm),
            "-",
        ]

    def attach(self, channel: SdrChannelSource) -> None:
        with self._lock:
            if channel not in self._channels:
                self._channels.append(channel)
            if self._thread is None or self._stop.is_set() or not self._thread.is_alive():
                # A thread still winding down keeps its own (set) stop event; at worst the new
                # rtl_sdr finds the dongle busy for a moment and retries.
                self._stop = threading.Event()
                self._thread = threading.Thread(
                    target=self._loop,
                    args=(self._stop,),
                    daemon=True,
                    name=f"rtl_sdr-{self.config.serial}",
                )
                self._thread.start()

    def detach(self, channel: SdrChannelSource) -> None:
        with self._lock:
            if channel in self._channels:
                self._channels.remove(channel)
            if self._channels:
                return
            self._stop.set()
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def watch(self, watcher: Any) -> None:
        """Feed ``watcher`` (``_feed`` and ``_disconnected``, as a channel has them) while the
        dongle runs for its channels: it doesn't start the dongle, nor keep it on."""
        with self._lock:
            if watcher not in self._watchers:
                self._watchers.append(watcher)

    def unwatch(self, watcher: Any) -> None:
        with self._lock:
            if watcher in self._watchers:
                self._watchers.remove(watcher)

    @property
    def in_use(self) -> bool:
        """Whether anything keeps the dongle on (a station, the hand tuner, a monitor)."""
        with self._lock:
            return bool(self._channels) and not self._stop.is_set()

    def halt(self) -> None:
        """End rtl_sdr now, whatever keeps the dongle on: set aside (``set_aside``), it isn't
        started again until it is taken back. A last resort, for what still holds it once
        everything here was stopped (``admin.set_aside``)."""
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def wait_closed(self, timeout: float) -> bool:
        """Once nothing keeps it on: wait for rtl_sdr to have let the dongle go."""
        with self._lock:
            thread = self._thread if self._stop.is_set() else None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def move(self, config: SdrDevice) -> None:
        """Tune the dongle to another place or gain without letting it go: rtl_sdr starts again
        at once with ``config``, with no wait and no reconnect counted. The channels on it go
        on from the first block there (``first``); point each at its place in the new window
        (``SdrChannelSource.repoint``) before moving, so that block finds it there."""
        if config.serial != self.config.serial:
            raise ValueError(f"a move keeps the dongle: {config.serial} isn't {self.config.serial}")
        with self._lock:
            if config != self.config:  # tuned elsewhere: from its gain there, as it starts
                self._lowered = None
                self._steps = GainSteps()
            self.config = config
            self._moving = "moved"
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def _loop(self, stop: threading.Event) -> None:
        backoff = Backoff(self._backoff_initial, self._backoff_max)  # runs in a row without data
        while not stop.is_set():
            # Not started: looked at again calmly; one set aside isn't started at all.
            if is_set_aside(self.config.serial) or self._still_cant_run():
                if pause(self.clock, TROUBLE_RETRY_S, stop):
                    break
                continue
            got = self._run_once(stop)
            if got:
                backoff.worked()
            self.connected = False
            if self._moving and not stop.is_set():
                self._moving = None
                for ch in self._fed():
                    ch._disconnected(self.reconnects)  # a gap: the audio after it starts afresh
                continue
            if not stop.is_set():  # counted before the channels hear of it: a first drop is one
                self.reconnects += 1
            for ch in self._fed():
                ch._disconnected(self.reconnects)
            if stop.is_set():
                break
            if self.heard_at is None and self._command_line:
                self.unopened = "\n".join(self.said) or "it said nothing"
                event(
                    log,
                    "source_unopened",
                    device=self.config.id,
                    serial=self.config.serial,
                    said=self.unopened,
                )
                for ch in self._snapshot():  # their iterators end: their stations stop
                    ch.close()
                break
            if not got:  # counted, and said once an hour while the trouble lasts
                _counted(self.config.serial, self.config.id, tried=True)
            delay = backoff.failed()
            if self.trouble is not None:  # stalled too: tried calmly, never minutes apart
                delay = min(delay, TROUBLE_RETRY_S)
            event(
                log,
                "source_reconnect",
                # A drop of a run that sent samples is said; the tries of a spell of trouble
                # only to a debug log (``receiver_trouble`` said why, once).
                level=self._trouble_level if got else logging.DEBUG,
                device=self.config.id,
                serial=self.config.serial,
                delay_s=delay,
                reconnects=self.reconnects,
            )
            if pause(self.clock, delay, stop):
                break

    def _still_cant_run(self) -> bool:
        """Before a dongle that can't run is started again (whatever keeps it on: a station
        waiting for it, a view): whether macOS's USB registry plainly says it still can't, read
        without opening anything (radio/holders.py: no USB device has its serial, or another
        program holds it). Then rtl_sdr isn't started: the look is counted, a new verdict said
        (``_set_trouble``). Where the registry can't be read or can't tell, it is started."""
        serial = self.config.serial
        if self._command_line or trouble_of(serial) not in CANT_RUN:
            return False
        from wavescribe.radio import holders

        said = holders.plainly(serial, holders.on_usb())
        if said is None:
            return False
        self._set_trouble(said, seen="usb")
        _counted(serial, self.config.id, tried=False)
        return True

    def _snapshot(self) -> list[SdrChannelSource]:
        with self._lock:
            return list(self._channels)

    def _fed(self) -> list[Any]:
        """The channels, then the watchers."""
        with self._lock:
            return [*self._channels, *self._watchers]

    def _again_if_changed(
        self, command: list[str], proc: subprocess.Popen[bytes], why: str = "moved"
    ) -> bool:
        """Start rtl_sdr again at once, as a move does, where it would start otherwise now:
        moved while it was starting, or what the dongle said of itself on this open changed
        its gain (``why`` "gain_capped": a V4 whose tuner wasn't kept, tuned through its
        upconverter, takes the cap, ``bandplan.gain_at``; "gain_lowered": it stepped down,
        ``_step_down``). False: nothing more to wait for."""
        with self._lock:
            if self.command() != command:
                self._moving = self._moving or why  # a move meanwhile says so
                proc.kill()
        return False

    def _said_connect(self, pid: int, started: float) -> None:
        """Samples came: said once a run. Not where it is tuned: what moved it there says so
        where it may (radio/, through ``bandplan.logged_where``), knowing what for."""
        event(
            log,
            "source_connect",
            device=self.config.id,
            serial=self.config.serial,
            gain_db=self.gain_now()[0],
            ppm=self.config.ppm,
            pid=pid,
            after_ms=round((time.monotonic() - started) * 1000),  # real time
        )

    def _run_once(self, stop: threading.Event) -> bool:
        """One rtl_sdr lifetime: spawn, read until EOF/stall/stop, then reap. True if data came."""
        from wavescribe import terms

        # The last guard: no receiver opens before the terms of use were ever
        # accepted (what an older version covered carries on; terms.py).
        refusal = terms.terms_needed("receiver", carrying_on=True)
        if refusal is not None:
            event(
                log,
                "source_error",
                level=logging.ERROR,
                device=self.config.id,
                serial=self.config.serial,
                error=str(refusal),
                code="terms",
            )
            return False
        with self._lock:
            command = self.command()
            self._moving = None
        serial, config, words = self.config.serial, self.config, self.said
        # A trouble said already (by this device, or before it was let go): its words again
        # only to a debug log. Through a spell of trouble, what a try says that the last run
        # said too is only counted: a debug line.
        level = logging.DEBUG if trouble_of(serial) in CANT_RUN else self._trouble_level
        with _troubles_lock:
            troubled = self.trouble is not None or serial in _spells
            before = _said_last.get(serial, frozenset()) if troubled else frozenset()
        words.clear()
        try:
            cap = Capture(
                command,
                lambda text: _stderr_line(text, config, words, level, before),
                keep=0,
                name=f"rtl_sdr-stderr-{config.id}",
            )
        except OSError as e:
            event(
                log,
                "source_error",
                level=logging.ERROR,
                device=self.config.id,
                serial=self.config.serial,
                error=str(e),
            )
            return False
        proc = cap.proc
        with self._lock:
            self._proc = proc
        self._again_if_changed(command, proc)  # moved while it was starting
        started = time.monotonic()  # how long rtl_sdr took to start: real time
        block_s = self._chunk_bytes / 2 / self.config.sample_rate
        buf = bytearray()
        first, got, unsaid = True, False, not said_whole(serial)
        reason = "eof"
        clipped_max, next_level = 0.0, self.clock() + LEVEL_LOG_S
        try:
            while not stop.is_set():
                data = cap.read(self._stall_timeout)
                if data is None:
                    reason = "stall"
                    break
                if not data:
                    break
                buf += data
                while len(buf) >= self._chunk_bytes:
                    raw = np.frombuffer(bytes(buf[: self._chunk_bytes]), dtype=np.uint8)
                    del buf[: self._chunk_bytes]
                    clipped = float(np.count_nonzero((raw == 0) | (raw == 255))) / len(raw)
                    self.clipped = clipped
                    clipped_max = max(clipped_max, clipped)
                    if not got:  # said once samples come: a try that gives none isn't
                        self._said_connect(proc.pid, started)
                    self.connected, got = True, True
                    if unsaid and said_whole(serial):  # a V4 not kept: capped from now
                        unsaid = self._again_if_changed(command, proc, "gain_capped")
                    self._judge_gain(clipped, command, proc)
                    if self.trouble is not None or not self._cleared:
                        self._set_trouble(None)
                    iq = iq_from_u8(raw)
                    now = self.clock()
                    if self.heard_at is None:
                        self.heard_at = now
                    began = time.perf_counter()
                    for ch in self._fed():
                        try:
                            ch._feed(iq, now, first)
                        except Exception:  # one broken channel must not silence the others
                            log.exception(
                                "receiver %s: a channel failed; it is detached",
                                receiver_name(self.config.id),
                            )
                            self.unwatch(ch)
                            self.detach(ch)  # type: ignore[arg-type]
                            with contextlib.suppress(Exception):
                                ch.close()
                    first = False
                    share = (time.perf_counter() - began) / block_s
                    self.load += LOAD_SMOOTHING * (share - self.load)
                    self._spectrum_if_wanted(iq, now, clipped)
                    if now >= next_level:
                        self._log_levels(clipped_max)
                        clipped_max, next_level = 0.0, now + LEVEL_LOG_S
            else:
                reason = "closed"
        finally:
            if stop.is_set():
                reason = "closed"
            elif self._moving:
                reason = self._moving
            cap.close()  # and all it said, for ``said``
            with _troubles_lock:  # what the next try says alike is only counted
                _said_last[serial] = frozenset(self.said)
            with self._lock:
                if self._proc is proc:
                    self._proc = None
            if reason == "stall":
                self._set_trouble(STALLED)
            elif reason == "eof" and not got:
                said = "\n".join(self.said)
                self._set_trouble(BUSY if claimed(said) else UNPLUGGED if missing(said) else FAILED)
            event(
                log,
                "source_disconnect",
                # Only a run that sent samples is said to end: one that never connected, at
                # each try of a dongle that can't run, only to a debug log.
                level=logging.INFO if got else logging.DEBUG,
                device=self.config.id,
                serial=serial,
                reason=reason,
                returncode=proc.returncode,
            )
        return got

    def _set_trouble(self, trouble: str | None, seen: str | None = None) -> None:
        """Note what keeps the dongle from sending samples (None: they come again), say it
        once, and tell the listeners (``on_trouble``). ``seen="usb"``: learnt from the USB
        registry, not from what rtl_sdr said."""
        serial = self.config.serial
        first = trouble is None and not self._cleared
        if first:
            self._cleared = True  # its first samples: a trouble kept from before ends too
        elif trouble == self.trouble:
            return
        with _troubles_lock:
            kept = _troubles.pop(serial, None) if trouble is None else None
            if first:  # its first samples since the start (``has_sent``)
                _sent.add(serial)
            if trouble in CANT_RUN:
                _troubles[serial] = (trouble, self.clock.monotonic())
            spell = _spells.get(serial)
            # Said already while it was let go (the same trouble, a new try): a debug line.
            again = spell is not None and spell.trouble == trouble
            if trouble is None:
                _spells.pop(serial, None)
            elif not again:
                _spells[serial] = _Spell(trouble, self.clock(), self.clock.monotonic())
        was = self.trouble
        if trouble is None:
            was = was or (kept[0] if kept else None) or (spell.trouble if spell else None)
            if was is None:  # its first samples, and nothing kept it from them before
                return
        self.trouble = trouble
        self.trouble_since = None if trouble is None else self.clock()
        if trouble is None:
            tries = {"tries": spell.tries, "looks": spell.looks} if spell else {}
            event(log, "receiver_back", device=self.config.id, serial=serial, was=was, **tries)
        else:
            why = {"seen": seen} if seen else {"said": " / ".join(self.said) or None}
            event(
                log,
                "receiver_trouble",
                level=logging.DEBUG if again else self._trouble_level,
                device=self.config.id,
                serial=serial,
                trouble=trouble,
                **why,
            )
        for callback in list(_listeners):
            try:
                callback(self)
            except Exception:
                log.exception("a receiver's trouble listener failed")

    def _spectrum_if_wanted(self, iq: np.ndarray, now: float, clipped: float) -> None:
        """The spectrum of this block, while someone looks at it, every ``SPECTRUM_EVERY_S``."""
        if now < self.spectrum_wanted_until and now >= self._next_spectrum:
            self._next_spectrum = now + SPECTRUM_EVERY_S
            self.spectrum = spectrum(iq, self.config, now, clipped, self.gain_now()[0])

    def _judge_gain(
        self, clipped: float, command: list[str], proc: subprocess.Popen[bytes]
    ) -> None:
        """A block with ``clipped`` of its samples at the converter's limits: overloading long
        enough, a step down (``_step_down``), and rtl_sdr started again at once at the new
        gain, as a move does."""
        if self._steps.due(clipped, self.clock.monotonic()) and self._step_down(clipped):
            self._again_if_changed(command, proc, "gain_lowered")

    def _step_down(self, clipped: float) -> bool:
        """Overloading long enough (``GainSteps.due``): one step lower, where its window is
        taken in through its upconverter with no gain the person gave there and a lower step
        is left; said to the log and to the listeners (``on_gain_lowered``). Whether it
        stepped: rtl_sdr then starts again at the new gain."""
        c = self.config
        self._steps.stepped(self.clock.monotonic())  # stepped or not, judged again after a hold
        if c.hf_gain_db is not None or not takes_hf(c):
            return False
        was = self.gain_now()[0]
        lower = step_below(reach(c.serial).gains_db, was)
        if lower is None:
            return False
        with self._lock:
            self._lowered = (c, lower)
        event(
            log,
            "sdr_gain_lowered",
            device=c.id,
            serial=c.serial,
            gain_db=lower,
            was_db=was,
            clipped=round(clipped, 5),
        )
        for callback in list(_lowered_listeners):
            try:
                callback(self, lower)
            except Exception:
                log.exception("a receiver's gain listener failed")
        return True

    def _log_levels(self, clipped_max: float) -> None:
        event(
            log,
            "sdr_level",
            device=self.config.id,
            serial=self.config.serial,
            gain_db=self.gain_now()[0],
            clipped_max=round(clipped_max, 5),
            stations={
                ch.station_id: round(ch.health.signal_db, 1)
                for ch in self._snapshot()
                if ch.health.signal_db is not None
            },
        )
        for callback in list(_level_listeners):
            try:
                callback(self, clipped_max)
            except Exception:
                log.exception("a receiver's level listener failed")


def spectrum(
    iq: np.ndarray,
    config: SdrDevice,
    now: float,
    clipped: float,
    gain_db: float | None = None,
) -> dict[str, object]:
    """Power across the band the dongle sees, averaged over the block, in dB (relative to
    full scale), centre frequency in the middle: what the receivers panel's waterfall draws.
    ``gain_db``: the gain it runs at (by default as ``config`` sets it)."""
    n = SPECTRUM_FFT
    segments = max(1, min(16, len(iq) // n))
    window = np.hanning(n).astype(np.float32)
    power = np.zeros(n, dtype=np.float64)
    for k in range(segments):
        block = iq[k * n : (k + 1) * n]
        if len(block) < n:
            break
        power += np.abs(np.fft.fft(block * window)) ** 2
    power = np.fft.fftshift(power / segments) / (n * window.sum() / n) ** 2
    db = 10 * np.log10(power.reshape(SPECTRUM_BINS, -1).mean(axis=1) + 1e-12)
    return {
        "t": round(now, 2),
        "center_hz": config.center_hz,
        "sample_rate": config.sample_rate,
        "gain_db": gain_in_use(config)[0] if gain_db is None else gain_db,
        "clipped": round(clipped, 5),
        "db": [round(float(x), 1) for x in db],
    }


class SpectrumMonitor:
    """A listener with no station: keeps a dongle running so its spectrum can be watched while
    aiming the antenna or choosing a gain, before any station is started on it."""

    def __init__(self, device: RtlSdrDevice) -> None:
        self.device = device
        self.station_id = f"monitor:{device.config.id}"
        self.health = SourceHealth()

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        pass

    def _disconnected(self, reconnects: int) -> None:
        pass

    def close(self) -> None:
        self.device.detach(self)  # type: ignore[arg-type]


def ppm_args(ppm: int) -> list[str]:
    """The rtl tools' frequency correction (``rtl_sdr``, ``rtl_power``): none for 0, their
    default, so a dongle that needs no correction is started as it always was."""
    return ["-p", str(ppm)] if ppm else []


_devices: dict[str, RtlSdrDevice] = {}
_devices_lock = threading.Lock()


def find_device(serial: str) -> RtlSdrDevice | None:
    with _devices_lock:
        return _devices.get(serial)


def gain_now(c: SdrDevice) -> tuple[float, str | None]:
    """The gain a receiver tuned as ``c`` runs at, and why it is lower than its own: its open
    dongle's while it is tuned so (``RtlSdrDevice.gain_now``, a step down included), else as
    ``c`` sets it (``bandplan.device_gain``)."""
    device = find_device(c.serial)
    return device.gain_now() if device is not None and device.config == c else gain_in_use(c)


def forget_device(serial: str) -> bool:
    """Drop an idle dongle's shared device, so the next station opens it with new settings.
    False if stations still use it."""
    with _devices_lock:
        device = _devices.get(serial)
        if device is None:
            return True
        if device._snapshot():
            return False
        del _devices[serial]
        return True


def list_dongles(command: str = "rtl_test", timeout: float | None = None) -> list[dict[str, str]]:
    """RTL-SDR dongles on USB, from ``rtl_test``'s device list. It is asked for a dongle no
    serial can match, so it prints the list and opens none: a dongle in use is listed and left
    alone. [] if rtl_test isn't there. One at a time: two reading every dongle on the bus at once
    is trouble asked for. A listing that fails gives [] too, and says why to
    ``last_listing_error`` and, once for each new reason, to the log."""
    if shutil.which(command) is None:
        return []
    timeout = LISTING_TIMEOUT_S if timeout is None else timeout
    with _listing:
        late = killed = None
        try:
            done = subprocess.run(
                [command, "-d", "no-such-dongle"], capture_output=True, text=True, timeout=timeout
            )
            text = done.stderr + done.stdout
            killed = -done.returncode if done.returncode < 0 else None  # by a signal: crashed
        except subprocess.TimeoutExpired as e:
            late, text = timeout, _said(e.stderr) + _said(e.stdout)
        except OSError as e:  # there, but it can't run: not executable, not for this Mac
            text = str(e)
        dongles = parse_dongles(text)
        _noted(listing_failure(text, dongles, late=late, killed=killed, in_app=mac_app()))
    return dongles


def _said(out: str | bytes | None) -> str:
    return out.decode(errors="replace") if isinstance(out, bytes) else out or ""


LISTING_TIMEOUT_S = 3.0  # rtl_test lists at once: one that takes longer is stuck


@dataclass(frozen=True)
class ListingFailure:
    """Why rtl_test gave no listing: a plain reason for the page (``error``), and the first
    line of the tool's own output that says it (``detail``, "" when it said nothing)."""

    error: str
    detail: str


_NONE_FOUND = re.compile(r"No supported devices found")
_MISSING = re.compile(r"dyld|Library not loaded|image not found", re.I)
_NO_USB = re.compile(
    r"libusb\S*:? .*(?:error|denied|access)|LIBUSB_ERROR_|usb_open error|"
    r"device permissions",
    re.I,
)
_NOT_SAID = re.compile(r"^(?:Found \d+ device\(s\)|No matching devices found)")


def listing_failure(
    text: str,
    dongles: list[dict[str, str]],
    *,
    late: float | None = None,
    killed: int | None = None,
    in_app: bool = False,
) -> ListingFailure | None:
    """Why rtl_test's output ``text`` is no listing, or None when it is one: dongles listed, or
    its word that none is found. Asked for no dongle in particular it always exits non-zero, so
    that says nothing; ended by signal ``killed`` (a crash) it does, unless it listed dongles
    first. "None found" beside libusb's error is no listing (rtl_test counts the dongles it
    could reach), nor is a count of dongles none of whose lines could be read. A library dyld
    can't load ends it by a signal too (SIGABRT): that is said as the missing part it is."""
    no_usb = _line(text, _NO_USB)
    if dongles or (_NONE_FOUND.search(text) and not no_usb and killed is None):
        return None
    if late is not None:
        return ListingFailure(
            f"the receiver listing took longer than {late:g} seconds", _line(text)
        )
    if missing := _line(text, _MISSING):
        fix = "reinstall Wavescribe" if in_app else "the rtl-sdr library isn't installed properly"
        return ListingFailure(f"a part of the radio tools is missing; {fix}", missing)
    if killed is not None:
        try:
            name = f"{signal.Signals(killed).name} (signal {killed})"
        except ValueError:
            name = f"signal {killed}"
        said = _line(text)
        return ListingFailure(
            "the radio tool stopped unexpectedly", f"{name}: {said}"[:200] if said else name
        )
    if no_usb:
        return ListingFailure("macOS didn't let it reach USB", no_usb)
    return ListingFailure("the listing tool failed", _line(text))


def _line(text: str, pattern: re.Pattern[str] | None = None) -> str:
    """The first line of ``text`` that matches ``pattern``, or, without one, the first that says
    more than rtl_test's own headings; cut to 200 characters. "" if there is none."""
    for raw in text.splitlines():
        line = raw.strip()
        if line and (pattern.search(line) if pattern else not _NOT_SAID.match(line)):
            return line[:200]
    return ""


_failure: ListingFailure | None = None  # the last listing's, None when it worked


def _noted(failure: ListingFailure | None) -> None:
    """Keeps the last listing's failure, and logs a new reason once and the recovery once: the
    page asks every few seconds, around the clock."""
    global _failure  # allowed: the dongles are the machine's, and so is the last listing's failure
    before, _failure = _failure, failure
    if failure is not None and (before is None or before.error != failure.error):
        event(
            log,
            "sdr_listing_failed",
            level=logging.WARNING,
            reason=failure.error,
            detail=failure.detail,
        )
    elif failure is None and before is not None:
        event(log, "sdr_listing_ok")


def last_listing_error() -> dict[str, str] | None:
    """Why the last listing of the dongles failed (``{"error", "detail"}``), or None if it
    worked: what the page says in place of "no receiver is plugged in"."""
    failure = _failure
    return None if failure is None else {"error": failure.error, "detail": failure.detail}


def forget_failure() -> None:
    """Forgets why the last listing failed, without a log line: the next failure is said as
    new, and nothing is said of a recovery."""
    global _failure  # allowed: the dongles are the machine's, and so is the last listing's failure
    _failure = None


DONGLES_FOR_S = 5.0  # the page asks on every load of several screens: one listing serves them
_listed: tuple[object, float, list[dict[str, str]]] | None = None
_listing = threading.RLock()  # one rtl_test at a time, and one listing for those asking together


def recent_dongles() -> list[dict[str, Any]]:
    """``list_dongles`` for the page: the listing of the last few seconds, rather than a
    subprocess for each screen that shows receivers. A dongle plugged in shows after
    ``DONGLES_FOR_S`` at the latest. Each says whether another on USB has its serial
    (``shared``): dongles ship alike, and Wavescribe, which opens one by its serial, can't tell
    those apart."""
    global _listed  # allowed: one listing serves every screen for DONGLES_FOR_S
    listing = list_dongles  # as it is now: a test's stand-in is asked afresh
    with _listing:  # those asking while it lists get that listing, not one more rtl_test
        now = clock.monotonic()
        if _listed is None or _listed[0] is not listing or now - _listed[1] > DONGLES_FOR_S:
            _listed = (listing, now, listing())
        serials = [d["serial"] for d in _listed[2]]
        return [{**d, "shared": serials.count(d["serial"]) > 1} for d in _listed[2]]


def forget_listing() -> None:
    """Forgets the listing of the last few seconds: the next ``recent_dongles`` lists afresh."""
    global _listed  # allowed: one listing serves every screen for DONGLES_FOR_S
    with _listing:
        _listed = None


def reads_as_index(serial: str) -> bool:
    """Whether the rtl tools may read ``serial`` as a device index: they try -d as a number
    first (C strtol, base 0, so a leading 0 means octal) and use it when it is below the number
    of dongles plugged in. The factory serial 00000001 reads as index 1."""
    import re

    for pattern, base in ((r"0[0-7]*", 8), (r"0[xX][0-9a-fA-F]+", 16), (r"[1-9][0-9]*", 10)):
        if re.fullmatch(pattern, serial) and int(serial, base) < 32:
            return True
    return False


def index_only(serial: str) -> bool:
    """Whether ``serial`` is a bare device index ("0", "1", "12": no leading zeros, below 32),
    as a receiver written with the index rtl_test lists rather than its serial has. The rtl
    tools open the dongle at that place, whatever its serial, so the USB registry, which knows
    serials, can't say whether it is there."""
    import re

    return bool(re.fullmatch(r"0|[1-9][0-9]?", serial)) and int(serial) < 32


def device_arg(
    serial: str, listing: Callable[[], list[dict[str, str]]] = lambda: list_dongles()
) -> str:
    """What to pass as -d for a dongle: its serial, or its index on USB when the serial could
    be read as another dongle's index. Resolved at every start, since indices change when
    dongles are plugged in or out. A serial like that whose dongle isn't on USB while others
    are is passed so that no dongle matches it (rtl_sdr then says none is found): as it is,
    the rtl tools would open the dongle at that index, another receiver's. A bare index
    (``index_only``) is passed as it is: the dongle at that place is the one meant. Where two
    dongles have the serial, the first listed is passed, as the rtl tools pick for any other
    serial (``RadioService.shared_words`` says which receivers that leaves uncertain)."""
    if not reads_as_index(serial):
        return serial
    dongles = listing()
    found = [d["index"] for d in dongles if d["serial"] == serial]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        event(
            log,
            "sdr_serial_shared",
            level=logging.WARNING,
            serial=serial,
            dongles=len(found),
            fix="give each dongle its own serial: rtl_eeprom -s 00001234",
        )
        # The first of them, as the rtl tools take the first with a serial: passed as it is,
        # the serial would be read as an index, maybe a third dongle's, another receiver's.
        return found[0]
    if dongles and not index_only(serial):
        return f"{serial}{NOT_ON_USB}"  # no number, and longer than any serial it could match
    return serial  # none on USB: rtl_sdr says so; a bare index: that place


# Appended to a serial that reads as an index when its dongle isn't on USB: not a number, so the
# rtl tools match it against serials, and no serial is, starts or ends with it.
NOT_ON_USB = ":not-on-usb"


def parse_dongles(text: str) -> list[dict[str, str]]:
    """``rtl_test``'s device list: each dongle's index, USB maker and product strings, serial,
    and ``name``, how people write it (``display_name``)."""
    import re

    out = []
    for m in re.finditer(r"^\s*(\d+):\s+(.+?),\s+(.+?),\s+SN:\s*(\S+)\s*$", text, re.M):
        vendor, product = m.group(2), m.group(3)
        out.append(
            {
                "index": m.group(1),
                "vendor": vendor,
                "product": product,
                "serial": m.group(4),
                "name": display_name(vendor, product),
            }
        )
    return out


# The usual written form of a few makers and products, by their USB strings (lowercase, no
# spaces): the strings are what a dongle's EEPROM holds, not its name.
MAKER_NAMES = {"rtlsdrblog": "RTL-SDR Blog"}
PRODUCT_NAMES = {"rtl2838uhidir": "RTL2832U"}  # the chip, which reports this descriptor


def display_name(vendor: str, product: str) -> str:
    """A receiver's name as people write it, from its USB maker and product strings: the usual
    form for a known maker or product, and a word the maker ends with and the product starts
    with said once ("RTLSDRBlog", "Blog V4": "RTL-SDR Blog V4"), as is a maker the product
    names again. Anything else keeps its strings, spaces tidied."""
    maker, model = (" ".join((s or "").split()) for s in (vendor, product))
    maker = MAKER_NAMES.get(maker.replace(" ", "").lower(), maker)
    model = PRODUCT_NAMES.get(model.replace(" ", "").lower(), model)
    m, p = maker.split(), model.split()
    low = [w.lower() for w in m]
    if m and [w.lower() for w in p[: len(m)]] == low:
        p = p[len(m) :]  # the product names its maker again
    elif m and p and p[0].lower() == low[-1]:
        p = p[1:]
    return " ".join(m + p)


# Called with each device ``shared_device`` makes (the serve app gives it a session there).
on_new_device: Callable[[RtlSdrDevice], None] | None = None


def shared_device(config: SdrDevice, **kwargs: object) -> RtlSdrDevice:
    """The process-wide device for this dongle's serial: stations on one dongle share it."""
    if is_set_aside(config.serial):
        raise ValueError(aside_words(receiver_name(config.id)))
    with _devices_lock:
        device = _devices.get(config.serial)
        if device is None:
            device = _devices[config.serial] = RtlSdrDevice(config, **kwargs)  # type: ignore[arg-type]
            hook = on_new_device
            if hook is not None:
                try:
                    hook(device)
                except Exception:  # the stations come first: a session is an extra
                    log.exception("receiver %s: no session", receiver_name(config.id))
        elif device.config != config:
            now, asked = _setup(device.config, device.gain_now()[0]), _setup(config)
            differ = [k for k in now if now[k] != asked[k]] or list(now)
            raise ValueError(
                f"Receiver {receiver_name(config.id)} is already in use at "
                f"{', '.join(now[k] for k in differ)}: a station can't retune it to "
                f"{', '.join(asked[k] for k in differ)} while it is."
            )
        return device


def _setup(c: SdrDevice, gain_db: float | None = None) -> dict[str, str]:
    """A dongle's settings in words, for a message (its serial is in none). ``gain_db``: the
    gain it runs at, where it runs (by default as ``c`` sets it)."""
    gain = gain_in_use(c)[0] if gain_db is None else gain_db
    return {
        "centre": f"{mhz_text(c.center_hz / 1e6)} MHz",
        "gain": f"{gain:g} dB gain",
        "rate": f"{c.sample_rate / 1e6:g} MS/s",
        "ppm": f"{c.ppm} ppm",
    }


class SdrChannelSource:
    """One station on an SDR: an ``AudioSource`` fed by its device's IQ."""

    def __init__(
        self,
        station_id: str,
        tuning: SdrTuning,
        *,
        device: RtlSdrDevice | None = None,
        queue_chunks: int = 64,
    ) -> None:
        self.station_id = station_id
        self.tuning = tuning
        self._device = device or shared_device(tuning.device)
        self._rds: RdsDecoder | None = None
        self._new_demod()
        self._q: queue.Queue[AudioChunk | None] = queue.Queue(maxsize=queue_chunks)
        self._closed = threading.Event()
        self._discontinuity = True
        self._error: Exception | None = None  # what demodulating raised, on the device thread
        self._health = SourceHealth()
        self.dropped = 0  # chunks dropped because nobody read them in time

    def _new_demod(self) -> None:
        t = self.tuning
        self._demod = make_demod(
            t.device.sample_rate,
            t.freq_hz - t.device.center_hz,
            t.mode,
            deemphasis_us=t.deemphasis_us,
            channel_hz=t.channel_hz,
            squelch_db=t.squelch_db,
        )
        if isinstance(self._demod, WfmDemodulator):
            # RDS keeps decoding across gaps: the station's name doesn't change with a dropout.
            if getattr(self, "_rds", None) is None:
                self._rds = RdsDecoder()
            self._demod.on_mpx = self._rds
        else:
            self._rds = None

    @property
    def health(self) -> SourceHealth:
        return self._health

    def repoint(self, tuning: SdrTuning) -> None:
        """Hear this channel through its dongle at the dongle's next place
        (``RtlSdrDevice.move``), or another channel there: the demodulator is made afresh for
        the new offset at the first block from there, while the station's queue and pipeline
        carry on. The RDS name is kept when the frequency is the same."""
        if tuning.freq_hz != self.tuning.freq_hz:
            self._rds = None
        self.tuning = tuning

    def __iter__(self) -> Iterator[AudioChunk]:
        if not self._device.available:
            raise RuntimeError(tool_missing("rtl_sdr"))
        if self._error is not None:  # iterated again after a failure: start afresh
            self._error = None
            self._rds = None  # kept across gaps otherwise, but it may be what raised
            self._new_demod()
            self._discontinuity = True
            with contextlib.suppress(queue.Empty):
                while True:  # the end marker and the audio from before the failure
                    self._q.get_nowait()
        self._device.attach(self)
        try:
            while not self._closed.is_set() and self._error is None:
                try:
                    chunk = self._q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if chunk is None:
                    break
                yield chunk
            if self._error is not None and not self._closed.is_set():
                raise RuntimeError(f"demodulating failed: {self._error}") from self._error
        finally:
            self._device.detach(self)
            self._health.connected = False

    def close(self) -> None:
        self._closed.set()
        # If the queue is full, the iterator still sees _closed within half a second.
        with contextlib.suppress(queue.Full):
            self._q.put_nowait(None)

    # Called on the device thread.

    def _feed(self, iq: np.ndarray, t_end: float, first: bool) -> None:
        if self._closed.is_set() or self._error is not None:
            return
        if first:
            self._new_demod()  # filter state from before a gap would smear into new audio
            self._discontinuity = True
        try:
            audio = self._demod(iq)  # the RDS decoder runs in here too
        except Exception as e:  # noqa: BLE001 - raised again in the station's own thread
            # The iterator raises it in the station's own thread, so the station is restarted
            # like any failed source while the device and its other stations go on.
            self._error = e
            with contextlib.suppress(queue.Full):  # when full, the iterator sees _error itself
                self._q.put_nowait(None)
            return
        if len(audio) == 0:
            return
        h = self._health
        h.connected = True
        h.last_data_at = t_end
        h.samples_total += len(audio)
        h.signal_db = self._demod.power_db
        h.clipped = self._device.clipped
        if self._rds is not None and self._rds.info.groups:
            h.rds = self._rds.info.to_dict()
        if isinstance(self._demod, NarrowbandDemodulator):
            h.squelch_open = self._demod.open
        chunk = AudioChunk(samples=audio, t_end=t_end, discontinuity=self._discontinuity)
        self._discontinuity = False
        try:
            self._q.put_nowait(chunk)
        except queue.Full:
            # The pipeline fell behind: drop the oldest audio, keep the newest.
            with contextlib.suppress(queue.Empty):
                self._q.get_nowait()
            self.dropped += 1
            with contextlib.suppress(queue.Full):  # close() may have just taken the slot
                self._q.put_nowait(chunk)

    def _disconnected(self, reconnects: int) -> None:
        self._health.connected = False
        self._health.reconnects = reconnects
        self._discontinuity = True


class Capture:
    """A receiver program (``rtl_sdr``, ``rtl_power``) started for what it writes, the one way
    each is run. While it runs it is this process's own (``own``: ``radio.holders.own`` unless
    said). Its stdout is read with ``read``. Its stderr is read on a thread as it comes, so a
    full pipe can't stall it: each line, stripped, goes to ``on_line`` and into ``said`` (the
    last ``keep`` lines; None: all of them; 0: none, ``on_line`` keeps what it wants), on a
    thread named ``name`` (the program's name unless said: a receiver's says its id). Closing
    it, as a ``with`` block ends, kills it if it still runs, reaps it and waits for the last of
    what it said. OSError if it can't be started."""

    def __init__(
        self,
        command: list[str],
        on_line: Callable[[str], None] | None = None,
        *,
        keep: int | None = None,
        own: Callable[[subprocess.Popen[Any]], subprocess.Popen[Any]] | None = None,
        name: str | None = None,
    ) -> None:
        if own is None:
            from wavescribe.radio import holders  # here: holders imports this module

            own = holders.own
        self.proc: subprocess.Popen[bytes] = own(
            subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        )
        assert self.proc.stdout is not None and self.proc.stderr is not None
        self._pipe = platform.PipeReader(self.proc.stdout.fileno())
        self.said: deque[str] = deque(maxlen=keep)
        self._on_line = on_line
        self._reader = threading.Thread(
            target=self._read_stderr,
            args=(self.proc.stderr,),
            daemon=True,
            name=name or f"{os.path.basename(command[0])}-stderr",
        )
        self._reader.start()

    def _read_stderr(self, stream: IO[bytes]) -> None:
        with stream:
            for raw in stream:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.said.append(line)
                    if self._on_line is not None:
                        self._on_line(line)

    @property
    def text(self) -> str:
        """What it said on stderr (as ``said`` keeps it), one line after another."""
        return "\n".join(self.said)

    def read(self, timeout_s: float) -> bytes | None:
        """What it has written to stdout since, as much as is there (up to 1 MiB), waiting up
        to ``timeout_s`` for some: b"" once it has ended, None if nothing came in time."""
        return self._pipe.read(timeout_s)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        assert self.proc.stdout is not None
        self.proc.stdout.close()
        self._reader.join(2)  # the last of what it said

    def __enter__(self) -> Capture:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def claimed(text: str) -> bool:
    """Whether an rtl tool's stderr says another program has the dongle open."""
    t = text.lower()
    return "usb_claim_interface" in t or "claimed by second instance" in t


def missing(text: str) -> bool:
    """Whether an rtl tool's stderr says the dongle isn't there: none on USB, none with its
    serial, or a run that ended as one does when the dongle is pulled out."""
    t = text.lower()
    return any(
        w in t
        for w in (
            "no matching devices",
            "no supported devices",
            "cb transfer status: 5",
            "lost device",
        )
    )


def _stderr_line(
    text: str,
    config: SdrDevice,
    said: deque[str],
    trouble: int = logging.WARNING,
    before: frozenset[str] = frozenset(),
) -> None:
    # A line rtl_sdr wrote on stderr (``Capture``): into our log (what sounds like trouble at
    # ``trouble``) and into ``said``, the account of a run that gave nothing. A line the last
    # run said too (``before``: given through a spell of trouble) goes only to a debug log: a
    # try that says what the last one said is counted, not copied.
    # The first run that opens the dongle also says which tuner it has (radio/tuners.py).
    # "Tuned to 92000000 Hz." is left out of both: where a receiver is tuned may be private
    # radio, which the log never places, and only what tuned it there knows (``source_connect``).
    if text.startswith("Tuned to"):
        return
    said.append(text)
    noisy = ("error", "failed", "no matching", "no supported", "lost", "not locked", "usb_")
    level = trouble if any(w in text.lower() for w in noisy) else logging.INFO
    if text in before:
        level = logging.DEBUG
    event(log, "rtl_sdr", level=level, device=config.id, serial=config.serial, stderr=text)
    note_tuner(config.serial, text, config.id)
