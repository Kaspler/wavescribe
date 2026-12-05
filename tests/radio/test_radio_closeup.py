# SPDX-License-Identifier: Apache-2.0
"""A close look at part of a running receiver's window (radio/closeup.py), on the stand-in
receivers: carriers peak where they are, asking takes nothing from the receiver (no start, no
retune, no other gain), it stops by itself once nobody asks, two pages zoomed at once both get
lines, the span is cut to the window and the bins capped, and a token is given only what its
kinds of radio allow. Nothing real is opened; the frequencies are made up."""

from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest

from tests.support.app import Running
from tests.support.fakes.clock import FakeClock
from tests.support.radio import A, B, radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.receivers import spawns
from tests.support.v1 import Unlimited, call, token
from tests.support.wait import ticking, wait_for
from wavescribe.dsp.zoom import ZoomSpectrum
from wavescribe.radio import bandplan, closeup
from wavescribe.sources import sdr
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate

NEAR, NEXT = 92.300, 92.305  # two carriers 5 kHz apart, in receiver A's window (92.0)
C = {"id": "c", "serial": "SIM00003", "center_mhz": 146.6, "gain_db": 20}  # on private radio
NO_LEVEL = 255


@pytest.fixture
def node(tmp_path: Path, sky: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: F811 (the fixture)
    """Valley playing on receiver A, among two carriers; B and C free. The app's clock moves
    only when the test moves it."""
    world = [{"kind": "line", "mhz": f, "level": 0.05} for f in (NEAR, NEXT)]
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps({"transmitters": world}))
    clock = FakeClock(now=time.time())
    r = radio_app(tmp_path, stations(devices=(A, B, C)), ["valley"], clock)
    try:
        wait_for(ticking(clock, lambda: r.app.running() == {"valley"}))
        r.server.api_limits = Unlimited()  # the test polls faster than a token's allowance
        yield Node(r, token(r, "control", all_kept=True))
    finally:
        r.close()


class Node(NamedTuple):
    r: Running
    every: str  # a token given every kind of radio


def ask(n: Node, rid: str = "a", lo: float = 92.2, hi: float = 92.5, **more: object):
    """``GET /api/v1/receivers/<rid>/closeup``: (status, answer)."""
    q = "&".join(f"{k}={v}" for k, v in {"lo": lo, "hi": hi, **more}.items())
    return call(n.r, "GET", f"/receivers/{rid}/closeup?{q}", n.every)[:2]


def last_line(n: Node, **kw: object) -> tuple[dict, np.ndarray]:
    """The newest line of the close-up asked for, in dB, once there is one."""
    out = wait_for(lambda: (o := ask(n, **kw)[1])["rows"] and o, 20)
    raw = np.frombuffer(base64.b64decode(out["rows"][-1][1]), dtype=np.uint8)
    return out, out["floor_db"] + out["step_db"] * raw.astype(float)


def test_two_carriers_5_khz_apart_peak_within_a_bin_of_where_they_are(node) -> None:
    out, db = last_line(node)
    assert (out["lo_hz"], out["hi_hz"], out["bins"]) == (92_200_000, 92_500_000, 1024)
    over = db > np.median(db) + 20
    tops = [
        k for k in range(1, len(db) - 1) if over[k] and db[k] >= db[k - 1] and db[k] >= db[k + 1]
    ]
    found = [out["lo_hz"] + (k + 0.5) * out["bin_hz"] for k in tops]
    assert len(found) == 2
    for f, want in zip(found, (NEAR, NEXT), strict=True):
        assert abs(f - want * 1e6) <= out["bin_hz"]


def test_asking_takes_nothing_from_the_receiver(node, sky: Path) -> None:  # noqa: F811 (the fixture)
    dev = sdr.find_device("SIM00001")
    assert dev is not None
    wait_for(lambda: spawns(sky, "SIM00001") == 1)  # Valley's start, logged once it runs
    before = (spawns(sky, "SIM00001"), dev.command(), dev.reconnects, dev.config)
    started = sum(spawns(sky, s) for s in ("SIM00002", "SIM00003"))
    last_line(node)
    last_line(node, lo=91.5, hi=91.8)
    assert (spawns(sky, "SIM00001"), dev.command(), dev.reconnects, dev.config) == before
    assert sum(spawns(sky, s) for s in ("SIM00002", "SIM00003")) == started
    assert node.r.app.running() == {"valley"}


def test_what_it_costs_is_logged_as_a_stage_is(
    node, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="wavescribe.radio.closeup")
    monkeypatch.setattr(closeup, "TIMING_LOG_S", 0.0)  # at each block, not once a minute
    last_line(node)
    said = [r for r in caplog.records if r.getMessage() == "closeup_timing"]
    fields = getattr(said[-1], "fields", {})
    assert fields["device"] == "a" and fields["span_hz"] == 300_000 and fields["bins"] == 1024
    assert fields["taps"] > 0 and 0 < fields["ms_per_s"] < 1000


