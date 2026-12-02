# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path

import pytest

from tests.alerts.test_alerts import CONFIG, FakeActions, latest, settle, watched
from tests.alerts.test_rules import RULES, pack
from tests.pipeline.test_store import result
from wavescribe.alerts import Alerter, merge_page, parse_alerts
from wavescribe.rules import LlmRule, RuleSet, parse_rule
from wavescribe.rules.llm import (
    MAX_QUOTED,
    MAX_QUOTED_CHARS,
    RULES_DUE_PRIORITY,
    RULES_PRIORITY,
    LlmRuleChecker,
    parse_matches,
    quote_spans,
)


def test_page_keyword_rules_carry_their_own_terms_per_language(tmp_path: Path) -> None:
    page = [
        {
            "id": "bridge",
            "severity": "high",
            "terms": {"pt-PT": ["ponte fechada"], "uk": ["міст закрито"]},
        },
        {"id": "water", "severity": "low", "terms": {"pt": ["torneira"]}},  # replaces the file's
        {"id": "only-b", "severity": "medium", "terms": {"pt": ["ponte"]}, "stations": ["b"]},
    ]
    rules = RuleSet.load(RULES, [pack(tmp_path)], page, disabled=("conflict",))
    assert [r.id for r in rules.rules] == ["bridge", "water", "only-b"]
    [hit] = rules.evaluate("A ponte fechada desde ontem.", "pt-PT", station="a")
    assert (hit.rule_id, hit.severity, hit.terms) == ("bridge", "high", ["ponte fechada"])
    assert [h.rule_id for h in rules.evaluate("Міст закрито.", "uk", station="a")] == ["bridge"]
    # Ukrainian has no keyword pack here, but its own terms still match.
    on_b = rules.evaluate("A ponte fechada.", "pt-PT", station="b")
    assert sorted(h.rule_id for h in on_b) == ["bridge", "only-b"]
    assert rules.evaluate("Corte de água.", "pt-PT") == []  # the file's water rule was replaced
    assert rules.evaluate("Sabotagem!", "pt-PT") == []  # switched off on the page


def test_rule_validation() -> None:
    assert isinstance(parse_rule({"id": "x", "kind": "llm", "prompt": "an evacuation"}), LlmRule)
    for bad in (
        {"id": "Bad Id", "terms": {"en": ["a"]}},
        {"id": "x\n", "terms": {"en": ["a"]}},
        {"id": "x", "kind": "llm"},
        {"id": "x"},
        {"id": "x", "terms": {"en": ["a"]}, "severity": "urgent"},
    ):
        with pytest.raises(ValueError):
            parse_rule(bad)


class FakeLlm:
    model_id = "fake-llm"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list = []

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        self.prompts.append(messages)
        return self.reply


asked: list[dict] = []  # how the last checker's jobs were queued, beside ``jobs``


def checker(llm: FakeLlm, rules: list[LlmRule], seen: list, clock=None):
    jobs: list = []
    asked.clear()

    def submit(run, name, priority, station=None, **how):
        jobs.append((name, priority, station))
        asked.append(how)
        run(llm)
        return True

    c = LlmRuleChecker(
        lambda: rules,
        submit,
        lambda r, hits: seen.append((r, hits)),
        interval_s=30,
        max_chars=200,
        clock=clock or (lambda: 0.0),
        timer=False,
    )
    return c, jobs


