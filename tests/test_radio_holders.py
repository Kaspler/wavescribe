# SPDX-License-Identifier: Apache-2.0
"""Which program holds a dongle, from a synthetic USB registry listing shaped like
``ioreg -r -c IOUSBHostDevice -l -w 0`` on macOS 27 (made-up serials and pids). Nothing here
runs ioreg, ps or an rtl tool (one test starts ``sleep`` to stand for one of ours)."""

import subprocess

from wavescribe.radio.holders import (
    IOREG,
    Holder,
    held_elsewhere,
    on_usb,
    own,
    parse_holders,
    plainly,
)

OWN_PID = 1000


def device(
    name: str,
    serial: str,
    *,
    vendor: int = 3034,
    product: int = 10296,
    owner: str | None = None,
    location: str = "00110000",
) -> list[str]:
    props = [
        f'"idProduct" = {product}',
        f'"idVendor" = {vendor}',
        f'"USB Product Name" = "{name}"',
        f'"USB Serial Number" = "{serial}"',
    ]
    if owner:
        props.append(f'"UsbExclusiveOwner" = "{owner}"')
    return [
        f"+-o {name}@{location}  <class IOUSBHostDevice, id 0x100000a01, registered, "
        "matched, active, busy 0 (10 ms), retain 20>",
        "  | {",
        *(f"  |   {p}" for p in props),
        "  | }",
        "  | ",
    ]


def client(name: str, pid: int, cls: str = "AppleUSBHostDeviceUserClient", depth: int = 1):
    node, pad = "  " + "| " * (depth - 1), "  " + "| " * depth  # "+-o" two columns a level
    return [
        f"{node}+-o {name}  <class {cls}, id 0x100000b02, !registered, !matched, active, "
        "busy 0, retain 7>",
        f"{pad}  {{",
        f'{pad}    "IOUserClientCreator" = "pid {pid}, {name}"',
        f"{pad}  }}",
    ]


def interface(n: int, owner: str | None = None) -> list[str]:
    props = [f'"bInterfaceNumber" = {n}'] + ([f'"UsbExclusiveOwner" = "{owner}"'] if owner else [])
    return [
        f"  +-o Bulk-In, Interface@{n}  <class IOUSBHostInterface, id 0x100000c0{n}, "
        "registered, matched, active, busy 0 (8 ms), retain 6>",
        "  | | {",
        *(f"  | |   {p}" for p in props),
        "  | | }",
    ]


LISTING = "\n".join(
    [
        # Ours: an rtl_sdr this Wavescribe started streams from it (an interface user client).
        *device("Blog V4L", "00001234"),
        *client("Google Chrome", 3101),
        *interface(0),
        *client("rtl_sdr", 2001, "AppleUSBHostInterfaceUserClient", depth=2),
        *interface(1),
        # A program opened the whole device for itself.
        *device("RTL2838UHIDIR", "00002345", owner="pid 3001, sdrpp", location="00120000"),
        *client("Arc", 3102),
        *interface(0),
        *interface(1),
        # Another Wavescribe's scan claimed its interface.
        *device("Blog V4L", "00003456", location="00130000"),
        *interface(0, owner="pid 4001, rtl_power"),
        *interface(1),
        # Only browsers looking: device user clients don't hold anything.
        *device("Blog V4L", "00004567", location="00140000"),
        *client("Google Chrome", 3101),
        *client("Arc", 3102),
        *interface(0),
        *interface(1),
        # A hub its kernel driver owns, listing a dongle again with its subtree cut off.
        *device(
            "USB2.0 Hub", "", vendor=5296, product=1154, owner="AppleUSB20Hub", location="00100000"
        ),
        "  +-o AppleUSB20HubPort@00120000  <class AppleUSB20HubPort, id 0x100000d01, registered>",
        "    +-o RTL2838UHIDIR@00120000  <class IOUSBHostDevice, id 0x100000a02, registered>",
        '      "idProduct" = 10296',
        '      "idVendor" = 3034',
        '      "USB Serial Number" = "00002345"',
        # Not a radio: its holder is none of our business.
        *device("Security Key", "K1", vendor=4176, product=1031, location="00150000"),
        *interface(0),
        *client("helper", 5001, "AppleUSBHostInterfaceUserClient", depth=2),
    ]
)

