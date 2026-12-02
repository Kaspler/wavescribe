# SPDX-License-Identifier: Apache-2.0
"""What the control centre, the CLI and the agent tools do with where jobs run: show it, set a
job's source, keep or forget its key (written, never read back), test it, and look for model
programs on this Mac when the person asks. Every change is logged without the key."""

from __future__ import annotations

import logging
from typing import Any

from wavescribe import declined
from wavescribe.log import event
from wavescribe.outside import JOBS, programs
from wavescribe.outside.keys import KeyError_
from wavescribe.outside.source import KEYS, SourceError, check_job
from wavescribe.radio import bandplan

log = logging.getLogger(__name__)

PLAIN_WARNING = (
    "Plain http: anyone on your network can read what is sent to {host}, and no key is sent "
    "with it. Use https:// if that computer offers it."
)
# Said once beside the kinds' switches (``view``), and for the kind switched on in that
# switch's answer, the kind named as its confirmation names it (``confirmations.NAMES``).
ONLINE_WARNING_ALL = (
    "What is said on these kinds of radio is sent to the assistant's model online when it runs "
    "there. In some countries passing on what was heard on them is against the law: you take "
    "responsibility for it."
)
ONLINE_WARNING = (
    "What Wavescribe hears on {name} will be sent to the assistant's model online when it runs "
    "there. In some countries passing on what was heard there is against the law: you take "
    "responsibility for it."
)
# Kinds whose warning says more than ONLINE_WARNING: plain, what may be forbidden and what to
# check, never "never". Nothing is hard-forbidden; each stays off until the person turns it on
# and confirms the kind's send_out.
ONLINE_WARNINGS = {
    "private": (
        "What Wavescribe hears on {name} will be sent to the assistant's model online when it "
        "runs there. That is fine for your own radios; passing on other people's conversations "
        "is against the law in many countries: check yours. You take responsibility for it."
    ),
}
# A fact beside a kind's switch, where there is one to say; its warning doesn't repeat it.
ONLINE_NOTES = {
    "digital": "Wavescribe has no digital decoder, so there is nothing of it to send today.",
}


def online_warning(cls: str) -> str | None:
    """The plain warning beside ``cls``'s switch (None for broadcast, which isn't a setting)."""
    from wavescribe.radio import kinds

    if cls == "broadcast":
        return None
    return ONLINE_WARNINGS.get(cls, ONLINE_WARNING).format(name=kinds.name(cls))


class JobError(ValueError):
    """A change that can't be made, with a code for the page and the agent tools."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def _assistant(app: Any, job: str) -> Any:
    if job not in JOBS:
        raise JobError(f"{job!r} isn't a job ({', '.join(JOBS)})", "unknown_job")
    return app.assistant


def program_rows() -> list[dict[str, Any]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "ports": list(p.ports),
            "transcribes": p.transcribes,
            "note": p.context,
            "tested": False,
        }
        for p in programs.table().values()
    ]


def online_classes() -> dict[str, dict[str, Any]]:
    """Each kind of radio, and whether what it says may go to a model online (``online``, as in
    effect), whether the person may switch it (``switchable``: every kind but broadcast, which
    always may), whether they confirmed they may pass it on (``confirmed``: the kind's
    ``send_out``; broadcast asks nothing), whether they switched it on but it waits for that
    confirmation (``waits``), the plain ``warning`` beside its switch, and a ``note`` where
    there is a fact to say (digital radio: nothing of it to send today)."""
    from wavescribe.radio import confirmations

    out = {}
    for cls, p in bandplan.POLICIES.items():
        chosen = confirmations.CHOSEN.get(cls, p)
        sent = confirmations.confirmed(cls, "send_out")
        on = bool(p.online) and sent
        out[cls] = {
            "online": on,
            "switchable": cls != "broadcast",
            "confirmed": sent,
            "waits": bool(chosen.online) and not on,
            "warning": online_warning(cls),
            "note": ONLINE_NOTES.get(cls),
        }
    return out


def view(app: Any) -> dict[str, Any]:
    return {
        "jobs": {job: app.assistant.status() for job in JOBS},
        "programs": program_rows(),
        "classes": online_classes(),
        "online_warning": ONLINE_WARNING_ALL,
    }


# What only an admin reads of a job: where its address leads, and the key's tail.
ADMIN_ONLY = ("address", "key", "error")


def for_reader(status: dict[str, Any]) -> dict[str, Any]:
    """A job's status as a token without admin reads it: where it runs in words (``place``),
    the model's name and the state, with no address (nor its host, in ``why``) and no key."""
    out = {k: v for k, v in status.items() if k not in ADMIN_ONLY and k != "host"}
    host = _host_of(status)
    if host:
        for k in ("why", "error"):
            if isinstance(out.get(k), str):
                out[k] = out[k].replace(host, "its address")
    return out


