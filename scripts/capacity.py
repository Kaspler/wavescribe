# SPDX-License-Identifier: Apache-2.0
"""How many stations this Mac writes at once, and translates: the measurement behind
``[[measured_capacity]]`` in the models registry (docs/MEASUREMENTS.md, *How the capacity is
measured*).

    uv run python scripts/capacity.py --home <its home> --url http://127.0.0.1:8765/ \\
        --into <language> --stations a,b,c,d,e,f,g,h,i,j --out data/capacity/<name>

It drives a ``wavescribe serve`` that is already running (from a terminal or the app), with
models loaded, in a home of its own whose stations it may switch: talk stations of several
languages, radio stations on the receivers first if there are any, internet streams after.

1. Writing: it runs the first 2 stations, then 4, 6, … (``--step``), translating none. Each step
   is let settle (``--warm``), then sampled every ``--every`` seconds for ``--hold``. A station
   that doesn't connect within a minute is left out and the next one taken.
2. Translating: with the most stations that kept up all running, it translates 1, 2, …
   of them into ``--into`` (stations already in that language are passed over).

A step keeps up when the server's own load says ``ok`` in at least 95 % of samples and never
``overloaded``, no speech was lost to load, the slowest station's text came within
``--wait-p95`` seconds of the segmenter handing its speech over (95th percentile: the queue and
recognition, which grow with load) and the speech queue didn't grow; a translating step, as
well, when no line was lost to load, no station's translation gave way, translations came within
``--translated-p95`` seconds and the translation queue didn't grow. Work dropped for other
reasons (a reply that wasn't a translation, a model that raised) is counted on its own and
doesn't judge a step; from the end of speech to text is recorded and not judged either (long
speech is handed over only at a pause, or split at 20 s but never before 5 s, so up to 15 s
later, whatever the load). It stops a phase
at the first step that doesn't keep up. ``--write-at-least``/``--write-max`` skip writing,
carrying an earlier run's result, and ``--translate-from`` starts translating at that many.

It writes every sample (``samples.csv``), every step's verdict (``steps.json``) and the
``[[measured_capacity]]`` block (``capacity.toml``: ``_max`` where a step failed, ``_at_least``
where every step tried kept up), and puts back at the end, or on Ctrl-C,
which stations ran and what each translated into. It plays nothing and changes no other setting.
Run it alone on the Mac: no test suite, soak or other Wavescribe at the same time.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

OK_SHARE = 0.95  # of a step's samples whose load is ok
CONNECT_S = 60.0  # a station not connected by then is left out
SPEAKING_N = 5  # utterances in the server's last ten minutes: the station speaks
LOAD = ("full", "stale")  # why work is dropped when the Mac can't keep up (pipeline.CAPACITY)
FIELDS = [
    "t",
    "phase",
    "n",
    "translating",
    "load",
    "asr_busy",
    "asr_queue",
    "mt_busy",
    "mt_queue",
    "dropped_asr",
    "dropped_mt",
    "lost_asr",
    "lost_mt",
    "dropped_why",
    "text_p95_max",
    "wait_p95_max",
    "translated_p95_max",
    "paused",
    "connected",
    "speaking",
    "cpu",
    "footprint_mb",
]


@dataclass
class Step:
    """One step: ``n`` stations written, ``k`` of them translated, and whether it kept up."""

    phase: str
    n: int
    k: int
    stations: list[str]
    samples: int = 0
    kept_up: bool = False
    why: list[str] = field(default_factory=list)
    asr_busy: float | None = None
    mt_busy: float | None = None
    speaking: int = 0
    text_p95: float | None = None  # end of speech to text, slowest station: recorded only
    wait_p95: float | None = None  # hand-over to text, slowest station: judged
    dropped: dict[str, int] = field(default_factory=dict)  # "stage:why" during the step


def _rising(values: Sequence[float], slack: float) -> bool:
    """Whether the last third of ``values`` sits over the first third by more than ``slack``."""
    third = len(values) // 3
    if third == 0:
        return False
    head, tail = values[:third], values[-third:]
    return sum(tail) / len(tail) > sum(head) / len(head) + slack


def _grew(rows: Sequence[Mapping[str, Any]], key: str) -> int:
    seen = [r[key] for r in rows if r.get(key) is not None]
    return seen[-1] - seen[0] if seen else 0


def dropped(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The work dropped during a step, by ``stage:why``, from the server's totals since start."""

    def parse(text: str | None) -> dict[str, int]:
        pairs = (x.split("=") for x in (text or "").split(";") if x)
        return {k: int(v) for k, v in pairs}

    seen = [parse(r.get("dropped_why")) for r in rows if r.get("dropped_why") is not None]
    if not seen:
        return {}
    first, last = seen[0], seen[-1]
    return {k: n - first.get(k, 0) for k, n in sorted(last.items()) if n > first.get(k, 0)}


