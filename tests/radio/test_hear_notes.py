# SPDX-License-Identifier: Apache-2.0
"""A wide signal that isn't FM radio is heard as narrow FM or AM, which make what they can of
it: the note beside its Hear it says so (``hear_note``), on a scan's find, a find of the heard
list (as kept and as the plan gives it), and a mark. Narrow finds, FM radio and digital radio
have none here: digital radio's note is its kind's (``kind_rules``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.probe import keeper, mark
from wavescribe.radio import offers, plan
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.scan import Signal

FM = 98_300_000  # a broadcast FM station
HAM = 145_500_000  # the 2 m amateur band: narrow FM channels
DAB = 225_648_000  # a DAB block: digital radio


def signal(freq: int, privacy: str, width_hz: float, mode: str | None) -> Signal:
    return Signal(freq, -30.0, 20.0, width_hz, mode=mode, privacy=privacy)


def test_the_note_goes_only_on_a_wide_signal_that_isnt_fm_radio() -> None:
    assert offers.hear_note("amateur", wide=True, fm=False) == offers.WIDE_NOTE
    assert offers.hear_note("private", wide=True, fm=False) == offers.WIDE_NOTE
    assert offers.hear_note("broadcast", wide=True, fm=True) is None  # FM radio
    assert offers.hear_note("amateur", wide=False, fm=False) is None  # narrow
    assert offers.hear_note("digital", wide=True, fm=False) is None  # its kind's note says it


def test_a_scans_find_carries_its_note() -> None:
    notes = [
        signal(HAM, "amateur", 150_000, "nfm").to_dict()["hear_note"],
        signal(HAM, "amateur", 12_500, "nfm").to_dict()["hear_note"],
        signal(FM, "broadcast", 180_000, "wfm").to_dict()["hear_note"],
        signal(DAB, "digital", 1_500_000, None).to_dict()["hear_note"],
    ]
    assert notes == [offers.WIDE_NOTE, None, None, None]


def test_the_plans_find_carries_its_note(tmp_path: Path) -> None:
    catalog = Catalog(tmp_path)
    found = [signal(HAM, "amateur", 150_000, "nfm"), signal(FM, "broadcast", 180_000, "wfm")]
    catalog.record(found, serial="00000001", start_hz=88e6, stop_hz=146e6, region="cept")
    rows = {f.freq_hz: f.row() for f in plan.finds_of(catalog.entries(), "cept")}
    assert (rows[HAM]["hear_note"], rows[FM]["hear_note"]) == (offers.WIDE_NOTE, None)


def test_a_heard_entry_carries_its_note(tmp_path: Path) -> None:
    catalog = Catalog(tmp_path)
    found = [
        signal(HAM, "amateur", 150_000, "nfm"),
        signal(FM, "broadcast", 180_000, "wfm"),
        signal(DAB, "digital", 1_500_000, None),
    ]
    catalog.record(found, serial="00000001", start_hz=88e6, stop_hz=230e6, region="cept")
    notes = {e["freq_hz"]: e["hear_note"] for e in catalog.entries()}
    assert notes == {HAM: offers.WIDE_NOTE, FM: None, DAB: None}
    # Worked out as it is read, never written: an entry kept before it says it too.
    assert "hear_note" not in (tmp_path / "heard.json").read_text()


def test_a_mark_carries_its_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    k = keeper(tmp_path, monkeypatch)
    facts = k._facts()
    rows = [
        k._mark(mark(f, cls, kind), [], {}, facts)["hear_note"]
        for f, cls, kind in (
            (HAM, "amateur", "wide"),
            (HAM, "amateur", "narrow"),
            (FM, "broadcast", "wide"),
        )
    ]
    assert rows == [offers.WIDE_NOTE, None, None]
