# SPDX-License-Identifier: Apache-2.0
"""A station on a microphone kept on this machine, by every way something of it could leave the
machine or reach a reader below admin on it: the API by scope, here and from elsewhere; the
event streams; the page's state and live events another machine reads; the feed and a follower;
webhooks and pushes; a model elsewhere; metrics; the audit line; the logs. Each way says
whether it gives the microphone's words, its alerts, its level, that it runs, its row and its
input's name, and whether it can start it. The rows are kept in ``microphone_kept.txt``,
chosen by hand and never regenerated (tests/support/matrix.py); one test per group of ways
reads its own. The inputs are stand-ins (tests/support/sound.py): nothing real is opened."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.support import matrix
from tests.support.digest import made
from tests.support.elsewhere import ElsewhereConnection
from tests.support.feed import finish, transcribed
from tests.support.microphone_home import HOOK, PUSH, SPOKEN, Home
from tests.support.sound import StandIn
from tests.support.v1 import Held, Unlimited, audited, call, token
from tests.support.wait import wait_for
from wavescribe.radio import bandplan
from wavescribe.web.v1.table import RATE_BURST, ROUTES

ROWS = Path(__file__).with_name("microphone_kept.txt")
ELSEWHERE = {"X-Forwarded-For": "192.0.2.7"}  # through a proxy: another machine's request
DEVICE = "Desk Microphone"
COLUMNS = ("words", "alert", "level", "running", "row", "device", "acting")
NA = "-"


def yes(seen: bool) -> str:
    return "yes" if seen else "no"


def row(way: str, note: str = "", **got: str) -> str:
    cells = " ".join(f"{c} {got.get(c, NA):3}" for c in COLUMNS[:-1])
    acting = got.get("acting", NA)
    return f"{way:20} {cells} acting {acting}{f' ({note})' if note else ''}".rstrip()


def acted(status: int, out: object) -> str:
    if status == 200:
        return "acts"
    code = out.get("code") if isinstance(out, dict) else None
    return f"{status} {code}"


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StandIn:
    made = StandIn(tmp_path, monkeypatch)
    made.plug("mic-1", DEVICE, samples=SPOKEN, transport="builtin")
    made.plug("usb-1", "USB Audio Line In", samples=SPOKEN)
    return made


@pytest.fixture
def home(tmp_path: Path, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch):
    r = Home(tmp_path / "here", let_out=False)
    # More calls than a token's burst: the ways out are tested here, not the rate.
    monkeypatch.setattr(r.server, "api_limits", Unlimited(), raising=False)
    words = r.heard()  # the desk runs, a line written down and its alert raised
    try:
        yield r, words
    finally:
        r.close()


# -- the API, by scope, here and from elsewhere -------------------------------------------------


def tokens(
    r: Home, words: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    def by(tok: str | None, headers: dict[str, str] | None) -> Callable[..., tuple[int, object]]:
        def ask(method: str, path: str, body: object = None) -> tuple[int, object]:
            if tok is None:  # the page on this machine
                return r.call(method, f"/api/v1{path}", body)
            return call(r, method, path, tok, body, headers=headers)[:2]

        return ask

    far = {"headers": ELSEWHERE}
    ways = {
        "page here": by(None, None),
        "admin here": by(token(r, "admin"), None),
        "all-kept read here": by(token(r, "read", all_kept=True), None),
        "control here": by(token(r, "control"), None),
        "read here": by(token(r, "read"), None),
        "admin elsewhere": by(token(r, "admin", remote=True), **far),
        "control elsewhere": by(token(r, "control", remote=True), **far),
        "read elsewhere": by(token(r, "read"), **far),
    }
    out = []
    for way, ask in ways.items():
        lines = json.dumps(ask("GET", "/utterances")[1], ensure_ascii=False)
        alerts = json.dumps(ask("GET", "/alerts")[1], ensure_ascii=False)
        listed = ask("GET", "/stations")[1]
        rows = listed.get("stations", []) if isinstance(listed, dict) else []
        desk = next((s for s in rows if s.get("id") == "desk"), None)
        one = ask("GET", "/stations/desk")[1]
        status = ask("GET", "/status")[1]
        listening = status.get("listening") if isinstance(status, dict) else None
        level = desk is not None and (desk.get("input") or {}).get("level") is not None
        said = json.dumps([listed, one], ensure_ascii=False)
        out.append(
            row(
                way,
                words=yes(words in lines),
                alert=yes('"desk"' in alerts),
                level=yes(level),
                running=yes(bool(desk and desk.get("running")) or bool(listening)),
                row=yes(desk is not None or '"id": "desk"' in said),
                device=yes(DEVICE in said),
                acting=acted(*ask("POST", "/stations/desk/start", {})),
            )
        )
    return out


# -- streams and what another machine's page reads ----------------------------------------------


MARK = "fim da emissão"  # a line on the porch's cable, read last on every stream
RULE = "kept-desk"  # an alert heard on the desk alone, sent while a stream is read


def desk_alert(r: Home) -> dict:
    """The desk's alert, as the alerter tells the page of one, under the rule ``RULE``."""
    store = r.app.store
    assert store is not None
    [alert, *_] = [a for a in store.alerts() if a["stations"] == ["desk"]]
    return {**alert, "id": alert["id"] + 1000, "rule": RULE}


