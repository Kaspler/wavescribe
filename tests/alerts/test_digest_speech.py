# SPDX-License-Identifier: Apache-2.0
"""Digests read aloud and on a schedule, heard through a fake speaker: no sound is made."""

import dataclasses
import os
import threading
import time
from pathlib import Path

import pytest

import tests.support.app
from tests.support.agent import url_of
from tests.support.alerts import FakeActions
from tests.support.app import Running, make_app
from tests.support.digest import (
    FROM_LAN,
    LOCAL,
    MIN,
    NOW,
    FakeLlm,
    Serving,
    digester,
    kept,
    post,
    stocked,
)
from tests.support.v1 import call
from tests.support.wait import wait_for
from wavescribe.alerts import Alert, Voice
from wavescribe.alerts.actions import ActionError, LogOnlyActions, MacActions
from wavescribe.cli import main
from wavescribe.config import ConfigError
from wavescribe.digest.schedule import Schedule
from wavescribe.digest.speech import SPOKEN_CHARS, Speaker, Speech, spoken

EN = Voice("Samantha", "An alert.")
VOICES = {"en": EN}
TWO_POINTS = "- Water is cut tomorrow [1].\n- Heavy rain this afternoon [2]."


class HeldActions(FakeActions):
    """Holds each text that starts with one of ``held`` until ``go`` is set, to see what the
    others do meanwhile."""

    def __init__(self, *held: str) -> None:
        super().__init__()
        self.held = held
        self.speaking = threading.Event()
        self.go = threading.Event()

    def speak(self, voice: str, text: str) -> None:
        if text.startswith(self.held):
            self.speaking.set()
            assert self.go.wait(5)
        super().speak(voice, text)


def in_background(work) -> threading.Thread:
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def said(actions: FakeActions) -> list[str]:
    return [c[2] for c in actions.calls if c[0] == "speak"]


def made(tmp_path: Path, reply: str = TWO_POINTS, minutes: float = 60, *alerts: Alert):
    store = stocked(tmp_path)
    water = Alert(
        "water",
        "high",
        ["a"],
        "pt-PT",
        "Corte de água amanhã",
        ["água"],
        NOW - 600,
        NOW - 600,
        status="delivered",
    )
    for alert in (water, *alerts):
        kept(store, alert)
    store.add_alert_summaries(water, {"en": "Water cut tomorrow"}, "fake-mt")
    d = digester(store, FakeLlm(reply))
    return store, d.run(d.request({"minutes": minutes, "language": "en"}))


OPENING = (
    "Wavescribe summary of a, b, 11:00 to 12:00. Written by the local model from 3 of 6 lines; "
    "it can miss things or get them wrong."
)


# -- what is said -------------------------------------------------------------------------------


def test_a_digest_says_what_it_is_names_earlier_alerts_and_reads_its_points(tmp_path) -> None:
    store, digest = made(tmp_path)
    assert spoken(digest, EN) == [
        OPENING,
        "Earlier alerts, 1 in all: 11:50, water.",  # never in the words it was announced in
        "a: Water is cut tomorrow.",
        "b: Heavy rain this afternoon.",
    ]
    assert spoken(digest, EN, seconds=1)[2:] == ["a: Water is cut tomorrow."]  # one at least
    store.close()


def test_a_station_alert_or_one_still_pending_is_not_named(tmp_path: Path) -> None:
    quiet = Alert(
        "silence",
        "medium",
        ["a"],
        "en",
        "No audio from a for 10 minutes.",
        [],
        NOW - 55 * MIN,
        NOW - 55 * MIN,
        status="delivered",
        kind="silence",
    )
    waiting = Alert("fire", "high", ["b"], "pt-PT", "Fogo", ["fogo"], NOW - 60, NOW - 60)
    logged = Alert(
        "said", "medium", ["a"], "pt-PT", "Disse", ["disse"], NOW - 120, NOW - 120, status="logged"
    )
    store, digest = made(tmp_path, TWO_POINTS, 60, quiet, waiting, logged)
    # Neither a station's alert, whose end the store doesn't keep, nor one being delivered,
    # nor one whose severity is only logged: none of them was announced.
    assert [a["rule"] for a in digest.alerts] == ["water"]
    assert spoken(digest, EN)[1] == "Earlier alerts, 1 in all: 11:50, water."
    store.close()


