# SPDX-License-Identifier: Apache-2.0
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.helpers import make_tone, requires_ffmpeg
from tests.support.stream import DEAD_HOST
from wavescribe.audio import SAMPLE_RATE
from wavescribe.sources.stream import StreamSource

pytestmark = requires_ffmpeg


def test_decodes_to_16k_mono_float(tmp_path: Path) -> None:
    tone = make_tone(tmp_path / "tone.wav", 2.0)
    src = StreamSource("t", str(tone), max_reconnects=0)
    chunks = list(src)

    total = sum(len(c.samples) for c in chunks)
    assert abs(total - 2 * SAMPLE_RATE) < SAMPLE_RATE * 0.05
    assert all(c.samples.dtype == np.float32 for c in chunks)
    assert [c.discontinuity for c in chunks] == [True] + [False] * (len(chunks) - 1)
    peak = max(float(np.abs(c.samples).max()) for c in chunks)
    assert 0.05 < peak <= 1.0
    assert src.health.samples_total == total
    assert src.health.reconnects == 0


def test_reconnects_after_eof_and_marks_discontinuity(tmp_path: Path) -> None:
    tone = make_tone(tmp_path / "tone.wav", 1.0)
    src = StreamSource("t", str(tone), max_reconnects=2, backoff_initial=0)
    chunks = list(src)

    assert sum(c.discontinuity for c in chunks) == 3
    assert src.health.reconnects == 2
    assert abs(sum(len(c.samples) for c in chunks) - 3 * SAMPLE_RATE) < SAMPLE_RATE * 0.1


def test_bad_url_gives_up_after_max_reconnects(tmp_path: Path) -> None:
    src = StreamSource("t", str(tmp_path / "missing.mp3"), max_reconnects=2, backoff_initial=0)
    assert list(src) == []
    assert src.health.reconnects == 2


def test_each_failed_try_is_one_warning_that_says_why(tmp_path: Path, caplog) -> None:
    from wavescribe.sources.stream import CHECK

    src = StreamSource("t", str(tmp_path / "missing.mp3"), max_reconnects=2, backoff_initial=0)
    with caplog.at_level("DEBUG", logger="wavescribe.sources.stream"):
        assert list(src) == []
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [r.getMessage() for r in warnings] == ["source_reconnect"] * 2  # ffmpeg's: debug
    assert "No such file or directory" in warnings[0].fields["error"]
    assert "No such file or directory" in src.error and src.error.endswith(CHECK)
    assert "missing.mp3:" not in src.error  # the address isn't said again
    assert any(r.getMessage() == "ffmpeg" for r in caplog.records)


def test_stall_is_detected(tmp_path: Path) -> None:
    fifo = tmp_path / "stalled"
    os.mkfifo(fifo)
    # Hold the FIFO open for writing but never write, so ffmpeg waits for data forever.
    done = threading.Event()

    def hold_open() -> None:
        with open(fifo, "wb"):
            done.wait(10)

    threading.Thread(target=hold_open, daemon=True).start()
    src = StreamSource("t", str(fifo), stall_timeout=0.5, max_reconnects=0)
    start = time.monotonic()
    try:
        assert list(src) == []
        assert time.monotonic() - start < 5
    finally:
        done.set()


def test_close_from_another_thread_stops_iteration(tmp_path: Path) -> None:
    tone = make_tone(tmp_path / "tone.wav", 30.0)
    src = StreamSource("t", str(tone), realtime=True, backoff_initial=0)
    heard = threading.Event()
    closed_at: list[float] = []

    def close_once_heard() -> None:
        heard.wait(30)  # the first chunk, however long ffmpeg takes to start
        closed_at.append(time.monotonic())
        src.close()

    threading.Thread(target=close_once_heard, daemon=True).start()
    chunks = []
    for chunk in src:  # played at its own pace, the file would last 30 s
        chunks.append(chunk)
        heard.set()
    assert chunks and closed_at
    assert time.monotonic() - closed_at[0] < 5
    assert len(chunks) < 10


def ffmpeg_args(tmp_path: Path, url: str, **settings: object) -> list[str]:
    """The arguments ffmpeg is first run with for ``url``: a stand-in records them and ends."""
    args, fake = tmp_path / "args", tmp_path / "ffmpeg"
    args.unlink(missing_ok=True)
    fake.write_text(f'#!/bin/sh\n[ -e "{args}" ] || printf "%s\\n" "$@" > "{args}"\n')
    fake.chmod(0o755)
    for _ in StreamSource("x", url, ffmpeg=str(fake), max_reconnects=0, **settings):
        pass
    return args.read_text().splitlines()


