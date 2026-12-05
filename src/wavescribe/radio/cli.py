# SPDX-License-Identifier: Apache-2.0
"""``wavescribe radio``: band plans, scans, what was heard, live RDS, and tuning a frequency."""

from __future__ import annotations

import argparse
import dataclasses
import math
import sys
import time
from collections.abc import Callable
from typing import Any, NamedTuple
from urllib.parse import quote

from wavescribe.home import DATA_DIR, given_path, holds
from wavescribe.invocation import typed
from wavescribe.radio.bandplan import (
    AUTO,
    HEAR_OPEN_DB,
    REGIONS,
    Tuner,
    assumed_words,
    default_region,
    mhz_text,
    region_band,
    region_bands,
)
from wavescribe.radio.moment_cli import add_parser as add_moment
from wavescribe.radio.words import joined, masked_serial, receiver_name
from wavescribe.ready import tool_missing


def _region(args: argparse.Namespace, config: Any = None) -> str:
    return args.region or (config.radio_region if config is not None else None) or AUTO


def listen_policy(
    freq_hz: float,
    mode: str,
    region: str | None,
    acknowledge: bool,
    where: str,
    width_hz: float | None = None,
) -> tuple[str, str | None]:
    """``config.radio_policy`` for a command run here: refused, it quotes the one sentence
    ``--acknowledge`` says (radio/confirmations.py); given, ``--acknowledge`` is kept for the
    kind, as the page keeps it, by "cli", so it isn't asked again."""
    from wavescribe.config import ConfigError, radio_policy
    from wavescribe.radio import confirmations

    try:
        privacy, band = radio_policy(
            freq_hz, mode, region, acknowledge, where, width_hz, "Pass --acknowledge to confirm"
        )
    except ConfigError as e:
        if e.code != "acknowledge":
            raise
        said = confirmations.says(str(e.extra.get("kind")), "listen")
        raise ConfigError(f'{e}. Passing --acknowledge says: "{said}"', e.code, **e.extra) from None
    if acknowledge and not confirmations.confirmed(privacy, "listen"):
        from wavescribe.settings import Settings

        confirmations.record(Settings().update, privacy, "listen", "cli")
    return privacy, band


def _config(args: argparse.Namespace) -> Any:
    from wavescribe.config import ConfigError, read_stations
    from wavescribe.settings import Settings, effective_config

    try:
        base = read_stations(args.config)  # none in a new home; the page's are laid over it
    except ConfigError:
        return None
    from wavescribe.radio.policies import Policies
    from wavescribe.settings import apply_radio_policies

    data = Settings().data
    try:
        config, _ = effective_config(base, data)
    except Exception:  # noqa: BLE001 - page settings that can't be applied leave the files' config
        config = base
    apply_radio_policies(base, data, Policies())
    return config


class Receiver(NamedTuple):
    serial: str
    gain_db: float
    ppm: int
    name: str  # how output names it: "receiver A", never by its serial (people paste output)
    id: str = ""  # its id in the config; "" for a dongle no receiver uses
    hf_gain_db: float | None = None  # its gain below 30 MHz, as given there


def read_tuner(serial: str, receiver_id: str = "") -> Tuner:
    """``scan.read_tuner`` for receiver ``receiver_id`` (``""``: a dongle no receiver uses),
    never opening one the person set aside for another program."""
    from wavescribe.radio import scan
    from wavescribe.settings import Settings, set_aside_receivers

    saved = Settings().get("device_overrides") or {}
    aside = bool(receiver_id) and receiver_id in set_aside_receivers(saved)
    return scan.read_tuner(serial, aside)


def _gain(args: argparse.Namespace, rx: Receiver, start: float, stop: float) -> float:
    """The gain a sweep of ``start`` to ``stop`` runs at: ``--gain`` as given, else the
    receiver's own, capped through its upconverter (``bandplan.gain_at``)."""
    from wavescribe.radio.bandplan import gain_at, switch_of

    if args.gain is not None:
        return float(args.gain)
    return gain_at(rx.gain_db, start, stop, rx.hf_gain_db, switch_of(rx.serial))[0]


# Where a receiver's gain is capped by the band's (``bandplan.gain_at``), in the --gain help.
UPCONVERTED = "through an upconverter, below 28.8 MHz,"


def gain_db(text: str) -> float:
    """An argparse type: a tuner gain in dB, above 0. 0 would be rtl_sdr's automatic gain to
    one command and a manual 0 dB to another, and a receiver here never runs automatic."""
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be above 0 dB, e.g. 30")
    return value


def resolve_receiver(name: str, config: Any) -> Receiver:
    """A receiver by its id in the config (``a``) or by serial."""
    if config is not None:
        for d in config.devices:
            if name in (d.id, d.serial):
                return Receiver(
                    d.serial,
                    d.gain_db,
                    d.ppm,
                    f"receiver {receiver_name(d.id)}",
                    d.id,
                    d.hf_gain_db,
                )
    from wavescribe.sources.sdr import list_dongles

    serials = [d["serial"] for d in list_dongles()]
    if name in serials:
        return Receiver(name, 30.0, 0, f"the dongle {masked_serial(name)}")
    known = ", ".join([d.id for d in config.devices] if config else []) or "none in the config"
    plugged = ", ".join(masked_serial(s) for s in serials) or "none"
    where = f"; Radio → My setup and `{typed('doctor')}` show their serials" if serials else ""
    raise ValueError(f"no receiver {name!r} (configured: {known}; plugged in: {plugged}{where})")


def holder(rx: Receiver) -> dict[str, Any] | None:
    """What holds ``rx``'s dongle, from macOS's USB registry without opening it
    (radio/holders.py); None when nothing does, and wherever that can't be told."""
    from wavescribe.radio import holders

    return holders.held_elsewhere().get(rx.serial)


def unplugged(rx: Receiver) -> Exception:
    """``rx`` isn't on USB (or was pulled out as it swept), in words to act on."""
    from wavescribe.radio.scan import ScanError

    return ScanError(f"{rx.name} isn't plugged in: plug it in, then run this again")


def busy(rx: Receiver, on_the_page: str | None, held: dict[str, Any] | None = None) -> Exception:
    """Why ``rx`` can't be opened, in words to act on. It names what holds the dongle when the
    USB registry says (``held``, else read now), and nothing when that can't be known for sure:
    another serve on this machine may hold another dongle. The holder is most often
    Wavescribe's own server, which a scan from the page pauses for as long as it takes
    (``on_the_page`` says where; None where the page can't do it)."""
    from wavescribe.radio.scan import ScanError

    held = held or holder(rx)
    if held is None:
        serve = "; if it is serve, " + (
            f"do it from the page instead: {on_the_page}" if on_the_page else "stop it"
        )
        return ScanError(
            f"{rx.name} is busy: another program has it open (Wavescribe's "
            "serve, an SDR program, or another rtl_ tool). Close it, or use another "
            f"receiver{serve}"
        )
    if held.get("serve"):
        instead = (
            f"Do it from the page instead: {on_the_page}. Or stop serve"
            if on_the_page
            else ("Stop serve")
        )
        return ScanError(
            f"{rx.name} is busy: Wavescribe itself has it open (serve, "
            f"process {held['wavescribe_pid']}). {instead}, or use another "
            "receiver"
        )
    if held.get("other_wavescribe"):
        return ScanError(
            f"{rx.name} is busy: another Wavescribe command has it open (process "
            f"{held['wavescribe_pid']}). Wait for it to end or stop it, or use "
            "another receiver"
        )
    return ScanError(
        f"{rx.name} is busy: {held['program']} (process {held['pid']}) has it open. "
        "Close it, or use another receiver"
    )


def cmd_bands(args: argparse.Namespace) -> int:
    config = _config(args)
    region = _region(args, config)
    reaches = {d.id: read_tuner(d.serial, d.id) for d in getattr(config, "devices", ())}
    if region == AUTO:
        print(
            f"# band plan for region {default_region()}, {assumed_words()}; until a region "
            "is set, each frequency takes the strictest class any region gives it"
        )
        print(f"# set one with --region ({', '.join(REGIONS)}) or [radio] region")
    else:
        print(f"# band plan for region {region} (change with --region: {', '.join(REGIONS)})")
    for b in region_bands(region):
        chans = f", {len(b.channels)} channels" if b.channels else ""
        step = f", {b.step_hz / 1e3:g} kHz raster" if b.step_hz else ""
        how = b.mode or "digital: no decoder"
        out = "" if b.to_dict(reaches)["tunable"] else " (outside what the receivers reach)"
        print(
            f"{b.id:18} {b.start_hz / 1e6:9.4f}-{b.stop_hz / 1e6:<9.4f} {how:15} "
            f"{b.privacy:9} {b.name}{step}{chans}{out}"
        )
    return 0


