# SPDX-License-Identifier: Apache-2.0
"""`wavescribe serve` for the story fixture (tests/story_fixture.py starts it; test tooling
only): the same serve, with stand-ins set first, in its own process.

    python tests/story_serve.py <plan.json> serve --port 8771 ...

- **The clock** starts at the story's start, then runs as the wall clock does: ``time.time``
  and the local-time functions are shifted before anything reads them, so every page, file
  and line says the story's day (Wavescribe reads the time through them; the stand-in
  receivers, in their own processes, keep the wall's).
- **No model is loaded:** speech detection hears nothing, and the speech recogniser and the
  translator are stand-ins. Lines come from the story through ``Pipeline.ingest``.
- **The local model's answers are scripted** (``Scripted``): summaries, a station's "now",
  Ask, rules in words, keyword checks and suggested words, each citing the story's lines by the
  numbers the real prompt gives them. Anything else gets "not scripted".
- **Downloads** take as long as at 40 Mbps and leave a stand-in model, never the real one.
- **Health's numbers** hold still: the resources, the memory (``WAVESCRIBE_MEMORY_GB``) and
  the free disk are the scene's.
"""

from __future__ import annotations

import json
import os
import sys
import time

# -- the clock, before anything reads it ------------------------------------------------------

PLAN = json.loads(open(sys.argv[1], encoding="utf-8").read())  # noqa: SIM115
_wall = time.time
_localtime, _gmtime, _strftime, _ctime = time.localtime, time.gmtime, time.strftime, time.ctime
OFFSET = float(PLAN["offset"])  # the story's clock less the wall's


def _now() -> float:
    return _wall() + OFFSET


time.time = _now
time.time_ns = lambda: int(_now() * 1e9)
time.localtime = lambda secs=None: _localtime(_now() if secs is None else secs)
time.gmtime = lambda secs=None: _gmtime(_now() if secs is None else secs)
time.strftime = lambda fmt, t=None: _strftime(fmt, _localtime(_now()) if t is None else t)
time.ctime = lambda secs=None: _ctime(_now() if secs is None else secs)

# -- then everything else ---------------------------------------------------------------------

import contextlib  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402
from collections import namedtuple  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, ClassVar  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.story_fixture import (  # noqa: E402
    DOWNLOAD_BPS,
    Events,
    Story,
    channel_hz,
    line_seconds,
    load_story,
    placeholder,
    wait_for_go,
)

STORY: Story = load_story(Path(PLAN["story"]), PLAN["scene"])
DIR = Path(PLAN["dir"])
EVENTS = Events(DIR / "events.jsonl", OFFSET, wall=_wall)
NOT_SCRIPTED = "not scripted"
STOP = threading.Event()


# -- the local model, scripted ----------------------------------------------------------------

_EXCERPT = re.compile(r"^\[(\d+)\][^\n]*\n(.+?)(?=\n\n\[\d+\]|\n\n[A-Z]|\Z)", re.M | re.S)
_RULE_LINE = re.compile(r"^\[(\d+)\] \d\d:\d\d (.*)$", re.M)
_LISTED_RULE = re.compile(r"^- ([^:\n]+): ", re.M)
_SUGGEST_LANG = re.compile(r"for the same things in [^(\n]*\(([A-Za-z0-9-]+)\)")


def _said(line: dict[str, Any]) -> list[str]:
    """What a story line can appear as in a prompt: its words, and each translation."""
    return [line["text"], *(line.get("translations") or {}).values()]


def _numbers(excerpts: dict[int, str], line_ids: list[str]) -> list[int]:
    """The numbers the prompt gave the story's lines ``line_ids``, in that order."""
    out = []
    for lid in line_ids:
        forms = _said(STORY.line(lid))
        n = next((n for n, text in excerpts.items() if any(f in text for f in forms)), None)
        if n is not None and n not in out:
            out.append(n)
    return out


def _excerpts(user: str) -> dict[int, str]:
    return {int(m.group(1)): m.group(2) for m in _EXCERPT.finditer(user)}


