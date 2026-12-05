# SPDX-License-Identifier: Apache-2.0
"""``wavescribe radio moment``: ask the Wavescribe running in this home to listen to a signal for
a moment and say what it is (``POST /api/v1/radio/moment``, then ``GET`` until it is heard). It
adds nothing: the offer to add the find as a station is printed, and adding it stays the
person's act. No words or sound are kept; what it heard is kept with the find, as a probe's
is."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from wavescribe.agent import home_cli
from wavescribe.clock import REAL, pause
from wavescribe.events import to_json

WAIT_S = 60.0  # the most a moment's listening is waited for: the receiver's chance, 16 s, the gate
GOING = ("waiting", "listening")


def _moment(args: argparse.Namespace, client: object) -> int:
    # a refusal is said by home_cli.run: a kind to confirm, with the command that confirms it
    answer = home_cli.ask(client, "POST", "/api/v1/radio/moment", {"mhz": args.mhz})
    got: dict[str, Any] = answer["moment"]
    said = None
    end = REAL.monotonic() + WAIT_S
    while (got["state"] in GOING or got["telling"]) and REAL.monotonic() < end:
        if not args.json and got["words"] != said and got["state"] in GOING:
            said = got["words"]
            print(said, file=sys.stderr)
        pause(REAL, home_cli.POLL_S)
        got = home_cli.ask(client, "GET", f"/api/v1/radio/moment?mhz={args.mhz}")["moment"]
    if args.json:
        print(to_json(got))
    elif got["state"] in GOING:
        print(f"{got['words']} It goes on: Radio shows what it hears.")
    else:
        print(got["words"])
        if got["offer"] is not None:
            print(got["offer"]["words"])
    return 0 if got["state"] == "heard" else 1


def cmd_moment(args: argparse.Namespace) -> int:
    """Ask the running Wavescribe to listen to a signal for a moment, and print what it heard."""
    return home_cli.run(_moment, args)


def add_parser(rsub: Any) -> None:  # allowed: argparse's subparsers action has no public type
    p = rsub.add_parser(
        "moment",
        help="listen to a signal for a moment and say what it is",
        description="Ask the Wavescribe running in this home to listen to a signal for a "
        "moment: a receiver whose window takes it in, on already and free or writing "
        "stations, listens to it with no retune, and it says speech, music or neither, and the "
        "language it sounds like where a speech model that tells languages apart is loaded "
        "already. Nothing is added, and no words or sound are kept; what it heard is kept with "
        "the find, as a probe's is. See docs/RADIO.md.",
    )
    p.add_argument("mhz", type=float, help="the frequency in MHz, e.g. 9.65")
    p.add_argument("--json", action="store_true", help="what it heard, as JSON")
    p.set_defaults(func=cmd_moment)
