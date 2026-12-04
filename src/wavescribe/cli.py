# SPDX-License-Identifier: Apache-2.0
"""The `wavescribe` command line."""

from __future__ import annotations

import argparse
import logging
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe import __version__, platform
from wavescribe.clock import Clock  # standard library and the log: cheap at start
from wavescribe.events import local_time  # standard library only: cheap at start
from wavescribe.home import (  # likewise
    DATA_DIR,
    LOG_DIR,
    READY_PATH,
    SETTINGS_PATH,
    given_path,
    holds,
    keep_private,
)
from wavescribe.invocation import typed  # likewise
from wavescribe.units import GB, size_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from wavescribe.alerts import Alerter
    from wavescribe.pipeline import Plan, Result
    from wavescribe.radio.policies import Policies
    from wavescribe.registry import ModelEntry, ModelRegistry
    from wavescribe.store import Store

NC_HELP = "acknowledge that a restricted model is for non-commercial use only"


def _size(gb: float | None) -> str:
    return size_text(gb * GB) if gb else "-"


_CAPABILITY = {
    "vad": "speech detection",
    "gate": "music filter",
    "asr": "speech to text",
    "translate": "translation",
}


def _licence_note(registry: ModelRegistry, e: ModelEntry) -> str:
    if e.tier == "byo":
        unknown = e.license.lower() in ("", "unknown", "none")
        return "your own" + (": licence unknown" if unknown else "")
    if e.tier == "default":
        return ""
    state = "accepted" if registry.licenses.accepted(e) else "needs your acceptance"
    return ("non-commercial use only, " if e.tier == "restricted" else "") + state


def cmd_models_plan(args: argparse.Namespace) -> int:
    """The models for what you want on this Mac, job by job: the one recommended, a stronger one
    where this Mac has room for it, and the others, each with why and what it costs; as the
    first start's plan (``GET /api/v1/models/plan``). Reads only: nothing is downloaded."""
    from wavescribe.admin import AdminError, models_plan
    from wavescribe.asr.recheck import wanted
    from wavescribe.registry import ModelRegistry
    from wavescribe.settings import Settings

    try:
        plan = models_plan(
            ModelRegistry.load(),
            args.want,
            args.languages,
            args.into,
            recheck=wanted(Settings().data),
        )
    except AdminError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 2
    if args.json:
        from wavescribe.events import to_json

        print(to_json(plan))
        return 0
    m = plan["machine"]
    card, split = "", ""
    if m.get("gpu_memory_gb") is not None:
        card = f", and a graphics card with {m['gpu_memory_gb']:g} GB"
        split = f" ({m['gpu_budget_gb']:g} GB on the card, {m['cpu_budget_gb']:g} GB of its own)"
    print(
        f"This {platform.MACHINE}: {m['memory_gb']:g} GB{card}; Wavescribe may use "
        f"{m['budget_gb']:g} GB for models{split}, and the recommended ones need about "
        f"{plan['memory_gb']:g} GB together."
    )
    for ms in plan["memory_measured"]:
        print(
            f"Measured by us loaded together: {' and '.join(ms['models'])}, "
            f"{ms['peak_gb']:g} GB at the peak; the rest is estimated."
        )
    jobs = plan["jobs"]
    listed = [(f"Speech, {s['language']}", s) for s in jobs["speech"]]
    titles = {"translation": "Translation", "assistant": "Summaries and answers"}
    listed += [(t, jobs[k]) for k, t in titles.items() if jobs[k]]
    for title, job in listed:
        print(f"\n{title}")
        if job.get("same_as"):
            print("  the translation model writes them too")
            continue
        if job["cannot"]:
            print(f"  {job['cannot']}")
        for o in job["options"]:
            size = f"{o['size_gb']:g} GB" if o["size_gb"] is not None else "size unknown"
            print(f"  {o['role'].replace('_', ' '):<12} {o['id']} ({size})")
            print(f"               {o['why']}")
            print(f"               {o['evidence']}")
            if o["unsafe"]:
                print(f"               {o['unsafe']}")
        if job["no_stronger"]:
            print(f"  {job['no_stronger']}")
    left = f", {plan['disk_free_gb']:g} GB free" if plan["download"] else ""
    print(
        f"\nTo download: {', '.join(plan['download']) or 'nothing'} "
        f"({plan['download_gb']:g} GB{left}). `models fetch` downloads them."
    )
    return 0


def cmd_models_list(args: argparse.Namespace) -> int:
    from wavescribe.registry import ModelRegistry

    registry = ModelRegistry.load()
    if args.json:
        from wavescribe.events import to_json

        keys = ("id", "capability", "license", "license_url", "tier", "size_gb", "languages")
        for e in registry.entries():
            row = {k: getattr(e, k) for k in keys}
            row["accepted"] = registry.licenses.accepted(e)
            row["installed"] = registry.local_path(e) is not None
            row["damaged"] = registry.damaged.get(e.id)  # downloaded, not whole: what is wrong
            print(to_json(row))
        return 0
    rows = [("ID", "FOR", "LANGUAGES", "SIZE", "LICENCE", "INSTALLED", "NOTE")]
    for e in registry.entries():
        rows.append(
            (
                e.id,
                _CAPABILITY.get(e.capability, e.capability),
                "any" if "*" in e.languages else str(len(e.languages)),
                _size(e.size_gb),
                e.license,
                "yes"
                if registry.local_path(e) is not None
                else "not whole"
                if e.id in registry.damaged
                else "-",
                _licence_note(registry, e),  # only for licences that need your agreement
            )
        )
    if not any(r[-1] for r in rows[1:]):
        rows = [r[:-1] for r in rows]  # every licence is open: no column of blanks
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    for mid, wrong in registry.damaged.items():
        print(
            f"{mid} isn't whole on disk ({wrong}); download it again: "
            f"{typed('models fetch ' + mid)}"
        )
    return 0


def cmd_models_fetch(args: argparse.Namespace) -> int:
    from wavescribe.registry import LicenseError, ModelRegistry

    registry = ModelRegistry.load()
    ids = args.ids or [
        e.id for cap in ("vad", "gate", "asr", "translate") for e in registry.chain(cap)[:1]
    ]
    entries = [registry.get(i) for i in ids]
    # Settle every licence before downloading anything.
    for entry in entries:
        if registry.licenses.accepted(entry):
            continue
        print(f"{entry.id} is tier {entry.tier} under {entry.license}: {entry.license_url}")
        if not args.accept_license:
            nc = " --non-commercial" if entry.tier == "restricted" else ""
            hint = f"--accept-license '{entry.license}'{nc}"
            print(f"  read the licence, then run again with {hint}", file=sys.stderr)
            return 2
        try:
            registry.licenses.accept(entry, args.accept_license, non_commercial=args.non_commercial)
        except LicenseError as e:
            print(f"wavescribe: {e}", file=sys.stderr)
            return 2
        print(f"  accepted (recorded in {registry.licenses.path})")
    from wavescribe import modelfetch

    code = modelfetch.run(registry, entries)
    if code:
        return code
    for said in wanted_again(entries if args.ids else []):  # models chosen by name
        print(f"wavescribe: {said}", file=sys.stderr)
    from wavescribe.registry import write_credits

    print(f"credits for the installed models: {write_credits(registry)}")
    models = "The model is" if len(entries) == 1 else "The models are"
    print(f"Done. {models} installed. Start Wavescribe with: {typed('serve --open')}")
    return 0


def wanted_again(entries: Iterable[ModelEntry]) -> list[str]:
    """After models named on the command line are downloaded: each job they do that was
    switched off in the first run is wanted again, as for a model chosen to download on the
    page (``setup.model_chosen``). Through the serve that holds this home when one does, since
    it keeps the settings; else in the home's settings file. Gives a sentence for each job that
    may still be switched off, with why and what to run; none when all went through."""
    from wavescribe import declined, setup
    from wavescribe.home import running
    from wavescribe.modelfetch import FOR_SERVE_ENV

    jobs = list(dict.fromkeys(j for e in entries for j in setup.jobs_of_model(e)))
    if not jobs or os.environ.get(FOR_SERVE_ENV):
        return []
    from wavescribe.agent import home_cli
    from wavescribe.agent.client import Refused
    from wavescribe.config import ConfigError
    from wavescribe.settings import Settings

    try:
        if running() is None:
            declined.want_again(Settings(), jobs, "model_fetch")
            return []
        client = home_cli.server()
        off = home_cli.ask(client, "GET", "/api/v1/setup")["declined"]
        for job in (j for j in jobs if j in off):
            home_cli.ask(client, "POST", f"/api/v1/setup/jobs/{job}", {"declined": False})
    except (ConfigError, home_cli.NotReached, Refused) as e:
        why = str(getattr(e, "message", None) or e).rstrip(".")
        return [
            f"{setup.JOB_NAMES[j]} may still be switched off from the first run: {why}. "
            f"`{typed(f'setup decline {j} --undo')}` switches it back on."
            for j in jobs
        ]
    return []


