# SPDX-License-Identifier: Apache-2.0
"""StreamSource: an internet radio stream decoded to PCM by an ffmpeg subprocess.

ffmpeg (GPL in the Homebrew build) only ever runs as a separate process connected by pipes.
We own reconnection, rather than ffmpeg's ``-reconnect`` options, so that every dropout is
visible in the logs and the health counters.
"""

from __future__ import annotations

import functools
import logging
import math
import os
import re
import select
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from typing import IO

import numpy as np

from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.log import event
from wavescribe.sources import SourceHealth

# What ffmpeg may open for a web stream. A playlist may name other protocols (file:, concat:, a
# listening socket); every ffmpeg and ffprobe run on a URL from the web gets this list.
WEB_PROTOCOLS = "http,https,tcp,tls,crypto"
_WEB = re.compile(r"\s*https?://", re.IGNORECASE)


def is_web(url: str) -> bool:
    """Whether ``url`` is a web address, which gets ``web_options``: http or https whatever the
    case of its scheme and any space before it, so that no way of writing one goes without the
    list of protocols."""
    return bool(_WEB.match(url))


def web_options(timeout_s: float) -> list[str]:
    """ffmpeg's and ffprobe's input options for a URL from the web: give up after ``timeout_s``
    without data, and open only the web protocols.

    No TLS option is passed (``-tls_verify``, ``-ca_file``): ffmpeg refuses to open an input
    when an option it was given is used by nothing, and a TLS option is used by nothing when
    the stream is plain http, or https that redirects to http ("Option tls_verify not found").
    Whether an https certificate is checked is ffmpeg's own default (``checks_certificates``):
    yes from ffmpeg 9 (the Mac app's), no before it, which Health and ``doctor`` say. The one
    exception is a station whose invalid certificate its user allowed (``StreamSource``)."""
    return ["-rw_timeout", str(int(timeout_s * 1_000_000)), "-protocol_whitelist", WEB_PROTOCOLS]


_TLS_VERIFY = re.compile(r"^\s*-tls_verify\b.*\(default (\w+)\)", re.M)


