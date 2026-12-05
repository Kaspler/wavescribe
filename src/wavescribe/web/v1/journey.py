# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the first run (``wavescribe.setup``), as the page's journey and ``wavescribe
setup`` walk it, so a program or an agent can set up a Wavescribe with no screen: what it shows
at read scope, the choices with a control token.

Nothing here accepts the terms of use or confirms a kind of radio: those are their own calls
(``/terms/accept``, ``/radio/confirmations/{kind}/{act}``, ``/stations/{id}/confirm``).
Choosing the country also chooses the band plan's region, an admin token's call named in the
audit line (``act=region``), as ``/radio/region`` is. Downloading models is an admin token's, as
``/models/{id}/fetch`` is: each model's licence is checked first, and none is accepted here.
The answers have the page's own fields, which can change with the page."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from wavescribe import refusal
from wavescribe.declined import DECLINABLE
from wavescribe.radio.roles import ROLES
from wavescribe.setup import STEP_IDS
from wavescribe.web.v1.table import PREFIX, Call, Param, Refused, arr, b, obj, route, s

STEP_ID = {"type": "string", "enum": list(STEP_IDS)}  # another names nothing: 404 not_found
JOB_ID = {"type": "string", "enum": list(DECLINABLE)}  # another can't be declined: 404

PAGE = "as the page's first run shows it (its fields can change with the page)"
JOURNEY = obj(description=PAGE, steps=arr(obj()), goals=arr(obj()))
JOURNEY_EXAMPLE = {
    "steps": [{"id": "where", "shown": True, "state": "done"}],
    "next": "goals",
    "goals": [{"id": "fm_radio", "chosen": True}],
}


def _journey():  # the first run's own module, by a name that can't be mistaken for this one
    from wavescribe import setup

    return setup


def _never[T](run: Callable[[], T], *codes: str) -> T:
    """``run()``, a refusal of a value that is never taken (``codes``) answered 400 under its
    own code, as a request that doesn't fit; any other refusal as it comes."""
    try:
        return run()
    except refusal.Refusal as e:
        if e.code not in codes:
            raise
        fields = refusal.fields(e)
        raise Refused(400, fields.pop("code"), str(e), **fields) from None


@route(
    "GET",
    "/setup",
    name="get_setup",
    scope="read",
    tag="setup",
    summary="The first run: its steps and how each stands, the next one, the goals chosen",
    response=JOURNEY,
    example=JOURNEY_EXAMPLE,
)
def _get(call: Call) -> Any:
    return _journey().journey(call.app)


@route(
    "POST",
    "/setup/steps/{id}",
    name="set_setup_step",
    scope="control",
    tag="setup",
    path_params={"id": STEP_ID},
    summary="Mark a step of the first run done or skipped (null: to do)",
    body=obj(
        ["state"],
        additional=False,
        state={"type": ["string", "null"], "enum": ["done", "skipped", None]},
    ),
    response=JOURNEY,
    example=JOURNEY_EXAMPLE,
    refusals=("terms_step",),
)
def _step(call: Call) -> Any:
    """The terms of use are done only by accepting them: refused with the routes that read and
    accept them (``read``, ``accept``), as every refusal that waits for the terms names them."""
    if call.path["id"] == "terms":
        raise Refused(
            409,
            "terms_step",
            "The terms of use are never marked done or skipped: "
            "read them, then accept them (an admin token's own call).",
            read=f"GET {PREFIX}/terms",
            accept=f"POST {PREFIX}/terms/accept",
        )
    return _journey().set_step(call.app, call.path["id"], (call.body or {}).get("state"))


@route(
    "POST",
    "/setup/skip",
    name="skip_setup",
    scope="control",
    tag="setup",
    summary="Skip every step of the first run not done: nothing else changes, and nothing "
    "is accepted",
    response=JOURNEY,
    example=JOURNEY_EXAMPLE,
)
def _skip(call: Call) -> Any:
    return _journey().skip_all(call.app)


