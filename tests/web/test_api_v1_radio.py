# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``'s radio routes: the receivers, what they take in, scans and looks, tuning and
hearing, and what was found and caught. Confirming a kind of radio is an admin token's act in
its own field, never a side effect; finds on radio that stays on this machine are left out
unless the token reads all that is kept, here; digital radio is refused at every level. The
receivers are fake and the rtl_sdr is the stand-in (``sky``): nothing real is opened, nothing
plays."""

from __future__ import annotations

import json
import logging
import stat
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.fakes import FAKES_DIR
from tests.support.radio import sky  # noqa: F401 (a fixture)
from tests.support.receivers import file_with
from tests.support.v1 import audited, call, token
from tests.support.wait import wait_for
from wavescribe.radio import service
from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.schema import validate

RADIO_TAGS = ("receivers", "radio")
BROADCAST = {
    "freq_hz": 92_400_000,
    "mhz": 92.4,
    "band": "fm",
    "label": "FM broadcast",
    "mode": "wfm",
    "privacy": "broadcast",
    "level_db": -30.0,
    "snr_db": 20.0,
    "first_heard": 1.0,
    "last_heard": 2.0,
    "times": 1,
}
PRIVATE = {
    **BROADCAST,
    "freq_hz": 446_006_250,
    "mhz": 446.00625,
    "band": "pmr446",
    "label": "PMR446, channel 1",
    "mode": "nfm",
    "privacy": "private",
}


@pytest.fixture
def node(tmp_path: Path, sky: Path):  # noqa: F811 (the fixture, imported above)
    r = Running(make_app(tmp_path, stations=file_with()))
    yield r
    r.close()


def test_each_radio_read_answers_and_fits_its_schema(node: Running) -> None:
    admin = token(node, "admin")
    params = {
        "/radio/scans": "?lo=87.5&hi=108",
        "/radio/marks": "?lo=87.5&hi=108",
        "/radio/antenna_reach": "?kind=rod&size_cm=52&place=indoors",
    }
    got = []
    for r in ROUTES:
        if r.method != "GET" or r.tag not in RADIO_TAGS:
            continue
        path = r.path.replace("{id}", "a") + params.get(r.path, "")
        status, data, _ = call(node, "GET", path, admin)
        assert status == 200, (r.key, data)
        assert validate(data, r.response) == [], (r.key, validate(data, r.response))
        got.append(r.path)
    assert {
        "/receivers",
        "/receivers/{id}",
        "/receivers/{id}/spectrum",
        "/radio",
        "/radio/heard",
        "/radio/catches",
        "/radio/scan",
        "/radio/ear",
    } <= set(got)
    assert call(node, "GET", "/receivers/zz", admin)[1]["code"] == "not_found"


def test_a_read_token_reads_what_was_found_and_nothing_of_the_receivers(node: Running) -> None:
    read = token(node, "read")
    assert call(node, "GET", "/radio/heard", read)[0] == 200
    assert call(node, "GET", "/radio/catches", read)[0] == 200
    for path in ("/receivers", "/radio", "/radio/scan", "/radio/marks"):
        status, data, _ = call(node, "GET", path, read)
        assert status == 403 and data["needs"] == "control", path
    status, data, _ = call(node, "POST", "/radio/scan", read, body={"device": "a"})
    assert status == 403 and data["needs"] == "control"


# What My setup's USB lines read in the radio view, and only where they are asked for.
USB = ("dongles", "listing", "usb_seen", "usb_held")


def test_the_radio_view_says_what_is_plugged_in_where_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sky: Path,  # noqa: F811 (the fixture, imported above)
) -> None:
    """``GET /radio`` with ``dongles`` gives what the page's view gives My setup's USB lines:
    the dongles plugged in that no receiver uses, each with what else holds it, how many the
    system sees on USB, what holds those nothing here accounts for, and why the listing failed
    when it did. Without it, a home with receivers gets none of them, as the page doesn't."""
    exe = tmp_path / "bin" / "rtl_test"  # beside the rtl_sdr stand-in, already on PATH
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES_DIR / "rtl_test.py"}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_RTL_SERIALS", "SN9")  # plugged in, and no receiver uses it
    other = {"pid": 1234, "program": "rtl_tcp", "other_wavescribe": False}
    monkeypatch.setattr(service.holders, "held_elsewhere", lambda: {"SN9": other, "SN7": other})
    node = Running(make_app(tmp_path, stations=file_with()))
    try:
        control = token(node, "control")
        status, view, _ = call(node, "GET", "/radio?dongles=true", control)
        page = node.call("GET", "/api/manage/radio?dongles=1")[1]
        assert status == 200 and {k: view.get(k) for k in USB} == {k: page.get(k) for k in USB}
        [dongle] = view["dongles"]
        assert (dongle["serial"], dongle["held_elsewhere"]) == ("SN9", other), view["dongles"]
        assert view["usb_held"] == [other], view  # SN7: plugged in, held, and listed nowhere
        assert not set(USB) & set(call(node, "GET", "/radio", control)[1])
    finally:
        node.close()


