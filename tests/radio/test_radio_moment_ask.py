# SPDX-License-Identifier: Apache-2.0
"""Asking for a moment's listening through the API (``/api/v1/radio/moment``, as ``radio
moment`` asks): a V4 on shortwave, opened as someone looks at it, listens to an AM broadcast in
its window at its next chance and says what it heard, with the offer; nothing is added, and no
words or sound are kept; and each refusal comes with its code, which the route lists."""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running
from tests.support.fakes.clock import FakeClock
from tests.support.probe import gate_file, scorer
from tests.support.radio import radio_app, sky  # noqa: F401 (sky: a fixture)
from tests.support.v1 import call, token
from tests.support.wait import ticking, wait_for
from wavescribe import terms
from wavescribe.agent import home_cli
from wavescribe.agent.client import Refused
from wavescribe.invocation import typed
from wavescribe.radio import bandplan, kinds, ladder, moment, moment_cli
from wavescribe.radio.marks import Mark
from wavescribe.radio.probe import Prober
from wavescribe.sources import sdr
from wavescribe.web.v1 import ROUTES

SERIAL = "SIM00001"
CENTRE = 9_600_000  # receiver A's window, in the 31 m broadcast band
STATION_MHZ = 9.65  # an AM broadcast in it
HF_SKY = {"transmitters": [{"kind": "am", "mhz": STATION_MHZ, "voice": 3, "level": 0.2}]}
# The codes the tests below drive, each in its own test: all the route lists, and only those.
DRIVEN = {"acknowledge", "not_given", "digital", "ssb", "no_sound", "cant_hear", "not_covered"}
DRIVEN |= {"busy", "paused", "terms"}


def a_v4() -> None:
    """Receiver A has said it is a V4, as librtlsdr says when it opens one: it reaches HF."""
    sdr.note_tuner(SERIAL, "Found Rafael Micro R828D tuner")
    sdr.note_tuner(SERIAL, "RTL-SDR Blog V4 Detected")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(now=time.time())


@pytest.fixture
def node(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
) -> Iterator[Running]:
    monkeypatch.setenv("FAKE_RTL_WORLD", json.dumps(HF_SKY))
    a_v4()
    raw = {
        "radio": {"region": "cept"},
        "device": [{"id": "a", "serial": SERIAL, "center_mhz": CENTRE / 1e6, "gain_db": 30.0}],
        "station": [],
    }
    r = radio_app(tmp_path, raw, [], clock)
    try:
        yield r
    finally:
        r.close()


def hearing(r: Running, tmp_path: Path) -> None:
    """The music filter is on this machine (a stand-in that hears speech in anything)."""
    gate = gate_file(tmp_path)
    keeper = r.app.marks
    keeper.probes = Prober(lambda: gate, scorer(speech=0.9, music=0.0))
    keeper.probes.on_heard = keeper._heard
    keeper.probes.identify = keeper._identify  # no Whisper loaded here: no language


def ask(r: Running, mhz: float, who: str | None = None) -> tuple[int, dict[str, Any]]:
    """Ask for a moment at ``mhz``; a refusal's code is one the route lists."""
    body = {"mhz": mhz}
    if who is None:  # the page, on this machine
        status, out = r.call("POST", "/api/v1/radio/moment", body)
    else:
        status, out, _ = call(r, "POST", "/radio/moment", who, body=body)
    if status != 200:
        [route] = [x for x in ROUTES if x.key == "POST /radio/moment"]
        assert out["code"] in route.refusals and out["code"] in DRIVEN, out
    return status, out


def looked_at(r: Running) -> bool:
    """As Radio shows receiver A's waterfall: it stays open, and takes the station in."""
    r.call("GET", "/api/v1/receivers/a/waterfall")
    return bool(r.app.marks.moment_at(round(STATION_MHZ * 1e6))[2])


def told(r: Running) -> dict[str, Any]:
    status, out = r.call("GET", f"/api/v1/radio/moment?mhz={STATION_MHZ}")
    assert status == 200, out
    return out["moment"]


def test_a_receiver_looked_at_says_what_it_heard_keeping_no_words_or_sound(
    node: Running, tmp_path: Path, clock: FakeClock
) -> None:
    hearing(node, tmp_path)
    assert told(node)["state"] == "none"

    wait_for(ticking(clock, lambda: looked_at(node), step=0.5), 30)
    status, out = ask(node, STATION_MHZ)
    assert status == 200, out
    assert (out["moment"]["state"], out["moment"]["receiver"]) == ("waiting", "a")

    def heard() -> bool:
        node.call("GET", "/api/v1/receivers/a/waterfall")
        return told(node)["state"] == "heard"

    wait_for(ticking(clock, heard, step=0.5), 60)
    got = told(node)
    assert (got["speech"], got["sounds_like"], got["telling"]) == (True, None, False)
    assert got["offer"] == {"language": None, "words": ladder.SPEECH_HEARD}
    # Only offered: no station made, no line written, no sound kept anywhere.
    assert node.app.config.stations == ()
    assert node.app.store.latest(limit=10) == []
    sounds = [p for p in (tmp_path / "node").rglob("*") if p.suffix in (".wav", ".f32", ".pcm")]
    assert sounds == []


