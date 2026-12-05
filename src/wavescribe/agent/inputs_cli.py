# SPDX-License-Identifier: Apache-2.0
"""``wavescribe inputs`` (``list`` and ``test``), ``stations kind``, ``via`` and
``microphone``: this computer's sound inputs, for a station heard through one, the kind of
radio such a station hears and whether it is a cable or the microphone, driven
from the Terminal on the ``serve`` of this home as ``home_cli``'s commands are
(docs/COMMANDS.md)."""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from collections.abc import Callable
from typing import TYPE_CHECKING

from wavescribe.agent import home_cli
from wavescribe.events import to_json
from wavescribe.invocation import typed
from wavescribe.radio.bandplan import PRIVACY
from wavescribe.radio.kinds import KIND_NAMES

if TYPE_CHECKING:
    Subparsers = argparse._SubParsersAction[argparse.ArgumentParser]


def add_parsers(sub: Subparsers, stations: Subparsers, json_arg: Callable[..., None]) -> None:
    """``inputs`` under the program's commands, ``kind``, ``via`` and ``microphone`` under
    ``stations``."""
    _add_kind_parser(stations, json_arg)
    _add_via_parser(stations, json_arg)
    _add_microphone_parser(stations, json_arg)
    _add_inputs_parser(sub)


def _stations_kind(args: argparse.Namespace, client: object) -> int:
    path = f"/api/v1/stations/{urllib.parse.quote(args.station, safe='')}"
    got = home_cli.ask(client, "POST", path, {"privacy": args.kind})
    if args.json:
        print(to_json(got))
        return 0
    print(
        f"{got['name']} hears {KIND_NAMES[args.kind].name} now. What was kept keeps the kind "
        "it was kept as."
    )
    return 0


def cmd_stations_kind(args: argparse.Namespace) -> int:
    return home_cli.run(_stations_kind, args)


def _add_kind_parser(actions: Subparsers, json_arg: Callable[..., None]) -> None:
    p = actions.add_parser(
        "kind",
        help="correct the kind of radio a station on a sound input hears",
    )
    p.add_argument("station", metavar="ID", help="the station, by its id (stations list)")
    p.add_argument("kind", metavar="KIND", choices=list(PRIVACY), help=", ".join(PRIVACY))
    json_arg(p, "the station as it is now, as one line of JSON", under=True)
    p.set_defaults(func=cmd_stations_kind)


def _stations_via(args: argparse.Namespace, client: object) -> int:
    path = f"/api/v1/stations/{urllib.parse.quote(args.station, safe='')}"
    got = home_cli.ask(client, "POST", path, {"input": {"via": args.via}})
    if args.json:
        print(to_json(got))
        return 0
    if args.via == "cable":
        print(f"{got['name']} counts as a cable now: its sound is kept.")
    else:
        print(f"{got['name']} counts as a microphone now: its sound is never kept or played.")
    return 0


def cmd_stations_via(args: argparse.Namespace) -> int:
    return home_cli.run(_stations_via, args)


def _add_via_parser(actions: Subparsers, json_arg: Callable[..., None]) -> None:
    p = actions.add_parser(
        "via",
        help="say whether a station on a sound input hears a cable from the radio or the "
        "microphone, as when its guess was wrong (one that sounds like a microphone counts as a "
        "cable only by `stations microphone ID cable`)",
    )
    p.add_argument("station", metavar="ID", help="the station, by its id (stations list)")
    p.add_argument("via", metavar="VIA", choices=["cable", "microphone"], help="cable, microphone")
    json_arg(p, "the station as it is now, as one line of JSON", under=True)
    p.set_defaults(func=cmd_stations_via)


def _stations_microphone(args: argparse.Namespace, client: object) -> int:
    path = f"/api/v1/stations/{urllib.parse.quote(args.station, safe='')}/microphone"
    body = {"leaves": args.leaves != "here", "cable": args.leaves == "cable"}
    got = home_cli.ask(client, "POST", path, body)
    if args.json:
        print(to_json(got))
        return 0
    name = got["station"]["name"]
    if got["warning"]:
        print(got["warning"], file=sys.stderr)
        as_cable = " counts as a cable: its sound is kept, and" if args.leaves == "cable" else ""
        print(
            f"{name}{as_cable} what it writes down leaves this machine now, as its kind of "
            "radio's does."
            if as_cable
            else f"What {name} writes down leaves this machine now, as its kind of radio's does."
        )
    else:
        print(f"What {name} writes down stays on this machine.")
    return 0


