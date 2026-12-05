# SPDX-License-Identifier: Apache-2.0
"""A matrix test's kept rows (tests/support/matrix.py) are only read by a plain run: a changed
row fails the test and is shown, and the file stays as it was. Only ``WAVESCRIBE_REGEN_MATRIX=1``
writes them, keeping the file's notes."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support import matrix


def test_a_plain_run_shows_a_changed_row_and_never_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(matrix.REGEN, raising=False)
    path = tmp_path / "rows.txt"
    path.write_text("# a note\nrow one\nrow two\n", "utf-8")
    before = path.read_bytes()
    assert matrix.changed(path, ["row one", "row two"]) == []
    assert matrix.changed(path, ["row one", "row 2"]) == ["- row two", "+ row 2"]
    assert matrix.changed(path, ["row two", "row one"]) == ["~ the same rows, in another order"]
    assert path.read_bytes() == before


def test_regenerating_writes_the_rows_under_the_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(matrix.REGEN, "1")
    path = tmp_path / "rows.txt"
    path.write_text("# a note\nrow one\n", "utf-8")
    assert matrix.changed(path, ["row 1", "row 2"]) == []
    assert path.read_text("utf-8") == "# a note\nrow 1\nrow 2\n"


def test_rows_chosen_by_hand_are_never_written_even_regenerating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(matrix.REGEN, "1")
    path = tmp_path / "chosen.txt"
    path.write_text("# why the first\nrow one\n# why the second\nrow two\n", "utf-8")
    before = path.read_bytes()
    assert matrix.chosen(path, ["row one", "row two"]) == []
    assert matrix.chosen(path, ["row one", "row 2"]) == ["- row two", "+ row 2"]
    assert path.read_bytes() == before
