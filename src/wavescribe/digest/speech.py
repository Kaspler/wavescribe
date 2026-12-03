# SPDX-License-Identifier: Apache-2.0
"""Digests read aloud, in the alerts' voices, without ever holding an alert back.

Alerts and digests share the machine's one voice (``say``, which would talk over itself).
``Speech`` stands in for the alerts' actions and takes the turns: an alert stops a digest
being read at once, mid-sentence, and the rest of the digest isn't read, as the alert is the
news then; a digest that comes while an alert speaks waits for it to end, ``ALERT_WAIT_S`` at
most, and isn't read (the log says why) when alerts keep the voice longer. Closing stops it,
and so does ``stop`` (the page's Stop), at once.

A digest never sounds like an alert: it opens with a fixed sentence in the listener's
language that says what it is, who wrote it and from how much (``summary`` in
``[speak.<lang>]``), names the window's earlier alerts only by their time and rule
(``earlier``), and then reads its points, each cut to a sentence or two.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING

from wavescribe.alerts.actions import DIGEST, Notice
from wavescribe.digest.grounding import within
from wavescribe.events import local_time
from wavescribe.languages import same_language
from wavescribe.rules.text import NO_SPACES

if TYPE_CHECKING:
    from wavescribe.alerts import Voice
    from wavescribe.alerts.actions import Actions
    from wavescribe.digest.answer import Digest

log = logging.getLogger(__name__)

SECONDS = 45.0  # a spoken digest's points at most: a few points, not a programme
CHARS_PER_S = 14.0  # as `say` reads at its usual rate
DENSE_CHARS_PER_S = 6.0  # scripts written without spaces carry more in a character
SPOKEN_CHARS = 300  # one utterance at most, cut at a sentence's end: about 20 s of `say`
STATIONS_CHARS = 80  # of the opening, so that the sentence after it is still said
EARLIER_LISTED = 5  # earlier alerts named; the count says how many there were
CLOSE_WAIT_S = 2.0
# A digest waits this long for alerts being said to end: a few spoken alerts, one after the
# other. Then it isn't read: it would be old news after them, and the screen shows it anyway.
ALERT_WAIT_S = 60.0
# The words a digest is introduced with, for English; other languages give their own in
# [speak.<lang>], as they do the alerts' fallback.
SUMMARY = (
    "Wavescribe summary of {stations}, {start} to {end}. Written by the local model from {read} "
    "of {said} lines; it can miss things or get them wrong."
)
EARLIER = "Earlier alerts, {count} in all: {alerts}."
FIELDS = {
    "summary": "{stations}, {start}, {end}, {read} and {said}",
    "earlier": "{count} and {alerts}",
}
# Why a digest isn't read aloud, as the ``code`` beside the sentence (``Speaker.start``).
SPEECH_CODES = (
    "no_voice",  # no [speak.<lang>] voice for its language
    "no_speech",  # this machine has no `say`, or reading aloud isn't set up in this run
    "voice_missing",  # the voice isn't installed
    "nothing_to_read",  # it has no points
    "no_phrases",  # the voice's opening or earlier-alerts sentence is wrong
    "speaking",  # another digest is being read aloud (Stop ends it)
)


class Speech:
    """The alerts' actions, with digests taking their turn behind alerts."""

    def __init__(self, actions: Actions, *, wait_s: float = ALERT_WAIT_S) -> None:
        self.actions = actions
        self._wait_s = wait_s  # for alerts being said to end, before a digest is read
        self._voice = threading.Lock()  # held while anything is being said
        self._turns = threading.Condition()
        self._alerts = 0  # alerts waiting to speak, or speaking
        self._cut = threading.Event()  # an alert came, or the app is closing: stop the digest
        self._closing = False
        self._digest = threading.Lock()  # one digest read aloud at a time
        self._stopped = threading.Event()  # the digest whose turn it is was asked to stop

    def notify(
        self, title: str, body: str, *, sound: str | None = None, notice: Notice | None = None
    ) -> str | None:
        return self.actions.notify(title, body, sound=sound, notice=notice)

    def show(self, title: str, body: str) -> None:
        """A notification without the alerts' sound: a digest is no alert."""
        self.actions.notify(title, body, sound=None, notice=DIGEST)

    def voices(self) -> set[str] | None:
        return self.actions.voices()

    def speak(self, voice: str, text: str) -> None:
        """An alert, at once: a digest being read stops mid-sentence."""
        with self._turns:
            self._alerts += 1
            self._cut.set()
        try:
            with self._voice:
                self.actions.speak(voice, text)
        finally:
            with self._turns:
                self._alerts -= 1
                self._turns.notify_all()

    def claim(self) -> bool:
        """The turn of one digest; False while another is being read aloud. ``read`` gives it
        back."""
        with self._turns:
            if not self._digest.acquire(blocking=False):
                return False
            self._stopped.clear()  # a Stop for the digest before isn't one for this
            return True

    def stop(self) -> bool:
        """Stops the digest being read aloud, mid-sentence, or waiting for its turn after an
        alert; True when there was one."""
        with self._turns:
            if not self._digest.locked():
                return False
            self._stopped.set()
            self._turns.notify_all()
            return True

    def read(self, voice: str, sentences: Iterable[str], stop: threading.Event) -> int:
        """A digest whose turn was claimed, a sentence at a time, never over an alert: it
        starts once the alerts being said have ended (none for ``wait_s``: it isn't read), and
        stops at once when another alert comes, ``stop`` is set or ``Speech.stop`` is called.
        Returns how many sentences were said to the end; the log says why a digest wasn't read
        to its end."""
        said, sentences = 0, list(sentences)

        def halted() -> bool:
            return stop.is_set() or self._stopped.is_set()

        try:
            with self._turns:
                deadline = time.monotonic() + self._wait_s
                while self._alerts and not self._closing and not halted():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        log.info(
                            "digest not read aloud: alerts were being said for %.0f s",
                            self._wait_s,
                        )
                        return 0
                    self._turns.wait(min(left, 0.25))
                if self._closing or halted():
                    return 0
                self._cut.clear()  # an alert said before this digest began isn't one after it
            for sentence in sentences:
                with self._voice:
                    if self._cut.is_set() or halted():
                        break
                    done = self.actions.speak_until(
                        voice, sentence, lambda: self._cut.is_set() or halted()
                    )
                if not done:
                    break
                said += 1
        finally:
            self._digest.release()
        if said < len(sentences):
            why = (
                "Wavescribe is closing"
                if self._closing or stop.is_set()
                else "it was stopped"
                if self._stopped.is_set()
                else "an alert came"
            )
            log.info("digest read aloud in part (%d of %d): %s", said, len(sentences), why)
        return said

    def close(self) -> None:
        """Stops a digest being read and waits a moment for its ``say`` to end, so that it
        doesn't outlive the app."""
        with self._turns:
            self._closing = True
            self._cut.set()
            self._turns.notify_all()
        if self._voice.acquire(timeout=CLOSE_WAIT_S):
            self._voice.release()


