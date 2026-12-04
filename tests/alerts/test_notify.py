# SPDX-License-Identifier: Apache-2.0
"""Notifications through a program on this machine that took them over, or posted here."""

from __future__ import annotations

import http.client
import json
import queue
import threading
import time
from pathlib import Path

import pytest

from tests.support.alerts import FakeActions
from tests.support.elsewhere import ElsewhereConnection
from tests.support.feed import feed_server, open_stream
from tests.support.wait import wait_for
from wavescribe.alerts.actions import DIGEST, Notice
from wavescribe.alerts.notify import Late, Notifier, Unknown

ALERT = Notice("alert", 12, "critical", "water")


def page(alert_id: int) -> str:
    return f"http://localhost:8765/#/alert/{alert_id}"


def sent(q: queue.Queue, timeout: float = 5.0) -> dict:
    """The notify event the stream reading ``q`` would write next."""
    name, text, mark = q.get(timeout=timeout)
    assert (name, mark) == ("notify", None)
    return json.loads(text)


def notify_in_background(notifier: Notifier, **kwargs) -> tuple[threading.Thread, list]:
    got: list = []
    args = {
        "title": "CRITICAL · water · Radio A",
        "body": "Water is cut.",
        "sound": "valve-critical",
        "notice": ALERT,
        **kwargs,
    }

    def run() -> None:
        got.append(notifier.notify(args.pop("title"), args.pop("body"), **args))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, got


def test_without_a_claim_wavescribe_posts_it_as_before() -> None:
    actions = FakeActions()
    notifier = Notifier(actions, page_url=page)
    assert notifier.who == "server"
    by = notifier.notify("HIGH · water · A", "Water.", sound="wood-high", notice=ALERT)
    assert by == "server"
    assert actions.calls == [("notify", "HIGH · water · A", "Water.")]
    assert actions.sounds == ["wood-high"]


def test_a_claim_gets_the_event_and_its_answer_settles_it(caplog) -> None:
    actions = FakeActions()
    notifier, q = Notifier(actions, page_url=page), queue.Queue()
    notifier.claim(q)
    assert notifier.who == "app"
    t, got = notify_in_background(notifier)
    ev = sent(q)
    assert ev == {
        "type": "notify",
        "id": ev["id"],
        "kind": "alert",
        "alert_id": 12,
        "severity": "critical",
        "rule": "water",
        "title": "CRITICAL · water · Radio A",
        "body": "Water is cut.",
        "sound": "valve-critical",
        "page_url": "http://localhost:8765/#/alert/12",
    }
    assert len(ev["id"]) == 36
    with caplog.at_level("INFO", logger="wavescribe.alerts.notify"):
        assert notifier.answer(ev["id"], True) == "app"
        t.join(5)
    assert got == ["app"] and actions.calls == []  # shown by the app, never here too
    with pytest.raises(Late) as late:
        notifier.answer(ev["id"], True)
    assert late.value.by == "app"
    with pytest.raises(Unknown):
        notifier.answer("0b5f6a5e-0000-4000-8000-000000000000", True)


def test_a_notification_the_app_could_not_show_is_posted_here_at_once() -> None:
    actions = FakeActions()
    notifier, q = Notifier(actions, page_url=page, ack_s=30), queue.Queue()
    notifier.claim(q)
    t, got = notify_in_background(notifier)
    ev = sent(q)
    started = time.monotonic()
    assert notifier.answer(ev["id"], False, "notifications are off for the app") == "server"
    t.join(5)
    assert time.monotonic() - started < 5  # not after the wait
    assert got == ["server"] and actions.calls == [
        ("notify", "CRITICAL · water · Radio A", "Water is cut.")
    ]
    assert actions.sounds == ["valve-critical"]
    with pytest.raises(Late):
        notifier.answer(ev["id"], True)


def test_no_answer_in_time_and_it_is_posted_here_and_logged(caplog) -> None:
    actions = FakeActions()
    notifier, q = Notifier(actions, page_url=page, ack_s=0.2), queue.Queue()
    notifier.claim(q)
    with caplog.at_level("INFO", logger="wavescribe.alerts.notify"):
        assert notifier.notify("T", "B", sound="system", notice=ALERT) == "server"
    ev = sent(q)
    assert actions.calls == [("notify", "T", "B")] and actions.sounds == ["system"]
    assert "notify_fallback" in [r.getMessage() for r in caplog.records]
    with pytest.raises(Late) as late:  # the app's answer comes too late: it is told so
        notifier.answer(ev["id"], True)
    assert late.value.by == "server"