def test_a_kind_not_confirmed_is_refused_with_its_confirmation(node: Running) -> None:
    status, out = ask(node, 156.8)  # ship radio: asks first
    assert (status, out["code"]) == (409, "acknowledge")
    assert (out["kind"], out["act"]) == ("utility", "listen")
    assert out["confirm"].startswith("POST /api/v1/radio/confirmations/utility/listen")


def test_a_token_not_given_the_kind_is_told_nothing_of_it(node: Running) -> None:
    status, out = ask(node, 156.8, token(node, "control"))
    assert (status, out["code"]) == (403, "not_given")


def held_private(r: Running) -> None:
    """The AM broadcast at 9.65 MHz is a find held as private radio, a kind stricter than its
    place's (as after a change of region, or by its own width at a band's edge)."""
    hz = round(STATION_MHZ * 1e6)
    band = bandplan.lookup(hz, "cept")
    assert band is not None and band.privacy == "broadcast"
    find = Mark(99, hz, "am", 9_000, "private", band.id, 0.0, 0.0, 20.0)
    r.app.marks.marks.marks[find.id] = find


def test_a_find_held_private_is_told_by_its_kind_not_its_places(
    node: Running, tmp_path: Path, clock: FakeClock
) -> None:
    """Private radio confirmed here; a token from elsewhere given broadcast radio only asks
    at a find held private in a broadcast band: refused, and told nothing of it."""
    hearing(node, tmp_path)
    held_private(node)
    assert node.call("POST", "/api/v1/radio/confirmations/private/listen")[0] == 200
    wait_for(ticking(clock, lambda: looked_at(node), step=0.5), 30)
    assert ask(node, STATION_MHZ)[0] == 200  # asked on this machine: it listens
    broadcast_only = token(node, "control")
    assert (ask(node, STATION_MHZ, broadcast_only)[1]["code"]) == "not_given"
    status, out, _ = call(node, "GET", f"/radio/moment?mhz={STATION_MHZ}", broadcast_only)
    assert (status, out["code"]) == (403, "not_given")


def test_taken_back_the_next_listen_is_refused_at_once(
    node: Running, tmp_path: Path, clock: FakeClock
) -> None:
    """Listening to private radio confirmed, a moment asked at a find of it, then the
    confirmation taken back: the moment asked ends at once, saying so, and asking again is
    refused with private radio's confirmation (the receiver listens to nothing of it:
    test_radio_probe)."""
    hearing(node, tmp_path)
    held_private(node)
    assert node.call("POST", "/api/v1/radio/confirmations/private/listen")[0] == 200
    wait_for(ticking(clock, lambda: looked_at(node), step=0.5), 30)
    assert ask(node, STATION_MHZ)[0] == 200
    assert node.call("DELETE", "/api/v1/radio/confirmations/private/listen")[0] == 200
    ended = told(node)
    assert ended["state"] == "taken_back"
    assert ended["words"].startswith(f"Not listened to: listening to {kinds.name('private')} was")
    status, out = ask(node, STATION_MHZ)
    assert (status, out["code"], out["kind"]) == (409, "acknowledge", "private")


def test_a_find_held_private_asks_for_private_radios_confirmation(
    node: Running, tmp_path: Path
) -> None:
    """Its place is broadcast radio, which asks nothing; listening to it as private radio asks
    private radio's confirmation, never says its shape holds no sound."""
    hearing(node, tmp_path)
    held_private(node)
    status, out = ask(node, STATION_MHZ)
    assert (status, out["code"]) == (409, "acknowledge")
    assert (out["kind"], out["act"]) == ("private", "listen")
    assert out["says"] and out["confirm"].startswith(
        "POST /api/v1/radio/confirmations/private/listen"
    )
    held = f"held as {kinds.name('private')} ({kinds.label('private')}). Laws on receiving it"
    assert out["error"].startswith(f"The find at {STATION_MHZ} MHz is {held}")


@pytest.mark.parametrize(
    ("mhz", "code"),
    [(220.0, "digital"), (14.2, "ssb"), (8.5, "ssb")],
)
def test_digital_and_single_sideband_are_refused_as_facts(
    node: Running, tmp_path: Path, mhz: float, code: str
) -> None:
    hearing(node, tmp_path)
    status, out = ask(node, mhz)
    assert (status, out["code"]) == (409, code)
    assert "Hear it" in out["error"] or "single sideband" in out["error"]


def test_without_the_music_filter_it_says_so(node: Running) -> None:
    status, out = ask(node, STATION_MHZ)
    assert (status, out["code"]) == (409, "cant_hear")
    assert "Settings → Languages" in out["error"]


def test_a_shape_with_no_sound_in_it_is_refused(node: Running, tmp_path: Path) -> None:
    hearing(node, tmp_path)
    bursts = Mark(
        id=99,
        freq_hz=145_500_000,
        kind="narrow",
        width_hz=12_500,
        privacy="amateur",
        band="2m",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=20.0,
        looks_like="data_bursts",
    )
    node.app.marks.marks.marks[bursts.id] = bursts
    status, out = ask(node, 145.5)
    assert (status, out["code"]) == (409, "no_sound")


