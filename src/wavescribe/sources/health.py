# SPDX-License-Identifier: Apache-2.0
"""How a station's source is doing (``SourceHealth``): apart from ``sources/__init__.py``, so
that a source module imports it without importing the package that imports the sources."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SourceHealth:
    connected: bool = False
    reconnects: int = 0
    last_data_at: float | None = None
    samples_total: int = 0
    signal_db: float | None = None  # SDR only: the station's power in dBFS (0 = full scale)
    clipped: float | None = None  # SDR only: share of samples at the ADC's limits (overload)
    rds: dict[str, object] | None = None  # SDR FM only: what the station says about itself
    squelch_open: bool | None = None  # SDR NFM/AM only: someone is transmitting
    warning: str | None = None  # what keeps it from hearing right now (a watch made deaf)
    deaf: str | None = None  # a watch, with ``warning``: why, "overload" or "interference"
    overload: dict[str, object] | None = None  # a watch: its last overload (sources/watch.py)
    error: str | None = None  # why it is down and trying again, while it is (streams)
    # A stream down because its https certificate wasn't accepted: "untrusted", "expired",
    # "wrong_name" or "invalid" (sources/stream.py certificate_says), with ``error``.
    certificate: str | None = None
    retry_at: float | None = None  # time.monotonic() of the next try, while it is down
    # A sound input: how loud it is ("level", "level_db") and why it hears nothing ("state"),
    # as sound_input.py says them.
    input: dict[str, object] | None = None