class Scripted:
    """The local LLM, as Ask, the summaries, the rules and the translation thread use it."""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.last_stats: dict[str, float] = {}
        self.last_finish_reason = "stop"

    def translate(self, text: str, source: str, target: str) -> str:
        line = next((x for x in STORY.lines if x["text"] == text), None)
        found = (line or {}).get("translations") or {}
        return found.get(target) or found.get(target.split("-")[0]) or text

    def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 512, on_text: Any = None
    ) -> str:
        from wavescribe import ask
        from wavescribe.digest import prompts
        from wavescribe.rules import llm as rules_llm

        system = messages[0]["content"] if messages[0]["role"] == "system" else ""
        user = messages[-1]["content"]
        if system == ask.PLAN_SYSTEM:  # every line of the day, sampled: the story is short
            return '{"stations": [], "terms": [], "overview": true}'
        if system == ask.ANSWER_SYSTEM:
            return self._answer(user, on_text)
        if system == prompts.SYSTEM and user.startswith("Notes on what each station said"):
            return ", ".join(str(n) for n in range(1, user.count("\n[") + 2))
        if system == prompts.SYSTEM:
            return self._summary(user)
        if system == rules_llm.SYSTEM and user.startswith("A keyword alert rule called"):
            return '{"real": true, "reason": "said as news"}'
        if system == rules_llm.SYSTEM:
            return self._rules(user)
        if m := _SUGGEST_LANG.search(user):
            words = STORY.raw.get("suggest") or {}
            lang = m.group(1)
            return json.dumps(
                words.get(lang) or words.get(lang.split("-")[0]) or [], ensure_ascii=False
            )
        return NOT_SCRIPTED

    def _answer(self, user: str, on_text: Any) -> str:
        excerpts = _excerpts(user)
        asked = next(
            (a for a in STORY.raw.get("ask") or [] if a["question"].casefold() in user.casefold()),
            None,
        )
        if asked is None:
            text = NOT_SCRIPTED
        else:
            cited = _numbers(excerpts, asked.get("sources") or [])
            text = asked["answer"] + (f" [{', '.join(map(str, cited))}]" if cited else "")
        EVENTS.say(
            "asked", question=asked["question"] if asked else None, scripted=asked is not None
        )
        if on_text is not None:  # as a model writes: a few words at a time
            words = text.split(" ")
            for i in range(0, len(words), 3):
                on_text(" ".join(words[i : i + 3]) + (" " if i + 3 < len(words) else ""))
                time.sleep(0.12)
        return text

    def _summary(self, user: str) -> str:
        head = user.split("\n", 1)[0]
        stations = STORY.raw.get("stations") or {}
        named = [sid for sid, s in stations.items() if s["name"] in head]
        excerpts = _excerpts(user)
        if "is on about right now" in user:
            kind = "now"
            script = (STORY.raw.get("talking_about_now") or {}).get(named[0]) if named else None
            points = [script] if script else []
        elif len(named) == 1 and named[0] in (STORY.raw.get("station_summary") or {}):
            kind, points = "station", STORY.raw["station_summary"][named[0]].get("points") or []
        else:
            kind, points = "digest", (STORY.raw.get("summary") or {}).get("points") or []
        lines = []
        for p in points:
            cited = _numbers(excerpts, p.get("lines") or [])
            if cited:
                lines.append(f"- {p['text']} [{', '.join(map(str, cited))}]")
        EVENTS.say("summary", kind=kind, stations=named, points=len(lines))
        return "\n".join(lines) or f"- {NOT_SCRIPTED} [1]"

    def _rules(self, user: str) -> str:
        lines = {int(n): text for n, text in _RULE_LINE.findall(user)}
        listed = set(_LISTED_RULE.findall(user.split("\n\n", 1)[0]))
        out = []
        for rule in STORY.raw.get("described_rules") or []:
            if rule["id"] not in listed:
                continue
            for lid in rule.get("matches") or []:
                text = STORY.line(lid)["text"]
                n = next((n for n, said in lines.items() if said == text), None)
                if n is not None:
                    out.append(
                        {
                            "rule": rule["id"],
                            "line": n,
                            "words": [text],
                            "reason": rule.get("reason") or rule["text"],
                        }
                    )
        return json.dumps(out, ensure_ascii=False)