def cmd_models_accept(args: argparse.Namespace) -> int:
    from wavescribe.registry import LicenseError, ModelRegistry

    registry = ModelRegistry.load()
    entry = registry.get(args.id)
    if entry.tier in ("default", "byo"):
        print(f"{entry.id} is tier {entry.tier}: nothing to accept")
        return 0
    print(f"{entry.id}: {entry.license} ({entry.license_url})")
    try:
        registry.licenses.accept(entry, args.license, non_commercial=args.non_commercial)
    except LicenseError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 2
    print(f"accepted (recorded in {registry.licenses.path})")
    return 0


class _NoRemoval(Exception):
    """``models remove`` ends before removing anything: ``code``, and the sentence to say."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


# One model to remove: its id, the bytes it frees, the bytes that stay (another entry in the
# Hugging Face cache has the same files) and where it is, as the listing shows it.
_Removing = tuple[str, int, int, str]


def _not_installed(missing: list[str]) -> _NoRemoval:
    one = len(missing) == 1
    are, them = ("isn't", "it") if one else ("aren't", "them")
    return _NoRemoval(
        1,
        f"{', '.join(missing)} {are} installed (nothing of {them} is on this "
        "disk), so nothing was removed",
    )


def _removals_here(args: argparse.Namespace) -> tuple[list[_Removing], Callable[[str], int]]:
    """What ``models remove`` takes off the disk itself, when nothing runs in this home."""
    from wavescribe import modelremove
    from wavescribe.registry import ModelRegistry, write_credits

    registry = ModelRegistry.load()
    if args.all:
        found = [modelremove.plan(registry, e) for e in registry.entries() if e.kind != "local"]
        removals = [r for r in found if r is not None]
        if not removals:
            raise _NoRemoval(0, "No model is installed: nothing to remove.")
    else:
        entries = [registry.get(i) for i in dict.fromkeys(args.ids)]  # an unknown id stops here
        planned = [(e, modelremove.plan(registry, e)) for e in entries]
        if missing := [e.id for e, r in planned if r is None]:
            raise _not_installed(missing)
        removals = [r for _, r in planned if r is not None]
    by_id = {r.id: r for r in removals}

    def remove(model_id: str) -> int:
        freed = modelremove.remove(registry, by_id[model_id])
        write_credits(registry, only_if_there=True)
        return freed

    rows = [
        (r.id, r.size, r.shared, ", ".join(modelremove.where(p) for p in r.places))
        for r in removals
    ]
    return rows, remove


def _removals_on_page(
    holder: dict[str, Any], args: argparse.Namespace
) -> tuple[list[_Removing], Callable[[str], int]]:
    """What ``models remove`` asks the ``serve`` that runs in this home to remove, through
    /api/v1 as the person on this machine (no token, its control key): it knows what its
    stations use right now, refuses those, and plans its stations afresh after."""
    import json
    import urllib.parse

    from wavescribe.agent.client import Client, Refused, Unreachable

    url = holder.get("url")
    if not isinstance(url, str) or not url:  # `listen`, or a serve still starting
        command = holder.get("command")
        command = command if isinstance(command, str) else "serve"
        pid = f" (pid {holder['pid']})" if isinstance(holder.get("pid"), int) else ""
        raise _NoRemoval(
            1,
            f"`{typed(command)}` is running in this home{pid} and may be using "
            "these models: stop it first, then remove them",
        )
    client = Client(url)

    def ask(method: str, path: str) -> Any:
        try:
            with client.open(method, "/api/v1" + path, control=True) as resp:
                return json.loads(resp.read())
        except Unreachable:
            why = f"Wavescribe runs in this home at {url} but doesn't answer: try again in a "
            raise _NoRemoval(1, why + "moment, or stop it, then remove them") from None

    try:
        if args.all:
            models = ask("GET", "/models")["models"]
            ids = [m["id"] for m in models if m["installed"] and m.get("removable", True)]
            if not ids:
                raise _NoRemoval(0, "No model is installed: nothing to remove.")
        else:
            ids = list(dict.fromkeys(args.ids))
        found = []
        for i in ids:
            try:
                found.append(ask("GET", f"/models/{urllib.parse.quote(i, safe='')}/remove"))
            except Refused as e:
                if e.code != "not_found":
                    raise
                said = f"There is no model {i!r}: `{typed('models list')}` lists them"
                raise _NoRemoval(1, said + "; nothing was removed") from None
    except Refused as e:
        raise _NoRemoval(1, e.message) from None
    if missing := [f["model"] for f in found if not f["on_disk"]]:
        raise _not_installed(missing)
    if busy := [f["refusal"] for f in found if f.get("refusal")]:
        raise _NoRemoval(1, "; ".join(busy) + "; nothing was removed")

    def remove(model_id: str) -> int:
        try:
            return int(
                ask("POST", f"/models/{urllib.parse.quote(model_id, safe='')}/remove")["freed"]
            )
        except Refused as e:  # in use since it was asked: a station started meanwhile
            raise _NoRemoval(1, e.message) from None

    return [(f["model"], f["size"], f["shared"], ", ".join(f["places"])) for f in found], remove


def cmd_models_remove(args: argparse.Namespace) -> int:
    from wavescribe import home

    if args.all == bool(args.ids):
        print("wavescribe: name the models to remove, or give --all (not both)", file=sys.stderr)
        return 2
    holder = home.running()  # a serve or listen in this home: it may use them right now
    try:
        if holder is None:
            removals, remove = _removals_here(args)
        else:
            removals, remove = _removals_on_page(holder, args)
    except _NoRemoval as e:
        print(str(e) if e.code == 0 else f"wavescribe: {e}", file=sys.stderr if e.code else None)
        return e.code
    width = max(len(r[0]) for r in removals)
    for model_id, size, shared, places in removals:
        print(f"{model_id:<{width}}  {size_text(size):>10}  {places}")
        if shared >= 1e6:
            print(
                f"{'':<{width}}  {'':>10}  (another {size_text(shared)} stays: another entry "
                "in the Hugging Face cache has the same files)"
            )
    total = size_text(sum(r[1] for r in removals))
    if not args.yes:
        what = removals[0][0] if len(removals) == 1 else f"these {len(removals)} models"
        try:
            answer = input(f"Remove {what} ({total}{' in all' * (len(removals) > 1)})? [y/N] ")
        except EOFError:  # nobody to ask
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing removed.")
            return 1
    freed, names = 0, []
    for model_id, *_ in removals:
        try:
            freed += remove(model_id)
        except _NoRemoval as e:
            done = f"Removed {', '.join(names)} ({size_text(freed)} freed); " if names else ""
            print(f"wavescribe: {done}{e}", file=sys.stderr)
            return 1
        names.append(model_id)
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    again = typed(f"models fetch {names[0]}" if len(names) == 1 else "models fetch <id>")
    one = "it" if len(names) == 1 else "one"
    print(
        f"Removed {listed}: {size_text(freed)} freed. To download {one} again: {again}, "
        "or under Settings → Languages."
    )
    return 0


def cmd_models_credits(args: argparse.Namespace) -> int:
    from wavescribe.registry import ModelRegistry, credits_markdown

    print(credits_markdown(ModelRegistry.load()), end="")
    return 0


def warn_noncommercial(plan: Plan) -> list[str]:
    """Restricted (non-commercial) models in use: say so every time (LICENSING.md)."""
    nc = plan.noncommercial()
    if nc:
        print(f"# ⚠ non-commercial models active: {', '.join(nc)}", file=sys.stderr)
    return nc


@holds("listen")
def cmd_listen(args: argparse.Namespace) -> int:  # noqa: C901 - the command's options and stations read in order
    from wavescribe import build
    from wavescribe.asr.recheck import wanted as recheck_wanted
    from wavescribe.config import no_stations_hint, read_stations
    from wavescribe.log import setup_logging
    from wavescribe.pipeline import plan_models
    from wavescribe.radio.policies import Policies
    from wavescribe.registry import ModelRegistry
    from wavescribe.settings import Settings, apply_radio_policies, effective_config
    from wavescribe.sources.stream import StreamSource

    setup_logging(LOG_DIR, console_level=logging.INFO if args.verbose else logging.WARNING)
    keep_private()  # what an earlier Wavescribe kept with wider rights
    settings = Settings()
    page = settings.data
    # Listen runs no job in another place, but a key given in the environment is taken out
    # all the same, before it starts any program.
    build.open_keys(settings.path.parent, page)
    # The stations file's stations and the ones added on the page, as serve has them.
    config, errors = effective_config(read_stations(args.config), page)
    policies = Policies()  # what is kept of radio that isn't broadcast
    apply_radio_policies(config, page, policies)
    # `wavescribe radio tune` passes a station it made for one frequency.
    tuned = getattr(args, "tuned_stations", None)
    if not tuned and not config.stations:
        print(f"wavescribe: {no_stations_hint()}", file=sys.stderr)
        return USAGE
    for sid in args.stations if not tuned else ():
        if sid in errors:
            print(f"# page change to {sid} not applied: {errors[sid]}", file=sys.stderr)
    stations = tuned or [config.get(sid) for sid in args.stations]
    if args.source and len(stations) != 1:
        raise ValueError("--source needs exactly one station")
    for s in stations:  # `listen` prints what is transcribed here, and these never are
        if s.remote:
            raise ValueError(
                f"station {s.id!r} is transcribed by another Wavescribe, not on this machine; "
                f"read it on the page ({typed('serve')})"
            )
        if not s.transcribe:
            raise ValueError(
                f"station {s.id!r} is only listened to (transcribe = false), so there is no "
                f"text to print; hear it on the page ({typed('serve')}) or set transcribe = true"
            )
        if s.out_of_reach and not args.source:  # before the models load, which takes a while
            raise ValueError(f"station {s.id!r}: {s.out_of_reach}")
    tuning = None
    if args.source and args.source.startswith("sdr:"):
        from dataclasses import replace

        from wavescribe.config import parse_sdr_source, radio_policy

        # The region chosen on the page counts here too, over the stations file's.
        region = (Settings().data.get("radio") or {}).get("region") or config.radio_region
        # A station `radio tune` made is tuned as it made it, its receiver's gain too.
        made = tuned[0].sdr if tuned else None
        if made is None:
            from urllib.parse import urlsplit

            from wavescribe.radio.cli import read_tuner

            if serial := urlsplit(args.source).path.partition("/")[0]:
                rid = next((d.id for d in config.devices if d.serial == serial), "")
                read_tuner(serial, rid)  # where it isn't known yet, so it is judged by what it is
        tuning = made if made is not None else parse_sdr_source(args.source, region)
        # The frequency's class, not the configured station's, decides what is kept.
        privacy, band = radio_policy(tuning.freq_hz, tuning.mode, region, True, args.source)
        stations = [replace(stations[0], sdr=tuning, privacy=privacy, band=band)]
    elif args.source and stations[0].sdr is not None:
        from dataclasses import replace

        # A file or a stream given for a radio station is not what its receiver hears: its
        # lines keep the station's class (and so what is kept of them), but no receiver and no
        # frequency, so nothing reads them as heard on the air here.
        stations = [replace(stations[0], sdr=None, receiver=None, pin=False, out_of_reach=None)]

    # Before the models load, which takes a while: the tools the sources run.
    import shutil

    if args.source:
        sdr, stream = tuning is not None, tuning is None
    else:
        sdr, stream = any(s.sdr for s in stations), any(not s.sdr for s in stations)
    needed = [("rtl_sdr", "brew install librtlsdr")] if sdr else []
    needed += [("ffmpeg", "brew install ffmpeg")] if stream else []
    for tool, how in needed:
        if shutil.which(tool) is None:
            raise ValueError(f"{tool} isn't installed, and the stations need it ({how})")

    plan = plan_models(
        ModelRegistry.load(),
        stations,
        translate=not args.no_translate,
        asr_model=args.asr,
        mt_model=args.translator,
        use_gate=not args.no_gate,
        recheck=recheck_wanted(page),  # [asr] recheck in config/ui.toml, as serve reads it
    )
    warn_noncommercial(plan)
    for s in stations:
        entry = plan.asr[s.id][0]
        targets = (",".join(s.translation_targets) if plan.mt else "") or "none"
        print(f"# {s.id}: {s.language} -> asr {entry.id} -> {targets}", file=sys.stderr)
    print("# loading models...", file=sys.stderr)

    factory = None
    if tuning is not None:
        from wavescribe.sources.sdr import SdrChannelSource

        factory = lambda st: SdrChannelSource(st.id, tuning)  # noqa: E731
    elif args.source:
        factory = lambda st: StreamSource(st.id, args.source, realtime=args.realtime)  # noqa: E731

    store = open_store(args, policies)  # one for all listen builds: those applied above
    printer = ResultPrinter()
    if store is not None:
        for s in stations:
            store.add_station(s)
        store.keep_pruned()  # as under serve: what is due goes while nothing is said, too
    names = {s.id: s.name for s in config.stations}
    clock = Clock()
    alerter = open_alerter(
        args, names, store, on_alert=printer.on_alert, clock=clock, policies=policies
    )
    pipeline = build.open_pipeline(
        stations,
        plan,
        build.Bus(store, alerter, finished=(printer,)),
        source_factory=factory,
        clock=clock,
        policies=policies,
    )
    if alerter is not None:
        build.connect_alerter(alerter, pipeline, lambda: stations)
    from wavescribe.radio.watch import subscribe

    keep_catches = subscribe(store.add_catch) if store is not None else None  # a watch's
    try:
        pipeline.run(duration=args.duration)
    finally:
        if alerter is not None:
            alerter.close()
        if keep_catches is not None:
            keep_catches()
        if store is not None:
            store.close()
    return 0


def source_arg(text: str) -> str:
    """``listen --source``: an address (``https://…``, ``sdr:…``) as given; a file absolute
    against the folder the command was started in, as every path given is."""
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]+:", text):
        return text
    return str(given_path(text))


def process_id(value: str) -> int:
    """A process id for ``--parent-pid``: a whole number above 1."""
    try:
        pid = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a process id") from None
    if pid < 2:
        raise argparse.ArgumentTypeError(f"{pid} isn't a process id serve can follow")
    return pid


USAGE = 2  # a command line, or a stations, alerts or settings file, that can't be used
PORT_TAKEN = 4  # serve's exit code when its fixed --port is taken
NEWER_DATA = 5  # the data was written by a newer Wavescribe, which this one can't read


def _port_taken(port: int, host: str) -> int:
    """Says who has ``port`` (``doctor.port_taken``) and gives serve's exit code for it."""
    from wavescribe.doctor import port_taken

    print(f"wavescribe: {port_taken(port, host)}", file=sys.stderr)
    return PORT_TAKEN


def _no_port(e: OSError) -> int:
    """``--port auto`` found no free port at all, even one the system picked."""
    print(f"wavescribe: {e}", file=sys.stderr)
    return 1


@holds("serve")
def cmd_serve(args: argparse.Namespace) -> int:  # noqa: C901 - the command's options and starting steps read in order
    import webbrowser

    from wavescribe import damaged
    from wavescribe import ready as ready_file
    from wavescribe.alerts import resolve_alerts_path
    from wavescribe.app import App
    from wavescribe.config import (
        ConfigError,
        StationsConfig,
        read_stations,
        resolve_stations_path,
    )
    from wavescribe.log import setup_logging
    from wavescribe.radio.policies import Policies
    from wavescribe.registry import ModelRegistry
    from wavescribe.settings import Settings
    from wavescribe.web.ports import WILDCARD, AutoPort, PortInUseError, choose
    from wavescribe.web.server import (
        access_line,
        check_port,
        look_up_lan,
        reachable_urls,
        serve,
    )

    if args.parent_pid is not None:
        ended = f"process {args.parent_pid} (--parent-pid) ended"
        ready_file.watch_parent(args.parent_pid, lambda: stop_by_itself(ended))
    setup_logging(LOG_DIR, console_level=logging.INFO if args.verbose else logging.WARNING)
    keep_private()  # what an earlier Wavescribe kept with wider rights
    from wavescribe.service import LOG_NAME, watch_log

    watch_log(LOG_DIR / LOG_NAME)  # run as the service: keep its log bounded
    try:
        base = read_stations(args.config)  # none in a new home: the page adds them
    except ConfigError as e:
        path = resolve_stations_path(args.config)
        if not path.exists():  # (a --config that names no file: a typo, refused)
            print(f"wavescribe: {e}", file=sys.stderr)
            return USAGE
        # A person's file: never touched. What it holds waits until it is corrected.
        damaged.by_hand(
            path,
            e.__cause__ or e,
            "Wavescribe started without the stations and receivers it lists",
            name="the stations file",
        )
        base = StationsConfig(stations=(), path=path)
    settings = Settings(args.settings, set_aside=True)
    host = "0.0.0.0" if args.lan else args.host
    asked: int | AutoPort = args.port  # port_spec: a number, or auto
    auto = asked if isinstance(asked, AutoPort) else None
    try:  # before loading anything
        if isinstance(asked, AutoPort):
            port = choose(host, asked)
        else:
            check_port(host, asked)
            port = asked
    except PortInUseError as e:
        return _no_port(e) if isinstance(asked, AutoPort) else _port_taken(asked, host)
    if host in WILDCARD:
        look_up_lan()  # while the stations load: the start says the addresses, never waits
    # What is kept of each kind of radio and what leaves: one for the store and the app, which
    # puts the settings in effect in it (App.policies).
    policies = Policies()
    store = open_store(args, policies)
    try:
        app = App(
            base,
            settings,
            ModelRegistry.load(),
            translate=not args.no_translate,
            asr_model=args.asr,
            mt_model=args.translator,
            use_gate=not args.no_gate,
            store=store,
            alerts_path=args.alerts,
            alerts_enabled=not args.no_alerts and resolve_alerts_path(args.alerts) is not None,
            host=host,
            port=port,
            start=args.stations or None,
            policies=policies,
        )
        for sid in args.stations:
            app.config.get(sid)  # fail early on a typo
    except ConfigError as e:  # alerts.toml, or a station named here that isn't one
        print(f"wavescribe: {e}", file=sys.stderr)
        if store is not None:
            store.close()
        return USAGE
    app.keep_finds_pruned()  # private radio an earlier run wrote, when it is no longer kept
    ready_path = args.ready_file or Path.cwd() / READY_PATH
    for wrong in damaged.view():  # said on the page and in Health too
        print(f"# {wrong['said']}", file=sys.stderr)
    for sid, reason in app.unavailable.items():
        print(f"# {sid}: unavailable ({reason})", file=sys.stderr)
    for sid, reason in app.config_errors.items():
        print(f"# page change to {sid} not applied: {reason}", file=sys.stderr)
    warn_noncommercial(app.plan)
    if app.alerter is not None:
        print(f"# alerts: {rule_counts(app.alerter.config.rules)}", file=sys.stderr)

    def ready(url: str) -> None:
        from wavescribe.home import note_page

        note_page(url)  # in the home's lock file, for whoever finds the home taken
        try:
            ready_file.write(
                ready_path,
                ready_file.fields(
                    host=host, port=app.port, started=app.started_at, home=Path.cwd()
                ),
            )
        except OSError as e:
            from wavescribe.home import FolderUnusable

            if args.ready_file is None:  # the data folder's own: say what is wrong with it
                raise FolderUnusable(ready_path.parent, e) from e
            raise RuntimeError(f"can't write the ready file {ready_path}: {e.strerror or e}") from e
        print(f"Wavescribe is running at {url}  (Ctrl-C to stop)", file=sys.stderr)
        shown = reachable_urls(host, app.port)
        for lan in shown:  # bound to one address: that one alone
            print(f"  on the LAN (read-only): {lan}", file=sys.stderr)

        def said_later() -> None:  # the addresses a slow lookup brings, once it does
            for lan in reachable_urls(host, app.port, wait=None):
                if lan not in shown:
                    print(f"  on the LAN (read-only): {lan}", file=sys.stderr)

        if host in WILDCARD:
            threading.Thread(target=said_later, daemon=True, name="lan-lines").start()
        print(
            access_line(
                host,
                behind_proxy=args.behind_proxy,
                public_read=args.public_read,
                remote_ask=args.allow_remote_ask,
            ),
            file=sys.stderr,
        )
        from wavescribe import terms

        if terms.ENFORCED and not terms.state(app.settings)["accepted"]:
            print(
                f"Nothing receives, downloads or sends until the terms of use are accepted, "
                f"on the page or in the Terminal: {terms.needed_words(terms.record())}",
                file=sys.stderr,
            )
        if args.open:
            webbrowser.open(url)

    from wavescribe.control import load_key

    try:
        serve(
            app,
            host=host,
            port=port,
            on_ready=ready,
            behind_proxy=args.behind_proxy,
            public_read=args.public_read,
            remote_ask=args.allow_remote_ask,
            control_key=load_key(DATA_DIR, create=True),
            auto=auto,
        )
    except PortInUseError as e:  # taken while the stations loaded
        return _port_taken(port, host) if auto is None else _no_port(e)
    finally:
        ready_file.remove(ready_path)  # whatever the way it stops, once the page doesn't listen
        if app.alerter is not None:
            app.alerter.close()
        if store is not None:
            store.close()
    return 0


def open_alerter(
    args: argparse.Namespace,
    station_names: dict[str, str],
    store: Store | None,
    on_alert: Callable[[dict[str, Any]], None] | None = None,
    clock: Callable[[], float] = time.time,
    policies: Policies | None = None,
) -> Alerter | None:
    """Keyword alerts from config/alerts.toml (or its example) unless ``--no-alerts``, quoting
    what ``policies`` let them (the store's when None)."""
    if args.no_alerts:
        return None
    from wavescribe.build import open_alerter as build_alerter

    config, path = _alert_config(args.alerts)
    if config is None:
        print(
            "# alerts: off (no config/alerts.toml and no rules made on the page)", file=sys.stderr
        )
        return None
    lists = ", ".join(sorted(config.rules.packs)) or "none"
    # Only serve runs the LLM that reads the text for LLM rules.
    unchecked = "; LLM rules are checked under serve only" if config.rules.llm_rules else ""
    print(
        f"# alerts: {rule_counts(config.rules)} ({path or 'the page'}, with the page's "
        f"changes){unchecked}; topic word lists: {lists}",
        file=sys.stderr,
    )
    return build_alerter(
        config,
        store=store,
        station_names=station_names,
        clock=clock,
        on_alert=on_alert,
        policies=policies,
    )


def rule_counts(rules: Any) -> str:
    """How many rules there are of each kind, as serve and listen say when they start."""
    return (
        f"{len(rules.rules)} keyword, {len(rules.llm_rules)} LLM and "
        f"{len(rules.station_rules)} station rules"
    )


def _alerts_replay(args: argparse.Namespace, db: Path) -> int:
    from wavescribe.alerts.replay import replay
    from wavescribe.store import Store

    config, path = _alert_config(args.alerts, args.settings)
    if config is None:
        print(
            "wavescribe: no alert rules (config/alerts.toml, or rules made on the page)",
            file=sys.stderr,
        )
        return 1
    logging.getLogger("wavescribe.alerts").setLevel(logging.ERROR)  # no "alert" log lines
    store = Store(db)
    try:
        since = time.time() - args.hours * 3600 if args.hours else None
        report = replay(config, store.transcripts(since=since))
    finally:
        store.close()
    print(
        f"{report.utterances} utterances over {report.hours:.1f} h, rules from {path or 'the page'}"
    )
    per_day = 24 / report.hours if report.hours else 0.0
    sev = report.by_severity()
    print("alerts: " + (", ".join(f"{n} {s}" for s, n in sev.items() if n) or "none"))
    if per_day:
        print(_announced_per_day(config.actions, sev, per_day))
    for (s, rule), n in sorted(report.announced.items(), key=lambda kv: -kv[1]):
        terms = report.terms[rule]  # an announced rule's hits were counted with their terms
        top = ", ".join(f"{t} x{c}" for t, c in terms.most_common(5))
        print(f"  {n:4} {s:<8} {rule:<22} hits {report.hits[rule]:<4} {top}")
    if args.examples:
        print()
        for t, s, rule, terms, quote in report.examples[-args.examples :]:
            stamp = local_time(t, "%m-%d %H:%M")
            print(f"{stamp} {s:<8} {rule:<22} {','.join(terms)}: {quote[:110]}")
    return 0


def _announced_per_day(
    actions: dict[str, tuple[str, ...]], by_severity: dict[str, int], per_day: float
) -> str:
    """How many alerts a day would reach someone (a notification, a voice, a webhook), as the
    rules' severities are set to deliver them; the rest are only logged."""
    loud = [s for s, n in by_severity.items() if n and set(actions.get(s, ())) - {"log"}]
    quiet = [s for s, n in by_severity.items() if n and s not in loud]
    out = f"announced: {sum(by_severity[s] for s in loud) * per_day:.1f} alerts a day"
    if loud:
        out += f" ({', '.join(loud)})"
    if quiet:
        out += f"; only logged: {', '.join(quiet)}"
    return out


def _alert_config(explicit: Path | None, settings: Path = SETTINGS_PATH) -> tuple[Any, Path | None]:
    """The rules `wavescribe serve` runs: alerts.toml (or its example) with the page's changes
    from ``settings`` (config/ui.toml) laid over it (its own rules, file rules it switched off,
    its delivery settings). (None, None) when there is neither."""
    from wavescribe.alerts import DEFAULT_KEYWORDS_DIR
    from wavescribe.build import alert_file, alert_rules
    from wavescribe.settings import Settings

    page = Settings(settings).get("alerts") or {}
    raw, path = alert_file(explicit, stand_in=False)
    if path is None and not page.get("rule"):
        return None, None
    return alert_rules(raw, path, page, DEFAULT_KEYWORDS_DIR), path


def _notify_test_running() -> dict[str, Any] | None:
    """The test notification shown by the Wavescribe running on this machine, the way it shows
    a real alert (by the Mac app while the app shows them, by nobody while the person turned
    them off): its answer (``POST /api/v1/notify/test``), or None when none answers here."""
    from wavescribe.agent.client import Client, Refused, Unreachable
    from wavescribe.agent.home_cli import own_url
    from wavescribe.control import is_local_url

    url = own_url()
    if not is_local_url(url):
        return None
    try:
        answer = Client(url).post("/api/v1/notify/test", {})
    except (Unreachable, Refused):
        return None
    return answer if isinstance(answer, dict) else None


def cmd_alerts(args: argparse.Namespace) -> int:  # noqa: C901 - one branch for each `alerts` subcommand
    from wavescribe.store import Store

    if args.alerts_command == "check":
        config, _ = _alert_config(args.alerts, args.settings)
        if config is None:
            print(
                "wavescribe: no alert rules (config/alerts.toml, or rules made on the page)",
                file=sys.stderr,
            )
            return 1
        text = " ".join(args.text)
        hits = config.rules.evaluate(text, args.language)
        for h in hits:
            marked = text
            for a, b in sorted(h.spans, reverse=True):
                marked = f"{marked[:a]}[{marked[a:b]}]{marked[b:]}"
            print(f"{h.severity:<8} {h.rule_id:<20} {marked}")
            print(f"{'':<29} actions: {', '.join(config.actions.get(h.severity, ())) or 'none'}")
        if not hits:
            print("no rule matches", file=sys.stderr)
            if config.rules.pack_for(args.language) is None:
                from wavescribe.languages import language_name, primary_subtag

                code = primary_subtag(args.language)
                print(
                    f"(rules that use topics have no word list in {language_name(code)}, "
                    f"config/keywords/{code}.toml; rules with their own words still apply)",
                    file=sys.stderr,
                )
        return 0 if hits else 1

    if args.alerts_command == "test":
        from wavescribe.alerts.actions import platform_actions

        config, _ = _alert_config(args.alerts, args.settings)  # with the page's voices
        actions = platform_actions()
        installed = actions.voices()
        from wavescribe.alerts import sound as sounds
        from wavescribe.alerts.actions import ActionError, Notice

        shown = _notify_test_running()
        if shown is None and not getattr(actions, "shows", True):  # nothing here shows them
            from wavescribe.alerts.actions import LOGGED_ONLY

            actions.notify(
                "Wavescribe test", "Alerts can reach this screen.", notice=Notice("test")
            )
            print(f"no notification on screen: {LOGGED_ONLY}")
        elif shown is None:  # no Wavescribe here: this command posts it itself
            # As a high alert sounds; a choice of none sends it silent
            sound = (
                config.sound_for("high") if config else sounds.for_severity(sounds.DEFAULT, "high")
            )
            actions.notify(
                "Wavescribe test",
                "Alerts can reach this screen.",
                sound=sound,
                notice=Notice("test"),
            )
            quiet = " (without a sound: the alert sound is none)" if sound is None else ""
            print(f"notification sent{quiet} (check the top right of the screen)")
        elif shown.get("shown_by") == "nobody":
            print(f"no notification: {shown.get('why') or 'nobody showed it'}")
        elif shown.get("logged_only"):
            print(f"no notification on screen: {shown.get('why') or 'it was only logged'}")
        else:
            by = " by the Mac app" if shown.get("shown_by") == "app" else ""
            print(
                f"notification sent through the Wavescribe running here{by} "
                "(check the top right of the screen)"
            )
        for lang, voice in config.voices.items() if config else []:
            if args.language and lang != args.language:
                continue
            if installed is not None and voice.voice not in installed:
                where = "System Settings > Accessibility > Spoken Content > Manage voices"
                print(f"{lang}: voice {voice.voice!r} is NOT installed ({where})")
                continue
            try:
                actions.speak(voice.voice, voice.fallback)
            except ActionError as e:  # no speech here (no `say`): each voice says so, and on
                print(f"{lang}: can't speak with {voice.voice} here: {e}")
                continue
            print(f"{lang}: spoke with {voice.voice}: {voice.fallback}")
        return 0

    path = DATA_DIR / "wavescribe.db"
    if not path.exists():
        print(f"wavescribe: nothing stored yet ({path} doesn't exist)", file=sys.stderr)
        return 1
    if args.alerts_command == "replay":
        return _alerts_replay(args, path)
    store = Store(path)
    try:
        if args.alerts_command == "cap":
            from wavescribe.alerts.cap import to_cap

            alert = store.alert(args.id)
            if alert is None:
                print(f"wavescribe: no alert {args.id}", file=sys.stderr)
                return 1
            # Named as the feed and the webhooks name them: a CAP reader shows the name.
            stations, _ = event_context(store, args.config)
            print(to_cap(alert, station_names={sid: s.name for sid, s in stations.items()}))
            return 0
        context = event_context(store, args.config) if args.json else None
        alerts = store.alerts(limit=args.limit)
        if context is not None:
            from wavescribe.events import alert_event
            from wavescribe.web.feed import CONTEXT

            def event(a: dict[str, Any], *named: Any) -> dict[str, Any]:
                # With the utterances just before it on its station, as the feed has it.
                seg = a.get("segment_id")
                before = store.context(seg, before=CONTEXT, after=0) if seg is not None else []
                return alert_event(a, *named, context=[u for u in before if u["id"] != seg])

            print_events(reversed(alerts), event, context)
            return 0
        for a in reversed(alerts):
            stamp = local_time(a["first_at"], "%Y-%m-%d %H:%M")
            more = f" (+{a['mentions'] - 1})" if a["mentions"] > 1 else ""
            where = ",".join(a["stations"])
            print(
                f"#{a['id']:<5} [{stamp}] {a['severity']:<8} {a['rule']:<18} {where:<12} "
                f"{a['status']:<9} {a['quote'][:70]}{more}"
            )
        if not alerts:
            print("no alerts yet", file=sys.stderr)
        return 0
    finally:
        store.close()


def open_store(args: argparse.Namespace, policies: Policies | None = None) -> Store | None:
    """The SQLite store (and audio archive) unless ``--no-store``, keeping what ``policies``
    say of each kind of radio."""
    if args.no_store:
        return None
    from wavescribe import build

    return build.open_store(
        DATA_DIR,
        audio_days=args.audio_days,
        audio_max_gb=args.audio_max_gb,
        text_days=args.text_days,
        policies=policies,
    )


def event_context(store: Store, stations_file: Path | None) -> tuple[dict[str, Any], dict]:
    """The stations and node that stored utterances and alerts are printed with (``--json``),
    as the feed sends them.

    Stations are named as a running server names them: the stations file (``stations_file``,
    else the one serve reads by default) with the page's changes. One that file doesn't have,
    because there is none here or the station has gone from it, is named as the store kept it
    when Wavescribe last started it, with the class its newest line was heard under; one the
    store doesn't know either, by its id, as the feed names one it doesn't know. A stations
    file asked for by name that can't be read is an error. There is no URL, so no audio links:
    nothing here knows the address a server would be reached at."""
    from wavescribe.config import ConfigError, read_stations
    from wavescribe.events import NODE_ID
    from wavescribe.settings import Settings, effective_config

    try:
        page = Settings().data
    except ConfigError:  # a broken config/ui.toml: no page changes
        page = {}
    stations: dict[str, Any] = dict(store.stations())
    try:
        config, _ = effective_config(read_stations(stations_file), page)
    except ConfigError:
        if stations_file is not None:
            raise
    else:
        stations.update({s.id: s for s in config.stations})
    node = page.get("node") or {}
    sender = {"name": node.get("name") or "wavescribe", "url": None}
    if isinstance(node.get("id"), str) and NODE_ID.fullmatch(node["id"]):
        sender["id"] = node["id"]  # as the running Wavescribe sends it; none before its first start
    return stations, sender


def print_events(
    rows: Iterable[dict[str, Any]],
    event: Callable[..., dict[str, Any]],
    context: tuple[dict[str, Any], dict],
) -> None:
    """Stored utterances or alerts as the feed sends them, one JSON object a line, with the
    stations and node of ``event_context``."""
    from wavescribe.events import to_json

    for row in rows:
        print(to_json(event(row, *context)))


def cmd_search(args: argparse.Namespace) -> int:
    from wavescribe.store import HIT_END, HIT_START, Store

    if not " ".join(args.query).strip(' "\u201c\u201d\u201e\u00ab\u00bb*'):
        print(
            f"wavescribe: give words to search for, e.g. {typed('search flood')}", file=sys.stderr
        )
        return 2
    path = DATA_DIR / "wavescribe.db"
    if not path.exists():
        print(f"wavescribe: nothing stored yet ({path} doesn't exist)", file=sys.stderr)
        return 1
    store = Store(path)
    try:
        context = event_context(store, args.config) if args.json else None
        hits = store.search(" ".join(args.query), station_id=args.station, limit=args.limit)
    finally:
        store.close()
    if context is not None:
        from wavescribe.events import utterance_event

        print_events(reversed(hits), utterance_event, context)
        return 0 if hits else 1
    bold, plain = ("\033[1m", "\033[0m") if sys.stdout.isatty() else ("[", "]")
    for h in reversed(hits):  # oldest first, so the newest ends up next to the prompt
        stamp = local_time(h["t_start"], "%Y-%m-%d %H:%M")
        snippet = h["snippet"].replace(HIT_START, bold).replace(HIT_END, plain)
        print(f"[{stamp}] {h['station']:<10} {_lang(h['field_lang'])}  {snippet}")
    if not hits:
        print("no matches", file=sys.stderr)
    return 0 if hits else 1


def cmd_recent(args: argparse.Namespace) -> int:
    """The last lines written down, newest last, from the store, as ``search`` reads it: with
    Wavescribe running or not."""
    from wavescribe.store import Store

    path = DATA_DIR / "wavescribe.db"
    if not path.exists():
        print(f"wavescribe: nothing stored yet ({path} doesn't exist)", file=sys.stderr)
        return 1
    store = Store(path)
    try:
        context = event_context(store, args.config) if args.json else None
        rows = store.latest(station_ids=args.stations, since=args.since, limit=args.limit)
    finally:
        store.close()
    if context is not None:
        from wavescribe.events import utterance_event

        print_events(rows, utterance_event, context)
    else:
        for u in rows:
            head = f"[{local_time(u['t_start'], '%Y-%m-%d %H:%M:%S')}] {u['station']:<10}"
            print(f"{head} {_lang(u['language'])}  {u['text']}")
            for lang, translated in u["translations"].items():
                print(f"{'':<{len(head)}} {_lang(lang)}  {translated}")
    if not rows:
        on = f" on {', '.join(args.stations)}" if args.stations else ""
        since = f" since {local_time(args.since, '%Y-%m-%d %H:%M')}" if args.since else ""
        print(f"nothing written down{on}{since}", file=sys.stderr)
    return 0 if rows else 1


def cmd_record(args: argparse.Namespace) -> int:
    import wave

    import numpy as np

    from wavescribe.audio import SAMPLE_RATE
    from wavescribe.config import read_stations
    from wavescribe.settings import Settings, effective_config
    from wavescribe.sources.stream import StreamSource

    # A station from the stations file or one added on the page, as serve has them.
    config, _ = effective_config(read_stations(args.config), Settings().data)
    station = config.get(args.station)
    url = station.stream or station.stream_hls
    if not url:
        raise ValueError(f"station {station.id!r} has no stream URL")
    stamp = time.strftime("%Y%m%d-%H%M")
    out = args.out or DATA_DIR / "bakeoff" / f"{station.id}-{stamp}.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    target = int(args.minutes * 60 * SAMPLE_RATE)
    written = 0
    print(f"recording {station.id} for {args.minutes} min -> {out} (local only, never commit)")
    source = StreamSource(
        station.id, url, accept_invalid_certificate=station.accept_invalid_certificate
    )
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        for chunk in source:
            part = chunk.samples[: target - written]
            w.writeframes((np.clip(part, -1, 1) * 32767).astype("<i2").tobytes())
            written += len(part)
            if written >= target:
                source.close()
    return 0


class ResultPrinter:
    """`[HH:MM:SS] station  lang  text`, with each translation on its own line underneath.

    Words that tripped an alert rule are marked (bold on a terminal, [brackets] otherwise), and
    each alert prints one `!!` line when it goes out (``on_alert``).
    """

    def __init__(self, tty: bool | None = None) -> None:
        self._lock = threading.Lock()
        tty = sys.stdout.isatty() if tty is None else tty
        self._on, self._off = ("\033[1;31m", "\033[0m") if tty else ("[", "]")
        self._announced: set[tuple] = set()

    def _marked(self, text: str, hits: list) -> str:
        spans = sorted({s for h in hits for s in h.spans})
        out, pos = [], 0
        for a, b in spans:
            if a < pos:
                continue
            out += [text[pos:a], self._on, text[a:b], self._off]
            pos = b
        return "".join(out) + text[pos:]

    def __call__(self, result: Result) -> None:
        text = result.transcript.text
        if not text:
            return
        stamp = time.strftime("%H:%M:%S", time.localtime(result.utterance.t_start))
        who = result.station.id
        if result.utterance.freq_hz:  # a watch's: the channel it was caught on
            from wavescribe.radio.bandplan import mhz_text

            who = mhz_text(result.utterance.freq_hz / 1e6)
        head = f"[{stamp}] {who:<10}"
        shown = self._marked(text, result.hits) if result.hits else text
        lines = [f"{head} {_lang(result.transcript.language)}  {shown}"]
        lines += [
            f"{'':<{len(head)}} {_lang(lang)}  {translated}"
            for lang, translated in result.translations.items()
        ]
        with self._lock:
            print("\n".join(lines), flush=True)

    def on_alert(self, alert: dict) -> None:
        """Alerter observer: one line per announcement (not per mention or translation)."""
        if alert["status"] in ("pending", "covered"):
            return
        key = (alert["rule"], alert["first_at"], alert["delivered_severity"])
        if key in self._announced:
            return
        self._announced.add(key)
        stamp = time.strftime("%H:%M:%S", time.localtime(alert["last_at"]))
        said = next(iter(alert["summaries"].values()), None) or alert["quote"]
        trouble = "" if alert["status"] in ("delivered", "logged") else f" ({alert['status']})"
        where = ",".join(alert["stations"]) + trouble
        line = f"[{stamp}] !! {alert['severity'].upper()} {alert['rule']} {where}: {said}"
        with self._lock:
            print(line, flush=True)


def _lang(tag: str) -> str:
    return tag.split("-")[0].upper().ljust(3)


def add_gate_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--no-gate", action="store_true", help="transcribe songs too (no speech/music gate)"
    )


