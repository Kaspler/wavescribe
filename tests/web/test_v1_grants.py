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

import pytest

from tests.alerts.test_digest import add
from tests.alerts.test_past_summaries import made
from tests.support.app import Running, make_app
from tests.support.elsewhere import ElsewhereConnection
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate
from wavescribe.web.v1.table import READS, Route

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


def test_the_page_s_questions_and_digests_share_one_allowance(node: Running) -> None:
    """The page's questions are counted as one token's: 3 at once, then it is told to wait."""
    node.app.hub.ask_unavailable = lambda: None  # as if a model were loaded
    for _ in range(3):  # every place for a question taken: past the allowance, refused for that
        node.app.hub.asks.acquire()
    question = {"question": "What was said about water?"}
    codes = [call(node, "POST", "/ask", body=question, headers=PAGE)[1]["code"] for _ in range(4)]
    assert codes == ["busy", "busy", "busy", "slow_down"]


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
    status, refused, _ = call(node, "GET", "/tokens", token(node, "read"), headers=PAGE)
    assert status == 403 and refused["code"] == "scope", refused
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
    """A line as the feed gives it: without where it was heard and whether it was caught on
    the air, which only the API's lines say (as the page's own history does)."""
    return {
        k: v for k, v in line.items() if k not in ("freq_hz", "label", "band", "channel", "caught")
    }


def test_reader_grant_reads_what_the_feed_gives(heard: Running) -> None:
    """A machine on the network with no token reads what was said as the feed gives it to the
    LAN, field for field: the lines, a search's lines, the alerts; and the days and the digests
    as the page's own reads give them. Nothing of radio that stays here."""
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
    assert status == 200 and alerts["alerts"] == lan(heard, "GET", "/feed/v1/alerts")[1], alerts
    assert alerts["alerts"]
    first = alerts["alerts"][0]
    status, one = lan(heard, "GET", f"/api/v1/alerts/{first['id']}")
    assert status == 200 and one == {**first, "untrusted": True}, one
    status, days = lan(heard, "GET", "/api/v1/utterances/days?station=a&tz=UTC")
    page_days = lan(heard, "GET", "/api/history/days?station=a&tz=UTC")[1]
    assert status == 200 and days == page_days and days["days"], days
    status, kept = lan(heard, "GET", "/api/v1/digests")
    assert status == 200 and kept["digests"] == lan(heard, "GET", "/api/digest/past")[1], kept
    assert [d["request_id"] for d in kept["digests"]] == ["open-0001"]
    one = kept["digests"][0]["id"]
    status, digest = lan(heard, "GET", f"/api/v1/digests/{one}")
    page = lan(heard, "GET", f"/api/digest/past/{one}")[1]
    assert status == 200 and {k: v for k, v in digest.items() if k != "untrusted"} == page
    hidden = next(d["id"] for d in heard.app.store.digests() if d["request_id"] == "kept-0001")
    assert lan(heard, "GET", f"/api/v1/digests/{hidden}")[0] == 404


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
    this machine without it. Only this API's own description needs no token."""
    assert [r.key for r in ROUTES if r.scope is None] == ["GET /openapi.json"]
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
    assert lan(heard, "POST", "/api/v1/ask", body=question)[0] == 401  # another site's form
    assert lan(heard, "POST", "/api/v1/ask", PAGE, question)[0] == 401
    heard.server.remote_ask = True  # serve --allow-remote-ask
    status, refused = lan(heard, "POST", "/api/v1/ask", PAGE, question)
    assert status == 409 and refused["code"] == "no_llm", refused  # past the grant: no model
    assert status_of(heard, "/utterances", PROXIED) == 401
    heard.server.public_read = True  # serve --public-read
    assert status_of(heard, "/utterances", PROXIED) == 200
