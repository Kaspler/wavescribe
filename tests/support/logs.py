# SPDX-License-Identifier: Apache-2.0
"""Reading log lines back in tests."""

import json
import re

# A key=value pair of a terminal line: the value bare, or quoted as JSON quotes a string
# (``wavescribe.log.field_text``).
_PAIR = re.compile(r'(?<!\S)(\w+)=("(?:[^"\\]|\\.)*"|[^\s"=\\]*)(?!\S)')


def fields_of(line: str) -> dict[str, str]:
    """The key=value pairs of a terminal line (``ConsoleFormatter``), each value as the text it
    was written from; of a key written twice, the last."""
    return {k: json.loads(v) if v.startswith('"') else v for k, v in _PAIR.findall(line)}
