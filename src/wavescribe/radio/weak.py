# SPDX-License-Identifier: Apache-2.0
"""Lines heard through hiss on a broadcast FM station: the ``weak`` flag.

Wide FM has no squelch. A station only just above the noise still comes out as speech, and the
speech model writes it down as plausible sentences with the wrong words. Neither the music
gate's score nor the receiver's signal level tells those lines from clean ones; how hissy the
utterance's own audio is (``hearing.hiss_db``) does: on a synthetic news script sent as FM,
garbled lines read about -13 dB, clean ones -28 dB and quieter.

So a line from a wide FM station whose audio reads at or over ``hearing.HISS_ON_DB`` carries
the flag ``weak``. It is flagged, never dropped: a weak station may still be the only one on
the air. The rules raise at most a low alert for it (``rules.cap_weak``), and digests and Ask
leave such lines out and say how many. Streams, NFM and AM never carry it: streams aren't
radio, and NFM and AM have a squelch.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

WEAK = "weak"


def wide_fm(station: Any) -> bool:
    """Whether ``station`` is heard as broadcast FM through a receiver (not a band watch)."""
    sdr = getattr(station, "sdr", None)
    return sdr is not None and sdr.mode == "wfm" and sdr.watch is None


def hiss_of(station: Any, samples: Any) -> float | None:
    """How hissy an utterance of ``station`` is (``hearing.hiss_db``); None for a station that
    isn't wide FM, and for audio too short or silent to tell."""
    if not wide_fm(station):
        return None
    from wavescribe.radio.hearing import hiss_db  # numpy and the receiver: only when needed

    return hiss_db(samples)


def heard_weak(hiss: float | None) -> bool:
    """Whether an utterance whose audio reads ``hiss`` dB (``hiss_of``) was heard through hiss.
    Unsure (None) is not weak."""
    from wavescribe.radio.hearing import HISS_ON_DB

    return hiss is not None and hiss >= HISS_ON_DB


def is_weak(flags: Iterable[str] | None) -> bool:
    """Whether a line's flags say it was heard through hiss."""
    return WEAK in (flags or ())


def left_out(n: int) -> str:
    """What a summary says of the weak lines it left out: "12 weak-signal lines left out"."""
    return f"{n:,} weak-signal line{'' if n == 1 else 's'} left out"
