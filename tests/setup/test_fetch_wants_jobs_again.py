# SPDX-License-Identifier: Apache-2.0
"""``wavescribe models fetch`` with models named takes back the jobs they do from those switched
off in the first run, as a model chosen to download on the page does: in the home's settings
file when no Wavescribe runs there, through the serve that holds the home when one does. The
download serve runs for itself, and a fetch that names no model, leave them as they are. The
downloads are test_modelfetch's fake web and hub: nothing is fetched."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.setup.test_modelfetch import Setup, setup  # noqa: F401 (a fixture)
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from tests.tooling.test_running_commands import held
from wavescribe.cli import main
from wavescribe.modelfetch import FOR_SERVE_ENV
from wavescribe.settings import Settings

# test_modelfetch's translation model, which writes nothing else: translation is its only job
# a person may switch off.
TRANSLATOR = "llm"


def home_switched_off(h: Path, *jobs: str) -> Path:
    """A home whose first run switched ``jobs`` off; its settings file."""
    (h / "config").mkdir(parents=True)
    path = h / "config" / "ui.toml"
    Settings(path).update(lambda d: d.setdefault("setup", {}).update(declined=list(jobs)))
    return path


def switched_off(path: Path) -> list[str]:
    return (Settings(path).get("setup") or {}).get("declined", [])


def test_a_model_named_is_wanted_again_in_the_homes_settings(
    setup: Setup,  # noqa: F811
    tmp_path: Path,
    capsys,
) -> None:
    ui = home_switched_off(tmp_path / "h", "translation", "summaries")
    assert main(["--home", str(tmp_path / "h"), "models", "fetch", TRANSLATOR]) == 0
    assert switched_off(ui) == ["summaries"]
    assert "--undo" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("named", "serves_child"),
    [((), False), ((TRANSLATOR,), True)],
    ids=["no model named", "the download serve runs"],
)
def test_left_as_they_are(
    setup: Setup,  # noqa: F811
    tmp_path: Path,
    monkeypatch,
    named: tuple[str, ...],
    serves_child: bool,
) -> None:
    if serves_child:
        monkeypatch.setenv(FOR_SERVE_ENV, "1")
    ui = home_switched_off(tmp_path / "h", "translation", "summaries")
    assert main(["--home", str(tmp_path / "h"), "models", "fetch", *named]) == 0
    assert switched_off(ui) == ["translation", "summaries"]


def test_through_the_serve_that_holds_the_home(
    setup: Setup,  # noqa: F811
    tmp_path: Path,
    monkeypatch,
) -> None:
    node = Running(make_app(tmp_path, stations={}))
    try:
        admin = token(node, "admin")
        for job in ("translation", "summaries"):
            assert call(node, "POST", f"/setup/jobs/{job}", admin, {"declined": True})[0] == 200
        h = tmp_path / "h"
        with held(h, monkeypatch, url=f"{node.url}/"):
            assert main(["--home", str(h), "models", "fetch", TRANSLATOR]) == 0
        assert call(node, "GET", "/setup", admin)[1]["declined"] == ["summaries"]
        assert not (h / "config" / "ui.toml").exists()  # serve's settings, never the file
    finally:
        node.close()


def test_a_serve_that_cant_be_reached_is_said_with_what_to_run(
    setup: Setup,  # noqa: F811
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    h = tmp_path / "h"
    with held(h, monkeypatch):  # a serve still starting: no address yet
        assert main(["--home", str(h), "models", "fetch", TRANSLATOR]) == 0
    err = capsys.readouterr().err
    assert "setup decline translation --undo" in err
    assert not (h / "config" / "ui.toml").exists()