def spoken(digest: Digest, voice: Voice, *, seconds: float = SECONDS) -> list[str]:
    """What is read aloud of a digest: its opening, its earlier alerts by time and rule, then
    each point with the stations that said it, without the numbers of its sources; as many
    points as fit in ``seconds``, at least one. In a language without the voice's own opening
    and earlier-alerts sentences, the points alone: never a sentence in another language.
    Nothing without points: a voice saying that nothing stood out would sound like an
    all-clear, so that is only shown."""
    if not digest.points:
        return []
    r = digest.request
    phrases = phrases_of(voice, r.language)
    out: list[str] = []
    if phrases is not None:
        summary, earlier = phrases
        names = ", ".join(digest.names.get(s, s) for s in r.stations)
        out.append(
            within(
                summary.format(
                    stations=within(names, STATIONS_CHARS),
                    start=local_time(r.since, "%H:%M"),
                    end=local_time(r.until, "%H:%M"),
                    read=f"{digest.read:,}",
                    said=f"{sum(digest.said.values()):,}",
                ),
                SPOKEN_CHARS,
            )
        )
    alerts = digest.alerts  # each incident once, when it was announced
    if alerts and phrases is not None:
        listed = "; ".join(
            f"{local_time(a['announced_at'], '%H:%M')}, {a['rule']}"
            for a in alerts[-EARLIER_LISTED:]
        )
        out.append(within(earlier.format(count=len(alerts), alerts=listed), SPOKEN_CHARS))
    left, points = seconds, []
    for p in digest.points:
        line = within(f"{digest.heard_on(p)}{p.text}", SPOKEN_CHARS)
        left -= len(line) / (DENSE_CHARS_PER_S if NO_SPACES.search(line) else CHARS_PER_S)
        if points and left < 0:
            break
        points.append(line)
    return out + points