@route(
    "POST",
    "/setup/restart",
    name="restart_setup",
    scope="control",
    tag="setup",
    summary="Every step of the first run to do again; the choices stay",
    response=JOURNEY,
    example=JOURNEY_EXAMPLE,
)
def _restart(call: Call) -> Any:
    return _journey().restart(call.app)


@route(
    "POST",
    "/setup/goals",
    name="set_setup_goals",
    scope="control",
    tag="setup",
    summary="Choose what Wavescribe is for here (goals such as fm_radio, translate); [] none",
    body=obj(["goals"], additional=False, goals=arr(s(), maxItems=20)),
    response=JOURNEY,
    example=JOURNEY_EXAMPLE,
    refusals=("unknown_goal",),
)
def _goals(call: Call) -> Any:
    """A goal there is none of is 400 ``unknown_goal``: no such goal ever exists."""
    return _never(
        lambda: _journey().set_goals(call.app, (call.body or {})["goals"]), "unknown_goal"
    )


@route(
    "GET",
    "/setup/where",
    name="get_setup_where",
    scope="read",
    tag="setup",
    summary="The country chosen, the countries this Mac's settings suggest (its time zone's "
    "first, then its region setting's; never applied), the countries, and the region's bands",
    params=(Param("lang", s(maxLength=35), "BCP-47: the language of the countries' names"),),
    response=obj(
        description=PAGE,
        country={"type": ["string", "null"]},
        suggestions=arr(
            obj(
                ["country", "name", "from"],
                country=s(),
                name=s(),
                **{"from": s("the setting, in words")},
            )
        ),
    ),
    example={
        "country": None,
        "suggestions": [
            {"country": "JP", "name": "Japan", "from": "this Mac's time zone"},
            {"country": "FR", "name": "France", "from": "this Mac's region setting"},
        ],
    },
)
def _where(call: Call) -> Any:
    return _journey().where_view(call.app, call.query.get("lang"))


@route(
    "POST",
    "/setup/where",
    name="set_setup_where",
    scope="admin",
    tag="setup",
    summary="Choose the country (two letters; null clears it), which also chooses the band "
    "plan's region, an admin token's call",
    body=obj(
        ["country"],
        additional=False,
        country={"type": ["string", "null"], "pattern": "^[A-Za-z]{2}$"},
    ),
    response=obj(
        description=PAGE,
        country={"type": ["string", "null"]},
        finds_not_kept={"type": "integer"},
        says={"type": ["string", "null"]},
    ),
    example={"country": "NZ", "finds_not_kept": 0, "says": None},
    refusals=("bad_country", "scope", "stopping"),
)
def _set_where(call: Call) -> Any:
    """Named in the audit line as ``act=region``, as ``POST /radio/region`` is. A station the new
    region's plan would put in a less strict kind of radio keeps the one it has until that kind
    is confirmed; clearing the country leaves the region as it is. What was found takes the
    stricter kind the new plan gives its place, as there: ``finds_not_kept`` and ``says``. Two
    letters that name no country are 400 ``bad_country``."""
    call.acts.append("region")
    country = (call.body or {})["country"]
    return _never(lambda: _journey().set_country(call.app, country), "bad_country")


@route(
    "GET",
    "/setup/languages",
    name="get_setup_languages",
    scope="read",
    tag="setup",
    summary="The languages on the air here, and the languages to read in",
    response=obj(description=PAGE),
    example={"on_air": ["es-MX"]},
)
def _languages(call: Call) -> Any:
    return _journey().languages_view(call.app)


@route(
    "POST",
    "/setup/languages",
    name="set_setup_languages",
    scope="control",
    tag="setup",
    summary='The languages on the air (BCP-47), "detect" (not known yet) or null; the '
    "languages to read in are the home language's",
    body=obj(
        ["on_air"],
        additional=False,
        on_air={
            "type": ["array", "string", "null"],
            "items": s(maxLength=35),
            "description": 'BCP-47 tags (a list, or one tag, as many as there are), "detect", '
            "or null",
        },
    ),
    response=obj(description=PAGE),
    example={"on_air": ["es-MX"]},
    refusals=("bad_language",),
)
def _set_languages(call: Call) -> Any:
    """One tag is taken as a list of one, as ``wavescribe api`` sends ``--on-air fr-CA``. A
    language that isn't a BCP-47 tag is a request that doesn't fit: 400 ``bad_language``, as
    the home's languages answer it."""
    answer = (call.body or {})["on_air"]
    if isinstance(answer, str) and answer != _journey().DETECT:
        answer = [answer]
    return _never(lambda: _journey().set_on_air(call.app, answer), "bad_language")


