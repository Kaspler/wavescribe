# SPDX-License-Identifier: Apache-2.0
"""The background service for the tests: a stand-in launchd."""

from pathlib import Path


class FakeLaunchd:
    """launchd as far as the service sees it: a job that starts when bootstrapped."""

    def __init__(self, *, starts: bool = True) -> None:
        self.calls: list[tuple[str, object]] = []
        self.loaded: Path | None = None
        self.pid: int | None = None
        self.runs = 0
        self.last_exit: str | None = None
        self.starts = starts

    def print_service(self, label: str) -> str | None:
        self.calls.append(("print", label))
        if self.loaded is None:
            return None
        lines = [
            f"gui/501/{label} = {{",
            f"\tpath = {self.loaded}",
            "\ttype = LaunchAgent",
            f"\tstate = {'running' if self.pid else 'not running'}",
            "",
            "\tprogram = /usr/bin/caffeinate",
            f"\truns = {self.runs}",
        ]
        if self.pid:
            lines.append(f"\tpid = {self.pid}")
        lines.append(f"\tlast exit code = {self.last_exit or '(never exited)'}")
        lines += ["\tresource coalition = {", "\t\tstate = active", "\t}", "}"]
        return "\n".join(lines) + "\n"

    def enable(self, label: str) -> None:
        self.calls.append(("enable", label))

    def bootstrap(self, plist: Path) -> None:
        self.calls.append(("bootstrap", plist))
        self.loaded = plist
        if self.starts:
            self.runs += 1
            self.pid = 4242

    def bootout(self, label: str) -> None:
        self.calls.append(("bootout", label))
        self.loaded = self.pid = None

    def names(self) -> list[str]:
        return [c[0] for c in self.calls if c[0] != "print"]
