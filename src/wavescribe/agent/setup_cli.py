# SPDX-License-Identifier: Apache-2.0
"""``wavescribe setup``: the first run from the Terminal, as the page runs it (docs/COMMANDS.md),
so a Mac without a screen is set up the same way.

Each action goes to the ``serve`` running in this home (``home_cli``), which keeps the choices in
``config/ui.toml``. The terms of use have their own command, ``wavescribe terms``
(``terms_cli``)."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, Any

from wavescribe import platform
from wavescribe.agent.home_cli import NotReached, ask, server
from wavescribe.invocation import typed

if TYPE_CHECKING:
    from wavescribe.agent.client import Refused

BASE = "/api/v1/setup"  # as the person on this machine


def _json(answer: Any) -> None:
    from wavescribe.events import to_json

    print(to_json(answer))


def _call(method: str, path: str, body: Any = None) -> Any:
    return ask(server(), method, BASE + path, body)


def _said(work: Any, args: argparse.Namespace) -> int:
    from wavescribe.agent.client import Refused

    try:
        return int(work(args))
    except NotReached as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    except Refused as e:
        print(f"wavescribe: {_in_words(e, args)}", file=sys.stderr)
        return 1


def _in_words(e: Refused, args: argparse.Namespace) -> str:
    """A refusal as this command says it: where the server's sentence names a route or a
    request's body, the command and what was typed instead."""
    if e.code == "terms_step":
        return (
            "The terms of use are never marked done or skipped: read them with "
            f"`{typed('terms')}`, then accept them with `{typed('terms accept')}`."
        )
    if e.code == "not_found" and getattr(args, "setup_command", None) == "step":
        return f"There is no step {args.step!r}: `{typed('setup')}` lists them."
    if e.code == "bad_request" and getattr(args, "country", None):
        return (
            f"There is no country {args.country!r}: choose one by its two-letter code, "
            'such as "NZ".'
        )
    if e.code == "bad_request" and getattr(args, "on_air", None):
        return "A language is a tag such as en, fr-CA or zh-Hant (35 characters at most)."
    return str(e.message)


# -- the journey ------------------------------------------------------------------------------


def _print_journey(j: dict[str, Any]) -> None:
    for s in j["steps"]:
        if s["shown"]:
            mark = {"done": "done", "skipped": "skipped"}.get(s["state"] or "", "to do")
            print(f"{s['id']:<14} {mark}")
    goals = [g["name"] for g in j["goals"] if g["chosen"]]
    print(f"Goals: {', '.join(goals) if goals else 'none chosen'}")
    print(f"Country: {j['country'] or 'not chosen'}")
    if not j["terms"]["accepted"]:
        print(f'The terms of use aren\'t accepted yet: "{typed("terms")}".')
    if j["next"]:
        print(f"Next: {j['next']}")


def _status(args: argparse.Namespace) -> int:
    if args.setup_command == "skip":
        j = _call("POST", "/skip", {})
    elif args.setup_command == "restart":
        j = _call("POST", "/restart", {})
    elif args.setup_command == "step":
        state = None if args.state == "todo" else args.state
        j = _call("POST", f"/steps/{args.step}", {"state": state})
    elif args.setup_command == "decline":
        j = _call("POST", f"/jobs/{args.job}", {"declined": not args.undo})
    elif args.setup_command == "goals" and args.goals:
        goals = [] if args.goals == ["none"] else args.goals
        j = _call("POST", "/goals", {"goals": goals})
    else:
        j = _call("GET", "")
    if args.json:
        _json(j)
    elif args.setup_command == "goals":
        for g in j["goals"]:
            print(f"[{'x' if g['chosen'] else ' '}] {g['id']:<18} {g['name']}")
    else:
        _print_journey(j)
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    return _said(_status, args)


# -- where, languages, kinds ------------------------------------------------------------------


def _where(args: argparse.Namespace) -> int:
    if args.clear:
        w = _call("POST", "/where", {"country": None})
    elif args.country:
        w = _call("POST", "/where", {"country": args.country})
    else:
        w = _call("GET", "/where")
    if args.json:
        _json({k: v for k, v in w.items() if k != "countries"})
        return 0
    if w["country"]:
        print(f"Country: {w['country_name']} ({w['country']})")
    else:
        print("Country: not chosen")
        for s in w["suggestions"]:  # the time zone's country first
            print(
                f"Suggested from {s['from']}: {s['name']} ({s['country']}). Choose it with "
                f"`{typed('setup where ' + s['country'])}`."
            )
    print(f"Band plan: {w['region_name']}")
    if w.get("says"):  # what choosing it did to what was found
        print(w["says"])
    print(w["notes"]["words"])
    return 0


