# SPDX-License-Identifier: Apache-2.0
"""A token given digital radio but not private radio: each way it could reach what private radio
said, or where it is, gives it nothing of private radio. Digital radio comes after private radio
in the list of kinds, but for keeping and showing private radio is the stricter
(``bandplan.stricter_kind``): a remote station the person set private stays private whatever its
sender says, a line its sender says is private stays so on a station classed digital, a watch
reaching private spectrum is refused, and a range reaching private radio is taken as private
radio's, so the log leaves its edges out. A remote station's line is withheld from it the same
way everywhere it could leave: the API's live events, the feed's, a push to another machine and
a webhook's alert quote. The rows are kept in ``given_not_private.txt``, chosen by hand and
never regenerated (tests/support/matrix.py)."""

from __future__ import annotations

import itertools
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pytest

from tests.support import matrix
from tests.support.app import BASE, Running, make_app
from tests.support.feed import FeedStream, push_as
from tests.support.kept import alert_on, heard, kept
from tests.support.outputs import Recorder
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.events import alert_event, to_json
from wavescribe.radio import bandplan, confirmations
from wavescribe.radio.marks import Mark
from wavescribe.radio.watch import plan_window
from wavescribe.store import Store

ROWS = Path(__file__).with_name("given_not_private.txt")
WINDOW = [379.0, 381.0]  # under the European plan: private radio below 380 MHz, digital above
SYNC = itertools.count()
EVENTS = "/api/v1/events?events=utterance"
FEED = "/feed/v1/events?events=utterance"
# Where what is heard is sent: a webhook of alerts (the low ones too) and a push of every line
# to another Wavescribe.
HOOK = {"id": "hook", "name": "Hook", "url": "http://hook.test/in", "min_severity": "low"}
PUSH = {"id": "central", "name": "Central", "url": "http://central.test/feed/v1/ingest"}
OUTPUTS = [{**HOOK, "events": ["alert"]}, {**PUSH, "events": ["utterance"]}]
HOMES = itertools.count()
# Digital radio let out and private radio's words kept a few days, each as the person confirmed
# it on the page.
CONFIRMED = {"at": 1.0, "by": "page"}
RADIO = {
    "region": "cept",
    "confirmed": {
        "version": confirmations.VERSION,
        "digital": {"send_out": CONFIRMED},
        "private": {"keep_more": CONFIRMED},
    },
    "policy": {"digital": {"export": True}, "private": {"text_days": 3}},
}


def older(sid: str, **more: str) -> dict:
    """A station another machine pushes to, as a version that didn't keep which token made it
    wrote it: any push token's events reach it, never with the class they give it."""
    name = f"{sid.upper()} (north)"
    return {"id": f"north-{sid}", "name": name, "remote": "push", "remote_station": sid, **more}


class Home(Running):
    """A running home, and what it sends out (``sent``: the requests its outputs made)."""

    def __init__(
        self, tmp_path: Path, store: Store | None = None, more: Iterable[dict] = ()
    ) -> None:
        """A home under the European plan with three stations another machine pushes to: one
        the person set private, one not, both classed digital by their sender, and one of
        broadcast radio; digital radio let out and private radio's words kept here a few days,
        each confirmed, from the start; a webhook and a push (``OUTPUTS``). ``store``: one
        written before, else a new one; ``more``: other stations."""
        remote = [older("set", privacy="private"), older("said"), older("open"), *more]
        stations = {**BASE, "station": [*BASE["station"], *remote]}
        said = {"north-set": "digital", "north-said": "digital"}
        page = {"radio": RADIO, "remote_privacy": said, "output": OUTPUTS}
        self.sent = Recorder()
        name = f"node{next(HOMES)}"
        super().__init__(
            make_app(tmp_path, name, stations=stations, page=page, transport=self.sent, store=store)
        )

    def to(self, output: dict) -> list[str]:
        """What it sent to ``output``, each request's body as text."""
        return [body.decode() for url, body, _ in self.sent.requests if url == output["url"]]


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Home]:
    r = Home(tmp_path)
    try:
        yield r
    finally:
        r.close()


def given(r: Running, scope: str = "read") -> str:
    """A token given digital radio, not private: what may leave, read from elsewhere."""
    classes = r.app.hub.exports().classes
    assert "digital" in classes and "private" not in classes
    return token(r, scope)


