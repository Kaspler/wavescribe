# SPDX-License-Identifier: Apache-2.0
"""The marks cap: what is let go, the count the page is given, and the places remembered, which
follow every rule the marks follow."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from wavescribe.radio import bandplan
from wavescribe.radio import marks as mk
from wavescribe.radio.marks import ACTIVE, DAY_S, Look, Marks
from wavescribe.store import Store

M = 1_000_000
LO, HI = 145.0 * M, 146.2 * M  # 2 m: amateur radio, no channels, so places are whole kHz
DAYS = {c: p.text_days for c, p in bandplan.DEFAULT_POLICIES.items()}  # amateur 7, private 0


def talk(marks: Marks, mhz: float, t: float, track: int) -> None:
    marks.seen("b", "start", mhz * M, 3_000, 20.0, t, None, track)
    marks.seen("b", "end", mhz * M, 3_000, 20.0, t, t + 2.0, track)


def settled(cap: int, monkeypatch: pytest.MonkeyPatch) -> Marks:
    """Marks with room for ``cap``, in a window looked at long enough that what appears is New."""
    monkeypatch.setattr(mk, "MARKS_MAX", cap)
    marks = Marks("cept")
    marks.landed("b", 0.0, LO, HI)
    for t in range(5, 400, 5):
        marks.look(Look("b", LO, HI, float(t)))
    return marks


def at(marks: Marks, mhz: float) -> mk.Mark:
    return next(m for m in marks.marks.values() if abs(m.freq_hz - mhz * M) <= 2_000)


def test_a_mark_let_go_at_the_cap_and_heard_again_is_the_same_mark_and_not_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marks = settled(3, monkeypatch)
    talk(marks, 145.3, 400.0, 1)
    assert at(marks, 145.3).new and marks.let_go == 0
    for i in range(3):
        talk(marks, 145.5 + i * 0.025, 500.0 + 10 * i, i + 2)
    assert 1 not in marks.marks and marks.let_go == 1
    changes = marks.seen("b", "start", 145.301 * M, 3_000, 20.0, 600.0, None, 9)  # 1 kHz off
    again = marks.marks[1]
    assert (again.freq_hz, again.first_seen, again.new) == (145_300_000, 400.0, False)
    assert [c.what for c in changes] == [ACTIVE]  # talking, and not New
    assert marks.let_go == 2  # and the one seen longest ago went in its stead


def test_the_places_kept_are_bounded_the_earliest_let_go_going_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mk, "LET_GO_MAX", 2)
    marks = settled(1, monkeypatch)
    for i, mhz in enumerate((145.3, 145.4, 145.5, 145.6)):
        talk(marks, mhz, 400.0 + 10 * i, i + 1)
    assert marks.let_go == 3  # 145.3, 145.4 and 145.5; only the last two are remembered
    talk(marks, 145.3, 500.0, 5)
    assert marks.marks[5].new  # its place, the earliest let go, was not kept
    talk(marks, 145.5, 510.0, 6)
    assert at(marks, 145.5).id == 3 and not at(marks, 145.5).new


def test_a_mark_the_person_dismissed_is_forgotten_with_its_place_when_let_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marks = settled(1, monkeypatch)
    talk(marks, 145.3, 400.0, 1)
    assert marks.dismiss(1)
    talk(marks, 145.4, 410.0, 2)
    assert marks.let_go == 1 and not [r for r in marks.rows(500.0, DAYS) if r["let_go"]]
    talk(marks, 145.3, 500.0, 3)
    assert at(marks, 145.3).id == 3 and at(marks, 145.3).new


def test_a_place_let_go_is_kept_and_forgotten_as_its_mark_would_be(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Written only while its class keeps text (amateur: 7 days; private radio: never), and let
    go when read back after that."""
    marks = settled(1, monkeypatch)
    talk(marks, 145.3, 400.0, 1)  # amateur
    talk(marks, 446.00625, 410.0, 2)  # PMR446: private
    talk(marks, 145.4, 420.0, 3)
    assert marks.let_go == 2
    assert {r["privacy"] for r in marks.rows(1000.0, DAYS) if r["let_go"]} == {"amateur"}
    assert not [r for r in marks.rows(400.0 + 8 * DAY_S, DAYS) if r["let_go"]]
    marks.drop_unkept(400.0 + 8 * DAY_S, DAYS)
    talk(marks, 145.3, 500.0, 4)
    assert at(marks, 145.3).id == 4


def test_places_let_go_are_saved_with_the_marks_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the marks' own table (``let_go``, schema 12), added to a store written before it."""
    path = tmp_path / "w.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE marks DROP COLUMN let_go")
    db.execute("PRAGMA user_version = 11")
    db.commit()
    db.close()
    marks = settled(1, monkeypatch)
    talk(marks, 145.3, 400.0, 1)
    talk(marks, 145.4, 410.0, 2)  # 1 let go
    talk(marks, 145.3, 420.0, 3)  # 1 again, and 2 let go: the place has the highest id
    store = Store(path)
    store.save_marks(marks.rows(1000.0, DAYS))
    back = Marks.restore(store.marks(), region="cept")
    store.close()
    assert list(back.marks) == [1] and back.let_go == 0
    talk(back, 145.5, 2000.0, 9)
    assert 3 in back.marks  # ids go on after the places' too
    back.seen("b", "start", 145.4 * M, 3_000, 20.0, 2001.0, None, 10)
    assert (back.marks[2].first_seen, back.marks[2].new) == (410.0, False)


def test_the_mark_being_made_is_never_the_one_let_go(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transmission is reported from when it started: a mark seen since can have been seen
    later than the new one's first sighting, and still the new one stays."""
    marks = settled(1, monkeypatch)
    talk(marks, 145.3, 400.0, 1)  # until 402
    marks.seen("b", "start", 145.4 * M, 3_000, 20.0, 401.0, None, 2)
    assert set(marks.marks) == {2} and marks.marks[2].active and marks.let_go == 1


def test_heard_between_two_places_let_go_it_is_the_nearest(monkeypatch: pytest.MonkeyPatch) -> None:
    marks = settled(1, monkeypatch)
    for i, mhz in enumerate((145.300, 145.303, 145.4)):
        talk(marks, mhz, 400.0 + 10 * i, i + 1)  # the first two let go
    marks.seen("b", "start", 145.3018 * M, 3_000, 20.0, 500.0, None, 9)  # 1.2 and 1.8 kHz away
    assert 2 in marks.marks and marks.marks[2].freq_hz == 145_303_000
