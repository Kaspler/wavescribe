# SPDX-License-Identifier: Apache-2.0
"""``wavescribe recent``: the last lines written down, read from the store as ``search`` reads
it, so with Wavescribe running or not."""

from __future__ import annotations

import json
import time
from pathlib import Path

from tests.web.test_agent import UTTERANCE_KEYS, stored
from wavescribe.cli import main
from wavescribe.store import Store


def run(capsys, h: Path, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(h), *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def utterances(capsys, h: Path, *argv: str) -> list[dict]:
    """``recent ARGV --json``'s lines."""
    out = run(capsys, h, "recent", *argv, "--json")[1]
    return [json.loads(line) for line in out.splitlines()]


def ids(capsys, h: Path, *argv: str) -> list[int]:
    return [u["id"] for u in utterances(capsys, h, *argv)]


def test_recent_prints_the_last_lines_newest_last_with_their_translations(
    tmp_path: Path, capsys
) -> None:
    h = tmp_path / "h"
    code, out, err = run(capsys, h, "recent")
    assert (code, out) == (1, "") and "nothing stored yet" in err
    store = Store(h / "data" / "wavescribe.db")
    first = stored(store, "a", "Primeira linha de teste", ago=300)
    second = stored(store, "b", "Segunda linha de teste", ago=200, en="Second test line")
    third = stored(
        store,
        "a",
        "Terceira linha de teste",
        ago=100,
        en="Third test line",
        fr="Troisième ligne de test",
    )
    store.close()

    code, out, _ = run(capsys, h, "recent")
    rows = out.splitlines()
    assert code == 0 and len(rows) == 6
    assert rows[0].endswith("] a          PT   Primeira linha de teste")
    assert rows[1].endswith("] b          PT   Segunda linha de teste")
    assert rows[2].split() == ["EN", "Second", "test", "line"] and rows[2].startswith(" " * 20)
    assert rows[3].endswith("Terceira linha de teste") and rows[5].split()[0] == "FR"

    only_a = utterances(capsys, h, "--station", "a")
    assert [u["id"] for u in only_a] == [first, third]
    assert all(set(u) == UTTERANCE_KEYS and u["station"]["id"] == "a" for u in only_a)
    assert only_a[1]["translations"] == {"en": "Third test line", "fr": "Troisième ligne de test"}
    assert ids(capsys, h, "--station", "a", "--station", "b") == [first, second, third]
    assert ids(capsys, h, "--station", "b", "a") == [first, second, third]
    assert ids(capsys, h, "--limit", "2") == [second, third]  # the latest, newest last
    assert ids(capsys, h, "--since", str(time.time() - 150)) == [third]
    assert run(capsys, h, "recent", "--station", "c") == (1, "", "nothing written down on c\n")