@functools.cache
def checks_certificates(ffmpeg: str = "ffmpeg") -> bool | None:
    """Whether this ffmpeg checks an https server's certificate unless told otherwise: its
    ``tls`` protocol's ``tls_verify`` default (``ffmpeg -h protocol=tls``). None when it can't
    be told (no ffmpeg, no TLS in it). Asked once per program for the process."""
    exe = shutil.which(ffmpeg)
    if exe is None:
        return None
    try:
        done = subprocess.run(
            [exe, "-hide_banner", "-h", "protocol=tls"],
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return tls_verify_default(done.stdout + done.stderr)


def tls_verify_default(help_text: str) -> bool | None:
    """``tls_verify``'s default in ``ffmpeg -h protocol=tls``'s words: "(default true)" from
    ffmpeg 9, "(from 0 to 1) (default 0)" before it. None if it isn't there."""
    m = _TLS_VERIFY.search(help_text)
    return None if m is None else m[1].lower() in ("1", "true")


log = logging.getLogger(__name__)

# What to check when a stream doesn't open. ffmpeg's own words for it are often just
# "Input/output error"; a stream that plays only in a web browser hides behind a page that hands
# its player the real address, sometimes for a while only.
CHECK = "check the address, the network, and whether the stream only plays in a web browser"
NOT_AUDIO = "the address answers, but not with audio: it may be a web page, not the stream itself"
TOOL_SAID = "ffmpeg said: "  # its own words, after a plain sentence

# A station whose https certificate isn't accepted, in a newcomer's words: what is wrong with it
# (the first clause, which the menu and the header show), then the two ways on, each one that
# exists: the page has no switch for it. Each kind is what ffmpeg's words tell apart
# (``certificate_problem``).
CERTIFICATE_SAYS = {
    "untrusted": (
        "this station's address has a certificate the Mac doesn't trust, so it isn't "
        "played; the station signed it itself, or it comes from an authority the Mac "
        "doesn't know"
    ),
    "expired": (
        "this station's address has a certificate that has expired or isn't valid yet, "
        "so it isn't played; check the Mac's date and time first"
    ),
    "wrong_name": (
        "this station's address has a certificate made out for another address, so it isn't played"
    ),
    "invalid": (
        "this station's address has a certificate the Mac doesn't accept, so it isn't "
        "played; it may have expired, be signed by the station itself, or be made out "
        "for another address"
    ),
}
CERTIFICATE_CHOICES = (
    "use the station's http:// address if it publishes one, or allow this station's "
    "certificate (accept_invalid_certificate = true, in the stations file or with an admin "
    "token through the API), knowing that anyone between this Mac and the station could then "
    "feed it other audio"
)
# Allowed, and still refused: what ffmpeg can't be told for one input. An HLS stream's pieces
# are each opened afresh, and checked whatever the playlist's connection was told; an https
# address that sends it on to plain http makes it refuse the option as used by nothing, so it
# goes without it, and the https part is checked.
CERTIFICATE_STILL_CHECKED = (
    "this station's certificate is allowed, but ffmpeg still checks it on this stream (an HLS "
    "stream's pieces, or an https address that sends it on to plain http), so it isn't played; "
    "use the station's http:// address or another address it publishes"
)
# The risk of allowing one, for whatever asks before it is allowed (the page, docs).
CERTIFICATE_RISK = (
    "Wavescribe then plays this station whatever certificate its address shows: "
    "anyone between this Mac and the station could feed it other audio, which "
    "would be written down, and could raise alerts, as the station's"
)
# ffmpeg's words for each kind. GnuTLS says only "Peer certificate failed verification"; OpenSSL
# says why ("certificate verify failed: self-signed certificate"); macOS's Secure Transport (the
# Mac app's ffmpeg) gives only its code: -9807 the chain isn't trusted (self-signed), -9808 bad,
# -9812 unknown root, -9813 no root, -9814 expired, -9815 not yet valid, -9843 made out for
# another name.
_APPLE_CERT = re.compile(r"Unable to negotiate TLS/SSL session: (-98(?:07|08|12|13|14|15|43))\b")
_CERT_KINDS = (
    ("expired", re.compile(r"^-981[45]$|\bexpired\b|\bnot yet valid\b", re.I)),
    ("wrong_name", re.compile(r"^-9843$|hostname mismatch|\bdo(?:es)?n[o']?t match\b", re.I)),
    (
        "untrusted",
        re.compile(
            r"^-98(?:07|12|13)$|self[- ]signed|unable to get local issuer|"
            r"unknown (?:ca|issuer)|untrusted",
            re.I,
        ),
    ),
)
_ONLY_FAILED = re.compile(r"^(Error opening input( files?)?( file)?\b.*|Input/output error)$")
_UNUSED_OPTION = re.compile(r"\bOption (?:\w+ )?not found\b")  # "Option tls_verify not found"
_CONTEXT = re.compile(r"^\[[^\]]* @ 0x[0-9a-f]+\]\s*")  # "[tcp @ 0x6000...]"
STDERR_LINES = 20  # kept of each ffmpeg run, for the station's error

_BYTES_PER_SAMPLE = 2  # s16le
# A connection counts as recovered once it has delivered this much audio. A server that sends
# a moment of audio and hangs up is still failing, and must keep backing off.
STEADY_AUDIO_S = 30.0

# A live stream leaves the source at the pace it was spoken. A segmented stream (HLS) arrives a
# whole segment of several seconds at a time, and both HLS and Icecast servers send 10 to 20 s at
# once on connect (measured on the world example's stations). Passed on as it came, a listener
# drops most of each burst, and seconds of speech share one time.
PACE_SLACK_S = 2.0  # audio kept in hand at its lowest, against a segment that comes late
PACE_TRIM_ABOVE_S = 6.0  # never less than this in hand for a whole window: let the excess go
PACE_WINDOW_S = 30.0  # spans a few gaps of a stream with 10 s segments
PACE_MAX_S = 60.0  # never more in hand than this (a file served over http arrives at once)
PACE_SETTLE_S = 3.0  # the burst on connect comes over a second or so: measure after it


class _Pacer:
    """Whole chunks in, released at real time. Audio that comes late moves the schedule on
    rather than coming out in a rush; audio held longer than needed (the burst on connect, a
    catch-up after a stall) is let go at once, so the delay doesn't stay. Nothing is dropped."""

    def __init__(self, chunk_s: float) -> None:
        self.chunk_s = chunk_s
        self.queue: deque[bytes] = deque()
        self.due: float | None = None  # when the next chunk leaves
        self.window_at = math.inf  # measuring the least audio in hand from then on
        self.low = math.inf  # the least audio in hand after a release, since window_at
        self.let_go_s = 0.0  # released early, all told
        self.late_s = 0.0  # schedule moved on for audio that came late, all told

    @property
    def held_s(self) -> float:
        return len(self.queue) * self.chunk_s

    def push(self, raw: bytes, now: float) -> None:
        if not self.queue and (self.due is None or now > self.due + self.chunk_s):
            if self.due is None:
                self.window_at = now + PACE_SETTLE_S
            else:
                self.late_s += now - self.due
            self.due = now  # the first audio, or audio that came late: carry on from now
        self.queue.append(raw)

    def wait(self, now: float) -> float | None:
        """Seconds until the next chunk is due; None with nothing in hand."""
        if not self.queue or self.due is None:
            return None
        return max(0.0, self.due - now)

    def pop(self, now: float) -> list[bytes]:
        """The chunks due by ``now``, plus any excess let go."""
        out = []
        while self.queue and self.due is not None and now >= self.due:
            out.append(self.queue.popleft())
            self.due += self.chunk_s
            if now >= self.window_at:
                self.low = min(self.low, self.held_s)
        n = max(0, math.ceil((self.held_s - PACE_MAX_S) / self.chunk_s - 1e-9))
        if now - self.window_at >= PACE_WINDOW_S:
            if math.isfinite(self.low) and self.low > PACE_TRIM_ABOVE_S:
                n = max(n, int((self.low - PACE_SLACK_S) / self.chunk_s))
            self.window_at, self.low = now, math.inf
        n = min(n, len(self.queue))
        for _ in range(n):
            out.append(self.queue.popleft())
        self.let_go_s += n * self.chunk_s
        return out


class StreamSource:
    def __init__(
        self,
        station_id: str,
        url: str,
        *,
        chunk_seconds: float = 0.512,
        stall_timeout: float = 20.0,
        backoff_initial: float = 1.0,
        backoff_max: float = 60.0,
        max_reconnects: int | None = None,
        realtime: bool = False,
        ffmpeg: str = "ffmpeg",
        clock: Callable[[], float] = time.time,
        accept_invalid_certificate: bool = False,
    ) -> None:
        """
        Args:
            accept_invalid_certificate: play an https address whatever its certificate (the
                station's own setting, off by default; ``-tls_verify 0`` for this ffmpeg only).
            chunk_seconds: size of each yielded chunk.
            stall_timeout: kill and reconnect if no audio arrives for this long.
            max_reconnects: give up after this many reconnects. By default a web stream is
                reconnected for ever; anything else (a file given to ``listen --source``) is
                read once, because its end is the end and not a dropped connection.
            realtime: read input at its native rate (``-re``), to replay a file as if live.
        """
        self.station_id = station_id
        self.url = url
        self._chunk_bytes = int(chunk_seconds * SAMPLE_RATE) * _BYTES_PER_SAMPLE
        self._stall_timeout = stall_timeout
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self._web = is_web(url)
        self._max_reconnects = max_reconnects if max_reconnects is not None or self._web else 0
        self._realtime = realtime
        self._ffmpeg = ffmpeg
        self._clock = clock
        # The station's own setting, and whether ffmpeg is told it (``-tls_verify 0``). ffmpeg
        # refuses the option when nothing used it (plain http, or https that sends it on to
        # plain http): it is then dropped for good, and the stream opened again at once.
        self._allowed = accept_invalid_certificate
        self._tls_option = accept_invalid_certificate and self._web
        self._unused_option = False
        self._closed = threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None
        self._health = SourceHealth()

    @property
    def health(self) -> SourceHealth:
        return self._health

    def close(self) -> None:
        self._closed.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def __iter__(self) -> Iterator[AudioChunk]:
        if shutil.which(self._ffmpeg) is None:
            from wavescribe.ready import tool_missing

            raise RuntimeError(tool_missing(self._ffmpeg, "ffmpeg"))
        failures = 0  # consecutive connections that ended without a steady run of audio
        while not self._closed.is_set():
            heard = 0  # samples from this connection
            for chunk in self._run_once():
                heard += len(chunk.samples)
                if heard >= STEADY_AUDIO_S * SAMPLE_RATE:
                    failures = 0
                yield chunk
            self._health.connected = False
            if self._closed.is_set():
                break
            if self._unused_option and self._tls_option:  # plain http: nothing to check
                self._tls_option = False
                continue
            if self._max_reconnects is not None and self._health.reconnects >= self._max_reconnects:
                break
            delay = self._delay(failures)
            failures += 1
            self._health.reconnects += 1
            self._health.retry_at = time.monotonic() + delay
            event(  # the one warning per attempt: ffmpeg's lines are in it, and at debug level
                log,
                "source_reconnect",
                level=logging.WARNING,
                station=self.station_id,
                delay_s=delay,
                reconnects=self._health.reconnects,
                error=self._health.error,
            )
            if delay and self._closed.wait(delay):
                break

    @property
    def error(self) -> str | None:
        """Why the stream is down, while it is: ffmpeg's own words for it, and what to check."""
        return self._health.error

    def _delay(self, failures: int) -> float:
        """Seconds before the next try. The exponent is capped: a station down for a day makes
        thousands of tries, and 2.0 ** 1024 overflows."""
        return min(self._backoff_max, self._backoff_initial * 2 ** min(failures, 16))

    def _command(self) -> list[str]:
        cmd = [self._ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"]
        if self._web:
            # A playlist may name other protocols (file:, concat:, a listening socket): only the
            # web ones. A local file given to `listen --source` is the user's own choice.
            cmd += web_options(self._stall_timeout)
            if self._tls_option:  # this station's own, allowed knowingly
                cmd += ["-tls_verify", "0"]
        if self._realtime:
            cmd += ["-re"]
        cmd += ["-i", self.url, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE)]
        cmd += ["-f", "s16le", "-acodec", "pcm_s16le", "pipe:1"]
        return cmd

    def _run_once(self) -> Iterator[AudioChunk]:
        """One ffmpeg process lifetime: spawn, read until EOF/stall/close, then reap."""
        proc = subprocess.Popen(
            self._command(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._proc = proc
        assert proc.stdout is not None and proc.stderr is not None
        said: deque[str] = deque(maxlen=STDERR_LINES)
        drain = threading.Thread(
            target=_drain_stderr,
            args=(proc.stderr, self.station_id, said),
            daemon=True,
            name=f"ffmpeg-stderr-{self.station_id}",
        )
        drain.start()
        event(log, "source_connect", station=self.station_id, url=self.url, pid=proc.pid)
        fd = proc.stdout.fileno()
        buf = bytearray()
        first = True
        reason = "eof"
        # A web stream is live, so it is paced; a file goes as fast as ffmpeg decodes it (or at
        # its own rate with `realtime`, which ffmpeg paces).
        pacer = _Pacer(self._chunk_bytes / _BYTES_PER_SAMPLE / SAMPLE_RATE) if self._web else None
        heard_at = time.monotonic()  # the last data from ffmpeg
        let_go = 0.0
        try:
            while not self._closed.is_set():
                if pacer is not None:
                    for raw in pacer.pop(time.monotonic()):
                        yield self._make_chunk(raw, first)
                        first = False
                    if pacer.let_go_s > let_go:
                        event(
                            log,
                            "source_pace",
                            station=self.station_id,
                            let_go_s=round(pacer.let_go_s - let_go, 1),
                            held_s=round(pacer.held_s, 1),
                            late_s=round(pacer.late_s, 1),
                        )
                        let_go = pacer.let_go_s
                now = time.monotonic()
                timeout = self._stall_timeout - (now - heard_at)
                if timeout <= 0:
                    reason = "stall"
                    break
                due = pacer.wait(now) if pacer is not None else None
                if due is not None:
                    timeout = min(timeout, due)
                ready, _, _ = select.select([fd], [], [], timeout)
                if not ready:
                    continue
                data = os.read(fd, 65536)
                if not data:
                    break
                heard_at = time.monotonic()
                buf += data
                while len(buf) >= self._chunk_bytes:
                    raw = bytes(buf[: self._chunk_bytes])
                    del buf[: self._chunk_bytes]
                    if pacer is not None:
                        pacer.push(raw, heard_at)
                    else:
                        yield self._make_chunk(raw, first)
                        first = False
            else:
                reason = "closed"
            if not self._closed.is_set():
                # The connection is over: what is in hand goes now, and the next connection
                # keeps its own time.
                for raw in pacer.queue if pacer is not None else ():
                    yield self._make_chunk(raw, first)
                    first = False
                tail = len(buf) - len(buf) % _BYTES_PER_SAMPLE
                if tail:
                    yield self._make_chunk(bytes(buf[:tail]), first)
        finally:
            if self._closed.is_set():
                reason = "closed"
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
            self._proc = None
            drain.join(timeout=2)  # ffmpeg has gone: its last words follow at once
            self._health.certificate = None
            if reason == "stall":
                self._health.error = f"no audio for {self._stall_timeout:g} s"
            elif reason == "eof":
                self._unused_option = (
                    first and self._tls_option and any(_UNUSED_OPTION.search(x) for x in said)
                )
                self._health.error = ffmpeg_error(
                    said, self.url, opened=not first, allowed=self._allowed
                ) or (
                    "the server ended the stream"
                    if proc.returncode == 0
                    else f"ffmpeg exited with {proc.returncode}"
                )
                if first:
                    self._health.certificate = certificate_problem(said)
            event(
                log,
                "source_disconnect",
                station=self.station_id,
                reason=reason,
                returncode=proc.returncode,
            )

    def _make_chunk(self, raw: bytes, first: bool) -> AudioChunk:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        now = self._clock()
        h = self._health
        h.connected = True
        h.error = h.retry_at = h.certificate = None
        h.last_data_at = now
        h.samples_total += len(samples)
        return AudioChunk(samples=samples, t_end=now, discontinuity=first)


def _drain_stderr(stream: IO[bytes], station_id: str, said: deque[str]) -> None:
    """Keeps ffmpeg from blocking on a full stderr pipe, and keeps its last lines for the
    station's error. Each line is logged at debug level: the reconnect warning carries why."""
    with stream:
        for line in stream:
            text = line.decode("utf-8", "replace").strip()
            if text:
                said.append(text)
                event(log, "ffmpeg", level=logging.DEBUG, station=station_id, stderr=text)


def _lines(stderr: str | bytes | Iterable[str], url: str = "") -> list[str]:
    """ffmpeg's lines without their "[tcp @ 0x...]", the address and the closing full stop."""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    lines = []
    for line in stderr.splitlines() if isinstance(stderr, str) else stderr:
        text = _CONTEXT.sub("", line.strip())
        if url and text.startswith(f"{url}:"):
            text = text[len(url) + 1 :].strip()
        if text:
            lines.append(text.rstrip("."))
    return lines


def _certificate_line(lines: list[str]) -> tuple[str, str] | None:
    """The last line that says a certificate wasn't accepted, with its kind (``CERTIFICATE_SAYS``).
    Any line counts, not only the last: an HLS stream says it about a piece, then that the
    piece didn't load."""
    for line in reversed(lines):
        apple = _APPLE_CERT.search(line)
        if apple is None and "certificate" not in line.lower():
            continue
        if _UNUSED_OPTION.search(line):
            continue
        told = apple[1] if apple is not None else line
        kind = next((k for k, pattern in _CERT_KINDS if pattern.search(told)), "invalid")
        return kind, line
    return None


def certificate_problem(stderr: str | bytes | Iterable[str]) -> str | None:
    """What was wrong with the certificate a failed ffmpeg run refused, from its words:
    "untrusted", "expired", "wrong_name" or "invalid" (it doesn't say which); None when no
    certificate was refused."""
    found = _certificate_line(_lines(stderr))
    return found[0] if found else None


def ffmpeg_error(
    stderr: str | bytes | Iterable[str],
    url: str = "",
    *,
    opened: bool = False,
    allowed: bool = False,
) -> str:
    """Why ffmpeg or ffprobe failed, in one line: the last line it wrote that says more than
    that the input didn't open, without its "[tcp @ 0x...]" and the address. Unless audio came
    first (``opened``), a plain sentence leads where there is one (a certificate that isn't
    accepted, with the ways on; an address that isn't audio), ffmpeg's line after it, since the
    first clause is what the menu and the header show; else what to check follows ffmpeg's line.
    ``allowed``: the station's invalid certificate was allowed, so a certificate still refused
    is one its allowance can't reach. Empty when it wrote nothing."""
    lines = _lines(stderr, url)
    if not lines:
        return ""
    said = ([x for x in lines if not _ONLY_FAILED.match(x)] or lines)[-1]
    if opened:
        return said
    if (cert := _certificate_line(lines)) is not None:
        kind, line = cert
        if allowed:
            return f"{CERTIFICATE_STILL_CHECKED}; {TOOL_SAID}{line}"
        return f"{CERTIFICATE_SAYS[kind]}; {CERTIFICATE_CHOICES}; {TOOL_SAID}{line}"
    if "Invalid data found" in said:
        return f"{NOT_AUDIO}; {TOOL_SAID}{said}"
    return f"{said}; {CHECK}"
