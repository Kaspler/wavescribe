# SPDX-License-Identifier: Apache-2.0
"""Radio events for the tests: a frequency between the marine channels, where private radio is, and
a catch kept there."""

from __future__ import annotations

import time

import numpy as np

from wavescribe.radio.watch import Catch
from wavescribe.store import Store

NOW = float(int(time.time()))  # the store prunes by the real clock
BETWEEN = 157_500_000  # business radio, between the marine channels: private


def caught(store: Store, freq_hz: int, privacy: str, band: str) -> None:
    audio = np.zeros(16, np.float32)
    store.add_catch(
        Catch(freq_hz, "nfm", NOW, NOW + 6, NOW - 0.5, audio, privacy=privacy, band=band)
    )
