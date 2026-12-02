# SPDX-License-Identifier: Apache-2.0
"""What is kept of each kind of radio can change while the store prunes by it on another
thread: a prune works from the rules before the change or after it, whole, and never fails for
want of them (radio/bandplan.py ``POLICIES``, radio/confirmations.py)."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import call, token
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
    node: Running,
) -> None:
    admins = [token(node, "admin") for _ in range(6)]  # each token may make 30 calls at once
    store, failed, stop = node.app.store, [], threading.Event()

    def prune() -> None:  # the store's prunes by kind, each asking the database per kind
        while not stop.is_set():
            try:
                store.prune_short_lived()
                store.prune_catches()
                store.prune_marks()
                store.prune_outbox()
            except Exception as e:  # noqa: BLE001 - what the store's own prune thread would only log
                failed.append(e)

    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # threads change hands often, as on a busy machine
    pruner = threading.Thread(target=prune, daemon=True)
    pruner.start()
    try:
        for i in range(150):
            body = {"text_days": 3 + i % 5}
            status, got, _ = call(node, "POST", "/radio/policy/amateur", admins[i % 6], body=body)
            assert status == 200, got
    finally:
        stop.set()
        pruner.join(10)
        sys.setswitchinterval(switch)
    assert failed == []