def _parse_range(spec: str, region: str, tuner: Tuner | None = None) -> tuple[int, int, str]:
    from wavescribe.radio.scan import SWEEP_LIMITS_HZ, band_sweep

    if spec in ("all", "everything"):  # from 24 MHz up: shortwave is scanned by its bands
        lo, hi = SWEEP_LIMITS_HZ
        if tuner is not None:
            lo, hi = max(lo, tuner.span[0]), min(hi, tuner.span[1])
        return lo, hi, f"{mhz_text(lo / 1e6)} to {mhz_text(hi / 1e6)} MHz"
    if ":" in spec:  # labelled as the page labels it, since the page shows saved scans too
        lo, hi = (float(x) for x in spec.split(":", 1))
        return round(lo * 1e6), round(hi * 1e6), f"{mhz_text(lo)} to {mhz_text(hi)} MHz"
    lo_hz, hi_hz = band_sweep(spec, region, tuner)  # its edge channels whole
    band = region_band(spec, region)
    return lo_hz, hi_hz, band.name if band is not None else spec


FIND = "Radio → Look around, which uses the receivers that write no station"


def cmd_scan(args: argparse.Namespace) -> int:
    from wavescribe.radio.catalog import Catalog, keeps_private
    from wavescribe.radio.scan import Busy, Progress, Unplugged, fit_range, scan

    config = _config(args)
    region = _region(args, config)
    rx = resolve_receiver(args.receiver, config)
    serial, ppm = rx.serial, rx.ppm
    if args.ppm is not None:
        ppm = args.ppm
    own = read_tuner(serial, rx.id)  # medium wave and shortwave too, with an upconverter
    start, stop, what = _parse_range(args.range, region, own)
    start, stop, cut = fit_range(start, stop, own)  # a range partly out of reach is said
    gain = _gain(args, rx, start, stop)
    if cut:
        print(f"# {cut}", file=sys.stderr)
    print(f"# scanning {what} on {rx.name} at {gain:g} dB gain, region {region}", file=sys.stderr)
    t0 = time.time()
    last = [""]

    def progress(p: Progress) -> None:
        line = f"\r  {p.phase} {p.done}/{p.total}   "
        if line != last[0] and sys.stderr.isatty():
            sys.stderr.write(line)
            sys.stderr.flush()
            last[0] = line

    catalog = Catalog()
    _old_spurs(catalog, rx, args.receiver)
    try:
        sw, signals = scan(
            serial,
            start,
            stop,
            region,
            gain_db=gain,
            ppm=ppm,
            rds=not args.no_rds,
            rds_seconds=args.rds_seconds,
            min_snr_db=args.min_snr,
            watch_s=args.watch * 60,
            spurs=catalog.spurs(serial),
            on_progress=progress,
        )
    except Busy:
        raise busy(rx, FIND) from None
    except Unplugged:
        raise unplugged(rx) from None
    if sys.stderr.isatty():
        sys.stderr.write("\r" + " " * 40 + "\r")
    device = next((d.id for d in config.devices if d.serial == serial), None) if config else None
    catalog.record(
        signals,
        serial=serial,
        start_hz=start,
        stop_hz=stop,
        sweep=sw,
        device=device,
        what=what,
        region=region,
    )
    _warn(sw)
    if not keeps_private() and any(s.privacy == "private" and not s.spur for s in signals):
        print(
            "# private radio (walkie-talkies, anything unlisted) is shown here and not kept; "
            "what is kept of it is set under Settings → Storage and privacy",
            file=sys.stderr,
        )
    print(f"# {_found(signals, time.time() - t0)}; kept in data/radio/heard.json", file=sys.stderr)
    for s in signals:
        print(_signal_line(s.to_dict()))
    return 0


def _found(signals: list[Any], took_s: float) -> str:
    """How many signals a scan found, with lines marked as a receiver's own (another
    receiver's clock, this one's spurs) counted apart: they are listed, but aren't signals."""
    clocks = sum(1 for s in signals if s.clock_hz)
    spurs = sum(1 for s in signals if s.spur and not s.clock_hz)
    real = len(signals) - clocks - spurs
    said = f"{real} signal{'' if real == 1 else 's'} in {took_s:.0f} s"
    apart = []
    if clocks:
        apart.append(
            f"{clocks} line{' that is' if clocks == 1 else 's that are'} probably "
            "another receiver's clock"
        )
    if spurs:
        apart.append(f"{spurs} of the receiver's own spurs")
    return said + (f", and {' and '.join(apart)}" if apart else "")


def _warn(sw: Any) -> None:
    """What may be wrong with a sweep (the tuner didn't lock, a range had no reading)."""
    for w in getattr(sw, "warnings", None) or []:
        print(f"# warning: {w}", file=sys.stderr)


def _old_spurs(catalog: Any, rx: Receiver, receiver: str) -> None:
    """Spurs learnt by an earlier version, at about 87 kHz bins, miss narrow lines."""
    info = catalog.spur_info().get(rx.serial)
    if info and info.get("count") and not info.get("bin_hz"):
        print(
            f"# {rx.name}'s spurs were learnt by an earlier version, which missed narrow "
            f"ones: learn them again with `{typed(f'radio spurs {receiver} --learn')}`",
            file=sys.stderr,
        )


def _signal_line(s: dict[str, Any]) -> str:
    rds = s.get("rds") or {}
    name = s.get("user_name") or rds.get("ps") or ""
    extra = []
    if rds.get("pty_name") and rds.get("pty"):
        extra.append(rds["pty_name"])
    if rds.get("rt"):
        extra.append(f"“{rds['rt']}”")
    if s.get("clock_hz"):
        extra.append("probably another receiver's clock, not a transmission")
    elif s.get("spur"):
        extra.append("probably the receiver's own spur")
    if (s.get("passes") or 1) > 1:
        extra.append(f"heard in {s.get('seen', 1)} of {s['passes']} sweeps")
    how = s.get("mode") or "—"
    line = (
        f"{s['mhz']:10.5f} MHz  {s.get('snr_db', 0):5.1f} dB  {how:4} "
        f"{s.get('privacy', ''):9} {name:10} {s.get('label') or 'unlisted'}"
    )
    return line + (f"  · {' · '.join(extra)}" if extra else "")


LEARN = "Radio → My setup, Learn them once under the receiver's own signals"


def cmd_spurs(args: argparse.Namespace) -> int:
    from wavescribe.radio.catalog import Catalog
    from wavescribe.radio.scan import (
        Busy,
        Progress,
        Unplugged,
        fit_range,
        learn_spurs,
    )

    config = _config(args)
    rx = resolve_receiver(args.receiver, config)
    serial, ppm = rx.serial, rx.ppm
    if args.ppm is not None:
        ppm = args.ppm
    catalog = Catalog()
    if args.forget:
        catalog.forget_spurs(serial)
        print(f"Forgot {rx.name}'s spurs.")
        return 0
    if not args.learn:
        freqs = catalog.spurs(serial)
        if not freqs:
            print(
                f"No spurs learnt for {rx.name}. Disconnect its antenna, then run "
                f"`{typed(f'radio spurs {args.receiver} --learn')}`."
            )
        else:
            _old_spurs(catalog, rx, args.receiver)
        for f in freqs:
            print(f"{f / 1e6:10.5f} MHz")
        return 0
    own = read_tuner(serial, rx.id)  # medium wave and shortwave too, with an upconverter
    start, stop, what = _parse_range(args.range, _region(args, config), own)
    start, stop, cut = fit_range(start, stop, own)
    gain = _gain(args, rx, start, stop)
    if cut:
        print(f"# {cut}", file=sys.stderr)
    print(
        f"# learning {rx.name}'s own signals over {what}: is its antenna disconnected?",
        file=sys.stderr,
    )

    def progress(p: Progress) -> None:
        if sys.stderr.isatty():
            sys.stderr.write(f"\r  sweep {p.done}/{p.total}   ")
            sys.stderr.flush()

    try:
        sw, freqs = learn_spurs(serial, start, stop, gain_db=gain, ppm=ppm, on_progress=progress)
    except Busy:
        raise busy(rx, LEARN) from None
    except Unplugged:
        raise unplugged(rx) from None
    if sys.stderr.isatty():
        sys.stderr.write("\r" + " " * 30 + "\r")
    _warn(sw)
    catalog.save_spurs(serial, freqs, start, stop)
    print(f"# {len(freqs)} spurs kept; scans with {rx.name} will flag them", file=sys.stderr)
    for f in freqs:
        print(f"{f / 1e6:10.5f} MHz")
    return 0


