# SPDX-License-Identifier: Apache-2.0
"""Internet streams through the real ffmpeg, against servers of the test's own: plain http,
https and redirects between them open and play, and a certificate that isn't valid is refused
wherever the ffmpeg checks certificates (its own default, from version 9). Nothing in the
commands may abort an open: ffmpeg refuses an input when an option it was given is used by
nothing, as a TLS option is on plain http. Skipped without ffmpeg or openssl."""

from __future__ import annotations

import functools
import http.server
import math
import shutil
import ssl
import struct
import subprocess
import threading
import time
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.helpers import free_port, requires_ffmpeg
from tests.support.http_server import LocalHTTPServer
from wavescribe.catalog.stations import probe_stream, sample_audio
from wavescribe.sources.stream import (
    CERTIFICATE_STILL_CHECKED,
    StreamSource,
    certificate_choices,
    certificate_says,
    checks_certificates,
    ffmpeg_error,
    tls_verify_default,
)

# What the station says when its certificate isn't accepted, whichever words its ffmpeg has.
BAD_CERTIFICATE = certificate_choices()

pytestmark = [
    requires_ffmpeg,
    pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl"),
]


def tone(path: Path, seconds: float = 4.0, rate: int = 16_000) -> None:
    """A synthetic sine tone as a WAV file: never real broadcast audio."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                for i in range(int(seconds * rate))
            )
        )


@pytest.fixture(scope="module")
def web(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """An http and an https server (a self-signed certificate for 127.0.0.1) on free ports,
    each with the tone and redirects to the other."""
    d = tmp_path_factory.mktemp("web")
    tone(d / "tone.wav")
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-keyout",
            str(d / "key.pem"),
            "-out",
            str(d / "cert.pem"),
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    plain, secure = free_port(), free_port()
    to = {
        "/to-http": f"http://127.0.0.1:{plain}/tone.wav",
        "/to-https": f"https://127.0.0.1:{secure}/tone.wav",
    }

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            if self.path in to:
                self.send_response(302)
                self.send_header("Location", to[self.path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            super().do_GET()

    servers = []
    for port, secured in ((plain, False), (secure, True)):
        srv = LocalHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(d)))
        if secured:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(d / "cert.pem", d / "key.pem")
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
    yield {"http": f"http://127.0.0.1:{plain}", "https": f"https://127.0.0.1:{secure}"}
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def play(
    url: str,
    seconds: float = 1.0,
    timeout: float = 30.0,
    *,
    allowed: bool = False,
    ffmpeg: str = "ffmpeg",
    health: dict[str, object] | None = None,
) -> tuple[float, str | None]:
    """Seconds of audio the stream gave (up to ``seconds``) through StreamSource and the real
    ffmpeg, as a station gets it, and why it stopped if it didn't give them. ``allowed``: the
    station's invalid certificate is allowed; ``health`` gets its health's certificate."""
    src = StreamSource(
        "t",
        url,
        stall_timeout=10.0,
        max_reconnects=0,
        ffmpeg=ffmpeg,
        accept_invalid_certificate=allowed,
    )
    got, deadline = 0.0, time.monotonic() + timeout
    try:
        for chunk in src:
            got += chunk.duration
            if got >= seconds or time.monotonic() > deadline:
                break
    finally:
        src.close()
    if health is not None:
        health["certificate"] = src.health.certificate
    return got, src.error


@pytest.fixture(scope="module")
def checking(tmp_path_factory: pytest.TempPathFactory) -> str:
    """An ffmpeg that checks certificates unless told not to: this one where it does (ffmpeg 9
    and later), else this one told to by default, as ffmpeg 9 is: a wrapper that adds
    ``-tls_verify 1`` to an https command that gives no ``-tls_verify`` of its own (on plain
    http ffmpeg would refuse it as used by nothing)."""
    if checks_certificates():
        return "ffmpeg"
    exe, real = tmp_path_factory.mktemp("ffmpeg") / "ffmpeg", shutil.which("ffmpeg")
    exe.write_text(
        f'#!/bin/sh\ncase " $* " in *" -tls_verify "*|*" http://"*) exec {real} "$@";;'
        f'\nesac\nexec {real} -tls_verify 1 "$@"\n'
    )
    exe.chmod(0o755)
    return str(exe)


def test_plain_http_plays(web: dict[str, str]) -> None:
    got, error = play(f"{web['http']}/tone.wav")
    assert got >= 1.0, error  # cut 4 passed -tls_verify here: "Option tls_verify not found"


def test_http_redirecting_to_https_opens_as_https_does(web: dict[str, str]) -> None:
    got, error = play(f"{web['http']}/to-https")
    if checks_certificates():
        assert got == 0.0 and error and BAD_CERTIFICATE in error  # the test's own certificate
    else:
        assert got >= 1.0, error


def test_https_redirecting_to_http_plays(web: dict[str, str]) -> None:
    if checks_certificates():
        pytest.skip(
            "this ffmpeg checks certificates, and the test's own can't be trusted "
            "without changing the system's"
        )
    got, error = play(f"{web['https']}/to-http")
    assert got >= 1.0, error


def test_a_certificate_that_isnt_valid_is_refused_where_ffmpeg_checks_them(
    web: dict[str, str],
) -> None:
    verifies = checks_certificates()
    if verifies is None:
        pytest.skip("this ffmpeg can't say whether it checks certificates")
    got, error = play(f"{web['https']}/tone.wav")
    if verifies:
        assert got == 0.0 and error and BAD_CERTIFICATE in error
    else:  # an ffmpeg before 9 plays it: Health and doctor say so (no option may force it)
        assert got >= 1.0, error


def test_a_refused_certificate_says_what_is_wrong_and_the_ways_on(
    web: dict[str, str], checking: str
) -> None:
    health: dict[str, object] = {}
    got, error = play(f"{web['https']}/tone.wav", ffmpeg=checking, health=health)
    assert got == 0.0 and error
    kind = health["certificate"]  # GnuTLS doesn't say why: "invalid"
    assert kind in ("untrusted", "invalid"), error
    said = f"{certificate_says(str(kind))}; {certificate_choices()}; ffmpeg said: "
    assert error.startswith(said)


def test_a_station_whose_certificate_is_allowed_plays_and_only_it(
    web: dict[str, str], checking: str
) -> None:
    health: dict[str, object] = {}
    got, error = play(f"{web['https']}/tone.wav", allowed=True, ffmpeg=checking, health=health)
    assert got >= 1.0, error
    assert health["certificate"] is None
    got, error = play(f"{web['https']}/tone.wav", ffmpeg=checking)  # another station: refused
    assert got == 0.0 and error and BAD_CERTIFICATE in error


def test_an_allowed_station_on_plain_http_plays_whether_or_not_sent_on_to_https(
    web: dict[str, str], checking: str
) -> None:
    """ffmpeg refuses a TLS option nothing used ("Option not found"): the station opens again
    at once without it, even with no reconnects left."""
    got, error = play(f"{web['http']}/tone.wav", allowed=True, ffmpeg=checking)
    assert got >= 1.0, error
    got, error = play(f"{web['http']}/to-https", allowed=True, ffmpeg=checking)
    assert got >= 1.0, error


def test_an_allowed_https_address_sent_on_to_plain_http_says_ffmpeg_still_checks_it(
    web: dict[str, str], checking: str
) -> None:
    """Told not to check, ffmpeg refuses the option the plain http part didn't use; without it,
    it checks the https part. The station says so, and doesn't offer what it already has."""
    got, error = play(f"{web['https']}/to-http", allowed=True, ffmpeg=checking)
    assert got == 0.0 and error and error.startswith(CERTIFICATE_STILL_CHECKED), error
    assert "allow this station's certificate" not in error


