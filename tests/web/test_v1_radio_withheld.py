# SPDX-License-Identifier: Apache-2.0
"""What ``/api/v1``'s radio routes leave out: of a kind of radio a token may not be given,
nothing that tells a frequency of that kind: where the ear is, the receiver lent to it, a scan's
channels of that kind, a mark of that kind; of the radio view, what the page's own setup screen
says of the dongles on USB. The receivers are fake, and rtl_sdr and rtl_test are stand-ins:
nothing real is opened, nothing plays."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import stat
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.events import BETWEEN, caught
from tests.support.fakes import FAKES_DIR
from tests.support.look import radio  # noqa: F401 (a fixture)
from tests.support.pipeline import result
from tests.support.radio import A, B, radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.receivers import file_with
from tests.support.v1 import TOKEN_EVERY_S, Unlimited, call, token
from tests.support.wait import wait_for
from wavescribe import admin, refusal
from wavescribe.radio import bandplan, confirmations, found, marking, receiver, service
from wavescribe.radio.scan import SPECTRUM_POINTS, Signal
from wavescribe.web.v1.radio import scan_event

ONE, TWO = 446.00625, 446.01875  # walkie-talkie channels in receiver b's window
WHERE = {"mhz", "signal_db", "squelch_open", "squelch_words", "rds", "over_floor_db", "hears"}
WHERE |= {"nearest_mark"}
TALKING = {"holding_mhz", "hits", "levels"}
# All a token is given of the ear on a kind of radio it may not be given, and of its scan: a
# field added to the ear's view stays out until it is named here and in web/v1/radio.py.
EAR_GIVEN = {"mode", "squelch_db", "kept", "privacy", "band", "started", "stopped", "receiver"}
EAR_GIVEN |= {"scan", "skipped", "skipped_digital", "retention", "loan", "squelch_lowest_db"}
SCAN_GIVEN = {"freqs_mhz", "locked_out_mhz", "mode", "threshold_db", "hold_s", "seconds"}
SETUP_SCREEN = {"dongles", "listing", "usb_seen", "usb_held"}
HAM, NEAR = 145.5, 146.05  # in receiver B's window (145.0): amateur radio, then private
MARINE_16 = 156_800_000  # the ships' calling channel: utility radio
FM = 100.0  # broadcast FM, which no receiver here holds where it is saved
ABOVE_2M = 146.1  # private radio: no plan lists it, just above the amateur 2 m band


@pytest.fixture
def node(tmp_path: Path, sky: Path):  # noqa: F811 (the fixture, imported above)
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


# ----------------------------------------------------------------------------------------------
# What ``/api/v1`` gives of what was found and of power to a token given only some kinds of
# radio: a find of a kind not given is left out of every scan, still and look; a range swept is
# told only where every kind over it is; a level has no value (null, or 255 in a waterfall row's
# bytes) where its slot reaches a kind not given, and everywhere where its picture's place is left
# out. The scans, looks and pictures are made up: nothing is opened, nothing plays.


PRIVATE = 146.5  # private radio, above HAM: amateur radio's 2 m band ends at 146
# A channel of the marine band: utility radio at the band's width, private radio wider.
MARINE = 157.4375
EDGE = 146.0
# A narrowband signal's reach past its centre, in MHz: a slot of power this near private radio
# has no value either, as a range that reaches it isn't told.
REACH = bandplan.EDGE_HZ / 1e6
PEAK_DB, FLOOR_DB = -20.0, -90.0
N = 200
NO_LEVEL = 255  # a waterfall row's byte for no value, as the API says


def levels(lo: float, hi: float, n: int = N, peak: float | None = PRIVATE) -> list[float]:
    """``n`` slots from ``lo`` to ``hi`` MHz, the floor with one strong signal at ``peak``."""
    step = (hi - lo) / n
    return [
        PEAK_DB if peak is not None and abs(lo + (i + 0.5) * step - peak) < step else FLOOR_DB
        for i in range(n)
    ]


def signal(mhz: float, privacy: str) -> dict[str, Any]:
    return {"mhz": mhz, "freq_hz": round(mhz * 1e6), "privacy": privacy, "band": "x"}


def picture(lo: float, hi: float) -> dict[str, Any]:
    return {"start_mhz": lo, "stop_mhz": hi, "db": levels(lo, hi), "warnings": []}


def job(lo: float, hi: float) -> dict[str, Any]:
    """A scan as ``RadioService.start_scan`` keeps it, of ``lo`` to ``hi`` MHz."""
    return {
        "device": "a",
        "band": None,
        "what": f"{lo} to {hi} MHz",
        "start_mhz": lo,
        "stop_mhz": hi,
        "phase": "done",
        "note": f"1 of 1: {lo} to {hi}",
        "error": None,
        "signals": [signal(HAM, "amateur"), signal(PRIVATE, "private")],
        "spectrum": picture(lo, hi),
        "spectra": [picture(lo, hi)],
        "look_around": {
            "looked": [],
            "not_looked": [],
            "runs": [{"lo_mhz": lo, "hi_mhz": hi, "bands": ["x"]}],
        },
    }


def amateur_leaves(node: Running) -> tuple[str, str]:
    """Amateur radio may leave this machine, private radio may not: a control token given
    amateur radio but not private, and one given every kind."""
    adm = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/amateur/send_out", adm)[0] == 200
    assert call(node, "POST", "/radio/policy/amateur", adm, body={"export": True})[0] == 200
    return token(node, "control"), token(node, "control", all_kept=True)


def numbers(xs: list[Any]) -> list[float]:
    return [x for x in xs if x is not None]


def test_a_scan_over_a_kind_not_given_tells_neither_its_range_nor_its_finds_nor_its_power(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    across = job(145.0, 147.0)  # amateur, then private radio
    monkeypatch.setattr(node.app.radio, "scan_status", lambda **_: across)

    scan = call(node, "GET", "/radio/scan", some)[1]["scan"]
    assert [x["mhz"] for x in scan["signals"]] == [HAM]
    assert not {"start_mhz", "stop_mhz", "what", "band", "note", "error"} & set(scan)
    for sp in (scan["spectrum"], *scan["spectra"]):
        assert not {"start_mhz", "stop_mhz", "warnings"} & set(sp)
        assert len(sp["db"]) == N and numbers(sp["db"]) == []
    assert scan["look_around"]["runs"] == [{}]

    whole = call(node, "GET", "/radio/scan", every)[1]["scan"]
    assert whole["start_mhz"] == 145.0 and len(whole["signals"]) == 2
    assert max(whole["spectrum"]["db"]) == PEAK_DB

    # The event a program waits for (``scan``) says no more.
    event = scan_event(node.app, SimpleNamespace(classes=frozenset({"broadcast", "amateur"})))
    assert [x["mhz"] for x in event["scan"]["signals"]] == [HAM]
    assert "start_mhz" not in event["scan"] and numbers(event["scan"]["spectra"][0]["db"]) == []

    # A scan of amateur radio alone is told whole.
    ham = job(144.0, 146.0)
    ham["signals"] = [signal(HAM, "amateur")]
    monkeypatch.setattr(node.app.radio, "scan_status", lambda **_: ham)
    scan = call(node, "GET", "/radio/scan", some)[1]["scan"]
    assert scan["start_mhz"] == 144.0 and scan["what"] == ham["what"]
    assert scan["spectrum"]["db"] == ham["spectrum"]["db"]


def test_the_last_scan_saved_is_given_as_a_scan_is(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    saved = {
        "t": 1.0,
        "device": "a",
        "what": "145.0 to 147.0 MHz",
        "spectrum": picture(145.0, 147.0),
        "signals": [signal(HAM, "amateur"), signal(PRIVATE, "private")],
    }
    monkeypatch.setattr(node.app.radio.catalog, "last_scan", lambda: dict(saved))

    last = call(node, "GET", "/radio", some)[1]["last_scan"]
    assert [x["mhz"] for x in last["signals"]] == [HAM] and "what" not in last
    assert "start_mhz" not in last["spectrum"] and numbers(last["spectrum"]["db"]) == []
    assert call(node, "GET", "/radio", every)[1]["last_scan"]["what"] == saved["what"]


def test_a_still_has_no_value_where_a_kind_not_given_is_and_never_says_where_a_scan_began(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    scans = {"wide": job(145.0, 147.0), "private": job(146.2, 147.0)}
    for scan in scans.values():
        scan["t"], scan["seconds"] = 1.0, 9.0
    held = [("20261201-000000-a.json", scans["wide"])]
    monkeypatch.setattr(node.app.radio.catalog, "recent_scans", lambda: held)

    def still(who: str, lo: float, hi: float) -> Any:
        return call(node, "GET", f"/radio/scans?lo={lo}&hi={hi}", who)[1]["scan"]

    s = still(some, 145.8, 146.4)
    assert [x["mhz"] for x in s["signals"]] == [] and "what" not in s
    sp = s["spectrum"]
    step = (sp["stop_mhz"] - sp["start_mhz"]) / len(sp["db"])
    for k, x in enumerate(sp["db"]):
        lo = sp["start_mhz"] + k * step
        assert (x is None) == (lo + step > EDGE - REACH), (lo, x)
    assert max(numbers(still(every, 145.8, 146.6)["spectrum"]["db"])) == PEAK_DB

    # A stretch wider than the scan: its own slots, padded, while they are no more than a scan
    # keeps (the same answer as ever).
    near = still(some, 144.5, 147.5)["spectrum"]
    assert len(near["db"]) == 300 and near["db"][:40] == [None] * 40
    assert (near["start_mhz"], near["stop_mhz"]) == (144.5, 147.5)
    # Far wider: as many slots as a scan keeps, each the strongest level inside it, quickly, and
    # one that reaches private radio has none.
    for hi in (10_000, 10_000_000):
        t0 = time.monotonic()
        far = still(some, 0, hi)["spectrum"]
        assert len(far["db"]) <= SPECTRUM_POINTS and time.monotonic() - t0 < 5, len(far["db"])
    barred = still(some, 140.0, 180.0)["spectrum"]
    step = (barred["stop_mhz"] - barred["start_mhz"]) / len(barred["db"])
    assert len(barred["db"]) == SPECTRUM_POINTS and numbers(barred["db"])  # amateur radio's
    for k, x in enumerate(barred["db"]):
        lo = barred["start_mhz"] + k * step
        assert x is None or lo + step <= EDGE - REACH, (lo, x)
    astride = int((EDGE - barred["start_mhz"]) / step)  # the slot with the band's edge inside
    assert barred["db"][astride] is None
    # And each the strongest level inside it where that may be given: amateur radio's peak.
    ham = job(145.0, 147.0)
    ham["spectrum"]["db"] = levels(145.0, 147.0, peak=HAM)
    ham["spectra"], ham["t"], ham["seconds"] = [ham["spectrum"]], 1.0, 9.0
    held[:] = [("20261201-000000-a.json", ham)]
    peaked = still(some, 140.0, 180.0)["spectrum"]["db"]
    assert len(peaked) == SPECTRUM_POINTS and max(numbers(peaked)) == PEAK_DB

    # A scan of private radio alone, begun inside the stretch: nothing is given, as for none.
    held[:] = [("20261201-000000-a.json", scans["private"])]
    assert still(every, 145.8, 146.6)["spectrum"]["start_mhz"] >= 146.2
    assert still(some, 145.8, 146.6) is None


def look(lo: float, hi: float) -> dict[str, Any]:
    """A look around as ``Look.view`` gives it, with its walk."""
    run = {"lo_mhz": lo, "hi_mhz": hi, "bands": ["x"], "state": "done", "receiver": "a"}
    return {
        "phase": "walk",
        "what": "everything",
        "looked": ["ham", "pmr"],
        "not_looked": [],
        "runs": [run],
        "receivers": [{"id": "a", **run, "phase": "sweep"}],
        "found": {"ham": 1, "pmr": 1},
        "signals": [
            {**signal(HAM, "amateur"), "band": "2m"},
            {**signal(PRIVATE, "private"), "band": "pmr446"},
        ],
        "spectra": [picture(lo, hi)],
        "walk": {
            "windows_done": 1,
            "windows_total": 2,
            "at": [
                {
                    "receiver": "a",
                    "center_mhz": PRIVATE,
                    "span_mhz": 2.0,
                    "finds": [{"mhz": PRIVATE + 0.02}, {"mhz": HAM}],
                },
                {"receiver": "b", "center_mhz": HAM, "span_mhz": 2.0, "finds": []},
            ],
            "places": [
                {"mhz": PRIVATE - 0.2, "seen": True, "rung": None, "waits": None},
                {"mhz": HAM + 0.1, "seen": None, "rung": None, "waits": None},
            ],
        },
    }


def test_a_look_tells_no_place_find_or_power_of_a_kind_not_given(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    monkeypatch.setattr(node.app.radio, "look_view", lambda **_: look(145.0, 147.0))

    seen = call(node, "GET", "/radio/look", some)[1]["look"]
    assert [x["mhz"] for x in seen["signals"]] == [HAM]
    assert seen["runs"] == [{"state": "done", "receiver": "a"}]
    assert "lo_mhz" not in seen["receivers"][0]
    assert "start_mhz" not in seen["spectra"][0] and numbers(seen["spectra"][0]["db"]) == []
    a, b = seen["walk"]["at"]
    assert "center_mhz" not in a and a["finds"] == [{"mhz": HAM}]
    assert b["center_mhz"] == HAM
    assert [p["mhz"] for p in seen["walk"]["places"]] == [HAM + 0.1]

    whole = call(node, "GET", "/radio/look", every)[1]["look"]
    assert whole["walk"]["at"][0]["center_mhz"] == PRIVATE and len(whole["walk"]["places"]) == 2
    assert whole["runs"][0]["lo_mhz"] == 145.0


def line(center_mhz: float, rate: float = 2.0e6, n: int = 1000) -> list[float]:
    return levels(center_mhz - rate / 2e6, center_mhz + rate / 2e6, n)


def test_a_receiver_s_picture_has_no_value_where_a_kind_not_given_is(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    centre = {"a": 145.5, "b": PRIVATE}  # a: amateur radio at its centre; b: private

    def spectrum(app: Any, rid: str) -> dict[str, Any]:
        return {
            "t": 1.0,
            "center_hz": centre[rid] * 1e6,
            "sample_rate": 2.0e6,
            "gain_db": 20,
            "clipped": 0.01,
            "db": line(centre[rid]),
        }

    monkeypatch.setattr(admin, "spectrum", spectrum)

    def get(who: str, rid: str) -> dict[str, Any]:
        return call(node, "GET", f"/receivers/{rid}/spectrum", who)[1]["spectrum"]

    a = get(some, "a")  # 144.5 to 146.5 MHz: its upper quarter is private radio
    assert a["center_hz"] == 145.5e6 and "clipped" not in a
    step = 2.0 / len(a["db"])
    for k, x in enumerate(a["db"]):
        assert (x is None) == (144.5 + (k + 1) * step > EDGE - REACH), k
    # A slot of amateur radio about 10 kHz below private radio: a signal of
    # private radio just above the edge spreads into it.
    assert a["db"][int((EDGE - 0.010 - 144.5) / step)] is None
    assert get(every, "a")["clipped"] == 0.01 and max(get(every, "a")["db"]) == PEAK_DB

    b = get(some, "b")  # centred on private radio: not where, so no level at all
    assert "center_hz" not in b and numbers(b["db"]) == [] and len(b["db"]) == 1000

    # Its waterfall's rows: 255 where there is no value.
    def waterfall(rid: str, since: float | None = None) -> dict[str, Any]:
        lo = centre[rid] * 1e6 - 1e6
        raw = bytes(np.clip(np.array(line(centre[rid], n=1024)) + 120, 0, 254).astype(np.uint8) * 2)
        return {
            "receiver": rid,
            "center_hz": centre[rid] * 1e6,
            "sample_rate": 2.0e6,
            "lo_hz": lo,
            "hi_hz": lo + 2e6,
            "bins": 1024,
            "floor_db": -120.0,
            "step_db": 0.5,
            "rows": [[1.0, base64.b64encode(raw).decode("ascii")]],
        }

    monkeypatch.setattr(node.app.views, "waterfall", waterfall)

    def rows(who: str, rid: str) -> tuple[dict[str, Any], bytes]:
        out = call(node, "GET", f"/receivers/{rid}/waterfall", who)[1]
        return out, base64.b64decode(out["rows"][0][1])

    out, row = rows(some, "a")
    assert out["lo_hz"] == 144.5e6
    for k, x in enumerate(row):
        assert (x == NO_LEVEL) == (144.5 + (k + 1) * 2.0 / 1024 > EDGE - REACH), k
    assert NO_LEVEL not in rows(every, "a")[1]
    out, row = rows(some, "b")
    assert "lo_hz" not in out and set(row) == {NO_LEVEL}


def test_a_hand_tuned_receiver_s_picture_follows_the_same_rule(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    some, every = amateur_leaves(node)
    where = {"a": 145.5, "b": PRIVATE}

    def state(rid: str, **_: Any) -> dict[str, Any]:
        c = where[rid]
        return {
            "id": rid,
            "open": True,
            "mhz": HAM,
            "privacy": "amateur",
            "center_mhz": c,
            "span_mhz": 2.0,
            "scan": None,
            "spectrum": {
                "t": 1.0,
                "start_hz": round((c - 1) * 1e6),
                "stop_hz": round((c + 1) * 1e6),
                "noise_db": -95.0,
                "db": line(c),
            },
        }

    monkeypatch.setattr(node.app.live, "state", state)
    sp = call(node, "GET", "/radio/hand/a", some)[1]["spectrum"]
    assert sp["start_hz"] == 144_500_000 and "noise_db" not in sp
    assert numbers(sp["db"]) and None in sp["db"]
    assert call(node, "GET", "/radio/hand/a", every)[1]["spectrum"]["noise_db"] == -95.0
    sp = call(node, "GET", "/radio/hand/b", some)[1]["spectrum"]
    assert not {"start_hz", "stop_hz", "noise_db"} & set(sp) and numbers(sp["db"]) == []


def test_a_waterfall_line_s_real_level_never_is_the_byte_for_no_value() -> None:
    ring = receiver.Ring(4)
    cut = receiver.LineCut(ring)
    loud = np.full(receiver.LINE_BINS * 2, 1e9)  # far over the top of a line's scale
    for k in range(3):
        cut.frame(loud, 1.0 + k / receiver.LINES_PER_S)
    _, lines = ring.since(0)
    assert len(lines) and int(lines.max()) == NO_LEVEL - 1


def test_a_range_swept_is_judged_at_a_band_s_edge_as_the_log_and_the_marks_judge_one(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A range of utility radio alone (the marine band) whose top sits nearer a band of private
    radio (land mobile, from 157.45 MHz) than a signal centred inside it reaches isn't told to a
    token given utility radio but not private: the one rule for a range,
    ``bandplan.may_tell_range``, the log's and the marks'. Further from the edge, it is told."""
    lo, hi = 156.45, 157.445  # 5 kHz below land mobile's edge
    region = node.app.radio.region()[0]
    utility = frozenset({"broadcast", "utility"})
    inside = {bandplan.privacy_of(f * 1e6, region, 1.0) for f in (lo, (lo + hi) / 2, hi)}
    assert inside == {"utility"}
    assert not bandplan.may_tell_range(utility, lo * 1e6, hi * 1e6, region)
    adm = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/send_out", adm)[0] == 200
    assert call(node, "POST", "/radio/policy/utility", adm, body={"export": True})[0] == 200
    some = token(node, "control")
    for top, told in ((hi, False), (157.3, True)):
        monkeypatch.setattr(node.app.radio, "scan_status", lambda top=top, **_: job(lo, top))
        scan = call(node, "GET", "/radio/scan", some)[1]["scan"]
        assert ("start_mhz" in scan) == told, (top, scan)


