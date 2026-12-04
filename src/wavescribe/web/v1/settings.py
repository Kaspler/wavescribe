# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the settings the page changes: this Wavescribe's name, how long things are kept,
the home's languages, models and their licences, alert rules, alert delivery, digests, outputs
and webhooks, and tokens. Each route does what the page's does, with the same code
(``manage``); what the page answers is what these answer.

Reading them needs ``read``, except what can hold another service's secret (outputs, their
deliveries, tokens: ``admin``) or reaches the network (``control``). Changing them needs
``admin``. Accepting a licence, changing how long things are kept, and making or revoking a
token are each their own route and are named in the audit line (``act``)."""

from __future__ import annotations

from typing import Any

from wavescribe import refusal
from wavescribe.app import MAX_HOME_LANGUAGES, ChangeError
from wavescribe.invocation import typed
from wavescribe.registry import LicenseError, ModelError
from wavescribe.rules import suggest
from wavescribe.web import api
from wavescribe.web.v1.table import (
    PAGE,
    PREFIX,
    SAVED,
    STARTS,
    Call,
    Param,
    Refused,
    arr,
    b,
    i,
    manage,
    n,
    nullable,
    obj,
    route,
    s,
)

MODEL_ID = {"type": "string", "pattern": "^[A-Za-z0-9_.-]+$", "maxLength": 120}
OK = obj(["ok"], ok=b())
LOOSE = "as the page shows it; its fields can change with the page"


def _view(what: str) -> dict[str, Any]:
    return obj(description=f"{what}, {LOOSE}")


# -- this Wavescribe --------------------------------------------------------------------------


@route(
    "GET",
    "/node",
    name="get_node",
    scope="read",
    tag="settings",
    summary="This Wavescribe: its name, id and public address, and where it listens",
    response=obj(
        ["name"],
        name=s(),
        url=nullable(s()),
        id=s(),
        settings=obj(),
        lan=b(),
        port=nullable(i()),
        tokens_required=b(),
        mac_app=b(),
    ),
    example={
        "name": "home",
        "url": None,
        "id": "a1b2c3d4e5f6",
        "settings": {},
        "lan": False,
        "port": 8765,
        "tokens_required": False,
        "mac_app": False,
    },
)
def _node(call: Call) -> Any:
    return api._node(call.app, {}, {}, None)


@route(
    "POST",
    "/node",
    name="set_node",
    scope="admin",
    tag="settings",
    summary="Name this Wavescribe, and give the address other machines reach its page at",
    body=obj(
        (),
        additional=False,
        name=nullable(s(maxLength=60)),
        public_url=nullable(s("https://…, used in links in alerts", maxLength=300)),
    ),
    response=_view("this Wavescribe"),
    example={"name": "home", "url": None},
)
def _set_node(call: Call) -> Any:
    return api._set_node(call.app, {}, {}, call.body)


@route(
    "POST",
    "/retention",
    name="set_retention",
    scope="admin",
    tag="settings",
    summary='How long what is heard is kept: text and audio, in days ("keep": text with no '
    'age limit; "never": no speech audio)',
    body=obj(
        (),
        additional=False,
        text_days={
            "type": ["number", "string", "null"],
            "description": 'days text is kept (more than 0), or "keep": no age '
            'limit; 0 is refused: say "keep"; null or left out: as it is',
            "minimum": 0,
            "maximum": 36500,
        },
        audio_days={
            "type": ["number", "string", "null"],
            "description": 'days speech audio is kept (more than 0), or "never": '
            'speech audio is not recorded; 0 is refused: say "never"; null or '
            "left out: as it is",
            "minimum": 0,
            "maximum": 3650,
        },
        audio_max_gb=nullable(
            n(
                "the most audio kept, in GB as Finder counts them (more than 0; 0 is "
                'refused: say "never" for audio_days)',
                minimum=0,
            )
        ),
    ),
    response=_view(
        'how long things are kept: text_days (days, or "keep"), audio_days (days, '
        'or "never"; null: this run records no speech audio, as audio_off says), '
        "audio_max_gb (GB as Finder counts them), recording, and audio_off: why recording "
        "can't be switched on here and how to have it (null: it can)"
    ),
    example={"text_days": 30, "audio_days": 2},
    refusals=("no_store", "audio_off"),
)
def _retention(call: Call) -> Any:
    """Shorter keeps less from now on, and what is older goes at the next pruning: it can't
    be brought back. What is kept of radio that isn't broadcast is set per kind of radio, on
    the Radio tab."""
    call.acts.append("retention")
    return api._retention(call.app, {}, {}, call.body)


HOME_LANGUAGE = obj(
    ["state", "translate_to"],
    state=s(enum=["unset", "none", "set"]),
    translate_to=arr(s()),
    source=nullable(s(enum=["page", "file"])),
)


@route(
    "GET",
    "/home-language",
    name="get_home_language",
    scope="read",
    tag="settings",
    summary="The home's languages: what every station that names none is translated into",
    response=HOME_LANGUAGE,
    example={"state": "set", "translate_to": ["en"], "source": "page"},
)
def _home_language(call: Call) -> Any:
    return api._home_language(call.app, {}, {}, None)


@route(
    "POST",
    "/home-language",
    name="set_home_language",
    scope="admin",
    tag="settings",
    summary="Choose the home's languages ([] for the original words only)",
    body=obj(
        ["translate_to"],
        additional=False,
        translate_to=arr(s("BCP-47"), maxItems=MAX_HOME_LANGUAGES),
    ),
    response=HOME_LANGUAGE,
    example={"state": "set", "translate_to": ["de", "sw"], "source": "page"},
    refusals=("bad_language", "stopping"),
)
def _set_home_language(call: Call) -> Any:
    """A language that isn't a BCP-47 tag is a request that doesn't fit: 400 ``bad_language``."""
    try:
        return api._set_home_language(call.app, {}, {}, call.body)
    except ChangeError as e:
        if e.code != "bad_language":
            raise
        fields = refusal.fields(e)
        raise Refused(400, fields.pop("code"), str(e), **fields) from None


# -- models -----------------------------------------------------------------------------------


@route(
    "GET",
    "/models",
    name="list_models",
    scope="read",
    tag="models",
    summary="The models: each job's chain, what is downloaded, licences and downloads",
    response=_view("the models"),
    example={"models": [], "chains": {}},
)
def _models(call: Call) -> Any:
    return api._models(call.app, {}, {}, None)


@route(
    "GET",
    "/models/plan",
    name="plan_models",
    scope="read",
    tag="models",
    covers=(),
    summary="What to download for what you want on this Mac, job by job; downloads nothing",
    params=(
        Param(
            "want",
            s(enum=["read", "translate", "assist"]),
            "read (written down), translate (also translated), or assist (also "
            "summaries and answers)",
            required=True,
        ),
        Param(
            "languages",
            s(maxLength=200),
            "the languages spoken, comma-separated (auto: detected)",
            required=True,
        ),
        Param("into", s(maxLength=200), "the languages to translate into, comma-separated"),
    ),
    response=_view("the plan"),
    example={"jobs": []},
)
def _models_plan(call: Call) -> Any:
    return manage(api._models_plan)(call)


@route(
    "POST",
    "/models/chain",
    name="set_model_chain",
    scope="admin",
    tag="models",
    summary="The order a job tries its models in",
    body=obj(
        ["capability", "ids"],
        additional=False,
        capability=s(enum=["asr", "translate", "vad", "gate"]),
        ids=arr(MODEL_ID, maxItems=40),
    ),
    response=OK,
    example={"ok": True},
    refusals=("stopping",),
)
def _chain(call: Call) -> Any:
    return api._chain(call.app, {}, {}, call.body)


def _known(call: Call) -> None:
    """404 ``not_found`` for a model id the registry doesn't list: the caller's error."""
    try:
        call.app.registry.get(call.path["id"])
    except ModelError:
        raise Refused(
            404, "not_found", f"no model {call.path['id']!r}: GET {PREFIX}/models lists them"
        ) from None


def _licence_refused(call: Call, e: LicenseError) -> Refused:
    entry = call.app.registry.get(call.path["id"])
    return Refused(
        409,
        "licence",
        str(e),
        license=entry.license,
        license_url=entry.license_url,
        tier=entry.tier,
        accept=f"POST {PREFIX}/models/{entry.id}/accept",
    )


@route(
    "POST",
    "/models/{id}/fetch",
    name="fetch_model",
    gate="download",
    scope="admin",
    tag="models",
    covers=(),
    path_params={"id": MODEL_ID},
    summary="Download a model from where its makers publish it",
    response=_view("the download"),
    example={"state": "running", "done": 0, "total": 1},
    refusals=("not_found", "licence", "no_room"),
)
def _fetch(call: Call) -> Any:
    """A model whose licence asks to be accepted is refused with code ``licence``, its
    ``license``, ``license_url``, ``tier``, and ``accept``: the route that accepts it."""
    _known(call)
    try:
        return api._fetch(call.app, call.path, {}, None)
    except LicenseError as e:
        raise _licence_refused(call, e) from None


@route(
    "POST",
    "/models/{id}/stop",
    name="stop_model_fetch",
    scope="admin",
    tag="models",
    path_params={"id": MODEL_ID},
    summary="Stop a download; what it finished is kept for the next",
    response=_view("the download"),
    example={"state": "stopped"},
    refusals=("not_found", "not_downloading"),
)
def _stop_fetch(call: Call) -> Any:
    _known(call)
    return api._stop_fetch(call.app, call.path, {}, None)


@route(
    "GET",
    "/models/{id}/remove",
    name="get_model_removal",
    scope="read",
    tag="models",
    path_params={"id": MODEL_ID},
    summary="What removing a model would free, and why it can't be removed now",
    response=_view("the removal"),
    example={
        "model": "parakeet-tdt-0.6b-v3",
        "on_disk": True,
        "size": 1200000000,
        "shared": 0,
        "places": ["~/.cache/huggingface/hub/models--example--parakeet"],
        "refusal": None,
        "code": None,
    },
    refusals=("not_found", "own_model"),
)
def _removal(call: Call) -> Any:
    """Its sentence names only the stations of the kinds of radio this token is given."""
    from wavescribe.web.v1.given import classes_of

    _known(call)
    return api._removal(call.app, call.path, {}, None, kinds=classes_of(call))


@route(
    "POST",
    "/models/{id}/remove",
    name="remove_model",
    scope="admin",
    tag="models",
    path_params={"id": MODEL_ID},
    summary="Remove a downloaded model from this Mac",
    response=_view("what was freed"),
    example={"freed": 1200000000},
    refusals=("not_found", "in_use", "downloading", "not_installed", "own_model"),
)
def _remove(call: Call) -> Any:
    """Its refusal names and lists only the stations of the kinds of radio this token is given."""
    from wavescribe.web.v1.given import classes_of

    _known(call)
    return api._remove(call.app, call.path, {}, None, kinds=classes_of(call))


# -- the screen videos ------------------------------------------------------------------------

GUIDE_VIDEOS = _view("the screen videos: the set, the download, and each screen's video")
GUIDE_EXAMPLE = {
    "source": "the Wavescribe project",
    "licence": "CC-BY-4.0",
    "total_mb": 46.2,
    "left_mb": 46.2,
    "removable": False,
    "download": None,
    "videos": [
        {
            "screen": "listen",
            "duration_s": 38,
            "size_mb": 1.9,
            "installed": False,
            "where": None,
            "made_on": "0.1.0",
            "current": True,
        }
    ],
}


@route(
    "GET",
    "/guides/videos",
    name="list_guide_videos",
    scope="read",
    tag="setup",
    covers=(),
    summary="The short videos for each screen this version lists, which are on this Mac, "
    "and their download; nothing is fetched to list them",
    response=GUIDE_VIDEOS,
    example=GUIDE_EXAMPLE,
)
def _guide_videos(call: Call) -> Any:
    return api._guide_videos(call.app, {}, {}, None)


@route(
    "POST",
    "/guides/videos/download",
    name="download_guide_videos",
    gate="download",
    scope="admin",
    tag="setup",
    covers=(),
    summary="Download the screen videos not on this Mac, as one download, from where the "
    "list that comes with this version says",
    response=GUIDE_VIDEOS,
    example=GUIDE_EXAMPLE,
    refusals=("not_listed", "no_room"),
)
def _download_guide_videos(call: Call) -> Any:
    return api._download_guide_videos(call.app, {}, {}, None)


@route(
    "POST",
    "/guides/videos/stop",
    name="stop_guide_videos",
    scope="admin",
    tag="setup",
    covers=(),
    summary="Stop the screen videos' download; what it finished is kept for the next",
    response=GUIDE_VIDEOS,
    example=GUIDE_EXAMPLE,
    refusals=("not_downloading",),
)
def _stop_guide_videos(call: Call) -> Any:
    return api._stop_guide_videos(call.app, {}, {}, None)


@route(
    "DELETE",
    "/guides/videos",
    name="remove_guide_videos",
    scope="admin",
    tag="setup",
    covers=(),
    summary="Remove the downloaded screen videos, never those that come with Wavescribe",
    response=GUIDE_VIDEOS,
    example={**GUIDE_EXAMPLE, "freed_mb": 46.2},
    refusals=("downloading",),
)
def _remove_guide_videos(call: Call) -> Any:
    return api._remove_guide_videos(call.app, {}, {}, None)


@route(
    "POST",
    "/models/{id}/accept",
    name="accept_model_licence",
    scope="admin",
    tag="models",
    covers=(),
    path_params={"id": MODEL_ID},
    summary="Accept a model's licence, as the person whose Mac this is",
    body=obj(
        ["license"],
        additional=False,
        license=s("the licence's id, as the model lists it: what is accepted"),
        non_commercial=b("for a restricted model: it is used for no commercial purpose"),
    ),
    response=OK,
    example={"ok": True},
    refusals=("not_found",),
)
def _accept(call: Call) -> Any:
    """It records the acceptance as the page and `wavescribe models accept` do, with the
    licence named, and is yours to answer for: read the licence (`license_url`) first. A
    licence that changes upstream voids it."""
    _known(call)
    call.acts.append("accept_licence")
    return api._accept(call.app, call.path, {}, call.body)


RECHECK = _view("Whisper's second listen to lines heard in another language")


@route(
    "GET",
    "/recheck",
    name="get_recheck",
    scope="read",
    tag="models",
    summary="Whisper's second listen to lines heard in another language: on or off, and how",
    response=RECHECK,
    example={"on": True},
)
def _recheck(call: Call) -> Any:
    return api._recheck(call.app, {}, {}, None)


@route(
    "POST",
    "/recheck",
    name="set_recheck",
    scope="admin",
    tag="models",
    summary="Switch Whisper's second listen on or off; off, Whisper isn't loaded for it",
    body=obj(["on"], additional=False, on=b()),
    response=RECHECK,
    example={"on": False},
    refusals=("bad_body",),
)
def _set_recheck(call: Call) -> Any:
    return api._set_recheck(call.app, {}, {}, call.body)


@route(
    "GET",
    "/catalog/models",
    name="search_model_catalog",
    scope="control",
    tag="models",
    covers=(),
    summary="Search the model hub for more models of a job (reaches the network)",
    params=(
        Param("q", s(maxLength=200), "words to look for"),
        Param("capability", s(enum=["asr", "translate"]), "the job (default asr)"),
    ),
    response=obj(["results"], results=arr(obj())),
    example={"results": []},
    refusals=STARTS,
)
def _catalog_models(call: Call) -> Any:
    return manage(api._catalog_models)(call)


@route(
    "POST",
    "/catalog/models",
    name="add_catalog_model",
    scope="admin",
    tag="models",
    covers=(),
    summary="Add a model a search found to its job's chain, pinned to its revision",
    body=obj(
        ["model", "capability"],
        model=obj(description="a search result, as found"),
        capability=s(enum=["asr", "translate"]),
    ),
    response=_view("the model added"),
    example={"id": "whisper-small"},
    refusals=STARTS,
)
def _catalog_add(call: Call) -> Any:
    return api._catalog_add(call.app, {}, {}, call.body)


# -- alert rules, delivery and digests --------------------------------------------------------

RULES = _view("the alert rules and how alerts are delivered")
RULE_ID = {"type": "string", "pattern": "^[a-z0-9_-]+$", "maxLength": 80}


@route(
    "GET",
    "/rules",
    name="list_rules",
    settings=("rules",),
    scope="read",
    tag="alerts",
    summary="The alert rules, and how alerts are delivered",
    response=RULES,
    example={"rules": [], "delivery": {}},
)
def _rules(call: Call) -> Any:
    return api._rules(call.app, {}, {}, None)


@route(
    "POST",
    "/rules",
    name="save_rule",
    settings=("rules",),
    scope="admin",
    tag="alerts",
    summary="Add or change an alert rule (keyword, or written for the model)",
    body=obj(["id"], id=RULE_ID),
    response=RULES,
    example={"rules": []},
)
def _save_rule(call: Call) -> Any:
    """The fields are alerts.toml's ``[[rule]]`` (config/alerts.example.toml)."""
    return api._save_rule(call.app, {}, {}, call.body)