def test_the_station_checks_open_plain_http(web: dict[str, str]) -> None:
    url = f"{web['http']}/tone.wav"
    assert probe_stream(url).ok
    assert len(sample_audio(url, seconds=1)) >= 16_000 * 0.9  # ffmpeg, not only ffprobe


def test_tls_verify_default_reads_both_wordings() -> None:
    assert (
        tls_verify_default(  # ffmpeg 9
            "  -tls_verify        <boolean>    ED......... "
            "Verify the peer certificate (default true)"
        )
        is True
    )
    assert (
        tls_verify_default(  # ffmpeg 7.1
            "  -tls_verify        <int>        ED......... "
            "Verify the peer certificate (from 0 to 1) (default 0)"
        )
        is False
    )
    assert tls_verify_default("Unknown protocol 'tls'.") is None


def test_macos_certificate_codes_say_the_certificate_isnt_valid() -> None:
    said = "[tls @ 0x600000a1c000] Unable to negotiate TLS/SSL session: -9807"
    # The plain words lead: the menu and the header show the first clause.
    assert ffmpeg_error(said) == (
        f"{certificate_says('untrusted')}; {certificate_choices()}; ffmpeg said: Unable to "
        "negotiate TLS/SSL session: -9807"
    )
    assert BAD_CERTIFICATE not in ffmpeg_error("Unable to negotiate TLS/SSL session: -9806")