def phrases_of(voice: Voice, language: str) -> tuple[str, str] | None:
    """The opening and the earlier-alerts sentence in ``language``; None when the voice has
    none and the language isn't English."""
    english = same_language(language, "en")
    summary = voice.summary or (SUMMARY if english else "")
    earlier = voice.earlier or (EARLIER if english else "")
    return (summary, earlier) if summary and earlier else None


def check_phrases(summary: str, earlier: str) -> str | None:
    """Why a voice's own phrases can't be used, or None."""
    for key, text, sample in (
        ("summary", summary, {"stations": "", "start": "", "end": "", "read": "", "said": ""}),
        ("earlier", earlier, {"count": "", "alerts": ""}),
    ):
        try:
            text.format(**sample)
        except (KeyError, IndexError, ValueError):
            return f"{key} may use only {FIELDS[key]}, each in braces"
    return None


class Speaker:
    """Reads digests aloud in the voice the alerts use for their language (``[speak.<lang>]``
    in alerts.toml)."""

    def __init__(
        self, speech: Speech, voices: Callable[[], Mapping[str, Voice]], closed: threading.Event
    ) -> None:
        self.speech = speech
        self._voices = voices  # read each time: the page changes the alerts' settings
        self._closed = closed  # the app is closing: stop at once

    def voice(self, language: str) -> Voice | None:
        return next(
            (v for lang, v in self._voices().items() if same_language(lang, language)), None
        )

    def start(self, digest: Digest) -> dict[str, object]:
        """Start reading ``digest`` aloud in the background: ``{"started": true}``, or
        ``{"started": false, "error": why, "code": …}`` (``SPEECH_CODES``)."""
        ready, why, code = self._ready(digest)
        if ready is None:
            return {"started": False, "error": why, "code": code}
        threading.Thread(target=self._read, args=ready, daemon=True, name="digest-speech").start()
        return {"started": True}

    def say(self, digest: Digest) -> str | None:
        """Read ``digest`` aloud and return when done; None, or why it wasn't read."""
        ready, why, _code = self._ready(digest)
        if ready is None:
            return why
        self._read(*ready)
        return None

    def stop(self) -> bool:
        """Stop the digest being read aloud at once; True when one was (or was waiting for an
        alert to end)."""
        return self.speech.stop()

    def _ready(self, digest: Digest) -> tuple[tuple[str, list[str]] | None, str, str]:
        """(the voice and the sentences, "", ""), or (None, why not, its code)."""
        language = digest.request.language
        voice = self.voice(language)
        if voice is None:
            why = (
                f"no voice speaks {language}: give it one in alerts.toml, [speak.{language}], "
                "as for spoken alerts"
            )
            return None, why, "no_voice"
        installed = self.speech.voices()
        if installed is None:
            return None, "this machine has no speech to read it with (macOS `say`)", "no_speech"
        if voice.voice not in installed:
            why = (
                f"the voice {voice.voice!r} is not installed (System Settings > Accessibility > "
                "Spoken Content)"
            )
            return None, why, "voice_missing"
        if not digest.points:
            return None, "there is nothing to read aloud: " + digest.text(), "nothing_to_read"
        phrases = phrases_of(voice, language)  # None: its points alone (spoken)
        wrong = check_phrases(*phrases) if phrases is not None else None
        if wrong:
            return None, f"[speak.{language}] in alerts.toml: {wrong}", "no_phrases"
        if not self.speech.claim():
            return None, "another digest is being read aloud; try again when it ends", "speaking"
        return (voice.voice, spoken(digest, voice)), "", ""

    def _read(self, voice: str, sentences: list[str]) -> None:
        try:
            self.speech.read(voice, sentences, self._closed)  # it logs why it stopped short
        except Exception:
            log.exception("reading a digest aloud failed")
