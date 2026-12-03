# SPDX-License-Identifier: Apache-2.0
"""What another machine sends, pushed or followed: checked before anything is kept."""

import dataclasses
import email.utils
import io
import json
import math
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.pipeline.test_pipeline import station
from tests.support.wait import wait_for
from wavescribe import httpclient
from wavescribe.events import iso, to_json, utterance_event
from wavescribe.remote import (
    MAX_EVENT_BYTES,
    BadEvent,
    RemoteFollower,
    read_utterance,
    sse_events,
    to_result,
)

NOW = 1_795_010_600.0
EVENT = {
    "type": "utterance",
    "version": 1,
    "id": 4182,
    "node": {"name": "kitchen-mac", "url": "http://kitchen-mac.local:8766"},
    "station": {"id": "tsf", "name": "TSF", "language": "pt-PT"},
    "time": "2026-11-26T14:03:12Z",
    "t_start": NOW - 8,
    "duration": 6.2,
    "language": "pt-PT",
    "text": "A circulação na ponte está cortada.",
    "translations": {"en": "Traffic on the bridge is closed."},
    "flags": ["lang:es"],
    "rules": ["roads"],
}


def test_an_event_from_another_machine_becomes_a_result_here() -> None:
    heard = read_utterance(EVENT, now=NOW)
    assert (heard.station_id, heard.station_name, heard.station_language) == (
        "tsf",
        "TSF",
        "pt-PT",
    )
    result = to_result(heard, station("north-tsf"))
    assert result.station.id == "north-tsf" and result.utterance.seq == 4182
    assert (result.utterance.t_start, result.utterance.t_end) == (NOW - 8, NOW - 8 + 6.2)
    assert result.transcript.text == EVENT["text"] and result.transcript.language == "pt-PT"
    assert result.transcript.model == "remote:kitchen-mac"
    assert result.translations == EVENT["translations"] and result.flags == ("lang:es",)

    # What a sender may leave out: the time is when it arrived, the language the station's.
    bare = {"type": "utterance", "station": {"id": "tsf"}, "text": "Olá"}
    result = to_result(read_utterance(bare, now=NOW), station("north-tsf", language="pt-BR"))
    assert result.utterance.t_start == result.utterance.t_end == NOW
    assert result.transcript.language == "pt-BR" and result.transcript.model == "remote:remote"
    week_old = {**EVENT, "t_start": NOW - 6 * 86400}  # catching up after days away
    assert read_utterance(week_old, now=NOW).t_start == NOW - 6 * 86400


@pytest.mark.parametrize("ahead_s", [0.5, 59, 9 * 60, 10 * 60])
def test_a_time_from_a_clock_that_runs_fast_is_stored_as_the_arrival_time(ahead_s: float) -> None:
    """Offline for weeks, machines' clocks drift: the text is kept, its time is ours."""
    heard = read_utterance({**EVENT, "t_start": NOW + ahead_s}, now=NOW)
    assert heard.t_start == NOW
    result = to_result(heard, station("north-tsf"))
    assert (result.utterance.t_start, result.utterance.t_end) == (NOW, NOW + 6.2)


def test_the_privacy_class_travels_with_the_text() -> None:
    ours = dataclasses.replace(station("north-2m"), remote="push", privacy="utility")
    sent = utterance_event(
        {"id": 3, "station": "2m", "t_start": NOW, "text": "CQ CQ"},
        {"2m": dataclasses.replace(station("2m"), privacy="amateur")},
        {"name": "north", "url": None},
    )
    assert sent["station"]["privacy"] == "amateur"
    heard = read_utterance(sent, now=NOW)
    assert heard.privacy == "amateur" and to_result(heard, ours).station.privacy == "amateur"
    # A sender that doesn't say leaves the station as it is here.
    assert read_utterance(EVENT, now=NOW).privacy is None
    assert to_result(read_utterance(EVENT, now=NOW), ours).station.privacy == "utility"
    # A class from a later version is one this version has no rules for: nothing is kept.
    newer = {**EVENT, "station": {"id": "tsf", "privacy": "maritime"}}
    assert read_utterance(newer, now=NOW).privacy == "private"


