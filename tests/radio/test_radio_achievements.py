# SPDX-License-Identifier: Apache-2.0
"""Achievements: set only by the engine's own events, and only by radio open to everyone."""

import re
import sqlite3
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import wavescribe
from wavescribe.asr import Transcript
from wavescribe.config import SdrDevice, SdrTuning, Station
from wavescribe.pipeline import Result
from wavescribe.radio import achievements
from wavescribe.radio.achievements import (
    AMATEURS_TALKING,
    FIRST_TRANSLATION,
    FIRST_WORDS,
    NAME_OFF_THE_AIR,
    OPEN,
    TWO_RECEIVERS,
    UP_WITH_THE_BIRDS,
)
from wavescribe.radio.bandplan import DEFAULT_POLICIES, PRIVACY, apply_policies, bands
from wavescribe.radio.scan import Signal
from wavescribe.segment import Utterance
from wavescribe.store import SCHEMA_VERSION, Store
from wavescribe.web import api

A = SdrDevice("a", "TEST0001", 98_300_000, 30.0)
B = SdrDevice("b", "TEST0002", 145_250_000, 30.0)
STREAM = Station("web", "Web", "nl-NL", ("de",), (), stream="http://example.test/web")
FM = Station("fm", "FM", "nl-NL", ("de",), (), sdr=SdrTuning(A, 98_600_000))
HAM = Station(
    "ham",
    "Ham",
    "nl-NL",
    ("de",),
    (),
    privacy="amateur",
    band="2m",
    sdr=SdrTuning(B, 145_500_000, mode="nfm"),
)
REMOTE = Station(
    "far", "Far", "nl-NL", ("de",), (), remote="http://node.test:8765", remote_station="fm"
)
NEEDS_CONFIRMATION = [c for c in PRIVACY if DEFAULT_POLICIES[c].needs_ack]


def today_at(hour: int, minute: int = 0) -> float:
    """A moment of today by this computer's clock, wherever the tests run: never so far from
    now that a class's retention would take its line away."""
    y, m, d = time.localtime()[:3]
    return time.mktime((y, m, d, hour, minute, 0, 0, 0, -1))


NOON, DAWN = today_at(14), today_at(5, 30)  # an afternoon, and the birds' hours


@pytest.fixture(autouse=True)
def default_policies():
    yield
    apply_policies()


def line(st: Station, t: float, text: str = "Goedemiddag allemaal", **translations: str) -> Result:
    u = Utterance(
        st.id, 1, np.zeros(1600, dtype=np.float32), t_start=t, t_end=t + 1, ready_at=t + 1.5
    )
    r = Result(st, u, Transcript(text, st.language, "fake-asr"))
    if translations:
        r.translations.update(translations)
        r.translations_model = "fake-mt"
    return r


def store_line(store: Store, st: Station, t: float, **translations: str) -> int | None:
    """A line as the pipeline's observers store it: the words, then the translations."""
    r = line(st, t, **translations)
    sid = store.add_transcript(r)
    store.add_translations(r)
    return sid


def on(st: Station, privacy: str, device: SdrDevice = B) -> Station:
    """``st`` heard as ``privacy`` on ``device``."""
    return replace(
        st,
        id=f"{st.id}-{privacy}-{device.id}",
        privacy=privacy,
        sdr=SdrTuning(device, 446_006_250, mode="nfm"),
    )


def keep_everything() -> None:
    """The user keeps the text of every kind of radio: what is stored can't be the reason
    nothing counts."""
    apply_policies({c: {"text_days": 30} for c in PRIVACY if c != "broadcast"})


# -- the definitions ---------------------------------------------------------------------------


