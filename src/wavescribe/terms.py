# SPDX-License-Identifier: Apache-2.0
"""The terms of use: the text, the person's acceptance of it, and the gate.

The text is ``docs/TERMS.md``, packaged like the guides (``guides.GUIDES``, id ``terms``), with a
version line ("Version 1 · 29 November 2026"). What was accepted is kept on this computer only,
in ``config/ui.toml``: ``[setup.terms]`` ``version``, ``sha256`` (of the text as it was shown),
``accepted_at``, ``via`` (``page``, ``cli``, ``env`` or ``api``) and, through the API, the
``token`` id. Accepting is its own explicit act (``accept``), logged, and never a side effect of
anything else: skipping the first run accepts nothing. It is refused unless the version and the
hash are those of the text here now, so nobody accepts a text they weren't shown. A changed text
(another hash) is no longer accepted; the older acceptance is still said (``accepted_previous``).
``WAVESCRIBE_ACCEPT_TERMS=1`` accepts the current text for an unattended install (``via`` env).

The gate (``terms_needed``) answers for an action, until the text is accepted: nothing receives,
downloads, processes, sends or goes online. ``receiver`` opens a receiver (a station on one, a
scan, a look around, the ear, the hand tuner, a receiver's waterfall); ``station`` starts a
station that writes down what it hears, or takes what another Wavescribe pushes; ``listen``
plays a station without writing, or reaches a stream or another Wavescribe to see what it
offers; ``download`` fetches a model, a guide video, the station directory, a model catalogue's
search or a playlist from its address; ``assistant`` asks a question, writes a summary, suggests
rule words or translates stored lines afterwards; ``send`` lets something leave this computer (a
feed token answered with what was said, a webhook, a push, a mesh message, an alert an earlier
run left in the outbox). ``GATED`` says which it covers, and ``ENFORCED`` switches it on.

Before any version was accepted, only what stays on this computer runs: serve and the page,
the guides and these terms, ``doctor``, the settings and the first-run steps, the station
directory as last saved on this computer, the list of models, and finding the receivers that are
plugged in (without opening them). Nothing goes online: the page and these terms come from this
computer.

What is already running carries on when the text changes (``carrying_on``): a 24/7 listener
doesn't stop for a new text, and serve, restarted, resumes what was running when an older version
was accepted; new starts wait for the new text to be accepted.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wavescribe.home import SETTINGS_PATH  # where the record is read when no settings are bound
from wavescribe.log import event
from wavescribe.refusal import Refusal

if TYPE_CHECKING:
    from wavescribe.settings import Settings

log = logging.getLogger(__name__)

GUIDE_ID = "terms"
# What the gate covers: one line to widen or narrow it.
GATED = frozenset({"receiver", "station", "listen", "download", "assistant", "send"})
# The switch. Off, the gate never refuses.
ENFORCED = True
ENV = "WAVESCRIBE_ACCEPT_TERMS"  # "1": accept the current text, for an unattended install
VIA = ("page", "cli", "env", "api")
# "Version 1 · 29 November 2026" (or "Version: 1"): the version is the first word after it.
VERSION_LINE = re.compile(r"^Version:?[ \t]+([^\s·]+)", re.MULTILINE)
HEADING = "Before you start"
CHANGED_HEADING = "The terms of use have changed"
# The three lines the first-run screen and the Terminal show above the full text.
SUMMARY = (
    "Wavescribe runs on your computer. It is free and open source, comes with no warranty, and "
    "its developer receives nothing from your copy.",
    "What you receive, keep, share and connect is your choice and your responsibility, under the "
    "law where you are and the licences of the models you download.",
    "Transcripts, translations, answers and alerts are made by machine and can be wrong, late or "
    "missing: never rely on Wavescribe where life, health or property is at stake.",
)
QUESTION = "Have you read the terms of use, and do you accept them?"
# Said while a newer text waits, here and on the page (frontend/src/terms/words.ts carriesOn).
KEEP_RUNNING = "Stations that are already running keep running."
# For a version after the first: one line per change of substance, shown above the summary
# when an older version was accepted ("1" has none). Each is said, since the person is asked to
# accept them all; wording alone that changes nothing asked of them needs no line.
WHAT_CHANGED: dict[str, tuple[str, ...]] = {
    "2": (
        "What Wavescribe keeps of broadcasts is for your own and your household's use where the "
        "law where you are allows it, and work use can need the broadcaster's permission.",
        "If you hear something not meant for you, don't share it or use it, where version 1 said "
        "don't keep it or pass it on.",
        "The terms say what Wavescribe keeps by default: the words of aircraft and ship radio for "
        "3 days and of amateur radio for 7, none of private radio, and no words of digital radio, "
        "which it doesn't decode.",
        "What Wavescribe keeps of other people's words can fall under privacy law, most of all if "
        "you publish it or share it widely, where version 1 named only publishing or sharing "
        "widely.",
        "What the limits of liability leave out is now one general sentence: any liability that "
        "the law doesn't allow to be limited.",
    ),
}


class TermsNeeded(Refusal):
    """An action that waits for the terms of use to be accepted (code ``terms``)."""


class TermsError(Refusal):
    """An acceptance that can't be recorded; ``code`` names it."""


