# SPDX-License-Identifier: Apache-2.0
"""``wavescribe pause``, ``resume``, ``stop``, ``stations`` (``list``, ``add`` and
``translate``; ``kind`` is inputs_cli's), ``alerts rules``, ``alerts mute``,
``alerts unmute`` and ``models recheck``: the ``serve`` that runs in this home, driven from
the Terminal as its page drives it (docs/COMMANDS.md).

Each finds that serve through the home's lock file (``home.running``), which names its page's
address once it listens, and sends what the page sends (``Client``: the ``X-Wavescribe``
header, and this machine's control key). Nothing is decided here: what the server answers, or
its reason for refusing, is what is said. ``own_url`` gives the same serve's address to
``follow``, ``digest`` and ``mcp`` when they get no ``--url``."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import tomllib
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe.agent import inputs_cli
from wavescribe.events import to_json
from wavescribe.home import CONFIG_DIR, READY_PATH  # serve's ready file in its home
from wavescribe.invocation import typed
from wavescribe.platform.sound import VIA
from wavescribe.radio.bandplan import PRIVACY
from wavescribe.radio.confirmations import program_clause

if TYPE_CHECKING:
    from wavescribe.agent.client import Refused

USAGE = 2  # as cli.USAGE: an option or a value that can't be used
NO_LANGUAGE = (
    "no language to read them in has been chosen for this Wavescribe yet, so the {list} list "
    "isn't added: give --translate with the languages to read its stations in, as BCP-47 tags "
    "(fr, pt-BR, uk: any language the translation model writes), or --translate none for their "
    "own words only. Settings > Languages on the page chooses them for every station "
    "that names none"
)
LIST_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
MODES = {"listen": {"transcribe": False}, "transcribe": {"translate": False}, "translate": {}}


class NotReached(Exception):
    """No serve in this home to talk to; the message says why and what to do."""


def server() -> Any:
    """A ``Client`` for the serve that holds this home, or ``NotReached``."""
    from wavescribe import home
    from wavescribe.agent.client import Client

    holder = home.running()
    if holder is None:
        raise NotReached(
            f"Wavescribe isn't running in this home ({home.current().path}): "
            f"start it with `{typed('serve')}`, or open the app"
        )
    url = holder.get("url")
    if not isinstance(url, str) or not url:
        command = holder.get("command")
        command = command if isinstance(command, str) else "serve"
        pid = f" (pid {holder['pid']})" if isinstance(holder.get("pid"), int) else ""
        if command == "serve":
            raise NotReached(f"Wavescribe is starting in this home{pid}: try again in a moment")
        raise NotReached(
            f"`{typed(command)}` runs in this home{pid}, without the page this "
            f"goes through: stop it, then start `{typed('serve')}`"
        )
    return Client(url)


def own_url() -> str:
    """Where ``follow``, ``digest`` and ``mcp`` go without ``--url``: the page of the serve
    running in this home, as its lock file says it; else as its ready file says it
    (``data/serve.json``), while the process that wrote it runs; else ``DEFAULT_URL``. The
    serve may not be on the default port (``--port auto``, as the Mac app starts it)."""
    import json

    from wavescribe import home
    from wavescribe.agent import DEFAULT_URL
    from wavescribe.platform import process_alive

    holder = home.running() or {}
    if isinstance(holder.get("url"), str) and holder["url"]:
        return holder["url"]
    try:
        written = json.loads(READY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        written = None
    if isinstance(written, dict) and isinstance(written.get("url"), str) and written["url"]:
        pid = written.get("pid")
        if isinstance(pid, int) and pid > 1 and process_alive(pid):  # not one a crash left behind
            return written["url"]
    return DEFAULT_URL


def ask(client: Any, method: str, path: str, body: Any = None) -> Any:
    """The server's JSON answer. Every request but a read of the feed (``/feed/v1``) asks the
    API as the person on this machine, with the page's header. Raises ``Refused`` with the
    server's reason, or ``NotReached``."""
    import json

    from wavescribe.agent.client import Refused, Unreachable

    try:
        control = method != "GET" or not path.startswith("/feed/")
        try:
            with client.open(method, path, body=body, control=control) as resp:
                return json.loads(resp.read())
        except Refused as e:
            # The terms of use aren't accepted: a person at the terminal is asked, once.
            from wavescribe.agent import terms_cli

            if e.code != "terms" or not terms_cli.retry_after_refusal(client):
                raise
        with client.open(method, path, body=body, control=control) as resp:
            return json.loads(resp.read())
    except Unreachable:
        raise NotReached(
            f"Wavescribe runs in this home at {client.url} but doesn't answer: "
            "try again in a moment"
        ) from None