def test_a_class_set_in_the_config_is_the_least_strict_a_followed_station_gets(tmp_path) -> None:
    from wavescribe.config import ConfigError, parse_stations
    from wavescribe.settings import effective_config

    far = {"id": "far", "language": "pt-PT", "remote": "http://n.test:8", "remote_station": "tsf"}
    config = parse_stations({"station": [{**far, "privacy": "amateur"}]}, tmp_path / "s.toml")
    ours = config.get("far")
    assert (ours.privacy, ours.privacy_set) == ("amateur", "amateur")

    def sent(cls: str) -> object:
        return read_utterance({**EVENT, "station": {"id": "tsf", "privacy": cls}}, now=NOW)

    assert to_result(sent("broadcast"), ours).station.privacy == "amateur"
    assert to_result(sent("private"), ours).station.privacy == "private"
    # The same after a restart, from the class the sender gave last (kept in ui.toml).
    for said, held in (("broadcast", "amateur"), ("utility", "utility")):
        again, errors = effective_config(config, {"remote_privacy": {"far": said}})
        assert again.get("far").privacy == held and not errors
    stream = {"id": "s", "language": "pt-PT", "stream": "http://s.test/a", "privacy": "private"}
    for bad in ({**far, "privacy": "secret"}, stream):
        with pytest.raises(ConfigError, match="'privacy' is for remote stations"):
            parse_stations({"station": [bad]}, tmp_path / "s.toml")


BAD = [
    ("t_start", math.inf),
    ("t_start", -math.inf),
    ("t_start", math.nan),
    ("t_start", 1e18),
    ("t_start", 10**400),
    ("t_start", -1.0),
    ("t_start", 0),
    ("t_start", NOW - 30 * 86400),
    ("t_start", NOW + 11 * 60),
    ("t_start", NOW + 3600),
    ("t_start", str(NOW)),
    ("t_start", True),
    ("t_start", [NOW]),
    ("duration", math.inf),
    ("duration", math.nan),
    ("duration", -0.5),
    ("duration", 1e18),
    ("duration", 601),
    ("duration", "6.2"),
    ("duration", False),
    ("duration", {}),
    ("text", "a" * 4001),
    ("text", 7),
    ("text", ["a"]),
    ("text", {"pt": "a"}),
    ("text", ""),
    ("text", None),
    ("text", "half a pair \ud83d"),
    ("language", "x" * 36),
    ("language", "not a tag"),
    ("language", "pt\n"),
    ("language", 5),
    ("id", -1),
    ("id", 2**63),
    ("id", 1.5),
    ("id", "4182"),
    ("id", True),
    ("station", None),
    ("station", "tsf"),
    ("station", ["tsf"]),
    ("station", {}),
    ("station", {"id": ""}),
    ("station", {"id": 5}),
    ("station", {"id": "x" * 200}),
    ("station", {"id": "tsf", "name": "n" * 500}),
    ("station", {"id": "tsf", "name": 5}),
    ("station", {"id": "tsf", "language": "português"}),
    ("station", {"id": "tsf", "privacy": 5}),
    ("station", {"id": "tsf", "privacy": ["amateur"]}),
    ("station", {"id": "tsf", "name": "\udcff"}),
    ("node", "kitchen"),
    ("node", ["kitchen"]),
    ("node", {"name": 5}),
    ("node", {"name": "n" * 500}),
    ("translations", "en"),
    ("translations", ["en"]),
    ("translations", {"en": 5}),
    ("translations", {"not a tag": "x"}),
    ("translations", {"en": "a" * 4001}),
    ("translations", {f"x{i:02}": "a" for i in range(40)}),
    ("flags", "lang:es"),
    ("flags", [5]),
    ("flags", ["f" * 100]),
    ("flags", ["f"] * 60),
    ("flags", {"lang": "es"}),
]


@pytest.mark.parametrize(("field", "value"), BAD, ids=lambda v: repr(v)[:24])
def test_an_event_with_a_bad_value_is_not_taken(field: str, value: object) -> None:
    with pytest.raises(BadEvent) as refusal:
        read_utterance({**EVENT, field: value}, now=NOW)
    assert field in str(refusal.value) and len(str(refusal.value)) < 80  # names it, no value


@pytest.mark.parametrize("event", [None, "utterance", 5, [EVENT], True])
def test_an_event_that_is_not_an_object_is_not_taken(event: object) -> None:
    with pytest.raises(BadEvent):
        read_utterance(event, now=NOW)


def test_what_is_sent_is_always_json_a_browser_reads() -> None:
    row = {
        "id": 1,
        "t_start": math.inf,
        "duration": math.nan,
        "text": "Olá",
        "nested": [{"lag": -math.inf, "ok": 1.5}, (math.nan,)],
    }
    assert json.loads(to_json(row)) == {
        "id": 1,
        "t_start": None,
        "duration": None,
        "text": "Olá",
        "nested": [{"lag": None, "ok": 1.5}, [None]],
    }
    assert to_json({"text": "água", "n": 1.5}) == '{"text": "água", "n": 1.5}'


