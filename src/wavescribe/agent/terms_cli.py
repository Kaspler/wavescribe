# SPDX-License-Identifier: Apache-2.0
"""``wavescribe terms``: the terms of use in the Terminal (docs/COMMANDS.md), and the question a
command asks before it receives, downloads, processes or sends while they aren't accepted.

``terms`` prints the text and ``terms accept --version N`` accepts it, through the ``serve``
running in this home when there is one (so its held stations start), else in this home's
``config/ui.toml`` itself, so an install can accept them before its first start. A command the
gate covers (``set_defaults(terms_action=…)``, checked in ``cli.main``) asks ``[y/N]`` in a
terminal, stops with what to do when there is none to ask in, and goes on by itself with
``WAVESCRIBE_ACCEPT_TERMS=1``."""

from __future__ import annotations

import argparse
import sys
import textwrap
from typing import Any

from wavescribe.agent.client import Refused
from wavescribe.agent.home_cli import NotReached, ask, server
from wavescribe.invocation import typed

PATH = "/api/v1/terms"


class KeyRefused(Refused):
    """The serve answered, but the acceptance went without this machine's control key (the
    command was run with another home): the message says where to run it."""


def _json(answer: Any) -> None:
    from wavescribe.events import to_json

    print(to_json(answer))


def _local_settings() -> Any:
    from wavescribe.settings import Settings

    return Settings()


def _client() -> Any | None:
    """The serve of this home, or None when none runs (the acceptance is kept here, then)."""
    from wavescribe import home

    try:
        return server()
    except NotReached:
        if home.running() is not None:  # a serve starting, or `listen`: not this one's file
            raise
        return None


def _view(client: Any | None) -> dict[str, Any]:
    from wavescribe import terms

    return ask(client, "GET", PATH) if client else terms.view(_local_settings())


def _accept(client: Any | None, view: dict[str, Any], via: str) -> dict[str, Any]:
    from wavescribe import terms

    if client:
        body = {"version": view["version"], "sha256": view["sha256"], "via": via}
        try:
            return ask(client, "POST", PATH + "/accept", body)
        except Refused as e:  # without this machine's control key: not the person's
            if e.code == "scope" or e.status not in (401, 403):
                raise  # the server's own sentence says why
            raise KeyRefused(
                e.status,
                "the control key didn't match. Run this with the home that Wavescribe runs "
                "with (its folder, or its --home), against the Wavescribe started there",
                e.code,
            ) from None
    return terms.accept(_local_settings(), view["version"], view["sha256"], via=via)


def interactive() -> bool:
    """Whether there is a person at a terminal to ask."""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def _changes(view: dict[str, Any]) -> list[str]:
    """What changed since the version accepted before, as the page says it above the summary;
    nothing when that isn't so or the server names no change."""
    said = view.get("what_changed") if view.get("changed") else None
    if not said:
        return []
    fill = [textwrap.fill(s, 94, initial_indent="- ", subsequent_indent="  ") for s in said]
    return ["What changed:", *fill, ""]


def _summary(view: dict[str, Any]) -> str:
    lines = [f"{view['heading']}: Wavescribe's terms of use, version {view['version']}.", ""]
    lines += _changes(view)
    for s in view["summary"]:
        lines.append(textwrap.fill(s, 94, initial_indent="- ", subsequent_indent="  "))
    lines += ["", f"The full terms: {typed('terms')}", ""]
    return "\n".join(lines)


def offer(client: Any | None = None) -> bool:
    """Ask the person at the terminal; True once they accept (``via`` cli)."""
    view = _view(client)
    if not view.get("available"):
        return False
    print(_summary(view))
    try:
        answer = input(f"{view['question']} [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        print("Not accepted: nothing was started.")
        return False
    _accept(client, view, "cli")
    print(f"Accepted version {view['version']}.")
    return True


def ensure(action: str) -> bool:
    """Before a command the gate covers: True when it may go on (accepted, accepted now by the
    person or by ``WAVESCRIBE_ACCEPT_TERMS=1``); else what to do is said on stderr."""
    from wavescribe import terms

    if terms.terms_needed(action) is None:
        return True
    try:
        client = _client()
        if terms.env_accepts():
            view = _view(client)
            if view.get("available"):
                _accept(client, view, "env")
                return True
        elif interactive():
            return offer(client)
    except NotReached as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return False
    except Refused as e:
        print(f"wavescribe: {e.message}", file=sys.stderr)
        return False
    print(f"wavescribe: {terms.needed_words(terms.record())}", file=sys.stderr)
    return False


def retry_after_refusal(client: Any) -> bool:
    """A serve answered ``terms``: True when the person at the terminal accepted (try again)."""
    from wavescribe import terms

    if terms.env_accepts():
        view = _view(client)
        if view.get("available"):
            _accept(client, view, "env")
            return True
    return interactive() and offer(client)


def _terms(args: argparse.Namespace) -> int:
    client = _client()
    view = _view(client)
    if not view.get("available"):
        print(
            "wavescribe: this install has no terms of use: install Wavescribe again",
            file=sys.stderr,
        )
        return 1
    if args.terms_command == "accept":
        if args.version != view["version"]:
            print(
                f"wavescribe: the terms of use here are version {view['version']}, not "
                f'{args.version}: read them with "{typed("terms")}" first',
                file=sys.stderr,
            )
            return 1
        view = _accept(client, view, "cli")
        if args.json:
            _json({k: v for k, v in view.items() if k != "markdown"})
        else:
            print(f"Accepted the terms of use, version {view['version']}.")
        return 0
    if args.json:
        _json(view)
        return 0
    print(view["markdown"].rstrip())
    print()
    if view["accepted"]:
        print(f"Version {view['version']}: accepted.")
    else:
        if view["changed"]:
            print(
                f"They changed since you accepted version {view['accepted_previous']['version']}."
            )
            for line in _changes(view):
                print(line)
        print(
            f"Version {view['version']}, not accepted: "
            f'"{typed(f"terms accept --version {view['version']}")}" accepts it.'
        )
    return 0


def cmd_terms(args: argparse.Namespace) -> int:
    from wavescribe.terms import TermsError

    try:
        return int(_terms(args))
    except NotReached as e:
        print(f"wavescribe: {e}", file=sys.stderr)
    except Refused as e:
        print(f"wavescribe: {e.message}", file=sys.stderr)
    except TermsError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
    return 1


def add_parser(sub: Any) -> None:
    # Registered by its name, as scripts/commit_checks.py reads the commands from the source.
    p = sub.add_parser("terms", help="print the terms of use, or accept them")
    p.add_argument(
        "--json",
        action="store_true",
        help="the text and its state, as `GET /api/v1/terms` gives them",
    )
    p.set_defaults(func=cmd_terms, terms_command="show")
    actions = p.add_subparsers(dest="terms_command", metavar="ACTION")
    a = actions.add_parser("accept", help="accept the version printed, as on the page")
    a.add_argument(
        "--version",
        required=True,
        metavar="N",
        help="the version you read, as `wavescribe terms` prints it; any other is refused",
    )
    a.add_argument("--json", action="store_true", help="the state after, as JSON")
    a.set_defaults(func=cmd_terms)
