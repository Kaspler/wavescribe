# SPDX-License-Identifier: Apache-2.0
"""Stored text translated afterwards, when the person asks (translate/later.py): behind live
work, stoppable, with progress, and marked as translated later. No model is loaded."""

import dataclasses
import time
from pathlib import Path

import pytest

from tests.pipeline.test_pipeline import ENTRY, PLAN, FakeTranslator, fake_pipeline, line, station
from tests.pipeline.test_store import result
from tests.pipeline.test_translation_pause import SlowTranslator, held, started
from tests.support.wait import wait_for
from wavescribe.pipeline import Plan
from wavescribe.store import Store
from wavescribe.translate import later
from wavescribe.translate.checks import UNTRANSLATABLE
from wavescribe.translate.later import LaterRefusal, LaterTranslations

HOUR = 3600.0


def kept(store: Store, sid: str, text: str, ago: float, *flags: str, **translations: str) -> int:
    """A line of station ``sid`` heard ``ago`` seconds ago, with these flags and translations."""
    r = result(sid, text, time.time() - ago, **translations)
    r.flags = flags
    segment_id = store.add_transcript(r)
    assert segment_id is not None
    if translations:
        store.add_translations(r)
    return segment_id


def said(store: Store, sid: str = "a") -> dict[str, dict]:
    return {u["text"]: u for u in store.recent(sid)}


@pytest.fixture
def store(tmp_path: Path):
    s = Store(tmp_path / "w.db")
    yield s
    s.close()


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(later, "HELD_POLL_S", 0.05)
    monkeypatch.setattr(later, "RETRY_S", 0.05)
    return monkeypatch


def running(store: Store, *stations, translator=None, plan: Plan = PLAN, factory=None):
    """A running pipeline that keeps what it hears in ``store``, and requests made on it."""
    pipeline = started(
        fake_pipeline(
            list(stations),
            plan,
            store.add_translations,
            held,
            translator_factory=factory or (lambda _e, _p: translator or FakeTranslator()),
            on_transcript=store.add_transcript,
        ),
        *stations,
    )
    return pipeline, LaterTranslations(pipeline, store)


def finished(requests: LaterTranslations, job_id: str) -> dict:
    view: dict = {}

    def ended() -> bool:
        view.update(next(r for r in requests.view() if r["id"] == job_id))
        return view["state"] in ("done", "cancelled", "failed")

    assert wait_for(ended)
    return view


# -- the store ------------------------------------------------------------------------------------


def test_the_store_finds_what_has_no_translation_and_keeps_what_comes_later(store) -> None:
    done = kept(store, "a", "traduzida", 4 * HOUR, en="translated")
    busy = kept(store, "a", "ocupada", 3 * HOUR, "untranslated:en:busy")
    half = kept(store, "a", "meio", 2 * HOUR, fr="à moitié")
    kept(store, "b", "outra", 2 * HOUR)  # another station's
    rows = store.untranslated("a", ["en", "fr"], time.time() - 5 * HOUR, time.time(), 10)
    assert [(r["id"], r["missing"]) for r in rows] == [
        (half, ["en"]),
        (busy, ["en", "fr"]),
        (done, ["fr"]),
    ]
    assert rows[1]["flags"] == ["untranslated:en:busy"]
    assert len(store.untranslated("a", ["en"], time.time() - 5 * HOUR, time.time(), 1)) == 1

    # A translation made afterwards takes the place of the flag that said why there was none.
    assert store.add_later_translations(busy, {"en": "busy"}, "mt", {"fr": "failed"}) == ["en"]
    line_ = said(store)["ocupada"]
    assert line_["translations"] == {"en": "busy"}
    assert line_["flags"] == ["translated:en:later", "untranslated:fr:failed"]
    # One translated meanwhile is not overwritten, nor marked as made later.
    assert store.add_later_translations(done, {"en": "other"}, "mt", {}) == []
    assert said(store)["traduzida"]["translations"] == {"en": "translated"}
    assert said(store)["traduzida"]["flags"] == []
    assert store.add_later_translations(99999, {"en": "gone"}, "mt", {}) == []  # pruned


# -- requests on a running pipeline ---------------------------------------------------------------


