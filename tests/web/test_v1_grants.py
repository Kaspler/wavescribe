# SPDX-License-Identifier: Apache-2.0
"""``/api/v1`` without a token: the page on this machine is given what the person may do there,
where the control centre answers it, and nowhere else; and whoever reads along where the page's
reads need no token is given those reads, as another machine is given them."""

from __future__ import annotations

import http.client
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tests.support.app import Running, make_app
from tests.support.digest import add, made
from tests.support.elsewhere import ElsewhereConnection
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe.control import KEY_HEADER
from wavescribe.web.server import PROXY_HEADERS, Handler
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate
from wavescribe.web.v1.table import PAGE as PAGE_GRANT
from wavescribe.web.v1.table import READS, Route, _granted

PAGE = {"X-Wavescribe": "1"}  # the page's header
PROXIED = {"X-Forwarded-For": "192.0.2.7"}  # through a proxy: another machine's request


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def status_of(node: Running, path: str, headers: dict[str, str], elsewhere: bool = False) -> int:
    """The status of a GET to /api/v1, whatever its body (a refused Host name's is text); with
    ``elsewhere``, from another machine on the network."""
    conn = (
        ElsewhereConnection(node.server)
        if elsewhere
        else http.client.HTTPConnection(*node.server.server_address, timeout=15)
    )
    conn.request("GET", f"/api/v1{path}", headers=headers)
    resp = conn.getresponse()
    resp.read()
    return resp.status


