# SPDX-License-Identifier: Apache-2.0
"""Listening for a moment below 30 MHz, and asked for (radio/moment.py, radio/probe.py): AM on
medium wave and shortwave broadcasting, through the window a receiver holds; never single
sideband, which as AM is noise taken for speech; what was heard offered as a station in the
language it sounds like, never added by itself; and no words or sound kept."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.support.probe import chosen, gate_file, keeper, mark, run_probe, scorer
from tests.support.wait import wait_for
from wavescribe.radio import bandplan, confirmations, ladder, probe
from wavescribe.radio.marking import MarkKeeper
from wavescribe.radio.marks import Mark
from wavescribe.radio.probe import Prober, Target

SW_BROADCAST = 9_600_000  # the 31 m broadcast band: AM
MW = 900_000  # medium wave, on its 9 kHz raster
SSB_AMATEUR = 14_200_000  # 20 m, where voice is single sideband
SSB_MARINE = 8_500_000  # ship radio below 30 MHz: single sideband too


def hf(freq: int, privacy: str) -> Mark:
    """A carrier the receiver's detector found in an AM band below 30 MHz."""
    return mark(freq, privacy, kind="am", steady=True)


class Calls:
    """The probe's two models, counted: the speech/music gate (hearing speech) and the language
    teller (sure it is French), given to ``k``'s probes."""

    def __init__(self, k: MarkKeeper, tmp_path: Path) -> None:
        self.gate, self.language = 0, 0
        scores = scorer(speech=0.9, music=0.0)(tmp_path)

        def gate(audio: Any) -> Any:
            self.gate += 1
            return scores(audio)

        def language(target: Target, audio: Any, done: Any) -> bool:
            self.language += 1
            done({"fr": 0.95})
            return True

        path = gate_file(tmp_path)
        k.probes = Prober(lambda: path, lambda _path: gate)
        k.probes.on_heard = k._heard
        k.probes.identify = language


def listened(k: MarkKeeper, m: Mark) -> Target | None:
    """What the receiver over ``m`` listens to for a moment, heard through to its end."""
    target = chosen(k, m)
    if target is not None:
        run_probe(k.probes, target)
    return target


def test_shortwave_and_medium_wave_broadcasts_are_heard_as_am_9_khz_wide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    for freq in (SW_BROADCAST, MW):
        k.probes.now.clear()
        assert chosen(k, hf(freq, "broadcast")) == Target(freq, "am", 9_000.0)


def test_a_single_sideband_band_is_never_listened_to_for_a_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    calls = Calls(k, tmp_path)
    for freq, kind in ((SSB_AMATEUR, "amateur"), (SSB_MARINE, "utility")):
        m = hf(freq, kind)
        assert k._target(freq, False, m) is None
        assert listened(k, m) is None
    assert (calls.gate, calls.language) == (0, 0)
    # Beside it, a broadcast on shortwave reaches both.
    assert listened(k, hf(SW_BROADCAST, "broadcast")) is not None
    assert (calls.gate, calls.language) == (1, 1)


def test_what_staying_on_a_single_sideband_find_would_teach_is_its_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    m = hf(SSB_AMATEUR, "amateur")
    facts = {"kept": [], "running": set(), "sounds": {}, "confirmed": {}}
    lad = k._ladder(SSB_AMATEUR, False, m, None, ["a"], facts)
    assert lad["stay_teaches"] == "shape"
    assert lad["rungs"][2]["waits"] == {
        "reason": ladder.NEEDS_KEEPING,
        "words": bandplan.SSB_NOTE,  # not "adding it lets it be heard": that wouldn't either
    }


# -- the offer ---------------------------------------------------------------------------------


def test_speech_that_sounds_like_a_language_is_offered_in_it_as_one_act() -> None:
    offer = ladder.offer(ladder.Heard(speech=True, sounds_like="fr"), kept=False)
    assert offer == {
        "language": "fr",
        "words": "Sounds like French. Add it as a station in French?",
    }


def test_speech_with_no_guess_asks_which_language_is_spoken() -> None:
    offer = ladder.offer(ladder.Heard(speech=True), kept=False)
    assert offer == {"language": None, "words": "Speech heard. Which language is spoken?"}


def test_no_offer_without_speech_nor_for_a_find_already_a_station() -> None:
    assert ladder.offer(None, kept=False) is None
    assert ladder.offer(ladder.Heard(music=True), kept=False) is None
    assert ladder.offer(ladder.Heard(speech=True, sounds_like="fr"), kept=True) is None


def test_a_find_listened_to_carries_the_offer_on_its_ladder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    Calls(k, tmp_path)
    m = hf(SW_BROADCAST, "broadcast")
    k.marks.marks[m.id] = m
    facts = {"kept": [], "running": set(), "sounds": {}, "confirmed": {}}
    assert k._ladder(SW_BROADCAST, False, m, None, ["a"], facts)["offer"] is None
    listened(k, m)

    def now() -> dict[str, Any]:
        return k._ladder(SW_BROADCAST, False, m, None, ["a"], dict(facts, confirmed={}))

    wait_for(lambda: now()["offer"]["language"] == "fr", what="the language came")
    lad = now()
    assert lad["short"] == "speech, sounds like French"


# -- asked for ---------------------------------------------------------------------------------


def test_a_moment_asked_for_comes_first_though_its_place_isnt_due(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    calls = Calls(k, tmp_path)
    m = hf(SW_BROADCAST, "broadcast")
    assert listened(k, m) is not None  # heard: settled, so not due for a while
    assert chosen(k, m) is None
    asked = Target(SW_BROADCAST, "am", 9_000.0, "broadcast")
    assert k.probes.ask(asked, k.now()).state == "waiting"
    assert chosen(k, m) == asked
    assert k.probes.moment(SW_BROADCAST, k.now()).state == "listening"
    run_probe(k.probes, asked)
    heard = k.probes.moment(SW_BROADCAST, k.now())
    assert (heard.state, heard.telling) == ("heard", False)
    assert (calls.gate, calls.language) == (2, 2)
    assert chosen(k, m) is None  # asked once, listened to once


def test_a_moment_stopped_by_the_receiver_waits_for_its_next_chance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    asked = Target(SW_BROADCAST, "am", 9_000.0, "broadcast")
    k.probes.ask(asked, k.now())
    assert chosen(k, hf(SW_BROADCAST, "broadcast")) == asked
    k.probes.done("a", asked, None, k.now(), 6_000)  # the receiver was needed
    assert k.probes.moment(SW_BROADCAST, k.now()).state == "waiting"
    late = k.now() + probe.ASK_S
    assert k.probes.moment(SW_BROADCAST, late).state == "missed"
    assert k.probes.asked_in(0, 1e10, late) == []


def test_a_moment_on_a_kind_no_longer_confirmed_never_reaches_a_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(confirmations, "CONFIRMED", {"utility": {"listen": None}})
    k = keeper(tmp_path, monkeypatch)
    calls = Calls(k, tmp_path)
    marine = mark(156_800_000, "utility")
    asked = Target(156_800_000, "nfm", 25_000.0, "utility")
    k.probes.ask(asked, k.now())
    monkeypatch.setattr(confirmations, "CONFIRMED", {})  # taken back before it was heard
    k._refresh()
    assert listened(k, marine) is None
    assert (calls.gate, calls.language) == (0, 0)