@dataclass(frozen=True)
class Text:
    version: str
    sha256: str
    title: str
    markdown: str
    sections: list[dict[str, Any]]


def current() -> Text | None:
    """The text on this Mac now, or None where this install has none."""
    from wavescribe import guides

    g = guides.read(GUIDE_ID)
    if g is None:
        return None
    found = VERSION_LINE.search(g["markdown"])
    version = found.group(1) if found else "unversioned"
    digest = hashlib.sha256(g["markdown"].encode("utf-8")).hexdigest()
    return Text(version, digest, g["title"], g["markdown"], g["sections"])


_bound: Settings | None = None


def bind(settings: Settings | None) -> None:
    """The settings serve keeps (``App``): the gate reads the record there, as it changes."""
    global _bound
    _bound = settings


def record(settings: Settings | None = None) -> dict[str, Any] | None:
    """What was accepted: ``{version, sha256, accepted_at, via, token}``, or None."""
    source = settings or _bound
    if source is not None:
        raw = (source.get("setup") or {}).get("terms")
    else:
        try:
            raw = (tomllib.loads(SETTINGS_PATH.read_text("utf-8")).get("setup") or {}).get("terms")
        except (OSError, tomllib.TOMLDecodeError):
            raw = None
    if not isinstance(raw, dict) or not isinstance(raw.get("sha256"), str):
        return None
    return {
        "version": str(raw.get("version", "")),
        "sha256": raw["sha256"],
        "accepted_at": raw.get("accepted_at"),
        "via": raw.get("via"),
        "token": raw.get("token"),
    }


def state(settings: Settings | None = None) -> dict[str, Any]:
    """``accepted`` (the text on this Mac now), ``changed`` (an older text was accepted, not
    this one), ``accepted_at`` and ``accepted_previous`` (``{version, at}`` of that older one),
    ``required`` (whether the gate is on) and ``gates`` (what it covers when on)."""
    text = current()
    rec = record(settings)
    accepted = bool(text and rec and rec["sha256"] == text.sha256)
    previous = None
    if rec and not accepted:
        previous = {"version": rec["version"], "at": rec["accepted_at"]}
    return {
        "accepted": accepted,
        "changed": previous is not None,
        "accepted_at": rec["accepted_at"] if accepted and rec else None,
        "via": rec["via"] if accepted and rec else None,
        "accepted_previous": previous,
        "required": ENFORCED,
        "gates": sorted(GATED) if ENFORCED else [],
    }


