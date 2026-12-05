# SPDX-License-Identifier: Apache-2.0
"""What the person confirms for each kind of radio (radio/confirmations.py): listening to radio
that isn't meant for the public, keeping more of a kind, letting it leave this Mac; once per
kind, at the moment they do it; and an earlier version's confirmations carried over."""

from __future__ import annotations

import json
import logging
import time
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from tests.support.pipeline import result
from tests.support.radio import A, radio_app, sky, stations  # noqa: F401 (fixtures)
from tests.support.wait import wait_for
from wavescribe.config import ConfigError, parse_stations, radio_policy
from wavescribe.control import load_key
from wavescribe.radio import bandplan, confirmations, scope
from wavescribe.radio.bandplan import Exports
from wavescribe.radio.policies import Policies
from wavescribe.settings import apply_radio_policies
from wavescribe.store import Store

HARBOUR = {"id": "c", "serial": "SIM00003", "center_mhz": 156.5, "gain_db": 20}
# Marine VHF (utility radio), on receiver C, as an earlier version saved it on the page.
HARBOUR_STATION = {
    "id": "harbour",
    "name": "Harbour",
    "mhz": [156.8],
    "mode": "nfm",
    "device": "c",
    "language": "de-DE",
    "acknowledge": "utility",
}


def test_what_asks_and_its_one_sentence() -> None:
    asks = {
        k: [a for a in confirmations.ACTS if confirmations.asks(k, a)] for k in bandplan.STRICTNESS
    }
    assert asks == {
        "broadcast": [],
        "amateur": ["keep_more", "send_out"],
        "utility": ["listen", "keep_more", "send_out"],
        "private": ["listen", "keep_more", "send_out"],
        "digital": ["send_out"],
    }  # nothing of it to keep more of
    # Listening says what is then kept by default, its days read from the defaults: one
    # sentence for what happens. Each opens with why Wavescribe asks: a safeguard, not a proof.
    assert confirmations.says("utility", "listen") == (
        "Some countries restrict this, so Wavescribe asks: I confirm I may listen to aircraft "
        "and ship radio where I am and keep its transcript on this Mac for "
        f"{bandplan.DEFAULT_POLICIES['utility'].text_days:g} days, and I take responsibility "
        "for it."
    )
    assert confirmations.says("private", "listen") == (  # nothing of it kept by default
        "Some countries restrict this, so Wavescribe asks: I confirm I may listen to "
        "walkie-talkies, business radio and unlisted frequencies where I am, and I take "
        "responsibility for it."
    )
    assert "walkie-talkies, business radio and unlisted frequencies" in confirmations.says(
        "private", "send_out"
    )
    assert confirmations.says("digital", "send_out") == (
        "Some countries restrict this, so Wavescribe asks: I confirm I may let the frequencies "
        "and times at which Wavescribe found digital radio leave this Mac, to the people and "
        "programs I send them to, and I take responsibility for it."
    )
    assert all(
        confirmations.says(k, a).startswith(confirmations.ASKS_BECAUSE)
        for k in bandplan.STRICTNESS
        for a in confirmations.ACTS
        if confirmations.asks(k, a)
    )


def test_a_new_wording_keeps_every_confirmation_given() -> None:
    """A confirmation is its kind, act, time and who, never the sentence or a hash of it: a
    new wording neither asks again nor drops one given before."""
    saved: dict = {"radio": {"confirmed": {"utility": {"listen": {"at": 1.0, "by": "page"}}}}}

    def update(mutate):  # Settings.update, in memory
        mutate(saved)

    try:
        confirmations.load({}, saved["radio"])
        assert confirmations.confirmed("utility", "listen")
        assert confirmations.record(update, "utility", "keep_more", "page")
        assert saved["radio"]["confirmed"]["utility"]["keep_more"].keys() == {"at", "by"}
        assert saved["radio"]["confirmed"]["utility"]["listen"] == {"at": 1.0, "by": "page"}
    finally:
        confirmations.load({}, {})