def add_store_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--no-store", action="store_true", help="don't keep anything in data/wavescribe.db"
    )
    from wavescribe.retention import audio_arg, text_arg

    p.add_argument(
        "--audio-days",
        type=audio_arg,
        default=7.0,
        metavar="DAYS",
        help='keep speech audio this many days (more than 0), or "never": speech audio is not '
        "recorded",
    )
    p.add_argument(
        "--audio-max-gb", type=float, default=2.0, help="cap on the speech audio archive"
    )
    p.add_argument(
        "--text-days",
        type=text_arg,
        default=365.0,
        metavar="DAYS",
        help='keep text and translations this many days (more than 0), or "keep": no age '
        "limit; about 11 GB a year for 4 talk stations",
    )


AGENTS_JSON = (
    "one JSON object per line, for scripts and AI agents (experimental; docs/AGENT_TOOLS.md)"
)


def add_json_arg(
    p: argparse.ArgumentParser,
    help: str = "one JSON object per line, for scripts and AI agents (experimental)",
) -> None:
    p.add_argument("--json", action="store_true", help=help)


def add_names_arg(
    p: argparse.ArgumentParser, default: Any = None, names: str = "`--json` names stations from"
) -> None:
    """--config for the commands that print stored lines with ``--json``: the stations file
    whose names, languages and classes they carry."""
    p.add_argument(
        "--config",
        metavar="FILE",
        type=given_path,
        default=default,
        help=f"the stations file that {names} (default: the one `serve` reads; a station not in "
        "it goes by the name it was stored with)",
    )