def view(settings: Settings | None = None) -> dict[str, Any]:
    """The text and its state (``GET /api/v1/terms``), with the heading, the three
    lines and the question the first-run screen and the Terminal show above the text."""
    text = current()
    st = state(settings)
    if text is None:
        return {"available": False, **st}
    return {
        "available": True,
        "version": text.version,
        "sha256": text.sha256,
        "title": text.title,
        "markdown": text.markdown,
        "sections": text.sections,
        "heading": CHANGED_HEADING if st["changed"] else HEADING,
        "what_changed": list(WHAT_CHANGED.get(text.version, ())) if st["changed"] else None,
        "summary": list(SUMMARY),
        "question": QUESTION,
        **st,
    }


def accept(
    settings: Settings, version: object, sha256: object, *, via: str, token: str | None = None
) -> dict[str, Any]:
    """Record that the person accepts the text they were shown: refused (``terms_changed``)
    unless ``version`` and ``sha256`` are the current text's. ``via`` says where (``page``,
    ``cli``, ``env``, ``api``) and ``token`` which API token, kept with the record and logged."""
    text = current()
    if text is None:
        raise TermsError(
            "This install has no terms of use to accept: install Wavescribe again.", "no_terms"
        )
    if not isinstance(version, str) or not isinstance(sha256, str):
        raise TermsError(
            "Say the version and the sha256 of the text you accept, as "
            "GET /api/v1/terms gives them.",
            "bad_body",
        )
    if version != text.version or sha256.lower() != text.sha256:
        raise TermsError(
            "That isn't the text on this Mac now: read it again, then accept the version it shows.",
            "terms_changed",
            version=text.version,
            sha256=text.sha256,
        )
    at = int(time.time())

    kept: dict[str, Any] = {
        "version": text.version,
        "sha256": text.sha256,
        "accepted_at": at,
        "via": via if via in VIA else "api",
    }
    if token:
        kept["token"] = token

    def mutate(d: dict[str, Any]) -> None:
        d.setdefault("setup", {})["terms"] = kept

    settings.update(mutate)
    event(
        log,
        "terms_accepted",
        version=text.version,
        sha256=text.sha256,
        via=kept["via"],
        token=token,
    )
    return view(settings)


def env_accepts() -> bool:
    return os.environ.get(ENV, "").strip() == "1"


def accept_from_env(settings: Settings) -> bool:
    """With ``WAVESCRIBE_ACCEPT_TERMS=1``, accept the current text (``via`` env) when the gate is
    on and it isn't accepted yet. Whether it was accepted here."""
    if not (ENFORCED and env_accepts()):
        return False
    text = current()
    if text is None or state(settings)["accepted"]:
        return False
    accept(settings, text.version, text.sha256, via="env")
    return True


def needed_words(rec: dict[str, Any] | None = None, text: Text | None = None) -> str:
    """What to do while the terms aren't accepted, as a Terminal and an agent read it."""
    from wavescribe.invocation import typed

    text = text or current()
    version = text.version if text else "1"
    how = (
        f'Read them with "{typed("terms")}", then accept them with '
        f'"{typed(f"terms accept --version {version}")}" or by setting {ENV}=1.'
    )
    if rec is not None:
        return (
            f"Wavescribe's terms of use have changed since you accepted version "
            f"{rec['version']}. {how} {KEEP_RUNNING}"
        )
    return f"Wavescribe's terms of use haven't been accepted yet. {how}"


def terms_needed(
    action: str, *, carrying_on: bool = False, settings: Settings | None = None
) -> TermsNeeded | None:
    """The refusal for ``action`` while the terms of use aren't accepted, or None.
    ``carrying_on``: what was running already, or resumes after a restart, which an older
    accepted version still covers."""
    if not ENFORCED or action not in GATED:
        return None
    text = current()
    rec = record(settings)
    if text is not None and rec is not None and rec["sha256"] == text.sha256:
        return None
    if carrying_on and rec is not None:
        return None
    return TermsNeeded(needed_words(rec, text), "terms")


def check(action: str, *, carrying_on: bool = False, settings: Settings | None = None) -> None:
    """``terms_needed``, raised."""
    refusal = terms_needed(action, carrying_on=carrying_on, settings=settings)
    if refusal is not None:
        raise refusal
