# SPDX-License-Identifier: Apache-2.0
"""A story fixture for the page: `wavescribe serve` on page_fixture's stand-in receivers and
Mac, with a made-up story told the same way every time, scene by scene, to look at the page on
it by hand or from a test. Test tooling only: nothing here ships, and no model, real receiver,
network or speaker is used.

    uv run python tests/story_fixture.py --story story.json --scene read --port 8771 \\
        --dir /tmp/wavescribe-story/read

The story is JSON, kept outside the repository by whoever runs it:

- ``start``: when its clock starts (local time in the Netherlands, where the fixture is);
- ``stations``: id -> ``name``, ``lang``, ``source`` (``radio``: FM on receiver A, at most
  three, with ``ps``, its RDS name; ``internet``: played from a local server here);
- ``lines``: ``id``, ``at_s`` (from the go signal; negative ones are in before serve answers),
  ``station`` (or ``at_mhz``: a watched channel's name, with ``lang``), ``text`` and
  ``translations`` ({language: text});
- ``watches``: ``band``, ``receiver`` (``b``) and ``channel`` (``repeater``);
- ``rules``: keyword rules, ``id``, ``words`` and ``languages``; ``described_rules``: rules in
  words, ``id``, ``text`` and the ``matches`` the model finds;
- ``summary`` (``at_s`` when it was made, ``points`` of ``text`` and ``lines``),
  ``station_summary`` and ``talking_about_now`` (per station), ``ask`` (``question``,
  ``answer``, ``sources``) and ``suggest`` ({language: words}): the model's scripted answers;
- ``scenes``: each scene, by name, with any of
  - ``home``: ``setup`` (left out) or ``fresh`` (terms not accepted, nothing set, nothing
    plugged in);
  - ``receivers``: the receivers a set-up home has, each with its antenna or null:
    ``{"a": {"antenna": "dipole", "size_cm": 75, "place": "indoors", "name": "…"}}``; left
    out, A (FM), B (the watch) and C (free) with three antennas of the fixture's;
  - ``antenna``: a receiver's antenna, by id, or null for none;
  - ``plug``: ``[{"at_s", "receiver", "state"}]`` from the go signal, ``plugged``,
    ``missing`` or ``busy``; receiver D comes only this way;
  - ``look_done_before``: true, false or the groups an earlier look covered; left out, true
    where a receiver is free to look; ``look_pace``: 1 looks as fast as a real dongle;
  - ``live_lines``: false, none after the go signal;
  - ``models_missing``: jobs of the downloads step (``listening``, ``speech:<language>``,
    ``translation``, ``rules_in_words``, ``summaries``) or model ids, not on disk; the last
    three are one model, so they go together, and without it there is no earlier summary or
    alert from a rule in words;
  - ``memory_gb`` and ``free_gb``: the Mac's memory and free disk (32 and 120 left out);
  - ``faults``: ``notifications_off``; ``confirmed``: the kinds of radio confirmed (utility
    and private left out).

Lines go into the store through the pipeline's own path after speech recognition
(``Pipeline.ingest``), so the store, the rules and the page treat them as heard.

The fixture writes ``events.jsonl`` in its directory, one JSON object a line, each with
``at`` (the fixture's clock, which starts at the story's ``start``) and ``wall`` (the real Unix
time): ``ready`` once the scene can start, then ``go``, ``line``, ``alert``, ``summary``,
``asked``, ``plugged`` and ``unplugged``, ``look_started``, ``find``, ``stretch_done``,
``look_done`` and ``download_done``. Touching ``go`` in the directory starts the scene.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import signal
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS.parent))

from tests import page_fixture  # noqa: E402

ZONE = "Europe/Amsterdam"
COUNTRY, REGION = "NL", "cept"
SERIALS = (*page_fixture.SERIALS, "SIM00004")  # D: plugged in only when a scene says so
TUNERS = tuple(f"{s}=Rafael Micro R828D" for s in SERIALS)  # RTL-SDR Blog V4s, all four
RECEIVERS = "abcd"
HOMES = ("fresh", "setup")
STATES = ("plugged", "missing", "busy")
SCENE_KEYS = {
    "home",
    "receivers",
    "plug",
    "look_pace",
    "look_done_before",
    "antenna",
    "live_lines",
    "models_missing",
    "memory_gb",
    "free_gb",
    "faults",
    "confirmed",
}
FAULTS = {"notifications_off"}
# Where a look can go in the Netherlands (radio/bands.toml's groups; weather radio has no band
# in Europe).
GROUPS = ("broadcast", "aircraft", "ships", "amateur", "walkie-talkies", "other")
KINDS = ("amateur", "utility", "private", "digital")  # what is confirmed, per kind of radio
MEMORY_GB, FREE_GB = 32, 120  # a scene that names neither
DOWNLOAD_BPS = 5_000_000  # 40 Mbit/s
HOME_LANGUAGE = "en"

# Where things are on the made-up sky. Receiver A hears the story's FM stations (at most three,
# in this order), B watches two metres, C rests on the aircraft band.
CENTRES_MHZ = {"a": 94.6, "b": 145.00625, "c": 120.3}
FM_MHZ = (94.2, 95.3, 94.75)
CHANNELS_MHZ = {"repeater": 145.6875}  # a watched channel, by the name the story gives it
BANDS = {"amateur-2m": "2m"}  # the story's names for band plan ids (radio/bands.toml)

# The models a set-up home has on disk, and those each job of the downloads step needs
# (setup.py): translation, rules in words and summaries share the one LLM.
LLM = "qwen3.5-9b"  # what writes summaries, answers and reads the rules in words
MODELS = ("silero-vad-v6", "yamnet", "parakeet-tdt-0.6b-v3", "whisper-large-v3-turbo", "qwen3.5-9b")
JOB_MODELS = {
    "listening": ("silero-vad-v6", "yamnet"),
    "speech:auto": ("whisper-large-v3-turbo",),
    "translation": ("qwen3.5-9b",),
    "rules_in_words": ("qwen3.5-9b",),
    "summaries": ("qwen3.5-9b",),
}


class StoryError(ValueError):
    """A story that can't be told: what is wrong, and where."""


