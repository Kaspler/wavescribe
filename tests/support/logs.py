# SPDX-License-Identifier: Apache-2.0
"""Reading log lines back in tests, and the app log as serve writes it."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest

from wavescribe.log import JsonFormatter

# A key=value pair of a terminal line: the value bare, or quoted as JSON quotes a string
# (``wavescribe.log.field_text``).
_PAIR = re.compile(r'(?<!\S)(\w+)=("(?:[^"\\]|\\.)*"|[^\s"=\\]*)(?!\S)')


def fields_of(line: str) -> dict[str, str]:
    """The key=value pairs of a terminal line (``ConsoleFormatter``), each value as the text it
    was written from; of a key written twice, the last."""
    return {k: json.loads(v) if v.startswith('"') else v for k, v in _PAIR.findall(line)}


@pytest.fixture
def json_log(tmp_path: Path):
    """The app log as serve writes it (``wavescribe.jsonl``: JSON lines, INFO and up)."""
    path = tmp_path / "wavescribe.jsonl"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("wavescribe")
    level = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    yield path
    root.removeHandler(handler)
    root.setLevel(level)
    handler.close()
