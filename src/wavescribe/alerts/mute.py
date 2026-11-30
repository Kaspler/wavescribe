# SPDX-License-Identifier: Apache-2.0
"""Muting a rule for a while: its alerts are still made and kept, marked ``muted``, but none is
announced: no notification, sound, voice, push or mesh message while the mute lasts.

A mute is kept in ``config/ui.toml`` (``[alerts.muted]``: rule id = the second it ends, or
``true`` until it is switched back on), so it outlives a restart, and it ends by itself: a mute
whose time has passed is simply no longer read, and is dropped from the file at the next change.
A timed mute that ends further off than any choice can reach was set before the clock went back
(by hand, or corrected): it has ended, so the rule's alerts are announced again rather than
staying silent for as long as the clock moved.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

# What a mute may be asked for: an hour, until the next morning, or until switched back on.
CHOICES = ("hour", "tomorrow", "until_unmuted")
HOUR_S = 3600
MORNING_HOUR = 7  # "tomorrow" ends at the next 07:00, local time
# The furthest off a timed mute can end: "tomorrow" asked just after 07:00, on the night the
# clocks go back an hour, plus a minute for small corrections of the clock.
LONGEST_S = 25 * HOUR_S + 60


def mute_until(choice: str, now: float) -> float | None:
    """When a mute asked for at ``now`` ends: a time, or None for "until switched back on".
    "tomorrow" is the next 07:00 on this Mac's clock (a mute set at 01:00 ends at 07:00 the
    same day), counted in local time across a daylight-saving change."""
    if choice == "hour":
        return now + HOUR_S
    if choice == "tomorrow":
        here = dt.datetime.fromtimestamp(now)  # naive local time
        morning = here.replace(hour=MORNING_HOUR, minute=0, second=0, microsecond=0)
        if morning <= here:
            morning += dt.timedelta(days=1)
        return morning.timestamp()  # a naive datetime is read as local time
    if choice == "until_unmuted":
        return None
    raise ValueError(f"a mute is one of {', '.join(CHOICES)}, not {choice!r}")


def saved(until: float | None) -> int | bool:
    """A mute as ``config/ui.toml`` keeps it: the whole second it ends, or true."""
    return True if until is None else int(-(-until // 1))


def read_saved(raw: Any, now: float) -> dict[str, float | None]:
    """The mutes still in force from ``[alerts.muted]``: rule id -> when it ends (None: until
    switched back on). Ended ones and values that aren't a mute are left out."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, float | None] = {}
    for rule_id, value in raw.items():
        if value is True:
            out[str(rule_id)] = None
        elif (
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and _in_force(float(value), now)
        ):
            out[str(rule_id)] = float(value)
    return out


def is_muted(mutes: Mapping[str, float | None], rule_id: str, now: float) -> bool:
    if rule_id not in mutes:
        return False
    until = mutes[rule_id]
    return until is None or _in_force(until, now)


def _in_force(until: float, now: float) -> bool:
    return now < until <= now + LONGEST_S