@route(
    "DELETE",
    "/rules/{id}",
    name="delete_rule",
    settings=("rules",),
    scope="admin",
    tag="alerts",
    path_params={"id": RULE_ID},
    summary="Delete an alert rule; alerts it raised stay",
    response=RULES,
    example={"rules": []},
)
def _delete_rule(call: Call) -> Any:
    return api._delete_rule(call.app, call.path, {}, None)


@route(
    "POST",
    "/rules/{id}/enable",
    name="enable_rule",
    settings=("rules",),
    scope="admin",
    tag="alerts",
    path_params={"id": RULE_ID},
    summary="Switch an alert rule on or off",
    body=obj((), additional=False, on=b()),
    response=RULES,
    example={"rules": []},
)
def _enable_rule(call: Call) -> Any:
    return api._enable_rule(call.app, call.path, {}, call.body or {})


@route(
    "POST",
    "/rules/{id}/mute",
    name="mute_rule",
    settings=("rules",),
    scope="admin",
    tag="alerts",
    path_params={"id": RULE_ID},
    summary="Mute a rule for an hour, until tomorrow or until switched back on (for: null)",
    body=obj(
        ["for"],
        additional=False,
        **{"for": nullable(s(enum=["hour", "tomorrow", "until_unmuted"]))},
    ),
    response=RULES,
    example={"rules": []},
    refusals=("not_found",),
)
def _mute_rule(call: Call) -> Any:
    """A muted rule's alerts are kept and listed as muted; nothing of them is announced or
    sent. The mute outlives a restart. An id that names no rule is 404 ``not_found``."""
    return api._mute_rule(call.app, call.path, {}, call.body)


