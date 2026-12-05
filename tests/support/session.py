# SPDX-License-Identifier: Apache-2.0
"""A receiver session for the tests: the sample rate, a dongle with just what a session asks of it,
and where a window lands."""

from __future__ import annotations

from wavescribe.config import SdrDevice
from wavescribe.radio.bandplan import device_gain

RATE = 2_400_000


class Dongle:
    """Just what a session asks of its dongle."""

    def __init__(self, center_hz: int) -> None:
        self.config = SdrDevice("a", "SIM00001", center_hz, 20.0)
        self.load = 0.0

    def gain_now(self) -> tuple[float, str | None]:
        return device_gain(self.config)  # never stepped down

    def attach(self, _consumer: object) -> None: ...

    def detach(self, _consumer: object) -> None: ...


LANDED = 446.0571
