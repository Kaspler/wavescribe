# SPDX-License-Identifier: Apache-2.0
"""The model routes through the API. A translation model a person chooses to download, after
switching translation off in the first run, switches it back on once its download is under way,
through the API as on the page; a download refused before it starts leaves the choice as it was.
What is asked of a model that can't be done now is refused with a code a program can act on,
never answered as a fault: a download the disk has no room for (``no_room``), stopping a download
that isn't running (``not_downloading``), and removing a model of the person's own
(``own_model``), through the API as on the page, which stops a download through the API too."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app, registry
from tests.support.pipeline import ENTRY
from tests.support.v1 import call, token
from wavescribe import downloads
from wavescribe.registry import Licenses, ModelRegistry

STOP = pytest.param("POST", "/models/m/stop", "not_downloading", id="a stop with nothing to stop")
NO_ROOM = pytest.param("POST", "/models/huge/fetch", "no_room", id="a download with no room for it")
PAGE = [
    pytest.param("GET", "/models/mine/remove", "own_model", id="what removing ones own frees"),
    pytest.param("POST", "/models/mine/remove", "own_model", id="removing ones own"),
]
REFUSED = [NO_ROOM, *PAGE, STOP]  # the page asks for a download through the API itself


def models(root: Path) -> ModelRegistry:
    registry(root)  # model m, downloaded
    (root / "mine").mkdir()
    translator = dataclasses.replace(ENTRY, id="t", capability="translate")
    gated = dataclasses.replace(translator, id="g", license="Example-Terms", tier="opt-in")
    huge = dataclasses.replace(translator, id="huge", size_gb=1e9)
    mine = dataclasses.replace(ENTRY, id="mine", source=f"local:{root / 'mine'}", tier="byo")
    return ModelRegistry(
        [ENTRY, translator, gated, huge, mine],
        {"vad": ["m"], "asr": ["m"], "translate": ["t", "g"]},
        models_dir=root / "models",
        licenses=Licenses(root / "lic.json"),
    )


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path, models=models))
    yield r
    r.close()


def test_a_translation_model_chosen_takes_back_translation_switched_off(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(downloads, "fetch_command", lambda _model: [sys.executable, "-c", ""])
    r = Running(make_app(tmp_path, models=models))
    try:
        admin = token(r, "admin")
        status, _, _ = call(r, "POST", "/setup/jobs/translation", admin, {"declined": True})
        assert status == 200 and call(r, "GET", "/setup", admin)[1]["declined"] == ["translation"]

        status, refused, _ = call(r, "POST", "/models/g/fetch", admin)  # its licence first
        assert (status, refused["code"]) == (409, "licence")
        assert call(r, "GET", "/setup", admin)[1]["declined"] == ["translation"]

        assert call(r, "POST", "/models/t/fetch", admin)[0] == 200
        assert call(r, "GET", "/setup", admin)[1]["declined"] == []
    finally:
        r.close()


@pytest.mark.parametrize(("method", "path", "code"), REFUSED)
def test_the_api_refuses_it_with_its_code(node: Running, method: str, path: str, code: str):
    status, out, _ = call(node, method, path, token(node, "admin"))
    assert (status, out.get("code")) == (409, code), out
    assert out["error"]


@pytest.mark.parametrize(("method", "path", "code"), PAGE)
def test_the_page_is_told_the_same_code(node: Running, method: str, path: str, code: str):
    status, out = node.call(method, f"/api/v1{path}")  # the page's own rights, no token
    assert (status, out.get("code")) == (409, code), out
    assert out["error"]