@route(
    "POST",
    "/rules/try",
    name="try_rules",
    scope="read",
    tag="alerts",
    summary="The rules a text would match, without an alert",
    body=obj(
        ["text", "language"],
        additional=False,
        text=s(maxLength=4000),
        language=s("BCP-47"),
        station=s(),
    ),
    response=obj(["hits"], hits=arr(obj())),
    example={"hits": []},
    refusals=("no_language",),
)
def _try_rules(call: Call) -> Any:
    return api._try_rules(call.app, {}, {}, call.body)


@route(
    "POST",
    "/rules/suggest",
    name="suggest_rule_terms",
    scope="control",
    tag="alerts",
    summary="Words to add to a rule, in other languages, written by the local model",
    description=(
        f"The first {suggest.MAX_TERMS} words, of any length, and the first "
        f"{suggest.MAX_LANGUAGES} languages are asked about; any more are left out, not refused."
    ),
    body=obj(
        ["terms"],
        additional=False,
        terms=arr(s(), description=f"the rule's words; the first {suggest.MAX_TERMS} are used"),
        languages=arr(
            s(), description=f"BCP-47; the first {suggest.MAX_LANGUAGES} different ones are used"
        ),
    ),
    response=_view("the suggestions"),
    example={"terms": {}},
)
def _suggest(call: Call) -> Any:
    return api._suggest(call.app, {}, {}, call.body)


