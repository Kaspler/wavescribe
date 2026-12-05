# SPDX-License-Identifier: Apache-2.0
"""A receiver's gain, stepped down by itself where it overloads through its upconverter.

Below 28.8 MHz an RTL-SDR Blog V4 takes in all of medium wave and shortwave at once, and one
strong station can drive its converter to its limits at a gain that suits the band on another
evening. When more than ``CLIPPING_SHARE`` of its samples sit at the converter's limits for
``SUSTAIN_S``, the gain goes one step lower: to the next lower entry of its tuner's own table
(``step_below``), never below its lowest. After a step it holds ``HOLD_S`` before another, so
each step is heard before the next is judged. It never raises the gain by itself: overload
comes and goes with the hour, and a gain that clipped once may clip again.

Where it applies, and where the lowered gain lives, are the receiver's (sources/sdr.py,
``bandplan.device_gain``): only a window taken in through the upconverter with no gain the
person gave there, and only while the receiver stays open where it is with the same settings:
rtl_sdr restarting by itself (a stall, a reconnect, a step's own restart) keeps it; tuned
elsewhere, its settings changed, let go once nothing uses it (``forget_device``), or the
program started again, it is gone.
"""

from __future__ import annotations

from dataclasses import dataclass

# More than this share of a block's samples at the converter's limits is overloading: well
# under the hard clipping the history notes (dsp/activity.py ``CLIPPING``), since by then
# strong stations already mix into each other.
CLIPPING_SHARE = 0.001
SUSTAIN_S = 5.0  # overloading this long takes a step
# Shortwave fades, so a strong station clips in bursts: an overload ends only after this many
# blocks in a row below that share (about a second of a receiver's 0.256 s blocks).
QUIET_BLOCKS = 4
HOLD_S = 60.0  # after a step, the least time before another


def step_below(gains_db: tuple[float, ...], gain_db: float) -> float | None:
    """The entry of a tuner's gain table (``gains_db``, lowest first) one below the one a
    receiver at ``gain_db`` is set to, the nearest, as the rtl tools set it; None at the
    lowest."""
    if not gains_db:
        return None
    nearest = min(range(len(gains_db)), key=lambda i: abs(gains_db[i] - gain_db))
    return gains_db[nearest - 1] if nearest > 0 else None


@dataclass
class GainSteps:
    """When one receiver's overload began and when it last stepped down, on its monotonic
    clock: read and written by its own thread only."""

    over_since: float | None = None
    stepped_at: float | None = None
    quiet: int = 0  # blocks in a row below CLIPPING_SHARE since the last above it

    def due(self, clipped: float, now: float) -> bool:
        """Whether a block with ``clipped`` of its samples at the limits, at ``now``, takes a
        step: overloading for ``SUSTAIN_S``, in bursts or not, with no ``QUIET_BLOCKS`` in a
        row below that share, ``HOLD_S`` after the last."""
        if clipped <= CLIPPING_SHARE:
            self.quiet += 1
            if self.quiet >= QUIET_BLOCKS:
                self.over_since = None
            return False
        self.quiet = 0
        if self.over_since is None:
            self.over_since = now
        if now - self.over_since < SUSTAIN_S:
            return False
        return self.stepped_at is None or now - self.stepped_at >= HOLD_S

    def stepped(self, now: float) -> None:
        """A step was taken, or none was left to take: the next waits ``HOLD_S``, and for
        overloading again from then."""
        self.stepped_at = now
        self.over_since = None
