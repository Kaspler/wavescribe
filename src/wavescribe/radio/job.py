# SPDX-License-Identifier: Apache-2.0
"""Work the radio does in the background for the person, holding receivers while it runs: a
scan with one receiver (``radio.service.ScanJob``), a look around (``radio.look.Look``) and a
check of a receiver's setup (``radio.service.ReceiverCheck``)."""

from __future__ import annotations

import threading
from collections.abc import Callable

ENDED = ("done", "error")  # the phases of a job that has ended


class Job:
    """One such piece of work. ``phase`` says where it is, "done" or "error" once it has
    ended; ``thread`` runs it (None until it starts); ``holds`` says whether it has a
    receiver now, so that nothing else starts there."""

    phase = "starting"
    thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self.phase not in ENDED

    def holds(self, device_id: str) -> bool:
        raise NotImplementedError

    def start_thread(self, target: Callable[..., object], *args: object, name: str) -> None:
        """Run ``target(*args)`` on the job's own thread, ``name``d as the log shows it."""
        self.thread = threading.Thread(target=target, args=args, daemon=True, name=name)
        self.thread.start()

    def wait(self, timeout: float) -> None:
        """Wait up to ``timeout`` seconds for its thread to end, having let its receivers go."""
        if self.thread is not None:
            self.thread.join(timeout)
