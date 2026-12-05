# SPDX-License-Identifier: Apache-2.0
"""A stand-in for ``rtl_sdr``: writes synthetic 8-bit IQ of FM stations to stdout.

Environment:
    FAKE_RTL_STATIONS  "offset_hz:tone_hz,..." relative to the tuned centre (default "300000:1000")
    FAKE_RTL_SPAWNS    a file that gets one line per start (to count processes)
    FAKE_RTL_MAX_BYTES exit after writing this many bytes (to test reconnects)
    FAKE_RTL_MISSING   if set, behave like a dongle that isn't plugged in
    FAKE_RTL_BUSY      if set, behave like a dongle another program holds
                       (either says what rtl_sdr says then: the dongles it finds on USB first)
    FAKE_RTL_SERIALS   "serial,...": the dongles on USB, as rtl_sdr lists them while it looks
                       for its own (those FAKE_RTL_PLUG doesn't say are unplugged); unset, it
                       lists only the one asked for, and one missing says no more than that
                       none matched
    FAKE_RTL_AUDIO     float32 16 kHz mono file: broadcast it once on the first station, then exit
    FAKE_RTL_THEN      what every start after the first does (needs FAKE_RTL_SPAWNS): "missing"
                       or "busy" as above, "stream" to write without FAKE_RTL_MAX_BYTES' limit
    FAKE_RTL_BURSTS    "offset_hz:period_s:on_s": a walkie-talkie keyed for the last on_s of every
                       period_s (narrowband FM, a 1 kHz tone at 2 kHz deviation), from each start
    FAKE_RTL_WORLD     a world (tests/fake_world.py), JSON or a JSON file: transmitters at absolute
                       frequencies, heard from wherever -f tunes; FAKE_RTL_STATIONS, _BURSTS and
                       _AUDIO are then not used
    FAKE_RTL_PACE      if set, a world comes no faster than a dongle's samples would
    FAKE_RTL_TUNERS    "serial=words,...": the tuner librtlsdr names when it opens that dongle,
                       as in "Found <words> tuner" ("Elonics E4000"; "-" for no such line);
                       others say "Found Rafael Micro R828D tuner", as an RTL-SDR Blog V4 does,
                       and then "RTL-SDR Blog V4 Detected" after an R828D, "RTL-SDR Blog V4 Lite
                       Detected" after an R820T (the upconverter, below 28.8 MHz),
                       unless FAKE_RTL_PLAIN names the serial ("a,b")
    FAKE_RTL_PLUG      a folder with a file per serial (-d) saying what that dongle does now,
                       checked at the start and at every block: "missing" (unplugged: it isn't
                       found, or the run ends as an unplugged dongle's does), "busy" (another
                       program has it), "stall" (it stays open and sends nothing)
    FAKE_RTL_CLIPS_ABOVE_DB  a receiver overloading: while -g is above this many dB, one sample
                       in CLIP_EVERY sits at the converter's limit (0.5 %: above the share a
                       receiver steps its gain down at, under the hard one, dsp/activity.py)
    FAKE_RTL_CLIP_BURSTS "on:of": with FAKE_RTL_CLIPS_ABOVE_DB, only the first ``on`` blocks of
                       every ``of`` clip ("3:4": three blocks in four), as a fading station does
"""

import argparse
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # tests.fake_world, as a script

BLOCK_S = 0.256  # offsets and tones are multiples of 1/BLOCK_S Hz, so the block loops seamlessly
CLIP_EVERY = 200  # FAKE_RTL_CLIPS_ABOVE_DB: one sample in this many at the converter's limit


