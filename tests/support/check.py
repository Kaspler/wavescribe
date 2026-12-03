# SPDX-License-Identifier: Apache-2.0
"""Checking a receiver, for the tests: the air it hears as a floor and stations, a stand-in probe
over it, the check run, and where it stopped."""

import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from wavescribe.radio import check
from wavescribe.radio import scan as scanner
from wavescribe.radio.check import PROBLEM, SKIPPED, Check, Subject

SERIAL = "SN0042"
STATIONS = [88.3 + 1.7 * k for k in range(10)]  # MHz: ten stations across the band
OWN = check.OWN_FLOOR_DB["R828D"]

# A world: what a sweep at a gain hears, as (floor dB, [(MHz, dB over the floor)]).
World = Callable[[float], tuple[float, list[tuple[float, float]]]]


def heard_world(snr: float = 25.0, above_own: float = 15.0) -> World:
    """A receiver that hears: ten stations, the floor ``above_own`` over its own at the
    reference gain, everything following the gain."""

    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        return OWN + above_own + (gain - 40.2), [(f, snr) for f in STATIONS]

    return world


def sweep_of(
    lo: int, hi: int, bin_hz: float, floor: float, stations: list[tuple[float, float]]
) -> scanner.Sweep:
    freqs = np.arange(lo, hi, bin_hz, dtype=float)
    rng = np.random.default_rng(7)
    db = floor + rng.normal(0, 0.3, len(freqs))
    for mhz, snr in stations:
        near = np.abs(freqs - mhz * 1e6)
        db = np.where(near <= 75_000, floor + snr - near / 75_000 * 3, db)
    return scanner.Sweep(lo, hi, bin_hz, freqs, db, 1.0)


class FakeProbe(check.Probe):
    def __init__(
        self,
        world: World | None = None,
        *,
        usb: Any = "plugged in",
        seen: int | None = 1,
        held: dict[str, Any] | None = None,
        tool: bool = True,
        tuner: tuple[bool, str | None] = (True, "R828D"),
        fail: Exception | None = None,
        listing: dict[str, str] | None = None,
        names: int = 0,
        gate: threading.Event | None = None,
    ) -> None:
        self.world = world or heard_world()
        self._usb = {SERIAL: None} if usb == "plugged in" else usb
        self._seen, self._held, self._tool, self._tuner = seen, held, tool, tuner
        self.fail, self._listing, self.names, self.gate = fail, listing, names, gate
        self.sweeps: list[float] = []
        self.serial = SERIAL

    def usb(self) -> dict[str, Any] | None:
        return self._usb

    def usb_seen(self) -> int | None:
        return self._seen

    def held(self, serial: str) -> dict[str, Any] | None:
        return self._held

    def tool(self) -> bool:
        return self._tool

    def mac_app(self) -> bool:
        return False

    def listing(self) -> dict[str, str] | None:
        return self._listing

    def tuner(self, serial: str) -> tuple[bool, str | None]:
        return self._tuner

    def sweep(self, serial, lo, hi, *, gain_db, bin_hz, ppm, cancel):  # type: ignore[override]
        assert serial == self.serial
        if self.gate is not None:
            self.gate.wait(5)
        if cancel.is_set():
            raise scanner.Cancelled("cancelled")
        if self.fail is not None:
            raise self.fail
        self.sweeps.append(gain_db)
        floor, stations = self.world(gain_db)
        return sweep_of(lo, hi, bin_hz, floor, stations)

    def name(self, serial, found, *, gain_db, ppm, cancel):  # type: ignore[override]
        for k, s in enumerate(f for f in found if f.mode == "wfm"):
            if k < self.names:
                s.rds = {"ps": f"NAME{k}", "pi": f"P{k}"}


def run(probe: FakeProbe | None = None, **subject: Any) -> dict[str, dict[str, Any]]:
    c = Check(
        Subject(**{"id": "a", "serial": SERIAL, "gain_db": 30.0, "region": "cept", **subject}),
        probe or FakeProbe(),
    )
    c.run()
    assert c.state == "done", c.error
    return {s["id"]: s for s in c.steps}


def stopped_at(steps: dict[str, dict[str, Any]], step: str, finding: str) -> dict[str, Any]:
    """The check found ``finding`` at ``step`` and went no further."""
    order = list(steps)
    assert steps[step]["state"] == PROBLEM and steps[step]["finding"] == finding, steps[step]
    assert all(steps[s]["state"] == SKIPPED for s in order[order.index(step) + 1 :])
    return steps[step]["numbers"]


def deaf(floor_above_own: float, stations: int = 0, at_ref: int | None = None) -> World:
    """A receiver that hears ``stations`` (``at_ref`` at the reference gain), its floor
    ``floor_above_own`` over its own at the reference gain."""

    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        n = at_ref if at_ref is not None and 40 <= gain <= 41 else stations
        return OWN + floor_above_own + (gain - 40.2), [(f, 20.0) for f in STATIONS[:n]]

    return world
