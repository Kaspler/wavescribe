# SPDX-License-Identifier: Apache-2.0
"""``wavescribe jobs``: where the assistant's jobs run (docs/MODELS.md, "Run a job somewhere
else"). Through the running ``wavescribe serve`` when one answers, so the change takes effect at
once; else on this home's files (config/ui.toml, the Keychain), for the next start.

A key is read from the terminal without showing it, or from standard input: never from the
command line, where other programs and the shell's history could see it.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from typing import Any

from wavescribe.outside import JOBS, SOURCES
from wavescribe.outside.source import FALLBACKS

PATH = "/api/v1/jobs"  # as the person on this machine, or as the token says
# A token without admin isn't given a job's address, its key, or what is wrong with its
# settings (outside/manage.py ADMIN_ONLY): said as not shown, never printed as a fact.
NOT_SHOWN = (
    "This token doesn't show a job's address, its key or what is wrong with its settings: "
    "an admin token does."
)


class _Here:
    """This home's files, when no Wavescribe is running: what ``manage`` needs of an app."""

    def __init__(self) -> None:
        from wavescribe import build
        from wavescribe.outside.assistant import Assistant
        from wavescribe.settings import Settings

        self.settings = Settings()
        _apply_policies(self.settings.data)  # what is kept and confirmed, as serve would
        self.radio = _Policies(self.settings)
        self.assistant = Assistant(
            None,
            lambda: self.settings.data,
            lambda: [],
            build.open_keys(self.settings.path.parent, self.settings.data),
            has_built_in=lambda: False,
        )


def _apply_policies(data: dict[str, Any]) -> None:
    """The policies and confirmations in effect: the stations file's, then the page's."""
    from wavescribe.config import ConfigError, read_stations
    from wavescribe.radio.policies import Policies
    from wavescribe.settings import apply_radio_policies

    try:
        base = read_stations()
    except ConfigError:
        return
    apply_radio_policies(base, data, Policies())


class _Policies:
    def __init__(self, settings: Any) -> None:
        self.settings = settings

    def set_policy(self, cls: str, changes: dict[str, Any], *, online: bool = False) -> None:
        from wavescribe.radio import confirmations
        from wavescribe.radio.bandplan import check_policies

        check_policies({cls: changes}, "radio rules")
        for act in confirmations.wanted(cls, changes):
            confirmations.needs(cls, act)
        self.settings.update(
            lambda d: (
                d.setdefault("radio", {})
                .setdefault("policy", {})
                .setdefault(cls, {})
                .update(changes)
            )
        )


def _client(args: argparse.Namespace) -> Any | None:
    """The running Wavescribe's client, or None when none answers (then: this home's files).
    With a token, none answering is refused: a token is for a running server, which judges it,
    and never opens this home's files instead."""
    from wavescribe.agent import TOKEN_ENV
    from wavescribe.agent.cli import client_of
    from wavescribe.agent.client import Refused, Unreachable
    from wavescribe.invocation import typed
    from wavescribe.outside.manage import JobError

    client = client_of(args)
    try:
        client.manage(PATH)
    except Unreachable:
        if args.url_given:
            raise
        if client.token:
            # Given on the command line, or taken from the environment, which the person
            # may not remember setting: the sentence says which.
            given = "--token" if args.token else f"the token in {TOKEN_ENV} (unset it)"
            raise JobError(
                f"Nothing answers at {client.url}, and a token is only for a running server: "
                f"nothing was changed. Start it ({typed('serve')}) and try again, or run this "
                f"without {given} to read or change this home's own files.",
                "not_running",
            ) from None
        return None
    except Refused as e:
        if e.status in (404, 405):  # a Wavescribe from before jobs could run elsewhere
            raise Refused(
                e.status,
                f"the Wavescribe at {client.url} can't run jobs "
                "elsewhere; update it and restart it",
            ) from None
        raise
    return client


def _do(args: argparse.Namespace, served: Any, here: Any) -> Any:
    """``served(client)`` through the running Wavescribe, else ``here(app)`` on the files."""
    client = _client(args)
    if client is not None:
        return served(client)
    out = here(_Here())
    if isinstance(out, dict):
        out = {**out, "running": False}
    return out


