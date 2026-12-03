# SPDX-License-Identifier: Apache-2.0
"""The bus each line goes through under listen and serve: kept, judged, shown and, once
translated, finished, in that order; a step that fails is logged and stops none of the others."""

import logging
from pathlib import Path
from typing import Any

from wavescribe.build import Bus


class Steps:
    """The store and the alerter as the bus calls them, and the other steps: each writes its
    name down when a line reaches it."""

    def __init__(self) -> None:
        self.taken: list[str] = []

    def step(self, name: str):
        return lambda *_line: self.taken.append(name)

    def store(self) -> Any:
        store = type("Store", (), {})()
        store.add_transcript = self.step("kept")
        store.update_transcript = self.step("kept again")
        store.add_translations = self.step("translations kept")
        return store

    def alerter(self) -> Any:
        alerter = type("Alerter", (), {})()
        alerter.on_transcript = self.step("keyword rules")
        alerter.on_filtered = self.step("dropped")
        return alerter


def broken(*_line: object) -> None:
    raise RuntimeError("a step that broke")


def test_a_line_is_kept_judged_shown_then_finished_and_a_broken_step_stops_none(
    caplog,
) -> None:
    s = Steps()
    bus = Bus(
        s.store(),
        s.alerter(),
        judge=(broken, s.step("llm rules")),
        show=(broken, s.step("live line")),
        finished=(broken, s.step("final line")),
    )
    line = object()
    with caplog.at_level(logging.ERROR, logger="wavescribe.pipeline"):
        bus.heard(line)
        bus.rechecked(line)  # heard again: its final text is kept and judged now
        bus.finished(line)
    assert bus.filtered is not None
    bus.filtered(line, "lyrics")
    assert s.taken == [
        *("kept", "keyword rules", "llm rules", "live line"),
        *("kept again", "keyword rules", "llm rules", "live line"),
        *("translations kept", "final line"),
        "dropped",
    ]
    assert sum("a step that broke" in (r.exc_text or "") for r in caplog.records) == 5


def test_the_page_keeps_a_line_in_the_store_s_place_and_without_a_store_nothing_keeps_it() -> None:
    s = Steps()
    Bus(s.store(), None, keep=s.step("kept by the page"), show=(s.step("live line"),)).heard(None)
    assert s.taken == ["kept by the page", "live line"]

    s = Steps()
    bus = Bus(None, None, keep=s.step("kept by the page"), finished=(s.step("printed"),))
    bus.heard(None)
    bus.finished(None)
    assert (s.taken, bus.filtered) == (["printed"], None)


def test_a_finished_line_with_words_is_sent_on_as_it_is_kept(tmp_path: Path) -> None:
    """What sends lines on (the outputs) takes a finished line as the store gives it back,
    without where it was heard (the page's own addition); a line without words isn't sent."""
    from tests.support.pipeline import result
    from wavescribe.radio.policies import Policies
    from wavescribe.store import Store

    store = Store(tmp_path / "w.db")
    sent: list[dict] = []
    bus = Bus(store, None, send=(broken, sent.append), policies=Policies())
    line = result("a", "Corte de água amanhã", 1000.0)
    silence = result("a", "", 1002.0)
    for each in (line, silence):
        bus.heard(each)
        each.translations["en"] = f"en:{each.transcript.text}"
        bus.finished(each)
    [kept] = store.after(0)
    assert sent == [kept]
    assert kept["text"] == "Corte de água amanhã" and "label" not in kept
