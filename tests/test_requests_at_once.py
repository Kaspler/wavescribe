# SPDX-License-Identifier: Apache-2.0
"""Two requests at once through /api/v1 start one station-catalogue refresh, and keep one
spectrum monitor on a receiver, which one request to stop lets go."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from tests.test_radio_keeper import A, B, radio_app, sky  # noqa: F401
from wavescribe.catalog import stations as directory
from wavescribe.sources import sdr

NO_STATIONS = {
    "defaults": {"language": "de-DE", "translate_to": ["en"]},
    "radio": {"region": "cept"},
    "device": [A, B],
}


def test_two_refreshes_asked_at_once_fetch_the_directory_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetched: list[Path] = []
    answer = threading.Event()

    def slow_directory(dest: Path, **_kw: object) -> int:  # the directory online, slow to answer
        fetched.append(dest)
        answer.wait(10)
        return 7

    monkeypatch.setattr(directory, "refresh_snapshot", slow_directory)
    r = Running(make_app(tmp_path))
    try:
        ctl, watching = token(r, "control"), token(r, "control")
        with ThreadPoolExecutor(2) as pool:
            asked = list(
                pool.map(lambda _: call(r, "POST", "/catalog/stations/refresh", ctl, {}), range(2))
            )
        assert [(status, out["state"]) for status, out, _ in asked] == [(200, "running")] * 2
        answer.set()

        def done() -> bool:
            status, out, _ = call(r, "GET", "/catalog/stations", watching)
            if status == 429:  # the token, asking again and again, must slow down
                return False
            return out["refresh"]["state"] == "done" and out["refresh"]["count"] == 7

        wait_for(done)
        assert len(fetched) == 1
    finally:
        answer.set()
        r.close()


def receiver_is(r: Running, tok: str, rid: str, **want: bool) -> bool:
    """Whether receiver ``rid`` is as ``want`` says in the v1 listing; not yet while ``tok``,
    asking again and again, must slow down."""
    status, out, _ = call(r, "GET", "/receivers", tok)
    if status == 429:
        return False
    assert status == 200, out
    rx = next(d for d in out["devices"] if d["id"] == rid)
    return all(rx[k] == v for k, v in want.items())


def test_two_monitors_asked_at_once_are_one_and_one_stop_lets_the_receiver_go(
    sky: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = radio_app(tmp_path, NO_STATIONS, [])
    try:
        ctl, watching = token(r, "control"), token(r, "control")
        opening, opened = threading.Event(), threading.Event()
        session_for = sdr.on_new_device

        def slow_to_open(device: sdr.RtlSdrDevice) -> None:  # a dongle takes a moment to open
            opening.set()
            opened.wait(10)
            if session_for is not None:
                session_for(device)

        monkeypatch.setattr(sdr, "on_new_device", slow_to_open)
        answers: list[int] = []

        def ask() -> None:
            answers.append(call(r, "POST", "/receivers/b/monitor", ctl, {"on": True})[0])

        first, second = threading.Thread(target=ask), threading.Thread(target=ask)
        first.start()
        assert opening.wait(10)  # the first request is opening the dongle
        second.start()
        # One monitor per receiver: the second is answered while the first is still opening.
        wait_for(lambda: answers == [200])
        opened.set()
        first.join(10)
        second.join(10)
        assert answers == [200, 200]
        wait_for(lambda: receiver_is(r, watching, "b", running=True, monitoring=True))

        status, out, _ = call(r, "POST", "/receivers/b/monitor", ctl, {"on": False})
        assert status == 200, out
        # Nothing else keeps it on.
        wait_for(lambda: receiver_is(r, watching, "b", running=False, monitoring=False))
    finally:
        r.close()