def pushed(r: Running, sid: str, says: str | None, *texts: str) -> dict:
    """``texts`` pushed, one line each, for station ``sid`` of machine north, its sender saying
    ``says`` (None: no kind), then a line of broadcast radio, which is returned: where what
    was pushed has been taken."""
    lines, sync = [heard(sid, text) for text in texts], heard("open", f"sync {next(SYNC)}")
    for line in lines:
        if says is not None:
            line["station"]["privacy"] = says
    status, out = push_as(r, {"token": token(r, "push")}, "north", *lines, sync)
    assert (status, out["accepted"]) == (200, len(texts) + 1), out
    return sync


def live(r: Running, tok: str, sid: str, says: str | None, text: str, path: str = EVENTS) -> bool:
    """Whether ``tok`` reads ``text`` live on stream ``path`` (the API's events, or the feed's)
    as it is pushed for station ``sid`` of machine north, its sender saying ``says``."""
    stream = FeedStream(r.server, {"Authorization": f"Bearer {tok}"}, path)
    try:
        assert stream.status == 200
        sync = pushed(r, sid, says, text)
        seen = []
        while (got := stream.next()[1]["text"]) != sync["text"]:
            seen.append(got)
        return text in seen
    finally:
        stream.conn.close()


def sent_on(r: Home, sid: str, says: str | None, text: str) -> bool:
    """Whether ``text``, pushed for station ``sid`` of machine north, is sent on to another
    Wavescribe: the broadcast line pushed after it marks where the sending has caught up."""
    sync = pushed(r, sid, says, text)
    wait_for(lambda: any(sync["text"] in body for body in r.to(PUSH)), what="the sync line sent")
    return any(text in body for body in r.to(PUSH))


def quoted(tmp_path: Path, sid: str, says: str | None, words: str) -> str:
    """What a webhook is told of an alert on ``words``, pushed for station ``sid`` of machine
    north to a home of its own, so the alert is a new one: its words quoted, the alert without
    them, or nothing (an alert heard only on radio whose alerts stay here)."""
    r = Home(tmp_path)
    try:
        delivered, announce = threading.Event(), r.app.alerter.on_delivered
        assert announce is not None

        def announced(*args: object) -> None:
            announce(*args)
            delivered.set()

        r.app.alerter.on_delivered = announced
        pushed(r, sid, says, f"{words}: corte de água")
        assert delivered.wait(10), "the alert was announced"
        status = r.app.outputs_view
        wait_for(lambda: status()["outputs"][0]["status"]["alerts_waiting"] == 0, what="sent")
        alerts = r.to(HOOK)
        if not alerts:
            return "nothing sent"
        return "words quoted" if any(words in body for body in alerts) else "words withheld"
    finally:
        r.close()


def test_a_remote_station_set_private_stays_so_when_said_digital(home: Home) -> None:
    """The person set it private; its sender says digital: its words stay private radio's."""
    assert not live(home, given(home), "set", "digital", "lantern by the gate")
    assert home.app.config.get("north-set").privacy == "private"
    assert [u["privacy"] for u in home.app.store.recent("north-set")] == ["private"]


def test_a_line_said_private_on_a_digital_station_stays_private(home: Home) -> None:
    """A sender that didn't make the station says private for its line: the line keeps the
    stricter kind, though the station is classed digital."""
    assert not live(home, given(home), "said", "private", "the blue tent")
    assert home.app.config.get("north-said").privacy == "digital"
    assert [u["privacy"] for u in home.app.store.recent("north-said")] == ["private"]


def test_a_watch_reaching_private_spectrum_is_refused_digital_only(home: Home) -> None:
    """A watch from 379 to 381 MHz reaches private radio below 380 under the European plan:
    a token given digital radio but not private may not make it, and the watch is of private
    radio, whichever of its channels is the strictest."""
    body = {"id": "w", "name": "W", "watch": WINDOW, "mode": "nfm", "language": "auto"}
    status, out = call(home, "POST", "/stations", given(home, "control"), body)[:2]
    assert (status, out.get("code")) == (403, "not_given"), out
    window, _, _ = plan_window(WINDOW, "cept", rate=2_400_000, mode="nfm")
    assert bandplan.privacy_of(window.strictest_in("cept"), "cept") == "private"