def test_every_utterance_is_a_sentence_or_two_however_long_the_point(tmp_path: Path) -> None:
    rambling = "The station reported that water will be cut tomorrow " + "and so on " * 300
    raining = rambling.replace("water will be cut", "HEAVY RAIN IS FORECAST").upper()
    store, digest = made(tmp_path, f"- {rambling}[1].\n- {raining}[2].")
    long_names = {**digest.names, "a": "A station with a very long name " * 5}
    lines = spoken(dataclasses.replace(digest, names=long_names), EN)
    assert len(lines) == 4 and all(len(line) <= SPOKEN_CHARS for line in lines)
    assert lines[0].endswith("it can miss things or get them wrong.")
    store.close()


def test_a_digest_without_points_is_shown_never_read(tmp_path: Path) -> None:
    store, digest = made(tmp_path, "NONE: Only music and adverts.", minutes=15)
    assert spoken(digest, EN) == []
    speaker = Speaker(Speech(FakeActions()), lambda: VOICES, threading.Event())
    assert speaker.say(digest) == (
        "there is nothing to read aloud: Nothing stood out in the 1 line read of 1 said."
    )
    store.close()


def test_another_language_opens_in_its_own_words(tmp_path: Path) -> None:
    store, digest = made(tmp_path)
    digest = dataclasses.replace(digest, request=dataclasses.replace(digest.request, language="de"))
    voices = {"de": Voice("Anna", "Achtung.")}
    speaker = Speaker(Speech(FakeActions()), lambda: voices, threading.Event())
    # Without its own opening and earlier-alerts sentences: the points alone, never English.
    assert speaker.say(digest) is None  # read
    assert spoken(digest, voices["de"]) == [
        "a: Water is cut tomorrow.",
        "b: Heavy rain this afternoon.",
    ]
    voices["de"] = Voice(
        "Anna", "Achtung.", summary="Zusammenfassung {station}.", earlier="Vorher: {alerts}."
    )
    assert speaker.say(digest) == (
        "[speak.de] in alerts.toml: summary may use only {stations}, {start}, {end}, {read} and "
        "{said}, each in braces"
    )
    voices["de"] = Voice(
        "Anna", "Achtung.", summary="Zusammenfassung: {stations}.", earlier="Vorher: {alerts}."
    )
    assert spoken(digest, voices["de"])[:2] == ["Zusammenfassung: a, b.", "Vorher: 11:50, water."]
    store.close()


# -- taking turns with alerts -------------------------------------------------------------------


class LongSay(FakeActions):
    """Each sentence of a digest goes on until it is stopped, as a long one would."""

    def __init__(self) -> None:
        super().__init__()
        self.speaking = threading.Event()

    def speak_until(self, voice: str, text: str, stopped) -> bool:
        self.speaking.set()
        wait_for(stopped, what="a digest's sentence was never stopped")
        self.calls.append(("cut", voice, text))
        return False


def test_an_alert_stops_a_digest_being_read_at_once() -> None:
    actions = LongSay()
    speech = Speech(actions)
    assert speech.claim()
    count: list[int] = []
    reader = in_background(
        lambda: count.append(speech.read("Samantha", ["first", "second"], threading.Event()))
    )
    assert actions.speaking.wait(5)
    t0 = time.monotonic()
    speech.speak("Samantha", "Evacuate the riverside")
    assert time.monotonic() - t0 < 1  # not the length of the sentence being read
    reader.join(5)
    # The alert is the news then: the rest of the digest isn't read after it.
    assert actions.calls == [
        ("cut", "Samantha", "first"),
        ("speak", "Samantha", "Evacuate the riverside"),
    ]
    assert count == [0] and speech.claim()  # the turn was given back


def test_a_reminder_or_any_other_notification_leaves_a_digest_being_read() -> None:
    actions = LongSay()
    speech = Speech(actions)
    assert speech.claim()
    reader = in_background(lambda: speech.read("Samantha", ["first"], threading.Event()))
    assert actions.speaking.wait(5)
    # Only an announcement is spoken; a reminder (still being mentioned) is only shown.
    speech.notify("REMINDER · water · a", "Still being mentioned: 12 times since 10:05")
    time.sleep(0.2)
    assert reader.is_alive() and not any(c[0] == "cut" for c in actions.calls)
    speech.close()
    reader.join(5)


