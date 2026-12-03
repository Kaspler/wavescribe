# SPDX-License-Identifier: Apache-2.0
"""``/api/v1`` for Read: a station's lines a window at a time (before a line, about a line or
about a moment), what was caught on the air, where each line was heard, as far as the request
may be told it, the days a station has text on, one alert by its number, and a question's
answer as the model writes it."""

from __future__ import annotations

import http.client
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from tests.support.app import Running, make_app
from tests.support.catches import TWO_M, caught, said
from tests.support.database import by_hand
from tests.support.pipeline import result
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.radio.bandplan import Exports, apply_policies
from wavescribe.web.server import CAUGHT

PAGE = {"X-Wavescribe": "1"}  # the page's header: the person at this machine


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()
    apply_policies()  # the next test starts from the defaults


def ids_of(node: Running, query: str, headers=PAGE, tok: str | None = None) -> list[int]:
    status, data, _ = call(node, "GET", f"/utterances?{query}", tok, headers=headers)
    assert status == 200, data
    return [u["id"] for u in data["utterances"]]


def test_a_station_s_lines_page_back_and_open_about_a_line_or_a_moment(node: Running) -> None:
    """As Read's columns page back and jump to a line: before a line (300 by default), about a
    line or about the line said at a moment (50 by default), at most 300; one station at a
    time, one window at a time; and nothing of a station whose lines this token isn't given."""
    store = node.app.store
    ids = [store.add_transcript(result("a", f"frase {i}", 1000.0 + i)) for i in range(400)]
    assert ids_of(node, f"stations=a&around_id={ids[200]}") == ids[176:226]
    assert ids_of(node, f"stations=a&around_id={ids[200]}&limit=5") == ids[198:203]
    assert ids_of(node, f"stations=a&around_id={ids[200]}&limit=5000") == ids[51:351]
    assert ids_of(node, f"stations=a&before_id={ids[10]}&limit=3") == ids[7:10]
    assert ids_of(node, f"stations=a&before_id={ids[350]}") == ids[50:350]
    assert ids_of(node, "stations=a&at=1200.2&limit=3") == ids[199:202]
    for query, code in (
        (f"before_id={ids[10]}", "bad_station"),
        (f"stations=a,b&around_id={ids[10]}", "bad_station"),
        (f"stations=a&before_id={ids[10]}&since=1000", "bad_request"),
        (f"stations=a&around_id={ids[10]}&at=1000", "bad_request"),
        ("stations=a&at=noon", "bad_request"),
    ):
        status, refused, _ = call(node, "GET", f"/utterances?{query}", headers=PAGE)
        assert (status, refused["code"]) == (400, code), (query, refused)
    node.app.hub.exports = lambda: _only("b")  # as if station a's words stayed here
    assert ids_of(node, f"stations=a&around_id={ids[200]}", {}, token(node)) == []


def _only(*stations: str, classes: tuple[str, ...] = ("broadcast",)) -> Exports:
    """What may leave this machine: only these stations' words, of these kinds."""
    return Exports(stations=frozenset(stations), classes=frozenset(classes))


def test_caught_on_the_air_and_where_each_line_was_heard(node: Running) -> None:
    """Caught on the air reads as a station does, each line ``caught``, with where it was
    heard; a station's line on a frequency of a kind the token isn't given comes without
    where it was heard; a stream's has no place."""
    store, now = node.app.store, time.time()
    caught(store, "watch-2m", TWO_M, now - 60, "CQ CQ de teste", privacy="amateur")
    store.add_transcript(said("a", TWO_M, now - 30, "Bom dia", privacy="broadcast", lang="pt-PT"))
    store.add_transcript(result("b", "Boa tarde", now - 20))
    status, data, _ = call(node, "GET", f"/utterances?stations={CAUGHT}", headers=PAGE)
    assert status == 200, data
    [line] = data["utterances"]
    assert line["text"] == "CQ CQ de teste" and line["caught"] is True, line
    assert line["freq_hz"] == TWO_M and line["band"] and line["label"], line
    status, data, _ = call(node, "GET", "/utterances?since=0", headers=PAGE)
    by_text = {u["text"]: u for u in data["utterances"]}
    assert by_text["Bom dia"]["freq_hz"] == TWO_M and by_text["Bom dia"]["caught"] is False
    assert by_text["Boa tarde"]["freq_hz"] is None and by_text["Boa tarde"]["label"] is None
    read = token(node)  # reads as another machine: broadcast only
    status, data, _ = call(node, "GET", "/utterances?since=0", read)
    by_text = {u["text"]: u for u in data["utterances"]}
    assert "CQ CQ de teste" not in by_text
    place = {k: by_text["Bom dia"][k] for k in ("freq_hz", "label", "band", "channel")}
    assert place == dict.fromkeys(place), place  # 2 m is amateur radio's
    assert call(node, "GET", f"/utterances?stations={CAUGHT}", read)[1]["utterances"] == []
    found = call(node, "GET", "/search?q=dia", read)[1]["results"]
    assert [r["utterance"]["freq_hz"] for r in found] == [None]
    found = call(node, "GET", "/search?q=dia", headers=PAGE)[1]["results"]
    assert [r["utterance"]["freq_hz"] for r in found] == [TWO_M]


