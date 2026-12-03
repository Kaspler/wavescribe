# SPDX-License-Identifier: Apache-2.0
import dataclasses
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.alerts.test_rules import RULES, pack
from tests.pipeline.test_store import result
from tests.support.fakes.clock import FakeClock
from tests.support.wait import wait_for
from wavescribe.alerts import Alerter, parse_alerts
from wavescribe.alerts.actions import ActionError
from wavescribe.alerts.cap import NS, to_cap
from wavescribe.config import ConfigError
from wavescribe.store import Store

CONFIG = {
    **RULES,
    "delivery": {"notify_language": "en", "translation_wait_s": 2, "cooldown_minutes": 15},
    "speak": {
        "uk": {"voice": "Lesya", "intro": "Увага. Радіо повідомляє:", "fallback": "Увага. Радіо."},
    },
    "actions": {
        "critical": ["notify", "speak:uk", "log"],
        "high": ["notify", "log"],
        "medium": ["notify", "log"],
        "low": ["log"],
    },
}
UK = "Завтра відключать воду в центрі міста через ремонт труб."
EN = "Water will be cut tomorrow in the city centre because of pipe repairs."


class FakeActions:
    def __init__(self, fail: set[str] = frozenset(), shown_by: str | None = None) -> None:
        self.calls: list[tuple] = []
        self.sounds: list[str | None] = []
        self.notices: list = []
        self.fail = fail
        self.shown_by = shown_by  # what notify says showed it, as alerts/notify.py does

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
        return {"Lesya"}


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


def test_critical_alert_is_notified_in_english_and_spoken_in_ukrainian(tmp_path: Path) -> None:
    alerter, actions, _, requests, seen = make(tmp_path, {"en": EN, "uk": UK})
    r = result("a", "Corte de água em Vila Nova amanhã.", 1000.0)
    alerter.on_transcript(r)
    [alert] = settle(seen)
    assert [h.rule_id for h in r.hits] == ["water"]  # the page highlights these
    assert requests == [("Corte de água em Vila Nova amanhã.", "pt-PT", ["en", "uk"])]
    assert actions.calls == [
        ("notify", "CRITICAL · water · Rádio A", EN),
        ("speak", "Lesya", f"Увага. Радіо повідомляє: {UK}"),
    ]
    assert alert["status"] == "delivered" and alert["delivered_severity"] == "critical"
    assert alert["actions"] == {"notify": "ok", "speak:uk": "ok", "log": "ok"}
    assert seen[-1]["status"] == "delivered" and seen[-1]["summaries"]["uk"] == UK


def test_words_heard_in_the_voices_language_are_spoken_after_its_intro(tmp_path: Path) -> None:
    config = {
        **CONFIG,
        "speak": {
            "pt": {"voice": "Lesya", "intro": "Atenção. A rádio diz:", "fallback": "Atenção."}
        },
        "actions": {**CONFIG["actions"], "critical": ["speak:pt"]},
    }
    seen: list[dict] = []
    alerter = Alerter(
        parse_alerts(config, None, pack(tmp_path)),
        actions=(actions := FakeActions()),
        on_alert=seen.append,
    )
    alerter.attach(lambda text, source, targets, callback: callback({}, "fake-mt"))
    alerter.on_transcript(result("a", "Corte de água em Vila Nova amanhã.", 1000.0))
    settle(seen)
    # Untranslated, as they are already in its language, but never as if the radio spoke.
    assert actions.calls == [
        ("speak", "Lesya", "Atenção. A rádio diz: Corte de água em Vila Nova amanhã.")
    ]


def test_translation_in_the_wrong_language_is_never_spoken(tmp_path: Path) -> None:
    # A translator answering in English when asked for Ukrainian (it happened in testing).
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": EN})
    alerter.on_transcript(result("a", "Corte de água em Vila Nova amanhã.", 1000.0))
    [alert] = settle(seen)
    assert ("speak", "Lesya", "Увага. Радіо.") in actions.calls  # the fixed fallback phrase
    assert alert["summaries"] == {"en": EN}


def test_delivery_does_not_wait_forever_for_a_translation(tmp_path: Path) -> None:
    alerter, actions, _, _, seen = make(tmp_path, translations=None, wait=0.1)  # never answers
    t0 = time.time()
    alerter.on_transcript(result("a", "Corte de água em Vila Nova amanhã.", 1000.0))
    settle(seen)
    assert time.time() - t0 < 2
    assert actions.calls[0] == (
        "notify",
        "CRITICAL · water · Rádio A",
        "Corte de água em Vila Nova amanhã.",
    )
    assert actions.calls[1] == ("speak", "Lesya", "Увага. Радіо.")


def test_repeats_inside_the_cooldown_are_folded_in_not_announced(tmp_path: Path) -> None:
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN})
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    settle(seen)
    clock.now += 600
    alerter.on_transcript(result("b", "Sem água em Lisboa desde manhã.", 1600.0))
    time.sleep(0.2)
    notes = [c for c in actions.calls if c[0] == "notify"]
    assert len(notes) == 1
    [alert] = newest(seen).values()
    assert alert["mentions"] == 2 and alert["stations"] == ["a", "b"]
    assert alert["terms"] == ["corte de água", "sem água"]


def test_the_cooldown_ends_and_a_new_alert_is_announced(tmp_path: Path) -> None:
    # The negative path: a guard never seen to decline isn't a guard, and vice versa.
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN})
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    settle(seen)
    clock.now += 15 * 60 + 1
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 2000.0))
    settle(seen, 2)
    assert len(newest(seen)) == 2  # a new alert, not the first one again
    assert len([c for c in actions.calls if c[0] == "notify"]) == 2


BULLETIN = "Corte de água em Lisboa durante toda a manhã por causa das obras na conduta principal."


def low_line(sid: str, text: str, t: float):
    r = result(sid, text, t)
    r.flags = ["lang:es"]  # heard as another language: it never rises above low
    return r


