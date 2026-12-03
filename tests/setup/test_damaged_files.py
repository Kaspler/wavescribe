"""Damaged files at start: the rest still starts. A file a person writes (the stations file,
alerts.toml, models.local.toml) is never moved, renamed or rewritten: Wavescribe starts without
what it holds and says which file and which line, in plain words, until it is corrected. A file
Wavescribe writes (config/ui.toml, the licences accepted, what the radio heard) is set aside as a
dated copy and started afresh, on the cautious side: everything is asked again."""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from tests.support.app import make_app
from tests.support.pipeline import ENTRY
from tests.support.serve import ready_file, serve_env
from wavescribe import damaged, terms
from wavescribe.config import ConfigError, parse_stations
from wavescribe.radio import confirmations
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.policies import Policies
from wavescribe.registry import Licenses, ModelRegistry
from wavescribe.settings import Settings, apply_radio_policies

NOT_TOML = "this is = = not toml\n"
NAMES = {
    "stations.toml": "the stations file",
    "alerts.toml": "the alert rules file",
    "models.local.toml": "your own models file",
}


def copies(folder: Path, stem: str) -> list[Path]:
    return sorted(folder.glob(f"{stem}.damaged-*"))


def test_a_damaged_ui_toml_is_set_aside_and_everything_is_asked_again(tmp_path: Path) -> None:
    path = tmp_path / "ui.toml"
    path.write_text(NOT_TOML)
    # Any reader but serve refuses, saying what serve will do.
    with pytest.raises(ConfigError, match=r"can't be read \(line 1: .*Starting Wavescribe sets"):
        Settings(path)
    assert path.read_text() == NOT_TOML
    settings = Settings(path, set_aside=True)
    assert settings.data == {}
    [copy] = copies(tmp_path, "ui")
    assert copy.read_text() == NOT_TOML and not path.exists()
    [noted] = damaged.view()
    assert noted["copy"] == str(copy) and not noted["by_hand"]
    assert "terms of use are asked again" in noted["said"] and str(copy) in noted["said"]
    # Said in words, and what it asks again, for the page to lead there.
    assert noted["name"] == "the settings file"
    assert noted["asks_again"] == ["setup", "terms", "confirmations"]
    # The cautious side: no terms accepted, no kind of radio confirmed.
    assert terms.record(settings) is None
    base = parse_stations({}, tmp_path / "stations.toml")
    apply_radio_policies(base, settings.data, Policies())
    assert not confirmations.confirmed("private", "listen")
    assert damaged.problem() is None  # started afresh: nothing waits to be corrected
    settings.update(lambda d: d.setdefault("node", {}).update(name="x"))  # written afresh
    assert "name" in path.read_text()


def test_a_damaged_licence_record_counts_none_accepted(tmp_path: Path) -> None:
    import dataclasses

    path = tmp_path / "licenses-accepted.json"
    path.write_text('{"g": {"license": "Example-Terms"')
    gated = dataclasses.replace(ENTRY, id="g", license="Example-Terms", tier="opt-in")
    assert not Licenses(path).accepted(gated)
    [copy] = copies(tmp_path, "licenses-accepted")
    assert copy.read_text().startswith('{"g"') and "asked again" in damaged.view()[0]["said"]
    [noted] = damaged.view()
    assert (noted["name"], noted["asks_again"]) == ("the list of accepted licences", ["licences"])


def test_what_the_radio_heard_starts_afresh_from_a_damaged_file(tmp_path: Path) -> None:
    root = tmp_path / "radio"
    root.mkdir()
    (root / "spurs.json").write_text("{")
    catalog = Catalog(root)
    assert catalog.spurs("SIM00001") == []
    assert copies(root, "spurs")
    catalog.save_spurs("SIM00001", [100_000_000], 88e6, 108e6)
    assert catalog.spurs("SIM00001") == [100_000_000]


