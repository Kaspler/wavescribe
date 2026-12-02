# SPDX-License-Identifier: Apache-2.0
"""A request that failed in a way nobody expected: a programming error (``KeyError``,
``AttributeError``, ``TypeError``…), not a refusal. It is answered 500 with a plain sentence and
the code ``internal``, never as a bad request with Python's text, and its cause goes to the log.
Both routers (``/api/manage``, ``/api/v1``) and the rest of the server decide it here, alike,
and so does a call to one of the agent tools (agent/mcp.py), answered with the same sentence and
code.

Each is logged by its route as declared, never by the request's own path or query, which can
carry a frequency."""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

CODE = "internal"
SENTENCE = (
    "Something went wrong in Wavescribe while answering this; its log has the cause. Try again."
)
# Writing to a client that hung up or stopped reading: its doing, nothing wrong here.
GONE = (ConnectionError, TimeoutError)


def answer(e: Exception, method: str, route: str) -> tuple[int, dict[str, Any]]:
    """What a request that raised ``e`` before its answer began is answered with: 500 and the
    sentence. ``e`` goes to the log with its traceback."""
    log.error("request_failed", exc_info=e, extra={"fields": _fields(e, method, route)})
    return 500, {"error": SENTENCE, "code": CODE}


def cut_short(e: Exception, method: str, route: str) -> None:
    """A request whose answer had begun (a stream, or the reply being written) raised ``e``: it
    can only be cut short. A hang-up is the client's; anything else goes to the log as above."""
    if isinstance(e, GONE):
        log.debug("request_gone", extra={"fields": _fields(e, method, route)})
    else:
        log.error("request_failed", exc_info=e, extra={"fields": _fields(e, method, route)})


def tool_failed(e: Exception, tool: str) -> dict[str, Any]:
    """What a call to the agent tool ``tool`` that raised ``e`` gives the agent: the sentence
    and the code, never Python's text. ``e`` goes to the log with its traceback."""
    log.error(
        "tool_failed", exc_info=e, extra={"fields": {"tool": tool, "error": type(e).__name__}}
    )
    return {"error": SENTENCE, "code": CODE}


def _fields(e: Exception, method: str, route: str) -> dict[str, str]:
    return {"method": method, "route": route, "error": type(e).__name__}
