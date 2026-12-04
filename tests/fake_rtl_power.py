# SPDX-License-Identifier: Apache-2.0
"""A stand-in for ``rtl_power``: prints a synthetic sweep as its CSV, with the hops laid out
and the rows written the way rtl_power.c (librtlsdr 2.0) does it.

Environment:
    FAKE_POWER_SIGNALS  "mhz:width_khz:db,..." bumps above a -40 dB floor
    FAKE_RTL_WORLD      a world (tests/fake_world.py), JSON or a JSON file: its transmitters on
                        the air show too, each as wide as its kind and as far over the floor as
                        its level stands over the world's noise, or the dongle's own (its
                        ``receivers`` entry: a high one, as with no antenna, hears nothing; a
                        keyed one less, by the share of the time it is on, as rtl_power's
                        averaging gives it)
    FAKE_POWER_BUSY     if set, fail like a dongle another program holds
    FAKE_POWER_GONE     serials not on USB, comma separated ("*": none is): asked for one, it
                        fails as librtlsdr does when no dongle has the serial
    FAKE_POWER_STARTS   a file that gets one line per start: the arguments
    FAKE_POWER_PID      a file that gets the process id
    FAKE_POWER_HANG     if set, stall after setting up, as a wedged dongle does: print nothing
    FAKE_POWER_PLL      "startup", "sweep" or an LO in Hz, comma separated: the tuner's PLL
                        doesn't lock while it calibrates at start-up, on an unnamed hop, or for
                        that LO (an R820T's IF is 3.57 MHz): that hop shows a carrier that isn't
                        there
    FAKE_POWER_TIMING   "open_s,hop_s": take as long as rtl_power would. It opens the dongle,
                        then sweeps every hop again and again until the interval (-i, a whole
                        number of seconds, at least 1) has passed, and prints when a pass ends
    FAKE_RTL_TUNERS     "serial=words,...": the tuner librtlsdr names as it opens that dongle,
                        as the stand-in rtl_sdr does ("Found <words> tuner"; "-" for no such
                        line); others say "Found Rafael Micro R820T tuner". An Elonics E4000's
                        PLL doesn't lock on a hop outside what it tunes, and says so with the
                        hop's frequency, as librtlsdr does
    FAKE_RTL_V4         serials ("a,b") that are RTL-SDR Blog V4s: after an R828D (say so in
                        FAKE_RTL_TUNERS) it says "RTL-SDR Blog V4 Detected", after an R820T
                        "RTL-SDR Blog V4 Lite Detected", as librtlsdr does on every open
"""

import argparse
import math
import os
import sys
import time

if pid_file := os.environ.get("FAKE_POWER_PID"):  # first, before numpy loads: a busy machine
    with open(pid_file, "w") as f:  # can be slow to start, and a test reads it after a kill
        f.write(str(os.getpid()))

import numpy as np

MAX_RATE, MIN_RATE = 2_800_000, 1_000_000
E4000_MHZ = ((52, 1100), (1250, 2200))  # where an E4000 tunes (radio/bandplan.py's TUNERS)
WORLD_KHZ = {"wfm": 150.0, "nfm": 11.0, "am": 8.0, "line": 0.5}  # how wide each kind shows


def world_signals(
    text_or_path: str, t: float = 0.0, serial: str | None = None
) -> list[tuple[float, float, float]]:
    """A world's transmitters as bumps (Hz, width in Hz, dB over the floor), at world time
    ``t`` (a "wall" clock's own time), as dongle ``serial`` hears them over its own noise."""
    import json
    import time as clock
    from pathlib import Path

    text = text_or_path
    spec = json.loads(text if text.lstrip().startswith("{") else Path(text).read_text())
    if spec.get("clock", "start") == "wall":
        t = clock.time() - float(spec.get("epoch", 0))
    own = spec.get("receivers", {}).get(serial or "", {})
    noise = float(own.get("noise", spec.get("noise", 0.01)))
    out = []
    for tx in spec.get("transmitters", []):
        if t < float(tx.get("from_s", -math.inf)) or t >= float(tx.get("until_s", math.inf)):
            continue
        db = 20 * math.log10(float(tx.get("level", 0.2)) / noise)
        if "period_s" in tx:
            db += 10 * math.log10(max(float(tx.get("on_s", 0)), 1e-3) / float(tx["period_s"]))
        kind = tx.get("kind", "wfm")
        khz = float(tx.get("width_khz", 0)) if kind == "block" else WORLD_KHZ[kind]
        out.append((float(tx["mhz"]) * 1e6, khz * 1e3, db))
    return out


def layout(lo: int, hi: int, step: int, crop: float) -> tuple[int, int, int, int, int]:
    """rtl_power's ``frequency_range``: (hops, Hz each hop covers, sample rate, decimation,
    FFT length)."""
    for hops in range(1, 1500):
        seen = (hi - lo) // hops
        rate = int(seen / (1 - crop))
        if rate <= MAX_RATE:
            break
    down = 1
    if rate < MIN_RATE:
        hops, down = 1, MAX_RATE // rate
        rate *= down
    for e in range(1, 22):
        if rate / ((1 << e) * down) <= step:
            break
    return hops, seen, rate, down, 1 << e


