# SPDX-License-Identifier: Apache-2.0
"""``wavescribe token``: make, list and revoke feed tokens from the Wavescribe machine.

The page makes them too (Settings → Connections), but behind a proxy its controls are off.
This command talks to the running Wavescribe on this machine with the control key
(``wavescribe.control``), so it works there as well. It never edits the settings file itself:
the running server rewrites that file whole on each change and would drop what it doesn't know,
and only the server can end the streams of a token that is revoked.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from wavescribe.agent import DEFAULT_URL
from wavescribe.home import DATA_DIR
from wavescribe.invocation import typed

SCOPES = ("read", "push", "control", "admin")
ADMIN_SAYS = (
    "An admin token may do what the page does through the API, also what is yours "
    "to answer for: confirming that you may receive a kind of radio. Give it only to "
    "a program you trust as you trust yourself, and not to an agent that acts by "
    "itself on what it reads: what is heard on the radio can be made to read like "
    "instructions (docs/API.md)."
)


def _client(args: argparse.Namespace) -> tuple[Any, dict[str, str]] | str:
    """A client for the server at ``--url`` (else the serve running in this home) and the
    control key's header, or why not."""
    from wavescribe.agent.client import Client
    from wavescribe.agent.home_cli import own_url
    from wavescribe.control import KEY_HEADER, is_local_url, load_key

    if args.url is None:  # the serve of this home, wherever its page is, as other commands find it
        args.url = own_url()
    if not is_local_url(args.url):
        return (
            f"{args.url} isn't this machine: tokens are made on the Wavescribe machine "
            "itself, with --url pointing at its own address (localhost)"
        )
    key = load_key(DATA_DIR)
    if key is None:
        return (
            f"no control key in {DATA_DIR}/: run this in the folder Wavescribe runs in "
            f"(where `{typed('serve')}` was started, or the --home it was given), with "
            "Wavescribe running"
        )
    return Client(args.url), {KEY_HEADER: key}


def _call(args: argparse.Namespace, method: str, path: str, body: Any = None) -> Any:
    import json

    from wavescribe.agent.client import Refused, Unreachable

    made = _client(args)
    if isinstance(made, str):
        raise SystemExit(f"wavescribe token: {made}")
    client, headers = made
    try:
        with client.open(
            method, "/api/v1" + path, body=body, control=True, headers=headers
        ) as resp:
            return json.loads(resp.read())
    except Unreachable as e:
        raise SystemExit(f"wavescribe token: {e}") from None
    except Refused as e:
        why = e.message
        if e.code != "scope" and e.status in (401, 403):  # without the key: nobody's here
            why = (
                "the control key didn't match. Run this with the home that Wavescribe "
                "runs with (its folder, or its --home), against the Wavescribe started "
                "there"
            )
        raise SystemExit(f"wavescribe token: {why}") from None


def write_token_file(path: Path, token: str) -> None:
    """The token alone, in a file only this user can read (0600), made anew or emptied first;
    never through a link someone left at that name."""
    import os

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)  # also when the file was there before, with a wider mode
        os.write(fd, (token + "\n").encode())
    finally:
        os.close(fd)


