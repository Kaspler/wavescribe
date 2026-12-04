# SPDX-License-Identifier: Apache-2.0
"""Alerts for the tests: a keyword pack, the rules on it, the tracked example rules, an alerter with
stand-in actions and the alerts it tells of, rules a stand-in language model checks, and keyword
rules whose alerts a stand-in checks first."""

import shutil
import threading
import time
from pathlib import Path

from tests.support.fakes.clock import FakeClock
from tests.support.pipeline import result
from tests.support.wait import wait_for
from wavescribe.alerts import Alerter, load_alerts, merge_page, parse_alerts
from wavescribe.alerts.actions import ActionError
from wavescribe.rules import Hit, KeywordRule, LlmRule, parse_rule
from wavescribe.rules.llm import LlmRuleChecker


def pack(tmp_path: Path) -> Path:
    d = tmp_path / "keywords"
    d.mkdir()
    (d / "pt.toml").write_text(
        'language = "pt"\n[topics]\nwater = ["corte de água", "sem água"]\n'
        'conflict = ["sabotagem"]\n[places]\nlocal = ["Vila Exemplo"]\n'
    )
    return d


RULES = {
    "rule": [
        {"id": "water", "topics": ["water"], "near": ["local"], "severity": "high"},
        {"id": "conflict", "topics": ["conflict"], "severity": "medium"},
    ]
}


def tracked_example(tmp_path: Path):
    """The tracked example rules and pack (not a private pack that may sit next to them)."""
    kw = tmp_path / "tracked"
    kw.mkdir()
    shutil.copy("config/keywords/pt.example.toml", kw / "pt.example.toml")
    return load_alerts(Path("config/alerts.example.toml"), kw)


CONFIG = {
    **RULES,
    "delivery": {"notify_language": "en", "translation_wait_s": 2, "cooldown_minutes": 15},
    "speak": {
        "de": {
            "voice": "Anna",
            "intro": "Achtung. Das Radio meldet:",
            "fallback": "Achtung. Radio.",
        },
    },
    "actions": {
        "critical": ["notify", "speak:de", "log"],
        "high": ["notify", "log"],
        "medium": ["notify", "log"],
        "low": ["log"],
    },
}
DE = "Morgen wird im Stadtzentrum wegen Reparaturen an den Leitungen das Wasser abgestellt."
EN = "Water will be cut tomorrow in the city centre because of pipe repairs."


class FakeActions:
    def __init__(
        self,
        fail: set[str] = frozenset(),
        shown_by: str | None = None,
        voices: frozenset[str] = frozenset({"Anna", "Samantha"}),
    ) -> None:
        self.calls: list[tuple] = []
        self.sounds: list[str | None] = []
        self.notices: list = []
        self.fail = fail
        self.shown_by = shown_by  # what notify says showed it, as alerts/notify.py does
        self.installed = set(voices)  # the voices macOS has

    def notify(self, title: str, body: str, *, sound: str | None = None, notice=None):
        if "notify" in self.fail:
            raise ActionError("notifications are off")
        digest = notice is not None and notice.kind == "digest"
        self.calls.append(("show" if digest else "notify", title, body))  # show: a digest
        self.sounds.append(sound)
        self.notices.append(notice)
        return self.shown_by

    def speak(self, voice: str, text: str) -> None:
        if "speak" in self.fail:
            raise ActionError("no audio device")
        self.calls.append(("speak", voice, text))

    def speak_until(self, voice: str, text: str, stopped) -> bool:
        if stopped():
            return False
        self.speak(voice, text)
        return True

    def voices(self) -> set[str]:
        return self.installed


def make(tmp_path, translations=None, *, fail=frozenset(), store=None, wait=2.0, **delivery):
    raw = {**CONFIG, "delivery": {**CONFIG["delivery"], "translation_wait_s": wait, **delivery}}
    config = parse_alerts(raw, None, pack(tmp_path))
    actions, clock, seen = FakeActions(fail), FakeClock(), []
    alerter = Alerter(
        config,
        store=store,
        actions=actions,
        clock=clock,
        on_alert=seen.append,
        station_names={"a": "Rádio A"},
    )
    requests = []

    def translate(text, source, targets, callback):
        requests.append((text, source, list(targets)))
        if translations is not None:
            threading.Thread(
                target=callback,
                args=({t: translations[t] for t in targets if t in translations}, "fake-mt"),
            ).start()

    alerter.attach(translate)
    return alerter, actions, clock, requests, seen


def newest(seen: list[dict]) -> dict[tuple[str, float], dict]:
    """Each alert's newest event, as observers got them; an alert is its rule and when it began
    (it has no id without a store)."""
    return {(e["rule"], e["first_at"]): e for e in seen}


def watched(alerter: Alerter) -> list[dict]:
    """What ``alerter``'s observers are told from now on."""
    seen: list[dict] = []
    alerter.on_alert = seen.append
    return seen