def broadcast(audio16k: np.ndarray, offset: float, rate: int) -> bytes:
    """What a transmitter does: pre-emphasis, then FM at up to 75 kHz deviation, as 8-bit IQ."""
    from scipy.signal import lfilter, resample_poly

    x = np.concatenate([np.zeros(16_000), audio16k, np.zeros(32_000)])
    a = np.exp(-1 / (16_000 * 50e-6))
    x = lfilter([1, -a], [1 - a], x)  # inverse of the receiver's 50 µs de-emphasis
    x = resample_poly(x / np.max(np.abs(x)) * 0.9, rate // 16_000, 1)
    t = np.arange(len(x)) / rate
    phase = 2 * np.pi * offset * t + 2 * np.pi * 75e3 * np.cumsum(x) / rate
    rng = np.random.default_rng(0)
    iq_c = 0.2 * np.exp(1j * phase) + 0.01 * (
        rng.normal(size=len(x)) + 1j * rng.normal(size=len(x))
    )
    iq = np.empty(2 * len(x))
    iq[0::2], iq[1::2] = iq_c.real, iq_c.imag
    return np.clip(np.round(iq * 128 + 127.4), 0, 255).astype(np.uint8).tobytes()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-d")
    p.add_argument("-f", type=float)
    p.add_argument("-s", type=int, default=2_048_000)
    p.add_argument("-g", type=float)
    p.add_argument("-p", type=int)
    p.add_argument("-n", type=int)
    p.add_argument("out")
    args = p.parse_args()
    then = ""
    if spawns := os.environ.get("FAKE_RTL_SPAWNS"):
        with open(spawns, "a") as f:
            f.write(" ".join(sys.argv[1:]) + "\n")
        with open(spawns) as f:
            then = os.environ.get("FAKE_RTL_THEN", "") if len(f.readlines()) > 1 else ""
    plug = plugged(args.d)
    if plug == "stall":
        time.sleep(3600)  # killed by the reader long before
        return 0
    if os.environ.get("FAKE_RTL_MISSING") or then == "missing" or plug == "missing":
        listed = [s for s in on_usb(args.d) if s != args.d]
        if listed:
            search(listed, None)
        elif os.environ.get("FAKE_RTL_SERIALS"):
            print("No supported devices found.", file=sys.stderr)
            return 1
        print("No matching devices found.", file=sys.stderr)
        return 1
    if os.environ.get("FAKE_RTL_BUSY") or then == "busy" or plug == "busy":
        listed = on_usb(args.d)
        index = search(listed, args.d)
        print(
            f"Using device {index}: Generic RTL2832U OEM\nusb_claim_interface error -6\n"
            f"Failed to open rtlsdr device #{index}.",
            file=sys.stderr,
        )
        return 1
    index = search(on_usb(args.d), args.d)
    print(f"Using device {index}: Generic RTL2832U OEM", file=sys.stderr)
    tuners = dict(t.split("=", 1) for t in os.environ.get("FAKE_RTL_TUNERS", "").split(",") if t)
    tuner = tuners.get(args.d or "", "Rafael Micro R828D")
    if tuner != "-":
        print(f"Found {tuner} tuner", file=sys.stderr)
    plain = os.environ.get("FAKE_RTL_PLAIN", "").split(",")
    if tuner.endswith(("R828D", "R820T")) and (args.d or "") not in plain:
        # As librtlsdr says it: a V4 has an R828D, a V4 Lite an R820T.
        model = "V4" if tuner.endswith("R828D") else "V4 Lite"
        print(f"RTL-SDR Blog {model} Detected", file=sys.stderr)
    print(f"Tuned to {round(args.f)} Hz.", file=sys.stderr)

    limit = int(os.environ.get("FAKE_RTL_MAX_BYTES", "0")) or (2 * args.n if args.n else None)
    if then == "stream":
        limit = None
    if world := os.environ.get("FAKE_RTL_WORLD"):
        from tests.fake_world import World

        tuned = World.load(world).tune(args.f, args.s, args.d, args.p or 0)
        return write(lambda _k: tuned.u8(), limit, args.d, args.g)

    if audio := os.environ.get("FAKE_RTL_AUDIO"):
        offset = float(os.environ.get("FAKE_RTL_STATIONS", "300000:1000").split(":")[0])
        sys.stdout.buffer.write(broadcast(np.fromfile(audio, dtype=np.float32), offset, args.s))
        return 0

    n = round(args.s * BLOCK_S)
    t = np.arange(n) / args.s
    x = np.zeros(n, dtype=np.complex128)
    for spec in os.environ.get("FAKE_RTL_STATIONS", "300000:1000").split(","):
        offset, tone = (float(v) for v in spec.split(":"))
        x += 0.2 * np.exp(
            1j * (2 * np.pi * offset * t + 50e3 / tone * np.sin(2 * np.pi * tone * t))
        )
    rng = np.random.default_rng(0)
    x += 0.01 * (rng.normal(size=n) + 1j * rng.normal(size=n))
    blocks = [u8(x)]
    if bursts := os.environ.get("FAKE_RTL_BURSTS"):
        offset, period, on = (float(v) for v in bursts.split(":"))
        keyed = x + 0.1 * np.exp(1j * (2 * np.pi * offset * t + 2.0 * np.sin(2 * np.pi * 1e3 * t)))
        quiet = round((period - on) / BLOCK_S)  # first, so a receiver learns the quiet channel
        blocks = blocks * quiet + [u8(keyed)] * round(on / BLOCK_S)

    return write(lambda k: blocks[k % len(blocks)], limit, args.d, args.g)


def on_usb(asked: str | None) -> list[str]:
    """The dongles librtlsdr would find: FAKE_RTL_SERIALS' that aren't unplugged now, or else
    the one asked for."""
    serials = [s for s in os.environ.get("FAKE_RTL_SERIALS", "").split(",") if s]
    if not serials:
        return [asked] if asked else []
    return [s for s in serials if plugged(s) != "missing" or s == asked]


def search(listed: list[str], asked: str | None) -> int:
    """What rtl_sdr says as it looks for its dongle among those on USB (librtlsdr's
    ``verbose_device_search``), each time it starts; the place of the one asked for."""
    print(f"Found {len(listed)} device(s):", file=sys.stderr)
    for i, serial in enumerate(listed):
        print(f"  {i}:  RTLSDRBlog, Blog V4L, SN: {serial}", file=sys.stderr)
    print("", file=sys.stderr)
    return listed.index(asked) if asked in listed else 0


def plugged(serial: str | None) -> str:
    """What FAKE_RTL_PLUG says the dongle ``serial`` does now ("" when nothing is said)."""
    folder = os.environ.get("FAKE_RTL_PLUG")
    if not folder or not serial:
        return ""
    try:
        return Path(folder, serial).read_text().strip()
    except FileNotFoundError:
        return ""


def write(
    block: Callable[[int], bytes],
    limit: int | None,
    serial: str | None = None,
    gain_db: float | None = None,
) -> int:
    """Blocks to stdout until ``limit`` bytes (None: until the reader goes), or until
    FAKE_RTL_PLUG unplugs the dongle (1) or stalls it; clipped where the gain overloads it
    (FAKE_RTL_CLIPS_ABOVE_DB)."""
    above = os.environ.get("FAKE_RTL_CLIPS_ABOVE_DB")
    overloads = above is not None and gain_db is not None and gain_db > float(above)
    on, of = (int(v) for v in os.environ.get("FAKE_RTL_CLIP_BURSTS", "1:1").split(":"))
    written, k = 0, 0
    out = sys.stdout.buffer
    try:
        while limit is None or written < limit:
            plug = plugged(serial)
            if plug == "missing":  # as librtlsdr says it when the dongle goes
                print("cb transfer status: 5, canceling...", file=sys.stderr)
                return 1
            if plug == "stall":
                time.sleep(3600)
            data = block(k)
            if overloads and k % of < on:
                data = clipped(data)
            if limit is not None:
                data = data[: limit - written]
            out.write(data)
            out.flush()
            written, k = written + len(data), k + 1
    except BrokenPipeError:
        pass
    return 0


def clipped(data: bytes) -> bytes:
    """``data`` with one sample in CLIP_EVERY at the converter's top."""
    raw = np.frombuffer(data, dtype=np.uint8).copy()
    raw[::CLIP_EVERY] = 255
    return raw.tobytes()


def u8(x: np.ndarray) -> bytes:
    """Complex samples as rtl_sdr writes them: I and Q interleaved, 8 bits each, offset 127.4."""
    iq = np.empty(2 * len(x))
    iq[0::2], iq[1::2] = x.real, x.imag
    return np.clip(np.round(iq * 128 + 127.4), 0, 255).astype(np.uint8).tobytes()


if __name__ == "__main__":
    sys.exit(main())
