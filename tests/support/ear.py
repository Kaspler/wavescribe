# SPDX-License-Identifier: Apache-2.0
"""The ear for the tests: the page asking it to play and what it plays now, the receivers it rides,
and the sound it sends."""

from __future__ import annotations

import contextlib
import queue
import time

from tests.support.app import Running
from tests.support.v1 import call, token
from wavescribe.radio import ear as ears
from wavescribe.sources import sdr
from wavescribe.store import AudioArchive

URL = "/api/v1/radio/ear"  # as the page asks it


def ask(r: Running, body: dict) -> tuple[int, dict]:
    """The ear asked as the page asks it. ``acknowledge`` is the person's tick: never part of
    the request, it is given by the kind's own call for the kind the refusal names, and the ear
    asked again."""
    body = dict(body)
    tick = body.pop("acknowledge", False)
    got = r.call("POST", URL, body)
    if tick and got[0] == 409 and got[1].get("code") == "acknowledge":
        kind = got[1].get("kind") or got[1]["privacy"]
        assert r.call("POST", f"/api/v1/radio/confirmations/{kind}/listen", {})[0] == 200
        got = r.call("POST", URL, body)
    return got


def play(r: Running, **body: object) -> dict:
    status, got = ask(r, body)
    assert status == 200, got
    return got["ear"]


def now(r: Running) -> dict | None:
    status, got = r.call("GET", URL)
    assert status == 200
    return got["ear"]


def riding(serial: str) -> list[ears.EarReceiver]:
    dev = sdr.find_device(serial)
    return [c for c in dev._snapshot() if isinstance(c, ears.EarReceiver)] if dev else []


def listen(r: Running) -> queue.Queue:
    return r.app.hub.tap(ears.EAR_ID).add_listener()


def sound(q: queue.Queue, seconds: float = 1.0) -> list[bytes | None]:
    """What came to the page's player for ``seconds``, waiting up to 10 s for the first."""
    got = [q.get(timeout=10)]
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        with contextlib.suppress(queue.Empty):
            got.append(q.get(timeout=0.1))
    return got


def keeping_sound(r: Running) -> None:
    """The store keeps sound files, as a Mac's does (radio_app's keeps none): where the ear's
    would show if it kept any."""
    archive = AudioArchive(r.app.store.path.parent / "audio")
    archive.root.mkdir(parents=True, exist_ok=True)
    r.app.store.archive = archive


def station_keeps(r: Running, sid: str) -> bool:
    """Whether the station running beside the ear has kept a line and its sound: what the ear
    keeps none of is kept for a station."""
    archive = r.app.store.archive
    assert archive is not None
    return r.app.store.count().get(sid, 0) > 0 and any((archive.root / sid).rglob("*.ogg"))


def kept_by_the_ear(r: Running) -> dict[str, object]:
    """What would show that the ear kept what it played, asked as a person or agent asks: lines
    and sound files of anything but the stations, what was caught, what was heard, and new
    files in the app's folder."""
    store = r.app.store
    stations = {s.id for s in r.app.config.stations}
    root = store.path.parent
    sound = store.archive.root if store.archive is not None else None
    who = token(r, "admin", all_kept=True)
    return {
        "lines": {k: n for k, n in store.count().items() if k not in stations},
        "sound": sorted(p.name for p in sound.iterdir() if p.name not in stations) if sound else [],
        "caught": call(r, "GET", "/radio/catches", who)[1],
        "heard": call(r, "GET", "/radio/heard", who)[1],
        "files": sorted(
            str(p.relative_to(root))
            for p in root.rglob("*")
            if p.is_file() and not p.name.startswith(store.path.name) and sound not in p.parents
        ),
    }
