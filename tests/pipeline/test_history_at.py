# SPDX-License-Identifier: Apache-2.0
"""Going to a day and a time in a station's text: ``/api/history?at=`` and
``/api/history/days``."""

import dataclasses
import http.client
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import pytest

from tests.helpers import free_port
from tests.pipeline.test_pipeline import PLAN, station
from tests.pipeline.test_store import result
from wavescribe.config import StationsConfig
from wavescribe.radio.bandplan import apply_policies
from wavescribe.store import Store
from wavescribe.web.server import CAUGHT, WebHub, WebServer

ELSEWHERE = {"X-Forwarded-For": "192.168.1.20"}  # through a proxy: another machine's request


@pytest.fixture(autouse=True)
def default_policies():
    apply_policies()  # each test starts from the default privacy policies, and leaves them so
    yield
    apply_policies()


def utc(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def said(store: Store, sid: str, text: str, t: float, privacy: str = "broadcast") -> int:
    r = result(sid, text, t)
    r.station = dataclasses.replace(r.station, privacy=privacy)
    segment_id = store.add_transcript(r, prune=False)
    assert segment_id is not None
    return segment_id


def serving(store: Store | None, *stations, public_read: bool = True):
    config = StationsConfig(stations or (station("a"),), Path("t.toml"))
    hub = WebHub(config, PLAN, {}, store=store)
    server = WebServer(("127.0.0.1", free_port()), hub)
    server.public_read = public_read  # other machines read without a token (--public-read)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hub


def get(server: WebServer, path: str, headers: dict[str, str] | None = None) -> tuple[int, object]:
    conn = http.client.HTTPConnection(*server.server_address, timeout=10)
    conn.request("GET", path, headers=headers or {})
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, json.loads(body) if body.startswith((b"[", b"{")) else body


def ids(server: WebServer, query: str, headers: dict[str, str] | None = None) -> list[int]:
    status, body = get(server, f"/api/history?{query}", headers)
    assert status == 200, body
    assert isinstance(body, list)
    return [u["id"] for u in body]


def days(server: WebServer, query: str, headers: dict[str, str] | None = None) -> list[str]:
    status, body = get(server, f"/api/history/days?{query}", headers)
    assert status == 200, body
    assert isinstance(body, dict)
    return [d["date"] for d in body["days"]]


def test_the_days_listed_are_those_a_station_has_text_on_in_the_readers_time_zone(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "w.db")
    morning = said(store, "a", "bom dia a todos", utc("2026-03-02T10:00"))
    said(store, "a", "o tempo para amanhã", utc("2026-03-02T15:00"))
    evening = said(store, "a", "boa tarde", utc("2026-03-02T18:00"))
    # 22:30 UTC on the day the clocks go forward in Berlin: half past midnight there, the next
    # day, which an offset taken from another date would put an hour short of it.
    said(store, "a", "notícias da meia-noite", utc("2026-03-29T22:30"))
    said(store, "a", "a ponte fecha às dez", utc("2026-04-07T12:00"))
    said(store, "b", "outra estação", utc("2026-03-10T12:00"))  # another station's day
    server, hub = serving(store, station("a"), station("b"))
    try:
        assert days(server, "station=a&tz=UTC") == ["2026-03-02", "2026-03-29", "2026-04-07"]
        berlin = days(server, f"station=a&tz={quote('Europe/Berlin')}")
        assert berlin == ["2026-03-02", "2026-03-30", "2026-04-07"]
        status, body = get(server, "/api/history/days?station=a&tz=UTC")
        assert isinstance(body, dict) and body["station"] == "a" and body["tz"] == "UTC"
        [first, *_] = body["days"]
        assert (first["first"], first["last"]) == (utc("2026-03-02T10:00"), utc("2026-03-02T18:00"))
        # A day's first line is where going to it starts.
        assert ids(server, f"station=a&at={first['first']}&limit=1") == [morning]
        assert ids(server, f"station=a&at={first['last']}&limit=1") == [evening]
        # Without tz, this machine's own time zone.
        local = sorted(
            {
                datetime.fromtimestamp(t).date().isoformat()
                for t in (
                    utc("2026-03-02T10:00"),
                    utc("2026-03-02T18:00"),
                    utc("2026-03-29T22:30"),
                    utc("2026-04-07T12:00"),
                )
            }
        )
        assert days(server, "station=a") == local
        assert days(server, "station=b&tz=UTC") == ["2026-03-10"]
        assert days(server, "station=gone&tz=UTC") == []
        for wrong in ("Mars/Olympus", "../etc", "Europe/Berlin%00"):
            status, body = get(server, f"/api/history/days?station=a&tz={wrong}")
            assert status == 400 and isinstance(body, dict) and body["code"] == "bad_tz"
        for station_id in ("", CAUGHT):
            status, body = get(server, f"/api/history/days?station={station_id}")
            assert status == 400 and isinstance(body, dict) and body["code"] == "bad_station"
    finally:
        hub.close()
        server.shutdown()
        store.close()


def test_a_moment_between_two_lines_centres_the_window_on_them(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    t0 = utc("2026-03-04T08:00")
    lines = [said(store, "a", f"frase {i}", t0 + 10 * i) for i in range(400)]
    said(store, "b", "outra estação no meio", t0 + 505)  # never in a's window
    server, hub = serving(store, station("a"), station("b"))
    try:
        between = t0 + 10 * 50 + 5  # after line 50, before line 51
        assert ids(server, f"station=a&at={between}&limit=4") == lines[49:53]
        assert ids(server, f"station=a&at={between}") == lines[26:76]  # 50 by default
        assert ids(server, f"station=a&at={between}&limit=5000") == lines[:300]  # at most 300
        assert ids(server, f"station=a&at={t0 + 500}&limit=3") == lines[49:52]  # on a line
        assert ids(server, f"station=a&at={between:.1f}&limit=2") == lines[50:52]
        # around_id wins over at, as it does over before_id.
        both = f"station=a&at={between}&around_id={lines[200]}&limit=2"
        assert ids(server, both) == lines[200:202]
        for wrong in ("x", "-5", "1e9", "%C2%B2", "nan"):
            status, body = get(server, f"/api/history?station=a&at={wrong}")
            assert status == 400 and isinstance(body, dict) and body["code"] == "bad_at"
    finally:
        hub.close()
        server.shutdown()
        store.close()


def test_a_moment_before_the_first_line_or_after_the_last_opens_at_that_end(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "w.db")
    t0 = utc("2026-03-04T08:00")
    lines = [said(store, "a", f"frase {i}", t0 + 10 * i) for i in range(100)]
    server, hub = serving(store)
    try:
        assert ids(server, "station=a&at=0&limit=5") == lines[:5]
        assert ids(server, f"station=a&at={t0 - 86400}") == lines[:50]
        assert ids(server, f"station=a&at={t0 + 86400}&limit=5") == lines[-5:]
        assert ids(server, f"station=b&at={t0}") == []  # a station with nothing kept
    finally:
        hub.close()
        server.shutdown()
        store.close()
    # Without a store there is nothing to go to.
    server, hub = serving(None)
    try:
        assert ids(server, f"station=a&at={t0}") == []
        assert days(server, "station=a&tz=UTC") == []
    finally:
        hub.close()
        server.shutdown()


def test_a_class_that_stays_here_is_neither_gone_to_nor_listed_elsewhere(tmp_path: Path) -> None:
    """Station "a" is broadcast now; some of its words were heard under its id on amateur radio
    before a retune. Station "ham" is amateur radio, which stays on this machine by default."""
    store = Store(tmp_path / "w.db")
    news = said(store, "a", "notícias da manhã", utc("2026-03-02T09:00"))
    retuned = said(store, "a", "cq cq daqui", utc("2026-03-03T09:00"), privacy="amateur")
    later = said(store, "a", "notícias da noite", utc("2026-03-04T21:00"))
    ham = said(store, "ham", "cq cq encontro na ponte", utc("2026-03-03T10:00"), "amateur")
    radio_ham = dataclasses.replace(station("ham"), privacy="amateur")
    server, hub = serving(store, station("a"), radio_ham)
    moment = utc("2026-03-03T09:00")
    try:
        assert ids(server, f"station=a&at={moment}&limit=3") == [news, retuned, later]
        assert ids(server, f"station=ham&at={moment}") == [ham]
        assert days(server, "station=a&tz=UTC") == ["2026-03-02", "2026-03-03", "2026-03-04"]
        assert days(server, "station=ham&tz=UTC") == ["2026-03-03"]

        assert ids(server, f"station=a&at={moment}&limit=3", ELSEWHERE) == [news, later]
        assert ids(server, f"station=ham&at={moment}", ELSEWHERE) == []
        assert days(server, "station=a&tz=UTC", ELSEWHERE) == ["2026-03-02", "2026-03-04"]
        assert days(server, "station=ham&tz=UTC", ELSEWHERE) == []
    finally:
        hub.close()
        server.shutdown()
        store.close()


def test_other_machines_read_along_only_as_they_read_history(tmp_path: Path) -> None:
    """What another machine is given: the stations it may see (a remote station's text
    included, a station deleted since left out), and through a proxy only with a token unless
    the page is public."""
    store = Store(tmp_path / "w.db")
    t = utc("2026-03-02T09:00")
    here = said(store, "a", "notícias", t)
    followed = said(store, "north", "notícias de outro sítio", t)
    said(store, "gone", "uma estação apagada", t)
    remote = dataclasses.replace(
        station("north"), remote="http://north.local:8765", remote_station="news"
    )
    server, hub = serving(store, station("a"), remote, public_read=False)
    try:
        assert get(server, f"/api/history?station=a&at={t}", ELSEWHERE)[0] == 401
        assert get(server, "/api/history/days?station=a", ELSEWHERE)[0] == 401
        server.public_read = True
        assert ids(server, f"station=a&at={t}", ELSEWHERE) == [here]
        assert ids(server, f"station=north&at={t}", ELSEWHERE) == [followed]
        assert days(server, "station=north&tz=UTC", ELSEWHERE) == ["2026-03-02"]
        assert ids(server, f"station=gone&at={t}", ELSEWHERE) == []
        assert days(server, "station=gone&tz=UTC", ELSEWHERE) == []
        assert days(server, "station=gone&tz=UTC") == ["2026-03-02"]  # this machine reads it
    finally:
        hub.close()
        server.shutdown()
        store.close()