def test_a_read_token_reads_the_antenna_catalogue_and_what_an_antenna_would_give(
    node: Running,
) -> None:
    read = token(node, "read")
    status, cat, _ = call(node, "GET", "/radio/antenna_kinds", read)
    assert status == 200 and cat["region"] == "cept" and cat["antenna_groups"], cat
    status, out, _ = call(node, "GET", "/radio/antenna_reach?kind=a1090&filtered=true", read)
    assert status == 200, out
    levels = {r["band"]: r["level"] for r in out["reach"]}
    assert levels["adsb"] == "likely" and levels["fm"] == "unlikely"
    status, out, _ = call(node, "GET", "/radio/antenna_reach?kind=rod&size_cm=500", read)
    assert (status, out["code"]) == (409, "size"), out
    assert call(node, "GET", "/radio/antenna_reach?kind=rod&receiver=zz", read)[0] == 404
    assert call(node, "GET", "/radio/antenna_reach", read)[0] == 400  # kind is needed
    status, data, _ = call(node, "GET", "/radio/antennas", read)
    assert status == 403 and data["needs"] == "control"  # the antennas themselves: control


def test_finds_on_radio_that_stays_here_are_given_only_to_a_token_that_reads_all_kept(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = node.app
    monkeypatch.setattr(app.radio.catalog, "entries", lambda: [dict(BROADCAST), dict(PRIVATE)])
    app.radio._job = service.ScanJob(
        "a",
        {
            "done": 1,
            "total": 2,
            "started": 1.0,
            "signals": [dict(BROADCAST), dict(PRIVATE)],
            "error": None,
        },
        phase="sweep",
    )
    marks = {
        "marks": [
            {"id": 1, "freq_hz": 92.4e6, "privacy": "broadcast"},
            {"id": 2, "freq_hz": 446.00625e6, "privacy": "private"},
            {"id": 3, "freq_hz": 446.1e6, "privacy": None},
        ],
        "looks": [],
        "steady_ignored": 0,
        "wide_ignored": 0,
        "let_go": [446.2e6],
        "news": [
            {
                "by": "sweep",
                "receiver": None,
                "lo_hz": 80e6,
                "hi_hz": 500e6,
                "t": 1.0,
                "new": [1, 2, 3],
                "back": [],
                "still": [],
                "not_seen": [],
            }
        ],
    }
    monkeypatch.setattr(
        app.marks,
        "view",
        lambda lo, hi, receiver=None, **_: {**marks, "marks": list(marks["marks"])},
    )
    app.radio.catalog.note(446_006_250, name="Next door", note=None, tags=None)
    app.radio.catalog.note(92_400_000, name="Valley", note=None, tags=None)

    def freqs(tok: str) -> dict[str, list[float]]:
        heard = call(node, "GET", "/radio/heard", tok)[1]
        assert heard["untrusted"] is True
        out = {
            "heard": [x["freq_hz"] for x in heard["heard"]],
            "radio": [x["freq_hz"] for x in call(node, "GET", "/radio", tok)[1]["heard"]],
            "scan": [
                x["freq_hz"] for x in call(node, "GET", "/radio/scan", tok)[1]["scan"]["signals"]
            ],
            "notes": [x["freq_hz"] for x in call(node, "GET", "/radio/notes", tok)[1]["notes"]],
        }
        view = call(node, "GET", "/radio/marks?lo=80&hi=500", tok)[1]
        out["marks"] = [x["freq_hz"] for x in view["marks"]]
        out["let_go"] = view.get("let_go")
        out["news"] = [i for n in view["news"] for i in n["new"]]
        return out

    # A control or admin token gets what may leave this machine: broadcast, not private radio,
    # nor a mark of no recorded kind, nor where marks were let go.
    for tok in (token(node, "control"), token(node, "admin")):
        assert freqs(tok) == {
            "heard": [92_400_000],
            "radio": [92_400_000],
            "scan": [92_400_000],
            "notes": [92_400_000],
            "marks": [92.4e6],
            "let_go": None,
            "news": [1],
        }
    # One that reads all that is kept, here, gets it all.
    every = freqs(token(node, "admin", all_kept=True))
    assert every["heard"] == every["scan"] == [92_400_000, 446_006_250]
    assert every["notes"] == [92_400_000, 446_006_250]
    assert len(every["marks"]) == 3 and every["let_go"] == [446.2e6]
    assert every["news"] == [1, 2, 3]
    # The "everything kept" choice counts only here: from elsewhere it reads what may leave.
    elsewhere = token(node, "read", all_kept=True)
    heard = call(node, "GET", "/radio/heard", elsewhere, headers={"X-Forwarded-For": "192.0.2.7"})
    assert [x["freq_hz"] for x in heard[1]["heard"]] == [92_400_000]


def test_tuning_a_kind_that_asks_first_waits_for_its_own_confirmation_by_an_admin_token(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    from wavescribe.radio import confirmations

    control, admin = token(node, "control"), token(node, "admin")
    # Tokens given every kind: one not given private radio is refused tuning it (not_given).
    every, everything = token(node, "control", all_kept=True), token(node, "admin", all_kept=True)
    pmr = {"device": "b", "mhz": 446.00625, "language": "es-ES"}
    # Not confirmed: refused with its code, the sentence and the call that confirms it.
    status, data, _ = call(node, "POST", "/radio/tune", every, body=pmr)
    assert status == 409 and data["code"] == "acknowledge"
    assert data["confirm"] == ("POST /api/v1/radio/confirmations/private/listen (an admin token)")
    assert data["says"] == confirmations.says("private", "listen")
    # Nothing confirms as a side effect of another call, not even an admin token's.
    body = {**pmr, "acknowledge": True}
    status, data, _ = call(node, "POST", "/radio/tune", everything, body=body)
    assert status == 409 and data["code"] == "acknowledge"
    assert not any(s.id for s in node.app.config.stations if s.sdr is not None)
    # Confirming is an admin token's own call, named in the audit line.
    status, data, _ = call(node, "POST", "/radio/confirmations/private/listen", control)
    assert status == 403 and data == {**data, "code": "scope", "needs": "admin"}

    given = "POST /api/v1/radio/confirmations/{kind}/{act} 200"  # a refused one's may come late
    with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
        status, data, _ = call(node, "POST", "/radio/confirmations/private/listen", admin)
        wait_for(lambda: audited(caplog, given))
    assert status == 200 and data["given"] is True, data
    assert data["kinds"]["private"]["acts"]["listen"]["by"].startswith("token ")
    [line] = audited(caplog, given)
    assert "act=confirm" in line
    status, data, _ = call(node, "POST", "/radio/tune", control, body=pmr)
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "private", data
    status, data, _ = call(node, "POST", "/radio/tune", every, body=pmr)
    assert status == 200, data
    assert [s.privacy for s in node.app.config.stations if s.sdr is not None] == ["private"]
    # A kind that asks nothing is not found, an act it doesn't ask a bad request; taking one
    # back is an admin token's call too.
    assert call(node, "POST", "/radio/confirmations/broadcast/listen", admin)[0] == 404
    assert call(node, "POST", "/radio/confirmations/digital/listen", admin)[0] == 400
    assert call(node, "DELETE", "/radio/confirmations/private/listen", control)[0] == 403
    status, data, _ = call(node, "DELETE", "/radio/confirmations/private/listen", admin)
    assert status == 200 and data["withdrawn"] is True, data
    assert set(data["stopped"]) == {"stations", "ear", "tuned"}  # what it stopped, said
    status, data, _ = call(node, "POST", "/radio/tune", every, body={**pmr, "mhz": 446.09375})
    assert status == 409 and data["code"] == "acknowledge"


def test_a_confirmation_ticked_on_the_page_reads_back_as_the_persons(node: Running) -> None:
    """The page confirms through this API with no token: kept as the page's (``page``, which
    the page shows as given "here"), never as a program's token; a token's stays its own."""
    page = {"X-Wavescribe": "1"}
    status, data, _ = call(node, "POST", "/radio/confirmations/private/listen", headers=page)
    assert status == 200 and data["kinds"]["private"]["acts"]["listen"]["by"] == "page", data
    status, data, _ = call(node, "GET", "/radio/confirmations", headers=page)
    assert data["kinds"]["private"]["acts"]["listen"]["by"] == "page", data
    admin = token(node, "admin")
    status, data, _ = call(node, "POST", "/radio/confirmations/utility/listen", admin)
    assert status == 200 and data["kinds"]["utility"]["acts"]["listen"]["by"].startswith("token ")


def test_a_confirmation_given_by_a_command_here_reads_back_as_the_command_s(
    node: Running,
) -> None:
    """A command on this machine that sends its control key (`wavescribe token`, the agent
    tools) is given the page's rights, and what it confirms is kept as a command's (``cli``),
    as on the page's own API; the page's own stays the page's."""
    from wavescribe.control import KEY_HEADER

    key = "k" * 43
    node.server.control_key = key
    keyed = {"X-Wavescribe": "1", KEY_HEADER: key}
    status, data, _ = call(node, "POST", "/radio/confirmations/private/listen", headers=keyed)
    assert status == 200 and data["kinds"]["private"]["acts"]["listen"]["by"] == "cli", data
    page = {"X-Wavescribe": "1"}
    status, data, _ = call(node, "POST", "/radio/confirmations/utility/listen", headers=page)
    assert status == 200 and data["kinds"]["utility"]["acts"]["listen"]["by"] == "page", data


def test_digital_radio_asks_nothing_and_keeps_no_words(node: Running) -> None:
    """As on the page: a digital frequency may be tuned with nothing to confirm, since nothing
    decodes digital radio; it keeps no words, only the frequency and time of each find. A token
    given digital radio tunes it (one that isn't is refused, not_given)."""
    from wavescribe.radio import bandplan
    from wavescribe.radio.bandplan import words_days

    dab = {"device": "c", "mhz": 220.352, "language": "es-ES"}
    status, data, _ = call(node, "POST", "/radio/tune", token(node, "control"), body=dab)
    assert status == 403 and data["code"] == "not_given" and data["kind"] == "digital", data
    every = token(node, "control", all_kept=True)
    status, data, _ = call(node, "POST", "/radio/tune", every, body=dab)
    assert status == 200, data
    assert words_days("digital") == 0 and not bandplan.POLICIES["digital"].export


def test_hearing_waits_for_its_confirmation_and_looking_around_asks_nothing(
    node: Running,
) -> None:
    control, every = token(node, "control"), token(node, "control", all_kept=True)
    for path, body in (
        ("/radio/ear", {"mhz": 446.00625, "acknowledge": True}),
        ("/radio/ear/scan", {"freqs_mhz": [446.00625], "mode": "nfm", "acknowledge": True}),
    ):
        status, data, _ = call(node, "POST", path, control, body=body)
        assert status == 403 and data["code"] == "not_given", (path, data)  # not its kind
        status, data, _ = call(node, "POST", path, every, body=body)
        assert status == 409 and data["code"] == "acknowledge", (path, data)
        assert data["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
    # Looking around asks nothing, whatever the groups hold; the old withdraw route is gone.
    status, data, _ = call(
        node, "POST", "/radio/look_around", control, body={"groups": ["broadcast", "aircraft"]}
    )
    assert status == 200, data
    assert call(node, "DELETE", "/radio/look_around/confirmed/utility", control)[0] == 404
    v = call(node, "GET", "/radio/confirmations", control)[1]
    assert v["kinds"]["utility"]["acts"]["listen"] is None


def test_a_scan_sweeps_again_and_again_for_the_minutes_it_is_given(node: Running) -> None:
    control = token(node, "control")
    body = {"device": "c", "band": "fm", "watch_minutes": 2}
    status, data, _ = call(node, "POST", "/radio/scan", control, body=body)
    assert status == 200, data
    try:
        assert data["scan"]["watch_s"] == 120, data
        assert call(node, "GET", "/radio/scan", control)[1]["scan"]["watch_s"] == 120
    finally:
        call(node, "DELETE", "/radio/scan", control)


def test_receivers_are_listed_changed_and_their_spectrum_read(node: Running) -> None:
    control = token(node, "control")
    data = call(node, "GET", "/receivers", control)[1]
    assert [d["id"] for d in data["devices"]] == ["a", "b", "c"]
    assert call(node, "GET", "/receivers/b", control)[1]["serial"] == "TEST0002"
    status, data, _ = call(node, "POST", "/receivers/b", control, body={"gain_db": 30})
    assert status == 200, data
    assert call(node, "GET", "/receivers/b", control)[1]["gain_db"] == 30
    assert call(node, "GET", "/receivers/a/spectrum", control)[1] == {"spectrum": None}
    status, data, _ = call(node, "POST", "/receivers/a/move", control, body={})
    assert status == 400 and data["fields"] == ["body.center_mhz is required"]


def test_scan_events_say_how_a_scan_moves_on_without_private_finds(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    import http.client
    import json

    from wavescribe.web import feed

    monkeypatch.setattr(feed, "SCAN_S", 0.05)
    monkeypatch.setattr(feed, "KEEPALIVE_S", 0.3)
    app = node.app
    job = {
        "done": 1,
        "total": 3,
        "started": 1.0,
        "signals": [dict(BROADCAST), dict(PRIVATE)],
        "spectrum": [[1.0, 2.0]],
        "error": None,
    }
    app.radio._job = service.ScanJob("a", job, phase="sweep")
    # Scan events are a control token's, as /radio/scan is.
    status, data, _ = call(node, "GET", "/events?events=scan", token(node, "read"))
    assert status == 403 and data["needs"] == "control"

    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request(
        "GET",
        "/api/v1/events?events=scan&format=ndjson",
        headers={"Authorization": f"Bearer {token(node, 'control')}"},
    )
    resp = conn.getresponse()
    assert resp.status == 200

    def next_event() -> dict:
        line = resp.readline()
        while not line.strip():
            line = resp.readline()
        return json.loads(line)

    try:
        first = next_event()
        assert first["event"] == first["type"] == "scan"
        assert first["scan"]["done"] == 1 and "spectrum" not in first["scan"]
        assert [x["freq_hz"] for x in first["scan"]["signals"]] == [92_400_000]
        assert first["look"] is None
        job["done"] = 2  # it moves on: said once, and not again until it moves again
        second = next_event()
        assert second["scan"]["done"] == 2
    finally:
        resp.close()
        conn.close()


def test_a_looks_finds_and_counts_leave_out_what_stays_here() -> None:
    from wavescribe.radio.bandplan import Exports
    from wavescribe.web.v1.radio import _look_kinds

    look = {
        "phase": "sweep",
        "found": {"broadcast": 1, "walkie-talkies": 1},
        "signals": [dict(BROADCAST), dict(PRIVATE)],
        "runs": [],
    }
    leaving = Exports(frozenset(), frozenset({"broadcast"}))
    got = _look_kinds(leaving.classes, look, "cept")
    assert [x["freq_hz"] for x in got["signals"]] == [92_400_000]
    hidden = [g for g, n in got["found"].items() if n is None]
    assert hidden and "broadcast" not in hidden
    assert _look_kinds(None, look, "cept") is look  # all kept, here: as it is


def test_antennas_are_a_control_tokens_and_settings_an_admin_tokens_own_logged_call(
    node: Running, caplog: pytest.LogCaptureFixture
) -> None:
    from wavescribe.radio import bandplan

    control, admin = token(node, "control"), token(node, "admin")
    status, data, _ = call(
        node,
        "POST",
        "/radio/antennas",
        control,
        body={"kind": "whip", "name": "Whip", "place": "window"},
    )
    assert status == 200, data
    aid = data["antenna"]["id"] if "antenna" in data else data["id"]
    status, data, _ = call(
        node, "POST", f"/radio/antennas/{aid}", control, body={"place": "outdoors"}
    )
    assert status == 200, data
    listed = call(node, "GET", "/radio/antennas", control)[1]
    assert [a["place"] for a in listed["antennas"] if a["id"] == aid] == ["outdoors"]
    assert call(node, "POST", "/radio/antennas", control, body={"kind": "nope"})[0] == 409
    assert call(node, "DELETE", f"/radio/antennas/{aid}", control)[0] == 200

    # What is kept of a kind, and the region: settings, so an admin token's, and logged.
    body = {"text_days": 1}
    assert call(node, "POST", "/radio/policy/utility", control, body=body)[1]["needs"] == "admin"
    assert call(node, "POST", "/radio/region", control, body={"region": "cept"})[0] == 403
    with caplog.at_level(logging.INFO, logger="wavescribe.api.audit"):
        status, data, _ = call(node, "POST", "/radio/policy/utility", admin, body=body)
        assert status == 200 and data["policies"]["utility"]["text_days"] == 1, data
        assert bandplan.POLICIES["utility"].text_days == 1
        status, err, _ = call(node, "POST", "/radio/policy/broadcast", admin, body=body)
        assert (status, err["code"]) == (400, "bad_request")  # never a rule of its own
        assert call(node, "DELETE", "/radio/policy", admin)[0] == 200
        assert bandplan.POLICIES["utility"].text_days == 3
        status, data, _ = call(node, "POST", "/radio/region", admin, body={"region": "cept"})
        assert status == 200 and data["region"] == "cept", data
        assert call(node, "POST", "/radio/region", admin, body={"region": "mars"})[0] == 409
        # (a refused one is logged with its act too: its status says it was refused) The last
        # lines are written as their answers go: waited for while they are still caught.
        wait_for(
            lambda: (
                len(audited(caplog, "/radio/region", "act=region")) == 2
                and len(audited(caplog, "/radio/policy", "act=retention")) == 3
            )
        )
    assert len(audited(caplog, "/radio/policy", "act=retention")) == 3
    assert len(audited(caplog, "/radio/region", "act=region")) == 2


def test_no_route_of_the_radio_stays_the_page_s_alone() -> None:
    from wavescribe.web.v1 import parity

    assert parity.problems() == []
    radio = {k for k in parity.EXEMPT if k.split()[1].startswith(("/radio", "/receivers"))}
    assert radio == set()


def test_a_read_token_reads_the_achievements_as_the_page_shows_them(node: Running) -> None:
    """Every achievement in its order, with when it was reached or null. Only radio open to
    everyone counts towards one (radio/achievements.py), so a read token reads them all."""
    from wavescribe.radio.achievements import FIRST_WORDS, definitions

    read = token(node, "read")
    status, data, _ = call(node, "GET", "/radio/achievements", read)
    assert status == 200, data
    assert [a["id"] for a in data["achievements"]] == [a.id for a in definitions()]
    assert all(a["reached_at"] is None for a in data["achievements"])
    node.app.store._reach_achievement(FIRST_WORDS, 1_790_000_000.0)  # as Wavescribe keeps one
    data = call(node, "GET", "/radio/achievements", read)[1]
    assert data == node.call("GET", "/api/manage/radio/achievements")[1], data
    reached = {a["id"]: a["reached_at"] for a in data["achievements"]}
    assert reached[FIRST_WORDS] == 1_790_000_000.0


def test_a_receiver_set_aside_checked_and_what_happened_on_the_radio(node: Running) -> None:
    control, read = token(node, "control"), token(node, "read")
    status, data, _ = call(node, "POST", "/receivers/c/set-aside", control, body={"on": True})
    assert status == 200 and data["receiver"]["state"] == "set_aside", data
    # What would open it is refused (a station tuned to it waits instead).
    status, data, _ = call(node, "POST", "/radio/scan", control, body={"device": "c", "band": "fm"})
    assert status == 409 and data["code"] == "set_aside", data
    assert call(node, "POST", "/receivers/c/set-aside", control, body={"on": False})[0] == 200
    assert call(node, "POST", "/receivers/c/set-aside", control, body={})[0] == 400

    status, data, _ = call(node, "GET", "/radio/receivers/c/check", control)
    assert status == 200 and set(data) == {"check", "before"}, data
    assert call(node, "GET", "/radio/receivers/c/check", read)[0] == 403

    # What happened: at most a week (test_v1_radio_withheld.py: only the kinds it may be given).
    status, data, _ = call(node, "GET", "/radio/events?hours=169", control)
    assert status == 409 and data["code"] == "refused" and "a week" in data["error"], data
    status, data, _ = call(node, "GET", "/radio/events?hours=0", control)  # a value, not none
    assert status == 409 and "more than 0" in data["error"], data


def test_the_page_hears_whoever_talks_on_every_channel_of_the_airband(node: Running) -> None:
    """With no receiver holding any of them, the page asks for every channel of the band: the
    airband's 2,281 at 8.33 kHz, a body near 25 KB. Neither the list nor its body is too long;
    what answers is the ear's own reply."""
    freqs, k = [], 0
    while (f := round(118 + k * 0.00833, 5)) <= 137:
        freqs.append(f)
        k += 1
    assert len(freqs) == 2281
    body = {"freqs_mhz": freqs, "mode": "am", "acknowledge": True, "channel_khz": 8.33}
    assert len(json.dumps(body)) > 16_384
    status, data = node.call("POST", "/api/v1/radio/ear/scan", body)
    assert data.get("code") not in ("bad_request", "too_large"), data
    # the kind's own question (it isn't confirmed here), asked of the whole list
    assert (status, data["code"], data["kind"]) == (409, "acknowledge", "utility"), data
