# SPDX-License-Identifier: Apache-2.0
"""How alerts reach people: a desktop notification and a spoken message, behind ``Actions``.

On macOS (``MacActions``) they go through the Mac's own programs, which platform/mac.py runs: a
notification with one of Wavescribe's own sounds (``alerts/sound.py``) is posted silently and
the sound played after it; the system's sound goes with the notification itself. Elsewhere,
``LogOnlyActions`` logs instead and says so.

Under ``serve``, notifications pass through ``alerts/notify.py`` first: a program on this
machine that took them over (the Mac app) shows them, and these post only those it doesn't.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from wavescribe.alerts import sound as sounds
from wavescribe.platform import mac

log = logging.getLogger(__name__)

# Who showed a notification when the person turned them off for the program that shows them
# (alerts/notify.py): nobody, and why, in words that say where to turn them on
NOBODY = "nobody"
TURNED_OFF = "Notifications are turned off for Wavescribe in System Settings"
# What a notification came to where it can only be logged (``LogOnlyActions``)
LOGGED_ONLY = "This machine can't show notifications, so it was only written to the log"


class ActionError(RuntimeError):
    """An action could not confirm delivery."""


@dataclass(frozen=True)
class Notice:
    """What a notification is about, for a program that shows it in Wavescribe's place."""

    kind: str = "alert"  # "alert", "digest" or "test"
    alert_id: int | None = None
    severity: str | None = None
    rule: str | None = None


DIGEST = Notice("digest")


class Actions(Protocol):
    def notify(
        self, title: str, body: str, *, sound: str | None = None, notice: Notice | None = None
    ) -> str | None:
        """``sound``: None for none, one of Wavescribe's sounds (``sound.NAMES``), ``system``
        for the platform's own, or the name of one of the platform's sounds. Returns who showed
        it, ``app`` or ``server``, when that can be told (``alerts/notify.py``)."""
        ...

    def speak(self, voice: str, text: str) -> None: ...

    def speak_until(self, voice: str, text: str, stopped: Callable[[], bool]) -> bool:
        """As ``speak``, cut off as soon as ``stopped()``; False when it was."""
        ...

    def voices(self) -> set[str] | None:
        """Installed voice names, or None if unknown."""
        ...


class MacActions:
    shows = True  # a notification appears on the screen

    def notify(
        self, title: str, body: str, *, sound: str | None = None, notice: Notice | None = None
    ) -> str | None:
        own = sounds.wav(sound) if sound else None
        system = None if own is not None or not sound else sound
        if system == sounds.SYSTEM:
            system = mac.DEFAULT_SOUND
        try:
            mac.notify(title, body, system)
        except mac.CommandFailed as e:
            raise ActionError(str(e)) from e
        if own is not None:
            play(own)
        return None

    def speak(self, voice: str, text: str) -> None:
        try:
            mac.speak(voice, text)
        except mac.CommandFailed as e:
            raise ActionError(str(e)) from e

    def speak_until(self, voice: str, text: str, stopped: Callable[[], bool]) -> bool:
        try:
            return mac.speak_until(voice, text, stopped)
        except mac.CommandFailed as e:
            raise ActionError(str(e)) from e

    def voices(self) -> set[str] | None:
        return mac.voices()


class LogOnlyActions:
    """Portable fallback: notifications are logged; there is no speech."""

    shows = False  # written to the log: nothing appears on a screen

    def notify(
        self, title: str, body: str, *, sound: str | None = None, notice: Notice | None = None
    ) -> str | None:
        kind = notice.kind if notice is not None else "alert"
        log.warning("%s %s: %s", "ALERT" if kind == "alert" else "NOTE", title, body)
        return None

    def speak(self, voice: str, text: str) -> None:
        raise ActionError("no text-to-speech on this platform")

    def speak_until(self, voice: str, text: str, stopped: Callable[[], bool]) -> bool:
        raise ActionError("no text-to-speech on this platform")

    def voices(self) -> set[str] | None:
        return None


def play(path: Path) -> bool:
    """Plays a sound file to its end. A sound that can't be played (no player, no audio device)
    is logged and passed over: the notification is shown."""
    try:
        mac.play(path)
    except (OSError, subprocess.SubprocessError, mac.CommandFailed) as e:
        log.warning("the alert sound %s didn't play: %s", path.name, e)
        return False
    return True


def platform_actions() -> Actions:
    return MacActions() if mac.available() else LogOnlyActions()
