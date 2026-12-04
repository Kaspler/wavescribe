# SPDX-License-Identifier: Apache-2.0
"""scripts/capacity.py: how a step is judged, how the steps go, and the registry block it
writes, against a made-up server on a made-up clock."""

from __future__ import annotations

import argparse
import importlib.util
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "capacity.py"
_spec = importlib.util.spec_from_file_location("capacity", SCRIPT)
assert _spec is not None and _spec.loader is not None
capacity = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("capacity", capacity)  # its dataclasses look it up
_spec.loader.exec_module(capacity)


def row(load: str = "ok", **kw: Any) -> dict[str, Any]:
    return {
        "load": load,
        "dropped_asr": 0,
        "dropped_mt": 0,
        "lost_asr": 0,
        "lost_mt": 0,
        "dropped_why": "",
        "text_p95_max": 12.0,
        "wait_p95_max": 0.8,
        "translated_p95_max": 20.0,
        "asr_queue": 0,
        "mt_queue": 0,
        "paused": 0,
        **kw,
    }


def judge(rows: list[dict[str, Any]], translating: bool = False) -> list[str]:
    return capacity.verdict(rows, translating=translating, wait_p95=5.0, translated_p95=60.0)


def test_a_step_keeps_up_only_when_nothing_is_lost_to_load_late_or_growing() -> None:
    assert judge([row()] * 20) == []
    assert judge([row()] * 19 + [row("behind")]) == []  # 95 % ok
    assert judge([row()] * 18 + [row("behind")] * 2) == ["load ok in only 90% of samples"]
    assert judge([row()] * 19 + [row("overloaded")])[0] == "overloaded in 1 of 20 samples"
    assert judge([row(), row(lost_asr=3, dropped_asr=3)]) == ["3 utterances lost to load"]
    assert judge([row(), row(dropped_asr=1, dropped_why="asr:failed=1")]) == []  # not load
    # From the end of speech is recorded only: long speech waits for a pause at any load.
    assert judge([row(), row(text_p95_max=22.0)]) == []
    assert judge([row(), row(wait_p95_max=6.2)]) == [
        "text came 6.2 s after the speech was handed over, at the 95th percentile"
    ]
    assert judge([row(asr_queue=q) for q in range(12)]) == ["the speech queue kept growing"]
    assert judge([]) == ["no sample was taken"]
    gone = {**dict.fromkeys(capacity.FIELDS[4:]), "load": "unreachable", "speaking": 0}
    assert judge([row()] * 10 + [gone]) == ["load ok in only 91% of samples"]
    older = {"wait_p95_max": None, "dropped_why": None, "lost_asr": None, "lost_mt": None}
    assert judge([row(**older)] * 3)[0].startswith("the server doesn't say how long")
    # Translating: its own losses to load count, and never before; a decline never does.
    late = [row(), row(lost_mt=2, dropped_mt=3, paused=1, translated_p95_max=90.0)]
    assert judge(late) == []
    assert judge(late, translating=True) == [
        "2 lines lost to load (untranslated)",
        "a station's translation gave way",
        "translations came 90.0 s after speech at the 95th percentile",
    ]
    declined = [row(), row(dropped_mt=1, dropped_why="mt:declined=1")]
    assert judge(declined, translating=True) == []
    assert capacity.dropped(declined) == {"mt:declined": 1}  # said, on its own
    assert capacity.dropped(
        [row(dropped_why="mt:declined=1"), row(dropped_why="asr:full=2;mt:declined=2")]
    ) == {"asr:full": 2, "mt:declined": 1}