class Silent:
    """Speech detection that never hears speech: no line comes from audio."""

    def __call__(self, frame: np.ndarray) -> float:
        return 0.0

    def reset(self) -> None:
        pass


class NoSpeech:
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    def classify(self, samples: np.ndarray) -> Any:
        from wavescribe.gate import Verdict

        return Verdict("music", 0.0, 1.0)

    def transcribe(self, samples: np.ndarray, language: str) -> Any:
        from wavescribe.asr import Transcript

        return Transcript("", language, self.model_id)


# -- the lines --------------------------------------------------------------------------------


def feed(app: Any, line: dict[str, Any], t: float, seq: int) -> None:
    """One story line, said at ``t``, as if heard: through ``Pipeline.ingest`` (store, rules,
    page), with what a watch caught for a line on a watched channel."""
    from wavescribe.asr import Transcript
    from wavescribe.pipeline import Result
    from wavescribe.radio import watch
    from wavescribe.segment import Utterance

    sid = line.get("station") or watch_station(line["at_mhz"])
    station = app.config.get(sid)
    freq = channel_hz(line["at_mhz"]) if "at_mhz" in line else None
    length = line_seconds(line["text"])
    if freq is not None:
        spec = station.sdr.watch.spec
        watch.publish(
            watch.Catch(
                freq,
                "nfm",
                t,
                t + length,
                t - 0.2,
                np.zeros(0, np.float32),
                snr_db=21.0,
                peak_db=-38.0,
                station_id=sid,
                privacy=station.privacy,
                band=spec if isinstance(spec, str) else None,
                label=station.sdr.watch.label,
                voice=True,
            )
        )
    utt = Utterance(sid, seq, np.zeros(0, np.float32), t, t + length, t + length, freq_hz=freq)
    lang = line.get("lang") or station.language
    result = Result(
        station,
        utt,
        Transcript(line["text"], lang, "story-fixture"),
        translations=dict(line.get("translations") or {}),
    )
    result.asr_done_at = t + length
    app.pipeline.ingest(result)


def watch_station(channel: str) -> str:
    return next(w["station"] for w in PLAN["watches"] if w["channel"] == channel)


def heard(line: dict[str, Any]) -> bool:
    """Whether this home hears the line: a station's, or a channel one of its receivers
    watches."""
    return "at_mhz" not in line or any(w["channel"] == line["at_mhz"] for w in PLAN["watches"])


def earlier_lines(app: Any) -> None:
    """The lines from before the start, at their times."""
    for seq, line in enumerate(x for x in STORY.lines if x["at_s"] < 0 and heard(x)):
        feed(app, line, STORY.start + line["at_s"], seq)


def live_lines(app: Any) -> None:
    """The lines from the go signal on, each at its ``at_s``."""
    if not wait_for_go(DIR, STOP):
        return
    began = time.monotonic()
    live = sorted((x for x in STORY.lines if x["at_s"] >= 0 and heard(x)), key=lambda x: x["at_s"])
    for seq, line in enumerate(live, start=10_000):
        if STOP.wait(max(0.0, began + line["at_s"] - time.monotonic())):
            return
        EVENTS.say("line", id=line["id"], station=line.get("station") or line.get("at_mhz"))
        feed(app, line, time.time(), seq)


# -- serve, with the stand-ins in place -------------------------------------------------------