def read_stream(r: Home, conn, path: str, headers: dict[str, str], words: str) -> list[dict]:
    """The events a stream gives, SSE or NDJSON, each as its JSON, while this machine's state
    is sent again, the desk writes ``words`` down, then the porch ``MARK``: read till the
    porch's."""
    conn.request("GET", path, headers=headers)
    resp = conn.getresponse()
    assert resp.status == 200, resp.read()
    hub, store = r.app.hub, r.app.store
    assert store is not None
    hub.publish("status", hub.status())
    finish(hub, store, transcribed(hub, "desk", words))
    hub.on_alert(desk_alert(r))
    finish(hub, store, transcribed(hub, "porch", MARK))
    got: list[dict] = []
    try:
        while not any(MARK in json.dumps(e, ensure_ascii=False) for e in got):
            line = resp.readline()
            assert line, "the stream ended"
            text = line.decode().strip().removeprefix("data:").strip()
            if text.startswith("{"):
                got.append(json.loads(text))
    finally:
        conn.close()
    return got


def judged(way: str, events: list[dict], words: str) -> str:
    said = json.dumps(events, ensure_ascii=False)
    statuses = json.dumps([e for e in events if "desk" in json.dumps(e) and "text" not in e])
    return row(
        way,
        words=yes(words in said),
        alert=yes(RULE in said),
        running=yes('"desk"' in statuses or '"microphone_on": true' in said),
        row=yes('"desk"' in said),
        device=yes(DEVICE in said),
    )


