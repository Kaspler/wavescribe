# SPDX-License-Identifier: Apache-2.0
"""Past summaries: every digest made, asked for or on a schedule, kept in the store as long as
its text and listed under ``/api/v1/digests``."""

import dataclasses
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from tests.alerts.test_alerts import FakeActions
from tests.alerts.test_digest import NOW, FakeLlm, add, stocked
from tests.alerts.test_digest_schedule import TWO_POINTS, scheduled
from tests.pipeline.test_pipeline import station
from tests.support.app import Running
from tests.support.v1 import call
from tests.web.test_digest_web import FROM_LAN, LOCAL, Serving, post
from wavescribe.alerts import Alert
from wavescribe.config import StationsConfig
from wavescribe.digest.schedule import Schedule
from wavescribe.radio.bandplan import apply_policies
from wavescribe.store import DIGESTS_KEPT, SCHEMA_VERSION, Store


@pytest.fixture(autouse=True)
def default_policies():
    apply_policies()  # each test starts from the default privacy policies, and leaves them so
    yield
    apply_policies()


def get(node: Running, path: str, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    """``GET /api/v1/digests<path>`` with the page's header unless ``headers`` say otherwise:
    (status, JSON)."""
    status, out, _ = call(
        node, "GET", f"/digests{path}", headers=LOCAL if headers is None else headers
    )
    return status, out


def listed(node: Running, headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The summaries kept, newest first, as ``headers`` are given them."""
    status, out = get(node, "", headers)
    assert status == 200 and out["untrusted"] is True, out
    return out["digests"]


def made(since: float, *, stations=("a",), rid: str = "made-0001", text: str = "- a: x [1]"):
    """A digest's answer as ``Digest.payload`` gives it, for the store alone."""
    return {
        "id": rid,
        "kind": "digest",
        "language": "en",
        "stations": list(stations),
        "names": {s: s.upper() for s in stations},
        "window": {"since": round(since), "until": round(since) + 3600, "minutes": 60.0},
        "counts": {
            "said": 3,
            "read": 2,
            "skipped": 0,
            "weak": 1,
            "calls": 1,
            "uncited": 0,
            "stations": dict.fromkeys(stations, 3),
        },
        "alerts": [],
        "points": [{"text": "x", "stations": list(stations), "sources": [1]}],
        "sources": [{"n": 1, "id": 7, "station": stations[0], "text": "y", "privacy": None}],
        "outcome": "points",
        "unread": {},
        "notice": "Written by the local model from 2 of 3 lines heard.",
        "text": text,
        "model": "fake-llm",
        "timings": {"model_ms": 5},
    }


def test_summaries_asked_for_and_on_a_schedule_are_both_kept(tmp_path: Path) -> None:
    store = stocked(tmp_path)
    add(store, "b", "linha cheia de ruído", NOW - 5 * 60, flags=("weak",))  # left out, counted
    web = Serving(store)
    try:
        status, answer = post(web.node, {"minutes": 60, "language": "en", "id": "asked-0001"})
        assert status == 200 and answer["counts"]["weak"] == 1
        made_on_time = scheduled(store, FakeLlm(TWO_POINTS), Schedule(60, "en"), FakeActions())
        assert made_on_time.tick() is not None

        kept_ones = listed(web.node)
        assert [d["scheduled"] for d in kept_ones] == [True, False]  # newest first
        asked = kept_ones[1]
        assert (asked["request_id"], asked["made_at"]) == ("asked-0001", NOW)
        for key in (
            "kind",
            "language",
            "stations",
            "names",
            "window",
            "outcome",
            "text",
            "notice",
            "counts",
            "ai_generated",
            "model",
        ):
            assert asked[key] == answer[key], key
        assert (asked["ai_generated"], asked["model"]) == (True, "fake-llm")
        assert "points" not in asked and "sources" not in asked  # the list stays light
        assert kept_ones[0]["text"].startswith("- a: Water is cut tomorrow.")

        # One by its number: the answer as it was given.
        status, one = get(web.node, f"/{asked['id']}")
        kept = {"id": asked["id"], "request_id": "asked-0001", "made_at": NOW, "scheduled": False}
        assert status == 200 and one == {**answer, **kept}
        assert get(web.node, "/999")[0] == 404
        # The last one asked is still kept in memory by its id, to be read aloud again.
        assert web.hub.digester.kept("asked-0001") is not None
    finally:
        web.close()
        store.close()


def test_summaries_go_when_their_text_does(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db", max_text_age_days=30)
    now = time.time()
    old = store.add_digest(made(now - 31 * 86400), made_at=now - 31 * 86400)
    young = store.add_digest(made(now - 29 * 86400), made_at=now - 29 * 86400)
    # Words of amateur radio go after its 7 days, as its lines do (radio/bandplan.py).
    ham = store.add_digest(
        made(now - 8 * 86400, stations=("ham",)),
        made_at=now - 8 * 86400,
        heard_on=["ham"],
        privacy=["amateur"],
    )
    recent_ham = store.add_digest(
        made(now - 86400, stations=("ham",)),
        made_at=now - 86400,
        heard_on=["ham"],
        privacy=["amateur"],
    )
    broadcast = store.add_digest(made(now - 8 * 86400), made_at=now - 8 * 86400)
    store.prune_due()  # what a write, or the store's own pruner, runs
    assert [d["id"] for d in store.digests()] == [broadcast, recent_ham, young]
    assert old and ham and store.digest(old) is None and store.digest(ham) is None
    store.set_retention(text_days=0)  # text kept for good: so are its summaries
    assert store.prune_digests() == 0
    store.close()


def test_only_the_newest_summaries_are_kept(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    now = time.time()
    ids = [
        store.add_digest(made(now - 3600, rid=f"made-{i:04d}"), made_at=now)
        for i in range(DIGESTS_KEPT + 5)
    ]
    kept = store.digests(limit=1000)
    assert len(kept) == DIGESTS_KEPT and kept[0]["id"] == ids[-1] and kept[-1]["id"] == ids[5]
    assert store.digest(ids[4]) is None and store.digest(ids[5]) is not None
    # An id is never given again, even once every summary has gone.
    store._db.execute("DELETE FROM digests")
    assert store.add_digest(made(now), made_at=now) == ids[-1] + 1
    store.close()


def test_the_list_pages_back_from_the_newest(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    now = time.time()
    ids = [
        store.add_digest(made(now - 3600, rid=f"made-{i:04d}"), made_at=now + i) for i in range(5)
    ]
    web = Serving(store)

    def page(query: str) -> list[int]:
        status, body = get(web.node, f"?{query}")
        assert status == 200, body
        return [d["id"] for d in body["digests"]]

    try:
        assert page("") == ids[::-1]
        assert page("limit=2") == [ids[4], ids[3]]
        assert page(f"limit=2&before_id={ids[3]}") == [ids[2], ids[1]]
        assert page(f"limit=2&before_id={ids[1]}") == [ids[0]]
        assert page(f"before_id={ids[0]}") == []
        assert len(page("limit=200")) == 5  # at most every one kept
        for wrong in ("limit=x", "limit=0", "limit=201", "before_id=x"):
            status, body = get(web.node, f"?{wrong}")
            assert (status, body["code"]) == (400, "bad_request"), wrong
    finally:
        web.close()
        store.close()


def test_a_summary_follows_the_visibility_of_the_lines_it_was_made_from(tmp_path: Path) -> None:
    """Station "b" is amateur radio, which stays on this machine by default. A summary that
    names it, read its lines or carries the words of an alert heard on it isn't given to
    another machine; one about broadcast only, or made for another machine, is."""
    store = stocked(tmp_path)
    add(store, "b", "cq cq encontro na ponte às dez", NOW - 10 * 60, privacy="amateur")
    for rule, stations, privacy, at in (
        ("water", ["a"], ["broadcast"], NOW - 50 * 60),
        ("bridge", ["a", "b"], ["amateur", "broadcast"], NOW - 15 * 60),
    ):
        alert = Alert(
            rule,
            "high",
            stations,
            "pt-PT",
            f"{rule}: palavras ditas",
            [rule],
            at,
            at,
            privacy=privacy,
            status="partial",
            delivered_at=at,
            actions={"notify": "failed: /Users/someone/Library/x"},
        )
        store.add_alert(alert)
        store.update_delivery(alert)
    web = Serving(store)
    ham = dataclasses.replace(station("b"), privacy="amateur")
    web.hub.config = StationsConfig((station("a"), ham), Path("t.toml"))
    asked = [
        ({"stations": ["b"], "id": "about-b-01"}, {}),  # names b, read its lines
        ({"stations": ["a"], "id": "about-a-01", "since": NOW - 3600, "until": NOW - 1800}, {}),
        ({"stations": ["a"], "id": "late-a-01", "minutes": 20}, {}),  # the bridge alert's words
        ({"id": "from-lan-01"}, FROM_LAN),  # made for another machine
    ]
    try:
        answers = {}
        for body, headers in asked:
            status, answer = post(web.node, {**body, "language": "en"}, headers or LOCAL)
            assert status == 200, answer
            answers[body["id"]] = answer
        # The late one carries the words of the bridge alert, heard on b: they keep it here.
        assert [a["quote"] for a in answers["late-a-01"]["alerts"]] == ["bridge: palavras ditas"]
        alone = store.add_digest(made(NOW - 3600, rid="plain-0001"), made_at=NOW)  # a alone
        # The store's own pruner may run at any moment, here once they are made: nothing of
        # what they were made from, nor any of them, is past its time.
        assert store.prune_short_lived() == 0 and store.prune_digests() == 0

        here_all = listed(web.node)
        everything = ["plain-0001", "from-lan-01", "late-a-01", "about-a-01", "about-b-01"]
        assert [d["request_id"] for d in here_all] == everything  # this machine reads them all
        lan = listed(web.node, FROM_LAN)
        assert [d["request_id"] for d in lan] == ["plain-0001", "from-lan-01", "about-a-01"]
        by_rid = {d["request_id"]: d["id"] for d in here_all}
        for hidden in ("late-a-01", "about-b-01"):
            assert get(web.node, f"/{by_rid[hidden]}", FROM_LAN)[0] == 404
            assert get(web.node, f"/{by_rid[hidden]}")[0] == 200
        # Read here, an alert's failure says why; elsewhere only that it failed.
        status, here = get(web.node, f"/{by_rid['about-a-01']}")
        assert here["alerts"][0]["actions"] == {"notify": "failed: /Users/someone/Library/x"}
        status, there = get(web.node, f"/{by_rid['about-a-01']}", FROM_LAN)
        assert status == 200 and there["alerts"][0]["actions"] == {"notify": "failed"}
        assert there["alerts"][0]["quote"] == "water: palavras ditas"
        # Once its station is deleted, what was said about it stays here too.
        web.hub.config = StationsConfig((ham,), Path("t.toml"))
        assert listed(web.node, FROM_LAN) == []
        assert get(web.node, f"/{alone}", FROM_LAN)[0] == 404
        # Through a proxy the list is the page's data: a token unless the page is public.
        web.hub.config = StationsConfig((station("a"), ham), Path("t.toml"))
        web.server.public_read = False
        assert get(web.node, "", FROM_LAN)[0] == 401
        assert get(web.node, f"/{alone}", FROM_LAN)[0] == 401
    finally:
        web.close()
        store.close()


def test_an_older_store_gains_the_summaries_table(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("DROP TABLE digests")
    db.execute("PRAGMA user_version = 12")
    db.commit()
    db.close()
    store = Store(path)
    assert store.digests() == [] and SCHEMA_VERSION == 18
    kept = store.add_digest(made(time.time() - 3600), made_at=time.time())
    assert store.digest(kept)["request_id"] == "made-0001"
    store.close()
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 18
    db.close()
