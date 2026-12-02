# SPDX-License-Identifier: Apache-2.0
"""What is kept of each kind of radio can change while the store prunes by it on another
thread: a prune works from the rules before the change or after it, whole, and never fails for
want of them (radio/bandplan.py ``POLICIES``, radio/confirmations.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.radio import bandplan
from wavescribe.radio.bandplan import apply_policies


@pytest.fixture
def node(tmp_path: Path):
    n = Running(make_app(tmp_path))
    try:
        yield n
    finally:
        n.close()
        apply_policies()


def test_changing_what_is_kept_while_the_store_prunes_never_breaks_a_prune(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, failed = node.app.store, []

    def prune() -> None:  # the store's prunes by kind, each asking the database per kind
        try:
            store.prune_short_lived()
            store.prune_catches()
            store.prune_marks()
            store.prune_outbox()
        except Exception as e:  # noqa: BLE001 - what the store's own prune thread would only log
            failed.append(e)

    class Changing(dict):  # the table in effect: a prune comes at any moment it is half made
        def clear(self) -> None:
            super().clear()
            prune()

        def update(self, *a: Any, **k: Any) -> None:
            super().update(*a, **k)
            prune()

        def __setitem__(self, key: str, value: bandplan.Policy) -> None:
            super().__setitem__(key, value)
            prune()

        def __delitem__(self, key: str) -> None:
            super().__delitem__(key)
            prune()

    monkeypatch.setattr(bandplan, "POLICIES", Changing(bandplan.POLICIES))
    admin = token(node, "admin")
    for days in (3, 5):
        body = {"text_days": days}
        status, got, _ = call(node, "POST", "/radio/policy/amateur", admin, body=body)
        assert status == 200, got
        prune()  # and once it is in effect
    assert bandplan.POLICIES["amateur"].text_days == 5
    assert failed == []
