# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: a station's stored lines translated afterwards, on request
(``translate/later.py``), as the page and ``wavescribe stations translate`` ask for it: the
requests, starting one, stopping one. It runs behind live work, and waits for the terms of use
as a question does (``assistant``)."""

from __future__ import annotations

from typing import Any

from wavescribe.web.v1.table import Call, arr, i, n, no_station, nullable, obj, route, s

JOB_ID = {"type": "string", "pattern": "^[0-9a-f]{8}$"}
REQUEST = obj(
    ["id", "station", "state", "total", "done", "message"],
    id=s("the request's id, to stop it"),
    station=s(),
    languages=arr(s()),
    since=n("seconds since 1970"),
    until=n("seconds since 1970"),
    state=s("queued, held (live translation goes first), translating, done, cancelled or failed"),
    total=i("lines to translate"),
    done=i("lines translated"),
    failed=i(),
    gone=i("lines deleted meanwhile"),
    found=i(),
    skipped=i(),
    translated=arr(i(), description="the ids of the lines translated"),
    created_at=n(),
    ended_at=nullable(n()),
    message=s("how it stands, in a sentence"),
)
EXAMPLE = {
    "id": "3fa9c1d2",
    "station": "news",
    "languages": ["en"],
    "since": 1764313600.0,
    "until": 1764400000.0,
    "state": "held",
    "total": 120,
    "done": 40,
    "failed": 0,
    "gone": 0,
    "found": 120,
    "skipped": 0,
    "translated": [],
    "created_at": 1764400000.0,
    "ended_at": None,
    "message": "Waiting: this Mac is catching up with live translation first",
}


@route(
    "GET",
    "/translate-later",
    name="list_later_translations",
    scope="read",
    tag="translation",
    covers=("GET /translate-later",),
    summary="The requests to translate stored lines afterwards: those not finished, and "
    "those finished in the last ten minutes, oldest first",
    response=obj(["requests"], requests=arr(REQUEST)),
    example={"requests": [EXAMPLE]},
)
def _list(call: Call) -> Any:
    return {"requests": call.app.later.view()}


@route(
    "POST",
    "/stations/{id}/translate-later",
    name="translate_later",
    gate="assistant",
    scope="control",
    tag="translation",
    covers=("POST /stations/{id}/translate-later",),
    summary="Translate a station's stored lines that have no translation, behind live work",
    body=obj(
        (),
        additional=False,
        since=n("seconds since 1970 (the last 24 hours by default)"),
        until=n("seconds since 1970 (now by default)"),
        limit=i("lines, the newest first (500)", minimum=1, maximum=500),
    ),
    response=obj(["request"], request=REQUEST),
    example={"request": EXAMPLE},
    refusals=(
        "not_found",
        "no_store",
        "nothing_untranslated",
        "no_languages",
        "no_translator",
        "too_many",
        "bad_range",
        "bad_limit",
    ),
)
def _start(call: Call) -> Any:
    """Into the station's translation languages. Refused when nothing in that stretch lacks a
    translation (``nothing_untranslated``), the station translates into nothing
    (``no_languages``), no translator is set up (``no_translator``) or too many requests wait
    (``too_many``)."""
    sid = call.path["id"]
    if sid not in {st.id for st in call.app.config.stations}:
        raise no_station(sid)
    return {"request": call.app.translate_later(sid, call.body or {})}


@route(
    "DELETE",
    "/translate-later/{id}",
    name="cancel_later_translation",
    scope="control",
    tag="translation",
    covers=("DELETE /translate-later/{id}",),
    path_params={"id": JOB_ID},
    summary="Stop a request to translate later: the line under way finishes, no other starts",
    response=obj(["request"], request=REQUEST),
    example={"request": {**EXAMPLE, "state": "cancelled"}},
    refusals=("not_found",),
)
def _cancel(call: Call) -> Any:
    return {"request": call.app.cancel_later(call.path["id"])}