def test_the_days_a_station_has_text_on_in_a_time_zone(node: Running) -> None:
    """Read's calendar: the days in the reader's time zone, this machine's by default; none of a
    station whose lines the token isn't given."""
    store = node.app.store
    late = datetime(2026, 11, 28, 23, 30, tzinfo=UTC).timestamp()  # 08:30 next day in Tokyo
    for t in (late, late + 3600):
        store.add_transcript(result("a", "Boa noite", t))

    def days(query: str, tok: str | None = None, headers=PAGE) -> tuple[int, dict]:
        status, data, _ = call(node, "GET", f"/utterances/days?{query}", tok, headers=headers)
        return status, data

    status, data = days("station=a&tz=UTC")
    assert status == 200 and (data["station"], data["tz"]) == ("a", "UTC"), data
    assert [d["date"] for d in data["days"]] == ["2026-11-28", "2026-11-29"]
    assert data["days"][0]["first"] == late
    assert [d["date"] for d in days("station=a&tz=Asia/Tokyo")[1]["days"]] == ["2026-11-29"]
    assert days("station=a")[1]["tz"] is None  # this machine's
    assert days("station=a&tz=Mars/Base")[1]["code"] == "bad_tz"
    assert days(f"station={CAUGHT}")[1]["code"] == "bad_station"
    assert days("tz=UTC")[1]["code"] == "bad_request"  # station is required
    node.app.hub.exports = lambda: _only("b")  # as if station a's words stayed here
    assert days("station=a&tz=UTC", token(node), {})[1]["days"] == []


def test_one_alert_by_its_number_as_the_list_gives_it(tmp_path: Path) -> None:
    """Read opens an alert by its number: as the list gives it; 404 for a number no alert has,
    and for one the token isn't given, which the list leaves out too. A word of a route's path
    (``/alerts/settings``) is that route's, never an alert's number; where a part may be that
    word (a rule called ``try``), it is the part's."""
    r = Running(make_app(tmp_path, start=["a", "b"]))
    try:
        wait_for(lambda: (a := r.app.store.alerts()) and len(a[0]["stations"]) == 2)  # both said it
        [first, *_] = call(r, "GET", "/alerts", headers=PAGE)[1]["alerts"]
        status, one, _ = call(r, "GET", f"/alerts/{first['id']}", headers=PAGE)
        assert status == 200 and one == {**first, "untrusted": True}, one
        for missing in ("999999", "x"):
            status, refused, _ = call(r, "GET", f"/alerts/{missing}", headers=PAGE)
            assert (status, refused["code"]) == (404, "not_found"), refused
        status, refused, headers = call(r, "GET", "/alerts/settings", headers=PAGE)
        assert (status, headers["Allow"]) == (405, "POST"), refused  # a route's, no alert's id
        rule = {"id": "try", "terms": {"en": ["bridge"]}}  # a rule may be called so, though
        assert call(r, "POST", "/rules", body=rule, headers=PAGE)[0] == 200  # POST /rules/try is
        status, rules, _ = call(r, "DELETE", "/rules/try", headers=PAGE)  # another route
        assert status == 200 and "try" not in [x["id"] for x in rules["rules"]], rules
        r.app.hub.exports = lambda: _only(classes=())  # as if no radio's words left here
        read = token(r)
        assert call(r, "GET", "/alerts", read)[1]["alerts"] == []
        assert call(r, "GET", f"/alerts/{first['id']}", read)[0] == 404
    finally:
        r.close()


def hits_of(lines: list[dict]) -> list[dict]:
    return [h for line in lines for h in line["hits"]]