UNSHOWABLE = [math.inf, -math.inf, math.nan, 1e18, -1e18, 10**400, None, "x"]


@pytest.mark.parametrize("epoch", UNSHOWABLE, ids=lambda v: repr(v)[:12])
def test_a_time_that_cant_be_shown_never_ends_a_feed(epoch: object) -> None:
    assert iso(epoch) == "1970-01-01T00:00:00Z"
    stored = {"id": 3, "station": "a", "t_start": epoch, "text": "Olá"}
    event = utterance_event(stored, {"a": station("a")}, {"name": "n", "url": None})
    assert event["time"] == "1970-01-01T00:00:00Z" and json.loads(to_json(event))["text"] == "Olá"
    assert iso(1795010592.1) == "2026-11-18T14:03:12Z"


class Feed:
    """A followed machine: each connection to its stream gets the next scripted response, and
    each read of a catch-up page (``/feed/v1/utterances``) the next of ``pages``, else none, or
    what ``pages`` makes of the page's query."""

    def __init__(
        self,
        *bodies: object,
        pages: tuple["bytes | Status", ...] | Callable[[dict[str, str]], bytes] = (),
    ) -> None:
        self.bodies = list(bodies)
        self.page_of = pages if callable(pages) else None
        self.pages = [] if callable(pages) else list(pages)
        self.requests: list = []
        self.paged: list = []
        self.waits: list[float] = []
        self.done = threading.Event()

    def open(self, request, timeout: float):
        if "/feed/v1/utterances?" in request.full_url:
            self.paged.append(request)
            if self.page_of is not None:  # the page as a feed answers that query
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
                return Status(self.page_of({k: v[0] for k, v in query.items()}))
            page = self.pages.pop(0) if self.pages else b""
            return page if isinstance(page, Status) else Status(page)
        self.requests.append(request)
        body = self.bodies.pop(0)
        if isinstance(body, Exception):
            raise body
        return body

    def sleep(self, seconds: float) -> bool:
        """The follower's wait between connections: none here, and it ends with the script."""
        self.waits.append(seconds)
        if not self.bodies:
            self.done.set()
        return not self.bodies

    def follow(self, ingest, **more) -> RemoteFollower:
        far = dataclasses.replace(
            station("far"), remote="http://n:8766", remote_station="tsf", remote_token="wst_s3cret"
        )
        follower = RemoteFollower(far, ingest, opener=self.open, sleep=self.sleep, **more)
        assert self.done.wait(5)
        follower._thread.join(5)
        return follower


class Status(io.BytesIO):
    status = 200


def sse(data: object, event_id: int | str | None = None) -> bytes:
    """An utterance event as a feed writes it; a dict gets the segment id as its own ``id``."""
    head = f"id: {event_id}\n" if event_id is not None else ""
    if isinstance(data, dict) and isinstance(event_id, int):
        data = {**data, "id": event_id}
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"{head}event: utterance\ndata: {payload}\n\n".encode()


def said(text: str, **more: object) -> dict:
    return {**EVENT, "t_start": time.time() - 5, "text": text, **more}


def test_a_follower_skips_what_isnt_an_utterance_and_keeps_following() -> None:
    got: list[str] = []
    stream = b"".join(
        [
            sse(said("um"), 1),
            sse("[1, 2]", 2),
            sse("5", 3),
            sse("null", 4),
            sse("{not json", 5),
            sse(said("old", t_start=1e18), 6),
            sse(said("", duration=-1), 7),
            sse(said("a" * 5000), 8),
            sse(said("dois"), 9),
        ]
    )
    feed = Feed(Status(stream), Status(sse(said("três"), 10)))
    follower = feed.follow(lambda result: got.append(result.transcript.text))
    assert got == ["um", "dois", "três"]
    assert (follower.received, follower.skipped) == (3, 6)
    assert follower.status()["skipped"] == 6
    assert feed.requests[1].get_header("Last-event-id") == "9"  # resumes after the last one
    # The token goes in a header only: URLs end up in logs, here and on the way.
    assert all(r.get_header("Authorization") == "Bearer wst_s3cret" for r in feed.requests)
    assert not any("s3cret" in r.full_url for r in feed.requests)


