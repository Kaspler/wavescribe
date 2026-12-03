# SPDX-License-Identifier: Apache-2.0
"""Digests for the tests: lines and alerts put in a store, a store stocked with them, a stand-in
language model that answers in turn, a digester on them, the page's server with a digester, asked
from this machine or another, a digest on a schedule with the voices that say it, and a digest's
answer as the store keeps it."""

import dataclasses
import threading
from datetime import datetime
from pathlib import Path

from tests.support.app import Running, make_app
from tests.support.pipeline import result, station
from tests.support.v1 import Unlimited, call
from wavescribe.alerts import Alert, Voice
from wavescribe.clock import PruneClock
from wavescribe.digest.digester import Digester
from wavescribe.digest.schedule import Schedule, Scheduler
from wavescribe.digest.speech import Speaker, Speech
from wavescribe.radio.bandplan import exports
from wavescribe.store import Store

NOW = datetime(2026, 3, 4, 12, 0).timestamp()
MIN = 60.0


class FakeLlm:
    """Answers each prompt with the next of ``replies`` (the last one again when they run
    out), and keeps the prompts it was given."""

    model_id = "fake-llm"

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.last_stats: dict[str, float] = {}

    def complete(self, messages, *, max_tokens=512, on_text=None) -> str:
        self.prompts.append(messages[-1]["content"])
        return self.replies[min(len(self.prompts), len(self.replies)) - 1]


def add(
    store: Store,
    sid: str,
    text: str,
    t: float,
    *,
    en: str | None = None,
    flags: tuple[str, ...] = (),
    privacy: str = "broadcast",
    lang: str = "pt-PT",
) -> int:
    r = result(sid, text, t, lang)
    r = dataclasses.replace(r, flags=flags, station=dataclasses.replace(r.station, privacy=privacy))
    seg = store.add_transcript(r)
    if en is not None:
        r.translations["en"] = en
        r.translations_model = "fake-mt"
        store.add_translations(r)
    return seg


def stocked(tmp_path: Path) -> Store:
    store = Store(tmp_path / "w.db")
    # What is said here is dated from NOW, so ages are counted from NOW too. By the wall clock
    # amateur radio's lines, and the summaries made from them, would be months old, past their
    # days, and go whenever the store's own pruner happened to run during a test.
    store.prune_now = PruneClock(lambda: NOW)
    add(
        store,
        "a",
        "Corte de água amanhã no centro da vila",
        NOW - 50 * MIN,
        en="Water cut tomorrow in the town centre",
    )
    add(store, "a", "Bom dia.", NOW - 45 * MIN, en="Good morning.")  # an ident: skipped
    add(
        store, "a", "I wanna dance with somebody tonight", NOW - 40 * MIN, flags=("lang:en",)
    )  # a song: skipped
    add(
        store,
        "b",
        "Previsão de chuva forte para a tarde",
        NOW - 30 * MIN,
        en="Heavy rain forecast for the afternoon",
    )
    add(
        store,
        "b",
        "Previsão de chuva forte para a tarde",
        NOW - 20 * MIN,
        en="Heavy rain forecast for the afternoon",
    )  # a repeat: skipped
    add(store, "b", "A ponte velha fecha às dez da noite", NOW - 10 * MIN)  # not translated
    add(store, "a", "Corte de água há dois dias", NOW - 48 * 60 * MIN, en="Two days ago")
    return store


STATIONS = [station("a"), station("b"), station("c", language="uk")]


def digester(store: Store, llm=None, *, stations=STATIONS, submit=None, home="en") -> Digester:
    def at_once(run, given_up) -> bool:
        run(llm)
        return True

    return Digester(
        store, lambda: stations, submit or at_once, home=lambda: home, clock=lambda: NOW
    )