def install() -> None:
    from wavescribe import app as app_module
    from wavescribe import downloads, log, modelfetch
    from wavescribe.alerts import notify
    from wavescribe.catalog import stations as catalog
    from wavescribe.radio.service import RadioService
    from wavescribe.system import ResourceMonitor

    init = app_module.App.__init__

    def app_init(self: Any, *args: Any, **kwargs: Any) -> None:
        kwargs["pipeline_kwargs"] = {
            **(kwargs.get("pipeline_kwargs") or {}),
            "vad_factory": lambda _path: Silent(),
            "gate_factory": lambda _path: NoSpeech("yamnet"),
            "transcriber_factory": lambda entry, _path: NoSpeech(entry.id),
            "translator_factory": lambda entry, _path: Scripted(entry.id),
        }
        init(self, *args, **kwargs)
        if PLAN["home"] == "setup":
            earlier_lines(self)
            if self.llm_rules is not None:  # read by the rules in words as soon as it can
                lines = [x for x in STORY.lines if heard(x)]
                for sid in {x.get("station") or watch_station(x["at_mhz"]) for x in lines}:
                    self.llm_rules.flush(sid)
            if PLAN["live_lines"]:
                threading.Thread(target=live_lines, args=(self,), daemon=True).start()

    app_module.App.__init__ = app_init  # type: ignore[method-assign]

    # Downloads: as long as at DOWNLOAD_BPS, then a stand-in where the model goes.
    started: dict[str, float] = {}
    registry: list[Any] = []

    def fetch_command(model_id: str) -> list[str]:
        from wavescribe.registry import ModelRegistry

        if not registry:
            registry.append(ModelRegistry.load())
        entry = registry[0].get(model_id)
        started[model_id] = time.monotonic()
        files = placeholder(entry, Path("models"), Path(os.environ["HF_HUB_CACHE"]))
        seconds = (entry.size_gb or 0.0) * 1e9 / DOWNLOAD_BPS
        return [sys.executable, "-c", PLACE, str(seconds), *map(str, files)]

    done, speed = downloads.Downloads._done, downloads.Downloads._speed

    def _done(self: Any, entry: Any) -> int:
        if entry.id not in started:
            return done(self, entry)
        total = int((entry.size_gb or 0.0) * 1e9)
        return min(total, int((time.monotonic() - started[entry.id]) * DOWNLOAD_BPS))

    def _speed(self: Any, model_id: str, now_done: int) -> int | None:
        return DOWNLOAD_BPS if model_id in started else speed(self, model_id, now_done)

    downloads.fetch_command = fetch_command
    downloads.Downloads._done = _done  # type: ignore[method-assign]
    downloads.Downloads._speed = _speed  # type: ignore[method-assign]

    # The free disk and the resources: the scene's, and still.
    free = int(float(PLAN["free_gb"]) * 1e9)
    usage = namedtuple("usage", "total used free")
    total = 994_662_584_320
    shutil.disk_usage = lambda _path: usage(total, total - free, free)  # type: ignore[assignment]
    modelfetch.free_bytes = lambda _path: free
    snapshot = ResourceMonitor.snapshot

    def steady(self: Any, pids: Any = None) -> dict[str, Any]:
        snap = snapshot(self, pids)
        memory = float(PLAN["memory_gb"])
        snap.update(STEADY)
        snap["memory"] = {
            "total_gb": memory,
            "used_gb": round(memory * 0.55, 1),
            "available_gb": round(memory * 0.45, 1),
            "compressed_gb": 0.6,
            "swap_used_gb": 0.0,
            "pressure": "normal",
        }
        snap["disk"] = {
            "total_gb": round(total / 1e9, 1),
            "free_gb": round(free / 1e9, 1),
            "free_percent": round(100 * free / total, 1),
            "db_mb": 1.2,
            "audio_mb": 0.0,
        }
        snap["children"] = {
            k: {**v, "cpu_percent": 1.5, "rss_mb": 42.0}
            for k, v in (snap.get("children") or {}).items()
        }
        snap["cost_ms"] = 2.0
        return snap

    ResourceMonitor.snapshot = steady  # type: ignore[method-assign]

    if "notifications_off" in PLAN["faults"]:  # the person turned the app's notifications off
        notify.Notifier.who = property(lambda self: notify.NONE)  # type: ignore[assignment]

    # The station directory's online search answers from the stand-in snapshot.
    def search_online(query: str = "", *args: Any, **kwargs: Any) -> Any:
        raise catalog.CatalogError("the story fixture has no network")

    catalog.search_online = search_online

    # The fixture's events from serve's own.
    setup_logging = log.setup_logging

    def logging_with_events(*args: Any, **kwargs: Any) -> Any:
        out = setup_logging(*args, **kwargs)
        logging.getLogger("wavescribe").addHandler(ToEvents())
        return out

    log.setup_logging = logging_with_events

    start_look, keep_finds = RadioService.start_look, RadioService.keep_finds

    def started_look(self: Any, raw: dict[str, Any]) -> dict[str, Any]:
        out = start_look(self, raw)
        EVENTS.say("look_started", groups=(raw or {}).get("groups"))
        return out

    def kept(
        self: Any, d: Any, plan: Any, k: int, run: Any, sw: Any, found: list[Any], now: float
    ) -> None:
        keep_finds(self, d, plan, k, run, sw, found, now)
        for s in found:
            if not s.spur:
                EVENTS.say(
                    "find",
                    receiver=d.id,
                    mhz=round(s.mhz, 4),
                    kind=s.band,
                    mode=s.mode,
                    name=(s.rds or {}).get("ps") or s.label,
                )
        EVENTS.say(
            "stretch_done",
            receiver=d.id,
            lo_mhz=round(run.lo_hz / 1e6, 3),
            hi_mhz=round(run.hi_hz / 1e6, 3),
            found=len(found),
        )

    RadioService.start_look = started_look  # type: ignore[method-assign]
    RadioService.keep_finds = kept  # type: ignore[method-assign]