@dataclass
class Story:
    raw: dict[str, Any]
    scene_name: str
    scene: dict[str, Any] = field(default_factory=dict)

    @property
    def home(self) -> str:
        return self.scene.get("home", "setup")

    @property
    def start(self) -> float:
        """The story's start, Unix seconds (its time is the fixture's zone's)."""
        return datetime.fromisoformat(self.raw["start"]).replace(tzinfo=ZoneInfo(ZONE)).timestamp()

    @property
    def lines(self) -> list[dict[str, Any]]:
        return list(self.raw.get("lines") or [])

    def line(self, line_id: str) -> dict[str, Any]:
        return next(x for x in self.lines if x["id"] == line_id)

    @property
    def stations(self) -> dict[str, dict[str, Any]]:
        return dict(self.raw.get("stations") or {})

    def by_source(self, source: str) -> list[str]:
        return [sid for sid, s in self.stations.items() if s.get("source") == source]

    @property
    def live_lines(self) -> bool:
        return bool(self.scene.get("live_lines", True))

    @property
    def receivers(self) -> list[str]:
        """The receivers this home has (D comes only when a scene plugs it in)."""
        return sorted(self.scene["receivers"]) if "receivers" in self.scene else list("abc")

    @property
    def watches(self) -> list[dict[str, Any]]:
        """The story's watches whose receiver this home has."""
        return [w for w in self.raw.get("watches") or [] if w["receiver"] in self.receivers]

    def antennas(self) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        """The home's antennas (id -> what My setup keeps of one) and the antenna each
        receiver has ("" for none): the default three, or the scene's ``receivers``, then its
        ``antenna`` changes."""
        if "receivers" not in self.scene:
            tables, links = dict(ANTENNAS), dict(RECEIVER_ANTENNAS)
        else:
            tables, links = {}, {}
            for rid, spec in self.scene["receivers"].items():
                kind = (spec or {}).get("antenna")
                links[rid] = f"{kind}-{rid}" if kind else ""
                if kind:
                    tables[links[rid]] = {
                        "name": spec.get("name") or ANTENNA_NAMES.get(kind, kind.capitalize()),
                        "kind": kind,
                        "place": spec.get("place", "indoors"),
                        **{k: spec[k] for k in ("size_cm",) if k in spec},
                    }
        for rid, aid in (self.scene.get("antenna") or {}).items():
            links[rid] = aid or ""
        return tables, links

    @property
    def free(self) -> list[str]:
        """The receivers nothing listens on: A writes the FM stations, a watch keeps its own."""
        busy = {"a"} if self.by_source("radio") else set()
        return [r for r in self.receivers if r not in busy | {w["receiver"] for w in self.watches}]

    @property
    def look_groups(self) -> list[str] | None:
        """The groups an earlier look covered, or None when no look ran before the scene. Left
        out, a home with a free receiver had looked everywhere."""
        before = self.scene.get("look_done_before", bool(self.free))
        if before is True:
            return list(GROUPS)
        return list(before) if before else None

    @property
    def missing_models(self) -> set[str]:
        out: set[str] = set()
        for job in self.scene.get("models_missing") or []:
            out.update(
                JOB_MODELS.get(
                    job, ("parakeet-tdt-0.6b-v3",) if job.startswith("speech:") else (job,)
                )
            )
        return out