class Sky(capacity.Server):
    """A serve that keeps up with ``write`` stations at most, ``translate`` of them translated;
    station ``dead`` never connects. The script's own Server, answered by path: what it asks
    is kept in ``asked``."""

    def __init__(self, ids: list[str], write: int, translate: int, dead: str = "") -> None:
        self.on: set[str] = set()
        self.into: dict[str, list[str]] = {i: ["xx"] for i in ids}
        self.write, self.translate_max, self.dead = write, translate, dead
        self.ids = ids
        self.asked: list[tuple[str, str]] = []
        self.followed: set[str] = set()  # stations another machine writes

    def call(self, method: str, path: str, body: Any = None) -> Any:
        self.asked.append((method, path))
        parts = path.split("/")
        if (method, path) == ("GET", "/api/v1/health"):
            return self.view()
        if (method, path) == ("GET", "/api/v1/stations"):
            return {"stations": [self.station(i) for i in self.ids]}
        if method == "POST" and parts[:4] == ["", "api", "v1", "stations"]:
            sid = parts[4]
            if parts[5:] in (["start"], ["stop"]):
                (self.on.add if parts[5] == "start" else self.on.discard)(sid)
                return {"ok": True}
            if not parts[5:]:
                self.into[sid] = list(body["translate_to"])
                return self.station(sid)
        raise AssertionError(f"not a route the serve has: {method} {path}")

    def station(self, i: str) -> dict[str, Any]:
        return {
            "id": i,
            "language": "en" if i == "e" else "fr",
            "running": False,
            "translate_to": self.into[i],
            "kind": "remote" if i in self.followed else "stream",
        }

    def view(self) -> dict[str, Any]:
        live = [i for i in self.on if i != self.dead]
        k = sum(1 for i in live if self.into[i])
        ok = len(live) <= self.write and k <= self.translate_max
        return {
            "pipeline": {
                "load": {"state": "ok" if ok else "overloaded"},
                "asr_busy": 0.1 * len(live),
                "asr_queue": 0,
                "mt_queue": 0,
                "dropped": {},
                "dropped_why": {},
                "lag": {},
                "stations": {i: {"connected": True} for i in live},
                "models": {"asr": ["parakeet-tdt-0.6b-v3"], "mt": "qwen3.5-9b"},
            }
        }


def run_of(sky: Sky, tmp: Path, **kw: Any) -> Any:
    t = [0.0]
    args = argparse.Namespace(
        **{
            "start": 2,
            "step": 2,
            "warm": 60.0,
            "hold": 120.0,
            "every": 15.0,
            "wait_p95": 5.0,
            "translated_p95": 60.0,
            "pid": None,
            "into": "en",
            "no_translate": False,
            "out": tmp,
            "write_at_least": None,
            "write_max": None,
            "translate_from": 1,
            **kw,
        }
    )

    def sleep(s: float) -> None:
        t[0] += s

    return capacity.Run(sky, args, now=lambda: t[0], sleep=sleep)


def test_the_steps_stop_at_the_first_that_doesnt_keep_up_and_write_the_block(
    tmp_path: Path,
) -> None:
    ids = ["a", "b", "c", "d", "e", "f", "g", "h"]
    sky = Sky(ids, write=4, translate=2, dead="c")
    run = run_of(sky, tmp_path)
    assert run.measure(ids, {i: s["language"] for i, s in sky.stations().items()}) == 0
    writes = [(s.n, s.kept_up, s.stations) for s in run.steps if s.phase == "write"]
    # c never connects: it is left out and d taken in its place.
    assert writes == [
        (2, True, ["a", "b"]),
        (4, True, ["a", "b", "d", "e"]),
        (6, False, ["a", "b", "d", "e", "f", "g"]),
    ]
    trans = [(s.k, s.kept_up) for s in run.steps if s.phase == "translate"]
    assert trans == [(1, True), (2, True), (3, False)]  # e, in English already, passed over
    assert sky.into["e"] == []
    got = tomllib.loads((tmp_path / "capacity.toml").read_text())["measured_capacity"][0]
    assert (got["write_max"], got["translate_max"]) == (4, 2)
    assert got["models"] == ["parakeet-tdt-0.6b-v3", "qwen3.5-9b"]
    assert "stepped by 2" in got["measured"] and "at least" not in got["measured"]
    assert "write_at_least" not in got and "translate_at_least" not in got
    shapes = {(m, "/".join("{id}" if x in ids else x for x in p.split("/"))) for m, p in sky.asked}
    assert shapes == {
        ("GET", "/api/v1/health"),
        ("GET", "/api/v1/stations"),
        ("POST", "/api/v1/stations/{id}/start"),
        ("POST", "/api/v1/stations/{id}/stop"),
        ("POST", "/api/v1/stations/{id}"),
    }


