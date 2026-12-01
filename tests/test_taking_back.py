# SPDX-License-Identifier: Apache-2.0
"""Taking a confirmation back says what it does before it is done (``taking_back``, beside each
given one in the confirmations, on the page and in the API), and the take-back's answer says it
again with a count. Taking back keeping more of a kind undoes what the tick gave, within a
minute: its words past the default days, and all its sound. Turning the days or the sound down
under What's kept is the other way: what is already here stays until its time."""

from __future__ import annotations

import dataclasses
import io
import math
import time
from pathlib import Path

import pytest

from tests.test_api_v1 import call, token
from tests.test_app import Running, make_app, wait_for
from tests.test_store import result
from wavescribe.radio import bandplan, confirmations
from wavescribe.store import AudioArchive, Store

DAY = 86400.0
INSTEAD = (
    "To stop keeping more from now on without removing this, change Kept for or Audio "
    "kept under What's kept instead: a shorter time removes only what is older than it."
)


def heard(store: Store, kind: str, text: str, ago_s: float) -> int:
    """A line heard ``ago_s`` ago on a station of ``kind``, with sound kept beside it."""
    r = result("ham", text, time.time() - ago_s)
    r.station = dataclasses.replace(r.station, privacy=kind)
    segment = store.add_transcript(r, prune=False)
    assert segment is not None
    assert store.archive is not None
    (store.archive.root / f"{segment}.ogg").write_bytes(b"OggS")
    with store._tx() as db:
        db.execute("UPDATE segments SET audio_path = ?, audio_bytes = 4 WHERE id = ?",
                   (f"{segment}.ogg", segment))  # fmt: skip
    return segment


def files(store: Store) -> set[str]:
    assert store.archive is not None
    return {p.name for p in store.archive.root.iterdir()}


@pytest.fixture
def node(tmp_path: Path):
    n = Running(make_app(tmp_path))
    archive = AudioArchive(tmp_path / "audio")
    archive.enabled = False  # no ffmpeg here: the files are written by hand
    archive.root.mkdir(parents=True, exist_ok=True)
    n.app.store.archive = archive
    try:
        yield n
    finally:
        n.close()


# -- the sentences ----------------------------------------------------------------------------


def test_each_take_back_says_what_it_stops_or_removes_and_nothing_more() -> None:
    say = confirmations.taking_back
    assert say("private", "listen", stations=1) == (
        "Its station stays listed, switched off. Hear it and the hand tuner stop playing it, "
        "and its marks go quiet on the dial, until you confirm again. Nothing is removed."
    )
    assert say("utility", "listen", stations=2, watches=1) == (
        "Its 2 stations and watch stay listed, switched off. Hear it and the hand tuner stop "
        "playing it until you confirm again. Nothing is removed.")  # fmt: skip
    assert say("utility", "listen") == ("Hear it and the hand tuner stop playing it until you "
                                        "confirm again. Nothing is removed.")  # fmt: skip
    assert say("utility", "send_out") == (
        "What is heard on it stops leaving this Mac, its alerts included, and the assistant's "
        "model online stops reading it. Nothing is removed here, and what has already left "
        "can't be called back.")  # fmt: skip
    assert say("digital", "send_out").startswith("The frequency and time of its finds stop")
    assert say("utility", "keep_more", removes={}) == (
        "Removes nothing: none of it is kept beyond the default now.")  # fmt: skip
    assert say("utility", "keep_more", removes={"lines": 3, "sound": 1, "catches": 2,
                                                "finds": 1, "alerts": 1}) == (
        "Removes within a minute: 3 lines heard on it, older than 3 days, with their "
        "translations and sound; the sound kept of 1 more line; 2 transmissions caught on the "
        "air; the frequency and time of 1 find; the words of 1 alert (that it was raised "
        f"stays). {INSTEAD}")  # fmt: skip
    assert say("private", "keep_more", removes={"lines": 2, "alerts": 2}).startswith(
        "Removes within a minute: all 2 lines heard on it, with their translations and sound; "
        "the words of 2 alerts (that each was raised stays).")  # fmt: skip
    assert say("amateur", "keep_more", removes={"sound": 4}) == (
        "Removes within a minute: the sound kept of 4 lines. To stop keeping its sound from now "
        "on without removing it, turn Audio kept off under What's kept instead.")  # fmt: skip
    # Given in the stations file: where to take it out, not a button that can't work.
    confirmations.CONFIRMED["utility"] = {"listen": confirmations.Given(None, "stations file")}
    assert say("utility", "listen", stations=3) == confirmations.IN_FILE
    for words in (say("private", "listen"), say("private", "keep_more", removes={"lines": 1})):
        assert "crypt" not in words and "decode" not in words


