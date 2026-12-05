# SPDX-License-Identifier: Apache-2.0
"""Listening for a moment, further: where the gate heard speech, the language it sounds like,
told by a Whisper the speech model has loaded already (never loaded for this), last on its
queue, one at a time, on a kind of radio a probe may hear now, and said only when sure; and a
receiver writing stations lends its window to a probe, with no retune."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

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
from wavescribe.dsp.wfm import AUDIO_RATE
from wavescribe.radio import confirmations, ladder, marking
from wavescribe.radio.marks import Mark, Marks
from wavescribe.radio.probe import Prober, Target

WHISPER = SimpleNamespace(id="whisper-large-v3-turbo", family="whisper")
PARAKEET = SimpleNamespace(id="parakeet-tdt-0.6b-v3", family="")


class Speech:
    """The speech model's thread: what it has loaded, and the jobs it was handed (run at once,
    or held with ``hold``), with what each loaded."""

    def __init__(self, loaded: set[str], probs: dict[str, float]) -> None:
        self.loaded, self.probs = loaded, probs
        self.hold, self.held, self.got, self.asked = False, [], [], []

    def gate_path(self) -> None:
        return None

    def loaded_asr(self) -> frozenset[str]:
        return frozenset(self.loaded)

    def request_asr(self, run: Any, priority: float = 0.0) -> bool:
        self.asked.append(priority)
        (self.held.append if self.hold else lambda r: r(self._get))(run)
        return True

    def _get(self, entry: Any, path: Path) -> Any:
        self.got.append(entry.id)
        return SimpleNamespace(identify_language=lambda audio: dict(self.probs))


def with_speech(
    k: marking.MarkKeeper, tmp_path: Path, loaded: set[str], probs: dict[str, float]
) -> Speech:
    speech = Speech(loaded, probs)
    k.app.pipeline = speech
    k.app.registry = SimpleNamespace(
        entries=lambda: [PARAKEET, WHISPER], local_path=lambda e: tmp_path / e.id
    )
    return speech


def test_taken_back_what_waits_for_the_gate_or_its_language_is_dropped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A probe of private radio, confirmed, ended and handed to the gate, which is still
    loading its model; listening to private radio is taken back meanwhile: the gate keeps
    nothing of it (no speech, no time heard, nothing told for the find) and the moment says it
    was taken back. A language told after the take-back is dropped too."""
    given = {"private": {"listen": confirmations.Given(1.0, "page")}}
    monkeypatch.setattr(confirmations, "CONFIRMED", given)
    gate, loading = gate_file(tmp_path), threading.Event()

    def slow(path: Path) -> Any:
        loading.wait(10)
        return scorer(speech=0.9, music=0.0)(path)

    told: list[tuple] = []
    walkie = Target(446_006_250, "nfm", 12_500)
    prober = Prober(lambda: gate, slow)
    prober.on_heard = lambda target, *said: told.append(said)
    prober.identify = lambda target, audio, done: done({"fr": 0.93}) or True
    prober.ask(walkie, time.time())
    p = SimpleNamespace(audio=np.ones(AUDIO_RATE * 8, np.float32), heard=AUDIO_RATE * 8)
    p.spent, p.rds = 0.5, None
    prober.started("a", walkie)
    prober.done("a", walkie, p, time.time(), 6_000)  # type: ignore[arg-type]  # its fields only
    assert confirmations.withdraw(lambda change: change({}), "private", "listen", "page")
    loading.set()

    def state() -> str | None:
        m = prober.moment(walkie.freq_hz, time.time())
        return m.state if m is not None else None

    wait_for(lambda: state() == "taken_back")
    wait_for(prober._q.empty)
    got = prober.learnt(walkie.freq_hz, 6_000)
    assert got is not None and (got.speech, got.music, got.heard_s) == (False, False, 0.0)
    assert got.languages is None and told == []
    # Heard while it was confirmed, its language told only after the take-back: dropped.
    monkeypatch.setattr(confirmations, "CONFIRMED", given)
    later: list[Any] = []
    prober.identify = lambda target, audio, done: later.append(done) or True
    got = run_probe(prober, walkie)
    assert got.speech and told == [(True, False, None)]
    assert confirmations.withdraw(lambda change: change({}), "private", "listen", "page")
    later[0]({"fr": 0.93})
    assert got.languages is None and told == [(True, False, None)]


