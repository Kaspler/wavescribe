# SPDX-License-Identifier: Apache-2.0
"""Lines heard through hiss on a broadcast FM station (radio/weak.py): flagged ``weak``, never
dropped; their rule matches raise at most a low alert, which says why; digests and Ask leave
them out and say how many. Streams, NFM and AM never carry the flag."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

from tests.support.alerts import RULES, checker, make, pack
from tests.support.alerts import FakeLlm as RulesLlm
from tests.support.ask import FakeLlm as AskLlm
from tests.support.ask import make_asker
from tests.support.audio import silence, tone
from tests.support.digest import MIN, NOW, FakeLlm, add, digester
from tests.support.pipeline import PLAN, result, run_pipeline
from tests.support.recheck import FIRST, WHISPER_PT, Calls, FakeWhisper, registry
from wavescribe.alerts import WEAK_REASON
from wavescribe.asr import Transcript
from wavescribe.asr.recheck import FLAG, Rechecker
from wavescribe.audio import SAMPLE_RATE
from wavescribe.config import SdrDevice, SdrTuning, Station
from wavescribe.events import utterance_event
from wavescribe.pipeline import Result
from wavescribe.radio.hearing import HISS_ON_DB
from wavescribe.radio.policies import Policies
from wavescribe.radio.weak import WEAK, heard_weak, hiss_of, is_weak, left_out, wide_fm
from wavescribe.rules import LlmRule, RuleSet
from wavescribe.segment import Utterance
from wavescribe.store import Store

DEVICE = SdrDevice("d", "TEST0001", 94_000_000, 20.0)


def tuned(mode: str = "wfm", **kw) -> SdrTuning:
    return SdrTuning(DEVICE, 94_100_000, mode=mode, **kw)


def on(sdr: SdrTuning | None, sid: str = "a") -> Station:
    return Station(sid, sid, "en", (), (), sdr=sdr)


def hissy(seconds: float) -> np.ndarray:
    """A tone with white noise over it, as a station only just above the noise sounds."""
    rng = np.random.default_rng(3)
    return (tone(seconds) + 0.08 * rng.standard_normal(int(seconds * SAMPLE_RATE))).astype(
        np.float32
    )


# -- the decision ------------------------------------------------------------------------------


def test_only_broadcast_fm_through_a_receiver_is_judged() -> None:
    assert wide_fm(on(tuned()))
    assert not wide_fm(on(None))  # a stream
    assert not wide_fm(on(tuned("nfm")))  # NFM and AM have a squelch
    assert not wide_fm(on(tuned("am")))
    watch = dataclasses.replace(tuned(), watch=object())  # a band watch: every channel at once
    assert not wide_fm(on(watch))
    noisy = hissy(3.0)
    assert hiss_of(on(None), noisy) is None and hiss_of(on(tuned("nfm")), noisy) is None


def test_hissy_audio_is_weak_and_clean_audio_is_not() -> None:
    station = on(tuned())
    noisy, clean = hiss_of(station, hissy(3.0)), hiss_of(station, tone(3.0))
    assert noisy is not None and noisy >= HISS_ON_DB and heard_weak(noisy)
    assert clean is not None and clean < HISS_ON_DB - 20 and not heard_weak(clean)
    assert hiss_of(station, silence(3.0)) is None and not heard_weak(None)  # unsure: not weak
    assert heard_weak(HISS_ON_DB) and not heard_weak(HISS_ON_DB - 0.1)
    assert is_weak(["lang:es", WEAK]) and not is_weak(["weakness"]) and not is_weak(None)
    assert left_out(1) == "1 weak-signal line left out"
    assert left_out(1200) == "1,200 weak-signal lines left out"


def test_the_pipeline_flags_a_hissy_fm_line_once_and_keeps_it() -> None:
    audio = np.concatenate([hissy(2), silence(1), tone(3), silence(1)])
    plan = dataclasses.replace(PLAN, mt=None)
    weak, clear = run_pipeline([on(tuned())], audio, plan)
    assert weak.flags == (WEAK,) and weak.transcript.text == "2s"  # kept, never dropped
    assert weak.utterance.hiss_db is not None and weak.utterance.hiss_db >= HISS_ON_DB
    assert clear.flags == () and clear.utterance.hiss_db < HISS_ON_DB
    # A stream or an NFM channel hissing alike is never judged: no flag, nothing measured.
    for sdr in (None, tuned("nfm")):
        results = run_pipeline([on(sdr)], audio, plan)
        assert [r.flags for r in results] == [(), ()]
        assert {r.utterance.hiss_db for r in results} == {None}


# -- alerts ------------------------------------------------------------------------------------


def test_a_match_on_a_weak_line_is_capped_at_low(tmp_path: Path) -> None:
    rules = RuleSet.load(RULES, [pack(tmp_path)])
    text = "Corte de água em Vila Exemplo amanhã."
    [clear] = rules.evaluate(text, "pt-PT")
    [weak] = rules.evaluate(text, "pt-PT", flags=(WEAK,))
    assert (clear.severity, clear.capped) == ("critical", None)
    assert (weak.severity, weak.capped) == ("low", WEAK)
    # Heard as another language too: the weak signal is the reason given.
    [both] = rules.evaluate(text, "pt-PT", flags=("lang:en", WEAK))
    assert (both.severity, both.capped) == ("low", WEAK)
    # A low rule is low already: nothing was capped.
    low = {"rule": [{"id": "water", "topics": ["water"], "severity": "low"}]}
    [hit] = RuleSet.load(low, [tmp_path / "keywords"]).evaluate(text, "pt-PT", flags=(WEAK,))
    assert (hit.severity, hit.capped) == ("low", None)


def test_a_weak_lines_alert_is_low_says_why_and_is_never_announced(tmp_path: Path) -> None:
    alerter, actions, clock, requests, seen = make(tmp_path)
    r = result("a", "Corte de água em Vila Exemplo amanhã.", 1000.0)
    r.flags = (WEAK,)
    alerter.on_transcript(r)
    alerter.drain()
    assert seen[-1]["severity"] == "low" and seen[-1]["reason"] == "weak signal: capped at low"
    assert actions.calls == [] and requests == []  # low: logged only, nothing to translate
    # Heard clearly within the cooldown: raised, and the note goes.
    clock.now += 60
    alerter.on_transcript(result("a", "Corte de água em Vila Exemplo amanhã.", clock.now))
    alerter.drain()
    assert (seen[-1]["severity"], seen[-1]["reason"]) == ("critical", None)
    # A weak line folding into an alert above low doesn't say it holds it at low.
    clock.now += 60
    again = result("a", "Corte de água em Vila Exemplo.", clock.now)
    again.flags = (WEAK,)
    alerter.on_transcript(again)
    alerter.drain()
    assert (seen[-1]["severity"], seen[-1]["reason"], seen[-1]["mentions"]) == ("critical", None, 3)
    alerter.close()


def test_an_llm_rules_match_on_a_weak_line_is_capped_and_keeps_its_reason(tmp_path) -> None:
    rules = [LlmRule("evacuation", "they tell people to leave an area", "high")]
    reply = json.dumps(
        [
            {"rule": "evacuation", "line": 1, "reason": "leave the area"},
            {"rule": "evacuation", "line": 2, "reason": "leave now"},
        ]
    )
    seen: list = []
    c, _ = checker(RulesLlm(reply), rules, seen)
    weak = result("a", "Os moradores devem sair da zona ribeirinha.", 100.0)
    weak.flags = (WEAK,)
    clear = result("a", "Repito: os moradores devem sair da zona.", 110.0)
    c.on_transcript(weak)
    c.on_transcript(clear)
    c.flush("a")
    [(r1, [h1]), (r2, [h2])] = seen
    assert r1 is weak and (h1.severity, h1.capped, h1.reason) == ("low", WEAK, "leave the area")
    assert r2 is clear and (h2.severity, h2.capped) == ("high", None)
    # As an alert: the model's reason, then why it is low.
    alerter, _, _, _, events = make(tmp_path)
    alerter.on_hits(weak, [h1])
    alerter.drain()
    assert (events[-1]["severity"], events[-1]["reason"]) == (
        "low",
        f"leave the area; {WEAK_REASON}",
    )
    alerter.close()


# -- the store, the feed and the re-check -------------------------------------------------------


def test_the_flag_is_stored_read_back_and_carried_by_the_feed(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    r = result("a", "Chuva forte esperada esta noite.", 1000.0)
    r.flags = ("repetition", WEAK)
    store.add_transcript(r)
    [(_, _, _, _, flags)] = list(store.transcripts())
    assert flags == ("repetition", WEAK)
    [u] = store.recent("a")
    assert u["flags"] == ["repetition", WEAK]
    ev = utterance_event(u, {}, {"name": "x"})
    assert ev["flags"] == ["repetition", WEAK]
    store.close()


def test_a_recheck_that_replaces_the_text_keeps_the_weak_flag(tmp_path: Path) -> None:
    rechecker = Rechecker(registry(tmp_path))
    whisper = FakeWhisper(Calls())
    st = Station("a", "a", "pt-PT", (), ())
    samples = tone(2)
    u = Utterance("a", 1, samples, t_start=1000.0, t_end=1002.0, ready_at=1002.5)
    r = Result(
        st, u, Transcript("They said it in English.", "pt-PT", "first-asr"), flags=("lang:en", WEAK)
    )

    def at_once(run, _priority) -> bool:  # as the ASR thread runs it, with the stand-in Whisper
        run(lambda _entry, _path: whisper)
        return True

    done: list[Result] = []
    assert rechecker.offer(r, FIRST, at_once, done.append, Policies()) and done == [r]
    assert r.transcript.text == WHISPER_PT[2]
    assert r.flags == (WEAK, FLAG)


# -- summaries ---------------------------------------------------------------------------------


def test_a_digest_leaves_weak_lines_out_and_says_how_many(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    add(
        store,
        "a",
        "Corte de água amanhã no centro da vila",
        NOW - 50 * MIN,
        en="Water cut tomorrow in the town centre",
    )
    add(
        store,
        "a",
        "Na prisão a companhia de água surpreendeu",
        NOW - 40 * MIN,
        en="In the prison the water company surprised",
        flags=(WEAK,),
    )
    add(
        store,
        "b",
        "Previsão de chuva forte para a tarde",
        NOW - 30 * MIN,
        en="Heavy rain forecast for the afternoon",
    )
    add(
        store,
        "b",
        "O teste do prémio vai ser gravado amanhã",
        NOW - 20 * MIN,
        en="The prize test will be recorded tomorrow",
        flags=(WEAK,),
    )
    llm = FakeLlm("NONE: Nothing of substance.")
    d = digester(store, llm)
    picked = d.select(d.request({"minutes": 60, "language": "en"}))
    assert picked.weak == 2 and picked.skipped == 0
    assert [ln.text for sid in "ab" for ln in picked.lines[sid]] == [
        "Water cut tomorrow in the town centre",
        "Heavy rain forecast for the afternoon",
    ]
    out = d.run(d.request({"minutes": 60, "language": "en"})).payload()
    assert out["counts"]["weak"] == 2 and out["counts"]["read"] == 2
    assert "prison" not in llm.prompts[0] and "prize" not in llm.prompts[0]
    assert out["notice"].startswith("Written by the local model from 2 of 4 lines heard ")
    assert "it can miss things or get them wrong. 2 weak-signal lines left out." in out["notice"]
    store.close()


def test_a_digest_of_only_weak_lines_reads_nothing_and_says_so(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    for i in range(3):
        add(
            store,
            "a",
            f"Frase ouvida com ruído número {i} sobre a cidade",
            NOW - (30 - i) * MIN,
            flags=(WEAK,),
        )
    llm = FakeLlm("- invented [1].")
    d = digester(store, llm)
    out = d.run(d.request({"minutes": 60, "stations": ["a"]})).payload()
    assert llm.prompts == [] and out["outcome"] == "nothing_stood_out"
    # (and that nothing was written down before them)
    assert out["text"].startswith(
        "Nothing to read among the 3 lines said: 3 weak-signal lines left out. Nothing was heard"
    )
    store.close()


def test_ask_leaves_weak_lines_out_and_its_plan_says_how_many(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    for text, t, flags in [
        ("O abastecimento de água foi reposto", NOW - 2 * 3600, ()),
        ("A companhia de água surpreendeu na prisão", NOW - 3600, (WEAK,)),
    ]:
        r = result("a", text, t)
        r.flags = flags
        store.add_transcript(r)
    plan = {
        "stations": [],
        "from": "2026-03-04 00:00",
        "to": "2026-03-04 12:00",
        "terms": ["água"],
        "overview": False,
    }
    events: list = []
    asker = make_asker(store, AskLlm(plan))
    assert asker.ask("A água voltou?", [], lambda name, data: events.append((name, data)))
    got = dict(events[:2])
    assert got["plan"]["weak"] == 1
    assert [s["text"] for s in got["sources"]["sources"]] == ["O abastecimento de água foi reposto"]
    store.close()


@pytest.mark.parametrize("flags", [(), ("lang:en",)])
def test_lines_heard_clearly_are_never_left_out(tmp_path: Path, flags: tuple[str, ...]) -> None:
    store = Store(tmp_path / "w.db")
    add(
        store,
        "a",
        "Corte de água amanhã no centro da vila",
        NOW - 50 * MIN,
        en="Water cut tomorrow in the town centre",
        flags=flags,
    )
    d = digester(store)
    picked = d.select(d.request({"minutes": 60, "language": "en"}))
    assert picked.weak == 0 and picked.said == {"a": 1}
    store.close()