def test_web_streams_may_only_use_web_protocols(tmp_path: Path) -> None:
    cmd = ffmpeg_args(tmp_path, "https://example.org/a.m3u8")
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "http,https,tcp,tls,crypto"
    # No TLS option: ffmpeg refuses an input when one is used by nothing (plain http).
    assert not {"-tls_verify", "-ca_file", "-verify"} & set(cmd)
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"")
    assert "-protocol_whitelist" not in ffmpeg_args(tmp_path, str(clip))
    # However a web address is written, it gets the list.
    for url in ("HTTP://example.org/a.m3u8", " http://example.org/a", "Https://example.org/a"):
        assert "-protocol_whitelist" in ffmpeg_args(tmp_path, url), url


def test_a_file_is_played_once(tmp_path: Path) -> None:
    # The end of a file is not a dropped connection: playing it again would transcribe
    # everything twice and raise its alerts again.
    tone = make_tone(tmp_path / "tone.wav", 1.0)
    src = StreamSource("t", str(tone), backoff_initial=0)
    chunks = list(src)
    assert abs(sum(len(c.samples) for c in chunks) - SAMPLE_RATE) < SAMPLE_RATE * 0.05
    assert src.health.reconnects == 0


def reconnect_delays(caplog: pytest.LogCaptureFixture) -> list[float]:
    return [r.fields["delay_s"] for r in caplog.records if r.getMessage() == "source_reconnect"]


def test_a_moment_of_audio_does_not_reset_the_backoff(tmp_path: Path, caplog) -> None:
    # A server that sends half a second and closes would otherwise be tried every second.
    tone = make_tone(tmp_path / "tone.wav", 0.5)
    src = StreamSource("t", str(tone), max_reconnects=3, backoff_initial=0.01)
    with caplog.at_level("WARNING", logger="wavescribe.sources.stream"):
        assert len(list(src)) == 4
    assert reconnect_delays(caplog) == [0.01, 0.02, 0.04]


def test_a_sustained_run_of_audio_resets_the_backoff(tmp_path: Path, caplog) -> None:
    tone = make_tone(tmp_path / "tone.wav", 31.0, rate=16_000, channels=1)
    src = StreamSource("t", str(tone), max_reconnects=2, backoff_initial=0.01)
    with caplog.at_level("WARNING", logger="wavescribe.sources.stream"):
        list(src)
    assert reconnect_delays(caplog) == [0.01, 0.01]


# Pacing: a live stream leaves the source at the pace it was spoken (sources/stream.py _Pacer).
CHUNK_S = 0.512


def simulate(arrivals: list[tuple[float, int]], until: float, step: float = 0.004):
    """Feed (time, whole chunks) arrivals to a pacer on a simulated clock: the pacer, the
    release times and the most audio held after each step from 35 s on."""
    from wavescribe.sources.stream import _Pacer

    pacer, released, held_late = _Pacer(CHUNK_S), [], 0.0
    pending, i, t = sorted(arrivals), 0, 0.0
    while t <= until:
        while i < len(pending) and pending[i][0] <= t:
            for _ in range(pending[i][1]):
                pacer.push(b"x", t)
            i += 1
        released += [t] * len(pacer.pop(t))
        if t >= 35:
            held_late = max(held_late, pacer.held_s)
        t = round(t + step, 6)
    pushed = sum(n for at, n in arrivals if at <= until)
    assert len(released) + len(pacer.queue) == pushed  # nothing dropped
    return pacer, released, held_late


def most_in_a_second(times: list[float], start: float, stop: float) -> int:
    window = [t for t in times if start <= t <= stop]
    return max((sum(1 for u in window if t <= u < t + 1.0) for t in window), default=0)


JITTER = [0.3, -0.2, 0.5, 0.0, -0.4, 0.2, 0.4, -0.3]


def test_whole_segments_leave_at_the_pace_they_were_spoken() -> None:
    # As measured on a BBC stream: three 6.4 s segments within a second or so of connecting,
    # then one segment every 6 to 7 s.
    seg = 12  # chunks (6.1 s)
    arrivals = [(0.0, seg), (0.6, seg), (1.2, seg)] + [
        (k * seg * CHUNK_S + JITTER[k % len(JITTER)], seg) for k in range(1, 30)
    ]
    pacer, out, held = simulate(arrivals, 180)
    # Real time before the first window ends, then once the excess of the connect burst is let
    # go, real time again: no bursts, never dry, and the delay stays small.
    assert abs(sum(1 for t in out if t < 29) - 29 / CHUNK_S) <= 2
    assert most_in_a_second(out, 0, 29) <= 2
    assert 8 < pacer.let_go_s < 13
    assert most_in_a_second(out, 29, 35) > 10  # let go in the first window, not a later one
    assert abs(sum(1 for t in out if 35 <= t < 175) - 140 / CHUNK_S) <= 2
    assert most_in_a_second(out, 35, 175) <= 2
    assert pacer.late_s == 0
    assert held <= 6 + seg * CHUNK_S