def test_the_six_in_their_order_in_plain_words() -> None:
    defs = achievements.definitions()
    assert [d.id for d in defs] == [
        FIRST_WORDS,
        NAME_OFF_THE_AIR,
        TWO_RECEIVERS,
        AMATEURS_TALKING,
        FIRST_TRANSLATION,
        UP_WITH_THE_BIRDS,
    ]
    assert [d.title for d in defs] == [
        "First words written",
        "A name off the air",
        "Two receivers at once",
        "Amateurs talking",
        "A first translation",
        "Up with the birds",
    ]
    for d in defs:
        assert d.takes.endswith(".") and "!" not in d.title + d.takes
        assert not re.search(r"congratulat|unlock|opens?\b", d.title + d.takes, re.I)


def test_only_broadcast_and_amateur_count_and_neither_asks_first() -> None:
    assert OPEN == ("broadcast", "amateur")
    assert all(not DEFAULT_POLICIES[c].needs_ack for c in OPEN)  # the user can't change it
    assert set(PRIVACY) - set(OPEN) == {"utility", "private", "digital"}
    assert set(NEEDS_CONFIRMATION) == {"utility", "private"}  # digital: noise, nothing to hear
    # Every band whose class asks first is of a class that never counts.
    assert {b.privacy for b in bands() if DEFAULT_POLICIES[b.privacy].needs_ack} <= set(
        NEEDS_CONFIRMATION
    )


# -- the hard rule: nothing private, digital or confirm-needed ever counts ---------------------


@pytest.mark.parametrize("privacy", [*NEEDS_CONFIRMATION, "unknown"])
def test_radio_that_asks_first_sets_nothing_even_when_its_text_is_kept(
    tmp_path: Path, privacy: str
) -> None:
    keep_everything()
    store = Store(tmp_path / "w.db")
    a, b = on(FM, privacy, A), on(HAM, privacy, B)
    # Two receivers, at dawn, translated, named: every trigger there is, on this class.
    store_line(store, a, DAWN, de="Goedemiddag")
    store_line(store, b, DAWN + 5, de="Goedemiddag")
    store.achievements.names_read([a, b], {a.id: {"rds": {"ps": "NAME"}}})
    store.achievements.scan_named(
        [
            Signal(446_006_250, -30.0, 18.0, 9e3, privacy=privacy, rds={"ps": "NAME"}),
        ]
    )
    # Kept as the user asked (a class this version doesn't know is kept as private): written,
    # translated, and still counted for nothing.
    assert store.counts()["segments"] == 2
    assert all(u["translations"] for u in store.recent(a.id) + store.recent(b.id))
    assert store.achievements_reached() == {}


@pytest.mark.parametrize("privacy", NEEDS_CONFIRMATION)
def test_radio_that_asks_first_never_makes_two_receivers(tmp_path: Path, privacy: str) -> None:
    keep_everything()
    store = Store(tmp_path / "w.db")
    store_line(store, FM, NOON)  # broadcast on A
    store_line(store, on(HAM, privacy, B), NOON + 2)  # private, digital or utility on B
    assert set(store.achievements_reached()) == {FIRST_WORDS}
    store_line(store, HAM, NOON + 4)  # amateur on B: now both write what counts
    assert set(store.achievements_reached()) == {FIRST_WORDS, AMATEURS_TALKING, TWO_RECEIVERS}