def cmd_heard(args: argparse.Namespace) -> int:
    from wavescribe.radio.catalog import Catalog

    entries = Catalog().entries()
    if not entries:
        where = sys.stderr if args.json else sys.stdout  # with --json, stdout is JSON only
        config = _config(args)
        ids = [d.id for d in config.devices] if config is not None else []
        if ids:
            print(
                f"Nothing heard yet: scan first, e.g. `{typed(f'radio scan {ids[0]} fm')}`.",
                file=where,
            )
        else:
            print(
                f"Nothing heard yet: scan first, e.g. `{typed('radio scan <receiver> fm')}`, "
                "where <receiver> is a dongle's serial (Radio → My setup) or the "
                "id of a [[device]] in the stations file.",
                file=where,
            )
        return 0
    if args.json:
        from wavescribe.events import to_json

        config = _config(args)
        ids = {d.serial: d.id for d in config.devices} if config is not None else {}
        for e in entries:
            print(to_json(shareable(e, ids)))
        return 0
    for e in entries:
        ago = (time.time() - e["last_heard"]) / 3600
        mark = "  (not heard in the last scan)" if e.get("missing") else ""
        print(_signal_line(e) + f"  · last heard {ago:.1f} h ago{mark}")
    return 0


def shareable(entry: dict[str, Any], ids: dict[str, str]) -> dict[str, Any]:
    """A heard entry for output: the receiver that heard it by its id from the config (by a
    masked serial when no receiver uses that dongle any more), and no serial."""
    out = {k: v for k, v in entry.items() if k != "serial"}
    serial = entry.get("serial")
    if serial and not out.get("device"):
        out["device"] = ids.get(serial) or masked_serial(serial)
    return out


