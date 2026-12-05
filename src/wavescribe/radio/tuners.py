# SPDX-License-Identifier: Apache-2.0
"""What each dongle said of its tuner, by serial (``bandplan.Tuner``): the reach a receiver is
checked against, and whether it takes a window in through an upconverter. Kept in the home
(``keep_in``): what a dongle said once is known from the next start, and to every command run
there, before anything opens it again.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
from pathlib import Path

from wavescribe.log import event
from wavescribe.radio import bandplan
from wavescribe.radio.bandplan import TUNERS, Tuner

log = logging.getLogger("wavescribe.sources.sdr")  # as before: the log names it so

# The tuner each dongle has, by serial. librtlsdr names it on stderr whenever a program opens
# the dongle ("Found Rafael Micro R828D tuner"), so it is read from the first rtl tool that
# opened it here (rtl_sdr for a station, a view or a scan's RDS, rtl_power for a sweep:
# ``note_tuner``), and never asked any other way: rtl_test would take the dongle from a station.
# A tuner Wavescribe doesn't list (the FC2580) is kept as None, which reads as not checked.
_tuners: dict[str, str | None] = {}
TUNER_LINE = re.compile(r"^Found (.+) tuner$")
# What librtlsdr says, on the same open, of an RTL-SDR Blog V4 or V4 Lite, whichever tuner it
# names (an R828D, an R820T on a V4 Lite): its upconverter is switched in below 28.8 MHz, so it
# reaches medium wave and shortwave (``bandplan.with_hf``).
HF_LINE = re.compile(r"^RTL-SDR Blog V4( Lite)? Detected$")
_hf: set[str] = set()  # allowed: the dongles that said so, which are the machine's
# The dongles whose open named a tuner and hasn't said yet whether it has an upconverter: the
# line after the tuner's says it, or, any other, that it has none.
_opening: set[str] = set()  # allowed: as _hf, the dongles opening now


def tuner_said(text: str) -> tuple[bool, str | None]:
    """Whether a line of an rtl tool's stderr names the dongle's tuner, and which of
    ``bandplan.TUNERS`` it is (None: one not listed)."""
    m = TUNER_LINE.match(text.strip())
    if m is None:
        return False, None
    model = m.group(1).split()[-1]
    return True, model if model in TUNERS else None


def tuner_found(serial: str) -> tuple[bool, str | None]:
    """Whether the dongle's tuner is known (its dongle has been opened by an rtl tool since
    Wavescribe started, and the tuner is one it lists), and its name."""
    name = _tuners.get(serial)
    return name is not None, name


def tuner_for(serial: str) -> Tuner | None:
    """The dongle's tuner where it is known (``tuner_found``), for ``dsp.check_tunable``: with
    its upconverter's reach when librtlsdr said it has one (``HF_LINE``)."""
    name = _tuners.get(serial)
    if name is None:
        return None
    return bandplan.with_hf(TUNERS[name]) if serial in _hf else TUNERS[name]


def said_whole(serial: str) -> bool:
    """Whether what the dongle says of itself is known whole: which tuner, and whether it has
    an upconverter (the line after the tuner's: ``note_tuner``)."""
    return serial in _tuners and serial not in _opening


def reach(serial: str) -> Tuner:
    """Where the dongle can be tuned: its tuner once it has said which (``tuner_for``), else
    what an R820T reaches, marked not known (``bandplan.NOT_KNOWN``)."""
    return tuner_for(serial) or bandplan.NOT_KNOWN


KEPT = "tuners.json"  # in the home's data/: {serial: {"tuner": name or null, "hf": bool}}
_kept: Path | None = None  # where it is kept (``keep_in``); None: in memory only


def keep_in(folder: Path) -> None:
    """Keep what dongles say of their tuners in ``folder`` (the home's data/, as a command
    enters it), and read back what was kept there: a receiver's tuner, read once, is known
    from then on. What can't be read is as if never said."""
    global _kept  # allowed: where what the dongles said is kept is the home's, one per run
    _kept = Path(folder).resolve() / KEPT
    try:
        raw = json.loads(_kept.read_text("utf-8"))
    except (OSError, ValueError):
        return
    for serial, said in raw.items() if isinstance(raw, dict) else ():
        if not isinstance(said, dict):
            continue
        name = said.get("tuner")
        if "tuner" in said and serial not in _tuners and (name is None or name in TUNERS):
            _tuners[serial] = name
        if said.get("hf") is True:
            _hf.add(serial)


def _keep() -> None:
    """Write what is known to the home (``keep_in``), whole, never half a file."""
    if _kept is None:
        return
    known = {
        serial: {**({"tuner": _tuners[serial]} if serial in _tuners else {}), "hf": serial in _hf}
        for serial in sorted(set(_tuners) | _hf)
    }
    part = _kept.with_name(f".{KEPT}.{os.getpid()}.part")  # a command and serve both write
    with contextlib.suppress(OSError):  # unkept, it is read again at the next open
        _kept.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps(known, indent=1) + "\n", "utf-8")
        os.replace(part, _kept)


def forget_tuners() -> None:
    """Forget what every dongle said of its tuner and its upconverter, as at start, and keep
    nothing in a home: each says again the next time an rtl tool opens it."""
    global _kept  # allowed: where what the dongles said is kept is the home's, one per run
    _tuners.clear()
    _hf.clear()
    _opening.clear()
    _kept = None


def note_tuner(serial: str, text: str, device: str | None = None) -> None:
    """A line an rtl tool that opened dongle ``serial`` wrote on stderr. Every open names its
    tuner, and that replaces what was known or kept of ``serial`` (``tuner_for``), for every
    tool, rtl_sdr and rtl_power alike: another dongle may have the same serial (a stock
    00000001). The line after it says whether it is an RTL-SDR Blog V4, which reaches lower too
    (``HF_LINE``); any other line, that this one isn't."""
    said = text.strip()
    if HF_LINE.match(said):
        _opening.discard(serial)
        if serial not in _hf:
            _hf.add(serial)
            event(log, "sdr_upconverter", device=device, serial=serial, said=said)
            _keep()
        return
    names, name = tuner_said(said)
    if not names:
        if serial in _opening:
            _opening.discard(serial)
            if serial in _hf:  # this open named a tuner and no upconverter
                _hf.discard(serial)
                event(log, "sdr_no_upconverter", device=device, serial=serial)
                _keep()
        return
    _opening.add(serial)
    if serial not in _tuners or _tuners[serial] != name:
        _tuners[serial] = name
        event(
            log,
            "sdr_tuner",
            device=device,
            serial=serial,
            tuner=name,
            listed=name is not None,
            said=text.strip(),
        )
        _keep()