def test_a_low_alerts_line_said_again_within_a_day_folds_into_it(tmp_path: Path) -> None:
    """A programme broadcast again hours later says the same lines, cut a little differently:
    while the alert they raised stayed low, a repeat is a mention of it, not another alert."""
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN})
    alerter.on_transcript(low_line("a", BULLETIN, 1000.0))
    assert latest(seen)["severity"] == "low"
    clock.now += 6 * 3600
    alerter.on_transcript(low_line("a", "Repetimos: " + BULLETIN.lower(), 2000.0))
    assert len(newest(seen)) == 1 and latest(seen)["mentions"] == 2
    clock.now += 60
    alerter.on_transcript(low_line("b", BULLETIN, 2100.0))  # another station: its own
    first, second = newest(seen).values()
    assert first["mentions"] == 2 and second["mentions"] == 1
    clock.now += 25 * 3600
    alerter.on_transcript(low_line("a", BULLETIN, 3000.0))  # a day later: a new one
    assert len(newest(seen)) == 3
    clock.now += 6 * 3600
    alerter.on_transcript(low_line("a", "Corte de água em Lisboa.", 4000.0))  # too short to tell
    assert latest(seen)["mentions"] == 1
    assert not [c for c in actions.calls if c[0] == "notify"]


def test_an_announced_alerts_line_said_again_after_the_cooldown_is_announced_again(
    tmp_path: Path,
) -> None:
    """An official notice read again later is announced again, as before: only alerts that
    stayed low fold their repeats in."""
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN})
    alerter.on_transcript(result("a", BULLETIN, 1000.0))
    settle(seen)
    clock.now += 6 * 3600
    alerter.on_transcript(result("a", BULLETIN, 2000.0))
    settle(seen, 2)
    assert len(newest(seen)) == 2  # a new alert, not the first one again
    assert len([c for c in actions.calls if c[0] == "notify"]) == 2


def test_an_alert_that_gets_more_serious_is_announced_again(tmp_path: Path) -> None:
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    settle(seen)
    clock.now += 60
    alerter.on_transcript(result("a", "Corte de água também em Vila Nova.", 1060.0))
    wait_for(lambda: latest(seen)["delivered_severity"] == "critical")
    assert [c[0] for c in actions.calls] == ["notify", "notify", "speak"]
    assert latest(seen)["mentions"] == 2


def held(tmp_path: Path, n: int = 3) -> tuple[Alerter, FakeActions, FakeClock, list[dict]]:
    rule = {
        "id": "water",
        "topics": ["water"],
        "near": ["local"],
        "severity": "high",
        "min_mentions": n,
    }
    config = parse_alerts({**CONFIG, "rule": [rule]}, None, pack(tmp_path))
    actions, clock, seen = FakeActions(), FakeClock(), []
    return Alerter(config, actions=actions, clock=clock, on_alert=seen.append), actions, clock, seen


def test_min_mentions_holds_an_alert_at_low_until_it_is_repeated(tmp_path: Path) -> None:
    alerter, actions, clock, seen = held(tmp_path, n=3)
    for i, station in enumerate("aab"):
        alerter.on_transcript(result(station, "Corte de água em Lisboa.", 1000.0 + 60 * i))
        alerter.drain()
        if i < 2:
            assert actions.calls == [] and latest(seen)["severity"] == "low"
        clock.now += 60
    alerter.drain()
    assert [c[0] for c in actions.calls] == ["notify"]
    [alert] = newest(seen).values()
    assert (alert["severity"], alert["mentions"], alert["delivered_severity"]) == (
        "high",
        3,
        "high",
    )


def test_a_local_place_confirms_at_the_first_mention(tmp_path: Path) -> None:
    alerter, actions, _, seen = held(tmp_path, n=3)
    alerter.on_transcript(result("a", "Corte de água em Vila Nova.", 1000.0))
    alerter.drain()
    assert latest(seen)["severity"] == "critical"  # raised by the place, not held
    assert [c[0] for c in actions.calls] == ["notify", "speak"]


def test_mentions_heard_as_another_language_never_confirm(tmp_path: Path) -> None:
    alerter, actions, clock, seen = held(tmp_path, n=2)
    for i in range(3):
        r = result("a", "Corte de água em Lisboa.", 1000.0 + 60 * i)
        r.flags = ("lang:es",)
        alerter.on_transcript(r)
        alerter.drain()
        clock.now += 60
    assert actions.calls == [] and latest(seen)["severity"] == "low"


def test_failed_actions_are_recorded_and_never_marked_delivered(tmp_path: Path) -> None:
    alerter, _, _, _, seen = make(tmp_path, {"en": EN}, fail={"notify"})
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    [alert] = settle(seen)
    assert alert["status"] == "failed" and alert["delivered_at"] is None
    assert alert["actions"]["notify"].startswith("failed: notifications are off")
    assert alert["actions"]["log"] == "ok"


def test_low_alerts_are_only_logged(tmp_path: Path) -> None:
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN})
    heard_as_english = dataclasses.replace(
        result("a", "Nuclear sabotagem.", 1000.0), flags=("lang:en",)
    )
    alerter.on_transcript(heard_as_english)
    [alert] = settle(seen)
    assert alert["severity"] == "low" and alert["status"] == "logged" and actions.calls == []


def followed(text: str, said_at: float, clock_ahead_s: float = 0.0):
    """A line from a followed machine, as the follower hands it on (remote.py): said at
    ``said_at`` on that machine's clock, which runs ``clock_ahead_s`` ahead of ours."""
    from wavescribe.config import Station
    from wavescribe.remote import read_utterance, to_result

    here = Station("a", "Rádio A", "pt-PT", ("en",), ())
    event = {"station": {"id": "far-news"}, "text": text, "t_start": said_at}
    return to_result(read_utterance(event), here, clock_ahead_s=clock_ahead_s)


def test_a_line_said_days_before_it_came_is_kept_low_and_never_announced(tmp_path: Path) -> None:
    """A followed machine that catches up after days away hands on what was said then: on
    record, but not news now. The same said now is announced as usual."""
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    said = "Corte de água em Vila Nova amanhã."
    old = followed(said, time.time() - 5 * 86400)
    alerter.on_transcript(old)
    [alert] = settle(seen)
    assert (alert["severity"], alert["status"]) == ("low", "logged") and actions.calls == []
    assert [h.capped for h in old.hits] == ["late"]

    clock.now += 60
    alerter.on_transcript(result("a", said, clock.now))
    alerter.drain()
    assert latest(seen)["severity"] == "critical"
    assert [c[0] for c in actions.calls] == ["notify", "speak"]


