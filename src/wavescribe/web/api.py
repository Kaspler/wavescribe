# SPDX-License-Identifier: Apache-2.0
"""What several ``/api/v1`` routes run (web/v1/, through ``table.handled_by``): each handler
takes ``(app, match, query, body)`` and answers JSON-able, or refuses with its sentence and code
(wavescribe/refusal.py), which /api/v1 answers as it answers every refusal. The page's own
routes that once called them are gone (docs/API.md).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any

from wavescribe import admin, setup, terms
from wavescribe.admin import AdminError
from wavescribe.app import ChangeError, NotFound
from wavescribe.radio import achievements, stills
from wavescribe.radio.bandplan import mhz_text
from wavescribe.radio.service import RadioError
from wavescribe.ready import mac_app

if TYPE_CHECKING:
    from wavescribe.app import App


def _opens_a_receiver() -> None:
    """Opening a receiver waits for the terms of use as they are now (terms.py), as a route's
    ``gate`` does: for a call that opens one only with some bodies (a spectrum turned on)."""
    terms.check("receiver")


def _body(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ChangeError("expected a JSON object", "bad_body")
    return body


# -- overview and status ----------------------------------------------------------------------


def _node(app: App, m, q, b) -> Any:
    return {
        **app.node(),
        "settings": app.settings.get("node") or {},
        "lan": app.host not in ("127.0.0.1", "::1", "localhost"),
        "port": app.port,
        "tokens_required": app.tokens_required(),
        "mac_app": mac_app(),
    }


def _set_node(app: App, m, q, b) -> Any:
    b = _body(b)
    return app.set_node(b.get("name"), b.get("public_url"))


def _retention(app: App, m, q, b) -> Any:
    return app.set_retention(_body(b))


# -- stations ---------------------------------------------------------------------------------


def _home_language(app: App, m, q, b) -> Any:
    """The home's languages: ``state`` (``unset``, ``none``: the original words only, or
    ``set``), ``translate_to`` and ``source`` (``page``, ``file`` or null)."""
    return app.home_language_view()


def _set_home_language(app: App, m, q, b) -> Any:
    """``{"translate_to": ["fr"]}`` chooses them, ``[]`` the original words only; 400
    ``bad_language`` (field ``translate_to``) for what isn't a list of BCP-47 tags."""
    return app.set_home_language(dict(_body(b)))


# -- the first run (setup.py) ----------------------------------------------------------------


def _guide_videos(app: App, m, q, b) -> Any:
    """The short videos for each screen this version lists, which are on this Mac, and their
    download (guide_videos.py). Read from this Mac's files: nothing is fetched to list them."""
    return app.videos.view()


def _download_guide_videos(app: App, m, q, b) -> Any:
    """Download what of the set isn't on this Mac, as one download. Refused with code
    ``terms``, ``not_listed`` or ``no_room``."""
    return app.videos.start()


def _stop_guide_videos(app: App, m, q, b) -> Any:
    return app.videos.stop()


def _remove_guide_videos(app: App, m, q, b) -> Any:
    """Remove the downloaded copy, never the videos that come with Wavescribe: ``freed_mb``.
    Refused with code ``downloading`` while they download."""
    return app.videos.remove()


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


