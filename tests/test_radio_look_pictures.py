# SPDX-License-Identifier: Apache-2.0
"""A look around shows each stretch's picture as soon as it is swept (``Progress.spectrum``,
radio/scan.py), not once every stretch is swept and FM's names are read."""

from __future__ import annotations

import numpy as np
import pytest

from wavescribe.radio import scan as S
from wavescribe.radio.scope import default_groups, runs, scope


def test_each_stretch_is_pictured_as_soon_as_it_is_swept(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, int | None, int | None]] = []  # phase, run pictured, its low edge

    def sweep(serial, lo, hi, **kw):
        f = np.arange(lo, hi, kw["bin_hz"])
        return S.Sweep(int(lo), int(hi), kw["bin_hz"], f, np.full(len(f), -40.0), 1.0)

    def on_progress(p: S.Progress) -> None:
        lo = round(p.spectrum["start_mhz"] * 1e6) if p.spectrum is not None else None
        seen.append((p.phase, p.run, lo))

    monkeypatch.setattr(S, "sweep", sweep)
    plan = runs(scope(default_groups("cept"), "cept").bands, "cept")
    S.scan_runs("SN0042", plan, "cept", rds=False, on_progress=on_progress)
    pictured = list(dict.fromkeys((k, lo) for phase, k, lo in seen if k is not None))
    assert [k for k, _ in pictured] == list(range(len(plan)))  # each run, in turn
    assert [lo for _, lo in pictured] == [r.lo_hz for r in plan]
    # A run's picture comes before the next run's sweep starts.
    first_of_second = next(i for i, (_, k, _) in enumerate(seen) if k == 1)
    assert all(k in (None, 0) for _, k, _ in seen[:first_of_second])