def test_a_line_s_hits_and_whether_its_sound_is_kept(tmp_path: Path) -> None:
    """Each line says the rules it matched (``hits``): the rule as saved, its severity, where
    its words are in the line, and the alert it raised, where this caller is given that alert,
    so a hit never points at an alert that answers 404; and whether its sound is kept
    (``audio``), whether or not this machine has a URL to give it at. So do search's, and a
    window's."""
    r = Running(make_app(tmp_path, start=["a", "b"]))
    try:
        wait_for(lambda: (a := r.app.store.alerts()) and len(a[0]["stations"]) == 2)  # both said it
        [alert] = r.app.store.alerts()
        lines = call(r, "GET", "/utterances?stations=a", headers=PAGE)[1]["utterances"]
        [hit, *_] = hits_of(lines)
        [line] = [x for x in lines if hit in x["hits"]]
        [[start, end], *_] = hit["spans"]
        assert {**hit, "spans": []} == {
            "rule": "water",
            "severity": "high",
            "alert": alert["id"],
            "spans": [],
        }, hit
        assert "água" in line["text"][start:end].lower(), (line["text"], hit)
        r.app.node = lambda: {"name": "node", "url": None}  # no URL to give its sound at
        with by_hand(r.app.store.path) as db:  # as if its sound were kept, as an archive keeps it
            db.execute("UPDATE segments SET audio_path = 'kept.flac' WHERE id = ?", (line["id"],))
        found = call(r, "GET", f"/search?q={quote('água')}&station=a", headers=PAGE)[1]["results"]
        assert hit in hits_of([f["utterance"] for f in found]), found
        about = call(r, "GET", f"/utterances?stations=a&around_id={line['id']}", headers=PAGE)
        assert hit in hits_of(about[1]["utterances"]), about
        sound = {x["id"]: x["audio"] for x in about[1]["utterances"]}
        assert sound.pop(line["id"]) is True and set(sound.values()) <= {False}, about
        assert not any("audio_url" in x for x in about[1]["utterances"]), about
        # Alerts that stay on this machine though the lines leave: no hit names one.
        r.app.hub.exports = lambda: Exports(
            frozenset({"a", "b"}), frozenset({"broadcast"}), silent=frozenset({"broadcast"})
        )
        for tok in (token(r), ""):  # a read token, and the reader
            lines = call(r, "GET", "/utterances?stations=a,b", tok)[1]["utterances"]
            assert hits_of(lines) and not any("alert" in h for h in hits_of(lines)), lines
            assert call(r, "GET", f"/alerts/{alert['id']}", tok)[0] == 404
        r.app.hub.exports = lambda: _only("a", "b")  # and where they leave, each a hit names
        for tok in (token(r), ""):  # opens for the same caller
            named = {
                h["alert"] for h in hits_of(call(r, "GET", "/utterances", tok)[1]["utterances"])
            }
            assert named == {alert["id"]}, named
            assert all(call(r, "GET", f"/alerts/{i}", tok)[0] == 200 for i in named)
    finally:
        r.close()


def test_an_alert_s_delivery_its_words_and_where_a_model_judged_it(tmp_path: Path) -> None:
    """An alert says how its delivery went (``actions``, ``delivered_at``): to the page, as it
    shows it, why an action failed and who showed the notification; to any other caller, an
    ``--all-kept`` one included, only whether each worked. ``covered_by`` names the alert it
    was announced with only where that alert is given. Where the words that matched are
    (``spans``, ``exact_words``) comes with its words, and is left out where they may not
    leave; where a model judged it (``place``, ``place_words``, ``leaves``) comes as kept."""
    r = Running(make_app(tmp_path, start=["a", "b"]))
    try:
        store = r.app.store
        wait_for(lambda: (a := store.alerts()) and len(a[0]["stations"]) == 2 and a[0]["actions"])
        [kept] = store.alerts()
        aid, at = kept["id"], time.time()
        why = "failed: no answer from /srv/hooks/run"
        actions = {"notify": why, "speak:en": "not shown: turned off", "log": "ok"}
        delivery = {"id": aid, "status": "partial", "delivered_at": at}
        store.update_delivery(  # as a delivery would keep it
            SimpleNamespace(
                **delivery,
                delivered_severity="high",
                actions={**actions, "shown_by": "app", "covered_by": aid},
            )
        )
        with by_hand(store.path) as db:  # as if a model online had checked it, quoting its words
            db.execute("UPDATE alerts SET place = 'online', exact_words = 1 WHERE id = ?", (aid,))
        spans = store.alert(aid)["spans"]
        assert spans, kept
        page = call(r, "GET", f"/alerts/{aid}", headers=PAGE)[1]
        assert page == {
            **call(r, "GET", "/alerts", headers=PAGE)[1]["alerts"][0],
            "untrusted": True,
        }
        model = {"place": "online", "place_words": "online", "leaves": True}
        assert {k: page.get(k) for k in ("delivered_at", "spans", "exact_words", *model)} == {
            "delivered_at": at,
            "spans": spans,
            "exact_words": True,
            **model,
        }, page
        assert page["actions"] == {**actions, "shown_by": "app", "covered_by": aid}, page
        told = {"notify": "failed", "speak:en": "not shown", "log": "ok", "covered_by": aid}
        # The feed says how each went in the same words, without the alert it was announced
        # with, which it has no way to tell may leave.
        fed = _only("a", "b").alert(store.alert(aid))
        assert fed is not None, kept
        assert fed["actions"] == {a: o for a, o in told.items() if a != "covered_by"}, fed
        for tok in (token(r), token(r, "read", all_kept=True), ""):  # and the reader
            one = call(r, "GET", f"/alerts/{aid}", tok)[1]
            assert one["actions"] == told and one["spans"] == spans, (tok, one)
            assert {k: one.get(k) for k in model} == model, one
        r.app.hub.exports = lambda: _only("b")  # as if station a's words stayed here
        for tok in (token(r), ""):
            one = call(r, "GET", f"/alerts/{aid}", tok)[1]
            assert one["text"] == "" and not {"spans", "exact_words"} & set(one), one
            assert {k: one.get(k) for k in model} == model and one["actions"] == told, one
        store.update_delivery(  # announced with an alert that isn't kept: named to nobody
            SimpleNamespace(
                **delivery, delivered_severity="high", actions={**actions, "covered_by": 999999}
            )
        )
        assert "covered_by" not in call(r, "GET", f"/alerts/{aid}", headers=PAGE)[1]["actions"]
    finally:
        r.close()