def run(work: Any, args: argparse.Namespace) -> int:  # allowed: any command, on server()'s client
    """``work(args, client)`` against this home's serve; what stops it is said on stderr."""
    from wavescribe.agent.client import Refused

    try:
        return int(work(args, server()))
    except NotReached as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 1
    except Refused as e:
        print(f"wavescribe: {_refused(e)}", file=sys.stderr)
        return 1


def _refused(e: Refused) -> str:
    """A refusal's words; one waiting for a confirmation (``acknowledge``, ``unconfirmed``, with
    its kind and act) ends with the command that gives it, not the call a program makes."""
    kind, act, call = (e.fields.get(k) for k in ("kind", "act", "confirm"))
    if e.code not in ("acknowledge", "unconfirmed") or not (kind and act and call):
        return e.message
    said = e.message.removesuffix(program_clause(str(call))).rstrip(".")
    command = typed(f"radio confirm {kind} {str(act).replace('_', '-')}")
    return f"{said}. To confirm it: `{command}`"


def _clock(t: float) -> str:
    from wavescribe.events import local_time

    today = time.strftime("%Y-%m-%d") == local_time(t, "%Y-%m-%d")
    return local_time(t, "%H:%M" if today else "%Y-%m-%d %H:%M")


def _stations(n: int) -> str:
    return "no station" if n == 0 else "1 station" if n == 1 else f"{n} stations"


# -- pause and resume -------------------------------------------------------------------------


def _pause(args: argparse.Namespace, client: Any) -> int:

    before = ask(client, "GET", "/api/v1/hello")
    answer = ask(client, "POST", f"/api/v1/{args.command}", {})
    if args.json:
        print(to_json(answer))
        return 0
    if args.command == "pause":
        if before.get("paused"):
            print(f"Listening was already paused, since {_clock(answer['since'])}.")
        elif n := before.get("listening"):
            print(
                f"Listening paused at {_clock(answer['since'])}: {_stations(n)} stopped; "
                f"`{typed('resume')}` starts {'it' if n == 1 else 'them'} again."
            )
        else:
            print(f"Listening paused at {_clock(answer['since'])}; no station was running.")
    elif not before.get("paused"):
        print("Listening wasn't paused: nothing changed.")
    else:
        running = ask(client, "GET", "/api/v1/hello").get("listening", 0)
        print(f"Listening again: {_stations(running)} running.")
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    return run(_pause, args)


# -- stop -------------------------------------------------------------------------------------

STOP_WAIT_S = 30.0  # as long as the background service gives serve to stop (service.py)


def _stop(args: argparse.Namespace, client: Any) -> int:
    """Asks the serve to stop (``POST /api/v1/stop``, with the page's rights), then waits
    until it has let go of this home."""
    from wavescribe import home

    pid = (home.running() or {}).get("pid")
    answer = ask(client, "POST", "/api/v1/stop")
    deadline = time.monotonic() + STOP_WAIT_S
    while home.running() is not None:
        if time.monotonic() >= deadline:
            which = f" (pid {pid})" if isinstance(pid, int) else ""
            print(
                f"wavescribe: Wavescribe was asked to stop and still runs in this home{which} "
                f"after {STOP_WAIT_S:g} s: it may still be closing a receiver or a download. "
                f"Ask again in a moment"
                + (f", or stop it with `kill {pid}`" if isinstance(pid, int) else ""),
                file=sys.stderr,
            )
            return 1
        time.sleep(0.1)
    print(to_json(answer) if args.json else "Wavescribe stopped.")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    return run(_stop, args)


# -- stations ---------------------------------------------------------------------------------


