# SPDX-License-Identifier: Apache-2.0
"""A frequency is written to the hertz wherever Wavescribe writes one (``bandplan.mhz_text``):
446.00625, PMR446's first channel, 6.25 kHz off a round number, is never written 446.006, which
is no channel at all. Through the commands and through the API; the scan's receiver is the
stand-in rtl_power."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.radio.test_radio_look_around import radio  # noqa: F401 (fixture)
from tests.support.app import Running
from tests.support.v1 import call, token
from tests.tooling.test_running_commands import held, run


def test_a_6_25_khz_channel_is_written_to_the_hertz_by_the_commands_and_the_api(
    radio: Running,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    h = tmp_path / "h"
    with held(h, monkeypatch, url=f"{radio.url}/"):
        code, out, err = run(capsys, h, "radio", "found", "save", "446.00625", "--name", "One")
        assert code == 0 and out.startswith("Saved 446.00625 MHz:"), (out, err)
        code, out, err = run(capsys, h, "radio", "found")
        assert code == 0 and out.startswith("446.00625 MHz"), (out, err)

    control = token(radio, "control", all_kept=True)  # given private radio: told the range
    body = {"device": "x", "start_mhz": 446.00625, "stop_mhz": 446.19375}
    status, got, _ = call(radio, "POST", "/radio/scan", control, body=body)
    assert status == 200 and got["scan"]["what"] == "446.00625 to 446.19375 MHz", got
    call(radio, "DELETE", "/radio/scan", control)
    radio.app.radio.wait_scan(10.0)
