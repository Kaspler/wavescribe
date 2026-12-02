# SPDX-License-Identifier: Apache-2.0
"""A stand-in for ``rtl_test`` asked for no dongle in particular: lists the dongles named in
FAKE_RTL_SERIALS (comma separated) the way rtl_test does, opens none, and says none matched.
A dongle whose file in FAKE_RTL_PLUG says ``missing`` is unplugged, so it isn't listed.

FAKE_RTL_TEST_FAIL makes it fail as a broken install does: ``dyld`` (a library it needs is
missing), ``libusb`` (macOS keeps it from USB), ``hang`` (it never answers), ``silent`` (it ends
saying nothing), ``segv`` (it crashes at once, killed by SIGSEGV)."""

import os
import signal
import sys
import time

FAILS = {
    "dyld": (
        "dyld[4242]: Library not loaded: @rpath/librtlsdr.0.dylib\n"
        "  Referenced from: <0A1B2C3D-0000-4000-8000-00000000AB12> "
        "/Applications/Example.app/Contents/Resources/bin/rtl_test\n"
        "  Reason: tried: '/Applications/Example.app/Contents/Frameworks/librtlsdr.0.dylib' "
        "(no such file)\n",
        134,
    ),
    "libusb": (
        "libusb: error [darwin_init] could not create the USB notification port: "
        "LIBUSB_ERROR_ACCESS\nNo supported devices found.\n",
        1,
    ),
    "silent": ("", 0),
}


def _plug(folder: str, serial: str) -> str:
    try:
        with open(os.path.join(folder, serial)) as f:
            return f.read().strip()
    except OSError:
        return ""


def main() -> int:
    fail = os.environ.get("FAKE_RTL_TEST_FAIL", "")
    if fail == "hang":
        time.sleep(30)
        return 0
    if fail == "segv":
        os.kill(os.getpid(), signal.SIGSEGV)
    if fail in FAILS:
        said, code = FAILS[fail]
        sys.stderr.write(said)
        return code
    serials = [s for s in os.environ.get("FAKE_RTL_SERIALS", "").split(",") if s]
    if plugs := os.environ.get("FAKE_RTL_PLUG"):  # as tests/support/fakes/mac.py's USB registry
        serials = [s for s in serials if _plug(plugs, s) != "missing"]
    if not serials:
        print("No supported devices found.", file=sys.stderr)
        return 1
    print(f"Found {len(serials)} device(s):", file=sys.stderr)
    for i, serial in enumerate(serials):
        print(f"  {i}:  RTLSDRBlog, Blog V4, SN: {serial}", file=sys.stderr)
    print("\nNo matching devices found.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