PS = {  # ps -o ppid= -p <pid>, and the parent's command line
    "2001": str(OWN_PID),
    "3001": "1",
    "4001": "4000",
    "1": "/sbin/launchd",
    "4000": "/Users/someone/wavescribe/.venv/bin/python -m wavescribe serve",
}


def fake_run(calls: list[list[str]]):
    def run(args):
        calls.append(list(args))
        if list(args) == IOREG:
            return LISTING
        assert args[0] == "ps", f"only ioreg and ps are run, not {args[0]}"
        return PS.get(args[-1], "") + "\n"

    return run


def test_holders_come_from_exclusive_owners_and_interface_clients_only() -> None:
    assert parse_holders(LISTING) == {
        "00001234": [Holder(2001, "rtl_sdr")],
        "00002345": [Holder(3001, "sdrpp")],  # listed twice: counted once
        "00003456": [Holder(4001, "rtl_power")],
        "00004567": [],  # browsers enumerate every device; that holds nothing
    }


def test_another_program_or_wavescribe_is_named_and_our_own_tools_are_not() -> None:
    calls: list[list[str]] = []
    held = held_elsewhere(fake_run(calls), own_pid=OWN_PID)
    assert held == {
        "00002345": {
            "pid": 3001,
            "program": "sdrpp",
            "other_wavescribe": False,
            "wavescribe_pid": None,
            "serve": False,
            "reason": "sdrpp (pid 3001) is using it; stop it to use this receiver here",
        },
        # The Wavescribe that started the rtl tool is the process to name: here, a serve.
        "00003456": {
            "pid": 4001,
            "program": "rtl_power",
            "other_wavescribe": True,
            "wavescribe_pid": 4000,
            "serve": True,
            "reason": "another Wavescribe is using it (rtl_power, pid 4001)",
        },
    }
    assert calls[0] == IOREG and {c[0] for c in calls} == {"ioreg", "ps"}


def test_another_wavescribe_command_is_told_from_serve() -> None:
    def run(args):
        if list(args) == IOREG:
            return "\n".join(
                [
                    *device("Blog V4L", "00003456", location="00130000"),
                    *interface(0, owner="pid 4001, rtl_sdr"),
                ]
            )
        return {
            "4001": "4000",
            "4000": "/x/.venv/bin/python /x/.venv/bin/wavescribe radio watch a 2m",
        }[args[-1]] + "\n"

    held = held_elsewhere(run, own_pid=OWN_PID)["00003456"]
    assert held["wavescribe_pid"] == 4000 and held["serve"] is False


def test_nothing_is_said_when_the_registry_cant_be_read() -> None:
    assert held_elsewhere(lambda _args: None, own_pid=OWN_PID) == {}


def test_on_usb_lists_every_dongle_there_and_what_else_holds_it() -> None:
    there = on_usb(fake_run([]), own_pid=OWN_PID)
    assert there is not None and sorted(there) == [
        "00001234",
        "00002345",
        "00003456",
        "00004567",
        "K1",
    ]
    assert there["K1"] is None  # not known as a dongle: there, its holder unknown
    assert there["00001234"] is None  # our own rtl tool
    assert there["00004567"] is None  # enumerated by a browser: held by nothing
    assert there["00002345"]["program"] == "sdrpp"
    assert on_usb(lambda _args: "", own_pid=OWN_PID) == {}  # read: no dongle on USB
    assert on_usb(lambda _args: None, own_pid=OWN_PID) is None  # can't be told


def listing_of(*devices: list[str]):
    text = "\n".join(line for d in devices for line in d)
    return lambda args: text if list(args) == IOREG else PS.get(args[-1], "") + "\n"


