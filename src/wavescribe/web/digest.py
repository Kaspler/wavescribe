# SPDX-License-Identifier: Apache-2.0
"""Summaries (digests) over HTTP: why they can't be made in this run, as a sentence and a code
(``/api/state``, and the refusals of ``/api/v1``'s digest routes, web/v1/digests.py), and the
sentences those routes refuse with. ``wavescribe/digest`` makes them.

A digest spends the model as a question does, so it passes the gate a question does: from
another machine only with ``serve --allow-remote-ask``, and with the page's header or a token.
Another machine gets a digest of only what may leave this one, over a few hours at most, and
of the summaries kept only those whose every station and class may leave this one.

Refusals carry a ``code`` beside the sentence where a program needs one (wavescribe/refusal.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wavescribe.web.server import WebHub

PAST_LIMIT = 20  # summaries in a page of the list unless limit says

NO_STORE = "a digest needs the store (this run was started with --no-store)"
NO_LLM = (
    "summaries need the translation model, and none is running: download it under "
    "Settings → Languages on the Wavescribe machine"
)
NOT_SET_UP = "digests aren't set up in this run"
# Why digests are off, as a code beside the sentence in /api/state (digest_code), so the page
# needn't read the words; "remote_off" for another machine without --allow-remote-ask, and
# "unavailable" for a reason this list doesn't know.
CODES = {NO_STORE: "no_store", NO_LLM: "no_llm", NOT_SET_UP: "not_set_up"}
NO_SPEECH = "reading aloud isn't set up in this run"
NOT_KEPT = "no digest with this id is kept here: make it again"
NO_PAST = "no summary with this number is kept here; the list of summaries shows those that are"
NOT_MADE = (
    "no digest with this id is being made: it may have finished already, or the id is mistyped"
)
FINISHED = (
    "the digest was made already, so there is nothing to cancel: the request that asked "
    "for it has its answer"
)
# Which of the three a 404 ``not_found`` is (its ``missing`` field), for a program to tell apart:
# a summary kept, by its number; a digest just made, kept a while to be read aloud; one being made.
MISSING_SUMMARY, MISSING_KEPT, MISSING_MAKING = "summary", "kept", "making"


def unavailable(hub: WebHub) -> str | None:
    """Why digests can't be made in this run, or None when they can."""
    if hub.store is None:
        return NO_STORE
    if not hub.llm_available():
        return NO_LLM
    if hub.digester is None:
        return NOT_SET_UP
    return None


def digest_fields(reason: str | None) -> dict[str, str | None]:
    """``digest`` (why digests can't be had here, None when they can) and its ``digest_code``,
    as /api/state gives them."""
    from wavescribe.web.server import REMOTE_ASK_OFF

    codes = {**CODES, REMOTE_ASK_OFF: "remote_off"}
    return {
        "digest": reason,
        "digest_code": None if reason is None else codes.get(reason, "unavailable"),
    }