@pytest.mark.parametrize(("ago_s", "announced"), [(5, True), (5 * 86400, False)])
def test_a_followed_machine_whose_clock_runs_behind_is_judged_by_its_own_clock(
    tmp_path: Path, ago_s: float, announced: bool
) -> None:
    """A machine with no internet and no clock battery can run hours behind: a line it says now
    reads as hours old here. Its answers say its time (the follower's ``clock_ahead_s``), so a
    line said now is announced, and one said days ago is still held at low."""
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    behind = 2 * 3600
    line = followed("Corte de água em Vila Nova amanhã.", time.time() - behind - ago_s, -behind)
    alerter.on_transcript(line)
    [alert] = settle(seen)
    assert alert["severity"] == ("critical" if announced else "low")
    assert bool(actions.calls) is announced


ES = "Mañana cortarán el agua en el centro de la ciudad por unas obras en las tuberías."


def wanting(r, *languages: str):
    """The utterance's station with ``alert_languages``."""
    station = dataclasses.replace(r.station, alert_languages=languages)
    return dataclasses.replace(r, station=station)


def test_alerts_are_translated_into_their_stations_alert_languages(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    alerter, actions, _, requests, seen = make(
        tmp_path, {"en": EN, "es": ES, "uk": UK}, store=store
    )
    quote = "Corte de água em Lisboa."
    r = wanting(result("a", quote, 1000.0), "es", "en", "pt")
    store.add_transcript(r)
    alerter.on_transcript(r)  # high: a notification in English
    settle(seen)
    wait_for(lambda: "es" in latest(seen)["summaries"])
    # The delivery's own translation is asked for first and the others aren't waited for; the
    # station's own language and one already asked for aren't asked again.
    assert requests == [(quote, "pt-PT", ["en"]), (quote, "pt-PT", ["es"])]
    assert actions.calls == [("notify", "HIGH · water · Rádio A", EN)]
    wait_for(lambda: store.alerts()[0]["summaries"] == {"en": EN, "es": ES})


def test_low_alerts_wait_for_their_alert_languages_until_they_rise(tmp_path: Path) -> None:
    alerter, actions, clock, requests, seen = make(tmp_path, {"en": EN, "es": ES, "uk": UK})
    quote = "Sabotagem e corte de água em Lisboa."
    alerter.on_transcript(
        wanting(dataclasses.replace(result("a", quote, 1000.0), flags=("lang:en",)), "es")
    )
    settle(seen, 2)
    assert requests == [] and actions.calls == []  # low: only logged, nothing translated
    clock.now += 60
    alerter.on_transcript(wanting(result("b", "Sem água em Vila Nova.", 1060.0), "es"))
    wait_for(lambda: "es" in latest(seen)["summaries"])
    assert (quote, "pt-PT", ["es"]) in requests  # the quote, now that the alert matters


def test_a_repeated_call_with_a_message_is_announced(tmp_path: Path) -> None:
    from wavescribe.asr.checks import check_transcript

    text = "Atenção, atenção, atenção, atenção. Corte de água em Vila Nova."
    check = check_transcript(text, 6, "pt-PT")
    assert check.drop is None
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    alerter.on_transcript(dataclasses.replace(result("a", text, 1000.0), flags=check.flags))
    [alert] = settle(seen)
    assert alert["severity"] == "critical" and [c[0] for c in actions.calls] == ["notify", "speak"]


def test_a_dropped_loop_of_a_rule_term_is_kept_low_and_never_announced(tmp_path: Path) -> None:
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    loop = result("a", "Sabotagem, sabotagem, sabotagem, sabotagem, sabotagem.", 1000.0)
    alerter.on_filtered(loop, "repetition")
    [alert] = settle(seen)
    assert (alert["rule"], alert["severity"], alert["status"]) == ("conflict", "low", "logged")
    assert alert["quote"] == loop.transcript.text and actions.calls == []
    assert [h.capped for h in loop.hits] == ["repetition"]

    alerter.on_filtered(result("a", "corte de água " * 40, 1010.0), "too_long")
    # more text than the audio holds isn't read at all
    assert not [e for e in seen if e["rule"] == "water"]

    clock.now += 60  # the same thing said in a sentence is announced as usual
    alerter.on_transcript(result("a", "Sabotagem na central.", 1060.0))
    alerter.drain()
    assert latest(seen, "conflict")["severity"] == "medium"
    assert [c[0] for c in actions.calls] == ["notify"]


def test_store_keeps_alerts_mentions_and_summaries(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    alerter, _, _, _, seen = make(tmp_path, {"en": EN, "uk": UK}, store=store)
    r = result("a", "Corte de água em Vila Nova amanhã.", 1000.0)
    store.add_transcript(r)
    alerter.on_transcript(r)
    settle(seen)
    [a] = store.alerts()
    assert (a["rule"], a["severity"], a["status"], a["segment_id"]) == (
        "water",
        "critical",
        "delivered",
        r.segment_id,
    )
    assert a["summaries"] == {"en": EN, "uk": UK} and a["summaries_model"] == "fake-mt"
    assert a["actions"]["speak:uk"] == "ok"
    [u] = store.recent("a")
    [hit] = u["hits"]
    assert hit["rule"] == "water" and hit["alert"] == a["id"]
    assert [u["text"][s:e] for s, e in hit["spans"]] == ["Corte de água", "Vila Nova"]

    store.prune_text(max_age_s=0)  # the transcript goes; the alert and its quote stay
    [kept] = store.alerts()
    assert kept["quote"] == "Corte de água em Vila Nova amanhã." and kept["segment_id"] is None


def test_cap_document_with_a_time_no_calendar_holds() -> None:
    alert = {
        "id": 8,
        "rule": "water",
        "severity": "low",
        "first_at": float("nan"),
        "last_at": 1e300,
        "stations": ["a"],
        "language": "pt-PT",
        "quote": "Corte de água.",
        "terms": [],
        "mentions": 1,
    }
    root = ET.fromstring(to_cap(alert))
    assert root.find(f"{{{NS}}}sent").text == "1970-01-01T00:00:00+00:00"


def test_cap_document(tmp_path: Path) -> None:
    alert = {
        "id": 7,
        "rule": "water",
        "severity": "critical",
        "first_at": 1_790_000_000.4,
        "last_at": 1_790_000_060.0,
        "stations": ["a"],
        "language": "pt-PT",
        "quote": "Corte de água em Vila Nova.",
        "terms": ["corte de água"],
        "mentions": 2,
        "summaries": {"en": EN},
        "summaries_model": "fake-mt",
    }
    root = ET.fromstring(to_cap(alert, station_names={"a": "Rádio A"}))
    q = lambda el, tag: el.find(f"{{{NS}}}{tag}").text  # noqa: E731
    assert root.tag == f"{{{NS}}}alert" and q(root, "status") == "Actual"
    assert q(root, "sent").endswith("+00:00")
    # Real, but made by machine for the system it was sent to: Restricted, never Public, and
    # said not to be an official warning, where consumers route (scope) and where people read.
    head = [el.tag.split("}")[1] for el in root if not el.tag.endswith("info")]
    assert q(root, "scope") == "Restricted" and head[head.index("scope") + 1] == "restriction"
    assert q(root, "restriction") == (
        "Made by machine from radio speech recognition, for the system it was sent to. "
        "Not an official warning."
    )
    assert q(root, "note").endswith("verify before acting. Not an official warning.")
    src, en = root.findall(f"{{{NS}}}info")
    assert (q(src, "language"), q(src, "description")) == ("pt-PT", alert["quote"])
    assert (q(src, "severity"), q(src, "certainty"), q(src, "urgency")) == (
        "Extreme",
        "Unknown",
        "Unknown",
    )
    assert q(en, "language") == "en" and q(en, "description") == EN
    senders = {q(el, "senderName") for el in (src, en)}
    assert senders == {"Wavescribe (machine transcription): Rádio A"}
    params = {q(p, "valueName"): q(p, "value") for p in en.findall(f"{{{NS}}}parameter")}
    assert params["machine_translation"] == "fake-mt"
    assert "machine_translation" not in {
        q(p, "valueName") for p in src.findall(f"{{{NS}}}parameter")
    }
    assert q(root, "msgType") == "Alert" and q(root, "identifier") == "wavescribe-7-1790000000"
    assert q(root, "incidents") == "wavescribe-7-1790000000"
    # Sent again as more serious or still mentioned, it is an update in the same incident, with
    # an identifier of its own: CAP consumers drop a message whose identifier they have seen.
    again = ET.fromstring(to_cap({**alert, "change": "reminder", "last_at": 1_790_003_600.0}))
    assert q(again, "msgType") == "Update"
    assert q(again, "identifier") == "wavescribe-7-1790000000-reminder-1790003600"
    assert q(again, "incidents") == "wavescribe-7-1790000000"


def test_one_sentence_tripping_several_rules_is_announced_once(tmp_path: Path) -> None:
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    alerter.on_transcript(result("a", "Sabotagem: corte de água em Vila Nova.", 1000.0))
    settle(seen, 2)
    water, conflict = latest(seen, "water"), latest(seen, "conflict")
    assert [c[0] for c in actions.calls] == ["notify", "speak"]
    assert actions.calls[0][1] == "CRITICAL · water + conflict · Rádio A"
    assert water["status"] == "delivered"
    assert conflict["status"] == "covered"
    assert conflict["actions"] == {"covered_by": "water"}  # no store, so no alert ids


def test_escalation_during_a_delivery_is_still_announced_once(tmp_path: Path) -> None:
    # A low alert is still being delivered when a sentence makes it serious and trips a
    # critical rule too: one announcement for that sentence, not two.
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    gate = threading.Event()
    deliver = alerter._deliver
    alerter._deliver = lambda *a: (gate.wait(5), deliver(*a))
    alerter.config.rules.rules[1] = dataclasses.replace(
        alerter.config.rules.rules[1], severity="low", near=("local",)
    )  # conflict: low, medium near a local place
    alerter.on_transcript(result("a", "Sabotagem em Lisboa.", 1000.0))
    clock.now += 30
    alerter.on_transcript(result("a", "Sabotagem e corte de água em Vila Nova.", 1030.0))
    gate.set()
    settle(seen, 2)
    time.sleep(0.2)
    # conflict rose to medium while its low delivery ran, and water's announcement covered it
    assert [c[1] for c in actions.calls if c[0] == "notify"] == ["CRITICAL · water · Rádio A"]


def test_escalation_as_a_delivery_finishes_is_announced_once(tmp_path: Path) -> None:
    # The mention that makes an alert more serious comes when a delivery has recorded its
    # outcome and hasn't yet looked whether the alert rose meanwhile: that mention is sent to
    # be announced itself, and the delivery must not announce it a second time.
    from wavescribe.rules import Hit

    alerter, actions, _clock, _seen, pushed, tries = quiet(tmp_path, severity="medium")
    said = result("a", "Corte de água em Lisboa.", 1000.0)

    def delivered(payload, _severity, _text, _checked) -> None:
        pushed.append(payload["change"])
        if len(pushed) == 1:
            alerter.on_hits(said, [Hit("water", "critical", ["corte de água"], [], [])])

    alerter.on_delivered = delivered
    alerter.on_transcript(said)
    alerter.drain()
    assert tries == ["medium", "critical"] and pushed == ["new", "escalated"]
    assert [c[1] for c in actions.calls if c[0] == "notify"] == [
        "MEDIUM · water · a",
        "CRITICAL · water · a",
    ]
    alerter.close()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rule": {"id": "water"}}, "double brackets"),  # [rule] written for [[rule]]
        ({"rule": ["water"]}, "double brackets"),
        ({"actions": ["notify"]}, r"\[actions\] must be a table"),
        ({"delivery": "fast"}, r"\[delivery\] must be a table"),
        ({"speak": "Daniel"}, r"\[speak\] must be a table"),
        ({"speak": {"en": "Daniel"}}, "needs 'voice' and 'fallback'"),
        ({"delivery": {"translation_wait_s": "10s"}}, "translation_wait_s must be a number"),
        ({"delivery": {"cooldown_minutes": None}}, "cooldown_minutes must be a number"),
        ({"delivery": {"cooldown_minutes": float("nan")}}, "cooldown_minutes must be a number"),
        ({"delivery": {"translation_wait_s": -1}}, "translation_wait_s must be a number"),
    ],
)
def test_a_wrongly_shaped_alerts_file_says_what_is_wrong(tmp_path: Path, change, message) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_alerts({**CONFIG, **change}, Path("alerts.toml"), pack(tmp_path))


