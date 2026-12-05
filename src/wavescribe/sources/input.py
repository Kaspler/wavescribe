# SPDX-License-Identifier: Apache-2.0
"""InputSource: a station heard through one of this machine's sound inputs (sound_input.py),
read from the capture program's pipe (``platform.capture``), which runs as a program of its own
(``programs.Program``): whatever happens to it, the station says why and starts it again.

It finds its input by the key last seen, else by its name, each time it starts. While the input
isn't there it says so (``UNPLUGGED``) and looks again every ``wait_s``, so plugging it back in
starts it by itself; looking asks the system for keys and names alone (``sound.find``), so a
station waiting for days costs little. While the system may not record (``MICROPHONE_REFUSED``)
it says so and asks again as often, and a no given while it runs stops it within ``CHECK_S``;
while the system asks the person (``MICROPHONE_ASK``) it starts all the same, since starting is
what makes the system ask, and says so until it is answered; unanswered after ``ask_wait_s``, it
says the question can't be shown where it runs (``MICROPHONE_UNANSWERED``), and goes on waiting
for an answer, except in the Mac app, which shows the question itself. Run as the background
service (``ready.background_service``), where no question can be shown, it starts nothing while
the system would ask: it says so at once and looks for the answer every ``wait_s``. Its level is
that of the last ``LEVEL_S`` heard (``sound_input.level_of``)."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator

import numpy as np

from wavescribe import ready, sound_input
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.log import event
from wavescribe.platform import sound
from wavescribe.programs import Program
from wavescribe.retry import Backoff
from wavescribe.sound_input import SoundInput
from wavescribe.sources.health import SourceHealth

log = logging.getLogger(__name__)

LEVEL_S = 3.0  # how loud it is: over this much of what was heard last
CHECK_S = 2.0  # how often, while it runs, it asks whether the system's answer came
STEADY_S = 30.0  # a run this long worked: the next failure waits the shortest time again
GRACE_S = 5.0  # a test waits this much longer than it listens before it gives up
# The system's question is out: it records all the same, and says so until it is answered.
ASKING = (sound_input.MICROPHONE_ASK, sound_input.MICROPHONE_UNANSWERED)
_BYTES = 2  # 16-bit samples


class InputSource:
    def __init__(
        self,
        station_id: str,
        heard_in: SoundInput,
        *,
        chunk_s: float = 0.5,
        stall_s: float = 5.0,
        wait_s: float = 5.0,
        ask_wait_s: float = sound_input.ASK_WAIT_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """
        Args:
            chunk_s: size of each chunk yielded.
            stall_s: a capture that writes nothing this long is stopped and started again.
            wait_s: how often it looks for its input again while it isn't there, or asks
                again while the system may not record.
            ask_wait_s: how long the system's question waits before it is said unanswered.
        """
        self.station_id = station_id
        self.heard_in = heard_in
        self._chunk_bytes = int(chunk_s * SAMPLE_RATE) * _BYTES
        self._stall_s, self._wait_s, self._clock = stall_s, wait_s, clock
        self._ask_wait_s, self._asked_at = ask_wait_s, 0.0
        self._closed = threading.Event()
        self._program: Program | None = None
        self._health = SourceHealth(input={"level": None, "level_db": None, "state": None})
        self._recent: deque[np.ndarray] = deque()
        self._why: str | None = None  # why it hears nothing (sound_input.STATES), if it doesn't

    @property
    def health(self) -> SourceHealth:
        return self._health

    def close(self) -> None:
        self._closed.set()
        self._stop_program()

    def _stop_program(self) -> None:
        program = self._program
        if program is not None and program.proc.poll() is None:
            program.proc.kill()

    def __iter__(self) -> Iterator[AudioChunk]:
        backoff = Backoff(1.0, 30.0)
        while not self._closed.is_set():
            found = self._ready()
            wait = self._wait_s
            if found is not None:
                heard = 0
                for chunk in self._run(found):
                    heard += len(chunk.samples)
                    if heard >= STEADY_S * SAMPLE_RATE:
                        backoff.worked()
                    yield chunk
                if self._closed.is_set():
                    break
                self._health.reconnects += 1
                if self._why is None:  # it failed: not unplugged, nor refused
                    wait = backoff.failed()
                event(
                    log,
                    "source_reconnect",
                    level=logging.WARNING,
                    station=self.station_id,
                    delay_s=wait,
                    error=self._health.error,
                )
            self._health.retry_at = time.monotonic() + wait
            if self._closed.wait(wait):
                break

    def _say(self, state: str | None, error: str | None, warning: str | None = None) -> None:
        h, self._why = self._health, state
        h.input = {**(h.input or {}), "state": state}
        h.error, h.warning = error, warning
        if error is not None:
            h.connected = False
            h.input = {**h.input, "level": None, "level_db": None}

    def _ready(self) -> sound.Input | None:
        """Its input, when it is there and the system may record; else None, said why."""
        allowed = sound.permission()
        if allowed == sound.REFUSED:
            self._say(sound_input.MICROPHONE_REFUSED, sound_input.refused_says())
            return None
        found = sound.find(self.heard_in.key, self.heard_in.device)
        if found is None:
            self._say(sound_input.UNPLUGGED, sound_input.unplugged_says(self.heard_in))
            return None
        if allowed == sound.ASK and ready.background_service():
            # Nobody can see the question here: record nothing until it is answered elsewhere.
            self._say(sound_input.MICROPHONE_UNANSWERED, None, sound_input.unanswered_says())
            return None
        if allowed == sound.ASK and self._why not in ASKING:
            self._asked_at = time.monotonic()
            self._say(sound_input.MICROPHONE_ASK, None, sound_input.ask_says())
        return found

    def _run(self, found: sound.Input) -> Iterator[AudioChunk]:
        """One run of the capture program, until it ends, stalls or the source is closed."""
        command = sound.capture_command(found.key, found.name)
        try:
            program = Program(command, keep=5, name=f"capture-{self.station_id}")
        except OSError as e:
            event(log, "source_error", level=logging.WARNING, station=self.station_id, error=str(e))
            self._say(None, sound_input.not_started_says(self.heard_in))
            return
        self._program = program
        event(log, "source_connect", station=self.station_id, input=found.name)
        buf, first = bytearray(), True
        heard_at = checked = time.monotonic()
        why = "closed"
        try:
            while not self._closed.is_set():
                data = program.read(min(self._stall_s, CHECK_S))
                now = time.monotonic()
                if data == b"":
                    why = "ended"
                    break
                if data:
                    heard_at = now
                    buf += data
                    while len(buf) >= self._chunk_bytes:
                        raw = bytes(buf[: self._chunk_bytes])
                        del buf[: self._chunk_bytes]
                        yield self._chunk(raw, first)
                        first = False
                elif now - heard_at > self._stall_s:
                    why = "stall"
                    break
                if now - checked > CHECK_S:
                    checked = now
                    self._asked_again()
        finally:
            program.close()
            self._program = None
            self._ended(why, program, found.name)

    def _asked_again(self) -> None:
        """What the system says about recording now: a no, given while it asked the person or
        later in the system's settings, stops the capture (``_ended`` says so); a yes after it
        asked clears the question."""
        allowed = sound.permission()
        if allowed == sound.REFUSED:
            self._stop_program()
        elif allowed == sound.ALLOWED and self._why in ASKING:
            self._say(None, None)
        elif (
            self._why == sound_input.MICROPHONE_ASK
            and not ready.mac_app()  # the app shows the question itself: it waits for it
            and time.monotonic() - self._asked_at > self._ask_wait_s
        ):
            said = sound_input.unanswered_says()
            self._say(sound_input.MICROPHONE_UNANSWERED, None, said)

    def _ended(self, why: str, program: Program, name: str) -> None:
        code = program.proc.returncode
        if why == "closed" or self._closed.is_set():
            return
        if code == sound.GONE:
            self._say(sound_input.UNPLUGGED, sound_input.unplugged_says(self.heard_in))
        elif code == sound.NOT_ALLOWED or sound.permission() == sound.REFUSED:
            self._say(sound_input.MICROPHONE_REFUSED, sound_input.refused_says())
        elif why == "stall":
            said = sound_input.what(self.heard_in)
            self._say(None, f"no sound from the {said} for {self._stall_s:g} s")
        else:
            self._say(None, sound_input.stopped_says(self.heard_in))
        event(
            log,
            "source_disconnect",
            station=self.station_id,
            reason=why,
            returncode=code,
            said=program.said[-1] if program.said else None,
        )

    def _chunk(self, raw: bytes, first: bool) -> AudioChunk:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        h = self._health
        if self._why not in ASKING:
            self._say(None, None)
        h.connected, h.retry_at = True, None
        h.last_data_at = self._clock()
        h.samples_total += len(samples)
        self._recent.append(samples)
        while sum(len(s) for s in self._recent) - len(self._recent[0]) >= LEVEL_S * SAMPLE_RATE:
            self._recent.popleft()
        level, db = sound_input.level_of(np.concatenate(self._recent))
        h.input = {**(h.input or {}), "level": level, "level_db": db}
        return AudioChunk(samples=samples, t_end=h.last_data_at, discontinuity=first)


def listen_to(found: sound.Input, seconds: float = sound_input.TEST_S) -> dict[str, object]:
    """``seconds`` of an input's sound, and how loud it was (``level``, ``level_db``, ``says``):
    what testing an input answers. ``heard_s`` is how much came in before it ended; ``ended``
    is the capture program's code when it ended early (``sound.GONE``, ``sound.NOT_ALLOWED``),
    else None; ``samples``, the sound itself, in memory only, for its words to be written
    down (``heard_words``) and let go."""
    want = int(seconds * SAMPLE_RATE) * _BYTES
    got = bytearray()
    with Program(sound.capture_command(found.key, found.name), keep=5) as program:
        deadline = time.monotonic() + seconds + GRACE_S
        while len(got) < want and (left := deadline - time.monotonic()) > 0:
            data = program.read(min(left, 0.5))
            if data == b"":
                break
            got += data or b""
    early = program.proc.returncode if len(got) < want else None
    kept = min(len(got), want)  # the last read can bring more than was asked for
    samples = np.frombuffer(bytes(got[: kept - kept % _BYTES]), "<i2") / 32768.0
    level, db = sound_input.level_of(samples.astype(np.float32))
    return {
        "level": level,
        "level_db": db,
        "says": sound_input.LEVEL_SAYS[level],
        "heard_s": round(len(samples) / SAMPLE_RATE, 1),
        "ended": early if early in (sound.GONE, sound.NOT_ALLOWED) else None,
        "samples": samples.astype(np.float32),
    }
