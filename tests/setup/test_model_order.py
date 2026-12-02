# SPDX-License-Identifier: Apache-2.0
"""The order speech models are tried in, changed through ``/api/v1``: the stations are planned
by it at once, and one the order leaves without a model is kept to listening, and says why."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from tests.pipeline.test_pipeline import ENTRY
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.registry import ModelRegistry


def three(root: Path) -> ModelRegistry:
    """Speech models p and q on disk, and r, known but never downloaded; m does the rest."""
    speech = [dataclasses.replace(ENTRY, id=i, capability="asr") for i in ("p", "q", "r")]
    reg = ModelRegistry(
        [ENTRY, *speech],
        {"vad": ["m"], "asr": ["p", "q", "r"], "translate": ["m"]},
        models_dir=root / "models",
    )
    for i in ("m", "p", "q"):
        (root / "models" / i).mkdir(parents=True)
        (root / "models" / i / "x").write_bytes(b"")
    return reg


def row(r: Running, sid: str, tok: str) -> dict:
    status, data, _ = call(r, "GET", f"/stations/{sid}", tok)
    assert status == 200, data
    return data


def test_a_new_model_order_plans_the_stations_by_it_at_once(tmp_path: Path) -> None:
    r = Running(make_app(tmp_path, models=three, start=["a"]))
    try:
        admin = token(r, "admin")
        assert (row(r, "a", admin)["asr_model"], row(r, "b", admin)["asr_model"]) == ("p", "p")

        order = {"capability": "asr", "ids": ["q", "p", "r"]}
        assert call(r, "POST", "/models/chain", admin, order)[:2] == (200, {"ok": True})
        a, b = row(r, "a", admin), row(r, "b", admin)
        assert (a["asr_model"], a["listen_only"], b["asr_model"]) == ("q", False, "q")

        nothing_here = {"capability": "asr", "ids": ["r"]}  # never downloaded
        assert call(r, "POST", "/models/chain", admin, nothing_here)[0] == 200
        a = row(r, "a", admin)
        assert (a["asr_model"], a["listen_only"]) == (None, True)
        assert a["reason"]  # what to download, in its words
    finally:
        r.close()