@route(
    "POST",
    "/alerts/settings",
    name="set_alert_delivery",
    settings=("rules",),
    scope="admin",
    tag="alerts",
    summary="How alerts are delivered: notifications, speech, the sound, by severity",
    body=obj(
        (),
        additional=False,
        delivery=obj(),
        actions=obj(),
        speak=obj(),
        sound=s(enum=["valve", "wood", "system", "none"]),
    ),
    response=RULES,
    example={"rules": []},
)
def _alert_settings(call: Call) -> Any:
    return api._alert_settings(call.app, {}, {}, call.body)


DIGEST = _view("digests on a schedule")


@route(
    "GET",
    "/digest/schedule",
    name="get_digest_schedule",
    settings=("schedule",),
    scope="read",
    tag="alerts",
    summary="Digests on a schedule: what is set, whether they run, when the next comes",
    response=DIGEST,
    example={"enabled": False, "next_at": None},
)
def _digest_schedule(call: Call) -> Any:
    return api._digest_schedule(call.app, {}, {}, None)


@route(
    "POST",
    "/digest/schedule",
    name="set_digest_schedule",
    settings=("schedule",),
    scope="admin",
    tag="alerts",
    summary="Set when digests are written",
    body=obj(
        description="`[digest]`'s fields in alerts.toml "
        "(config/alerts.example.toml): every_minutes, stations, language, speak, "
        "quiet_hours; and enabled",
        every_minutes=i(minimum=1),
        enabled=b(),
    ),
    response=DIGEST,
    example={"enabled": True, "next_at": 1764410000.0},
)
def _set_digest_schedule(call: Call) -> Any:
    return api._set_digest_schedule(call.app, {}, {}, call.body)


