# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: where the assistant's jobs run (outside/; docs/MODELS.md, "Run a job somewhere
else"), with the same code as the page's routes (``manage``).

Reading where they run needs ``read``; testing it and looking for model programs on this Mac
need ``control``. Setting the source (it decides where radio text goes), keeping a key and
letting a kind of radio go online need ``admin``, are each their own call, and are named in
the audit line (``act``). The key is
write-only: no route answers with it. Its field is marked ``writeOnly``, so the agent tools
(``wavescribe mcp``) offer no operation that takes it, and ``wavescribe api`` gives it no
option: a key never passes through a model's context or a command line.
"""

from __future__ import annotations

from typing import Any

from wavescribe import refusal
from wavescribe.radio.bandplan import PRIVACY
from wavescribe.web import api
from wavescribe.web.v1.table import Call, Refused, arr, b, i, manage, nullable, obj, route, s

JOB = {"type": "string", "enum": ["assistant"]}
KIND = {"type": "string", "enum": list(PRIVACY)}  # another: 404 not_found
LOOSE = "as the page shows it; its fields can change with the page"
KEY_VIEW = nullable(
    obj(
        ["where"],
        where=s("keychain, file or environment"),
        ends=nullable(s("its last four characters, when it is long enough")),
        description="that a key is kept, and where: never the key",
    )
)
JOB_VIEW = obj(
    ["job", "source", "where", "online", "state"],
    job=s(),
    source=s(enum=["built_in", "program", "online"]),
    where=s(
        "built_in, program (this Mac, or a computer marked as the person's) or online",
        enum=["built_in", "program", "online"],
    ),
    online=b("what it is sent leaves for a model online"),
    state=s(
        "built_in, ready, on_built_in (failed: the built-in model answers for now) or not_running"
    ),
    place=s(
        "where it runs: built_in, this_mac (a model program on this Mac), own_computer "
        "(another computer of yours) or online; the same ids answers keep",
        enum=["built_in", "this_mac", "own_computer", "online"],
    ),
    place_words=s(
        "the same in words: on this Mac, in a model program on this Mac, on another "
        "computer of yours, online"
    ),
    leaves=b("what it is sent leaves this Mac: then only what may go online is sent"),
    remote=b(
        "the program runs the model elsewhere (an Ollama cloud model), or couldn't "
        "confirm it runs it here: online"
    ),
    remote_why=nullable(s("why it counts as online although a program on this Mac runs it")),
    held=i("prompts not sent because where it runs changed while they were made"),
    warning=s("said when a source is set: plain http"),
    why=nullable(s()),
    address=s("an admin token's to read"),
    model=s(),
    program=s(),
    tested=nullable(b("outside models are never tested by Wavescribe")),
    key={
        **KEY_VIEW,
        "description": "that a key is kept, where, and its last four characters: "
        "an admin token's to read; never the key",
    },
    description=f"where a job runs and how it fares, {LOOSE}",
)
EXAMPLE_JOB = {
    "job": "assistant",
    "source": "program",
    "address": "http://127.0.0.1:11434/v1",
    "model": "qwen3:8b",
    "program": "ollama",
    "where": "program",
    "online": False,
    "place": "this_mac",
    "place_words": "in a model program on this Mac",
    "leaves": False,
    "remote": False,
    "remote_why": None,
    "held": 0,
    "state": "ready",
    "why": None,
    "tested": False,
    "key": None,
}


@route(
    "GET",
    "/jobs",
    name="get_jobs",
    scope="read",
    tag="models",
    summary="Where the assistant's jobs run: the built-in model, a model program, or online",
    response=obj(
        ["jobs", "programs", "classes", "online_warning"],
        jobs=obj(assistant=JOB_VIEW),
        programs=arr(obj(description="a model program known, tested: false")),
        classes=obj(
            description="each kind of radio: online, switchable, confirmed (its send_out), waits"
        ),
        online_warning=s(
            "what letting a kind of radio go online means where you "
            "are, in Wavescribe's words, to show beside the switches"
        ),
    ),
    example={
        "jobs": {"assistant": EXAMPLE_JOB},
        "programs": [],
        "classes": {},
        "online_warning": "What is said on these kinds of radio is sent to the "
        "assistant's model online when it runs there. …",
    },
)
def _jobs(call: Call) -> Any:
    """Outside models are not tested by Wavescribe; each says so (``tested: false``). A token
    without admin reads where each job runs in words (``place``), its model and its state: the
    address, and the key's last characters, are an admin's to read."""
    from wavescribe.outside import manage as jobs

    return jobs.view(call.app) if call.may("admin") else jobs.view_for_reader(call.app)


@route(
    "POST",
    "/jobs/{job}",
    name="set_job",
    scope="admin",
    tag="models",
    path_params={"job": JOB},
    summary="Set where a job runs: built_in, a model program (address, model) or online",
    body=obj(
        ["source"],
        additional=False,
        source=s(enum=["built_in", "program", "online"]),
        address=s(
            "the base the requests go under: http://127.0.0.1:11434/v1 on this "
            "Mac; another computer and an online service need https://",
            maxLength=300,
        ),
        model=s("as the program or service names it", maxLength=200),
        program=s(
            "which program it is (GET /jobs lists them), or generic",
            pattern="^[a-z0-9_]+$",
            maxLength=40,
        ),
        mine=b(
            "another computer of the person's, at an address on their own network: "
            "only how it is named; it gets only what may go online"
        ),
        plain_http=b(
            "plain http to another computer at an address on the person's "
            "network; no key is sent with it"
        ),
        fallback=s(enum=["built_in", "none"]),
    ),
    response=JOB_VIEW,
    example=EXAMPLE_JOB,
    refusals=("unknown_job",),
)
def _set_job(call: Call) -> Any:
    """It replaces what was set. A key isn't set here (``set_job_key``). Online, only
    broadcast radio's words are sent, and the kinds of radio an admin let go online. A source
    that is never taken (an address that isn't https without ``plain_http``, say) is 400
    ``bad_source``, as a body that doesn't fit."""
    call.acts.append("job_source")
    try:
        return manage(api._set_job)(call)
    except refusal.Refusal as e:
        if e.code != "bad_source":
            raise
        raise Refused(400, "bad_source", str(e)) from None


@route(
    "POST",
    "/jobs/{job}/test",
    name="test_job",
    scope="control",
    tag="models",
    path_params={"job": JOB},
    summary="Send one small request, holding no radio text, to where a job runs",
    response=obj(
        ["ok"],
        ok=b(),
        ms=i(),
        error=s(),
        where=s(),
        model_listed=b(),
        description=f"whether it answers, {LOOSE}",
    ),
    example={"ok": True, "where": "program", "ms": 412, "model_listed": True},
    refusals=("unknown_job",),
)
def _test_job(call: Call) -> Any:
    """Without an admin token, the answer names no address."""
    from wavescribe.outside import manage as jobs

    out = manage(api._test_job)(call)
    return out if call.may("admin") or not isinstance(out, dict) else jobs.for_reader(out)


@route(
    "POST",
    "/programs/look",
    name="look_for_programs",
    scope="control",
    tag="models",
    summary="Look for model programs answering on this Mac now (127.0.0.1 and ::1 only)",
    response=obj(
        ["programs"],
        programs=arr(obj(description="each with address, name, models and tested: false")),
    ),
    example={"programs": []},
)
def _look(call: Call) -> Any:
    """Only on the ports the known programs use; nothing is installed, started or changed."""
    return manage(api._look_for_programs)(call)


@route(
    "POST",
    "/jobs/{job}/key",
    name="set_job_key",
    scope="admin",
    tag="models",
    path_params={"job": JOB},
    summary="Keep the key for where a job runs (write-only: no route reads it back)",
    body=obj(
        ["key"],
        additional=False,
        key={
            "type": "string",
            "writeOnly": True,
            "minLength": 1,
            "maxLength": 512,
            "description": "the key, kept in the Keychain for the job's host",
        },
    ),
    response=obj(["key"], key=KEY_VIEW),
    example={"key": {"where": "keychain", "ends": "x9Q2"}},
    refusals=("bad_key", "no_source", "unknown_job"),
)
def _set_key(call: Call) -> Any:
    """For a headless set-up; the page and ``wavescribe jobs key`` (from standard input) do the
    same. No agent tool offers it."""
    call.acts.append("job_key")
    return manage(api._set_job_key)(call)


@route(
    "DELETE",
    "/jobs/{job}/key",
    name="forget_job_key",
    scope="admin",
    tag="models",
    path_params={"job": JOB},
    summary="Forget the key kept for where a job runs",
    response=obj(["key"], key=KEY_VIEW),
    example={"key": None},
    refusals=("unknown_job",),
)
def _forget_key(call: Call) -> Any:
    call.acts.append("job_key")
    return manage(api._forget_job_key)(call)


@route(
    "POST",
    "/online/{cls}",
    name="set_online_class",
    scope="admin",
    tag="models",
    path_params={"cls": KIND},
    summary="Whether a kind of radio other than broadcast may go to a model online",
    body=obj(["on"], additional=False, on=b()),
    response=obj(
        ["classes"],
        classes=obj(
            description="each kind: online, switchable, "
            "confirmed (its send_out), waits, warning, note"
        ),
        warning=s(),
    ),
    example={"classes": {}, "warning": "…you take responsibility for it."},
    refusals=("unconfirmed", "fixed", "bad_value"),
)
def _online(call: Call) -> Any:
    """Broadcast always may; every other kind is off until turned on. Turning one on waits for
    the kind's ``send_out`` confirmation (``unconfirmed``, with the sentence and the call that
    gives it, the person's own, never this call's), as every way out of this Mac does; the
    answer's ``warning`` says what it means where you are."""
    from wavescribe.web.v1.radio import _confirming

    call.acts.append("online")
    return _confirming(call, lambda: manage(api._set_online)(call))
