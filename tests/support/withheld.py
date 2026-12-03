# SPDX-License-Identifier: Apache-2.0
"""A running serve whose radio holds places of a kind a token isn't given, for tests that walk
what such a token is told (``bandplan.may_tell_where``): every place here is private radio, and
the barred token isn't given private radio.

The world, all written through ``/api/v1`` as a person's program would, on the stand-in rtl_sdr
(nothing real is opened, nothing plays):

- receiver A moved to a centre in private radio;
- receiver B lent to be looked at in private radio, and the loan kept there;
- receiver C lent to Hear it, playing a private frequency just above the amateur 2 m band, its
  centre inside that band: amateur radio is given to the barred token, so only what Hear it
  plays there withholds where C is;
- a station made by tune on a private frequency, on any receiver (none hears it: it waits),
  named without digits, so neither its name nor its id says where it is;
- a catch in the history inside a band of another kind: business radio between the ships'
  channels, caught by a watch on marine radio (written as a watch writes one: ``add_catch``);
- a look whose walk took receiver D to a private place, where a walkie-talkie talks, and
  answered it seen: the mark its look made there;
- D's finished scan of a private range, which found something there (the stand-in
  rtl_power): a still of the saved scan, a heard entry named by hand, and the plan that offers
  it, made after the look;
- a place saved by hand and a frequency noted, both private;
- receiver E set aside while it wrote a station on a private frequency, and receiver F sent
  from a private centre to cover for it;
- D's second scan, of another private range, still running (the stand-in rtl_power hangs, and
  the scan's stall limit is lifted, so it runs until serve ends).

Each frequency has digits no body has by chance, seven significant figures, and no plan
lists it as a channel, so none of its ways of being written to six figures or more (``LONG``)
turns up anywhere else; a receiver's place is also where it takes in, its centre give or take
half its sample rate, and where its look reaches (``edges``).
Private radio's finds are kept a few days (a catch is in the history only so), chosen last:
the log up to then (``quiet``) says none of these places, though a line of private radio
logged later may, as the person chose."""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from tests.support.app import Running
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.app import slug
from wavescribe.dsp import NARROW_MARGIN_HZ, OFF_CENTRE_HZ
from wavescribe.log import JsonFormatter
from wavescribe.radio import bandplan, service
from wavescribe.radio import scan as scanner
from wavescribe.radio import walk as walker
from wavescribe.radio.bandplan import STRICTNESS, mhz_text
from wavescribe.radio.watch import Catch
from wavescribe.sources import sdr

# The secret places, in hertz: none on a channel any plan lists, and digits nothing else has.
RECEIVER_HZ = 163_481_700  # receiver A's centre: no plan lists it, so private
LOOKED_HZ = 168_736_100  # receiver B's centre, where a look took it and the loan was kept
EAR_HZ = 146_073_100  # what Hear it plays on receiver C: above the 2 m band, private
TUNED_HZ = 401_268_900  # the station made by tune: no plan lists it, so private
CAUGHT_HZ = 158_371_900  # business radio (private) inside the marine band (utility)
SCAN_HZ = (171_193_700, 172_384_600)  # D's finished scan: no plan lists any of it
SCAN_FIND_MHZ = 171.7612  # what that scan finds there
SCANNING_HZ = (403_152_800, 404_267_100)  # D's scan still running
WALKED_HZ = 405_813_700  # the place a look's walk checks again
SAVED_HZ = 166_472_900  # a place saved by hand
NOTED_HZ = 167_918_400  # a frequency noted
COVERED_HZ = 409_374_600  # the station E wrote until it was set aside, F covers now
ASIDE_HZ = 408_782_300  # receiver E's centre, set aside: it heard the covered station there
HOME_HZ = 411_182_300  # receiver F's centre before it was sent to cover, too far to hear it
UNHEARD = "Valley"  # the broadcast station on A, which doesn't hear it where A sits
DEVICES = (
    # First, so that the cover sends it: a cover takes the first free receiver that can.
    {"id": "f", "serial": "SIM00006", "center_mhz": HOME_HZ / 1e6, "gain_db": 20},
    {"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "b", "serial": "SIM00002", "center_mhz": 100.0, "gain_db": 20},
    {"id": "c", "serial": "SIM00003", "center_mhz": 104.0, "gain_db": 20},
    {"id": "d", "serial": "SIM00004", "center_mhz": 96.0, "gain_db": 20},
    {"id": "e", "serial": "SIM00005", "center_mhz": ASIDE_HZ / 1e6, "gain_db": 20},
)
SKY = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY"},
        # Someone talking where the walk looks (a carrier there all along is left out as one).
        {"kind": "nfm", "mhz": WALKED_HZ / 1e6, "voice": 3, "voice_s": 20.0, "level": 0.032},
    ]
}