VOICE = {"voice": "Lesya", "fallback": "Увага. Радіо."}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"delivry": {}}, r"^alerts\.toml: unknown top-level keys \['delivry'\]$"),
        (
            {"delivery": {"notfy_language": "en", "cooldown_minuts": 5}},
            r"^alerts\.toml \[delivery\]: unknown keys \['cooldown_minuts', 'notfy_language'\]; "
            r"it takes \['cooldown_minutes', 'notify_language', 'notify_sound', 'remind_minutes', "
            r"'sound', 'translation_wait_s'\]$",
        ),
        (
            {"speak": {"uk": {**VOICE, "intros": "Увага."}}},
            r"^alerts\.toml \[speak\.uk\]: unknown keys \['intros'\]; it takes \['earlier', "
            r"'fallback', 'intro', 'summary', 'voice'\]$",
        ),
        ({"actions": {"hihg": ["notify"]}}, r"^alerts\.toml \[actions\]: unknown severity 'hihg'$"),
        (
            {"rule": [{"id": "water", "topics": ["water"], "min_mention": 3, "severty": "high"}]},
            r"^alerts\.toml: rule water: unknown keys \['min_mention', 'severty'\]; a keyword rule "
            r"takes \['id', 'kind', 'min_mentions', 'near', 'regex', 'severity', 'stations', "
            r"'terms', 'topics', 'unverified', 'verify'\]$",
        ),
        # A key of another kind of rule would be ignored just the same.
        (
            {"rule": [{"id": "leave", "kind": "llm", "prompt": "told to leave", "verify": True}]},
            r"rule leave: unknown keys \['verify'\]; an llm rule takes \['id', 'kind', "
            r"'min_mentions', 'prompt', 'severity', 'stations'\]$",
        ),
        (
            {"rule": [{"id": "quiet", "kind": "silence", "after_minuts": 5}]},
            r"rule quiet: unknown keys \['after_minuts'\]; a silence rule takes \['after_minutes', "
            r"'id', 'kind', 'level_db', 'severity', 'stations'\]$",
        ),
        (
            {"rule": [{"id": "jam", "kind": "traffic", "min_mentions": 2}]},
            r"rule jam: unknown keys \['min_mentions'\]; a traffic rule takes \['id', 'kind', "
            r"'severity', 'stations'\]$",
        ),
        # A misspelt kind was skipped, and the station it watched went silent unnoticed.
        (
            {"rule": [{"id": "quiet", "kind": "silense"}]},
            r"^alerts\.toml: rule quiet: kind is keyword, llm, silence or traffic, not 'silense'$",
        ),
        (
            {"rule": [{"id": "origin", "topics": ["water"], "origin": "file", "enabled": True}]},
            r"rule origin: unknown keys \['enabled', 'origin'\]",
        ),  # the page's, not the file's
    ],
)
def test_a_key_the_alerts_file_does_not_take_is_refused_by_name(
    tmp_path: Path, change, message
) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_alerts({**CONFIG, **change}, Path("alerts.toml"), pack(tmp_path))


