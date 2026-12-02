# SPDX-License-Identifier: Apache-2.0
"""A person's own keyword pack takes the place of the shipped one for its language only: the
shipped packs of the other languages keep working, in a home of its own (as the Mac app's), with
the home's own alert rules or the example ones."""

from pathlib import Path

import pytest

from wavescribe.cli import main


def check(home: Path, language: str, text: str) -> int:
    return main(["--home", str(home), "alerts", "check", "--language", language, text])


@pytest.mark.parametrize("own_rules", [True, False], ids=["own rules", "example rules"])
def test_an_own_pack_for_one_language_leaves_the_shipped_packs_of_the_others(
    tmp_path: Path, own_rules: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    (home / "config" / "keywords").mkdir(parents=True)
    (home / "config" / "keywords" / "pt.toml").write_text(
        'language = "pt"\n[topics]\nwater = ["torneira seca"]\n', encoding="utf-8"
    )
    if own_rules:
        (home / "config" / "alerts.toml").write_text(
            '[[rule]]\nid = "water"\ntopics = ["water"]\nseverity = "medium"\n', encoding="utf-8"
        )
    assert check(home, "es-ES", "Hay un corte de agua en el barrio") == 0  # shipped Spanish
    assert check(home, "de-DE", "Das Wasser ist nicht trinkbar") == 0  # shipped German
    assert check(home, "pt-PT", "A torneira seca no bairro todo") == 0  # their own Portuguese
    assert "water" in capsys.readouterr().out
    assert check(home, "pt-PT", "Corte de água no bairro todo") == 1  # instead of the shipped one
