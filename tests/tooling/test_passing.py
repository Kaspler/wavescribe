# SPDX-License-Identifier: Apache-2.0
"""``passing``: time going by on a FakeClock a step at a time, each step only once whatever fell
due at the last has been done, so that a test can say what hasn't happened yet, and then what
has."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from tests.support.fakes import clock as fake_clock
from tests.support.fakes.clock import FakeClock
from tests.support.wait import passing, wait_for


def until(clock: FakeClock, seconds: float, stop: threading.Event | None = None) -> None:
    """``seconds`` waited on ``clock``, as a part that keeps time waits (``radio.pause``)."""
    end = clock.monotonic() + seconds
    while (left := end - clock.monotonic()) > 0:
        if clock.sleep(left, stop):
            return


def waiting(clock: FakeClock, does: Callable[[], None]) -> threading.Thread:
    """A thread that does ``does``, already asleep on ``clock`` when it is returned."""
    thread = threading.Thread(target=does, daemon=True)
    thread.start()
    wait_for(lambda: clock.asleep() == 1)
    return thread


@pytest.mark.parametrize("then", ["waits again", "ends"])
def test_what_falls_due_on_the_last_step_is_done_when_passing_ends(then: str) -> None:
    clock, acted, stop = FakeClock(), threading.Event(), threading.Event()

    def does() -> None:
        until(clock, 0.95)  # due on the last of ten steps of 0.1 s
        time.sleep(0.1)  # what it does takes longer than a step leaves the other threads
        acted.set()
        if then == "waits again":
            until(clock, 60.0, stop)

    thread = waiting(clock, does)
    try:
        passing(clock, 0.9)
        assert not acted.is_set()  # not before its time
        passing(clock, 0.1)
        assert acted.is_set()  # and done by the time the step is over
    finally:
        stop.set()
        thread.join(5)


def test_a_thread_between_two_sleeps_when_the_clock_moves_is_waited_for_too() -> None:
    clock, acted, between = FakeClock(), threading.Event(), threading.Event()

    def does() -> None:
        end = clock.monotonic() + 0.95  # due on the last of ten steps of 0.1 s
        while clock.monotonic() < end:
            clock.sleep(end - clock.monotonic())
            between.set()
            time.sleep(0.1)  # between two sleeps it works a while: the clock moves meanwhile
        time.sleep(0.1)  # and what it does once due takes a while too
        acted.set()

    thread = waiting(clock, does)
    wait_for(between.is_set)  # time moves while it is between two sleeps
    try:
        passing(clock, 0.9)
        assert not acted.is_set()
        passing(clock, 0.1)
        assert acted.is_set()
    finally:
        thread.join(5)


def test_a_thread_that_goes_on_to_wait_on_something_else_holds_no_step() -> None:
    # As the keeper waits for a kick once nothing is in trouble: an event, not the clock.
    clock, kicked = FakeClock(), threading.Event()

    def does() -> None:
        until(clock, 0.05)
        kicked.wait()

    thread = waiting(clock, does)
    try:
        started = time.monotonic()
        passing(clock, 1.0)
        assert time.monotonic() - started < fake_clock.SETTLE_S  # it was seen waiting there
    finally:
        kicked.set()
        thread.join(5)


def test_a_thread_still_at_what_fell_due_fails_the_test_and_says_where(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fake_clock, "SETTLE_S", 0.2)
    clock, stop = FakeClock(), threading.Event()

    def does() -> None:
        until(clock, 0.05)
        while not stop.is_set():  # at it until the test ends
            pass

    thread = threading.Thread(target=does, daemon=True, name="at-it")
    thread.start()
    wait_for(lambda: clock.asleep() == 1)
    try:
        with pytest.raises(AssertionError, match=r"at-it \(.*test_passing\.py:\d+ does\)"):
            passing(clock, 0.1)
    finally:
        stop.set()
        thread.join(5)