def test_llm_rules_read_a_stations_text_in_batches(tmp_path: Path) -> None:
    rules = [
        LlmRule("evacuation", "they tell people to leave an area", "high"),
        LlmRule("elsewhere", "anything", "low", stations=("zzz",)),
    ]
    matches = [
        {"rule": "evacuation", "line": 2, "reason": "evacuation ordered"},
        {"rule": "nope", "line": 1},
        {"rule": "evacuation", "line": 9},
        {"rule": "evacuation", "line": True},
    ]  # true is not line 1
    reply = json.dumps(matches)
    llm, seen, now = FakeLlm(reply), [], [0.0]
    c, jobs = checker(llm, rules, seen, clock=lambda: now[0])
    first = result("a", "Bom dia, são oito horas.", 100.0)
    second = result("a", "A Proteção Civil pede aos moradores que saiam da zona.", 110.0)
    other = result("a", "Isto ouviu-se como espanhol", 120.0)
    other.flags = ("lang:es",)
    for r in (first, second, other):
        c.on_transcript(r)
    assert jobs == []  # not enough text yet, and not due
    now[0] = 31.0
    c.tick()
    assert jobs == [("llm-rules", RULES_PRIORITY, "a")]  # counted against it if not run
    # Behind everything else the model does, for a minute at most; by the rules' names.
    [how] = asked
    assert how["put_off_s"] == 60.0 and how["urgent"] == RULES_DUE_PRIORITY
    assert "evacuation" in how["about"]
    prompt = llm.prompts[0][1]["content"]
    assert "- evacuation: they tell people to leave an area" in prompt
    assert "elsewhere" not in prompt  # that rule is for another station
    assert "[2] " in prompt and "saiam da zona" in prompt and "espanhol" not in prompt
    # No language chosen for the reader: the reason is in the line's own, never one picked.
    assert "Portuguese (Portugal)" in prompt and "a few words in Portuguese (Portugal)" in prompt
    assert "English" not in prompt
    c.reason_language = lambda: "uk"  # the home's, as it is when asked
    assert "a few words in Ukrainian" in c.messages([second], rules[:1])[1]["content"]
    [(r, [hit])] = seen
    assert r is second and (hit.rule_id, hit.severity, hit.kind) == ("evacuation", "high", "llm")
    assert hit.reason == "evacuation ordered"
    assert c.status()["checks"] == 1 and c.status()["matches"] == 1


def test_a_full_batch_is_checked_at_once_and_a_non_llm_is_reported() -> None:
    class Madlad:
        model_id = "madlad"

    jobs: list = []
    c = LlmRuleChecker(
        lambda: [LlmRule("x", "y", "high")],
        lambda run, name, prio, **_: (jobs.append(name), run(Madlad()), True)[2],
        lambda r, h: None,
        max_chars=20,
        timer=False,
    )
    c.on_transcript(result("a", "Um texto bastante comprido para encher o lote.", 1.0))
    assert jobs == ["llm-rules"] and "need an LLM" in c.status()["error"]


def test_replies_are_parsed_leniently() -> None:
    assert parse_matches("[]") == []
    assert parse_matches('```json\n[{"rule": "a", "line": 1}]\n```') == [{"rule": "a", "line": 1}]
    assert parse_matches('Sure! {"real": true, "reason": "x"} hope that helps') == [
        {"real": True, "reason": "x"}
    ]
    assert parse_matches('Matches: [{"rule": "a", "line": 2}] done') == [{"rule": "a", "line": 2}]


def make_alerter(tmp_path: Path, page_rules: list, store=None):
    raw, rules, disabled = merge_page(CONFIG, {"rule": page_rules})
    config = parse_alerts(raw, None, pack(tmp_path), rules, disabled)
    actions, delivered = FakeActions(), []
    alerter = Alerter(config, store=store, actions=actions, station_names={"a": "Rádio A"})
    alerter.on_delivered = lambda a, sev, text, tr: delivered.append((a["rule"], sev, a["reason"]))
    return alerter, actions, delivered


def test_verified_keyword_rules_wait_for_the_llm_before_announcing(tmp_path: Path) -> None:
    page = [
        {"id": "bridge", "severity": "high", "verify": True, "terms": {"pt": ["ponte fechada"]}}
    ]
    alerter, actions, delivered = make_alerter(tmp_path, page)
    seen = watched(alerter)
    asked: list = []
    alerter.verify = lambda r, hit, rule: asked.append((r, hit, rule))
    r = result("a", "A ponte fechada desde ontem.", 100.0)
    alerter.on_transcript(r)
    [alert] = settle(seen)
    assert alert["severity"] == "low" and actions.calls == []  # held until the LLM says yes
    assert "place" not in alert  # no model has had a part in it yet
    [(_, hit, rule)] = asked
    assert hit.severity == "high" and hit.again and rule.id == "bridge"

    hit.reason, hit.place = "the bridge is closed", "own_computer"  # its check, answered there
    alerter.on_hits(r, [hit])
    for _ in range(100):
        if len(delivered) == 2:
            break
        settle(seen)
    alert = latest(seen, "bridge")
    assert alert["severity"] == "high" and alert["mentions"] == 1  # same utterance, counted once
    assert alert["place"] == "own_computer" and alert["place_words"] == (
        "on another computer of yours"
    )  # kept as it was, for the record
    assert [c[0] for c in actions.calls] == ["notify"]
    assert delivered[-1] == ("bridge", "high", "the bridge is closed")
    alerter.close()