def test_a_persons_models_file_is_left_and_the_catalogue_wavescribe_writes_is_set_aside(
    tmp_path: Path,
) -> None:
    local, catalog = tmp_path / "models.local.toml", tmp_path / "models.catalog.toml"
    local.write_text("[[model]\nid = 1\n")
    catalog.write_text("[[model]\n")
    registry = ModelRegistry.load(
        tmp_path / "models", local=local, ledger=tmp_path / "l.json", catalog=catalog
    )
    assert registry.entries()  # the models that come with Wavescribe are all there
    assert local.read_text() == "[[model]\nid = 1\n"  # never touched
    assert copies(tmp_path, "models.catalog") and not catalog.exists()
    wrong = damaged.problem()
    assert wrong is not None and wrong.startswith(f"Line 1 of {local} can't be read (")
    names = {Path(v["file"]).name: (v["name"], v["asks_again"]) for v in damaged.view()}
    assert names[local.name] == ("your own models file", [])
    assert ("the list of models added from a search", []) in names.values()
    assert "models it adds are left out" in wrong and "correct it" in wrong


def test_a_damaged_alerts_toml_is_left_and_the_examples_rules_stand_in(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    path = tmp_path / "node" / "alerts.toml"
    path.write_text("[rules\n")
    view = app.rules_view()  # as Settings -> Alerts reads them
    assert Path(view["file"]).name == "alerts.example.toml" and view["rules"]
    assert path.read_text() == "[rules\n"
    wrong = damaged.problem()
    assert wrong is not None and wrong.startswith(f"Line 1 of {path} can't be read (")
    assert "example's alert rules are used instead" in wrong
    app.rules_view()  # read again, as a page change does: said once
    assert len(damaged.view()) == 1


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


def test_serve_starts_beside_damaged_files_and_says_each_with_its_line(tmp_path: Path) -> None:
    """The whole drill, as a person meets it: serve, with a damaged stations file, alerts.toml,
    models.local.toml and ui.toml, starts; its first lines, hello and Health say each; the
    person's files are as they were, and ui.toml is set aside as a dated copy."""
    home = tmp_path / "h"
    config = home / "config"
    config.mkdir(parents=True)
    wrong = {
        "stations.toml": "[[station]\nid = 'a'\n",
        "alerts.toml": "[rules\n",
        "models.local.toml": "[[model]\n",
    }
    for name, text in wrong.items():
        (config / name).write_text(text)
    (config / "ui.toml").write_text(NOT_TOML)
    ready_path = tmp_path / "ready.json"
    log = (tmp_path / "serve.log").open("w")
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "wavescribe",
            "serve",
            "--home",
            str(home),
            "--port",
            "auto",
            "--no-store",
            "--ready-file",
            str(ready_path),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=serve_env(),
    )
    try:
        url = ready_file(ready_path, p, tmp_path / "serve.log")["url"]
        said = (tmp_path / "serve.log").read_text()
        for name in wrong:
            assert f"# Line 1 of config/{name} can't be read (" in said, said
        assert "# config/ui.toml was damaged (line 1: " in said
        assert "Traceback" not in said
        deadline = time.monotonic() + 20  # a problem is said once it has lasted 5 s
        while (hello := get(url + "api/hello"))["state"] != "problem":
            assert time.monotonic() < deadline, hello
            time.sleep(0.2)
        assert hello["problem"].startswith("Line 1 of config/")
        assert hello["problem"].endswith("(and 2 more)")
        files = get(url + "api/state")["status"]["damaged_files"]
        assert sorted(Path(f["file"]).name for f in files) == sorted([*wrong, "ui.toml"])
        [ui] = [f for f in files if f["file"].endswith("ui.toml")]
        assert ui["copy"] and Path(ui["copy"]).name.startswith("ui.damaged-")
        names = {Path(f["file"]).name: (f["name"], f["asks_again"]) for f in files}
        assert names == {
            "ui.toml": ("the settings file", ["setup", "terms", "confirmations"]),
            **{n: (NAMES[n], []) for n in wrong},
        }
    finally:
        p.send_signal(signal.SIGTERM)
        p.wait(30)
    for name, text in wrong.items():  # a person's files: as they were
        assert (config / name).read_text() == text
    assert copies(config, "ui")[0].read_text() == NOT_TOML


def test_a_damaged_radio_file_is_named_in_words_and_asks_nothing_again(tmp_path: Path) -> None:
    from wavescribe.radio.catalog import Catalog

    (tmp_path / "heard.json").write_text("{not json")
    assert Catalog(tmp_path).entries() == []
    [noted] = damaged.view()
    assert (noted["name"], noted["asks_again"]) == ("the list of what the radio heard", [])


def test_what_is_asked_again_is_one_of_the_known_steps(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="asks_again"):
        damaged.note(tmp_path / "x", "said", by_hand=False, name="x", asks_again=("everything",))
