# SPDX-License-Identifier: Apache-2.0
"""Every tuner by every band: whether a receiver reaches a frequency, the gain it runs at there,
the mode it is heard in and what a scan finds of a carrier there. One row per tuner, region and
band (at the band's middle); a change to a rule shows as rows, printed as a table, that no
longer hold.

For a receiver without an upconverter, every band is held to three things it had before medium
wave and shortwave were added: it reaches what its tuner names (24 to 1766 MHz for an R820T, or
one that hasn't said yet), runs at its own gain everywhere, and nothing it finds is a signal to
hear first. The mode is asserted only on the rows ``AS_BEFORE`` names: 28 to 29.5 MHz is now
amateur AM with the single-sideband note, and 11 m's broadcast band AM, by design.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pytest

from wavescribe.config import default_mode
from wavescribe.dsp import check_tunable
from wavescribe.radio import scan
from wavescribe.radio.bandplan import (
    NOT_KNOWN,
    TUNERS,
    UNOFFERED_BANDS,
    V4,
    Tuner,
    gain_at,
    lookup,
    region_bands,
    with_hf,
)

OWN_DB = 30.0  # the receiver's own gain
REGIONS = ("cept", "1", "2", "3")
TUNER_ROWS: dict[str, Tuner] = {
    "R820T": TUNERS["R820T"],
    "R828D": TUNERS["R828D"],
    "E4000": TUNERS["E4000"],
    "FC0012": TUNERS["FC0012"],
    "FC0013": TUNERS["FC0013"],
    "not known": NOT_KNOWN,
    "V4": V4,
    "V4L": with_hf(TUNERS["R820T"]),
}
PLAIN = [name for name, t in TUNER_ROWS.items() if t.switch_hz is None]
UPCONVERTED = [name for name, t in TUNER_ROWS.items() if t.switch_hz is not None]


@dataclass(frozen=True)
class Row:
    tuner: str
    region: str
    mhz: float
    band: str
    reached: bool
    gain_db: float | None  # None where it isn't reached
    mode: str
    find: str  # "find", "signal" (to hear first), "not offered", "none" or "-" (not reached)

    def __str__(self) -> str:
        gain = "-" if self.gain_db is None else f"{self.gain_db:g} dB"
        return (
            f"{self.tuner:9} {self.region:4} {self.mhz:>10.4f} MHz {self.band:14} "
            f"{'reached' if self.reached else 'not reached':11} {gain:7} {self.mode:4} "
            f"{self.find}"
        )


def _find(tuner: Tuner, region: str, hz: int) -> str:
    """What a scan by a receiver with ``tuner`` finds of one strong carrier at ``hz``."""
    freqs = np.arange(hz - 150_000, hz + 150_001, 1_000.0)
    db = np.full(len(freqs), -60.0) + np.random.default_rng(hz).normal(0, 0.3, len(freqs))
    db[150] = -30.0
    sw = scan.Sweep(hz - 150_000, hz + 150_000, 1_000.0, freqs, db, 1.0, switch_hz=tuner.switch_hz)
    found = [s for s in scan.find_signals(sw, region) if abs(s.freq_hz - hz) <= 10_000]
    if not found:
        return "none"
    if not scan.offered(found[0]):
        return "not offered"
    return "signal" if found[0].listen_first else "find"


def row(name: str, region: str, hz: int) -> Row:
    """What happens at ``hz`` in ``region`` for a receiver with tuner ``name``, at 30 dB."""
    tuner = TUNER_ROWS[name]
    band = lookup(hz, region)
    try:
        check_tunable(hz, tuner)
        reached = True
    except ValueError:
        reached = False
    # A window of 2.4 MHz around it, as a receiver tunes.
    gain = gain_at(OWN_DB, hz - 1_200_000, hz + 1_200_000, None, tuner.switch_hz)[0]
    return Row(
        name,
        region,
        hz / 1e6,
        band.id if band is not None else "-",
        reached,
        gain if reached else None,
        default_mode(hz, region),
        _find(tuner, region, hz) if reached else "-",
    )


def table(names: list[str]) -> list[Row]:
    """Every tuner in ``names`` by every band of every region, at the band's middle."""
    return [
        row(name, region, (band.start_hz + band.stop_hz) // 2)
        for name in names
        for region in REGIONS
        for band in region_bands(region)
    ]


def not_holding(rows: list[Row], rule) -> list[str]:
    """The rows ``rule`` says aren't as they should be, as a table."""
    return [str(r) for r in rows if not rule(r)]


def test_a_receiver_without_an_upconverter_is_as_before_on_every_band() -> None:
    def before(r: Row) -> bool:
        tuner = TUNER_ROWS[r.tuner]
        reached = any(lo <= r.mhz * 1e6 <= hi for lo, hi in tuner.ranges)
        return (
            r.reached == reached
            and r.gain_db == (OWN_DB if reached else None)
            and r.find != "signal"
        )

    assert not_holding(table(PLAIN), before) == []


def test_through_an_upconverter_only_broadcast_is_heard_first_and_the_gain_capped() -> None:
    def rule(r: Row) -> bool:
        tuner = TUNER_ROWS[r.tuner]
        hz = r.mhz * 1e6
        below = tuner.switch_hz is not None and hz < tuner.switch_hz
        band = lookup(hz, r.region)
        broadcast_am = band is not None and band.privacy == "broadcast" and band.mode == "am"
        return (
            r.reached == tuner.tunes(hz)
            and (r.gain_db == OWN_DB if not below else r.gain_db is not None and r.gain_db < OWN_DB)
            and (r.find == "signal") == (below and broadcast_am and band.id not in UNOFFERED_BANDS)
            and (r.find == "not offered") == (band is not None and band.id in UNOFFERED_BANDS)
        )

    assert not_holding(table(UPCONVERTED), rule) == []


# The four rows found to have changed for people without a V4, and two more of the same kind,
# each as it was before shortwave. Frequencies are made up, within their bands.
AS_BEFORE = [
    # A plain receiver's gain at CB is its own (no cap); a CB find is offered, in every region.
    ("R820T", "2", 27_185_000, "cb", True, 30.0, "am", "find"),
    ("not known", "2", 27_185_000, "cb", True, 30.0, "am", "find"),
    ("R828D", "cept", 27_185_000, "cb", True, 30.0, "nfm", "find"),
    ("R820T", "1", 27_185_000, "cb", True, 30.0, "am", "find"),
    # A V4 reaches 49 m once it has said so.
    ("V4", "cept", 6_070_000, "sw-49m", True, 8.7, "am", "signal"),
    # A receiver that hasn't said which tuner it has doesn't reach 7.2 MHz; nor does an R820T.
    ("not known", "cept", 7_200_000, "40m", False, None, "am", "-"),
    ("R820T", "2", 7_200_000, "40m-americas", False, None, "am", "-"),
    # 10 m's FM part is narrow FM, with no sideband note.
    ("R820T", "cept", 29_600_000, "-", True, 30.0, "nfm", "find"),
    # 11 m's broadcast band on a plain receiver: a find, as any.
    ("R820T", "cept", 25_800_000, "sw-11m", True, 30.0, "am", "find"),
]


@pytest.mark.parametrize("given", AS_BEFORE, ids=lambda g: f"{g[0]}-{g[1]}-{g[2] / 1e6:g}")
def test_each_row_that_changed_for_a_plain_receiver_is_as_before(given: tuple) -> None:
    name, region, hz, *_ = given
    assert str(row(name, region, hz)) == str(Row(name, region, hz / 1e6, *given[3:]))