def test_a_close_up_that_fails_says_so_once_however_often_asked(
    node, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A part whose spectrum can't be worked out: one line in the log with what went wrong,
    then no more while the page goes on asking for it each second, and no lines from it. Another
    part of the same window, asked alongside, goes on (and shows the blocks coming)."""

    class Failing(ZoomSpectrum):
        def feed(self, iq: np.ndarray) -> list[np.ndarray]:
            if self.hi_hz - self.lo_hz == 300_000:  # 92.2 to 92.5 MHz
                raise IndexError("made to fail")
            return super().feed(iq)

    monkeypatch.setattr(closeup, "ZoomSpectrum", Failing)
    caplog.set_level(logging.ERROR)
    clock, since = node.r.app.clock, 0.0

    def newer() -> float | None:
        # Both parts asked at each step of the clock, as the page asks: one asked less often
        # than its asked window lasts stops unfed, and so never fails.
        status, out = ask(node)
        assert (status, out["rows"]) == (200, []), out
        rows = ask(node, hi=92.4)[1]["rows"]
        return rows[-1][0] if rows and rows[-1][0] > since else None

    for _ in range(4):  # blocks fed between, the clock moving as it waits for them
        since = wait_for(ticking(clock, newer, step=0.5), 20)
    assert len(caplog.records) == 1, [r.getMessage() for r in caplog.records]
    assert node.r.app.running() == {"valley"}  # the receiver's station goes on


def test_it_stops_by_itself_once_nobody_asks(node) -> None:
    clock = node.r.app.clock
    last_line(node)
    assert node.r.app.views.closeups.spans("a") == [(92_200_000, 92_500_000)]
    asked = clock.monotonic()
    wait_for(ticking(clock, lambda: node.r.app.views.closeups.spans("a") == []), 20)
    assert clock.monotonic() - asked >= closeup.ASKED_S
    last_line(node)  # asked again: it starts again
    assert node.r.app.running() == {"valley"}


def test_two_pages_zoomed_at_once_both_get_lines_and_a_third_takes_the_oldest(node) -> None:
    one, two, three = (92.2, 92.5), (91.5, 91.8), (92.6, 92.9)
    last_line(node, lo=one[0], hi=one[1])
    last_line(node, lo=two[0], hi=two[1])
    _, a = last_line(node, lo=one[0], hi=one[1])  # both still worked out
    assert len(a) == 1024
    hz = [(round(lo * 1e6), round(hi * 1e6)) for lo, hi in (one, two, three)]
    assert node.r.app.views.closeups.spans("a") == [hz[1], hz[0]]  # one asked most recently
    last_line(node, lo=three[0], hi=three[1])
    assert node.r.app.views.closeups.spans("a") == [hz[0], hz[2]]  # two went
    _, b = last_line(node, lo=one[0], hi=one[1])
    assert len(b) == 1024


def test_the_span_is_cut_to_the_window_and_the_bins_capped(node) -> None:
    edge = closeup.NARROW_MARGIN_HZ
    out = ask(node, lo=80, hi=100, bins=1024)[1]  # past both edges of 90.8 to 93.2 MHz
    assert (out["lo_hz"], out["hi_hz"]) == (90_800_000 + edge, 93_200_000 - edge)
    assert out["bins"] == 1024
    assert ask(node, bins=5000)[1]["code"] == "bad_request"  # the cap, said
    out = ask(node, lo=92.3, hi=92.301)[1]  # 1 kHz: widened round its middle
    assert out["hi_hz"] - out["lo_hz"] == closeup.MIN_SPAN_HZ
    assert out["lo_hz"] + closeup.MIN_SPAN_HZ / 2 == 92_300_500
    assert out["bin_hz"] >= 10
    status, out = ask(node, lo=95, hi=96)
    assert (status, out["code"]) == (409, "outside_window")
    status, out = ask(node, rid="b")  # B runs nothing
    assert (status, out["code"]) == (409, "closed")
    assert ask(node, rid="z")[0] == 404
    assert ask(node, lo=92.5, hi=92.2)[0] == 400
    assert node.r.app.views.closeups.spans("b") == []


def test_a_token_is_given_only_the_kinds_of_radio_it_may_be(node) -> None:
    """B sits on amateur radio's 2 m band, which private radio follows at 146 MHz; C sits on
    private radio. A token given amateur radio sees B's close-up with no level where private
    radio is near; C's isn't worked out for it at all."""
    adm = token(node.r, "admin")
    assert call(node.r, "POST", "/radio/confirmations/amateur/send_out", adm)[0] == 200
    assert call(node.r, "POST", "/radio/policy/amateur", adm, body={"export": True})[0] == 200
    some, every = token(node.r, "control"), token(node.r, "control", all_kept=True)
    for rid in ("b", "c"):  # free receivers open while their waterfall is looked at
        node.r.app.views.waterfall(rid)

    def closer(who: str, rid: str, lo: float, hi: float):
        path = f"/receivers/{rid}/closeup?lo={lo}&hi={hi}"
        return wait_for(
            lambda: (got := call(node.r, "GET", path, who)[:2])[1].get("rows") != [] and got, 20
        )

    status, out = closer(some, "b", 145.8, 146.2)
    assert status == 200 and out["hi_hz"] == 146_200_000 - closeup.NARROW_MARGIN_HZ
    route = next(x for x in ROUTES if x.key == "GET /receivers/{id}/closeup")
    assert validate(out, route.response) == []
    row = base64.b64decode(out["rows"][-1][1])
    edge = round((146_000_000 - bandplan.EDGE_HZ - out["lo_hz"]) / out["bin_hz"])  # its reach
    assert NO_LEVEL not in row[: edge - 2] and set(row[edge + 2 :]) == {NO_LEVEL}
    assert NO_LEVEL not in base64.b64decode(closer(every, "b", 145.8, 146.2)[1]["rows"][-1][1])

    status, out = call(node.r, "GET", "/receivers/c/closeup?lo=146.5&hi=146.7", some)[:2]
    assert (status, out["code"], out["kind"]) == (403, "not_given", "private")
    assert node.r.app.views.closeups.spans("c") == []  # nothing worked out for it
    assert closer(every, "c", 146.5, 146.7)[0] == 200
