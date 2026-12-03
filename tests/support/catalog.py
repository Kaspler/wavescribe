# SPDX-License-Identifier: Apache-2.0
"""The radio catalogue for the tests: a signal heard on a frequency."""

from wavescribe.radio.scan import Signal


def sig(mhz: float, privacy: str = "broadcast", **kw) -> Signal:
    mode = {"broadcast": "wfm", "digital": None}.get(privacy, "nfm")
    return Signal(
        round(mhz * 1e6), -20.0, 15.0, 150e3, band="x", label="X", mode=mode, privacy=privacy, **kw
    )