def cmd_make(args: argparse.Namespace) -> int:
    body = {
        "label": args.label,
        "scopes": list(dict.fromkeys(args.scope or ["read"])),  # each once, however given
        "all_kept": args.all_kept,
        "remote": args.remote,
    }
    made = _call(args, "POST", "/tokens", body)
    if args.out:
        try:
            write_token_file(Path(args.out), made["token"])
        except OSError as e:
            _call(args, "DELETE", f"/tokens/{made['id']}")  # nobody holds it: not left behind
            raise SystemExit(f"wavescribe token: couldn't write {args.out}: {e.strerror}") from None
        where = f"Written to {args.out}, which only you can read"
    else:
        print(made["token"])
        where = "Shown only now: keep it somewhere safe"
    flags = [
        f for f, on in (("all kept", made.get("all_kept")), ("remote", made.get("remote"))) if on
    ]
    if "admin" in made["scopes"]:
        print(f"# {ADMIN_SAYS}", file=sys.stderr)
    print(
        f"# {made['id']}: {made['label']} ({', '.join(made['scopes'] + flags)}). {where}. "
        f"{made.get('note', '')}".rstrip(),
        file=sys.stderr,
    )
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    import time

    tokens = _call(args, "GET", "/tokens").get("tokens") or []
    if not tokens:
        print(
            "# no feed tokens yet. Under --lan the feed is open to the network until the first "
            "is made; through a proxy nothing can be read without one (the page's reads only "
            "with --public-read)",
            file=sys.stderr,
        )
    for t in tokens:
        made = time.strftime("%Y-%m-%d %H:%M", time.localtime(t.get("created") or 0))
        flags = [f for f in ("all_kept", "remote") if t.get(f)]
        print(f"{t['id']}  {', '.join(t.get('scopes', []) + flags)}  {made}  {t.get('label', '')}")
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    known = {t["id"]: t for t in _call(args, "GET", "/tokens").get("tokens") or []}
    if args.id not in known:
        raise SystemExit(
            f"wavescribe token: no token {args.id!r} (`{typed('token list')}` shows them)"
        )
    _call(args, "DELETE", f"/tokens/{args.id}")
    print(
        f"# revoked {args.id} ({known[args.id].get('label', '')}): streams using it have ended",
        file=sys.stderr,
    )
    return 0


def add_parser(sub: Any) -> None:
    p = sub.add_parser(
        "token",
        help="make, list and revoke feed tokens (on the Wavescribe machine)",
        description="Make, list and revoke the feed tokens other machines and programs read "
        "with. The page does the same under Settings → Connections; behind a proxy its controls "
        "are off, and this is the way. Run it on the Wavescribe machine, in the folder "
        "Wavescribe runs in, while it runs. See docs/FEED.md.",
    )
    url_help = (
        "the running `wavescribe serve` on this machine (default: the one running in this home, "
        f"at the address its page has; else `{DEFAULT_URL}`)"
    )
    p.add_argument("--url", help=f"{url_help}; `make`, `list` and `revoke` take it too")
    # Before or after the action alike: an action's own --url leaves the default alone unless
    # it is given.
    url = argparse.ArgumentParser(add_help=False)
    url.add_argument("--url", default=argparse.SUPPRESS, help=url_help)
    actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    make = actions.add_parser("make", help="make a token and print it once", parents=[url])
    make.add_argument(
        "--label",
        metavar="TEXT",
        default="",
        help="what it is for, shown in the list (at most 60 characters)",
    )
    make.add_argument(
        "--scope",
        metavar="SCOPE",
        action="append",
        choices=SCOPES,
        help="`read` (read the feed and the API; the default), `push` (send events here), "
        "`control` (also start, stop and change stations through the API) or `admin` (also "
        "confirm a kind of radio through the API); give it again for more (docs/API.md#tokens)",
    )
    make.add_argument(
        "--all-kept",
        action="store_true",
        help="on this machine, the token reads everything kept, radio that stays here included, "
        "as the page does; elsewhere it reads only what may leave, as any token",
    )
    make.add_argument(
        "--remote",
        action="store_true",
        help="a `control` or `admin` token may also be used from other machines (without it, only "
        "from this one, and never through a proxy)",
    )
    make.add_argument(
        "--out",
        metavar="FILE",
        help="write the token to `FILE`, readable by you only (mode 0600), instead of printing it",
    )
    make.set_defaults(func=cmd_make)
    actions.add_parser(
        "list", help="the tokens made, without their secrets", parents=[url]
    ).set_defaults(func=cmd_list)
    revoke = actions.add_parser("revoke", help="revoke a token now: its streams end", parents=[url])
    revoke.add_argument("id", help="the token's id, as `list` shows it")
    revoke.set_defaults(func=cmd_revoke)