def test_a_digest_starts_once_an_alert_being_said_has_ended() -> None:
    actions = HeldActions("Evacuate")
    speech = Speech(actions)
    alert = in_background(lambda: speech.speak("Samantha", "Evacuate the riverside"))
    assert actions.speaking.wait(5)
    assert speech.claim()
    count: list[int] = []
    reader = in_background(
        lambda: count.append(speech.read("Samantha", ["first", "second"], threading.Event()))
    )
    time.sleep(0.3)
    assert reader.is_alive() and said(actions) == []  # it waits for the alert to end
    actions.go.set()
    alert.join(5)
    reader.join(5)
    assert count == [2] and said(actions) == ["Evacuate the riverside", "first", "second"]
    assert speech.claim()  # the turn was given back


def test_a_digest_waits_for_alerts_a_while_then_isnt_read(caplog) -> None:
    actions = HeldActions("Evacuate")
    speech = Speech(actions, wait_s=0.3)
    alert = in_background(lambda: speech.speak("Samantha", "Evacuate the riverside"))
    assert actions.speaking.wait(5)
    assert speech.claim()
    with caplog.at_level("INFO", logger="wavescribe.digest.speech"):
        assert speech.read("Samantha", ["first"], threading.Event()) == 0
    assert "digest not read aloud: alerts were being said" in caplog.text
    actions.go.set()
    alert.join(5)
    assert said(actions) == ["Evacuate the riverside"] and speech.claim()


def test_closing_stops_a_digest_mid_sentence() -> None:
    actions = LongSay()
    speech = Speech(actions)
    assert speech.claim()
    reader = in_background(lambda: speech.read("Samantha", ["first"], threading.Event()))
    assert actions.speaking.wait(5)
    t0 = time.monotonic()
    speech.close()
    assert time.monotonic() - t0 < 1 and not reader.is_alive()
    assert actions.calls == [("cut", "Samantha", "first")]
    assert speech.claim() and speech.read("Samantha", ["again"], threading.Event()) == 0


def test_stop_ends_a_digest_being_read_at_once_and_only_that_one(caplog) -> None:
    actions = LongSay()
    speech = Speech(actions)
    assert speech.stop() is False  # nothing being read
    assert speech.claim()
    count: list[int] = []
    reader = in_background(
        lambda: count.append(speech.read("Samantha", ["first", "second"], threading.Event()))
    )
    assert actions.speaking.wait(5)
    t0 = time.monotonic()
    with caplog.at_level("INFO", logger="wavescribe.digest.speech"):
        assert speech.stop() is True
        reader.join(5)
    assert time.monotonic() - t0 < 1 and count == [0]
    assert actions.calls == [("cut", "Samantha", "first")]
    assert "(0 of 2): it was stopped" in caplog.text
    # The next digest is read: a Stop was for the one before.
    quiet = FakeActions()
    speech.actions = quiet
    assert speech.claim() and speech.read("Samantha", ["again"], threading.Event()) == 1
    assert said(quiet) == ["again"]


def test_stop_reaches_a_digest_still_waiting_for_an_alert_to_end() -> None:
    actions = HeldActions("Evacuate")
    speech = Speech(actions)
    alert = in_background(lambda: speech.speak("Samantha", "Evacuate the riverside"))
    assert actions.speaking.wait(5)
    assert speech.claim()
    count: list[int] = []
    reader = in_background(
        lambda: count.append(speech.read("Samantha", ["first"], threading.Event()))
    )
    time.sleep(0.1)
    assert speech.stop() is True
    reader.join(5)
    assert count == [0] and not reader.is_alive()
    actions.go.set()
    alert.join(5)
    assert said(actions) == ["Evacuate the riverside"]