def test_the_default_wait_for_an_answer_is_ten_seconds() -> None:
    assert Notifier(FakeActions()).ack_s == 10.0


def test_the_newest_claim_wins_and_a_claim_ends_with_its_stream() -> None:
    actions = FakeActions()
    notifier, old, new = Notifier(actions, ack_s=5), queue.Queue(), queue.Queue()
    notifier.claim(old)
    notifier.claim(new)
    t, _ = notify_in_background(notifier)
    ev = sent(new)
    assert old.empty()
    notifier.answer(ev["id"], True)
    t.join(5)
    notifier.release(old)  # the older stream ends: the newer one still holds them
    assert notifier.who == "app"
    notifier.release(new)
    assert notifier.who == "server"
    assert notifier.notify("T", "B", notice=DIGEST) == "server"
    assert actions.calls == [("show", "T", "B")]


def test_one_queued_for_a_stream_that_ended_unsent_is_posted_at_once() -> None:
    actions = FakeActions()
    notifier, q = Notifier(actions, ack_s=30), queue.Queue()
    notifier.claim(q)
    t, got = notify_in_background(notifier)
    wait_for(lambda: not q.empty())
    notifier.release(q)  # the stream ended before it wrote the event out
    t.join(5)
    assert got == ["server"] and len(actions.calls) == 1


def test_stopping_posts_what_waits_for_an_answer(caplog) -> None:
    actions = FakeActions()
    notifier, q = Notifier(actions, ack_s=30), queue.Queue()
    notifier.claim(q)
    t, got = notify_in_background(notifier)
    ev = sent(q)
    notifier.close()
    assert len(actions.calls) == 1  # posted by close, before it returns
    t.join(5)
    assert got == ["server"] and len(actions.calls) == 1  # once
    with pytest.raises(Late):
        notifier.answer(ev["id"], True)
    assert notifier.notify("T", "B") == "server" and len(actions.calls) == 2


def test_the_event_names_only_the_sounds_the_app_knows() -> None:
    notifier = Notifier(FakeActions(), page_url=page)
    for sound, wire in (("Ping", "system"), (None, None), ("wood-high", "wood-high")):
        assert notifier.event("x", "T", "B", sound, Notice("test"))["sound"] == wire
    digest = notifier.event("x", "T", "B", None, DIGEST)
    assert (digest["kind"], digest["alert_id"], digest["page_url"]) == ("digest", None, None)


# -- over HTTP ---------------------------------------------------------------------------------


class NotifyStream:
    """A program on this machine holding the notifications: reads the events it is sent."""

    def __init__(
        self,
        server,
        headers=None,
        path="/feed/v1/events?events=alert,status,notify",
        *,
        elsewhere: bool = False,  # a program on another machine
    ):
        self.conn = (
            ElsewhereConnection(server, timeout=10)
            if elsewhere
            else http.client.HTTPConnection(*server.server_address, timeout=10)
        )
        self.conn.request("GET", path, headers={"X-Wavescribe": "1", **(headers or {})})
        self.resp = self.conn.getresponse()
        self.status = self.resp.status

    def next(self, kind: str = "notify") -> dict:
        name = None
        while True:
            line = self.resp.readline().decode()
            assert line, "the stream ended"
            line = line.rstrip("\n")
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: ") and name == kind:
                return json.loads(line[6:])

    def close(self) -> None:
        self.resp.close()  # the response holds the connection's socket
        self.conn.close()


def post(server, path: str, body=None, headers=None) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection(*server.server_address, timeout=15)
    h = {"X-Wavescribe": "1", "Content-Type": "application/json", **(headers or {})}
    conn.request("POST", path, json.dumps(body) if body is not None else None, h)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, raw