# ----------------------------------------------------------------------------------------------
# The rest: the ear, the hand tuner, marks and stations.


def test_the_ear_on_private_radio_tells_a_barred_token_neither_where_nor_who_talks(
    node: Running,
) -> None:
    admin, control = token(node, "admin"), token(node, "control")
    every = token(node, "control", all_kept=True)
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200

    # Aimed at a kind it isn't given: refused, and nothing plays.
    status, data, _ = call(node, "POST", "/radio/ear", control, body={"mhz": ONE})
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "private", data
    assert call(node, "GET", "/radio/ear", every)[1]["ear"] is None
    assert call(node, "POST", "/radio/ear", every, body={"mhz": ONE})[0] == 200
    ear = call(node, "GET", "/radio/ear", control)[1]["ear"]
    assert ear["privacy"] == "private" and not WHERE & set(ear)
    ear = call(node, "GET", "/radio/ear", every)[1]["ear"]
    assert set(ear) >= WHERE and ear["mhz"] == ONE  # a token that reads all kept, here

    body = {"freqs_mhz": [ONE, TWO], "mode": "nfm"}
    status, data, _ = call(node, "POST", "/radio/ear/scan", control, body=body)
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "private", data
    assert call(node, "GET", "/radio/ear", every)[1]["ear"]["scan"] is None  # nothing started
    assert call(node, "POST", "/radio/ear/scan", every, body=body)[0] == 200
    ear = call(node, "GET", "/radio/ear", control)[1]["ear"]
    assert ear["scan"]["freqs_mhz"] == [] and not TALKING & set(ear["scan"])
    assert set(ear) == EAR_GIVEN and set(ear["scan"]) == SCAN_GIVEN
    ear = call(node, "GET", "/radio/ear", every)[1]["ear"]
    assert set(ear["scan"]) >= TALKING and set(ear) >= WHERE


