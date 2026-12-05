# SPDX-License-Identifier: Apache-2.0
"""Listening for a moment (radio/probe.py): what a probe learns on the made-up sky, and above
all what it never does: keep anything, play anything, run on digital radio or before the
listen confirmation, give private radio more than a voice, recognise words or guess a
language, or take a receiver (it runs only on one already on and free, stops as soon as it
isn't, as the window moves, or as the receiver's work falls behind)."""

from __future__ import annotations

import ast
import itertools
import logging
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from tests.fake_world import World
from tests.support.probe import (
    VALLEY,
    chosen,
    gate_file,
    keeper,
    listening_confirmed,
    mark,
    run_probe,
    scorer,
)
from tests.support.wait import wait_for
from wavescribe.config import SdrDevice
from wavescribe.dsp.wfm import AUDIO_RATE, WfmDemodulator, iq_from_u8
from wavescribe.radio import confirmations, ladder, probe
from wavescribe.radio.bandplan import device_gain
from wavescribe.radio.marking import MarkKeeper
from wavescribe.radio.marks import Mark
from wavescribe.radio.probe import Learnt, Prober, Target
from wavescribe.radio.receiver import ReceiverSession

RATE = 2_400_000
SKY = {
    "transmitters": [
        {"kind": "wfm", "mhz": 92.4, "ps": "VALLEY", "pty": 1},
        {"kind": "wfm", "mhz": 92.9, "tone_hz": 1500, "level": 0.1},
    ]
}


class Dongle:
    """What a session asks of its dongle; anything that would take, open or move it fails."""

    def __init__(self, center_hz: int) -> None:
        self.config = SdrDevice("a", "SIM00001", center_hz, 20.0)
        self.load = 0.0

    def gain_now(self) -> tuple[float, str | None]:  # read, not taken
        return device_gain(self.config)

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"a probe asked its dongle for {name}")


class Heard:
    """What a dongle tuned to a place hears, block after block from its tune: the same at every
    tune (its noise is seeded by the place, its time starts at 0), so each block is made once
    and given to every sky tuned there. Making it is most of these tests' time."""

    def __init__(self) -> None:
        self._tuned: dict[int, Any] = {}
        self._made: dict[int, list[bytes]] = {}

    def at(self, center_hz: int, k: int) -> bytes:
        """Block ``k`` after a tune to ``center_hz``."""
        made = self._made.setdefault(center_hz, [])
        while len(made) <= k:
            tuned = self._tuned.setdefault(center_hz, World(SKY).tune(center_hz, RATE))
            made.append(tuned.u8())
        return made[k]


@pytest.fixture(scope="module")
def heard() -> Heard:
    """The blocks made for this file's tests (a few hundred MB), let go when the file ends."""
    return Heard()


class Sky:
    def __init__(
        self, session: ReceiverSession, dongle: Dongle, heard: Heard, t: float = 1000.0
    ) -> None:
        self.session, self.dongle, self.heard, self.t = session, dongle, heard, t
        self.k = 0  # blocks heard since it was tuned
        self.first = True

    def move(self, center_hz: int) -> None:
        self.dongle.config = replace(self.dongle.config, center_hz=center_hz)
        self.k = 0
        self.first = True

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds / 0.256)):
            self.t += 0.256
            block = self.heard.at(self.dongle.config.center_hz, self.k)
            self.k += 1
            self.session._feed(iq_from_u8(block), self.t, self.first)
            self.first = False


class Probes:
    """A session's probe hooks: listens to ``target`` whenever asked, and notes each end."""

    def __init__(self, session: ReceiverSession, target: Target | None) -> None:
        self.target, self.asked, self.ended = target, [], []
        self.free = True
        session.choose_probe = self.choose
        session.on_probe = lambda rid, t, p, at: self.ended.append((t, p, at))
        session.keep_probing = lambda rid, target: self.free

    def choose(self, rid: str, t: float, lo: float, hi: float, starting: int | None) -> Any:
        self.asked.append(t)
        return self.target if self.free else None