def test_what_taking_back_keep_more_reaches_follows_the_kind(monkeypatch) -> None:
    """Back to the default days: all of a kind that keeps none; none of amateur radio's words
    (its keep_more is its sound alone), nor of days that were never longer."""
    now = 1_000_000.0
    for kind, days in (("utility", 10), ("private", 3), ("amateur", 30)):
        monkeypatch.setitem(confirmations.CHOSEN, kind, dataclasses.replace(
            bandplan.DEFAULT_POLICIES[kind], text_days=days, audio=True))  # fmt: skip
    assert confirmations.back_before("utility", now) == now - 3 * DAY
    assert confirmations.back_before("private", now) == math.inf
    assert confirmations.back_before("amateur", now) == -math.inf
    monkeypatch.setitem(confirmations.CHOSEN, "utility", bandplan.DEFAULT_POLICIES["utility"])
    assert confirmations.back_before("utility", now) == -math.inf  # 3 days: nothing past them


# -- for each kind, all the way through the server ----------------------------------------------


@pytest.mark.parametrize("kind", ["amateur", "utility", "private"])
def test_taking_back_keep_more_removes_its_sound_from_disk_turning_it_down_does_not(
    node: Running, kind: str
) -> None:
    store = node.app.store
    path = f"/api/manage/radio/confirmations/{kind}/keep_more"
    assert node.call("POST", path, {})[0] == 200
    assert node.call("POST", f"/api/manage/radio/policy/{kind}",
                     {"text_days": 10, "audio": True})[0] == 200  # fmt: skip
    old = heard(store, kind, "cq cq de teste", 5 * DAY)
    new = heard(store, kind, "o tempo para amanhã", 60)
    both = {f"{old}.ogg", f"{new}.ogg"}

    # Turning it down under What's kept: what is already here stays until its time.
    assert node.call("POST", f"/api/manage/radio/policy/{kind}",
                     {"text_days": 7, "audio": False})[0] == 200  # fmt: skip
    store.prune_soon()
    store.prune_due()
    assert files(store) == both
    assert store.audio_file(old) is not None and store.audio_file(new) is not None

    # Taking keep_more back: said first, then done within a minute.
    view = node.call("GET", "/api/manage/radio/confirmations")[1]
    said = view["kinds"][kind]["taking_back"]["keep_more"]
    assert view["kinds"][kind]["taking_back"]["listen" if kind != "amateur" else "send_out"] is None
    counted = view["kinds"][kind]["taking_back_count"]["keep_more"]
    status, got = node.call("DELETE", path)
    assert status == 200 and got["withdrawn"] and got["taking_back"] == said, got
    assert got["count"] == counted  # the view's number is the take-back's
    removes = got["stopped"]["removes"]
    wait_for(lambda: files(store) == set(), 20)  # the sound is gone from the disk
    if kind == "amateur":  # its words stay as chosen: only the sound went
        assert said.startswith("Removes within a minute: the sound kept of 2 lines.")
        assert got["count"] == 2 and removes["lines"] == 0
        assert {u["id"] for u in store.recent("ham")} == {old, new}
        assert got["stopped"]["text_days"] == 7
    elif kind == "utility":  # back to 3 days: the older line goes, the newer loses its sound
        assert said == (
            "Removes within a minute: 1 line heard on it, older than 3 days, with "
            f"their translations and sound; the sound kept of 1 more line. {INSTEAD}"
        )
        assert got["count"] == 2 and (removes["lines"], removes["sound"]) == (1, 1)
        wait_for(lambda: [u["id"] for u in store.recent("ham")] == [new], 20)
        assert got["stopped"]["text_days"] == 3
    else:  # back to keeping nothing: every line goes, with its sound
        assert said == ("Removes within a minute: all 2 lines heard on it, with their "
                        f"translations and sound. {INSTEAD}")  # fmt: skip
        assert got["count"] == 2
        wait_for(lambda: store.recent("ham") == [], 20)
    assert store.audio_file(new) is None
    # Taken back already: nothing to say, nothing counted.
    status, again = node.call("DELETE", path)
    assert status == 200 and not again["withdrawn"]
    assert (again["taking_back"], again["count"]) == (None, 0)


def test_sound_encoded_after_its_kind_stopped_keeping_it_is_not_kept(node: Running) -> None:
    """A line said just before the take-back, its file finished after: not kept either."""
    store = node.app.store
    assert node.call("POST", "/api/manage/radio/confirmations/utility/keep_more", {})[0] == 200
    assert node.call("POST", "/api/manage/radio/policy/utility", {"audio": True})[0] == 200
    seg = heard(store, "utility", "torre, bom dia", 30)
    late = store.add_transcript(result("news", "a seguir", time.time()), prune=False)
    assert late is not None  # a broadcast line: its sound is kept as ever
    assert node.call("DELETE", "/api/manage/radio/confirmations/utility/keep_more")[0] == 200
    wait_for(lambda: store.audio_file(seg) is None, 20)
    (store.archive.root / "late.ogg").write_bytes(b"OggS")
    store._saved(seg, "late.ogg", 4)  # its encoder finished after the take-back
    assert store.audio_file(seg) is None and not (store.archive.root / "late.ogg").exists()
    (store.archive.root / "news.ogg").write_bytes(b"OggS")
    store._saved(late, "news.ogg", 4)
    assert store.audio_file(late) == store.archive.root / "news.ogg"


