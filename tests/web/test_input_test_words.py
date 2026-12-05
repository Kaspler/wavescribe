# SPDX-License-Identifier: Apache-2.0
"""What a test of a sound input heard, written down (``POST /api/v1/inputs/{id}/test``'s
``heard``), on stand-in inputs (tests/support/sound.py) and a stand-in speech model: the words
go back to the caller alone, and nothing of them is kept, neither a line, nor sound, nor a log
line; when nothing was understood, no model is ready, the model is busy or no language is
known, it says so with what to do."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.audio import silence
from tests.support.fakes.pipeline import SpeakingTranscriber
from tests.support.outputs import Recorder
from tests.support.pipeline import ENTRY
from tests.support.sound import StandIn, tone
from tests.support.v1 import call, token
from wavescribe.asr import Transcript
from wavescribe.invocation import typed
from wavescribe.registry import ModelEntry, ModelRegistry
from wavescribe.sources import heard_words

STATIONS = {
    "station": [
        {"id": "kitchen", "name": "Kitchen radio", "language": "es", "input": "USB Audio Line In"}
    ]
}
WORDS = "Corte de água amanhã"  # what the stand-in model writes down, whatever it hears
SPOKEN = np.concatenate([tone(-20, seconds=1.0), silence(1.0)])
TEST = "/inputs/usb-audio-line-in/test"
# A webhook of every alert and a push of every line: neither is sent a test's words.
OUTPUTS = [
    {"id": "hook", "name": "Hook", "url": "http://hook.test/in", "events": ["alert"]},
    {"id": "central", "name": "Central", "url": "http://central.test/feed/v1/ingest"},
]


class Silent(SpeakingTranscriber):
    """A model that understands nothing in what it hears."""

    def transcribe(self, samples, language):
        return Transcript("", language, self.model_id)


class Broken(SpeakingTranscriber):
    """A model that fails on what it hears, saying the words in its error."""

    def transcribe(self, samples, language):
        raise RuntimeError(WORDS)


class Recording(SpeakingTranscriber):
    """A model that notes each language it is asked to write down."""

    languages: ClassVar[list[str]] = []

    def transcribe(self, samples, language):
        Recording.languages.append(language)
        return super().transcribe(samples, language)


def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> Running:
    stand_in = StandIn(tmp_path, monkeypatch)
    stand_in.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    stand_in.plug("mic-1", "Desk Microphone", samples=SPOKEN, transport="builtin")
    return Running(make_app(tmp_path, stations=STATIONS, **kwargs))


@pytest.fixture
def sent() -> Recorder:
    return Recorder()


@pytest.fixture
def r(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: Recorder) -> Iterator[Running]:
    made = home(tmp_path, monkeypatch, page={"output": OUTPUTS}, transport=sent)
    yield made
    made.close()


def kept_anywhere(root: Path, caplog: pytest.LogCaptureFixture) -> list[str]:
    """Where the words were kept: each file under ``root`` that holds them (the store and its
    journal, sound, the catalogue, settings, the outbox), and each log line that says them."""
    needle = WORDS.encode()
    files = [str(p) for p in root.rglob("*") if p.is_file() and needle in p.read_bytes()]
    logged = [
        rec.getMessage()
        for rec in caplog.records
        if WORDS in rec.getMessage() or WORDS in str(getattr(rec, "fields", ""))
    ]
    return files + logged


def test_a_test_writes_down_what_it_heard_and_keeps_none_of_it(
    r: Running, sent: Recorder, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    admin = token(r, "admin")
    with caplog.at_level(logging.DEBUG):
        status, out, _ = call(r, "POST", TEST, admin)
        assert status == 200, out
        assert out["heard"] == {"state": "words", "language": "es", "words": WORDS, "says": None}
        body = {"language": "pt-PT"}  # no station hears the microphone: the call says
        status, out, _ = call(r, "POST", "/inputs/desk-microphone/test", admin, body)
        assert status == 200 and out["heard"]["words"] == WORDS, out
        assert out["heard"]["language"] == "pt-PT"
    assert kept_anywhere(tmp_path, caplog) == []
    assert r.app.store.recent("kitchen") == [] and sent.requests == []


def test_a_test_says_when_nothing_was_understood(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = home(tmp_path, monkeypatch, transcriber=Silent)
    try:
        status, out, _ = call(r, "POST", TEST, token(r, "admin"))
        assert status == 200, out
        nothing = {"state": "nothing", "language": "es", "words": None}
        assert out["heard"] == {**nothing, "says": heard_words.NOTHING_SAYS}
    finally:
        r.close()


def test_a_test_whose_model_fails_says_so_and_logs_no_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    r = home(tmp_path, monkeypatch, transcriber=Broken)
    try:
        with caplog.at_level(logging.DEBUG):
            status, out, _ = call(r, "POST", TEST, token(r, "admin"))
        assert status == 200, out
        heard = out["heard"]
        assert (heard["state"], heard["words"]) == ("no_model", None), heard
        assert "couldn't write it down" in heard["says"]
        assert "RuntimeError" in caplog.text and kept_anywhere(tmp_path, caplog) == []
    finally:
        r.close()


def test_a_test_says_when_no_speech_model_is_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stations' speech model isn't downloaded yet: the test says which to download."""
    later = ModelEntry("later", "x", "fake", "url:x", "u", "MIT", "u", "default", False, ("*",), "")

    def models(root: Path) -> ModelRegistry:
        chains = {"vad": ["m"], "asr": ["later"], "translate": ["m"]}
        reg = ModelRegistry([ENTRY, later], chains, models_dir=root / "models")
        (root / "models" / "m").mkdir(parents=True)
        (root / "models" / "m" / "x").write_bytes(b"")
        return reg

    r = home(tmp_path, monkeypatch, models=models)
    try:
        status, out, _ = call(r, "POST", TEST, token(r, "admin"))
        assert status == 200, out
        heard = out["heard"]
        assert (heard["state"], heard["words"]) == ("no_model", None), heard
        assert typed("models fetch later") in heard["says"] and "Spanish" in heard["says"]
    finally:
        r.close()