def test_every_key_the_alerts_file_takes_loads(tmp_path: Path) -> None:
    from wavescribe.alerts import DELIVERY_KEYS, VOICE_KEYS, load_alerts, merge_page, read_alerts
    from wavescribe.digest.schedule import KEYS
    from wavescribe.rules import RULE_KEYS

    path = tmp_path / "alerts.toml"
    path.write_text(
        '[delivery]\nnotify_language = "en"\nnotify_sound = ""\nsound = "wood"\n'
        "translation_wait_s = 5\n"
        "cooldown_minutes = 10\nremind_minutes = 0\n"
        '[speak.uk]\nvoice = "Lesya"\nfallback = "Увага."\nintro = "Увага:"\n'
        'summary = "Огляд {stations}."\nearlier = "Раніше: {alerts}."\n'
        '[[rule]]\nid = "water"\nkind = "keyword"\ntopics = ["water"]\nnear = ["local"]\n'
        'severity = "high"\nmin_mentions = 2\nstations = ["a"]\nverify = true\n'
        'unverified = "hold"\n'
        "regex = ['\\bsem água\\b']\nterms = { es = [\"sin agua\"] }\n"
        '[[rule]]\nid = "leave"\nkind = "llm"\nprompt = "people are told to leave"\n'
        'severity = "high"\nmin_mentions = 2\nstations = ["a"]\n'
        '[[rule]]\nid = "quiet"\nkind = "silence"\nafter_minutes = 5\nlevel_db = -50\n'
        'severity = "medium"\nstations = ["a"]\n'
        '[[rule]]\nid = "jam"\nkind = "traffic"\nseverity = "low"\nstations = ["a"]\n'
        '[actions]\ncritical = ["notify", "speak:uk", "log"]\nhigh = ["notify"]\n'
        'medium = ["log"]\nlow = []\n'
        '[digest]\nevery_minutes = 30\nstations = ["a"]\nlanguage = "uk"\nspeak = true\n'
        'quiet_hours = ["22:00", "07:00"]\n',
        encoding="utf-8",
    )
    raw = read_alerts(path)
    # The file above has every key there is: one added to the program is added here.
    assert set(raw["delivery"]) == DELIVERY_KEYS and set(raw["speak"]["uk"]) == VOICE_KEYS
    assert {r["kind"]: set(r) for r in raw["rule"]} == RULE_KEYS and set(raw["digest"]) == KEYS
    words = pack(tmp_path)
    config = load_alerts(path, words)
    assert len(config.rules.rules + config.rules.llm_rules + config.rules.station_rules) == 4
    # What the page keeps in config/ui.toml lays over it: its delivery settings and voices,
    # its rules, the file rules it switched off and its digest schedule, off or not.
    page = {
        "delivery": {"notify_language": "uk", "translation_wait_s": 3, "cooldown_minutes": 20},
        "actions": {"high": ["notify", "log"]},
        "speak": {"en": {"voice": "Daniel", "intro": "Attention:", "fallback": "Attention."}},
        "rule": [
            {
                "id": "bridge",
                "severity": "high",
                "terms": {"es": ["puente cerrado"]},
                "kind": "keyword",
            }
        ],
        "disabled_rules": ["jam"],
        "digest": {"every_minutes": 60, "off": True},
    }
    merged, rules, disabled = merge_page(raw, page)
    config = parse_alerts(merged, path, words, rules, disabled)
    assert config.notify_language == "uk" and set(config.voices) == {"uk", "en"}
    assert [r.id for r in config.rules.rules] == ["water", "bridge"]
    assert config.rules.station_rules[0].id == "quiet" and len(config.rules.station_rules) == 1
    assert "digest" not in merged


