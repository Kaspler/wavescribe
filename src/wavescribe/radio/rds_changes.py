# SPDX-License-Identifier: Apache-2.0
"""What the running FM stations' RDS said, as it changed: the name, the programme type, the
traffic flags, radiotext and its RadioText Plus tags, and the rest of ``dsp.rds.RdsInfo``.

Only a field the station's decoder has confirmed (it is in the reading's ``seen``) counts, so
a decoder starting again after a retune or a gap, which knows nothing yet, records nothing. The
clock time isn't followed: it changes every minute. Kept in memory, the last ``KEPT`` changes
of all stations, and gone when Wavescribe stops. Radiotext, the programme type name and
RadioText Plus are the station's own text: anyone on the air can put any words there.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

KEPT = 2000
FOLLOWED = ("pi", "ps", "pty", "ptyn", "tp", "ta", "ms", "stereo", "ecc", "af", "rt", "rt_plus")


class RdsChanges:
    def __init__(self, kept: int = KEPT, clock: Callable[[], float] = time.time) -> None:
        self._changes: deque[dict[str, Any]] = deque(maxlen=kept)
        self._last: dict[str, dict[str, Any]] = {}
        self._next = 1
        self._clock = clock
        self._lock = threading.Lock()

    def observe(self, station: str, rds: dict[str, Any] | None) -> dict[str, Any] | None:
        """A station's latest RDS reading (``RdsInfo.to_dict``): the change it makes, if any,
        as ``{id, station, time, changed: {field: new value}}`` (``pty`` with ``pty_name``)."""
        if not rds:
            return None
        seen = rds.get("seen") or {}
        with self._lock:
            last = self._last.setdefault(station, {})
            changed = {k: rds.get(k) for k in FOLLOWED if k in seen and rds.get(k) != last.get(k)}
            if not changed:
                return None
            last.update(changed)
            if "pty" in changed:
                changed["pty_name"] = rds.get("pty_name")
            entry = {
                "id": self._next,
                "station": station,
                "time": round(self._clock(), 1),
                "changed": changed,
            }
            self._next += 1
            self._changes.append(entry)
            return entry

    def since(
        self, after: int = 0, stations: set[str] | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """The changes after the one numbered ``after``, oldest first, of ``stations`` (None:
        all), at most ``limit``."""
        with self._lock:
            found = [c for c in self._changes if c["id"] > after]
        if stations is not None:
            found = [c for c in found if c["station"] in stations]
        return found[:limit]

    @property
    def latest(self) -> int:
        """The number of the latest change, 0 before any: where a reader that wants only what
        comes next starts."""
        with self._lock:
            return self._next - 1