def view_for_reader(app: Any) -> dict[str, Any]:
    out = view(app)
    out["jobs"] = {job: for_reader(st) for job, st in out["jobs"].items()}
    return out


def _host_of(status: dict[str, Any]) -> str:
    import urllib.parse

    if status.get("host"):
        return str(status["host"])
    address = status.get("address") or ""
    return urllib.parse.urlsplit(address).hostname or "" if address else ""


def set_job(app: Any, job: str, body: dict[str, Any]) -> dict[str, Any]:
    """Set where ``job`` runs (``[jobs.<job>]``), checked before it is kept."""
    assistant = _assistant(app, job)
    if not isinstance(body, dict):
        raise JobError("give the job's source as an object", "bad_source")
    raw = {k: v for k, v in body.items() if k in KEYS}
    try:
        src = check_job(job, raw, set(programs.table()))
    except SourceError as e:
        raise JobError(str(e), "bad_source") from None
    kept = {k: v for k, v in src.to_dict().items() if k in raw or k == "source"}

    def mutate(d: dict[str, Any]) -> None:
        d.setdefault("jobs", {})[job] = kept

    app.settings.update(mutate)
    # Choosing where the assistant runs is choosing a model for its jobs: one switched off in
    # the first run is wanted again.
    declined.want_again(app.settings, declined.ASSISTANT_JOBS, "job_source")
    assistant.reset()
    assistant.check_where()  # a program on this Mac: whether it runs the model here
    event(
        log,
        "job_source_set",
        job=job,
        source=src.source,
        where=src.where,
        host=src.host,
        model=src.model,
        program=src.program,
        fallback=src.fallback,
        mine=src.mine,
        plain_http=src.plain_http,
        leaves=src.leaves,
    )
    out = assistant.status()
    if src.plain:
        out["warning"] = PLAIN_WARNING.format(host=src.host)
    return out


def set_key(app: Any, job: str, body: dict[str, Any]) -> dict[str, Any]:
    """Keep a key for ``job``'s host. The answer says only that it is set and where."""
    assistant = _assistant(app, job)
    src = assistant.source()
    if src.where == "built_in":
        raise JobError("the job runs on the built-in model: set its source first", "no_source")
    key = body.get("key") if isinstance(body, dict) else None
    try:
        assistant.keys.set(job, src.host, key)
    except KeyError_ as e:
        raise JobError(str(e), "bad_key") from None
    assistant.reset()
    event(log, "job_key_set", job=job, host=src.host, store=assistant.keys.backend.name)
    return {"key": assistant.keys.status(job, src.host)}


def forget_key(app: Any, job: str) -> dict[str, Any]:
    assistant = _assistant(app, job)
    src = assistant.source()
    if src.host:
        assistant.keys.forget(job, src.host)
    event(log, "job_key_forgotten", job=job, host=src.host)
    return {"key": assistant.keys.status(job, src.host) if src.host else None}


def test(app: Any, job: str) -> dict[str, Any]:
    out = _assistant(app, job).test()
    event(log, "job_tested", job=job, ok=out.get("ok"), where=out.get("where"))
    return out


def look() -> dict[str, Any]:
    """The model programs answering on this Mac now (asked for by the person)."""
    found = programs.look()
    event(log, "programs_looked", found=len(found))
    return {"programs": found}


def set_online(app: Any, cls: str, on: object) -> dict[str, Any]:
    """Whether what ``cls`` radio says may go to a model online: the explicit switch, with its
    warning. Broadcast always may; every other kind is off until switched on here. Switching a
    kind on waits for its ``send_out`` confirmation, as every way out of this Mac does
    (``confirmations.Unconfirmed``: code ``unconfirmed``, with the sentence and the call that
    confirms it, the person's own); switching it off never waits."""
    from wavescribe.radio import confirmations
    from wavescribe.refusal import Refusal

    if cls not in bandplan.POLICIES:
        raise JobError(f"{cls!r} isn't a kind of radio", "unknown_class")
    if not isinstance(on, bool):
        raise JobError("on: true or false", "bad_value")
    if cls == "broadcast":
        raise JobError("broadcast radio may always go online; it isn't a setting", "fixed")
    if on:
        confirmations.needs(cls, "send_out")
    try:
        app.radio.set_policy(cls, {"online": on}, online=True)
    except Refusal as e:
        if e.code == "unconfirmed":
            raise
        raise JobError(str(e), "bad_value") from None
    except ValueError as e:
        raise JobError(str(e), "bad_value") from None
    app.assistant.changed()  # a prompt made before isn't sent
    event(log, "online_class_set", cls=cls, on=on)
    out: dict[str, Any] = {"classes": online_classes()}
    if on:
        out["warning"] = online_warning(cls)
    return out
