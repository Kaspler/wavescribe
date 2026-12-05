# SPDX-License-Identifier: Apache-2.0
"""macOS's own programs, run for what only macOS has here: a notification on the screen
(``osascript``), speech (``say``, offline once a voice is downloaded; Apple's licence allows
local playback), a sound file played (``afplay``), launchd, its service manager
(``launchctl``), a program kept from idle sleep (``caffeinate``), and the Keychain's passwords
(``security``). A program that says it failed
raises ``CommandFailed`` with what it said; one that can't be started raises OSError.

What its tools print about the machine (``vm_stat``, ``sysctl``, ``ioreg``,
``system_profiler``, ``pmset``, the voices ``say`` has) is read here too, through ``output``
unless a reader is given (``run``), and parsed where it is used; None when the program is
missing, fails or hangs. So is a setting of the person's (``defaults``), read and never sent,
and whether the person allowed recording from the microphone, asked without asking them."""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from wavescribe.platform import IS_MAC, output

SAY_TIMEOUT_S = 180.0
STOP_POLL_S = 0.05
PLAY_TIMEOUT_S = 10.0  # the longest sound lasts under two seconds
DEFAULT_SOUND = "Glass"  # the Mac's own notification sound, from /System/Library/Sounds


LAUNCHCTL = "/bin/launchctl"
SECURITY = "/usr/bin/security"
CAFFEINATE = "/usr/bin/caffeinate"


class CommandFailed(RuntimeError):
    """One of macOS's programs said it failed; the message is what it said."""


def available() -> bool:
    """Whether this is a Mac with ``say`` and ``osascript`` to show and speak alerts."""
    return IS_MAC and bool(shutil.which("say")) and bool(shutil.which("osascript"))


def notify(title: str, body: str, sound: str | None = None) -> None:
    """A notification on the screen, with the Mac's sound named ``sound`` (None: silent)."""
    # Text goes in as arguments, never spliced into the script, so quotes can't break it.
    shown = "display notification (item 2 of argv) with title (item 1 of argv)"
    script = [
        "on run argv",
        shown + (" sound name (item 3 of argv)" if sound else ""),
        "end run",
    ]
    argv = [title, body[:1000], *([sound] if sound else [])]
    cmd = ["osascript"] + [a for line in script for a in ("-e", line)] + argv
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        raise CommandFailed(done.stderr.strip() or f"osascript exited {done.returncode}")


def speak(voice: str, text: str) -> None:
    """``text`` said aloud in ``voice``, to its end."""
    # `say` reads stdin when no text is given, so text starting with "-" is safe.
    done = subprocess.run(
        ["say", "-v", voice],
        input=_plain(text),
        capture_output=True,
        text=True,
        timeout=SAY_TIMEOUT_S,
    )
    if done.returncode != 0:
        raise CommandFailed(done.stderr.strip() or f"say exited {done.returncode}")