def session_at(
    heard: Heard, mhz: float, target: Target | None
) -> tuple[ReceiverSession, Sky, Probes]:
    dongle = Dongle(round(mhz * 1e6))
    session = ReceiverSession(dongle, region="cept")  # type: ignore[arg-type]
    return session, Sky(session, dongle, heard), Probes(session, target)


# -- on the dongle's thread ---------------------------------------------------------------------


def test_a_probe_reads_the_name_and_hears_a_few_seconds_then_waits_before_the_next(
    heard: Heard,
) -> None:
    _, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
    sky.run(24.0)
    [(target, p, at)] = probes.ended[:1]
    assert target.freq_hz == VALLEY and p is not None
    assert p.rds is not None and p.rds.info.name == "VALLEY"
    assert p.heard == round(probe.PROBE_S * AUDIO_RATE) == len(p.audio)  # bounded: no more
    # The next is asked for no sooner than GAP_S after it ended, and then at once, not at the
    # next look.
    assert all(t >= at + probe.GAP_S for t in probes.asked[1:])
    assert probes.asked[1] < at + probe.GAP_S + 0.3
    # Its cost: about 7 % of a core while it runs (WFM and RDS), about 0.5 s of CPU a probe.
    assert p.spent < probe.PROBE_S * 0.5


