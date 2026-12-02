# SPDX-License-Identifier: Apache-2.0
"""Stand-ins for macOS's ``osascript``, ``say``, ``afplay`` and ``ioreg`` in the page fixture
(tests/page_fixture.py): what an alert would have shown, said or played is written as one JSON
line to the file ``FAKE_MAC_LOG`` names, and nothing reaches the screen or the speakers.

    fake_mac.py <osascript | say | afplay | ioreg> <the program's own arguments>

``ioreg`` lists the stand-in dongles (``FAKE_RTL_SERIALS``) that are plugged in now
(``FAKE_RTL_PLUG``: not ``missing``) as macOS's USB registry does, and one that is ``busy`` as
held by another program, so the server's look at the registry sees the made-up receivers and
never this Mac's own.

``say -v ?`` lists a few voices in say's own format, so alerts find a voice for the usual
languages.
"""

from __future__ import annotations

import json
import os
import sys
import time

VOICES = (
    ("Daniel (English (UK))", "en_GB"),
    ("Samantha", "en_US"),
    ("Thomas", "fr_FR"),
    ("Anna", "de_DE"),
    ("Mónica", "es_ES"),
    ("Lesya", "uk_UA"),
    ("Kyoko", "ja_JP"),
)


def usb_registry() -> str:
    """``ioreg -r -c IOUSBHostDevice -l``'s shape for the stand-in dongles plugged in now."""
    from pathlib import Path

    folder = os.environ.get("FAKE_RTL_PLUG")
    lines = []
    for n, serial in enumerate(s for s in os.environ.get("FAKE_RTL_SERIALS", "").split(",") if s):
        plug = ""
        if folder and Path(folder, serial).exists():
            plug = Path(folder, serial).read_text().strip()
        if plug == "missing":
            continue
        props = [
            '"idProduct" = 10296',
            '"idVendor" = 3034',
            '"USB Product Name" = "Blog V4"',
            f'"USB Serial Number" = "{serial}"',
        ]
        if plug == "busy":  # a made-up program: its pid is no process here
            props.append('"UsbExclusiveOwner" = "pid 99999, sdrpp"')
        lines += [
            f"+-o Blog V4@0{n + 1}100000  <class IOUSBHostDevice, id 0x10000{n:04x}, "
            "registered, matched, active, busy 0 (1 ms), retain 20>",
            "  | {",
            *(f"  |   {p}" for p in props),
            "  | }",
            "  | ",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    tool, args = argv[0], argv[1:]
    if tool == "ioreg":
        sys.stdout.write(usb_registry())
        return 0
    if tool == "say" and args[:2] == ["-v", "?"]:
        for name, locale in VOICES:
            print(f"{name:24}{locale}    # Hello.")
        return 0
    line: dict[str, object] = {"at": round(time.time(), 3), "tool": tool}
    if tool == "osascript":  # -e <script line> ... then the script's own arguments
        rest = list(args)
        while rest[:1] == ["-e"]:
            rest = rest[2:]
        line["args"] = rest  # title, body and the sound's name, if any
    elif tool == "say":  # say -v <voice>, the text on stdin
        line |= {"voice": args[1] if args[:1] == ["-v"] else None, "text": sys.stdin.read()}
    else:
        line["args"] = args
    log = os.environ.get("FAKE_MAC_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