def talk(store: Store, sid: str, since: float, until: float, every: float = 2 * MIN) -> None:
    """A line of made-up talk on ``sid`` every ``every`` seconds from ``since``."""
    for i in range(int((until - since) // every)):
        add(store, sid, f"{sid} fala de mais uma coisa, a de agora {i}", since + i * every)


def kept(store: Store, a: Alert, announced_at: float | None = None) -> Alert:
    """``a`` in the store as the alerter leaves it: announced at ``announced_at`` (by default
    when it was first heard) when its status says somebody was told."""
    store.add_alert(a)
    if a.status in ("delivered", "partial"):
        a.delivered_at = a.first_at if announced_at is None else announced_at
        a.delivered_severity = a.severity
        store.update_delivery(a)
    return a


LOCAL = {"X-Wavescribe": "1", "Content-Type": "application/json"}  # the page's header
FROM_LAN = {**LOCAL, "X-Forwarded-For": "192.168.1.20"}  # every proxied request is another's
# The served app's two stations, each named by its id.
SERVED = {
    "defaults": {"language": "pt-PT", "translate_to": ["en"]},
    "station": [{"id": s, "name": s, "stream": f"http://example.test/{s}"} for s in "ab"],
}


def post(node: Running, body: object, headers: dict[str, str] = LOCAL) -> tuple[int, dict]:
    """A digest asked for as the page asks (``POST /api/v1/digest``): (status, JSON)."""
    status, out, _ = call(node, "POST", "/digest", body=body, headers=headers)
    return status, out


def at_once(llm):
    def submit(run, given_up) -> bool:
        run(llm)
        return True

    return submit


class Serving:
    """An app behind its server (tests/support/app.py) over ``store``, which the test filled,
    whose digests ``llm`` writes."""

    def __init__(self, store: Store, llm=None, *, submit=None, **digester) -> None:
        self.node = Running(make_app(store.path.parent, "serving", stations=SERVED, store=store))
        self.server, self.hub = self.node.server, self.node.app.hub
        entry = dataclasses.replace(self.hub.plan.mt[0], backend="mlx-lm")  # an LLM translator
        self.hub.plan = dataclasses.replace(self.hub.plan, mt=(entry, Path()))
        # Other machines get past the gate (as with --allow-remote-ask --public-read), and the
        # page's digests are never told to wait their turn: these tests are about what they
        # get. The gate and the allowance have their own tests (test_v1_grants.py).
        self.server.remote_ask = self.server.public_read = True
        self.server.api_limits = Unlimited()
        self.llm = llm or FakeLlm("- Water is cut tomorrow [1].")
        self.hub.digester = Digester(
            store,
            lambda: self.hub.config.stations,
            submit or at_once(self.llm),
            home=digester.pop("home", lambda: "en"),  # a language chosen, unless a test says not
            clock=lambda: NOW,
            **digester,
        )

    def close(self) -> None:
        self.node.close()


VOICES = {"en": Voice("Samantha", "An alert.")}
TWO_POINTS = "- Water is cut tomorrow [1].\n- Heavy rain this afternoon [2]."


def scheduled(
    store, llm, schedule: Schedule, actions, *, clock=None, submit=None, digester=None, **kw
):
    clock = clock or (lambda: NOW)

    def at_once(run, given_up) -> bool:
        run(llm)
        return True

    speaker = Speaker(Speech(actions), lambda: VOICES, threading.Event())
    return Scheduler(
        schedule,
        Digester(
            store,
            lambda: STATIONS,
            submit or at_once,
            home=lambda: "en",
            clock=clock,
            **(digester or {}),
        ),
        speaker,
        exports=lambda: exports(STATIONS),
        closed=threading.Event(),
        clock=clock,
        **kw,
    )


def made(since: float, *, stations=("a",), rid: str = "made-0001", text: str = "- a: x [1]"):
    """A digest's answer as ``Digest.payload`` gives it, for the store alone."""
    return {
        "id": rid,
        "kind": "digest",
        "language": "en",
        "stations": list(stations),
        "names": {s: s.upper() for s in stations},
        "window": {"since": round(since), "until": round(since) + 3600, "minutes": 60.0},
        "counts": {
            "said": 3,
            "read": 2,
            "skipped": 0,
            "weak": 1,
            "calls": 1,
            "uncited": 0,
            "stations": dict.fromkeys(stations, 3),
        },
        "alerts": [],
        "points": [{"text": "x", "stations": list(stations), "sources": [1]}],
        "sources": [{"n": 1, "id": 7, "station": stations[0], "text": "y", "privacy": None}],
        "outcome": "points",
        "unread": {},
        "notice": "Written by the local model from 2 of 3 lines heard.",
        "text": text,
        "model": "fake-llm",
        "timings": {"model_ms": 5},
    }