def test_a_burst_on_connect_does_not_stay_as_delay() -> None:
    # As measured on Icecast servers: 10 s at once on connect, then about a second at a time.
    arrivals = [(0.0, 20)] + [(k * 1.024 + JITTER[k % 8] / 2, 2) for k in range(1, 115)]
    pacer, out, held = simulate(arrivals, 120)
    assert pacer.let_go_s > 5
    assert held <= 4
    assert most_in_a_second(out, 35, 115) <= 3


def test_audio_that_comes_late_moves_the_schedule_and_its_excess_is_let_go() -> None:
    # A 10 s stall, then the missed audio at once, as a segmented stream catches up.
    steady = [(k * 1.024, 2) for k in range(0, 40)]
    after = [(50.0, 20)] + [(50 + k * 1.024, 2) for k in range(1, 70)]
    pacer, out, _ = simulate(steady + after, 120)
    assert pacer.late_s > 8
    assert most_in_a_second(out, 50, 60) <= 2  # no rush when the audio comes back
    assert pacer.let_go_s > 5  # and the 10 s it added go once a window shows they're spare
    assert max(t for t in out) > 115 and pacer.held_s <= 4


def test_a_pacer_never_holds_more_than_a_minute() -> None:
    from wavescribe.sources.stream import PACE_MAX_S, _Pacer

    pacer = _Pacer(CHUNK_S)
    for _ in range(300):  # 154 s at once: a file served over http
        pacer.push(b"x", 0.0)
    pacer.pop(0.0)
    assert pacer.held_s <= PACE_MAX_S


def test_a_web_stream_is_paced_and_nothing_is_dropped(tmp_path: Path) -> None:
    # A stand-in for ffmpeg that writes 2 s of audio at once, as one HLS segment arrives.
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\nhead -c 64000 /dev/zero\nsleep 2.2\n")
    fake.chmod(0o755)
    src = StreamSource("t", "https://example.invalid/live.m3u8", ffmpeg=str(fake), max_reconnects=0)
    times, sizes = [], []
    for chunk in src:
        times.append(time.monotonic())
        sizes.append(len(chunk.samples))
    assert sum(sizes) == 2 * SAMPLE_RATE
    # Each chunk leaves no earlier than the audio before it took to say (a chunk of leeway).
    before = np.cumsum([0, *sizes[:-1]]) / SAMPLE_RATE
    assert all(t - times[0] >= b - CHUNK_S - 0.05 for t, b in zip(times, before, strict=True))
    assert times[-1] - times[0] > 1.0


REFUSED_PROBE = (
    "[tcp @ 0x7653080080] Connection to tcp://127.0.0.1:9 failed: Connection refused\n"
    "http://127.0.0.1:9/x.mp3: Connection refused\n"
)