def test_the_radio_view_says_what_is_plugged_in_where_no_receiver_is_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = tmp_path / "bin" / "rtl_test"
    exe.parent.mkdir()
    fake = FAKES_DIR / "rtl_test.py"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_SERIALS", "")
    monkeypatch.setenv("FAKE_RTL_TEST_FAIL", "libusb")  # a listing that fails says why
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    node = Running(make_app(tmp_path))  # no receiver yet: the page offers the dongles
    try:
        status, view, _ = call(node, "GET", "/radio", token(node, "control"))
        assert status == 200 and view["receivers"] == [], view
        page = node.call("GET", "/api/v1/radio")[1]  # as the page's view gives them
        assert view["listing"] and {k: view[k] for k in SETUP_SCREEN} == {
            k: page[k] for k in SETUP_SCREEN
        }, view
    finally:
        node.close()


def test_no_answer_tells_a_token_a_frequency_of_a_kind_it_may_not_be_given(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)

        def ear(who: str) -> dict:
            return call(r, "GET", "/radio/ear", who)[1]["ear"]

        # Amateur radio may leave this Mac; private radio may only be listened to.
        assert call(r, "POST", "/radio/confirmations/amateur/send_out", admin)[0] == 200
        assert call(r, "POST", "/radio/policy/amateur", admin, body={"export": True})[0] == 200
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})

        # On amateur radio over noise, a private mark nearby is offered, not to this token.
        mark = {"freq_hz": round(NEAR * 1e6), "privacy": "private", "state": "here"}
        on_air = {"marks": [{**mark, "name": "Handhelds"}]}
        monkeypatch.setattr(r.app.marks, "view", lambda lo, hi, receiver=None, **_: on_air)
        assert call(r, "POST", "/radio/ear", control, body={"mhz": HAM})[0] == 200
        wait_for(lambda: ear(every)["nearest_mark"] is not None, 20, every=TOKEN_EVERY_S)
        assert ear(control)["mhz"] == HAM and ear(control)["nearest_mark"] is None

        # A scan over both kinds: who talks on the private channel is left out.
        body = {"freqs_mhz": [HAM, NEAR], "mode": "nfm"}
        assert call(r, "POST", "/radio/ear/scan", every, body=body)[0] == 200
        wait_for(lambda: len(ear(every)["scan"]["levels"]) == 2, every=TOKEN_EVERY_S)
        scan = ear(control)["scan"]
        assert set(scan["levels"]) == {f"{HAM:.5f}"} and set(scan["hits"]) <= {f"{HAM:.5f}"}
        assert scan["holding_mhz"] in (None, HAM)
        assert call(r, "DELETE", "/radio/ear/scan", control)[0] == 200

        # Private radio on receiver B, lent to the ear: where B is now is left out everywhere.
        assert call(r, "POST", "/radio/ear", every, body={"mhz": ONE})[0] == 200
        loan = ear(every)["loan"]
        assert loan["receiver"] == "b" and loan["center_mhz"] is not None
        assert ear(control)["loan"]["receiver"] == "b"
        # Where B is now follows the private channel; where it was saved, amateur radio, is given.
        assert "center_mhz" not in ear(control)["loan"]
        assert ear(control)["loan"]["was_mhz"] == 145.0

        def devices(who: str) -> dict[str, dict]:
            return {d["id"]: d for d in call(r, "GET", "/receivers", who)[1]["devices"]}

        assert "span_mhz" not in devices(control)["b"] and "span_mhz" in devices(control)["a"]
        assert "span_mhz" in devices(every)["b"]
        assert "span_mhz" not in call(r, "GET", "/receivers/b", control)[1]
        [b] = [x for x in call(r, "GET", "/radio", control)[1]["receivers"] if x["id"] == "b"]
        assert "span_mhz" not in b and "center_mhz" not in b["loan"]
        assert b["loan"]["was_mhz"] == 145.0
        hand = call(r, "GET", "/radio/hand/b", control)[1]
        assert not {"center_mhz", "span_mhz"} & set(hand)

        status, kept, _ = call(r, "POST", "/radio/ear/keep", control)
        assert status == 200 and kept["words"].startswith("Receiver B stays"), kept
        assert "MHz" not in kept["words"] and "center_mhz" not in kept["moved"]["receiver"]
    finally:
        r.close()


