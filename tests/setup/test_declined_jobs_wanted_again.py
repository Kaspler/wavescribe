# SPDX-License-Identifier: Apache-2.0
"""A job switched off in the first run ("not now") is wanted again when the person switches it
on another way: choosing where the assistant runs (Settings, ``wavescribe jobs set``, the API),
or a model chosen to download that does it. Ready then no longer says it is switched off by
them; the jobs nobody switched on stay switched off."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.setup.test_models_plan import MAC_16, models
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe import declined, downloads, setup
from wavescribe.catalog import models as cat
from wavescribe.outside.cli import add_parser
from wavescribe.sources import sdr

OFF_WORDS = "switched off by you"


@pytest.fixture(autouse=True)
def _this_mac(monkeypatch) -> None:
    """A fixed machine, no dongle and no preferred language read from the Mac the tests run on."""
    monkeypatch.setattr(cat, "machine", lambda: MAC_16)
    monkeypatch.setattr(sdr, "list_dongles", lambda *a, **k: [])
    monkeypatch.setattr(setup, "mac_languages", lambda: [])


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, stations={}, models=models()))
    yield r
    r.close()


def v1(node: Running, tok: str, method: str, path: str, body: Any = None) -> Any:
    status, out, _ = call(node, method, path, tok, body)
    assert status == 200, out
    return out


def everything_switched_off(node: Running) -> str:
    """Spanish on the air read in English, every goal a declinable job serves chosen, then each
    of those jobs switched off in the first run. Gives an admin token."""
    admin = token(node, "admin")
    v1(node, admin, "POST", "/setup/languages", {"on_air": ["es"]})
    v1(node, admin, "POST", "/home-language", {"translate_to": ["en"]})
    v1(node, admin, "POST", "/setup/goals", {"goals": ["translate", "alerts", "summaries"]})
    for job in declined.DECLINABLE:
        v1(node, admin, "POST", f"/setup/jobs/{job}", {"declined": True})
    assert v1(node, admin, "GET", "/setup")["declined"] == list(declined.DECLINABLE)
    return admin


def switched_off(node: Running, admin: str) -> dict[str, bool]:
    """Each declinable job: whether Ready says it is switched off by the person."""
    ready = v1(node, admin, "GET", "/setup/ready")
    jobs = {j["id"]: j for j in ready["jobs"]}
    goals = {g["id"]: g for g in ready["goals"]}
    out = {}
    for job in declined.DECLINABLE:
        off = jobs[job]["state"] == "declined"
        assert off == jobs[job]["declined"] == (OFF_WORDS in jobs[job]["words"])
        out[job] = off
    # The goals a switched-off job takes with it say so, and only while it is off.
    assert (goals["translate"]["verdict"] == "declined") == out["translation"]
    assert (goals["summaries"]["verdict"] == "declined") == out["summaries"]
    return out


def at_once(app: Any, *changes: Callable[[], object]) -> None:
    """Each change in a thread of its own, all of them reaching the settings at the same moment,
    as requests that come together can."""
    update = app.settings.update
    there = threading.Barrier(len(changes), timeout=10)

    def with_the_others(mutate, **kw):
        if threading.current_thread().name == "at once":
            there.wait()
        return update(mutate, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app.settings, "update", with_the_others)
        threads = [threading.Thread(target=change, name="at once") for change in changes]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)


def test_two_changes_at_once_both_stick(node: Running) -> None:
    app = node.app
    at_once(
        app,
        lambda: setup.set_declined(app, "translation", True),
        lambda: setup.set_declined(app, "summaries", True),
    )
    assert setup.declined(app) == ["translation", "summaries"]
    at_once(
        app,
        lambda: setup.set_declined(app, "rules_in_words", True),
        lambda: declined.want_again(app.settings, ["summaries"], "test"),
    )
    assert setup.declined(app) == ["translation", "rules_in_words"]


def test_choosing_where_the_assistant_runs_wants_its_jobs_again_through_the_api(
    node: Running,
) -> None:
    admin = everything_switched_off(node)
    assert switched_off(node, admin) == dict.fromkeys(declined.DECLINABLE, True)

    v1(node, admin, "POST", "/jobs/assistant", {"source": "built_in"})
    assert v1(node, admin, "GET", "/setup")["declined"] == ["translation"]
    assert switched_off(node, admin) == {
        "translation": True,  # nothing switched it on
        "rules_in_words": False,
        "summaries": False,
    }
    # Choosing again, with nothing switched off for it, changes nothing else.
    v1(node, admin, "POST", "/jobs/assistant", {"source": "built_in"})
    assert v1(node, admin, "GET", "/setup")["declined"] == ["translation"]


def test_the_command_line_wants_them_again_through_the_running_wavescribe(
    node: Running, capsys
) -> None:
    admin = everything_switched_off(node)
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers())
    url = f"http://127.0.0.1:{node.server.server_address[1]}"
    args = parser.parse_args(
        ["jobs", "--url", url, "--json", "set", "assistant", "--source", "built_in"]
    )
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["source"] == "built_in"
    assert switched_off(node, admin) == {
        "translation": True,
        "rules_in_words": False,
        "summaries": False,
    }


@pytest.mark.parametrize(
    ("model", "still_off"),
    [
        ("words-x", ["rules_in_words", "summaries"]),  # translates only
        ("writer-x", []),  # translates, and writes: the assistant's jobs too
        ("speech-x", list(declined.DECLINABLE)),  # does none of them
    ],
)
def test_a_model_chosen_to_download_wants_again_the_jobs_it_does(
    node: Running, model: str, still_off: list[str], monkeypatch
) -> None:
    """Through the download route, which the page's download goes through too."""
    monkeypatch.setattr(downloads, "fetch_command", lambda _model: [sys.executable, "-c", ""])
    admin = everything_switched_off(node)
    v1(node, admin, "POST", f"/models/{model}/fetch")
    assert v1(node, admin, "GET", "/setup")["declined"] == still_off
    assert [j for j, off in switched_off(node, admin).items() if off] == still_off
