# SPDX-License-Identifier: Apache-2.0
"""Two requests at once through /api/v1 start one station-catalogue refresh, and keep one
spectrum monitor on a receiver, which one request to stop lets go; a set-aside or a pause
switches off a monitor still opening as it does one open."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.radio import A, B, radio_app, sky  # noqa: F401 (a fixture)
from tests.support.v1 import TOKEN_EVERY_S, call, token
from tests.support.wait import wait_for
from wavescribe import admin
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
    """Whether receiver ``rid`` is as ``want`` says in the v1 listing. A wait asks it no faster
    than a token may ask (``TOKEN_EVERY_S``)."""
    status, out, _ = call(r, "GET", "/receivers", tok)
    assert status == 200, out
    rx = next(d for d in out["devices"] if d["id"] == rid)
    return all(rx[k] == v for k, v in want.items())


def slow_to_open(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """A dongle that takes a moment to open: ``opening`` is set once one begins, and it opens
    when ``opened`` is set."""
    opening, opened = threading.Event(), threading.Event()
    session_for = sdr.on_new_device

    def slowly(device: sdr.RtlSdrDevice) -> None:
        opening.set()
        opened.wait(10)
        if session_for is not None:
            session_for(device)

    monkeypatch.setattr(sdr, "on_new_device", slowly)
    return opening, opened


def test_two_monitors_asked_at_once_are_one_and_one_stop_lets_the_receiver_go(
    sky: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = radio_app(tmp_path, NO_STATIONS, [])
    try:
        ctl, watching = token(r, "control"), token(r, "control")
        opening, opened = slow_to_open(monkeypatch)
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
        wait_for(
            lambda: receiver_is(r, watching, "b", running=True, monitoring=True),
            every=TOKEN_EVERY_S,
        )

        status, out, _ = call(r, "POST", "/receivers/b/monitor", ctl, {"on": False})
        assert status == 200, out
        # Nothing else keeps it on.
        wait_for(
            lambda: receiver_is(r, watching, "b", running=False, monitoring=False),
            every=TOKEN_EVERY_S,
        )
    finally:
        r.close()


def test_a_set_aside_switches_off_a_monitor_still_opening(
    sky: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = radio_app(tmp_path, NO_STATIONS, [])
    opening, opened = slow_to_open(monkeypatch)
    try:
        ctl, watching = token(r, "control"), token(r, "control")
        answers: dict[str, tuple[int, Any]] = {}

        def ask(what: str, path: str) -> None:
            status, out, _ = call(r, "POST", f"/receivers/b/{path}", ctl, {"on": True})
            answers[what] = (status, out)

        monitor = threading.Thread(target=ask, args=("monitor", "monitor"))
        monitor.start()
        assert opening.wait(10)
        assert "b" in admin.watched()  # still opening, and watched already
        set_aside = threading.Thread(target=ask, args=("set_aside", "set-aside"))
        set_aside.start()
        wait_for(lambda: "b" not in admin.watched())  # switched off before it finished opening
        opened.set()
        monitor.join(10)
        set_aside.join(15)
        status, out = answers["set_aside"]
        assert status == 200 and "monitor" in out["stopped"], out
        assert answers["monitor"][0] == 200
        # Once open, it closed itself: nothing keeps the receiver on.
        wait_for(
            lambda: receiver_is(r, watching, "b", running=False, monitoring=False),
            every=TOKEN_EVERY_S,
        )
        assert "b" not in admin.watched()
    finally:
        opened.set()
        r.close()


def test_a_pause_switches_off_a_monitor_still_opening_until_resume(
    sky: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = radio_app(tmp_path, NO_STATIONS, [])
    opening, opened = slow_to_open(monkeypatch)
    try:
        ctl, watching = token(r, "control"), token(r, "control")
        answers: dict[str, tuple[int, Any]] = {}

        def ask(what: str, path: str, body: dict[str, Any] | None = None) -> None:
            status, out, _ = call(r, "POST", path, ctl, body)
            answers[what] = (status, out)

        on = {"on": True}
        monitor = threading.Thread(target=ask, args=("monitor", "/receivers/b/monitor", on))
        monitor.start()
        assert opening.wait(10)
        pause = threading.Thread(target=ask, args=("pause", "/pause"))
        pause.start()
        wait_for(lambda: "b" not in admin.watched())  # switched off before it finished opening
        opened.set()
        monitor.join(10)
        pause.join(15)
        assert answers["monitor"][0] == 200
        status, out = answers["pause"]
        assert status == 200 and out["paused"] is True, out
        # Once open, it closed itself: nothing keeps the receiver on while paused.
        wait_for(
            lambda: receiver_is(r, watching, "b", running=False, monitoring=False),
            every=TOKEN_EVERY_S,
        )
        assert "b" not in admin.watched()

        # Resume starts it again, as it does a monitor that was open.
        status, out, _ = call(r, "POST", "/resume", ctl)
        assert status == 200 and out["paused"] is False, out
        wait_for(
            lambda: receiver_is(r, watching, "b", running=True, monitoring=True),
            every=TOKEN_EVERY_S,
        )
    finally:
        opened.set()
        admin.monitor(r.app, "b", False, force=True)  # monitors outlive an app: none is left
        r.close()
