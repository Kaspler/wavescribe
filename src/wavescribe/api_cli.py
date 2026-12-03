# SPDX-License-Identifier: Apache-2.0
"""``wavescribe api``: every route of ``/api/v1`` as a command, made from the route table
(``web/v1``), so the command line can do what the API can, with the same token, scopes and
refusals (docs/API.md, docs/COMMANDS.md).

``wavescribe api`` lists the operations; ``wavescribe api OPERATION --help`` says what one takes:
the parts of its path as arguments, its query parameters and its body's fields as options
(``--body`` gives the whole body as JSON). The token is read from a file (``--token-file``, else
``$WAVESCRIBE_TOKEN_FILE``), never from the command line, where other users' ``ps`` would see it.

Exit codes: 0 done; 1 nothing found, or Wavescribe failed; 2 the request doesn't fit the route;
3 no Wavescribe answers; 4 Wavescribe refuses as things stand (a 409, a limit); 5 the token
isn't allowed (none, wrong, or without the scope). An answer that carries a ``warning`` (what
the page would say beside it: the add of a receiver whose serial another dongle has) prints it
on stderr too, after the answer; the exit code stays 0.

The route table is imported only when this command runs: it brings in the whole server.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from wavescribe.invocation import typed

OK, NOT_FOUND, USAGE, NOT_RUNNING, REFUSED, NOT_PERMITTED = 0, 1, 2, 3, 4, 5
TIMEOUT_S = 200.0  # an answer, by default: a question waits up to 180 s on the server
MARGIN_S = 20.0  # past an operation's own limit (``x-wait-s``): its answer on its way
TOKEN_ENV = "WAVESCRIBE_TOKEN_FILE"


def command_name(operation: str) -> str:
    return operation.replace("_", "-")


def _option(name: str) -> str:
    return "--" + name.replace("_", "-")


def exit_code(status: int) -> int:
    """The exit code for an HTTP answer's status."""
    if status < 400:
        return OK
    if status in (401, 403):
        return NOT_PERMITTED
    if status in (400, 405, 413):
        return USAGE
    if status in (409, 429):
        return REFUSED
    return NOT_FOUND  # 404, and Wavescribe failing (5xx, 504)


class Failed(Exception):
    def __init__(self, code: int, message: str, answer: Any = None) -> None:
        super().__init__(message)
        self.code, self.answer = code, answer


# -- the commands, made from the table --------------------------------------------------------


def _kinds(schema: dict[str, Any]) -> set[str]:
    t = schema.get("type", "string")
    return {t} if isinstance(t, str) else set(t)


def _value(schema: dict[str, Any]):
    """An argparse ``type`` for one field: JSON for what isn't a plain string or number."""
    kinds = _kinds(schema) - {"null"}

    def parse(text: str) -> Any:
        if text == "null" and "null" in _kinds(schema):
            return None
        if kinds == {"integer"}:
            return int(text)
        if kinds == {"number"}:
            return float(text)
        if kinds == {"string"}:
            return text
        try:
            return json.loads(text)
        except ValueError:
            if "string" in kinds:
                return text  # a number or a word, say: the word as it was typed
            raise argparse.ArgumentTypeError(f"not JSON: {text!r}") from None

    parse.__name__ = "/".join(sorted(kinds)) or "value"
    return parse


def _help(schema: dict[str, Any], fallback: str = "") -> str:
    text = schema.get("description") or fallback
    if "enum" in schema:
        text = f"{text} ({', '.join(map(str, schema['enum']))})".strip()
    return text.replace("%", "%%")


