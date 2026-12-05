# SPDX-License-Identifier: Apache-2.0
"""What a test of a sound input heard, written down: the seconds it listened to, in the
language of the station on it (or one the person gives), by a speech model the stations use,
through the one worker that runs them (``Pipeline.request_asr``), never a second beside it.

Nothing of it is kept: the sound stays in memory for the call, and the words go back to the
caller alone, never to the store, the sound kept, the catalogue, an alert, the feed, an output
or a log line, whatever the input (a microphone's words included). One test at a time, the
app's (``App.input_test``); a worker busy with the stations, or still loading a model, gives no
words this time, and says so, and the job a test stopped waiting for does nothing when its turn
comes."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from wavescribe import sound_input
from wavescribe.asr import Transcriber
from wavescribe.asr.checks import check_transcript
from wavescribe.asr.language import AUTO
from wavescribe.audio import SAMPLE_RATE
from wavescribe.invocation import typed
from wavescribe.languages import language_name
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry

log = logging.getLogger(__name__)

WAIT_S = 60.0  # how long a test waits for the words: a model may load first
WORDS, NOTHING, NO_MODEL, BUSY, NO_LANGUAGE = "words", "nothing", "no_model", "busy", "no_language"
STATES = (WORDS, NOTHING, NO_MODEL, BUSY, NO_LANGUAGE)

TEST_BUSY_SAYS = (
    "Another test of the sound is under way. Nothing was recorded. Test again once it ends."
)
NOTHING_SAYS = (
    "Nothing was understood in what it heard: no speech, or too faint or unclear to write down. "
    "Nothing was kept. Play speech into it, or turn it up, then test again."
)
BUSY_SAYS = (
    "No words this time: the speech model is busy, with the stations or still loading. The "
    "level is right, and nothing was kept. Test again in a moment."
)
NO_LANGUAGE_SAYS = (
    "No words this time: no station hears it yet, so the language it speaks isn't known. "
    "Nothing was kept. Give its language (--language, or language in the call) to hear words."
)


Get = Callable[[ModelEntry, Path], Transcriber]  # the worker's loaded model, by entry


class Speaks(Protocol):
    """What a test asks of the pipeline: which speech models its worker has loaded, and one job
    run there."""

    def loaded_asr(self) -> frozenset[str]: ...

    def request_asr(self, run: Callable[[Get], None]) -> bool: ...


def written(
    pipeline: Speaks,
    registry: ModelRegistry,
    samples: np.ndarray,
    level: str,
    language: str | None,
) -> dict[str, Any]:
    """What a test heard, as its answer's ``heard`` says it: ``state`` (``STATES``), the
    ``language`` it was written down in, the ``words`` when some were understood, else what
    ``says`` why and what to do. Waits for the words at most ``WAIT_S``."""
    if not language or language == AUTO:
        return _said(NO_LANGUAGE, None, NO_LANGUAGE_SAYS)
    if level == sound_input.SILENT or not samples.size:
        return _said(NOTHING, language, NOTHING_SAYS)
    chosen = _model(pipeline, registry, language)
    if isinstance(chosen, str):
        return _said(NO_MODEL, language, chosen)
    entry, path = chosen
    done, late, box = threading.Event(), threading.Event(), dict[str, Any]()

    def run(get: Get) -> None:
        """On the worker: nothing once the test stopped waiting, and no model loaded beside
        one loaded since the test chose (a station's load queued ahead of it)."""
        try:
            held = pipeline.loaded_asr()
            if late.is_set():
                return
            if held and entry.id not in held:
                box["second"] = True
                return
            box["text"] = get(entry, path).transcribe(samples, language).text
        except Exception as exc:  # noqa: BLE001 - said back as no words, its type logged
            log.warning("a sound test's model failed: %s", type(exc).__name__)  # never words
            box["failed"] = True
        finally:
            done.set()

    if not pipeline.request_asr(run):
        return _said(BUSY, language, BUSY_SAYS)
    if not done.wait(WAIT_S):
        late.set()
        return _said(BUSY, language, BUSY_SAYS)
    if box.get("second"):
        return _said(NO_MODEL, language, _second_says(language))
    if box.get("failed"):
        return _said(NO_MODEL, language, _failed_says(language))
    text = str(box.get("text") or "").strip()
    if not text or check_transcript(text, len(samples) / SAMPLE_RATE, language).drop:
        return _said(NOTHING, language, NOTHING_SAYS)
    return {"state": WORDS, "language": language, "words": text, "says": None}


def _said(state: str, language: str | None, says: str) -> dict[str, Any]:
    return {"state": state, "language": language, "words": None, "says": says}


def _model(
    pipeline: Speaks, registry: ModelRegistry, language: str
) -> tuple[ModelEntry, Path] | str:
    """The speech model a test writes down with: one the worker has loaded that writes
    ``language`` (a station's own included); else, with none loaded, the one the stations
    would load for it (the first, so never a second model beside another); else what
    ``says`` why there is none."""
    loaded = pipeline.loaded_asr()
    ranked = registry.chain("asr")  # in the page's order, then a station's own model
    held = [e for e in ranked + registry.entries() if e.id in loaded]
    for entry in dict.fromkeys(held):
        path = registry.local_path(entry)
        if path is not None and entry.supports(language):
            return entry, path
    name = language_name(language)
    try:
        entry, path = registry.resolve("asr", language)
    except ModelError:
        offered = [e for e in registry.chain("asr") if e.supports(language)]
        if not offered:
            return (
                f"No words this time: no speech model here writes {name}. Nothing was kept. "
                f"A station in {name} can still be listened to."
            )
        return (
            f"No words this time: the speech model for {name} isn't here yet. Nothing was kept. "
            f"Download it to hear words: {typed('models fetch ' + offered[0].id)}."
        )
    return _second_says(language) if loaded else (entry, path)


def _second_says(language: str) -> str:
    return (
        "No words this time: the speech model loaded for the stations doesn't write "
        f"{language_name(language)}, and a test loads no second one beside it. Nothing was "
        "kept. Test again while no station is written down."
    )


def _failed_says(language: str) -> str:
    name = language_name(language)
    return (
        f"No words this time: the speech model for {name} couldn't write it down. "
        "Nothing was kept. Test again; if it goes on, the status says why."
    )
