# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: tokens and their scopes, the refusals every route shares, the limits, the audit
line, the stations and the route table's own examples."""

from __future__ import annotations

import http.client
import json
import logging
import stat
import time
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.app import node as node  # a fixture
from tests.support.radio import radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe.app import UNCONFIRMED
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate, walk
from wavescribe.web.v1.table import MAX_BODY, SCOPES, Limiter, Route, nullable, s

PROXIED = {"X-Forwarded-For": "192.0.2.7"}  # through a proxy: another machine's request


@pytest.fixture
def heard(tmp_path: Path):
    """Both stations run, and each has said a line that sets off the water alert."""
    r = Running(make_app(tmp_path, start=["a", "b"]))
    wait_for(lambda: r.app.store.recent("a") and r.app.store.recent("b"))
    wait_for(lambda: len(r.app.store.alerts()) >= 1)
    yield r
    r.close()


# -- tokens -----------------------------------------------------------------------------------


def test_each_scope_grants_what_docs_say(node: Running) -> None:
    app = node.app
    read, control, admin, push = (token(node, s) for s in ("read", "control", "admin", "push"))
    assert [app.check_token(read, s) for s in ("read", "control", "admin", "push")] == [
        True,
        False,
        False,
        False,
    ]
    assert [app.check_token(control, s) for s in ("read", "control", "admin")] == [
        True,
        True,
        False,
    ]
    assert [app.check_token(admin, s) for s in ("read", "control", "admin")] == [True, True, True]
    assert not app.check_token(admin, "push") and app.check_token(push, "push")
    assert not app.check_token(push, "read")


def test_a_control_token_works_on_this_machine_only_unless_made_for_elsewhere(
    node: Running,
) -> None:
    kept, remote, read = token(node, "control"), token(node, "control", remote=True), token(node)
    assert call(node, "GET", "/stations", kept)[0] == 200
    status, data, _ = call(node, "GET", "/stations", kept, headers=PROXIED)
    assert status == 403 and data["code"] == "remote_off"
    assert "token make --scope control --remote`" in data["error"]  # what to do instead
    assert call(node, "GET", "/stations", remote, headers=PROXIED)[0] == 200
    assert call(node, "GET", "/stations", read, headers=PROXIED)[0] == 200
    # Nor does the feed take it from elsewhere, and making it doesn't close the feed to the LAN.
    assert node.app.token_id(kept, "read", here=False) is None
    assert node.app.token_id(remote, "read", here=False) is not None


def test_a_token_kept_to_this_machine_doesnt_make_the_feed_ask_for_tokens(node: Running) -> None:
    token(node, "admin")
    assert not node.app.tokens_required()
    token(node, "admin", remote=True)
    assert node.app.tokens_required()


def test_flags_are_kept_only_where_they_mean_something(node: Running) -> None:
    made = node.app.create_token("x", ["read"], all_kept=True, remote=True)
    assert made["all_kept"] is True and "remote" not in made  # a read token reaches anyway


def test_the_token_file_is_the_users_alone(tmp_path: Path) -> None:
    from wavescribe.token_cli import write_token_file

    f = tmp_path / "agent.token"
    f.write_text("old")
    f.chmod(0o644)
    write_token_file(f, "wst_new")
    assert f.read_text() == "wst_new\n" and stat.S_IMODE(f.stat().st_mode) == 0o600
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        write_token_file(link, "wst_x")
    assert not (tmp_path / "elsewhere").exists()


# -- what every route shares ------------------------------------------------------------------


def test_without_a_token_or_with_a_wrong_one_the_answer_says_how(node: Running) -> None:
    status, data, headers = call(node, "GET", "/stations")
    assert status == 401 and data["code"] == "token_required"
    assert headers["WWW-Authenticate"] == "Bearer"
    status, data, _ = call(node, "GET", "/stations", "wst_nope")
    assert data["code"] == "bad_token" and "token make`" in data["error"]
    read = token(node)
    # Never in the URL: logs keep it.
    assert call(node, "GET", f"/stations?token={read}")[0] in (400, 401)


def test_a_route_needing_more_than_the_token_has_says_which_scope(node: Running) -> None:
    status, data, _ = call(node, "POST", "/stations/a/stop", token(node, "read"))
    assert status == 403 and data == {**data, "code": "scope", "needs": "control"}
    assert "token make --scope control`" in data["error"]  # the one to make instead
    status, data, _ = call(node, "POST", "/stations/a/stop", token(node), headers=PROXIED)
    assert "token make --scope control --remote`" in data["error"]  # from elsewhere, one for it
    assert call(node, "GET", "/health", token(node, "read"))[0] == 403


def test_unknown_routes_methods_parameters_and_bad_bodies(node: Running) -> None:
    control = token(node, "control")
    assert call(node, "GET", "/nothing", control)[1]["code"] == "no_route"
    status, data, headers = call(node, "DELETE", "/status", control)
    assert status == 405 and headers["Allow"] == "GET"
    status, data, _ = call(node, "GET", "/stations?colour=red", control)
    assert status == 400 and data["code"] == "bad_request" and "colour" in data["error"]
    status, data, _ = call(node, "POST", "/stations/a/start", control, raw=b"{not json")
    assert status == 400 and data["code"] == "bad_json"
    status, data, _ = call(node, "POST", "/stations/a/start", control, body={"listen_only": "yes"})
    assert status == 400 and data["fields"] == ["body.listen_only must be boolean"]
    status, data, _ = call(
        node, "POST", "/stations/a/start", control, raw=b"[" + b" " * MAX_BODY + b"]"
    )
    assert status == 413 and data["code"] == "too_large"


def test_a_token_that_asks_too_fast_is_told_when_to_try_again(node: Running) -> None:
    read = token(node)
    tid = node.app.token_entry(read)["id"]
    limiter = Limiter()
    node.server.api_limits = limiter
    limiter._buckets[(tid, "call")] = (0.0, time.monotonic())
    status, data, headers = call(node, "GET", "/status", read)
    assert status == 429 and data["code"] == "slow_down" and int(headers["Retry-After"]) >= 1
    assert call(node, "GET", "/status", token(node))[0] == 200  # another token has its own


def test_the_limiter_refills_at_its_rate() -> None:
    lim = Limiter()
    assert all(lim.take("t", burst=3, rate=1.0, now=0.0) == 0 for _ in range(3))
    assert lim.take("t", burst=3, rate=1.0, now=0.0) == pytest.approx(1.0)
    assert lim.take("t", burst=3, rate=1.0, now=1.0) == 0


