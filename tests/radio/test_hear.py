# SPDX-License-Identifier: Apache-2.0
"""Hear it (trials.py): an internet address played on the page's player before anyone keeps it,
through a stand-in ffmpeg. It plays through ``/audio/<id>.pcm`` with a station's own ffmpeg
command; it stops when its listener has gone, on DELETE, on a pause and when serve stops, and
its ffmpeg with it; two run at once at most; an address that doesn't play says why in the words
Check gives; nothing of it is kept, it is no station, and other devices never get it."""

from __future__ import annotations

import http.client
import json
import logging
import os
import time
from pathlib import Path

import numpy as np
import pytest

from tests.helpers import free_port, requires_ffmpeg
from tests.pipeline.test_stream_source import DEAD_HOST
from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe import trials
from wavescribe.audio import SAMPLE_RATE
from wavescribe.catalog.stations import probe_stream
from wavescribe.sources.stream import StreamSource

URL = "/api/v1/hear"
ADDRESS = "https://radio.example.test/live.mp3"
TONE_HZ = 440
CHUNK_BYTES = 16384  # one 0.512 s chunk of s16le at 16 kHz


def script(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def playing(tmp_path: Path, seconds: float = 30.0) -> Path:
    """A stand-in for ffmpeg that keeps the arguments it was given, writes ``seconds`` of a
    tone as ffmpeg's PCM at once (as a stream's burst on connect comes), then waits."""
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    tone = (0.5 * np.sin(2 * np.pi * TONE_HZ * t) * 32767).astype("<i2")
    (tmp_path / "tone.raw").write_bytes(tone.tobytes())
    return script(
        tmp_path / "ffmpeg",
        f'printf "%s\\n" "$@" > "{tmp_path}/argv"\ncat "{tmp_path}/tone.raw"\nexec sleep 60',
    )


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    r.app.trials.ffmpeg = str(playing(tmp_path))
    yield r
    r.close()


def hear(r: Running, url: str = ADDRESS, **body: object) -> dict:
    status, got = r.call("POST", URL, {"url": url, **body})
    assert status == 200, got
    return got


def trial(r: Running, trial_id: str) -> dict:
    status, got = r.call("GET", f"{URL}/{trial_id}")
    assert status == 200, got
    return got["trial"]


def pid_of(r: Running, trial_id: str) -> int:
    source = r.app.trials._trials[trial_id].source
    wait_for(lambda: source._proc is not None)
    return source._proc.pid


def gone(pid: int) -> bool:
    """The process has ended and been reaped (a zombie still answers)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def live(r: Running) -> set[str]:
    return {t["id"] for t in r.call("GET", URL)[1]["trials"] if t["stopped"] is None}


class Listener:
    """The page's player on ``/audio/<id>.pcm``."""

    def __init__(self, r: Running, trial_id: str) -> None:
        self.conn = http.client.HTTPConnection(*r.server.server_address, timeout=15)
        self.conn.request("GET", f"/audio/{trial_id}.pcm")
        self.resp = self.conn.getresponse()

    def read(self, n: int = CHUNK_BYTES) -> bytes:
        return self.resp.read(n)

    def close(self) -> None:
        self.resp.close()
        self.conn.close()


def test_an_address_plays_through_the_pages_player(node: Running, tmp_path: Path) -> None:
    got = hear(node, name="  Radio   Example ")
    assert got["replaced"] is None
    t = got["trial"]
    tid = t["id"]
    assert tid.startswith("trial.") and t["audio_url"] == f"/audio/{tid}.pcm"
    assert {k: t[k] for k in ("url", "name", "from", "written", "stopped", "error")} == {
        "url": ADDRESS,
        "name": "Radio Example",
        "from": "internet",
        "written": False,
        "stopped": None,
        "error": None,
    }
    listener = Listener(node, tid)
    try:
        assert listener.resp.status == 200
        assert listener.resp.getheader("Content-Type") == f"audio/L16;rate={SAMPLE_RATE};channels=1"
        heard = np.frombuffer(listener.read(2 * CHUNK_BYTES), "<i2").astype(float)
        assert abs(np.sqrt(np.mean(heard**2)) - 0.5 * 32767 / np.sqrt(2)) < 300  # the tone
        peak_hz = np.argmax(np.abs(np.fft.rfft(heard))) * SAMPLE_RATE / len(heard)
        assert abs(peak_hz - TONE_HZ) < 2
        now = trial(node, tid)
        assert now["state"] == "playing" and now["listeners"] == 1
        # A station's own ffmpeg command for the address, read once.
        argv = (tmp_path / "argv").read_text().splitlines()
        assert argv == StreamSource("x", ADDRESS)._command()[1:]
        # Asked again: the trial that plays it, no second ffmpeg.
        assert hear(node)["trial"]["id"] == tid and live(node) == {tid}
        status = node.app.hub.status()
        assert [x["id"] for x in status["trials"]] == [tid]
    finally:
        listener.close()


def test_without_a_name_it_is_called_by_its_host(node: Running) -> None:
    assert hear(node, "http://www.example.test:8000/a.aac")["trial"]["name"] == "example.test"


def test_it_stops_once_its_last_listener_has_gone(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trials, "GRACE_S", 1.0)
    tid = hear(node)["trial"]["id"]
    listener = Listener(node, tid)
    assert listener.read()
    pid = pid_of(node, tid)
    time.sleep(1.5)  # longer than the grace, with someone listening: it plays on
    assert trial(node, tid)["stopped"] is None
    listener.close()
    wait_for(lambda: trial(node, tid)["stopped"] == "unheard")
    wait_for(lambda: gone(pid))
    assert node.call("GET", f"/audio/{tid}.pcm")[0] == 409  # nothing plays as it now


def test_nobody_listening_from_the_start_stops_it_too(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trials, "GRACE_S", 0.5)
    tid = hear(node)["trial"]["id"]
    pid = pid_of(node, tid)
    wait_for(lambda: trial(node, tid)["stopped"] == "unheard")
    wait_for(lambda: gone(pid))


def test_delete_stops_it_and_forgets_it(node: Running) -> None:
    tid = hear(node)["trial"]["id"]
    listener = Listener(node, tid)
    try:
        assert listener.read()
        pid = pid_of(node, tid)
        assert node.call("DELETE", f"{URL}/{tid}") == (200, {"trial": None})
        assert gone(pid)  # answered once ffmpeg is gone
        listener.resp.read()  # the page's audio ends
        assert node.call("GET", f"{URL}/{tid}")[0] == 404
        assert node.call("GET", URL) == (200, {"trials": []})
        assert node.call("DELETE", f"{URL}/{tid}")[0] == 404
    finally:
        listener.close()


def test_a_third_replaces_the_oldest_nobody_listens_to(node: Running) -> None:
    first = hear(node, "https://one.example.test/a")["trial"]["id"]
    second = hear(node, "https://two.example.test/b")["trial"]["id"]
    on_first = Listener(node, first)
    try:
        assert on_first.read()
        pids = {t: pid_of(node, t) for t in (first, second)}
        got = hear(node, "https://three.example.test/c")
        third = got["trial"]["id"]
        assert got["replaced"] == second  # the oldest nobody listens to
        assert gone(pids[second]) and live(node) == {first, third}
        assert trial(node, second)["stopped"] == "replaced"  # kept, to say why
        on_third = Listener(node, third)
        try:
            assert on_third.read()
            got = hear(node, "https://four.example.test/d")  # both listened to: the oldest
            assert got["replaced"] == first and live(node) == {third, got["trial"]["id"]}
            assert gone(pids[first])
            on_first.resp.read()  # its listener hears the end
        finally:
            on_third.close()
        assert len(node.app.trials._live()) == trials.MAX_TRIALS
    finally:
        on_first.close()


def test_an_address_that_isnt_one_is_refused_as_check_refuses_it(node: Running) -> None:
    for body in ({"url": "file:///etc/hosts"}, {}):
        assert node.call("POST", URL, body) == node.call("POST", "/api/v1/probe", body)
        assert node.call("POST", URL, body)[0] == 400
    assert node.call("GET", URL) == (200, {"trials": []})


def test_an_address_is_taken_as_the_stations_file_takes_it() -> None:
    from wavescribe.admin import AdminError, stream_url

    for url in ("https://radio.example.test/live", " HTTP://Radio.Example.test/a.m3u8 "):
        assert stream_url(url) == url.strip()
    for url in ("file:///etc/hosts", "http://", "http:// spaced.example.test", "", None):
        with pytest.raises(AdminError, match="starts with http"):
            stream_url(url)


def test_a_dead_address_says_why_in_the_words_check_gives(
    node: Running, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A host that doesn't exist, as ffmpeg and ffprobe say it, without asking the network.
    dead = script(tmp_path / "dead", f"cat >&2 <<'SAID'\n{DEAD_HOST}SAID\nexit 1")
    node.app.trials.ffmpeg = node.app.trials.ffprobe = str(dead)
    url = "http://dead.invalid/live.mp3"
    with caplog.at_level(logging.DEBUG, logger="wavescribe"):
        tid = hear(node, url)["trial"]["id"]
        wait_for(lambda: trial(node, tid)["stopped"] == "failed")
    said = trial(node, tid)["error"]
    assert said == probe_stream(url, ffprobe=str(dead)).error
    assert said == (
        "Failed to resolve hostname dead.invalid: nodename nor servname provided, or "
        "not known; check the address, the network, and whether the stream only "
        "plays in a web browser"
    )
    ours = ("wavescribe.trials", "wavescribe.sources.stream")
    logged = [r.getMessage() for r in caplog.records if r.name in ours]
    warned = [r.getMessage() for r in caplog.records if r.name in ours and r.levelno >= 30]
    assert warned == ["trial_failed"] and "trial_on" in logged  # logged once
    assert node.call("GET", f"/audio/{tid}.pcm")[0] == 409


@requires_ffmpeg
def test_a_refused_address_says_what_check_says(tmp_path: Path) -> None:
    r = Running(make_app(tmp_path))  # this machine's own ffmpeg and ffprobe
    try:
        url = f"http://127.0.0.1:{free_port()}/live.mp3"  # nobody listens there
        tid = hear(r, url)["trial"]["id"]
        wait_for(lambda: trial(r, tid)["stopped"] == "failed", timeout=30)
        status, checked = r.call("POST", "/api/v1/probe", {"url": url})
        assert status == 200 and not checked["probe"]["ok"]
        assert "Connection refused" in checked["probe"]["error"]
        assert trial(r, tid)["error"] == checked["probe"]["error"]
    finally:
        r.close()


def test_an_address_that_ends_says_so(node: Running, tmp_path: Path) -> None:
    playing(tmp_path, seconds=1.0)
    node.app.trials.ffmpeg = str(script(tmp_path / "short", f'cat "{tmp_path}/tone.raw"'))
    tid = hear(node)["trial"]["id"]
    wait_for(lambda: trial(node, tid)["stopped"] == "ended")
    assert trial(node, tid)["error"] == "the server ended the stream"


def test_nothing_of_it_is_kept_and_it_is_no_station(node: Running) -> None:
    db = node.app.store._db

    def rows() -> dict[str, int]:
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {n: db.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}

    before = rows()
    tid = hear(node)["trial"]["id"]
    listener = Listener(node, tid)
    try:
        assert len(listener.read(3 * CHUNK_BYTES)) == 3 * CHUNK_BYTES  # 1.5 s heard
    finally:
        listener.close()
    assert rows() == before
    assert tid not in node.app.pipeline.status()["stations"]
    assert tid not in node.app.hub._taps  # its audio never goes through a station's
    status, state = node.call("GET", "/api/state")
    assert tid not in {s["id"] for s in state["stations"]}
    for path in ("/api/manage/stations", "/feed/v1/stations", "/feed/v1/node"):
        status, got = node.call("GET", path)
        assert status == 200 and tid not in json.dumps(got) and ADDRESS not in json.dumps(got)


def test_other_devices_never_get_it(node: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    from wavescribe.web.server import Handler

    tid = hear(node)["trial"]["id"]
    status = node.app.hub.status()
    assert [t["id"] for t in status["trials"]] == [tid]
    assert "trials" not in node.app.hub.for_lan("status", status)
    monkeypatch.setattr(Handler, "_is_local", lambda self: False)  # as if from the LAN
    assert node.call("GET", f"/audio/{tid}.pcm")[0] == 404  # as the ear's: no such station
    assert node.call("GET", "/audio/ear.pcm")[0] == 404
    assert node.call("POST", URL, {"url": ADDRESS}, elsewhere=True)[0] == 401  # no token
    assert node.call("GET", URL, elsewhere=True)[0] == 401
    assert "trials" not in node.call("GET", "/api/state")[1]["status"]


def test_keeping_the_address_it_plays_is_not_in_its_way(node: Running) -> None:
    tid = hear(node)["trial"]["id"]
    listener = Listener(node, tid)
    try:
        assert listener.read()
        status, added = node.call(
            "POST",
            "/api/manage/stations",
            {
                "name": "Radio Example",
                "stream": ADDRESS,
                "language": "es-ES",
                "translate_to": ["en"],
                "start": True,
            },
        )
        assert status == 200, added
        assert added["stream"] == ADDRESS
        wait_for(lambda: node.app.store.recent(added["id"]))  # it ran, and was written down
        assert trial(node, tid)["stopped"] is None and listener.read()  # it plays on
    finally:
        listener.close()


def test_a_pause_and_the_end_of_serve_stop_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trials, "GRACE_S", 60.0)  # nobody listens: only these may stop it
    r = Running(make_app(tmp_path))
    r.app.trials.ffmpeg = str(playing(tmp_path))
    try:
        tid = hear(r)["trial"]["id"]
        pid = pid_of(r, tid)
        r.app.pause()
        assert trial(r, tid)["stopped"] == "paused" and gone(pid)
        status, got = r.call("POST", URL, {"url": ADDRESS})
        assert status == 409 and got["code"] == "paused"
        r.app.resume()
        pid = pid_of(r, hear(r)["trial"]["id"])
    finally:
        r.close()
    wait_for(lambda: gone(pid))
