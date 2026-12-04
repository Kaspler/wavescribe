# SPDX-License-Identifier: Apache-2.0
"""MLX's memory: a bound on its cache of freed buffers, and its own counters for Health.

MLX keeps the buffers it frees in a cache to hand out again, and by default that cache may grow
up to its memory limit (``mlx.core.set_cache_limit``: "The cache limit defaults to the memory
limit"; ``set_memory_limit``: 1.5 times the GPU's recommended working set). That came to 60.8 GB
on the 64 GB M1 Max with MLX 0.32.4 (2026-11-28): whatever a model once needed stays with the
process. mlx-lm sets no cache limit either; it clears the cache itself while it generates (after
each chunk of the prompt and every 256 tokens, ``mlx_lm/generate.py``) and when its server swaps
models ("Dropping the refs returns the weights to MLX's buffer pool, not the OS",
``mlx_lm/server.py``). mlx-audio's Whisper keeps it near empty too. parakeet-mlx never clears
it, and every new length of utterance leaves new buffers in it, so with speech alone and no
limit the footprint climbs for as long as it listens.

Mac-only in effect, like every MLX backend: where MLX can't be imported, or isn't in use yet,
each function does nothing or returns None. Only ``limit_cache`` imports MLX, and only the MLX
backends call it, just before they load a model.
"""

from __future__ import annotations

import importlib
import logging
import math
import os
import sys
import threading
from typing import Any

from wavescribe.log import event
from wavescribe.units import GIB

log = logging.getLogger(__name__)

CACHE_ENV = "WAVESCRIBE_MLX_CACHE_GB"
# No library recommends a value, so this one is measured (docs/MEASUREMENTS.md, 2026-11-28):
# on 120 synthetic speech clips of 1-19 s, Parakeet's cache grew with every new clip length, to
# 13.7 GB (a footprint of 15.1 GB), and stopped only when the same clips came round again: live
# radio never repeats, so it would go on. Held at 1 GB, the footprint stayed at 2.4 GB from the
# 10th clip to the 240th, at the same speed (0.016 of real time). With no cache at all (0)
# transcription took two to three times as long. Whisper (mlx-audio) and Qwen3.5 (mlx-lm) clear
# the cache themselves and kept 0.1 GB or less. MLX trims the cache to the limit at the next
# allocation, which a transcription makes plenty of, so the limit holds on its own.
CACHE_LIMIT_GB = 1.0

_lock = threading.Lock()
_limited = False


def cache_limit_gb() -> float | None:
    """The cache limit to set, in GB: ``WAVESCRIBE_MLX_CACHE_GB`` when it is a number of 0 or
    more (0 turns the cache off), None (MLX's own default) when it says ``default``, else
    ``CACHE_LIMIT_GB``. Read when the first model loads, so a session can compare."""
    raw = os.environ.get(CACHE_ENV, "").strip()
    if not raw:
        return CACHE_LIMIT_GB
    if raw.lower() == "default":
        return None
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if value >= 0 and math.isfinite(value):
        return value
    log.warning(
        "%s=%r is neither a number of GB nor 'default'; the limit stays %s GB",
        CACHE_ENV,
        raw,
        CACHE_LIMIT_GB,
    )
    return CACHE_LIMIT_GB


def _mlx(name: str) -> Any | None:
    """``mlx.core.<name>`` of the MLX already in use, or ``mlx.core.metal.<name>`` where it
    lived before MLX moved it up; None while nothing has imported MLX (never imports it)."""
    mx = sys.modules.get("mlx.core")
    if mx is None:
        return None
    return getattr(mx, name, None) or getattr(getattr(mx, "metal", None), name, None)


def limit_cache() -> None:
    """Set MLX's cache limit, once per process, before the first model loads (the MLX backends
    call it first thing). Nothing happens where MLX can't be imported."""
    global _limited
    with _lock:
        if _limited:
            return
        _limited = True
        gb = cache_limit_gb()
        if gb is None:
            event(log, "mlx_cache_limit", gb=None)  # MLX's own default, asked for
            return
        try:
            importlib.import_module("mlx.core")
        except ImportError:
            return
        setter = _mlx("set_cache_limit")
        if setter is None:
            log.warning("this MLX has no set_cache_limit; its cache isn't limited")
            return
        previous = setter(int(gb * GIB))
        event(log, "mlx_cache_limit", gb=gb, default_gb=round(previous / GIB, 1))


def forget_limit() -> None:
    """Forgets that the limit was set: the next ``limit_cache`` sets it again, as a process's
    first load does."""
    global _limited  # allowed: MLX's cache limit is the process's, as this flag is
    with _lock:
        _limited = False


def clear_cache() -> None:
    """MLX's cache of freed buffers back to the system, if MLX is in use. macOS takes the pages
    back within about a second, not at once (docs/MEASUREMENTS.md)."""
    clear = _mlx("clear_cache")
    if clear is not None:
        clear()


def counters() -> dict[str, float | None] | None:
    """MLX's own memory in GB, rounded to 0.1: ``active`` (arrays in use, the models' weights
    among them), ``cache`` (freed buffers kept for reuse) and ``peak`` (the most active at once
    since the start). None while nothing has imported MLX."""
    if sys.modules.get("mlx.core") is None:
        return None
    out: dict[str, float | None] = {}
    for key, name in (
        ("active", "get_active_memory"),
        ("cache", "get_cache_memory"),
        ("peak", "get_peak_memory"),
    ):
        read = _mlx(name)
        try:
            out[key] = round(read() / GIB, 1) if read is not None else None
        except Exception:  # noqa: BLE001 - a sensor never takes the status down
            out[key] = None
    return out


__all__ = [
    "CACHE_ENV",
    "CACHE_LIMIT_GB",
    "cache_limit_gb",
    "clear_cache",
    "counters",
    "limit_cache",
]
