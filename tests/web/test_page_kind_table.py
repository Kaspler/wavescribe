# SPDX-License-Identifier: Apache-2.0
"""The page's tests read the server's table of what may be done with each kind of radio from a
committed file (frontend/tests/fixtures/kindTable.json): ``kind_rules`` by default, once
listening to private radio is confirmed, and once keeping more of it is too while its words are
still kept no days, the kinds' names and warnings, the confirmations'
sentences and the default policies. Built here from the server's own functions, it must be the
same, so the page's tests can't drift from the server. After a change to the table, write it
again with ``WAVESCRIBE_WRITE_PAGE_FIXTURES=1 pytest tests/web/test_page_kind_table.py``."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from wavescribe.radio import bandplan, confirmations, kinds, offers

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "frontend" / "tests" / "fixtures" / "kindTable.json"


def page_table(monkeypatch: pytest.MonkeyPatch) -> str:
    """The file's text, as the server's functions give it on a fresh install."""
    monkeypatch.setattr(bandplan, "POLICIES", dict(bandplan.DEFAULT_POLICIES))
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    defaults = offers.kind_rules()
    monkeypatch.setattr(confirmations, "CONFIRMED", {"private": {"listen": None}})
    private_listen = offers.kind_rules()
    # keeping more ticked too, its words still kept no days: a setting closes Caught on the air
    kept_more = {"private": {"listen": None, "keep_more": None}}
    monkeypatch.setattr(confirmations, "CONFIRMED", kept_more)
    private_kept_more = offers.kind_rules()
    monkeypatch.setattr(confirmations, "CONFIRMED", {})
    says = {
        k: {a: confirmations.says(k, a) for a in confirmations.ACTS if confirmations.asks(k, a)}
        for k in kinds.KIND_NAMES
    }
    # as the radio view gives them: a kind's days a number, "keep" or "never"
    policies = {k: bandplan.policy_view(v) for k, v in bandplan.DEFAULT_POLICIES.items()}
    out = {
        "defaults": defaults,
        "private_listen": private_listen,
        "private_kept_more": private_kept_more,
        "kind_names": kinds.view(),
        "says": says,
        "policies": policies,
    }
    return json.dumps(out, indent=1, ensure_ascii=False) + "\n"


def test_the_page_s_kind_table_is_the_server_s(monkeypatch: pytest.MonkeyPatch) -> None:
    want = page_table(monkeypatch)
    if os.environ.get("WAVESCRIBE_WRITE_PAGE_FIXTURES") == "1":
        FIXTURE.write_text(want, encoding="utf-8")
    assert FIXTURE.read_text(encoding="utf-8") == want, (
        "frontend/tests/fixtures/kindTable.json differs from the server's table: write it again "
        "with WAVESCRIBE_WRITE_PAGE_FIXTURES=1 pytest tests/web/test_page_kind_table.py"
    )
