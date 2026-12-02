# SPDX-License-Identifier: Apache-2.0
"""The list of accepted licences is written whole, through a temporary file of its own."""

import json
from pathlib import Path

from wavescribe.registry import Licenses, ModelEntry


def gated(mid: str) -> ModelEntry:
    return ModelEntry(
        mid,
        "asr",
        "fake",
        "url:https://x/m.bin",
        "u",
        "Gemma",
        "https://lic",
        "opt-in",
        False,
        ("*",),
        "",
    )


def test_accepting_a_licence_leaves_another_writers_temporary_file_alone(
    tmp_path: Path,
) -> None:
    ledger = tmp_path / "accepted.json"
    theirs = tmp_path / "accepted.tmp"  # another process halfway through its own write
    theirs.write_text("their half-written list", encoding="utf-8")
    Licenses(ledger).accept(gated("opt"), "Gemma")
    assert theirs.read_text(encoding="utf-8") == "their half-written list"
    assert json.loads(ledger.read_text(encoding="utf-8"))["opt"]["license"] == "Gemma"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["accepted.json", "accepted.tmp"]


def test_each_acceptance_rewrites_the_whole_list_and_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    ledger = tmp_path / "data" / "accepted.json"
    licenses = Licenses(ledger)
    licenses.accept(gated("one"), "Gemma")
    licenses.accept(gated("two"), "gemma")
    assert set(json.loads(ledger.read_text(encoding="utf-8"))) == {"one", "two"}
    assert [p.name for p in ledger.parent.iterdir()] == ["accepted.json"]
    assert licenses.accepted(gated("one")) and licenses.accepted(gated("two"))