def speak_until(voice: str, text: str, stopped: Callable[[], bool]) -> bool:
    """As ``speak``, cut off as soon as ``stopped()``; False when it was."""
    proc = subprocess.Popen(
        ["say", "-v", voice],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _, err = proc.communicate(_plain(text), timeout=STOP_POLL_S)
    except subprocess.TimeoutExpired:
        deadline = time.monotonic() + SAY_TIMEOUT_S
        while proc.poll() is None:
            if stopped() or time.monotonic() > deadline:
                proc.terminate()
                proc.wait(timeout=5)
                return False
            time.sleep(STOP_POLL_S)
        _, err = proc.communicate()
    finally:
        if proc.poll() is None:  # an exception on the way: `say` mustn't go on alone
            proc.kill()
            proc.wait()
    if proc.returncode != 0:
        raise CommandFailed(err.strip() or f"say exited {proc.returncode}")
    return True


def play(path: Path) -> None:
    """The sound file ``path`` played to its end."""
    done = subprocess.run(
        ["afplay", str(path)], capture_output=True, text=True, timeout=PLAY_TIMEOUT_S
    )
    if done.returncode != 0:
        raise CommandFailed(done.stderr.strip() or f"afplay exited {done.returncode}")


def kept_awake(command: Sequence[str]) -> list[str]:
    """``command`` run under ``caffeinate -i``, which holds off idle sleep while it runs, passes
    SIGTERM on to it and exits with its exit code. A closed lid still sleeps."""
    return [CAFFEINATE, "-i", *command]


def can_keep_awake() -> bool:
    """Whether this Mac has ``caffeinate`` where macOS keeps it."""
    return Path(CAFFEINATE).exists()


Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
Output = Callable[[Sequence[str]], "str | None"]  # a program's output, or None (``output``)


def vm_stat(*, run: Output = output) -> str | None:
    """``vm_stat``: the memory's pages by what holds them."""
    return run(["vm_stat"])


def sysctl(*names: str, run: Output = output) -> str | None:
    """``sysctl`` of ``names``, a "name: value" line for each this Mac has."""
    return run(["sysctl", *names])


def ioreg(*args: str, run: Output = output) -> str | None:
    """``ioreg``: the I/O registry's devices, as ``args`` choose them."""
    return run(["ioreg", *args])


# Each USB device, its interfaces and their user clients: device, interface, client, one spare.
USB_DEVICES = ["ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w", "0", "-d", "4"]


def usb_devices(*, run: Output = output) -> str | None:
    """The USB devices with their properties and the processes holding them (``USB_DEVICES``)."""
    return run(USB_DEVICES)


def pmset(*args: str, run: Output = output) -> str | None:
    """``pmset``: the power settings (``-g``) or the battery (``-g batt``), as ``args`` ask."""
    return run(["pmset", *args])


def voice_list(*, run: Output = output) -> str | None:
    """``say -v ?``: the voices installed, a line each (``parse_voices`` reads it)."""
    return run(["say", "-v", "?"])


def global_setting(key: str) -> str:
    """The person's own setting ``key`` for every program ("AppleLanguages", "AppleLocale"), as
    ``defaults read -g`` prints it; "" when it is unset or can't be read (another system)."""
    try:
        done = subprocess.run(
            ["defaults", "read", "-g", key], capture_output=True, text=True, timeout=2
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


# AVAuthorizationStatus: not asked yet, restricted (by a profile), denied, authorised.
_RECORDING = {0: "ask", 1: "refused", 2: "refused", 3: "allowed"}


def microphone_permission() -> str:
    """Whether this program may record sound ("allowed"), will be asked at its first recording
    ("ask"), or was refused ("refused"), as AVFoundation says; it asks the person nothing.
    macOS asks it of the program that started this one (the app, or Terminal), and it covers
    every sound input, a USB one too. "allowed" where it can't be read."""
    import ctypes
    import ctypes.util

    try:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
        avf = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/AVFoundation.framework/AVFoundation"
        )
    except OSError:
        return "allowed"
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = objc.objc_msgSend
    send.restype = ctypes.c_long
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    device = objc.objc_getClass(b"AVCaptureDevice")
    audio = ctypes.c_void_p.in_dll(avf, "AVMediaTypeAudio")
    status = send(device, objc.sel_registerName(b"authorizationStatusForMediaType:"), audio)
    return _RECORDING.get(status, "allowed")


def system_profiler(data_type: str, *, run: Output = output) -> str | None:
    """``system_profiler``'s report on ``data_type`` ("SPDisplaysDataType"), as JSON."""
    return run(["system_profiler", data_type, "-json"])


def _run(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, timeout=60, check=False)


class Launchctl:
    """launchd through ``launchctl``, in this user's GUI domain (``gui/<uid>``): the few
    operations a per-user agent needs. A call that fails raises ``error`` (``CommandFailed``
    unless said) with what launchctl said."""

    def __init__(
        self,
        uid: int | None = None,
        runner: Runner | None = None,
        error: type[Exception] = CommandFailed,
    ) -> None:
        self.domain = f"gui/{os.getuid() if uid is None else uid}"
        self._runner = runner or _run
        self._error = error

    def _call(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self._runner([LAUNCHCTL, *args])

    def _check(self, done: subprocess.CompletedProcess[str], what: str) -> None:
        if done.returncode != 0:
            said = (done.stderr or done.stdout or "").strip()
            raise self._error(f"launchctl {what} failed ({done.returncode}): {said}")

    def print_service(self, label: str) -> str | None:
        """``launchctl print`` of the loaded job, or None when it isn't loaded."""
        done = self._call("print", f"{self.domain}/{label}")
        return done.stdout if done.returncode == 0 else None

    def enable(self, label: str) -> None:
        # A job switched off before (launchctl disable, or under Login Items) won't bootstrap.
        self._check(self._call("enable", f"{self.domain}/{label}"), "enable")

    def bootstrap(self, plist: Path) -> None:
        self._check(self._call("bootstrap", self.domain, str(plist)), "bootstrap")

    def bootout(self, label: str) -> None:
        self._check(self._call("bootout", f"{self.domain}/{label}"), "bootout")


class Keychain:
    """The Keychain's generic passwords, through ``security`` (``tool``): one read, kept and
    removed by its service and account. A password is kept through ``security``'s standard
    input, never as an argument another program could see."""

    def __init__(self, tool: str = SECURITY) -> None:
        self.tool = tool

    @staticmethod
    def available() -> bool:
        """Whether this is a Mac with ``security`` where macOS keeps it."""
        return IS_MAC and Path(SECURITY).exists()

    def find(self, service: str, account: str) -> str | None:
        """The password kept for ``service`` and ``account``, or None when there is none."""
        done = subprocess.run(
            [self.tool, "find-generic-password", "-s", service, "-a", account, "-w"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if done.returncode != 0:
            return None
        return done.stdout.strip() or None

    def add(self, service: str, account: str, password: str) -> None:
        """``password`` kept for ``service`` and ``account``, replacing one kept before (-U).
        Each goes in single quotes on ``security``'s command line, so none may hold a quote, a
        backslash or a line break (ValueError)."""
        if any(c in word for word in (service, account, password) for c in "'\\\n\r"):
            raise ValueError("a quote, backslash or line break would end the quoted word")
        command = f"add-generic-password -U -s '{service}' -a '{account}' -w '{password}'\n"
        done = subprocess.run(
            [self.tool, "-i"], input=command, capture_output=True, text=True, timeout=10
        )
        if done.returncode != 0 or "error" in done.stderr.lower():
            raise CommandFailed(done.stderr.strip() or f"security exited {done.returncode}")

    def delete(self, service: str, account: str) -> None:
        """The password kept for ``service`` and ``account`` removed; none kept is no error."""
        subprocess.run(
            [self.tool, "delete-generic-password", "-s", service, "-a", account],
            capture_output=True,
            timeout=10,
        )


@functools.cache
def voices() -> set[str] | None:
    """Names `say` accepts, or None if they can't be read. `say -v Unknown` silently uses the
    default voice, so check first."""
    try:
        out = subprocess.run(
            ["say", "-v", "?"], capture_output=True, text=True, timeout=30, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_voices(out)


def parse_voices(listing: str) -> set[str]:
    """Voice names from `say -v ?`, whose lines look like
    "Daniel (English (UK)) en_GB    # Hello! ..." or "Lesya               uk_UA    # ...".
    """
    names: set[str] = set()
    for line in listing.splitlines():
        left = line.split("#", 1)[0].rstrip()
        parts = left.rsplit(None, 1)
        if len(parts) != 2 or not re.fullmatch(r"[a-z]{2,3}_\w+", parts[1]):
            continue
        name = parts[0].strip()
        names.add(name)
        names.add(name.split(" (")[0])  # "Daniel (English (UK))" answers to "Daniel"
    return names


def _plain(text: str) -> str:
    """``text`` as `say` reads it without obeying it. `say` obeys commands embedded in its
    text: "[[volm 0]]" mutes the rest of the alert and "[[slnc 60000]]" holds it back a
    minute. The text comes from the radio or from a translation of it, so the opening "[[" is
    split and read as plain brackets."""
    return re.sub(r"\[(?=\[)", "[ ", text)