def test_a_probe_never_takes_a_receiver_and_stops_as_soon_as_it_isnt_free(
    heard: Heard,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Probes GAP_S apart: 4 s here, so that twice that shows none starting in 8 s of sky.
    monkeypatch.setattr(probe, "GAP_S", 4.0)
    # The dongle fails anything but its config and load (``Dongle``): nothing is opened,
    # attached, moved or held for a probe. And it stops: when the receiver is no longer free...
    session, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
    sky.run(9.0)
    assert session._probe is not None
    probes.free = False
    sky.run(0.6)
    assert session._probe is None and probes.ended[-1][1] is None  # stopped: nothing learnt
    sky.run(2 * probe.GAP_S)
    assert len(probes.ended) == 1  # none starts on a receiver that isn't free
    # ...when its work falls behind...
    session, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
    sky.run(9.0)
    sky.dongle.load = probe.LOAD_MAX
    sky.run(0.6)
    assert session._probe is None and probes.ended[-1][1] is None
    # ...and when the window moves.
    session, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
    sky.run(9.0)
    sky.move(92_100_000)
    sky.run(0.3)
    assert probes.ended and probes.ended[-1][1] is None


def test_a_running_probe_stops_once_its_kind_s_listening_is_taken_back(
    heard: Heard,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A probe listening to private radio, confirmed, when the confirmation is taken back:
    it stops at the next block, and nothing it heard is recorded against the find."""
    given = {"private": {"listen": confirmations.Given(1.0, "page")}}
    monkeypatch.setattr(confirmations, "CONFIRMED", given)
    k = keeper(tmp_path, monkeypatch)
    session, sky, _ = session_at(heard, 92.0, Target(VALLEY, "wfm", privacy="private"))
    session.keep_probing, session.on_probe = k._still_free, k._probed
    sky.run(9.0)
    assert session._probe is not None
    assert confirmations.withdraw(lambda change: change({}), "private", "listen", "page")
    sky.run(0.3)
    assert session._probe is None
    assert k.probes.learnt(VALLEY, 100_000) is None  # stopped: nothing recorded


def test_the_log_says_each_probe_and_why_none_starts_when_one_could(
    heard: Heard,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listening_confirmed(monkeypatch)

    def said(name: str) -> list[dict[str, Any]]:
        return [r.fields for r in caplog.records if r.getMessage() == name]  # type: ignore[attr-defined]

    with caplog.at_level(logging.INFO, logger="wavescribe.radio"):
        _, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
        probes.free = False  # nothing to listen to: said once, not at every look
        sky.run(40.0)
        assert said("probe_waits") == [{"receiver": "a", "reason": "nothing_due"}]
        sky.dongle.load = probe.LOAD_MAX
        sky.run(16.0)
        assert said("probe_waits")[-1] == {"receiver": "a", "reason": "behind"}
    # A probe's start and end, and what the gate heard, at INFO as every stage is; where, on
    # a kind whose frequency the log may say (marine radio: utility).
    prober = Prober(lambda: Path(__file__), scorer(speech=0.9, music=0.0))
    marine = Target(156_800_000, "nfm", privacy="utility")
    with caplog.at_level(logging.INFO, logger="wavescribe.radio.probe"):
        run_probe(prober, marine)
        prober.started("a", marine)
        prober.done("a", marine, None, time.time(), 6_000)
    assert [f["tries"] for f in said("probe_started")] == [0, 1]
    ended = said("probe_ended")
    assert ended[0]["outcome"] == "listened" and ended[0]["heard_s"] == probe.PROBE_S
    assert ended[1] == {"receiver": "a", "freq_mhz": 156.8, "outcome": "stopped"}
    assert said("probe_heard")[0]["speech"] is True


def test_after_a_region_makes_a_place_private_its_probe_logs_no_frequency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """What probes hold of a place (what they learnt, a moment asked there) takes the stricter
    kind a new region gives it: the next probe there is of that kind, and its log says no
    frequency where that kind's is never said."""
    fm_jp = 80_000_000  # broadcast FM in Japan's band plan, private radio in the CEPT's
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    k = keeper(tmp_path, monkeypatch)
    k.set_region("jp")
    asked = k._target(fm_jp, False, None)
    assert asked is not None and asked.privacy == "broadcast"
    run_probe(k.probes, asked)  # learnt there as broadcast radio
    k.probes.ask(asked, time.time())
    k.set_region("cept")
    k._refresh()
    learnt = k.probes.learnt(fm_jp, 6_000)
    assert learnt is not None and learnt.privacy == "private"
    with caplog.at_level(logging.INFO, logger="wavescribe.radio.probe"):
        again = k._choose("a", time.time(), 0.0, 1e10, None)
    assert again is not None and (again.freq_hz, again.privacy) == (fm_jp, "private")
    started = [
        vars(r).get("fields", {}) for r in caplog.records if r.getMessage() == "probe_started"
    ]
    assert started and "freq_mhz" not in started[-1]


@pytest.mark.parametrize("where", ["feed", "make", "told"])
def test_a_failing_probe_never_costs_the_receiver_its_session(
    heard: Heard,
    where: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A demodulator that raises, a probe that can't be made, an end nobody can take: the
    probe ends, the session goes on seeing, and none starts again for AGAIN_S."""

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("a demodulator that fails")

    if where == "feed":
        monkeypatch.setattr(probe.Probe, "feed", boom)
    elif where == "make":
        monkeypatch.setattr(probe.Probe, "__init__", boom)
    session, sky, probes = session_at(heard, 92.0, Target(VALLEY, "wfm"))
    if where == "told":
        session.on_probe = boom  # type: ignore[assignment]
    sky.run(14.0)
    failed_at = session._probe_after - (probe.AGAIN_S if where != "told" else probe.GAP_S)
    assert session._probe is None and len(probes.asked) == 1
    seen = len(session.events)
    sky.run(20.0)
    assert len(probes.asked) == (1 if where != "told" else 2)  # waits AGAIN_S after a failure
    assert session._probe_after >= failed_at + probe.GAP_S
    assert len(session.events) >= seen and not session.settling  # the detector goes on
    assert session.ring.count > 0


# Broadcast FM 1.11 MHz from the centre of a 2.4 MHz window: inside a narrow channel's margin
# (60 kHz from the edge), outside broadcast FM's (120 kHz), so its demodulator refuses it.
EDGE = 93_110_000


def test_a_probe_its_demodulator_refuses_counts_as_a_try_and_the_receiver_backs_off(
    heard: Heard,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Tries GAP_S apart: 4 s here, so that TRIES of them and the looks after fit in 30 s of sky.
    monkeypatch.setattr(probe, "GAP_S", 4.0)
    session, sky, probes = session_at(heard, 92.0, Target(EDGE, "wfm"))
    prober = Prober(lambda: None)
    refused: list[float] = []

    def choose(rid: str, t: float, lo: float, hi: float, starting: int | None) -> Any:
        probes.asked.append(t)
        if not prober.due(EDGE, 100_000, t):
            return None
        prober.started(rid, Target(EDGE, "wfm"))
        return Target(EDGE, "wfm")

    def told(rid: str, target: Target, at: float) -> None:
        refused.append(at)
        prober.refused(rid, target, at, 100_000)

    session.choose_probe = choose
    session.on_probe_refused = told
    sky.run(30.0)
    # Told as a refusal (no probe ended), never at every look: GAP_S apart at least, then the
    # place waits AGAIN_S once it was refused TRIES times.
    assert not probes.ended and session._probe is None
    assert len(refused) == probe.TRIES
    assert all(b - a >= probe.GAP_S for a, b in itertools.pairwise(refused))
    assert len(probes.asked) > probe.TRIES  # asked again at looks, and given nothing
    assert prober.now == {} and prober.learnt(EDGE, 100_000) is None  # nothing learnt
    assert prober.due(EDGE, 100_000, refused[-1] + probe.AGAIN_S)  # a new round, later
    assert not session.settling and session.ring.count > 0  # the detector goes on


def test_broadcast_fm_at_the_window_edge_is_never_offered_to_its_demodulator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chooser is given the dongle's whole window (90.8-93.2 MHz here) and keeps each
    mode's own margin: broadcast FM 120 kHz inside its edges, so what it offers, the wide
    demodulator takes."""
    k = keeper(tmp_path, monkeypatch)

    def wide(freq: int) -> Mark:
        return Mark(
            id=7,
            freq_hz=freq,
            kind="wide",
            width_hz=200_000,
            privacy="broadcast",
            band="fm",
            first_seen=0.0,
            last_seen=0.0,
            first_snr_db=30.0,
            held_by={"a"},
        )

    def offered(m: Mark) -> Target | None:
        k.marks.between = lambda lo, hi, **_: [m]  # type: ignore[method-assign]
        k.probes.now.clear()
        return k._choose("a", time.time(), 90_800_000, 93_200_000, None)

    assert offered(wide(EDGE)) is None
    with pytest.raises(ValueError):
        WfmDemodulator(RATE, EDGE - 92_000_000)  # what it would have refused
    inside = 93_080_000  # 120 kHz inside the edge: heard
    assert offered(wide(inside)) == Target(inside, "wfm")
    WfmDemodulator(RATE, inside - 92_000_000)
    assert offered(wide(90_920_000)) == Target(90_920_000, "wfm")  # the lower edge alike
    assert offered(wide(90_890_000)) is None


def test_a_narrow_probe_gathers_only_open_audio_and_ends_after_its_wall_time(heard: Heard) -> None:
    _, sky, probes = session_at(heard, 92.0, Target(92_650_000, "nfm", 12_500))
    sky.run(9.0 + probe.WALL_S)
    [(_, p, _)] = probes.ended[:1]
    assert p is not None and p.heard == 0  # nothing on the channel: no audio, and it ended
    assert p.fed >= probe.WALL_S * RATE * 0.9


# -- what it learns, and what it never keeps ---------------------------------------------------


def test_no_probe_gives_words_on_any_kind_of_radio_nor_a_language_by_itself(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listening_confirmed(monkeypatch)
    gate = gate_file(tmp_path)
    prober = Prober(lambda: gate, scorer(speech=0.9, music=0.0))
    # Private radio, once confirmed, is listened to as utility radio is: whether someone speaks.
    walkie = run_probe(prober, Target(446_006_250, "nfm", 12_500))
    assert (walkie.speech, walkie.name) == (True, None)
    words = ladder.view(
        place=ladder.place(446_006_250, "cept"),
        band_name="PMR446",
        looks_like="narrow_fm",
        covered=True,
        heard=ladder.Heard(speech=walkie.speech),
    )
    assert words["short"] == "speech" and words["rungs"][2]["says"] == "Speech."
    # What a probe learns has no field for words, and holds no audio; a language only where a
    # model that tells languages apart was handed its speech
    # (tests/radio/test_radio_probe_language).
    fields = set(Learnt.__dataclass_fields__)
    assert not fields & {"line", "text", "words", "language", "audio", "translated"}
    assert walkie.languages is None
    assert all(not isinstance(v, np.ndarray) for v in vars(walkie).values())
    station = run_probe(prober, Target(VALLEY, "wfm"))
    heard = ladder.Heard(speech=station.speech, music=station.music)
    assert heard.language is None and heard.line is None
    # Nothing else is loaded: the probe module imports no recogniser, translator or player.
    tree = ast.parse(Path(probe.__file__).read_text())
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(
        w in m
        for m in imported
        for w in (
            "asr",
            "translate",
            "ear",
            "live",
            "sounddevice",
            "subprocess",
            "store",
            "outputs",
            "alerts",
            "feed",
            "catalog",
        )
    )


def test_a_place_is_listened_to_a_few_times_then_again_only_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listening_confirmed(monkeypatch)
    prober = Prober(lambda: gate_file(tmp_path), scorer(speech=0.0, music=0.0))
    target = Target(156_800_000, "nfm")
    for _ in range(2):
        assert prober.due(target.freq_hz, 6_000, time.time())
        got = run_probe(prober, target)
    assert got.quiet and got.tries == 2  # nothing heard in 16 s: settled, NOTHING_S is 10
    assert not prober.due(target.freq_hz, 6_000, time.time())
    assert prober.due(target.freq_hz, 6_000, time.time() + probe.AGAIN_S)


# -- choosing: what may be listened to, by whom ------------------------------------------------


def test_never_on_digital_radio_nor_before_the_listen_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    k = keeper(tmp_path, monkeypatch)
    dab = mark(220_352_000, "digital", "wide")
    assert k._target(220_352_000, True, dab) is None and chosen(k, dab) is None
    marine = mark(156_800_000, "utility")
    walkie = mark(446_006_250, "private")
    assert chosen(k, marine) is None and chosen(k, walkie) is None  # not confirmed yet
    monkeypatch.setattr(
        confirmations, "CONFIRMED", {"utility": {"listen": None}, "private": {"listen": None}}
    )
    k._refresh()
    k.probes.now.clear()
    assert chosen(k, marine) == Target(156_800_000, "nfm", 25_000.0)
    k.probes.now.clear()
    assert chosen(k, walkie) == Target(446_006_250, "nfm")  # as utility radio
    # Digital stays out even then, and a shape with no sound in it (data bursts) too.
    k.probes.now.clear()
    assert chosen(k, dab) is None
    assert chosen(k, mark(156_850_000, "utility", looks_like="data_bursts")) is None


def test_a_listen_confirmation_taken_back_stops_the_next_probe_at_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Taken back, listening to a kind stops at once: the receiver's next choice, a moment
    the person asked before included, listens to nothing of it, with no refresh between."""
    given = {"private": {"listen": confirmations.Given(1.0, "page")}}
    monkeypatch.setattr(confirmations, "CONFIRMED", given)
    k = keeper(tmp_path, monkeypatch)
    walkie = mark(446_006_250, "private")
    asked = chosen(k, walkie)
    assert asked is not None
    k.probes.now.clear()
    k.probes.ask(asked, time.time())
    assert confirmations.withdraw(lambda change: change({}), "private", "listen", "page")
    assert chosen(k, walkie) is None


def test_never_on_a_receiver_that_isnt_free_nor_on_a_kept_station(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    station = Mark(
        id=2,
        freq_hz=VALLEY,
        kind="wide",
        width_hz=200_000,
        privacy="broadcast",
        band="fm",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=30.0,
        held_by={"a"},
    )
    busy = keeper(tmp_path, monkeypatch, free=())  # writing, tuned by hand, looking, paused…
    assert chosen(busy, station) is None
    k = keeper(tmp_path / "k", monkeypatch)
    k._kept_at = (VALLEY,)
    assert chosen(k, station) is None  # a kept station hears it already
    k._kept_at = ()
    assert chosen(k, station) == Target(VALLEY, "wfm")
    assert chosen(k, station) is None  # listened to now: not twice at once


def test_every_find_said_to_be_next_is_listened_to_in_turn_while_the_receiver_stays_free(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seen on real receivers: two probes on a window, then none for minutes while A stayed
    # free. Two weak FM stations, missed in most looks (no detector held them; too weak ever
    # to be ghosts), said "next" all along, and the two probed, unnamed after one try, waited.
    k = keeper(tmp_path, monkeypatch)

    def fm(i: int, mhz: float, snr: float, held: set[str], ghost: bool = False) -> Mark:
        m = Mark(
            id=i,
            freq_hz=round(mhz * 1e6),
            kind="wide",
            width_hz=200_000,
            privacy="broadcast",
            band="fm",
            first_seen=0.0,
            last_seen=0.0,
            first_snr_db=snr,
            held_by=held,
            ghost=ghost,
        )
        k.marks.marks[i] = m
        return m

    strong = [fm(1, 92.4, 30.0, {"a"}), fm(2, 92.9, 28.0, {"a"})]
    weak = [fm(3, 93.3, 6.0, set()), fm(4, 93.7, 7.0, set())]
    gone = fm(5, 94.1, 25.0, set(), ghost=True)
    t = [1000.0]

    def says(m: Mark) -> str | None:
        return rung3(k, m).get("reason")

    def listen() -> int | None:  # what A is given now, listened to for 8 s: speech, no name
        return listen_once(k, t)

    assert [says(m) for m in (*strong, *weak, gone)] == [ladder.NEXT] * 5
    assert [listen(), listen()] == [m.freq_hz for m in strong]  # held now, the strongest first
    assert [says(m) for m in (*weak, gone)] == [ladder.NEXT] * 3  # A still free, nothing else
    # Then each in turn, as their ladders say: the least tried first, missed before gone, and
    # the two unnamed after one try again.
    order = [listen() for _ in range(5)]
    assert order == [m.freq_hz for m in (weak[1], weak[0], gone, *strong)]
    assert all(k.probes.learnt(m.freq_hz, 100_000).speech for m in (*weak, gone))


def rung3(k: MarkKeeper, m: Mark) -> dict[str, str]:
    """What rung 3 of a wide mark A's window covers waits for: its reason and words."""
    return k._ladder(m.freq_hz, True, m, None, ["a"], k._facts())["rungs"][2]["waits"] or {}


def listen_once(k: MarkKeeper, t: list[float]) -> int | None:
    """What A is given now in 92-94.4 MHz, listened to for 8 s (what the gate hears is the
    keeper's scorer's; no name), and the gap after it: the frequency, or None."""
    target = k._choose("a", t[0], 92_000_000, 94_400_000, None)
    if target is None:
        return None
    p = SimpleNamespace(
        audio=np.ones(round(probe.PROBE_S * AUDIO_RATE), np.float32),
        heard=round(probe.PROBE_S * AUDIO_RATE),
        spent=0.5,
        rds=None,
    )
    t[0] += probe.PROBE_S
    k._probed("a", target, p, t[0])
    wait_for(k.probes._q.empty)
    time.sleep(0.05)
    t[0] += probe.GAP_S
    return target.freq_hz


def test_a_find_too_weak_to_teach_anything_says_so_and_waits_until_it_comes_in_stronger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    k = keeper(tmp_path, monkeypatch)
    gate = gate_file(tmp_path)
    k.probes = Prober(lambda: gate, scorer(speech=0.0, music=0.0))  # noise: nothing heard
    weak = Mark(
        id=1,
        freq_hz=93_300_000,
        kind="wide",
        width_hz=200_000,
        privacy="broadcast",
        band="fm",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=6.0,
    )
    k.marks.marks[1] = weak
    t = [1000.0]
    assert listen_once(k, t) == weak.freq_hz and rung3(k, weak)["reason"] == ladder.NEXT
    assert listen_once(k, t) == weak.freq_hz and rung3(k, weak) == {
        "reason": ladder.QUIET,
        "words": ladder.WAITS[ladder.QUIET],
    }
    # Three listens, nothing learnt, under 10 dB: said as a fact, and no more listening.
    assert listen_once(k, t) == weak.freq_hz
    too_weak = {
        "reason": ladder.QUIET,
        "words": (
            "Listened 3 times: too weak here to tell what it is. A better antenna or place may "
            "help, and Hear it lets you judge by ear; it's listened to again if it comes in "
            "stronger."
        ),
    }
    assert rung3(k, weak) == too_weak
    t[0] += probe.AGAIN_S * 6
    assert listen_once(k, t) is None and rung3(k, weak) == too_weak
    # A little stronger is the same; 6 dB stronger than then, it is heard afresh.
    weak.snr_db = 11.0
    assert listen_once(k, t) is None
    weak.snr_db = 12.0
    assert listen_once(k, t) == weak.freq_hz and rung3(k, weak)["reason"] == ladder.NEXT
    # Strong now: nothing heard is quiet, listened to again now and then, not "too weak".
    for _ in range(2):
        listen_once(k, t)
    assert rung3(k, weak) == {"reason": ladder.QUIET, "words": ladder.WAITS[ladder.QUIET]}
    t[0] += probe.AGAIN_S
    assert listen_once(k, t) == weak.freq_hz
    # A receiver landing on it (moved there, as Stay here does) hears it afresh too.
    other = Mark(
        id=2,
        freq_hz=93_700_000,
        kind="wide",
        width_hz=200_000,
        privacy="broadcast",
        band="fm",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=4.0,
    )
    k.marks.marks = {2: other}
    for _ in range(3):
        assert listen_once(k, t) == other.freq_hz
    assert rung3(k, other)["words"].startswith("Listened 3 times: too weak here")
    assert listen_once(k, t) is None
    k._land("a", t[0], 92_000_000, 94_400_000)
    assert listen_once(k, t) == other.freq_hz


def test_a_probe_keeps_nothing_and_its_ladder_says_what_it_heard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    k = keeper(tmp_path, monkeypatch)
    station = Mark(
        id=3,
        freq_hz=VALLEY,
        kind="wide",
        width_hz=200_000,
        privacy="broadcast",
        band="fm",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=30.0,
        held_by={"a"},
    )
    k.marks.marks[3] = station
    facts = {"kept": [], "running": set(), "sounds": {}, "confirmed": {}}
    before = k._ladder(VALLEY, True, station, None, ["a"], facts)
    assert before["rungs"][2]["waits"]["reason"] == ladder.NEXT
    target = chosen(k, station)
    assert target is not None
    during = k._ladder(VALLEY, True, station, None, ["a"], dict(facts, confirmed={}))
    assert during["rungs"][2]["waits"]["reason"] == ladder.PROBING
    assert during["short"] == "listening…"
    run_probe(k.probes, target, name="VALLEY")
    after = k._ladder(VALLEY, True, station, None, ["a"], dict(facts, confirmed={}))
    assert after["status"]["id"] == "confirmed" and after["name_from"] == "station"
    assert after["rungs"][2]["says"].startswith("Speech") and after["short"] == "VALLEY"
    # Nothing kept: no line in the store, nothing in the marks written, no file beside it.
    k.save()
    assert k.store.latest(limit=10) == []
    assert all("VALLEY" not in str(row) for row in k.store.marks())
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith("store.db")) == [
        "gate.tflite"
    ]
    # A receiver that can't listen: keeping it is what lets it be heard.
    k._free = frozenset()
    other = Mark(
        id=4,
        freq_hz=92_900_000,
        kind="wide",
        width_hz=200_000,
        privacy="broadcast",
        band="fm",
        first_seen=0.0,
        last_seen=0.0,
        first_snr_db=30.0,
        held_by={"a"},
    )
    busy = k._ladder(92_900_000, True, other, None, ["a"], dict(facts, confirmed={}))
    assert busy["rungs"][2]["waits"]["reason"] == ladder.NEEDS_KEEPING


def test_what_staying_would_teach_is_said_before_a_receiver_is_there(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    k = keeper(tmp_path, monkeypatch, free=())  # no receiver there, none free

    def teaches(m: Mark) -> str:
        return k._ladder(m.freq_hz, m.kind == "wide", m, None, [], k._facts())["stay_teaches"]

    fm = mark(VALLEY, "broadcast", "wide")
    dab = mark(220_352_000, "digital", "wide")
    ham = mark(145_500_000, "amateur")
    marine = mark(156_800_000, "utility")
    walkie = mark(446_006_250, "private")
    bursts = mark(144_800_000, "amateur", looks_like="data_bursts")
    assert [teaches(m) for m in (fm, dab, ham, marine, walkie, bursts)] == [
        "name",
        "shape",
        "sound",
        "shape",
        "shape",
        "shape",
    ]
    monkeypatch.setattr(
        confirmations, "CONFIRMED", {"utility": {"listen": None}, "private": {"listen": None}}
    )
    assert [teaches(m) for m in (marine, walkie, dab)] == ["sound", "sound", "shape"]
    # Without the speech/music detector here, only FM's name is left to learn.
    k.probes = Prober(lambda: None)
    assert [teaches(m) for m in (fm, ham, walkie)] == ["name", "shape", "shape"]


def test_a_covered_find_nobody_listens_to_says_why_with_the_receiver_and_the_ways_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    k = keeper(tmp_path, monkeypatch, free=())
    busy: dict[str, tuple[str, str]] = {}
    k.app._radio.busy = lambda: busy

    def waits(m: Mark) -> dict[str, str]:
        v = k._ladder(m.freq_hz, m.kind == "wide", m, None, ["a"], k._facts())
        return v["rungs"][2]["waits"]

    fm = mark(VALLEY, "broadcast", "wide")
    assert waits(fm)["reason"] == "next"  # A is free: it listens for a moment
    busy["a"] = ("writing", "is writing Valley Talk and Hill News")
    assert waits(fm)["reason"] == "next"  # from the window it holds for them, no retune
    busy["a"] = ("covering", "covers for B")
    assert waits(fm)["reason"] == "next"
    busy["a"] = ("held", "is held by a look around")
    assert waits(fm)["words"] == (
        "Receiver A is held by a look around, so it can't listen to it by itself now. "
        "Press Hear it to listen yourself, or free a receiver."
    )
    busy["a"] = ("paused", "waits while listening is paused")
    assert waits(fm)["words"] == (
        "Listening is paused: resume it, and a receiver here listens to it for a moment."
    )
    busy.clear()
    wide = mark(145_500_000, "amateur", "wide")  # wide, but not an FM radio station
    assert waits(wide) == {
        "reason": "needs_keeping",
        "words": (
            "Not listened to by itself: among wide signals only FM radio gets that. Press Hear "
            "it to listen yourself."
        ),
    }
    k.probes = Prober(lambda: None)  # no music filter on this Mac
    ham = mark(145_500_000, "amateur")
    assert waits(ham)["words"] == (
        "Not listened to by itself: that needs the music filter (Settings → Languages). "
        "Press Hear it to listen yourself."
    )
    assert waits(fm)["reason"] == "next"  # an FM station's name needs no model