def load_story(path: Path, scene_name: str) -> Story:  # noqa: C901 - every key of a story checked, each with its own message
    """The story at ``path`` for the scene ``scene_name``, checked: every id a line, alert, summary,
    answer or rule names is there, and the scene's keys are known."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    scenes = raw.get("scenes") or {}
    if scene_name not in scenes:
        raise StoryError(
            f"{path}: no scene {scene_name!r} among its scenes (there are: "
            f"{', '.join(scenes) or 'none'})"
        )
    story = Story(raw, scene_name, dict(scenes[scene_name]))
    if story.home not in HOMES:
        raise StoryError(f"{scene_name}: home is {story.home!r}, not one of {', '.join(HOMES)}")
    stations = raw.get("stations") or {}
    ids = [x.get("id") for x in story.lines]
    if len(set(ids)) != len(ids) or None in ids:
        raise StoryError("every line needs an id of its own")
    channels = {w.get("channel") for w in raw.get("watches") or []}
    for x in story.lines:
        if x.get("station") not in stations and x.get("at_mhz") not in channels:
            raise StoryError(
                f"line {x['id']}: no station or watched channel "
                f"{x.get('station') or x.get('at_mhz')!r}"
            )

    def named(where: str, refs: list[str]) -> None:
        for ref in refs:
            if ref not in ids:
                raise StoryError(f"{where} names line {ref!r}, which the story doesn't have")

    if raw.get("alert"):
        named("alert", [raw["alert"]["line"]])
    for point in (raw.get("summary") or {}).get("points") or []:
        named("summary", point.get("lines") or [])
    for sid, s in (raw.get("station_summary") or {}).items():
        for point in s.get("points") or []:
            named(f"station_summary {sid}", point.get("lines") or [])
    for sid, s in (raw.get("talking_about_now") or {}).items():
        named(f"talking_about_now {sid}", s.get("lines") or [])
    for a in raw.get("ask") or []:
        named("ask", a.get("sources") or [])
    for r in raw.get("described_rules") or []:
        named(f"described rule {r.get('id')}", r.get("matches") or [])
    for p in story.scene.get("plug") or []:
        if p.get("receiver") not in RECEIVERS or p.get("state") not in STATES:
            raise StoryError(
                f"{scene_name}: plug wants a receiver of {RECEIVERS} and a state of "
                f"{', '.join(STATES)}: {p}"
            )
    scene = story.scene

    def wrong(key: str, what: str) -> StoryError:
        return StoryError(f"{scene_name}: {key} {what}: {scene[key]!r}")

    if unknown := set(scene) - SCENE_KEYS:
        raise StoryError(
            f"{scene_name}: keys the fixture doesn't know: "
            f"{', '.join(sorted(unknown))} "
            f"(it knows {', '.join(sorted(SCENE_KEYS))})"
        )
    if isinstance(scene.get("look_done_before"), list) and (
        bad := set(scene["look_done_before"]) - set(GROUPS)
    ):
        raise StoryError(
            f"{scene_name}: look_done_before names {', '.join(sorted(bad))}, "
            f"not a group to look in ({', '.join(GROUPS)}; "
            "DAB is in other)"
        )
    if set(scene.get("faults") or []) - FAULTS:
        raise wrong("faults", f"takes only {', '.join(sorted(FAULTS))}")
    if set(scene.get("confirmed") or []) - set(KINDS):
        raise wrong("confirmed", f"takes kinds of radio: {', '.join(KINDS)}")
    if "receivers" in scene:
        kinds = antenna_kinds()
        recs = scene["receivers"]
        if (
            not isinstance(recs, dict)
            or not recs
            or set(recs) - set("abc")
            or (story.by_source("radio") and "a" not in recs)
        ):
            raise wrong(
                "receivers", "maps a, b or c (a when there are FM stations) to an antenna or null"
            )
        for spec in recs.values():
            if spec is not None and (
                not isinstance(spec, dict)
                or set(spec) - {"antenna", "size_cm", "place", "name"}
                or spec.get("antenna") not in (None, *kinds)
            ):
                raise wrong(
                    "receivers",
                    f"gives each an antenna kind ({', '.join(kinds)}) "
                    "or null, with size_cm, place and name",
                )
    tables, _ = story.antennas()
    for rid, antenna in (scene.get("antenna") or {}).items():
        if rid not in story.receivers or antenna not in (None, *tables):
            raise wrong(
                "antenna",
                f"maps a receiver of this home to null or one of "
                f"{', '.join(tables) or 'its antennas'}",
            )
    if scene.get("look_done_before") and not story.free:
        raise wrong("look_done_before", "needs a free receiver: this home's are all listening")
    jobs = set(JOB_MODELS) | set(MODELS)
    for job in scene.get("models_missing") or []:
        if job not in jobs and not job.startswith("speech:"):
            raise wrong(
                "models_missing",
                f"takes jobs ({', '.join(sorted(JOB_MODELS))}, speech:<language>) or model ids",
            )
    if scene.get("look_pace") is not None and float(scene["look_pace"]) <= 0:
        raise wrong("look_pace", "is a positive number (1 is as fast as a real dongle)")
    if len(story.by_source("radio")) > len(FM_MHZ):
        raise StoryError(f"at most {len(FM_MHZ)} radio stations: receiver A hears them all")
    for w in raw.get("watches") or []:
        if w.get("channel") not in CHANNELS_MHZ or w.get("receiver") != "b":
            raise StoryError(
                f"a watch is on receiver b, on a channel of {', '.join(CHANNELS_MHZ)}: {w}"
            )
    return story


def antenna_kinds() -> list[str]:
    """The kinds of antenna My setup knows (radio/antennas.toml)."""
    import tomllib

    import wavescribe

    path = Path(wavescribe.__file__).parent / "radio" / "antennas.toml"
    return [k["key"] for k in tomllib.loads(path.read_text(encoding="utf-8"))["kind"]]


def channel_hz(name: str) -> int:
    """A watched channel's frequency, by the name the story gives it."""
    return round(CHANNELS_MHZ[name] * 1e6)