def test_a_probe_s_speech_sounds_like_a_language_only_when_the_model_is_sure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listening_confirmed(monkeypatch)
    gate = gate_file(tmp_path)
    told: list[tuple] = []
    answers = iter([{"fr": 0.62, "es": 0.3}, {"fr": 0.93, "es": 0.04}, {"es": 0.85}])
    prober = Prober(lambda: gate, scorer(speech=0.9, music=0.0))
    prober.on_heard = lambda target, *said: told.append(said)
    prober.identify = lambda target, audio, done: done(next(answers)) or True
    target = Target(145_500_000, "nfm", 12_500)
    got = run_probe(prober, target)
    assert ladder.sounds_like(got.languages) is None  # 62 %: unsure, "speech"
    assert told[-1] == (True, False, None)
    got = run_probe(prober, target)
    assert ladder.sounds_like(got.languages) == "fr" and told[-1] == (True, False, "fr")
    got = run_probe(prober, target)  # a less sure answer doesn't undo a surer one
    assert ladder.sounds_like(got.languages) == "fr"
    # No speech heard: nothing to tell.
    asked = []
    quiet = Prober(lambda: gate, scorer(speech=0.0, music=0.0))
    quiet.identify = lambda *a: asked.append(a) or True
    run_probe(quiet, target)
    assert asked == []
    words = ladder.view(
        place=ladder.place(145_500_000, "cept"),
        band_name="2 m",
        looks_like="narrow_fm",
        covered=True,
        heard=ladder.Heard(speech=True, sounds_like="fr"),
    )
    assert words["short"] == "speech, sounds like French"
    assert words["rungs"][2]["says"] == "Speech; it sounds like French."


def test_only_a_whisper_loaded_already_tells_it_last_on_its_queue_one_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    ham = Target(145_500_000, "nfm", 12_500)
    audio = np.zeros(8 * 16_000, np.float32)
    said: list[dict[str, float]] = []
    speech = with_speech(k, tmp_path, {"parakeet-tdt-0.6b-v3"}, {"fr": 0.9})
    assert not k._identify(ham, audio, said.append)  # no Whisper loaded: none is loaded for it
    assert speech.asked == [] and speech.got == []
    speech.loaded.add("whisper-large-v3-turbo")
    assert k._identify(ham, audio, said.append)
    assert said == [{"fr": 0.9}] and speech.got == ["whisper-large-v3-turbo"]
    assert speech.asked == [marking.IDENTIFY_PRIORITY] and marking.IDENTIFY_PRIORITY > 1e6
    speech.hold = True
    assert k._identify(ham, audio, said.append)
    assert not k._identify(ham, audio, said.append)  # one waits already
    k._identifying -= marking.IDENTIFY_WAIT_S + 1  # and had it never run, it is given up on
    assert k._identify(ham, audio, said.append)
    speech.held.pop()
    speech.loaded.clear()  # let go while it waited: not loaded again
    speech.held.pop()(speech._get)
    assert speech.got == ["whisper-large-v3-turbo"] and len(said) == 1
    speech.loaded.add("whisper-large-v3-turbo")
    assert k._identify(ham, audio, said.append)  # the next may go


