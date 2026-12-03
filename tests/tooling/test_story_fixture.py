# SPDX-License-Identifier: Apache-2.0
"""The story fixture (tests/story_fixture.py) starts and serves each home: a fresh one, and a
set-up one with one receiver, its lines, alerts, summary and scripted answers, on the story's
clock. The story here is made up for the test; a real one is kept by whoever runs it."""

from __future__ import annotations

import importlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import free_port
from tests.story_fixture import StoryError, load_story, running
from tests.support.story import STORY


@pytest.fixture
def story(tmp_path: Path) -> Path:
    path = tmp_path / "story.json"
    path.write_text(json.dumps(STORY, ensure_ascii=False), encoding="utf-8")
    return path


def call(url: str, body: Any = None, accept: str = "application/json") -> Any:
    request = urllib.request.Request(
        url,
        method="GET" if body is None else "POST",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Wavescribe": "1", "Accept": accept},
    )
    with urllib.request.urlopen(request, timeout=60) as r:
        data = r.read().decode()
    return data if r.headers.get_content_type() == "text/event-stream" else json.loads(data)


def answer(url: str, question: str) -> str:
    """What Ask writes for ``question``: its text events joined, as the page shows them."""
    said, name = [], ""
    for line in call(url + "api/v1/ask", {"question": question}, "text/event-stream").splitlines():
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        elif line.startswith("data: ") and name == "text":
            said.append(json.loads(line.removeprefix("data: "))["text"])
    return "".join(said)


def events(directory: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (directory / "events.jsonl").read_text().splitlines()]


def wait_for_event(directory: Path, name: str, timeout: float = 30, **fields: Any) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for e in events(directory):
            if e["event"] == name and all(e.get(k) == v for k, v in fields.items()):
                return e
        time.sleep(0.2)
    raise AssertionError(f"no {name} {fields} in {[e['event'] for e in events(directory)]}")


def test_a_fresh_home_opens_on_the_terms_with_nothing_set_and_nothing_plugged_in(
    story: Path, tmp_path: Path
) -> None:
    with running(story, "fresh", free_port(), tmp_path / "fresh") as f:
        assert wait_for_event(f.directory, "ready")["home"] == "fresh"
        assert call(f.url + "api/state")["stations"] == []
        steps = {s["id"]: s["state"] for s in call(f.url + "api/v1/setup")["steps"]}
        assert steps["terms"] != "done"
        plugs = {p.name: p.read_text() for p in (f.directory / "plug").iterdir()}
        assert set(plugs.values()) == {"missing"}


def test_a_set_up_home_with_one_receiver_tells_the_story_on_its_clock(
    story: Path, tmp_path: Path
) -> None:
    with running(story, "one", free_port(), tmp_path / "one") as f:
        start = f.story.start
        ready = wait_for_event(f.directory, "ready")
        assert start <= ready["at"] < start + 120  # the story's clock, not the wall's
        # Before the scene: the earlier lines, the alert the rule in words raised on one of
        # them, and the summary dated when the story says it was made.
        said = json.dumps(call(f.url + "api/state"), ensure_ascii=False)
        assert "Færgen sejler" in said and "Il mercato" in said
        assert wait_for_event(f.directory, "alert", rule="ferry")["line"] == "e-1"
        past = call(f.url + "api/v1/digests?limit=5")["digests"]
        made = next(d for d in past if d["request_id"] == "story-fixture-summary")
        assert made["made_at"] == start - 300
        assert "The ferry sails an hour later this afternoon." in made["text"]
        # One receiver, a dipole on it; the scene's memory and disk in Health.
        page = json.dumps(call(f.url + "api/manage/status"))
        assert '"total_gb": 16.0' in page and '"free_gb": 80.0' in page
        # The scene: the live lines from the go signal, and the keyword alert on its line.
        f.go()
        wait_for_event(f.directory, "line", id="l-2")
        assert wait_for_event(f.directory, "alert", rule="bridge-closed")["line"] == "l-1"
        said = answer(f.url, "What did they say about the ferry?")
        assert said == "It sails an hour later this afternoon. [1]"  # the line, by its number
        assert answer(f.url, "Any news on trains?") == "not scripted"


def test_a_story_that_cant_be_told_is_refused_with_where(story: Path, tmp_path: Path) -> None:
    raw = json.loads(story.read_text())
    for scene, said in (
        ({"recievers": {}}, "keys the fixture doesn't know: recievers"),
        ({"receivers": {"b": {"antenna": "dipole"}}}, "receivers maps"),
        ({"receivers": {"a": {"antenna": "umbrella"}}}, "an antenna kind"),
        ({"receivers": {"a": None}, "look_done_before": True}, "needs a free receiver"),
        ({"look_done_before": ["weather"]}, "not a group to look in"),
    ):
        raw["scenes"]["bad"] = scene
        story.write_text(json.dumps(raw))
        with pytest.raises(StoryError, match=said):
            load_story(story, "bad")
    with pytest.raises(StoryError, match="no scene 'missing' among its scenes"):
        load_story(story, "missing")


def test_the_page_flows_script_loads() -> None:
    """The nightly page flows run tests/page_flows.py as a script, which no test collects: it
    loads, so a test file moved or renamed under it is noticed here, not on the night."""
    flows = importlib.import_module("tests.page_flows")
    assert flows.STORY  # the story, from tests/support/story.py