def test_a_program_here_claims_answers_and_the_server_falls_back(tmp_path: Path) -> None:
    server, hub, store = feed_server(tmp_path)
    actions = FakeActions()
    hub.notifier = Notifier(actions, page_url=page)
    try:
        stream = NotifyStream(server)
        assert stream.status == 200
        wait_for(lambda: hub.notifier.who == "app")
        t, got = notify_in_background(hub.notifier)
        ev = stream.next()
        assert ev["alert_id"] == 12 and ev["sound"] == "valve-critical"
        assert post(server, f"/api/notify/{ev['id']}/shown") == (204, b"")
        t.join(5)
        assert got == ["app"] and actions.calls == []
        status, raw = post(server, f"/api/notify/{ev['id']}/shown")
        assert status == 409 and json.loads(raw)["shown_by"] == "app"
        status, raw = post(server, "/api/notify/0b5f6a5e-0000-4000-8000-000000000000/shown")
        assert status == 404 and json.loads(raw)["code"] == "unknown"
        assert post(server, "/api/notify/not-an-id/shown")[0] == 404

        t, got = notify_in_background(hub.notifier)
        ev = stream.next()
        assert post(server, f"/api/notify/{ev['id']}/failed", {"why": "denied"})[0] == 204
        t.join(5)
        assert got == ["server"] and len(actions.calls) == 1  # posted here at once

        # The answers are this machine's, with the header, as every change is
        assert post(server, f"/api/notify/{ev['id']}/shown", headers={"X-Wavescribe": ""})[0] == 403
        proxied = {"X-Forwarded-For": "203.0.113.5"}
        assert post(server, f"/api/notify/{ev['id']}/shown", headers=proxied)[0] == 403

        stream.close()
        wait_for(lambda: hub.notifier.who == "server")  # the claim ends with its stream
    finally:
        server.shutdown()
        store.close()


def test_the_answers_and_the_hello_have_their_v1_routes(tmp_path: Path) -> None:
    server, hub, store = feed_server(tmp_path)
    actions = FakeActions()
    hub.notifier = Notifier(actions, page_url=page)
    answer = "/api/v1/notify/{}/{}"
    try:
        stream = NotifyStream(server)
        wait_for(lambda: hub.notifier.who == "app")
        t, got = notify_in_background(hub.notifier)
        ev = stream.next()
        status, raw = post(server, answer.format(ev["id"], "shown"))
        assert (status, json.loads(raw)) == (200, {"shown_by": "app"})
        t.join(5)
        assert got == ["app"] and actions.calls == []
        status, raw = post(server, answer.format(ev["id"], "shown"))
        assert (status, json.loads(raw)["code"], json.loads(raw)["shown_by"]) == (
            409,
            "late",
            "app",
        )
        status, raw = post(server, answer.format("0b5f6a5e-0000-4000-8000-000000000000", "shown"))
        assert (status, json.loads(raw)["code"]) == (404, "not_found")
        assert post(server, answer.format(ev["id"], "maybe"))[0] == 404  # no such answer

        t, got = notify_in_background(hub.notifier)
        ev = stream.next()
        status, raw = post(server, answer.format(ev["id"], "failed"), {"why": "denied"})
        assert (status, json.loads(raw)) == (200, {"shown_by": "server"})
        t.join(5)
        assert got == ["server"] and len(actions.calls) == 1  # posted here at once

        # This machine's, with the header, as taking the notifications over is
        for h in ({"X-Wavescribe": ""}, {"X-Forwarded-For": "203.0.113.5"}):
            status, raw = post(server, answer.format(ev["id"], "shown"), headers=h)
            assert (status, json.loads(raw)["code"]) == (403, "notify_here_only")
            status, raw = post(server, "/api/v1/notify/test", headers=h)
            assert (status, json.loads(raw)["code"]) == (403, "notify_here_only")

        conn = http.client.HTTPConnection(*server.server_address, timeout=15)
        conn.request("GET", "/api/v1/hello")  # no header, no token: a program polls it
        resp = conn.getresponse()
        hello = json.loads(resp.read())
        conn.close()
        assert resp.status == 200 and hello["app"] == "wavescribe" and hello["notifier"] == "app"
        assert "pid" in hello and "home" in hello  # this machine's own
        stream.close()
        hub.notifier = None  # a run that shows no notifications
        for path in ("/api/v1/notify/test", answer.format(ev["id"], "shown")):
            status, raw = post(server, path)
            assert (status, json.loads(raw)["code"]) == (409, "no_notifier")
    finally:
        server.shutdown()
        store.close()


