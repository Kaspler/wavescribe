# SPDX-License-Identifier: Apache-2.0
from pathlib import Path

import numpy as np

from wavescribe.radio.catalog import Catalog
from wavescribe.radio.scan import Signal, Sweep


def sig(mhz: float, privacy: str = "broadcast", **kw) -> Signal:
    mode = {"broadcast": "wfm", "digital": None}.get(privacy, "nfm")
    return Signal(
        round(mhz * 1e6), -20.0, 15.0, 150e3, band="x", label="X", mode=mode, privacy=privacy, **kw
    )


def test_scans_build_up_what_was_heard(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    rds = {"pi": "2F15", "ps": "TEST FM", "rt": "Now playing", "pty": 1, "pty_name": "News"}
    sw = Sweep(88_000_000, 108_000_000, 10_000, np.linspace(88e6, 108e6, 50), np.zeros(50), 3.0)
    cat.record(
        [sig(89.1, rds=rds), sig(105.5), sig(115.2, spur=True), sig(390.2, "digital")],
        serial="000001",
        start_hz=87.5e6,
        stop_hz=108e6,
        sweep=sw,
        now=1000.0,
    )
    entries = cat.entries()
    # No spurs (the receiver's own); a digital signal is a find like any other: where and when.
    assert [e["mhz"] for e in entries] == [89.1, 105.5, 390.2]
    assert entries[2]["privacy"] == "digital" and "name" not in entries[2]
    assert entries[0]["name"] == "TEST FM" and entries[0]["rds"]["rt"] == "Now playing"
    assert cat.last_scan()["signals"][0]["mhz"] == 89.1

    cat.record([sig(89.1)], serial="000001", start_hz=87.5e6, stop_hz=108e6, now=2000.0)
    by = {e["mhz"]: e for e in cat.entries()}
    assert by[89.1]["times"] == 2 and by[89.1]["name"] == "TEST FM" and not by[89.1]["missing"]
    assert by[105.5]["missing"] and by[105.5]["last_heard"] == 1000.0

    cat.name(89_100_000, "My station")
    cat.name(390_200_000, "The mast on the hill")  # a person's own name, on any kind
    assert [e.get("user_name") for e in cat.entries()] == [
        "My station",
        None,
        "The mast on the hill",
    ]
    cat.forget(105_500_000)
    assert [e["mhz"] for e in cat.entries()] == [89.1, 390.2]
    cat.forget()
    assert cat.entries() == []


def test_a_saved_scan_names_its_receiver_and_what_was_scanned(tmp_path: Path) -> None:
    import json

    cat = Catalog(tmp_path)
    sw = Sweep(88_000_000, 108_000_000, 10_000, np.linspace(88e6, 108e6, 50), np.zeros(50), 3.0)
    last = cat.record(
        [sig(89.1)],
        serial="00001234",
        start_hz=88e6,
        stop_hz=108e6,
        sweep=sw,
        now=1000.0,
        device="a",
        what="FM broadcast",
    )
    assert (last["device"], last["what"], last["serial"]) == ("a", "FM broadcast", "00001234")
    scan = cat.last_scan()
    assert (scan["device"], scan["what"], scan["serial"]) == ("a", "FM broadcast", "00001234")

    # Saved by an earlier version: still loads, with nothing to say about either.
    old = tmp_path / "scans" / "29991231-235959-00001234.json"
    old.write_text(
        json.dumps(
            {"t": 2000.0, "serial": "00001234", "seconds": 3.0, "spectrum": [], "signals": []}
        ),
        "utf-8",
    )
    scan = cat.last_scan()
    assert scan["t"] == 2000.0 and scan["device"] is None and scan["what"] is None


def test_private_radio_keeps_no_rds_or_words(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    cat.record(
        [sig(446.00625, "private", rds={"ps": "X"})],
        serial="000001",
        start_hz=446e6,
        stop_hz=446.2e6,
    )
    [e] = cat.entries()
    assert e["privacy"] == "private" and "rds" not in e and "name" not in e


def test_spurs_are_kept_per_receiver(tmp_path: Path) -> None:
    cat = Catalog(tmp_path)
    assert cat.spurs("000001") == []
    cat.save_spurs("000001", [28_300_000, 26_400_000], 24e6, 1766e6, now=5.0)
    assert cat.spurs("000001") == [26_400_000, 28_300_000] and cat.spurs("000002") == []
    assert cat.spur_info() == {"000001": {"t": 5.0, "count": 2, "bin_hz": 6_000}}
    cat.forget_spurs("000001")
    assert cat.spurs("000001") == []


def test_what_is_kept_is_never_written_through_a_link_where_it_is_written(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("theirs", "utf-8")
    root = tmp_path / "radio"
    root.mkdir()
    (root / "spurs.tmp").symlink_to(outside)  # where the file was once written before its move
    cat = Catalog(root)
    cat.save_spurs("RXA1", [28_300_000], 24e6, 1766e6, now=5.0)
    assert outside.read_text("utf-8") == "theirs"
    assert not (root / "spurs.json").is_symlink() and cat.spurs("RXA1") == [28_300_000]