def test_the_count_beside_keep_more_is_the_take_backs_and_zero_only_when_nothing_goes(
    node: Running,
) -> None:
    """``taking_back_count`` is the number the take-back answers as ``count``, from the same
    counting, so the page can say whether anything kept goes without reading the sentence: 0
    exactly when the sentence says nothing is removed, and not 0 for finds alone."""
    store = node.app.store
    path = "/api/manage/radio/confirmations/utility/keep_more"
    assert node.call("POST", path, {})[0] == 200
    assert node.call("POST", "/api/manage/radio/policy/utility", {"text_days": 10})[0] == 200

    def beside() -> tuple[str, int]:
        node.app.radio._back.clear()  # counted again now, not from the last BACK_S
        kinds = node.call("GET", "/api/manage/radio/confirmations")[1]["kinds"]
        return kinds["utility"]["taking_back"]["keep_more"], kinds["utility"][
            "taking_back_count"]["keep_more"]  # fmt: skip

    assert beside() == ("Removes nothing: none of it is kept beyond the default now.", 0)
    seen = time.time() - 5 * DAY  # a find older than the default 3 days, nothing heard there
    with store._tx() as db:
        db.execute("INSERT INTO marks (freq_hz, kind, width_hz, privacy, first_seen, last_seen, "
                   "first_snr_db) VALUES (150000000, 'narrow', 12500, 'utility', ?, ?, 12)",
                   (seen, seen))  # fmt: skip
    said, counted = beside()
    assert said == f"Removes within a minute: the frequency and time of 1 find. {INSTEAD}"
    assert counted == 1
    status, got = node.call("DELETE", path)
    assert status == 200 and (got["taking_back"], got["count"]) == (said, counted)
    assert got["kinds"]["utility"]["taking_back_count"]["keep_more"] is None


# -- the API and the command line ---------------------------------------------------------------


def test_the_api_answers_a_take_back_with_its_sentence_and_count(node: Running) -> None:
    admin = token(node, "admin")
    assert call(node, "POST", "/radio/confirmations/utility/listen", admin)[0] == 200
    status, view, _ = call(node, "GET", "/radio/confirmations", admin)
    said = view["kinds"]["utility"]["taking_back"]
    assert status == 200 and said["listen"].endswith("Nothing is removed.")
    assert said["keep_more"] is None and said["send_out"] is None
    counted = view["kinds"]["utility"]["taking_back_count"]
    assert counted == {"listen": 0, "keep_more": None, "send_out": None}
    status, got, _ = call(node, "DELETE", "/radio/confirmations/utility/listen", admin)
    assert status == 200 and got["taking_back"] == said["listen"] and got["count"] == 0
    assert got["kinds"]["utility"]["taking_back"]["listen"] is None


def test_the_command_line_asks_once_before_taking_back_keep_more(
    node: Running, tmp_path: Path, monkeypatch, capsys
) -> None:
    from tests.test_running_commands import held, run

    store = node.app.store
    host, port = node.server.server_address[:2]
    h = tmp_path / "h"
    assert node.call("POST", "/api/manage/radio/confirmations/private/keep_more", {})[0] == 200
    assert node.call("POST", "/api/manage/radio/policy/private",
                     {"text_days": 3, "audio": True})[0] == 200  # fmt: skip
    seg = heard(store, "private", "estou a chegar", 60)
    node.app.radio._back.clear()  # counted again now, not from the last BACK_S
    with held(h, monkeypatch, url=f"http://{host}:{port}/"):
        monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
        code, out, err = run(capsys, h, "radio", "confirm", "private", "keep-more", "--withdraw")
        assert code == 1 and "Taken back" not in out
        assert ("Removes within a minute: 1 line heard on it, with their translations and "
                "sound.") in err  # fmt: skip
        assert "Take it back? [y/N]" in err and "Nothing was taken back." in err
        assert confirmations.confirmed("private", "keep_more")
        assert store.audio_file(seg) is not None
        code, out, err = run(capsys, h, "radio", "confirm", "private", "keep-more", "--withdraw",
                             "--yes")  # fmt: skip
        assert code == 0 and "Take it back?" not in err, err
        assert "\nRemoves within a minute: 1 line heard on it" in out, out
        assert not confirmations.confirmed("private", "keep_more")
        wait_for(lambda: store.recent("ham") == [] and files(store) == set(), 20)
        # Listening asks nothing first: nothing is removed.
        assert node.call("POST", "/api/manage/radio/confirmations/private/listen", {})[0] == 200
        code, out, _ = run(capsys, h, "radio", "confirm", "private", "listen", "--withdraw")
        assert code == 0 and out.rstrip().endswith("Nothing is removed."), out
