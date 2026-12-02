# SPDX-License-Identifier: Apache-2.0
"""Which program holds a receiver, read from macOS's USB registry without opening anything.

A program that opens an RTL-SDR dongle through libusb (rtl_sdr, rtl_power, SDR++, another
Wavescribe) gets the device, or claims its interface, for itself. macOS records that in the
IORegistry, which ``ioreg`` reads without touching the device:

- ``"UsbExclusiveOwner" = "pid 4321, rtl_sdr"`` on the device or on one of its interfaces;
- an interface user client (``AppleUSBHostInterfaceUserClient``) whose
  ``"IOUserClientCreator" = "pid 4321, rtl_sdr"``: the process streaming from it.

A device user client alone is not a hold: browsers make one for every USB device they enumerate,
and opening a dongle only to read its name doesn't stop anyone else from using it. ``lsof`` can't
help here: libusb on macOS goes through IOKit, not through a file.

A holder this process started (``own``: every rtl tool it runs is noted as it starts) is one of
Wavescribe's own, told by its pid alone. Any other holder is told apart with ``ps``: one whose
parent's command line names wavescribe is another Wavescribe, and that parent is the process to
name (a `wavescribe serve`, or another command); the rest, and any ``ps`` can't answer for (a
sandboxed process may not run it), are another program.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import weakref
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from wavescribe.doctor import RTL_USB_IDS

Run = Callable[[Sequence[str]], str | None]

# Each device, its interfaces and their user clients: device, interface, client, one spare.
IOREG = ["ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w", "0", "-d", "4"]

_NODE = re.compile(r"^(?P<indent>[\s|]*)\+-o (?P<name>.+?)\s+<class (?P<cls>\w+)")
_PROP = re.compile(r'^[\s|]*"([^"]+)" = (.*)$')
_OWNER = re.compile(r'^"pid (\d+), (.+)"$')
# A `wavescribe serve`, however it was started: uv run, its script, python -m.
SERVE = re.compile(r"(?:^|[\s/])wavescribe(?:\.__main__)?\s+serve(?:\s|$)")


@dataclass(frozen=True)
class Holder:
    pid: int
    program: str  # the process name macOS records: "rtl_sdr", "sdrpp"


@dataclass
class _Node:
    depth: int
    name: str
    cls: str
    props: dict[str, str]
    children: list[_Node]


def _tree(text: str) -> list[_Node]:
    """Every node of an ``ioreg -l`` listing, each with its children."""
    nodes: list[_Node] = []
    stack: list[_Node] = []
    for line in text.splitlines():
        if m := _NODE.match(line):
            node = _Node(len(m["indent"]), m["name"], m["cls"], {}, [])
            while stack and stack[-1].depth >= node.depth:
                stack.pop()
            if stack:
                stack[-1].children.append(node)
            stack.append(node)
            nodes.append(node)
        elif stack and (p := _PROP.match(line)):
            stack[-1].props.setdefault(p[1], p[2].strip())
    return nodes


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def _is_rtl(node: _Node) -> bool:
    try:
        ids = int(node.props.get("idVendor", "")), int(node.props.get("idProduct", ""))
    except ValueError:
        return False
    name = _unquote(node.props.get("USB Product Name") or node.name)
    return ids in RTL_USB_IDS or bool(re.search(r"RTL28|RTL-?SDR", name, re.I))


def _holders_under(node: _Node) -> list[Holder]:
    out: list[Holder] = []

    def visit(n: _Node, interface_client: bool) -> None:
        owners = [n.props.get("UsbExclusiveOwner", "")]
        if interface_client:
            owners.append(n.props.get("IOUserClientCreator", ""))
        for owner in owners:
            if m := _OWNER.match(owner):  # kernel drivers own hubs by name, with no pid
                holder = Holder(int(m[1]), m[2])
                if holder not in out:
                    out.append(holder)
        for child in n.children:
            visit(child, "InterfaceUserClient" in child.cls)

    visit(node, False)
    return out


def parse_holders(text: str) -> dict[str, list[Holder]]:
    """RTL-SDR dongles in an ``ioreg -l`` listing of USB devices, by serial: the processes that
    hold each one. A device listed twice (under its hub too) counts once."""
    seen: dict[str, list[Holder]] = {}
    for serial, _place, rtl, holders in parse_devices(text):
        if rtl:
            held = seen.setdefault(serial, [])
            held += [h for h in holders if h not in held]
    return seen


def parse_devices(text: str) -> list[tuple[str, str, bool, list[Holder]]]:
    """Every USB device in an ``ioreg -l`` listing, once each: its serial, its place on the bus
    (the node's ``@location``), whether it is known as an RTL-SDR dongle, and what holds it. A
    device listed twice (under its hub too) is one place; two dongles with one serial are two."""
    places: dict[tuple[str, str], tuple[bool, list[Holder]]] = {}
    for node in _tree(text):
        if node.cls != "IOUSBHostDevice":
            continue
        serial = _unquote(
            node.props.get("USB Serial Number") or node.props.get("kUSBSerialNumberString") or ""
        )
        place = node.name.rpartition("@")[2] if "@" in node.name else node.name
        rtl, held = places.setdefault((serial, place), (_is_rtl(node), []))
        held += [h for h in _holders_under(node) if h not in held]
        if not rtl and _is_rtl(node):
            places[(serial, place)] = (True, held)
    return [(serial, place, rtl, held) for (serial, place), (rtl, held) in places.items()]


# The rtl tools this process started and hasn't reaped (``own``).
_own: weakref.WeakSet[subprocess.Popen[Any]] = weakref.WeakSet()
_own_lock = threading.Lock()


def own(proc: subprocess.Popen[Any]) -> subprocess.Popen[Any]:
    """Note an rtl tool this process has just started: while it runs, a dongle it holds is
    this Wavescribe's own, told by its pid without ``ps``. Returns ``proc``."""
    with _own_lock:
        _own.add(proc)
    return proc


def _started_here(pid: int) -> bool:
    """Whether ``pid`` is an rtl tool this process started that hasn't been reaped (a reaped
    one's pid may be another process's by now)."""
    with _own_lock:
        return any(p.pid == pid and p.returncode is None for p in _own)


class Held(dict[str, Any]):
    """``held_elsewhere``'s answer, with ``seen``: how many RTL-SDR dongles the same reading of
    the registry found on USB, held or not (None where it couldn't be read), and ``shared``:
    the serials more than one of them has (they ship alike, and Wavescribe, which opens a
    dongle by its serial, can't tell those apart). The page asks for them while it polls, and
    one reading answers all."""

    seen: int | None = None
    shared: tuple[str, ...] = ()


def held_elsewhere(run: Run | None = None, *, own_pid: int | None = None) -> Held:
    """Dongles another program holds, by serial: what holds each and why that matters. Empty
    when none does, and wherever it can't be told (not macOS, ioreg missing)."""
    out, reading = Held(), _read(run, own_pid)
    if reading is not None:
        on, out.seen, out.shared = reading
        out.update((serial, why) for serial, why in on.items() if why)
    return out


def on_usb(run: Run | None = None, *, own_pid: int | None = None) -> dict[str, Any] | None:
    """The RTL-SDR dongles on USB now, by serial: what another program holding it says
    (``held_elsewhere``'s shape), or None for one nothing else holds. None where it can't be
    told (not macOS, ioreg missing or failing). Nothing is opened.

    It errs towards "there and free", since a receiver taken for gone isn't tried: a serial two
    dongles share is held only when both are, and a USB device not known as an RTL-SDR (a clone
    with ids of its own) is listed by its serial too, as there with nothing known to hold it."""
    reading = _read(run, own_pid)
    return None if reading is None else reading[0]


def plainly(serial: str, usb: dict[str, Any] | None) -> str | None:
    """What an ``on_usb`` answer plainly says keeps the receiver with this serial from being
    tried: ``unplugged`` when no USB device has its serial, ``busy`` when another program holds
    it; None, so it is tried, when the registry wasn't read, when it is there and free, when
    the serial is a bare index (``sdr.index_only``), which the registry can't tell apart, and
    when a USB device's serial starts or ends with it: the rtl tools take that one for it
    (``rtl_sdr -d 1234`` opens the dongle 00001234 when none is 1234)."""
    from wavescribe.sources import sdr

    if usb is None or sdr.index_only(serial):
        return None
    if serial not in usb:
        if any(s.startswith(serial) or s.endswith(serial) for s in usb):
            return None
        return sdr.UNPLUGGED
    return sdr.BUSY if usb[serial] else None


def _read(
    run: Run | None, own_pid: int | None
) -> tuple[dict[str, Any], int, tuple[str, ...]] | None:
    """``on_usb``'s answer, how many of the devices are RTL-SDR dongles and the serials more
    than one of those has, from one reading."""
    if run is None:
        if sys.platform != "darwin":
            return None
        from wavescribe.system import run_command as run
    own_pid = os.getpid() if own_pid is None else own_pid
    text = run(IOREG)
    if text is None:
        return None
    out: dict[str, Any] = {}
    by_serial: dict[str, list[list[Holder]]] = {}
    devices = parse_devices(text)
    for serial, _place, rtl, holders in devices:
        if rtl:
            by_serial.setdefault(serial, []).append(holders)
        elif serial:
            out.setdefault(serial, None)  # not known as a dongle: there, held by nobody known
    for serial, each in by_serial.items():
        out[serial] = None
        ours = [_held_by(run, holders, own_pid) for holders in each]
        if all(ours):  # one free dongle with this serial may be the receiver's
            out[serial] = ours[0]
    seen = sum(1 for _serial, _place, rtl, _holders in devices if rtl)
    shared = tuple(sorted(s for s, each in by_serial.items() if s and len(each) > 1))
    return out, seen, shared


def _held_by(run: Run, holders: list[Holder], own_pid: int) -> dict[str, Any] | None:
    """What another program holding one dongle says, or None: nothing else holds it."""
    for h in holders:
        if h.pid == own_pid or _started_here(h.pid):
            continue  # this Wavescribe, or one of its own rtl tools
        ppid, parent = _parent(run, h.pid)
        if ppid == own_pid:
            continue  # one of this Wavescribe's own rtl tools
        other = "wavescribe" in parent.lower()
        who = "another Wavescribe" if other else h.program
        return {
            "pid": h.pid,
            "program": h.program,
            "other_wavescribe": other,
            # The Wavescribe that started the rtl tool holding it, and whether it is serve.
            "wavescribe_pid": ppid if other else None,
            "serve": bool(other and SERVE.search(parent)),
            "reason": (
                f"another Wavescribe is using it ({h.program}, pid {h.pid})"
                if other
                else f"{who} (pid {h.pid}) is using it; stop it to use this receiver here"
            ),
        }
    return None


def _parent(run: Run, pid: int) -> tuple[int | None, str]:
    """A process's parent pid and the parent's command line, from ``ps``."""
    out = (run(["ps", "-o", "ppid=", "-p", str(pid)]) or "").strip()
    if not out.isdigit():
        return None, ""
    ppid = int(out)
    return ppid, (run(["ps", "-o", "command=", "-p", str(ppid)]) or "").strip()