def test_what_a_token_aims_at_a_kind_it_may_not_be_given_is_refused_and_no_place_of_it_told(
    node: Running,
) -> None:
    admin, every = token(node, "admin"), token(node, "control", all_kept=True)
    mine, theirs = token(node, "control"), token(node, "control")
    assert call(node, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
    hand = {"mhz", "center_mhz", "span_mhz"}

    # Receiver b is saved at 446.1 MHz, inside the walkie-talkie band: that place isn't told.
    def devices(who: str) -> dict[str, dict]:
        return {d["id"]: d for d in call(node, "GET", "/receivers", who)[1]["devices"]}

    assert devices(theirs)["a"]["center_mhz"] == 92.0 and devices(every)["b"]["center_mhz"] == 446.1
    assert not {"center_mhz", "saved_span_mhz", "span_mhz"} & set(devices(theirs)["b"])
    [b] = [x for x in call(node, "GET", "/radio", theirs)[1]["receivers"] if x["id"] == "b"]
    assert not {"center_mhz", "saved_span_mhz", "span_mhz"} & set(b)
    assert not hand & set(call(node, "GET", "/radio/hand/b", theirs)[1])
    # Saved where no band plan lists any radio, which counts as private: not told either.
    unlisted = 300.0
    status, moved, _ = call(node, "POST", "/receivers/a/move", every, body={"center_mhz": unlisted})
    assert status == 200, moved
    assert devices(every)["a"]["center_mhz"] == unlisted
    assert "center_mhz" not in devices(theirs)["a"]

    # Tuning there by hand: refused, nothing tuned. Tuned there by a token given that kind,
    # where is told to neither the token not given it nor another.
    status, st, _ = call(node, "POST", "/radio/hand/b", mine, body={"mhz": ONE})
    assert status == 403 and st["code"] == "not_given" and st["kind"] == "private", st
    assert not call(node, "GET", "/radio/hand/b", every)[1]["open"]
    assert call(node, "POST", "/radio/hand/b", every, body={"mhz": ONE})[0] == 200
    assert call(node, "GET", "/radio/hand/b", every)[1]["mhz"] == ONE
    assert not hand & set(call(node, "GET", "/radio/hand/b", mine)[1])
    assert not hand & set(call(node, "GET", "/radio/hand/b", theirs)[1])
    # Nor is a station made of what it is tuned to.
    before = {s.id for s in node.app.config.stations}
    status, st, _ = call(node, "POST", "/radio/hand/b/station", mine, body={"name": "Walkie"})
    assert status == 403 and st["code"] == "not_given" and st["kind"] == "private", st
    # The request never said where it is tuned, and the refusal doesn't either.
    assert "MHz" not in st["error"] and st["error"] == str(found.refused_at(None, "private"))
    assert {s.id for s in node.app.config.stations} == before

    # A scan holding a channel of that kind: refused, naming the kind, nothing started. Its
    # channels, listed by a token given the kind, are told to no other.
    body = {"freqs_mhz": [ONE, TWO], "mode": "nfm"}
    status, st, _ = call(node, "POST", "/radio/hand/b/scan", mine, body=body)
    assert status == 403 and st["code"] == "not_given" and st["kind"] == "private", st
    assert call(node, "GET", "/radio/hand/b", every)[1].get("scan") is None
    assert call(node, "POST", "/radio/hand/b/scan", every, body=body)[0] == 200
    for who in (mine, theirs):
        other = call(node, "GET", "/radio/hand/b", who)[1]
        assert other["scan"]["freqs_mhz"] == [] and not hand & set(other)
    assert call(node, "DELETE", "/radio/hand/b", every)[0] == 200

    # The ear's scan, listed by another token: its channels of that kind are left out.
    assert call(node, "POST", "/radio/ear/scan", every, body=body)[0] == 200
    assert call(node, "GET", "/radio/ear", mine)[1]["ear"]["scan"]["freqs_mhz"] == []
    assert call(node, "GET", "/radio/ear", every)[1]["ear"]["scan"]["freqs_mhz"] == [ONE, TWO]


def test_what_is_aimed_at_a_kind_not_given_is_refused_as_what_was_found_or_heard_is(
    node: Running,
) -> None:
    """Notes, tuning, Hear it and the hand tuner refuse a frequency of a kind of radio the token
    isn't given with the domain's refusal, the one naming what was heard refuses with: 403,
    code not_given with the kind, in the same words."""
    hz = round(ONE * 1e6)  # a walkie-talkie channel: private radio
    with pytest.raises(refusal.Refusal) as heard:
        found.given_at(node.app, hz, frozenset({"broadcast"}))
    aimed = found.refused_at(hz, "private")
    assert isinstance(aimed, refusal.Refusal)
    assert (str(aimed), aimed.code, aimed.extra) == (
        str(heard.value),
        heard.value.code,
        heard.value.extra,
    )
    mine = token(node, "control")
    asks = (
        ("POST", f"/radio/heard/{hz}", {"name": "Walkie"}),  # radio/found.py's given_at
        ("POST", f"/radio/notes/{hz}", {"note": "busy"}),
        ("POST", "/radio/tune", {"mhz": ONE}),
        ("POST", "/radio/ear", {"mhz": ONE, "mode": "nfm"}),
        ("POST", "/radio/hand/b", {"mhz": ONE}),
    )
    refused = {**aimed.extra, "error": str(aimed), "code": "not_given"}
    for method, path, body in asks:
        status, answer, _ = call(node, method, path, mine, body=body)
        assert (status, answer) == (403, refused), path


def test_the_terms_answer_before_what_is_aimed_for_the_ear_and_the_hand_tuner(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Until the terms of use are accepted, the ear and the hand tuner answer 409 terms, also
    to a token aiming them at a kind of radio it isn't given, or at a receiver there isn't:
    one order for every route that opens a receiver."""
    from wavescribe import terms

    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)
    mine = token(node, "control")
    asks = (
        ("POST", "/radio/ear", {"mhz": ONE, "mode": "nfm"}),
        ("POST", "/radio/ear/scan", {"freqs_mhz": [ONE], "mode": "nfm"}),
        ("POST", "/radio/hand/b", {"mhz": ONE}),
        ("POST", "/radio/hand/b/scan", {"freqs_mhz": [ONE]}),
        ("POST", "/radio/hand/nowhere", {"mhz": ONE}),
    )
    for method, path, body in asks:
        status, answer, _ = call(node, method, path, mine, body=body)
        assert (status, answer.get("code")) == (409, "terms"), (path, answer)


def test_a_note_is_judged_where_it_is_kept_on_its_band_s_raster(node: Running) -> None:
    """A note is kept on its band's raster, as a watch's catches have it: one sent just below
    the 433 MHz devices' band, in amateur radio's 70 cm band, is kept on that band's first
    channel, which is private radio. A token given amateur radio but not private is refused it
    (not_given) and nothing is noted; a token given every kind notes it there."""
    from wavescribe.radio.watch import on_raster

    control, every = amateur_leaves(node)
    region = node.app.radio.region()[0]
    sent = 433_043_750
    kept = on_raster(sent, region)
    kinds = (bandplan.privacy_of(sent, region), bandplan.privacy_of(kept, region))
    assert kinds == ("amateur", "private"), kinds
    before = node.app.radio.catalog.notes()
    status, out, _ = call(node, "POST", f"/radio/notes/{sent}", control, body={"note": "busy"})
    assert (status, out["code"], out["kind"]) == (403, "not_given", "private"), out
    assert node.app.radio.catalog.notes() == before
    assert call(node, "POST", f"/radio/notes/{sent}", every, body={"note": "busy"})[0] == 200
    assert node.app.radio.catalog.notes()[kept]["note"] == "busy"


def test_a_lent_receiver_tells_where_it_was_saved_by_that_place_s_own_kind(node: Running) -> None:
    """Receiver b, saved at 446.1 MHz (private radio), is lent to the ear for broadcast FM: a token
    given broadcast radio only is told where the loan has b now, not where b was saved, in the
    ear's loan, in /receivers and in /radio; a token that reads all kept is told both."""
    control, every = token(node, "control"), token(node, "control", all_kept=True)
    body = {"mhz": FM, "receiver": "b"}
    status, data, _ = call(node, "POST", "/radio/ear", control, body=body)
    assert status == 200, data
    try:
        mine = call(node, "GET", "/radio/ear", control)[1]["ear"]["loan"]
        full = call(node, "GET", "/radio/ear", every)[1]["ear"]["loan"]
        assert full["receiver"] == "b" and full["was_mhz"] == 446.1, full
        assert "was_mhz" not in mine and mine["center_mhz"] == full["center_mhz"], mine

        def row(who: str) -> dict:  # /radio's row, which carries the loan
            receivers = call(node, "GET", "/radio", who)[1]["receivers"]
            return next(x for x in receivers if x["id"] == "b")

        assert "was_mhz" not in row(control)["loan"] and "center_mhz" not in row(control)
        assert row(control)["loan"]["center_mhz"] == full["center_mhz"]
        assert row(every)["loan"]["was_mhz"] == 446.1
        [b] = [x for x in call(node, "GET", "/receivers", control)[1]["devices"] if x["id"] == "b"]
        assert "center_mhz" not in b and b["span_mhz"] is not None, b  # the saved place apart
    finally:
        assert call(node, "DELETE", "/radio/ear", control)[0] == 200


def test_what_happened_leaves_out_a_kind_of_radio_inside_a_band_of_another(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A band watch on ship radio caught private radio between its channels: a token given
    utility radio is told of the band and of what is utility radio in it, not of that."""
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))  # as it was after
    admin, control = token(node, "admin"), token(node, "control")
    every = token(node, "control", all_kept=True)
    for kind, act in (("private", "listen"), ("private", "keep_more"), ("utility", "send_out")):
        assert call(node, "POST", f"/radio/confirmations/{kind}/{act}", admin)[0] == 200
    for kind, policy in (("private", {"text_days": 3}), ("utility", {"export": True})):
        assert call(node, "POST", f"/radio/policy/{kind}", admin, body=policy)[0] == 200
    caught(node.app.store, BETWEEN, "private", "marine")
    caught(node.app.store, MARINE_16, "utility", "marine")

    def told(who: str) -> dict[str, list[str]]:
        view = call(node, "GET", "/radio/events?hours=1", who)[1]
        return {b["band"]: sorted(e["privacy"] for e in b["events"]) for b in view["bands"]}

    assert told(every) == {"marine": ["private", "utility"]}
    assert told(control) == {"marine": ["utility"]}


def test_keeping_a_lent_receiver_tells_no_place_of_a_kind_the_token_may_not_be_given(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """Receiver B, saved at 145.0 MHz (amateur radio), is lent to the ear for a walkie-talkie
    channel and kept there, by either way of keeping it: to a token given neither kind, the
    answer tells neither where B stays nor where it was; to one that reads all kept, both."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})

        def saved(rid: str) -> float:
            devices = call(r, "GET", "/receivers", every)[1]["devices"]
            return next(d["center_mhz"] for d in devices if d["id"] == rid)

        for who, keep in (
            (control, "/radio/ear/keep"),
            (control, "/receivers/b/loan/keep"),
            (every, "/radio/ear/keep"),
        ):
            assert call(r, "POST", "/radio/ear", every, body={"mhz": ONE})[0] == 200
            assert call(r, "GET", "/radio/ear", every)[1]["ear"]["loan"]["receiver"] == "b"
            status, kept, _ = call(r, "POST", keep, who)
            assert status == 200, kept
            stays, was = kept["moved"]["receiver"], kept["moved"]["undo"]
            if who == every:
                assert "MHz" in kept["words"] and stays["center_mhz"] == saved("b")
                assert was["center_mhz"] == 145.0
            else:
                assert kept["words"].startswith("Receiver B stays where it went."), keep
                assert "center_mhz" not in stays and "center_mhz" not in was, keep
            assert call(r, "DELETE", "/radio/ear", who)[0] == 200
            assert call(r, "POST", "/receivers/b/undo", admin)[0] == 200
            wait_for(lambda: saved("b") == 145.0, every=TOKEN_EVERY_S)
    finally:
        r.close()


def test_a_station_that_keeps_a_lent_receiver_tells_no_place_the_token_may_not_be_given(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """Receiver B is lent to the ear for a walkie-talkie channel, and a station on another channel
    in its window is made there, by tuning it or adding it: the loan is kept as B's place, which
    the ear set, not the token. A token given no private radio is refused making it (not_given):
    nothing is made, nothing moves. To one that reads all kept, the answer tells where B is and
    where it was."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})

        def saved(rid: str) -> float:
            devices = call(r, "GET", "/receivers", every)[1]["devices"]
            return next(d["center_mhz"] for d in devices if d["id"] == rid)

        ways = {
            "/radio/tune": {"device": "b", "mhz": TWO, "language": "es-ES"},
            "/stations": {"device": "b", "mhz": [TWO], "mode": "nfm", "language": "es-ES"},
        }
        rounds = [(who, way) for who in (control, every) for way in ways.items()]
        for n, (who, (made_by, body)) in enumerate(rounds):
            assert call(r, "POST", "/radio/ear", every, body={"mhz": ONE})[0] == 200
            assert call(r, "GET", "/radio/ear", every)[1]["ear"]["loan"]["receiver"] == "b"
            body = {**body, "name": f"Channel {n}", "start": True}
            had = len(r.app.config.stations)
            status, made, _ = call(r, "POST", made_by, who, body=body)
            if who == control:
                assert status == 403 and made["code"] == "not_given", made
                assert made["kind"] == "private" and len(r.app.config.stations) == had
                assert call(r, "GET", "/radio/ear", every)[1]["ear"]["loan"]["receiver"] == "b"
                assert call(r, "DELETE", "/radio/ear", admin)[0] == 200
                continue
            assert status == 200, made
            kept, writing = made["loan_kept"], made["receiver"]
            stays, was = kept["moved"]["receiver"], kept["moved"]["undo"]
            assert kept["receiver"] == "b" and writing["id"] == "b", made
            if who == every:
                assert "MHz" in kept["words"] and stays["center_mhz"] == saved("b")
                assert was["center_mhz"] == 145.0 and writing["center_mhz"] == saved("b")
            else:
                assert kept["words"].startswith("Receiver B stays where it went."), made_by
                assert "center_mhz" not in {**stays, **was, **writing}, made_by
            assert call(r, "DELETE", "/stations/" + made["id"], every)[0] == 200
            assert call(r, "DELETE", "/radio/ear", admin)[0] == 200
            assert call(r, "POST", "/receivers/b/undo", admin)[0] == 200
            wait_for(lambda: saved("b") == 145.0, every=TOKEN_EVERY_S)
    finally:
        r.close()


def test_no_place_where_a_receiver_sits_on_a_kind_not_given_though_what_it_plays_is(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """A token given broadcast and private radio, not amateur radio: Hear it plays a private
    channel just above the amateur 2 m band on receiver B, borrowed for it from 100 MHz, whose
    centre then sits inside that amateur band. Neither /receivers nor keeping the loan tells it
    where B sits, though what plays there is a kind it is given; where B was (broadcast) is
    told. A token given every kind is told both."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)
        for act in ("listen", "send_out"):
            assert call(r, "POST", f"/radio/confirmations/private/{act}", admin)[0] == 200
        assert call(r, "POST", "/radio/policy/private", admin, body={"export": True})[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})
        assert call(r, "POST", "/receivers/b/move", admin, body={"center_mhz": 100.0})[0] == 200

        def b(who: str) -> dict:
            return call(r, "GET", "/receivers/b", who)[1]

        assert call(r, "POST", "/radio/ear", control, body={"mhz": ABOVE_2M})[0] == 200
        played = call(r, "GET", "/radio/ear", control)[1]["ear"]
        assert played["mhz"] == ABOVE_2M and played["loan"]["receiver"] == "b", played
        centre = call(r, "GET", "/radio/ear", every)[1]["ear"]["loan"]["center_mhz"]
        assert bandplan.privacy_of(round(centre * 1e6), r.app.radio.region()[0]) == "amateur"
        assert "span_mhz" not in b(control) and b(control)["center_mhz"] == 100.0
        assert b(every)["span_mhz"] is not None

        status, kept, _ = call(r, "POST", "/radio/ear/keep", control)
        assert status == 200, kept
        assert "center_mhz" not in kept["moved"]["receiver"], kept
        assert kept["moved"]["undo"]["center_mhz"] == 100.0, kept
        assert not {"center_mhz", "span_mhz", "saved_span_mhz"} & set(b(control))
        assert b(every)["center_mhz"] == centre
        # Setting it aside answers with the receiver as /receivers gives it to that token.
        aside = "/receivers/b/set-aside"
        status, answer, _ = call(r, "POST", aside, control, body={"on": True})
        assert status == 200, answer
        assert not {"center_mhz", "span_mhz", "saved_span_mhz"} & set(answer["receiver"])
        status, answer, _ = call(r, "POST", aside, every, body={"on": False})
        assert status == 200 and answer["receiver"]["center_mhz"] == centre, answer
    finally:
        r.close()


def test_a_kind_of_radio_this_version_doesn_t_know_counts_as_private_for_the_hand_tuner(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/private/send_out", admin)[0] == 200
    assert call(node, "POST", "/radio/policy/private", admin, body={"export": True})[0] == 200
    tuned = {"id": "b", "open": True, "mhz": ONE, "privacy": "a-kind-not-known", "signal_db": -40}
    monkeypatch.setattr(node.app.live, "state", lambda rid, **_: dict(tuned))
    # Given private radio, a token is given what is tuned to a kind counted as private.
    hand = call(node, "GET", "/radio/hand/b", token(node, "control"))[1]
    assert hand["signal_db"] == -40 and hand["mhz"] == ONE, hand


NAME = "kestrel"  # the walkie-talkie station's name, lower case: no band plan label holds it


@pytest.fixture
def hidden(tmp_path: Path, sky: Path):  # noqa: F811 (the fixture, imported above)
    """Receiver b on the walkie-talkie band, with a station there made by a token given every
    kind: a station a token given broadcast radio only can't see. The app and its id."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin = token(r, "admin")
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
        assert call(r, "POST", "/receivers/b/move", admin, body={"center_mhz": 446.1})[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})
        body = {"device": "b", "mhz": ONE, "name": "Kestrel", "language": "es-ES"}
        every = token(r, "admin", all_kept=True)
        status, made, _ = call(r, "POST", "/radio/tune", every, body=body)
        assert status == 200, made
        yield r, made["id"]
    finally:
        r.close()


def test_a_setting_names_the_stations_it_was_saved_with_and_goes_back_as_read(
    hidden: tuple[Running, str],
) -> None:
    """A rule, an output and the digest schedule name the stations they were saved with, one a
    token can't see among them, to a token that may read them: sent back as it was read, none
    names fewer, since an empty list means every station."""
    r, sid = hidden
    admin, saved = token(r, "admin"), ["valley", sid]
    rule = {"id": "bridge", "terms": {"de": ["Brücke"]}, "stations": saved}
    output = {"id": "home", "url": "http://automation.test/hook", "stations": saved}
    schedule = {"every_minutes": 60, "stations": saved, "language": "en"}
    every = token(r, "admin", all_kept=True)
    for path, body in (("/rules", rule), ("/outputs", output), ("/digest/schedule", schedule)):
        assert call(r, "POST", path, every, body=body)[0] == 200, path

    def read() -> tuple[dict, dict, dict]:
        rules = call(r, "GET", "/rules", admin)[1]["rules"]
        outputs = call(r, "GET", "/outputs", admin)[1]["outputs"]
        table = call(r, "GET", "/digest/schedule", admin)[1]["schedule"]
        return (
            next(x for x in rules if x["id"] == "bridge"),
            next(x for x in outputs if x["id"] == "home"),
            table,
        )

    for _ in range(2):  # as saved; then again, each sent back as it was read
        shown_rule, shown_output, shown_schedule = read()
        assert shown_rule["stations"] == shown_output["stations"] == saved
        assert shown_schedule["stations"] == saved
        assert call(r, "POST", "/rules", admin, body=shown_rule)[0] == 200
        back = {k: v for k, v in shown_output.items() if k != "status"}
        assert call(r, "POST", "/outputs", admin, body=back)[0] == 200
        assert call(r, "POST", "/digest/schedule", admin, body=shown_schedule)[0] == 200
    # What the rules' answer works out beside them (the languages no rule covers, by station)
    # leaves the station out as any answer does.
    assert sid in json.dumps(call(r, "GET", "/rules", every)[1]["uncovered"])
    assert sid not in json.dumps(call(r, "GET", "/rules", admin)[1]["uncovered"])


def test_an_output_saved_is_answered_as_saved_and_goes_back_as_answered(
    hidden: tuple[Running, str],
) -> None:
    """Saving an output answers with the output as it was saved, the stations it names with a
    station a token can't see among them: sent back as it was answered, it names none fewer."""
    r, sid = hidden
    admin, saved = token(r, "admin"), ["valley", sid]
    output = {"id": "home", "url": "http://automation.test/hook", "stations": saved}
    assert call(r, "POST", "/outputs", token(r, "admin", all_kept=True), body=output)[0] == 200
    answer = output
    for _ in range(2):  # sent as it was saved; then again, as it was answered
        status, answer, _ = call(r, "POST", "/outputs", admin, body=answer)
        assert status == 200 and answer["stations"] == saved, answer
    assert (
        next(o for o in r.app.outputs_view()["outputs"] if o["id"] == "home")["stations"] == saved
    )


def test_an_alert_first_heard_on_a_station_a_token_can_t_see_is_no_event_to_it(
    hidden: tuple[Running, str],
) -> None:
    """On the events stream (and so to the agent tools' wait for events), as in ``GET
    /alerts``: an alert first heard on a station the token can't see is left out whole, and one
    first heard on another names only the stations the token sees. Private radio's alerts may
    pass here, so the feed's own rule (an alert of a kind whose alerts stay here leaves without
    its stations) doesn't take them out."""
    from wavescribe.alerts import Alert

    r, sid = hidden
    assert call(r, "POST", "/radio/confirmations/private/send_out", token(r, "admin"))[0] == 200
    read, now = token(r), time.time()
    conn = http.client.HTTPConnection(*r.server.server_address, timeout=10)
    path = "/api/v1/events?events=alert&format=ndjson"
    conn.request("GET", path, headers={"Authorization": f"Bearer {read}"})
    resp = conn.getresponse()
    seen: list[dict] = []
    try:
        assert resp.status == 200
        for rule, ids in (("first-hidden", [sid, "valley"]), ("first-seen", ["valley", sid])):
            privacy = ["private" if s == sid else "broadcast" for s in ids]
            alert = Alert(
                rule, "high", ids, "de-DE", "Wasser", ["Wasser"], now, now, privacy=privacy
            )
            r.app.hub.on_alert(alert.payload())
        while not seen or seen[-1]["rule"] != "first-seen":
            line = resp.readline()
            assert line, "the stream ended"
            if line.strip():
                seen.append(json.loads(line))
    finally:
        resp.close()
        conn.close()
    assert [e["rule"] for e in seen] == ["first-seen"], seen
    assert [s["id"] for s in seen[0]["stations"]] == ["valley"]
    assert sid not in json.dumps(seen) and NAME not in json.dumps(seen).lower()


def test_health_never_names_the_trouble_of_a_station_a_token_can_t_see(
    hidden: tuple[Running, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walkie-talkie station loses its signal: Health says so, naming it, to a token given
    every kind, and to one given broadcast radio only says nothing of it, as ``GET /status``
    and the feed don't; nor does it list the station among those followed from elsewhere."""
    from wavescribe.web import server

    r, sid = hidden
    hub, real = r.app.hub, r.app.hub.status
    lost = {"error": "no signal", "reconnects": 3}
    monkeypatch.setattr(server, "PROBLEM_AFTER_S", 0.0)

    def status() -> dict:
        now = real()
        return {**now, "stations": {**now["stations"], sid: lost}}

    monkeypatch.setattr(hub, "status", status)
    # And as followed from another machine: how each such station stands, by its id.
    standing = {sid: {"connected": False, "reconnects": 3}, "valley": {"connected": True}}
    monkeypatch.setattr(r.app, "remote_status", lambda: standing)
    every = call(r, "GET", "/health", token(r, "control", all_kept=True))[1]
    assert every["state"] == "problem" and NAME in str(every["problem"]).lower(), every
    assert set(every["remote"]) == {sid, "valley"}
    seen = call(r, "GET", "/health", token(r, "control"))[1]
    assert NAME not in json.dumps(seen).lower() and sid not in json.dumps(seen), seen["problem"]
    assert set(seen["remote"]) == {"valley"}
    assert (seen["state"], seen["problem"]) == tuple(
        call(r, "GET", "/status", token(r))[1][k] for k in ("state", "problem")
    )


def test_health_counts_and_names_no_station_a_token_can_t_see_once_it_has_spoken(
    hidden: tuple[Running, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walkie-talkie station says a line, which waits for a rule in words, and then falls
    behind, and its translation is paused: Health counts its lag and its waiting checks and
    names it as the machine falls behind, to a token given every kind; to one given broadcast
    radio only, none of it is there, and "a station" falls behind."""
    r, sid = hidden
    pipeline, rules = r.app.pipeline, r.app.llm_rules
    assert rules is not None
    said = result(sid, "Agua cortada en el puente", time.time() - 5, "es-ES")
    said.station = r.app.config.get(sid)
    pipeline._finish(said)  # written down: its lag is counted
    monkeypatch.setattr(rules, "rules_for", lambda _sid: ["a rule in words"])
    rules.on_transcript(said)  # waiting for the rule's check
    since = time.time() - 60
    monkeypatch.setattr(pipeline, "_waiting", lambda: ({sid: since}, {}, None))
    every = call(r, "GET", "/health", token(r, "control", all_kept=True))[1]
    assert sid in every["pipeline"]["lag"] and sid in every["llm_rules"]["waiting"], every
    assert "Kestrel" in every["pipeline"]["load"]["reason"], every["pipeline"]["load"]
    seen = call(r, "GET", "/health", token(r, "control"))[1]
    assert sid not in json.dumps(seen) and NAME not in json.dumps(seen).lower(), seen
    load = seen["pipeline"]["load"]
    assert load["state"] == "behind" and load["reason"].endswith(" behind on a station"), load
    monkeypatch.setattr(pipeline, "_waiting", lambda: ({}, {}, None))
    paused = [SimpleNamespace(station_id=sid, remote=False, name="Kestrel")]
    monkeypatch.setattr(pipeline._pauses, "all", lambda: paused)
    every = call(r, "GET", "/health", token(r, "control", all_kept=True))[1]
    assert "Translation paused on Kestrel" in every["pipeline"]["load"]["reason"], every
    seen = call(r, "GET", "/health", token(r, "control"))[1]
    assert sid not in json.dumps(seen) and NAME not in json.dumps(seen).lower(), seen
    assert seen["pipeline"]["load"]["reason"].startswith("Translation paused on a station:")


def test_a_retune_s_question_names_no_station_a_token_can_t_see(
    hidden: tuple[Running, str],
) -> None:
    """Retuning receiver b, which writes the walkie-talkie station, asks first (code retune):
    to a token given every kind it names the station, in its sentence and its holders; to one
    given broadcast radio only it says "a station", and its holders name none."""
    r, sid = hidden
    body = {"center_mhz": 92.0}
    wait_for(lambda: sid in r.app.running(), 20)
    status, every, _ = call(r, "POST", "/receivers/b", token(r, "control", all_kept=True), body)
    assert (status, every["code"]) == (409, "retune") and every["holders"] == ["Kestrel"], every
    status, seen, _ = call(r, "POST", "/receivers/b", token(r, "control"), body=body)
    assert (status, seen["code"]) == (409, "retune"), seen
    assert seen["holders"] == [] and "a station" in seen["error"]
    assert NAME not in json.dumps(seen).lower() and sid not in json.dumps(seen)
    assert next(d for d in r.app.config.devices if d.id == "b").center_hz == 446_100_000


def test_a_station_is_judged_by_the_kind_it_would_be_made_in(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """To a token given utility radio but not private, a station whose settings make it private
    radio, though its frequency alone is of a kind given, is refused (not_given) and none is
    made: by its floor, by a channel wider than its band's, as wide as broadcast FM, a remote
    one stated private. Nor is a station of its own changed into one. The same station made as
    its band makes it is."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        for done in ("listen", "send_out"):
            path = f"/radio/confirmations/utility/{done}"
            assert call(r, "POST", path, admin)[0] == 200
        assert call(r, "POST", "/radio/policy/utility", admin, body={"export": True})[0] == 200
        moved = call(r, "POST", "/receivers/b/move", admin, body={"center_mhz": 157.0})
        assert moved[0] == 200, moved
        marine = {"device": "b", "mhz": [MARINE], "mode": "nfm", "language": "fr-FR"}
        far = {"remote": "http://127.0.0.1:9", "remote_station": "x", "language": "fr-FR"}
        ways = {
            "Floor": {"device": "a", "fm_mhz": [92.4], "privacy_floor": "private"},
            "Wider": {**marine, "channel_khz": 30},
            "Broad": {**marine, "mode": "wfm"},
            "Far": {**far, "privacy": "private"},
        }
        had = {s.id for s in r.app.config.stations}
        for name, body in ways.items():
            status, out, _ = call(r, "POST", "/stations", control, body={**body, "name": name})
            assert status == 403 and out["code"] == "not_given" and out["kind"] == "private", out
            assert out["error"] == str(found.refused_at(None, "private")), out
            assert {s.id for s in r.app.config.stations} == had, name

        status, made, _ = call(r, "POST", "/stations", control, body={**marine, "name": "Pier"})
        assert status == 200 and made["privacy"] == "utility", made
        for change in ({"channel_khz": 30}, {"mode": "wfm"}, {"privacy_floor": "private"}):
            status, out, _ = call(r, "POST", f"/stations/{made['id']}", control, body=change)
            assert status == 403 and out["code"] == "not_given" and out["kind"] == "private", out
            assert r.app.config.get(made["id"]).privacy == "utility", change
    finally:
        r.close()


def test_no_token_s_request_confirms_a_kind_of_radio(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """``acknowledge`` sent with a token, even one given every kind, to each route that makes,
    tunes or hears radio confirms nothing: utility radio, which nobody confirmed, is refused
    (acknowledge, naming the call that confirms it) wherever it is asked for, and is still not
    confirmed after. Confirming is its own call, an admin token's."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, every = token(r, "admin"), token(r, "control", all_kept=True)
        moved = call(r, "POST", "/receivers/b/move", admin, body={"center_mhz": 157.0})
        assert moved[0] == 200, moved
        asks = {
            "/stations": {"device": "b", "mhz": [MARINE], "mode": "nfm", "name": "Pier"},
            "/stations/valley": {"fm_mhz": [], "mhz": [MARINE], "mode": "nfm"},
            "/radio/tune": {"device": "b", "mhz": MARINE, "mode": "nfm"},
            "/radio/hand/b": {"mhz": MARINE, "mode": "nfm"},
            "/radio/ear": {"mhz": MARINE, "mode": "nfm", "receiver": "b"},
            "/radio/ear/scan": {"freqs_mhz": [MARINE], "mode": "nfm", "receiver": "b"},
        }
        for path, body in asks.items():
            status, out, _ = call(r, "POST", path, every, body={**body, "acknowledge": True})
            assert (status, out.get("code")) == (409, "acknowledge"), (path, out)
            assert out["confirm"].startswith("POST /api/v1/radio/confirmations/utility/listen")
            assert not confirmations.confirmed("utility", "listen"), path
        assert r.app.config.get("valley").privacy == "broadcast"
    finally:
        r.close()


def test_a_station_of_a_kind_a_token_isn_t_given_is_none_to_it_and_none_is_made(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """To a token given broadcast radio only, making a walkie-talkie station, by tuning or by
    adding it, is refused (not_given) and nothing is made. One made by a token given every kind
    is no station to it: not listed, not counted, on no receiver's list, and each route by its
    id answers as for an id no station has; nothing of it is touched."""
    r = radio_app(tmp_path, stations(devices=(A, B)), ["valley"])
    try:
        admin, control = token(r, "admin"), token(r, "control")
        every = token(r, "control", all_kept=True)
        monkeypatch.setattr(r.server, "api_limits", Unlimited(), raising=False)  # not the rate
        assert call(r, "POST", "/radio/confirmations/private/listen", admin)[0] == 200
        assert call(r, "POST", "/receivers/b/move", admin, body={"center_mhz": 446.1})[0] == 200
        wait_for(lambda: r.app.running() == {"valley"})
        had = {s.id for s in r.app.config.stations}
        ways = {
            "/radio/tune": {"device": "b", "mhz": ONE},
            "/stations": {"device": "b", "mhz": [ONE], "mode": "nfm"},
        }
        for made_by, body in ways.items():
            body = {**body, "name": "Kestrel", "language": "es-ES"}
            status, out, _ = call(r, "POST", made_by, control, body=body)
            assert status == 403 and out["code"] == "not_given" and out["kind"] == "private", out
            assert {s.id for s in r.app.config.stations} == had
        # Nor is one of its own stations moved there.
        body = {"fm_mhz": [], "mhz": [ONE], "mode": "nfm"}
        status, out, _ = call(r, "POST", "/stations/valley", control, body=body)
        assert status == 403 and out["code"] == "not_given" and out["kind"] == "private", out
        assert next(s for s in r.app.config.stations if s.id == "valley").privacy == "broadcast"

        body = {"device": "b", "mhz": ONE, "name": "Kestrel", "language": "es-ES"}
        status, made, _ = call(r, "POST", "/radio/tune", every, body=body)
        assert status == 200, made
        sid = made["id"]
        wait_for(lambda: sid in r.app.running(), 20)

        def listed(who: str) -> set[str]:
            return {s["id"] for s in call(r, "GET", "/stations", who)[1]["stations"]}

        assert sid in listed(every) and listed(control) == listed(every) - {sid}
        counted = call(r, "GET", "/status", control)[1]["stations"]
        assert counted == call(r, "GET", "/status", every)[1]["stations"] - 1
        # Nor named where a model it uses can't be removed, nor by id in the models' and the
        # pipeline's lists.
        used = [
            m["id"] for m in call(r, "GET", "/models", every)[1]["models"] if sid in m["in_use"]
        ]
        removal = [f"/models/{m}/remove" for m in used]
        assert removal, "a model the station uses"
        for path in ("/receivers", "/radio", "/stations", "/models", "/health", *removal):
            said = json.dumps(call(r, "GET", path, control)[1]).lower()
            assert NAME not in said and f'"{sid}"' not in said, path
        assert NAME in json.dumps(call(r, "GET", "/receivers", every)[1]).lower()
        assert NAME in json.dumps(call(r, "GET", removal[0], every)[1]).lower()

        routes = [
            ("GET", "/stations/{}", None),
            ("POST", "/stations/{}", {"disabled": True}),
            ("POST", "/stations/{}/confirm", {}),
            ("POST", "/stations/{}/start", {}),
            ("POST", "/stations/{}/stop", None),
            ("GET", "/stations/{}/rds", None),
            ("DELETE", "/stations/{}", None),
        ]
        for method, path, body in routes:  # an admin token, as barred: each route lets it in
            hidden = call(r, method, path.format(sid), admin, body=body)
            nobody = call(r, method, path.format("nobody"), admin, body=body)
            assert hidden[0] == nobody[0] == 404 and hidden[1]["code"] == "not_found", path
            assert hidden[1]["error"].replace(sid, "?") == nobody[1]["error"].replace("nobody", "?")
        assert sid in r.app.running() and sid in {s.id for s in r.app.config.stations}
    finally:
        r.close()


SAID, SAID_EN = "die Brücke ist gesperrt", "the bridge is closed"


def said(answer: Any) -> str:
    """An answer as text, its letters as they are (``SAID`` has one past ASCII)."""
    return json.dumps(answer, ensure_ascii=False)


def kept_at_home() -> dict:
    """A station kept at home (``privacy_floor``) on broadcast FM, on receiver a."""
    return file_with(
        device=[{"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20}],
        station=[
            {
                "id": "valley",
                "name": "Valley",
                "language": "de-DE",
                "fm_mhz": [92.4],
                "privacy_floor": "private",
                "acknowledge": True,
            }
        ],
    )


def test_a_mark_s_ladder_quotes_nothing_of_a_station_kept_at_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A station kept at home (``privacy_floor``) on a broadcast frequency runs beside a
    broadcast mark: the mark's ladder quotes what it said, and its translation, only to a token
    that reads everything kept here; to any other token, nothing of that station."""
    r = Running(make_app(tmp_path, stations=kept_at_home()))
    try:
        app = r.app
        assert next(s for s in app.config.stations if s.id == "valley").privacy == "private"
        monkeypatch.setattr(app, "running", lambda: {"valley"})
        monkeypatch.setattr(app.pipeline, "sounds", lambda: {"valley": (0.9, None)})
        now = time.time()
        line = result("valley", SAID, now, lang="de-DE", en=SAID_EN)
        app.store.add_transcript(line)
        app.store.add_translations(line)
        app.marks.marks.seen("a", "noted", 92_400_000, 180_000, 20.0, now, None, 0)
        url = "/radio/marks?lo=92&hi=93"
        everything = said(call(r, "GET", url, token(r, "control", all_kept=True))[1])
        assert SAID in everything and SAID_EN in everything  # quoted where it may be
        status, given, _ = call(r, "GET", url, token(r, "control"))
        assert status == 200 and [m["freq_hz"] for m in given["marks"]] == [92_400_000], given
        text = said(given)
        assert SAID not in text and SAID_EN not in text and "Valley" not in text
    finally:
        r.close()


def test_a_line_said_while_a_station_was_kept_at_home_stays_unquoted_once_its_kind_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A line said while a station was kept at home (``privacy_floor``) was heard as private
    radio: once the floor is lifted and the station is broadcast again, a mark's ladder still
    quotes that line, and its translation, only to a token that reads everything kept here,
    until the station says a new one, which every token given broadcast radio is quoted."""
    monkeypatch.setattr(marking, "LINES_S", 0.0)  # every answer reads the latest line afresh
    r = Running(make_app(tmp_path, stations=kept_at_home()))
    try:
        app = r.app
        monkeypatch.setattr(app, "running", lambda: {"valley"})
        monkeypatch.setattr(app.pipeline, "sounds", lambda: {"valley": (0.9, None)})
        # Private radio's words written down for three days, so that what it said is kept.
        private = replace(bandplan.POLICIES["private"], text_days=3)
        monkeypatch.setitem(bandplan.POLICIES, "private", private)
        now = time.time()
        line = replace(
            result("valley", SAID, now, lang="de-DE", en=SAID_EN), station=app.config.get("valley")
        )
        app.store.add_transcript(line)
        app.store.add_translations(line)
        app.update_station("valley", {"privacy_floor": "broadcast"})  # the floor lifted
        assert app.config.get("valley").privacy == "broadcast"
        app.marks.marks.seen("a", "noted", 92_400_000, 180_000, 20.0, now, None, 0)
        url = "/radio/marks?lo=92&hi=93"
        everything = said(call(r, "GET", url, token(r, "control", all_kept=True))[1])
        assert SAID in everything and SAID_EN in everything  # quoted where it may be
        control = token(r, "control")
        status, given, _ = call(r, "GET", url, control)
        assert status == 200 and [m["freq_hz"] for m in given["marks"]] == [92_400_000], given
        text = said(given)
        assert SAID not in text and SAID_EN not in text, text
        later = result(
            "valley", "die Brücke ist offen", now + 5, lang="de-DE", en="the bridge is open"
        )
        later = replace(later, station=app.config.get("valley"))
        app.store.add_transcript(later)
        app.store.add_translations(later)
        text = said(call(r, "GET", url, control)[1])
        assert "die Brücke ist offen" in text and "the bridge is open" in text, text
    finally:
        r.close()


def test_a_line_said_before_a_station_was_kept_at_home_is_not_quoted_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A line said while a station was broadcast radio, kept as broadcast radio's: once the
    station is kept at home (``privacy_floor``), a mark's ladder quotes it only to a token that
    reads everything kept here, by the station's kind now, though the line's own is given."""
    monkeypatch.setattr(marking, "LINES_S", 0.0)  # every answer reads the latest line afresh
    stations = kept_at_home()
    stations["station"][0]["privacy_floor"] = "broadcast"
    r = Running(make_app(tmp_path, stations=stations))
    try:
        app = r.app
        monkeypatch.setattr(app, "running", lambda: {"valley"})
        monkeypatch.setattr(app.pipeline, "sounds", lambda: {"valley": (0.9, None)})
        now = time.time()
        line = replace(
            result("valley", SAID, now, lang="de-DE", en=SAID_EN), station=app.config.get("valley")
        )
        app.store.add_transcript(line)
        app.store.add_translations(line)
        assert [u["privacy"] for u in app.store.recent("valley")] == ["broadcast"]
        app.update_station("valley", {"privacy_floor": "private"})  # kept at home
        assert app.config.get("valley").privacy == "private"
        app.marks.marks.seen("a", "noted", 92_400_000, 180_000, 20.0, now, None, 0)
        url = "/radio/marks?lo=92&hi=93"
        everything = said(call(r, "GET", url, token(r, "control", all_kept=True))[1])
        assert SAID in everything and SAID_EN in everything  # quoted where it may be
        status, given, _ = call(r, "GET", url, token(r, "control"))
        assert status == 200 and [m["freq_hz"] for m in given["marks"]] == [92_400_000], given
        assert SAID not in said(given) and SAID_EN not in said(given)
    finally:
        r.close()


def test_a_name_given_to_a_find_of_a_kind_not_given_is_left_out_with_its_place(
    node: Running,
) -> None:
    """A find on the marine band's last channel, wide enough to reach business radio, is
    private, though the band at its centre is utility radio: the name given to it, and the
    place saved there, are left out for a token given utility radio but not private."""
    adm = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/send_out", adm)[0] == 200
    assert call(node, "POST", "/radio/policy/utility", adm, body={"export": True})[0] == 200
    hz = 157_437_500
    assert bandplan.privacy_of(hz, "cept") == "utility"
    kind = bandplan.privacy_of(hz, "cept", 30_000)
    assert kind == "private"
    edge = Signal(hz, -40, 25, 30_000, "land-mobile-vhf", mode="nfm", privacy=kind)
    catalog = node.app.radio.catalog
    catalog.record([edge], serial="SIM00002", start_hz=156e6, stop_hz=162e6, region="cept")
    catalog.note(hz, name="Harbour", saved=True)
    everything = call(node, "GET", "/radio/found", token(node, "control", all_kept=True))[1]
    assert "Harbour" in json.dumps(everything)  # given where it may be
    status, given, _ = call(node, "GET", "/radio/found", token(node, "control"))
    assert status == 200 and "Harbour" not in json.dumps(given), given
    notes = call(node, "GET", "/radio/notes", token(node, "control", all_kept=True))[1]
    assert "Harbour" in json.dumps(notes)  # and its notes, where it may be given
    status, notes, _ = call(node, "GET", "/radio/notes", token(node, "control"))
    assert status == 200 and "Harbour" not in json.dumps(notes), notes


def test_a_find_a_station_kept_at_home_already_has_is_told_kept_by_a_station_never_which(
    tmp_path: Path,
) -> None:
    """A broadcast find that a station kept at home already has: to a token given broadcast
    radio but not private, the plan says it is kept, and refuses adding it, by "a station",
    never naming which; to a token that reads everything kept here, by its name."""
    r = Running(make_app(tmp_path, stations=kept_at_home()))
    try:
        fm = Signal(92_400_000, -30, 30, 180_000, "fm", mode="wfm", privacy="broadcast")
        r.app.radio.catalog.record(
            [fm], serial="SIM00001", start_hz=87.5e6, stop_hz=108e6, region="cept"
        )

        def kept_row(tok: str) -> Any:
            status, view, _ = call(r, "GET", "/radio/plan?all=1", tok)
            assert status == 200, view
            (row,) = [f for f in view["found"]["finds"] if f["id"] == "92400000"]
            return row["kept"]

        everything = token(r, "control", all_kept=True)
        assert kept_row(everything) == {"station": "valley", "name": "Valley"}
        control = token(r, "control")
        assert kept_row(control) == {"name": "a station"}
        status, out, _ = call(r, "POST", "/radio/plan", control, body={"finds": ["92400000"]})
        assert status == 200, out
        (refused,) = out["refused"]
        assert refused["code"] == "kept" and "Valley" not in json.dumps(out), out
    finally:
        r.close()


def test_a_mark_takes_no_name_given_to_a_find_beside_it_of_a_kind_not_given(
    node: Running,
) -> None:
    """A narrow mark on the marine band's last channel is utility radio; a find beside it,
    30 kHz wide, reaches business radio and is private. The name the person gave that find is
    the mark's name only to a token that may be told private radio."""
    adm = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/send_out", adm)[0] == 200
    assert call(node, "POST", "/radio/policy/utility", adm, body={"export": True})[0] == 200
    hz = 157_437_500
    kind = bandplan.privacy_of(hz, "cept", 30_000)
    edge = Signal(hz, -40, 25, 30_000, "land-mobile-vhf", mode="nfm", privacy=kind)
    catalog = node.app.radio.catalog
    catalog.record([edge], serial="SIM00002", start_hz=156e6, stop_hz=162e6, region="cept")
    catalog.note(hz, name="Harbour")
    marks, t = node.app.marks.marks, time.time()
    marks.seen("a", "start", hz - 500, 3_000, 20.0, t, None, 7)
    marks.seen("a", "end", hz - 500, 3_000, 20.0, t, t + 2, 7)
    url = "/radio/marks?lo=157.4&hi=157.5"
    status, everything, _ = call(node, "GET", url, token(node, "control", all_kept=True))
    assert status == 200 and [m["name"] for m in everything["marks"]] == ["Harbour"], everything
    status, given, _ = call(node, "GET", url, token(node, "control"))
    assert status == 200 and [m["privacy"] for m in given["marks"]] == ["utility"], given
    assert "Harbour" not in json.dumps(given)


def test_a_band_s_scan_finds_and_offers_a_station_on_each_edge_channel_and_says_the_band(
    radio: Running,  # noqa: F811 (the fixture, imported above)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stations on broadcast FM's first and last channels, and one between: a scan of the band
    finds all three, each on its channel and named as it, marks them and the plan offers them;
    a token given broadcast radio is told the scan as the band, 87.5 to 108 MHz, with every
    level of its picture."""
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "87.5:150:25,98.0:150:25,108.0:150:25")
    control = token(radio, "control")
    body = {"device": "x", "band": "fm", "rds": False}
    status, got, _ = call(radio, "POST", "/radio/scan", control, body=body)
    assert status == 200, got
    radio.app.radio.wait_scan(30.0)
    status, got, _ = call(radio, "GET", "/radio/scan", control)
    scan = got["scan"]
    assert status == 200 and scan["phase"] == "done", scan
    assert (scan["start_mhz"], scan["stop_mhz"]) == (87.5, 108.0), scan
    assert [s["mhz"] for s in scan["signals"]] == [87.5, 98.0, 108.0], scan
    fm = bandplan.region_band("fm", radio.app.radio.region()[0])
    assert fm is not None
    assert [s["label"] for s in scan["signals"]] == [
        fm.label(s["freq_hz"]) for s in scan["signals"]
    ]
    picture = scan["spectrum"]
    assert (picture["start_mhz"], picture["stop_mhz"]) == (87.5, 108.0), picture
    assert picture["db"] and None not in picture["db"], picture
    status, plan, _ = call(radio, "GET", "/radio/plan?all=1", control)
    assert status == 200, plan
    offered = sorted(int(f["id"]) for f in plan["found"]["finds"])
    assert offered == [87_500_000, 98_000_000, 108_000_000], plan["found"]
    status, got, _ = call(radio, "GET", "/radio/marks?lo=87&hi=109", control)
    assert status == 200, got
    at = sorted(m["freq_hz"] for m in got["marks"])
    assert at == [87_500_000, 98_000_000, 108_000_000], got["marks"]


def test_what_a_band_s_scan_sweeps_past_its_edges_is_neither_found_nor_said(
    radio: Running,  # noqa: F811 (the fixture, imported above)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A band's scan sweeps half a channel past broadcast FM's edges, to find a station on an
    edge channel. Signals there are no find and no count, even to a token that reads all that
    is kept (they are private radio), and the scan's words say no place there: no reading only
    where the band had none, and a PLL that didn't lock between the band's own edges."""
    monkeypatch.setenv("FAKE_POWER_SIGNALS", "87.42:150:25,98.0:150:25,108.08:150:25")
    # The sweep's first hop is centred 88.435 MHz: an R820T names its LO, 3.57 MHz above it,
    # and says nothing of where once more.
    monkeypatch.setenv("FAKE_POWER_PLL", "92005000,sweep")
    everything = token(radio, "control", all_kept=True)
    body = {"device": "x", "band": "fm", "rds": False}
    status, got, _ = call(radio, "POST", "/radio/scan", everything, body=body)
    assert status == 200, got
    radio.app.radio.wait_scan(30.0)
    scan = call(radio, "GET", "/radio/scan", everything)[1]["scan"]
    assert scan["phase"] == "done", scan
    assert [round(s["mhz"], 1) for s in scan["signals"]] == [98.0], scan["signals"]
    words = [*scan["spectrum"]["warnings"], scan.get("note") or ""]
    places: list[float] = []
    for w in words:
        for lo, hi in re.findall(r"from ([\d.]+) to ([\d.]+) MHz", w):
            places += [float(lo), float(hi)]
    assert places and all(87.5 <= x <= 108.0 for x in places), words
    assert any("no reading from 87.5 to" in w for w in words), words
    assert any("from 87.5 to 108 MHz may be misplaced" in w for w in words), words
    status, plan, _ = call(radio, "GET", "/radio/plan?all=1", everything)
    assert status == 200, plan
    assert [round(int(f["id"]) / 1e6, 1) for f in plan["found"]["finds"]] == [98.0], plan