class Asker:
    """Answers at once, as the model would: the plan, a line of station a, the answer in
    pieces."""

    def ask(self, question, history, emit, *, exports=None, stop=None) -> bool:
        emit("plan", {"terms": ["água"]})
        emit("sources", {"sources": [{"n": 1, "station": "a", "text": "Corte de água"}]})
        emit("text", {"text": "Water is cut "})
        emit("text", {"text": "tomorrow [1]."})
        emit("done", {"model": "m", "total_ms": 5})
        return True


def streamed(node: Running, headers: dict[str, str]) -> tuple[int, str, list]:
    """A question asked for Server-Sent Events: the status, the media type and the events."""
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    body = json.dumps({"question": "water?"})
    conn.request("POST", "/api/v1/ask", body, {**headers, "Accept": "text/event-stream"})
    resp = conn.getresponse()
    events = []
    for block in resp.read().decode().split("\n\n"):
        lines = [x for x in block.splitlines() if not x.startswith(":")]
        if lines:
            name = next(x[len("event: ") :] for x in lines if x.startswith("event: "))
            data = json.loads(next(x[len("data: ") :] for x in lines if x.startswith("data: ")))
            events.append((name, data))
    return resp.status, resp.getheader("Content-Type") or "", events


def test_the_page_asks_as_often_as_it_likes_and_a_token_three_times_a_minute(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The allowance of questions is a token's: the person at the page is held only to the few
    answered at once, as on the page's own route before."""
    hub = node.app.hub
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(hub, "asker", Asker())
    for _ in range(5):
        status, data, _ = call(node, "POST", "/ask", headers=PAGE, body={"question": "water?"})
        assert status == 200, data
    read = token(node)
    for _ in range(3):
        assert call(node, "POST", "/ask", read, body={"question": "water?"})[0] == 200
    status, data, _ = call(node, "POST", "/ask", read, body={"question": "water?"})
    assert (status, data["code"]) == (429, "slow_down"), data


def test_a_question_s_answer_comes_as_it_is_written_when_asked_so(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the page reads it: the words as the model writes them, then done; each event marked
    untrusted, and a line of a station the token isn't given left out, as the whole answer
    leaves it out."""
    hub = node.app.hub
    monkeypatch.setattr(hub, "ask_unavailable", lambda: None)
    monkeypatch.setattr(hub, "asker", Asker())
    status, kind, events = streamed(node, PAGE)
    assert status == 200 and kind == "text/event-stream", events
    assert [name for name, _ in events] == ["plan", "sources", "text", "text", "done"]
    assert (
        "".join(d["text"] for name, d in events if name == "text") == "Water is cut tomorrow [1]."
    )
    assert events[1][1]["sources"][0]["station"] == "a" and events[-1][1]["model"] == "m"
    assert all(d["untrusted"] is True for _, d in events)
    node.app.hub.exports = lambda: _only(classes=())  # as if no radio's words left here
    read = token(node)
    status, _, events = streamed(node, {"Authorization": f"Bearer {read}"})
    assert status == 200 and dict(events)["sources"]["sources"] == [], events
    status, whole, _ = call(node, "POST", "/ask", read, body={"question": "water?"})
    assert status == 200 and whole["sources"] == [], whole
