# SPDX-License-Identifier: Apache-2.0
"""Storage and privacy on a running Wavescribe, through /api/v1 with tokens that may: **Forget
everything heard** clears the list of frequencies the scans heard and nothing else, and
**Remove Wavescribe** finds the room what was heard and the models take in the API's answers,
which change nothing (docs/FEATURES.md, Privacy and kinds of radio)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.catalog import sig
from tests.support.catches import catch
from tests.support.v1 import call, token
from tests.support.wait import wait_for

SERIAL = "00000001"
OWN_HZ = 100_000_000  # a frequency the receiver makes itself


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, start=["a"]))  # a station writes a line down
    yield r
    r.close()


def heard(node: Running, who: str) -> list[float]:
    status, out, _ = call(node, "GET", "/radio/heard", who)
    assert status == 200, out
    return [r["mhz"] for r in out["heard"]]


def kept(node: Running, who: str) -> dict[str, object]:
    """What Forget everything heard must leave: the stations, what they wrote down, what was
    caught on the air and the receiver's own signals."""
    return {
        "stations": call(node, "GET", "/stations", who)[1],
        "written": node.app.store.counts()["segments"],
        "caught": call(node, "GET", "/radio/catches", who)[1],
        "own": call(node, "GET", "/radio/spurs", who)[1],
    }


def test_forget_everything_heard_clears_that_list_and_nothing_else(node: Running) -> None:
    app, now = node.app, time.time()
    catalog = app.radio.catalog
    catalog.record(
        [sig(89.1), sig(105.5), sig(390.2, "digital")],
        serial=SERIAL,
        start_hz=87.5e6,
        stop_hz=400e6,
        now=now,
    )
    catalog.save_spurs(SERIAL, [OWN_HZ], 87.5e6, 108e6, now=now)
    assert app.store.add_catch(catch(145_500_000, now)) is not None
    wait_for(lambda: app.store.counts()["segments"] > 0)  # a station wrote a line down
    app.pipeline.stop()  # nothing more is written while the test compares
    every = token(node, "admin", all_kept=True)
    some = token(node, "control")  # given broadcast radio, not digital
    before = kept(node, every)
    assert heard(node, every) == [89.1, 105.5, 390.2]
    assert before["own"] and before["caught"]["catches"]

    # A token given only some kinds of radio forgets only those: digital radio stays.
    status, out, _ = call(node, "DELETE", "/radio/heard", some)
    assert (status, out) == (200, {"ok": True})
    assert heard(node, every) == [390.2]

    status, out, _ = call(node, "DELETE", "/radio/heard", every)
    assert (status, out) == (200, {"ok": True})
    assert heard(node, every) == []
    on_disk = json.loads((catalog.root / "heard.json").read_text())
    assert on_disk["entries"] == {}
    assert kept(node, every) == before


def test_what_is_kept_is_sized_from_the_api_and_reading_it_changes_nothing(
    node: Running,
) -> None:
    app = node.app
    wait_for(lambda: app.store.counts()["segments"] > 0)
    app.pipeline.stop()
    who = token(node, "admin")
    home = Path(app.store.path).parent

    def files() -> dict[str, int]:
        return {str(p.relative_to(home)): p.stat().st_size for p in home.rglob("*") if p.is_file()}

    before = files()
    status, health, _ = call(node, "GET", "/health", who)
    assert status == 200, health
    store = health["store"]
    db = Path(app.store.path)
    wal = db.with_name(db.name + "-wal")
    assert store["db_bytes"] == db.stat().st_size + (wal.stat().st_size if wal.exists() else 0)
    assert store["audio_bytes"] == app.store.counts()["audio_bytes"]
    status, models, _ = call(node, "GET", "/models", who)
    assert status == 200, models
    installed = [m for m in models["models"] if m["installed"]]
    assert installed and all("size_gb" in m for m in installed)
    status, _node, _ = call(node, "GET", "/node", who)
    assert status == 200
    # Reading what is kept, and its room, removes nothing and writes nothing.
    assert files().keys() == before.keys()