def _key_from_input() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("Key (not shown): ")
    return sys.stdin.readline().strip()


def cmd_jobs(args: argparse.Namespace) -> int:
    from wavescribe.agent.client import Refused, Unreachable
    from wavescribe.outside import manage

    args.url_given = args.url is not None
    action = args.action or "show"
    job = args.job
    try:
        if action == "show":
            out = _do(args, lambda c: c.manage(PATH), manage.view)
        elif action == "look":
            out = _do(
                args, lambda c: c.post("/api/v1/programs/look", {}), lambda app: manage.look()
            )
        elif action == "set":
            body = {
                k: v
                for k, v in {
                    "source": args.source,
                    "address": args.address,
                    "model": args.model,
                    "program": args.program,
                    "mine": args.mine,
                    "plain_http": args.plain_http,
                    "fallback": args.fallback,
                }.items()
                if v is not None
            }
            out = _do(
                args,
                lambda c: c.post(f"{PATH}/{job}", body),
                lambda app: manage.set_job(app, job, body),
            )
        elif action == "key":
            if args.forget:
                out = _do(
                    args,
                    lambda c: c.change("DELETE", f"{PATH}/{job}/key"),
                    lambda app: manage.forget_key(app, job),
                )
            else:
                key = {"key": _key_from_input()}
                if not key["key"]:
                    raise manage.JobError("No key was given, so nothing was changed.", "bad_key")
                out = _do(
                    args,
                    lambda c: c.post(f"{PATH}/{job}/key", key),
                    lambda app: manage.set_key(app, job, key),
                )
        elif action == "test":
            out = _do(
                args, lambda c: c.post(f"{PATH}/{job}/test", {}), lambda app: manage.test(app, job)
            )
        elif action == "online" and args.state is None:  # how each kind stands, as the page shows
            seen = _do(args, lambda c: c.manage(PATH), manage.view)
            out = {
                "classes": {
                    c: row
                    for c, row in (seen.get("classes") or {}).items()
                    if args.cls in (None, c)
                }
            }
            if "running" in seen:
                out["running"] = seen["running"]
            action = "kinds"
        elif action == "online":
            on = {"on": args.state == "on"}
            warning = manage.online_warning(args.cls) if on["on"] else None
            if warning:  # said before it takes effect, as the page shows it beside the switch
                print(f"wavescribe: {warning}", file=sys.stderr)
            out = _do(
                args,
                lambda c: c.post(f"/api/v1/online/{args.cls}", on),
                lambda app: manage.set_online(app, args.cls, on["on"]),
            )
        else:  # argparse allows no other
            raise AssertionError(action)
    except (Unreachable, Refused, manage.JobError, ValueError) as e:
        print(f"wavescribe: {getattr(e, 'message', None) or e}", file=sys.stderr)
        if getattr(e, "code", None) == "unconfirmed" and action == "online":
            from wavescribe.invocation import typed
            from wavescribe.radio.confirmations import says

            assert args.cls is not None  # argparse fills a state only after a kind
            print(
                f'wavescribe: it waits until you confirm "{says(args.cls, "send_out")}": '
                f"{typed(f'radio confirm {args.cls} send-out')}",
                file=sys.stderr,
            )
        return 1
    if args.json:
        print(json.dumps(out, ensure_ascii=False))  # one line, as every --json prints
    else:
        print(render(action, out))
    if isinstance(out, dict) and out.get("warning") and action != "online":  # said before it
        print(f"wavescribe: {out['warning']}", file=sys.stderr)
    if action == "test" and not out.get("ok"):
        return 1
    return 0