def test_a_follower_resumes_from_the_feeds_id_and_takes_each_line_once() -> None:
    """The feed's id is a resume point ("low,sent,sent"): sent back as it came. A line sent
    again on a resume (past the ids it lists) is taken once, by its own id."""
    got: list[str] = []
    first = sse({**said("cinco"), "id": 5}, "3,5")  # line 4 was still being translated
    again = sse({**said("quatro"), "id": 4}, "3,5") + sse({**said("cinco"), "id": 5}, "5")
    feed = Feed(Status(first), Status(again))
    follower = feed.follow(lambda result: got.append(result.transcript.text))
    assert got == ["cinco", "quatro"] and follower.repeated == 1
    assert feed.requests[1].get_header("Last-event-id") == "3,5"


def test_a_restarted_follower_skips_what_a_fast_clock_replays_of_what_is_stored() -> None:
    """Stored as it arrived, behind the sender's own times: asked from the last time stored
    here, the sender sends the last minutes again."""
    got: list[str] = []
    replay = sse(said("Bom dia"), 1) + sse(said("Bom dia"), 2) + sse(said("novo"), 3)
    later = sse(said("novo"), 4)  # said again, and asked for by id: taken
    feed = Feed(Status(replay), Status(later))
    stored = [("Bom dia", 6.2), ("Bom dia", 6.21), ("novo", 1.0)]  # twice; once at another length
    follower = feed.follow(
        lambda result: got.append(result.transcript.text), since=NOW, stored=stored
    )
    assert got == ["novo", "novo"] and follower.repeated == 2
    assert "since=" in feed.requests[0].full_url
    assert feed.requests[1].get_header("Last-event-id") == "3"


def ndjson(*events: dict) -> bytes:
    return b"".join(json.dumps(e).encode() + b"\n" for e in events)


def test_a_follower_away_longer_than_the_stream_replays_catches_up_a_page_at_a_time(
    monkeypatch,
) -> None:
    """The stream replays a page of lines at most (the feed's REPLAY_MAX): a follower pages
    through what it missed first, while the pages come full, then opens the stream after the
    last line it took. A page that isn't full is left to the stream, which replays it."""
    from wavescribe import remote
    from wavescribe.web.feed import REPLAY_MAX

    assert remote.PAGE == REPLAY_MAX
    monkeypatch.setattr(remote, "PAGE", 2)
    got: list[str] = []
    ago = time.time() - 3600  # long enough for each to be finished over there
    full = (ndjson({**said("um", t_start=ago), "id": 1}, {**said("dois", t_start=ago), "id": 2}),)
    more = ndjson({**said("três", t_start=ago), "id": 3}, {**said("quatro", t_start=ago), "id": 4})
    rest = ndjson({**said("cinco"), "id": 5})  # not full: the stream replays it
    stream = sse(said("cinco"), 5) + sse(said("seis"), 6)
    feed = Feed(Status(stream), pages=(*full, more, rest))
    follower = feed.follow(lambda result: got.append(result.transcript.text), since=NOW - 3600)
    assert got == ["um", "dois", "três", "quatro", "cinco", "seis"]
    assert follower.received == 6 and follower.repeated == 0
    first, second, third = (urllib.parse.urlsplit(r.full_url) for r in feed.paged)
    assert first.path == "/feed/v1/utterances"
    assert urllib.parse.parse_qs(first.query) == {
        "stations": ["tsf"],
        "limit": ["2"],
        "format": ["ndjson"],
        "since": [f"{NOW - 3600:.3f}"],
    }
    assert urllib.parse.parse_qs(second.query)["since_id"] == ["2"]
    assert urllib.parse.parse_qs(third.query)["since_id"] == ["4"]
    assert feed.requests[0].get_header("Last-event-id") == "4"
    assert "since=" not in feed.requests[0].full_url
    assert all(r.get_header("Authorization") == "Bearer wst_s3cret" for r in feed.paged)