def line_seconds(text: str) -> float:
    """How long a line takes to say: about 14 characters a second."""
    return max(2.0, round(len(text) / 14, 1))


def placeholder(entry: Any, models_dir: Path, hub: Path) -> list[Path]:
    """The files that make a model count as downloaded (``ModelRegistry.local_path``), empty:
    a Hugging Face model's snapshot at its pinned revision, or a URL model's file."""
    if entry.kind == "hf":
        owner, name = entry.location.split("/", 1)
        snap = hub / f"models--{owner}--{name}" / "snapshots" / entry.revision
        return [snap / "config.json"]
    return [models_dir / entry.id / entry.location.rsplit("/", 1)[-1]]


# -- the fixture's own events -------------------------------------------------------------------


class Events:
    """``events.jsonl``: one line per event, appended whole (the serve process writes to the
    same file), each with the fixture's time and the real one."""

    def __init__(self, path: Path, offset: float, wall: Any = time.time) -> None:
        self.path = path
        self.offset = offset  # the fixture's clock less the real one
        self.wall = wall  # the real clock (serve's own time.time is the fixture's)

    def say(self, event: str, **fields: Any) -> None:
        wall = self.wall()
        row = {"at": round(wall + self.offset, 3), "wall": round(wall, 3), "event": event, **fields}
        data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


# -- internet stations, played from here ------------------------------------------------------

STREAM_KBPS = 32


def make_streams(directory: Path, story: Story) -> dict[str, Path]:
    """A short MP3 for each internet station (a quiet tone, a pitch each), made once with
    ffmpeg; served round and round as the station's stream."""
    out = {}
    folder = directory / "streams"
    folder.mkdir(exist_ok=True)
    for n, sid in enumerate(["", *story.by_source("internet")]):
        path = folder / f"{sid or 'directory'}.mp3"
        if not path.exists():
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={330 + 110 * n}:duration=20:sample_rate=16000",
                    "-af",
                    "volume=0.05",
                    "-ac",
                    "1",
                    "-b:a",
                    f"{STREAM_KBPS}k",
                    str(path),
                ],
                check=True,
                timeout=60,
            )
        out[sid] = path
    return out