@pytest.mark.parametrize(
    ("stderr", "url", "said"),
    [
        (
            DEAD_HOST,
            "http://dead.invalid/live.mp3",
            "Failed to resolve hostname dead.invalid: "
            "nodename nor servname provided, or not known; check the address, the network, and "
            "whether the stream only plays in a web browser",
        ),
        (
            REFUSED_PROBE,
            "http://127.0.0.1:9/x.mp3",
            "Connection refused; check the address, the "
            "network, and whether the stream only plays in a web browser",
        ),
        (
            b"http://x.test/: Input/output error\n",
            "http://x.test/",
            "Input/output error; check "
            "the address, the network, and whether the stream only plays in a web browser",
        ),
        (
            "https://x.test/page: Invalid data found when processing input\n",
            "https://x.test/page",
            "the address answers, but not with audio: it may be a web page, not the stream itself; "
            "ffmpeg said: Invalid data found when processing input",
        ),
        # GnuTLS's words, as Homebrew's ffmpeg says them for a self-signed server
        (
            "[tls @ 0x79ce87c000] Peer certificate failed verification\n"
            "[in#0 @ 0x79cf400200] Error opening input: Input/output error\n"
            "Error opening input file https://x.test/live.mp3.\n",
            "https://x.test/live.mp3",
            "this station's address has a certificate the Mac doesn't accept, so it isn't played; "
            "it may have expired, be signed by the station itself, or be made out for another "
            "address; use the station's http:// address if it publishes one, or allow this "
            "station's certificate (accept_invalid_certificate = true, in the stations file or "
            "with an admin token through the API), knowing that anyone between this Mac and the "
            "station could then feed it other audio; ffmpeg said: Peer certificate failed "
            "verification",
        ),
        ("", "http://x.test/", ""),
    ],
)
def test_a_stream_that_will_not_open_says_why_and_what_to_check(
    stderr, url, said, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe import platform
    from wavescribe.sources.stream import ffmpeg_error

    monkeypatch.setattr(platform, "MACHINE", "Mac")  # the words as said on a Mac

    assert ffmpeg_error(stderr, url) == said


def test_a_stream_that_played_and_dropped_gives_only_ffmpegs_reason() -> None:
    from wavescribe.sources.stream import ffmpeg_error

    said = ffmpeg_error(
        ["[http @ 0x1] Stream ends prematurely at 1234, should be 99999"], opened=True
    )
    assert said == "Stream ends prematurely at 1234, should be 99999"


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9807", "untrusted"),  # Secure Transport
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9812", "untrusted"),
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9814", "expired"),
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9815", "expired"),
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9843", "wrong_name"),
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9808", "invalid"),
        (
            "[tls @ 0x1] error:0A000086:SSL routines::certificate verify failed: self-signed "
            "certificate",
            "untrusted",
        ),  # OpenSSL
        (
            "[tls @ 0x1] error:0A000086:SSL routines::certificate verify failed: certificate has "
            "expired",
            "expired",
        ),
        (
            "[tls @ 0x1] error:0A000086:SSL routines::certificate verify failed: Hostname mismatch",
            "wrong_name",
        ),
        ("[tls @ 0x1] Peer certificate failed verification", "invalid"),  # GnuTLS: no reason
        ("[tls @ 0x1] Unable to negotiate TLS/SSL session: -9806", None),  # not a certificate
        ("Error opening input files: Option not found", None),
    ],
)
def test_what_was_wrong_with_a_certificate_is_told_apart(said: str, kind: str | None) -> None:
    from wavescribe.sources.stream import certificate_problem, certificate_says, ffmpeg_error

    assert certificate_problem(said) == kind
    error = ffmpeg_error(said, "https://x.test/live.mp3")
    assert error.startswith(certificate_says(kind)) if kind else not error.startswith("this st")


def test_a_refused_certificate_calls_the_machine_what_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wavescribe import platform
    from wavescribe.sources.stream import ffmpeg_error

    monkeypatch.setattr(platform, "MACHINE", "computer")
    said = ffmpeg_error(
        "[tls @ 0x1] error:0A000086:SSL routines::certificate verify failed: certificate has "
        "expired",
        "https://x.test/live.mp3",
    )
    assert said.startswith(
        "this station's address has a certificate that has expired or isn't valid yet, so it "
        "isn't played; check the computer's date and time first; use the station's http:// "
    )
    assert "anyone between this computer and the station could then feed it" in said
    assert "Mac" not in said


def test_an_hls_stream_names_its_certificate_where_a_piece_failed_to_load() -> None:
    """ffmpeg 9 says it about a piece, then that the piece didn't load: the certificate leads."""
    from wavescribe.sources.stream import CERTIFICATE_STILL_CHECKED, certificate_says, ffmpeg_error

    stderr = (
        "[tls @ 0x1] Unable to negotiate TLS/SSL session: -9807\n"
        "    Last message repeated 5 times\n"
        "[in#0 @ 0x2] Error when loading first segment 'https://x.test/hls/seg00.ts'\n"
        "[in#0 @ 0x3] Error opening input: Invalid data found when processing input\n"
    )
    said = ffmpeg_error(stderr, "https://x.test/hls/index.m3u8")
    assert said.startswith(certificate_says("untrusted"))
    assert said.endswith("ffmpeg said: Unable to negotiate TLS/SSL session: -9807")
    # Allowed, and still refused: the allowance doesn't reach the pieces.
    still = ffmpeg_error(stderr, "https://x.test/hls/index.m3u8", allowed=True)
    assert still.startswith(CERTIFICATE_STILL_CHECKED) and "allow this" not in still


@pytest.mark.parametrize(
    ("url", "allowed", "passed"),
    [
        ("https://x.test/live.mp3", True, True),
        ("https://x.test/live.mp3", False, False),
        # It may send ffmpeg on to https; if it doesn't, the option is dropped (test_stream_tls).
        ("http://x.test/live.mp3", True, True),
        ("http://x.test/live.mp3", False, False),
    ],
)
def test_only_an_allowed_station_tells_ffmpeg_not_to_check(
    url: str, allowed: bool, passed: bool, tmp_path: Path
) -> None:
    cmd = ffmpeg_args(tmp_path, url, accept_invalid_certificate=allowed)
    assert ("-tls_verify" in cmd) is passed
    if passed:
        assert cmd[cmd.index("-tls_verify") + 1] == "0" and cmd.index("-tls_verify") < cmd.index(
            "-i"
        )