def add_settings_arg(p: argparse.ArgumentParser, keeps: str = "its changes") -> None:
    p.add_argument(
        "--settings",
        metavar="FILE",
        type=given_path,
        default=SETTINGS_PATH,
        help=f"where the page keeps {keeps} (default `{SETTINGS_PATH}`)",
    )


def at_least_one(text: str) -> int:
    """An argparse type: a whole number from 1 up."""
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"give a whole number from 1 up, not {text!r}")
    return n


def add_alert_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--alerts", type=given_path, help="alert rules TOML (default: config/alerts.toml)"
    )
    p.add_argument("--no-alerts", action="store_true", help="no keyword alerts")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wavescribe", description=__doc__)
    parser.add_argument("--version", action="version", version=f"wavescribe {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    models = sub.add_parser("models", help="list, download and remove models")
    models_sub = models.add_subparsers(dest="models_command", metavar="ACTION", required=True)
    p = models_sub.add_parser("list", help="show registered models, licences, install state")
    add_json_arg(p)
    p.set_defaults(func=cmd_models_list)
    p = models_sub.add_parser(
        "plan",
        help=f"which models suit this {platform.MACHINE} for what you want, with the choice and "
        "why",
    )
    p.add_argument(
        "--want",
        metavar="WANT",
        required=True,
        choices=("read", "translate", "assist"),
        help="`read` (written down), `translate` (also translated) or `assist` (also summaries "
        "and answers); required",
    )
    p.add_argument(
        "--languages",
        metavar="LANGS",
        required=True,
        help="the languages spoken, comma-separated BCP-47 tags, or `auto` for detected; required",
    )
    p.add_argument(
        "--into", metavar="LANGS", help="the languages to translate into, from `translate` on"
    )
    add_json_arg(
        p, "the plan as one JSON object, as `GET /api/v1/models/plan` gives it (experimental)"
    )
    p.set_defaults(func=cmd_models_plan)
    p = models_sub.add_parser(
        "fetch", help="download models (the only command that downloads by itself)"
    )
    p.add_argument("ids", nargs="*", help="model ids (default: the first model of each chain)")
    p.add_argument(
        "--accept-license",
        metavar="LICENCE",
        help="accept an opt-in or restricted model's licence, by the licence id `models list` "
        "shows",
    )
    p.add_argument("--non-commercial", action="store_true", help=NC_HELP)
    p.set_defaults(func=cmd_models_fetch, network=True, terms_action="download")
    p = models_sub.add_parser("accept", help="accept an opt-in or restricted model's licence")
    p.add_argument("id", help="the model's id, as `models list` shows it")
    p.add_argument(
        "--license",
        metavar="LICENCE",
        required=True,
        help="the licence id, as `models list` shows it (required)",
    )
    p.add_argument("--non-commercial", action="store_true", help=NC_HELP)
    p.set_defaults(func=cmd_models_accept)
    p = models_sub.add_parser("credits", help="attribution for the installed models (Markdown)")
    p.set_defaults(func=cmd_models_credits)
    from wavescribe.agent import home_cli

    p = models_sub.add_parser(
        "recheck",
        help="whether Whisper listens again to lines heard in another language; "
        "on or off switches it, in the Wavescribe running in this home",
    )
    p.add_argument("state", nargs="?", choices=["on", "off"], help="switch it (default: say)")
    add_json_arg(p, "one line: `on`, `model`, `waiting`, `replaced`, `kept`, `skipped`")
    p.set_defaults(func=home_cli.cmd_models_recheck)
    p = models_sub.add_parser(
        "remove", help="delete downloaded models from this disk and say how much that frees"
    )
    p.add_argument("ids", nargs="*", help="model ids, as `models list` shows them")
    p.add_argument(
        "--all", action="store_true", help="every model that is installed, instead of naming them"
    )
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before removing")
    p.set_defaults(func=cmd_models_remove)

    p = sub.add_parser("listen", help="live transcript (and translation) of one or more stations")
    p.add_argument("stations", nargs="+", metavar="STATION", help="station ids from the config")
    p.add_argument(
        "--config",
        metavar="FILE",
        type=given_path,
        help="the stations file (default `config/stations.toml`; a home without one has only the "
        "stations added on the page)",
    )
    p.add_argument("--no-translate", action="store_true", help="transcribe only")
    p.add_argument("--asr", metavar="MODEL", help="ASR model id (default: first in the chain)")
    p.add_argument("--translator", metavar="MODEL", help="translation model id")
    p.add_argument(
        "--duration",
        metavar="SECONDS",
        type=float,
        help="stop after this long (default: until Ctrl-C)",
    )
    p.add_argument(
        "--source",
        type=source_arg,
        help="hear one station from somewhere else: a stream address, an audio file, or a "
        "receiver as `sdr:SERIAL/MHZ[?gain=20&center=MHZ]`. One station only. A file or a stream "
        "given for a radio station keeps its kind of radio, and so what is kept of it, but isn't "
        "stored as heard on a receiver",
    )
    p.add_argument(
        "--realtime",
        action="store_true",
        help="with a file as `--source`: play it at its own pace, not as fast as it reads",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="log pipeline events to stderr")
    add_gate_arg(p)
    add_store_args(p)
    add_alert_args(p)
    p.set_defaults(func=cmd_listen, terms_action="station")

    p = sub.add_parser("serve", help="local web page: pick stations, read and hear live")
    p.add_argument("stations", nargs="*", metavar="STATION", help="stations to start right away")
    p.add_argument(
        "--config",
        metavar="FILE",
        type=given_path,
        help="the stations file (default `config/stations.toml`; a home without one has only the "
        "stations added on the page)",
    )
    p.add_argument(
        "--host",
        metavar="ADDRESS",
        default="127.0.0.1",
        help="the address to listen on (default `127.0.0.1`: this machine only). Another machine "
        "that reaches it reads only, as with `--lan`",
    )
    p.add_argument(
        "--lan",
        action="store_true",
        help="listen on every address, so other devices on the network read along (read-only); "
        "`--host` is then ignored",
    )
    from wavescribe.web.ports import port_spec

    p.add_argument(
        "--port",
        type=port_spec,
        default=8765,
        metavar="PORT",
        help="the page's port (default 8765). Another program listening on it, on any address, "
        "stops `serve` at once with exit code 4. `auto` takes the first port of 8765 to 8784 that "
        "nothing listens on, `auto:N` of N to N+19, and after those one the system picks; the "
        "port taken is in the startup line, never saved",
    )
    p.add_argument(
        "--behind-proxy",
        action="store_true",
        help="a reverse proxy or tunnel forwards to this server: every request counts as another "
        "machine's (read-only, feed tokens required)",
    )
    p.add_argument(
        "--public-read",
        action="store_true",
        help="through a proxy, let anyone read the page (what was said, alerts, audio) without a "
        "feed token",
    )
    p.add_argument(
        "--allow-remote-ask",
        action="store_true",
        help="let other machines ask the local model questions (it is busy meanwhile)",
    )
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p.add_argument(
        "--ready-file",
        type=given_path,
        metavar="PATH",
        help="where to write the ready file (default `data/serve.json` in the home): written once "
        "the page listens, removed when `serve` stops "
        "(docs/FEED.md#starting-wavescribe-from-another-program)",
    )
    p.add_argument(
        "--parent-pid",
        type=process_id,
        metavar="PID",
        help="follow that process: when it ends, `serve` stops as with SIGTERM, with exit code 0; "
        "if it has ended already, `serve` doesn't start",
    )
    add_settings_arg(p)
    p.add_argument("--no-translate", action="store_true", help="transcribe only")
    p.add_argument("--asr", metavar="MODEL", help="ASR model id (default: first in the chain)")
    p.add_argument("--translator", metavar="MODEL", help="translation model id")
    p.add_argument("-v", "--verbose", action="store_true", help="log pipeline events to stderr")
    add_gate_arg(p)
    add_store_args(p)
    add_alert_args(p)
    p.set_defaults(func=cmd_serve)

    alerts = sub.add_parser(
        "alerts",
        help="recent alerts, CAP export, rule and voice checks",
        description="Recent alerts, CAP export, rule and voice checks. Alerts can be missed, "
        "late or wrong: they are a help, never the only warning where safety is at stake.",
    )
    alerts.set_defaults(
        func=cmd_alerts, alerts_command="list", limit=20, alerts=None, settings=SETTINGS_PATH
    )
    add_json_arg(alerts, AGENTS_JSON)
    add_names_arg(alerts, names="`--json` and `cap` take station names from")
    alerts_sub = alerts.add_subparsers(dest="alerts_command", metavar="ACTION")
    p = alerts_sub.add_parser("list", help="the latest alerts (default)")
    p.add_argument(
        "--limit", metavar="N", type=at_least_one, default=20, help="at most this many (default 20)"
    )
    add_json_arg(p, AGENTS_JSON)
    add_names_arg(
        p, default=argparse.SUPPRESS, names="`--json` and `cap` take station names from"
    )  # `alerts --config X list` keeps X
    p = alerts_sub.add_parser("cap", help="one alert as a CAP 1.2 XML document")
    p.add_argument("id", type=int, help="the alert's number, as `alerts list` shows it (#12)")
    p = alerts_sub.add_parser("check", help="which rules a sentence would trigger (dry run)")
    p.add_argument("text", nargs="+", help="the sentence, as it would be said on the radio")
    p.add_argument(
        "--language",
        metavar="TAG",
        required=True,
        help="the sentence's language, as BCP-47 (`es-ES`); required",
    )
    p.add_argument(
        "--alerts",
        metavar="FILE",
        type=given_path,
        help="the alert rules file (default `config/alerts.toml`, else the example)",
    )
    add_settings_arg(p, "its rules and changes")
    p = alerts_sub.add_parser(
        "replay", help="run stored transcripts through the rules: what would have been announced"
    )
    p.add_argument(
        "--alerts",
        metavar="FILE",
        type=given_path,
        help="the rules to try (default `config/alerts.toml`, else the example)",
    )
    add_settings_arg(p, "its rules and changes")
    p.add_argument("--hours", type=float, help="only the last hours (default: everything stored)")
    p.add_argument(
        "--examples", metavar="N", type=int, default=0, help="also show the last N announcements"
    )
    p = alerts_sub.add_parser(
        "rules", help="the rules of the Wavescribe running in this home: on, off or muted"
    )
    add_json_arg(p)
    p.set_defaults(func=home_cli.cmd_alerts_rules)
    p = alerts_sub.add_parser(
        "mute",
        help="mute a rule for a while: its alerts are kept, marked muted, and nothing "
        "of them is announced or sent",
    )
    p.add_argument("rule", help="the rule's id, as `alerts rules` shows it")
    p.add_argument(
        "--for",
        dest="for_",
        required=True,
        choices=list(home_cli.MUTE_FOR),
        help="an hour, until 07:00 the next morning, or until unmuted",
    )
    add_json_arg(p)
    p.set_defaults(func=home_cli.cmd_alerts_mute)
    p = alerts_sub.add_parser("unmute", help="switch a muted rule back on")
    p.add_argument("rule", help="the rule's id, as `alerts rules` shows it")
    add_json_arg(p)
    p.set_defaults(func=home_cli.cmd_alerts_mute)
    p = alerts_sub.add_parser("test", help="send a test notification and speak each voice")
    p.add_argument("--language", metavar="TAG", help="only this voice's language")
    p.add_argument(
        "--alerts",
        metavar="FILE",
        type=given_path,
        help="the alert rules file (default `config/alerts.toml`, else the example)",
    )
    add_settings_arg(p, "its voices and changes")

    from wavescribe.radio.cli import add_parser as add_radio_parser

    add_radio_parser(sub, add_store_args, add_alert_args)

    # Both take serve's options, so they come after it.
    from wavescribe.doctor import add_parser as add_doctor_parser
    from wavescribe.service import add_parser as add_service_parser

    add_service_parser(sub)
    from wavescribe.agent.setup_cli import add_parser as add_setup_parser
    from wavescribe.agent.terms_cli import add_parser as add_terms_parser

    add_terms_parser(sub)
    add_setup_parser(sub)
    add_doctor_parser(sub)

    p = sub.add_parser("search", help="search everything kept, in any language")
    p.add_argument(
        "query",
        nargs="+",
        help="words to find, at the start of a word (*word: anywhere in one); words in double "
        """quotes are a phrase, quoted again for the shell: '"boil water"'""",
    )
    p.add_argument("--station", metavar="ID", help="only this station")
    p.add_argument(
        "--limit", metavar="N", type=at_least_one, default=30, help="at most this many (default 30)"
    )
    add_json_arg(p, AGENTS_JSON)
    add_names_arg(p)
    p.set_defaults(func=cmd_search)

    from wavescribe.digest.cli import since

    p = sub.add_parser(
        "recent", help="the last lines written down, with their translations, newest last"
    )
    p.add_argument(
        "--station",
        dest="stations",
        nargs="+",
        action="extend",
        metavar="ID",
        help="only these stations (their ids); `--station a b` is `--station a --station b`",
    )
    p.add_argument(
        "--limit",
        metavar="N",
        type=at_least_one,
        default=20,
        help="at most this many, the latest (default 20)",
    )
    p.add_argument(
        "--since",
        type=since,
        metavar="TIME",
        help="only lines heard since this time: a time of day like `21:30` (yesterday's when it "
        "is still to come), or seconds since 1970",
    )
    add_json_arg(
        p,
        "one JSON object per line, oldest first, for scripts and AI agents (experimental; "
        "docs/AGENT_TOOLS.md)",
    )
    add_names_arg(p)
    p.set_defaults(func=cmd_recent)

    p = sub.add_parser("record", help="save a station's stream to a local WAV clip")
    p.add_argument("station", help="station id from the config")
    p.add_argument("--minutes", type=float, default=15.0, help="how long to record (default 15)")
    p.add_argument(
        "--out",
        metavar="FILE",
        type=given_path,
        help="where to save it (default `data/bakeoff/<station>-<time>.wav`)",
    )
    p.add_argument(
        "--config",
        metavar="FILE",
        type=given_path,
        help="the stations file (default `config/stations.toml`; a home without one has only the "
        "stations added on the page)",
    )
    p.set_defaults(func=cmd_record, terms_action="listen")

    from wavescribe.agent.cli import add_parser as add_agent_parser
    from wavescribe.agent.home_cli import add_parser as add_home_parser
    from wavescribe.api_cli import add_parser as add_api_parser
    from wavescribe.guide_videos_cli import add_parser as add_videos_parser
    from wavescribe.outside.cli import add_parser as add_jobs_parser
    from wavescribe.token_cli import add_parser as add_token_parser

    add_agent_parser(sub)
    add_home_parser(sub)
    add_token_parser(sub)
    add_api_parser(sub)
    add_jobs_parser(sub)
    add_videos_parser(sub)
    _describe(parser)
    add_home_arg(parser)
    return parser


HOME_HELP = (
    "the folder that keeps Wavescribe's settings (config/) and data (data/), made when "
    "missing (default: $WAVESCRIBE_HOME, else the current folder)"
)


def add_home_arg(parser: argparse.ArgumentParser, *, top: bool = True) -> None:
    """``--home`` on the program and on every command under it, so it goes before or after
    the command's name. Under the top it has no default, so it doesn't undo one given before."""
    if "--home" not in parser._option_string_actions:
        parser.add_argument(
            "--home",
            type=given_path,
            metavar="DIR",
            help=HOME_HELP,
            default=None if top else argparse.SUPPRESS,
        )
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                add_home_arg(child, top=False)


def _describe(parser: argparse.ArgumentParser) -> None:
    """Every command's own --help opens with what it does: its line in the list above it, where
    it has no longer description."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            helps = {a.dest: a.help for a in action._choices_actions}
            for name, child in action.choices.items():
                if not child.description and helps.get(name):
                    text = str(helps[name])
                    child.description = text[0].upper() + text[1:] + "."
                _describe(child)


def install_stop_signals() -> None:
    """Stop cleanly on SIGINT and SIGTERM: workers, ffmpeg and sockets close.

    A process started in the background by a non-interactive shell inherits SIGINT as ignored,
    and Python then installs no Ctrl-C handler. A long run started that way ignores the SIGINT
    meant to end it and goes on for hours. So SIGINT is re-armed explicitly, and SIGTERM
    (launchd, kill) exits through the same cleanup.
    """
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, _on_sigterm)


_stop_code = 143  # SIGTERM's exit code: 0 once serve stops by itself (stop_by_itself)


def _on_sigterm(*_: object) -> None:
    quiet_console(always=False)  # whoever read the output may be gone: the stop mustn't fail
    sys.exit(_stop_code)


def stop_by_itself(why: str | None = None) -> None:
    """Stops as SIGTERM does, through the same cleanup, but with exit code 0: what serve was
    following (``--parent-pid``) ended. Called from any thread."""
    global _stop_code
    _stop_code = 0
    quiet_console(always=True)  # what ended may have read the output, through pipes now broken
    if why:
        logging.getLogger("wavescribe").info("%s: stopping", why)
    os.kill(os.getpid(), signal.SIGTERM)


def quiet_console(*, always: bool) -> None:
    """Points standard output and error at /dev/null, so no write while serve stops can fail:
    ``always``, or only where nobody reads them any more. The log file keeps everything."""
    try:
        fds = [fd for fd in (1, 2) if always or platform.unread(fd)]
        if not fds:
            return
        null = os.open(os.devnull, os.O_WRONLY)
        for fd in fds:
            os.dup2(null, fd)
        os.close(null)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    from wavescribe import home

    parser = build_parser()
    args = parser.parse_args(argv)  # every path given is absolute from here (given_path)
    if args.command is None:
        parser.print_help()
        return 0
    parent = getattr(args, "parent_pid", None) if getattr(args, "func", None) is cmd_serve else None
    # Ended already: nothing to follow, so nothing to start.
    if parent is not None and not platform.process_alive(parent):
        print(
            f"wavescribe: process {parent} (--parent-pid) has ended; not starting",
            file=sys.stderr,
        )
        return 0
    try:
        home.enter(args.home)  # before anything reads or writes a file, or starts a thread
    except home.HomeError as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 2
    install_stop_signals()
    from wavescribe.radio import tuners

    tuners.keep_in(home.DATA_DIR)  # what the receivers said of their tuners, kept in the home
    gated = getattr(args, "terms_action", None)
    if gated:  # until the terms of use are accepted, nothing receives, downloads or processes
        from wavescribe.agent import terms_cli

        if not terms_cli.ensure(gated):
            return 1
    if not getattr(args, "network", False):
        # Offline at runtime: only explicit setup commands may reach the network.
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    lock = None
    try:
        command = getattr(args.func, "holds_home", None)
        if command:  # a command that runs stations: one at a time in a home
            lock = home.hold(command)
        return args.func(args)
    except home.HomeInUse as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, ValueError) as e:
        print(f"wavescribe: {e}", file=sys.stderr)
        return _exit_code(e)
    finally:
        if lock is not None:
            lock.release()


def _exit_code(e: BaseException) -> int:
    """The exit code for an error a command stopped on: ``NEWER_DATA`` for data a newer
    Wavescribe wrote, which starting again won't change (the Mac app then says so rather than
    starting it again), else 1. Only the store raises it, so it is loaded when that is what
    this is."""
    store = sys.modules.get("wavescribe.storage.database")
    return NEWER_DATA if store is not None and isinstance(e, store.NewerData) else 1