@dataclass(frozen=True)
class Withheld:
    """The running world, as ``world`` gives it."""

    node: Running  # the app, serve's server in front of it
    barred: str | None  # a v1 control token not given private radio (None: ``granted``)
    every: str  # a v1 control token given every kind: all kept, or ``granted`` the ordinary way
    forms: dict[str, tuple[str, ...]]  # each secret place -> every way it can be written
    log: Path  # the app's log as serve writes it: JSON lines, INFO and up
    receivers: tuple[str, ...]  # the receivers' ids, for routes with a receiver in the path
    station: str  # the id of the station made by tune
    hz: dict[str, tuple[int, ...]]  # each secret place -> its frequencies (a receiver's edges)
    quiet: int  # the log's size when private radio's finds began to be kept (the setup's end)
    covered: str = ""  # the id of the station E wrote, which F covers for
    granted: bool = False  # every kind given to every token the ordinary way: no barred token
    # The receivers that draw a spectrum: not D, which the running scan holds, nor E, set aside.
    drawn: tuple[str, ...] = ()


# How many significant figures a written number needs before it is read as a place: a shorter
# one (164.6, 164.39, 401.8) a measure, a time or a count holds by chance, as a load, a process's
# memory or a clock does. Every place of this world has more (``world`` checks it).
LONG = 6


def figures(text: str) -> int:
    """The significant figures of a number as written: its digits without the zeros that lead or
    trail (163481700 has seven, 400.0 one)."""
    return len(re.sub(r"\D", "", text).strip("0"))


def written(hz: int) -> tuple[str, ...]:
    """Every way a frequency can be written to ``LONG`` figures or more: in Hz, kHz and MHz to
    the hertz, MHz rounded as a view may round it, and as a station's id carries it (``slug``:
    "401-2689-mhz"). Shorter, it says nothing a measure couldn't."""
    mhz = hz / 1e6
    forms = (
        str(hz),
        f"{hz / 1e3:.1f}",
        mhz_text(mhz),
        f"{mhz:.5f}",
        f"{mhz:.4f}",
        f"{mhz:.3f}",
        f"{mhz:.2f}",
        f"{mhz:.1f}",
        slug(f"{mhz_text(mhz)} MHz").removesuffix("-mhz"),
    )
    return tuple(dict.fromkeys(f for f in forms if figures(f) >= LONG))


def edges(hz: int, rate: int) -> tuple[int, ...]:
    """A receiver centred at ``hz``: that centre, the edges of what it takes in, and those of
    what its look reaches (``marks``), a margin inside them."""
    half, look = rate // 2, rate // 2 - NARROW_MARGIN_HZ
    return hz, hz - half, hz + half, hz - look, hz + look


def _ok(node: Running, method: str, path: str, tok: str, body: dict | None = None) -> dict:
    status, data, _ = call(node, method, path, tok, body)
    assert status == 200, (method, path, data)
    return data