def ways(r: Home, tmp_path: Path) -> dict[str, Callable[[], str]]:
    """Each way, and what the token given digital radio but not private gets by it, or what
    leaves by it where digital radio is let out and private radio isn't."""
    tok, control = given(r), given(r, "control")

    def kept_line(kind: str, words: str) -> Callable[[], str]:
        def run() -> str:
            kept(r.app.store, "a", words, kind)
            got = {u["text"] for u in call(r, "GET", "/utterances", tok)[1]["utterances"]}
            return "line shown" if words in got else "line withheld"

        return run

    def remote(sid: str, says: str | None, words: str, path: str = EVENTS) -> Callable[[], str]:
        return lambda: "line shown" if live(r, tok, sid, says, words, path) else "line withheld"

    def push(sid: str, says: str | None, words: str) -> Callable[[], str]:
        return lambda: "line sent" if sent_on(r, sid, says, words) else "line withheld"

    def hook(sid: str, says: str | None, words: str) -> Callable[[], str]:
        return lambda: quoted(tmp_path, sid, says, words)

    def watch(lo: float, hi: float) -> Callable[[], str]:
        def run() -> str:
            body = {"id": f"w{lo:g}", "name": f"W {lo:g}", "watch": [lo, hi], "mode": "nfm"}
            status, out = call(r, "POST", "/stations", control, {**body, "language": "auto"})[:2]
            return "made" if status == 200 else f"refused {out.get('code')}"

        return run

    def moment(mhz: float) -> Callable[[], str]:
        def run() -> str:
            # held as private radio though its place is broadcast radio, given to every token
            hz = round(mhz * 1e6)
            band = bandplan.lookup(hz, "cept")
            find = Mark(77, hz, "am", 9_000, "private", band.id if band else None, 0, 0, 20)
            r.app.marks.marks.marks[find.id] = find
            status, out = call(r, "POST", "/radio/moment", control, {"mhz": mhz})[:2]
            return "told" if status == 200 else f"refused {out.get('code')}"

        return run

    def taken(lo: float, hi: float) -> Callable[[], str]:
        def run() -> str:
            # The kind a range is taken as, by which the log writes its edges or not: only where
            # that kind's words are kept (``logged_range``), private radio's by default never.
            return f"taken as {bandplan.strictest_over(lo * 1e6, hi * 1e6, 'cept')[0]} radio"

        return run

    return {
        "station  a line kept as private radio": kept_line("private", "an orange kite"),
        "remote   set private, its sender says digital": remote("set", "digital", "a red bucket"),
        "remote   classed digital, its sender says private": remote("said", "private", "a mast"),
        "remote   classed digital, its sender says nothing": remote("said", None, "a green door"),
        "feed     set private, its sender says digital": remote("set", "digital", "a jug", FEED),
        "feed     classed digital, its sender says private": remote(
            "said", "private", "a hut", FEED
        ),
        "feed     classed digital, its sender says nothing": remote("said", None, "a cart", FEED),
        "push     set private, its sender says digital": push("set", "digital", "a gull"),
        "push     classed digital, its sender says private": push("said", "private", "a pier"),
        "push     classed digital, its sender says nothing": push("said", None, "a sail"),
        "webhook  set private, its sender says digital": hook("set", "digital", "the well"),
        "webhook  classed digital, its sender says private": hook("said", "private", "the mill"),
        "webhook  classed digital, its sender says nothing": hook("said", None, "the barn"),
        "watch    379-381 MHz, private below 380": watch(379.0, 381.0),
        "range    379-381 MHz": taken(379.0, 381.0),
        "range    390-392 MHz": taken(390.0, 392.0),
        "moment   a find held private at a broadcast place": moment(9.65),
    }


def test_each_way_gives_a_digital_only_token_nothing_private(home: Home, tmp_path: Path) -> None:
    got = [f"{way:50} {run()}" for way, run in ways(home, tmp_path).items()]
    assert matrix.chosen(ROWS, got) == []


