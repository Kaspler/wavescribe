# SPDX-License-Identifier: Apache-2.0
"""Nothing a person can confirm is forbidden to them (radio/offers.py): every act on every kind
of radio has a cautious default, a warning beside its tick, and the person's own choice, made on
the page, through the API or from a terminal, recorded and withdrawable. What a fact rules out
(digital radio has no decoder) stays ruled out and is said as a fact. ``kind_rules`` tells the
page what may be offered for each kind, so the page holds no list of kinds of its own."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from tests.support.audio import silence, tone
from tests.support.pipeline import ListSource
from tests.support.radio import A, radio_app, sky, stations  # noqa: F401 (fixtures)
from tests.support.v1 import TOKEN_EVERY_S, call, token
from tests.support.wait import wait_for
from wavescribe.audio import SAMPLE_RATE, AudioChunk
from wavescribe.radio import bandplan, confirmations, kinds, offers

P = {"id": "p", "serial": "SIM00009", "center_mhz": 445.5, "gain_db": 20}
WALKIE_MHZ = 446.00625  # a PMR446 channel: private radio
WALKIE = {
    "id": "walkie",
    "name": "Our handhelds",
    "language": "nl-NL",
    "mhz": [WALKIE_MHZ],
    "device": "p",
}


class Talker(ListSource):
    """Someone speaking on the walkie-talkie every few seconds, until the station stops."""

    def __init__(self, station_id: str) -> None:
        super().__init__(station_id, np.concatenate([tone(1.5), silence(1.5)]))
        self._closed = threading.Event()

    def __iter__(self) -> Iterator[AudioChunk]:
        step = SAMPLE_RATE // 2
        while not self._closed.is_set():
            for i in range(0, len(self._audio), step):
                # Stamped by the clock, as a receiver's audio is: never ahead of it.
                yield AudioChunk(self._audio[i : i + step], t_end=time.time(), discontinuity=False)
                if self._closed.wait(0.05):
                    return

    def close(self) -> None:
        self._closed.set()


def rules(r, kind: str) -> dict:
    status, got = r.call("GET", "/api/state")
    assert status == 200
    return got["kind_rules"][kind]


def offered(rule: dict) -> dict[str, tuple[bool, str | None]]:
    return {act: (o["now"], o["after"]) for act, o in rule["offers"].items()}


def cell(now: bool = True, **given: str | None) -> dict:
    """One kind's offer for one act, as kind_rules gives it: what isn't given is None."""
    return {"now": now, "after": None, "fact": None, "setting": None, "note": None, **given}


# -- the table --------------------------------------------------------------------------------


def test_each_kind_says_what_may_be_offered_now_and_what_gives_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    got = offers.kind_rules()
    assert list(got) == list(kinds.KIND_NAMES)  # every kind, in the order the page lists them
    assert set(got["broadcast"]["offers"]) == set(offers.OFFERS)
    assert all(o == cell() for o in got["broadcast"]["offers"].values())
    assert {k: r["marks_quiet"] for k, r in got.items()} == {
        "broadcast": False,
        "amateur": False,
        "utility": False,
        "private": True,
        "digital": False,
    }
    # The defaults: private radio off and quiet until its listen is confirmed, its words shown
    # live and kept nowhere; in Caught once they are kept.
    assert offered(got["private"]) == {
        "add": (False, "listen"),
        "hear": (False, "listen"),
        "scan": (True, None),
        "watch": (False, "listen"),
        "ear": (False, "listen"),
        "caught": (False, "keep_more"),
    }
    assert got["private"]["kept"] == {
        "line": "Shown live · nothing kept",
        "days": "never",
        "sound": False,
        "leaves": False,
        "found_line": offers.found_line("private"),
    }
    assert offered(got["utility"])["caught"] == (True, None)
    assert got["utility"]["kept"]["line"] == "Words kept 3 days"
    # Digital radio: a fact, not a setting. Found and listed like anything else.
    digital = got["digital"]
    assert digital["fact"] == offers.DIGITAL_FACT
    assert digital["offers"]["scan"] == cell()
    # Heard by hand like any frequency, with the note beside Hear it: no decoder, only noise.
    assert digital["offers"]["hear"] == cell(note=offers.DIGITAL_NOTE)
    assert all(
        digital["offers"][a] == cell(False, fact=offers.DIGITAL_FACT)
        for a in ("add", "watch", "ear", "caught")
    )
    assert digital["kept"]["line"] == "Frequency and time of each find kept"
    assert digital["kept"]["days"] == "keep"  # like broadcast stations' words
    assert digital["kept"]["found_line"] is None  # its line says it
    found = {k: r["kept"]["found_line"] for k, r in got.items() if k != "digital"}
    assert found == {
        "broadcast": "The frequency and time of each find are kept as long as its words.",
        "amateur": "The frequency and time of each find are kept 7 days, as its words are.",
        "utility": "The frequency and time of each find are kept 3 days, as its words are.",
        "private": "The frequency and time of each find are shown until Wavescribe stops, and "
        "not kept.",
    }
    assert not any("where" in line.lower() for line in found.values())
    # Confirmed, each opens; nothing else changes. Its marks light up on the dial.
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    assert offered(offers.kind_rules()["private"])["add"] == (True, "listen")
    assert offers.kind_rules()["private"]["marks_quiet"] is False
    # Keeping more ticked, its words kept no days yet: Caught waits for that setting, not a
    # tick, and says so; once its words are kept, it is open.
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"keep_more": None}})
    caught = offers.kind_rules()["private"]["offers"]["caught"]
    assert caught == cell(False, setting=offers.WORDS_NOT_KEPT)
    monkeypatch.setitem(
        bandplan.POLICIES, "private", replace(bandplan.POLICIES["private"], text_days=3)
    )
    assert offers.kind_rules()["private"]["offers"]["caught"] == cell(after="keep_more")


def test_each_kind_has_a_warning_beside_its_tick() -> None:
    from wavescribe import setup

    warned = {k: n["warning"] for k, n in kinds.view().items()}
    assert set(warned) == set(kinds.KIND_NAMES) and all(warned.values())
    assert warned["private"] == (
        "Fine for your own radios. Listening to, keeping or passing on other people's "
        "conversations is against the law in many countries: check yours."
    )
    assert "passing on that a transmission was there" in warned["digital"]
    assert {k.id: k.law for k in setup.KINDS} == warned  # the first run says the same


def test_digital_radio_has_nothing_to_keep_more_of_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))
    monkeypatch.setattr(confirmations, "HELD", {})
    assert not confirmations.asks("digital", "keep_more") and confirmations.asks(
        "digital", "send_out"
    )
    chosen = bandplan.Policy(False, 5, True, False)  # its finds 5 days, and (no) sound
    assert confirmations.effective("digital", chosen) == bandplan.Policy(False, 5, False, False)
    with pytest.raises(confirmations.Refusal) as e:
        confirmations.record(lambda _m: None, "digital", "keep_more", "page")
    assert (e.value.code, str(e.value)) == ("nothing_to_keep", offers.NOTHING_TO_KEEP)
    assert bandplan.where_days("digital") is None  # its finds: like broadcast stations' words
    assert bandplan.words_days("digital") == 0  # no words, whatever its days
    assert bandplan.where_days("private") == bandplan.words_days("private") == 0


# -- the person's own walkie-talkie, all the way through the server ---------------------------


@pytest.mark.usefixtures("sky")
def test_your_own_walkie_talkie_listened_to_kept_sent_out_and_each_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.catches import PMR, caught
    from tests.support.commands import held, run
    from wavescribe.sources import open_source

    def source(s):
        return Talker(s.id) if s.id == "walkie" else open_source(s)

    r = radio_app(tmp_path, stations(devices=(A, P)), [], source_factory=source)
    store = r.app.store
    admin, reader = token(r, "admin"), token(r, "read")
    h = tmp_path / "h"

    page = r.app.hub.subscribe()  # what the page is sent as it is said

    def live() -> list[str]:
        out = []
        while not page.empty():
            item = page.get_nowait()
            if item and item[0] == "utterance":
                u = json.loads(item[1])
                if u["station"] == "walkie" and u.get("final"):
                    out.append(u["text"])
        return out

    def leaving() -> list[str]:
        status, got, _ = call(r, "GET", "/utterances", reader)
        assert status == 200, got
        got = got["utterances"]
        return [u["text"] for u in got if u["station"]["id"] == "walkie"]

    try:
        # The default: adding it waits for the person's own tick, and says the sentence.
        status, err = r.call("POST", "/api/manage/stations", {**WALKIE, "start": True})
        assert status == 400 and (err["code"], err["act"]) == ("acknowledge", "listen"), err
        assert err["says"] == confirmations.says("private", "listen")
        assert offered(rules(r, "private"))["add"] == (False, "listen")
        # 1. Listening, confirmed on the page: added, its words shown live, kept nowhere.
        status, _ = r.call("POST", "/api/v1/radio/confirmations/private/listen")
        assert status == 200 and offered(rules(r, "private"))["add"] == (True, "listen")
        status, added = r.call("POST", "/api/manage/stations", {**WALKIE, "start": True})
        assert status == 200, added
        wait_for(lambda: "walkie" in r.app.running(), 20)
        shown: list[str] = []
        wait_for(lambda: shown.extend(live()) or shown, 20)
        assert shown[0] == "Corte de água amanhã" and store.recent("walkie") == []
        assert shown[0] not in [u["text"] for u in r.call("GET", "/api/state")[1]["recent"]]
        assert rules(r, "private")["kept"]["line"] == "Shown live · nothing kept"
        # 2. Keeping more, confirmed through the API (an admin token's own call): kept, and
        # what a watch nobody kept caught of it is in Caught on the air.
        status, err, _ = call(r, "POST", "/radio/policy/private", admin, {"text_days": 3})
        assert status == 409 and (err["code"], err["act"]) == ("unconfirmed", "keep_more"), err
        assert call(r, "POST", "/radio/confirmations/private/keep_more", admin)[0] == 200
        assert call(r, "POST", "/radio/policy/private", admin, {"text_days": 3})[0] == 200
        wait_for(lambda: store.recent("walkie"), 20)
        heard_on_air = caught(
            store,
            "a-watch",
            PMR,
            time.time(),
            "trae pan",
            privacy="private",
            lang="es",
            band="pmr446",
        )
        assert heard_on_air in [u["id"] for u in r.call("GET", "/api/state")[1]["caught"]]
        rule = rules(r, "private")
        assert rule["kept"]["line"] == "Words kept 3 days" and rule["offers"]["caught"]["now"]
        assert leaving() == []  # kept here: nothing of it leaves yet
        # 3. Letting it leave, confirmed from a terminal: a reading token sees its words.
        with held(h, monkeypatch, url=f"{r.url}/"):
            code, out, _ = run(capsys, h, "radio", "confirm", "private", "send-out")
        assert code == 0 and confirmations.says("private", "send_out") in out
        assert r.call("POST", "/api/v1/radio/policy/private", {"export": True})[0] == 200
        wait_for(leaving, 20, every=TOKEN_EVERY_S)  # no faster than a token may ask
        assert rules(r, "private")["kept"]["leaves"] is True
        # Each taken back stops what it gave.
        assert call(r, "DELETE", "/radio/confirmations/private/send_out", admin)[0] == 200
        assert leaving() == [] and rules(r, "private")["kept"]["leaves"] is False
        status, got, _ = call(r, "DELETE", "/radio/confirmations/private/keep_more", admin)
        assert status == 200 and got["stopped"]["text_days"] == "never"
        wait_for(lambda: store.recent("walkie") == [], 20)  # gone within a minute: at once here
        assert heard_on_air not in [u["id"] for u in r.call("GET", "/api/state")[1]["caught"]]
        with held(h, monkeypatch, url=f"{r.url}/"):
            code, out, _ = run(capsys, h, "radio", "confirm", "private", "listen", "--withdraw")
        assert code == 0 and "Stopped: walkie." in out, out
        wait_for(lambda: "walkie" not in r.app.running(), 20)
        assert offered(rules(r, "private"))["add"] == (False, "listen")
        # Digital radio: nothing to keep more of, said as a fact, wherever it is asked.
        status, err, _ = call(r, "POST", "/radio/confirmations/digital/keep_more", admin)
        assert (status, err["code"], err["error"]) == (
            409,
            "nothing_to_keep",
            offers.NOTHING_TO_KEEP,
        )
        status, err, _ = call(r, "POST", "/radio/policy/digital", admin, {"audio": True})
        assert (status, err["code"]) == (409, "nothing_to_keep")
        assert json.dumps(r.call("GET", "/api/v1/radio/confirmations")[1]["kind_rules"]) == (
            json.dumps(rules_now := r.call("GET", "/api/state")[1]["kind_rules"])
        )
        assert call(r, "GET", "/radio/confirmations", token(r, "control"))[1]["kind_rules"] == (
            rules_now
        )
    finally:
        r.close()


# -- what was a private-only rule, now the kind's confirmation --------------------------------


def test_a_private_station_s_kept_line_is_on_its_ladder_as_utility_radio_s_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.catches import said
    from tests.support.probe import keeper, mark
    from wavescribe.config import parse_stations

    monkeypatch.setattr(
        bandplan,
        "POLICIES",
        {**bandplan.DEFAULT_POLICIES, "private": bandplan.Policy(True, 3, False, False)},
    )
    monkeypatch.setattr(
        confirmations, "CONFIRMED", {"private": {"listen": None, "keep_more": None}}
    )
    config = parse_stations(
        {"radio": {"region": "cept"}, "device": [P], "station": [WALKIE]},
        tmp_path / "stations.toml",
    )
    k = keeper(tmp_path, monkeypatch, stations=config.stations)
    k.app.running = lambda: {"walkie"}
    k.app.pipeline.sounds = lambda: {"walkie": (time.time(), None)}
    freq = round(WALKIE_MHZ * 1e6)
    k.app.store.add_transcript(
        said("walkie", freq, time.time(), "kom je eten?", privacy="private", lang="nl")
    )
    lad = k._ladder(freq, False, mark(freq, "private"), None, ["p"], k._facts())
    assert "Last heard: “kom je eten?”" in lad["rungs"][2]["says"], lad


def test_the_ear_offers_the_nearest_station_of_any_kind_it_may_hear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from wavescribe.radio.ear import NOT_KEPT_LINE, Ear

    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    on_air = [
        {"freq_hz": f, "privacy": c, "state": "active", "name": n}
        for f, c, n in (
            (445_000_000, "amateur", "Repeater"),
            (446_006_250, "private", "Our handhelds"),
            (446_050_000, "digital", "A data link"),
        )
    ]
    ear = Ear.__new__(Ear)
    ear.app = SimpleNamespace(
        marks=SimpleNamespace(
            view=lambda lo, hi, rid, kinds=None: {
                "marks": [m for m in on_air if bandplan.kind_given(kinds, m["privacy"])]
            }
        ),
        config=SimpleNamespace(stations=()),
    )
    dev = SimpleNamespace(config=SimpleNamespace(center_hz=445_500_000, sample_rate=2_400_000))
    monkeypatch.setattr(ear, "_device", lambda: ("p", dev))
    t = SimpleNamespace(freq_hz=446_100_000, mode="nfm", width_hz=12_500)
    # The default: private radio isn't offered before the person confirms listening to it;
    # digital radio never is, since it gives no sound (a fact).
    assert ear._nearest_mark(t) == {"freq_hz": 445_000_000, "name": "Repeater"}
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    assert ear._nearest_mark(t) == {"freq_hz": 446_006_250, "name": "Our handhelds"}
    # The marks a caller is given: one given amateur radio only is offered the repeater.
    assert ear._nearest_mark(t, frozenset({"amateur"})) == {
        "freq_hz": 445_000_000,
        "name": "Repeater",
    }
    # What the ear keeps is said alike for every kind: nothing, until it is added.
    assert ear._retention(None) == NOT_KEPT_LINE == "not kept until you add it"


def test_nothing_shown_to_a_person_says_what_protects_a_signal() -> None:
    """Wavescribe says what it does (it has no digital decoder), never what a signal is
    protected by: no "encrypted", "decrypt" or the like in the server's strings, the band
    plan or the page's. ``crypto`` alone is a name programs use (a browser's random numbers, a
    stream protocol), never words for a person."""
    import ast
    import re

    said = re.compile(r"(?i)crypt(?!o\b)")
    src = Path(kinds.__file__).parents[1]
    found = [
        f"{f.relative_to(src)}:{n.lineno}"
        for f in sorted(src.rglob("*.py"))
        for n in ast.walk(ast.parse(f.read_text("utf-8")))
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and said.search(n.value)
    ]
    found += [
        f"{f.relative_to(src)}:{i}"
        for f in sorted(src.rglob("*.toml"))
        for i, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if said.search(line)
    ]
    page = src.parents[1] / "frontend" / "src"
    found += [
        f"{f.relative_to(page)}:{i}"
        for f in sorted(page.rglob("*.ts*"))
        for i, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if said.search(line)
    ]
    assert found == []
    assert kinds.view()["digital"]["warning"] == (
        f"{offers.DIGITAL_FACT} In some countries even passing on that a transmission was there "
        "is restricted: check yours."
    )


# -- digital radio's days: its finds' frequency and time ----------------------------------------


@pytest.mark.parametrize(
    ("page", "days"),
    [
        ({}, None),  # no entry: the default, like broadcast stations
        ({"digital": {"text_days": 0}}, 0),  # an entry an earlier version wrote: never
        ({"digital": {"text_days": "never"}}, 0),
        ({"digital": {"text_days": 5}}, 5),
    ],
)
def test_digital_radio_s_days_are_its_default_or_as_written_and_0_writes_no_find(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: dict, days: float | None
) -> None:
    from tests.support.catalog import sig
    from wavescribe.config import parse_stations
    from wavescribe.radio.catalog import Catalog
    from wavescribe.radio.marks import Marks
    from wavescribe.radio.policies import Policies
    from wavescribe.radio.scan import Sweep
    from wavescribe.settings import apply_radio_policies

    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    base = parse_stations(stations(), tmp_path / "stations.toml")
    apply_radio_policies(base, {"radio": {"policy": page}}, Policies())
    assert bandplan.POLICIES["digital"].text_days == days == bandplan.where_days("digital")
    cat = Catalog(tmp_path / "radio")
    sw = Sweep(220_000_000, 230_000_000, 10_000, np.linspace(220e6, 230e6, 50), np.zeros(50), 3.0)
    cat.record(
        [sig(225.648, "digital"), sig(92.4)],
        serial="000001",
        start_hz=88e6,
        stop_hz=230e6,
        sweep=sw,
        now=time.time(),
    )
    written = json.loads((tmp_path / "radio" / "heard.json").read_text("utf-8"))
    [scan] = [json.loads(p.read_text("utf-8")) for p in (tmp_path / "radio").rglob("scans/*")]
    marks = Marks("cept")
    marks.seen("a", "noted", 225_648_000, 1_536_000, 20.0, time.time(), None, 0)
    from wavescribe.radio.marking import text_days

    rows = marks.rows(time.time(), text_days(None))
    on_disk = (sorted(written["entries"]), [s["mhz"] for s in scan["signals"]], len(rows))
    if days == 0:  # nothing of a digital find is written: not its frequency, not its time
        assert on_disk == (["92400000"], [92.4], 0)
        assert [e["mhz"] for e in cat.entries()] == [92.4, 225.648]  # shown for this run
    else:
        assert on_disk == (["225648000", "92400000"], [225.648, 92.4], 1)
    line = offers.kind_rules()["digital"]["kept"]["line"]
    assert (
        line
        == {
            None: "Frequency and time of each find kept",
            0: "Nothing kept",
            5: "Frequency and time of each find kept 5 days",
        }[days]
    )


@pytest.mark.usefixtures("sky")
def test_what_is_kept_is_said_and_changed_from_a_terminal_and_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run
    from wavescribe.invocation import typed

    r = radio_app(tmp_path, stations(), [])
    h = tmp_path / "h"
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            code, out, _ = run(capsys, h, "radio", "kept")
            assert code == 0 and "Private radio: Shown live · nothing kept" in out.splitlines()
            assert "Digital radio: Frequency and time of each find kept" in out.splitlines()
            # 0 is a number of days, never taken for "never": refused, and nothing changed
            code, out, err = run(capsys, h, "radio", "kept", "digital", "--days", "0")
            assert (code, out) == (1, "") and bandplan.ZERO_DAYS in err, err
            assert bandplan.POLICIES["digital"].text_days is None
            code, out, _ = run(capsys, h, "radio", "kept", "digital", "--days", "never")
            assert (code, out) == (0, "Digital radio: Nothing kept\n")
            code, out, _ = run(capsys, h, "radio", "kept", "digital", "--json")
            assert json.loads(out)["digital"]["days"] == "never"
            code, out, err = run(capsys, h, "radio", "kept", "digital", "--days", "soon")
            assert code == 2 and '"keep" or "never"' in err
            code, out, err = run(capsys, h, "radio", "kept", "private", "--days", "3")
            assert (code, out) == (1, "") and err.endswith(
                f"To confirm it: `{typed('radio confirm private keep-more')}`\n"
            )
            code, out, err = run(capsys, h, "radio", "kept", "digital", "--sound")
            assert code == 1 and offers.NOTHING_TO_KEEP in err
            code, out, _ = run(capsys, h, "radio", "kept", "amateur", "--json")
            assert json.loads(out) == {
                "amateur": {
                    "line": "Words kept 7 days",
                    "days": 7,
                    "sound": False,
                    "leaves": False,
                    "found_line": "The frequency and time of each find are kept 7 days, as its "
                    "words are.",
                }
            }
            code, out, _ = run(capsys, h, "radio", "kept", "amateur")
            assert out == (
                "Radio amateurs: Words kept 7 days\n  The frequency and time of "
                "each find are kept 7 days, as its words are.\n"
            )
        admin = token(r, "admin")
        status, err, _ = call(r, "POST", "/radio/policy/digital", admin, {"text_days": 0})
        assert status == 409 and err["error"] == bandplan.ZERO_DAYS, err
        assert bandplan.POLICIES["digital"].text_days == 0  # still "never", as set above
        status, got, _ = call(r, "POST", "/radio/policy/digital", admin, {"text_days": "keep"})
        assert status == 200 and bandplan.POLICIES["digital"].text_days is None
        assert got["policies"]["digital"]["text_days"] == "keep"  # as it was written
        assert r.app.settings.get("radio")["policy"]["digital"]["text_days"] == "keep"
        status, got, _ = call(r, "POST", "/radio/policy/digital", admin, {"text_days": "never"})
        assert got["policies"]["digital"]["text_days"] == "never"
        assert r.app.settings.get("radio")["policy"]["digital"]["text_days"] == "never"
    finally:
        r.close()
