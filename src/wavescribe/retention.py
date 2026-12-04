# SPDX-License-Identifier: Apache-2.0
"""How long what is heard is kept, as people and programs write it: the general retention
(``[retention]`` in config/ui.toml, Settings → Storage and privacy on the page, ``serve
--audio-days`` and ``--text-days``, and ``POST /api/v1/retention``).

``audio_days`` is a number of days more than 0, or "never": speech audio is not recorded.
``text_days`` is a number of days more than 0, or "keep": text is kept with no age limit.
``audio_max_gb`` is a number of GB as Finder counts them (``units.GB``). 0 days is refused
wherever it is given, so that a number never means something else; an earlier version's 0 in
config/ui.toml, which meant "never" for audio and "keep" for text, is written so when serve
starts (``spell``), and read so until then.
Inside, the store holds 0 for both (``Store.set_retention``, ``Store.retention``)."""

from __future__ import annotations

import argparse
import math
from collections.abc import Mapping
from typing import Any, TypeGuard

NEVER, KEEP = "never", "keep"
AUDIO_ZERO = (
    'Days kept must be more than 0, so nothing was changed. To record no speech audio, say "never".'
)
TEXT_ZERO = (
    "Days kept must be more than 0, so nothing was changed. To keep text with no age limit, "
    'say "keep".'
)
# Each field's word, its refusal of 0, the most days, and how a wrong value is said.
_FIELDS: dict[str, tuple[str, str, float, str]] = {
    "audio_days": (NEVER, AUDIO_ZERO, 3650, "Speech audio"),
    "text_days": (KEEP, TEXT_ZERO, 36500, "Text"),
}
MAX_GB = 10000
CAP_ZERO = (
    "The audio cap must be more than 0 GB, so nothing was changed. To record no speech audio, "
    'say "never".'
)


def _number(v: object) -> TypeGuard[int | float]:
    return isinstance(v, int | float) and not isinstance(v, bool)


def given(key: str, value: object) -> float | str:
    """``value`` given anew for ``key`` (``audio_days``, ``text_days`` or ``audio_max_gb``), as
    config/ui.toml keeps it: a number, or the field's word. A ValueError says, in a sentence for
    the person, why it isn't taken; nothing is changed then."""
    if key == "audio_max_gb":
        gb = _float(value)
        if gb is None:
            raise ValueError("The audio cap is a number of GB, so nothing was changed.")
        if gb <= 0:
            raise ValueError(CAP_ZERO)
        if gb > MAX_GB:
            raise ValueError(f"The audio cap can be at most {MAX_GB} GB, so nothing was changed.")
        return gb
    word, zero, top, said = _FIELDS[key]
    if isinstance(value, str) and value.strip().lower() == word:
        return word
    days = _float(value)
    if days is None:
        raise ValueError(f'{said} days are a number or "{word}", so nothing was changed.')
    if days <= 0:
        raise ValueError(zero)
    if days > top:
        raise ValueError(f"{said} can be kept at most {top:g} days, so nothing was changed.")
    return days


def _float(value: object) -> float | None:
    """A number given as one or as its digits ("3"); None for anything else."""
    if _number(value):
        v = float(value)  # type: ignore[arg-type]
    elif isinstance(value, str):
        try:
            v = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return v if math.isfinite(v) else None


def days_in(key: str, value: object) -> float | None:
    """A kept ``audio_days`` or ``text_days`` as the store takes it: its days, 0 for its word
    (or an earlier version's 0), None for something that is neither (left as it is)."""
    word = _FIELDS[key][0]
    if value == word:
        return 0.0
    days = _float(value) if _number(value) else None
    return days if days is not None and days >= 0 else None


def stored(r: Mapping[str, Any] | None) -> dict[str, float]:
    """``[retention]`` as kept (config/ui.toml) in the store's terms: each field it holds that
    reads, 0 days for "never" and "keep". What doesn't read is left out, so the start option
    stays."""
    out: dict[str, float] = {}
    for key in _FIELDS:
        if r and key in r:
            days = days_in(key, r[key])
            if days is not None:
                out[key] = days
    gb = (r or {}).get("audio_max_gb")
    if _number(gb) and gb >= 0:
        out["audio_max_gb"] = float(gb)
    return out


def view(r: Mapping[str, Any]) -> dict[str, Any]:
    """``Store.retention`` as the page and the API show it: ``audio_days`` "never" where speech
    audio isn't recorded by choice (null: there is no recording on this run), ``text_days``
    "keep" where text has no age limit."""
    out = dict(r)
    if out.get("audio_days") is not None and not out.get("recording"):
        out["audio_days"] = NEVER
    if out.get("text_days") in (0, None):
        out["text_days"] = KEEP
    return out


def spell(d: dict[str, Any]) -> bool:
    """In ``d`` (config/ui.toml as a dict), an earlier version's ``audio_days = 0`` written
    "never" and ``text_days = 0`` written "keep", which is what they meant. Whether anything
    changed."""
    r = d.get("retention")
    if not isinstance(r, dict):
        return False
    changed = False
    for key, (word, *_) in _FIELDS.items():
        if _number(r.get(key)) and r[key] == 0:
            r[key] = word
            changed = True
    return changed


def _arg(key: str) -> Any:
    def parse(text: str) -> float | str:
        try:
            return given(key, text)
        except ValueError as e:  # in a start option, nothing was changed means it didn't start
            raise argparse.ArgumentTypeError(
                str(e).replace(", so nothing was changed", "")
            ) from None

    return parse


# ``--audio-days`` and ``--text-days``: a number of days more than 0, or the field's word, kept
# as given ("never", "keep"), so that ``service install`` writes them back as they were typed.
audio_arg = _arg("audio_days")
text_arg = _arg("text_days")


def audio_on(value: object) -> bool:
    """Whether ``--audio-days`` (or the Namespace a program built, 0 being never) records."""
    days = days_in("audio_days", value)
    return days is not None and days > 0


def text_age_days(value: object) -> float | None:
    """``--text-days`` as the store's age limit: None for "keep" (or 0)."""
    days = days_in("text_days", value)
    return days if days else None