STEADY = {
    "process": {
        "rss_mb": 812.0,
        "peak_rss_mb": 905.0,
        "footprint_mb": 1460.0,
        "peak_footprint_mb": 1610.0,
        "cpu_percent": 14.0,
        "threads": 41,
    },
    "cpu": {"cores": 10, "load_1m": 1.6, "load_5m": 1.4, "total_percent": 12.0},
    "gpu": {"utilization_percent": 6.0, "in_use_memory_gb": 1.1, "allocated_memory_gb": 1.4},
    "power": {
        "on_ac": True,
        "battery_percent": 100,
        "charging": False,
        "minutes_remaining": None,
        "battery_watts": 0.0,
        "system_watts": 9.5,
        "input_watts": 12.0,
        "adapter_watts": 96,
    },
    "network": {"rx_kbps": 64.0, "tx_kbps": 2.0},
}

# The stand-in download: waits as long as the real one would take, then writes empty files
# where the model goes (the files after the seconds), so it counts as on disk.
PLACE = """
import sys, time
from pathlib import Path
end = time.monotonic() + float(sys.argv[1])
while time.monotonic() < end:
    time.sleep(0.2)
for f in sys.argv[2:]:
    Path(f).parent.mkdir(parents=True, exist_ok=True)
    Path(f).touch()
"""


class ToEvents(logging.Handler):
    """Serve's own structured events, for whoever drives the fixture to follow."""

    NAMES: ClassVar[dict[str, str]] = {
        "rule_hit": "alert",
        "look_done": "look_done",
        "model_fetched": "download_done",
    }

    def emit(self, record: logging.LogRecord) -> None:
        name = self.NAMES.get(str(record.msg))
        if name is None or (name == "alert" and record.name != "wavescribe.alerts"):
            return  # a rule in words logs its hit too: the alerter's is the alert
        fields = dict(getattr(record, "fields", None) or {})
        if name == "alert":
            said = fields.get("text")
            line = next((x["id"] for x in STORY.lines if x["text"] == said), None)
            fields = {
                "rule": fields.get("rule"),
                "station": fields.get("station"),
                "severity": fields.get("severity"),
                "line": line,
            }
        with contextlib.suppress(OSError, TypeError, ValueError):
            EVENTS.say(name, **fields)


def main() -> int:
    install()
    from wavescribe.cli import main as wavescribe

    try:
        return wavescribe(sys.argv[2:])
    finally:
        STOP.set()


if __name__ == "__main__":
    sys.exit(main())