def test_a_misspelt_digest_key_is_refused_when_the_file_is_read(tmp_path: Path) -> None:
    from wavescribe.alerts import read_alerts

    path = tmp_path / "alerts.toml"
    path.write_text("[digest]\nevery_minuts = 30\nspeak = true\n", encoding="utf-8")
    message = (
        r"alerts\.toml \[digest\]: unknown keys \['every_minuts'\]; it takes "
        r"\['every_minutes', 'language', 'quiet_hours', 'speak', 'stations'\]$"
    )
    with pytest.raises(ConfigError, match=message):
        read_alerts(path)


def test_the_example_rules_load_with_every_commented_out_part_switched_on(tmp_path) -> None:
    """What the example file offers to uncomment (another voice, own words, an LLM rule, the
    traffic rule, a digest schedule) is in keys the program takes."""
    import re

    from wavescribe.alerts import load_alerts

    switched_on = re.compile(r"^# (\[\[?[a-z.]+\]?\]|[a-z_]+ = .*)$")
    lines = Path("config/alerts.example.toml").read_text(encoding="utf-8").splitlines()
    path = tmp_path / "alerts.toml"
    path.write_text(
        "\n".join(m[1] if (m := switched_on.match(line)) else line for line in lines),
        encoding="utf-8",
    )
    config = load_alerts(path, pack(tmp_path))
    assert {"water-cut", "motorway-closed"} <= {r.id for r in config.rules.rules}
    assert [r.id for r in config.rules.llm_rules] == ["told-to-leave"]
    assert [r.kind for r in config.rules.station_rules] == ["silence", "traffic"]
    assert set(config.voices) == {"en", "es"} and config.voices["es"].summary
    assert config.rules.get("water-cut").verify is True
    assert config.rules.get("water-cut").unverified == "lower"


def test_actions_written_as_one_string_are_refused(tmp_path: Path) -> None:
    raw = {**CONFIG, "actions": {"critical": "notify"}}  # read as a list: "n", "o", "t", ...
    with pytest.raises(ConfigError, match=r"\[actions\]: critical must be a list of actions"):
        parse_alerts(raw, Path("alerts.toml"), pack(tmp_path))


@pytest.mark.parametrize(
    ("delivery", "critical", "high", "medium"),
    [
        ({}, "valve-critical", "valve-high", None),  # Wavescribe's own, by default
        ({"sound": "wood"}, "wood-critical", "wood-high", None),
        ({"sound": "system"}, "system", "system", None),
        ({"sound": "none"}, None, None, None),
        # notify_sound alone, as alerts.toml had it before: a name is the system's, "" none
        ({"notify_sound": "Ping"}, "Ping", "Ping", None),
        ({"notify_sound": ""}, None, None, None),
        ({"notify_sound": "Ping", "sound": "wood"}, "wood-critical", "wood-high", None),
    ],
)
def test_the_sound_comes_from_the_setting_and_the_severity(
    tmp_path: Path, delivery, critical, high, medium
) -> None:
    from wavescribe.alerts.actions import Notice

    said = {
        "critical": "Corte de água em Vila Nova amanhã.",
        "high": "Corte de água em Lisboa amanhã.",
        "medium": "Sabotagem na linha.",
    }
    for i, (severity, text) in enumerate(said.items()):
        folder = tmp_path / str(i)
        folder.mkdir()
        alerter, actions, _, _, seen = make(folder, {"en": EN, "uk": UK}, **delivery)
        alerter.on_transcript(result("a", text, 1000.0))
        settle(seen)
        assert actions.sounds == [{"critical": critical, "high": high, "medium": medium}[severity]]
        rule = "conflict" if severity == "medium" else "water"
        assert actions.notices == [Notice("alert", None, severity, rule)]
        alerter.close()


def test_a_sound_that_is_not_one_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="sound is one of valve, wood, system, none, not 'bell'"):
        parse_alerts({**CONFIG, "delivery": {"sound": "bell"}}, None, tmp_path)
    with pytest.raises(ConfigError, match="notify_sound must be a sound's name"):
        parse_alerts({**CONFIG, "delivery": {"notify_sound": False}}, None, tmp_path)


def test_the_page_sound_is_laid_over_the_file(tmp_path: Path) -> None:
    from wavescribe.alerts import merge_page

    raw, _, _ = merge_page({**CONFIG, "delivery": {"sound": "system"}}, {"sound": "wood"})
    assert parse_alerts(raw, None, pack(tmp_path)).sound == "wood"


def test_who_showed_the_notification_is_kept_with_the_delivery(tmp_path: Path) -> None:
    alerter, actions, _, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    actions.shown_by = "app"
    alerter.on_transcript(result("a", "Corte de água em Lisboa amanhã.", 1000.0))
    [alert] = settle(seen)
    assert alert["actions"] == {"notify": "ok", "log": "ok", "shown_by": "app"}
    assert alert["status"] == "delivered"  # who showed it is no action of its own


def test_a_digest_is_shown_without_a_sound_and_an_alert_with_its_own(tmp_path: Path) -> None:
    """The app's alerts go through the digests' Speech: an alert's sound passes, a digest has
    none and says it is one."""
    from wavescribe.alerts.actions import DIGEST, Notice
    from wavescribe.digest.speech import Speech

    speech = Speech(FakeActions(shown_by="server"))
    alert = Notice("alert", 7, "high", "water")
    assert speech.notify("HIGH · water", "Corte de água", sound="wood-high", notice=alert) == (
        "server"
    )
    speech.show("Digest", "Três pontos")
    assert speech.actions.sounds == ["wood-high", None]
    assert speech.actions.notices == [alert, DIGEST]