def test_a_stretch_left_untranslated_is_translated_on_request_behind_live_work(store) -> None:
    a = station("a")
    for i, ago in enumerate((3 * HOUR, 2 * HOUR, HOUR)):
        kept(store, "a", f"antes {i}", ago, "untranslated:en:busy")
    kept(store, "a", "sem modelo", 30 * 60, "untranslated:en:no_model")
    kept(store, "a", "já feita", 20 * 60, en="done already")
    mt = SlowTranslator()
    pipeline, requests = running(store, a, translator=mt)
    try:
        pipeline.ingest(line(a, "agora 1"))  # live, and the translator is on it for a while
        assert wait_for(lambda: mt.started == ["agora 1"])
        view = requests.start(a)
        assert (view["state"], view["total"], view["done"], view["languages"]) == (
            "translating",
            4,
            0,
            ["en"],
        )
        assert view["message"] == "Translating behind what is being said now: 0 of 4 lines"
        pipeline.ingest(line(a, "agora 2"))  # said while the stretch waits: it goes first
        mt.release()
        view = finished(requests, view["id"])
    finally:
        pipeline.stop()
    assert mt.started[:2] == ["agora 1", "agora 2"]
    assert mt.started[2:] == ["sem modelo", "antes 2", "antes 1", "antes 0"]  # newest first
    assert (view["state"], view["done"], view["failed"], view["gone"]) == ("done", 4, 0, 0)
    assert view["message"] == "Translated 4 lines of a"
    lines = said(store)
    for text in ("antes 0", "antes 1", "antes 2", "sem modelo"):
        assert lines[text]["translations"] == {"en": f"en:{text}"}
        assert lines[text]["flags"] == ["translated:en:later"]
    assert sorted(view["translated"]) == sorted(
        lines[t]["id"] for t in ("antes 0", "antes 1", "antes 2", "sem modelo")
    )
    # Live lines were translated live, and carry no mark of it.
    assert lines["agora 1"]["flags"] == lines["agora 2"]["flags"] == []


def test_live_lines_take_the_place_of_a_stretch_when_the_queue_is_full(store, quick) -> None:
    quick.setattr("wavescribe.pipeline.MT_QUEUE_MAX", 2)
    a = station("a")
    kept(store, "a", "antes", HOUR, "untranslated:en:busy")
    mt = SlowTranslator()
    pipeline, requests = running(store, a, translator=mt)
    try:
        pipeline.ingest(line(a, "agora 1"))
        assert wait_for(lambda: mt.started == ["agora 1"])
        job = requests.start(a)["id"]
        assert wait_for(lambda: pipeline.status()["mt_queue"] == 1)  # the stretch's line
        pipeline.ingest(line(a, "agora 2"))
        pipeline.ingest(line(a, "agora 3"))  # full: it takes the stretch's place
        mt.release()
        view = finished(requests, job)
        status = pipeline.status()
    finally:
        pipeline.stop()
    assert mt.started[:3] == ["agora 1", "agora 2", "agora 3"] and mt.started[3:] == ["antes"]
    assert status["dropped"]["mt"] == 0  # no live line made way for it
    assert (view["state"], view["done"]) == ("done", 1)


def test_a_request_can_be_stopped_and_says_how_far_it_got(store, quick) -> None:
    a = station("a")
    for i in range(3):
        kept(store, "a", f"linha {i}", HOUR - i, "untranslated:en:busy")
    mt = SlowTranslator()
    pipeline, requests = running(store, a, translator=mt)
    try:
        job = requests.start(a)["id"]
        assert wait_for(lambda: mt.started == ["linha 2"])
        assert requests.cancel(job)["state"] == "translating"  # the line under way finishes
        mt.release()
        view = finished(requests, job)
        assert requests.cancel("feedfeed") is None
    finally:
        pipeline.stop()
    assert (view["state"], view["done"], view["total"]) == ("cancelled", 1, 3)
    assert view["message"] == "Stopped after 1 of 3 lines"
    assert mt.started == ["linha 2"]
    lines = said(store)
    assert lines["linha 2"]["flags"] == ["translated:en:later"]
    assert lines["linha 0"]["flags"] == ["untranslated:en:busy"]  # still there to ask for


def test_a_request_waits_while_live_translation_is_paused(store, quick) -> None:
    a = station("a")
    kept(store, "a", "à espera", HOUR, "untranslated:en:busy")
    mt = FakeTranslator()
    pipeline, requests = running(store, a, translator=mt)
    paused = [True]
    pipeline.translations_paused = lambda: paused[0]
    try:
        job = requests.start(a)["id"]
        assert wait_for(lambda: requests.view()[0]["state"] == "held")
        assert requests.view()[0]["message"].startswith("Waiting: this ")
        assert (
            "catching up with live translation first (0 of 1 line translated)"
            in (requests.view()[0]["message"])
        )
        paused[0] = False
        view = finished(requests, job)
    finally:
        pipeline.stop()
    assert (view["state"], view["done"]) == ("done", 1)


def test_what_the_model_said_of_a_line_is_not_asked_again(store) -> None:
    class Declines(FakeTranslator):
        def translate(self, text, source, target):
            return UNTRANSLATABLE if "ruído" in text else super().translate(text, source, target)

    a = station("a")
    kept(store, "a", "recusada", 2 * HOUR, "untranslated:en:declined")
    kept(store, "a", "comentário", 2 * HOUR, "untranslated:en:remark")
    kept(store, "a", "ruído", HOUR, "untranslated:en:busy")
    kept(store, "a", "falhou", HOUR, "untranslated:en:failed")
    pipeline, requests = running(store, a, translator=Declines())
    try:
        view = requests.start(a)
        assert (view["total"], view["skipped"]) == (2, 2)
        view = finished(requests, view["id"])
    finally:
        pipeline.stop()
    assert (view["done"], view["failed"]) == (1, 1)
    assert view["message"] == "Translated 1 line of a; the model couldn't translate 1"
    lines = said(store)
    assert lines["falhou"]["flags"] == ["translated:en:later"]  # it raised before: asked again
    assert lines["ruído"]["flags"] == ["untranslated:en:declined"]  # why, this time
    assert lines["recusada"]["flags"] == ["untranslated:en:declined"]  # never asked again