def everywhere(r: Running, tok: str, words: Iterable[str]) -> str:
    """All that ``tok`` is given of what was kept: the lines, a search for each of ``words``,
    the feed's lines, and the alerts, here and in the feed."""
    auth = {"Authorization": f"Bearer {tok}"}
    got = [call(r, "GET", "/utterances?since=0", tok)[1], call(r, "GET", "/alerts", tok)[1]]
    for word in words:
        got.append(call(r, "GET", f"/search?q={word.split()[-1]}", tok)[1])
    for path in ("/feed/v1/utterances?since=0", "/feed/v1/alerts"):
        got.append(r.call("GET", path, headers=auth)[1])
    return json.dumps(got)


# What an earlier version kept, by station: the words, and the kind they were kept as. Each
# station's kind is stricter now, but north-open's: north-set was set private, north-floor's
# kind rose to amateur radio's (as a floor raised or a region change makes it), and north-said
# is classed digital, so what was kept of it as digital radio's may be what its sender said was
# private.
KEPT = {
    "north-set": ("a red bucket", "digital"),
    "north-said": ("the blue tent", "digital"),
    "north-floor": ("a grey kettle", "broadcast"),
    "north-open": ("a yellow boat", "broadcast"),
}
AGO = 10 * 86400  # older than private and amateur radio keep words here


def test_a_change_of_kind_never_deletes_what_was_kept(tmp_path: Path) -> None:
    """A store an earlier version kept (``KEPT``), ten days old, each line with its alert, and
    an alert on north-said's words still waiting for the webhook. Started again with each
    station's kind now, and pruned, every line and every alert's words are still there with
    the kind they were kept as. What may leave is judged as it is read: only north-open's words
    reach a token given digital radio, the feed, the webhook or a push; north-said's alert reads
    as private radio's, as its line does, so it stays here, the one that waited too."""
    path = tmp_path / "kept.db"
    store = Store(path)
    raised = {
        sid: alert_on(store, sid, f"{w}: corte de água", kept(store, sid, w, ago=AGO), [], AGO)
        for sid, (w, _) in KEPT.items()
    }
    said = raised["north-said"].payload()
    waiting = alert_event(said, {}, {"name": "home"}, text=KEPT["north-said"][0])
    store.outbox_add("hook", "d" * 32, to_json(waiting), time.time(), privacy=["digital"])
    store.close()
    with sqlite3.connect(path) as db:
        for sid, (_, kind) in KEPT.items():
            db.execute("UPDATE segments SET privacy = ? WHERE station_id = ?", (kind, sid))
            db.execute("UPDATE alerts SET privacy = ? WHERE stations = ?", (kind, sid))
        # An earlier version kept them: it opened the store last (it notes no start of its own).
        db.execute("UPDATE meta SET value = '0.1.0a2' WHERE key = 'written_by'")
        before = db.execute("SELECT station_id, privacy FROM segments ORDER BY id").fetchall()
        assert len(before) == len(KEPT)

    again = Store(path)
    r = Home(tmp_path, again, more=[older("floor", privacy="amateur")])
    try:
        assert r.app.config.get("north-floor").privacy == "amateur"
        again.prune_short_lived()
        again.prune_outbox()
        with sqlite3.connect(path) as db:
            after = db.execute("SELECT station_id, privacy FROM segments ORDER BY id").fetchall()
            quotes = [q for (q,) in db.execute("SELECT quote FROM alerts ORDER BY id")]
        assert after == before
        assert quotes == [f"{words}: corte de água" for words, _ in KEPT.values()]
        seen = everywhere(r, given(r), [words for words, _ in KEPT.values()])
        sync = pushed(r, "open", None, "a line to catch up to")
        wait_for(lambda: any(sync["text"] in b for b in r.to(PUSH)), what="the push caught up")
        wait_for(lambda: not again.outbox(), what="the alert that waited let go")
        tok = given(r)
        auth = {"Authorization": f"Bearer {tok}"}
        alerts = [
            call(r, "GET", "/alerts", tok)[1],
            r.call("GET", "/feed/v1/alerts", headers=auth)[1],
        ]
        out = seen + json.dumps(r.to(HOOK) + r.to(PUSH))
        assert r.to(HOOK) == []
        assert "north-said" not in json.dumps(alerts)
    finally:
        r.close()
    assert "a yellow boat" in out
    for words in ("a red bucket", "the blue tent", "a grey kettle"):
        assert words not in out, words
