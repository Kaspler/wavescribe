# SPDX-License-Identifier: Apache-2.0
"""The sound a notification plays: Wavescribe's own, the system's, or none.

The ``sound`` setting chooses a family (``CHOICES``). High and critical alerts get that family's
sound for their severity, ``"system"`` (the platform's own notification sound) or none; medium
and below are always silent, and so are digests. The sounds are WAV files in ``sounds/``,
made from formulas by ``scripts/make_alert_sounds.py``, with a CAF copy of each (the same
samples in Apple's Core Audio Format) for a Mac app to give its notifications.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

CHOICES = ("valve", "wood", "system", "none")
DEFAULT = "valve"
SYSTEM = "system"  # the platform's own notification sound
NAMES = ("valve-high", "valve-critical", "wood-high", "wood-critical")
# What a notification's ``sound`` may be, besides None, when a program shows it in Wavescribe's
# place (docs/FEED.md, "Notifications through another program").
EVENT_SOUNDS = (SYSTEM, *NAMES)
LOUD = ("high", "critical")  # the severities a sound marks


def for_severity(choice: str, severity: str | None, system: str = SYSTEM) -> str | None:
    """The sound an alert of ``severity`` plays under the setting ``choice``: a name from
    ``NAMES``, ``system`` (or the system sound's own name, when one was set), or None."""
    if severity not in LOUD or choice == "none":
        return None
    if choice == SYSTEM:
        return system or SYSTEM
    family = choice if choice in CHOICES else DEFAULT
    return f"{family}-{severity}"


def on_the_wire(sound: str | None) -> str | None:
    """``sound`` as a notification event names it: one of ``EVENT_SOUNDS`` or None. A system
    sound named by hand ("Ping") is ``system``: the program showing it has its own."""
    if not sound:
        return None
    return sound if sound in EVENT_SOUNDS else SYSTEM


def wav(name: str) -> Path | None:
    """The file of one of Wavescribe's sounds, or None for any other name."""
    return _file(name, "wav")


def caf(name: str) -> Path | None:
    """The same sound in Apple's Core Audio Format, or None for any other name."""
    return _file(name, "caf")


def _file(name: str, kind: str) -> Path | None:
    if name not in NAMES:
        return None
    found = resources.files("wavescribe.alerts").joinpath("sounds", f"{name}.{kind}")
    return Path(str(found)) if found.is_file() else None