class _Streams(http.server.BaseHTTPRequestHandler):
    files: ClassVar[dict[str, Path]] = {}

    def do_GET(self) -> None:
        name = self.path.strip("/").removesuffix(".mp3")
        path = self.files.get(name) or self.files.get("")  # a directory station: the tone
        if path is None or "/" in name:
            self.send_error(404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        chunk = STREAM_KBPS * 1000 // 8 // 4  # a quarter of a second, sent at its own pace
        with suppress(OSError):
            while True:
                for i in range(0, len(data), chunk):
                    self.wfile.write(data[i : i + chunk])
                    time.sleep(0.25)

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def stream_server(files: dict[str, Path]) -> Iterator[str]:
    """A local server playing each file round and round at ``/<station id>.mp3``; yields its
    base URL."""
    handler = type("Streams", (_Streams,), {"files": files})
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


# -- plugging receivers in and out ----------------------------------------------------------------


def plug(directory: Path, receiver: str, state: str) -> None:
    """What receiver ``receiver``'s dongle does from now on (page_fixture's plug files)."""
    serial = SERIALS[RECEIVERS.index(receiver)]
    (directory / "plug" / serial).write_text("" if state == "plugged" else state)


def wait_for_go(directory: Path, stop: threading.Event) -> bool:
    go = directory / "go"
    while not stop.is_set():
        if go.exists():
            return True
        time.sleep(0.05)
    return False


def plug_schedule(directory: Path, story: Story, events: Events, stop: threading.Event) -> None:
    """The scene's plug changes, counted from the go signal."""
    changes = sorted(story.scene.get("plug") or [], key=lambda p: p.get("at_s", 0))
    if not changes or not wait_for_go(directory, stop):
        return
    began = time.monotonic()
    for p in changes:
        while time.monotonic() - began < float(p.get("at_s", 0)):
            if stop.wait(0.05):
                return
        plug(directory, p["receiver"], p["state"])
        events.say(
            "plugged" if p["state"] == "plugged" else "unplugged",
            receiver=p["receiver"],
            state=p["state"],
        )


# -- the homes --------------------------------------------------------------------------------

ANTENNAS = {
    "balcony-fm": {"name": "Balcony FM antenna", "kind": "fm", "place": "outdoors"},
    "window-dipole": {"name": "Window dipole", "kind": "dipole", "size_cm": 50, "place": "window"},
    "shelf-rod": {"name": "Shelf rod", "kind": "rod", "size_cm": 60, "place": "indoors"},
}
RECEIVER_ANTENNAS = {"a": "balcony-fm", "b": "window-dipole", "c": "shelf-rod"}
ANTENNA_NAMES = {"fm": "FM antenna"}  # a scene's antenna with no name: its kind, as a name
SEVERITY = {"keyword": "high", "llm": "medium"}


def watch_stations(story: Story) -> list[dict[str, Any]]:
    """The story's watches as stations: a band watched on receiver B, its lines in the language
    the story gives them."""
    out = []
    for n, w in enumerate(story.watches):
        said = [x for x in story.lines if x.get("at_mhz") == w["channel"]]
        out.append(
            {
                "id": f"watch-{n + 1}" if n else "two-metres",
                "name": "Two metres",
                "device": w["receiver"],
                "watch": BANDS.get(w["band"], w["band"]),
                "language": next((x["lang"] for x in said if x.get("lang")), "en"),
                "channel": w["channel"],
            }
        )
    return out


def setup_page(story: Story, streams: str) -> dict[str, Any]:
    """config/ui.toml of a home set up on the page: the journey finished, the Netherlands,
    receivers A to C with their antennas, the story's stations and rules."""
    from wavescribe import setup

    scene, start = story.scene, story.start
    stations: list[dict[str, Any]] = []
    for sid, mhz in zip(story.by_source("radio"), FM_MHZ, strict=False):
        s = story.stations[sid]
        stations.append(
            {"id": sid, "name": s["name"], "language": s["lang"], "device": "a", "fm_mhz": [mhz]}
        )
    for sid in story.by_source("internet"):
        s = story.stations[sid]
        stations.append(
            {"id": sid, "name": s["name"], "language": s["lang"], "stream": f"{streams}/{sid}.mp3"}
        )
    stations += [{k: v for k, v in w.items() if k != "channel"} for w in watch_stations(story)]
    tables, links = story.antennas()
    page: dict[str, Any] = {
        "setup": {
            "country": COUNTRY,
            "goals": list(setup.GOAL_IDS),
            "on_air": sorted({s["lang"] for s in story.stations.values()}),
            "steps": dict.fromkeys(setup.SKIPPABLE, "done"),
            "finished": int(start - 2 * 86400),
        },
        "home": {"translate_to": [HOME_LANGUAGE]},
        "radio": {
            "region": REGION,
            "receiver": {r: {"antenna": a} for r, a in links.items()},
            "confirmed": {"version": 1},
        },
        "antenna": [{"id": k, **v, "chargers_near": False} for k, v in tables.items()],
        "device": [
            {"id": r, "serial": SERIALS[RECEIVERS.index(r)], "center_mhz": mhz, "gain_db": 20}
            for r, mhz in CENTRES_MHZ.items()
            if r in story.receivers
        ],
        "station": stations,
        "run": {"stations": [s["id"] for s in stations]},
        "alerts": {
            "rule": [
                *(
                    {
                        "id": r["id"],
                        "kind": "keyword",
                        "terms": {lang: r["words"] for lang in r.get("languages") or ["en"]},
                        "severity": SEVERITY["keyword"],
                    }
                    for r in story.raw.get("rules") or []
                ),
                *(
                    {"id": r["id"], "kind": "llm", "prompt": r["text"], "severity": SEVERITY["llm"]}
                    for r in story.raw.get("described_rules") or []
                ),
            ]
        },
    }
    for kind in scene.get("confirmed", ["utility", "private"]):
        page["radio"]["confirmed"][kind] = {"listen": {"at": int(start - 2 * 86400), "by": "page"}}
    if story.look_groups is not None:
        page["radio"]["look_around"] = {"groups": story.look_groups}
    return page


def alerts_file() -> str:
    """The shipped alert settings (delivery, voices, actions) without its example rules: the
    home's rules are the story's, made on the page."""
    text = (ROOT / "config" / "alerts.example.toml").read_text(encoding="utf-8")
    kept, skipping = [], False
    for line in text.splitlines():
        if line.startswith("["):
            skipping = line.strip() == "[[rule]]"
        if not skipping:
            kept.append(line)
    return "\n".join(kept) + "\n"


# Made-up stations for the directory on the Internet screen, played from the local server.
DIRECTORY = (
    ("Radio Lindegroen", "The Netherlands", "NL", "dutch", "nl", "news,talk"),
    ("Klokslag FM", "The Netherlands", "NL", "dutch", "nl", "pop"),
    ("Onda Tamarisco", "Spain", "ES", "spanish", "es", "news"),
    ("Radio Sablière", "France", "FR", "french", "fr", "talk"),
    ("Hafenwelle", "Germany", "DE", "german", "de", "news,regional"),
    ("Stormglass Radio", "Ireland", "IE", "english", "en", "talk"),
)


def write_directory(directory: Path, streams: str) -> None:
    """The station directory's local copy (data/catalog), made up: the Internet screen
    searches it without the network."""
    import gzip

    from wavescribe.catalog.stations import SNAPSHOT_FIELDS

    rows = []
    for n, (name, country, code, language, tag, tags) in enumerate(DIRECTORY):
        slug = "".join(c for c in name.lower() if c.isalnum())
        row = {
            "stationuuid": f"00000000-0000-4000-8000-{n + 1:012d}",
            "name": name,
            "url": f"{streams}/{slug}.mp3",
            "homepage": "",
            "country": country,
            "countrycode": code,
            "language": language,
            "languagecodes": tag,
            "tags": tags,
            "codec": "MP3",
            "bitrate": STREAM_KBPS,
            "hls": 0,
            "lastcheckok": 1,
            "votes": 120 - n * 7,
            "clickcount": 40 - n,
            "favicon": "",
        }
        rows.append([row[f] for f in SNAPSHOT_FIELDS])
    folder = directory / "data" / "catalog"
    folder.mkdir(parents=True, exist_ok=True)
    data = {
        "format": 1,
        "fields": list(SNAPSHOT_FIELDS),
        "rows": rows,
        "source": "story fixture",
        "fetched": "2026-12-01",
    }
    (folder / "radio-browser.json.gz").write_bytes(gzip.compress(json.dumps(data).encode()))


def world(story: Story) -> dict[str, Any]:
    """The made-up sky: the story's FM stations with their RDS names and three more, an
    aircraft channel, a walkie-talkie, a car key's fob and a DAB block."""
    fm = [
        {
            "kind": "wfm",
            "mhz": mhz,
            "ps": story.stations[sid].get("ps", ""),
            "pi": hex(0x8201 + n),
            **{"pty": 1, "tp": 0, "ta": 0},  # news, with no traffic flags
            "tone_hz": 500 + 300 * n,
            "level": 0.15 - 0.03 * n,
        }
        for n, (sid, mhz) in enumerate(zip(story.by_source("radio"), FM_MHZ, strict=False))
    ]
    return {
        "clock": "wall",
        "pace": True,
        "rolloff_db": 6,
        "dc": 0.01,
        "transmitters": [
            *fm,
            {
                "kind": "wfm",
                "mhz": 89.6,
                "ps": "KUSTGOLF",
                "pi": "0x8211",
                "pty": 10,
                "tp": 0,
                "ta": 0,
                "level": 0.08,
            },
            {"kind": "wfm", "mhz": 101.8, "tone_hz": 400, "level": 0.05},
            {
                "kind": "wfm",
                "mhz": 104.4,
                "ps": "POLDERFM",
                "pi": "0x8212",
                "pty": 10,
                "tp": 0,
                "ta": 0,
                "level": 0.06,
            },
            {"kind": "am", "mhz": 120.5, "tone_hz": 800, "period_s": 10, "on_s": 4, "level": 0.3},
            {
                "kind": "nfm",
                "mhz": 446.05625,
                "period_s": 12,
                "on_s": 5,
                "start_s": 4,
                "level": 0.2,
            },
            {"kind": "line", "mhz": 433.92, "level": 0.1},
            {"kind": "block", "mhz": 211.648, "width_khz": 1536, "level": 0.3},
        ],
    }


def make_home(directory: Path, story: Story, streams: str) -> None:
    """The scene's home in ``directory``: a fresh one is empty but for the directory's copy;
    a set-up one has its settings, alert settings and models (stand-ins, empty files)."""
    write_directory(directory, streams)
    (directory / "world.json").write_text(json.dumps(world(story), indent=1))
    if story.home == "fresh":
        return
    from wavescribe.registry import ModelRegistry
    from wavescribe.settings import Settings

    config = directory / "config"
    config.mkdir(exist_ok=True)
    (config / "alerts.toml").write_text(alerts_file(), encoding="utf-8")
    page = setup_page(story, streams)
    Settings(config / "ui.toml").update(lambda d: d.update(page))
    registry = ModelRegistry.load()
    for model in MODELS:
        if model not in story.missing_models:
            entry = registry.get(model)
            for f in placeholder(entry, directory / "models", directory / "hf" / "hub"):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.touch()


# -- running it -------------------------------------------------------------------------------

MARK = ".story-fixture"


@dataclass
class Fixture:
    url: str
    directory: Path
    process: subprocess.Popen[bytes]
    events: Events
    story: Story

    def go(self) -> None:
        """The go signal, as whoever runs it gives it: lines and plug changes count from now."""
        (self.directory / "go").touch()


def clean(directory: Path) -> None:
    """``directory`` empty, made by this fixture before or new: never someone's own folder."""
    if directory.exists() and any(directory.iterdir()):
        if not (directory / MARK).exists():
            raise StoryError(f"{directory} isn't empty and wasn't made by the story fixture")
        streams = directory / "streams"
        for item in directory.iterdir():
            if item != streams:  # the MP3s are made once
                shutil.rmtree(item) if item.is_dir() else item.unlink()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / MARK).touch()