@route(
    "DELETE",
    "/digest/schedule",
    name="reset_digest_schedule",
    settings=("schedule",),
    scope="admin",
    tag="alerts",
    summary="Forget the schedule set here: alerts.toml's, if any, runs again",
    response=DIGEST,
    example={"enabled": False, "next_at": None},
)
def _reset_digest_schedule(call: Call) -> Any:
    return api._reset_digest_schedule(call.app, {}, {}, None)


# -- outputs and webhooks ---------------------------------------------------------------------

OUTPUT_ID = {"type": "string", "pattern": "^[a-z0-9_-]+$", "maxLength": 80}


@route(
    "GET",
    "/outputs",
    name="list_outputs",
    settings=("outputs",),
    scope="admin",
    tag="outputs",
    summary="Outputs and webhooks, with how each last went (a URL can hold a secret)",
    response=_view("the outputs"),
    example={"outputs": []},
)
def _outputs(call: Call) -> Any:
    return call.app.outputs_view()


@route(
    "POST",
    "/outputs",
    name="save_output",
    settings=(SAVED,),
    scope="admin",
    tag="outputs",
    covers=(),
    summary="Add an output or webhook (no id: Wavescribe makes its id from its name, and refuses "
    "one an output has), or change one (its id)",
    body=obj(
        (),
        id={
            **OUTPUT_ID,
            "description": "the output to change; left out for a new one, whose id is made "
            "from its name (409 when an output has that id: its secrets stay)",
        },
        name=s("what the person calls it; a new one's id is made from it"),
        headers=obj(additional=s(), description="header name -> value, sent with each push"),
    ),
    response=_view("the output"),
    example={"id": "chat", "kind": "webhook"},
)
def _save_output(call: Call) -> Any:
    """The fields are an ``[[output]]``'s (docs/FEED.md, Push outputs)."""
    return api._save_output(call.app, {}, {}, call.body)


