# SPDX-License-Identifier: Apache-2.0
"""The capture program: one sound input's sound, 16 kHz mono 16-bit PCM, on stdout.

    python -m wavescribe.platform.capture KEY NAME

It opens the input by its key, else by its name (``sound.find``), and writes until it is
stopped. It ends with ``sound.GONE`` when the input isn't there or goes away (unplugged, or it
stops sending), and says why on stderr. It runs as a program of its own (``platform.sound``):
whatever happens to it, the station that started it says so and starts it again."""

from __future__ import annotations

import array
import contextlib
import queue
import sys
import time
from collections.abc import Generator
from typing import IO, Any

from wavescribe.platform import sound

CHUNK_S = 0.1  # what each write holds
CHECK_S = 2.0  # how often it looks whether its input is still there
STALL_S = 3.0  # an input that sends nothing this long has stopped (unplugged, on some systems)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m wavescribe.platform.capture KEY NAME", file=sys.stderr)
        return 2
    key, name = args
    out = sys.stdout.buffer
    try:
        if sound.read_stand_in() is not None:
            return _stand_in(key, name, out)
        return _capture(key, name, out)
    except BrokenPipeError:  # the station stopped reading: it is stopping
        return 0
    except KeyboardInterrupt:
        return 0


def _gone(why: str) -> int:
    print(why, file=sys.stderr, flush=True)
    return sound.GONE


def _stand_in(key: str, name: str, out: IO[bytes]) -> int:
    """A stand-in input (``sound.STAND_IN``): its ``sound`` file (raw PCM as written here,
    over and over; silence without one) at ``speed`` times real time, until the stand-in file
    no longer lists it."""
    listed = sound.read_stand_in() or {}
    entry = _listed(listed, key, name)
    if entry is None:
        return _gone("the input isn't there")
    if listed.get("permission", sound.ALLOWED) == sound.REFUSED:
        print("recording isn't allowed", file=sys.stderr, flush=True)
        return sound.NOT_ALLOWED
    path, speed = entry.get("sound"), float(entry.get("speed", 1.0))
    pcm = b""
    if path:
        with open(path, "rb") as f:
            pcm = f.read()
    step = int(sound.RATE * CHUNK_S) * 2
    pcm = pcm or bytes(step)
    at, started = 0, time.monotonic()
    sent = 0
    while _listed(sound.read_stand_in() or {}, key, name) is not None:
        piece = (pcm[at:] + pcm)[:step] if at + step > len(pcm) else pcm[at : at + step]
        at = (at + step) % len(pcm)
        out.write(piece)
        out.flush()
        sent += 1
        due = started + sent * CHUNK_S / speed
        time.sleep(max(0.0, due - time.monotonic()))
    return _gone("the input was unplugged")


def _listed(stand_in: dict[str, Any], key: str, name: str) -> dict[str, Any] | None:
    there = stand_in.get("inputs", [])
    return next((i for i in there if i.get("key") == key), None) or next(
        (i for i in there if i.get("name") == name), None
    )


def _capture(key: str, name: str, out: IO[bytes]) -> int:
    """The system's input, through miniaudio."""
    import miniaudio

    def device() -> dict[str, Any] | None:
        captures = miniaudio.Devices().get_captures()
        keyed = {sound.device_key(bytes(miniaudio.ffi.buffer(d["id"]))): d for d in captures}
        return keyed.get(key) or next((d for d in captures if d["name"] == name), None)

    found = device()
    if found is None:
        return _gone("the input isn't there")
    chunks: queue.Queue[bytes] = queue.Queue(maxsize=int(10 / CHUNK_S))

    def take() -> Generator[None, bytes | array.array[int], None]:
        while True:
            samples = yield
            with contextlib.suppress(queue.Full):  # nobody reads: what comes now is let go
                chunks.put_nowait(bytes(samples))

    taker = take()
    next(taker)
    with miniaudio.CaptureDevice(
        input_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=sound.RATE,
        buffersize_msec=int(CHUNK_S * 1000),
        device_id=found["id"],
    ) as capture:
        capture.start(taker)
        heard = checked = time.monotonic()
        while True:
            try:
                data = chunks.get(timeout=CHUNK_S * 5)
            except queue.Empty:
                data = b""
            now = time.monotonic()
            if data:
                out.write(data)
                out.flush()
                heard = now
            elif now - heard > STALL_S:
                return _gone("the input stopped sending sound")
            if now - checked > CHECK_S:
                checked = now
                if device() is None:
                    return _gone("the input was unplugged")


if __name__ == "__main__":
    sys.exit(main())
