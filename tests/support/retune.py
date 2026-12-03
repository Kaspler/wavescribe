# SPDX-License-Identifier: Apache-2.0
"""Retuning for the tests: the centre of the 2 m band, stations on a receiver tuned there, and an
app running them."""

from pathlib import Path

from tests.support.app import Running, make_app
from wavescribe.radio.watch import plan_centre, plan_window


def two_metres_centre() -> float:
    watch, _, width = plan_window("2m", "cept", rate=2_400_000)
    return plan_centre(watch, width, 2_400_000) / 1e6


def stations(centre: float, *more: dict) -> dict:
    """A receiver ``a`` at ``centre`` MHz with a 2 m watch on it, and a stream."""
    return {
        "defaults": {"language": "de-DE", "translate_to": ["en"]},
        "radio": {"region": "cept"},
        "device": [{"id": "a", "serial": "SN0042", "center_mhz": centre, "gain_db": 30}],
        "station": [
            {"id": "stream", "name": "Stream", "stream": "http://example.test/s"},
            {"id": "ham2m", "name": "Two metres", "device": "a", "watch": "2m"},
            *more,
        ],
    }


def running(tmp_path: Path, raw: dict, **kw) -> Running:
    r = Running(make_app(tmp_path, stations=raw, **kw))
    return r
