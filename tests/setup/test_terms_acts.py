# SPDX-License-Identifier: Apache-2.0
"""Every act that starts something new on the radio, by the state of the terms of use: accepted
as they are, changed since the version accepted and not accepted again, never accepted. One row
each, kept in ``terms_act_matrix.txt`` (tests/support/matrix.py): ``terms`` where the act waits
for them, ``goes`` where it is answered anything else. A changed text lets what runs carry on,
never a new start.

Every write route under /stations, /receivers and /radio has its row in ``terms_gates.txt``,
chosen by hand: its gate, or ``-`` and why it waits for nothing. A route added without a row
there fails, and so does a gated one without its act here: a route moved or added can't drop
its gate unseen."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.support import matrix
from tests.support.app import Running
from tests.support.radio import A, B, radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from wavescribe import guides, terms
from wavescribe.web.v1 import ROUTES

KEPT = Path(__file__).with_name("terms_act_matrix.txt")
GATES = Path(__file__).with_name("terms_gates.txt")  # chosen by hand, never regenerated
WRITES = ("/stations", "/receivers", "/radio")  # where a write route has its row there
STARTS = ("receiver", "station")  # the gates of a start on the radio, each with its act
V1 = "/api/v1"
TEXT = "# Terms of use\n\nVersion 1 · 29 November 2026\n\n## What Wavescribe is\n\nA program.\n"
CHANGED = TEXT.replace("Version 1 ·", "Version 2 ·") + "More.\n"
SAVED_HZ = 145_500_000  # a place saved by hand, checked again by its id
# (act, method, path, body): each the page's or a program's own request.
ACTS: list[tuple[str, str, str, dict | None]] = [
    ("start a station", "POST", "/api/v1/stations/river/start", {}),
    ("make a station", "POST", "/api/v1/radio/tune", {"mhz": 93.5, "device": "any"}),
    ("scan", "POST", "/api/v1/radio/scan", {"device": "b", "band": "fm"}),
    ("look around", "POST", "/api/v1/radio/look", {}),
    ("check a place again", "POST", "/api/v1/radio/found/check", {"ids": [SAVED_HZ]}),
    ("check a receiver", "POST", "/api/v1/radio/receivers/b/check", {}),
    ("move a receiver", "POST", "/api/v1/receivers/b/move", {"center_mhz": 100.0}),
    ("undo a move", "POST", "/api/v1/receivers/b/undo", {}),
    ("retune a receiver", "POST", "/api/v1/receivers/b", {"center_mhz": 101.0}),
    # as the page sends it: the centre as it is (it is still there wherever a move waits)
    (
        "change a receiver's gain",
        "POST",
        "/api/v1/receivers/b",
        {"center_mhz": 145.0, "gain_db": 25},
    ),
    ("keep a receiver's loan", "POST", "/api/v1/receivers/b/loan/keep", {}),
    ("keep the ear's loan", "POST", "/api/v1/radio/ear/keep", {}),
    ("follow a plan", "POST", "/api/v1/radio/plan", {"finds": ["93500000"]}),
    ("watch a spectrum", "POST", "/api/v1/receivers/b/monitor", {"on": True}),
    ("tune by hand", "POST", "/api/v1/radio/hand/b", {"mhz": 100.0}),
    ("add from the hand tuner", "POST", "/api/v1/radio/hand/b/station", {"name": "Here"}),
    ("scan by hand", "POST", "/api/v1/radio/hand/b/scan", {"freqs_mhz": [100.1]}),
    ("hear it", "POST", "/api/v1/radio/ear", {"mhz": 98.3}),
    ("scan with hear it", "POST", "/api/v1/radio/ear/scan", {"freqs_mhz": [98.3]}),
    ("ask for a moment", "POST", "/api/v1/radio/moment", {"mhz": 98.3}),
]
STATES: dict[str, Callable[[Running, Path], None]] = {}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _accepted(r: Running, docs: Path) -> None:
    terms.accept(r.app.settings, "1", sha(TEXT), via="api")


def _changed(r: Running, docs: Path) -> None:
    terms.accept(r.app.settings, "1", sha(TEXT), via="api")
    docs.write_text(CHANGED)


def _never(r: Running, docs: Path) -> None:
    pass


STATES.update(accepted=_accepted, changed=_changed, never=_never)


@pytest.fixture
def docs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The text read from a folder of the test's own, and the gate on, as shipped."""
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "TERMS.md").write_text(TEXT)
    monkeypatch.setattr(guides, "roots", lambda: [folder])
    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)
    monkeypatch.setenv("FAKE_POWER_HANG", "1")  # a scan or a look started stays until closed
    return folder / "TERMS.md"


def answered(tmp_path: Path, docs: Path, state: str) -> list[str]:
    """Each act's row in ``state``, on a serve of its own."""
    docs.write_text(TEXT)
    r = radio_app(tmp_path / state, stations(devices=(A, B)), [])
    try:
        assert r.call("POST", "/api/v1/radio/found", {"mhz": SAVED_HZ / 1e6})[0] == 200
        STATES[state](r, docs)
        rows = []
        for act, method, path, body in ACTS:
            status, out = r.call(method, path, body)
            said = "terms" if (status, out.get("code")) == (409, "terms") else "goes"
            rows.append(f"{act:24} {state:8} {said}")
        return rows
    finally:
        for path in ("/api/v1/radio/scan", "/api/v1/radio/look", "/api/v1/radio/hand/b"):
            r.call("DELETE", path)
        r.call("DELETE", "/api/v1/radio/ear")
        r.call("POST", "/api/v1/receivers/b/monitor", {"on": False})  # watched by the module
        r.close()


def test_every_new_start_by_the_terms_state_is_as_kept(
    tmp_path: Path,
    sky: Path,  # noqa: F811 (the fixture)
    docs: Path,
) -> None:
    (tmp_path / "accepted").mkdir()
    (tmp_path / "changed").mkdir()
    (tmp_path / "never").mkdir()
    rows = [row for state in STATES for row in answered(tmp_path, docs, state)]
    assert matrix.changed(KEPT, rows) == [], json.dumps(rows, indent=1)


def chosen_gates() -> dict[str, tuple[str, str]]:
    """``terms_gates.txt``: a route's key -> (its gate or ``-``, why ``-``)."""
    rows = {}
    for line in GATES.read_text().splitlines():
        if line and not line.startswith("#"):
            key, gate, why = (part.strip() for part in line.split("|"))
            assert key not in rows, f"{key} twice in {GATES.name}"
            rows[key] = (gate, why)
    return rows


def test_every_write_route_on_the_radio_has_its_gate_chosen() -> None:
    routes = {
        r.key: r.gate or "-" for r in ROUTES if r.method != "GET" and r.path.startswith(WRITES)
    }
    rows = chosen_gates()
    assert {key: gate for key, (gate, _) in rows.items()} == routes
    assert [key for key, (gate, why) in rows.items() if gate == "-" and not why] == []


def test_every_start_gated_on_the_radio_has_its_act_in_the_table() -> None:
    acts = [(method, path.removeprefix(V1)) for _, method, path, _ in ACTS]
    gated = [r for r in ROUTES if r.gate in STARTS and r.path.startswith(WRITES)]
    missing = [
        r.key for r in gated if not any(m == r.method and r.regex.fullmatch(p) for m, p in acts)
    ]
    assert missing == []
