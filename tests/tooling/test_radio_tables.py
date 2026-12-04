# SPDX-License-Identifier: Apache-2.0
"""scripts/radio_tables.py, which writes the guides' tables that copy what the program holds:
each table has a row for every entry the program has, and a guide's table is replaced once,
then held."""

import importlib.util
import sys
from pathlib import Path

import pytest

from wavescribe.radio.achievements import definitions
from wavescribe.radio.antennas import kinds as antenna_kinds
from wavescribe.radio.bandplan import DEFAULT_POLICIES, REGIONS
from wavescribe.radio.kinds import KIND_NAMES


@pytest.fixture(scope="module")
def tables():
    path = Path(__file__).resolve().parents[2] / "scripts" / "radio_tables.py"
    spec = importlib.util.spec_from_file_location("radio_tables", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("radio_tables", module)  # its dataclass looks it up
    spec.loader.exec_module(module)
    return module


def rows(text: str) -> list[list[str]]:
    lines = text.strip().split("\n")[2:]
    return [[c.strip() for c in line.strip("|").split(" | ")] for line in lines]


def test_every_kind_of_radio_has_a_row_with_its_defaults(tables):
    kinds = rows(tables.kinds())
    assert [r[0] for r in kinds] == [f"{n.label} (`{k}`)" for k, n in KIND_NAMES.items()]
    assert set(KIND_NAMES) == set(DEFAULT_POLICIES)
    by = {r[0].split("`")[1]: r for r in kinds}
    assert by["broadcast"][1:] == [
        "no",
        "a year",
        "a week, at most 2 GB",
        "yes",
        "yes, with the words",
    ]
    assert by["private"][1:3] == ["yes, once", "nothing: shown live only"]
    assert by["amateur"][5] == "yes, without the words"


def test_every_region_antenna_kind_and_achievement_has_a_row(tables):
    assert [r[0] for r in rows(tables.regions())] == [f"`{r}`" for r in REGIONS]
    keys = [k.strip("` ") for r in rows(tables.antennas()) for k in r[1].split(",")]
    assert sorted(keys) == sorted(antenna_kinds())
    assert [r[0] for r in rows(tables.achievements())] == [a.title for a in definitions()]


GUIDE = """# A guide

## Kinds

Before.

| Class | Old |
|---|---|
| broadcast | yes |

After.

## Next

| Class | Other |
|---|---|
| x | y |
"""


def test_a_hand_written_table_is_replaced_once_then_held(tables, tmp_path, monkeypatch, capsys):
    (tmp_path / "GUIDE.md").write_text(GUIDE, encoding="utf-8")
    place = tables.Place("GUIDE.md", "Kinds", was="Class")
    monkeypatch.setitem(tables.PLACES, "kinds", [place])

    assert tables.main(["--check"], tmp_path) == 0  # not written yet: said, not failed
    assert "still written by hand" in capsys.readouterr().out

    assert tables.main([], tmp_path) == 0
    text = (tmp_path / "GUIDE.md").read_text(encoding="utf-8")
    assert tables.kinds() in text
    assert "Before.\n\n| Kind |" in text and "|\n\nAfter." in text
    assert "| x | y |" in text  # the next section's table is left
    assert tables.main(["--check"], tmp_path) == 0

    (tmp_path / "GUIDE.md").write_text(text.replace("a year", "two years"), encoding="utf-8")
    assert tables.main(["--check"], tmp_path) == 1
    assert "differs" in capsys.readouterr().err


def test_a_place_whose_section_is_gone_fails(tables, tmp_path, monkeypatch, capsys):
    (tmp_path / "GUIDE.md").write_text(GUIDE.replace("## Kinds", "## Renamed"), encoding="utf-8")
    monkeypatch.setitem(tables.PLACES, "kinds", [tables.Place("GUIDE.md", "Kinds", was="Class")])
    assert tables.main(["--check"], tmp_path) == 1
    assert "isn't there" in capsys.readouterr().err
