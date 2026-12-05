# SPDX-License-Identifier: Apache-2.0
"""/api/manage, the page's routes before /api/v1, is gone (docs/API.md): each of its routes
answers 404. Nothing the page, its tests, the Mac app, the commands or the agent tools send
names one: tests/web/test_route_literals.py reads every address they write."""

from __future__ import annotations

import pytest

from tests.support.app import Running, node  # noqa: F401 (the fixture the tests take)

# Hearing by hand and the receivers lent to it: /api/v1/radio/ear…, /api/v1/receivers/{id}/loan…
# and /api/v1/radio/hand/{id}.
GONE = (
    ("GET", "/ear"),
    ("POST", "/ear"),
    ("DELETE", "/ear"),
    ("POST", "/ear/keep"),
    ("GET", "/ear/take"),
    ("POST", "/ear/take"),
    ("DELETE", "/ear/scan"),
    ("POST", "/ear/scan/lockout"),
    ("DELETE", "/receivers/a/loan"),
    ("POST", "/receivers/a/loan/keep"),
    ("DELETE", "/live/a"),
    # The stations, the machine's health and a receiver's moves: /api/v1/stations…, /api/v1/health
    # and /api/v1/receivers/{id}/move, undo, set-aside and spectrum.
    ("GET", "/status"),
    ("GET", "/stations"),
    ("POST", "/stations"),
    ("POST", "/stations/a"),
    ("POST", "/stations/a/start"),
    ("POST", "/stations/a/stop"),
    ("POST", "/receivers/a/move"),
    ("POST", "/receivers/a/undo"),
    ("POST", "/receivers/a/set-aside"),
    ("GET", "/receivers/a/spectrum"),
    # Radio's views: /api/v1/radio, its marks, events, notes and achievements, and
    # /api/v1/receivers/{id}/waterfall.
    ("GET", "/radio"),
    ("GET", "/radio/receivers/a/waterfall"),
    ("GET", "/radio/marks"),
    ("DELETE", "/radio/marks/7"),
    ("POST", "/radio/marks/7/ignore"),
    ("DELETE", "/radio/marks/7/ignore"),
    ("GET", "/radio/events"),
    ("GET", "/radio/notes"),
    ("POST", "/radio/notes/92400000"),
    ("GET", "/radio/achievements"),
    # Scans, looking around, the plan and Found: /api/v1/radio/scan, look, plan and found.
    ("POST", "/radio/scan"),
    ("DELETE", "/radio/scan"),
    ("GET", "/radio/look"),
    ("POST", "/radio/look"),
    ("DELETE", "/radio/look"),
    ("GET", "/radio/plan"),
    ("POST", "/radio/plan"),
    ("GET", "/radio/found"),
    ("POST", "/radio/found"),
    ("DELETE", "/radio/found/145500000"),
    ("POST", "/radio/found/check"),
)


@pytest.mark.parametrize(("method", "path"), GONE)
def test_a_route_v1_replaced_answers_404(
    node: Running,  # noqa: F811 (the fixture, imported above)
    method: str,
    path: str,
) -> None:
    assert node.call(method, f"/api/manage{path}", {} if method == "POST" else None)[0] == 404