def test_the_v1_hello_keeps_this_machines_own_from_another(tmp_path: Path) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    own = ("pid", "home", "notifier")
    try:
        status, here = node.call("GET", "/api/v1/hello", headers={})
        assert status == 200 and all(k in here for k in own)
        proxied = {"X-Forwarded-For": "203.0.113.5"}
        for status, hello in (
            node.call("GET", "/api/v1/hello", headers=proxied),
            node.call("GET", "/api/v1/hello", elsewhere=True),
        ):
            assert status == 200 and hello["app"] == "wavescribe"
            assert [k for k in own if k in hello] == [], hello
    finally:
        node.close()


def test_only_this_machine_with_the_header_may_claim(tmp_path: Path) -> None:
    server, hub, store = feed_server(tmp_path)
    hub.notifier = Notifier(FakeActions())
    try:
        path = "/feed/v1/events?events=alert,notify"
        resp, conn = open_stream(server, path)  # no header
        assert resp.status == 403 and json.loads(resp.read())["code"] == "notify_here_only"
        conn.close()
        proxied = {"X-Wavescribe": "1", "X-Forwarded-For": "203.0.113.5"}  # another machine's
        resp, conn = open_stream(server, path, proxied)
        assert resp.status in (401, 403)  # through a proxy: a token first, then never notify
        conn.close()
        assert hub.notifier.who == "server"
        # Without asking for notify, the stream is the feed as ever, with no header needed
        resp, conn = open_stream(server, "/feed/v1/events?events=alert")
        assert resp.status == 200
        conn.close()
        assert hub.notifier.who == "server"
    finally:
        server.shutdown()
        store.close()


def test_who_shows_notifications_is_in_hello_and_the_status_event(tmp_path: Path) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    try:
        assert node.call("GET", "/api/hello")[1]["notifier"] == "server"
        stream = NotifyStream(node.server)
        assert stream.next("status")["notifier"] == "app"
        assert node.call("GET", "/api/hello")[1]["notifier"] == "app"
        assert node.app.hub.status()["notifier"] == "app"
        # Another machine isn't told
        lan = node.call("GET", "/api/hello", headers={"X-Forwarded-For": "203.0.113.5"})[1]
        assert "notifier" not in lan
        assert "notifier" not in node.app.hub.for_lan("status", node.app.hub.status())
        stream.close()
        wait_for(lambda: node.call("GET", "/api/hello")[1]["notifier"] == "server")
    finally:
        node.close()


def test_a_test_notification_goes_to_the_program_too(tmp_path: Path) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    try:
        actions = FakeActions()
        node.app.notifier.actions = actions
        stream = NotifyStream(node.server)
        wait_for(lambda: node.app.notifier.who == "app")
        answer: list = []
        t = threading.Thread(target=lambda: answer.append(node.call("POST", "/api/v1/notify/test")))
        t.start()
        ev = stream.next()
        got = (ev["kind"], ev["sound"], ev["alert_id"], ev["page_url"])
        assert got == ("test", "valve-high", None, None)  # as a high alert sounds, by default
        assert node.call("POST", f"/api/notify/{ev['id']}/shown")[0] == 204
        t.join(15)
        assert answer == [(200, {"shown_by": "app"})] and actions.calls == []
        stream.close()
    finally:
        node.close()


def test_an_alert_shown_by_the_app_keeps_who_showed_it(tmp_path: Path) -> None:
    from tests.support.alerts import CONFIG, DE, EN, pack, settle, watched
    from tests.support.pipeline import result
    from wavescribe.alerts import Alerter, parse_alerts
    from wavescribe.digest.speech import Speech

    actions = FakeActions()
    notifier, q = Notifier(actions, page_url=page), queue.Queue()
    notifier.claim(q)
    delivery = {**CONFIG["delivery"], "sound": "wood"}
    config = parse_alerts({**CONFIG, "delivery": delivery}, None, pack(tmp_path))
    alerter = Alerter(config, actions=Speech(notifier), station_names={"a": "Rádio A"})
    seen = watched(alerter)
    alerter.attach(lambda text, src, targets, done: done({"en": EN, "de": DE}, "fake"))
    alerter.on_transcript(result("a", "Corte de água em Lisboa amanhã.", 1000.0))
    ev = sent(q)
    got = (ev["kind"], ev["severity"], ev["rule"], ev["sound"])
    assert got == ("alert", "high", "water", "wood-high")
    assert ev["title"] == "HIGH · water · Rádio A" and ev["body"] == EN
    notifier.answer(ev["id"], True)
    [alert] = settle(seen)
    assert alert["actions"]["shown_by"] == "app" and alert["status"] == "delivered"
    assert actions.calls == []  # never shown here as well
    alerter.close()


