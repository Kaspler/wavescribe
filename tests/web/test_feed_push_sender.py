# SPDX-License-Identifier: Apache-2.0
"""What a push token may do counts by the token, through the feed itself: the cap on stations
it may make counts what it made, whatever its batches call their machine, another token has a
cap of its own, and a station one token made takes no other token's events."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.core.test_app import heard
from tests.support.app import Running, make_app
from tests.support.v1 import TOKEN_EVERY_S, call, token
from tests.support.wait import wait_for


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def two_tokens(node: Running) -> list[dict]:
    return [
        node.call("POST", "/api/manage/tokens", {"label": label, "scopes": ["push"]})[1]
        for label in ("one", "two")
    ]


def push_as(node: Running, tok: dict, machine: str, *events: dict) -> tuple[int, dict]:
    batch = {"type": "batch", "node": {"name": machine}, "events": list(events)}
    return node.call("POST", "/feed/v1/ingest", batch, {"Authorization": f"Bearer {tok['token']}"})


TOOK, REFUSED = (200, {"accepted": 1, "rejected": 0}), (200, {"accepted": 0, "rejected": 1})


def class_of(node: Running, sid: str) -> str:
    return next(s.privacy for s in node.app.config.stations if s.id == sid)


def test_a_push_tokens_cap_counts_what_it_made_whatever_its_batches_call_their_machine(
    node: Running, monkeypatch
) -> None:
    monkeypatch.setattr("wavescribe.app.MAX_PUSH_STATIONS_PER_NODE", 2)
    one, two = two_tokens(node)
    both = (200, {"accepted": 2, "rejected": 0})
    assert push_as(node, one, "north", heard("a"), heard("b")) == both
    assert push_as(node, one, "south", heard("c")) == REFUSED  # a new name: full
    assert push_as(node, two, "north", heard("d")) == TOOK  # its own cap
    assert node.app.settings.get("pushed_by") == {
        "north-a": one["id"],
        "north-b": one["id"],
        "north-d": two["id"],
    }


def test_a_station_one_push_token_made_takes_no_other_tokens_events(node: Running) -> None:
    one, two = two_tokens(node)

    def texts() -> list[str]:
        return [u["text"] for u in node.app.store.recent("north-a")]

    assert push_as(node, one, "north", heard("a", "Bom dia")) == TOOK
    wait_for(lambda: texts() == ["Bom dia"])
    before = class_of(node, "north-a")
    # Another token, whose batches give the same machine's name and station: refused whole,
    # its words and the class it gives the station alike.
    other = heard("a", "Outra voz")
    other["station"]["privacy"] = "private"
    status, refused = push_as(node, two, "north", other)
    assert (status, refused["code"], refused["accepted"], refused["rejected"]) == (
        409,
        "other_token",
        0,
        1,
    )
    assert class_of(node, "north-a") == before
    assert "north-a" not in (node.app.settings.get("remote_privacy") or {})
    assert node.app.settings.get("pushed_by") == {"north-a": one["id"]}
    assert push_as(node, one, "north", heard("a", "Boa tarde")) == TOOK
    wait_for(lambda: texts() == ["Bom dia", "Boa tarde"])


def test_a_station_pushed_before_owners_were_kept_takes_any_tokens_events_never_looser(
    tmp_path: Path,
) -> None:
    """Any token's events, but never the class they give the station, and their own line
    keeps the class they give only when it is stricter than the station's: a looser one would
    let words of a kind that stays here leave this machine."""

    def older(sid: str) -> dict:  # as a version that didn't keep which token made a station
        return {
            "id": f"north-{sid}",
            "name": f"{sid.upper()} (north)",
            "language": "pt-PT",
            "remote": "push",
            "remote_station": sid,
        }

    page = {"station": [older("a"), older("b")], "remote_privacy": {"north-b": "amateur"}}
    r = Running(make_app(tmp_path, page=page))
    try:
        assert (class_of(r, "north-a"), class_of(r, "north-b")) == ("broadcast", "amateur")
        stricter, looser = heard("a", "Bom dia"), heard("b", "Boa tarde")
        stricter["station"]["privacy"] = "amateur"  # radio that is kept here, never sent on
        looser["station"]["privacy"] = "broadcast"
        push = {"token": token(r, "push")}
        assert push_as(r, push, "north", stricter) == TOOK
        assert push_as(r, push, "north", looser) == TOOK

        def lines(tok: str) -> set[tuple[str, str]]:
            got = call(r, "GET", "/utterances", tok)[1]["utterances"]
            return {(u["station"]["id"], u["text"]) for u in got}

        everything = token(r, "read", all_kept=True)  # what is kept, read on this machine
        wait_for(
            lambda: lines(everything) == {("north-a", "Bom dia"), ("north-b", "Boa tarde")},
            every=TOKEN_EVERY_S,
        )
        assert lines(token(r, "read")) == set()  # what may leave: neither line
        # Each line as stored: the stricter class it was given, and its station's own.
        assert [u["privacy"] for u in r.app.store.recent("north-a")] == ["amateur"]
        assert [u["privacy"] for u in r.app.store.recent("north-b")] == ["amateur"]
        assert (class_of(r, "north-a"), class_of(r, "north-b")) == ("broadcast", "amateur")
        assert r.app.settings.get("remote_privacy") == {"north-b": "amateur"}
        assert not r.app.settings.get("pushed_by")  # nor is either the token's now
    finally:
        r.close()


def test_a_revoked_push_tokens_stations_are_freed_for_any_tokens_events_but_no_class(
    node: Running,
) -> None:
    one, two = two_tokens(node)
    assert push_as(node, one, "north", heard("a", "Bom dia")) == TOOK
    admin = token(node, "admin")
    assert call(node, "DELETE", f"/tokens/{one['id']}", admin)[:2] == (200, {"ok": True})
    assert "north-a" not in (node.app.settings.get("pushed_by") or {})

    before = class_of(node, "north-a")
    said_amateur = heard("a", "Boa tarde")
    said_amateur["station"]["privacy"] = "amateur"  # kept on its line, not the station's
    assert push_as(node, two, "north", said_amateur) == TOOK  # written, not lost
    assert class_of(node, "north-a") == before
    wait_for(
        lambda: [u["text"] for u in node.app.store.recent("north-a")] == ["Bom dia", "Boa tarde"]
    )


def test_a_test_push_into_another_tokens_station_is_refused_as_a_real_one_is(
    node: Running,
) -> None:
    one, two = two_tokens(node)
    assert push_as(node, one, "north", heard("a", "Bom dia")) == TOOK
    status, refused = push_as(node, two, "north", heard("a", "Teste", test=True))
    assert (status, refused["code"]) == (409, "other_token")  # what a real push gets
    assert push_as(node, two, "north", heard("b", "Teste", test=True)) == (
        200,
        {"accepted": 0, "rejected": 0, "test": 1},
    )  # its own: would be kept
    assert {s.id for s in node.app.config.stations if s.remote == "push"} == {"north-a"}
