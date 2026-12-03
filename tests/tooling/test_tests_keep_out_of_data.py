# SPDX-License-Identifier: Apache-2.0
"""A test never reads or writes the checkout's data/: an app a test runs keeps its radio's heard
catalogue in the test's folder. App makes it on data/radio unless told otherwise, so Running
(tests/support/app.py) refuses an app started without one."""

from pathlib import Path

import pytest

from tests.support.alerts import pack
from tests.support.app import ALERTS, BASE, Running, registry
from wavescribe.app import App
from wavescribe.config import parse_stations
from wavescribe.settings import Settings
from wavescribe.store import Store


def test_an_app_started_without_its_catalogue_in_the_tests_folder_is_refused(
    tmp_path: Path,
) -> None:
    root = tmp_path / "node"
    root.mkdir()
    (root / "alerts.toml").write_text(ALERTS)
    app = App(
        parse_stations(BASE, root / "stations.toml"),
        Settings(root / "ui.toml"),
        registry(root),
        store=Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=[],
    )
    try:
        with pytest.raises(AssertionError, match="data/radio"):
            Running(app)
    finally:
        app.close()