def test_llm_rule_hits_become_alerts_with_their_reason(tmp_path: Path) -> None:
    alerter, _actions, delivered = make_alerter(
        tmp_path,
        [{"id": "evacuation", "kind": "llm", "prompt": "leave the area", "severity": "medium"}],
    )
    seen = watched(alerter)
    assert [r.id for r in alerter.config.rules.llm_rules] == ["evacuation"]
    from wavescribe.rules import Hit

    r = result("a", "Saiam da zona.", 100.0)
    alerter.on_hits(r, [Hit("evacuation", "medium", [], [], [], kind="llm", reason="leave")])
    [alert] = settle(seen)
    assert (alert["kind"], alert["reason"], alert["severity"]) == ("llm", "leave", "medium")
    assert delivered == [("evacuation", "medium", "leave")]
    alerter.close()


def test_an_alert_keeps_the_reason_that_goes_with_its_quote(tmp_path: Path) -> None:
    from wavescribe.rules import Hit

    page = [
        {"id": "evacuation", "kind": "llm", "prompt": "leave the area", "severity": "medium"},
        {"id": "bridge", "severity": "high", "verify": True, "terms": {"pt": ["ponte fechada"]}},
    ]
    alerter, _actions, _delivered = make_alerter(tmp_path, page)
    seen = watched(alerter)
    for text, reason in (
        ("Saiam da zona.", "people told to leave"),
        ("A zona foi evacuada.", "the area was cleared"),
    ):
        hit = Hit("evacuation", "medium", [], [], [], kind="llm", reason=reason)
        alerter.on_hits(result("a", text, 100.0), [hit])
    alert = latest(seen, "evacuation")
    assert (alert["quote"], alert["reason"], alert["mentions"]) == (
        "Saiam da zona.",
        "people told to leave",
        2,
    )

    # A verified keyword rule opens its alert before the LLM has answered: the reason arrives
    # afterwards and is kept, and a later mention's reason doesn't replace it either.
    asked: list = []
    alerter.verify = lambda r, hit, rule: asked.append((r, hit))
    for text in ("A ponte fechada desde ontem.", "Ponte fechada ao trânsito."):
        alerter.on_transcript(result("a", text, 200.0))
    assert latest(seen, "bridge")["reason"] is None
    for (r, hit), reason in zip(asked, ("the bridge is closed", "closed to traffic"), strict=True):
        hit.reason = reason
        alerter.on_hits(r, [hit])
    bridge = latest(seen, "bridge")
    assert (bridge["quote"], bridge["reason"]) == (
        "A ponte fechada desde ontem.",
        "the bridge is closed",
    )
    alerter.close()


def marked(text: str, spans) -> list[str]:
    return [text[a:b] for a, b in spans]


def test_a_rule_in_words_marks_the_exact_words_the_model_relied_on() -> None:
    text = "Bom dia. A Proteção Civil pede aos moradores que saiam da zona\n ribeirinha já."
    rules = [LlmRule("evacuation", "they tell people to leave an area", "high")]
    reply = json.dumps(
        [
            {
                "rule": "evacuation",
                "line": 1,
                "words": ["saiam da zona ribeirinha"],
                "reason": "people told to leave",
            }
        ]
    )
    llm, seen = FakeLlm(reply), []
    c, _ = checker(llm, rules, seen)
    c.on_transcript(result("a", text, 100.0))
    c.flush("a")
    [(_, [hit])] = seen
    # Found as written once spaces count as one; marked where the line has them.
    assert marked(text, hit.spans) == ["saiam da zona\n ribeirinha"] and hit.exact_words is True
    assert '"words"' in llm.prompts[0][1]["content"]


def test_words_that_are_not_in_the_line_mark_nothing() -> None:
    rules = [LlmRule("evacuation", "they tell people to leave an area", "high")]
    text = "A Proteção Civil pede aos moradores que saiam da zona."
    for words in (
        "abandonem as casas",
        "Saiam da zona",
        ["saiam  da  área"],
        "",
        "  ",
        None,
        123,
        {"a": 1},
        "[1] 10:00 saiam da zona",
        ["...", "!"],
    ):
        reply = json.dumps([{"rule": "evacuation", "line": 1, "words": words, "reason": "r"}])
        seen: list = []
        c, _ = checker(FakeLlm(reply), rules, seen)
        c.on_transcript(result("a", text, 100.0))
        c.flush("a")
        [(_, [hit])] = seen  # the match stands; only no highlight is made up
        assert hit.spans == [] and hit.exact_words is False, words
    seen = []
    c, _ = checker(FakeLlm('[{"rule": "evacuation", "line": 1}]'), rules, seen)  # no words at all
    c.on_transcript(result("a", text, 100.0))
    c.flush("a")
    assert seen[0][1][0].exact_words is False