def rows(
    lo: int,
    hi: int,
    step: int,
    signals: list[tuple[float, float, float]],
    *,
    crop: float = 0.2,
    dc_db: float = 15.0,
    floors: dict[int, float] | None = None,
    seed: int = 1,
    unlocked: tuple[int, ...] = (),
) -> list[str]:
    """One CSV line per hop, as ``csv_dbm`` writes them: the low and high columns rounded
    inwards, the bins of the uncropped middle (one more below the centre than above it), then
    the last bin again. ``dc_db`` lifts the bin at each hop's tuned centre; ``floors`` sets a
    hop's own noise level (hop index: dB); a hop tuned for an LO in ``unlocked`` (3.57 MHz
    above its centre) shows a carrier from wherever the tuner went instead."""
    hops, seen, rate, down, n = layout(lo, hi, step, crop)
    rng = np.random.default_rng(seed)
    out = []
    for k in range(hops):
        centre = lo + k * seen + seen // 2
        bw2 = int(rate * int(n * (1 - crop)) / (n * 2 * down))
        i1 = int(n * crop * 0.5)
        f = centre + rate / (n * down) * (np.arange(i1, n - i1) - n // 2)
        db = (floors or {}).get(k, -40.0) + rng.normal(0, 0.5, len(f))
        for c, w, level in signals:
            sigma = max(w / 2.355, rate / (n * down) / 2)
            db = np.maximum(db, -40 + level * np.exp(-0.5 * ((f - c) / sigma) ** 2))
        db[n // 2 - i1] += dc_db
        if any(abs(lo_hz - 3_570_000 - centre) < seen / 2 for lo_hz in unlocked):
            db[len(db) // 4] = -10.0
        vals = ", ".join(f"{v:.2f}" for v in [*db, db[-1]])
        out.append(
            f"2026-11-26, 12:00:00, {centre - bw2}, {centre + bw2}, "
            f"{rate / (n * down):.2f}, 100, {vals}"
        )
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-d")
    p.add_argument("-f", required=True)
    p.add_argument("-g")
    p.add_argument("-p", type=int)
    p.add_argument("-c")
    p.add_argument("-i")
    p.add_argument("-1", dest="once", action="store_true")
    p.add_argument("out", nargs="?")
    a = p.parse_args()
    if started := os.environ.get("FAKE_POWER_STARTS"):
        with open(started, "a") as f:
            f.write(" ".join(sys.argv[1:]) + "\n")
    gone = os.environ.get("FAKE_POWER_GONE", "").split(",")
    if "*" in gone or (a.d or "") in gone:
        print("No matching devices found.", file=sys.stderr)
        return 1
    if os.environ.get("FAKE_POWER_BUSY"):
        print("usb_claim_interface error -6\nFailed to open rtlsdr device #0.", file=sys.stderr)
        return 1
    tuners = dict(t.split("=", 1) for t in os.environ.get("FAKE_RTL_TUNERS", "").split(",") if t)
    tuner = tuners.get(a.d or "", "Rafael Micro R820T")
    if tuner != "-":
        print(f"Found {tuner} tuner", file=sys.stderr)
    if (a.d or "") in os.environ.get("FAKE_RTL_V4", "").split(",") and tuner.endswith(
        ("R828D", "R820T")
    ):
        lite = " Lite" if tuner.endswith("R820T") else ""
        print(f"RTL-SDR Blog V4{lite} Detected", file=sys.stderr)
    pll = list(filter(None, os.environ.get("FAKE_POWER_PLL", "").split(",")))
    if "startup" in pll:
        print("[R82XX] PLL not locked!", file=sys.stderr)
    print(f"Tuner gain set to {float(a.g or 0):.2f} dB.", file=sys.stderr, flush=True)
    lo, hi, step = (int(x) for x in a.f.split(":"))
    crop = float(a.c.rstrip("%")) / 100 if a.c else 0.0
    if tuner.endswith("E4000"):
        hops, seen = layout(lo, hi, step, crop)[:2]
        for k in range(hops):
            centre = lo + k * seen + seen // 2
            if not any(a_ * 1e6 <= centre <= b_ * 1e6 for a_, b_ in E4000_MHZ):
                print(f"[E4K] PLL not locked for {centre} Hz!", file=sys.stderr)
    for item in pll:
        if item == "sweep":
            print("[R82XX] PLL not locked!", file=sys.stderr)
        elif item.isdigit():
            print(f"[R82XX] No valid PLL values for {item} Hz!", file=sys.stderr)
    if os.environ.get("FAKE_POWER_HANG"):
        time.sleep(3600)
    if timing := os.environ.get("FAKE_POWER_TIMING"):
        open_s, hop_s = (float(x) for x in timing.split(","))
        hops = layout(lo, hi, step, crop)[0]
        interval = max(1, round(float(a.i or 1)))
        time.sleep(open_s + max(1, math.ceil(interval / (hops * hop_s))) * hops * hop_s)
    sigs = []
    for item in filter(None, os.environ.get("FAKE_POWER_SIGNALS", "").split(",")):
        mhz, khz, db = (float(x) for x in item.split(":"))
        sigs.append((mhz * 1e6, khz * 1e3, db))
    if world := os.environ.get("FAKE_RTL_WORLD"):
        sigs += world_signals(world, serial=a.d)
    los = tuple(int(x) for x in pll if x.isdigit())
    print("\n".join(rows(lo, hi, step, sigs, crop=crop, unlocked=los)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