def test_a_follower_resumed_from_a_live_id_pages_from_its_low_mark(monkeypatch) -> None:
    """A live stream's id lists the lines sent above its low mark ("3,5"). The feed counts a
    page before it leaves those out, so a page asked from the whole id comes back short and
    would end the catch-up at once: the follower asks from the low mark, and skips by its id
    what it already took."""
    from wavescribe import remote
    from wavescribe.events import resume_point

    monkeypatch.setattr(remote, "PAGE", 2)
    words = {4: "quatro", 5: "cinco", 6: "seis", 7: "sete", 8: "oito", 9: "nove"}
    ago = time.time() - 3600  # long enough for each to be finished over there
    kept = [{**said(text, t_start=ago), "id": seg} for seg, text in words.items()]

    def page(query: dict[str, str]) -> bytes:
        start = resume_point(query["since_id"])
        assert start is not None
        rows = [r for r in kept if r["id"] > start[0]][: int(query["limit"])]
        return ndjson(*(r for r in rows if r["id"] not in start[1]))

    got: list[str] = []
    first = sse({**said("cinco"), "id": 5}, "3,5")  # line 4 was still being translated
    later = sse({**said("dez"), "id": 10}, "10")
    feed = Feed(Status(first), Status(later), pages=page)
    follower = feed.follow(lambda result: got.append(result.transcript.text))
    assert got == ["cinco", "quatro", "seis", "sete", "oito", "nove", "dez"]
    assert follower.repeated == 1  # cinco, taken from the stream and paged again
    asked = [urllib.parse.parse_qs(urllib.parse.urlsplit(r.full_url).query) for r in feed.paged]
    assert [q["since_id"] for q in asked] == [["3"], ["5"], ["7"], ["9"]]
    assert feed.requests[1].get_header("Last-event-id") == "9"


class Dated(Status):
    """An answer that says the time on the sender's clock (its ``Date``)."""

    def __init__(self, body: bytes, at: float) -> None:
        super().__init__(body)
        self.headers = {"Date": email.utils.formatdate(at, usegmt=True)}


@pytest.mark.parametrize("behind_s", [0, 3600])
def test_a_catch_up_leaves_lines_heard_lately_to_the_stream(monkeypatch, behind_s) -> None:
    """A line heard lately may still be being translated over there, and a page has it without
    its translations. Taken from the page, it would keep the finished one out, as a line taken
    already. The catch-up takes what was heard before ``SETTLE_S`` and leaves the rest to the
    stream, which sends each line once it is finished. A line's time is on the sender's clock,
    which can run behind ours (its answer's ``Date`` says by how much)."""
    from wavescribe import remote

    monkeypatch.setattr(remote, "PAGE", 2)
    there = time.time() - behind_s
    old = {**said("um", t_start=there - 2 * remote.SETTLE_S), "id": 1}
    unfinished = {**said("dois", t_start=there - 5, translations={}), "id": 2}
    page = ndjson(old, unfinished)
    finished = sse(said("dois", t_start=there - 5), 2)  # translated, sent as it finished
    got: list[tuple[str, dict]] = []
    ahead: list[float] = []  # the sender's clock as the follower hands each line on
    feed = Feed(Status(finished), pages=(Dated(page, there) if behind_s else page,))

    def take(r) -> None:
        got.append((r.transcript.text, r.translations))
        ahead.append(r.clock_ahead_s)

    feed.follow(take, since=NOW - 3600)
    assert got == [("um", EVENT["translations"]), ("dois", EVENT["translations"])]
    assert abs(ahead[0] + behind_s) < 2  # the page's Date
    assert ahead[1] == 0.0  # the stream's answer said no time: ours
    assert feed.requests[0].get_header("Last-event-id") == "1"


def test_a_catch_up_page_too_large_to_hold_is_left_to_the_stream(monkeypatch) -> None:
    """A page past MAX_PAGE_BYTES isn't held: nothing of it is taken, and the stream opens from
    where the follower was, replaying from there."""
    from wavescribe import remote

    monkeypatch.setattr(remote, "PAGE", 2)
    monkeypatch.setattr(remote, "MAX_PAGE_BYTES", 600)
    big = ndjson({**said("um" * 200), "id": 1}, {**said("dois"), "id": 2})
    got: list[str] = []
    feed = Feed(Status(sse(said("um"), 1)), pages=(big,))
    follower = feed.follow(lambda result: got.append(result.transcript.text), since=NOW - 3600)
    assert got == ["um"] and follower.received == 1
    assert len(feed.paged) == 1
    assert "since=" in feed.requests[0].full_url  # from the time it had: nothing was taken


class Endless:
    """A response whose first line never ends."""

    status = 200

    def __init__(self) -> None:
        self.asked: list[int] = []
        self.closed = False

    def readline(self, limit: int = -1) -> bytes:
        assert limit > 0, "an unbounded read of a line that never ends"
        self.asked.append(limit)
        return b"x" * limit

    def close(self) -> None:
        self.closed = True