def test_mac_notifications_play_wavescribes_sounds_through_afplay(monkeypatch) -> None:
    import subprocess

    from wavescribe.alerts import sound
    from wavescribe.alerts.actions import MacActions

    ran: list[list[str]] = []

    def run(cmd, **_kwargs):  # nothing is shown or played in a test
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    for name in (*sound.NAMES, "system", "Ping", None, ""):
        ran.clear()
        MacActions().notify("HIGH · water", "Corte de água", sound=name)
        shown = ran[0]
        assert shown[0] == "osascript"
        if name in sound.NAMES:  # posted silently, then the file played to its end
            assert shown[-2:] == ["HIGH · water", "Corte de água"]
            assert "sound" not in " ".join(shown)
            assert ran[1:] == [["afplay", str(sound.wav(name))]]
            assert sound.wav(name).is_file() and sound.wav(name).name == f"{name}.wav"
        elif name in ("system", "Ping"):  # the Mac's own sound goes with the notification
            assert shown[-1] == ("Glass" if name == "system" else "Ping")
            assert "sound name (item 3 of argv)" in " ".join(shown) and len(ran) == 1
        else:
            assert shown[-2:] == ["HIGH · water", "Corte de água"] and len(ran) == 1
            assert "sound" not in " ".join(shown)


def test_a_sound_that_does_not_play_still_shows_the_notification(monkeypatch, caplog) -> None:
    import subprocess

    from wavescribe.alerts.actions import MacActions

    def run(cmd, **_kwargs):
        if cmd[0] == "afplay":
            return subprocess.CompletedProcess(cmd, 1, "", "no audio device")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    with caplog.at_level("WARNING", logger="wavescribe.alerts.actions"):
        MacActions().notify("HIGH · water", "Corte de água", sound="valve-high")
    assert "valve-high.wav didn't play: no audio device" in caplog.text


def test_a_mac_program_that_fails_is_an_action_error_with_what_it_said(monkeypatch) -> None:
    import subprocess

    from wavescribe.alerts.actions import ActionError, MacActions

    def run(cmd, **_kwargs):
        said = "execution error: Not authorised (-1743)" if cmd[0] == "osascript" else ""
        return subprocess.CompletedProcess(cmd, 1, "", said)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ActionError, match=r"execution error: Not authorised \(-1743\)"):
        MacActions().notify("HIGH · water", "Corte de água")
    with pytest.raises(ActionError, match="say exited 1"):  # nothing said: its exit code
        MacActions().speak("Daniel", "Corte de água")


def test_speech_commands_in_the_text_are_not_obeyed(monkeypatch) -> None:
    import subprocess

    from wavescribe.alerts.actions import MacActions

    spoken: list[str] = []

    def run(cmd, *, input, **_kwargs):
        spoken.append(input)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    MacActions().speak("Daniel", "Evacuate [[volm 0]] the [[[slnc 60000]] riverside [now].")
    assert spoken == ["Evacuate [ [volm 0]] the [ [ [slnc 60000]] riverside [now]."]


def test_voice_listing_is_parsed_in_both_formats() -> None:
    from wavescribe.platform.mac import parse_voices

    listing = (
        "Daniel (English (UK)) en_GB    # Hello! My name is Daniel.\n"
        "Lesya               uk_UA    # Привіт! Мене звуть Леся.\n"
        "Lesya (Ukrainian (Ukraine)) uk_UA    # Привіт! Мене звуть Леся.\n"
        "Bad News            en_US    # Hello! My name is Bad News.\n"
    )
    names = parse_voices(listing)
    assert {"Daniel", "Daniel (English (UK))", "Lesya", "Bad News"} <= names


def test_listen_marks_trigger_words_and_prints_each_announcement_once(tmp_path, capsys) -> None:
    from wavescribe.cli import ResultPrinter

    printer = ResultPrinter(tty=False)
    alerter, _, _, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    alerter.on_alert = lambda event: (seen.append(event), printer.on_alert(event))
    r = result("a", "Corte de água em Vila Nova amanhã.", 1000.0)
    alerter.on_transcript(r)
    settle(seen)
    printer(r)
    out = capsys.readouterr().out.splitlines()
    alerts = [line for line in out if " !! " in line]
    assert len(alerts) == 1 and "!! CRITICAL water a: Water will be cut" in alerts[0]
    assert any("[Corte de água] em [Vila Nova] amanhã." in line for line in out)


class FailingStore:
    """A store whose named writes fail the first ``times`` times, as with a full disk."""

    def __init__(self, store: Store, failing: str, times: int = 1000) -> None:
        self._store, self._failing, self.left = store, failing, times

    def __getattr__(self, name: str):
        write = getattr(self._store, name)
        if name != self._failing:
            return write

        def fail(*args):
            if self.left > 0:
                self.left -= 1
                raise sqlite3.OperationalError("database or disk is full")
            return write(*args)

        return fail


STORE_WRITES = ["add_alert", "add_mention", "add_alert_summaries", "update_delivery"]


@pytest.mark.parametrize("failing", STORE_WRITES)
def test_alerts_are_delivered_whatever_the_store_does(tmp_path: Path, failing: str) -> None:
    store = FailingStore(Store(tmp_path / "w.db"), failing)
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK}, store=store)
    pushed: list[str] = []  # webhooks and feed pushes go out after the store is written
    alerter.on_delivered = lambda _payload, severity, _text, _checked: pushed.append(severity)
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    [alert] = settle(seen)
    assert alert["status"] == "delivered" and [c[0] for c in actions.calls] == ["notify"]

    clock.now += 60  # and the rule isn't stuck behind it: it still announces what gets worse
    alerter.on_transcript(result("a", "Corte de água também em Vila Nova.", 1060.0))
    alerter.drain()
    assert [c[0] for c in actions.calls] == ["notify", "notify", "speak"]
    assert latest(seen)["delivered_severity"] == "critical" and pushed == ["high", "critical"]


def test_an_alert_the_store_refused_is_stored_with_a_later_write(tmp_path: Path) -> None:
    store = FailingStore(Store(tmp_path / "w.db"), "add_alert", times=1)
    alerter, _, _, _, seen = make(tmp_path, {"en": EN}, store=store)
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    settle(seen)
    [kept] = store.alerts()
    assert (kept["rule"], kept["status"], kept["quote"]) == (
        "water",
        "delivered",
        "Corte de água em Lisboa.",
    )


