# SPDX-License-Identifier: Apache-2.0
"""The jobs a person switched off knowingly in the first run ("not now"), kept as
``[setup] declined`` in the settings.

Read and written from the settings alone, in one place, so the first run's own switch, choosing
where the assistant runs and the command line all keep the same list. It touches only what the
first run's page and Ready say, and the order of downloads, never what runs.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from wavescribe.log import event
from wavescribe.settings import Settings

log = logging.getLogger(__name__)

# The jobs a person may decline; the speech models never.
DECLINABLE = ("translation", "rules_in_words", "summaries")

# The jobs the assistant does (outside/): they may also run in a model program the person runs,
# or online (docs/MODELS.md, "Run a job somewhere else").
ASSISTANT_JOBS = ("rules_in_words", "summaries")


def jobs(settings: Settings) -> list[str]:
    """The jobs declined, in ``DECLINABLE``'s order."""
    raw = (settings.get("setup") or {}).get("declined")
    return [j for j in DECLINABLE if isinstance(raw, list) and j in raw]


def decline(settings: Settings, those: Iterable[str], value: bool) -> list[str]:
    """Each of ``those`` declined (``value`` true) or wanted again. The list is worked out inside
    the settings update, from what is kept at that moment, so two changes at once both stick.
    Gives the jobs whose state it changed."""
    changing = set(those)

    def mutate(d: dict[str, Any]) -> list[str]:
        table = d.setdefault("setup", {})
        raw = table.get("declined")
        was = [j for j in DECLINABLE if isinstance(raw, list) and j in raw]
        now = [j for j in DECLINABLE if (value if j in changing else j in was)]
        if now:
            table["declined"] = now
        else:
            table.pop("declined", None)
        return [j for j in DECLINABLE if (j in was) != (j in now)]

    return settings.update(mutate)


def want_again(settings: Settings, those: Iterable[str], by: str) -> None:
    """Take ``those`` back from the jobs declined: the person switched them on another way than
    the first run's own switch (``by``, for the log), so Ready no longer says they are switched
    off by them. Nothing is written when none of them was declined. Only the settings are used,
    so the command line can do it on the home's files when no Wavescribe runs."""
    wanted = set(those)
    if not wanted & set(jobs(settings)):
        return
    for job in decline(settings, wanted, False):
        event(log, "setup_declined", job=job, declined=False, by=by)