def cmd_rds(args: argparse.Namespace) -> int:
    import shutil

    import numpy as np

    from wavescribe.dsp import OFF_CENTRE_HZ
    from wavescribe.dsp.rds import RdsDecoder
    from wavescribe.dsp.wfm import WfmDemodulator, iq_from_u8
    from wavescribe.radio.scan import ScanError
    from wavescribe.sources.sdr import Capture, claimed, device_arg, ppm_args

    config = _config(args)
    rx = resolve_receiver(args.receiver, config)
    serial, ppm = rx.serial, rx.ppm
    if args.ppm is not None:
        ppm = args.ppm
    rate, freq = 2_400_000, round(args.mhz * 1e6)
    centre = freq - OFF_CENTRE_HZ["wfm"]
    gain = _gain(args, rx, centre - rate / 2, centre + rate / 2)  # as every command's
    if shutil.which("rtl_sdr") is None:
        raise ScanError(tool_missing("rtl_sdr"))
    from wavescribe import terms

    if (refusal := terms.terms_needed("receiver")) is not None:
        raise ScanError(str(refusal))
    # What rtl_sdr says is the only account of a dongle that gave nothing.
    with Capture(
        [
            "rtl_sdr",
            "-d",
            device_arg(serial),
            "-f",
            str(centre),
            "-s",
            str(rate),
            "-g",
            f"{gain:g}",
            *ppm_args(ppm),
            "-n",
            str(int(args.seconds * rate)),
            "-",
        ]
    ) as cap:
        demod, dec = WfmDemodulator(rate, freq - centre), RdsDecoder()
        shown = None
        buf, got = bytearray(), 0
        while True:
            data = cap.read(5)
            if not data:
                break
            buf += data
            got += len(data)
            while len(buf) >= rate // 2:
                dec(demod.mpx(iq_from_u8(np.frombuffer(bytes(buf[: rate // 2]), np.uint8))))
                del buf[: rate // 2]
            now = dec.info.to_dict()
            tags = now["rt_plus"]
            song = " — ".join(t for t in (tags.get("item.title"), tags.get("item.artist")) if t)
            key = (now["pi"], now["ps"], now["ptyn"], now["rt"], song, now["ta"])
            if key != shown and (now["pi"] or now["ps"]):
                shown = key
                print(
                    f"{time.strftime('%H:%M:%S')}  PI {now['pi'] or '—'}  "
                    f"{now['ps'] or '(name not yet)':10} {now['ptyn'] or now['pty_name'] or ''}"
                    f"{'  TA' if now['ta'] else ''}  {now['rt'] or ''}"
                    f"{f'  [{song}]' if song else ''}",
                    flush=True,
                )
    if not got:
        text = cap.text
        if claimed(text):
            raise busy(rx, "Radio shows its RDS when you hear it")
        raise ScanError(f"rtl_sdr gave no samples: {text[-300:] or 'and no reason'}")
    info = dec.info
    out = info.to_dict()
    clock = f"{out['ct']} ({out['ct_offset_min']:+d} min)" if out["ct"] else "none sent"
    print(
        f"# {info.groups} groups, {info.bad_blocks} bad blocks, {info.corrected} corrected; "
        f"other frequencies: {', '.join(f'{f:g}' for f in sorted(info.af)) or 'none sent'}; "
        f"country code: {out['ecc'] or 'none sent'}; its clock: {clock}",
        file=sys.stderr,
    )
    return 0


EVENTS_HOURS = 168.0  # a week, as far back as the Radio page looks


def _hours_arg(text: str) -> float:
    try:
        return events_hours(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def events_hours(text: str) -> float:
    hours = float(text)
    if not 0 < hours <= EVENTS_HOURS:
        raise ValueError(f"--hours: more than 0 and at most {EVENTS_HOURS:g} (a week)")
    return hours


def cmd_events(args: argparse.Namespace) -> int:
    """What happened on the radio (radio/history.py), from what this machine's store keeps: as
    ``GET /api/v1/radio/events`` gives it, without what a running serve holds in memory
    only (private radio, unless you keep it). Digital services: never."""
    from wavescribe.radio.history import History
    from wavescribe.retention import stored
    from wavescribe.settings import Settings
    from wavescribe.store import Store

    config = _config(args)  # your policies: how long each kind of radio is kept
    out = sys.stderr if args.json else sys.stdout  # with --json, stdout is JSON only
    path = DATA_DIR / "wavescribe.db"
    if not path.exists():
        print("Nothing kept yet: what happens on the radio is written while serve runs.", file=out)
        return 0
    store = Store(path)
    try:
        # the page's text days, "keep" (0 in the store) for no age limit
        days = stored(Settings().data.get("retention")).get("text_days")
        if days is not None:
            store.set_retention(text_days=days)
        until = time.time()
        view = History(store, _region(args, config)).view(until - args.hours * 3600, until)
    finally:
        store.close()
    rows = [e for b in view["bands"] for e in b["events"]]
    rows = sorted([*rows, *view["receivers"], *view["elsewhere"]], key=lambda e: e["t_start"])
    if args.json:
        from wavescribe.events import to_json

        for e in rows:
            print(to_json(e))
        return 0
    if not rows:
        print(f"Nothing noted in the last {args.hours:g} hours.", file=out)
    for b in view["bands"]:
        counts = ", ".join(f"{k} {n}" for k, n in sorted(b["counts"].items()))
        print(
            f"{b['band']} ({mhz_text(b['lo_hz'] / 1e6)} to {mhz_text(b['hi_hz'] / 1e6)} MHz): "
            f"{counts}"
        )
        for e in b["events"]:
            print("  " + _event_line(e))
    for title, listed in (("receivers", view["receivers"]), ("elsewhere", view["elsewhere"])):
        if listed:
            print(title)
            for e in listed:
                print("  " + _event_line(e))
    if view["memory_only"]:
        from wavescribe.radio import kinds
        from wavescribe.radio.words import joined

        names = joined([kinds.name(k) for k in view["memory_only"]])
        print(
            f"Not here: what was seen on {names} isn't kept; the Radio page shows it only while "
            "serve runs.",
            file=sys.stderr,
        )
    return 0


def _event_line(e: dict[str, Any]) -> str:
    def clock(t: float) -> str:
        return time.strftime("%m-%d %H:%M", time.localtime(t))

    when = clock(e["t_start"])
    if e["t_end"] - e["t_start"] >= 60:
        when += " to " + clock(e["t_end"])[6:]
    where = f"{mhz_text(e['freq_hz'] / 1e6)} MHz" if e.get("freq_hz") else ""
    rx = f"receiver {receiver_name(e['receiver'])}" if e.get("receiver") else ""
    who = e.get("station") or rx
    times = f"{e['count']} times" if e.get("count", 1) > 1 else ""
    to = f"to {e['gain_db']:g} dB" if e.get("gain_db") is not None else ""  # gain_lowered
    return "  ".join(x for x in (f"{when:<20}", f"{e['kind']:<9}", where, who, to, times) if x)


@holds("radio tune")
def cmd_tune(args: argparse.Namespace) -> int:
    """Listen to and transcribe one frequency: the listen pipeline on a station made here."""
    from wavescribe.cli import cmd_listen
    from wavescribe.config import Station, parse_sdr_source
    from wavescribe.radio.bandplan import given_gain

    config = _config(args)
    region = _region(args, config)
    rx = resolve_receiver(args.receiver, config)
    serial, gain, ppm = rx.serial, rx.gain_db, rx.ppm
    read_tuner(serial, rx.id)  # where it isn't known yet, so 7.2 MHz is judged by what it is
    if args.ppm is not None:
        ppm = args.ppm
    mode = args.mode
    if mode is None:
        from wavescribe.radio.bandplan import lookup

        band = lookup(args.mhz * 1e6, region)
        mode = band.mode if band and band.mode else "nfm"
    q = f"ppm={ppm}&mode={mode}"
    q += "&ack=1" if args.acknowledge else ""
    if args.squelch is not None:
        q += f"&squelch={args.squelch:g}"
    # The gain given there: --gain, else the receiver's for where it tunes (below 30 MHz
    # only one given there; none takes the band's, ``bandplan.gain_at``).
    window = parse_sdr_source(f"sdr:{serial}/{mhz_text(args.mhz)}?{q}", region).device
    own = dataclasses.replace(window, gain_db=gain, hf_gain_db=rx.hf_gain_db)
    given = args.gain if args.gain is not None else given_gain(own)
    gain_q = f"gain={given:g}&" if given is not None else ""
    spec = f"sdr:{serial}/{mhz_text(args.mhz)}?{gain_q}{q}"
    tuning = parse_sdr_source(spec, region)
    if args.gain is None:  # its own, under the band's below 30 MHz: never the spec's default
        tuning = dataclasses.replace(
            tuning, device=dataclasses.replace(tuning.device, gain_db=gain)
        )
    privacy, band_id = listen_policy(tuning.freq_hz, mode, region, args.acknowledge, spec)
    defaults = dict(config.defaults) if config is not None else {}
    station = Station(
        id="tuned",
        name=f"{mhz_text(args.mhz)} MHz",
        language=args.language,
        translate_to=tuple(args.translate or defaults.get("translate_to", ())),
        alert_languages=tuple(defaults.get("alert_languages", ())),
        sdr=tuning,
        mhz=(args.mhz,),
        privacy=privacy,
        band=band_id,
    )
    from wavescribe.radio import kinds
    from wavescribe.radio.bandplan import words_days

    days = words_days(privacy)
    if days == 0:
        args.no_store = True
    print(
        f"# {mhz_text(args.mhz)} MHz {mode} on {rx.name}: {kinds.label(privacy)}"
        + (
            ""
            if days is None
            else " (live only, nothing stored)"
            if days == 0
            else f" (text kept {days:g} days, no audio)"
        ),
        file=sys.stderr,
    )
    from wavescribe.radio.bandplan import AUTO_NOTE, AUTO_NOTE_BELOW_HZ

    if args.language == "auto" and tuning.freq_hz < AUTO_NOTE_BELOW_HZ:
        print(f"# {AUTO_NOTE}", file=sys.stderr)
    args.stations, args.source, args.tuned_stations = ["tuned"], spec, [station]
    args.realtime = False
    return cmd_listen(args)


# What setting a receiver aside ended there (``admin.set_aside``'s ``stopped``), in words.
ENDED = {
    "station": "its stations",
    "watch": "a band watch",
    "look": "a look around",
    "hear": "Hear it",
    "live": "the hand tuner",
    "monitor": "the spectrum monitor",
    "scan": "a scan",
}


def _set_aside(args: argparse.Namespace, client: Any) -> int:
    from urllib.parse import quote

    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    rid = args.receiver.strip().lower()
    answer = ask(
        client,
        "POST",
        f"/api/v1/receivers/{quote(rid, safe='')}/set-aside",
        {"on": not args.off},
    )
    if args.json:
        print(to_json(answer))
        return 0
    name = rid.upper()  # as the page names it: Receiver A
    if args.off:
        print(f"Receiver {name} is Wavescribe's again: its stations come back to it.")
        return 0
    print(
        f"Receiver {name} is set aside: Wavescribe let it go and won't open it until you use "
        f"it again (`{typed('radio set-aside')} {rid} --off`)."
    )
    ended = [ENDED.get(x, x) for x in answer.get("stopped") or []]
    if ended:
        print(
            f"Ended there: {', '.join(ended)}. Another receiver writes its stations where one "
            "hears them; the rest wait."
        )
    return 0


def cmd_set_aside(args: argparse.Namespace) -> int:
    """Set a receiver aside for another program, or use it again, in the Wavescribe running in
    this home (``POST /api/v1/receivers/<id>/set-aside``, as the page does)."""
    from wavescribe.agent.home_cli import run

    return run(_set_aside, args)


def _plan_line(row: dict[str, Any], finds: dict[str, dict[str, Any]]) -> str:
    f = finds.get(row["find"], {})
    said = f"{mhz_text(f['mhz'])} MHz" if f.get("mhz") else row["find"]
    if f.get("name"):
        said += f" {f['name']}"
    return f"  {said}: {row['words']}"


def _plan(args: argparse.Namespace, client: Any) -> int:
    from urllib.parse import urlencode

    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    if args.add:
        languages = {}
        for pair in args.language or ():
            fid, _, tag = pair.partition("=")
            if not fid or not tag:
                print(
                    f"wavescribe: --language takes FIND=LANGUAGE (e.g. 98000000=fr-FR), not "
                    f"{pair!r}",
                    file=sys.stderr,
                )
                return 2
            languages[fid] = tag
        for kind in dict.fromkeys(args.acknowledge or ()):  # each its own call, kept as "cli"
            _confirm_listening(ask, client, kind)
        body = {"finds": [x for x in args.add.split(",") if x], "languages": languages}
        kept = ask(client, "POST", "/api/v1/radio/plan", body)
        if args.json:
            print(to_json(kept))
            return 0
        print(kept["words"])
        later = [
            r for r in kept["started"] if r.get("state") != "running" or r.get("station_reason")
        ]
        for row in (*kept["moved"], *later, *kept["waiting"]):
            print(f"  {row['words']}")
        for row in kept["refused"]:
            print(f"  {row['name']}: {row['error']}")
        return 0 if kept["started"] or kept["waiting"] else 1
    query = {k: v for k, v in (("all", "1" if args.all else ""), ("finds", args.finds)) if v}
    v = ask(client, "GET", "/api/v1/radio/plan" + (f"?{urlencode(query)}" if query else ""))
    if args.json:
        print(to_json(v))
        return 0
    finds = {f["id"]: f for f in v["found"]["finds"]}
    p = v["plan"]
    print(v["found"]["words"])
    for f in v["found"]["finds"]:
        if f.get("listen_first") and f.get("note"):
            print(f"  {f['note']}")  # a signal: never proposed, heard to tell
    if not v["found"]["finds"] and not v["found"]["asks_first"]:
        return 0  # nothing found to add: those lines say it
    for cls in dict.fromkeys(row["class"] for row in v["found"]["asks_first"]):
        print(f"  To confirm listening from here: `{typed(f'radio confirm {cls} listen')}`")
    print(p["words"])
    for w in p["windows"]:
        print(f"  {w['words']}" + (f" {w['note']}" if w["note"] else ""))
    if p["choose"]:
        print("You can, but choose:")
        for row in p["choose"]:
            print(_plan_line(row, finds))
    if p["not"]:
        print("Not with this setup:")
        for row in p["not"]:
            print(_plan_line(row, finds))
    print(v["capacity"]["receivers"]["words"])
    if v["capacity"]["mac"]["words"]:
        print(v["capacity"]["mac"]["words"])
    if p["now"]:
        print(f"Add these: `{typed('radio plan')} --add {','.join(p['now'])}`")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    """Stations you can add from here, from the Wavescribe running in this home, and add them
    (``GET`` and ``POST /api/v1/radio/plan``, as the page's result of a look around)."""
    from wavescribe.agent.home_cli import run

    return run(_plan, args)


def _role(args: argparse.Namespace, client: Any) -> int:
    from urllib.parse import quote

    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    rid = args.receiver.strip().lower()
    role = None if args.role == "default" else args.role
    answer = ask(client, "POST", f"/api/v1/receivers/{quote(rid, safe='')}/role", {"role": role})
    if args.json:
        print(to_json(answer))
        return 0
    words = {"look": "looks around", "stations": "writes stations", "both": "does both"}
    said = words[answer["role"]] + (" (the default)" if answer["role_default"] else "")
    print(f"Receiver {rid.upper()} {said}. Nothing was stopped or retuned.")
    return 0


FOUND_STATE = {
    "here": "on the air",
    "active": "on the air",
    "quiet": "quiet now",
    "seen": "seen {t}",
    "ghost": "not seen since {t}",
    "saved": "saved, nothing found there yet",
}


def _place_id(text: str) -> int:
    """A place of Found as typed: its id (Hz), or its frequency in MHz (with a point)."""
    try:
        return round(float(text) * 1e6) if "." in text else int(text)
    except ValueError:
        raise SystemExit(f"{text!r} isn't a place: give its MHz (e.g. 145.5) or its id") from None


def _found_places(args: argparse.Namespace, client: Any) -> int:
    import time
    from urllib.parse import urlencode

    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    what = args.found_cmd or "list"
    if what == "save":
        answer = ask(
            client,
            "POST",
            "/api/v1/radio/found",
            {"mhz": args.mhz, "name": args.name, "note": args.note},
        )
        at = mhz_text(answer["saved"]["freq_hz"] / 1e6)
        said = f"Saved {at} MHz: it is in Found, marked as yours."
        print(to_json(answer) if args.json else f"{said} Saved is not listened to.")
        return 0
    if what == "forget":
        answer = ask(client, "DELETE", f"/api/v1/radio/found/{_place_id(args.id)}")
        print(to_json(answer) if args.json else f"Forgot {mhz_text(answer['forgot'] / 1e6)} MHz.")
        return 0
    if what == "check":
        body = {"ids": [_place_id(x) for x in args.ids], "receivers": args.receiver or None}
        answer = ask(client, "POST", "/api/v1/radio/found/check", body)
        n = len(body["ids"])
        print(
            to_json(answer)
            if args.json
            else f"Looking again at {n} place{'' if n == 1 else 's'}, and only there."
        )
        return 0
    q = {k: v for k, v in (("band", args.band), ("limit", args.limit)) if v}
    answer = ask(client, "GET", "/api/v1/radio/found" + (f"?{urlencode(q)}" if q else ""))
    if args.json:
        print(to_json(answer))
        return 0
    if not answer["found"]:
        print("Nothing found or saved yet: a look around finds what is on the air here.")
        return 0
    for r in answer["found"]:
        t = r["last_seen"] or r["first_seen"]
        state = FOUND_STATE[r["state"]].format(t=time.strftime("%d %b %H:%M", time.localtime(t)))
        mine = " · saved by you" if r["saved"] else ""
        note = f": {r['saved']['note']}" if r["saved"] and r["saved"].get("note") else ""
        words = f" · {r['words']}" if r["words"] else ""
        band = f" ({r['band']})" if r["band"] else ""
        print(f"{mhz_text(r['freq_hz'] / 1e6)} MHz{band}{words} · {state}{mine}{note}")
    if answer["total"] > len(answer["found"]):
        print(f"{len(answer['found'])} of {answer['total']}: --limit shows more.")
    return 0


def cmd_found(args: argparse.Namespace) -> int:
    """Everything found and the places saved by hand, in the Wavescribe running in this home:
    list them, save a place, forget one, look again at some (``/api/v1/radio/found``, as
    the page's Found does)."""
    from wavescribe.agent.home_cli import run

    return run(_found_places, args)


def cmd_role(args: argparse.Namespace) -> int:
    """What a receiver is for, in the Wavescribe running in this home
    (``POST /api/v1/receivers/<id>/role``, as the page does)."""
    from wavescribe.agent.home_cli import run

    return run(_role, args)


def _confirm_listening(ask: Callable[..., object], client: object, kind: str) -> None:
    """Confirm listening to ``kind`` with its own call (``ask``: home_cli's), as the person on
    this machine: the serve records it as given by the command (``cli``)."""
    ask(client, "POST", f"/api/v1/radio/confirmations/{quote(kind, safe='')}/listen", {})


def _hear(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.client import Refused
    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    if args.stop:
        ask(client, "DELETE", "/api/v1/radio/ear")
        answer: Any = {"ear": None}
        said = "Hear it stopped; a receiver lent to it goes back where it was."
    elif args.keep:
        answer = ask(client, "POST", "/api/v1/radio/ear/keep", {})
        said = answer["words"]
    else:
        if args.mhz is None:
            print("wavescribe: give the frequency in MHz, or --keep or --stop.", file=sys.stderr)
            return 2
        body = {
            "mhz": args.mhz,
            "take": args.take,
            "stop_look": args.stop_look,
            "receiver": args.receiver,
            "mode": args.mode,
        }
        sent = {k: v for k, v in body.items() if v not in (None, False)}
        if args.squelch is not None:  # left out, the band's; "auto" is null
            sent["squelch_db"] = None if args.squelch == "auto" else args.squelch
        try:
            try:
                answer = ask(client, "POST", "/api/v1/radio/ear", sent)
            except Refused as e:
                kind = e.fields.get("kind") or e.fields.get("privacy")  # as the server reads it
                if e.code != "acknowledge" or not args.acknowledge or not isinstance(kind, str):
                    raise
                _confirm_listening(ask, client, kind)  # the kind it named, then once more
                answer = ask(client, "POST", "/api/v1/radio/ear", sent)
        except Refused as e:
            more = {
                "would_stop": f" Pass --take to take it: `{typed('radio hear')} "
                f"{mhz_text(args.mhz)} --take`.",
                "looking": " Pass --stop-look to end the look first.",
                # Given --acknowledge, the server's sentence alone: what it asks is no flag.
                "acknowledge": "" if args.acknowledge else " Pass --acknowledge to confirm it.",
            }.get(e.code or "", "")
            print(f"wavescribe: {e.message}{more}", file=sys.stderr)
            return 1
        ear = answer["ear"] or {}
        on = ear.get("receiver")
        said = (
            f"Hear it plays {mhz_text(ear.get('mhz') or args.mhz)} MHz"
            + (f" on receiver {on.upper()}" if on else "")
            + " on the page."
        )
        loan = ear.get("loan")
        if loan:
            said += (
                f" Receiver {loan['receiver'].upper()} is lent to it at "
                f"{mhz_text(loan['center_mhz'])} MHz and goes back to "
                f"{mhz_text(loan['was_mhz'])} MHz when it stops"
            )
            said += f"; paused meanwhile: {', '.join(loan['paused'])}." if loan["paused"] else "."
    if args.json:
        print(to_json(answer))
    else:
        print(said)
    return 0


def _squelch(text: str) -> str | float:
    """``--squelch``: "auto", "open" (the lowest fixed level, as Open the squelch) or a level
    in dBFS."""
    if text in ("auto", "open"):
        return HEAR_OPEN_DB if text == "open" else text
    try:
        return float(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError("open, auto, or a level in dBFS such as -40") from e


def cmd_hear(args: argparse.Namespace) -> int:
    """Hear a frequency in the Wavescribe running in this home, as the page's Hear it does
    (``POST /api/v1/radio/ear``): on a receiver that holds it, else on one borrowed for it, by the
    same rules. Its sound plays on the page; nothing plays here."""
    from wavescribe.agent.home_cli import run

    return run(_hear, args)


def _move(args: argparse.Namespace, client: Any) -> int:
    from urllib.parse import quote

    from wavescribe.agent.client import Refused
    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    rid = args.receiver.strip().lower()
    url, name = f"/api/v1/receivers/{quote(rid, safe='')}", rid.upper()
    if args.back:
        answer: Any = ask(client, "DELETE", f"{url}/loan")
        said = f"Receiver {name} went back where it is saved; what it paused starts again."
    elif args.keep:
        answer = ask(client, "POST", f"{url}/loan/keep", {})
        said = answer["words"]
    else:
        if args.mhz is None:
            print("wavescribe: give the centre in MHz, or --back or --keep.", file=sys.stderr)
            return 2
        body = {
            "center_mhz": args.mhz,
            "look": args.look,
            "take": args.take,
            "stop_look": args.stop_look,
            "force": args.force,
        }
        try:
            answer = ask(
                client, "POST", f"{url}/move", {k: v for k, v in body.items() if v is not False}
            )
        except Refused as e:
            more = {
                "would_stop": f" Pass --take to take it: `{typed('radio move')} {rid} "
                f"{mhz_text(args.mhz)} --look --take`.",
                "looking": " Pass --stop-look to end the look first.",
                "pinned": " Pass --force to move it anyway.",
            }.get(e.code or "", "")
            print(f"wavescribe: {e.message}{more}", file=sys.stderr)
            return 1
        loan = answer.get("loan") if args.look else None
        if loan:
            said = (
                f"Receiver {name} is at {mhz_text(loan['center_mhz'])} MHz to be looked at, "
                f"and goes back to {mhz_text(loan['was_mhz'])} MHz when you send it back "
                f"(`{typed('radio move')} {rid} --back`)"
            )
            said += f"; paused meanwhile: {', '.join(loan['paused'])}." if loan["paused"] else "."
        else:
            said = f"Receiver {name} moved to {mhz_text(args.mhz)} MHz."
            stopped = answer.get("stopped") or []
            if stopped:
                said += f" Stopped: {', '.join(str(x) for x in stopped)}."
    if args.json:
        print(to_json(answer))
    else:
        print(said)
    return 0


def cmd_move(args: argparse.Namespace) -> int:
    """Move a receiver, or lend it to be looked at elsewhere, in the Wavescribe running in this
    home (``POST /api/v1/receivers/<id>/move``, as the page does); send a lent one back or
    keep it where it went."""
    from wavescribe.agent.home_cli import run

    return run(_move, args)


def _look(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    if args.stop:
        answer: Any = ask(client, "DELETE", "/api/v1/radio/look")  # allowed: JSON, read below
        said = "The look around stopped."
    else:
        body: dict[str, Any] = {"rds": not args.no_names, "walk": args.walk}
        if args.receiver:
            body["receivers"] = [r.strip().lower() for r in args.receiver]
        answer = ask(client, "POST", "/api/v1/radio/look", body)
        look = answer.get("look") or {}
        who = joined([receiver_name(w) for w in look.get("chosen") or []])
        said = "Looking around" + (f" with receiver {who}" if who else "")
        said += " in the running Wavescribe; Radio shows it."
    if args.json:
        print(to_json(answer))
    else:
        print(said)
    return 0


def cmd_look(args: argparse.Namespace) -> int:
    """Start (or stop) a look around in the Wavescribe running in this home
    (``POST /api/v1/radio/look``, as the page does), with every free receiver or only those
    named."""
    from wavescribe.agent.home_cli import run

    return run(_look, args)


def _take(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.home_cli import ask

    if args.choice is None:
        answer = ask(client, "GET", "/api/v1/radio/ear/take")
    else:
        answer = ask(client, "POST", "/api/v1/radio/ear/take", {"take": args.choice})
    print(
        {
            "ask": "Hearing asks before it takes a receiver from what it runs.",
            "always": "Hearing takes a receiver from what it runs without asking; what it "
            "stops starts again when you stop listening.",
        }[answer["take"]]
    )
    return 0


def cmd_take(args: argparse.Namespace) -> int:
    """Whether hearing asks before taking a receiver from what it runs (``radio.ear.take``)."""
    from wavescribe.agent.home_cli import run

    return run(_take, args)


def _take_parser(rsub: Any) -> None:  # allowed: argparse's subparsers action has no public type
    p = rsub.add_parser(
        "take",
        help="whether hearing asks before taking a receiver from what it runs",
    )
    p.add_argument(
        "choice",
        nargs="?",
        choices=["ask", "always"],
        help="ask (the default) or always; none: say which it is",
    )
    p.set_defaults(func=cmd_take)


def _confirm(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json
    from wavescribe.radio.confirmations import says

    kind, act = args.kind, args.act.replace("-", "_")
    if args.withdraw and act == "keep_more" and not args.yes and not _sure(client, kind, act):
        return 1
    method = "DELETE" if args.withdraw else "POST"
    answer = ask(client, method, f"/api/v1/radio/confirmations/{kind}/{act}", {})
    if args.json:
        print(to_json(answer))
        return 0
    if not args.withdraw:
        print(
            f'Confirmed: "{says(kind, act)}"'
            if answer.get("given")
            else f'Confirmed already: "{says(kind, act)}"'
        )
        return 0
    if not answer.get("withdrawn"):
        print("It wasn't confirmed: nothing to take back.")
        return 0
    print(f'Taken back: "{says(kind, act)}"')
    stopped = answer.get("stopped") or {}
    ended = list(stopped.get("stations") or [])
    ended += ["Hear it"] if stopped.get("ear") else []
    ended += ["the hand tuner"] if stopped.get("tuned") else []
    if act == "listen":
        print(f"Stopped: {', '.join(ended)}." if ended else "Nothing of it was playing.")
    if answer.get("taking_back"):
        print(answer["taking_back"])
    return 0


def _sure(client: Any, kind: str, act: str) -> bool:
    """Taking back keep_more removes what it kept: says what, and asks once (``--yes`` skips
    it). On stderr, so ``--json`` keeps its one line; nobody to ask is a no."""
    from wavescribe.agent.home_cli import ask

    view = ask(client, "GET", "/api/v1/radio/confirmations")
    said = ((view.get("kinds") or {}).get(kind) or {}).get("taking_back", {}).get(act)
    if said is None:
        return True  # not given: the answer says there is nothing to take back
    print(said, file=sys.stderr)
    sys.stderr.write("Take it back? [y/N] ")
    sys.stderr.flush()
    answer = sys.stdin.readline()  # "" at the end of input: nobody to ask
    if answer.strip().lower() in ("y", "yes"):
        return True
    print("Nothing was taken back.", file=sys.stderr)
    return False


def cmd_confirm(args: argparse.Namespace) -> int:
    """Confirm, or take back, what Wavescribe asks once per kind of radio, in the Wavescribe
    running in this home (``/api/v1/radio/confirmations/<kind>/<act>``, as the page does);
    each is the person's own act, said in one sentence (radio/confirmations.py)."""
    from wavescribe.agent.home_cli import run

    return run(_confirm, args)


def _kept(args: argparse.Namespace, client: Any) -> int:
    from wavescribe.agent.client import Refused
    from wavescribe.agent.home_cli import ask
    from wavescribe.events import to_json

    changes: dict[str, Any] = {}
    if args.days is not None:
        days = _days_given(args.days)
        if days is None:
            print('wavescribe: --days takes a number of days, "keep" or "never".', file=sys.stderr)
            return 2
        changes["text_days"] = days  # 0 goes as given: the server says why it isn't a time
    if args.sound is not None:
        changes["audio"] = args.sound
    if args.leaves is not None:
        changes["export"] = args.leaves
    if changes and not args.kind:
        print(
            "wavescribe: name the kind of radio to change (amateur, utility, private or digital)",
            file=sys.stderr,
        )
        return 2
    if changes:
        try:
            ask(client, "POST", f"/api/v1/radio/policy/{args.kind}", changes)
        except Refused as e:
            if e.code != "unconfirmed":
                raise
            act = "send-out" if changes.get("export") else "keep-more"
            print(
                f"wavescribe: {e.message} To confirm it: "
                f"`{typed(f'radio confirm {args.kind} {act}')}`",
                file=sys.stderr,
            )
            return 1
    answer = ask(client, "GET", "/api/v1/radio/confirmations")
    rules = {k: r for k, r in answer["kind_rules"].items() if args.kind in (None, k)}
    if args.json:
        print(to_json({k: r["kept"] for k, r in rules.items()}))
        return 0
    for kind, r in rules.items():
        label = (answer.get("kind_names") or {}).get(kind, {}).get("label", kind)
        leaves = "; may leave this Mac" if r["kept"]["leaves"] else ""
        print(f"{label}: {r['kept']['line']}{leaves}")
        if r["kept"].get("found_line"):
            print(f"  {r['kept']['found_line']}")
    return 0


def _days_given(value: str) -> float | str | None:
    """``--days`` as the API takes it: "keep", "never" or a number; None for anything else."""
    from wavescribe.radio.bandplan import KEEP, NEVER

    word = value.strip().lower()
    if word in (KEEP, NEVER):
        return word
    try:
        days = float(word)
    except ValueError:
        return None
    return days if days == days and days != float("inf") else None  # not nan, not inf


def cmd_kept(args: argparse.Namespace) -> int:
    """What is kept of each kind of radio, or change it for one, in the Wavescribe running in
    this home (``/api/v1/radio/policy/<kind>``, as Settings' What's kept does). Keeping more
    than the default, or letting a kind leave, waits for its confirmation (``radio confirm``)."""
    from wavescribe.agent.home_cli import run

    return run(_kept, args)


def _add_hear(rsub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """`radio hear`, as the page's Hear it."""
    p = rsub.add_parser(
        "hear",
        help="hear a frequency on the page, borrowing a receiver if needed",
        description="Hear a frequency in the Wavescribe running in this home, as the page's Hear "
        "it does: on a receiver that holds it, else on one borrowed for it, which goes back when "
        "listening ends. A receiver that would stop stations, a watch or their alerts is taken "
        "only with --take (or `radio take always`). The sound plays on the page, not here. See "
        "docs/RADIO.md.",
    )
    p.add_argument("mhz", type=float, nargs="?", help="the frequency in MHz, e.g. 145.5")
    p.add_argument("--receiver", metavar="ID", help="only this receiver")
    p.add_argument(
        "--mode",
        metavar="MODE",
        choices=("wfm", "nfm", "am"),
        help="`wfm`, `nfm` or `am` (default: the band plan's)",
    )
    p.add_argument(
        "--squelch",
        metavar="LEVEL",
        type=_squelch,
        help="`open` (hiss and all), `auto`, or a fixed level in dBFS such as -40 (default: the "
        "band's: open on medium wave, shortwave broadcasting, single-sideband and digital bands, "
        "else auto)",
    )
    p.add_argument(
        "--take",
        action="store_true",
        help="take a receiver even if that stops what it runs, until listening stops",
    )
    p.add_argument(
        "--stop-look",
        action="store_true",
        help="end a look around or scan that has the only receiver that can hear it",
    )
    p.add_argument(
        "--acknowledge",
        action="store_true",
        help="confirm that you may listen to this kind of radio where you are, as for `radio tune`",
    )
    p.add_argument(
        "--keep",
        action="store_true",
        help="keep the lent receiver where it went, as a move of yours",
    )
    p.add_argument(
        "--stop",
        action="store_true",
        help="stop hearing; a lent receiver goes back",
    )
    p.add_argument("--json", action="store_true", help="the answer, as JSON")
    p.set_defaults(func=cmd_hear)  # the running serve asks for the terms, as for the page


def add_parser(sub: Any, add_store_args: Any, add_alert_args: Any) -> None:
    radio = sub.add_parser("radio", help="scan bands, see what was heard, tune a frequency")
    rsub = radio.add_subparsers(dest="radio_command", metavar="ACTION", required=True)

    def ppm(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--ppm",
            type=int,
            help="the dongle's crystal error in parts per million (default: the receiver's own; "
            "for a dongle named by its serial, 0)",
        )

    def receiver(p: argparse.ArgumentParser) -> None:
        p.add_argument("receiver", help="receiver id from the config (e.g. a) or its serial")

    def gain(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--gain",
            metavar="DB",
            type=gain_db,
            help="tuner gain in dB, above 0 (default: the receiver's own, 30 for a dongle named "
            f"by its serial; {UPCONVERTED} the band's figure where that is lower)",
        )

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--config",
            metavar="FILE",
            type=given_path,
            help="the stations file (default `config/stations.toml`; a home without one has only "
            "the stations added on the page)",
        )
        p.add_argument(
            "--region",
            metavar="REGION",
            choices=REGIONS,
            help="the band plan's region: `cept` (Europe), `1`, `2`, `3` (the ITU regions) or `jp` "
            "(default: `[radio] region` in the stations file, else from this machine's locale)",
        )

    p = rsub.add_parser("bands", help="the band plan: what is where, and its privacy class")
    common(p)
    p.set_defaults(func=cmd_bands)

    p = rsub.add_parser("scan", help="find signals in a band (FM stations named by RDS)")
    receiver(p)
    p.add_argument(
        "range",
        nargs="?",
        default="fm",
        help="a band id (see `radio bands`), START:STOP in MHz, or all",
    )
    gain(p)
    ppm(p)
    p.add_argument("--no-rds", action="store_true", help="don't listen for FM stations' names")
    p.add_argument(
        "--rds-seconds",
        metavar="SECONDS",
        type=float,
        default=12.0,
        help="the longest it listens for names at each stretch of FM it tunes (default 12)",
    )
    p.add_argument(
        "--min-snr",
        metavar="DB",
        type=float,
        default=8.0,
        help="how far above the noise a signal must be to count (default 8)",
    )
    p.add_argument(
        "--watch",
        type=float,
        default=0.0,
        metavar="MINUTES",
        help="sweep again and again for this long, to catch radio that talks now and then "
        "(walkie-talkies, aircraft, amateurs)",
    )
    common(p)
    p.set_defaults(func=cmd_scan, terms_action="receiver")

    p = rsub.add_parser("spurs", help="the receiver's own signals, learnt with no antenna")
    receiver(p)
    p.add_argument("range", nargs="?", default="all", help="where to look (default: all)")
    p.add_argument(
        "--learn",
        action="store_true",
        help="sweep now, with the antenna disconnected, and keep what shows up",
    )
    p.add_argument(
        "--forget", action="store_true", help="forget the spurs learnt for this receiver"
    )
    gain(p)
    ppm(p)
    common(p)
    p.set_defaults(func=cmd_spurs, terms_action="receiver")

    p = rsub.add_parser("heard", help="everything scans have found here")
    p.add_argument(
        "--config",
        metavar="FILE",
        type=given_path,
        help="the stations file (default `config/stations.toml`; a home without one has only the "
        "stations added on the page)",
    )
    p.add_argument("--json", action="store_true", help="one JSON object per line (experimental)")
    p.set_defaults(func=cmd_heard)

    p = rsub.add_parser("rds", help="live RDS from one FM station: name, type, radiotext")
    receiver(p)
    p.add_argument("mhz", type=float, help="the station's frequency in MHz, e.g. 98.6")
    p.add_argument("--seconds", type=float, default=30.0, help="how long to listen (default 30)")
    gain(p)
    ppm(p)
    common(p)
    p.set_defaults(func=cmd_rds, terms_action="receiver")

    p = rsub.add_parser(
        "tune",
        help="listen to and transcribe one frequency",
        description="Listen to one frequency on a receiver and print what is said, as `listen` "
        "does for a station; nothing is saved as a station (Add as a station on Radio adds one). "
        "Radio that isn't broadcast or amateur asks for --acknowledge. See docs/RADIO.md.",
    )
    receiver(p)
    p.add_argument("mhz", type=float, help="the frequency in MHz, e.g. 446.00625")
    p.add_argument(
        "--language", metavar="TAG", required=True, help="what is spoken, as BCP-47 (`es-ES`)"
    )
    p.add_argument("--translate", metavar="TAG", nargs="*", help="translate into these languages")
    p.add_argument(
        "--mode",
        metavar="MODE",
        choices=("wfm", "nfm", "am"),
        help="`wfm`, `nfm` or `am` (default: the band plan's)",
    )
    p.add_argument(
        "--squelch",
        metavar="DBFS",
        type=float,
        help="a fixed squelch level in dBFS (default: automatic)",
    )
    gain(p)
    ppm(p)
    p.add_argument(
        "--acknowledge",
        action="store_true",
        help="confirm that you may listen to this kind of radio where you are; aircraft, ship and "
        "private radio ask for it once, and it is kept for the kind "
        "(docs/RADIO.md#what-wavescribe-asks-you-once-per-kind)",
    )
    p.add_argument(
        "--duration",
        metavar="SECONDS",
        type=float,
        help="stop after this long (default: until Ctrl-C)",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="log pipeline events to stderr")
    p.add_argument("--no-translate", action="store_true", help="transcribe only")
    p.add_argument("--no-gate", action="store_true", help="transcribe songs too")
    p.add_argument("--asr", metavar="MODEL", help="ASR model id (default: first in the chain)")
    p.add_argument("--translator", metavar="MODEL", help="translation model id")
    add_store_args(p)
    add_alert_args(p)
    common(p)
    p.set_defaults(func=cmd_tune, terms_action="receiver")

    p = rsub.add_parser(
        "events",
        help="what happened on the radio: stations on the air, receivers' troubles, what was seen",
    )
    p.add_argument(
        "--hours",
        type=_hours_arg,
        default=24.0,
        help=f"this far back (default 24; at most {EVENTS_HOURS:g}, a week)",
    )
    p.add_argument(
        "--json", action="store_true", help="one JSON object per line, oldest first (experimental)"
    )
    common(p)
    p.set_defaults(func=cmd_events)
    p = rsub.add_parser(
        "set-aside",
        help="let another program use a receiver, or use it again",
        description="Set a receiver aside for another program (an SDR app, a decoder): the "
        "Wavescribe running in this home lets it go and doesn't open it until it is used again, "
        "a restart included; another receiver writes its stations where one hears them. From "
        "this machine only, as moving a receiver is. See docs/RADIO.md.",
    )
    p.add_argument("receiver", help="the receiver's id, as the Radio tab names it (e.g. a)")
    p.add_argument(
        "--off",
        action="store_true",
        help="use it again: Wavescribe may open it, and its stations come back to it",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="the server's answer, as one line of JSON: `receiver` (as the Radio tab lists it, "
        "with `state` `set_aside` or null) and `stopped` (what was ended there: `station`, "
        "`watch`, `look`, `hear`, `live`, `monitor`, `scan`)",
    )
    p.set_defaults(func=cmd_set_aside)
    p = rsub.add_parser(
        "confirm",
        help="confirm you may listen to, keep or pass on a kind of radio",
        description="Wavescribe asks once per kind of radio, at the moment it matters: before "
        "listening to aircraft and ship radio or walkie-talkies and business radio, before "
        "keeping more of a kind than it keeps by default, and before letting a kind other than "
        "broadcast leave this Mac. This confirms one of them in the Wavescribe running in this "
        "home, as the page does, and says the sentence you confirm. See docs/RADIO.md.",
    )
    p.add_argument(
        "kind",
        choices=("amateur", "utility", "private", "digital"),
        help="the kind of radio, as the band plan names it",
    )
    p.add_argument(
        "act",
        choices=("listen", "keep-more", "send-out"),
        help="listen to it; keep more of it; let it leave this Mac",
    )
    p.add_argument(
        "--withdraw",
        action="store_true",
        help="take it back, and say what that stops or removes (the sentence Settings shows "
        "beside it). Taking back `keep-more` removes what it kept, within a minute (its words "
        "past the default days, all its sound), so it says that first and asks once",
    )
    p.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="with `--withdraw`: don't ask before taking back `keep-more`",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="the server's answer, as one line of JSON: `kinds` (each with `name`, `acts`, "
        "`says`, `taking_back` and `taking_back_count`), `waiting`, and `given`, or `withdrawn`, "
        "`stopped`, `taking_back` and `count`; the question before taking back `keep-more` goes "
        "to the error output",
    )
    p.set_defaults(func=cmd_confirm)

    p = rsub.add_parser(
        "kept",
        help="what is kept of each kind of radio, or change it for one",
        description="Says what the Wavescribe running in this home keeps of each kind of radio, "
        "as Settings shows it; with a kind and a change, changes it, as the page does. For "
        "digital radio, which gives no words, the days are how long the frequency and time of "
        "each find are kept. Keeping more than the default, or letting a kind leave this Mac, "
        "waits for its confirmation (wavescribe radio confirm). See docs/RADIO.md.",
    )
    p.add_argument(
        "kind",
        nargs="?",
        choices=("amateur", "utility", "private", "digital"),
        help="the kind of radio (default: every kind)",
    )
    p.add_argument(
        "--days",
        metavar="DAYS",
        help="how many days its words are kept (more than 0), `keep`: as long as the general "
        "retention keeps text, or `never`: none kept, shown live only. `0` is refused, so that a "
        "number never means something else: say `never`",
    )
    p.add_argument(
        "--sound",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="keep its speech audio too, or not (digital radio has none: refused)",
    )
    p.add_argument(
        "--leaves",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="let it leave this Mac (the feed, webhooks, followers), or not",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="what is kept of each kind, as one line of JSON: per kind `line`, `found_line` (how "
        'long the frequency and time of its finds are kept), `days` (a number, `"keep"` or '
        '`"never"`), `sound` and `leaves`',
    )
    p.set_defaults(func=cmd_kept)
    _add_hear(rsub)

    p = rsub.add_parser(
        "move",
        help="move a receiver, or lend it to be looked at elsewhere",
        description="Move a receiver in the Wavescribe running in this home, as the page does. "
        "With --look it is lent there to be looked at instead, its saved centre untouched: what "
        "it runs pauses (only with --take, or `radio take always`, if it runs anything) and "
        "starts again when it goes back. See docs/RADIO.md.",
    )
    p.add_argument("receiver", help="receiver id (e.g. a)")
    p.add_argument("mhz", type=float, nargs="?", help="the centre in MHz, e.g. 145.5")
    p.add_argument(
        "--look",
        action="store_true",
        help="lend it there to be looked at; what it runs pauses until it is sent back",
    )
    p.add_argument(
        "--take",
        action="store_true",
        help="with `--look`: pause what it runs meanwhile, without being asked",
    )
    p.add_argument(
        "--stop-look", action="store_true", help="end a look around or scan that has it first"
    )
    p.add_argument(
        "--force", action="store_true", help="move it although stations pinned to it stop"
    )
    p.add_argument(
        "--back", action="store_true", help="send a lent receiver back; what it paused starts again"
    )
    p.add_argument(
        "--keep", action="store_true", help="keep a lent receiver where it went, as a move"
    )
    p.add_argument("--json", action="store_true", help="the answer, as JSON")
    p.set_defaults(func=cmd_move)

    p = rsub.add_parser(
        "look",
        help="look around in the running Wavescribe, with every free receiver or some",
        description="Start a look around in the Wavescribe running in this home, as Radio's Look "
        "around does: with every free receiver set to look around, or only those named with "
        "--receiver, whatever their role. See docs/RADIO.md.",
    )
    p.add_argument(
        "--receiver",
        metavar="ID",
        action="append",
        help="only this receiver, whatever its role; give it again for more",
    )
    p.add_argument("--no-names", action="store_true", help="don't read FM stations' names")
    p.add_argument(
        "--walk",
        action="store_true",
        help="then walk the receivers over what was swept, window by window",
    )
    p.add_argument("--stop", action="store_true", help="stop the look around")
    p.add_argument("--json", action="store_true", help="the answer, as JSON")
    p.set_defaults(func=cmd_look)

    add_moment(rsub)
    _take_parser(rsub)

    p = rsub.add_parser("role", help="what a receiver is for: look around, stations or both")
    p.add_argument("receiver", help="receiver id (e.g. a)")
    p.add_argument(
        "role",
        choices=["look", "stations", "both", "default"],
        help="look, stations, both, or default to go back to the default",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="the server's answer, as one line of JSON: `id`, `role`, `role_default`, "
        "`role_when_default` (the role its default is), `colour_order`",
    )
    p.set_defaults(func=cmd_role)

    p = rsub.add_parser(
        "found",
        help="everything found and the places you saved, newest first",
        description="Every place where something was found, with what was learnt about it, and "
        "the places you saved by hand to look at later. Saved is not listened to: nothing here "
        "writes, watches or tunes.",
    )
    p.add_argument("--band", help="one band only, by id (`fm`, `2m`, …)")
    p.add_argument(
        "--limit",
        metavar="N",
        type=int,
        help="how many to list (200 if left out); it says how many there are in all",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="the server's answer, as one line of JSON: `found` (each with `id`, `freq_hz`, "
        "`band`, `words`, `state`, `saved`, …), `total`, `offset`, `limit`",
    )
    p.set_defaults(func=cmd_found, found_cmd=None)
    fsub = p.add_subparsers(dest="found_cmd", metavar="list|save|forget|check")
    q = fsub.add_parser("list", help="list them (the default)")
    q.add_argument("--band", default=argparse.SUPPRESS, help="one band only, by id")
    q.add_argument(
        "--limit", metavar="N", type=int, default=argparse.SUPPRESS, help="how many to list"
    )
    lists = [q]
    q = fsub.add_parser("save", help="save a place to look at later")
    q.add_argument("mhz", type=float, help="where, in MHz (e.g. 145.5)")
    q.add_argument("--name", help="a name of your own for it")
    q.add_argument("--note", metavar="TEXT", help="a note: what you hope to find there")
    q = fsub.add_parser("forget", help="forget a place: as found, and as saved")
    q.add_argument("id", help="the place: its MHz or its id")
    q = fsub.add_parser("check", help="look again at these places only")
    q.add_argument("ids", nargs="+", help="the places: their MHz or ids")
    q.add_argument(
        "--receiver", metavar="ID", action="append", help="with this receiver; again for more"
    )
    for q in [*lists, *(fsub.choices[c] for c in ("save", "forget", "check"))]:
        q.add_argument(
            "--json",
            action="store_true",
            default=argparse.SUPPRESS,
            help="the answer, as one line of JSON",
        )

    p = rsub.add_parser(
        "plan",
        help="stations you can add from here, and a plan for your receivers",
        description="After a look around (or from everything heard, with --all): what was "
        "found, which of it your receivers can write at once and how (which receiver moves "
        "where), what doesn't fit and why, and what else they and this Mac could carry. With "
        "--add, add those finds as stations: their receivers move, in "
        "the Wavescribe running in this home. A receiver writing stations never moves. See "
        "docs/RADIO.md.",
    )
    p.add_argument(
        "--all", action="store_true", help="from everything heard, not only the last look around"
    )
    p.add_argument(
        "--finds",
        metavar="IDS",
        help="the plan for these finds (ids, comma-separated) instead of the proposal, or `none` "
        "for nothing chosen; nothing changes",
    )
    p.add_argument(
        "--add",
        metavar="IDS",
        help="add these finds as stations (ids, comma-separated, as the plan names them): their "
        "receivers move",
    )
    p.add_argument("--keep", dest="add", metavar="IDS", help=argparse.SUPPRESS)  # earlier name
    p.add_argument(
        "--language",
        action="append",
        metavar="FIND=LANGUAGE",
        help="with `--add`: the language spoken on a find, as BCP-47 (default: the one you said "
        "is on the air at the first run, else told apart by itself); repeat for each",
    )
    p.add_argument(
        "--acknowledge",
        action="append",
        metavar="KIND",
        choices=("utility", "private"),
        help="with `--add`: confirm you may listen to this kind of radio (`utility`, `private`) "
        "where you are, kept for the kind (docs/RADIO.md#what-wavescribe-asks-you-once-per-kind); "
        "repeat for each",
    )
    p.add_argument("--json", action="store_true", help="the server's answer, as one line of JSON")
    p.set_defaults(func=cmd_plan)

    from wavescribe.radio.watch_cli import add_parsers  # watch, catches, note

    add_parsers(rsub, add_store_args, add_alert_args, common, ppm)