def latest(seen: list[dict], rule: str = "water") -> dict:
    """The newest event of ``rule``'s alert."""
    return [e for e in seen if e["rule"] == rule][-1]


def settle(seen: list[dict], n: int = 1, timeout: float = 5) -> list[dict]:
    """Wait until n alerts have left 'pending'; each one's newest event."""

    def done() -> list[dict]:
        left = [e for e in newest(seen).values() if e["status"] != "pending"]
        return left if len(left) >= n else []

    wait_for(done, timeout, "alerts never delivered")
    time.sleep(0.05)
    return done()


def quiet(tmp_path: Path, *, fail=frozenset(), remind=None, severity="high"):
    """An Alerter without a translator, so each delivery is queued at once (``drain`` waits for
    it), with the webhooks' calls and the feed's events recorded."""
    tmp_path.mkdir(exist_ok=True)
    rule = {"id": "water", "topics": ["water"], "near": ["local"], "severity": severity}
    delivery = {**CONFIG["delivery"]} | ({} if remind is None else {"remind_minutes": remind})
    config = parse_alerts({**CONFIG, "rule": [rule], "delivery": delivery}, None, pack(tmp_path))
    actions, clock, seen, pushed, tries = FakeActions(fail), FakeClock(), [], [], []
    alerter = Alerter(config, actions=actions, clock=clock, on_alert=seen.append)
    alerter.on_delivered = lambda payload, severity, _text, _c: pushed.append(payload["change"])
    deliver = alerter._deliver
    alerter._deliver = lambda *a: (tries.append(a[1]), deliver(*a))
    return alerter, actions, clock, seen, pushed, tries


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


def make_alerter(tmp_path: Path, page_rules: list, store=None):
    raw, rules, disabled = merge_page(CONFIG, {"rule": page_rules})
    config = parse_alerts(raw, None, pack(tmp_path), rules, disabled)
    actions, delivered = FakeActions(), []
    alerter = Alerter(config, store=store, actions=actions, station_names={"a": "Rádio A"})
    alerter.on_delivered = lambda a, sev, text, tr: delivered.append((a["rule"], sev, a["reason"]))
    return alerter, actions, delivered


YES = '{"real": true, "reason": "the bridge is shut"}'
NO = '{"real": false, "reason": "a song"}'


class NotAnLlm:
    model_id = "only-translates"


def rule(unverified: str | None = None, severity: str = "high") -> KeywordRule:
    raw = {
        "id": "bridge",
        "severity": severity,
        "verify": True,
        "terms": {"es": ["puente cerrado"]},
    }
    parsed = parse_rule(raw if unverified is None else {**raw, "unverified": unverified})
    assert isinstance(parsed, KeywordRule)
    return parsed


class Verifier:
    """An LlmRuleChecker whose checks of keyword hits go as ``how`` says: one of WAYS, or "yes"
    or "no" for a model that answers. Its clock is ``now``; a check that is to time out does
    after 20 ms."""

    def __init__(self, how: str, on_hits=None) -> None:
        self.now = 1000.0
        self.asked = 0  # checks asked for
        self.waiting: list = []  # jobs queued and never run
        self.raised: list[Hit] = []

        def raised(r, hits: list[Hit]) -> None:
            self.raised.extend(hits)
            if on_hits is not None:
                on_hits(r, hits)

        self.checker = LlmRuleChecker(
            lambda: [],
            self.submit,
            raised,
            timer=False,
            clock=lambda: self.now,
            has_llm=lambda: self.how != "no model",
        )
        self.how = how

    @property
    def how(self) -> str:
        return self._how

    @how.setter
    def how(self, how: str) -> None:
        self._how = how
        self.checker.verify_timeout_s = 0.02 if how == "timeout" else 60.0

    def submit(self, run, name, priority, station=None, **how) -> bool:
        self.asked += 1
        if self.how in ("queue full", "no model"):
            return False
        if self.how == "timeout":
            self.waiting.append(run)
            return True
        llm = FakeLlm({"yes": YES, "no": NO}.get(self.how, "sure!"))
        if self.how == "crash":
            llm.complete = lambda *a, **k: 1 / 0  # type: ignore[method-assign]
        run(NotAnLlm() if self.how == "not an llm" else llm)
        return True

    def verify(self, rule: KeywordRule, severity: str | None = None) -> Hit:
        hit = Hit(rule.id, severity or rule.severity, ["puente cerrado"], [], [], again=True)
        said = result("a", "El puente cerrado desde ayer.", 1.0, "es-ES")
        self.checker.verify(said, hit, rule)
        return hit

    def counts(self) -> dict:
        return self.checker.status()["verify"]

    def unanswered(self, tries: int) -> None:
        """Wait until that many tries are known not to have answered (a timeout takes 20 ms)."""
        wait_for(lambda: sum(self.counts()["not_run"].values()) >= tries)