def test_a_feed_that_never_ends_a_line_is_dropped_and_tried_again() -> None:
    got: list[str] = []
    endless, huge = Endless(), b"data: " + b"x" * (MAX_EVENT_BYTES // 2) + b"\n"
    feed = Feed(endless, Status(huge * 3), Status(sse(said("um"), 1)), Status(b""), Status(b""))
    follower = feed.follow(lambda result: got.append(result.transcript.text))
    assert endless.asked == [MAX_EVENT_BYTES + 1] and endless.closed
    assert got == ["um"] and follower.reconnects == 5
    # Each failure doubles the wait; a connection that brought text starts it over.
    assert feed.waits == [2.0, 4.0, 2.0, 4.0, 8.0]
    with pytest.raises(ValueError, match="too large"):
        list(sse_events(iter([b"data: " + b"x" * MAX_EVENT_BYTES + b"\n"] * 2)))


def test_a_follower_outlives_errors_nobody_expected(caplog) -> None:
    got: list[str] = []

    def ingest(result) -> None:
        if result.transcript.text == "boom":
            raise RuntimeError("the store is on fire")
        got.append(result.transcript.text)

    feed = Feed(Status(sse(said("boom"), 1)), OSError("refused"), Status(sse(said("dois"), 2)))
    follower = feed.follow(ingest)
    assert got == ["dois"] and follower.received == 1
    assert "the store is on fire" in caplog.text
    assert feed.waits == [2.0, 4.0, 2.0]


def test_closing_a_follower_ends_its_read_at_once_on_a_feed_that_sends_nothing() -> None:
    """A feed that has answered and then sends nothing, not even a keepalive, until the test
    ends: closing the follower doesn't wait for a line. The read its thread is in ends, and the
    thread closes its connection and ends."""
    release = threading.Event()  # the feed sends nothing and keeps the connection until then

    class Quiet(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.flush()
            release.wait()

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = httpclient.opener(urllib.request.ProxyHandler({})).open
    opened: list = []

    def open_(request, timeout: float):
        opened.append(real(request, timeout=timeout))
        return opened[-1]

    def running() -> bool:
        return any(t.name == "remote-quiet-far" for t in threading.enumerate())

    try:
        far = dataclasses.replace(
            station("quiet-far"), remote=f"http://127.0.0.1:{server.server_port}"
        )
        follower = RemoteFollower(far, lambda r: None, opener=open_, sleep=lambda s: True)
        wait_for(lambda: follower.connected)
        returned = threading.Event()
        threading.Thread(target=lambda: (follower.close(), returned.set()), daemon=True).start()
        wait_for(returned.is_set)  # not after a line: the feed sends none until ``release``
        wait_for(lambda: not running())
        assert len(opened) == 1 and opened[0].isclosed()
    finally:
        release.set()
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("code", [302, 307])
def test_a_follower_and_follow_never_take_their_token_where_a_redirect_points(code: int) -> None:
    from tests.alerts.test_outputs import Endpoint
    from wavescribe.agent.client import Client, Refused

    elsewhere = Endpoint()
    far = Endpoint(code, f"{elsewhere.url}/feed/v1/events")
    try:
        done = threading.Event()
        node = dataclasses.replace(
            station("far"), remote=far.url, remote_station="tsf", remote_token="wst_s3cret"
        )
        follower = RemoteFollower(node, lambda r: None, sleep=lambda s: done.set() or True)
        assert done.wait(5)
        follower._thread.join(5)
        assert far.got[0][2]["Authorization"] == "Bearer wst_s3cret"
        assert f"redirected to {elsewhere.url}/feed/v1/events" in (follower.error or "")

        with pytest.raises(Refused) as refused:
            Client(far.url, token="wst_s3cret").get("/feed/v1/node")
        assert refused.value.status == code and "not followed" in refused.value.message
        from wavescribe.admin import AdminError, remote_stations  # the page's "look up"

        with pytest.raises(AdminError, match="not followed"):
            remote_stations(far.url, "wst_s3cret")
        assert elsewhere.got == []
    finally:
        far.close()
        elsewhere.close()


def test_another_wavescribes_answer_nested_too_deeply_is_refused_not_a_crash(monkeypatch) -> None:
    from wavescribe import httpclient
    from wavescribe.admin import AdminError, remote_stations

    class Deep:
        def open(self, req, timeout):
            return io.BytesIO(b"[" * 200_000 + b"]" * 200_000)

    monkeypatch.setattr(httpclient, "opener", lambda *handlers: Deep())
    with pytest.raises(AdminError, match="nested too deeply"):
        remote_stations("http://n.test:8766", None)
