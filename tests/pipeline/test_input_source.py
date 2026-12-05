# SPDX-License-Identifier: Apache-2.0
"""A station on a sound input, on stand-in inputs feeding known sound (tests/support/sound.py):
its words come out, silence is said as silence, an unplugged input is said and starts again by
itself, a system that may not record says so, and several inputs are heard at once. No real
microphone is opened and nothing is played."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from tests.support.audio import silence
from tests.support.pipeline import PLAN, fake_pipeline, result, run_in_background
from tests.support.sound import StandIn, tone
from tests.support.wait import wait_for
from wavescribe import ready, sound_input
from wavescribe.audio import AudioChunk
from wavescribe.config import Station, build_station
from wavescribe.pipeline import Result
from wavescribe.platform import sound
from wavescribe.sources import input as input_source
from wavescribe.sources import open_source
from wavescribe.sources.input import InputSource
from wavescribe.store import Store

SPOKEN = np.concatenate([tone(-20, seconds=1.0), silence(1.5)])


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StandIn:
    return StandIn(tmp_path, monkeypatch)


def on_input(sid: str, device: str) -> Station:
    return build_station({"id": sid, "name": sid, "language": "es", "input": device}, sid)


class Heard:
    """A station's source read on a thread of its own, as the pipeline reads it."""

    def __init__(self, st: Station, source: InputSource | None = None) -> None:
        self.source = source or open_source(st)
        self.chunks: list[AudioChunk] = []
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        for chunk in self.source:
            self.chunks.append(chunk)

    def samples(self) -> int:
        return sum(len(c.samples) for c in self.chunks)

    def more(self, than: int = 0) -> bool:
        return self.samples() > than

    def live(self) -> dict:
        return self.source.health.input or {}

    def close(self) -> None:
        self.source.close()
        self._thread.join(5)
        assert not self._thread.is_alive()


@pytest.fixture
def heard() -> Iterator[list[Heard]]:
    opened: list[Heard] = []
    yield opened
    for h in opened:
        h.close()


def test_an_input_station_s_words_come_out(stand_in: StandIn) -> None:
    stand_in.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    results: list[Result] = []
    pipeline = fake_pipeline(
        [on_input("a", "USB Audio Line In")], PLAN, results.append, open_source
    )
    crashed = run_in_background(pipeline)
    try:
        wait_for(lambda: results, what="a line from the input")
    finally:
        pipeline.stop()
    assert not crashed and results[0].station.id == "a" and results[0].transcript.text


def test_silence_from_an_input_is_said_as_silence(stand_in: StandIn, heard: list) -> None:
    stand_in.plug("usb-1", "USB Audio Line In")
    h = Heard(on_input("a", "USB Audio Line In"))
    heard.append(h)
    wait_for(lambda: h.samples() >= 3 * sound.RATE, what="three seconds of silence")
    assert h.live()["level"] == sound_input.SILENT and h.live()["state"] is None
    assert h.source.health.connected and h.source.health.error is None


def test_an_unplugged_input_is_said_and_starts_again(stand_in: StandIn, heard: list) -> None:
    stand_in.plug("usb-1", "USB Audio Line In", samples=tone(-20))
    h = Heard(on_input("a", "USB Audio Line In"))
    heard.append(h)
    wait_for(lambda: h.live().get("level") == sound_input.GOOD, what="the tone heard")
    stand_in.unplug("usb-1")
    wait_for(lambda: h.live().get("state") == sound_input.UNPLUGGED, what="unplugged said")
    assert h.source.health.error == sound_input.unplugged_says(h.source.heard_in)
    assert not h.source.health.connected
    before = h.samples()
    stand_in.plug("usb-9", "USB Audio Line In", samples=tone(-20))  # another key once replugged
    wait_for(lambda: h.more(before + sound.RATE), what="heard again after the replug")
    assert h.live()["state"] is None and h.source.health.error is None


