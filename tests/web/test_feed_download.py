# SPDX-License-Identifier: Apache-2.0
"""Health's download of the last 24 hours, asked as the page asks it (manage/Status.tsx): CSV or
NDJSON, up to 10,000 lines from the oldest, nothing from before the day (docs/FEATURES.md,
Privacy and kinds of radio)."""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.pipeline import result

DAY = 86400
CAP = 10_000


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def download(node: Running, fmt: str, since: int, limit: int = CAP) -> list[str]:
    """The texts of the download, in its order."""
    path = f"/feed/v1/utterances?format={fmt}&since={since}&limit={limit}"
    status, body = node.call("GET", path)
    assert status == 200, body
    text = body.decode()
    if fmt == "csv":
        return [r["text"] for r in csv.DictReader(io.StringIO(text))]
    return [json.loads(line)["text"] for line in text.splitlines() if line]


def test_the_days_download_is_its_oldest_10000_lines_in_order(node: Running) -> None:
    store, now = node.app.store, time.time()
    assert store.add_transcript(result("a", "ontem", now - DAY - 600)) is not None
    said = [f"linha {i}" for i in range(CAP + 2)]  # two more than a download carries
    for i, text in enumerate(said):
        assert store.add_transcript(result("ab"[i % 2], text, now - DAY + 600 + i)) is not None
    since = round(now) - DAY  # as the page asks it
    for fmt in ("csv", "ndjson"):
        assert download(node, fmt, since) == said[:CAP], fmt  # the two newest are left out
    # Asked for more, it still gives no more than 10,000.
    assert len(download(node, "ndjson", since, limit=CAP + 1)) == CAP