def test_the_page_gets_the_alert_sounds_on_this_machine_only(tmp_path: Path) -> None:
    from wavescribe.alerts import sound

    server, _, store = feed_server(tmp_path)
    try:
        for name in sound.NAMES:
            resp, conn = open_stream(server, f"/api/sounds/{name}.wav")  # no header needed
            body = resp.read()
            conn.close()
            assert resp.status == 200 and resp.getheader("Content-Type") == "audio/wav"
            assert body == sound.wav(name).read_bytes()
            assert resp.getheader("Cache-Control") == "public, max-age=31536000, immutable"
        for missing in ("system.wav", "valve-high.caf", "../sounds/valve-high.wav", "Glass.wav"):
            missing = f"/api/sounds/{missing}"
            resp, conn = open_stream(server, missing)
            assert resp.status == 404, missing
            conn.close()
        conn = ElsewhereConnection(server)  # another machine
        conn.request("GET", "/api/sounds/valve-high.wav")
        resp = conn.getresponse()
        assert resp.status == 403
        conn.close()
    finally:
        server.shutdown()
        store.close()


def test_a_status_stream_hears_at_once_who_shows_them(tmp_path: Path) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    try:
        watcher = NotifyStream(node.server, path="/feed/v1/events?events=status")
        assert watcher.next("status")["notifier"] == "server"
        started = time.monotonic()
        claimer = NotifyStream(node.server)
        assert watcher.next("status")["notifier"] == "app"
        claimer.close()
        assert watcher.next("status")["notifier"] == "server"
        assert time.monotonic() - started < 8  # each at once, not at the next 10 s status
        watcher.close()
    finally:
        node.close()


def test_claiming_and_letting_go_say_so_once_each() -> None:
    notifier, said = Notifier(FakeActions()), []
    notifier.on_change = lambda: said.append(notifier.who)
    first, second = queue.Queue(), queue.Queue()
    notifier.claim(first)
    notifier.claim(second)  # still a program's: nothing changed for the status
    notifier.release(first)
    notifier.release(second)
    assert said == ["app", "server"]


# -- turned off for the app ---------------------------------------------------------------------

REFUSED = {"X-Wavescribe-Notify": "refused"}


def test_turned_off_nothing_is_posted_or_played_until_the_stream_ends() -> None:
    from wavescribe.alerts.actions import NOBODY

    actions = FakeActions()
    notifier, said, q = Notifier(actions), [], queue.Queue()
    notifier.on_change = lambda: said.append(notifier.who)
    notifier.refuse(q)
    assert notifier.who == "none"
    assert notifier.notify("T", "B", sound="valve-critical", notice=ALERT) == NOBODY
    assert notifier.notify("T", "B", notice=DIGEST) == NOBODY
    assert actions.calls == [] and actions.sounds == [] and q.empty()
    notifier.release(q)  # the app's stream closed: Wavescribe posts them again
    assert notifier.notify("T", "B", sound="valve-high", notice=ALERT) == "server"
    assert actions.calls == [("notify", "T", "B")] and actions.sounds == ["valve-high"]
    assert said == ["none", "server"]


def test_a_claim_goes_over_a_refusal() -> None:
    actions = FakeActions()
    notifier, refused, claimed = Notifier(actions, ack_s=5), queue.Queue(), queue.Queue()
    notifier.refuse(refused)
    notifier.claim(claimed)
    assert notifier.who == "app"
    t, got = notify_in_background(notifier)
    ev = sent(claimed)
    notifier.answer(ev["id"], True)
    t.join(5)
    assert got == ["app"] and actions.calls == []
    notifier.release(claimed)  # the refusal is still open: nobody again, not Wavescribe
    assert notifier.who == "none"
    assert notifier.notify("T", "B", notice=ALERT) == "nobody" and actions.calls == []