def test_digital_and_a_sweep_ask_nothing_and_listening_asks_once_per_kind() -> None:
    radio_policy(220_352_000, "nfm", "cept", False, "DAB")  # noise, no decoder: asks nothing
    private = [o.group.id for o in scope.offered("cept") if "private" in o.classes]
    assert private and scope.scope(private, "cept").looked  # a sweep: where, not what
    with pytest.raises(ConfigError) as e:
        radio_policy(156_800_000, "nfm", "cept", False, "Harbour")
    assert e.value.code == "acknowledge"
    assert e.value.extra["act"] == "listen" and "I confirm I may listen" in e.value.extra["says"]
    assert e.value.extra["confirm"] == "POST /api/v1/radio/confirmations/utility/listen"
    confirmations.CONFIRMED["utility"] = {"listen": confirmations.Given(1.0, "page")}
    radio_policy(156_800_000, "nfm", "cept", False, "Harbour")  # confirmed for the kind
    with pytest.raises(ConfigError):
        radio_policy(446_006_250, "nfm", "cept", False, "PMR446")  # another kind asks


def test_more_kept_or_sent_out_waits_for_its_confirmation() -> None:
    assert confirmations.wanted("utility", {"text_days": 30}) == ["keep_more"]
    assert confirmations.wanted("utility", {"text_days": 1}) == []
    assert confirmations.wanted("amateur", {"text_days": "keep"}) == []  # words: not restricted
    assert confirmations.wanted("amateur", {"audio": True}) == ["keep_more"]
    assert confirmations.wanted("private", {"export": True}) == ["send_out"]
    assert confirmations.wanted("broadcast", {"export": True, "audio": True}) == []

    base = parse_stations(
        {"radio": {"policy": {"utility": {"text_days": 30, "audio": True, "export": True}}}},
        Path("stations.toml"),
    )
    now = {"version": confirmations.VERSION}  # this version's settings: no upgrade to hold for
    apply_radio_policies(base, {"radio": {"confirmed": now}}, Policies())
    assert (
        bandplan.POLICIES["utility"].text_days,
        bandplan.POLICIES["utility"].audio,
        bandplan.POLICIES["utility"].export,
    ) == (3, False, False)  # clamped: nothing confirmed
    assert confirmations.held("utility") == {"text_days": 30, "audio": True, "export": True}
    apply_radio_policies(
        base,
        {
            "radio": {
                "confirmed": {
                    **now,
                    "utility": {
                        "keep_more": {"at": 1.0, "by": "page"},
                        "send_out": {"at": 1.0, "by": "page"},
                    },
                }
            }
        },
        Policies(),
    )
    assert (
        bandplan.POLICIES["utility"].text_days,
        bandplan.POLICIES["utility"].audio,
        bandplan.POLICIES["utility"].export,
    ) == (30, True, True)
    assert confirmations.held("utility") == {}


def test_alerts_on_radio_not_meant_for_the_public_stay_here_until_it_may_leave() -> None:
    alert = {"rule": "fire", "stations": ["harbour"], "privacy": ["utility"], "quote": "fire"}
    amateur = {**alert, "stations": ["club"], "privacy": ["amateur"]}
    leaving = bandplan.exports([])
    assert leaving.alert(alert) is None  # not even that something was said
    assert leaving.alert(amateur) is not None and not leaving.alert(amateur)["quote"]
    confirmations.CONFIRMED["utility"] = {"send_out": confirmations.Given(1.0, "page")}
    assert bandplan.exports([]).alert(alert) is not None  # leaves, without its words
    assert Exports(frozenset(), frozenset()).alert(alert) is not None  # nothing silenced