def _list(args: argparse.Namespace, client: Any) -> int:

    stations = ask(client, "GET", "/feed/v1/stations")
    if args.json:
        for s in stations:
            print(to_json(s))
        return 0
    if not stations:
        print(
            f"No stations yet: add one with `{typed('stations add')}`, or on the page.",
            file=sys.stderr,
        )
        return 0
    rows = [("ID", "NAME", "LANGUAGE", "STATE")]
    rows += [
        (s["id"], s["name"], s.get("language") or "auto", "running" if s["running"] else "off")
        for s in stations
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    if ask(client, "GET", "/api/v1/hello").get("paused"):
        print(f"Listening is paused: `{typed('resume')}` starts what was running.", file=sys.stderr)
    return 0


def cmd_stations_list(args: argparse.Namespace) -> int:
    return run(_list, args)


def example_lists() -> dict[str, Path]:
    """The station lists that come with Wavescribe, ``stations.<name>.example.toml``, by
    name: the home's ``config/`` first, then the package's copy."""
    from wavescribe.home import packaged

    places = [CONFIG_DIR]
    shipped = packaged("stations.example.toml")
    if shipped is not None:
        places.append(shipped.parent)
    found: dict[str, Path] = {}
    for place in places:
        for path in sorted(place.glob("stations.*.example.toml")):
            found.setdefault(path.name[len("stations.") : -len(".example.toml")], path)
    return found


def list_entries(path: Path) -> list[dict[str, Any]]:
    """A station list's stations as the page adds them: each with the list's ``[defaults]``
    under its own values."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    defaults = raw.get("defaults") or {}
    return [{**defaults, **entry} for entry in raw.get("station") or []]


def _entries(args: argparse.Namespace) -> tuple[list[dict[str, Any]], str | None]:
    """What to add (bodies for ``POST /api/v1/stations``) and the list's name, or a
    ``ValueError`` saying what can't be used (exit code 2)."""
    from wavescribe.home import example

    if args.input is None and (args.via or args.kind):
        raise ValueError("--via and --kind are for a station on a sound input, with --input")
    if args.input is not None:
        if args.url or args.list is not None:
            raise ValueError(
                "--input adds a station on a sound input: --url and --list can't go with it"
            )
        if not args.language:
            raise ValueError("give --language for a station on a sound input (--name to call it)")
        heard_in = {"device": args.input, **({"via": args.via} if args.via else {})}
        entry = {"language": args.language, "input": heard_in, "name": args.name}
        entry |= {"privacy": args.kind}  # unnamed: called by what it is, not the device
        entries = [{k: v for k, v in entry.items() if v}]
    elif args.list is not None:
        given = [
            o
            for o, v in (("--url", args.url), ("--name", args.name), ("--language", args.language))
            if v
        ]
        if given:
            raise ValueError(
                f"--list adds a list's own stations: {', '.join(given)} can't go with it"
            )
        name = args.list
        path = example(f"stations.{name}.example.toml") if LIST_NAME.fullmatch(name) else None
        if path is None:
            lists = ", ".join(sorted(example_lists())) or "none"
            raise ValueError(f"there is no station list called {name!r} (the lists: {lists})")
        entries = list_entries(path)
    else:
        missing = [o for o, v in (("--name", args.name), ("--language", args.language)) if not v]
        if not args.url or missing:
            raise ValueError(
                "give --url, --name and --language for a station, or --list NAME for a list of them"
            )
        # As the page: an HLS playlist is heard as one.
        source = "stream_hls" if re.search(r"\.m3u8(\?|$)", args.url, re.I) else "stream"
        entries = [{"name": args.name, "language": args.language, source: args.url}]
    if args.translate is not None and "none" in args.translate and args.translate != ["none"]:
        raise ValueError("--translate none is the original words only: it goes alone")
    for entry in entries:
        if args.translate is not None:  # none: a choice, kept as an empty list
            entry["translate_to"] = [] if args.translate == ["none"] else args.translate
        if args.mode is not None:
            entry.update(MODES[args.mode])
    return entries, args.list


def _add(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.client import Refused

    entries, list_name = _entries(args)
    # A list that names no languages to read in (the world list) takes the home's: with none
    # chosen, it asks rather than pick one. One that names its own was chosen by whoever wrote it.
    if list_name is not None and any("translate_to" not in e for e in entries):
        home = ask(client, "GET", "/api/v1/home-language")
        if home.get("state") == "unset":  # nothing picks a language for the reader
            why = NO_LANGUAGE.format(list=list_name)
            if args.json:
                print(json.dumps({"error": why, "code": "no_language"}, ensure_ascii=False))
            print(f"wavescribe: {why}", file=sys.stderr)
            return USAGE
    there = {s["id"]: s for s in ask(client, "GET", "/feed/v1/stations")}
    added: list[dict[str, Any]] = []
    skipped, failed = [], 0
    for entry in entries:
        if entry.get("id") in there:  # a list's station that is here already
            skipped.append(str(entry["id"]))
            continue
        try:
            added.append(ask(client, "POST", "/api/v1/stations", entry))
        except Refused as e:
            failed += 1
            which = f"{entry.get('id') or entry['name']}: " if list_name else ""
            print(f"wavescribe: {which}{_refused(e)}", file=sys.stderr)
    # A list's stations are only added unless --start says so (all at once is a lot to
    # transcribe); with it, those already here start too.
    start = args.start if args.start is not None else list_name is None
    starting = [s["id"] for s in added] + [i for i in skipped if not there[i]["running"]]
    for sid in starting if start else []:
        try:
            ask(client, "POST", f"/api/v1/stations/{sid}/start", {})
        except Refused as e:
            failed += 1
            print(f"wavescribe: {sid} didn't start: {e.message}", file=sys.stderr)
    now = {s["id"]: s for s in ask(client, "GET", "/feed/v1/stations")}
    for guess in filter(None, (s.get("guess") for s in added)):  # an input taken as a microphone
        print(guess, file=sys.stderr)
    if args.json:
        for station in added:
            if station["id"] in now:
                print(to_json(now[station["id"]]))
    elif list_name is None:
        for station in added:
            state = "running" if now.get(station["id"], station).get("running") else "not started"
            print(
                f"Added {station['name']} as {station['id']} "
                f"({station.get('language') or 'auto'}), {state}."
            )
            if why := station.get("reason"):  # can't run, or runs without text or translation
                print(why[0].upper() + why[1:].rstrip(".") + ".")
    else:
        ids = ", ".join(s["id"] for s in added)
        print(
            f"Added {len(added)} of the {len(entries)} stations of the {list_name} list"
            + (f": {ids}" if ids else "")
            + "."
        )
        if skipped:
            print(f"Skipped {len(skipped)} already here: {', '.join(skipped)}.")
        if start:
            running = [i for i in starting if now.get(i, {}).get("running")]
            print(
                f"Started {_stations(len(running))}"
                + (f": {', '.join(running)}" if running else "")
                + "."
            )
        elif added:
            print("None started: start them on the page, or run this again with --start.")
    return 1 if failed else 0


def cmd_stations_add(args: argparse.Namespace) -> int:
    try:
        _entries(args)  # a usage mistake is said before anything is asked of the server
    except ValueError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return USAGE
    return run(_add, args)


# -- a stretch of stored text, translated afterwards (translate/later.py) ----------------------

ENDED = ("done", "cancelled", "failed")
POLL_S = 1.0


def _translate(args: argparse.Namespace, client: Any) -> int:

    body: dict[str, Any] = {"limit": args.limit}
    if args.hours is not None:
        body["since"] = time.time() - args.hours * 3600
    path = f"/api/v1/stations/{args.station}/translate-later"
    request = ask(client, "POST", path, body)["request"]
    said = ""
    try:
        while request["state"] not in ENDED:
            if not args.json and request["message"] != said:
                said = request["message"]
                print(f"{said}.", file=sys.stderr)
            time.sleep(POLL_S)
            listed = ask(client, "GET", "/api/v1/translate-later")["requests"]
            request = next((r for r in listed if r["id"] == request["id"]), request)
    except KeyboardInterrupt:  # stops the request, after the line under way
        request = ask(client, "DELETE", f"/api/v1/translate-later/{request['id']}")["request"]
        while request["state"] not in ENDED:
            time.sleep(POLL_S)
            listed = ask(client, "GET", "/api/v1/translate-later")["requests"]
            request = next(
                (r for r in listed if r["id"] == request["id"]), {**request, "state": "cancelled"}
            )
    print(to_json(request) if args.json else f"{request['message']}.")
    return 0 if request["state"] == "done" else 1


def cmd_stations_translate(args: argparse.Namespace) -> int:
    if args.hours is not None and not args.hours > 0:
        print("wavescribe: --hours must be more than 0", file=sys.stderr)
        return USAGE
    if not 1 <= args.limit <= 500:
        print("wavescribe: --limit takes a number of lines from 1 to 500", file=sys.stderr)
        return USAGE
    return run(_translate, args)


# -- the parsers ------------------------------------------------------------------------------


# -- alert rules: list, mute, unmute ---------------------------------------------------------

MUTE_FOR = {"hour": "hour", "tomorrow": "tomorrow", "until-unmuted": "until_unmuted"}
RULE_FIELDS = ("id", "kind", "severity", "origin", "enabled", "muted", "muted_until")


def _rule_state(r: dict[str, Any]) -> str:
    if not r.get("enabled", True):
        return "off"
    if r.get("muted"):
        until = r.get("muted_until")
        return f"muted until {_clock(until)}" if until else "muted until unmuted"
    return "on"


def _rule_line(r: dict[str, Any]) -> str:

    return to_json({k: r.get(k) for k in RULE_FIELDS})


def _rules(args: argparse.Namespace, client: Any) -> int:
    rules = ask(client, "GET", "/api/v1/rules")["rules"]
    if args.json:
        for r in rules:
            print(_rule_line(r))
        return 0
    rows = [("ID", "KIND", "SEVERITY", "STATE")]
    rows += [
        (r["id"], r.get("kind", "keyword"), r.get("severity", ""), _rule_state(r)) for r in rules
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for row in rows:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())
    return 0


def cmd_alerts_rules(args: argparse.Namespace) -> int:
    return run(_rules, args)


def _mute(args: argparse.Namespace, client: Any) -> int:
    choice = None if args.alerts_command == "unmute" else MUTE_FOR[args.for_]
    quoted = urllib.parse.quote(args.rule, safe="")
    view = ask(client, "POST", f"/api/v1/rules/{quoted}/mute", {"for": choice})
    rule = next(r for r in view["rules"] if r.get("id") == args.rule)
    if args.json:
        print(_rule_line(rule))
    elif choice is None:
        print(f"{args.rule} is on again: its next match is announced as usual.")
    else:
        print(
            f"{args.rule} is {_rule_state(rule)}: its alerts are still listed, marked muted, "
            "and none of them is announced or sent meanwhile."
        )
    return 0


def cmd_alerts_mute(args: argparse.Namespace) -> int:
    return run(_mute, args)


# -- the Whisper re-check ---------------------------------------------------------------------


def _recheck(args: argparse.Namespace, client: Any) -> int:

    if args.state is None:
        view = ask(client, "GET", "/api/v1/recheck")
    else:
        view = ask(client, "POST", "/api/v1/recheck", {"on": args.state == "on"})
    if args.json:
        print(to_json(view))
    elif not view["on"]:
        print(
            "The Whisper re-check is off: lines heard in another language than their "
            "station's stay as heard."
        )
    elif view.get("model"):
        print(
            f"The Whisper re-check is on ({view['model']}): lines heard in another language "
            "than their station's are listened to again."
        )
    else:
        print(
            "The Whisper re-check is on, but no Whisper model that knows a station's language "
            "is downloaded: nothing is re-checked."
        )
    return 0


def cmd_models_recheck(args: argparse.Namespace) -> int:
    return run(_recheck, args)


def _add_args(p: argparse.ArgumentParser) -> None:
    """``stations add``'s options."""
    p.add_argument("--url", help="the stream's address, `http://` or `https://`")
    p.add_argument("--name", help="what to call it")
    p.add_argument(
        "--language", metavar="TAG", help="what it speaks, as BCP-47 (`es-ES`), or `auto`"
    )
    p.add_argument(
        "--list",
        metavar="NAME",
        help="add every station of a list that comes with Wavescribe instead, "
        "`stations.NAME.example.toml` (`world`: news in eight languages), skipping those already "
        "here (not with `--url`, `--name` or `--language`)",
    )
    p.add_argument(
        "--translate",
        nargs="+",
        metavar="TAG",
        help="translate into these languages, or `none` for their own words only (default: the "
        "languages chosen for this Wavescribe; a list whose stations name none, as `world`, asks "
        "for `--translate` while none is chosen, exit code 2, and with `--json` prints "
        '`{"error", "code": "no_language"}`)',
    )
    p.add_argument(
        "--mode",
        metavar="MODE",
        choices=list(MODES),
        help="`listen` (listen only: no text, no model needed), `transcribe`, or `translate` "
        "(transcribe and translate; the default)",
    )
    p.add_argument(
        "--start",
        action=argparse.BooleanOptionalAction,
        help="start it now, or only add it (default: a station named with `--url` or `--input` "
        "starts, a list's stations are only added). With a list, `--start` also starts its "
        "stations that were here already",
    )
    p.add_argument(
        "--input",
        metavar="NAME",
        help="a radio heard through this computer's sound input NAME, as `inputs list` shows "
        "it (with `--language`; not with `--url` or `--list`); with no `--name`, called by what "
        "it is: Microphone, Radio by cable",
    )
    p.add_argument(
        "--via",
        choices=list(VIA),
        help="with `--input`: whether it is a cable from the radio or the microphone (default: "
        "a cable only for a line input, else the microphone, which is said; a microphone's sound "
        "is never kept or played, and its words stay on this computer until let out)",
    )
    p.add_argument(
        "--kind",
        choices=list(PRIVACY),
        help="with `--input`: the kind of radio it hears (default: broadcast). One that asks a "
        "confirmation first, as private radio does, is refused until it is given, and the "
        "refusal says how",
    )


def add_parser(sub: Any) -> None:
    def json_arg(p: argparse.ArgumentParser, help: str, *, under: bool = False) -> None:
        # Under `stations`, no default of its own: `stations --json list` keeps the --json.
        p.add_argument(
            "--json", action="store_true", help=help, default=argparse.SUPPRESS if under else False
        )

    # Each command by its name, as scripts/commit_checks.py reads them from the source.
    here = "the Wavescribe running in this home"
    pause = sub.add_parser("pause", help=f"pause all listening in {here}")
    resume = sub.add_parser("resume", help=f"resume listening in {here}")
    for p, paused in (
        (pause, '{"paused": true, "since": 1777882502.1}'),
        (resume, '{"paused": false, "since": null}'),
    ):
        json_arg(p, f"the server's answer, as one line of JSON: `{paused}`")
        p.set_defaults(func=cmd_pause)
    stop = sub.add_parser(
        "stop",
        help=f"stop {here}, as Ctrl-C stops it",
        description="Stops the serve running in this home, as Ctrl-C stops it, through its "
        "page (POST /api/v1/stop), and waits until it has. One the background service runs "
        "stays stopped until the next login, or until `service install`.",
    )
    json_arg(
        stop, 'the server\'s answer, once it has stopped, as one line of JSON: `{"stopping": true}`'
    )
    stop.set_defaults(func=cmd_stop)

    stations = sub.add_parser(
        "stations",
        help="list the stations of the Wavescribe running in this home, add some, "
        "or translate what one said afterwards",
    )
    stations.set_defaults(func=cmd_stations_list)
    json_arg(
        stations,
        "one JSON object per station, as `/feed/v1/stations` gives it (docs/FEED.md#pull-feedv1)",
    )
    actions = stations.add_subparsers(dest="stations_command", metavar="ACTION")
    p = actions.add_parser("list", help="the stations, and which are running (default)")
    json_arg(p, "one JSON object per station, as /feed/v1/stations gives it", under=True)
    p.set_defaults(func=cmd_stations_list)
    p = actions.add_parser(
        "add",
        help="add an internet station by its stream address, a list of them, or a radio heard "
        "through a sound input",
    )
    _add_args(p)
    json_arg(
        p,
        "one JSON object per station added, as `stations list --json` gives it; what was "
        "skipped or refused goes to stderr",
        under=True,
    )
    p.set_defaults(func=cmd_stations_add)
    p = actions.add_parser(
        "translate",
        help="translate a station's stored lines that have no translation, now, "
        "behind what is being said",
    )
    p.add_argument("station", metavar="ID", help="the station, by its id (stations list)")
    p.add_argument(
        "--hours", type=float, metavar="H", help="the lines heard in the last H hours (default: 24)"
    )
    p.add_argument(
        "--limit",
        type=int,
        default=500,
        metavar="N",
        help="at most N lines, the newest first (default and most: 500)",
    )
    json_arg(
        p,
        "the request as it ended, as one line of JSON, as `GET /api/v1/translate-later` "
        "gives it (docs/API.md#routes)",
        under=True,
    )
    p.set_defaults(func=cmd_stations_translate)
    inputs_cli.add_parsers(sub, actions, json_arg)