def test_a_voice_never_waits_for_the_app_to_answer_a_notification(tmp_path: Path) -> None:
    from tests.support.alerts import CONFIG, DE, EN, latest, pack, settle, watched
    from tests.support.pipeline import result
    from wavescribe.alerts import Alerter, parse_alerts
    from wavescribe.digest.speech import Speech

    actions = FakeActions()
    notifier, q = Notifier(actions, page_url=page, ack_s=30), queue.Queue()
    notifier.claim(q)
    spoken = {**CONFIG["actions"], "high": ["notify", "speak:de", "log"]}
    alerter = Alerter(
        parse_alerts({**CONFIG, "actions": spoken}, None, pack(tmp_path)),
        actions=Speech(notifier),
        station_names={"a": "Rádio A"},
    )
    seen = watched(alerter)
    alerter.attach(lambda text, src, targets, done: done({"en": EN, "de": DE}, "fake"))
    alerter.on_transcript(result("a", "Corte de água em Lisboa amanhã.", 1000.0))
    ev = sent(q)  # the app has it, and hasn't answered yet
    wait_for(lambda: any(c[0] == "speak" for c in actions.calls))  # spoken meanwhile
    assert latest(seen)["status"] == "pending"  # judged once it is settled
    notifier.answer(ev["id"], True)
    [alert] = settle(seen)
    assert [(a, alert["actions"][a]) for a in ("notify", "speak:de", "log")] == [
        ("notify", "ok"),
        ("speak:de", "ok"),
        ("log", "ok"),
    ]
    assert list(alert["actions"]).index("notify") < list(alert["actions"]).index("speak:de")
    assert alert["actions"]["shown_by"] == "app" and alert["status"] == "delivered"
    alerter.close()


def test_an_alert_nobody_showed_keeps_why_and_its_other_actions_run(tmp_path: Path) -> None:
    from tests.support.alerts import CONFIG, DE, EN, pack, settle, watched
    from tests.support.pipeline import result
    from wavescribe.alerts import Alerter, parse_alerts
    from wavescribe.alerts.actions import TURNED_OFF
    from wavescribe.digest.speech import Speech

    actions = FakeActions()
    notifier = Notifier(actions, page_url=page)
    notifier.refuse(queue.Queue())
    alerter = Alerter(
        parse_alerts(CONFIG, None, pack(tmp_path)),
        actions=Speech(notifier),
        station_names={"a": "Rádio A"},
    )
    seen = watched(alerter)
    alerter.attach(lambda text, src, targets, done: done({"en": EN, "de": DE}, "fake"))
    alerter.on_transcript(result("a", "Corte de água em Lisboa amanhã.", 1000.0))
    [alert] = settle(seen)
    assert alert["actions"]["shown_by"] == "nobody"
    assert alert["actions"]["notify"] == f"not shown: {TURNED_OFF}"
    assert alert["actions"]["log"] == "ok"  # recorded as before
    assert actions.calls == [] and actions.sounds == []  # no notification, no sound
    # The person's choice, not a failure: judged by the rest, and not tried again as unreached.
    assert alert["status"] == "logged"  # not "failed", so not tried again as unreached
    alerter.close()


def test_a_stream_here_says_turned_off_and_closing_it_brings_wavescribe_back(
    tmp_path: Path,
) -> None:
    from tests.support.app import Running, make_app

    node = Running(make_app(tmp_path))
    try:
        actions = FakeActions()
        node.app.notifier.actions = actions
        off = NotifyStream(node.server, REFUSED, path="/feed/v1/events?events=status")
        assert off.status == 200
        assert off.next("status")["notifier"] == "none"
        assert node.call("GET", "/api/hello")[1]["notifier"] == "none"
        assert node.call("GET", "/api/manage/status")[1]["notifier"] == "none"  # Health says so
        status, body = node.call("POST", "/api/v1/notify/test")
        assert status == 200
        assert body == {
            "shown_by": "nobody",
            "why": "Notifications are turned off for Wavescribe in System Settings",
        }
        assert actions.calls == []  # nothing posted another way
        off.close()
        wait_for(lambda: node.app.notifier.who == "server")
        assert node.call("GET", "/api/manage/status")[1]["notifier"] == "server"
        assert node.call("POST", "/api/v1/notify/test")[1] == {"shown_by": "server"}
        assert len(actions.calls) == 1
    finally:
        node.close()


def test_a_refusal_with_its_claim_is_a_refusal(tmp_path: Path) -> None:
    """The app's own stream asks for notify and says they are turned off: it holds nothing."""
    server, hub, store = feed_server(tmp_path)
    hub.notifier = Notifier(FakeActions())
    try:
        stream = NotifyStream(server, REFUSED)
        assert stream.status == 200
        wait_for(lambda: hub.notifier.who == "none")
        stream.close()
        wait_for(lambda: hub.notifier.who == "server")
    finally:
        server.shutdown()
        store.close()


