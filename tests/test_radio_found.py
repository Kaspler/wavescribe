# SPDX-License-Identifier: Apache-2.0
"""Found: every place where something was found, by itself, with what was learnt about it, and
the places saved by hand to look at later; saved is not listened to. One list over the marks,
the heard catalogue and the notes, the same on the page, in the API and from the command line;
a token gets only the kinds of radio it may be given."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.radio import found, ladder, service
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.marks import Found, Marks
from wavescribe.radio.probe import Target
from wavescribe.store import Store

MARKS = [
    {
        "id": 1,
        "freq_hz": 92_400_000,
        "kind": "wide",
        "width_hz": 180_000,
        "band": "fm",
        "privacy": "broadcast",
        "ladder": {"short": "music"},
        "name": None,
        "state": "here",
        "new": True,
        "first_seen": 100.0,
        "last_seen": 200.0,
        "last_active": None,
    },
    {
        "id": 2,
        "freq_hz": 145_500_000,
        "kind": "narrow",
        "width_hz": 12_500,
        "band": "2m",
        "privacy": "amateur",
        "ladder": {"short": None},
        "name": None,
        "state": "quiet",
        "new": False,
        "first_seen": 300.0,
        "last_seen": 310.0,
        "last_active": 310.0,
    },
]
HEARD = [
    {
        "freq_hz": 92_412_000,
        "first_heard": 50.0,
        "last_heard": 200.0,
        "name": "VALLEY",
        "mode": "wfm",
        "band": "fm",
        "privacy": "broadcast",
    },  # within the wide mark's reach
    {
        "freq_hz": 98_300_000,
        "first_heard": 400.0,
        "last_heard": 400.0,
        "mode": "wfm",
        "band": "fm",
        "privacy": "broadcast",
        "missing": True,
    },  # the last scan there missed it
]
NOTES = {
    145_500_000: {"freq_hz": 145_500_000, "saved": 500.0, "note": "club net"},
    433_500_000: {"freq_hz": 433_500_000, "saved": 600.0, "name": "gate"},
    99_000_000: {"freq_hz": 99_000_000, "name": "only a name"},  # a note, not saved
}


def test_one_row_a_place_newest_first_with_what_was_learnt_and_what_was_saved() -> None:
    rows = found.rows(MARKS, HEARD, NOTES, "cept")
    assert [r["id"] for r in rows] == [433_500_000, 98_300_000, 145_500_000, 92_400_000]
    saved, gone, net, valley = rows
    assert (valley["words"], valley["name"], valley["mark"], valley["first_seen"]) == (
        "music",
        "VALLEY",
        1,
        50.0,
    )
    assert (valley["state"], valley["new"], valley["saved"]) == ("here", True, None)
    assert (gone["state"], gone["mark"], gone["kind"]) == ("ghost", None, "wide")
    assert net["saved"] == {"t": 500.0, "name": None, "note": "club net"}
    assert found.saved_at(rows, 433_500_000) is saved and found.saved_at(rows, 145_500_000) is net
    assert (net["state"], net["mark"]) == ("quiet", 2)
    assert (saved["state"], saved["mark"], saved["saved"]["name"], saved["words"]) == (
        "saved",
        None,
        "gate",
        "gate",
    )
    assert saved["privacy"] and saved["first_seen"] == 600.0
    page = found.page(rows, band="fm", limit=1)
    assert (page["total"], page["limit"], [r["id"] for r in page["found"]]) == (2, 1, [98_300_000])
    assert not any(k.startswith("_") for r in page["found"] for k in r)


def test_what_a_short_listen_heard_is_kept_with_its_find_and_read_back(tmp_path: Path) -> None:
    marks = Marks("cept")
    marks.swept([Found(145_500_000, 8e3, 20.0, False), Found(145_550_000, 8e3, 20.0, False)], 10.0)
    talk, other = sorted(marks.marks.values(), key=lambda m: m.freq_hz)
    marks.describe(talk.id, sound=ladder.Sound("speech"))
    marks.describe(other.id, sound=ladder.Sound("listening"))  # not long enough: not kept
    store = Store(tmp_path / "w.db")
    try:
        store.save_marks(marks.rows(20.0))
        rows = store.marks()
    finally:
        store.close()
    assert {r["freq_hz"]: r["sound"] for r in rows} == {145_500_000: "speech", 145_550_000: None}
    again = Marks.restore(rows, region="cept")
    assert again.marks[talk.id].sound == ladder.Sound("speech")
    assert again.marks[other.id].sound is None


@pytest.fixture
def node(tmp_path: Path):
    n = Running(make_app(tmp_path))
    n.app._radio = service.RadioService(n.app, Catalog(tmp_path / "radio"))
    try:
        yield n
    finally:
        n.close()


def test_the_page_saves_lists_forgets_and_checks_places(node: Running, monkeypatch) -> None:
    keeper = node.app.marks
    keeper.marks.swept([Found(145_500_000, 8e3, 20.0, False)], 1000.0)
    keeper._heard(Target(145_500_000, "nfm"), True, False)  # a probe heard speech there
    [m] = keeper.marks.marks.values()
    assert m.sound == ladder.Sound("speech")
    status, got = node.call(
        "POST", "/api/manage/radio/found", {"mhz": 433.5, "note": "a gate opener?"}
    )
    assert status == 200 and got["saved"]["state"] == "saved", got
    assert got["saved"]["saved"]["note"] == "a gate opener?"
    rows = node.call("GET", "/api/manage/radio/found")[1]
    assert [r["id"] for r in rows["found"]][-1] == 145_500_000 and rows["total"] == 2
    assert rows["found"][-1]["words"] == "speech"
    assert node.call("POST", "/api/manage/radio/found", {"mhz": "here"})[0] == 400
    # Looking again at chosen places: a look around's refusal where no receiver is free for it,
    # else the look as it takes them.
    status, got = node.call("POST", "/api/manage/radio/found/check", {"ids": [145_500_000]})
    assert status == 400 and got["code"] == "no_receiver", got
    asked = []
    monkeypatch.setattr(
        node.app.radio,
        "check_places",
        lambda *, places, receivers: asked.append((places, receivers)) or {"phase": "looking"},
    )
    status, got = node.call(
        "POST",
        "/api/manage/radio/found/check",
        {"ids": [145_500_000, 433_500_000], "receivers": ["a"]},
    )
    assert (status, got) == (200, {"phase": "looking"})
    assert asked == [([{"mhz": 145.5}, {"mhz": 433.5}], ["a"])]
    # Forgetting: the find until it is on the air again, and that it was saved.
    status, got = node.call("DELETE", "/api/manage/radio/found/433500000")
    assert (status, got) == (200, {"forgot": 433_500_000, "what": ["saved"]})
    status, got = node.call("DELETE", "/api/manage/radio/found/145500000")
    assert status == 200 and got["what"] == ["mark"] and m.dismissed
    assert node.call("GET", "/api/manage/radio/found")[1]["found"] == []
    assert node.call("DELETE", "/api/manage/radio/found/145500000")[0] == 404
    # A place saved where something was found is listed in that find's row, and forgetting
    # the row unsaves the place where it was saved.
    keeper.marks.swept([Found(145_601_000, 8e3, 20.0, False)], 2000.0)
    status, got = node.call("POST", "/api/manage/radio/found", {"mhz": 145.6, "name": "net"})
    assert status == 200 and (got["saved"]["id"], got["saved"]["saved"]["name"]) == (
        145_601_000,
        "net",
    ), got
    status, got = node.call("DELETE", "/api/manage/radio/found/145600000")  # as it was saved
    assert status == 200 and got == {"forgot": 145_601_000, "what": ["mark", "saved"]}, got
    assert "saved" not in node.app.radio.catalog.notes()[145_600_000]


def test_a_token_gets_only_the_places_of_the_kinds_it_may_be_given(
    node: Running, monkeypatch
) -> None:
    keeper = node.app.marks
    keeper.marks.swept(
        [Found(92_400_000, 180e3, 25.0, True), Found(446_006_250, 8e3, 20.0, False)], 1000.0
    )
    control = token(node, "control")
    status, got, _ = call(node, "POST", "/radio/found", control, {"mhz": 145.5, "name": "net"})
    assert status == 200 and got["saved"]["saved"]["name"] == "net"
    status, got, _ = call(node, "GET", "/radio/found", control)
    # What may leave this Mac by default: broadcast radio only, and only it is counted.
    assert status == 200 and [r["privacy"] for r in got["found"]] == ["broadcast"]
    assert got["total"] == 1
    everything = token(node, "admin", all_kept=True)
    assert call(node, "GET", "/radio/found", everything)[1]["total"] == 3
    status, got, _ = call(node, "DELETE", "/radio/found/446006250", control)
    assert status == 404 and got["code"] == "not_found"
    status, got, _ = call(node, "POST", "/radio/found/check", control, {"ids": [92_400_000]})
    assert status == 409 and got["code"] == "no_receiver"
    look = {
        "phase": "walking",
        "found": {},
        "walk": {"places": [{"mhz": 92.4, "seen": None}]},
        "signals": [
            {"band": "fm", "privacy": "broadcast"},
            {"band": "pmr446", "privacy": "private"},
        ],
    }
    monkeypatch.setattr(node.app.radio, "check_places", lambda **_: look)
    status, got, _ = call(node, "POST", "/radio/found/check", control, {"ids": [92_400_000]})
    assert status == 200 and got["look"]["signals"] == [look["signals"][0]], got
    assert got["look"]["walk"] == look["walk"]
    assert call(node, "DELETE", "/radio/found/145500000", control)[0] == 404
    status, got, _ = call(node, "DELETE", "/radio/found/145500000", everything)
    assert status == 200 and got["what"] == ["saved"]


def test_the_command_line_lists_saves_and_forgets_through_the_running_serve(
    node: Running, tmp_path: Path, monkeypatch, capsys
) -> None:
    from tests.test_running_commands import held, run

    host, port = node.server.server_address[:2]
    h = tmp_path / "h"
    with held(h, monkeypatch, url=f"http://{host}:{port}/"):
        code, out, _ = run(capsys, h, "radio", "found")
        assert code == 0 and out.startswith("Nothing found or saved yet"), out
        code, out, _ = run(capsys, h, "radio", "found", "save", "145.5", "--note", "club net")
        assert code == 0 and out.startswith("Saved 145.5 MHz: it is in Found, marked as yours.")
        code, out, _ = run(capsys, h, "radio", "found", "list", "--band", "2m")
        assert (
            code == 0
            and "145.5 MHz (2m) · saved, nothing found there yet · saved by you: club net" in out
        ), out
        code, out, _ = run(capsys, h, "radio", "found", "forget", "145.5")
        assert (code, out) == (0, "Forgot 145.5 MHz.\n")
        code, out, err = run(capsys, h, "radio", "found", "check", "145.5")
        assert code == 1 and "Nothing was found or saved at 145.5 MHz" in err, err