def fake_say(tmp_path: Path, monkeypatch, script: str) -> Path:
    """A `say` that makes no sound, first on the PATH; it writes its process id to a file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    say = bin_dir / "say"
    say.write_text(f"#!/bin/sh\necho $$ > {tmp_path / 'pid'}\ncat > /dev/null\n{script}\n")
    say.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return tmp_path / "pid"


def test_say_is_stopped_at_once_and_doesnt_outlive_its_turn(tmp_path: Path, monkeypatch) -> None:
    pid_file = fake_say(tmp_path, monkeypatch, "sleep 30")
    stop = threading.Event()
    stopped_at: list[float] = []

    def stop_once_saying() -> None:  # a loaded machine may take a while to start it
        deadline = time.monotonic() + 30
        while not (pid_file.exists() and pid_file.read_text().strip()):
            if time.monotonic() > deadline:
                break
            time.sleep(0.01)
        stopped_at.append(time.monotonic())
        stop.set()

    threading.Thread(target=stop_once_saying, daemon=True).start()
    assert MacActions().speak_until("Daniel", "A long sentence.", stop.is_set) is False
    assert time.monotonic() - stopped_at[0] < 2
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_say_that_ends_or_fails_says_so(tmp_path: Path, monkeypatch) -> None:
    fake_say(tmp_path, monkeypatch, "echo 'Voice `Nobody` not found.' >&2; exit 1")
    with pytest.raises(ActionError, match="Voice `Nobody` not found"):
        MacActions().speak_until("Nobody", "Hello.", lambda: False)
    (tmp_path / "bin" / "say").write_text("#!/bin/sh\ncat > /dev/null\n")
    assert MacActions().speak_until("Daniel", "Hello.", lambda: False) is True


def test_the_speaker_reads_in_the_alerts_voice_or_says_why_not(tmp_path: Path) -> None:
    store, digest = made(tmp_path)
    actions = FakeActions()
    voices = dict(VOICES)
    speaker = Speaker(Speech(actions), lambda: voices, threading.Event())

    assert speaker.say(digest) is None
    assert said(actions) == spoken(digest, EN) and {c[1] for c in actions.calls} == {"Samantha"}

    assert speaker.speech.claim()  # another digest is being read
    assert speaker.start(digest) == {
        "started": False,
        "error": "another digest is being read aloud; try again when it ends",
        "code": "speaking",
    }
    speaker.speech.read("Samantha", [], threading.Event())

    voices["en"] = Voice("Daniel", "An alert.")  # the page changed the alerts' voice
    assert "'Daniel' is not installed" in (speaker.say(digest) or "")
    voices.clear()
    assert speaker.say(digest) == (
        "no voice speaks en: give it one in alerts.toml, [speak.en], as for spoken alerts"
    )
    no_say = Speaker(Speech(LogOnlyActions()), lambda: VOICES, threading.Event())
    assert no_say.start(digest) == {
        "started": False,
        "error": "this machine has no speech to read it with (macOS `say`)",
        "code": "no_speech",
    }
    store.close()


def test_a_digest_with_nothing_to_say_is_not_read(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    d = digester(store, FakeLlm("unused"))
    digest = d.run(d.request({"stations": ["b"], "kind": "now", "language": "en"}))
    speaker = Speaker(Speech(FakeActions()), lambda: VOICES, threading.Event())
    assert speaker.start(digest) == {
        "started": False,
        "error": "there is nothing to read aloud: Nothing was said on b in the last 5 minutes.",
        "code": "nothing_to_read",
    }
    store.close()


# -- asking for it to be read aloud -------------------------------------------------------------


def aloud(node: Running, path: str, body=None, headers: dict[str, str] = LOCAL):
    """``POST /api/v1/digest/speak`` or ``…/speech/stop`` (``path``), as the page sends it
    unless ``headers`` say otherwise: (status, JSON)."""
    status, out, _ = call(node, "POST", f"/digest/{path}", body=body, headers=headers)
    return status, out


def speaking(store, llm=None) -> tuple[Serving, FakeActions]:
    web, actions = Serving(store, llm or FakeLlm(TWO_POINTS)), FakeActions()
    web.hub.speaker = Speaker(Speech(actions), lambda: VOICES, web.hub._closed)
    return web, actions


def test_this_machine_can_have_a_digest_read_aloud(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    web, actions = speaking(store)
    try:
        status, out = post(web.node, {"language": "en", "speak": True})
        assert status == 200 and out["speech"] == {"started": True}
        wait_for(lambda: len(actions.calls) == 3)
        assert said(actions)[0].startswith("Wavescribe summary of a, b, ")
        assert said(actions)[1:] == ["a: Water is cut tomorrow.", "b: Heavy rain this afternoon."]

        status, out = post(web.node, {"language": "en", "speak": True}, FROM_LAN)
        assert (status, out["code"]) == (403, "scope")  # a reader of what was said: no control
        status, out = post(web.node, {"speak": "yes"})
        assert (status, out["code"]) == (400, "bad_request")
        assert len(web.llm.prompts) == 1  # refused before the model was asked

        web.hub.speaker = None
        status, out = post(web.node, {"language": "en", "speak": True})
        assert out["speech"] == {
            "started": False,
            "error": "reading aloud isn't set up in this run",
            "code": "no_speech",
        }
        status, out = post(web.node, {"language": "en"})
        assert "speech" not in out
    finally:
        web.close()
        store.close()


def test_a_digest_made_is_read_aloud_again_by_its_id_without_the_model(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    web, actions = speaking(store)
    try:
        status, made = post(web.node, {"language": "en"})
        assert status == 200 and said(actions) == []
        status, out = aloud(web.node, "speak", {"id": made["id"]})
        assert (status, out) == (200, {"id": made["id"], "speech": {"started": True}})
        wait_for(lambda: len(actions.calls) == 3)
        assert said(actions)[1:] == ["a: Water is cut tomorrow.", "b: Heavy rain this afternoon."]
        assert len(web.llm.prompts) == 1  # not made again

        # A control: this machine only.
        assert aloud(web.node, "speak", {"id": made["id"]}, FROM_LAN)[0] == 401
        assert aloud(web.node, "speak", {"id": made["id"]}, {})[0] == 401
        status, out = aloud(web.node, "speak", {"id": "nobody-made-it"})
        assert (status, out["code"], out["missing"]) == (404, "not_found", "kept")
        status, out = aloud(web.node, "speak", {})
        assert (status, out["code"]) == (400, "bad_request")
        status, now = post(web.node, {"kind": "now", "stations": ["b"], "language": "en"})
        status, out = aloud(web.node, "speak", {"id": now["id"]})
        assert (status, out["code"]) == (409, "nothing_to_read")
        web.hub.speaker = None
        status, out = aloud(web.node, "speak", {"id": made["id"]})
        assert (status, out["code"]) == (409, "no_speech")
    finally:
        web.close()
        store.close()


def test_the_page_stops_a_digest_being_read(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    web, _ = speaking(store)
    actions = LongSay()
    web.hub.speaker.speech.actions = actions
    try:
        assert aloud(web.node, "speech/stop") == (200, {"stopped": False})
        status, out = post(web.node, {"language": "en", "speak": True})
        assert status == 200 and out["speech"] == {"started": True}
        assert actions.speaking.wait(5)
        assert aloud(web.node, "speech/stop", headers=FROM_LAN)[0] == 401
        assert aloud(web.node, "speech/stop") == (200, {"stopped": True})
        wait_for(lambda: web.hub.speaker.speech.claim())  # its turn was given back
        assert [c[0] for c in actions.calls] == ["cut"]
    finally:
        web.close()
        store.close()


def test_the_command_reads_aloud_or_says_why_not(tmp_path: Path, capsys) -> None:
    store = stocked(tmp_path)
    web, actions = speaking(store)
    url = url_of(web.server)
    try:
        assert main(["digest", "--url", url, "--language", "en", "--speak"]) == 0
        assert "- a: Water is cut tomorrow. [1]" in capsys.readouterr().out
        wait_for(lambda: len(actions.calls) == 3)

        assert main(["digest", "--url", url, "--language", "uk", "--speak"]) == 1
        captured = capsys.readouterr()
        assert "- a: Water is cut tomorrow. [1]" in captured.out  # the digest is still shown
        assert captured.err == (
            "wavescribe: not read aloud: no voice speaks uk: give it one in alerts.toml, "
            "[speak.uk], as for spoken alerts\n"
        )
    finally:
        web.close()
        store.close()


# -- in the app ---------------------------------------------------------------------------------


def test_the_app_schedules_digests_from_alerts_toml(tmp_path: Path, monkeypatch) -> None:
    alerts = tests.support.app.ALERTS + '\n[digest]\nevery_minutes = 30\nstations = ["a"]\n'
    monkeypatch.setattr(tests.support.app, "ALERTS", alerts)
    app = make_app(tmp_path)
    try:
        assert app.digests is not None
        assert app.digests.schedule == Schedule(30, "en", ("a",))  # notify_language is en
        assert app.alerter is not None and app.alerter.actions is app.speech

        app.alerts_path.write_text(alerts + "speak = true\n")  # in [digest]
        with pytest.raises(ConfigError, match=r"\[digest\]: speak = true needs a \[speak.en\]"):
            app.reset_digest_schedule()  # the file's again, read as the next start reads it
    finally:
        app.pipeline.stop()
        app.close()
        app.store.close()