def environment(directory: Path, story: Story) -> dict[str, str]:
    """page_fixture's stand-ins for the dongles and the Mac, four receivers, ffmpeg for the
    internet stations, the scene's memory, the fixture's zone and the look's pace."""
    env = page_fixture.prepare(directory, terms=story.home == "setup")
    for name in ("stations.toml", "ui.toml"):  # page_fixture's own; this fixture's are in config/
        (directory / name).unlink(missing_ok=True)
    for tool in ("ffmpeg", "ffprobe"):
        if (found := shutil.which(tool)) and not (directory / "bin" / tool).exists():
            (directory / "bin" / tool).symlink_to(found)
    plugs = directory / "plug"
    for receiver in RECEIVERS:
        unplugged = story.home == "fresh" or receiver not in story.receivers
        plug(directory, receiver, "missing" if unplugged else "plugged")
    env |= {
        "FAKE_RTL_SERIALS": ",".join(SERIALS),
        "FAKE_RTL_TUNERS": ",".join(TUNERS),
        "FAKE_RTL_PLUG": str(plugs),
        "WAVESCRIBE_MEMORY_GB": str(story.scene.get("memory_gb", MEMORY_GB)),
        "TZ": ZONE,
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
    }
    env.pop("FAKE_POWER_TIMING", None)
    if (pace := story.scene.get("look_pace")) is not None:  # as long as a real dongle takes
        env["FAKE_POWER_TIMING"] = f"{1.2 * float(pace):.3f},{0.06 * float(pace):.3f}"
    return env