@route(
    "DELETE",
    "/outputs/{id}",
    name="delete_output",
    settings=("outputs",),
    scope="admin",
    tag="outputs",
    path_params={"id": OUTPUT_ID},
    summary="Delete an output",
    response=OK,
    example={"ok": True},
)
def _delete_output(call: Call) -> Any:
    return api._delete_output(call.app, call.path, {}, None)


@route(
    "POST",
    "/outputs/{id}/test",
    name="test_output",
    gate="send",
    scope="admin",
    tag="outputs",
    path_params={"id": OUTPUT_ID},
    summary="Send an output a test event now",
    response=_view("how it went"),
    example={"ok": True},
)
def _test_output(call: Call) -> Any:
    return api._test_output(call.app, call.path, {}, None)


@route(
    "GET",
    "/deliveries",
    name="list_deliveries",
    scope="admin",
    tag="outputs",
    covers=(),
    summary="What the outputs sent lately, and how it went",
    params=(Param("output", s(maxLength=80), "only this output"),),
    response=obj(["deliveries"], deliveries=arr(obj())),
    example={"deliveries": []},
)
def _deliveries(call: Call) -> Any:
    return manage(api._deliveries)(call)


# -- tokens -----------------------------------------------------------------------------------

TOKEN_ID = {"type": "string", "pattern": "^[a-f0-9]+$", "maxLength": 16}