def render(action: str, out: dict[str, Any]) -> str:
    lines: list[str] = []
    if action == "show":
        for job, st in (out.get("jobs") or {}).items():
            lines += _job_lines(job, st)
        allowed = [c for c, v in (out.get("classes") or {}).items() if v.get("online")]
        lines.append(
            f"Sent online when a job runs there: {', '.join(allowed) or 'nothing'}"
            " radio; every other kind stays here until you turn it on."
        )
        if set(allowed) - {"broadcast"} and out.get("online_warning"):
            lines.append(str(out["online_warning"]))
    elif action == "look":
        found = out.get("programs") or []
        if not found:
            lines.append("No model program answers on this Mac now (on the usual ports).")
        for p in found:
            models = ", ".join(p.get("models") or []) or "no model loaded"
            version = f" {p['version']}" if p.get("version") else ""
            lines.append(
                f"{p['name']}{version} at {p['address']}: {models} (not tested by Wavescribe)"
            )
            if p.get("note"):
                lines.append(f"  {p['note']}")
    elif action == "set":
        lines += _job_lines(str(out.get("job", "assistant")), out)
    elif action == "key":
        key = out.get("key")
        lines.append(f"Key kept ({_key_words(key)})." if key else "No key kept.")
    elif action == "test":
        if out.get("ok"):
            listed = "" if out.get("model_listed", True) else " (the model isn't in its list)"
            lines.append(f"It answers: {out.get('answer', '')!r} in {out.get('ms', 0)} ms{listed}.")
        elif out.get("error"):
            lines.append(f"It doesn't answer: {out['error']}.")
        elif out.get("where") == "built_in":
            lines.append("It doesn't answer: no built-in model.")
        else:  # why is the address's, which this token isn't given
            lines.append("It doesn't answer; this token doesn't show why: an admin token does.")
    elif action == "online":
        allowed = [c for c, v in (out.get("classes") or {}).items() if v.get("online")]
        lines.append(f"Sent online when a job runs there: {', '.join(allowed)} radio.")
    elif action == "kinds":
        lines += _kind_lines(out.get("classes") or {})
    if out.get("running") is False and action in ("set", "key", "online"):
        lines.append("No Wavescribe is running: kept for its next start.")
    return "\n".join(lines)


def _kind_lines(classes: dict[str, dict[str, Any]]) -> list[str]:
    """Each kind of radio and whether what it says goes to a model online, as the page's What
    may go online says it: what waits for a confirmation names the command that gives it."""
    from wavescribe.invocation import typed
    from wavescribe.radio import kinds

    lines: list[str] = []
    for cls, row in classes.items():
        name = kinds.label(cls)
        if not row.get("switchable"):
            lines.append(f"{name}: sent online when a job runs there; always, it isn't a setting.")
        elif row.get("online"):
            lines.append(f"{name}: sent online when a job runs there.")
        elif row.get("waits"):
            lines.append(
                f"{name}: turned on, and it waits until you confirm you may pass it on: "
                f"{typed(f'radio confirm {cls} send-out')}"
            )
        else:
            waits = (
                ""
                if row.get("confirmed")
                else ("; turning it on waits until you confirm you may pass it on")
            )
            lines.append(f"{name}: stays on this Mac{waits} ({typed(f'jobs online {cls} on')}).")
        if row.get("note"):
            lines.append(f"  {row['note']}")
        if row.get("warning") and (row.get("online") or row.get("waits")):
            lines.append(f"  {row['warning']}")
    return lines


def _key_words(key: dict[str, Any] | None) -> str:
    if not key:
        return "no key"
    where = {
        "keychain": "in the Keychain",
        "file": "in config/keys",
        "environment": "from the environment",
    }.get(str(key.get("where")), "")
    ends = f", ending {key['ends']}" if key.get("ends") else ""
    return f"key {where}{ends}".strip()


def _job_lines(job: str, st: dict[str, Any]) -> list[str]:
    where = st.get("where")
    if where == "built_in":
        return [f"{job}: the built-in model."]
    kind = "online" if st.get("online") else "a model program you run"
    if "address" not in st:  # a token without admin: where in words only
        where_words = st.get("place_words") or "(where not shown)"
        out = [f"{job}: {st.get('model')} {where_words}, {kind}; not tested by Wavescribe."]
        out.append(f"  {NOT_SHOWN}")
        return out + _state_lines(st)
    out = [
        f"{job}: {st.get('model')} at {st.get('address')}, {kind}; {_key_words(st.get('key'))}"
        "; not tested by Wavescribe."
    ]
    out += _state_lines(st)
    if st.get("error"):
        out.append(f"  Its settings can't be used ({st['error']}): it runs built in.")
    return out


