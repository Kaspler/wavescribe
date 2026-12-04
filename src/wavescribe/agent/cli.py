# SPDX-License-Identifier: Apache-2.0
"""``wavescribe follow``, ``wavescribe digest`` and ``wavescribe mcp`` (experimental;
docs/AGENT_TOOLS.md)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import urllib.parse
from typing import TYPE_CHECKING, Any

from wavescribe.agent import DEFAULT_URL, TOKEN_ENV
from wavescribe.home import given_path
from wavescribe.invocation import typed

if TYPE_CHECKING:
    from wavescribe.agent.client import Client


def client_of(args: argparse.Namespace) -> Client:
    """The client a command reaches a running Wavescribe with: its ``--url`` (else this home's
    own serve) and ``--token`` (else the one in the environment)."""
    from wavescribe.agent.client import Client

    return Client(_url(args), args.token or os.environ.get(TOKEN_ENV) or None)


def _url(args: argparse.Namespace) -> str:
    """``--url``, else the serve running in this home's address (``home_cli.own_url``)."""
    if args.url is None:
        from wavescribe.agent.home_cli import own_url

        args.url = own_url()
    return str(args.url)


def server_url(text: str) -> str:
    """``--url``: a Wavescribe's address, refused at once (argparse says why and exits 2)
    unless it is http:// or https:// with a host. Anything else would hang (ftp://) or fail on
    every request."""
    try:
        parts = urllib.parse.urlsplit(text)
        _ = parts.port  # ValueError for one that isn't a port
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{text!r} isn't a web address ({e})") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise argparse.ArgumentTypeError(
            f"{text!r} isn't an http:// or https:// address with a host, like {DEFAULT_URL}"
        )
    if any(c.isspace() or not c.isprintable() for c in text):
        raise argparse.ArgumentTypeError(f"{text!r} has a space or a control character in it")
    if parts.username is not None or parts.password is not None:
        raise argparse.ArgumentTypeError(
            f"{text!r} has a name or password in it; give a feed token with --token instead"
        )
    if parts.query or parts.fragment or "?" in text or "#" in text:
        raise argparse.ArgumentTypeError(
            f"{text!r} has a ?query or #fragment; give the address Wavescribe answers at"
        )
    return text


def since_id(text: str) -> str:
    """``--since-id``: a resume point as ``follow`` gives it (``195,197``) or a segment id."""
    from wavescribe.events import resume_point

    if resume_point(text) is None:
        raise argparse.ArgumentTypeError(
            f"{text!r} isn't a resume point (like 195,197) nor an utterance id"
        )
    return text


def cmd_follow(args: argparse.Namespace) -> int:
    from wavescribe.agent.client import ResumeFile, follow

    query = {"events": "alert"} if args.alerts_only else {}
    if args.rds:
        query["events"] = f"{query.get('events') or 'utterance,alert'},rds"
    for key in ("stations", "langs", "since"):
        if getattr(args, key) is not None:
            query[key] = str(getattr(args, key))
    start, keep = args.since_id, None
    if args.resume is not None:
        kept = ResumeFile(args.resume)
        try:
            start = kept.start(start)
        except (OSError, ValueError) as e:
            print(f"wavescribe: {e}", file=sys.stderr)
            return 2
        keep = kept.write
    try:
        return follow(client_of(args), query, sys.stdout, since_id=start, keep=keep)
    except BrokenPipeError:
        # The program reading the lines has gone (`| head -1`): stop quietly. Python would try
        # to flush stdout once more on the way out and complain, so it goes to /dev/null.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


NO_DIGEST_LANGUAGE = (
    "no language has been chosen for this Wavescribe yet, so give the one to write it in: "
    "--language fr, for example (Settings > Languages on the page chooses one)"
)


def cmd_digest(args: argparse.Namespace) -> int:
    from wavescribe.agent.client import Refused, Unreachable
    from wavescribe.agent.shapes import digested
    from wavescribe.digest.cli import body, render
    from wavescribe.events import to_json

    client = client_of(args)
    try:
        out = client.digest(body(args))
        dated = args.until is not None  # a window that ended earlier: its day, not "today"
        shown = to_json(digested(client, out)) if args.json else render(out, dated=dated)
    except (Unreachable, Refused) as e:
        if isinstance(e, Refused) and "language is needed" in e.message:
            e = NO_DIGEST_LANGUAGE  # the server's words name its field; this names the option
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    print(shown)
    speech = out.get("speech") or {"started": True}
    if not speech["started"]:
        print(f"wavescribe: not read aloud: {speech['error']}", file=sys.stderr)
        return 1
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from wavescribe.agent.mcp import run
    from wavescribe.api_cli import TOKEN_ENV as TOKEN_FILE_ENV
    from wavescribe.api_cli import Failed, read_token

    # The protocol owns stdout. Anything else that prints, here or in a library, goes to
    # stderr, which MCP clients keep as the server's log.
    protocol, sys.stdout = sys.stdout.buffer, sys.stderr
    logging.basicConfig(
        stream=sys.stderr, level=logging.WARNING, format="wavescribe mcp: %(message)s"
    )
    try:
        token = read_token(args.token_file)
    except Failed as e:
        print(f"wavescribe mcp: {e}", file=sys.stderr)
        return e.code
    if token is None:
        print(
            "wavescribe mcp: no token: make one on the Wavescribe machine with "
            f"`{typed('token make --scope read --out FILE')}` (control to run the stations), "
            f"then give --token-file FILE or ${TOKEN_FILE_ENV}",
            file=sys.stderr,
        )
        return 5
    tags = [t for t in (args.tags or "").split(",") if t]
    print(f"wavescribe mcp: tools for {_url(args)}", file=sys.stderr)
    return run(_url(args), token, sys.stdin.buffer, protocol, tags=tags)