def verdict(
    rows: Sequence[Mapping[str, Any]], *, translating: bool, wait_p95: float, translated_p95: float
) -> list[str]:
    """Why a step didn't keep up, from its samples (none: it kept up)."""
    if not rows:
        return ["no sample was taken"]
    if all(
        r.get("wait_p95_max") is None and r.get("dropped_why") is None
        for r in rows
        if r["load"] != "unreachable"
    ):
        return [
            "the server doesn't say how long text waited or why work was dropped: run a newer serve"
        ]
    why = []
    loads = [r["load"] for r in rows]
    if "overloaded" in loads:
        why.append(f"overloaded in {loads.count('overloaded')} of {len(rows)} samples")
    ok = loads.count("ok") / len(rows)
    if ok < OK_SHARE:
        why.append(f"load ok in only {ok:.0%} of samples")
    if n := _grew(rows, "lost_asr"):
        why.append(f"{n} utterances lost to load")
    slow = max((r.get("wait_p95_max") or 0.0) for r in rows)
    if slow > wait_p95:
        why.append(
            f"text came {slow:.1f} s after the speech was handed over, at the 95th percentile"
        )
    if _rising([r["asr_queue"] or 0 for r in rows], 2):
        why.append("the speech queue kept growing")
    if translating:
        if n := _grew(rows, "lost_mt"):
            why.append(f"{n} lines lost to load (untranslated)")
        if any(r["paused"] for r in rows):
            why.append("a station's translation gave way")
        late = max((r["translated_p95_max"] or 0.0) for r in rows)
        if late > translated_p95:
            why.append(f"translations came {late:.1f} s after speech at the 95th percentile")
        if _rising([r["mt_queue"] or 0 for r in rows], 2):
            why.append("the translation queue kept growing")
    return why


def most(steps: Sequence[Step], phase: str) -> int | None:
    """The most stations (``n``, or ``k`` translating) of the steps that kept up, before the
    first that didn't; None when the first didn't."""
    best = None
    for s in (s for s in steps if s.phase == phase):
        if not s.kept_up:
            break
        best = s.k if phase == "translate" else s.n
    return best


def capacity_toml(
    chip: str,
    memory_gb: float,
    models: Sequence[str],
    write: int,
    translate: int | None,
    measured: str,
    write_floor: bool = False,
    translate_floor: bool = False,
) -> str:
    """The registry's block: each job's figure as ``_max`` (more didn't keep up) or, where
    every step tried kept up (``_floor``), ``_at_least``."""
    lines = [
        "[[measured_capacity]]",
        f"chip = {json.dumps(chip)}",
        f"memory_gb = {memory_gb:g}",
        f"models = {json.dumps(list(models))}",
        f"write_{'at_least' if write_floor else 'max'} = {write}",
    ]
    if translate is not None:
        lines.append(f"translate_{'at_least' if translate_floor else 'max'} = {translate}")
    lines.append(f"measured = {json.dumps(measured)}")
    return "\n".join(lines) + "\n"


def sample(state: Mapping[str, Any], pid: int | None) -> dict[str, Any]:
    """One row from the server's health (``GET /api/v1/health``: its ``pipeline``), and the
    process, when its pid is known."""
    s = state.get("pipeline") or {}
    stations = (s.get("stations") or {}).values()
    lag = (s.get("lag") or {}).values()
    dropped = s.get("dropped") or {}
    why = s.get("dropped_why")  # an older serve gives none

    def worst(key: str) -> float | None:
        return max((x[key] for x in lag if x.get(key) is not None), default=None)

    def lost(stage: str) -> int | None:
        return (
            None if why is None else sum(n for w, n in (why.get(stage) or {}).items() if w in LOAD)
        )

    cpu, footprint = _process(pid)
    return {
        "load": (s.get("load") or {}).get("state"),
        "asr_busy": s.get("asr_busy"),
        "asr_queue": s.get("asr_queue"),
        "mt_busy": s.get("mt_busy"),
        "mt_queue": s.get("mt_queue"),
        "dropped_asr": dropped.get("asr", 0),
        "dropped_mt": dropped.get("mt", 0),
        "lost_asr": lost("asr"),
        "lost_mt": lost("mt"),
        "dropped_why": None
        if why is None
        else ";".join(
            f"{st}:{w}={n}" for st, ws in sorted(why.items()) for w, n in sorted(ws.items())
        ),
        "text_p95_max": worst("text_p95"),
        "wait_p95_max": worst("wait_p95"),
        "translated_p95_max": worst("translated_p95"),
        "paused": sum(1 for st in stations if st.get("translation_paused")),
        "connected": sum(1 for st in stations if st.get("connected")),
        "speaking": sum(1 for x in lag if (x.get("n") or 0) >= SPEAKING_N),
        "cpu": cpu,
        "footprint_mb": footprint,
    }


