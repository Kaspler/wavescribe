# SPDX-License-Identifier: Apache-2.0
"""A digest as ``wavescribe digest --json`` prints it: what ``POST /api/v1/digest`` gives, with its
utterances and alerts in the feed's shapes (``events``), as everywhere else."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from wavescribe.agent.client import Client
from wavescribe.events import alert_event, utterance_event

KEPT = (
    "text",
    "points",
    "window",
    "counts",
    "outcome",
    "notice",
    "unread",
    "language",
    "ai_generated",
    "model",
    "speech",
)


@dataclass(frozen=True)
class _Station:
    """A station as ``events.station_ref`` reads one."""

    id: str
    name: str
    language: str | None
    privacy: str | None


def digested(client: Client, out: dict[str, Any]) -> dict[str, Any]:
    """``out``, a digest from the server, with its sources and alerts in the feed's shapes."""
    sources = out["sources"]
    cited = [{"n": s["n"], **e} for s, e in zip(sources, utterances(client, sources), strict=True)]
    return {
        **{k: out[k] for k in KEPT if k in out},
        "sources": cited,
        "alerts": [
            {**e, "announced_at": a["announced_at"]}
            for a, e in zip(out["alerts"], alerts(client, out["alerts"]), strict=True)
        ],
    }


def alerts(client: Client, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stored alerts (a digest's) in the feed's shape."""
    if not rows:
        return []
    node = client.get("/feed/v1/node")
    refs = {
        s["id"]: _Station(s["id"], s.get("name") or s["id"], s.get("language"), s.get("privacy"))
        for s in client.get("/feed/v1/stations")
    }
    return [alert_event(a, refs, node) for a in rows]


def utterances(client: Client, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Utterances as the page's routes give them (a digest's sources) in the feed's shape, each
    keeping the class it was heard under."""
    if not rows:
        return []
    known = {s["id"]: s for s in client.get("/feed/v1/stations")}
    node = client.get("/feed/v1/node")
    out = []
    for u in rows:
        s = known.get(u["station"], {})
        ref = _Station(
            u["station"], s.get("name") or u["station"], s.get("language"), u.get("privacy")
        )
        out.append(utterance_event(u, {ref.id: ref}, node))
    return out