def test_a_line_another_wavescribe_sent_counts_for_nothing(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    assert store_line(store, REMOTE, DAWN, de="Goedemiddag") is not None
    store.achievements.names_read([REMOTE], {REMOTE.id: {"rds": {"ps": "NAME"}}})
    assert store.achievements_reached() == {}


def test_what_isnt_written_down_counts_for_nothing(tmp_path: Path) -> None:
    apply_policies({"amateur": {"text_days": 0}})  # amateur radio shown live, never written
    store = Store(tmp_path / "w.db")
    assert store_line(store, HAM, DAWN) is None
    assert store.add_transcript(line(FM, DAWN, text="")) is None  # nothing heard
    assert store.achievements_reached() == {}


# -- each one ----------------------------------------------------------------------------------


def test_a_line_from_a_receiver_writes_the_first_words(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store_line(store, FM, NOON)
    store_line(store, FM, NOON + 30)
    assert store.achievements_reached() == {FIRST_WORDS: NOON}  # the first line's moment


def test_an_internet_station_sets_none_of_the_radio_ones(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store_line(store, STREAM, NOON)
    store_line(store, replace(STREAM, id="web2"), NOON + 1)
    assert store.achievements_reached() == {}
    store.achievements.names_read([STREAM], {STREAM.id: {"rds": {"ps": "NAME"}}})
    assert store.achievements_reached() == {}


def test_amateurs_talking_is_a_line_of_amateur_radio(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store_line(store, HAM, NOON)
    assert set(store.achievements_reached()) == {FIRST_WORDS, AMATEURS_TALKING}


def test_two_receivers_write_within_the_same_minute(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store_line(store, FM, NOON)
    store_line(store, replace(FM, id="fm2", sdr=SdrTuning(A, 98_900_000)), NOON + 5)
    assert TWO_RECEIVERS not in store.achievements_reached()  # two stations, one receiver
    store_line(store, HAM, NOON + 66)  # B, over a minute after A's newest line began
    assert TWO_RECEIVERS not in store.achievements_reached()
    store_line(store, FM, NOON + 100)  # A again, within a minute of B
    assert store.achievements_reached()[TWO_RECEIVERS] == NOON + 100


def test_a_first_translation_may_come_from_any_station(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store_line(store, STREAM, NOON)  # no translation
    assert store.achievements_reached() == {}
    store_line(store, STREAM, NOON + 10, de="Guten Tag allerseits")
    assert store.achievements_reached() == {FIRST_TRANSLATION: NOON + 10}


def test_up_with_the_birds_is_a_line_from_four_to_six_in_the_morning(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    for h, m in ((3, 59), (6, 0), (0, 30)):
        store_line(store, STREAM, today_at(h, m))
    assert store.achievements_reached() == {}
    store_line(store, STREAM, DAWN)
    assert store.achievements_reached() == {UP_WITH_THE_BIRDS: DAWN}


def test_a_name_off_the_air_from_a_running_station_or_a_scan(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    store.achievements.names_read([FM], {FM.id: {"rds": {"ps": "        "}}})
    store.achievements.names_read([FM], {"other": {"rds": {"ps": "NAME"}}})
    store.achievements.scan_named(
        [
            Signal(
                98_600_000, -30.0, 20.0, 150e3, privacy="broadcast", rds={"ps": "NAME"}, spur=True
            ),
            Signal(98_600_000, -30.0, 20.0, 150e3, privacy="broadcast", rds={"ps": None}),
        ]
    )
    assert store.achievements_reached() == {}
    store.achievements.names_read([FM], {FM.id: {"rds": {"ps": "NAME"}}})
    assert set(store.achievements_reached()) == {NAME_OFF_THE_AIR}

    other = Store(tmp_path / "o.db")
    other.achievements.scan_named(
        [Signal(98_600_000, -30.0, 20.0, 150e3, privacy="broadcast", rds={"ps": "NAME"})]
    )
    assert set(other.achievements_reached()) == {NAME_OFF_THE_AIR}


def test_reached_once_and_kept(tmp_path: Path) -> None:
    t = time.time() - 3600
    store = Store(tmp_path / "w.db")
    store_line(store, FM, t)
    store.close()
    again = Store(tmp_path / "w.db")
    store_line(again, FM, t + 500)  # a later run: the first moment stays
    assert again.prune_text(max_age_s=0) == 2  # old text goes; achievements don't
    assert again.achievements_reached()[FIRST_WORDS] == t


def test_a_failure_never_stops_the_line_being_stored(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")

    def broken(achievement_id: str, at: float) -> bool:
        raise sqlite3.OperationalError("disk I/O error")

    store.achievements = achievements.Recorder(broken)
    assert store_line(store, FM, NOON, de="Guten Tag") is not None
    assert store.recent(FM.id)[0]["translations"] == {"de": "Guten Tag"}


# -- the store and the route -------------------------------------------------------------------


def test_opens_a_version_9_database_and_adds_the_table(tmp_path: Path) -> None:
    Store(tmp_path / "w.db").close()
    old = sqlite3.connect(tmp_path / "w.db")  # make it look like a schema-9 database
    old.execute("DROP TABLE achievements")
    old.execute("PRAGMA user_version = 9")
    old.commit()
    old.close()
    store = Store(tmp_path / "w.db")
    assert store.achievements_reached() == {}
    store_line(store, FM, NOON)
    store.close()
    db = sqlite3.connect(tmp_path / "w.db")
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert [r[1] for r in db.execute("PRAGMA table_info(achievements)")] == ["id", "reached_at"]
    assert db.execute("SELECT id, reached_at FROM achievements").fetchall() == [(FIRST_WORDS, NOON)]
    db.close()


def test_the_route_lists_all_six_and_writes_none(tmp_path: Path) -> None:
    store = Store(tmp_path / "w.db")
    app = SimpleNamespace(store=store)
    path = "/api/manage/radio/achievements"
    status, out = api.dispatch(app, "GET", path, {}, None)
    assert status == 200 and [a["reached_at"] for a in out["achievements"]] == [None] * 6
    assert out["achievements"][0] == {
        "id": FIRST_WORDS,
        "title": "First words written",
        "takes": "A line of broadcast or amateur radio written down from one of your receivers.",
        "reached_at": None,
    }
    store_line(store, HAM, NOON)
    out = api.dispatch(app, "GET", path, {}, None)[1]
    assert {a["id"]: a["reached_at"] for a in out["achievements"] if a["reached_at"]} == {
        FIRST_WORDS: NOON,
        AMATEURS_TALKING: NOON,
    }
    body = {"id": UP_WITH_THE_BIRDS, "reached_at": NOON}
    for method in ("POST", "PUT", "DELETE"):
        assert api.dispatch(app, method, path, {}, body)[0] == 405
        assert api.dispatch(app, method, f"{path}/{UP_WITH_THE_BIRDS}", {}, body)[0] == 404
    assert set(store.achievements_reached()) == {FIRST_WORDS, AMATEURS_TALKING}
    no_store = api.dispatch(SimpleNamespace(store=None), "GET", path, {}, None)[1]
    assert len(no_store["achievements"]) == 6


RECEIVERS = {
    "defaults": {"language": "nl-NL", "translate_to": ["de"]},
    "radio": {
        "region": "cept",
        "policy": {"private": {"text_days": 30}},
        "confirmed": {"private": ["listen", "keep_more"]},
    },
    "device": [
        {"id": "a", "serial": "TEST0001", "center_mhz": 98.3, "gain_db": 30},
        {"id": "b", "serial": "TEST0002", "center_mhz": 445.85, "gain_db": 30},
    ],
    "station": [
        {"id": "fm", "name": "FM", "fm_mhz": 98.6, "device": "a"},
        {"id": "pmr", "name": "PMR", "mhz": 446.00625, "device": "b", "acknowledge": True},
    ],
}


def test_a_running_app_counts_its_broadcast_receiver_and_never_its_private_one(
    tmp_path: Path,
) -> None:
    from tests.support.app import Running, make_app
    from tests.support.wait import wait_for

    app = make_app(tmp_path, stations=RECEIVERS, start=["fm", "pmr"])
    assert app.config.get("pmr").privacy == "private"
    r = Running(app)
    try:
        wait_for(lambda: app.store.count().keys() >= {"fm", "pmr"})
        wait_for(lambda: FIRST_TRANSLATION in app.store.achievements_reached())
        assert all(u["translations"] for u in app.store.recent("pmr"))  # kept and translated
        status, out = r.call("GET", "/api/manage/radio/achievements")
        reached = {a["id"] for a in out["achievements"] if a["reached_at"] is not None}
        # Both receivers wrote at the same moment, but only one of them what counts.
        assert status == 200 and reached - {UP_WITH_THE_BIRDS} == {FIRST_WORDS, FIRST_TRANSLATION}
        assert r.call("POST", "/api/manage/radio/achievements", {})[0] == 405
    finally:
        r.close()


@pytest.mark.parametrize("read_by", ["scan", "running station"])
def test_the_radio_tab_notes_a_name_read_off_the_air(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read_by: str
) -> None:
    from tests.support.app import Running, make_app
    from tests.support.wait import wait_for
    from wavescribe.radio import service
    from wavescribe.radio.catalog import Catalog
    from wavescribe.radio.scan import Sweep

    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    app = make_app(tmp_path, stations=RECEIVERS)
    app._radio = service.RadioService(app, Catalog(tmp_path / "radio"))
    found: list[Signal] = []
    status: dict[str, dict] = {}

    def fake_scan(serial, start, stop, region, **kw):
        sw = Sweep(int(start), int(stop), 2500, np.linspace(start, stop, 100), np.zeros(100), 1.0)
        return sw, found

    monkeypatch.setattr(service.scanner, "scan", fake_scan)
    r = Running(app)
    monkeypatch.setattr(app.pipeline, "status", lambda: {"stations": status})

    def scan() -> None:
        body = {"device": "b", "band": "pmr446"}
        assert r.call("POST", "/api/manage/radio/scan", body)[0] == 200
        wait_for(lambda: r.call("GET", "/api/manage/radio/scan")[1]["scan"]["phase"] == "done")

    try:
        # What private radio sends counts for nothing, read either way.
        found[:] = [
            Signal(
                446_006_250, -30.0, 18.0, 9e3, band="pmr446", privacy="private", rds={"ps": "NAME"}
            )
        ]
        scan()
        status["pmr"] = {"rds": {"ps": "NAME"}}
        app.radio.adopt_rds_names()
        assert app.store.achievements_reached() == {}

        if read_by == "scan":
            status.clear()  # the private station isn't running: receiver B is free to scan
            found[:] = [
                Signal(
                    98_600_000,
                    -30.0,
                    20.0,
                    150e3,
                    band="fm",
                    privacy="broadcast",
                    rds={"ps": "NAME"},
                )
            ]
            scan()
        else:  # Radio reads the running stations' names every few seconds
            status["fm"] = {"rds": {"ps": "NAME"}}
            app.radio.adopt_rds_names()
        assert set(app.store.achievements_reached()) == {NAME_OFF_THE_AIR}
    finally:
        r.close()


def test_only_the_engines_own_events_set_them() -> None:
    """The store's write is called by the recorder alone, and the recorder only from the
    points where a line or translation is stored and where a name is read."""
    src = Path(wavescribe.__file__).parent
    calls: dict[str, set[str]] = {}
    for p in src.rglob("*.py"):
        text = p.read_text("utf-8")
        for name in (
            "_reach_achievement",
            "INTO achievements",
            "line_stored(",
            "translation_stored(",
            "names_read(",
            "scan_named(",
        ):
            if name in text:
                calls.setdefault(name, set()).add(p.relative_to(src).as_posix())
    assert calls.pop("_reach_achievement") == {"store.py"}
    assert calls.pop("INTO achievements") == {"store.py"}
    assert calls.pop("line_stored(") == {"store.py", "radio/achievements.py"}
    assert calls.pop("translation_stored(") == {"store.py", "radio/achievements.py"}
    assert calls.pop("names_read(") == {"radio/service.py", "radio/achievements.py"}
    # a scan, and a look around with several receivers, note the names they read at their end
    named = {"radio/service.py", "radio/look.py", "radio/achievements.py"}
    assert calls.pop("scan_named(") == named
    assert [m for m, pattern, _ in api.ROUTES if "achievements" in pattern.pattern] == ["GET"]