def streams(
    r: Home, words: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    import http.client

    host, port = r.server.server_address[:2]

    def here() -> http.client.HTTPConnection:
        return http.client.HTTPConnection(str(host), int(port), timeout=10)

    def far() -> http.client.HTTPConnection:
        return ElsewhereConnection(r.server, timeout=10)

    v1 = "/api/v1/events?format=ndjson&events=status,utterance,alert"

    def bearer(tok: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {tok}"}

    feed = "/feed/v1/events?events=status,utterance,alert"
    ways = {
        "events admin here": (here(), v1, token(r, "admin")),
        "events control here": (here(), v1, token(r, "control")),
        "events control far": (far(), v1, token(r, "control", remote=True)),
        "follower stream": (far(), feed, token(r, "read")),
    }
    out = [
        judged(way, read_stream(r, conn, path, bearer(tok), words), words)
        for way, (conn, path, tok) in ways.items()
    ]
    status, state = r.call("GET", "/api/state", elsewhere=True)
    assert status == 200 and isinstance(state, dict), state
    said = json.dumps(state, ensure_ascii=False)
    out.append(
        row(
            "LAN state",
            words=yes(words in said),
            alert=yes(any("desk" in (a.get("stations") or ()) for a in state.get("alerts", []))),
            level=yes('"level"' in said),
            running=yes(
                bool(state["status"].get("microphone_on"))
                or "desk" in state["status"].get("stations", {})
            ),
            row=yes(any(s.get("id") == "desk" for s in state.get("stations", []))),
            device=yes(DEVICE in said),
        )
    )
    hub = r.app.hub
    live = hub.for_lan("status", hub.status()) or {}
    line = hub.for_lan("utterance", {"station": "desk", "privacy": "broadcast", "text": words})
    out.append(
        row(
            "LAN live events",
            words=yes(line is not None),
            alert=yes(hub.for_lan("alert", desk_alert(r)) is not None),
            running=yes(bool(live.get("microphone_on")) or "desk" in live.get("stations", {})),
            row=yes("desk" in live.get("stations", {})),
            device=yes(DEVICE in json.dumps(live, ensure_ascii=False)),
        )
    )
    return out


# -- outputs, a model elsewhere, metrics, the audit line, the logs -------------------------------


def outputs(
    r: Home, words: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    read = {"Authorization": f"Bearer {token(r, 'read')}"}

    def fed(far: bool) -> tuple[str, str]:
        got = [
            r.call("GET", f"/feed/v1/{what}", headers=read, elsewhere=far)
            for what in ("utterances", "stations", "node", "alerts")
        ]
        assert all(status == 200 for status, _ in got), got
        return json.dumps([out for _, out in got[:3]], ensure_ascii=False), json.dumps(got[3][1])

    hook, push = "".join(r.to(HOOK)), "".join(r.to(PUSH))
    online = bandplan.online_exports(r.app.config.stations)
    store = r.app.store
    assert store is not None
    [alert, *_] = [a for a in store.alerts() if "desk" in a["stations"]]
    metrics = {}
    for way, far in (("metrics here", False), ("metrics far", True)):
        status, text = r.call("GET", "/metrics", headers=read, elsewhere=far)
        assert status == 200, text
        metrics[way] = text.decode() if isinstance(text, bytes) else str(text)
    counted = {far: json.loads(fed(far)[0])[2]["stations"] for far in (False, True)}
    assert counted[False] == counted[True] == 1, counted  # the porch alone
    caplog.set_level("INFO", "wavescribe.api.audit")
    call(r, "POST", "/stations/desk/start", token(r, "admin"), {})
    call(r, "POST", "/stations/desk/start", token(r, "admin", remote=True), {}, headers=ELSEWHERE)
    wait_for(lambda: len(audited(caplog, "/start")) == 2, what="both starts audited")
    lines = "\n".join(audited(caplog, ""))
    return [
        *(
            row(
                way,
                words=yes(words in feed),
                alert=yes('"desk"' in feed_alerts),
                running=yes('"id": "desk"' in feed),
                row=yes('"id": "desk"' in feed),
                device=yes(DEVICE in feed),
            )
            for way, (feed, feed_alerts) in (("feed here", fed(False)), ("feed far", fed(True)))
        ),
        row(
            "webhook",
            words=yes(words in hook),
            alert=yes('"desk"' in hook),
            device=yes(DEVICE in hook),
        ),
        row("push", words=yes(words in push), device=yes(DEVICE in push)),
        row(
            "model elsewhere",
            words=yes(
                "desk" in online.stations or bandplan.may_go_online(r.app.config.get("desk"))
            ),
            alert=yes(online.alert(alert) is not None),
        ),
        *(
            row(
                way,
                "totals counted, never by name",
                running=yes('station_running{station="desk"}' in text),
                row=yes('station="desk"' in text),
                device=yes(DEVICE in text),
            )
            for way, text in metrics.items()
        ),
        row("audit line", words=yes(words in lines), device=yes(DEVICE in lines)),
        row("logs", acting=logs(r)),
    ]


LOGS = ("/api/logs", "/api/log", "/m/logs", "/api/v1/logs")


def logs(r: Home) -> str:
    """Whether a request for the logs, here (as the page, and with an admin token) or from
    elsewhere (with an admin token made for that), finds anything: "no route" when each answers
    404, else the ones that answer otherwise."""
    admin = {"Authorization": f"Bearer {token(r, 'admin')}"}
    far = {"Authorization": f"Bearer {token(r, 'admin', remote=True)}", **ELSEWHERE}
    found = [
        f"{path} {who} {status}"
        for path in LOGS
        for who, headers, elsewhere in (
            ("page", None, False),
            ("admin here", admin, False),
            ("admin far", far, True),
        )
        if (status := r.call("GET", path, headers=headers, elsewhere=elsewhere)[0]) != 404
    ]
    return ", ".join(found) or "no route"


# -- acting on it from elsewhere ---------------------------------------------------------------

NOBODY = "nobody"  # an id no station, input or summary has


def answer(r: Home, method: str, path: str, tok: str, body: object, far: bool) -> str:
    """A call's answer, its status, code and sentence, with the id it names said as ``ID``."""
    status, out = call(r, method, path, tok, body, headers=ELSEWHERE if far else None)[:2]
    if status == 200:
        return "acts"
    said = out if isinstance(out, dict) else {}
    error = str(said.get("error", "")).replace("desk", "ID").replace(NOBODY, "ID")
    return f"{status} {said.get('code')}: {error}"


def as_unknown(r: Home, method: str, path: str, tok: str, body: object, far: bool) -> str:
    """How a call on the desk answers beside the same call on an id nobody has: the same
    answer, or both."""

    def given(sid: str) -> object:
        return None if body is None else json.loads(json.dumps(body).replace("{id}", sid))

    desk = answer(r, method, path.format(id="desk"), tok, given("desk"), far)
    nobody = answer(r, method, path.format(id=NOBODY), tok, given(NOBODY), far)
    code = " ".join(desk.split(":")[0].split()[:2])
    return f"as unknown, {code}" if desk == nobody else f"desk {desk} | unknown {nobody}"


def acts(
    r: Home, words: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """An admin token made for other machines, from another machine, on the microphone: each
    act but resuming refused; resumed from there, the microphone stays stopped."""
    far = token(r, "admin", remote=True)

    def act(method: str, path: str, body: object) -> str:
        return as_unknown(r, method, path, far, body, True)

    def plain(method: str, path: str, body: object) -> str:
        return acted(*call(r, method, path, far, body, headers=ELSEWHERE)[:2])

    def runs() -> str:
        return "desk runs" if "desk" in r.app.hub.status().get("stations", {}) else "desk stopped"

    room = {"name": "Room", "language": "es", "input": DEVICE}
    out = [
        row("let out far", acting=act("POST", "/stations/{id}/microphone", {"leaves": True})),
        row(
            "cable far",
            acting=act("POST", "/stations/{id}/microphone", {"leaves": True, "cable": True}),
        ),
        row("start far", acting=act("POST", "/stations/{id}/start", {})),
        row("stop far", acting=act("POST", "/stations/{id}/stop", {})),
        row("edit far", acting=act("POST", "/stations/{id}", {"name": "Den"})),
        row("give input far", acting=act("POST", "/stations/{id}", {"input": DEVICE})),
        row("delete far", acting=act("DELETE", "/stations/{id}", None)),
        row("add far", acting=plain("POST", "/stations", room)),
        row("sound test far", acting=plain("POST", "/inputs/mic-1/test", {})),
        row("pause far", acting=f"{plain('POST', '/pause', {})}, {runs()}"),
        row("resume far", acting=f"{plain('POST', '/resume', {})}, {runs()}"),
    ]
    assert [s.name for s in r.app.config.stations] == ["Desk", "Porch"]
    return out


def digests(
    r: Home, words: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """A summary over the desk, kept here: read from elsewhere and by a control token here; and
    one asked for over the desk, which answers as for a station nobody has."""
    from wavescribe.web import digest

    # Questions from elsewhere allowed and a model set up: a summary asked for goes as far as
    # its stations are read.
    monkeypatch.setattr(r.server, "remote_ask", True, raising=False)
    monkeypatch.setattr(digest, "unavailable", lambda hub: None)
    store = r.app.store
    assert store is not None
    now = time.time()
    kept = store.add_digest(
        {**made(now - 3600, stations=("desk",)), "text": words}, made_at=now, heard_on=["desk"]
    )
    admin = token(r, "admin")
    seen = call(r, "GET", f"/digests/{kept}", admin)[:2]
    out = [row("digests admin here", words=yes(seen[0] == 200), row=yes("desk" in str(seen[1])))]
    for way, tok, far in (
        ("digests control here", token(r, "control"), False),
        ("digests far", token(r, "control", remote=True), True),
    ):
        headers = ELSEWHERE if far else None
        one = call(r, "GET", f"/digests/{kept}", tok, headers=headers)[:2]
        listed = json.dumps(call(r, "GET", "/digests", tok, headers=headers)[1])
        asked = as_unknown(r, "POST", "/digest", tok, {"stations": ["{id}"]}, far)
        out.append(
            row(
                way,
                words=yes(one[0] == 200 or words in listed),
                row=yes('"desk"' in listed or '"desk"' in json.dumps(one[1])),
                acting=asked,
            )
        )
    return out


GROUPS = {
    "tokens": tokens,
    "streams": streams,
    "outputs": outputs,
    "acts": acts,
    "digests": digests,
}


def test_a_kept_microphone_answers_as_an_unknown_station(home) -> None:
    """Every route that names a station, by every caller that isn't shown the microphone,
    answers for it exactly as for an id no station has: status, code and sentence, with an
    empty body and with one it refuses."""
    r, _ = home
    callers = {
        "admin far": (token(r, "admin", remote=True), True),
        "control far": (token(r, "control", remote=True), True),
        "control here": (token(r, "control"), False),
        "all-kept read here": (token(r, "read", all_kept=True), False),
    }
    named = [x for x in ROUTES if x.path.startswith("/stations/{id}")]
    assert len(named) >= 8, [x.key for x in named]
    # An empty body, and one each route refuses: a route that checks its body before it looks
    # the station up would tell the two apart.
    bodies = {"empty": {}, "refused": {"not_a_field": True, "name": 7}}
    differ = [
        f"{who} {x.method} {x.path} ({kind} body): {got}"
        for x in named
        for who, (tok, far) in callers.items()
        for kind, body in bodies.items()
        if not (got := as_unknown(r, x.method, x.path, tok, body, far)).startswith("as unknown")
    ]
    assert differ == [], "\n".join(differ)


def test_a_spent_allowance_answers_the_desk_as_an_unknown_station(
    home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token that has spent its allowance is refused the same on the desk as on an id no
    station has, sentence and all: the rate is checked before the station is looked up."""
    r, _ = home
    monkeypatch.setattr(r.server, "api_limits", Held())  # its allowance doesn't come back
    far = token(r, "admin", remote=True)
    spent = [call(r, "GET", "/stations", far, headers=ELSEWHERE)[0] for _ in range(RATE_BURST)]
    assert spent == [200] * RATE_BURST
    refused = {"not_a_field": True, "name": 7}  # a body the route refuses
    for method, path, body in (
        ("POST", "/stations/{id}/translate-later", refused),
        ("GET", "/stations/{id}", None),
    ):
        assert as_unknown(r, method, path, far, body, True) == "as unknown, 429 slow_down", path


@pytest.mark.parametrize("group", list(GROUPS))
def test_a_microphone_kept_here_by_each_way_out(
    home, group: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    r, words = home
    got = GROUPS[group](r, words, caplog, monkeypatch)
    ways = {line[:20].rstrip() for line in got}
    kept = [line for line in matrix.kept(ROWS) if line[:20].rstrip() in ways]
    changed = [f"- {k}" for k in kept if k not in got] + [f"+ {g}" for g in got if g not in kept]
    assert changed == [], "\n".join(changed)