def cmd_stations_microphone(args: argparse.Namespace) -> int:
    return home_cli.run(_stations_microphone, args)


def _add_microphone_parser(actions: Subparsers, json_arg: Callable[..., None]) -> None:
    p = actions.add_parser(
        "microphone",
        help="let what a station on a microphone writes down leave this machine, or keep it "
        "here (as it is until this is given); or count an input that sounds like a microphone as "
        "a cable",
    )
    p.add_argument("station", metavar="ID", help="the station, by its id (stations list)")
    p.add_argument(
        "leaves",
        metavar="WHERE",
        choices=["out", "here", "cable"],
        help="`out`: its words go where its kind of radio's go; `here`: they stay on this "
        "machine; `cable`: it counts as a cable, its sound kept and its words going by its kind",
    )
    json_arg(
        p, 'the server\'s answer as one line of JSON: `{"station": …, "warning": …}`', under=True
    )
    p.set_defaults(func=cmd_stations_microphone)


def _inputs_list(args: argparse.Namespace, client: object) -> int:
    got = home_cli.ask(client, "GET", "/api/v1/inputs")
    if args.json:
        print(to_json(got))
        return 0
    inputs = got["inputs"]
    if not inputs:
        print("No sound inputs here: plug one in, then list them again.", file=sys.stderr)
    else:
        rows = [("ID", "NAME", "VIA", "CABLE", "STATION")]
        rows += [(i["id"], i["name"], i["via"], i["cable"], i["station"] or "") for i in inputs]
        widths = [max(len(r[c]) for r in rows) for c in range(5)]
        for r in rows:
            print("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
        print(
            f"Add one with `{typed('stations add --input NAME --name NAME --language TAG')}`. "
            "VIA is a guess; CABLE says who may count it as a cable. yours: --via cable as it "
            f"is added, `{typed('stations via ID cable')}` after; admin: it sounds like a "
            f"microphone, so only `{typed('stations microphone ID cable')}`; line: it is one.",
            file=sys.stderr,
        )
    if got["recording"] == "refused":
        print(
            "Recording isn't allowed on this computer: a test says how to allow it.",
            file=sys.stderr,
        )
    return 0


def cmd_inputs_list(args: argparse.Namespace) -> int:
    return home_cli.run(_inputs_list, args)


def _inputs_test(args: argparse.Namespace, client: object) -> int:
    path = f"/api/v1/inputs/{urllib.parse.quote(args.input, safe='')}/test"
    if not args.json:
        print("Listening for 10 seconds, then writing down what was said…", file=sys.stderr)
    body = {"language": args.language} if args.language else {}
    got = home_cli.ask(client, "POST", path, body)
    if args.json:
        print(to_json(got))
        return 0
    db = f" ({got['level_db']:g} dBFS)" if got.get("level_db") is not None else ""
    print(f"{got['name']}: {got['says']}{db}")
    heard = got.get("heard") or {}
    print(f"Heard: {heard['words']}" if heard.get("words") else heard.get("says") or "")
    return 0


def cmd_inputs_test(args: argparse.Namespace) -> int:
    return home_cli.run(_inputs_test, args)


def _add_inputs_parser(sub: Subparsers) -> None:
    inputs = sub.add_parser(
        "inputs",
        help="this computer's sound inputs, for a radio heard by cable or held to the "
        "microphone, and how loud each is",
    )
    inputs.set_defaults(func=cmd_inputs_list)
    inputs.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="the server's answer as one line of JSON, as `GET /api/v1/inputs` gives it",
    )
    actions = inputs.add_subparsers(dest="inputs_command", metavar="ACTION")
    p = actions.add_parser(
        "list",
        help="each input with its id, whether it is a microphone or a cable (a guess), and "
        "the station that hears it (default)",
    )
    p.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help='the server\'s answer as one line of JSON: `{"inputs": [...], "recording": '
        '"allowed"}`',
    )
    p.set_defaults(func=cmd_inputs_list)
    p = actions.add_parser(
        "test",
        help="listen to an input for 10 seconds, say how loud it is and write down what was "
        "said; nothing heard is kept",
    )
    p.add_argument("input", metavar="ID", help="the input, by its id (inputs list)")
    p.add_argument(
        "--language",
        metavar="TAG",
        help="the language it speaks, as BCP-47 (default: the language of the station on it)",
    )
    p.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="the server's answer as one line of JSON, as `POST /api/v1/inputs/{id}/test` "
        "gives it; a refusal goes to stderr",
    )
    p.set_defaults(func=cmd_inputs_test)
