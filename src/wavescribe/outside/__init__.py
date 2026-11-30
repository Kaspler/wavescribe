# SPDX-License-Identifier: Apache-2.0
"""Where a job's model runs: built in (the default), a model program the person already has (on
this Mac, or on another computer at an address they give), or an online service with their own
key (docs/MODELS.md, "Run a job somewhere else").

Every outside source speaks the common chat request format that model programs and most online
services share (``client.py``); a small table says how each known program differs
(``programs.toml``). Nothing outside is ever managed: models are listed through the program's
own API, never pulled, created, pushed, deleted or read from its files, and every outside model
is "not tested by Wavescribe".

Jobs (``JOBS``): the assistant (questions, digests, LLM rules and checks, rule suggestions).
Translation and speech come later, through the same client.

What may be sent: a program on this Mac that runs the model here gets what the built-in model
gets. Anything else (another computer, the person's own included; an online service; a model
the program runs elsewhere) gets only what ``radio.bandplan.online_exports`` lets go: broadcast
stations, other kinds of radio only where the person allowed them, private and digital radio
never (``assistant.py`` applies it where each prompt is built, and again at each call:
``gate.py``).
"""

from __future__ import annotations

JOBS = ("assistant",)
SOURCES = ("built_in", "program", "online")