def test_a_line_heard_just_now_is_left_to_live_translation(store) -> None:
    a = station("a")
    kept(store, "a", "acabou de ser dita", 60)  # no flag: live translation may be on it
    kept(store, "a", "pausada", 60, "untranslated:en:busy")  # the flag says it never will be
    kept(store, "a", "antiga", HOUR)  # older than any live line waits: never translated
    pipeline, requests = running(store, a)
    try:
        view = finished(requests, requests.start(a)["id"])
    finally:
        pipeline.stop()
    assert view["total"] == 2
    lines = said(store)
    assert lines["acabou de ser dita"]["translations"] == {}
    assert lines["pausada"]["flags"] == lines["antiga"]["flags"] == ["translated:en:later"]


def test_a_stretch_is_bounded_by_time_and_lines(store) -> None:
    a = station("a")
    for i in range(6):
        kept(store, "a", f"hora {i}", (i + 1) * HOUR, "untranslated:en:busy")
    pipeline, requests = running(store, a)
    try:
        now = time.time()
        view = requests.start(a, since=now - 4.5 * HOUR, until=now - 1.5 * HOUR, limit=2)
        assert (view["total"], view["found"]) == (2, 3)
        view = finished(requests, view["id"])
        # By default the last 24 hours.
        rest = finished(requests, requests.start(a)["id"])
    finally:
        pipeline.stop()
    assert view["message"] == "Translated 2 lines of a; 1 more in that stretch: ask again for them"
    assert rest["total"] == 4
    assert all(u["flags"] == ["translated:en:later"] for u in said(store).values())


def test_what_cant_be_asked_for_says_why(store, monkeypatch) -> None:
    a = station("a")
    mt = SlowTranslator()
    pipeline, requests = running(store, a, translator=mt)

    def refused(*args, **kwargs) -> str:
        with pytest.raises(LaterRefusal) as e:
            requests.start(*args, **kwargs)
        return e.value.code

    try:
        assert refused(a) == "nothing_untranslated"
        kept(store, "a", "recusada", HOUR, "untranslated:en:declined")
        with pytest.raises(LaterRefusal) as e:
            requests.start(a)
        assert e.value.extra == {"skipped": 1}
        assert "(1 the model couldn't translate before)" in str(e.value)
        assert refused(station("a", translate_to=())) == "no_languages"
        assert refused(station("a", translate_to=("pt",))) == "no_languages"  # its own language
        assert refused(a, since=time.time(), until=time.time() - 1) == "bad_range"
        assert refused(a, limit=0) == "bad_limit"
        assert refused(a, limit=later.MAX_LINES + 1) == "bad_limit"
        kept(store, "a", "ocupada", HOUR, "untranslated:en:busy")
        monkeypatch.setattr(later, "MAX_JOBS", 1)
        requests.start(a)
        assert refused(a) == "too_many"
    finally:
        requests.close()
        mt.release()
        pipeline.stop()
    no_mt = Plan(vad=PLAN.vad, asr=PLAN.asr, mt=None)
    pipeline, requests = running(store, a, plan=no_mt)
    try:
        assert refused(a) == "no_translator"
    finally:
        pipeline.stop()


def test_a_translator_that_fails_to_load_ends_the_request_saying_so(store) -> None:
    def broken(_e, _p):
        raise RuntimeError("out of memory")

    a = station("a")
    kept(store, "a", "ocupada", HOUR, "untranslated:en:busy")
    pipeline = started(
        fake_pipeline([a], PLAN, store.add_translations, held, translator_factory=broken), a
    )
    requests = LaterTranslations(pipeline, store)
    try:
        view = finished(requests, requests.start(a)["id"])
    finally:
        pipeline.stop()
    assert view["state"] == "failed"
    assert view["message"] == (
        "There wasn't enough free memory to load m: stop a station or "
        "close other programs, then try again; Wavescribe tries again in about a minute (0 of 1 "
        "line translated)"
    )


def test_a_station_that_chose_its_own_translator_gets_it(store) -> None:
    class Own(FakeTranslator):
        model_id = "own-mt"

        def translate(self, text, source, target):
            return f"own:{text}"

    a = station("a")
    plan = Plan(
        vad=PLAN.vad,
        asr=PLAN.asr,
        mt=PLAN.mt,
        mt_station={"a": (dataclasses.replace(ENTRY, id="own"), Path())},
    )
    kept(store, "a", "ocupada", HOUR, "untranslated:en:busy")
    pipeline, requests = running(
        store, a, plan=plan, factory=lambda e, _p: Own() if e.id == "own" else FakeTranslator()
    )
    try:
        finished(requests, requests.start(a)["id"])
    finally:
        pipeline.stop()
    assert said(store)["ocupada"]["translations"] == {"en": "own:ocupada"}
