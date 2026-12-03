# SPDX-License-Identifier: Apache-2.0
"""What a digest is asked for: its kind, stations, window and reader's language (``Request``),
read from a request's JSON key by key (``parse_request``), each mistake refused in words that
say what to change (``RequestError``)."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wavescribe.refusal import Refusal

if TYPE_CHECKING:
    from wavescribe.config import Station
    from wavescribe.radio.bandplan import Exports
    from wavescribe.store import Store


KINDS = ("digest", "now")

DEFAULT_MINUTES = 60.0
NOW_MINUTES = 5.0
MAX_MINUTES = 24 * 60.0  # beyond a day, even two stages would read too thin a sample
MAX_NOW_MINUTES = 60.0
# For another machine: reading a long window costs this one the store's read lock for a while.
REMOTE_MINUTES = 6 * 60.0
MAX_LANGUAGE = 35  # a BCP-47 tag's length in practice

# A request's id, when the asker gives one: long enough that nobody else guesses it (a UUID).
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")

LANGUAGE_TAG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")  # BCP-47, loosely


class RequestError(Refusal):
    """A digest asked for in a way that can't be served; the message says what to change, and
    ``code`` names the refusals a program tells apart: ``bad_window`` (with ``max_minutes``),
    ``bad_until``, ``bad_id``, ``id_in_use`` and ``no_language`` (none asked for, and the home
    has none: nothing picks one for the reader)."""


@dataclass(frozen=True)
class Request:
    kind: str  # "digest" or "now"
    stations: tuple[str, ...]  # never empty
    since: float
    until: float
    language: str  # BCP-47, the reader's
    id: str = ""  # the request's, which the answer carries and cancel and kept take
    past: bool = False  # asked to end before the request was made: its times name the window

    @property
    def minutes(self) -> float:
        return (self.until - self.since) / 60


def _watch(station: Station) -> bool:
    """A watch: every channel of a band at once (radio/watch.py), not one station."""
    return station.sdr is not None and station.sdr.watch is not None


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value == value


def parse_request(  # noqa: C901 - a request's JSON read key by key, each with its own refusal
    body: Mapping[str, Any],
    store: Store,
    known: Mapping[str, Station],
    *,
    now: float,
    default_language: Callable[[], str | None],
    running: Callable[[], Collection[str]] | None = None,
    exports: Exports | None = None,
    remote: bool = False,
) -> Request:
    """A request from JSON: ``kind`` ("digest" or "now"), ``stations`` (by default those
    heard in the window, but a watch only when named: its lines are short, from many
    speakers on many channels), ``minutes`` or ``since`` (seconds since 1970), ``until``
    (seconds since 1970, for a digest of a window that ended before now: by default now),
    ``language``, and ``id``: the asker's for it, to cancel it by, else one is made. A
    station that ``exports`` hides is unknown, as it is everywhere else another machine
    looks. A ``remote`` request (another machine's) covers ``REMOTE_MINUTES`` at most.
    ``known``: the stations a digest may cover (``Digester.stations``); ``default_language``:
    the reader's when none is asked for; ``running``: the stations running, when known."""
    kind = body.get("kind") or "digest"
    if kind not in KINDS:
        raise RequestError("kind must be digest or now")
    request_id = body.get("id")
    if request_id is None:
        request_id = secrets.token_urlsafe(12)
    elif not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
        raise RequestError(
            "id is 8 to 64 letters, digits, - and _ that no other digest uses, such as a "
            "random UUID",
            "bad_id",
        )
    asked = body.get("stations")
    if asked is None:
        asked = []
    if not isinstance(asked, list) or not all(isinstance(s, str) for s in asked):
        raise RequestError('stations must be a list of station ids, e.g. ["example-fm"]')
    for sid in asked:
        if sid not in known:
            raise RequestError(f"unknown station {sid!r}")
    stations = list(dict.fromkeys(asked))
    if kind == "now":
        if len(stations) > 1:
            raise RequestError(
                "now is about one station: give one, or none for the station heard last"
            )
        if not stations:
            heard = {
                k: t for k, t in store.last_heard().items() if k in known and not _watch(known[k])
            }
            if not heard:
                raise RequestError("nothing has been heard yet")
            stations = [max(heard, key=lambda k: heard[k])]
    elif not stations:
        stations = [sid for sid, s in known.items() if not _watch(s)]
    if not stations:
        raise RequestError("there is no station to make a digest of")
    longest = MAX_NOW_MINUTES if kind == "now" else MAX_MINUTES
    longest = min(longest, REMOTE_MINUTES) if remote else longest
    who = "from another machine, " if remote else ""
    minutes, since, until = body.get("minutes"), body.get("since"), body.get("until")
    if minutes is not None and since is not None:
        raise RequestError("give minutes or since, not both")
    end = now
    if until is not None:
        if kind == "now":
            raise RequestError(
                "now is about the last few minutes: for a time that ended earlier, ask for a "
                "digest with until",
                "bad_until",
            )
        if not _number(until) or until > now:
            raise RequestError(
                "until must be a time that has passed, in seconds since 1970", "bad_until"
            )
        end = float(until)
    window = {"code": "bad_window", "max_minutes": longest}
    if since is not None:
        if not _number(since) or not end - longest * 60 <= since < end:
            raise RequestError(
                f"{who}since must be a time before until, {longest:g} minutes at most, in "
                "seconds since 1970"
                if until is not None
                else f"{who}since must be a time in the last {longest:g} minutes, in seconds "
                "since 1970",
                **window,
            )
    else:
        if minutes is None:
            minutes = NOW_MINUTES if kind == "now" else DEFAULT_MINUTES
        if not _number(minutes) or not 1 <= minutes <= longest:
            raise RequestError(f"{who}minutes must be a number from 1 to {longest:g}", **window)
        since = end - minutes * 60
    language = body.get("language") or default_language()
    if language is None:
        raise RequestError(
            f"{who}language is needed: no language has been chosen for this Wavescribe yet, "
            "so give one as a BCP-47 tag, e.g. fr or pt-BR",
            "no_language",
            field="language",
        )
    if (
        not isinstance(language, str)
        or len(language) > MAX_LANGUAGE
        or not LANGUAGE_TAG.fullmatch(language)
    ):
        raise RequestError("language must be a BCP-47 tag, e.g. en or pt-PT")
    if kind == "digest" and not asked:
        # Not every station set up is running: a digest names only those it is about.
        said = store.count(station_ids=stations, since=since, until=end, exports=exports)
        running_now = running() if running is not None else stations
        stations = (
            [sid for sid in stations if said.get(sid)]
            or [sid for sid in stations if sid in running_now]
            or stations
        )
    past = until is not None
    return Request(kind, tuple(stations), float(since), end, language, request_id, past)