def add_parser(sub: Any) -> None:
    def server(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--url",
            type=server_url,
            help="the running `wavescribe serve` (default: the one running in this home, at the "
            f"address its page has; else `{DEFAULT_URL}`)",
        )
        p.add_argument(
            "--token",
            help=f"a feed token, which another machine needs once tokens exist "
            f"(default: `${TOKEN_ENV}`)",
        )

    p = sub.add_parser(
        "follow",
        help="live utterances and alerts from a running Wavescribe, one JSON object per line "
        "(experimental)",
        description="Print the live feed of a running Wavescribe (/feed/v1/events), one JSON "
        "object per line, until interrupted; experimental. A lost connection is tried again and "
        "resumes after the last utterance printed; each utterance's `resume`, or --resume FILE, "
        "goes on from there after a restart. See docs/AGENT_TOOLS.md.",
    )
    server(p)
    p.add_argument("--stations", metavar="IDS", help="only these stations, comma-separated")
    p.add_argument("--langs", metavar="LANGS", help="only these translations, comma-separated")
    p.add_argument("--alerts-only", action="store_true", help="alerts, no utterances")
    p.add_argument(
        "--rds",
        action="store_true",
        help="also each change in what the FM stations send about themselves (RDS: name, traffic "
        "announcement, radiotext), as lines of `type` `rds`",
    )
    p.add_argument(
        "--since-id",
        type=since_id,
        metavar="ID",
        help="first, the utterances after this point (up to 1,000): the `resume` of the last line "
        "handled, or what `follow` says when stopped, like `195,197`. An utterance's plain id can "
        "miss a line that was still being translated then",
    )
    p.add_argument(
        "--since",
        type=float,
        metavar="EPOCH",
        help="first, the utterances heard since this time, in seconds since 1970 (up to 1,000)",
    )
    p.add_argument(
        "--resume",
        type=given_path,
        metavar="FILE",
        help="keep the resume point in `FILE` after each line printed, and start from it: a "
        "restart, even after a kill, loses no line (one may come twice); `--since-id` and "
        "`--since` count only while the file holds none",
    )
    p.set_defaults(func=cmd_follow)

    from wavescribe.digest.cli import since

    p = sub.add_parser(
        "digest",
        help="what was said while you weren't listening, from a running Wavescribe (experimental)",
        description="Experimental. A few points the running Wavescribe's local model picks out "
        "of what some "
        "stations said over the last hour (or --minutes, or --since; --until for a time that "
        "ended earlier), each with the lines it rests on, in your language; --now: what one "
        "station is on about. It waits behind live translation, so it can take a few minutes, "
        "and it can miss things or get them wrong. See docs/GETTING_STARTED.md.",
    )
    server(p)
    p.add_argument("--stations", metavar="IDS", help="only these stations, comma-separated")
    window = p.add_mutually_exclusive_group()
    window.add_argument(
        "--minutes", type=float, help="how far back to look (default 60; with `--now`, 5)"
    )
    window.add_argument(
        "--since",
        type=since,
        metavar="TIME",
        help="from this time on: a time of day like `21:30`, or seconds since 1970",
    )
    p.add_argument(
        "--until",
        type=since,
        metavar="TIME",
        help="up to this time rather than now (not with `--now`): a time of day like `15:00` "
        "(yesterday's when it is still to come), or seconds since 1970; `--minutes` then counts "
        "back from it",
    )
    p.add_argument(
        "--language",
        metavar="LANG",
        help="write it in this language, as BCP-47 (default: the language chosen for this "
        "Wavescribe; while none is, it's needed, and the command says so)",
    )
    p.add_argument(
        "--now",
        action="store_true",
        help="what one station is on about now: the one `--stations` names, else the station "
        "heard last",
    )
    p.add_argument(
        "--speak",
        action="store_true",
        help="also read its points aloud on the Wavescribe machine, in the alerts' voice for the "
        "language; an alert stops it at once",
    )
    p.add_argument("--json", action="store_true", help="the server's answer, as one line of JSON")
    p.set_defaults(func=cmd_digest)

    p = sub.add_parser(
        "mcp",
        help="tools for an AI agent: an MCP server on stdin and stdout (experimental)",
        description="A Model Context Protocol server over stdio for an AI agent, in front of "
        "a running Wavescribe's API (/api/v1); experimental. Its tools are the API's "
        "operations the token may use: the common ones as tools of their own, and every "
        "other through list_operations and call_operation. The token decides what the agent "
        "may do. See docs/AGENT_TOOLS.md.",
    )
    p.add_argument(
        "--url",
        type=server_url,
        help="the running `wavescribe serve` (default: the one running in this home, at the "
        f"address its page has; else `{DEFAULT_URL}`)",
    )
    p.add_argument(
        "--token-file",
        metavar="FILE",
        help="the file holding the API token (default: `$WAVESCRIBE_TOKEN_FILE`); `wavescribe "
        "token make --out FILE` writes one",
    )
    p.add_argument(
        "--tags",
        metavar="TAGS",
        help="also offer these groups of operations as tools of their own, comma-separated (e.g. "
        "`radio,alerts`), or `all`; by default the common ones, and the rest through "
        "`list_operations` and `call_operation`",
    )
    p.set_defaults(func=cmd_mcp)
