# SPDX-License-Identifier: Apache-2.0
"""``/api/manage/…``: the page's control centre. Local only (the machine itself): the
handler refuses other addresses before a request gets here, and changes need the
``X-Wavescribe`` header, which another website's form can't send.

Each route is (method, pattern) -> handler(app, match, query, body) -> JSON-able. A
``ChangeError`` or ``AdminError`` becomes a 400 with its message for the page to show, and the
``code`` of a technical refusal beside it (wavescribe/refusal.py), so the page needn't judge from
the words. Anything else nobody expected is a 500, logged (web/unexpected.py).
"""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Collection
from typing import TYPE_CHECKING, Any

from wavescribe import admin, refusal, setup, terms
from wavescribe.admin import AdminError, UnknownReceiver
from wavescribe.app import ChangeError, NotFound
from wavescribe.config import ConfigError
from wavescribe.guide_videos import VideoError
from wavescribe.radio import achievements, stills
from wavescribe.radio import roles as receiver_roles
from wavescribe.radio.bandplan import mhz_text
from wavescribe.radio.roles import RoleError
from wavescribe.radio.service import RadioError
from wavescribe.ready import mac_app
from wavescribe.registry import ModelError
from wavescribe.setup import SetupError
from wavescribe.terms import TermsError, TermsNeeded
from wavescribe.web import unexpected

if TYPE_CHECKING:
    from wavescribe.app import App

Handler = Callable[["App", re.Match[str], dict[str, str], Any], Any]
ROUTES: list[tuple[str, re.Pattern[str], Handler]] = []


def route[F: Handler](method: str, pattern: str) -> Callable[[F], F]:
    """Add the handler for ``method`` on ``pattern``; the handler keeps its own signature, so a
    caller such as /api/v1 may pass what only it gives (``kinds``)."""

    def add(fn: F) -> F:
        ROUTES.append((method, re.compile(f"^/api/manage{pattern}$"), fn))
        return fn

    return add


def dispatch(app: App, method: str, path: str, query: dict[str, str], body: Any) -> tuple[int, Any]:
    matched_path = False
    for m, pattern, fn in ROUTES:
        found = pattern.match(path)
        if not found:
            continue
        matched_path = True
        if m != method:
            continue
        try:
            return 200, fn(app, found, query, body)
        except (NotFound, UnknownReceiver) as e:
            return 404, {"error": str(e), **refusal.fields(e)}
        except TermsNeeded as e:  # the terms of use first (terms.py)
            return 409, {"error": str(e), "code": "terms"}
        except TermsError as e:
            status = 409 if e.code == "terms_changed" else 400
            return status, {"error": str(e), "code": e.code, **e.extra}
        except RadioError as e:  # carries what the page needs to ask (acknowledge, retune)
            # A receiver a scan or the tuner has; something that waits for the person's
            # confirmation, or one the stations file gives (radio/confirmations.py); a plan the
            # receivers changed under.
            status = (
                409
                if e.code in ("held", "unconfirmed", "in_file", "changed")
                else 404
                if e.code == "not_found"
                else 400
            )
            return status, {"error": str(e), "code": e.code, **e.extra}
        except RoleError as e:
            return (404 if e.code == "unknown_receiver" else 400), {"error": str(e), "code": e.code}
        except (ChangeError, AdminError, ConfigError, ModelError, SetupError, VideoError) as e:
            status = 409 if getattr(e, "code", None) == "terms" else 400  # as TermsNeeded
            return status, {"error": str(e), **refusal.fields(e)}
        except refusal.Refusal as e:  # any other: its sentence, and its code for the page's words
            status = 409 if e.code in ("terms", "unconfirmed") else 400
            return status, {"error": str(e), **refusal.fields(e)}
        except ValueError as e:  # a value the domain's checks turned down, in their words
            return 400, {"error": f"bad request: {e}"}
        except Exception as e:  # noqa: BLE001 - a fault of Wavescribe's own, never the request's
            return unexpected.answer(e, method, pattern.pattern[1:-1])
    return (405 if matched_path else 404), {"error": "no such endpoint"}


def _opens_a_receiver() -> None:
    """A route that opens a receiver waits for the terms of use (terms.py)."""
    terms.check("receiver")


