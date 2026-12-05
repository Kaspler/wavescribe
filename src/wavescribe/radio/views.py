# SPDX-License-Identifier: Apache-2.0
"""A receiver's waterfall for the page, and a free receiver opened only while someone looks.

Every dongle the serve app opens has a session (radio/receiver.py) that keeps its waterfall:
lines of ``LINE_BINS`` bytes, eight a second. ``Views.waterfall`` answers
``GET /api/v1/receivers/<id>/waterfall``: the lines after ``since``, never older than
``WATERFALL_S``, lowest frequency first, each as base64.

A receiver nothing runs on has no lines. Asking for its waterfall opens it (a ``SpectrumMonitor``
holds it, at its saved centre and gain, and its session draws), and ``VIEW_IDLE_S`` after the
last request it is let go again; whatever else started on it meanwhile goes on. Nothing of such
a view is written. It never opens while listening is paused, while another program holds the
dongle, or while a scan or the hand tuner has it, and it never takes a dongle from anything: a
scan or the hand tuner claiming the receiver (``Keeper.claim``) and a pause let it go at once.
One that turns out unable to run (unplugged, held by another program: ``RtlSdrDevice.trouble``)
is let go at the next look and tried again no sooner than ``sdr.TROUBLE_RETRY_S`` later; the
answer says why (``trouble``) meanwhile.

A receiver a look around holds says so (``looking``: "sweeping" or "naming"). Sweeping, it
takes in no IQ (``rtl_power``), so it has no lines; naming FM stations, its lines are drawn from
the IQ the names are read from (``receiver.IqLines``), each cluster a new place (``moved_at``).
"""

from __future__ import annotations

import base64
import logging
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wavescribe.clock import clock_of, pause
from wavescribe.log import event
from wavescribe.radio.bandplan import logged_centre
from wavescribe.radio.closeup import CloseUps
from wavescribe.radio.receiver import LINE_BINS, LINE_DB_LO, LINE_DB_STEP

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.config import SdrDevice
    from wavescribe.sources.sdr import RtlSdrDevice, SpectrumMonitor

log = logging.getLogger(__name__)

WATERFALL_S = 30.0  # the most of the waterfall one answer gives
VIEW_IDLE_S = 10.0  # a receiver opened to be looked at closes this long after the last look
REAP_EVERY_S = 1.0
LET_GO_S = 3.0  # how long letting go of a viewed dongle waits for rtl_sdr to end


@dataclass
class View:
    device: RtlSdrDevice
    monitor: SpectrumMonitor
    last: float  # monotonic time of the last request

    def alone(self) -> bool:
        """Whether only the view keeps the dongle on."""
        return self.device._snapshot() == [self.monitor]