def test_the_audit_line_names_the_route_and_token_never_what_was_sent(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    control = token(node, "control")
    tid = node.app.token_entry(control)["id"]
    started, listed = "POST /api/v1/stations/{id}/start ", "GET /api/v1/stations "
    with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
        call(node, "POST", "/stations/a/start", control, body={"listen_only": "secret words"})
        call(node, "GET", "/stations?colour=hidden", control, headers=PROXIED)
        wait_for(lambda: audited(caplog, started) and audited(caplog, listed))
    [start], [read] = audited(caplog, started), audited(caplog, listed)
    assert "400" in start and tid in start and "control" in start and "loopback" in start
    assert "other" in read
    assert not any(w in " ".join(audited(caplog)) for w in ("secret", "hidden", "colour", "/a/"))


# -- stations ---------------------------------------------------------------------------------


def test_stations_start_stop_and_delete(node: Running) -> None:
    control = token(node, "control")
    status, data, _ = call(node, "GET", "/stations", control)
    assert status == 200 and {s["id"] for s in data["stations"]} == {"a", "b"}
    assert call(node, "GET", "/stations/a", control)[1]["stream"] == "http://example.test/a"
    gone = call(node, "GET", "/stations/zz", control)[1]
    assert gone["code"] == "not_found" and "GET /api/v1/stations lists them" in gone["error"]
    assert call(node, "POST", "/stations/a/stop", control)[1] == {"ok": True}
    assert not call(node, "GET", "/stations/a", control)[1]["running"]
    assert call(node, "POST", "/stations/a/start", control)[1]["ok"]
    talk = {"name": "Talk", "stream": "http://example.test/t", "language": "fr"}
    added = call(node, "POST", "/stations", control, body=talk)
    assert added[0] == 200 and added[1]["id"] == "talk"
    assert call(node, "DELETE", "/stations/talk", control)[1] == {"ok": True}
    status, data, _ = call(node, "DELETE", "/stations/a", control)  # from stations.toml
    assert status == 409 and "stations.toml" in data["error"]


def test_the_station_bodies_describe_the_fields_adding_and_changing_take(node: Running) -> None:
    from wavescribe.config import _STATION_KEYS
    from wavescribe.settings import OVERRIDE_KEYS

    status, doc, _ = call(node, "GET", "/openapi.json", token(node))
    assert status == 200, doc

    def fields(path: str) -> set[str]:
        body = doc["paths"][path]["post"]["requestBody"]["content"]["application/json"]
        return set(body["schema"]["properties"])

    # Adding takes a station as the stations file has it; confirming is its own call.
    assert _STATION_KEYS - {"acknowledge"} <= fields("/api/v1/stations")
    # A change takes what a station's change may hold; following another Wavescribe and a
    # medium-wave note only on a station added here (app.update_station).
    changes = fields("/api/v1/stations/{id}")
    page_only = {"remote", "remote_station", "remote_token", "mw_khz"}
    assert {"stream_hls", "languages", *page_only} <= changes <= OVERRIDE_KEYS | page_only

    # As on the page, null takes a change back: here the file's address, after an HLS one.
    control = token(node, "control")
    hls = {"stream": None, "stream_hls": "http://example.test/a.m3u8"}
    status, data, _ = call(node, "POST", "/stations/a", control, body=hls)
    assert status == 200, data
    status, data, _ = call(node, "POST", "/stations/a", control, body={"stream_hls": None})
    assert status == 200, data
    assert call(node, "GET", "/stations/a", control)[1]["stream"] == "http://example.test/a"


def test_a_read_token_doesnt_get_where_a_stations_audio_comes_from(node: Running) -> None:
    [row] = [
        s for s in call(node, "GET", "/stations", token(node))[1]["stations"] if s["id"] == "a"
    ]
    assert "stream" not in row and row["name"] == "Rádio A"


def test_confirming_a_kind_of_radio_is_an_admin_tokens_own_call(node: Running) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    status, data, _ = call(node, "POST", "/stations/a/confirm", control, body={})
    assert status == 403 and data["needs"] == "admin"
    status, data, _ = call(node, "POST", "/stations/a/confirm", admin, body={})
    assert status in (200, 409) and data.get("code") != "scope"
    # acknowledge in a station's change is no field of it: it confirms nothing.
    status, data, _ = call(node, "POST", "/stations/a", control, body={"acknowledge": True})
    assert status == 200 and data.get("acknowledge") is not True, data


def test_opening_a_stream_whose_certificate_cant_be_checked_needs_an_admin_token(
    node: Running,
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    allow = {"accept_invalid_certificate": True}
    talk = {"name": "Talk", "stream": "https://example.test/t", "language": "fr", **allow}
    for path, body in (("/stations", talk), ("/stations/a", allow)):
        status, data, _ = call(node, "POST", path, control, body=body)
        assert status == 403 and data["needs"] == "admin"
    assert call(node, "POST", "/stations/a", admin, body=allow)[0] == 200
    taken_back = call(
        node, "POST", "/stations/a", control, body={"accept_invalid_certificate": False}
    )
    assert taken_back[0] == 200


# Each route that can answer ``unconfirmed``, how it is brought about, and the kind and act it
# then waits for.
UNCONFIRMED_CASES = [
    ("POST /stations/{id}/start", "/stations/b/start", None, "broadcast", "listen"),
    ("POST /online/{cls}", "/online/utility", {"on": True}, "utility", "send_out"),
    ("POST /radio/policy/{cls}", "/radio/policy/utility", {"export": True}, "utility", "send_out"),
]


@pytest.mark.parametrize(
    ("key", "path", "body", "kind", "act"), UNCONFIRMED_CASES, ids=[c[0] for c in UNCONFIRMED_CASES]
)
def test_each_unconfirmed_refusal_names_kind_act_says_and_confirm(
    node: Running, key: str, path: str, body: dict | None, kind: str, act: str
) -> None:
    from wavescribe.radio.confirmations import says
    from wavescribe.web.v1.table import confirm_route

    node.app.unavailable["b"] = UNCONFIRMED  # a station off until its kind is confirmed
    status, data, _ = call(node, "POST", path, token(node, "admin"), body=body)
    assert (status, data["code"]) == (409, "unconfirmed"), data
    assert (data["kind"], data["act"], data["says"]) == (kind, act, says(kind, act))
    assert data["confirm"] == confirm_route(kind, act)


def test_the_unconfirmed_walk_covers_every_route_declaring_it() -> None:
    declared = {r.key for r in ROUTES if "unconfirmed" in r.refusals}
    assert declared == {c[0] for c in UNCONFIRMED_CASES}


def test_pause_and_resume(node: Running) -> None:
    control = token(node, "control")
    status, data, _ = call(node, "POST", "/pause", control)
    assert status == 200 and data["paused"] is True
    assert call(node, "GET", "/status", control)[1]["state"] == "paused"
    assert call(node, "POST", "/resume", control)[1]["paused"] is False


# -- the table --------------------------------------------------------------------------------


def test_every_route_is_declared_whole_and_its_example_fits() -> None:
    for r in ROUTES:
        assert r.scope in (*SCOPES, None), r.key
        assert r.summary and r.example is not None, r.key
        for schema in (
            r.response,
            r.body or {},
            *(p.schema for p in r.params),
            *r.path_params.values(),
        ):
            for sub in walk(schema):
                validate(None, {k: v for k, v in sub.items() if k not in ("type", "enum", "const")})
        assert validate(r.example, r.response) == [], r.key


def test_a_choice_that_may_be_null_takes_null_and_its_refusal_says_so() -> None:
    choice = nullable(s(enum=["hour", "until_unmuted"]))
    assert validate(None, choice, "body.for") == []
    assert validate("week", choice, "body.for") == [
        'body.for must be one of "hour", "until_unmuted" or null'
    ]
    assert validate(None, s(enum=["hour"]), "body.for") == ["body.for must be string"]


GIVEN = {"q": "%C3%A1gua", "want": "read", "languages": "auto", "station": "a"}  # needed, given
# The id a route's path is given here (else a station's): the heard fixture's first alert is 1.
IDS = {"/models/{id}/remove": "m", "/alerts/{id}": "1"}
ONLINE = {"GET /catalog/models"}  # reach the network: not run here
NEEDS_ONE = {"GET /hear/{id}", "GET /digests/{id}"}  # needs something started first; its own test


def test_the_answers_fit_their_schemas(heard: Running) -> None:
    for r in ROUTES:
        if r.method != "GET" or r.scope is None or r.stream or r.key in ONLINE | NEEDS_ONE:
            continue
        if r.tag in ("receivers", "radio"):
            continue  # the radio's: tests/web/test_api_v1_radio.py, on a home with receivers
        admin = token(heard, "admin")  # one each: more routes than a token's burst allows
        path = r.path.replace("{id}", IDS.get(r.path, "a"))
        needed = "&".join(f"{p.name}={GIVEN[p.name]}" for p in r.params if p.required)
        status, data, _ = call(heard, "GET", f"{path}?{needed}" if needed else path, admin)
        assert status == 200, (r.key, data)
        assert validate(data, r.response) == [], (r.key, validate(data, r.response))


FAR = {"id": "far", "name": "Far", "fm_mhz": 98.3, "device": "a"}  # where receiver a isn't


def test_a_start_that_moves_its_receiver_answers_what_the_description_says(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """After its receiver moved: where it went, what that left out, whether the hand tuner let
    it go, why it couldn't start, and the stations the move left waiting (a list then)."""
    r = radio_app(tmp_path, stations(FAR), [])
    try:
        body = {"retune": True}
        status, out, _ = call(r, "POST", "/stations/far/start", token(r, "control"), body=body)
        assert status == 200, out
        assert out["receiver"]["id"] == "a" and out["receiver"]["moved"] is True
        assert isinstance(out["waiting"], list) and out["start_error"] is None
        [start] = [x for x in ROUTES if x.key == "POST /stations/{id}/start"]
        assert set(out) <= set(start.response["properties"]), out
        assert validate(out, start.response) == []
    finally:
        r.close()


def test_the_committed_api_description_is_the_one_the_table_makes() -> None:
    from wavescribe.web.v1 import openapi

    committed = Path(__file__).parents[2] / "docs" / "openapi.json"
    assert committed.read_text() == openapi.text(), (
        "docs/openapi.json is out of date: uv run python -m wavescribe.web.v1 > docs/openapi.json"
    )


MODEL_ROUTES = [r for r in ROUTES if r.path.startswith("/models/{id}/")]
MODEL_BODIES = {"POST /models/{id}/accept": {"license": "MIT"}}  # what the route needs


@pytest.mark.parametrize("r", MODEL_ROUTES, ids=lambda r: r.key)
def test_a_model_no_registry_lists_is_not_found(node: Running, r: Route) -> None:
    path, body = r.path.replace("{id}", "nope"), MODEL_BODIES.get(r.key)
    status, data, _ = call(node, r.method, path, token(node, "admin"), body=body)
    assert status == 404 and data["code"] == "not_found", data
    assert "not_found" in r.refusals


def test_the_api_description_is_served_without_a_token(node: Running) -> None:
    from wavescribe.web.v1 import openapi

    status, data, _ = call(node, "GET", "/openapi.json")
    assert status == 200 and data == json.loads(json.dumps(openapi.document()))
    ops = [op for path in data["paths"].values() for op in path.values()]
    assert len({op["operationId"] for op in ops}) == len(ops) == len(ROUTES)
    assert all(op["x-scope"] in (*SCOPES, None) for op in ops)


# -- what was heard ---------------------------------------------------------------------------


def test_alerts_since_0_are_every_alert_kept_not_the_recent_few(
    heard: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.kept import alert_on
    from wavescribe.web import server as web_server

    seg = heard.app.store.recent("b")[-1]["id"]
    alert_on(heard.app.store, "b", "Ponte fechada.", seg, ["broadcast"])
    monkeypatch.setattr(web_server, "RECENT_ALERTS", 1)
    read = token(heard)
    assert len(call(heard, "GET", "/alerts", read)[1]["alerts"]) == 1
    assert len(call(heard, "GET", "/alerts?since=0", read)[1]["alerts"]) == 2


def only_b(node: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    """As if station a's radio stayed on this machine (What's kept)."""
    from wavescribe.radio.bandplan import Exports

    leaving = Exports(stations=frozenset({"b"}), classes=frozenset({"broadcast"}))
    monkeypatch.setattr(node.app.hub, "exports", lambda room_too=False: leaving)


def test_the_lines_and_alerts_are_marked_untrusted_and_page_on(heard: Running) -> None:
    read = token(heard)
    status, data, _ = call(heard, "GET", "/utterances?limit=1", read)
    assert status == 200 and data["untrusted"] is True and len(data["utterances"]) == 1
    first = data["utterances"][0]
    assert first["text"] == "Corte de água amanhã"
    rest = call(heard, "GET", f"/utterances?since_id={first['id']}", read)[1]["utterances"]
    assert rest and all(u["id"] > first["id"] for u in rest)
    found = call(heard, "GET", "/search?q=%C3%A1gua", read)[1]
    assert found["untrusted"] and "\x02" in found["results"][0]["snippet"]
    alerts = call(heard, "GET", "/alerts", read)[1]
    assert alerts["untrusted"] and alerts["alerts"][0]["rule"] == "water"
    assert call(heard, "GET", "/search", read)[1]["fields"] == ["q is required"]


def test_each_field_an_alert_gives_is_described(heard: Running) -> None:
    """The page's types are made from the API's description: a field an alert gives that the
    description leaves out is one the page reads untyped."""
    from wavescribe.web.v1.heard import ALERT

    described = set(ALERT["properties"])
    for tok in (token(heard), token(heard, "admin", all_kept=True)):
        [alert, *_] = call(heard, "GET", "/alerts", tok)[1]["alerts"]
        one = call(heard, "GET", f"/alerts/{alert['id']}", tok)[1]
        assert "checked" in one and set(alert) | set(one) <= described, set(one) - described


def test_a_token_reads_what_may_leave_unless_it_reads_all_kept_here(
    heard: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    only_b(heard, monkeypatch)

    def stations_heard(tok: str, headers=None) -> set[str]:
        data = call(heard, "GET", "/utterances", tok, headers=headers)[1]
        return {u["station"]["id"] for u in data["utterances"]}

    assert stations_heard(token(heard)) == {"b"}
    assert stations_heard(token(heard, "admin")) == {"b"}  # a scope reads no more
    everything = token(heard, all_kept=True)
    assert stations_heard(everything) == {"a", "b"}
    assert stations_heard(everything, PROXIED) == {"b"}  # never from elsewhere
    assert {s["id"] for s in call(heard, "GET", "/stations", token(heard))[1]["stations"]} == {"b"}
    assert call(heard, "GET", "/status", token(heard))[1]["stations"] == 1
    found = call(heard, "GET", "/search?q=%C3%A1gua", token(heard))[1]["results"]
    assert {r["utterance"]["station"]["id"] for r in found} == {"b"}


class Asker:
    """Answers at once, as the model would: the plan, the lines, the answer in pieces."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, object]] = []

    def ask(self, question, history, emit, *, exports=None, stop=None) -> bool:
        self.asked.append((question, exports))
        emit("plan", {"terms": ["água"]})
        emit("sources", {"sources": [{"n": 1, "text": "Corte de água amanhã"}]})
        emit("text", {"text": "Water is cut "})
        emit("text", {"text": "tomorrow [1]."})
        emit("done", {"model": "m", "total_ms": 5})
        return True


def test_asking_answers_whole_with_its_sources_and_a_limit(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = token(node)
    status, data, _ = call(node, "POST", "/ask", read, body={"question": "water?"})
    assert status == 409 and data["code"] == "no_llm"  # this run translates without an LLM
    hub = node.app.hub
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(hub, "asker", Asker())
    status, data, _ = call(node, "POST", "/ask", read, body={"question": "water?", "about": "said"})
    assert status == 200 and data["answer"] == "Water is cut tomorrow [1]."
    assert data["sources"][0]["n"] == 1 and data["untrusted"] is True
    assert (data["ai_generated"], data["model"]) == (True, "m")  # made by an AI model, named
    assert call(node, "POST", "/ask", read, body={"question": "x", "about": "guides"})[0] == 400
    assert all(call(node, "POST", "/ask", read, body={"question": q})[0] == 200 for q in "ab")
    status, data, headers = call(node, "POST", "/ask", read, body={"question": "c"})
    assert status == 429 and data["code"] == "slow_down" and "Retry-After" in headers
    status, data, _ = call(
        node, "POST", "/ask", token(node), body={"question": "c"}, headers=PROXIED
    )
    assert status == 403 and data["code"] == "remote_ask_off"


def test_events_come_as_ndjson_or_sse_and_a_token_holds_a_few_streams(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.web import feed
    from wavescribe.web.v1.heard import STREAMS_PER_TOKEN

    monkeypatch.setattr(feed, "KEEPALIVE_S", 0.2)  # a stream finds its reader gone sooner

    read = token(node)
    for path, accept, first in (
        ("/events?events=status&format=ndjson", None, b"\n"),
        ("/events?events=status", None, b"retry: 3000\n"),
        ("/events?events=status", "application/x-ndjson", b"\n"),
    ):
        conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
        h = {"Authorization": f"Bearer {read}", **({"Accept": accept} if accept else {})}
        conn.request("GET", f"/api/v1{path}", headers=h)
        resp = conn.getresponse()
        assert resp.status == 200 and resp.readline() == first
        line = resp.readline()
        while not line.strip() or line.startswith(b"retry"):
            line = resp.readline()
        if first == b"\n":
            event = json.loads(line)
            assert event["event"] == "status" and event["type"] == "status"
        else:
            assert line == b"event: status\n"
        resp.close()  # the response holds the socket open as long as it lives
        conn.close()
    tid = node.app.token_entry(read)["id"]
    limiter = node.server.api_limits
    wait_for(lambda: tid not in limiter._streams)  # each closed stream let go
    for _ in range(STREAMS_PER_TOKEN):
        assert limiter.open_stream(tid, STREAMS_PER_TOKEN)
    status, data, _ = call(node, "GET", "/events", read)
    assert status == 429 and data["code"] == "slow_down"


# -- settings, models and tokens ---------------------------------------------------------------


def test_the_page_chooses_as_many_home_languages_as_wavescribe_keeps(node: Running) -> None:
    """Up to the 12 Wavescribe keeps (app.py MAX_HOME_LANGUAGES), as on the page's own route
    before."""
    from wavescribe.app import MAX_HOME_LANGUAGES

    twelve = ["fr", "de", "es", "it", "pt", "nl", "pl", "sv", "fi", "cs", "sk", "sw"]
    assert len(twelve) == MAX_HOME_LANGUAGES
    body = {"translate_to": twelve}
    status, data, _ = call(node, "POST", "/home-language", None, body, {"X-Wavescribe": "1"})
    assert status == 200 and data["translate_to"] == twelve, data


def test_the_page_says_every_language_on_the_air(node: Running) -> None:
    """However many there are: 25 here, as on the page's own route before."""
    on_air = [
        f"{x}-{y}" for x in ("es", "fr", "pt", "en", "de") for y in ("AR", "BE", "BR", "CA", "CH")
    ]
    body = {"on_air": on_air}
    status, data, _ = call(node, "POST", "/setup/languages", None, body, {"X-Wavescribe": "1"})
    assert status == 200 and data["on_air"]["languages"] == on_air and len(on_air) == 25, data


def test_settings_are_read_with_read_and_changed_only_with_admin(node: Running) -> None:
    read, control, admin = token(node), token(node, "control"), token(node, "admin")
    assert call(node, "GET", "/rules", read)[0] == 200
    status, data, _ = call(node, "POST", "/node", control, {"name": "shed"})
    assert (status, data["code"], data["needs"]) == (403, "scope", "admin")
    status, data, _ = call(node, "POST", "/node", admin, {"name": "shed"})
    assert status == 200 and node.app.node()["name"] == "shed"
    status, data, _ = call(node, "POST", "/home-language", admin, {"translate_to": ["fr", "sw"]})
    assert status == 200 and data["translate_to"] == ["fr", "sw"]
    status, data, _ = call(node, "POST", "/home-language", admin, {"translate_to": ["?"]})
    assert status == 400 and data["code"] == "bad_language"
    # What can hold another service's secret is admin's to read.
    assert call(node, "GET", "/outputs", control)[1]["needs"] == "admin"
    assert call(node, "GET", "/outputs", admin)[0] == 200


def test_the_stations_come_with_what_a_new_one_is_made_from(node: Running) -> None:
    """As the page's list: the language a new station is in where the stations file gives one,
    and the home's translation languages, which an add form fills in."""
    status, data, _ = call(node, "GET", "/stations", token(node))
    assert status == 200 and data["defaults"] == node.app.defaults_view(), data
    [route] = [r for r in ROUTES if r.key == "GET /stations"]
    assert validate(data, route.response) == []


def test_a_new_output_has_no_id_and_is_named_by_wavescribe(node: Running) -> None:
    """As the page saves one: an output sent without an id is a new one, its id made from its
    name, and one whose id an output already has is refused, so the output there keeps its
    secrets; with its id, an output is changed."""
    for who in ({"tok": token(node, "admin")}, {"headers": {"X-Wavescribe": "1"}}):
        tok, headers = who.get("tok"), who.get("headers")
        named = {"name": f"Chat {len(who)} {bool(tok)}", "url": "http://automation.test/hook"}
        status, saved, _ = call(node, "POST", "/outputs", tok, named, headers)
        assert status == 200, saved
        [made] = [
            o
            for o in call(node, "GET", "/outputs", tok, headers=headers)[1]["outputs"]
            if o["name"] == named["name"]
        ]
        status, again, _ = call(node, "POST", "/outputs", tok, named, headers)
        assert status == 409 and "already an output called" in again["error"], again
        changed = {**named, "id": made["id"], "url": "http://automation.test/other"}
        assert call(node, "POST", "/outputs", tok, changed, headers)[0] == 200


def test_the_page_revokes_an_admin_or_a_remote_token_as_the_person_does_there(
    node: Running,
) -> None:
    """The page on this machine is the person there, who revokes any token, as on the page's
    own API; a token still revokes only one it could have made, also sent with the page's
    header."""
    wide = node.app.create_token("wide", ["admin"], all_kept=True)
    away = node.app.create_token("away", ["control"], remote=True)
    plain, page = token(node, "admin"), {"X-Wavescribe": "1"}
    for made in (wide, away):
        for headers in (None, page):
            status, data, _ = call(node, "DELETE", f"/tokens/{made['id']}", plain, headers=headers)
            assert (status, data["code"]) == (403, "scope"), (headers, data)
        status, data, _ = call(node, "DELETE", f"/tokens/{made['id']}", headers=page)
        assert status == 200, data
        assert call(node, "GET", "/status", made["token"])[1]["code"] == "bad_token"


def test_a_stored_token_is_judged_as_the_token_it_is_whatever_its_entry_says(
    node: Running,
) -> None:
    """``grant`` names the rights given a request with no token (the page's, a reader's): a
    stored token's entry that says one, written into the settings by hand, is still judged as
    the token it is."""
    made = node.app.create_token("hand", ["admin"], all_kept=True, remote=True)

    def as_the_page(d: dict) -> None:
        for t in d.get("feed_token", []):
            if t.get("id") == made["id"]:
                t["grant"] = "page"

    node.app.settings.update(as_the_page)
    status, me, _ = call(node, "GET", "/", made["token"], headers=PROXIED)
    assert status == 200 and me["token"]["id"] == made["id"] and me["here"] is False, me
    wide = node.app.create_token("wide", ["admin"])
    status, data, _ = call(node, "DELETE", f"/tokens/{wide['id']}", made["token"])
    assert (status, data["code"]) == (403, "scope"), data


def test_a_licence_is_accepted_only_by_its_own_call_and_named_in_the_audit_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import dataclasses

    from tests.support.app import registry
    from tests.support.pipeline import ENTRY
    from wavescribe.registry import Licenses, ModelRegistry

    def models(root: Path) -> ModelRegistry:
        registry(root)  # model m, downloaded
        gated = dataclasses.replace(ENTRY, id="g", license="Example-Terms", tier="opt-in")
        return ModelRegistry(
            [ENTRY, gated],
            {"vad": ["m"], "asr": ["m"], "translate": ["m"]},
            models_dir=root / "models",
            licenses=Licenses(root / "lic.json"),
        )

    r = Running(make_app(tmp_path, models=models))
    try:
        admin = token(r, "admin")
        status, data, _ = call(r, "POST", "/models/g/fetch", admin)
        assert (status, data["code"], data["license"]) == (409, "licence", "Example-Terms")
        assert data["accept"] == "POST /api/v1/models/g/accept"
        assert not r.app.registry.licenses.accepted(r.app.registry.get("g"))
        accepted = "POST /api/v1/models/{id}/accept 200"
        with caplog.at_level(logging.INFO, "wavescribe.api.audit"):
            status, _, _ = call(r, "POST", "/models/g/accept", admin, {"license": "Example-Terms"})
            wait_for(lambda: audited(caplog, accepted))  # written as the answer goes
        assert status == 200 and r.app.registry.licenses.accepted(r.app.registry.get("g"))
        assert "POST /api/v1/models/{id}/accept 200" in caplog.text
        assert "act=accept_licence" in caplog.text and "Example-Terms" not in caplog.text
        assert call(r, "POST", "/models/..%2Fx/fetch", admin)[1]["code"] == "not_found"
    finally:
        r.close()


def test_a_rule_is_muted_and_switched_back_on_with_for_null(node: Running) -> None:
    admin = token(node, "admin")

    def water(rules: list) -> dict:
        return next(r for r in rules if r["id"] == "water")

    status, data, _ = call(node, "POST", "/rules/water/mute", admin, {"for": "hour"})
    assert status == 200 and water(data["rules"])["muted"] is True, data
    status, data, _ = call(node, "POST", "/rules/water/mute", admin, {"for": None})
    assert status == 200 and water(data["rules"])["muted"] is False, data
    assert water(call(node, "GET", "/rules", admin)[1]["rules"])["muted"] is False
    status, data, _ = call(node, "POST", "/rules/water/mute", admin, {"for": "forever"})
    assert (status, data["code"]) == (400, "bad_request"), data
    assert data["error"].endswith('"until_unmuted" or null'), data  # JSON's words, not Python's


def test_a_token_makes_and_revokes_tokens_only_within_what_it_may_do_itself(
    node: Running,
) -> None:
    control, admin = token(node, "control"), token(node, "admin")
    assert call(node, "POST", "/tokens", control, {})[1]["needs"] == "admin"
    status, made, _ = call(node, "POST", "/tokens", admin, {"label": "reader"})
    assert status == 201 and made["scopes"] == ["read"]  # read unless asked for more
    assert call(node, "GET", "/status", made["token"])[0] == 200
    assert call(node, "POST", "/tokens", admin, {"scopes": ["push"]})[0] == 201
    status, data, _ = call(node, "POST", "/tokens", admin, {"scopes": ["admin"]})
    assert (status, data["code"]) == (403, "scope")  # full trust is the person's to give
    assert "token make --scope admin" in data["error"]
    other_admin = node.app.create_token("person's", ["admin"])["id"]
    status, data, _ = call(node, "DELETE", f"/tokens/{other_admin}", admin)
    assert (status, data["code"]) == (403, "scope") and "wavescribe token revoke" in data["error"]
    for more in ({"remote": True, "scopes": ["control"]}, {"all_kept": True}):
        status, data, _ = call(node, "POST", "/tokens", admin, more)
        assert (status, data["code"]) == (403, "scope")
    full = token(node, "admin", remote=True, all_kept=True)
    status, wide, _ = call(
        node, "POST", "/tokens", full, {"scopes": ["control"], "remote": True, "all_kept": True}
    )
    assert status == 201 and wide["remote"] and wide["all_kept"]
    status, data, _ = call(node, "DELETE", f"/tokens/{wide['id']}", admin)
    assert (status, data["code"]) == (403, "scope")  # wider than itself
    listed = call(node, "GET", "/tokens", admin)[1]["tokens"]
    assert all("hash" not in t and "token" not in t for t in listed)
    assert call(node, "DELETE", f"/tokens/{made['id']}", admin)[0] == 200
    assert call(node, "GET", "/status", made["token"])[1]["code"] == "bad_token"
    assert call(node, "DELETE", "/tokens/00000000", admin)[0] == 404


def test_a_token_that_may_not_revoke_a_remote_one_says_how_the_person_revokes_it(
    node: Running,
) -> None:
    admin, far_reaching = token(node, "admin"), token(node, "admin", remote=True)
    body = {"scopes": ["control"], "remote": True}  # remote is a control token's choice
    status, far, _ = call(node, "POST", "/tokens", far_reaching, body)
    assert status == 201 and far["remote"], far
    status, data, _ = call(node, "DELETE", f"/tokens/{far['id']}", admin)
    assert (status, data["code"]) == (403, "scope"), data
    assert "remote" in data["error"] and f"token revoke {far['id']}" in data["error"], data
    assert call(node, "GET", "/status", far["token"])[0] == 200  # still there


def test_a_sentence_written_for_the_person_comes_as_written(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refusal Wavescribe words for the person (here: the model hub out of reach) is given as
    the page gives it, not behind a generic prefix."""
    from wavescribe import platform
    from wavescribe.admin import HF_UNREACHABLE
    from wavescribe.catalog import models as cat

    def out_of_reach(*_args: object, **_kwargs: object) -> None:
        raise cat.CatalogError("timed out")

    monkeypatch.setattr(cat, "search_hf", out_of_reach)
    monkeypatch.setattr(cat, "model_at", out_of_reach)
    status, data, _ = call(node, "GET", "/catalog/models?q=whisper", token(node, "control"))
    said = HF_UNREACHABLE.format(what="search for models", machine=platform.MACHINE)
    assert (status, data["code"], data["error"]) == (400, "bad_request", said), data
    found = {"model": {"repo": "someone/model", "sha": "0" * 40}, "capability": "asr"}
    status, data, _ = call(node, "POST", "/catalog/models", token(node, "admin"), found)
    said = HF_UNREACHABLE.format(what="read someone/model", machine=platform.MACHINE)
    assert (status, data["code"], data["error"]) == (400, "bad_request", said), data


def test_finding_stations_reaches_the_network_only_with_control(node: Running) -> None:
    read, control = token(node), token(node, "control")
    status, data, _ = call(node, "GET", "/catalog/stations?online=true", read)
    assert (status, data["needs"]) == (403, "control")
    status, data, _ = call(node, "POST", "/playlist", read, {"text": "x"})
    assert (status, data["needs"]) == (403, "control")
    playlist = "#EXTM3U\n#EXTINF:-1,Talk\nhttps://example.org/talk.mp3\n"
    status, data, _ = call(node, "POST", "/playlist", control, {"text": playlist})
    assert status == 200 and data["entries"][0]["url"] == "https://example.org/talk.mp3"
    # A whole pasted playlist, as the page takes it: only a request body's limit bounds it.
    lines = [f"#EXTINF:-1,Talk {n}\nhttps://example.org/talk-{n:03}.mp3" for n in range(250)]
    whole = "#EXTM3U\n" + "\n".join(lines) + "\n"
    assert len(whole) > 12000 and len(json.dumps({"text": whole})) < MAX_BODY
    status, data, _ = call(node, "POST", "/playlist", control, {"text": whole})
    assert status == 200, data
    assert data["entries"][-1]["url"] == "https://example.org/talk-249.mp3"
    # The addresses being heard are what the person is setting up: a read token, as used from
    # another machine, isn't given them.
    for path in ("/hear", "/hear/trial.00000000"):
        status, data, _ = call(node, "GET", path, read)
        assert (status, data["needs"]) == (403, "control"), path
    assert call(node, "GET", "/hear", control)[1] == {"trials": []}
    assert call(node, "GET", "/hear/trial.00000000", control)[0] == 404
    assert call(node, "GET", "/hear/nothing", control)[1]["code"] == "not_found"


def test_digests_pass_the_questions_gate_and_reading_aloud_is_a_control_from_here(
    node: Running,
) -> None:
    read, control = token(node), token(node, "control", remote=True)
    status, data, _ = call(node, "POST", "/digest", read, {"minutes": 60})
    assert status == 409 and data["code"] in ("no_llm", "not_set_up", "no_store")
    assert call(node, "GET", "/digests", read)[1] == {"digests": [], "untrusted": True}
    assert call(node, "GET", "/digests/7", read)[1]["code"] == "not_found"
    assert call(node, "POST", "/digest/abcdefgh/cancel", read)[1]["code"] == "not_found"
    status, data, _ = call(node, "POST", "/digest", read, {"minutes": 60, "speak": True})
    assert (status, data["needs"]) == (403, "control")
    status, data, _ = call(node, "POST", "/digest/speech/stop", control, headers=PROXIED)
    assert (status, data["code"]) == (403, "here_only")
    assert call(node, "POST", "/digest/speech/stop", control)[1] == {"stopped": False}
    status, data, _ = call(node, "POST", "/digest", read, {"minutes": 60}, headers=PROXIED)
    assert (status, data["code"]) == (403, "remote_ask_off")


def test_a_digest_asked_for_wrongly_says_what_to_change_by_its_own_code(node: Running) -> None:
    """400, with the code a program and the page tell the mistakes apart by (``max_minutes``
    with a window too long), and ``bad_request`` for one no code names."""
    import dataclasses

    hub = node.app.hub
    entry = dataclasses.replace(hub.plan.mt[0], backend="mlx-lm")  # an LLM translator
    hub.plan = dataclasses.replace(hub.plan, mt=(entry, Path()))
    page = {"X-Wavescribe": "1"}
    status, data, _ = call(
        node, "POST", "/digest", body={"stations": ["a"], "minutes": 5000}, headers=page
    )
    assert (status, data["code"], data["max_minutes"]) == (400, "bad_window", 1440), data
    later = {"stations": ["a"], "until": time.time() + 600}
    status, data, _ = call(node, "POST", "/digest", body=later, headers=page)
    assert (status, data["code"]) == (400, "bad_until"), data
    status, data, _ = call(node, "POST", "/digest", body={"stations": ["zz"]}, headers=page)
    assert (status, data["code"], data["error"]) == (400, "bad_request", "unknown station 'zz'")


def test_kept_summaries_say_an_ai_model_wrote_them_and_which(node: Running) -> None:
    from tests.support.digest import made

    store = node.app.hub.store
    assert store is not None
    kept = store.add_digest(made(time.time() - 3600), made_at=time.time())
    read = token(node)
    [listed] = call(node, "GET", "/digests", read)[1]["digests"]
    status, one, _ = call(node, "GET", f"/digests/{kept}", read)
    assert status == 200
    for digest in (listed, one):
        assert (digest["ai_generated"], digest["model"]) == (True, "fake-llm")


def test_a_digest_the_token_may_not_read_is_none_to_it_when_read_aloud(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A digest with words heard on a kind of radio that doesn't leave this machine is read
    aloud by its id only for a token that reads everything kept here; to any other it is a
    digest that doesn't exist (404 not_found), and nothing is spoken. What is judged is the
    digest read aloud, even where the copy kept in the store carries none of those words."""
    from types import SimpleNamespace

    from tests.support.digest import made
    from wavescribe.digest.answer import Digest
    from wavescribe.digest.request import Request

    hub, rid, spoken = node.app.hub, "kept-private-0001", []
    assert hub.store is not None
    when = time.time()
    hub.store.add_digest(made(when - 3600, rid=rid), made_at=when)  # no private words kept
    request = Request("digest", ("a",), when - 3600, when, "en", id=rid)
    digest = Digest(request, {}, {}, 0, [], {7: {"station": "a", "privacy": "private"}})

    class Speaker:  # stands in for the speech: what it was asked to read
        def start(self, digest: object) -> dict[str, bool]:
            spoken.append(digest)
            return {"started": True}

    monkeypatch.setattr(hub, "digester", SimpleNamespace(kept={rid: digest}.get))
    monkeypatch.setattr(hub, "speaker", Speaker())
    body = {"id": rid}
    status, data, _ = call(node, "POST", "/digest/speak", token(node, "control"), body=body)
    assert (status, data["code"], data["missing"]) == (404, "not_found", "kept"), data
    assert spoken == []
    every = token(node, "control", all_kept=True)
    assert call(node, "POST", "/digest/speak", every, body=body)[0] == 200
    assert spoken == [digest]


# -- RDS --------------------------------------------------------------------------------------


def test_rds_now_and_as_it_changed_marked_untrusted_and_as_the_token_may_read(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.web.v1.rds import RDS, RDS_EXAMPLE

    assert validate(RDS_EXAMPLE, RDS) == []
    real = node.app.hub.status
    readings = {"a": {"rds": RDS_EXAMPLE}, "b": {"rds": {**RDS_EXAMPLE, "ps": "OTHER"}}}
    monkeypatch.setattr(node.app.hub, "status", lambda: {**real(), "stations": readings})
    read = token(node)
    data = call(node, "GET", "/rds", read)[1]
    assert data["untrusted"] is True
    names = {s["station"]: s["rds"]["ps"] for s in data["stations"]}
    assert names == {"a": "EXAMPLE", "b": "OTHER"}
    one = call(node, "GET", "/stations/a/rds", read)[1]
    assert one["rds"]["rt_plus"]["item.title"] == "Rain on the Roof" and one["untrusted"]
    assert call(node, "GET", "/stations/nowhere/rds", read)[0] == 404

    log = node.app.pipeline.rds_changes
    log.observe("a", RDS_EXAMPLE)
    log.observe("a", {**RDS_EXAMPLE, "rt": "Traffic: the ring road is closed", "rt_plus": {}})
    log.observe("b", RDS_EXAMPLE)
    out = call(node, "GET", "/rds/changes?stations=a", read)[1]
    texts = [c["changed"].get("rt") for c in out["changes"]]
    assert texts == [RDS_EXAMPLE["rt"], "Traffic: the ring road is closed"]
    first = out["changes"][0]["id"]
    later = call(node, "GET", f"/rds/changes?after={first}", read)[1]
    assert [c["station"] for c in later["changes"]] == ["a", "b"] and later["latest"] == 3

    only_b(node, monkeypatch)  # station a's radio stays on this machine
    assert [s["station"] for s in call(node, "GET", "/rds", read)[1]["stations"]] == ["b"]
    assert {c["station"] for c in call(node, "GET", "/rds/changes", read)[1]["changes"]} == {"b"}
    assert call(node, "GET", "/stations/a/rds", read)[0] == 404


def test_a_change_in_rds_comes_as_a_live_event(node: Running) -> None:
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request(
        "GET",
        "/api/v1/events?events=rds&format=ndjson",
        headers={"Authorization": f"Bearer {token(node)}"},
    )
    resp = conn.getresponse()
    assert resp.status == 200 and resp.readline() == b"\n"  # subscribed
    node.app.hub.on_rds({"id": 7, "station": "a", "time": 1.0, "changed": {"ta": True}})
    line = resp.readline()
    while not line.strip():
        line = resp.readline()
    event = json.loads(line)
    assert (event["event"], event["type"], event["station"], event["changed"]) == (
        "rds",
        "rds",
        "a",
        {"ta": True},
    )
    assert event["untrusted"] is True
    resp.close()
    conn.close()


# -- the terms of use -------------------------------------------------------------------------


def test_until_the_terms_are_accepted_what_was_said_and_starts_wait_and_an_admin_accepts(
    node: Running, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe import terms

    monkeypatch.setattr(terms, "ENFORCED", True)  # as shipped, and nothing accepted yet
    monkeypatch.delenv(terms.ENV, raising=False)
    node.app.settings.update(lambda d: (d.get("setup") or {}).pop("terms", None))
    read, control = token(node, "read"), token(node, "control")
    admin = node.app.create_token("person", ["admin"])

    status, data, _ = call(node, "GET", "/utterances", read)
    assert (status, data["code"]) == (409, "terms")
    assert data["read"] == "GET /api/v1/terms" and data["accept"] == "POST /api/v1/terms/accept"
    assert "terms accept" in data["error"]  # what to do, in words
    assert call(node, "GET", "/status", read)[0] == 200  # how it stands is open
    status, data, _ = call(node, "POST", "/stations/a/start", control)
    assert (status, data["code"]) == (409, "terms")  # from inside: the app's own gate
    assert "terms" in next(r for r in ROUTES if r.name == "start_station").refusals

    status, shown, _ = call(node, "GET", "/terms", read)
    assert status == 200 and shown["accepted"] is False and shown["required"] is True
    body = {"version": shown["version"], "sha256": shown["sha256"]}
    assert call(node, "POST", "/terms/accept", control, body=body)[1]["code"] == "scope"
    status, data, _ = call(
        node, "POST", "/terms/accept", admin["token"], body={**body, "sha256": "0" * 64}
    )
    assert (status, data["code"], data["sha256"]) == (409, "terms_changed", shown["sha256"])

    with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
        status, data, _ = call(node, "POST", "/terms/accept", admin["token"], body=body)
        wait_for(lambda: any("act=terms" in r.getMessage() for r in caplog.records))
    assert status == 200 and data["accepted"] is True and data["via"] == "api"
    kept = node.app.settings.get("setup")["terms"]
    assert (kept["via"], kept["token"]) == ("api", admin["id"])
    assert call(node, "GET", "/utterances", read)[0] == 200


def test_the_server_knows_the_prefix_without_importing_the_routes() -> None:
    """The server checks a request's path against its own copy of the prefix, so a page of
    internet stations never imports the routes (and the radio's numerics they bring in)."""
    from wavescribe.web import server
    from wavescribe.web.v1.table import PREFIX

    assert server.API_V1 == PREFIX


def test_stored_lines_are_translated_later_by_a_control_token_and_each_refusal_has_its_code(
    node: Running,
) -> None:
    read, control = token(node, "read"), token(node, "control")
    assert call(node, "GET", "/translate-later", read)[:2] == (200, {"requests": []})
    assert call(node, "POST", "/stations/a/translate-later", read, body={})[1]["code"] == "scope"
    status, data, _ = call(node, "POST", "/stations/nope/translate-later", control, body={})
    assert (status, data["code"]) == (404, "not_found")
    status, data, _ = call(
        node, "POST", "/stations/a/translate-later", control, body={"limit": 501}
    )
    assert (status, data["code"]) == (400, "bad_request")  # the schema's, before the app
    status, data, _ = call(node, "POST", "/stations/a/translate-later", control, body={})
    declared = next(r for r in ROUTES if r.name == "translate_later").refusals
    assert status in (200, 409) and (status == 200 or data["code"] in declared), data
    status, data, _ = call(node, "DELETE", "/translate-later/0badcafe", control)
    assert (status, data["code"]) == (404, "not_found")
    assert call(node, "DELETE", "/translate-later/not-an-id", control)[0] == 404


def test_the_first_run_is_walked_with_a_control_token_and_accepts_nothing_by_itself(
    node: Running, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe import terms

    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)
    node.app.settings.update(lambda d: (d.get("setup") or {}).pop("terms", None))
    read, control, admin = (token(node, s) for s in ("read", "control", "admin"))

    status, journey, _ = call(node, "GET", "/setup", read)
    assert status == 200 and "steps" in journey
    assert call(node, "POST", "/setup/goals", read, body={"goals": []})[1]["code"] == "scope"
    assert call(node, "POST", "/setup/goals", control, body={"goals": []})[0] == 200
    status, data, _ = call(node, "POST", "/setup/goals", control, body={"goals": ["nope"]})
    assert (status, data["code"]) == (400, "unknown_goal")  # no such goal ever exists
    assert call(node, "POST", "/setup/skip", control)[0] == 200
    assert call(node, "GET", "/terms", read)[1]["accepted"] is False  # skipping accepts nothing

    # The country chooses the region: an admin token's call, named as /radio/region's is.
    assert call(node, "POST", "/setup/where", control, body={"country": "NZ"})[1]["code"] == "scope"
    with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
        status, _, _ = call(node, "POST", "/setup/where", admin, body={"country": "NZ"})
        wait_for(lambda: any("/setup/where 200" in r.getMessage() for r in caplog.records))
    assert status == 200
    assert any(
        "/setup/where 200" in r.getMessage() and "act=region" in r.getMessage()
        for r in caplog.records
    )

    assert call(node, "GET", "/setup/receivers", read)[1]["code"] == "scope"  # serials
    assert call(node, "GET", "/setup/receivers", control)[0] == 200
    status, data, _ = call(node, "POST", "/receivers/nope/role", control, body={"role": "look"})
    assert (status, data["code"]) == (404, "not_found")
    assert call(node, "POST", "/setup/downloads", control, body={})[1]["code"] == "scope"
    status, data, _ = call(node, "POST", "/setup/downloads", admin, body={})
    assert (status, data["code"]) == (409, "terms")  # waits for the terms; downloads nothing


def test_a_refusal_waiting_for_a_confirmation_names_the_call_here_whichever_route_gave_it() -> None:
    """The app's refusal names the page's route; through this API it names this API's own."""
    from types import SimpleNamespace

    from wavescribe.radio.confirmations import Unconfirmed
    from wavescribe.web.v1.table import Refused, _run

    for code in ("unconfirmed", "acknowledge"):

        def fn(call: object, code: str = code) -> None:
            raise Unconfirmed("utility", "keep_more", code=code)

        # A token given every kind, used here, on a machine with no microphone.
        given_all = SimpleNamespace(exports=lambda: None, here=True, may=lambda _: True, app=None)
        route = SimpleNamespace(gate=None, ahead=None, fn=fn, settings=())  # a stand-in route
        with pytest.raises(Refused) as got:
            _run(route, given_all)  # type: ignore[arg-type]
        answer = got.value.body()
        assert (got.value.status, answer["code"], answer["kind"]) == (409, code, "utility")
        here = "POST /api/v1/radio/confirmations/utility/keep_more (an admin token)"
        assert answer["confirm"] == here


# A model route lists, in the API's description, each code it refuses with: a program reads
# there what it may be answered.
MODEL_CODES = [
    ("POST", "/models/{id}/fetch", "no_room"),
    ("POST", "/models/{id}/stop", "not_downloading"),
    ("GET", "/models/{id}/remove", "own_model"),
    ("POST", "/models/{id}/remove", "own_model"),
]


@pytest.mark.parametrize(("method", "path", "code"), MODEL_CODES)
def test_a_model_route_lists_the_code_it_refuses_with(method: str, path: str, code: str) -> None:
    [r] = [r for r in ROUTES if (r.method, r.path) == (method, path)]
    assert code in r.refusals


def test_no_model_route_lists_a_code_nothing_answers_with() -> None:
    assert not [r.path for r in ROUTES if "no_room_on_page" in r.refusals]


def test_a_number_in_a_query_is_a_finite_one(node: Running) -> None:
    """``nan`` or ``inf`` where a route takes a number is refused as the query's fault, as any
    other word there is: a 400, never the domain's own refusal of what it can't use."""
    control = token(node, "control")
    for q in ("lo=nan&hi=99", "lo=97&hi=inf", "lo=-inf&hi=99"):
        status, data, _ = call(node, "GET", f"/radio/scans?{q}", control)
        assert (status, data["code"]) == (400, "bad_request"), (q, data)