def test_never_on_digital_radio_nor_a_kind_not_confirmed_for_listening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    k = keeper(tmp_path, monkeypatch)
    speech = with_speech(k, tmp_path, {"whisper-large-v3-turbo"}, {"fr": 0.9})
    audio = np.zeros(16_000, np.float32)
    for freq, privacy in (
        (446_006_250, "private"),
        (156_800_000, "utility"),
        (220_352_000, "digital"),
    ):
        k.marks.between = lambda lo, hi, privacy=privacy, freq=freq, **_: [  # type: ignore
            mark(freq, privacy)
        ]
        assert not k._identify(Target(freq, "nfm"), audio, print), privacy
    assert speech.asked == []
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    k.marks.between = lambda lo, hi, **_: [mark(446_006_250, "private")]  # type: ignore
    assert k._identify(Target(446_006_250, "nfm"), audio, lambda p: None)  # once confirmed
    k.marks.between = lambda lo, hi, **_: [mark(220_352_000, "digital")]  # type: ignore
    assert not k._identify(Target(220_352_000, "nfm"), audio, print)  # digital: never


def test_the_language_is_kept_with_its_find_and_said_after_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k = keeper(tmp_path, monkeypatch)
    m = Mark(
        id=1,
        freq_hz=145_500_000,
        kind="narrow",
        width_hz=12_500,
        privacy="amateur",
        band="2m",
        first_seen=0.0,
        last_seen=time.time(),
        first_snr_db=20.0,
    )
    k.marks.marks[m.id] = m
    k._heard(Target(145_500_000, "nfm"), True, False, "fr")
    assert m.sound == ladder.Sound("speech", "fr")
    [row] = [r for r in k.marks.rows(time.time()) if r["id"] == m.id]
    assert row["sound"] == "speech:fr"
    again = Marks.restore([row], region="cept")
    assert again.marks[m.id].sound == ladder.Sound("speech", "fr")
    k.marks = again
    v = k._ladder(m.freq_hz, False, again.marks[m.id], None, [], k._facts())
    assert v["short"] == "speech, sounds like French"
    assert Marks.restore([{**row, "sound": "music:fr"}], region="cept").marks[m.id].sound == (
        ladder.Sound("music")
    )


def test_a_receiver_writing_stations_lends_its_window_to_a_probe_and_no_other_busy_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    station = mark(VALLEY, "broadcast", "wide")
    k = keeper(tmp_path, monkeypatch, free=())
    busy: dict[str, tuple[str, str]] = {"a": ("writing", "is writing Hill News")}
    k.app._radio.busy = lambda: busy
    k._refresh()
    assert chosen(k, station) == Target(VALLEY, "wfm") and k._still_free(
        "a", Target(VALLEY, "wfm", privacy="broadcast")
    )
    for code in ("tuned", "ear", "held", "spectrum", "trouble", "paused", "elsewhere"):
        busy["a"] = (code, "is busy")
        k._refresh()
        k.probes.now.clear()
        assert chosen(k, station) is None and not k._still_free(
            "a", Target(VALLEY, "wfm", privacy="broadcast")
        ), code


def test_the_log_names_a_guessed_language_only_on_broadcast_radio(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    listening_confirmed(monkeypatch)
    gate = gate_file(tmp_path)
    prober = Prober(lambda: gate, scorer(speech=0.9, music=0.0))
    prober.identify = lambda target, audio, done: done({"fr": 0.93, "es": 0.04}) or True
    caplog.set_level(logging.INFO, logger="wavescribe.radio.probe")
    for target in (
        Target(VALLEY, "wfm", privacy="broadcast"),
        Target(145_500_000, "nfm", 12_500, privacy="amateur"),
        Target(156_800_000, "nfm", 12_500, privacy="utility"),
    ):
        run_probe(prober, target)
    said = [
        r.fields  # type: ignore[attr-defined]  # the log's own records carry fields
        for r in caplog.records
        if r.getMessage() == "probe_language"
    ]
    assert [s.get("language") for s in said] == ["fr", None, None]
    assert [s.get("guess") for s in said] == [None, "made", "made"]
    # Of the amateur and utility finds, no line of the log says the language, in any event.
    after = next(i for i, r in enumerate(caplog.records) if r.getMessage() == "probe_language")
    for r in caplog.records[after + 1 :]:
        fields = getattr(r, "fields", {}) or {}
        assert "fr" not in map(str, fields.values()) and "French" not in r.getMessage(), r