def _within(
    maker: dict[str, Any],
    scopes: list[str],
    all_kept: bool,
    remote: bool,
    *,
    revoking: str | None = None,
) -> str | None:
    """Why a token can't make one with ``scopes`` and these choices, or revoke the one whose id
    is ``revoking``, or None: never more than it may do itself, nor a choice it wasn't given,
    and never ``admin``: full trust is given by the person on the Wavescribe machine
    (``wavescribe token``), not by a token."""
    from wavescribe.app import SCOPE_GRANTS, token_grants

    if "admin" in scopes:
        return (
            "an admin token is made only on the Wavescribe machine, by the person: "
            f"`{typed('token make --scope admin')}`"
        )
    act = "give" if revoking is None else "revoke a token with"
    mine = set(token_grants(maker)) | {"push"}  # an admin token, here: push is narrower
    more = sorted({g for sc in scopes for g in SCOPE_GRANTS.get(sc, (sc,))} - mine)
    if more:
        return f"this token may not {act} {', '.join(more)}: it can't do that itself"
    if all_kept and not maker.get("all_kept"):
        return f"this token may not {act} all_kept: it doesn't read all that is kept itself"
    if remote and not maker.get("remote"):
        if maker.get("grant") == PAGE["grant"]:  # no token: the page, or a program without one
            return (
                "without a token, remote is given only on the Wavescribe machine by the person, "
                f"with this machine's control key: `{typed('token make --remote')}`"
            )
        if revoking is None:
            person = f"the person gives that choice on the Wavescribe machine (`{typed('token')}`)"
        else:
            command = typed(f"token revoke {revoking}")
            person = f"the person revokes it on the Wavescribe machine (`{command}`)"
        return (
            f"this token may not {act} remote: it isn't used from other machines itself; {person}"
        )
    return None