def _found_and_covered(
    node: Running, control: str, every: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[int, int, str, int]:
    """What the world finds, saves and notes, and the cover: the look's walk (and the mark it
    made), D's finished scan (and what it found, named by hand), a saved place and a note, E
    set aside and F covering, then D's scan left running. Returns where the walk took D, where
    the scan's find is, the covered station's id and where F sits covering, as the every-kind
    token is told them."""
    radio = node.app.radio
    monkeypatch.delenv("FAKE_POWER_HANG", raising=False)  # a world made before may have set it
    look = {"places": [{"mhz": WALKED_HZ / 1e6, "width_khz": 12.5}], "receivers": ["d"]}
    _ok(node, "POST", "/radio/look", every, look)  # a place of private radio: its kind given
    radio.wait_look(60.0)
    [place] = _ok(node, "GET", "/radio/look", every)["look"]["walk"]["places"]
    assert place["seen"], place
    marks = _ok(node, "GET", "/radio/marks", every)
    assert any(abs(m["freq_hz"] - WALKED_HZ) < 12_500 for m in marks["marks"]), marks
    [window] = [n for n in marks["news"] if n["by"] == "look" and n["receiver"] == "d"]
    walked = round((window["lo_hz"] + window["hi_hz"]) / 2)

    monkeypatch.setenv("FAKE_POWER_SIGNALS", f"{SCAN_FIND_MHZ}:12.5:25")
    lo, hi = (x / 1e6 for x in SCAN_HZ)
    _ok(node, "POST", "/radio/scan", control, {"device": "d", "start_mhz": lo, "stop_mhz": hi})
    radio.wait_scan(30.0)
    scan = _ok(node, "GET", "/radio/scan", every)["scan"]
    assert scan["phase"] == "done", scan
    [signal] = [s for s in scan["signals"] if abs(s["mhz"] - SCAN_FIND_MHZ) < 0.05]
    found_hz = round(signal["mhz"] * 1e6)
    heard = _ok(node, "GET", "/radio/heard", every)["heard"]
    [entry] = [e for e in heard if abs(e["freq_hz"] - found_hz) < 25_000]
    _ok(node, "POST", f"/radio/heard/{entry['freq_hz']}", every, {"name": "Hum"})
    plan = _ok(node, "GET", "/radio/plan", every)
    assert str(found_hz) in json.dumps(plan) or str(entry["freq_hz"]) in json.dumps(plan), plan

    _ok(node, "POST", "/radio/found", every, {"mhz": SAVED_HZ / 1e6, "note": "voices at night"})
    _ok(node, "POST", f"/radio/notes/{NOTED_HZ}", every, {"note": "a hum some evenings"})

    # On any receiver: one pinned to a receiver set aside waits for it, never covered.
    tune = {"mhz": COVERED_HZ / 1e6, "device": "any", "name": "Relay"}
    covered = _ok(node, "POST", "/radio/tune", every, tune)["id"]
    wait_for(lambda: covered in node.app.running(), 20)
    _ok(node, "POST", "/receivers/e/set-aside", control, {"on": True})

    def f(rows: list[dict]) -> dict:
        return next(r for r in rows if r["id"] == "f")

    wait_for(lambda: f(radio.receivers()).get("covering") is not None, 30)  # in-process: no rate
    sent = f(_ok(node, "GET", "/receivers", every)["devices"])
    assert sent["covering"]["for"] == "e", sent
    cover = round(sent["center_mhz"] * 1e6)

    monkeypatch.setenv("FAKE_POWER_HANG", "1")  # the next sweep says nothing until stopped
    monkeypatch.setattr(scanner, "START_S", 24 * 3600.0)  # and isn't taken for a stall
    lo, hi = (x / 1e6 for x in SCANNING_HZ)
    _ok(node, "POST", "/radio/scan", control, {"device": "d", "start_mhz": lo, "stop_mhz": hi})
    return walked, found_hz, covered, cover


@contextmanager
def world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, granted: bool = False
) -> Iterator[Withheld]:
    """Serve with the world above on six stand-in receivers, its log written to ``log``;
    stopped and let go after. ``granted``: then every kind is given the ordinary way (sent out,
    each kind confirmed), so every token has every kind, ``every`` is a plain control token and
    there is no barred one."""
    from tests.support.radio import radio_app

    (tmp_path / "bin").mkdir()
    for name in ("rtl_sdr", "rtl_power"):
        exe = tmp_path / "bin" / name
        fake = Path(__file__).resolve().parents[1] / f"fake_{name}.py"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(SKY))
    monkeypatch.setenv("FAKE_RTL_PACE", "1")
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    # A look here stays at each window only until its detector has looked: what it finds there
    # is read, never how long it listened.
    monkeypatch.setattr(walker, "DWELL_S", 0.1)

    log = tmp_path / "wavescribe.jsonl"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("wavescribe")
    level = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    raw = {
        "defaults": {"language": "de-DE", "translate_to": ["en"]},
        "radio": {"region": "cept"},
        "device": list(DEVICES),
        "station": [],
    }
    node = radio_app(tmp_path, raw, [])
    try:
        admin, control = token(node, "admin"), token(node, "control")
        every = token(node, "control", all_kept=True)
        _ok(node, "POST", "/radio/confirmations/private/listen", admin)
        # Amateur radio may leave this machine: the barred token is given it.
        _ok(node, "POST", "/radio/confirmations/amateur/send_out", admin)
        _ok(node, "POST", "/radio/policy/amateur", admin, {"export": True})
        _ok(node, "POST", "/receivers/a/move", control, {"center_mhz": RECEIVER_HZ / 1e6})
        look = {"center_mhz": LOOKED_HZ / 1e6, "look": True}
        # A look elsewhere moves a window: a token not given the kind there may, and isn't told
        # where it went.
        lent = _ok(node, "POST", "/receivers/b/move", control, look)["loan"]
        assert "center_mhz" not in lent and lent["was_mhz"] == 100.0, lent
        _ok(node, "POST", "/receivers/b/loan/keep", control)
        ear = {"mhz": EAR_HZ / 1e6, "mode": "nfm", "receiver": "c", "take": True}
        # What is aimed at private radio, the every-kind token does: a token acts within its
        # kinds (a frequency of another is refused, not_given).
        _ok(node, "POST", "/radio/ear", every, ear)
        tune = {"mhz": TUNED_HZ / 1e6, "device": "any", "name": "Talkback"}
        tuned = _ok(node, "POST", "/radio/tune", every, tune)
        assert bandplan.POLICIES["private"].text_days == 0  # so far, no place in the log
        quiet = log.stat().st_size
        # Last, so that nothing above logs where (``bandplan.logged_where``): private radio's
        # finds kept a few days, which a catch needs to be in the history. From here on, a log
        # line of private radio may say where, as the person chose.
        _ok(node, "POST", "/radio/confirmations/private/keep_more", admin)
        _ok(node, "POST", "/radio/policy/private", admin, {"text_days": 3})
        at = time.time() - 60
        audio = np.zeros(1_600, np.float32)
        node.app.store.add_catch(
            Catch(CAUGHT_HZ, "nfm", at, at + 6, at - 0.5, audio, privacy="private", band="marine")
        )
        walked, found_hz, covered, cover = _found_and_covered(node, control, every, monkeypatch)
        # Broadcast radio on A, which sits at private radio and doesn't hear it: saved all the
        # same, as the page keeps one whose receiver was moved away. Why it waits says where A
        # sits only to a token given private radio.
        valley = {"name": UNHEARD, "fm_mhz": 92.4, "device": "a"}
        node.app.add_station(valley, reach=False)
        rate = node.app.config.devices[0].sample_rate
        hz = {
            "receiver": edges(RECEIVER_HZ, rate),
            "kept_loan": edges(LOOKED_HZ, rate),
            "ear": (EAR_HZ,),
            "ear_receiver": edges(EAR_HZ - OFF_CENTRE_HZ["nfm"], rate),  # where C sits for it
            "tuned": (TUNED_HZ,),
            "caught": (CAUGHT_HZ,),
            "scan": SCAN_HZ,
            "found": (found_hz,),  # also its heard entry, its mark and the plan's find
            "scanning": SCANNING_HZ,
            "walked": (WALKED_HZ, *edges(walked, rate)),  # the place, and D's window there
            "saved": (SAVED_HZ,),
            "noted": (NOTED_HZ,),
            "aside": edges(ASIDE_HZ, rate),
            "covered": (COVERED_HZ,),
            "covering": edges(cover, rate),  # where F sits, covering for E
            "covering_home": (HOME_HZ,),  # where F goes back to
        }
        # Each place in LONG figures or more, written in full and to three decimals in MHz, as
        # a view may round it: one under 100 MHz, or one that rounds to 163.5, would drop out of
        # what a walk reads.
        short = [
            (p, x)
            for p, xs in hz.items()
            for x in xs
            if min(figures(mhz_text(x / 1e6)), figures(f"{x / 1e6:.3f}")) < LONG
        ]
        assert not short, f"places written in fewer than {LONG} figures: {short}"
        forms = {place: tuple(f for x in xs for f in written(x)) for place, xs in hz.items()}
        barred = None if granted else token(node, "control")
        if granted:  # every kind sent out, each the ordinary way: a plain token has them all
            for kind in STRICTNESS[1:]:  # broadcast radio leaves this machine as it is
                _ok(node, "POST", f"/radio/confirmations/{kind}/send_out", admin)
                _ok(node, "POST", f"/radio/policy/{kind}", admin, {"export": True})
            every = token(node, "control")
        ids = tuple(d["id"] for d in DEVICES)
        drawn = tuple(i for i in ids if i not in ("d", "e"))
        yield Withheld(
            node, barred, every, forms, log, ids, tuned["id"], hz, quiet, covered, granted, drawn
        )
    finally:
        node.close()
        root.removeHandler(handler)
        root.setLevel(level)
        handler.close()
        for serial in list(sdr._devices):
            dev = sdr._devices.pop(serial)
            for ch in dev._snapshot():
                dev.detach(ch)