class Views:
    def __init__(self, app: App) -> None:
        self.app = app
        self._clock = clock_of(app)
        self._views: dict[str, View] = {}
        # Receiver id -> why its last view couldn't run, and when that was seen (monotonic).
        self._failed: dict[str, tuple[str, float]] = {}
        self._looked: dict[str, float] = {}  # receiver id -> its last look (monotonic)
        self._lock = threading.Lock()
        self._reaper: threading.Thread | None = None
        self._closed = False
        self.closeups = CloseUps(app)  # parts of running receivers' windows, looked at closely

    # -- the answer ---------------------------------------------------------------------------

    def waterfall(self, device_id: str, since: float | None = None) -> dict[str, Any]:
        from wavescribe.admin import AdminError
        from wavescribe.sources import sdr

        d = next((x for x in self.app.config.devices if x.id == device_id), None)
        if d is None:
            raise AdminError(f"There is no receiver {device_id!r}.")
        flags = self.look(d)
        dev = sdr.find_device(d.serial)
        session = dev.session if dev is not None and dev.in_use else None
        place = session.place if session is not None else None
        center = (
            place.center_hz
            if place is not None
            else (dev.config.center_hz if session is not None else d.center_hz)
        )
        rate = dev.config.sample_rate if session is not None else d.sample_rate
        if dev is not None and dev.in_use:  # why it sends nothing now, if it doesn't
            flags["trouble"] = sdr.trouble_of(d.serial)  # kept till it sends: as radio says
        after = self._clock() - WATERFALL_S
        if since is not None:
            after = max(after, since)
        rows: list[list[Any]] = []
        radio = getattr(self.app, "_radio", None)  # a look around only once the radio is made
        looking, naming = radio.looking(d.id) if radio is not None else (None, None)
        flags["looking"] = looking
        source = session
        if session is None and naming is not None and naming.place is not None:
            # Naming FM stations: the IQ the names are read from, a new place per cluster.
            place, source = naming.place, naming
            center, rate = place.center_hz, naming.rate
        if source is not None:
            times, lines = source.lines(after)
            # As the page gets the times (to the millisecond), so a ``since`` from a row is past it.
            rows = [
                [t, base64.b64encode(line.tobytes()).decode("ascii")]
                for t, line in zip((round(float(x), 3) for x in times), lines, strict=True)
                if t > after
            ]
        return {
            "receiver": d.id,
            "center_hz": center,
            "sample_rate": rate,
            "lo_hz": center - rate // 2,
            "hi_hz": center + rate // 2,
            "bins": LINE_BINS,
            "floor_db": LINE_DB_LO,
            "step_db": LINE_DB_STEP,
            "moved_at": round(place.since, 3) if place is not None else None,
            "rows": rows,
            **flags,
        }

    # -- opened while looked at -------------------------------------------------------------

    def look(self, d: SdrDevice) -> dict[str, Any]:
        """Someone looks at receiver ``d``: its view, if it has one, stays open; a free one is
        opened. What the answer says of that: ``viewing`` (open only while looked at, nothing
        else on it), ``paused``, ``held_elsewhere``, ``trouble`` (why a view can't run)."""
        from wavescribe.sources import sdr

        held = self.app.radio.held_elsewhere().get(d.serial)
        now = self._clock.monotonic()
        gone = None
        # Under the keeper's lock: a claim or a pause can't come between the look and the open.
        with self.app._lock:
            paused = self.app.paused_since is not None
            with self._lock:
                self._looked[d.id] = now
                view = self._views.get(d.id)
                if view is not None:
                    view.last = now
                    if view.device.trouble in sdr.CANT_RUN:  # let go; tried again later
                        gone, view = self._views.pop(d.id), None
                        self._failed[d.id] = (gone.device.trouble or "", now)
                failed = self._failed.get(d.id)
                if failed is not None and now - failed[1] >= sdr.TROUBLE_RETRY_S:
                    del self._failed[d.id]  # long enough: try it again
                    failed = None
            if gone is not None:
                gone.monitor.close()
                # Why is said by the dongle, once a spell (``receiver_trouble``): a debug line.
                event(
                    log,
                    "receiver_view_closed",
                    level=logging.DEBUG,
                    device=d.id,
                    trouble=failed and failed[0],
                )
            if (
                view is None
                and failed is None
                and not paused
                and not held
                and not self._closed
                and self._free(d)
            ):
                view = self._open(d, now)
        return {
            "viewing": view is not None and view.alone(),
            "paused": paused,
            "held_elsewhere": held,
            # Kept until it really sends samples, between tries too: as the radio view says.
            "trouble": failed[0] if failed is not None else _cant_run(d.serial),
        }

    def looked_at(self, device_id: str) -> bool:
        """Whether someone looks at the receiver now (within ``VIEW_IDLE_S``): its view tries
        it while it can't run, and nothing else need."""
        with self._lock:
            last = self._looked.get(device_id)
        return last is not None and self._clock.monotonic() - last < VIEW_IDLE_S

    def last_look(self, device_id: str) -> float | None:
        """When someone last looked at the receiver's waterfall (monotonic), if ever."""
        with self._lock:
            return self._looked.get(device_id)

    def _free(self, d: SdrDevice) -> bool:
        from wavescribe.sources import sdr

        if self.app.keeper.held_by(d.id) is not None:  # a scan, the hand tuner elsewhere
            return False
        live = getattr(self.app, "_live", None)
        if live is not None and live.is_open(d.id):
            return False
        dev = sdr.find_device(d.serial)
        return dev is None or not dev.in_use

    def _open(self, d: SdrDevice, now: float) -> View | None:
        from wavescribe import terms
        from wavescribe.sources import sdr

        if terms.terms_needed("receiver") is not None:
            return None  # a new start: no idle receiver opens till the terms as they are now
        if sdr.find_device(d.serial) is not None:
            sdr.forget_device(d.serial)  # idle, perhaps somewhere else: afresh where it is saved
        try:
            dev = sdr.shared_device(d)
        except ValueError:  # something opened it meanwhile, elsewhere
            return None
        if not dev.available:
            return None
        mon = sdr.SpectrumMonitor(dev)
        mon.station_id = f"view:{d.id}"
        dev.attach(mon)  # type: ignore[arg-type]
        view = View(dev, mon, now)
        with self._lock:
            self._views[d.id] = view
            if self._reaper is None or not self._reaper.is_alive():
                self._reaper = threading.Thread(
                    target=self._reap, daemon=True, name="receiver-views"
                )
                self._reaper.start()
        # Opened again to try one that can't run (said already, once): a debug line.
        level = logging.DEBUG if _cant_run(d.serial) else logging.INFO
        where = logged_centre(d.center_hz, self.app.radio.region()[0])
        event(log, "receiver_view_open", level=level, device=d.id, **where)
        return view

    def let_go(self, device_id: str, *, wait: bool = True) -> None:
        """Close receiver ``device_id``'s view now (a scan or the hand tuner takes it, or a
        pause): with ``wait``, until rtl_sdr has let the dongle go, if nothing else holds it."""
        with self._lock:
            view = self._views.pop(device_id, None)
        if view is None:
            return
        view.monitor.close()
        event(log, "receiver_view_closed", device=device_id)
        if wait and not view.device.in_use:
            view.device.wait_closed(LET_GO_S)

    def close_all(self, *, closing: bool = False) -> None:
        with self._lock:
            ids = list(self._views)
            self._closed = self._closed or closing
        for device_id in ids:
            self.let_go(device_id)
        if closing:
            self.closeups.close_all()

    def viewed(self) -> set[str]:
        with self._lock:
            return set(self._views)

    def _reap(self) -> None:
        while True:
            pause(self._clock, REAP_EVERY_S)
            with self._lock:
                if not self._views:
                    self._reaper = None
                    return
                now = self._clock.monotonic()
                idle = {
                    k: self._views.pop(k)
                    for k, v in list(self._views.items())
                    if now - v.last >= VIEW_IDLE_S
                }
            for device_id, view in idle.items():
                view.monitor.close()  # what else started on it meanwhile goes on
                event(log, "receiver_view_closed", device=device_id, idle=True)


def _cant_run(serial: str) -> str | None:
    """The trouble that keeps this dongle from running, kept until it sends samples, or None."""
    from wavescribe.sources import sdr

    trouble = sdr.trouble_of(serial)
    return trouble if trouble in sdr.CANT_RUN else None