def operation_parser(route: Any) -> argparse.ArgumentParser:
    """The parser of one operation: its path's parts, query parameters and body fields."""
    from wavescribe.web.v1.openapi import _prose

    lines = [route.summary, _prose(route.description)]
    epilog = [f"{route.method} /api/v1{route.path}; scope: {route.scope or 'none (no token)'}"]
    if route.refusals:
        epilog.append(f"Refusal codes: {', '.join(route.refusals)}.")
    p = argparse.ArgumentParser(
        prog=f"{typed('api')} {command_name(route.name)}",
        description="\n\n".join(x for x in lines if x).replace("%", "%%"),
        epilog=" ".join(epilog),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    taken = {"help", "json", "body"}
    for name in _path_names(route):
        p.add_argument(
            name, metavar=name.upper(), type=str, help=_help(route.path_schema(name), f"the {name}")
        )
        taken.add(name)
    for q in route.params:
        taken.add(q.name)
        if _kinds(q.schema) == {"boolean"}:
            p.add_argument(
                _option(q.name),
                dest=f"q_{q.name}",
                action="store_true",
                help=_help(q.schema, q.description),
            )
        else:
            p.add_argument(
                _option(q.name),
                dest=f"q_{q.name}",
                required=q.required,
                metavar=q.name.upper(),
                choices=q.schema.get("enum"),
                type=str
                if "enum" in q.schema or _kinds(q.schema) == {"array"}
                else _value(q.schema),
                help=_help(q.schema, q.description),
            )
    body = route.body or {}
    for name, schema in (body.get("properties") or {}).items():
        if name in taken or schema.get("writeOnly"):
            continue  # a key: only in --body - (from stdin), never on the command line
        if _kinds(schema) == {"boolean"}:
            p.add_argument(
                _option(name),
                dest=f"b_{name}",
                action=argparse.BooleanOptionalAction,
                default=None,
                help=_help(schema),
            )
        elif _kinds(schema) - {"null"} == {"array"} and _kinds(schema.get("items", {})) == {
            "string"
        }:
            p.add_argument(
                _option(name),
                dest=f"b_{name}",
                nargs="*",
                metavar="VALUE",
                default=None,
                help=_help(schema),
            )
        else:
            p.add_argument(
                _option(name),
                dest=f"b_{name}",
                metavar="VALUE",
                default=None,
                type=_value(schema),
                help=_help(schema),
            )
    if route.body is not None:
        secret = [k for k, v in (body.get("properties") or {}).items() if v.get("writeOnly")]
        p.add_argument(
            "--body",
            metavar="JSON",
            help="the whole body as JSON (- reads it from stdin); the options above "
            "change its fields"
            + (f"; {', '.join(secret)} only this way, from stdin" if secret else ""),
        )
    p.add_argument(
        "--json", action="store_true", help="the answer as one line of JSON (default: indented)"
    )
    return p


def _path_names(route: Any) -> list[str]:
    import re

    return re.findall(r"\{(\w+)\}", route.path)


def request_for(route: Any, ns: argparse.Namespace) -> tuple[str, Any]:
    """The path with its query, and the body (None for a route without one)."""
    from urllib.parse import quote, urlencode

    path = route.path
    for name in _path_names(route):
        path = path.replace(f"{{{name}}}", quote(getattr(ns, name), safe=""))
    query: dict[str, str] = {}
    for q in route.params:
        v = getattr(ns, f"q_{q.name}")
        if v is None or v is False:
            continue
        query[q.name] = "true" if v is True else str(v)
    if query:
        path += "?" + urlencode(query)
    if route.body is None:
        return path, None
    body: dict[str, Any] = {}
    raw = getattr(ns, "body", None)
    if raw is not None:
        text = sys.stdin.read() if raw == "-" else raw
        try:
            body = json.loads(text)
        except ValueError as e:
            raise Failed(
                USAGE,
                f'--body isn\'t JSON ({e}): give an object, such as --body \'{{"name": "…"}}\'',
            ) from None
        if not isinstance(body, dict):
            raise Failed(
                USAGE,
                '--body takes a JSON object, such as --body \'{"name": "…"}\', '
                "not a list or a single value",
            )
        secret = [
            k
            for k, v in (route.body.get("properties") or {}).items()
            if v.get("writeOnly") and k in body
        ]
        if secret and raw != "-":  # the command line is seen by other users' `ps`
            raise Failed(
                USAGE,
                f"{', '.join(secret)} is given with --body - (from stdin), "
                "never on the command line",
            )
    for name in route.body.get("properties") or {}:
        v = getattr(ns, f"b_{name}", None)
        if v is not None:
            body[name] = v
    return path, body


# -- the request ------------------------------------------------------------------------------


def read_token(path: str | None) -> str | None:
    """The token in ``path`` (else ``$WAVESCRIBE_TOKEN_FILE``), or None when neither is given.
    A file other users can read is used, with a warning."""
    path = path or os.environ.get(TOKEN_ENV) or None
    if path is None:
        return None
    f = Path(path).expanduser()
    try:
        mode = f.stat().st_mode
        token = f.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise Failed(USAGE, f"can't read the token file {f}: {e.strerror or e}") from None
    if mode & (stat.S_IRGRP | stat.S_IROTH):
        print(f"wavescribe: warning: other users can read {f}: `chmod 600 {f}`", file=sys.stderr)
    if not token:
        raise Failed(USAGE, f"the token file {f} is empty")
    return token


def send(
    url: str,
    method: str,
    path: str,
    token: str | None,
    body: Any,
    stream: str | None = None,
    out: Any = None,
    *,
    wait_s: float | None = None,
) -> Any:
    """Send one request to ``url``'s ``/api/v1``; the answer's JSON, or ``Failed``. A stream
    (``stream``: its media type) is written to ``out`` line by line as NDJSON until it ends.
    An answer is waited for ``TIMEOUT_S``, or past ``wait_s``, the operation's own limit, when
    that is longer. No proxy and no redirect: the token goes to ``url`` and nowhere else
    (``httpclient``)."""
    resp = open_request(url, method, path, token, body, stream=bool(stream), wait_s=wait_s)
    with resp:
        if stream:
            for line in resp:
                if line.strip():
                    out.write(line.decode("utf-8"))
                    out.flush()
            return None
        raw = resp.read()
    return json.loads(raw) if raw else None


def open_request(
    url: str,
    method: str,
    path: str,
    token: str | None,
    body: Any = None,
    *,
    stream: bool = False,
    wait_s: float | None = None,
) -> Any:
    """The response to one request to ``url``'s ``/api/v1``, for the caller to read and close;
    ``Failed`` with the server's refusal, or when nothing answers."""
    import http.client
    import urllib.error
    import urllib.request

    from wavescribe import httpclient

    headers = {"Accept": "application/x-ndjson" if stream else "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{url.rstrip('/')}/api/v1{path}", data, headers, method=method)
    opener = httpclient.opener(urllib.request.ProxyHandler({}))
    try:
        waited = TIMEOUT_S if wait_s is None else max(TIMEOUT_S, wait_s + MARGIN_S)
        return opener.open(req, timeout=None if stream else waited)
    except httpclient.Redirected as e:
        raise Failed(
            NOT_FOUND,
            f"{url} answered with a redirect ({e}); give the address it serves on, with --url",
        ) from None
    except urllib.error.HTTPError as e:
        moved = httpclient.redirected(e)
        if moved:
            raise Failed(
                NOT_FOUND,
                f"{url} answered with a redirect ({moved}); give the "
                "address it serves on, with --url",
            ) from None
        raw = e.read()
        try:
            answer = json.loads(raw)
        except ValueError:  # a page, a proxy's answer: not Wavescribe's API
            said = (raw.decode("utf-8", "replace").strip().splitlines() or [str(e.reason)])[0]
            answer = {
                "error": f"what answers at {url} isn't Wavescribe's API (HTTP {e.code}: "
                f"{said[:120]}); give its address with --url",
                "code": None,
            }
        message = answer.get("error") if isinstance(answer, dict) else str(answer)
        raise Failed(exit_code(e.code), str(message), answer) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", e)
        raise Failed(
            NOT_RUNNING,
            f"no Wavescribe answers at {url} ({reason}): start it with "
            f"`{typed('serve')}`, or give --url",
        ) from None


# -- the command ------------------------------------------------------------------------------


def _routes() -> dict[str, Any]:
    from wavescribe.web.v1 import ROUTES

    return {command_name(r.name): r for r in ROUTES}


def list_operations(routes: dict[str, Any], as_json: bool) -> int:
    if as_json:
        for cmd, r in routes.items():
            print(
                json.dumps(
                    {
                        "command": cmd,
                        "operation": r.name,
                        "method": r.method,
                        "path": f"/api/v1{r.path}",
                        "scope": r.scope,
                        "summary": r.summary,
                    },
                    ensure_ascii=False,
                )
            )
        return OK
    width = max(map(len, routes))
    tag = None
    for cmd, r in sorted(routes.items(), key=lambda kv: (kv[1].tag, kv[0])):
        if r.tag != tag:
            tag = r.tag
            print(f"\n{tag}")
        print(f"  {cmd:<{width}}  {(r.scope or '-'):<7}  {r.summary}")
    print(f"\n`{typed('api')} OPERATION --help` says what one takes; docs/API.md.")
    return OK


def cmd_api(args: argparse.Namespace) -> int:
    routes = _routes()
    if args.operation is None:
        return list_operations(routes, args.json)
    route = routes.get(args.operation)
    if route is None:
        close = [c for c in routes if args.operation in c][:5]
        hint = f"; perhaps {', '.join(close)}" if close else f"; `{typed('api')}` lists them"
        print(f"wavescribe: no operation {args.operation!r}{hint}", file=sys.stderr)
        return USAGE
    ns = operation_parser(route).parse_args(args.rest)
    as_json = args.json or ns.json
    try:
        path, body = request_for(route, ns)
        token = read_token(args.token_file)
        if token is None and route.scope is not None:
            make = typed(f"token make --scope {route.scope} --out FILE")
            raise Failed(
                NOT_PERMITTED,
                f"no token: make one on the Wavescribe machine with "
                f"`{make}`, then give --token-file FILE or ${TOKEN_ENV}",
            )
        url = args.url
        if url is None:
            from wavescribe.agent.home_cli import own_url

            url = own_url()
        answer = send(
            url, route.method, path, token, body, route.stream, sys.stdout, wait_s=route.wait_s
        )
    except Failed as e:
        if as_json and e.answer is not None:
            print(json.dumps(e.answer, ensure_ascii=False))
        print(f"wavescribe: {e}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return OK
    if route.stream is None:
        print(json.dumps(answer, ensure_ascii=False, indent=None if as_json else 2))
        if isinstance(answer, dict) and isinstance(answer.get("warning"), str):
            print(f"wavescribe: warning: {answer['warning']}", file=sys.stderr)  # as the page
    return OK


def add_parser(sub: Any) -> None:
    p = sub.add_parser(
        "api",
        help="do anything the API can, from the route table (docs/API.md)",
        description="Every route of the API for programs (/api/v1) as a command: `api` lists "
        "them, `api OPERATION --help` says what one takes. It asks the Wavescribe running in "
        "this home (or --url) with a token read from a file. Exit codes: 0 done, 1 nothing "
        "found or Wavescribe failed, 2 the request doesn't fit, 3 no Wavescribe answers, "
        "4 refused as things stand, 5 the token isn't allowed.",
    )
    p.add_argument(
        "--url",
        help="the Wavescribe to ask (default: the one running in this home); goes before the "
        "operation",
    )
    p.add_argument(
        "--token-file",
        metavar="FILE",
        help=f"the file that holds the token (default: `${TOKEN_ENV}`), as `token make --out "
        "FILE` writes one; goes before the operation. The token is never taken from the command "
        "line, where other users' `ps` would show it; a file other users can read is used with a "
        "warning",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="the answer, or the refusal, as one line of JSON on stdout; with no operation, the "
        "list as JSON lines",
    )
    p.add_argument(
        "operation",
        nargs="?",
        metavar="OPERATION",
        help="what to do, e.g. list-stations (none: list them)",
    )
    p.add_argument("rest", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_api)
