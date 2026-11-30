# SPDX-License-Identifier: Apache-2.0
"""What a prompt for the assistant may hold, and when that was read (``Gate``).

Ask and digests choose the lines a prompt holds by ``Gate.exports``, then call the model
``under`` the gate. An outside model checks at each call that the gate still holds: that where
the assistant runs and what may go online haven't changed since (``Assistant.complete``). A
prompt made for a model on this Mac is never sent off it after a switch; it is answered by the
built-in model, or not at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from wavescribe.radio.bandplan import Exports


@dataclass(frozen=True)
class Gate:
    exports: Exports | None  # what a prompt may hold; None: all the built-in model may read
    epoch: int  # the assistant's count of changes to where it runs, when this was read


def exports_of(gate: Gate | Exports | None) -> Exports | None:
    """What a prompt may hold, from a ``Gate`` or (a test's) bare ``Exports``."""
    return gate.exports if isinstance(gate, Gate) else gate


def under(llm: Any, gate: Gate | Exports | None) -> Any:
    """The model to call with prompts made under ``gate``: an outside model carries it to each
    call; the built-in model needs nothing."""
    bind = getattr(llm, "under", None)
    return bind(gate) if callable(bind) else llm