def test_an_alert_heard_on_broadcast_too_leaves_without_naming_what_stays_here() -> None:
    from tests.support.pipeline import station

    news, harbour = station("news"), replace(station("harbour"), privacy="utility")
    mixed = {
        "rule": "fire",
        "stations": ["harbour", "news"],
        "privacy": ["utility", "broadcast"],
        "quote": "fire",
        "terms": ["fire"],
    }
    shown = bandplan.exports([news, harbour]).alert(mixed)
    assert shown is not None and shown["quote"] == "" and shown["terms"] == []
    assert shown["stations"] == ["news"] and shown["privacy"] == ["broadcast"]
    # Once utility may leave, the alert says where it was heard, still without words (utility
    # text doesn't leave by default).
    confirmations.CONFIRMED["utility"] = {"send_out": confirmations.Given(1.0, "page")}
    shown = bandplan.exports([news, harbour]).alert(mixed)
    assert shown["stations"] == ["harbour", "news"] and shown["privacy"] == ["utility", "broadcast"]
    assert shown["quote"] == ""


def test_the_stations_file_may_confirm_and_only_it_takes_that_back() -> None:
    base = parse_stations({"radio": {"confirmed": {"utility": ["listen"]}}}, Path("stations.toml"))
    apply_radio_policies(base, {}, Policies())
    assert confirmations.CONFIRMED["utility"]["listen"].by == "stations file"
    with pytest.raises(confirmations.Refusal) as e:
        confirmations.withdraw(lambda _m: None, "utility", "listen", "page")
    assert e.value.code == "in_file"
    with pytest.raises(ConfigError):
        parse_stations({"radio": {"confirmed": {"broadcast": ["listen"]}}}, Path("s.toml"))


@pytest.mark.usefixtures("sky")
def test_a_new_home_says_nothing_of_an_earlier_version(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="wavescribe.app")
    r = radio_app(tmp_path, stations(devices=(A,)), [])
    try:
        saved = tomllib.loads((tmp_path / "node" / "ui.toml").read_text())
        assert confirmations.migrated(saved)  # stamped: never carried over later either
        assert not [m for m in caplog.messages if "earlier version" in m]
    finally:
        r.close()


