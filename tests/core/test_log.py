# SPDX-License-Identifier: Apache-2.0
"""What third-party libraries print while Wavescribe runs: on the terminal only what matters
(and all of it with -v); their routine notes go to the log."""

from __future__ import annotations

import importlib.util
import logging
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

XNNPACK = "INFO: Created TensorFlow Lite XNNPACK delegate for CPU."
# transformers comes with the MLX speech models, which install on Apple silicon only.
TRANSFORMERS = importlib.util.find_spec("transformers") is not None


def test_a_native_librarys_routine_line_goes_to_the_log_and_the_rest_to_the_terminal(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    from wavescribe.log import native_stderr

    log = logging.getLogger("wavescribe.test")
    with caplog.at_level("DEBUG", logger="wavescribe.test"), native_stderr(log, ("XNNPACK",)):
        os.write(2, f"{XNNPACK}\nERROR: something real\n".encode())
    err = capfd.readouterr().err
    assert XNNPACK not in err and "ERROR: something real" in err
    assert [r.getMessage() for r in caplog.records] == [f"native: {XNNPACK}"]
    assert caplog.records[0].levelno == logging.DEBUG
    os.write(2, b"after\n")  # file descriptor 2 is the terminal's again
    assert capfd.readouterr().err == "after\n"


def test_the_speech_and_music_gate_keeps_litert_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    import ai_edge_litert.interpreter as litert

    from wavescribe.gate.yamnet import YamnetGate

    class Interpreter:  # what LiteRT does as it opens a model: a line on fd 2, from C++
        def __init__(self, **_kw: object) -> None:
            os.write(2, f"{XNNPACK}\n".encode())

        def allocate_tensors(self) -> None:
            pass

        def get_input_details(self) -> list[dict]:
            return [{"index": 0}]

        get_output_details = get_input_details

    monkeypatch.setattr(litert, "Interpreter", Interpreter)
    model = tmp_path / "yamnet.tflite"
    with zipfile.ZipFile(model, "w") as z:
        z.writestr("yamnet_label_list.txt", "Speech\nMusic\n")
    YamnetGate(model)
    assert XNNPACK not in capfd.readouterr().err


@pytest.mark.skipif(not TRANSFORMERS, reason="transformers isn't installed here")
@pytest.mark.parametrize(("verbose", "shown"), [(False, False), (True, True)])
def test_transformers_notes_show_on_the_terminal_only_with_verbose(
    verbose: bool, shown: bool
) -> None:
    """Loading Whisper's tokenizer printed a long note about a setting transformers ignores."""
    level = "INFO" if verbose else "WARNING"
    code = (
        "import logging; from wavescribe.log import setup_logging; "
        f"setup_logging(None, console_level=logging.{level}); "
        "from transformers.utils import logging as tl; "
        "tl.get_logger('transformers.tokenization_utils_base').warning('a note about a setting')"
    )
    env = {k: v for k, v in os.environ.items() if k != "TRANSFORMERS_VERBOSITY"}
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120
    )
    assert done.returncode == 0, done.stderr
    assert ("a note about a setting" in done.stderr) == shown
    assert ("PyTorch was not found" in done.stderr) == shown  # said as transformers loads


def test_the_log_file_masks_serials_as_the_terminal_does(tmp_path: Path) -> None:
    """People paste the log file into issues too: a receiver is named by its id there, and a
    serial without one, or in an rtl tool's words, shows its last digits only."""
    code = (
        "import logging, sys; from wavescribe.log import event, setup_logging; "
        "setup_logging(__import__('pathlib').Path(sys.argv[1])); "
        "log = logging.getLogger('wavescribe.sources.sdr'); "
        "event(log, 'receiver_trouble', logging.WARNING, device='a', serial='SIM00001', "
        "trouble='unplugged', said='0:  Blog V4, SN: SIM00001'); "
        "event(log, 'receiver_trouble', serial='SIM00002', trouble='busy', seen='usb'); "
        "log.warning('rtl_sdr said SN: SIM00003', extra={'fields': {'stations': ['SN: SIM00004']}})"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    text = (tmp_path / "wavescribe.jsonl").read_text(encoding="utf-8")
    assert "SIM0000" not in text and "SIM0000" not in done.stderr
    import json

    named, alone, said = [json.loads(line) for line in text.splitlines()]
    assert named["device"] == "a" and "serial" not in named
    assert named["said"] == "0:  Blog V4, SN: …0001"
    assert alone["serial"] == "…0002" and alone["seen"] == "usb"
    assert said["msg"] == "rtl_sdr said SN: …0003" and said["stations"] == ["SN: …0004"]
    shown = [line.split(": ", 1)[1] for line in done.stderr.splitlines()]  # the terminal
    assert shown[0] == 'receiver_trouble device=a trouble=unplugged said="0:  Blog V4, SN: …0001"'


def test_a_terminal_line_gives_back_every_fields_value_whole() -> None:
    """A value with a space (an audit line's ``act``), a quote, an equals sign or a line break
    is quoted, so the line splits back into the pairs it was written from; one word stays
    bare."""
    from tests.support.logs import fields_of
    from wavescribe.log import ConsoleFormatter

    values = {
        "act": "reading aloud",
        "route": "/api/v1/stations/{id}/start",
        "status": 200,
        "quote": 'he said "stop" = now',
        "folder": "C:\\data\\new",
        "said": "line one\nline two",
        "empty": "",
        "name": "Rádio Ελλάδα",
        "acts": "terms,region",
    }
    record = logging.LogRecord("wavescribe.api.audit", logging.INFO, "", 0, "api %s", ("x",), None)
    record.fields = values
    line = ConsoleFormatter().format(record)
    assert "\n" not in line
    assert fields_of(line) == {k: str(v) for k, v in values.items()}
    words = line.split()
    assert "status=200" in words and "acts=terms,region" in words


ONE_THEN_THE_NEXT = """
import logging

from wavescribe.log import setup_logging


def test_one_runs_the_programs_logging(capsys):
    setup_logging(None)
    logging.getLogger("wavescribe.one").warning("said in the first")
    assert "said in the first" in capsys.readouterr().err


def test_the_next_logs_into_its_own_capture(capsys, caplog):
    logging.getLogger("wavescribe.next").warning("said in the next")
    assert "Logging error" not in capsys.readouterr().err
    assert [r.getMessage() for r in caplog.records] == ["said in the next"]
"""


def test_a_test_that_sets_up_logging_leaves_none_of_it_to_the_next(tmp_path: Path) -> None:
    """`listen` and `serve` set up the program's logging: a console handler on the stderr
    captured for that test, and the "wavescribe" logger kept from the root. The next test on the
    same worker then logged into a capture already closed ("--- Logging error ---"), and caplog
    saw nothing. Two tests, one after the other in one process, with the tests' shared
    fixtures."""
    (tmp_path / "test_two.py").write_text(ONE_THEN_THE_NEXT, encoding="utf-8")
    root = Path(__file__).parents[2]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), str(root / "src")])}
    run = [sys.executable, "-m", "pytest", "-p", "tests.conftest", "-p", "no:cacheprovider"]
    done = subprocess.run(
        [*run, "-q", "--rootdir", str(tmp_path), str(tmp_path / "test_two.py")],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 passed" in done.stdout