def _call(url: str, method: str = "GET", body: Any = None, timeout: float = 120) -> Any:
    request = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Wavescribe": "1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url}: {e.code} {e.read()[:500]!r}") from e


def earlier_summary(fixture: Fixture) -> None:
    """The summary the story says was made before the start (``summary.at_s``): made now over
    the hour before that time, by the scripted model, then dated then."""
    summary = fixture.story.raw.get("summary")
    if not summary:
        return
    at = fixture.story.start + float(summary.get("at_s", -300))
    stations = [s for s in fixture.story.stations]
    request_id = "story-fixture-summary"
    _call(
        fixture.url + "api/v1/digest",
        "POST",
        {"id": request_id, "stations": stations, "minutes": 60, "until": int(at)},
    )
    with sqlite3.connect(fixture.directory / "data" / "wavescribe.db", timeout=10) as db:
        db.execute("UPDATE digests SET made_at = ? WHERE request_id = ?", (at, request_id))


def earlier_look(fixture: Fixture, timeout: float = 180) -> None:
    """A look around before the scene, over the groups it names, so its finds are there."""
    if fixture.story.look_groups is None:
        return
    _call(fixture.url + "api/manage/radio/look", "POST", {"groups": fixture.story.look_groups})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        look = _call(fixture.url + "api/manage/radio/look")["look"] or {}
        if look.get("phase") == "error":
            raise RuntimeError(f"the look before the scene failed: {look.get('error')}")
        if look.get("phase") not in ("looking", "waiting"):
            return
        time.sleep(0.5)
    raise RuntimeError(f"the look before the scene didn't end within {timeout:g} s")