def test_the_page_on_this_machine_is_the_person_there_without_a_token(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    """With the page's header, from this machine and not through a proxy, a request with no
    token is given admin and everything kept, is never held back as a token's requests are,
    and leaves an audit line that names it."""
    caplog.set_level("INFO", logger="wavescribe.api.audit")
    status, me, _ = call(node, "GET", "/", headers=PAGE)
    assert status == 200 and me["here"] is True, me
    assert me["token"] == {
        "id": "page",
        "label": "the page on this machine",
        "scopes": ["admin"],
        "all_kept": True,
    }
    assert me["grants"] == ["admin", "control", "read"]
    assert call(node, "GET", "/tokens", headers=PAGE)[0] == 200  # an admin route
    wait_for(  # written as the answer goes
        lambda: audited(
            caplog, "GET /api/v1/tokens 200", "token=page", "scope=admin", "from=loopback"
        )
    )
    statuses = {call(node, "GET", "/", headers=PAGE)[0] for _ in range(40)}  # past a burst
    assert statuses == {200}


def test_the_page_s_questions_wait_only_for_a_place_never_for_an_allowance(node: Running) -> None:
    """The page's questions aren't counted as a token's: with every place for a question taken,
    each is told the model is busy, however many it asks, never to slow down."""
    node.app.hub.ask_unavailable = lambda: None  # as if a model were loaded
    for _ in range(3):  # every place for a question taken
        node.app.hub.asks.acquire()
    question = {"question": "What was said about water?"}
    codes = [call(node, "POST", "/ask", body=question, headers=PAGE)[1]["code"] for _ in range(5)]
    assert codes == ["busy"] * 5


def test_the_page_s_rights_go_nowhere_its_requests_are_refused(node: Running) -> None:
    """Not from another machine, not through a proxy (a proxy's header, or ``serve
    --behind-proxy``), not for a Host name that isn't this machine's, not without the header or
    with another value: such a request is one with no token. A request that carries a token is
    judged by that token."""
    assert status_of(node, "/tokens", PAGE, elsewhere=True) == 401
    assert status_of(node, "/tokens", {**PAGE, **PROXIED}) == 401
    assert status_of(node, "/tokens", {**PAGE, "Host": "wavescribe.example"}) == 421
    assert status_of(node, "/tokens", {}) == 401
    assert status_of(node, "/tokens", {"X-Wavescribe": "true"}) == 401
    for proxy in PROXY_HEADERS:  # each header a proxy adds makes it another machine's
        assert status_of(node, "/tokens", {**PAGE, proxy: "192.0.2.7"}) == 401, proxy
    status, refused, _ = call(node, "GET", "/tokens", token(node, "read"), headers=PAGE)
    assert status == 403 and refused["code"] == "scope", refused
    status, refused, _ = call(node, "GET", "/tokens", "not-a-token", headers=PAGE)
    assert (status, refused["code"]) == (401, "bad_token"), refused  # never the page's rights
    node.server.behind_proxy = True  # serve --behind-proxy: every request is another machine's
    status, refused, _ = call(node, "GET", "/tokens", headers=PAGE)
    assert status == 401 and refused["code"] == "token_required", refused


# Authorization headers that carry no token the way the API takes one (Bearer <token>).
NO_BEARER = ("Bearer ", "Bearer", "Token x", "Basic dXNlcjpwYXNz", "")


def test_an_authorization_header_without_a_bearer_token_is_a_bad_token(node: Running) -> None:
    """Any Authorization header is a token sent: one that holds none the Bearer way is a bad
    token, never a request with no token, whether it carries the page's header (admin, here)
    or asks a read that needs none (a reader's)."""
    for auth in NO_BEARER:
        for path, extra in (("/", {}), ("/", PAGE), ("/tokens", PAGE)):
            status, refused, headers = call(
                node, "GET", path, headers={"Authorization": auth, **extra}
            )
            assert (status, (refused or {}).get("code")) == (401, "bad_token"), (auth, extra)
            assert headers.get("WWW-Authenticate") == "Bearer", headers
    assert call(node, "GET", "/", headers=PAGE)[0] == 200  # with none, the page's rights
    assert call(node, "GET", "/")[0] == 200  # and a reader's


def test_the_control_key_makes_a_proxied_request_from_here_the_page_s_as_on_the_page_s_api(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    """Behind a proxy, a command on this machine that sends the control key with the page's
    header has the page's rights, as the control centre gives it them: admin, everything kept.
    Not with another key, not without the header, not from another machine; the key is in no
    log line."""
    caplog.set_level("INFO")
    key = "k" * 43
    node.server.control_key = key
    node.server.behind_proxy = True  # every request counts as another machine's
    keyed = {**PAGE, KEY_HEADER: key}
    status, me, _ = call(node, "GET", "/", headers=keyed)
    assert status == 200 and me["token"]["id"] == "page" and me["here"] is True, me
    assert call(node, "GET", "/tokens", headers=keyed)[0] == 200
    assert node.call("GET", "/api/manage/status", headers={KEY_HEADER: key})[0] == 200
    assert node.call("GET", "/api/manage/status")[0] == 403  # without the key, nor there
    for headers in ({**PAGE, KEY_HEADER: "k" * 42 + "j"}, {KEY_HEADER: key}, PAGE):
        status, refused, _ = call(node, "GET", "/tokens", headers=headers)
        assert (status, refused["code"]) == (401, "token_required"), headers
    assert status_of(node, "/tokens", keyed, elsewhere=True) == 401
    node.server.behind_proxy = False
    assert call(node, "GET", "/tokens", headers={**keyed, **PROXIED})[0] == 200
    assert status_of(node, "/tokens", {**PAGE, **PROXIED}) == 401
    assert not [r for r in caplog.records if key in r.getMessage()]


class Peer:
    """A request as the gate sees it (``table._granted``): from ``address``, with ``headers``,
    on a run started without --behind-proxy, --public-read or --allow-remote-ask."""

    _here = Handler._here
    _proxied = Handler._proxied
    _is_local = Handler._is_local
    _holds_key = Handler._holds_key

    def __init__(self, address: str, headers: dict[str, str]) -> None:
        self.client_address = (address, 50_000)
        self.headers = headers
        self.server = SimpleNamespace(
            behind_proxy=False, public_read=False, remote_ask=False, control_key=None
        )


def test_this_machine_is_each_way_it_may_be_a_peer() -> None:
    """IPv6's loopback and IPv4's loopback written as IPv6 are this machine as 127.0.0.1 is:
    the page's header gives them the page's rights; another address, or a proxy's header,
    doesn't."""
    tokens = next(r for r in ROUTES if r.key == "GET /tokens")
    for here in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        assert _granted(Peer(here, PAGE), tokens) == PAGE_GRANT, here
        assert _granted(Peer(here, {**PAGE, **PROXIED}), tokens) is None, here
    for elsewhere in ("192.0.2.7", "::ffff:192.0.2.7", "fe80::1", "128.0.0.1"):
        assert _granted(Peer(elsewhere, PAGE), tokens) is None, elsewhere


# -- a reader, where the page's reads need no token -------------------------------------------


@pytest.fixture
def heard(tmp_path: Path):
    """Both stations have said a line that sets off the water alert; station a has also said
    one on amateur radio, whose words stay on this machine (as they do by default), and two
    digests are kept, one of them carrying words of such radio."""
    r = Running(make_app(tmp_path, start=["a", "b"]))
    wait_for(lambda: r.app.store.recent("a") and r.app.store.recent("b"))
    wait_for(lambda: (a := r.app.store.alerts()) and len(a[0]["stations"]) == 2)  # both said it
    store, now = r.app.store, time.time()
    add(store, "a", "Corte de água só cá em casa", now - 60, privacy="amateur")
    store.add_digest(made(now - 3600, rid="open-0001"), made_at=now - 3000)
    store.add_digest(made(now - 1800, rid="kept-0001"), made_at=now - 1200, privacy=["amateur"])
    yield r
    r.close()


def lan(node: Running, method: str, path: str, headers=None, body=None):
    """A request from another machine on the network: (status, JSON)."""
    conn = ElsewhereConnection(node.server)
    h = dict(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    conn.request(method, path, data, h)
    resp = conn.getresponse()
    raw = resp.read()
    return resp.status, json.loads(raw) if raw else None


def as_fed(line: dict) -> dict:
    """A line as the feed gives it: without where it was heard, whether it was caught on the
    air, the rules it matched and whether its sound is kept, which only the API's lines say (as
    the page's own history does)."""
    only = ("freq_hz", "label", "band", "channel", "caught", "hits", "audio")
    return {k: v for k, v in line.items() if k not in only}


def alert_as_fed(alert: dict) -> dict:
    """An alert as the feed gives it: without its delivery, where its words matched and where a
    model judged it, which only the API's alerts say (as the page's own do)."""
    only = ("delivered_at", "actions", "spans", "exact_words", "place", "place_words", "leaves")
    return {k: v for k, v in alert.items() if k not in only}


def test_reader_grant_reads_what_the_feed_gives(heard: Running) -> None:
    """A machine on the network with no token reads what was said as the feed gives it to the
    LAN, field for field: the lines, a search's lines, the alerts; and the days and the digests
    as this machine gives them to another. Nothing of radio that stays here."""
    status, me = lan(heard, "GET", "/api/v1/")
    assert status == 200 and me["token"]["id"] == "reader" and me["grants"] == ["read"], me
    status, said = lan(heard, "GET", "/api/v1/utterances")
    assert status == 200, said
    fed = lan(heard, "GET", "/feed/v1/utterances")[1]
    assert [as_fed(u) for u in said["utterances"]] == fed and len(fed) >= 2
    assert "cá em casa" not in json.dumps(said, ensure_ascii=False)
    status, found = lan(heard, "GET", "/api/v1/search?q=Corte")
    assert status == 200 and found["results"], found
    by_id = {u["id"]: u for u in fed}
    lines = [as_fed(x["utterance"]) for x in found["results"]]
    assert lines == [by_id[u["id"]] for u in lines]
    status, alerts = lan(heard, "GET", "/api/v1/alerts")
    fed = lan(heard, "GET", "/feed/v1/alerts")[1]
    assert status == 200 and [alert_as_fed(a) for a in alerts["alerts"]] == fed, alerts
    assert alerts["alerts"]
    first = alerts["alerts"][0]
    status, one = lan(heard, "GET", f"/api/v1/alerts/{first['id']}")
    assert status == 200 and one == {**first, "untrusted": True}, one
    store, leaving = heard.app.store, heard.app.hub.exports()
    status, days = lan(heard, "GET", "/api/v1/utterances/days?station=a&tz=UTC")
    elsewhere = heard.app.hub.days("a", tz=ZoneInfo("UTC"), exports=leaving)
    assert status == 200 and days == {"station": "a", "tz": "UTC", "days": elsewhere}, days
    assert elsewhere
    status, kept = lan(heard, "GET", "/api/v1/digests")
    assert status == 200 and kept["digests"] == store.digests(limit=20, exports=leaving), kept
    assert [d["request_id"] for d in kept["digests"]] == ["open-0001"]
    one = kept["digests"][0]["id"]
    status, digest = lan(heard, "GET", f"/api/v1/digests/{one}")
    assert status == 200 and digest == {**store.digest(one, exports=leaving), "untrusted": True}
    hidden = next(d["id"] for d in heard.app.store.digests() if d["request_id"] == "kept-0001")
    assert lan(heard, "GET", f"/api/v1/digests/{hidden}")[0] == 404


def test_a_digest_leaves_out_the_alerts_that_stay_here(heard: Running) -> None:
    """A digest kept with an alert heard only on a kind of radio whose alerts stay here gives
    every caller that may not have it the digest without that alert: no empty place where
    it was."""
    store, now = heard.app.store, time.time()
    [shared] = store.alerts()  # heard on both broadcast stations
    kept_here = {**shared, "id": shared["id"] + 1000, "privacy": ["private"], "stations": ["a"]}
    digest = {**made(now - 900, rid="both-0001"), "alerts": [shared, kept_here]}
    one = store.add_digest(digest, made_at=now - 600)
    read = token(heard, "read")
    status, got, _ = call(heard, "GET", f"/digests/{one}", read)
    assert status == 200 and [a["id"] for a in got["alerts"]] == [shared["id"]], got["alerts"]
    status, by_reader = lan(heard, "GET", f"/api/v1/digests/{one}")
    assert status == 200 and by_reader["alerts"] == got["alerts"], by_reader
    whole = call(heard, "GET", f"/digests/{one}", token(heard, "read", all_kept=True))[1]
    assert [a["id"] for a in whole["alerts"]] == [shared["id"], kept_here["id"]]


# What a part of a route's path is given, the first its schema takes (after a value it lists):
# a station's or a receiver's id, a number, an id made of eight hex digits, a frequency in Hz,
# an address heard.
PARTS = ("a", "1", "0000000a", "100000000", "trial.00000000")


def filled(r: Route) -> str:
    """A route's path with each part given something its schema takes, so a request reaches
    the token's check."""
    path = r.path
    for name in re.findall(r"\{(\w+)\}", r.path):
        schema = r.path_schema(name)
        tried = (*schema.get("enum", ()), *PARTS)
        value = next((v for v in tried if not validate(v, schema, name)), None)
        assert value is not None, f"{r.key}: give its {name} a value in PARTS"
        path = path.replace(f"{{{name}}}", value)
    return path


def test_every_route_but_the_reads_asks_a_reader_for_a_token(node: Running) -> None:
    """A route not on the reader's list (``READS``), whenever it was added, is closed to a
    request with no token: from another machine, with the page's header or without it, and from
    this machine without it. Only this API's own description, the hello a program polls while
    it waits for a start, and a notification's answer and test (which ask the page's header
    from this machine itself) need no token."""
    assert {r.key for r in ROUTES if r.scope is None} == {
        "GET /openapi.json",
        "GET /hello",
        "POST /notify/{id}/{answer}",
        "POST /notify/test",
    }
    closed = [r for r in ROUTES if r.key not in READS and r.scope is not None]
    assert len(closed) > 100, len(closed)
    for r in closed:
        path = filled(r)
        answers = (
            lan(node, r.method, f"/api/v1{path}", PAGE),
            lan(node, r.method, f"/api/v1{path}"),
            call(node, r.method, path)[:2],
        )
        for status, refused in answers:
            code = refused.get("code") if isinstance(refused, dict) else None
            assert (status, code) == (401, "token_required"), (r.key, refused)


def test_a_reader_reads_along_and_changes_nothing(heard: Running) -> None:
    """With no token, from this machine without the page's header, or from the network: what was
    said as another machine is given it, and nothing beyond the reads the page gives so. A
    question needs the page's header, and from the network ``--allow-remote-ask``; through a
    proxy, ``--public-read``."""
    status, said, _ = call(heard, "GET", "/utterances")
    assert status == 200 and "cá em casa" not in json.dumps(said, ensure_ascii=False), said
    every = call(heard, "GET", "/utterances", headers=PAGE)[1]
    assert "cá em casa" in json.dumps(every, ensure_ascii=False)
    for path in ("/setup/where", "/rules", "/digest/schedule", "/stations", "/tokens"):
        assert call(heard, "GET", path)[0] == 401, path  # no other read, here or elsewhere
        assert lan(heard, "GET", f"/api/v1{path}")[0] == 401, path
    assert lan(heard, "POST", "/api/v1/stations/a/stop", PAGE)[0] == 401  # no change
    question = {"question": "What was said about water?"}
    assert call(heard, "POST", "/ask", body=question)[0] == 401  # another site's form
    for body, path in ((question, "/ask"), ({"stations": ["a"]}, "/digest")):
        for headers in ({}, PAGE):  # from the network: asking is off, header or not
            status, refused = lan(heard, "POST", f"/api/v1{path}", headers, body)
            assert (status, refused["code"]) == (403, "remote_ask_off"), (path, refused)
    heard.server.remote_ask = True  # serve --allow-remote-ask
    assert lan(heard, "POST", "/api/v1/ask", body=question)[0] == 401  # another site's form
    status, refused = lan(heard, "POST", "/api/v1/ask", PAGE, question)
    assert status == 409 and refused["code"] == "no_llm", refused  # past the grant: no model
    assert status_of(heard, "/utterances", PROXIED) == 401
    heard.server.public_read = True  # serve --public-read
    assert status_of(heard, "/utterances", PROXIED) == 200


def test_what_the_page_read_with_no_token_a_reader_reads_by_the_api_where_it_did(
    heard: Running,
) -> None:
    """The page's own reads that are now the API's (the days a station has text on, the
    summaries kept and one of them; a question, a summary, cancelling one) answer a request
    with no token where the page's routes answered one: what was said from this machine and
    from the network, and through a proxy only under ``--public-read``; what asks the model only
    with the page's header and, from another machine, under ``--allow-remote-ask``. Reading
    aloud stays the page's on this machine."""
    kept = next(d["id"] for d in heard.app.store.digests() if d["request_id"] == "open-0001")
    reads = ("/utterances/days?station=a&tz=UTC", "/digests", f"/digests/{kept}")
    asks = (
        ("/ask", {"question": "What was said about water?"}, (409, "no_llm")),
        ("/digest", {"minutes": 60}, (409, "no_llm")),
        ("/digest/abcdefgh/cancel", None, (404, "not_found")),
    )

    def answer(path: str, headers=None, body=None, *, here: bool = False) -> tuple[int, object]:
        """A POST's status and code: from this machine with ``here``, else from the network."""
        if here:
            status, out, _ = call(heard, "POST", path, body=body, headers=headers)
        else:
            status, out = lan(heard, "POST", f"/api/v1{path}", headers, body)
        return status, out.get("code") if isinstance(out, dict) else None

    refused = (401, "token_required")
    for path in reads:
        assert call(heard, "GET", path)[0] == 200, path  # this machine, without the header
        assert lan(heard, "GET", f"/api/v1{path}")[0] == 200, path  # the network
        assert status_of(heard, path, PROXIED) == 401, path  # a proxy
    for path, body, past in asks:  # past: the answer of a request let in (no model here)
        assert answer(path, PAGE, body, here=True) == past, path  # the page here
        assert answer(path, body=body, here=True) == refused, path  # another website's form
        off = (403, "remote_ask_off")  # the network, not allowed to ask: as a token's question
        assert answer(path, PAGE, body) == answer(path, body=body) == off, path
        heard.server.remote_ask = True  # serve --allow-remote-ask
        assert answer(path, PAGE, body) == past, path
        assert answer(path, body=body) == refused, path
        assert answer(path, {**PAGE, **PROXIED}, body, here=True) == refused, path
        heard.server.public_read = True  # serve --public-read
        assert answer(path, {**PAGE, **PROXIED}, body, here=True) == past, path
        heard.server.remote_ask = heard.server.public_read = False
    heard.server.public_read = True
    for path in reads:
        assert status_of(heard, path, PROXIED) == 200, path
    for path, body in (("/digest/speak", {"id": "open-0001"}), ("/digest/speech/stop", None)):
        assert answer(path, PAGE, body) == refused, path  # never another machine's
        assert answer(path, PAGE, body, here=True)[0] in (200, 404), path  # 404: none made here
