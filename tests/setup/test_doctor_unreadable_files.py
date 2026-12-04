# SPDX-License-Identifier: Apache-2.0
"""`wavescribe doctor` says what serve does beside a stations or alerts file it can't read:
serve starts without what the stations file lists, or with the example's alert rules in place
of the alerts file; it stops only for alert rules it can read but not use."""

from pathlib import Path

from tests.support.doctor import folder, no_real_launchd, run  # noqa: F401 (fixtures)
from wavescribe.doctor import FAIL


def test_serve_is_said_to_start_without_a_stations_file_it_cant_read(
    folder: Path,  # noqa: F811
) -> None:
    (folder / "config" / "stations.toml").write_text(
        '[[station]]\nid = "uno"\nlanguage = [\n', encoding="utf-8"
    )
    check = run(folder)["stations"][0]
    assert check.status == FAIL
    assert "serve stops" not in check.fix and "serve starts without the stations" in check.fix


def test_the_example_rules_are_said_to_stand_in_for_an_alerts_file_it_cant_read(
    folder: Path,  # noqa: F811
) -> None:
    (folder / "config" / "alerts.toml").write_text("[rules\n", encoding="utf-8")
    check = run(folder)["alerts"][0]
    assert check.status == FAIL
    assert "serve stops" not in check.fix and "the example's alert rules" in check.fix


def test_serve_is_said_to_stop_for_alert_rules_it_reads_but_cant_use(
    folder: Path,  # noqa: F811
) -> None:
    (folder / "config" / "alerts.toml").write_text(
        '[actions]\ncritical = ["speak:fr"]\n', encoding="utf-8"
    )
    check = run(folder)["alerts"][0]
    assert check.status == FAIL and "serve stops with this message" in check.fix
