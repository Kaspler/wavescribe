# SPDX-License-Identifier: Apache-2.0
"""The model programs Wavescribe knows (``programs.toml``), and looking for them on this Mac.

Looking happens only when the person asks ("Look for model programs on this Mac"), never on its
own. It asks 127.0.0.1 and ::1 only, on the ports the table lists, for the program's own model
list (``GET /v1/models``) with a short timeout. Nothing else is touched: no model is pulled,
created, pushed or deleted, and no program's files are read.
"""

from __future__ import annotations

import functools
import json
import tomllib
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from importlib import resources
from typing import Any

from wavescribe import httpclient
from wavescribe.outside.client import GENERIC, Client, Limits, OutsideError, Program

HOSTS = ("127.0.0.1", "::1")


@functools.cache
def table() -> dict[str, Program]:
    raw = tomllib.loads(
        resources.files("wavescribe.outside").joinpath("programs.toml").read_text(encoding="utf-8")
    )
    out = {}
    for p in raw.get("program", []):
        out[p["id"]] = Program(
            p["id"],
            p["name"],
            tuple(p.get("ports", ())),
            p.get("version"),
            bool(p.get("transcribes", False)),
            dict(p.get("extra", {})),
            p.get("context"),
            p.get("remote_list"),
        )
    out.setdefault("generic", GENERIC)
    return out


def program(program_id: str) -> Program:
    return table().get(program_id, GENERIC)


def ports() -> list[tuple[int, str]]:
    """Each port looked at, with the program that usually answers there (the first listed)."""
    seen: dict[int, str] = {}
    for p in table().values():
        for port in p.ports:
            seen.setdefault(port, p.id)
    return sorted(seen.items())


def base_url(host: str, port: int) -> str:
    return f"http://[{host}]:{port}/v1" if ":" in host else f"http://{host}:{port}/v1"


Probe = Callable[[str, int], dict[str, Any] | None]


def probe(host: str, port: int, limits: Limits | None = None) -> dict[str, Any] | None:
    """What answers at ``host:port`` with a model list, or None when nothing does."""
    limits = limits or Limits()
    guess = program(dict(ports()).get(port, "generic"))
    base = base_url(host, port)
    client = Client(base, program=guess, limits=Limits(retries=0, look_s=limits.look_s))
    try:
        models = client.models(timeout=limits.look_s)
    except OutsideError:
        return None
    found: dict[str, Any] = {
        "address": base,
        "port": port,
        "program": guess.id,
        "name": guess.name,
        "models": models,
        "version": None,
        "transcribes": guess.transcribes,
        "tested": False,
    }
    if guess.version:
        found["version"] = _version(host, port, guess.version, limits.look_s)
    if guess.context:
        found["note"] = guess.context
    return found


def _version(host: str, port: int, path: str, timeout: float) -> str | None:
    url = base_url(host, port).removesuffix("/v1") + path
    opener = httpclient.opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(
            urllib.request.Request(url, headers={"User-Agent": "Wavescribe"}), timeout=timeout
        ) as resp:
            v = json.loads(resp.read(4000)).get("version")
    except Exception:  # noqa: BLE001 - a program that doesn't answer has no version to show
        return None
    return v[:40] if isinstance(v, str) else None


def look(probe_fn: Probe | None = None) -> list[dict[str, Any]]:
    """The model programs answering on this Mac now, each once (a program that answers on both
    127.0.0.1 and ::1 is listed at the first)."""
    fn = probe_fn or probe
    asks = [(h, port) for port, _ in ports() for h in HOSTS]
    with ThreadPoolExecutor(max_workers=6) as pool:
        answers = list(pool.map(lambda hp: fn(*hp), asks))
    out, seen = [], set()
    for (_, port), found in zip(asks, answers, strict=True):
        if found and port not in seen:
            seen.add(port)
            out.append(found)
    return out