def cmd_where(args: argparse.Namespace) -> int:
    return _said(_where, args)


def _languages(args: argparse.Namespace) -> int:
    if args.into is not None:
        into = [] if args.into == ["none"] else args.into
        ask(server(), "POST", "/api/v1/home-language", {"translate_to": into})
    if args.on_air is not None:
        answer: Any = args.on_air
        if args.on_air in (["none"], ["detect"]):
            answer = None if args.on_air == ["none"] else "detect"
        v = _call("POST", "/languages", {"on_air": answer})
    else:
        v = _call("GET", "/languages")
    if args.json:
        _json(v)
        return 0
    air = v["on_air"]
    said = {"unset": "not answered", "detect": "I don't know yet: told apart by itself"}
    print(f"On the air: {said.get(air['state']) or ', '.join(air['languages'])}")
    home = v["home"]
    read = {"unset": "not chosen", "none": "the original words only"}.get(
        home["state"], ", ".join(home["translate_to"])
    )
    print(f"Read in: {read}")
    if v["suggestion"]:
        names = ", ".join(f"{x['name']} ({x['tag']})" for x in v["suggestion"]["languages"])
        where = v["suggestion"]["from"]  # "on this Mac", as the running Wavescribe says it
        print(f"{where[:1].upper()}{where[1:]}: {names}")
    return 0


def cmd_languages(args: argparse.Namespace) -> int:
    return _said(_languages, args)


def _kinds(args: argparse.Namespace) -> int:
    k = _call("GET", "/kinds")
    if args.json:
        for kind in k["kinds"]:
            _json(kind)
        return 0
    rules = {
        "open": "open",
        "asks_first": "asks you once, before you first listen to it",
        "cant_be_read": "can't be read",
    }
    for kind in k["kinds"]:
        line = f"{kind['name']}: {rules[kind['rule']]}"
        if kind["confirmed"] and kind["confirmed"].get("listen"):
            line += " (confirmed for listening)"
        print(line)
        print(f"  {kind['words']}")
        print(f"  {kind['law']}")
    print(k["words"])
    return 0


def cmd_kinds(args: argparse.Namespace) -> int:
    return _said(_kinds, args)


ROLE_WORDS = {"look": "looks around", "stations": "writes stations", "both": "both"}


def _receivers(args: argparse.Namespace) -> int:
    v = _call("GET", "/receivers")
    if args.json:
        for r in v["receivers"]:
            _json(r)
        return 0
    if not v["receivers"]:
        print("No receiver is set up.")
    for r in v["receivers"]:
        busy = ", ".join(r["busy"]) or r["busy_code"]
        state = (
            "set aside"
            if r["set_aside"]
            else "not plugged in"
            if not r["plugged_in"]
            else "free"
            if r["free"]
            else f"busy: {busy}"
        )
        role = ROLE_WORDS[r["role"]] + (" (default)" if r["role_default"] else "")
        a = r["antenna"]
        antenna = (
            f"{a['name'] or a['id']}" + (f", {a['place']}" if a["place"] else "")
            if a
            else "no antenna said"
        )
        print(f"Receiver {r['id'].upper()}: {state}; {role}; {antenna}")
    for d in v["found"]:
        name = f"{d['name']}, " if d.get("name") else ""
        print(f"Plugged in, not set up: {name}serial {d.get('serial')}")
    print(f"Change a role with `{typed('radio role')} RECEIVER look|stations|both|default`.")
    return 0


def cmd_receivers(args: argparse.Namespace) -> int:
    return _said(_receivers, args)


# -- ready and downloads ----------------------------------------------------------------------


def _ready(args: argparse.Namespace) -> int:
    r = _call("GET", "/ready")
    if args.json:
        _json(r)
        return 0
    if not r["goals"]:  # Ready reports only on the goals chosen
        print(f"No goal is chosen yet: `{typed('setup goals')} GOAL…` chooses what you want.")
    for g in r["goals"]:
        print(g["words"])
    if r["first"]:
        print(r["first"]["words"])
        if r["first"]["time"]:
            print(f"That takes {r['first']['time']['words']}.")
    for o in r["order"]:
        print(f"  {o['cumulative_gb']:>6.2f} GB  {o['id']}: {o['why']} ({o['state']})")
    if r["order"]:
        print(f"`{typed('setup download')}` downloads them in this order.")
    return 0


def cmd_ready(args: argparse.Namespace) -> int:
    return _said(_ready, args)