def earlier_alerts(fixture: Fixture, timeout: float = 90) -> None:
    """The alerts the story's rules in words raise on lines from before the start: in before
    the scene, as the model would have read those lines then."""
    story = fixture.story
    due = {
        r["id"]
        for r in story.raw.get("described_rules") or []
        if any(story.line(lid)["at_s"] < 0 for lid in r.get("matches") or [])
    }
    deadline = time.monotonic() + timeout
    while due and time.monotonic() < deadline:
        with suppress(FileNotFoundError):
            for row in (fixture.directory / "events.jsonl").read_text().splitlines():
                event = json.loads(row)
                if event["event"] == "alert":
                    due.discard(event.get("rule"))
        time.sleep(0.5)
    if due:
        raise RuntimeError(f"no alert from {', '.join(sorted(due))} within {timeout:g} s")


@contextmanager
def running(
    story_path: Path, scene_name: str, port: int, directory: Path, timeout: float = 120
) -> Iterator[Fixture]:
    """The scene ``scene_name`` of the story at ``story_path``, served on ``port`` from
    ``directory`` (emptied first), until the block ends. Yields once it is ready: serve
    answers, the earlier lines, summary and look are in, and ``ready`` is in events.jsonl."""
    story = load_story(story_path, scene_name)
    clean(directory)
    env = environment(directory, story)
    stop = threading.Event()
    with stream_server(make_streams(directory, story)) as streams:
        make_home(directory, story, streams)
        offset = story.start - time.time()
        plan = {
            "story": str(story_path.resolve()),
            "scene": scene_name,
            "dir": str(directory),
            "offset": offset,
            "home": story.home,
            "live_lines": story.live_lines,
            "memory_gb": story.scene.get("memory_gb", MEMORY_GB),
            "free_gb": story.scene.get("free_gb", FREE_GB),
            "faults": story.scene.get("faults") or [],
            "watches": [
                {"station": w["id"], "channel": w["channel"]} for w in watch_stations(story)
            ],
        }
        (directory / "plan.json").write_text(json.dumps(plan, indent=1))
        events = Events(directory / "events.jsonl", offset)
        log = (directory / "serve.log").open("wb")
        process = subprocess.Popen(
            [
                sys.executable,
                str(TESTS / "story_serve.py"),
                str(directory / "plan.json"),
                "serve",
                "--port",
                str(port),
                "--parent-pid",
                str(os.getpid()),
            ],
            cwd=directory,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        url = f"http://127.0.0.1:{port}/"
        fixture = Fixture(url, directory, process, events, story)
        try:
            page_fixture._wait_for(url + "api/state", process, timeout, directory / "serve.log")
            if story.home == "setup":
                if LLM not in story.missing_models:  # without it, nothing writes or reads
                    earlier_summary(fixture)
                    earlier_alerts(fixture)
                earlier_look(fixture)
            threading.Thread(
                target=plug_schedule, args=(directory, story, events, stop), daemon=True
            ).start()
            threading.Thread(
                target=lambda: wait_for_go(directory, stop) and events.say("go"), daemon=True
            ).start()
            events.say("ready", url=url, scene=scene_name, home=story.home)
            yield fixture
        finally:
            stop.set()
            process.send_signal(signal.SIGINT)
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            log.close()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--story", type=Path, required=True, help="the story's JSON")
    p.add_argument("--scene", required=True, help="the scene: a key of the story's scenes")
    p.add_argument("--port", type=int, default=8771)
    p.add_argument("--dir", type=Path, help="where it runs (default /tmp/wavescribe-story/<scene>)")
    args = p.parse_args()
    directory = args.dir or Path("/tmp/wavescribe-story") / args.scene
    try:
        with running(args.story, args.scene, args.port, directory.absolute()) as f:
            print(
                f"{f.url}  ready; touch {directory / 'go'} to start the scene; Ctrl-C stops it",
                flush=True,
            )
            with suppress(KeyboardInterrupt):
                f.process.wait()
    except StoryError as e:
        print(f"story fixture: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