def test_where_no_receiver_takes_it_in_it_says_the_way_there(node: Running, tmp_path: Path) -> None:
    hearing(node, tmp_path)
    status, out = ask(node, 6.1)
    assert (status, out["code"]) == (409, "not_covered")
    assert "Stay here" in out["error"] and "Hear it" in out["error"]


def test_a_receiver_tuned_by_hand_is_busy(node: Running, tmp_path: Path) -> None:
    hearing(node, tmp_path)
    assert node.call("POST", "/api/v1/radio/hand/a", {"mhz": 9.6, "mode": "am"})[0] == 200
    try:
        wait_for(lambda: bool(node.app.marks.moment_at(round(STATION_MHZ * 1e6))[2]))
        status, out = ask(node, STATION_MHZ)
        assert (status, out["code"], out["receiver"]) == (409, "busy", "a")
        assert "held by the hand tuner" in out["error"]
    finally:
        node.call("DELETE", "/api/v1/radio/hand/a")


def test_while_listening_is_paused_it_says_resume(
    node: Running, tmp_path: Path, clock: FakeClock
) -> None:
    hearing(node, tmp_path)
    wait_for(ticking(clock, lambda: looked_at(node), step=0.5), 30)
    node.app.pause()
    try:
        status, out = ask(node, STATION_MHZ)
        assert (status, out["code"]) == (409, "paused")
        assert "resume it" in out["error"]
    finally:
        node.app.resume()


def test_before_the_terms_are_accepted_nothing_listens(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A moment opens a receiver: a new start, whose terms answer before anything else.
    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)
    node.app.settings.update(lambda d: d.get("setup", {}).pop("terms", None))
    status, out = ask(node, STATION_MHZ)
    assert (status, out["code"]) == (409, "terms")


def test_the_route_lists_exactly_the_codes_driven_here() -> None:
    [route] = [r for r in ROUTES if r.key == "POST /radio/moment"]
    assert set(route.refusals) == DRIVEN


# -- radio moment ------------------------------------------------------------------------------


def answering(
    monkeypatch: pytest.MonkeyPatch, answers: list[dict[str, Any]]
) -> list[tuple[str, str]]:
    """The running Wavescribe answers the command with ``answers``, one per call, in turn."""
    asked: list[tuple[str, str]] = []

    def ask(client: object, method: str, path: str, body: object = None) -> dict[str, Any]:
        asked.append((method, path))
        return {"moment": answers.pop(0)}

    monkeypatch.setattr(home_cli, "ask", ask)
    monkeypatch.setattr(home_cli, "server", lambda: None)
    monkeypatch.setattr(home_cli, "POLL_S", 0.0)
    return asked


def a_moment(state: str, **more: object) -> dict[str, Any]:
    told = {"mhz": 9.65, "receiver": "a", "state": state, "telling": False, "offer": None}
    return {**told, "words": moment.WORDS.get(state), **more}


def test_the_command_waits_for_the_moment_and_prints_the_offer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    offer = {"language": "fr", "words": "Sounds like French. Add it as a station in French?"}
    heard = a_moment("heard", words="Speech; it sounds like French.", offer=offer)
    asked = answering(
        monkeypatch,
        [a_moment("waiting"), a_moment("listening"), a_moment("heard", telling=True), heard],
    )
    assert moment_cli.cmd_moment(argparse.Namespace(mhz=9.65, json=False)) == 0
    out = capsys.readouterr()
    assert out.out.splitlines() == ["Speech; it sounds like French.", offer["words"]]
    assert moment.WORDS["listening"] in out.err
    assert asked[0] == ("POST", "/api/v1/radio/moment")
    assert asked[1:] == [("GET", "/api/v1/radio/moment?mhz=9.65")] * 3


def test_the_command_says_a_moment_missed_and_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answering(monkeypatch, [a_moment("waiting"), a_moment("missed")])
    assert moment_cli.cmd_moment(argparse.Namespace(mhz=9.65, json=True)) == 1
    assert json.loads(capsys.readouterr().out)["state"] == "missed"


def test_the_command_prints_a_refusal_in_the_servers_words(
    node: Running, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def ask(client: object, method: str, path: str, body: object = None) -> dict[str, Any]:
        status, got = node.call(method, path, body)
        if status >= 400:
            rest = {k: v for k, v in got.items() if k not in ("error", "code")}
            raise Refused(status, got.get("error", ""), got.get("code"), rest)
        return got

    monkeypatch.setattr(home_cli, "ask", ask)
    monkeypatch.setattr(home_cli, "server", lambda: None)
    assert moment_cli.cmd_moment(argparse.Namespace(mhz=14.2, json=False)) == 1
    assert bandplan.SSB_NOTE in capsys.readouterr().err
    # a kind to confirm: the command that confirms it, as radio kept names it, not the call
    assert moment_cli.cmd_moment(argparse.Namespace(mhz=156.8, json=False)) == 1
    err = capsys.readouterr().err
    assert err.rstrip().endswith(f"To confirm it: `{typed('radio confirm utility listen')}`")
    assert "/api/v1" not in err