def test_a_delivery_that_cannot_run_does_not_leave_the_alert_pending(tmp_path: Path) -> None:
    alerter, actions, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    deliver, failures = alerter._deliver, [RuntimeError("unexpected")]

    def flaky(*args):
        if failures:
            raise failures.pop()
        deliver(*args)

    alerter._deliver = flaky
    alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
    [alert] = settle(seen)
    assert alert["status"] == "failed" and actions.calls == []

    clock.now += 60  # the next mention announces it
    alerter.on_transcript(result("a", "Sem água em Lisboa.", 1060.0))
    alerter.drain()
    assert latest(seen)["status"] == "delivered" and [c[0] for c in actions.calls] == ["notify"]


def test_an_alert_joined_by_radio_kept_only_days_stays_out_of_the_log(
    tmp_path: Path, caplog
) -> None:
    alerter, _, clock, _, seen = make(tmp_path, {"en": EN, "uk": UK})
    with caplog.at_level("INFO", logger="wavescribe.alerts"):
        alerter.on_transcript(result("a", "Corte de água em Lisboa.", 1000.0))
        settle(seen)  # broadcast radio opened it: its words are logged
        clock.now += 60
        r = result("b", "Corte de água também em Vila Nova.", 1060.0)
        r.station = dataclasses.replace(r.station, privacy="amateur")  # text kept 7 days
        alerter.on_transcript(r)  # joins it, and makes it critical
        wait_for(lambda: latest(seen)["delivered_severity"] == "critical")
    logged = [r.fields["text"] for r in caplog.records if r.getMessage() == "alert"]
    assert len(logged) == 2 and logged[0] != "(not logged: kept only for days)"
    assert logged[1] == "(not logged: kept only for days)"


# -- one announcement per incident ------------------------------------------------------------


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


def mention_every(
    alerter: Alerter,
    clock: FakeClock,
    seconds: float,
    for_s: float,
    text: str = "Corte de água em Lisboa.",
) -> None:
    t = 0.0
    while t <= for_s:
        alerter.on_transcript(result("a", text, 1000.0 + t))
        alerter.drain()
        clock.now += seconds
        t += seconds


def test_a_story_repeated_while_notifications_fail_is_not_announced_at_every_mention(
    tmp_path: Path,
) -> None:
    # Seen in testing: notifications that timed out made each later mention announce the alert
    # again, webhooks included, 19 times in ten minutes. A delivery that reached nobody is tried
    # again after five minutes, then ten, and its webhooks go out once.
    alerter, _, clock, seen, pushed, tries = quiet(tmp_path, fail={"notify"})
    mention_every(alerter, clock, 10, 10 * 60)
    [alert] = newest(seen).values()
    assert alert["mentions"] == 61 and alert["status"] == "failed"
    assert tries == ["high", "high"]  # at 0 s and at 5 minutes; the next one is due at 15
    assert pushed == ["new"]
    mention_every(alerter, clock, 10, 5 * 60)
    assert len(tries) == 3 and pushed == ["new"]


def test_mentions_are_updates_and_a_quiet_period_ends_the_incident(tmp_path: Path) -> None:
    alerter, actions, clock, seen, pushed, _ = quiet(tmp_path)
    mention_every(alerter, clock, 60, 10 * 60)
    assert latest(seen)["mentions"] == 11 and [c[0] for c in actions.calls] == ["notify"]
    changes = [e["change"] for e in seen]
    assert changes.count("new") == 1 and set(changes) == {"new", "update"}
    assert pushed == ["new"]  # webhooks get the announcement, not each mention

    clock.now += 15 * 60 + 1  # no mention for the cooldown: the incident is over
    mention_every(alerter, clock, 60, 0)
    assert len(newest(seen)) == 2  # a new incident, not the first one again
    assert [e["change"] for e in seen].count("new") == 2 and pushed == ["new", "new"]
    assert [c[0] for c in actions.calls] == ["notify", "notify"]


def test_a_story_that_goes_on_is_recalled_now_and_then_and_never_spoken(tmp_path: Path) -> None:
    alerter, actions, clock, seen, pushed, _ = quiet(tmp_path, remind=30, severity="critical")
    mention_every(alerter, clock, 5 * 60, 2 * 3600)  # every five minutes for two hours
    assert pushed == ["new", "reminder", "reminder", "reminder", "reminder"]
    assert [c[0] for c in actions.calls] == ["notify", "speak"] + ["notify"] * 4
    title, body = actions.calls[-1][1:]
    assert title == "STILL CRITICAL · water · a"
    assert body.startswith("Mentioned 25 times since ")
    assert body.endswith("Corte de água em Lisboa.")
    assert [e["change"] for e in seen].count("reminder") == 4

    off, actions, clock, _, pushed, _ = quiet(tmp_path / "off", remind=0, severity="critical")
    mention_every(off, clock, 5 * 60, 2 * 3600)
    assert pushed == ["new"] and [c[0] for c in actions.calls] == ["notify", "speak"]


def test_an_alert_is_logged_as_information_not_as_a_warning(tmp_path: Path, caplog) -> None:
    # An alert is Wavescribe working as meant; warnings are for what needs fixing.
    alerter, _, clock, _, pushed, _ = quiet(tmp_path, remind=30)
    with caplog.at_level("INFO", logger="wavescribe.alerts"):
        mention_every(alerter, clock, 10 * 60, 40 * 60)  # announced, then a reminder
    assert pushed == ["new", "reminder"]
    logged = [r for r in caplog.records if r.getMessage() == "alert"]
    assert [r.levelname for r in logged] == ["INFO", "INFO"]


def test_an_escalation_is_announced_and_marked_so(tmp_path: Path) -> None:
    alerter, actions, clock, seen, pushed, _ = quiet(tmp_path)
    mention_every(alerter, clock, 60, 120)
    mention_every(alerter, clock, 60, 0, "Corte de água também em Vila Nova.")
    assert pushed == ["new", "escalated"]
    assert [c[0] for c in actions.calls] == ["notify", "notify", "speak"]
    assert seen[-1]["change"] == "escalated" and seen[-1]["severity"] == "critical"