def _revocable(maker: dict[str, Any], other: dict[str, Any]) -> None:
    """Refuses (403 ``scope``) when the token ``maker`` may not revoke ``other``."""
    if "admin" in other.get("scopes", []):
        raise Refused(
            403,
            "scope",
            "an admin token is revoked only on the Wavescribe machine, "
            f"by the person: `{typed('token revoke ' + other['id'])}`",
        )
    why = _within(
        maker,
        other.get("scopes", []),
        bool(other.get("all_kept")),
        bool(other.get("remote")),
        revoking=other["id"],
    )
    if why:
        raise Refused(403, "scope", why)


@route(
    "GET",
    "/tokens",
    name="list_tokens",
    scope="admin",
    tag="tokens",
    summary="The tokens made, without their secrets",
    response=obj(
        ["tokens"],
        tokens=arr(
            obj(
                ["id", "scopes"],
                id=s(),
                label=s(),
                scopes=arr(s()),
                created=i(),
                all_kept=b(),
                remote=b(),
            )
        ),
    ),
    example={
        "tokens": [
            {"id": "3f9c0a1b", "label": "agent", "scopes": ["control"], "created": 1764400000}
        ]
    },
)
def _tokens(call: Call) -> Any:
    return {"tokens": call.app.tokens_view()}


@route(
    "POST",
    "/tokens",
    name="make_token",
    scope="admin",
    tag="tokens",
    status=201,
    summary="Make a read, control or push token, never wider than the one asking: an admin "
    "token only by the person on the Wavescribe machine, one used from other machines by them "
    "or by a token that is one itself; shown once",
    body=obj(
        (),
        additional=False,
        label=s(maxLength=60),
        scopes=arr(s(enum=["read", "push", "control", "admin"]), maxItems=4),
        all_kept=b(),
        remote=b(),
    ),
    response=obj(
        ["id", "token", "scopes"],
        id=s(),
        token=s("the secret, shown only now"),
        label=s(),
        scopes=arr(s()),
        created=i(),
        all_kept=b(),
        remote=b(),
        note=s(),
    ),
    example={
        "id": "77aa01ff",
        "token": "wst_…",
        "label": "reader",
        "scopes": ["read"],
        "created": 1764400000,
    },
    refusals=("scope",),
)
def _make_token(call: Call) -> Any:
    """Without `scopes` it is a `read` token. Only the person on the Wavescribe machine makes an
    `admin` token, or gives `remote` where no token has it: `wavescribe token make`, which sends
    no token and this machine's control key. Otherwise `admin` is refused, and `all_kept` and
    `remote` are given only by a token that has them (403 `scope`)."""
    assert call.token is not None
    body = call.body or {}
    scopes = body.get("scopes") or ["read"]
    if not call.person:
        why = _within(call.token, scopes, bool(body.get("all_kept")), bool(body.get("remote")))
        if why:
            raise Refused(403, "scope", why)
    call.acts.append("token")
    return call.app.create_token(
        str(body.get("label", "")),
        scopes,
        all_kept=bool(body.get("all_kept")),
        remote=bool(body.get("remote")),
    )


@route(
    "DELETE",
    "/tokens/{id}",
    name="revoke_token",
    scope="admin",
    tag="tokens",
    path_params={"id": TOKEN_ID},
    summary="Revoke a token now: its streams end",
    response=OK,
    example={"ok": True},
    refusals=("not_found", "scope"),
)
def _revoke_token(call: Call) -> Any:
    """The page on this machine is the person there, who revokes any token, as on the page's
    own API. A token revokes only one it could have made: never an admin token (revoke those
    on the Wavescribe machine, `wavescribe token revoke`)."""
    assert call.token is not None
    other = next((t for t in call.app.tokens_view() if t["id"] == call.path["id"]), None)
    if other is None:
        raise Refused(404, "not_found", f"no token {call.path['id']!r}")
    if call.token.get("grant") != PAGE["grant"]:
        _revocable(call.token, other)
    call.acts.append("token")
    call.app.delete_token(call.path["id"])
    return {"ok": True}