def test_a_refusal_from_elsewhere_or_without_the_header_is_ignored(tmp_path: Path) -> None:

    server, hub, store = feed_server(tmp_path)
    hub.notifier = Notifier(FakeActions())
    try:
        bare = {"X-Wavescribe": "", **REFUSED}  # this machine, but not the header
        stream = NotifyStream(server, bare, path="/feed/v1/events?events=status")
        assert stream.status == 200
        stream.next("status")
        assert hub.notifier.who == "server"
        stream.close()
        stream = NotifyStream(server, REFUSED, "/feed/v1/events?events=status", elsewhere=True)
        assert stream.status == 200  # the LAN reads the feed: the stream itself is let in
        stream.next("status")
        assert hub.notifier.who == "server"
        stream.close()
    finally:
        server.shutdown()
        store.close()


def test_alerts_test_is_shown_the_way_the_wavescribe_running_here_shows_alerts(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """``wavescribe alerts test`` goes through the Wavescribe running here, so it is shown as a
    real alert is (by the app while it holds them, by nobody while they are turned off), and
    posts it itself only when none answers."""
    from tests.helpers import free_port
    from tests.support.app import Running, make_app
    from wavescribe.cli import main

    mine = FakeActions()  # what the command would post with itself
    monkeypatch.setattr("wavescribe.alerts.actions.platform_actions", lambda: mine)
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")  # no alert config: no voices to speak
    node = Running(make_app(tmp_path))
    try:
        served = FakeActions()
        node.app.notifier.actions = served
        monkeypatch.setattr("wavescribe.agent.home_cli.own_url", lambda: node.url)
        assert main(["alerts", "test"]) == 0
        assert "through the Wavescribe running here" in capsys.readouterr().out
        assert len(served.calls) == 1 and mine.calls == []  # one notification: the server's
        off = NotifyStream(node.server, REFUSED, path="/feed/v1/events?events=status")
        try:
            wait_for(lambda: node.app.notifier.who == "none")
            assert main(["alerts", "test"]) == 0
            said = capsys.readouterr().out
            assert said.startswith("no notification: Notifications are turned off for Wavescribe")
            assert len(served.calls) == 1 and mine.calls == []  # nobody posted it another way
        finally:
            off.close()
    finally:
        node.close()
    nobody = f"http://127.0.0.1:{free_port()}"
    monkeypatch.setattr("wavescribe.agent.home_cli.own_url", lambda: nobody)
    assert main(["alerts", "test"]) == 0  # none answers here: posted by the command, as before
    assert "notification sent (check the top right" in capsys.readouterr().out
    assert [c[0] for c in mine.calls] == ["notify"]


def test_alerts_test_says_when_a_notification_could_only_be_written_to_the_log(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Where nothing can show a notification (no ``osascript``: ``LogOnlyActions``), the test
    route and ``wavescribe alerts test`` say it was only written to the log, through a running
    Wavescribe and without one."""
    from tests.helpers import free_port
    from tests.support.app import Running, make_app
    from wavescribe.alerts.actions import LOGGED_ONLY, LogOnlyActions
    from wavescribe.cli import main

    monkeypatch.setattr("wavescribe.alerts.actions.platform_actions", LogOnlyActions)
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    node = Running(make_app(tmp_path))
    try:
        node.app.notifier.actions = LogOnlyActions()
        status, body = node.call("POST", "/api/v1/notify/test")
        assert status == 200
        assert body == {"shown_by": "server", "logged_only": True, "why": LOGGED_ONLY}
        monkeypatch.setattr("wavescribe.agent.home_cli.own_url", lambda: node.url)
        assert main(["alerts", "test"]) == 0
        assert capsys.readouterr().out.startswith(f"no notification on screen: {LOGGED_ONLY}")
    finally:
        node.close()
    nobody = f"http://127.0.0.1:{free_port()}"
    monkeypatch.setattr("wavescribe.agent.home_cli.own_url", lambda: nobody)
    assert main(["alerts", "test"]) == 0  # none running: the command's own actions only log
    said = capsys.readouterr().out
    assert said.startswith(f"no notification on screen: {LOGGED_ONLY}")
    # No speech here either: each voice says so, and the test still ends well
    assert "can't speak with" in said and "no text-to-speech on this platform" in said