def _process(pid: int | None) -> tuple[float | None, float | None]:
    if pid is None:
        return None, None
    try:
        cpu = float(
            subprocess.run(
                ["ps", "-o", "%cpu=", "-p", str(pid)], capture_output=True, text=True, timeout=10
            ).stdout.strip()
            or "nan"
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        cpu = None
    try:
        # In bytes: the formatted figure is rounded to the gigabyte from 10 GB up.
        out = subprocess.run(
            ["footprint", "-f", "bytes", "--noCategories", str(pid)],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
        import re

        m = re.search(r"phys_footprint:\s*(\d+)\s*B\b", out)
        mb = int(m.group(1)) / 2**20 if m else None
    except (OSError, subprocess.SubprocessError):
        mb = None
    return cpu, None if mb is None else round(mb)


class Server:
    """The running serve, through Wavescribe's own client and /api/v1, as the person on this
    machine."""

    def __init__(self, url: str) -> None:
        from wavescribe.agent.client import Client

        self.client = Client(url)

    def call(self, method: str, path: str, body: Any = None) -> Any:
        from wavescribe.agent.home_cli import ask

        return ask(self.client, method, path, body)

    def state(self) -> dict[str, Any]:
        return self.call("GET", "/api/v1/health")

    def stations(self) -> dict[str, dict[str, Any]]:
        return {s["id"]: s for s in self.call("GET", "/api/v1/stations")["stations"]}

    def run(self, sid: str, on: bool) -> None:
        self.call("POST", f"/api/v1/stations/{sid}/{'start' if on else 'stop'}", {})

    def translate(self, sid: str, into: Sequence[str]) -> None:
        self.call("POST", f"/api/v1/stations/{sid}", {"translate_to": list(into)})


class Run:
    def __init__(
        self,
        server: Server,
        args: argparse.Namespace,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.s, self.a, self.now, self.sleep = server, args, now, sleep
        self.out: Path = args.out
        self.out.mkdir(parents=True, exist_ok=True)
        self.steps: list[Step] = []
        self.bad: set[str] = set()
        self.running: list[str] = []
        self.kinds: dict[str, str | None] = {}  # station -> sdr, stream or remote
        self.rows: csv.DictWriter[str] | None = None

    def connected(self, sid: str) -> bool:
        try:
            st = ((self.s.state().get("pipeline") or {}).get("stations") or {}).get(sid) or {}
        except Exception:  # noqa: BLE001 - the server not answering for a moment: not connected yet
            return False
        return bool(st.get("connected"))

    def sample(self) -> dict[str, Any]:
        """One sample; a server that doesn't answer is one too, its load ``unreachable``."""
        try:
            return sample(self.s.state(), self.a.pid)
        except Exception as e:  # noqa: BLE001 - a server that doesn't answer is a sample too, its load unreachable
            print(f"  the server didn't answer: {e}")
            return {**dict.fromkeys(FIELDS[4:]), "load": "unreachable", "speaking": 0}

    def set_running(self, want: int, order: Sequence[str]) -> list[str]:
        """Run ``want`` stations of ``order`` (the good ones, in order) and stop the others."""
        chosen = [x for x in order if x not in self.bad][:want]
        for sid in [x for x in self.running if x not in chosen]:
            self.s.run(sid, False)
        self.running = [x for x in self.running if x in chosen]
        for sid in chosen:
            if sid in self.running:
                continue
            self.s.run(sid, True)
            until = self.now() + CONNECT_S
            while not self.connected(sid) and self.now() < until:
                self.sleep(2)
            if self.connected(sid):
                self.running.append(sid)
            else:
                print(f"  {sid} didn't connect within {CONNECT_S:g} s: left out")
                self.s.run(sid, False)
                self.bad.add(sid)
                return self.set_running(want, order)
        return list(self.running)

    def hold(self, step: Step) -> None:
        print(f"{step.phase}: {step.n} stations, {step.k} translated; settling {self.a.warm:g} s")
        self.sleep(self.a.warm)
        rows = []
        end = self.now() + self.a.hold
        while self.now() < end:
            row = {
                "t": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "phase": step.phase,
                "n": step.n,
                "translating": step.k,
                **self.sample(),
            }
            rows.append(row)
            if self.rows is not None:
                self.rows.writerow(row)
            self.sleep(self.a.every)
        step.samples = len(rows)
        step.why = verdict(
            rows,
            translating=step.k > 0,
            wait_p95=self.a.wait_p95,
            translated_p95=self.a.translated_p95,
        )
        step.text_p95 = max(
            (r["text_p95_max"] for r in rows if r["text_p95_max"] is not None), default=None
        )
        step.wait_p95 = max(
            (r["wait_p95_max"] for r in rows if r["wait_p95_max"] is not None), default=None
        )
        step.dropped = dropped(rows)
        step.kept_up = not step.why
        busy = [r["asr_busy"] for r in rows if r["asr_busy"] is not None]
        mt = [r["mt_busy"] for r in rows if r["mt_busy"] is not None]
        step.asr_busy = round(sum(busy) / len(busy), 3) if busy else None
        step.mt_busy = round(sum(mt) / len(mt), 3) if mt else None
        step.speaking = min((r["speaking"] for r in rows), default=0)
        said = "kept up" if step.kept_up else "didn't keep up: " + "; ".join(step.why)
        other = "".join(
            f", {n} {k} (not load)" for k, n in step.dropped.items() if k.split(":")[1] not in LOAD
        )
        print(
            f"  {said} (speech recognition busy {step.asr_busy}, {step.speaking} speaking{other})"
        )
        self.steps.append(step)
        (self.out / "steps.json").write_text(json.dumps([asdict(s) for s in self.steps], indent=1))

    def measure(
        self,
        order: Sequence[str],
        languages: Mapping[str, str | None],
        kinds: Mapping[str, str | None] | None = None,
    ) -> int:
        self.kinds = dict(kinds or {})
        for sid in order:  # writing alone first: nothing translated
            self.s.translate(sid, [])
        given = getattr(self.a, "write_at_least", None) or getattr(self.a, "write_max", None)
        n = self.a.start
        while not given and n <= len(order):
            got = self.set_running(n, order)
            if len(got) < n:
                break
            step = Step("write", n, 0, got)
            self.hold(step)
            if not step.kept_up:
                break
            n += self.a.step
        write_max = given or most(self.steps, "write")
        if write_max is None or self.a.no_translate:
            return self.finish(write_max, None)
        got = self.set_running(write_max, order)
        into = self.a.into
        can = [x for x in got if (languages.get(x) or "").split("-")[0] != into.split("-")[0]]
        start = max(1, getattr(self.a, "translate_from", 1) or 1)
        translate_max = None
        for k in range(start, len(can) + 1):
            for sid in can[:k]:  # the first k translate (all at once on the first step)
                self.s.translate(sid, [into])
            step = Step("translate", write_max, k, got)
            self.hold(step)
            if not step.kept_up:
                break
            translate_max = k
        return self.finish(write_max, translate_max)

    def finish(self, write_max: int | None, translate_max: int | None) -> int:
        if write_max is None:
            print("Not even the first step kept up: nothing to write in the registry.")
            return 1
        from wavescribe.catalog.models import machine

        m = machine()
        models = (self.s.state().get("pipeline") or {}).get("models") or {}
        names = [*(models.get("asr") or []), *([models["mt"]] if models.get("mt") else [])]
        writes = [s for s in self.steps if s.phase == "write"]
        trans = [s for s in self.steps if s.phase == "translate"]
        earlier = bool(
            getattr(self.a, "write_at_least", None) or getattr(self.a, "write_max", None)
        )
        floor = (
            bool(getattr(self.a, "write_at_least", None))
            if earlier
            else all(s.kept_up for s in writes)
        )
        t_floor = bool(trans) and all(s.kept_up for s in trans)
        stations = next((s.stations for s in reversed(self.steps) if s.n == write_max), [])
        radio = sum(1 for x in stations if self.kinds.get(x) == "sdr")
        mix = (
            f" ({radio} of them radio, {len(stations) - radio} internet streams)"
            if stations and self.kinds
            else ""
        )
        said = [
            f"{time.strftime('%Y-%m-%d')}: "
            + (f"at least {write_max}" if floor else f"{write_max}")
            + f" talk stations written at once{mix}"
            + (", from an earlier run" if earlier else "")
            + ("; not measured higher" if floor and not earlier else "")
        ]
        if translate_max is not None:
            said.append(
                ("at least " if t_floor else "") + f"{translate_max} of them translated "
                f"into one language" + ("; not measured higher" if t_floor else "")
            )
        how = (
            f"{self.a.warm:g} s to settle and {self.a.hold:g} s held each step "
            "(scripts/capacity.py)"
        )
        if not earlier:
            how = f"stepped by {self.a.step}, {how}"
        measured = "; ".join([*said, how])
        block = capacity_toml(
            m.chip, round(m.memory_gb), names, write_max, translate_max, measured, floor, t_floor
        )
        (self.out / "capacity.toml").write_text(block)
        print("\n" + block)
        return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--url", required=True, help="the running serve's page, e.g. http://127.0.0.1:8765/"
    )
    p.add_argument(
        "--home",
        type=Path,
        default=Path.cwd(),
        help="the serve's home folder, whose data/ holds this machine's control key "
        "(default: the current folder)",
    )
    p.add_argument("--pid", type=int, help="its process id, for CPU and memory (optional)")
    p.add_argument(
        "--stations",
        required=True,
        help="station ids in the order to add them, comma-separated: talk stations",
    )
    p.add_argument("--into", help="the language to translate into in step 2, as BCP-47")
    p.add_argument("--no-translate", action="store_true", help="measure writing only")
    p.add_argument("--start", type=int, default=2)
    p.add_argument("--step", type=int, default=2)
    earlier = p.add_mutually_exclusive_group()
    earlier.add_argument(
        "--write-at-least",
        type=int,
        metavar="N",
        help="skip writing: an earlier run kept up with N, all it tried",
    )
    earlier.add_argument(
        "--write-max",
        type=int,
        metavar="N",
        help="skip writing: an earlier run found N, and no more, kept up",
    )
    p.add_argument(
        "--translate-from",
        type=int,
        default=1,
        metavar="K",
        help="the first translating step: K stations translated",
    )
    p.add_argument("--warm", type=float, default=180, help="seconds to settle at each step")
    p.add_argument("--hold", type=float, default=600, help="seconds sampled at each step")
    p.add_argument("--every", type=float, default=15, help="seconds between samples")
    p.add_argument(
        "--wait-p95",
        type=float,
        default=5.0,
        help="seconds from the hand-over of speech to its text, slowest station, 95th percentile",
    )
    p.add_argument("--translated-p95", type=float, default=60.0)
    p.add_argument("--out", type=Path, required=True, help="a folder for the results")
    args = p.parse_args(argv)
    if not args.no_translate and not args.into:
        p.error("--into names the language to translate into (or --no-translate)")
    args.out = args.out.resolve()
    os.chdir(args.home)  # where the serve keeps its control key (data/), as Wavescribe does
    server = Server(args.url if args.url.endswith("/") else args.url + "/")
    there = server.stations()
    order = [x for x in args.stations.split(",") if x]
    missing = [x for x in order if x not in there]
    if missing:
        p.error(f"not stations of this serve: {', '.join(missing)}")
    silent = [x for x in order if there[x].get("listen_only")]
    if silent:
        p.error(f"listen only, so nothing written: {', '.join(silent)}; set them to transcribe")
    followed = [x for x in order if there[x].get("kind") == "remote"]
    if followed:  # never connected here: each would only wait CONNECT_S to be left out
        p.error(
            f"followed from another machine, which writes them there: {', '.join(followed)}; "
            "measure them on that machine"
        )
    before = {
        x: (bool(there[x].get("running")), list(there[x].get("translate_to") or [])) for x in order
    }
    args.out.mkdir(parents=True, exist_ok=True)
    run = Run(server, args)
    try:
        with (args.out / "samples.csv").open("w", newline="") as f:
            run.rows = csv.DictWriter(f, fieldnames=FIELDS)
            run.rows.writeheader()
            return run.measure(
                order,
                {x: there[x].get("language") for x in order},
                {x: there[x].get("kind") for x in order},
            )
    except KeyboardInterrupt:
        print("stopped: putting the stations back")
        return 130
    finally:
        for sid, (was_running, into) in before.items():
            try:
                server.translate(sid, into)
                server.run(sid, was_running)
            except Exception as e:  # noqa: BLE001 - say it, and go on with the others
                print(f"couldn't put {sid} back: {e}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