def _state_lines(st: dict[str, Any]) -> list[str]:
    out = []
    state = st.get("state")
    if state == "on_built_in":
        out.append(f"  On the built-in model for now: {st.get('why')}")
    elif state == "not_running":
        out.append(f"  Not running: {st.get('why')}")
    if st.get("note"):
        out.append(f"  {st['note']}")
    return out


def add_parser(sub: Any) -> None:
    from wavescribe.agent.cli import server_url

    p = sub.add_parser(
        "jobs",
        help="where the assistant runs: the built-in model, a model program, or online",
        description="Show or set where the assistant's jobs (questions, digests, rules in "
        "words, checks of keyword alerts, rule suggestions) run: the built-in model, a model "
        "program you already run (on this Mac or another computer), or an online service with "
        "your own key. Through the running Wavescribe when one answers, else on this home's "
        "files. See docs/MODELS.md.",
    )
    p.add_argument(
        "--url",
        type=server_url,
        help="the running `wavescribe serve` (default: the one running in this home); given, it "
        "must answer",
    )
    p.add_argument(
        "--token",
        help="a token, for a Wavescribe on another machine (default: `$WAVESCRIBE_TOKEN`); with "
        "one, given or from the environment, a Wavescribe must answer: the files here are never "
        "changed with a token",
    )
    p.add_argument("--json", action="store_true", help="print what the server answers, as JSON")
    acts = p.add_subparsers(dest="action")
    acts.add_parser("show", help="where each job runs and how it fares (the default)")
    acts.add_parser("look", help="look for model programs answering on this Mac now")
    s = acts.add_parser("set", help="set where a job runs")
    s.add_argument("job", choices=JOBS, help="the job: assistant")
    s.add_argument(
        "--source",
        metavar="SOURCE",
        choices=SOURCES,
        required=True,
        help="`built_in` (the default model), `program` (a model program you run) or `online` (a "
        "service, with your key)",
    )
    s.add_argument(
        "--address",
        metavar="URL",
        help="where it answers, the base the requests go under: `http://127.0.0.1:11434/v1` for a "
        "program on this Mac; another computer and an online service need `https://`",
    )
    s.add_argument("--model", metavar="NAME", help="the model, as the program or service names it")
    s.add_argument(
        "--program",
        metavar="ID",
        help="which program it is (`ollama`, `lmstudio`, `llamacpp`, `omlx`, `jan`, as `jobs "
        "show` names it), or `generic`",
    )
    s.add_argument(
        "--mine",
        action="store_true",
        default=None,
        help="another computer of yours, at an address on your own network: only "
        "how it is named; it gets only what may go online",
    )
    s.add_argument(
        "--plain-http",
        action="store_true",
        default=None,
        help="plain `http://` to another computer at an address on your own network; no key is "
        "sent with it",
    )
    s.add_argument(
        "--fallback",
        metavar="FALLBACK",
        choices=FALLBACKS,
        help="when it fails: `built_in` (the default) or `none`",
    )
    k = acts.add_parser("key", help="keep a job's key (read without showing it), or --forget")
    k.add_argument("job", choices=JOBS, help="the job: assistant")
    k.add_argument("--forget", action="store_true", help="forget the key kept for it")
    t = acts.add_parser("test", help="one small request, holding no radio text")
    t.add_argument("job", choices=JOBS, help="the job: assistant")
    o = acts.add_parser(
        "online",
        help="whether a kind of radio may go to a model online; with no kind, how each stands",
    )
    o.add_argument(
        "cls",
        nargs="?",
        metavar="kind",
        choices=("broadcast", "amateur", "utility", "private", "digital"),
        help="broadcast, amateur, utility, private or digital",
    )
    o.add_argument(
        "state",
        nargs="?",
        choices=("on", "off"),
        help="turn it on or off; without it, how that kind stands",
    )
    o.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print what the server answers, as JSON",
    )
    p.set_defaults(func=cmd_jobs, job="assistant")
