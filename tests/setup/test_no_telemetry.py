"""No library Wavescribe loads keeps or sends telemetry. onnxruntime (the speech detector)
starts a telemetry store under ~/Library/Application Support/Microsoft the first time it makes a
session, unless ORT_DISABLE_TELEMETRY is set before it loads; importing Wavescribe sets it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SESSION = """
import onnxruntime as ort
try:
    ort.InferenceSession(b"not a model", providers=["CPUExecutionProvider"])
except Exception:
    pass  # refused, but onnxruntime has started by now
"""


def _files_after(home: Path, code: str) -> list[Path]:
    home.mkdir()
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    subprocess.run([sys.executable, "-I", "-c", code], env=env, cwd=home, check=True, timeout=120)
    return [p for p in home.rglob("*") if p.is_file()]


def test_importing_wavescribe_keeps_onnxruntime_from_starting_its_telemetry(
    tmp_path: Path,
) -> None:
    pytest.importorskip("onnxruntime")
    if not _files_after(tmp_path / "plain", SESSION):
        pytest.skip("this onnxruntime starts no telemetry store, so there is nothing to stop")
    assert _files_after(tmp_path / "wavescribe", "import wavescribe\n" + SESSION) == []


def test_the_switches_are_set_on_import() -> None:
    import os

    import wavescribe  # noqa: F401

    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_the_program_a_person_runs_passes_the_switches_to_what_it_starts(tmp_path: Path) -> None:
    """Through the command line: a scan starts rtl_power, here a stand-in that writes down the
    switches it was given. The shell gives none, so they come from Wavescribe."""
    from tests.page_fixture import prepare

    env = prepare(tmp_path)
    for switch in ("HF_HUB_DISABLE_TELEMETRY", "ORT_DISABLE_TELEMETRY"):
        env.pop(switch, None)
    told, tool = tmp_path / "told.txt", tmp_path / "bin" / "rtl_power"
    tool.rename(tool.with_name("rtl_power.stand-in"))
    tool.write_text(
        "#!/bin/sh\n"
        f'echo "$HF_HUB_DISABLE_TELEMETRY $ORT_DISABLE_TELEMETRY" >> "{told}"\n'
        f'exec "{tool.with_name("rtl_power.stand-in")}" "$@"\n'
    )
    tool.chmod(0o755)
    scan = [sys.executable, "-m", "wavescribe", "radio", "scan", "a", "fm"]
    subprocess.run(
        [*scan, "--config", "stations.toml"], env=env, cwd=tmp_path, timeout=120, check=True
    )
    assert set(told.read_text().splitlines()) == {"1 1"}  # each time it ran