def test_a_receiver_is_taken_for_gone_or_held_only_when_the_registry_says_it_plainly() -> None:
    """Many dongles leave the factory with one serial (00000001), and some sell under ids of
    their own: whatever the registry can't tell apart means "try it", never "it's gone"."""
    held = "pid 3001, sdrpp"
    # Two dongles share the factory serial, and another program has one of them.
    both = on_usb(
        listing_of(
            device("RTL2838UHIDIR", "00000001", owner=held),
            device("RTL2838UHIDIR", "00000001", location="00120000"),
        ),
        own_pid=OWN_PID,
    )
    assert both == {"00000001": None} and plainly("00000001", both) is None
    # One of them pulled: the other is still there, so the receiver is tried, not unplugged.
    one = on_usb(listing_of(device("RTL2838UHIDIR", "00000001")), own_pid=OWN_PID)
    assert plainly("00000001", one) is None
    # Held only when each dongle with that serial is.
    held_both = on_usb(
        listing_of(
            device("RTL2838UHIDIR", "00000001", owner=held),
            device("RTL2838UHIDIR", "00000001", owner=held, location="00120000"),
        ),
        own_pid=OWN_PID,
    )
    assert plainly("00000001", held_both) == "busy"
    # A clone with ids of its own and no RTL in its name is there, not unplugged.
    clone = on_usb(
        listing_of(device("Cinergy T Stick Black", "00009876", vendor=3277, product=160)),
        own_pid=OWN_PID,
    )
    assert plainly("00009876", clone) is None
    # Plainly gone: its serial is on no USB device.
    assert plainly("00005678", one) == "unplugged"
    # The rtl tools take the start or the end of a serial for it: a receiver written so is
    # tried while a dongle's serial starts or ends with it, held or not.
    named = on_usb(listing_of(device("Blog V4", "WX0042", owner=held)), own_pid=OWN_PID)
    assert plainly("WX00", named) is None and plainly("X0042", named) is None
    assert plainly("WX0042", named) == "busy" and plainly("QX00", named) == "unplugged"
    # A receiver written as a bare index (0, 1, 12) is opened wherever that index is, whatever
    # its serial: the registry, which knows serials, can't say.
    for index in ("0", "1", "12"):
        assert plainly(index, one) is None
    assert plainly("00000001", {}) == "unplugged"  # padded: a serial, judged as one
    # Not read (not macOS, ioreg missing or failing): tried.
    assert plainly("00000001", None) is None
    # A dongle with no serial string is listed under "", which no receiver can be written as.
    blank = on_usb(listing_of(device("RTL2838UHIDIR", "")), own_pid=OWN_PID)
    assert blank == {"": None}


def test_our_own_rtl_tools_are_told_by_pid_where_ps_cant_run() -> None:
    """A sandboxed Wavescribe may not run ``ps`` (it is setuid). The rtl tools it started are
    still its own, told by their pid; a holder it didn't start is still another program."""
    proc = own(subprocess.Popen(["sleep", "30"]))
    listing = "\n".join(
        [
            *device("Blog V4L", "SIMAB001"),
            *interface(0),
            *client("rtl_sdr", proc.pid, "AppleUSBHostInterfaceUserClient", depth=2),
            *device("RTL2838UHIDIR", "SIMAB002", owner="pid 3001, sdrpp", location="00120000"),
        ]
    )

    def sandboxed(args):
        assert list(args) == IOREG or args[0] == "ps"
        return listing if list(args) == IOREG else None  # "Operation not permitted"

    try:
        held = held_elsewhere(sandboxed, own_pid=OWN_PID)
        assert set(held) == {"SIMAB002"} and held["SIMAB002"]["program"] == "sdrpp"
    finally:
        proc.kill()
        proc.wait()
    # Reaped, its pid may be anyone's by now: no longer taken for ours.
    assert set(held_elsewhere(sandboxed, own_pid=OWN_PID)) == {"SIMAB001", "SIMAB002"}


def test_the_same_reading_says_how_many_dongles_macos_sees() -> None:
    """Held or not, set up as a receiver or not: every RTL-SDR dongle on USB, told by its USB ids
    or, for one sold under ids of its own, by its name; any other USB device isn't counted."""
    key = device("Security Key", "K1", vendor=4176, product=1031, location="00150000")
    by_ids = device("Blog V4L", "00001234")  # its name says nothing: the ids do
    by_name = device("RTL2832U stick", "00005678", vendor=4660, product=22136, location="00120000")
    seen = lambda *devices: held_elsewhere(listing_of(*devices), own_pid=OWN_PID).seen  # noqa: E731
    assert seen(key) == 0
    assert seen(by_ids, key) == 1
    assert seen(by_ids, by_name, key) == 2
    assert seen(device("RTL-SDR", "00006789", vendor=4660, product=22136)) == 1
    # The full listing: four dongles, two of them held, one listed again under its hub.
    held = held_elsewhere(fake_run([]), own_pid=OWN_PID)
    assert held.seen == 4 and set(held) == {"00002345", "00003456"}
    # Can't be read (not macOS, ioreg missing or failing): unknown, not none.
    assert held_elsewhere(lambda _args: None, own_pid=OWN_PID).seen is None