def _update_station(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``kinds``: the kinds of radio the caller may be given (None: every kind); a change that
    leaves the station of another is refused. ``acknowledge`` is no field of a change, here as
    in /api/v1: it named no kind, so a tick sent for one kind could confirm another (the region
    changed back meanwhile). A kind is confirmed by its own call, ``/api/v1/stations/{id}/
    confirm`` (``follow_region`` for a station a change of region kept stricter) or the kind's
    ``/radio/confirmations/{kind}/listen``."""
    body = {k: v for k, v in _body(b).items() if k != "acknowledge"}
    return app.update_station(m["id"], body, kinds=kinds)


def _delete_station(app: App, m, q, b) -> Any:
    app.delete_station(m["id"])
    return {"ok": True}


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


def _probe(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.probe(app, str(b.get("url", "")).strip(), bool(b.get("detect", False)))


def _remote_probe(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.remote_stations(str(b.get("url", "")), b.get("token") or None)


def _playlist(app: App, m, q, b) -> Any:
    b = _body(b)
    return {"entries": admin.import_playlist(b.get("text"), b.get("url"))}


def _catalog_refresh(app: App, m, q, b) -> Any:
    return admin.refresh_station_catalog()


# -- hearing an internet address before keeping it (trials.py; /api/v1/hear) -----------------


def _trials(app: App, m, q, b) -> Any:
    return {"trials": app.trials.views()}


def _hear(app: App, m, q, b) -> Any:
    """Hear ``url`` (named ``name``) on the page's player before keeping it: no station, nothing
    written. ``replaced`` names the trial it stopped to make room, or is null."""
    terms.check("listen")  # it plays the stream
    b = _body(b)
    return app.trials.start(b.get("url"), b.get("name"))


def _trial(app: App, m, q, b) -> Any:
    return {"trial": app.trials.view(m["id"])}


def _trial_stop(app: App, m, q, b) -> Any:
    app.trials.stop(m["id"])
    return {"trial": None}


# -- stored text translated afterwards, on request (translate/later.py) ----------------------


# -- models -----------------------------------------------------------------------------------


def _models(app: App, m, q, b) -> Any:
    return admin.models_view(app)


def _recheck(app: App, m, q, b) -> Any:
    """Whisper's second opinion on lines heard in another language (``App.recheck_view``)."""
    return app.recheck_view()


def _set_recheck(app: App, m, q, b) -> Any:
    """``{"on": false}`` switches the re-check off, ``{"on": true}`` back on."""
    on = _body(b).get("on")
    if not isinstance(on, bool):
        raise ChangeError('expected {"on": true} or {"on": false}', "bad_body")
    return app.set_recheck(on)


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


def _chain(app: App, m, q, b) -> Any:
    b = _body(b)
    app.set_chain(str(b["capability"]), [str(i) for i in b["ids"]])
    return {"ok": True}


def _fetch(app: App, m, q, b) -> Any:
    """Start downloading a model the person chose: once it is under way, each job it does that
    was switched off in the first run is wanted again (``setup.model_chosen``)."""
    started = app.downloads.start(m["id"])
    setup.model_chosen(app, m["id"])
    return started


def _stop_fetch(app: App, m, q, b) -> Any:
    """Stop a download the page started: state ``stopped`` with a ``note`` that says what the
    next download does with what is kept (or ``done``, when it finished first)."""
    return app.downloads.stop(m["id"])


def _removal(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """What removing a model would free, and why it can't be removed now (``refusal``).
    ``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    return app.removal_view(m["id"], kinds=kinds)


def _remove(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Remove a downloaded model: ``freed`` bytes. Refused with code ``in_use`` (and the
    ``stations`` that use it, ``translator``), ``downloading`` or ``not_installed``.
    ``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    return app.remove_model(m["id"], kinds=kinds)


def _accept(app: App, m, q, b) -> Any:
    b = _body(b)
    admin.accept_model(app, m["id"], str(b.get("license", "")), bool(b.get("non_commercial")))
    return {"ok": True}


def _catalog_models(app: App, m, q, b) -> Any:
    return {"results": admin.search_models(q.get("q", ""), q.get("capability", "asr"))}


def _catalog_add(app: App, m, q, b) -> Any:
    b = _body(b)
    return admin.add_catalog_model(app, b["model"], str(b["capability"]))


# -- alerts -----------------------------------------------------------------------------------


def _rules(app: App, m, q, b) -> Any:
    return app.rules_view()


def _save_rule(app: App, m, q, b) -> Any:
    app.save_rule(_body(b))
    return app.rules_view()


def _delete_rule(app: App, m, q, b) -> Any:
    app.delete_rule(m["id"])
    return app.rules_view()


def _enable_rule(app: App, m, q, b) -> Any:
    app.enable_rule(m["id"], bool(_body(b).get("on", True)))
    return app.rules_view()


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


def _suggest(app: App, m, q, b) -> Any:
    b = _body(b)
    return suggest_terms(
        app, [str(t) for t in b.get("terms", [])], [str(x) for x in b.get("languages", [])]
    )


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


def _digest_schedule(app: App, m, q, b) -> Any:
    """Digests on a schedule: what is set and where (``source``: ``page``, ``file`` or null),
    whether they run, when the next comes (``next_at``), and what they may be set to."""
    return app.digest_schedule_view()


def _set_digest_schedule(app: App, m, q, b) -> Any:
    """``{every_minutes, stations, language, speak, quiet_hours}`` as ``[digest]`` takes them,
    in place of alerts.toml's and at once; ``enabled: false`` switches them off. A refusal has
    the ``code`` and ``field`` of what to change (digest/schedule.py, ``parse_schedule``)."""
    return app.set_digest_schedule(_body(b))


def _reset_digest_schedule(app: App, m, q, b) -> Any:
    """Forget the page's schedule: alerts.toml's ``[digest]``, if any, runs again."""
    return app.reset_digest_schedule()


# -- outputs and feed tokens ------------------------------------------------------------------


def _save_output(app: App, m, q, b) -> Any:
    return app.save_output(_body(b))


def _delete_output(app: App, m, q, b) -> Any:
    app.delete_output(m["id"])
    return {"ok": True}


def _test_output(app: App, m, q, b) -> Any:
    terms.check("send")  # a test sends to the output's address
    return app.test_output(m["id"])


def _deliveries(app: App, m, q, b) -> Any:
    return {"deliveries": app.outputs.recent(q.get("output") or None)}


# -- receivers --------------------------------------------------------------------------------


def _add_receiver(app: App, m, q, b) -> Any:
    return admin.add_device(app, _body(b))


def _delete_receiver(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """``kinds``: the kinds of radio the caller may be given (None, the page: every kind)."""
    admin.delete_device(app, m["id"], kinds=kinds)
    return {"ok": True}


def _update_receiver(
    app: App, m: dict[str, str], q: object, b: object, *, kinds: Collection[str] | None = None
) -> dict[str, Any]:
    """``retune: true`` answers yes to the question a retune asks before it leaves stations out
    (code ``retune``, as ``/radio/tune`` asks it). ``antenna`` (an antenna's id, or null) says
    which antenna feeds it, and retunes nothing. ``kinds``: the kinds of radio the caller may be
    given (None, the page: every kind); the question names only stations of those. Only a
    new centre or sample rate (``admin.retunes``) waits for changed terms of use."""
    b = dict(_body(b))
    retune = b.pop("retune", False)
    if not isinstance(retune, bool):
        raise ChangeError("retune must be true or false")
    if admin.retunes(app, m["id"], b):
        _opens_a_receiver()
    return admin.update_device(app, m["id"], b, retune=retune, kinds=kinds)


def _move_receiver(
    app: App, m: dict[str, str], q: object, b: object, *, kinds: Collection[str] | None = None
) -> dict[str, Any]:
    """``center_mhz``: where it goes; ``force: true`` moves it although that stops stations
    pinned to it (code ``pinned``). The answer says what stopped and started, and ``undo``.
    ``look: true`` lends it there to be looked at instead (``Ear.look_there``: ``take``,
    ``stop_look``; the answer is its ``loan``), its saved centre untouched. ``kinds``: the kinds
    of radio the caller may be given (None, the page: every kind). The terms of use come
    first, at its route (``gate``)."""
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


def _monitor(app: App, m, q, b) -> Any:
    on = bool(_body(b).get("on", True))
    if on:
        _opens_a_receiver()
    admin.monitor(app, m["id"], on)
    return {"ok": True}


# -- radio: scan, what was heard, tune ---------------------------------------------------------


def _waterfall(app: App, m, q, b) -> Any:
    """The receiver's waterfall since ``since`` (radio/views.py); a free one opens to be looked
    at."""
    since = q.get("since")
    try:
        t = float(since) if since not in (None, "") else None
    except ValueError:
        raise ChangeError("since is a time in seconds, as a row's first item gives it") from None
    return app.views.waterfall(m["id"], t)


def _check(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """The receiver's last check of its setup, and what a check would do now (radio/check.py).
    ``kinds``: the kinds of radio the caller may be given
    (None, the page: every kind)."""
    return app.radio.check_view(m["id"], kinds=kinds)


def _start_check(
    app: App,
    m: Mapping[str, str],  # the path's parts: only v1 calls it (v1/radio.py)
    q: dict[str, str],
    b: object,
    *,
    kinds: Collection[str] | None = None,
) -> Any:  # allowed: the JSON that v1 answers with
    """Check the receiver's setup: its stations stop for a few seconds and start again.
    ``kinds``: the kinds of radio the caller may be given
    (None, the page: every kind). The API's route asks for the terms of use first."""
    return app.radio.start_check(m["id"], kinds=kinds)


def _cancel_check(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Stop the receiver's check: what it paused starts again. ``kinds``: the kinds of radio
    the caller may be given (None, the page: every kind)."""
    return app.radio.cancel_check(m["id"], kinds=kinds)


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


def _mark_forget(app: App, m, q, b, *, kinds: Collection[str] | None = None) -> Any:
    """Forget a mark (a ghost) until it is on the air again. ``kinds``: the kinds of radio the
    caller may be given (None, the page: every kind): a mark of another kind is none."""
    mark_id = int(m["id"])
    if not app.marks.dismiss(mark_id, kinds=kinds):
        raise NotFound(f"There is no mark {mark_id}.")
    return {"dismissed": mark_id}


def _ignoring(
    app: App, mark_id: int, on: bool, kinds: Collection[str] | None = None
) -> dict[str, Any]:
    """``kinds``: the kinds of radio the caller may be given (None, the page: every kind): a
    mark of another kind is none."""
    if not app.marks.ignore(mark_id, on, kinds=kinds):
        raise NotFound(f"There is no mark {mark_id}.")
    return {"id": mark_id, "ignored": on}


def _add_antenna(app: App, m, q, b) -> Any:
    """``{name, kind, size_cm?, place?, chargers_near?, filtered?, range_mhz?, coated_glass?}``
    → ``{antenna}``; refused with code ``kind``, ``size``, ``place``, ``filtered`` or ``range``
    (radio/antennas.py)."""
    return admin.add_antenna(app, _body(b))


def _antenna_reach(app: App, m, q, b) -> Any:
    """``?kind=&size_cm=&place=&filtered=&range_mhz=&coated_glass=&receiver=`` → what that
    antenna would give, saved or not: ``{antenna, reach, tuned_mhz, texts}``."""
    return admin.antenna_reach(app, q)


def _change_antenna(app: App, m, q, b) -> Any:
    return admin.change_antenna(app, m["id"], _body(b))


def _delete_antenna(app: App, m, q, b) -> Any:
    """``{unlinked: [receiver ids]}``: the receivers it fed, which have no antenna now."""
    return admin.delete_antenna(app, m["id"])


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


def _found_page(q: dict[str, Any]) -> dict[str, Any]:
    from wavescribe.radio.found import LIMIT

    try:
        limit = int(q.get("limit") or LIMIT)
        offset = int(q.get("offset") or 0)
    except ValueError:
        raise ChangeError("limit and offset are whole numbers") from None
    return {"band": q.get("band") or None, "limit": limit, "offset": offset}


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


def _radio_forget(
    app: App,
    m: Mapping[str, str | None],  # the path's parts, None for all: only v1 calls it
    q: dict[str, str],
    b: object,
    *,
    kinds: Collection[str] | None = None,
) -> Any:  # allowed: as _start_check
    """Forget what the scans found at a frequency, or all they found. ``kinds``: the kinds of
    radio the caller may be given (None: every kind): another kind's frequency is
    refused (not_given), and forgetting all forgets only what is of those kinds."""
    from wavescribe.radio import found

    freq = m["freq"]
    found.forget_heard(app, int(freq) if freq else None, kinds=kinds)
    return {"ok": True}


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


def _jobs(app: App, m, q, b) -> Any:
    """Where each job runs and how it fares, the model programs known, and which kinds of radio
    may go online. A key is only said to be set, where, and its last four characters."""
    from wavescribe.outside import manage

    return manage.view(app)


def _set_job(app: App, m, q, b) -> Any:
    """``{source, address?, model?, program?, mine?, plain_http?, fallback?}``; refused with
    code ``bad_source`` or ``unknown_job`` (outside/source.py)."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_job(app, m["job"], _body(b)))


def _set_job_key(app: App, m, q, b) -> Any:
    """``{key}``, kept in the Keychain (or an owner-only file) for the job's host; the answer
    never holds it, and no route reads it back. Code ``bad_key`` or ``no_source``."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_key(app, m["job"], _body(b)))


def _forget_job_key(app: App, m, q, b) -> Any:
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.forget_key(app, m["job"]))


def _test_job(app: App, m, q, b) -> Any:
    """One small request holding no radio text: whether the source answers and knows the
    model."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.test(app, m["job"]))


def _set_online(
    app: App, m: Mapping[str, str], q: dict[str, str], b: object
) -> Any:  # allowed: as _start_check; only v1 calls it, through manage() (v1/jobs.py)
    """``{on}``: whether what this kind of radio says may go to a model online, with a
    ``warning`` when turned on. Codes ``unconfirmed``, ``fixed``; the API's route takes only
    the kinds there are."""
    from wavescribe.outside import manage

    return _jobs_call(lambda: manage.set_online(app, m["cls"], _body(b).get("on")))


def _look_for_programs(app: App, m, q, b) -> Any:
    """The model programs answering on this Mac now: asked of 127.0.0.1 and ::1 only, on the
    ports programs.toml lists, and only when the person asks."""
    from wavescribe.outside import manage

    return manage.look()