@pytest.mark.parametrize(
    ("answer", "state", "says"),
    [
        (sound.REFUSED, sound_input.MICROPHONE_REFUSED, sound_input.refused_says()),
        (sound.ASK, sound_input.MICROPHONE_ASK, sound_input.ask_says()),
    ],
)
def test_an_input_says_what_the_system_answers_about_recording(
    stand_in: StandIn, heard: list, answer: str, state: str, says: str
) -> None:
    stand_in.plug("usb-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    stand_in.allow(answer)
    h = Heard(on_input("a", "Desk Microphone"))
    heard.append(h)
    wait_for(lambda: h.live().get("state") == state, what=state)
    health = h.source.health
    assert says in (health.error, health.warning)
    if answer == sound.REFUSED:
        assert h.samples() == 0  # nothing recorded
    stand_in.allow(sound.ALLOWED)
    wait_for(
        lambda: h.more(sound.RATE) and h.live()["state"] is None, what="recording once allowed"
    )


def test_a_no_given_while_an_input_runs_stops_it_and_says_so(
    stand_in: StandIn, heard: list
) -> None:
    stand_in.plug("usb-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    h = Heard(on_input("a", "Desk Microphone"))
    heard.append(h)
    wait_for(lambda: h.live().get("level") == sound_input.GOOD, what="the tone heard")
    stand_in.allow(sound.REFUSED)  # taken back in the system's settings while it runs
    wait_for(lambda: h.live().get("state") == sound_input.MICROPHONE_REFUSED, what="refused")
    assert h.source.health.error == sound_input.refused_says()
    assert h.live()["level"] is None and not h.source.health.connected


def test_a_question_left_unanswered_says_where_to_answer_it(stand_in: StandIn, heard: list) -> None:
    """Asked, and not answered for a while, as when the question went to another program (a
    terminal's): it says so and where to answer, and still takes the answer."""
    stand_in.plug("usb-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    stand_in.allow(sound.ASK)
    st = on_input("a", "Desk Microphone")
    assert st.input is not None
    h = Heard(st, InputSource("a", st.input, ask_wait_s=0.5))
    heard.append(h)
    wait_for(lambda: h.live().get("state") == sound_input.MICROPHONE_ASK, what="asked")
    wait_for(lambda: h.live().get("state") == sound_input.MICROPHONE_UNANSWERED, what="waited")
    assert h.source.health.warning == sound_input.unanswered_says()
    assert "app" in sound_input.unanswered_says()
    stand_in.allow(sound.ALLOWED)
    wait_for(lambda: h.live()["state"] is None, what="answered at last")


def test_a_service_records_nothing_until_the_question_is_answered(
    stand_in: StandIn, heard: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run as a background service, where the Mac can't show its question: it says so at once,
    with what to do, and starts no recording while the question is unanswered."""
    monkeypatch.setenv(ready.SERVICE_ENV, "1")
    stand_in.plug("usb-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    stand_in.allow(sound.ASK)
    st = on_input("a", "Desk Microphone")
    assert st.input is not None
    h = Heard(st, InputSource("a", st.input, wait_s=0.2, ask_wait_s=60))
    heard.append(h)
    wait_for(lambda: h.live().get("state") == sound_input.MICROPHONE_UNANSWERED, what="said")
    assert h.source.health.warning == sound_input.unanswered_says()
    assert "background service" in sound_input.unanswered_says()
    # The way out is running it from the app: a test there, with the app attached to this
    # service, is refused before the app is asked to show the question.
    says = sound_input.unanswered_says()
    assert "Run Wavescribe from the app rather than as a service" in says
    assert "test the sound there" not in says
    time.sleep(1.0)  # five more looks at the answer
    assert h.samples() == 0 and not h.source.health.connected  # nothing recorded
    stand_in.allow(sound.ALLOWED)  # answered, in the app
    wait_for(lambda: h.more(sound.RATE) and h.live()["state"] is None, what="recording")


def test_in_the_app_the_question_is_waited_for_not_called_unseen(
    stand_in: StandIn, heard: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started by the Mac app, which shows the question itself: however long it waits, it says
    to answer it, never that it can't be shown."""
    monkeypatch.setenv("WAVESCRIBE_APP", "1")
    monkeypatch.setattr(input_source, "CHECK_S", 0.1)  # looks at the answer often meanwhile
    stand_in.plug("usb-1", "Desk Microphone", samples=tone(-20), transport="builtin")
    stand_in.allow(sound.ASK)
    st = on_input("a", "Desk Microphone")
    assert st.input is not None
    h = Heard(st, InputSource("a", st.input, ask_wait_s=0.2))
    heard.append(h)
    wait_for(lambda: h.live().get("state") == sound_input.MICROPHONE_ASK, what="asked")
    time.sleep(1.0)  # past the wait, and checked again after it
    assert h.live()["state"] == sound_input.MICROPHONE_ASK
    assert h.source.health.warning == sound_input.ask_says()
    stand_in.allow(sound.ALLOWED)
    wait_for(lambda: h.live()["state"] is None, what="answered")


def test_several_inputs_are_heard_at_once(stand_in: StandIn) -> None:
    stand_in.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    stand_in.plug("usb-2", "Line In", samples=SPOKEN)
    stations = [on_input("a", "USB Audio Line In"), on_input("b", "Line In")]
    results: list[Result] = []
    pipeline = fake_pipeline(stations, PLAN, results.append, open_source)
    run_in_background(pipeline)
    try:
        wait_for(lambda: {r.station.id for r in results} == {"a", "b"}, what="both heard")
    finally:
        pipeline.stop()


class Archive:
    """Stands in for the store's sound archive: which stations' sound it was handed."""

    enabled = True

    def __init__(self) -> None:
        self.kept: list[str] = []

    def submit(self, segment_id: int, station_id: str, *rest: object) -> None:
        self.kept.append(station_id)

    def maybe_prune(self, *_: object) -> None:
        pass

    def close(self) -> None:
        pass


def test_what_a_microphone_hears_is_never_kept_as_sound(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store.archive = archive = Archive()
    try:
        for sid, device in (("mic", "Desk Microphone"), ("cable", "USB Audio Line In")):
            r = result(sid, "hola", 1000.0)
            r.station = on_input(sid, device)
            assert store.add_transcript(r) is not None  # its words, by its kind of radio
        assert archive.kept == ["cable"]
    finally:
        store.close()


def test_a_sound_test_keeps_only_the_seconds_it_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    block = np.full(int(0.3 * input_source.SAMPLE_RATE), 3000, "<i2").tobytes()

    class Blocks:  # a capture program whose last read brings more than was asked for
        proc = type("P", (), {"returncode": None})()

        def __init__(self, *_: object, **__: object) -> None:
            pass

        def __enter__(self) -> Blocks:
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def read(self, _: float) -> bytes:
            return block

    monkeypatch.setattr(input_source, "Program", Blocks)
    found = sound.Input(key="usb-1", name="USB Audio Device", via="cable", transport="usb")
    out = input_source.listen_to(found, seconds=1.0)
    assert out["heard_s"] == 1.0 and len(out["samples"]) == input_source.SAMPLE_RATE