def test_a_test_says_when_no_language_is_known(r: Running) -> None:
    status, out, _ = call(r, "POST", "/inputs/desk-microphone/test", token(r, "admin"))
    assert status == 200, out
    no_language = {"state": "no_language", "language": None, "words": None}
    assert out["heard"] == {**no_language, "says": heard_words.NO_LANGUAGE_SAYS}


def test_the_language_given_wins_over_the_stations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The kitchen station is in Spanish; the call says European Portuguese: it is heard so."""
    Recording.languages = []
    r = home(tmp_path, monkeypatch, transcriber=Recording)
    try:
        body = {"language": "pt-PT"}
        status, out, _ = call(r, "POST", TEST, token(r, "admin"), body)
        assert status == 200, out
        assert (out["heard"]["language"], Recording.languages) == ("pt-PT", ["pt-PT"])
    finally:
        r.close()


@pytest.mark.parametrize("language", ["not a tag", "auto", "es\n", "e", "es-" + "x" * 40])
def test_a_language_that_is_no_tag_is_refused(r: Running, language: str) -> None:
    status, out, _ = call(r, "POST", TEST, token(r, "admin"), {"language": language})
    assert (status, out["code"], out["field"]) == (400, "bad_language", "language"), out
    status, out, _ = call(r, "POST", TEST, token(r, "admin"), {"language": 5})
    assert (status, out["code"]) == (400, "bad_request"), out  # no string at all


def test_a_second_test_at_once_is_refused_with_nothing_recorded(r: Running) -> None:
    held = r.app.input_test  # one per app
    assert held is r.app.input_test and held.acquire(blocking=False)
    try:
        status, out, _ = call(r, "POST", TEST, token(r, "admin"))
        assert (status, out["code"]) == (409, "test_busy"), out
        assert out["error"] == heard_words.TEST_BUSY_SAYS
    finally:
        held.release()
