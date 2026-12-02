# SPDX-License-Identifier: Apache-2.0
"""What happened on the radio, for a caller who may be given only some kinds of radio
(radio/history.py, ``History.view(kinds=…)``): every event of another kind is left out by its own
kind, not by the band it falls in. A band watch on aircraft and ship radio can catch a walkie-
talkie between the marine channels: its catch is private radio inside a utility band, so leaving
out private bands alone would give it away. A receiver's troubles have no frequency and stay."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.pipeline.test_pipeline import station
from tests.support.fakes.clock import FakeClock
from wavescribe.alerts import Alert
from wavescribe.asr import Transcript
from wavescribe.pipeline import Result
from wavescribe.radio import bandplan, confirmations
from wavescribe.radio.history import History
from wavescribe.radio.watch import Catch
from wavescribe.segment import Utterance
from wavescribe.store import Store

NOW = float(int(time.time()))  # the store prunes by the real clock
BETWEEN = 157_500_000  # business radio, between the marine channels: private
PMR = 446_006_250  # walkie-talkies: private
TWO_M = 145_500_000  # amateur
OPEN = frozenset({"broadcast", "amateur", "utility"})


@pytest.fixture(autouse=True)
def _private_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """Private radio confirmed for listening and keeping more, its words kept 3 days: its
    catches and alerts are in the store and in the events."""
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))
    given = confirmations.Given(None, "page")
    monkeypatch.setattr(
        confirmations, "CONFIRMED", {"private": {"listen": given, "keep_more": given}}
    )
    bandplan.apply_policies({"private": {"text_days": 3}})


def caught(store: Store, freq_hz: int, privacy: str, band: str) -> None:
    audio = np.zeros(16, np.float32)
    store.add_catch(
        Catch(freq_hz, "nfm", NOW, NOW + 6, NOW - 0.5, audio, privacy=privacy, band=band)
    )


def alerted(store: Store, freq_hz: int, privacy: str) -> None:
    """An alert on a line of ``privacy`` radio heard at ``freq_hz``, kept as serve keeps one."""
    st = replace(station("s", language="de"), privacy=privacy)
    u = Utterance("s", 1, np.zeros(16_000, np.float32), NOW + 1, NOW + 2, NOW + 2, freq_hz)
    segment = store.add_transcript(Result(st, u, Transcript("a quote", "de", "asr")))
    assert segment is not None
    when = (NOW + 1, NOW + 5)
    store.add_alert(
        Alert("r", "high", ["s"], "de", "a quote", [], *when, [segment], privacy=[privacy])
    )


def events(view: dict) -> list[dict]:
    return [e for b in view["bands"] for e in b["events"]] + view["elsewhere"]


def test_events_of_a_kind_the_caller_may_not_have_are_left_out_wherever_they_fall(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "w.db")
    h = History(store, "cept", clock=FakeClock(now=NOW + 60))
    caught(store, BETWEEN, "private", "marine")  # a marine band watch caught it
    caught(store, TWO_M, "amateur", "2m")
    alerted(store, PMR, "private")
    alerted(store, TWO_M, "amateur")
    h.seen(NOW, PMR, 12_500.0, t_end=NOW + 4, receiver="a", transmission=True)
    h.troubled("a", "unplugged", NOW + 10)

    whole = h.view(NOW - 60, NOW + 60)
    marine = next(b for b in whole["bands"] if b["band"] == "marine")
    assert marine["privacy"] == "utility"
    assert [e["privacy"] for e in marine["events"]] == ["private"]  # private, in a utility band
    assert {e["privacy"] for e in events(whole)} == {"private", "amateur"}

    some = h.view(NOW - 60, NOW + 60, kinds=OPEN)
    assert {(e["kind"], e["privacy"]) for e in events(some)} == {
        ("caught", "amateur"),
        ("alert", "amateur"),
    }
    assert [b["band"] for b in some["bands"]] == ["2m"]  # no band is listed for left-out events
    assert [r["kind"] for r in some["receivers"]] == ["unplugged"]  # a receiver's own: no kind
    assert h.view(NOW - 60, NOW + 60, kinds=None) == whole
    store.close()


def overloaded(h: History, center_hz: int, receiver: str) -> None:
    """A receiver tuned to ``center_hz`` clipped hard for a level period."""
    cfg = SimpleNamespace(id=receiver, center_hz=center_hz, sample_rate=2_400_000)
    h.level(SimpleNamespace(config=cfg), 0.2)


def test_an_event_with_a_frequency_and_no_kind_counts_as_private_or_by_where_it_was(
    tmp_path: Path,
) -> None:
    """A frequency says what kind of radio is there even when no kind was written with it: an
    overload by its receiver's centre (where the receiver is tuned), anything else as private,
    as a frequency nobody listed is. Only a receiver's troubles, which have no frequency, stay
    for everyone."""
    store = Store(tmp_path / "w.db")
    h = History(store, "cept", clock=FakeClock(now=NOW + 60))
    overloaded(h, PMR, "a")  # tuned among the walkie-talkies
    overloaded(h, 98_000_000, "b")  # tuned to broadcast FM
    find = {"kind": "seen", "t_start": NOW, "t_end": NOW + 4, "freq_hz": BETWEEN, "how": "narrow"}
    store.save_history([(None, find)])  # a find whose kind wasn't written
    h.troubled("c", "unplugged", NOW + 10)

    whole = h.view(NOW - 60, NOW + 60)
    assert sorted((e["kind"], e["freq_hz"]) for e in events(whole)) == [
        ("overload", 98_000_000),
        ("overload", PMR),
        ("seen", BETWEEN),
    ]
    some = h.view(NOW - 60, NOW + 60, kinds=OPEN)
    assert [(e["kind"], e.get("receiver")) for e in events(some)] == [("overload", "b")]
    assert [r["kind"] for r in some["receivers"]] == ["unplugged"]
    store.close()