@pytest.mark.usefixtures("sky")
def test_an_earlier_version_s_confirmations_carry_over(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The upgrade: a utility station confirmed on the page, utility text sent out and kept
    30 days. Listening carries over, and the log names the kinds; sending out stops with its
    line until confirmed; the text kept is held, never deleted by the upgrade."""
    caplog.set_level(logging.INFO, logger="wavescribe.app")
    root = tmp_path / "node"
    root.mkdir()
    (root / "ui.toml").write_text(
        '[[station]]\nid = "harbour"\nname = "Harbour"\nmhz = [156.8]\nmode = "nfm"\n'
        'device = "c"\nlanguage = "de-DE"\nacknowledge = "utility"\n\n'
        "[radio.policy.utility]\nexport = true\ntext_days = 30\n\n"
        '[radio.look_around]\ngroups = ["broadcast"]\nconfirmed = ["private"]\n'
    )
    r = radio_app(tmp_path, stations(devices=(A, HARBOUR)), ["harbour"])
    try:
        saved = tomllib.loads((root / "ui.toml").read_text())
        assert saved["radio"]["confirmed"]["utility"]["listen"]["by"] == "earlier version"
        assert saved["radio"]["confirmed"]["private"]["listen"]["by"] == "earlier version"
        assert "send_out" not in saved["radio"]["confirmed"]["utility"]
        assert "keep_more" not in saved["radio"]["confirmed"]["utility"]
        assert "confirmed" not in saved["radio"]["look_around"]
        assert "acknowledge" not in saved["station"][0]  # kept for the kind, not the station
        assert [m for m in caplog.messages if "earlier version" in m] == [
            "radio confirmations: from an earlier version, listening is confirmed for "
            "private, utility, each confirmed on a station or for looking around then"
        ]
        wait_for(lambda: "harbour" in r.app.running())  # still listening, as before
        assert not bandplan.POLICIES["utility"].export  # stopped leaving…
        assert bandplan.POLICIES["utility"].text_days == 30  # …and nothing kept is deleted
        lines = r.app.status_view()["radio_waiting"]
        assert [w["line"] for w in lines] == [
            "Aircraft and ship radio no longer leaves this Mac until you confirm you may pass "
            "it on.",
            "You keep aircraft and ship radio for 30 days: confirm you may, or it goes back to "
            "3 days.",
        ]
        # Confirming puts it into effect at once; the migration isn't made twice.
        status, got = r.call("POST", "/api/v1/radio/confirmations/utility/send_out")
        assert status == 200 and got["given"], got
        assert bandplan.POLICIES["utility"].export
        assert [w["act"] for w in r.app.status_view()["radio_waiting"]] == ["keep_more"]
        assert not confirmations.migrate(tomllib.loads((root / "ui.toml").read_text()), [])
        # Back to 3 days answers what was held.
        status, got = r.call("POST", "/api/v1/radio/policy/utility", {"text_days": 3})
        assert status == 200, got
        assert r.app.status_view()["radio_waiting"] == []
    finally:
        r.close()


def _heard(sid: str, privacy: str, age_days: float):
    """A line heard on ``privacy`` radio ``age_days`` ago."""
    r = result(sid, f"{privacy}, {age_days} days ago", time.time() - age_days * 86400)
    r.station = replace(r.station, privacy=privacy)
    return r


def test_an_upgrade_holds_what_the_stations_file_kept_longer(tmp_path: Path) -> None:
    """The stations file of an earlier version kept utility radio for 30 days and private radio
    as long as the store keeps text; no keep_more was ever asked. The upgrade holds both, says
    what waits, and the next prune deletes nothing."""
    raw = stations(devices=(A, HARBOUR))
    raw["radio"]["policy"] = {"utility": {"text_days": 30}, "private": {"text_days": "keep"}}
    r = radio_app(tmp_path, raw, [])
    try:
        saved = tomllib.loads((tmp_path / "node" / "ui.toml").read_text())
        assert saved["radio"]["held"] == {"utility": 30, "private": "keep"}
        assert bandplan.POLICIES["utility"].text_days == 30
        assert bandplan.POLICIES["private"].text_days is None  # not 0: its words are still written
        waiting = r.app.status_view()["radio_waiting"]
        assert {w["kind"] for w in waiting if w["act"] == "keep_more"} == {"utility", "private"}
        r.app.store._next_text_prune = float("inf")
        r.app.store.add_transcript(_heard("harbour", "utility", 10))
        r.app.store.add_transcript(_heard("walkie", "private", 400))
        assert r.app.store.prune_short_lived() == 0
        assert len(r.app.store.recent("harbour")) == 1 and len(r.app.store.recent("walkie")) == 1
    finally:
        r.close()


def test_before_serve_carries_it_over_the_text_kept_is_held_in_memory(tmp_path: Path) -> None:
    """``wavescribe listen`` run first after the upgrade, before serve has written the carry-over:
    the same holds apply, in memory only, so nothing kept is cut meanwhile."""
    raw = stations()
    raw["radio"]["policy"] = {"utility": {"text_days": 30}, "digital": {"text_days": 5}}
    base = parse_stations(raw, tmp_path / "stations.toml")
    page: dict = {}  # no config/ui.toml yet
    apply_radio_policies(base, page, Policies())
    assert page == {}  # nothing written here
    assert (
        bandplan.POLICIES["utility"].text_days == 30 and bandplan.POLICIES["digital"].text_days == 5
    )
    store = Store(tmp_path / "w.db")
    try:
        store._next_text_prune = float("inf")
        store.add_transcript(_heard("harbour", "utility", 10))
        store.add_transcript(_heard("dab", "digital", 2))
        assert store.prune_short_lived() == 0
        # Digital radio gives no words: whatever its days, nothing it "said" is written.
        assert len(store.recent("harbour")) == 1 and len(store.recent("dab")) == 0
    finally:
        store.close()
    # Once carried over with nothing held (a later file asking more), the default holds until
    # the person confirms keeping more: never assumed.
    apply_radio_policies(
        base, {"radio": {"confirmed": {"version": confirmations.VERSION}}}, Policies()
    )
    # Digital radio's days, which keep no words, are its finds' frequency and time: kept as
    # written, since keeping them asks nothing.
    assert (
        bandplan.POLICIES["utility"].text_days == 3 and bandplan.POLICIES["digital"].text_days == 5
    )


@pytest.mark.usefixtures("sky")
def test_taking_listening_back_says_what_it_stopped(tmp_path: Path) -> None:
    root = tmp_path / "node"
    root.mkdir()
    (root / "ui.toml").write_text(
        '[[station]]\nid = "harbour"\nname = "Harbour"\nmhz = [156.8]\nmode = "nfm"\n'
        'device = "c"\nlanguage = "de-DE"\nacknowledge = true\n'
    )
    r = radio_app(tmp_path, stations(devices=(A, HARBOUR)), ["harbour"])
    try:
        wait_for(lambda: "harbour" in r.app.running())
        assert confirmations.CONFIRMED["utility"]["listen"].by == "page"
        status, got = r.call("DELETE", "/api/v1/radio/confirmations/utility/listen")
        assert status == 200 and got["withdrawn"], got
        assert got["stopped"]["stations"] == ["harbour"]
        wait_for(lambda: "harbour" not in r.app.running())
        listed = next(s for s in r.app.stations_view() if s["id"] == "harbour")
        assert listed["disabled"]
        status, got = r.call("POST", "/api/v1/stations/harbour/start")
        confirm = "POST /api/v1/radio/confirmations/utility/listen (an admin token)"
        assert (status, got["code"], got["confirm"]) == (409, "unconfirmed", confirm), got
        # Keeping more of it, or letting it leave, asks for its own confirmation.
        status, got = r.call("POST", "/api/v1/radio/policy/utility", {"export": True})
        assert status == 409 and (got["code"], got["act"]) == ("unconfirmed", "send_out"), got
        assert got["says"] == confirmations.says("utility", "send_out")
        assert (
            got["confirm"] == "POST /api/v1/radio/confirmations/utility/send_out (an admin token)"
        )
        status, got = r.call("POST", "/api/v1/radio/confirmations/utility/listen")
        assert status == 200 and got["kinds"]["utility"]["acts"]["listen"]["by"] == "page"
        listed = next(s for s in r.app.stations_view() if s["id"] == "harbour")
        assert not listed["disabled"]
        status, got = r.call("POST", "/api/v1/radio/confirmations/broadcast/listen")
        assert status == 404, got
    finally:
        r.close()


@pytest.mark.usefixtures("sky")
def test_choosing_where_to_look_around_asks_nothing(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(), [])
    try:
        private = [g["id"] for g in r.app.radio.view()["groups"] if "private" in g["classes"]]
        assert private
        status, got = r.call("POST", "/api/v1/radio/look_around", {"groups": private})
        assert status == 200, got
        assert set(private) <= set(got["look_around"]["looked"])
    finally:
        r.close()


def test_an_old_file_s_quote_in_alerts_is_left_out(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="wavescribe.radio.bandplan"):
        out = bandplan.check_policies(
            {"utility": {"quote_in_alerts": True, "text_days": 1}}, "an old file"
        )
    assert out == {"utility": {"text_days": 1}}
    assert "quote_in_alerts is no longer used" in caplog.text


@pytest.mark.usefixtures("sky")
def test_the_command_confirms_and_takes_back_through_the_running_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.support.commands import held, run

    r = radio_app(tmp_path, stations(), [])
    h = tmp_path / "h"
    try:
        with held(h, monkeypatch, url=f"{r.url}/"):
            r.server.control_key = load_key(h / "data", create=True)  # run in its home
            code, out, _ = run(capsys, h, "radio", "confirm", "utility", "listen")
            assert (code, out) == (0, f'Confirmed: "{confirmations.says("utility", "listen")}"\n')
            assert confirmations.CONFIRMED["utility"]["listen"].by == "cli"
            code, out, _ = run(capsys, h, "radio", "confirm", "utility", "listen")
            assert out.startswith("Confirmed already: ")
            code, out, _ = run(capsys, h, "radio", "confirm", "utility", "listen", "--withdraw")
            assert out.splitlines() == [
                f'Taken back: "{confirmations.says("utility", "listen")}"',
                "Nothing of it was playing.",
                confirmations.taking_back("utility", "listen"),
            ]
            code, out, _ = run(capsys, h, "radio", "confirm", "private", "send-out", "--json")
            answer = json.loads(out)
            assert code == 0 and answer["kinds"]["private"]["acts"]["send_out"]["by"] == "cli"
            code, out, err = run(capsys, h, "radio", "confirm", "amateur", "listen")
            assert (code, out) == (1, "") and "asks nothing" in err
    finally:
        r.close()


def test_each_kind_of_radio_has_one_name_everywhere(tmp_path: Path) -> None:
    """One table (radio/kinds.py): the confirmations' sentences, the first run's kinds and the
    page (``kind_names`` in the confirmations and in /api/state) read it."""
    from wavescribe import setup
    from wavescribe.radio import kinds

    names = kinds.view()
    assert list(names) == ["broadcast", "amateur", "utility", "digital", "private"]
    assert {k: n["label"] for k, n in names.items()} == {
        "broadcast": "Broadcast radio",
        "amateur": "Radio amateurs",
        "utility": "Aircraft and ship radio",
        "digital": "Digital radio",
        "private": "Private radio",
    }
    assert names["broadcast"]["name"] == "broadcast radio"
    # The sentences keep their words: the names in them are the table's, unchanged.
    assert confirmations.NAMES == {
        "amateur": "radio amateurs",
        "utility": "aircraft and ship radio",
        "private": "walkie-talkies, business radio and unlisted frequencies",
        "digital": "digital radio",
    }
    assert [(k.id, k.name, k.words) for k in setup.KINDS] == [
        (k, n["label"], n["words"]) for k, n in names.items()
    ]
    assert (kinds.name("utility"), kinds.label("private")) == (
        "aircraft and ship radio",
        "Private radio",
    )
    assert kinds.name("no-such-kind") == kinds.label("no-such-kind") == "no-such-kind"
    # No server sentence makes a kind's name from its id ("utility radio"): they take the table's.
    import re

    made = re.compile(r"\{[^{}]*(cls|privacy|kind)[^{}]*\}[ -]radio\b")
    src = Path(kinds.__file__).parents[1]
    found = [
        f"{f.relative_to(src)}:{n}"
        for f in sorted(src.rglob("*.py"))
        for n, line in enumerate(f.read_text().splitlines(), 1)
        if made.search(line)
    ]
    assert found == []
    r = radio_app(tmp_path, stations(), [])
    try:
        for path in ("/api/v1/radio/confirmations", "/api/state"):
            status, got = r.call("GET", path)
            assert status == 200 and got["kind_names"] == names, path
            assert list(got["kind_names"]) == list(names), path  # in the order to list them
    finally:
        r.close()


def test_a_draft_that_confirms_a_kind_and_is_never_saved_leaves_listening_to_it_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each page change is tried on a copy of the settings before it is saved. A copy that
    confirms a kind of radio and is never saved confirms nothing: listening to that kind is
    still refused."""
    import os

    from tests.support.app import Running, make_app

    stand_in = tmp_path / "bin" / "rtl_sdr"  # no real receiver opens, whatever is let through
    stand_in.parent.mkdir()
    stand_in.write_text("#!/bin/sh\nexit 1\n")
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}")
    node = Running(make_app(tmp_path))
    try:
        node.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
        dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
        assert node.call("POST", "/api/v1/receivers", dongle)[0] == 200
        draft = node.app.settings.snapshot()
        given = {"listen": {"at": 1.0, "by": "page"}}
        draft.setdefault("radio", {}).setdefault("confirmed", {})["private"] = given
        node.app._effective(draft)  # tried, as a change is before it is saved; never saved
        status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.00625})
        assert status == 409 and err["code"] == "acknowledge", err
        assert not node.app.policies.now().confirmed("private", "listen")
    finally:
        node.app.live.close_all()
        node.close()