def test_several_passages_each_found_or_dropped_on_its_own() -> None:
    text = "A ponte fechada desde ontem. A ponte fechada ao trânsito até sexta."
    spans = quote_spans(text, ["ponte fechada", "até sexta", "ponte partida", 7])
    # Every place a passage occurs is marked, as a keyword's are; the invented one is dropped.
    assert marked(text, spans) == ["ponte fechada", "ponte fechada", "até sexta"]
    # Overlapping passages are merged into one mark.
    assert marked(text, quote_spans(text, ["ponte fechada desde", "desde ontem"])) == [
        "ponte fechada desde ontem"
    ]
    # At most MAX_QUOTED passages count.
    many = ["A"] * MAX_QUOTED + ["sexta"]
    assert "sexta" not in marked(text, quote_spans(text, many))
    # The same match listed twice by the model: one hit, with the words of both.
    rules = [LlmRule("bridge", "a bridge is closed", "medium")]
    reply = json.dumps(
        [
            {"rule": "bridge", "line": 1, "words": "desde ontem", "reason": "r"},
            {"rule": "bridge", "line": 1, "words": ["até sexta"]},
        ]
    )
    seen: list = []
    c, _ = checker(FakeLlm(reply), rules, seen)
    c.on_transcript(result("a", text, 100.0))
    c.flush("a")
    [(_, [hit])] = seen
    assert marked(text, hit.spans) == ["desde ontem", "até sexta"] and hit.exact_words


def test_a_long_line_is_marked_at_the_right_place() -> None:
    text = "palavra " * 240 + "a estrada nacional está cortada nos dois sentidos."
    [(a, b)] = quote_spans(text, "estrada nacional está cortada")
    assert a > 1900 and text[a:b] == "estrada nacional está cortada"
    assert quote_spans(text, "x" * (MAX_QUOTED_CHARS + 1)) == []  # not a quote but a copy
    # A passage that nearly matches everywhere is still read once along the line.
    assert quote_spans("a " * 2000, "a " * 50 + "b") == []
    # Spaceless scripts: no word edges assumed.
    spaceless = "今日は橋が通行止めです"
    assert marked(spaceless, quote_spans(spaceless, "通行止め")) == ["通行止め"]


def test_an_alert_keeps_the_marks_of_its_quote(tmp_path: Path) -> None:
    from wavescribe.rules import Hit
    from wavescribe.store import Store

    store = Store(tmp_path / "w.db")
    page = [
        {"id": "evacuation", "kind": "llm", "prompt": "leave the area", "severity": "medium"},
        {"id": "shelter", "kind": "llm", "prompt": "go to a shelter", "severity": "medium"},
    ]
    alerter, _actions, _delivered = make_alerter(tmp_path, page, store=store)
    seen = watched(alerter)
    r = result("a", "Saiam da zona já.", 100.0)
    store.add_transcript(r)
    alerter.on_hits(
        r,
        [
            Hit(
                "evacuation", "medium", [], [], [(0, 13)], kind="llm", reason="x", exact_words=True
            ),
            Hit("shelter", "medium", [], [], [], kind="llm", reason="y", exact_words=False),
        ],
    )
    settle(seen, 2)
    by_rule = {a["rule"]: a for a in store.alerts()}
    assert by_rule["evacuation"]["spans"] == [[0, 13]]
    assert by_rule["evacuation"]["exact_words"] is True
    assert (by_rule["shelter"]["spans"], by_rule["shelter"]["exact_words"]) == ([], False)
    live = latest(seen, "evacuation")
    assert (live["spans"], live["exact_words"]) == ([[0, 13]], True)
    [u] = store.recent("a")  # the transcript's own marks, as a keyword hit's
    assert {h["rule"]: h["spans"] for h in u["hits"]}["evacuation"] == [[0, 13]]
    alerter.close()
    store.close()
