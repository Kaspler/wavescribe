# SPDX-License-Identifier: Apache-2.0
"""The route table of ``/api/v1`` and the dispatcher that serves it (docs/API.md).

Each route is declared once, with ``route``: its method and path, the token scope it needs, a
name (the API description's operationId, and the name programs call it by), a summary, its
query parameters, the schema of its body and of its answer, an example answer and the codes it
can refuse with. The API description (``openapi.py``) is made from the table, so it says what
the routes do.

What every request goes through, in order: the route is found (404, 405); a token is checked
(401 ``token_required`` or ``bad_token``; 403 ``remote_off`` for a control or admin token made
for this machine alone, used from elsewhere; 403 ``scope``), or a request with none is given
the page's rights where the page's own requests pass, or a reader's where the page's reads are
open (``_granted``); the token's rate (429 ``slow_down``); the query and body are checked
against the route's schemas (400 ``bad_request``, 413 ``too_large``); then the route runs. A
refusal of Wavescribe's own (its ``code`` says which) is 409, but 403 ``not_given`` for what is
aimed at a kind of radio the token isn't given, as a scope is; something not found 404, and a
fault nobody expected 500 ``internal``, logged (web/unexpected.py). Each request leaves one
audit line: the route's path (never the request's words, query or body), the answer's status,
the token's id and the scope, and whether it came from this machine.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from wavescribe import jsonsafe, refusal
from wavescribe.admin import AdminError
from wavescribe.config import FILE_CONFIRM, asks_to_confirm
from wavescribe.events import to_json
from wavescribe.log import field_text
from wavescribe.radio.bandplan import NOT_GIVEN
from wavescribe.radio.confirmations import program_clause, says
from wavescribe.web import feed, unexpected
from wavescribe.web.server import CONTROL_HEADER, REMOTE_ASK_OFF
from wavescribe.web.v1 import given
from wavescribe.web.v1.schema import validate

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.radio.bandplan import Exports

log = logging.getLogger(__name__)
audit = logging.getLogger("wavescribe.api.audit")

PREFIX = "/api/v1"
MAX_BODY = 16_384  # bytes in a request body
RATE_PER_S = 5.0  # requests a token may make each second, on average…
RATE_BURST = 30  # …and at once, after a quiet spell
SCOPES = ("read", "control", "admin")
SAVED = "."  # in ``Route.settings``: the whole answer is a setting as saved
# The person at the page on this machine, as a request with no token is given it (``_granted``):
# no token is made. Its id names it in the audit line and keys its questions' and digests'
# allowance; ``grant`` tells it from a token.
PAGE = {
    "id": "page",
    "label": "the page on this machine",
    "scopes": ["admin"],
    "all_kept": True,
    "grant": "page",
}
# Whoever reads along where the page's reads need no token (``_granted``): what was said, as
# another machine is given it, by the routes that give what the page's reads give; a question
# or a digest only with the page's header, and from another machine under
# ``--allow-remote-ask``. Nothing else, and no change.
READER = {
    "id": "reader",
    "label": "a reader of what was said",
    "scopes": ["read"],
    "grant": "reader",
}
READS = frozenset(
    {
        "GET /",
        "GET /utterances",
        "GET /utterances/days",
        "GET /search",
        "GET /alerts",
        "GET /alerts/{id}",
        "GET /digests",
        "GET /digests/{id}",
        "POST /ask",
        "POST /digest",
        "POST /digest/{id}/cancel",
    }
)
ID = {"type": "string", "pattern": "^[a-z0-9_-]+$", "maxLength": 80}
REFUSAL = {
    "type": "object",
    "required": ["error", "code"],
    "properties": {
        "error": {"type": "string", "description": "why, in a sentence for the person"},
        "code": {"type": "string", "description": "why, for a program (docs/API.md)"},
    },
}
# Refusal codes that every route starting something (a station, listening) can answer with,
# besides its own: listed once, here, so each such route declares them alike. ``terms``: the
# terms of use aren't accepted yet (``wavescribe.terms``).
STARTS: tuple[str, ...] = ("terms",)
WRITTEN = object()  # a route that wrote its answer itself (a stream) returns this

Fn = Callable[["Call"], Any]


@dataclass(frozen=True)
class Param:
    """A query parameter: its name, its schema (a string, integer, number, boolean, or an array
    of strings given comma-separated) and what it means."""

    name: str
    schema: dict[str, Any]
    description: str
    required: bool = False


@dataclass(frozen=True)
class Route:
    method: str
    path: str  # with {name} for each part of the path, as "/stations/{id}"
    name: str
    fn: Fn
    scope: str | None  # None: no token needed (the API description, hello, a notification)
    summary: str
    description: str = ""
    params: tuple[Param, ...] = ()
    body: dict[str, Any] | None = None
    response: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    example: Any = None
    refusals: tuple[str, ...] = ()
    tag: str = "general"
    # The bytes its request body may have, where that is more than MAX_BODY: a scan's list of
    # every channel of a band.
    max_body: int = MAX_BODY
    stream: str | None = None  # the media type of a streamed answer
    # One of the few operations an agent is offered as its own tool by default (``wavescribe
    # mcp``); the rest it reaches through call_operation.
    core: bool = False
    # What it does that waits for the terms of use (``terms.GATED``: ``send`` for an answer that
    # holds what was said, ``assistant``, ``download``, ``listen``), checked before it runs.
    gate: str | None = None
    # How long its answer may take at most, in seconds, when that is longer than a client waits
    # by default (api_cli.TIMEOUT_S): ``x-wait-s``, which the command line and the agent tools
    # wait for.
    wait_s: float | None = None
    # The keys of an answer that hold settings as saved (its rules, its outputs, the digest
    # schedule), and ``SAVED`` for an answer that is itself one (the output a save gives): the
    # stations a setting there names are given as they are (``given.stations_out``), so that one
    # sent back as it was read never names fewer (an empty list means every station). What the
    # answer works out beside them is filtered as ever.
    settings: tuple[str, ...] = ()
    # A refusal that never depends on the id in its path (a route only for this machine, a
    # field given only here), checked before the id is looked up: so a station hidden from the
    # caller answers as an id no station has, whatever else is refused.
    ahead: Fn | None = None
    status: int = 200
    # The schema of each part of the path, by name (ID when not given).
    path_params: dict[str, dict[str, Any]] = field(default_factory=dict)
    regex: re.Pattern[str] = field(default=re.compile(""), compare=False)

    def path_schema(self, name: str) -> dict[str, Any]:
        return self.path_params.get(name, ID)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


ROUTES: list[Route] = []
# The modules that declare routes, in the table's order (and so openapi's): each module's
# routes in the order its file declares them (``in_order``), never in the order the modules
# happen to be imported, which a sibling's import changes.
MODULES = (
    "core",
    "heard",
    "inputs",
    "digests",
    "find",
    "jobs",
    "journey",
    "later",
    "openapi",
    "plan",
    "radio",
    "moment",
    "closeup",
    "rds",
    "settings",
    "terms",
    "tuner",
)


def in_order(routes: Iterable[Route], modules: tuple[str, ...] = MODULES) -> list[Route]:
    """``routes`` in the order of ``modules``, each module's as its file declares them. A route
    of a module not listed is a ValueError: list it."""

    def key(r: Route) -> tuple[int, int]:
        return modules.index(r.fn.__module__.rpartition(".")[2]), r.fn.__code__.co_firstlineno

    return sorted(routes, key=key)


def route(
    method: str, path: str, *, name: str, scope: str | None, summary: str, **kw: Any
) -> Callable[[Fn], Fn]:
    """Declare a route of ``/api/v1`` (the module docstring says what each field is for)."""
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"no scope {scope!r}")

    if kw.get("gate") and "terms" not in kw.get("refusals", ()):
        kw["refusals"] = (*kw.get("refusals", ()), "terms")

    def add(fn: Fn) -> Fn:
        pattern = re.sub(r"\{(\w+)\}", lambda m: f"(?P<{m[1]}>[^/]+)", path)
        made = Route(
            method,
            path,
            name,
            fn,
            scope,
            summary,
            description=kw.pop("description", None) or (fn.__doc__ or "").strip(),
            regex=re.compile(f"^{pattern}$"),
            **kw,
        )
        if any(r.key == made.key or r.name == name for r in ROUTES):
            raise ValueError(f"{made.key} ({name}) is declared twice")
        ROUTES.append(made)
        return fn

    return add


class Refused(Exception):
    """An answer other than 200: ``status``, ``code`` and the sentence, with ``extra`` fields
    beside them and ``headers``."""

    def __init__(
        self,
        status: int,
        code: str,
        error: str,
        *,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(error)
        self.status, self.code, self.extra = status, code, extra
        self.headers = headers or {}

    def body(self) -> dict[str, Any]:
        return {"error": str(self), "code": self.code, **self.extra}


@dataclass
class Call:
    """One request to a route: the handler it came through (``h``), the parts of its path, its
    query and body (checked), and the token that let it in."""

    h: Any
    route: Route
    path: dict[str, str]
    query: dict[str, Any]
    body: Any
    token: dict[str, Any] | None  # the token's entry, without its hash (App.token_entry)
    here: bool  # from this machine, not through a proxy
    keyed: bool = False  # carries this machine's control key: a command run here, not the page
    acts: list[str] = field(default_factory=list)  # named in the audit line (``act``)
    # What runs once the answer is written and sent (``POST /stop``), in order
    then: list[Callable[[], None]] = field(default_factory=list)

    @property
    def person(self) -> bool:
        """The person on the Wavescribe machine, by a command run there (``wavescribe token``,
        ``wavescribe terms``): a request with no token (the page's rights, from this machine)
        that carries this machine's control key, which any program run there as the same user
        that reads Wavescribe's folder can send (the agent tools without a token too). A token
        sent with the key is still judged by the token: an agent tool holding one is never
        taken for the person."""
        return self.keyed and self.token is not None and self.token.get("grant") == PAGE["grant"]

    def may(self, scope: str) -> bool:
        from wavescribe.app import token_grants

        return self.token is not None and scope in token_grants(self.token)

    def needs(self, scope: str, what: str) -> None:
        """Refuse unless the token has ``scope``: for a field of a route that asks more than the
        route itself, such as confirming a kind of radio while adding a station."""
        if not self.may(scope):
            raise Refused(403, "scope", f"{what} needs {_a(scope)} token", needs=scope)
        self.acts.append(what)

    @property
    def hub(self) -> Any:
        return self.h.server.hub

    @property
    def app(self) -> App:
        return self.h.server.hub.app

    def every_kind(self) -> bool:
        """A token that reads all that is kept, used on this machine: given every kind of
        radio (``given.classes_of``)."""
        return bool(self.here and self.token is not None and self.token.get("all_kept"))

    def exports(self) -> Exports | None:
        """What this request may be given of what was heard: everything (None) for an admin
        token that reads all that is kept, used on this machine (the page's); all of it but a
        microphone kept here for another token that reads all that is kept, used here;
        otherwise what may leave this machine (radio/bandplan.py), as the feed gives, also to a
        program here, and to an admin token here a microphone's words too."""
        if self.here and self.may("admin"):
            return None if self.every_kind() else self.hub.exports(room_too=True)
        if self.every_kind():
            return self.hub.kept_but_room()
        return self.hub.exports()


class Limiter:
    """A bucket per token and kind: ``RATE_BURST`` requests at once, refilled at ``RATE_PER_S``
    a second. ``take`` says how many seconds to wait, or 0 when the request may go on."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._streams: dict[str, int] = {}

    def open_stream(self, token: str, most: int) -> bool:
        """Count a stream ``token`` opens, unless it has ``most`` open already (False)."""
        with self._lock:
            if self._streams.get(token, 0) >= most:
                return False
            self._streams[token] = self._streams.get(token, 0) + 1
            return True

    def close_stream(self, token: str) -> None:
        with self._lock:
            left = self._streams.get(token, 1) - 1
            if left > 0:
                self._streams[token] = left
            else:
                self._streams.pop(token, None)

    def take(
        self,
        token: str,
        kind: str = "call",
        *,
        rate: float = RATE_PER_S,
        burst: float = RATE_BURST,
        now: float | None = None,
    ) -> float:
        now = time.monotonic() if now is None else now
        with self._lock:
            level, then = self._buckets.get((token, kind), (burst, now))
            level = min(burst, level + (now - then) * rate)
            if level < 1:
                self._buckets[(token, kind)] = (level, now)
                return (1 - level) / rate
            self._buckets[(token, kind)] = (level - 1, now)
            if len(self._buckets) > 1000:  # tokens revoked long ago
                self._buckets = dict(list(self._buckets.items())[-500:])
            return 0.0


def limited(seconds: float, what: str = "requests") -> Refused:
    wait = max(1, round(seconds + 0.5))
    return Refused(
        429,
        "slow_down",
        f"too many {what} with this token; try again in {wait} s",
        headers={"Retry-After": str(wait)},
        retry_after=wait,
    )


# -- serving ----------------------------------------------------------------------------------


def handle(h: Any, method: str) -> None:
    """Serve one request to ``/api/v1`` on the server's handler ``h``."""
    url = urlsplit(h.path)
    path = url.path[len(PREFIX) :] or "/"
    found: Route | None = None
    fields: dict[str, str] = {}
    status, token_id, scope = 500, None, None
    call: Call | None = None
    then: list[Callable[[], None]] = []  # run once the answer is sent (``Call.then``)
    try:
        found, fields = _find(method, path)
        scope = found.scope
        errors = [e for k, v in fields.items() for e in validate(v, found.path_schema(k), k)]
        if errors:
            raise Refused(404, "not_found", f"no such {path}: {errors[0]}", fields=errors)
        token = _token(h, found)
        token_id = token["id"] if token else None
        if token is not None and token.get("grant") != PAGE["grant"]:  # the page isn't held back
            wait = _limiter(h).take(str(token_id))
            if wait:
                raise limited(wait)
        query = _query(found, url.query)
        body = _body(h, found)
        page = token is not None and token.get("grant") == PAGE["grant"]
        if page and h._holds_key():
            token_id = "cli"  # a command run on this machine with its key, as confirmations say
        call = Call(h, found, fields, query, body, token, h._here() or page, h._holds_key())
        answer = _run(found, call)
        if answer is WRITTEN:
            status = 200
            return
        status = found.status
        _reply(h, status, answer)
        then = call.then
    except Refused as e:
        status = e.status
        if e.status == 413:
            h.close_connection = True  # the body wasn't read
        _reply(h, e.status, e.body(), e.headers)
    except Exception as e:  # noqa: BLE001 - a fault of Wavescribe's own, never the request's
        route = f"{PREFIX}{found.path}" if found else "(no route)"
        if getattr(h, "answering", False):
            h.close_connection = True
            unexpected.cut_short(e, method, route)
        else:
            status, data = unexpected.answer(e, method, route)
            _reply(h, status, data)
    finally:
        acts = ",".join(call.acts) if call is not None else ""
        if not _pages_read(method, token_id, acts, status):
            _audit(
                method,
                f"{PREFIX}{found.path}" if found else "(no route)",
                status,
                token_id,
                scope,
                "loopback" if h._here() else "other",
                acts,
            )
    if then:
        _after_reply(h, then, method, f"{PREFIX}{found.path}" if found else "(no route)")


def _after_reply(h: Any, steps: list[Callable[[], None]], method: str, route: str) -> None:
    """What a route left to run once its answer is written (``Call.then``), outside the
    request's own handling: the answer is sent first, a client gone meanwhile stops none of
    them, and one that raises is logged as its own failure and the next still runs; the
    request, answered, is never answered again."""
    try:
        h.wfile.flush()  # sent before what follows it (it may end the server)
    except OSError:
        h.close_connection = True  # the client went away: what it asked for still happens
    for step in steps:
        try:
            step()
        except Exception as e:  # a fault of Wavescribe's own, after the answer
            log.error(
                "after_reply_failed",
                exc_info=e,
                extra={"fields": {"method": method, "route": route}},
            )


def _pages_read(method: str, token_id: str | None, acts: str, status: int) -> bool:
    """The page's own read answered: what it shows, asked again every second or so while it is
    open (a close-up, the waterfalls, the lines). It leaves no audit line, or they would bury
    what was done. It is any GET or HEAD from this machine with the page's header and no token
    or key (a program there sending that header too), with no ``acts``. What the page does, a
    read that asks for more than its route, one refused (a status of 400 or more, no route
    too: a probe leaves a trace), and everything a token or a command sends each leave one."""
    return token_id == PAGE["id"] and method in ("GET", "HEAD") and not acts and status < 400


def _audit(
    method: str,
    path: str,
    status: int,
    token: str | None,
    scope: str | None,
    origin: str,
    acts: str,
) -> None:
    """One line per request but the page's own reads (``_pages_read``), in the text log and as
    fields in the JSON log: the route's path as declared (never the request's), never a query
    or a body."""
    fields = {
        "method": method,
        "route": path,
        "status": status,
        "token": token or "-",
        "scope": scope or "-",
        "origin": origin,
        **({"act": acts} if acts else {}),
    }
    audit.info(
        "api %s %s %d token=%s scope=%s from=%s%s",
        method,
        path,
        status,
        token or "-",
        scope or "-",
        origin,
        f" act={field_text(acts)}" if acts else "",  # quoted when not one word, as a field is
        extra={"fields": fields},
    )


def no_station(sid: str) -> Refused:
    """404 ``not_found`` for a station id no station has, with where the ids are."""
    return Refused(404, "not_found", f"no station {sid!r}: GET {PREFIX}/stations lists them")


def _a(word: str) -> str:
    return f"{'an' if word[:1] in 'aeiou' else 'a'} {word}"


def _find(method: str, path: str) -> tuple[Route, dict[str, str]]:
    allowed = []
    # A path the table names word for word is that route's where another's parts don't take
    # those words: ``/alerts/settings`` names no alert, though a rule may be called ``try``.
    literal = any(r.path == path for r in ROUTES)
    for r in ROUTES:
        m = r.regex.match(path)
        if m is None:
            continue
        fields = m.groupdict()
        if literal and any(validate(v, r.path_schema(k), k) for k, v in fields.items()):
            continue
        if r.method == method:
            return r, fields
        allowed.append(r.method)
    if allowed:
        raise Refused(
            405,
            "method_not_allowed",
            f"{path} takes {', '.join(sorted(allowed))}",
            headers={"Allow": ", ".join(sorted(allowed))},
        )
    raise Refused(
        404, "no_route", f"no route {path} in {PREFIX}: GET {PREFIX}/openapi.json lists them"
    )


def _token(h: Any, r: Route) -> dict[str, Any] | None:
    from wavescribe.app import token_grants
    from wavescribe.invocation import typed

    if r.scope is None:
        return None
    app = h.server.hub.app
    if app is None:
        raise Refused(409, "no_app", "this run has no API (it was started without its settings)")
    challenge = {"WWW-Authenticate": "Bearer"}
    given = feed.bearer(h)  # the header only: never a token in the URL, which logs keep
    if feed.holds_no_token(h):
        # A token sent, but not as one: never taken for a request with none, which may be
        # given the page's rights or a reader's.
        raise Refused(
            401,
            "bad_token",
            "the Authorization header holds no token: send it as Authorization: Bearer "
            "<token> (docs/API.md says how to make one)",
            headers=challenge,
        )
    if given is None:
        granted = _granted(h, r)
        if granted is not None and r.scope in token_grants(granted):
            return granted
        raise Refused(
            401,
            "token_required",
            "this needs a token, sent as Authorization: Bearer "
            "<token> (docs/API.md says how to make one)",
            headers=challenge,
        )
    entry = app.token_entry(given)
    if entry is None:
        raise Refused(
            401,
            "bad_token",
            "no such token: it was revoked, or isn't whole. Copy "
            "it whole, or make another on the Wavescribe machine: "
            f"`{typed('token make')}`",
            headers=challenge,
        )
    if not h._here() and not app.token_reaches(entry["id"]):
        make = typed(
            " ".join(["token make", *(f"--scope {x}" for x in entry.get("scopes", [])), "--remote"])
        )
        raise Refused(
            403,
            "remote_off",
            "this token is for programs on the Wavescribe machine "
            "itself: a control or admin token is used from elsewhere only when it was "
            f"made for that. On the Wavescribe machine, make one that is: `{make}` "
            "(docs/API.md)",
        )
    if r.scope not in token_grants(entry):
        away = "" if h._here() or r.scope not in ("control", "admin") else " --remote"
        make = typed(f"token make --scope {r.scope}{away}")
        raise Refused(
            403,
            "scope",
            f"this needs {_a(r.scope)} token; this one is "
            f"{', '.join(entry.get('scopes', [])) or 'none'}. On the Wavescribe "
            f"machine, make one that may: `{make}`",
            needs=r.scope,
        )
    return entry


def _granted(h: Any, r: Route) -> dict[str, Any] | None:
    """What a request with no token is given: the page's rights (``PAGE``: admin, and
    everything kept) for one from this machine that sends the page's header: ``_is_local``
    (web/server.py), not through a proxy, or holding this machine's control key, compared in
    constant time and never logged; its Host header
    names this machine, as every request's must (``_host_ok``). Else, for a route of
    ``READS`` where the page's reads need no token (``feed.reads_open``), a reader's
    (``READER``: read, and what may leave this machine); one that asks the model also needs the
    page's header, against another website's form, and from another machine
    ``--allow-remote-ask``, without which it is refused as a token's question is (403
    ``remote_ask_off``). None otherwise."""
    header = h.headers.get(CONTROL_HEADER) == "1"
    if header and h._is_local():
        return dict(PAGE)
    if r.key not in READS or not feed.reads_open(h):
        return None
    if r.method == "GET":
        return dict(READER)
    if not h._here() and not getattr(h.server, "remote_ask", False):
        raise Refused(403, "remote_ask_off", REMOTE_ASK_OFF)
    return dict(READER) if header else None


def _limiter(h: Any) -> Limiter:
    server = h.server
    limiter = getattr(server, "api_limits", None)
    if limiter is None:
        with _MADE:
            limiter = getattr(server, "api_limits", None) or Limiter()
            server.api_limits = limiter
    return limiter


_MADE = threading.Lock()


def _query(r: Route, raw: str) -> dict[str, Any]:
    given = {k: v[-1] for k, v in parse_qs(raw, keep_blank_values=True).items()}
    known = {p.name: p for p in r.params}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise Refused(
            400,
            "bad_request",
            f"{r.path} takes no parameter {unknown[0]!r}",
            fields=[f"{k} isn't known here" for k in unknown],
        )
    out: dict[str, Any] = {}
    errors: list[str] = []
    for p in r.params:
        if p.name not in given:
            if p.required:
                errors.append(f"{p.name} is required")
            continue
        try:
            value = _coerce(given[p.name], p.schema)
        except ValueError:
            errors.append(f"{p.name} must be {p.schema.get('type')}")
            continue
        errors += validate(value, p.schema, p.name)
        out[p.name] = value
    if errors:
        raise Refused(400, "bad_request", errors[0], fields=errors)
    return out


def _coerce(text: str, schema: dict[str, Any]) -> Any:
    kind = schema.get("type")
    if kind == "integer":
        return int(text)
    if kind == "number":
        if not math.isfinite(number := float(text)):  # nan, inf: no number a route can use
            raise ValueError(text)
        return number
    if kind == "boolean":
        if text in ("true", "1"):
            return True
        if text in ("false", "0"):
            return False
        raise ValueError(text)
    if kind == "array":
        return [s.strip() for s in text.split(",") if s.strip()]
    return text


def _body(h: Any, r: Route) -> Any:
    size = h.headers.get("Content-Length") or "0"
    if not (size.isascii() and size.isdigit()):
        raise Refused(400, "bad_request", "Content-Length isn't a number")
    length = int(size)
    if length > (most := r.max_body):
        raise Refused(413, "too_large", f"a request body may have at most {most} bytes", limit=most)
    raw = h.rfile.read(length) if length else b""
    if r.body is None:
        return None  # a body is read and set aside where the route takes none
    try:
        value = jsonsafe.loads(raw) if raw.strip() else {}
    except (ValueError, UnicodeDecodeError) as e:
        raise Refused(400, "bad_json", f"the body isn't JSON: {e}") from None
    errors = validate(value, r.body, "body")
    if errors:
        raise Refused(400, "bad_request", errors[0], fields=errors)
    return value


def confirm_route(kind: str, act: str) -> str:
    """The call that confirms ``act`` for ``kind``: an admin token's own."""
    return f"POST {PREFIX}/radio/confirmations/{kind}/{act} (an admin token)"


def confirming(code: str | None, words: str, extra: dict[str, Any]) -> str:
    """A refusal waiting for a confirmation (``acknowledge``, ``unconfirmed``) as /api/v1 gives
    it: ``extra`` gains its ``kind`` (else its ``privacy``), ``act`` (else ``listen``), ``says``
    and ``confirm``; ``acknowledge``'s words end with that call, never the stations file's
    ``acknowledge``, which no request here reads. Other refusals keep their words."""
    kind = extra.get("kind") or extra.get("privacy")
    if code not in ("acknowledge", "unconfirmed") or not kind:
        return words
    act = extra.get("act") or "listen"
    call = confirm_route(str(kind), str(act))
    extra.update(kind=kind, act=act, says=extra.get("says") or says(str(kind), str(act)))
    extra["confirm"] = call
    if code != "acknowledge":
        return words
    for confirm in (FILE_CONFIRM, "Confirm"):
        if words.endswith(clause := asks_to_confirm(confirm)):
            words = words[: -len(clause)] + asks_to_confirm("Confirm")
            break
    return f"{words.rstrip('.')}{program_clause(call)}"


def terms_refused(error: str) -> Refused:
    """409 ``terms``: what the request asks waits for the terms of use, with the routes that read
    them and accept them (the person's own decision, an admin token's call)."""
    return Refused(
        409, "terms", error, read=f"GET {PREFIX}/terms", accept=f"POST {PREFIX}/terms/accept"
    )


def _run(r: Route, call: Call) -> Any:
    from wavescribe import terms
    from wavescribe.admin import UnknownReceiver
    from wavescribe.app import NotFound

    if r.gate is not None:
        # An answer with what was said: a reader set up under an older text carries on, as a
        # feed token does.
        waiting = terms.terms_needed(r.gate, carrying_on=r.gate == "send")
        if waiting is not None:
            raise terms_refused(str(waiting))
    if r.ahead is not None:
        r.ahead(call)
    # A station of a kind of radio the token isn't given, or on a microphone kept here, is none
    # to it: its routes answer as for an id no station has, and every answer leaves it out
    # (web/v1/given.py).
    classes = given.classes_of(call)
    hidden = given.hidden_of(call)
    if hidden and r.path.startswith("/stations/{id}") and call.path.get("id") in hidden:
        raise no_station(call.path["id"])
    # Why a receiver doesn't hear a station, as the token may be told it (where it sits only
    # where that kind is given), wherever an answer or a refusal says it.
    said = given.reach_said(call.app, classes) if classes is not None else {}

    def out(x: Any) -> Any:
        kept = given.stations_out(hidden, x, settings=r.settings, saved=SAVED in r.settings)
        return given.said_out(said, kept)

    try:
        return out(r.fn(call))
    except Refused as e:
        if said and str(e) != (told := given.said_out(said, str(e))):
            raise Refused(e.status, e.code, told, headers=e.headers, **out(e.extra)) from None
        e.extra = out(e.extra)
        raise
    except (NotFound, UnknownReceiver) as e:
        raise Refused(404, "not_found", out(str(e)), **out(_fields(e))) from None
    except refusal.Refusal as e:  # ChangeError, AdminError, RadioError, ConfigError, ModelError
        if e.code == "terms":  # an action inside that waits for the terms of use
            raise terms_refused(str(e)) from None
        extra = out(_fields(e))
        told = confirming(e.code, out(str(e)), extra)  # the call here, not the page's
        # Aimed at a kind of radio the token isn't given: its limit, as a scope is (403).
        status = 403 if e.code == NOT_GIVEN else 409
        raise Refused(status, e.code or "refused", told, **extra) from None
    except AdminError as e:  # a sentence written for the person: as written, as on the page
        raise Refused(400, "bad_request", out(str(e))) from None
    except ValueError as e:  # a value the domain's checks turned down, in their words
        raise Refused(400, "bad_request", f"bad request: {e}") from None


def _fields(e: refusal.Refusal) -> dict[str, Any]:
    return {
        k: v
        for k, v in {**refusal.fields(e), **getattr(e, "extra", {})}.items()
        if k not in ("error", "code")
    }


def _reply(h: Any, status: int, data: Any, headers: dict[str, str] | None = None) -> None:
    body = to_json(data).encode()
    h.send_response(HTTPStatus(status))
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    for k, v in (headers or {}).items():
        h.send_header(k, v)
    h.end_headers()
    h.wfile.write(body)


def handled_by(fn: Callable[..., object]) -> Fn:
    """A route that runs ``fn`` of web/api.py, ``fn(app, match, query, body)``: the parts of the
    path as its match, the query (each value as text) and the checked body."""

    def run(call: Call) -> Any:
        return fn(call.app, call.path, {k: _text(v) for k, v in call.query.items()}, call.body)

    run.__doc__ = fn.__doc__
    return run


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(map(str, value))
    return str(value)


def obj(
    required: Iterable[str] = (),
    additional: bool | dict[str, Any] = True,
    *,
    description: str = "",
    **properties: dict[str, Any],
) -> dict[str, Any]:
    """An object schema: its ``properties`` as keywords (none may be called ``description``,
    which describes the object)."""
    out: dict[str, Any] = {"type": "object", "properties": properties}
    if description:
        out["description"] = description
    if required:
        out["required"] = list(required)
    if additional is not True:
        out["additionalProperties"] = additional
    return out


def arr(items: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"type": "array", "items": items, **kw}


def s(description: str = "", **kw: Any) -> dict[str, Any]:
    return {"type": "string", **({"description": description} if description else {}), **kw}


def i(description: str = "", **kw: Any) -> dict[str, Any]:
    return {"type": "integer", **({"description": description} if description else {}), **kw}


def n(description: str = "", **kw: Any) -> dict[str, Any]:
    return {"type": "number", **({"description": description} if description else {}), **kw}


def b(description: str = "", **kw: Any) -> dict[str, Any]:
    return {"type": "boolean", **({"description": description} if description else {}), **kw}


def nullable(schema: dict[str, Any]) -> dict[str, Any]:
    """``schema`` or null; an ``enum`` lists null too, as it must for null to pass."""
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else list(kinds)
    out = {**schema, "type": [*kinds, "null"]}
    if "enum" in schema and None not in schema["enum"]:
        out["enum"] = [*schema["enum"], None]
    return out