@route(
    "POST",
    "/setup/jobs/{job}",
    name="set_setup_job",
    scope="control",
    tag="setup",
    path_params={"job": JOB_ID},
    summary="Decline a job knowingly (translation, rules_in_words, summaries), or take that back",
    body=obj(["declined"], additional=False, declined=b()),
    response=obj(description=PAGE),
    example={"jobs": []},
)
def _job(call: Call) -> Any:
    return _journey().set_declined(call.app, call.path["job"], (call.body or {})["declined"])


@route(
    "GET",
    "/setup/kinds",
    name="get_setup_kinds",
    scope="read",
    tag="setup",
    summary="Each kind of radio, its bands here, its rule, and whether it is confirmed; "
    "nothing here confirms one",
    response=obj(description=PAGE),
    example={"kinds": []},
)
def _kinds(call: Call) -> Any:
    return _journey().kinds_view(call.app)


@route(
    "GET",
    "/setup/receivers",
    name="get_setup_receivers",
    scope="control",
    tag="setup",
    summary="The receiver step: each receiver, plugged in or free, its antenna, what it is for "
    "(role, role_default, role_when_default) and stations, and the dongles found that no "
    "receiver uses",
    response=obj(
        description=PAGE,
        receivers=arr(
            obj(
                role=s("what it is for: look around, write stations, or both", enum=list(ROLES)),
                role_default=b("the role is the default, not one the person chose"),
                role_when_default=s(
                    "the role it has while it is the default: stations for one of several "
                    "receivers that writes stations, else both",
                    enum=list(ROLES),
                ),
            )
        ),
        found=arr(obj()),
    ),
    example={"receivers": [], "found": []},
)
def _receivers(call: Call) -> Any:
    """Control scope, as the receivers themselves (``/receivers``): it names their serials."""
    return _journey().receivers_view(call.app)


@route(
    "GET",
    "/setup/ready",
    name="get_setup_ready",
    scope="read",
    tag="setup",
    summary="Per goal chosen, whether it is ready on this computer with no internet, and the "
    "downloads it needs, in order",
    response=obj(description=PAGE),
    example={"jobs": [], "order": []},
)
def _ready(call: Call) -> Any:
    return _journey().ready_view(call.app)


@route(
    "GET",
    "/setup/downloads",
    name="get_setup_downloads",
    scope="read",
    tag="setup",
    summary="How the first run's downloads stand",
    response=obj(description=PAGE),
    example={"running": False},
)
def _downloads(call: Call) -> Any:
    return call.app.setup_downloads.status()


@route(
    "POST",
    "/setup/downloads",
    name="start_setup_downloads",
    gate="download",
    scope="admin",
    tag="setup",
    summary="Download the ready order's missing models one batch after another, or only "
    "`ids`; each model's licence is checked, none accepted",
    body=obj((), additional=False, ids=arr(s(), maxItems=50)),
    response=obj(description=PAGE),
    example={"running": True},
    refusals=("downloads_running", "nothing_to_download", "not_found", "scope"),
)
def _start_downloads(call: Call) -> Any:
    """A model whose licence asks to be accepted first is refused in the queue with its
    sentence (``status``), and the queue goes on: accept it with ``/models/{id}/accept``."""
    return _journey().start_downloads(call.app, (call.body or {}).get("ids"))


@route(
    "DELETE",
    "/setup/downloads",
    name="stop_setup_downloads",
    scope="admin",
    tag="setup",
    summary="Stop the first run's downloads",
    response=obj(description=PAGE),
    example={"running": False},
    refusals=("scope",),
)
def _stop_downloads(call: Call) -> Any:
    return call.app.setup_downloads.stop()
