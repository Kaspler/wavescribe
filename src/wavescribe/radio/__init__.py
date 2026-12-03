# SPDX-License-Identifier: Apache-2.0
"""Radio control: band plans, scanning, the catalogue of what was heard, and tuning.

The keeper, the look, the ear, the walk, hand tuning (``live``), marks, the views and the
service's holds and jobs go by the app's clock (``App.clock``, ``wavescribe.clock.Clock``), as
the pipeline does, and so does each dongle (``sources.sdr.clock``), so that a test can give
them time that moves when the test says: ``wavescribe.clock.clock_of`` reads it, and
``wavescribe.clock.pause`` waits a time on it. The scan's stall check and watch time, the
history's beat and flush, the check's stamps and step times, and how long a stop waits for the
radio's work to end still go by real time.
"""

from __future__ import annotations