def _body(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ChangeError("expected a JSON object", "bad_body")
    return body


# -- overview and status ----------------------------------------------------------------------


@route("GET", "/status")
def _status(app: App, m, q, b) -> Any:
    return app.status_view()


@route("GET", "/node")
def _node(app: App, m, q, b) -> Any:
    return {
        **app.node(),
        "settings": app.settings.get("node") or {},
        "lan": app.host not in ("127.0.0.1", "::1", "localhost"),
        "port": app.port,
        "tokens_required": app.tokens_required(),
        "mac_app": mac_app(),
    }


@route("POST", "/node")
def _set_node(app: App, m, q, b) -> Any:
    b = _body(b)
    return app.set_node(b.get("name"), b.get("public_url"))


@route("POST", "/retention")
def _retention(app: App, m, q, b) -> Any:
    return app.set_retention(_body(b))


# -- stations ---------------------------------------------------------------------------------


@route("GET", "/stations")
def _stations(app: App, m, q, b) -> Any:
    return {
        "stations": app.stations_view(),
        "errors": app.config_errors,
        "devices": [d.id for d in app.config.devices],
        "defaults": app.defaults_view(),
    }


@route("GET", "/home-language")
def _home_language(app: App, m, q, b) -> Any:
    """The home's languages: ``state`` (``unset``, ``none``: the original words only, or
    ``set``), ``translate_to`` and ``source`` (``page``, ``file`` or null)."""
    return app.home_language_view()


@route("POST", "/home-language")
def _set_home_language(app: App, m, q, b) -> Any:
    """``{"translate_to": ["fr"]}`` chooses them, ``[]`` the original words only; 400
    ``bad_language`` (field ``translate_to``) for what isn't a list of BCP-47 tags."""
    return app.set_home_language(dict(_body(b)))


# -- the first run (setup.py) ----------------------------------------------------------------


@route("GET", "/setup")
def _setup(app: App, m, q, b) -> Any:
    """The journey: ``steps`` (``id``, ``shown``, ``state``), ``next``, ``goals`` (each with
    ``chosen``), ``country``, ``spoken``, ``first_screen``, ``finished`` and ``in_use``."""
    return setup.journey(app)


@route("POST", "/setup/steps/(?P<id>[a-z_]+)")
def _setup_step(app: App, m, q, b) -> Any:
    """``{"state": "done" | "skipped" | null}``; 400 ``unknown_step`` or ``bad_state``."""
    return setup.set_step(app, m["id"], _body(b).get("state"))


@route("POST", "/setup/skip")
def _setup_skip(app: App, m, q, b) -> Any:
    """Skip every step not done: nothing else changes."""
    return setup.skip_all(app)


@route("POST", "/setup/restart")
def _setup_restart(app: App, m, q, b) -> Any:
    """Every step to do again; the choices stay."""
    return setup.restart(app)


@route("POST", "/setup/goals")
def _setup_goals(app: App, m, q, b) -> Any:
    """``{"goals": ["fm_radio", …]}``, [] for none; 400 ``bad_goals`` or ``unknown_goal``."""
    return setup.set_goals(app, _body(b).get("goals"))


@route("GET", "/setup/terms")
def _setup_terms(app: App, m, q, b) -> Any:
    """The terms of use: ``heading``, ``summary`` (the three lines above the text), ``question``,
    ``markdown``, ``sections``, ``version``, ``sha256``, and ``accepted``, ``changed``,
    ``accepted_at``, ``via``, ``accepted_previous``, ``required``, ``gates``."""
    return terms.view(app.settings)


@route("POST", "/setup/terms/accept")
def _setup_accept_terms(app: App, m, q, b) -> Any:
    """``{"version", "sha256"}`` of the text shown: the person's explicit acceptance, logged.
    409 ``terms_changed`` when it isn't the text here now (with its version and sha256)."""
    b = _body(b)
    via = b.get("via") if b.get("via") in ("page", "cli") else "api"
    return app.accept_terms(b.get("version"), b.get("sha256"), via=via)


@route("GET", "/setup/where")
def _setup_where(app: App, m, q, b) -> Any:
    """The country chosen, a suggestion from this Mac's settings, the countries by name
    (``lang``: the language of the names), the region and its bands, and the notes (none)."""
    return setup.where_view(app, q.get("lang"))


@route("POST", "/setup/where")
def _setup_set_where(app: App, m, q, b) -> Any:
    """``{"country": "NZ"}`` (null clears it) also chooses the band plan's region; 400
    ``bad_country``."""
    return setup.set_country(app, _body(b).get("country"))


@route("GET", "/setup/languages")
def _setup_languages(app: App, m, q, b) -> Any:
    return setup.languages_view(app)


@route("POST", "/setup/languages")
def _setup_set_languages(app: App, m, q, b) -> Any:
    """``{"on_air": ["es-MX"]}``, ``"detect"`` (I don't know yet) or null: the languages on the
    air; the languages to read in are ``/home-language``'s. 400 ``bad_language``."""
    return setup.set_on_air(app, _body(b).get("on_air"))


@route("POST", "/setup/jobs/(?P<job>[a-z_]+)")
def _setup_job(app: App, m, q, b) -> Any:
    """``{"declined": true}`` declines a job knowingly (translation, rules_in_words, summaries),
    false takes it back; 400 ``not_declinable`` or ``bad_body``."""
    return setup.set_declined(app, m["job"], _body(b).get("declined"))


@route("GET", "/setup/kinds")
def _setup_kinds(app: App, m, q, b) -> Any:
    """Each kind of radio, its bands here, its rule and whether it is confirmed now. Nothing
    here confirms one: that is ``/radio/look_around`` with ``acknowledge``, the person's act."""
    return setup.kinds_view(app)


@route("GET", "/setup/receivers")
def _setup_receivers(app: App, m, q, b) -> Any:
    """The receiver step: each receiver's colour order, plugged in and free, antenna and place,
    role and whether it is the default; the dongles found but not set up."""
    return setup.receivers_view(app)


@route("GET", "/setup/ready")
def _setup_ready(app: App, m, q, b) -> Any:
    """Per goal chosen, whether it is ready on this Mac with no internet, and the downloads in
    order."""
    return setup.ready_view(app)


@route("GET", "/setup/downloads")
def _setup_downloads(app: App, m, q, b) -> Any:
    return app.setup_downloads.status()


@route("POST", "/setup/downloads")
def _setup_start_downloads(app: App, m, q, b) -> Any:
    """``{}`` downloads the ready order's missing models one batch after another; ``{"ids":
    […]}`` only those. 400 ``downloads_running``, ``nothing_to_download`` or ``bad_ids``."""
    return setup.start_downloads(app, _body(b).get("ids"))


@route("DELETE", "/setup/downloads")
def _setup_stop_downloads(app: App, m, q, b) -> Any:
    return app.setup_downloads.stop()


@route("GET", "/guides/videos")
def _guide_videos(app: App, m, q, b) -> Any:
    """The short videos for each screen this version lists, which are on this Mac, and their
    download (guide_videos.py). Read from this Mac's files: nothing is fetched to list them."""
    return app.videos.view()


@route("POST", "/guides/videos/download")
def _download_guide_videos(app: App, m, q, b) -> Any:
    """Download what of the set isn't on this Mac, as one download. Refused with code
    ``terms``, ``not_listed`` or ``no_room``."""
    return app.videos.start()


@route("POST", "/guides/videos/stop")
def _stop_guide_videos(app: App, m, q, b) -> Any:
    return app.videos.stop()


@route("DELETE", "/guides/videos")
def _remove_guide_videos(app: App, m, q, b) -> Any:
    """Remove the downloaded copy, never the videos that come with Wavescribe: ``freed_mb``.
    Refused with code ``downloading`` while they download."""
    return app.videos.remove()


@route("POST", "/stations")
def _add_station(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """A radio station or watch its receiver doesn't hear moves the receiver, and asks first
    when that leaves stations out (code ``retune``, as ``/radio/tune`` asks it); ``retune:
    true`` is the yes. ``kinds``: the kinds of radio the caller may be given (None: every
    kind), for the words of a loan it keeps."""
    b = dict(_body(b))
    start = bool(b.pop("start", False))
    retune = b.pop("retune", False)
    if not isinstance(retune, bool):
        raise ChangeError("retune must be true or false")
    return app.radio.add_station(b, start=start, retune=retune, kinds=kinds)


@route("POST", "/stations/(?P<id>[a-z0-9_-]+)")
def _update_station(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``kinds``: the kinds of radio the caller may be given (None: every kind); a change that
    leaves the station of another is refused."""
    return app.update_station(m["id"], _body(b), kinds=kinds)


@route("DELETE", "/stations/(?P<id>[a-z0-9_-]+)")
def _delete_station(app: App, m, q, b) -> Any:
    app.delete_station(m["id"])
    return {"ok": True}


@route("POST", "/stations/(?P<id>[a-z0-9_-]+)/(?P<action>start|stop)")
def _start_stop(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """A station its receiver doesn't hear moves the receiver to start, and asks first when
    that leaves stations out (code ``retune``, as ``/radio/tune`` asks it); ``retune: true`` is
    the yes. ``listen_only: true`` is for this run only; the saved mode stays. ``kinds``: as
    for adding one."""
    if m["action"] == "stop":
        app.stop_station(m["id"])
        return {"ok": True}
    b = b if isinstance(b, dict) else {}
    listen_only, retune = b.get("listen_only", False), b.get("retune", False)
    for key, value in (("listen_only", listen_only), ("retune", retune)):
        if not isinstance(value, bool):
            raise ChangeError(f"{key} must be true or false")
    return app.radio.start_station(m["id"], listen_only=listen_only, retune=retune, kinds=kinds)


@route("POST", "/probe")
def _probe(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.probe(app, str(b.get("url", "")).strip(), bool(b.get("detect", False)))


@route("POST", "/remote/probe")
def _remote_probe(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.remote_stations(str(b.get("url", "")), b.get("token") or None)


@route("POST", "/playlist")
def _playlist(app: App, m, q, b) -> Any:
    b = _body(b)
    return {"entries": admin.import_playlist(b.get("text"), b.get("url"))}


@route("GET", "/catalog/stations")
def _catalog_stations(app: App, m, q, b) -> Any:
    return admin.station_catalog(
        q.get("q", ""), q.get("language") or None, q.get("country") or None, q.get("online") == "1"
    )


@route("POST", "/catalog/stations/refresh")
def _catalog_refresh(app: App, m, q, b) -> Any:
    return admin.refresh_station_catalog()


# -- hearing an internet address before keeping it (trials.py) -------------------------------


@route("GET", "/hear")
def _trials(app: App, m, q, b) -> Any:
    return {"trials": app.trials.views()}


@route("POST", "/hear")
def _hear(app: App, m, q, b) -> Any:
    """Hear ``url`` (named ``name``) on the page's player before keeping it: no station, nothing
    written. ``replaced`` names the trial it stopped to make room, or is null."""
    terms.check("listen")  # it plays the stream
    b = _body(b)
    return app.trials.start(b.get("url"), b.get("name"))


@route("GET", "/hear/(?P<id>trial\\.[0-9a-f]{8})")
def _trial(app: App, m, q, b) -> Any:
    return {"trial": app.trials.view(m["id"])}


@route("DELETE", "/hear/(?P<id>trial\\.[0-9a-f]{8})")
def _trial_stop(app: App, m, q, b) -> Any:
    app.trials.stop(m["id"])
    return {"trial": None}


# -- stored text translated afterwards, on request (translate/later.py) ----------------------


@route("GET", "/translate-later")
def _later(app: App, m, q, b) -> Any:
    """The requests not finished, and those finished in the last ten minutes, oldest first."""
    return {"requests": app.later.view()}


@route("POST", "/stations/(?P<id>[a-z0-9_-]+)/translate-later")
def _translate_later(app: App, m, q, b) -> Any:
    """Translate the station's stored lines that have no translation, heard between ``since``
    and ``until`` (seconds since 1970; the last 24 hours by default), the newest first, at most
    ``limit`` (500), behind live work. 400 with ``code`` ``nothing_untranslated``,
    ``no_languages``, ``no_translator``, ``too_many``, ``bad_range`` or ``bad_limit``; 409
    ``terms`` until the terms of use are accepted."""
    terms.check("assistant")  # translating afterwards is processing, as a question is
    return {"request": app.translate_later(m["id"], _body(b))}


@route("DELETE", "/translate-later/(?P<id>[0-9a-f]{8})")
def _cancel_later(app: App, m, q, b) -> Any:
    """Stop a request: the line under way finishes, no other starts."""
    return {"request": app.cancel_later(m["id"])}


# -- models -----------------------------------------------------------------------------------


@route("GET", "/models")
def _models(app: App, m, q, b) -> Any:
    return admin.models_view(app)


@route("GET", "/recheck")
def _recheck(app: App, m, q, b) -> Any:
    """Whisper's second opinion on lines heard in another language (``App.recheck_view``)."""
    return app.recheck_view()


@route("POST", "/recheck")
def _set_recheck(app: App, m, q, b) -> Any:
    """``{"on": false}`` switches the re-check off, ``{"on": true}`` back on."""
    on = _body(b).get("on")
    if not isinstance(on, bool):
        raise ChangeError('expected {"on": true} or {"on": false}', "bad_body")
    return app.set_recheck(on)


@route("GET", "/models/plan")
def _models_plan(app: App, m, q, b) -> Any:
    """What to download for what the person wants on this Mac, job by job (``want``,
    ``languages``, ``into``; ``admin.models_plan``). Reads only: nothing is downloaded."""
    from wavescribe.asr.recheck import wanted

    return admin.models_plan(
        app.registry,
        q.get("want"),
        q.get("languages"),
        q.get("into"),
        recheck=wanted({"asr": app.settings.get("asr")}),
    )


@route("POST", "/models/chain")
def _chain(app: App, m, q, b) -> Any:
    b = _body(b)
    app.set_chain(str(b["capability"]), [str(i) for i in b["ids"]])
    return {"ok": True}


@route("POST", "/models/(?P<id>[A-Za-z0-9_.-]+)/fetch")
def _fetch(app: App, m, q, b) -> Any:
    """Start downloading a model the person chose: once it is under way, each job it does that
    was switched off in the first run is wanted again (``setup.model_chosen``)."""
    started = app.downloads.start(m["id"])
    setup.model_chosen(app, m["id"])
    return started


@route("POST", "/models/(?P<id>[A-Za-z0-9_.-]+)/stop")
def _stop_fetch(app: App, m, q, b) -> Any:
    """Stop a download the page started: state ``stopped`` with a ``note`` that says what the
    next download does with what is kept (or ``done``, when it finished first)."""
    return app.downloads.stop(m["id"])


@route("GET", "/models/(?P<id>[A-Za-z0-9_.-]+)/remove")
def _removal(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """What removing a model would free, and why it can't be removed now (``refusal``).
    ``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    return app.removal_view(m["id"], kinds=kinds)


@route("POST", "/models/(?P<id>[A-Za-z0-9_.-]+)/remove")
def _remove(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Remove a downloaded model: ``freed`` bytes. Refused with code ``in_use`` (and the
    ``stations`` that use it, ``translator``), ``downloading`` or ``not_installed``.
    ``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    return app.remove_model(m["id"], kinds=kinds)


@route("POST", "/models/(?P<id>[A-Za-z0-9_.-]+)/accept")
def _accept(app: App, m, q, b) -> Any:
    b = _body(b)
    admin.accept_model(app, m["id"], str(b.get("license", "")), bool(b.get("non_commercial")))
    return {"ok": True}


@route("GET", "/catalog/models")
def _catalog_models(app: App, m, q, b) -> Any:
    return {"results": admin.search_models(q.get("q", ""), q.get("capability", "asr"))}


@route("POST", "/catalog/models")
def _catalog_add(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.add_catalog_model(app, b["model"], str(b["capability"]))


# -- alerts -----------------------------------------------------------------------------------


@route("GET", "/rules")
def _rules(app: App, m, q, b) -> Any:
    return app.rules_view()


@route("POST", "/rules")
def _save_rule(app: App, m, q, b) -> Any:
    app.save_rule(_body(b))
    return app.rules_view()


@route("DELETE", "/rules/(?P<id>[a-z0-9_-]+)")
def _delete_rule(app: App, m, q, b) -> Any:
    app.delete_rule(m["id"])
    return app.rules_view()


@route("POST", "/rules/(?P<id>[a-z0-9_-]+)/enable")
def _enable_rule(app: App, m, q, b) -> Any:
    app.enable_rule(m["id"], bool(_body(b).get("on", True)))
    return app.rules_view()


@route("POST", "/rules/(?P<id>[a-z0-9_-]+)/mute")
def _mute_rule(app: App, m, q, b) -> Any:
    """``{"for": "hour" | "tomorrow" | "until_unmuted"}`` mutes the rule; ``{"for": null}``
    switches it back on (alerts/mute.py)."""
    b = _body(b)
    if "for" not in b:  # an empty body must not switch a mute off unasked
        raise ChangeError(
            'expected {"for": "hour", "tomorrow", "until_unmuted" or null}', "bad_body"
        )
    app.mute_rule(m["id"], None if b["for"] is None else str(b["for"]))
    return app.rules_view()


@route("POST", "/rules/try")
def _try_rules(app: App, m, q, b) -> Any:
    """The rules that ``text`` in ``language`` (required: nothing picks one) would match."""
    b = _body(b)
    language = b.get("language")
    if not isinstance(language, str) or not language:
        raise ChangeError(
            "language is needed: the language the text is in, as a BCP-47 tag, e.g. fr or pt-BR",
            "no_language",
            field="language",
        )
    return {"hits": app.try_rules(str(b.get("text", "")), language, b.get("station"))}


@route("POST", "/rules/suggest")
def _suggest(app: App, m, q, b) -> Any:
    b = _body(b)
    return suggest_terms(
        app, [str(t) for t in b.get("terms", [])], [str(x) for x in b.get("languages", [])]
    )


@route("POST", "/alerts/settings")
def _alert_settings(app: App, m, q, b) -> Any:
    b = _body(b)

    def mutate(a: dict[str, Any]) -> None:
        for key in ("delivery", "actions", "speak"):
            if key in b and isinstance(b[key], dict):
                a[key] = {**a.get(key, {}), **b[key]}
        if "sound" in b:  # valve, wood, system or none (alerts/sound.py); checked on reading
            a["sound"] = b["sound"]

    app.change_alerts(mutate)
    return app.rules_view()


@route("GET", "/digest/schedule")
def _digest_schedule(app: App, m, q, b) -> Any:
    """Digests on a schedule: what is set and where (``source``: ``page``, ``file`` or null),
    whether they run, when the next comes (``next_at``), and what they may be set to."""
    return app.digest_schedule_view()


@route("POST", "/digest/schedule")
def _set_digest_schedule(app: App, m, q, b) -> Any:
    """``{every_minutes, stations, language, speak, quiet_hours}`` as ``[digest]`` takes them,
    in place of alerts.toml's and at once; ``enabled: false`` switches them off. A refusal has
    the ``code`` and ``field`` of what to change (digest/schedule.py, ``parse_schedule``)."""
    return app.set_digest_schedule(_body(b))


@route("DELETE", "/digest/schedule")
def _reset_digest_schedule(app: App, m, q, b) -> Any:
    """Forget the page's schedule: alerts.toml's ``[digest]``, if any, runs again."""
    return app.reset_digest_schedule()


# -- outputs and feed tokens ------------------------------------------------------------------


@route("GET", "/outputs")
def _outputs(app: App, m, q, b) -> Any:
    return {**app.outputs_view(), "tokens": app.tokens_view()}


@route("POST", "/outputs")
def _save_output(app: App, m, q, b) -> Any:
    return app.save_output(_body(b))


@route("DELETE", "/outputs/(?P<id>[a-z0-9_-]+)")
def _delete_output(app: App, m, q, b) -> Any:
    app.delete_output(m["id"])
    return {"ok": True}


@route("POST", "/outputs/(?P<id>[a-z0-9_-]+)/test")
def _test_output(app: App, m, q, b) -> Any:
    terms.check("send")  # a test sends to the output's address
    return app.test_output(m["id"])


@route("GET", "/deliveries")
def _deliveries(app: App, m, q, b) -> Any:
    return {"deliveries": app.outputs.recent(q.get("output") or None)}


@route("POST", "/tokens")
def _create_token(app: App, m, q, b) -> Any:
    """``all_kept`` and ``remote`` are the person's choices for a token (``App.create_token``):
    only this machine reaches this route."""
    b = _body(b)
    for key in ("all_kept", "remote"):
        if not isinstance(b.get(key, False), bool):
            raise ChangeError(f"{key} must be true or false")
    return app.create_token(
        str(b.get("label", "")),
        [str(s) for s in b.get("scopes", [])],
        all_kept=b.get("all_kept", False),
        remote=b.get("remote", False),
    )


@route("DELETE", "/tokens/(?P<id>[a-f0-9]+)")
def _delete_token(app: App, m, q, b) -> Any:
    app.delete_token(m["id"])
    return {"ok": True}


# -- receivers --------------------------------------------------------------------------------


@route("GET", "/receivers")
def _receivers(app: App, m, q, b) -> Any:
    return admin.receivers_view(app, scan=q.get("scan") == "1")


@route("POST", "/receivers")
def _add_receiver(app: App, m, q, b) -> Any:
    return admin.add_device(app, _body(b))


@route("DELETE", "/receivers/(?P<id>[a-z0-9_-]+)")
def _delete_receiver(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    admin.delete_device(app, m["id"], kinds=kinds)
    return {"ok": True}


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)")
def _update_receiver(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``retune: true`` answers yes to the question a retune asks before it leaves stations out
    (code ``retune``, as ``/radio/tune`` asks it). ``antenna`` (an antenna's id, or null) says
    which antenna feeds it, and retunes nothing. ``kinds``: the kinds of radio the caller may be
    given (None, the page: every kind); the question names only stations of those."""
    b = dict(_body(b))
    retune = b.pop("retune", False)
    if not isinstance(retune, bool):
        raise ChangeError("retune must be true or false")
    return admin.update_device(app, m["id"], b, retune=retune, kinds=kinds)


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/move")
def _move_receiver(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``center_mhz``: where it goes; ``force: true`` moves it although that stops stations
    pinned to it (code ``pinned``). The answer says what stopped and started, and ``undo``.
    ``look: true`` lends it there to be looked at instead (``Ear.look_there``: ``take``,
    ``stop_look``; the answer is its ``loan``), its saved centre untouched. ``kinds``: the kinds
    of radio the caller may be given (None, the page: every kind)."""
    _opens_a_receiver()
    b = _body(b)
    flags = {k: b.get(k, False) for k in ("force", "look", "take", "stop_look")}
    for k, v in flags.items():
        if not isinstance(v, bool):
            raise ChangeError(f"{k} must be true or false")
    if flags["look"]:
        return app.ear.look_there(
            m["id"],
            b.get("center_mhz"),
            take=flags["take"],
            stop_look=flags["stop_look"],
            kinds=kinds,
        )
    centre = b.get("center_mhz")
    return admin.move_receiver(app, m["id"], centre, force=flags["force"], kinds=kinds)


@route("DELETE", "/receivers/(?P<id>[a-z0-9_-]+)/loan")
def _send_back(app: App, m, q, b) -> Any:
    """Send it back: a receiver lent to be looked at (or to Hear it, which stops) goes back
    where it is saved, and what it paused starts again. Code ``no_loan``."""
    return app.ear.send_back(m["id"])


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/loan/keep")
def _keep_loan(app: App, m, q, b) -> Any:
    """Keep it here: the lent receiver stays where it went, as a move (``moved``, ``stopped``,
    ``words``). Code ``no_loan``."""
    return app.ear.keep_loan(m["id"])


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/set-aside")
def _set_aside(app: App, m, q, b) -> Any:
    """``on``: true sets the receiver aside for another program (Wavescribe doesn't open it
    until it is taken back), false takes it back. The answer is the receiver, as the radio view
    lists it, and ``stopped``: what it ended there."""
    return admin.set_aside(app, m["id"], _body(b).get("on"))


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/undo")
def _undo_move(app: App, m, q, b) -> Any:
    return admin.undo_move(app, m["id"])


@route("GET", "/receivers/(?P<id>[a-z0-9_-]+)/spectrum")
def _spectrum(app: App, m, q, b) -> Any:
    return {"spectrum": admin.spectrum(app, m["id"])}


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/role")
def _receiver_role(app: App, m, q, b) -> Any:
    """``{"role": "look" | "stations" | "both" | null}``: what the receiver is for (null: the
    default). A preference: nothing stops or retunes. 400 ``bad_role``, 404
    ``unknown_receiver``."""
    return receiver_roles.set_role(app, m["id"], _body(b).get("role"))


@route("POST", "/receivers/(?P<id>[a-z0-9_-]+)/monitor")
def _monitor(app: App, m, q, b) -> Any:
    on = bool(_body(b).get("on", True))
    if on:
        _opens_a_receiver()
    admin.monitor(app, m["id"], on)
    return {"ok": True}


# -- radio: scan, what was heard, tune ---------------------------------------------------------


@route("GET", "/radio")
def _radio(app: App, m, q, b) -> Any:
    return app.radio.view(dongles=q.get("dongles") == "1")


@route("GET", "/radio/receivers/(?P<id>[a-z0-9_-]+)/waterfall")
def _waterfall(app: App, m, q, b) -> Any:
    """The receiver's waterfall since ``since`` (radio/views.py); a free one opens to be looked
    at."""
    since = q.get("since")
    try:
        t = float(since) if since not in (None, "") else None
    except ValueError:
        raise ChangeError("since is a time in seconds, as a row's first item gives it") from None
    return app.views.waterfall(m["id"], t)


@route("GET", "/radio/receivers/(?P<id>[a-z0-9_-]+)/check")
def _check(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """The receiver's last check of its setup, and what a check would do now (radio/check.py).
    ``kinds``: the kinds of radio the caller may be given
    (None, the page: every kind)."""
    return app.radio.check_view(m["id"], kinds=kinds)


@route("POST", "/radio/receivers/(?P<id>[a-z0-9_-]+)/check")
def _start_check(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Check the receiver's setup: its stations stop for a few seconds and start again.
    ``kinds``: the kinds of radio the caller may be given
    (None, the page: every kind)."""
    _opens_a_receiver()
    return app.radio.start_check(m["id"], kinds=kinds)


@route("DELETE", "/radio/receivers/(?P<id>[a-z0-9_-]+)/check")
def _cancel_check(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Stop the receiver's check: what it paused starts again. ``kinds``: the kinds of radio
    the caller may be given (None, the page: every kind)."""
    return app.radio.cancel_check(m["id"], kinds=kinds)


@route("GET", "/radio/marks")
def _marks(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """What the receivers' detectors saw between ``lo`` and ``hi`` MHz (radio/marking.py), those
    receiver ``receiver`` covers if it is given. The page asks about once a second. ``kinds``:
    the kinds of radio the caller may be given (None, the page: every kind)."""
    try:
        lo = float(q["lo"]) * 1e6 if q.get("lo") not in (None, "") else 0.0
        hi = float(q["hi"]) * 1e6 if q.get("hi") not in (None, "") else math.inf
    except ValueError:
        raise ChangeError("lo and hi must be numbers of MHz, e.g. ?lo=87.5&hi=108") from None
    receiver = q.get("receiver") or None
    if receiver is not None and not any(d.id == receiver for d in app.config.devices):
        raise AdminError(f"There is no receiver {receiver!r}.")
    return app.marks.view(lo, hi, receiver, kinds=kinds)


@route("GET", "/radio/events")
def _events(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """What happened on the radio over the last ``hours`` (1, 24 or 168; at most a week), or
    from ``since`` to ``until`` (seconds, at most a week apart), grouped by band
    (radio/history.py). A longer range is refused, as ``radio events --hours`` refuses it.
    ``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    from wavescribe.radio.history import LONGEST_S

    now = time.time()
    week = LONGEST_S / 3600
    try:
        until = float(q["until"]) if q.get("until") not in (None, "") else now
        since = float(q["since"]) if q.get("since") not in (None, "") else None
        hours = float(q.get("hours") or 1)
    except ValueError:
        raise ChangeError(
            "hours is a number of hours; since and until are times in seconds"
        ) from None
    if since is None:
        if not 0 < hours <= week:
            raise ChangeError(f"hours: more than 0 and at most {week:g} (a week)")
        since = until - hours * 3600
    if not (math.isfinite(since) and math.isfinite(until)) or since >= until:
        raise ChangeError("since must come before until")
    if until - since > LONGEST_S:
        raise ChangeError(f"since and until may be at most {week:g} hours (a week) apart")
    return app.history.view(since, until, kinds=kinds)


@route("DELETE", "/radio/marks/(?P<id>[0-9]{1,15})")
def _mark_forget(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Forget a mark (a ghost) until it is on the air again. ``kinds``: the kinds of radio the
    caller may be given (None, the page: every kind): a mark of another kind is none."""
    mark_id = int(m["id"])
    if not app.marks.dismiss(mark_id, kinds=kinds):
        raise NotFound(f"There is no mark {mark_id}.")
    return {"dismissed": mark_id}


@route("POST", "/radio/marks/(?P<id>[0-9]{1,15})/ignore")
def _mark_ignore(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Ignore a mark: it stays where it is, and is never called new (the page's "New here")."""
    return _ignoring(app, int(m["id"]), True, kinds)


@route("DELETE", "/radio/marks/(?P<id>[0-9]{1,15})/ignore")
def _mark_unignore(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Take back ignoring a mark."""
    return _ignoring(app, int(m["id"]), False, kinds)


def _ignoring(
    app: App, mark_id: int, on: bool, kinds: Collection[str] | None = None
) -> dict[str, Any]:
    """``kinds``: the kinds of radio the caller may be given (None, the page: every kind): a
    mark of another kind is none."""
    if not app.marks.ignore(mark_id, on, kinds=kinds):
        raise NotFound(f"There is no mark {mark_id}.")
    return {"id": mark_id, "ignored": on}


@route("POST", "/radio/policy/(?P<cls>[a-z]+)")
def _radio_policy(app: App, m, q, b) -> Any:
    app.radio.set_policy(m["cls"], _body(b))
    return app.radio.view()


@route("DELETE", "/radio/policy")
def _radio_policy_reset(app: App, m, q, b) -> Any:
    app.radio.reset_policies()
    return app.radio.view()


@route("POST", "/radio/region")
def _radio_region(app: App, m, q, b) -> Any:
    app.radio.set_region(_body(b).get("region") or None)
    return app.radio.view()


@route("POST", "/radio/look_around")
def _radio_look_around(app: App, m, q, b) -> Any:
    """Where to look around: ``{groups, acknowledge?}``, one class confirmed at a time; 409
    ``unconfirmed`` for a choice holding a class not confirmed (radio/service.py)."""
    return app.radio.set_look_around(_body(b))


@route("POST", "/radio/antennas")
def _add_antenna(app: App, m, q, b) -> Any:
    """``{name, kind, size_cm?, place?, chargers_near?, filtered?, range_mhz?, coated_glass?}``
    → ``{antenna}``; refused with code ``kind``, ``size``, ``place``, ``filtered`` or ``range``
    (radio/antennas.py)."""
    return admin.add_antenna(app, _body(b))


@route("GET", "/radio/antenna_kinds")
def _antenna_kinds(app: App, m, q, b) -> Any:
    """The catalogue of antennas, fetched once: ``{version, region, antenna_kinds,
    antenna_groups, texts}`` (radio/antennas.py ``catalogue``)."""
    return admin.antenna_catalogue(app)


@route("GET", "/radio/antenna_reach")
def _antenna_reach(app: App, m, q, b) -> Any:
    """``?kind=&size_cm=&place=&filtered=&range_mhz=&coated_glass=&receiver=`` → what that
    antenna would give, saved or not: ``{antenna, reach, tuned_mhz, texts}``."""
    return admin.antenna_reach(app, q)


@route("POST", "/radio/antennas/(?P<id>[a-z0-9_-]+)")
def _change_antenna(app: App, m, q, b) -> Any:
    return admin.change_antenna(app, m["id"], _body(b))


@route("DELETE", "/radio/antennas/(?P<id>[a-z0-9_-]+)")
def _delete_antenna(app: App, m, q, b) -> Any:
    """``{unlinked: [receiver ids]}``: the receivers it fed, which have no antenna now."""
    return admin.delete_antenna(app, m["id"])


@route("GET", "/radio/scan")
def _radio_scan_status(app: App, m, q, b) -> Any:
    return {"scan": app.radio.scan_status()}


@route("POST", "/radio/scan")
def _radio_scan(app: App, m, q, b) -> Any:
    _opens_a_receiver()
    return {"scan": app.radio.start_scan(_body(b))}


@route("DELETE", "/radio/scan")
def _radio_scan_cancel(app: App, m, q, b) -> Any:
    app.radio.cancel_scan()
    return {"scan": app.radio.scan_status()}


@route("GET", "/radio/confirmations")
def _radio_confirmations(app: App, m, q, b) -> Any:
    """What the person confirmed for each kind of radio, and the sentence of each confirmation
    (radio/confirmations.py)."""
    return app.radio.confirmations()


def _by(b: Any) -> str:
    """Where a confirmation was given, as it is recorded: the page, or ``{"by": "cli"}`` from
    ``wavescribe radio confirm`` on this machine. Nothing else is taken."""
    return "cli" if isinstance(b, dict) and b.get("by") == "cli" else "page"


@route("POST", "/radio/confirmations/(?P<kind>[a-z]+)/(?P<act>[a-z_]+)")
def _radio_confirm(app: App, m, q, b) -> Any:
    """The person confirms ``act`` on ``kind`` (its sentence, ``says``), with their own act on
    the page or in the CLI: nothing confirms it for them."""
    return app.radio.confirm(m["kind"], m["act"], _by(b))


@route("DELETE", "/radio/confirmations/(?P<kind>[a-z]+)/(?P<act>[a-z_]+)")
def _radio_withdraw(app: App, m, q, b) -> Any:
    """Take a confirmation back; the answer says what that stopped."""
    return app.radio.withdraw_confirmation(m["kind"], m["act"], _by(b))


@route("GET", "/radio/look")
def _radio_look_status(app: App, m, q, b) -> Any:
    return {"look": app.radio.look_view()}


@route("POST", "/radio/look")
def _radio_look(app: App, m, q, b) -> Any:
    """Look around with every free receiver, or only ``receivers``: ``{groups?, rds?, walk?,
    receivers?, places?}`` (radio/look.py, radio/walk.py); ``places`` checks those again."""
    _opens_a_receiver()
    return {"look": app.radio.start_look(_body(b))}


@route("DELETE", "/radio/look")
def _radio_look_cancel(app: App, m, q, b) -> Any:
    app.radio.cancel_look()
    return {"look": app.radio.look_status()}


@route("GET", "/radio/plan")
def _radio_plan(app: App, m, q, b) -> Any:
    """What you can follow from here: the finds and a plan for the receivers (radio/plan.py);
    ``all`` for everything heard, ``finds`` (ids, comma-separated) for a choice."""
    from wavescribe.radio import plan

    return plan.view(app, q)


@route("POST", "/radio/plan")
def _radio_plan_keep(app: App, m, q, b) -> Any:
    """Follow the finds chosen: ``{finds, languages?, acknowledge?, plan?}`` (radio/plan.py)."""
    from wavescribe.radio import plan

    return plan.keep(app, _body(b))


@route("POST", "/radio/tune")
def _radio_tune(app: App, m, q, b) -> Any:
    _opens_a_receiver()
    return app.radio.tune(_body(b))


@route("GET", "/radio/scans")
def _radio_still(app: App, m, q, b) -> Any:
    """A still picture of ``lo`` to ``hi`` MHz from the saved scans (radio/stills.py)."""
    try:
        lo, hi = float(q["lo"]), float(q["hi"])
    except (KeyError, TypeError, ValueError):
        raise ChangeError(
            "give lo and hi, the stretch of the dial in MHz, e.g. ?lo=87.5&hi=108"
        ) from None
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise ChangeError("lo and hi must be numbers of MHz, e.g. ?lo=87.5&hi=108")
    catalog = app.radio.catalog  # this run's scans whole, private radio included
    return {"scan": stills.still(catalog.root / "scans", lo, hi, catalog.recent_scans())}


# -- what plays by hand: the ear (radio/ear.py) -----------------------------------------------


@route("GET", "/ear")
def _ear(app: App, m, q, b) -> Any:
    return {"ear": app.ear.view()}


@route("POST", "/ear")
def _ear_play(app: App, m, q, b) -> Any:
    """Hear a frequency, replacing what plays: on a receiver that holds it, else on one
    borrowed for it (``take``, ``stop_look``; radio/ear.py)."""
    return {"ear": app.ear.play(_body(b))}


@route("POST", "/ear/keep")
def _ear_keep(app: App, m, q, b) -> Any:
    """The receiver lent to the ear stays where it went, as a move of the person's."""
    return app.ear.keep()


@route("GET", "/ear/take")
def _ear_take(app: App, m, q, b) -> Any:
    return {"take": app.ear.take()}


@route("POST", "/ear/take")
def _ear_take_set(app: App, m, q, b) -> Any:
    """``{take}``: "ask" before a receiver is taken from what it runs, or "always"."""
    return app.ear.set_take(_body(b).get("take"), "page")


@route("DELETE", "/ear")
def _ear_stop(app: App, m, q, b) -> Any:
    app.ear.stop()
    return {"ear": None}


@route("POST", "/ear/scan")
def _ear_scan(app: App, m, q, b) -> Any:
    """Hear whoever talks: ``{freqs_mhz, mode, channel_khz?, threshold_db?, hold_s?,
    acknowledge?, receiver?}`` plays whichever of those channels someone talks on, on a receiver
    whose window holds them, replacing what plays."""
    return {"ear": app.ear.scan(_body(b))}


@route("DELETE", "/ear/scan")
def _ear_scan_stop(app: App, m, q, b) -> Any:
    """Hear whoever talks ends; the ear goes on hearing the channel it is on."""
    return {"ear": app.ear.stop_scan()}


@route("POST", "/ear/scan/lockout")
def _ear_scan_lockout(app: App, m, q, b) -> Any:
    """``{mhz, on}``: skip (or stop skipping) one channel of Hear whoever talks."""
    return {"ear": app.ear.lock_out(_body(b))}


# -- listening by hand (radio/live.py) ---------------------------------------------------------


@route("GET", "/live")
def _live_all(app: App, m, q, b) -> Any:
    return {"receivers": [app.live.state(d.id) for d in app.config.devices]}


@route("GET", "/live/(?P<id>[a-z0-9_-]+)")
def _live_state(app: App, m, q, b) -> Any:
    """Polled a few times a second while a receiver tuned by hand is shown: keeps the
    receiver open and the waterfall computed (``lo``/``hi`` in MHz zoom it)."""
    return app.live.state(m["id"], lo_mhz=q.get("lo"), hi_mhz=q.get("hi"), watch=True)


@route("POST", "/live/(?P<id>[a-z0-9_-]+)")
def _live_tune(app: App, m, q, b) -> Any:
    _opens_a_receiver()
    return app.live.tune(m["id"], _body(b))


@route("DELETE", "/live/(?P<id>[a-z0-9_-]+)")
def _live_close(app: App, m, q, b) -> Any:
    app.live.close(m["id"])
    return app.live.state(m["id"])


@route("POST", "/live/(?P<id>[a-z0-9_-]+)/scan")
def _live_scan(app: App, m, q, b) -> Any:
    _opens_a_receiver()
    return app.live.start_scan(m["id"], _body(b))


@route("DELETE", "/live/(?P<id>[a-z0-9_-]+)/scan")
def _live_scan_stop(app: App, m, q, b) -> Any:
    return app.live.stop_scan(m["id"])


@route("POST", "/live/(?P<id>[a-z0-9_-]+)/lockout")
def _live_lockout(app: App, m, q, b) -> Any:
    b = _body(b)
    return app.live.lock_out(m["id"], b["mhz"], bool(b.get("on", True)))


@route("POST", "/live/(?P<id>[a-z0-9_-]+)/station")
def _live_station(app: App, m, q, b) -> Any:
    return app.live.make_station(m["id"], _body(b))


@route("POST", "/radio/heard/(?P<freq>[0-9]+)")
def _radio_name(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Name what the scans found at a frequency. ``kinds``: the kinds of radio the caller may
    be given (None, the page: every kind): another kind's frequency is refused (not_given)."""
    from wavescribe.radio import found

    name = _body(b).get("name")
    if name is not None and not isinstance(name, str):
        raise ChangeError(
            "A name is words: send it as text, or null to clear it.", "bad_name", field="name"
        )
    try:
        found.name_heard(app, int(m["freq"]), (name or "").strip() or None, kinds=kinds)
    except KeyError:
        mhz = mhz_text(int(m["freq"]) / 1e6)
        raise NotFound(f"The scans found nothing at {mhz} MHz: name one they found.") from None
    return {"ok": True}


@route("GET", "/radio/notes")
def _radio_notes(app: App, m, q, b) -> Any:
    return {"notes": sorted(app.radio.catalog.notes().values(), key=lambda n: n["freq_hz"])}


@route("POST", "/radio/notes/(?P<freq>[0-9]+)")
def _radio_note(app: App, m, q, b) -> Any:
    """Name a frequency, note something about it, tag it (a watch's catches show it). A field
    left out stays as it is; "" or [] clears it."""
    b = _body(b)
    for key in ("name", "note"):
        if b.get(key) is not None and not isinstance(b[key], str):
            raise ChangeError(f"'{key}' is text")
    tags = b.get("tags")
    if tags is not None and not (isinstance(tags, list) and all(isinstance(t, str) for t in tags)):
        raise ChangeError("'tags' is a list of words")
    from wavescribe.dsp import check_tunable
    from wavescribe.radio.watch import on_raster

    try:
        check_tunable(int(m["freq"]))  # in the words `radio note` uses
    except ValueError as e:
        raise ChangeError(str(e)) from None
    hz = on_raster(int(m["freq"]), app.radio.region()[0])
    return app.radio.catalog.note(hz, name=b.get("name"), note=b.get("note"), tags=tags)


@route("GET", "/radio/found")
def _found(app: App, m, q, b) -> Any:
    """Everything found and every place saved by hand, newest first (radio/found.py), of one
    ``band`` if given, ``limit`` rows (at most 1000) from ``offset``."""
    from wavescribe.radio import found

    return found.page(found.of_app(app), **_found_page(q))


def _found_page(q: dict[str, Any]) -> dict[str, Any]:
    from wavescribe.radio.found import LIMIT

    try:
        limit = int(q.get("limit") or LIMIT)
        offset = int(q.get("offset") or 0)
    except ValueError:
        raise ChangeError("limit and offset are whole numbers") from None
    return {"band": q.get("band") or None, "limit": limit, "offset": offset}


@route("POST", "/radio/found")
def _found_save(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Save a place by hand to look at later (``mhz``, with a ``name`` and a ``note`` if
    given): it is listed in Found, marked as yours. Saved is not listened to. ``kinds``: the
    kinds of radio the caller may be given (None, the page: every kind): another kind's
    frequency is refused (not_given)."""
    from wavescribe.dsp import check_tunable
    from wavescribe.radio import found
    from wavescribe.radio.watch import on_raster

    b = _body(b)
    for key in ("name", "note"):
        if b.get(key) is not None and not isinstance(b[key], str):
            raise ChangeError(f"'{key}' is text")
    try:
        hz = round(float(b["mhz"]) * 1e6)
    except (KeyError, TypeError, ValueError):
        raise ChangeError("Say where, in MHz: for example 145.5.") from None
    try:
        check_tunable(hz)  # in the words `radio note` uses
    except ValueError as e:
        raise ChangeError(str(e)) from None
    hz = on_raster(hz, app.radio.region()[0])
    return {"saved": found.save(app, hz, name=b.get("name"), note=b.get("note"), kinds=kinds)}


@route("DELETE", "/radio/found/(?P<id>[0-9]{1,12})")
def _found_forget(app: App, m, q, b) -> Any:
    """Forget one place of Found by its ``id`` (its frequency in Hz): its mark until it is on
    the air again, what the scans found there, and that it was saved by hand."""
    from wavescribe.radio import found

    try:
        row = found.find(found.of_app(app), int(m["id"]))
    except KeyError:
        raise NotFound(
            f"Nothing was found or saved at {mhz_text(int(m['id']) / 1e6)} MHz."
        ) from None
    return found.forget(app, row)


@route("POST", "/radio/found/check")
def _found_check(app: App, m, q, b) -> Any:
    """Look again at the places of Found given by ``ids``, and only them, with ``receivers``
    if given (``RadioService.check_places``)."""
    from wavescribe.radio import found

    b = _body(b)
    ids, receivers = b.get("ids"), b.get("receivers")
    if not (isinstance(ids, list) and ids and all(isinstance(i, int) for i in ids)):
        raise ChangeError("'ids' is a list of places from Found (their ids)")
    listed = isinstance(receivers, list) and all(isinstance(r, str) for r in receivers)
    if receivers is not None and not listed:
        raise ChangeError("'receivers' is a list of receiver ids")
    rows = found.of_app(app)
    chosen = []
    for i in ids:
        try:
            chosen.append(found.find(rows, i))
        except KeyError:
            raise NotFound(f"Nothing was found or saved at {mhz_text(i / 1e6)} MHz.") from None
    return found.check(app, chosen, receivers)


@route("DELETE", "/radio/heard(?:/(?P<freq>[0-9]+))?")
def _radio_forget(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Forget what the scans found at a frequency, or all they found. ``kinds``: the kinds of
    radio the caller may be given (None, the page: every kind): another kind's frequency is
    refused (not_given), and forgetting all forgets only what is of those kinds."""
    from wavescribe.radio import found

    found.forget_heard(app, int(m["freq"]) if m["freq"] else None, kinds=kinds)
    return {"ok": True}


@route("GET", "/radio/achievements")
def _radio_achievements(app: App, m, q, b) -> Any:
    """Every achievement in its order, with when it was reached or null (radio/achievements.py).
    Read only: Wavescribe sets them itself, and no route does."""
    reached = app.store.achievements_reached() if app.store is not None else {}
    return {"achievements": achievements.listing(reached)}


# -- helpers that use the LLM -----------------------------------------------------------------


def suggest_terms(app: App, terms: list[str], languages: list[str]) -> dict[str, Any]:
    """The user's keywords in each station language, from the LLM, for them to check
    (rules/suggest.py): per language the words or why there are none, and how many in all.
    When no word came back at all the answer is a refusal that says why, with the same fields
    beside it, so nothing reads as suggestions added."""
    import json

    from wavescribe.rules import suggest

    terms = [t.strip() for t in terms if t.strip()][: suggest.MAX_TERMS]
    langs = [x for x in dict.fromkeys(languages) if x][: suggest.MAX_LANGUAGES]
    if not terms or not langs:
        raise ChangeError("give some words and at least one language")
    from wavescribe import terms as terms_of_use

    terms_of_use.check("assistant", carrying_on=True)  # a model writes them: processing
    mt = app.plan.mt
    if not app.assistant.available():
        using = f"; this run translates with {mt[0].id}" if mt else ""
        raise ChangeError(f"suggestions need an LLM{using}", suggest.NO_LLM)
    out = suggest.suggest(
        lambda run, **how: app.assistant.request_llm(run, "suggest", 0.4, **how), terms, langs
    )
    out["note"] = json.dumps(terms, ensure_ascii=False)
    out["at"] = time.time()
    if not out["count"]:
        whys = {e["why"] for e in out["languages"].values()}
        code = suggest.NO_LLM if whys == {suggest.NO_LLM} else "no_suggestions"
        raise ChangeError(out.pop("message"), code, **out)
    return out


# -- where jobs run: built in, a model program, online (outside/) -----------------------------


def _jobs_call(fn: Callable[[], Any]) -> Any:
    """A refusal that waits for a kind's confirmation is answered as the radio's are: 409, with
    the sentence and the call that confirms it."""
    from wavescribe.outside.manage import JobError
    from wavescribe.radio.confirmations import Unconfirmed

    try:
        return fn()
    except JobError as e:
        raise ChangeError(str(e), e.code) from None
    except Unconfirmed as e:
        raise RadioError(str(e), e.code, **e.extra) from None


@route("GET", "/jobs")
def _jobs(app: App, m, q, b) -> Any:
    """Where each job runs and how it fares, the model programs known, and which kinds of radio
    may go online. A key is only said to be set, where, and its last four characters."""
    from wavescribe.outside import manage

    return manage.view(app)


@route("POST", "/jobs/(?P<job>[a-z_]+)")
def _set_job(app: App, m, q, b) -> Any:
    """``{source, address?, model?, program?, mine?, plain_http?, fallback?}``; refused with
    code ``bad_source`` or ``unknown_job`` (outside/source.py)."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_job(app, m["job"], _body(b)))


@route("POST", "/jobs/(?P<job>[a-z_]+)/key")
def _set_job_key(app: App, m, q, b) -> Any:
    """``{key}``, kept in the Keychain (or an owner-only file) for the job's host; the answer
    never holds it, and no route reads it back. Code ``bad_key`` or ``no_source``."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_key(app, m["job"], _body(b)))


@route("DELETE", "/jobs/(?P<job>[a-z_]+)/key")
def _forget_job_key(app: App, m, q, b) -> Any:
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.forget_key(app, m["job"]))


@route("POST", "/jobs/(?P<job>[a-z_]+)/test")
def _test_job(app: App, m, q, b) -> Any:
    """One small request holding no radio text: whether the source answers and knows the
    model."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.test(app, m["job"]))


@route("POST", "/online/(?P<cls>[a-z]+)")
def _set_online(app: App, m, q, b) -> Any:
    """``{on}``: whether what this kind of radio says may go to a model online, with a
    ``warning`` when turned on. Codes ``unconfirmed``, ``fixed``, ``unknown_class``."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_online(app, m["cls"], _body(b).get("on")))


@route("POST", "/programs/look")
def _look_for_programs(app: App, m, q, b) -> Any:
    """The model programs answering on this Mac now: asked of 127.0.0.1 and ::1 only, on the
    ports programs.toml lists, and only when the person asks."""
    from wavescribe.outside import manage

    return manage.look()
