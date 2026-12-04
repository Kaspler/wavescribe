# SPDX-License-Identifier: Apache-2.0
"""The work the pipeline dropped, counted (``Drops``): since the start by stage and by why, per
station over the last ten minutes, and in the log once a minute, never once per item."""

from __future__ import annotations

import logging
import threading
from collections import Counter, deque
from typing import TYPE_CHECKING

from wavescribe.log import event
from wavescribe.translate.checks import FAILED

if TYPE_CHECKING:
    from wavescribe.clock import Clock

log = logging.getLogger("wavescribe.pipeline")  # its lines are the pipeline's, as before

DROP_WINDOW_S = 600.0  # drops are counted per station over the last ten minutes
DROP_LOG_S = 60.0  # and logged at most this often, with how many


class _Recent:
    """Counts per key over the last ``window_s``, in one-minute buckets: bounded memory."""

    def __init__(self, window_s: float = DROP_WINDOW_S, bucket_s: float = 60.0) -> None:
        self.window_s, self.bucket_s = window_s, bucket_s
        self._counts: dict[tuple, deque[list[float]]] = {}
        self._lock = threading.Lock()

    def add(self, key: tuple, now: float, n: int = 1) -> None:
        bucket = now // self.bucket_s
        keep = int(self.window_s // self.bucket_s) + 1
        with self._lock:
            rows = self._counts.setdefault(key, deque(maxlen=keep))
            if rows and rows[-1][0] == bucket:
                rows[-1][1] += n
            else:
                rows.append([bucket, n])

    def totals(self, now: float) -> dict[tuple, int]:
        oldest = (now - self.window_s) // self.bucket_s
        out: dict[tuple, int] = {}
        with self._lock:
            for key, rows in list(self._counts.items()):
                n = sum(int(c) for b, c in rows if b > oldest)
                if n:
                    out[key] = n
                elif not rows or rows[-1][0] <= oldest:
                    del self._counts[key]  # nothing recent: forget it
        return out


class Drops:
    """What was dropped. ``_drop_lock`` guards the totals, the counts by why and what waits to be
    logged; the per-station counts (``_Recent``) keep their own lock. It starts no thread: the
    pipeline's threads count, and its run loop logs (``log``)."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._dropped = {"asr": 0, "mt": 0, "rules": 0, "filter": 0}  # since the start
        self._dropped_why: Counter[tuple[str, str]] = Counter()  # (stage, why) since the start
        self._recent_drops = _Recent()  # (stage, why, station) over DROP_WINDOW_S
        self._drop_lock = threading.Lock()
        self._unlogged: Counter[tuple[str, str, str]] = Counter()  # drops since the last log
        self._drops_logged_at = float("-inf")

    def drop(self, stage: str, station_id: str | None, why: str) -> None:
        """Count work that was dropped: in the totals, per station over the last ten minutes,
        and in the log once a minute (``log``), never once per item."""
        now = self._clock.wall()
        with self._drop_lock:
            self._dropped[stage] = self._dropped.get(stage, 0) + 1
            self._dropped_why[stage, why] += 1
            if why != "failed":  # a model that raised has logged it already
                self._unlogged[stage, why, station_id or "-"] += 1
        if station_id is not None:
            self._recent_drops.add((stage, why, station_id), now)
        self.log()

    def log(self, force: bool = False) -> None:
        """One warning per stage and reason for the drops since the last one, at most every
        ``DROP_LOG_S``: the first drop after a quiet spell is logged at once."""
        now = self._clock.monotonic()
        with self._drop_lock:
            if not self._unlogged or (not force and now - self._drops_logged_at < DROP_LOG_S):
                return
            pending, self._unlogged = self._unlogged, Counter()
            self._drops_logged_at = now
        grouped: dict[tuple[str, str], Counter[str]] = {}
        for (stage, why, sid), n in pending.items():
            grouped.setdefault((stage, why), Counter())[sid] += n
        for (stage, why), per in grouped.items():
            event(
                log,
                "drop",
                level=logging.WARNING,
                stage=stage,
                why=why,
                n=sum(per.values()),
                stations=",".join(f"{s}:{n}" for s, n in per.items()),
                next_log_in_s=DROP_LOG_S,
            )

    def why_view(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        with self._drop_lock:
            for (stage, why), n in sorted(self._dropped_why.items()):
                out.setdefault(stage, {})[why] = n
        return out

    def totals(self) -> dict[str, int]:
        """The drops since the start, by stage."""
        return dict(self._dropped)

    def recent(self, now: float) -> dict[tuple, int]:
        """The drops over the last ``DROP_WINDOW_S``, by (stage, why, station)."""
        return self._recent_drops.totals(now)

    def filtered(self) -> None:
        """A transcript the checks dropped: in the totals only."""
        with self._drop_lock:
            self._dropped["filter"] += 1

    def failed_translation(self) -> None:
        """A translation the model raised on, logged already: in the totals and by why only."""
        with self._drop_lock:
            self._dropped["mt"] += 1
            self._dropped_why["mt", FAILED] += 1