def _download(args: argparse.Namespace) -> int:
    if args.stop:
        q = _call("DELETE", "/downloads")
    else:
        q = _call("POST", "/downloads", {"ids": args.ids} if args.ids else {})
    if args.json:
        _json(q)
    elif args.stop:
        print(f"The downloads stopped; done: {', '.join(q['done']) or 'none'}.")
    else:
        order = " then ".join(" and ".join(b) for b in q["batches"])
        print(
            f"Downloading, one after another: {order}. `{typed('setup ready')}` shows how "
            "far they are."
        )
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    return _said(_download, args)


# -- the parser -------------------------------------------------------------------------------


def add_parser(sub: Any) -> None:
    def json_arg(p: argparse.ArgumentParser, help: str = "the server's answer, as JSON") -> None:
        p.add_argument("--json", action="store_true", help=help)

    # Registered by its name, as scripts/commit_checks.py reads the commands from the source.
    setup = sub.add_parser(
        "setup", help="the first run, as on the page: goals, where you are, languages, downloads"
    )
    json_arg(setup)
    setup.set_defaults(func=cmd_setup, setup_command="status")
    actions = setup.add_subparsers(dest="setup_command", metavar="ACTION")
    p = actions.add_parser("status", help="the steps, the goals and what comes next (default)")
    json_arg(p, "the journey as `GET /api/v1/setup` gives it")
    p.set_defaults(func=cmd_setup)
    p = actions.add_parser("goals", help="the goals offered, or choose some (none: no goal)")
    p.add_argument("goals", nargs="*", metavar="GOAL", help="goal ids to choose, or none")
    json_arg(p, "the journey, with each goal's `chosen`")
    p.set_defaults(func=cmd_setup)
    p = actions.add_parser("where", help="the country chosen and its band plan, or choose one")
    p.add_argument("country", nargs="?", metavar="CC", help="a two-letter country code")
    p.add_argument(
        "--clear",
        action="store_true",
        help="forget the country chosen (the band plan's region stays)",
    )
    json_arg(
        p, "where you are, as `GET /api/v1/setup/where` gives it, without the list of countries"
    )
    p.set_defaults(func=cmd_where)
    p = actions.add_parser("languages", help="the languages on the air and those you read in")
    p.add_argument(
        "--on-air",
        nargs="+",
        metavar="TAG",
        help="the languages on the air, as BCP-47 tags; `detect` when you don't know yet (the "
        "speech model that tells languages apart is planned, and choosing them later is faster "
        "and more accurate); `none` takes the answer back",
    )
    p.add_argument(
        "--into",
        nargs="+",
        metavar="TAG",
        help="the languages to read it in, as Settings → Languages chooses them, or `none` for "
        "the original words only",
    )
    json_arg(p, "the languages, as `GET /api/v1/setup/languages` gives them")
    p.set_defaults(func=cmd_languages)
    p = actions.add_parser("decline", help="switch a job off knowingly, or --undo to want it")
    p.add_argument(
        "job", choices=["translation", "rules_in_words", "summaries"], help="the job to switch off"
    )
    p.add_argument("--undo", action="store_true", help="want the job again")
    json_arg(p, "the journey after, with `declined`")
    p.set_defaults(func=cmd_setup)
    p = actions.add_parser("receivers", help="each receiver: plugged in, free, antenna, role")
    json_arg(p, "one line per receiver, as `GET /api/v1/setup/receivers` gives them")
    p.set_defaults(func=cmd_receivers)
    p = actions.add_parser("kinds", help="each kind of radio here, and what it asks of you")
    json_arg(p, "one line per kind of radio")
    p.set_defaults(func=cmd_kinds)
    p = actions.add_parser(
        "ready", help=f"whether each goal chosen works on this {platform.MACHINE} with no internet"
    )
    json_arg(p, "the answer of `GET /api/v1/setup/ready`")
    p.set_defaults(func=cmd_ready)
    p = actions.add_parser("download", help="download what the goals need, in order")
    p.add_argument("ids", nargs="*", metavar="MODEL", help="only these (default: the order's)")
    p.add_argument(
        "--stop", action="store_true", help="stop the downloads; what they kept stays for the next"
    )
    json_arg(p, "the queue: `state`, `batches`, `current`, `done`, `failed`, `refused`")
    p.set_defaults(func=cmd_download)
    p = actions.add_parser("step", help="mark a step done or skipped, or to do again")
    p.add_argument("step", help="the step's id, as setup status lists them")
    p.add_argument("state", choices=["done", "skipped", "todo"], help="what to mark it")
    json_arg(p, "the journey after")
    p.set_defaults(func=cmd_setup)
    for name, words in (
        ("skip", "skip every step left: nothing else changes"),
        ("restart", "every step to do again; the choices stay"),
    ):
        p = actions.add_parser(name, help=words)
        json_arg(p, "the journey after")
        p.set_defaults(func=cmd_setup)
