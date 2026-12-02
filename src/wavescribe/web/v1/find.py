# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: finding internet stations, as the page's *Add a station* does: checking an
address, reading a playlist, the station catalogue, another Wavescribe's stations, and hearing
an address before keeping it. Each does what the page's route does, with the same code.

What fetches an address the request gives (a check, a playlist, another Wavescribe, a trial,
the catalogue online) needs ``control``, as adding a station does: Wavescribe fetches it from
its own network."""

from __future__ import annotations

from typing import Any

from wavescribe.web import api
from wavescribe.web.v1.table import STARTS, Call, Param, arr, b, nullable, obj, route, s

URL = s("http:// or https://", maxLength=2000)
TRIAL_ID = {"type": "string", "pattern": "^trial\\.[0-9a-f]{8}$"}
LOOSE = "as the page shows it; its fields can change with the page"
TRIAL = obj(
    ["id", "state"],
    id=s(),
    url=s(),
    name=nullable(s()),
    state=s(),
    stopped=nullable(s()),
    error=nullable(s()),
    audio_url=s(),
    written=b(),
)
TRIAL_EXAMPLE = {
    "id": "trial.0a1b2c3d",
    "url": "https://example.org/talk.mp3",
    "name": "Talk",
    "state": "playing",
    "stopped": None,
    "error": None,
    "audio_url": "/audio/trial.0a1b2c3d.pcm",
    "written": False,
}


@route(
    "POST",
    "/probe",
    name="check_address",
    scope="control",
    tag="find",
    covers=("POST /probe",),
    summary="Check an internet address: what it carries, and with detect its language",
    body=obj(
        ["url"],
        additional=False,
        url=URL,
        detect=b("listen 20 s and name the language spoken (slower)"),
    ),
    response=obj(description=f"what the address carries, {LOOSE}"),
    example={"url": "https://example.org/talk.mp3", "ok": True},
    refusals=STARTS,
)
def _probe(call: Call) -> Any:
    return api._probe(call.app, {}, {}, call.body)


@route(
    "POST",
    "/remote/probe",
    name="list_remote_stations",
    scope="control",
    tag="find",
    covers=("POST /remote/probe",),
    summary="Another Wavescribe's stations, to add one of them",
    body=obj(
        ["url"],
        additional=False,
        url=URL,
        token=nullable(s("a read token of that Wavescribe, if it asks for one")),
    ),
    response=obj(description=f"its name and stations, {LOOSE}"),
    example={"node": {"name": "cabin"}, "stations": []},
    refusals=STARTS,
)
def _remote_probe(call: Call) -> Any:
    return api._remote_probe(call.app, {}, {}, call.body)


@route(
    "POST",
    "/playlist",
    name="read_playlist",
    scope="control",
    tag="find",
    covers=("POST /playlist",),
    summary="The addresses in a playlist (M3U or PLS)",
    body=obj(
        (),
        additional=False,
        text=nullable(s("the playlist itself", maxLength=12000)),
        url=nullable(URL),
    ),
    response=obj(["entries"], entries=arr(obj())),
    example={"entries": [{"name": "Talk", "url": "https://example.org/talk.mp3"}]},
    refusals=STARTS,
)
def _playlist(call: Call) -> Any:
    return api._playlist(call.app, {}, {}, call.body)


@route(
    "GET",
    "/catalog/stations",
    name="search_station_catalog",
    scope="read",
    tag="find",
    covers=("GET /catalog/stations",),
    summary="Search the station catalogue kept here (online: the directory online)",
    params=(
        Param("q", s(maxLength=200), "words to look for"),
        Param("language", s(maxLength=40), "a language, as BCP-47"),
        Param("country", s(maxLength=2), "a country, as two letters"),
        Param("online", b(), "search the online directory (needs control)"),
    ),
    response=obj(description=f"the stations found, {LOOSE}"),
    example={"results": [], "source": "local"},
    refusals=STARTS,
)
def _catalog_stations(call: Call) -> Any:
    from wavescribe import admin

    q = call.query
    online = bool(q.get("online"))
    if online:
        call.needs("control", "searching online")
    return admin.station_catalog(
        q.get("q", ""), q.get("language") or None, q.get("country") or None, online
    )


@route(
    "POST",
    "/catalog/stations/refresh",
    name="refresh_station_catalog",
    scope="control",
    tag="find",
    covers=("POST /catalog/stations/refresh",),
    summary="Fetch the station catalogue again, in the background",
    response=obj(description=f"how the refresh stands, {LOOSE}"),
    example={"state": "running"},
    refusals=STARTS,
)
def _catalog_refresh(call: Call) -> Any:
    return api._catalog_refresh(call.app, {}, {}, None)


@route(
    "GET",
    "/hear",
    name="list_trials",
    scope="read",
    tag="find",
    covers=("GET /hear",),
    summary="The addresses being heard before anyone adds them",
    response=obj(["trials"], trials=arr(TRIAL)),
    example={"trials": [TRIAL_EXAMPLE]},
)
def _trials(call: Call) -> Any:
    return api._trials(call.app, {}, {}, None)


@route(
    "POST",
    "/hear",
    name="hear_address",
    gate="listen",
    scope="control",
    tag="find",
    covers=("POST /hear",),
    summary="Hear an address before adding it: on the page's player, nothing written",
    body=obj(["url"], additional=False, url=URL, name=nullable(s(maxLength=120))),
    response=obj(["trial"], trial=TRIAL, replaced=nullable(s())),
    example={"trial": TRIAL_EXAMPLE, "replaced": None},
)
def _hear(call: Call) -> Any:
    """The audio goes only to players of the page (`audio_url`): no station, no store, no
    rules, nothing transcribed. It stops by itself when nobody listens."""
    return api._hear(call.app, {}, {}, call.body)


@route(
    "GET",
    "/hear/{id}",
    name="get_trial",
    scope="read",
    tag="find",
    covers=("GET /hear/{id}",),
    path_params={"id": TRIAL_ID},
    summary="One address being heard, or why it stopped",
    response=obj(["trial"], trial=TRIAL),
    example={"trial": TRIAL_EXAMPLE},
)
def _trial(call: Call) -> Any:
    return api._trial(call.app, call.path, {}, None)


@route(
    "DELETE",
    "/hear/{id}",
    name="stop_trial",
    scope="control",
    tag="find",
    covers=("DELETE /hear/{id}",),
    path_params={"id": TRIAL_ID},
    summary="Stop hearing an address",
    response=obj(["trial"], trial={"type": "null"}),
    example={"trial": None},
)
def _trial_stop(call: Call) -> Any:
    return api._trial_stop(call.app, call.path, {}, None)