def test_every_station_keeping_up_makes_a_floor_and_a_first_failure_writes_nothing(
    tmp_path: Path,
) -> None:
    ids = ["a", "b", "c", "d"]
    run = run_of(Sky(ids, write=9, translate=9), tmp_path / "all", no_translate=True)
    assert run.measure(ids, {}) == 0
    got = tomllib.loads((tmp_path / "all" / "capacity.toml").read_text())
    got = got["measured_capacity"][0]
    assert got["write_at_least"] == 4 and "write_max" not in got  # not measured higher
    assert "translate_max" not in got and "translate_at_least" not in got
    assert got["measured"].startswith(capacity.time.strftime("%Y-%m-%d: at least 4 talk "))
    assert "not measured higher" in got["measured"]
    (tmp_path / "none").mkdir()
    run = run_of(Sky(ids, write=1, translate=0), tmp_path / "none")
    assert run.measure(ids, {}) == 1
    assert not (tmp_path / "none" / "capacity.toml").exists()


def test_an_earlier_runs_writing_is_carried_and_translating_starts_where_asked(
    tmp_path: Path,
) -> None:
    ids = ["a", "b", "c", "d", "e", "f"]
    sky = Sky(ids, write=9, translate=3)
    run = run_of(sky, tmp_path, write_at_least=4, translate_from=2)
    kinds = {i: "sdr" if i == "a" else "stream" for i in ids}
    assert run.measure(ids, {i: s["language"] for i, s in sky.stations().items()}, kinds) == 0
    assert [s.phase for s in run.steps] == ["translate"] * 3  # no writing step
    assert [(s.k, s.kept_up) for s in run.steps] == [(2, True), (3, True), (4, False)]
    got = tomllib.loads((tmp_path / "capacity.toml").read_text())["measured_capacity"][0]
    assert (got["write_at_least"], got["translate_max"]) == (4, 3)
    assert (
        "at least 4 talk stations written at once (1 of them radio, 3 internet streams), "
        "from an earlier run; 3 of them translated into one language;" in got["measured"]
    )
    assert "stepped by" not in got["measured"]


def test_the_block_reads_as_the_registry_reads_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from wavescribe import registry

    block = capacity.capacity_toml(
        "Apple M9", 16, ["parakeet-tdt-0.6b-v3", "qwen3.5-9b"], 3, 1, "2026-01-01: stepped by 2"
    )
    text = registry.resources.files("wavescribe").joinpath("models.toml").read_text()

    class Package:
        def joinpath(self, _name: str) -> Package:
            return self

        def read_text(self, encoding: str = "utf-8") -> str:
            return text + "\n" + block

    monkeypatch.setattr(registry.resources, "files", lambda _pkg: Package())
    got = registry.ModelRegistry.load(local=None, catalog=None).capacity_for("Apple M9", 16.0)
    assert got is not None
    assert (got.write_max, got.translate_max, got.models) == (
        3,
        1,
        ("parakeet-tdt-0.6b-v3", "qwen3.5-9b"),
    )
    assert got.measured == "2026-01-01: stepped by 2"
    block = capacity.capacity_toml(
        "Apple M9", 16, ["parakeet-tdt-0.6b-v3"], 14, 3, "floors", True, True
    )
    got = registry.ModelRegistry.load(local=None, catalog=None).capacity_for("Apple M9", 16.0)
    assert got is not None
    assert (got.write_max, got.write_at_least, got.translate_max, got.translate_at_least) == (
        None,
        14,
        None,
        3,
    )


def test_a_station_followed_from_elsewhere_is_refused_before_any_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    sky = Sky(["a", "far"], write=4, translate=2)
    sky.followed = {"far"}
    monkeypatch.setattr(capacity, "Server", lambda url: sky)
    monkeypatch.chdir(tmp_path)  # the script moves to the home it is given
    argv = ["--url", "http://127.0.0.1:9/", "--home", str(tmp_path), "--stations", "a,far"]
    with pytest.raises(SystemExit) as e:
        capacity.main([*argv, "--no-translate", "--out", str(tmp_path / "out")])
    assert e.value.code == 2
    assert "followed from another machine, which writes them there: far;" in (
        capsys.readouterr().err
    )
    assert sky.asked == [("GET", "/api/v1/stations")]  # nothing started, nothing waited for
