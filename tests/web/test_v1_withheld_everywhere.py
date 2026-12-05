# SPDX-License-Identifier: Apache-2.0
"""What ``/api/v1`` gives a token of a kind of radio it isn't given, walked in the world of
tests/support/withheld.py, where each sort of place is private radio, or a place given only
for what is heard there, and the barred token isn't given private radio. The walk holds the
answers below to two checks: none holds a place of that kind in a form ``found`` looks for
(``bandplan.may_tell_where``), and none holds a word of a line said on a station of that kind
or of its translation. It shows nothing of routes, answers or forms it doesn't take. It takes:

- every GET route of the route table, read from the table, so a route added later is walked
  (an admin route with an admin token given the same kinds): before the changes, again once
  Hear it's loan is kept, and again after them all, so a view taken after an act is checked;
- the radio routes that change something: keep, change, role, move (pinned, forced, a look),
  undo, keep a loan, tune, start and stop, and, once Hear it's loan is kept, a tune inside the
  window of the receiver it plays on and a small move of that receiver, then its undo;
- the sweeps: D's scan stopped, one over a range wholly private run and stopped, a look at a
  broadcast place run and stopped; the look-around setting; the hand tuner on D at broadcast
  radio, its scan, a station made of it, and closed;
- a spectrum and a waterfall of each receiver, the axis included, a signal planted in A's
  window (private radio) among them;
- the events stream, every kind of event, over one change (listening paused), a line heard on
  the tuned station meanwhile;
- the agent tools (``wavescribe mcp``'s session, in this process): a search for that line and
  the lines heard, with the first walk, and the wait for live events while it is heard again;
- the reader, a request with no token from another machine on the network and through a proxy
  under ``--public-read``, on each GET route it reads (``READS``), with the first walk: each
  answered as the walking token is then, but ``GET /``, which names who asks, and its lines as
  the feed gives them to another machine (``read_along``).

The line, said on the tuned station (private radio, kept here) with its translation, is kept
before the first walk and heard again live for the events stream and the agent's wait. An alert
rule matches it by a word of it, and a line of the broadcast station on A after it: one alert,
first heard on private radio, which each alert a line's hit names (``hits_named``) opens for
the same caller, the walking token and the reader. Each alert read says of its delivery only
whether each action worked, and where its words matched only where its words are given.

Then the barred token alone (``refused_alike``): each verb aimed at private radio (Hear it, its
scan and lockout, a tune, the hand tuner, its scan and lockout, adding a station, a look at a
place) is refused, 403 not_given; each route that takes a frequency (save, name, forget, note)
is refused with one answer, there or not; each that takes an id of private radio (a mark, a
found place, a find of the plan) answers as for an id nothing has; forgetting all the scans
heard forgets what it is given; and nothing of any of it changes.

Each answer is 200 but the refusals named in ``REFUSED``, and both walks take the same routes
with the same answers, but what ``BARRED_REFUSED`` adds for the barred token: the routes of the
tuned station, which is none to it, and a tune aimed at private radio. A place is found in a
body as any of its frequencies (a receiver's centre and the edges of what it takes in) in Hz,
kHz or MHz, to within a few hertz, or as a view rounds it, and any number to four figures
inside a span (a receiver's window, a range swept: a midpoint) where the kind there isn't the
barred token's. The barred token is told none of them, no answer to it names a station of
private radio (the tuned one, the covered one), by id or by name, but its own input in the
refusal of a route it gave the id, and none holds a word of the line said on the tuned station
or of its translation. The same walk with
tokens given every kind the ordinary way (each kind sent out and confirmed), in a world of its
own, is told every place and that line, so a world that holds none can't pass, and the planted
signal's levels, which the barred token is given none of.

The log half: the world keeps private radio's finds once it is set (its catch is in the history
only so), and from then the log may say where they are, as the person chose. The setup until
then is checked; then the GET walk, which needs the catch, runs; then private radio's words are
no longer kept ("never"), and from there to the end, the app stopped, the log says no place of
either world: the station's id is the one value left out of that search. A route the walk
leaves out is listed with why, and a route of the table in neither list fails the test.

The receivers are fake and rtl_sdr is a stand-in: nothing real is opened, nothing plays. Nothing
outside this machine is reached (tests/support/elsewhere.py's guard): the model hub's search,
online by its nature, is refused."""

from __future__ import annotations

import base64
import http.client
import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import wavescribe.web.v1  # noqa: F401 (fills the route table)
from tests.support import withheld
from tests.support.elsewhere import ElsewhereConnection, no_outside  # noqa: F401 (a fixture)
from tests.support.v1 import Unlimited, call, token
from tests.support.wait import wait_for
from tests.support.withheld import (
    DEVICES,
    LONG,
    NOTED_HZ,
    RECEIVER_HZ,
    SAVED_HZ,
    SCAN_HZ,
    SCANNING_HZ,
    TUNED_HZ,
    UNHEARD,
    Withheld,
    edges,
    figures,
    world,
    written,
)
from wavescribe.agent.mcp import Session
from wavescribe.asr import Transcript
from wavescribe.dsp import OFF_CENTRE_HZ
from wavescribe.pipeline import Result
from wavescribe.radio import bandplan
from wavescribe.radio.bandplan import mhz_text
from wavescribe.radio.receiver import NO_LEVEL
from wavescribe.segment import Utterance
from wavescribe.web.v1.table import READS, ROUTES

# Where the receiver sent to the tuned station sits, as a cover would place one for it: a
# little below it, on a whole kHz (radio/cover.py). Private radio too.
COVER_HZ = round((TUNED_HZ - OFF_CENTRE_HZ["nfm"]) / 1e3) * 1000
FM, FM_LOOK, FM_TUNE = 100.0, 100.2, 99.0
# Inside C's window once Hear it's loan is kept there: a private frequency tuned (C writes it),
# and where C is moved a little, Hear it still in its window, so that place is a secret too.
IN_EAR_WINDOW_MHZ = 146.4183
NUDGED_HZ = 145_791_700
FM_HAND = 97.5  # where the hand tuner takes D, free once its scan is stopped
# A steady signal planted in A's window, private radio: its level is the every-kind token's.
PLANTED_HZ = RECEIVER_HZ + 400_000
NOTHING_HZ = 170_986_200  # private radio where nothing is found, saved, noted or heard
NOBODY = 999_999_999  # an id no mark and no find has
QUIET_S = 1.0  # the events stream, read past the pause until it has said nothing this long
GIVEN = frozenset({"broadcast", "amateur"})  # the kinds the barred token is given

# A line said on the tuned station (private radio, kept here) and its translation: no answer
# to the barred token holds a word of either. "MHz" in it is what the search walked looks for.
SAID = "Am Leuchtturm der Nordmole wartet die Fähre, sagt sie auf MHz"
TRANSLATION = "The ferry waits at the lighthouse on the north breakwater, it says"
SAID_WORDS = ("leuchtturm", "nordmole", "lighthouse", "breakwater")
# An alert rule the line said matches by a word of it that isn't one of those, and a line of the
# broadcast station on A after it that matches it too: one alert, first heard on private radio.
RULE = {"id": "ferry", "terms": {"de": ["Fähre"]}, "severity": "high"}
ALSO = "Die Fähre fährt heute nicht"

QUERIES: dict[str, str] = {  # what each GET route that needs a query is given
    "GET /search": "q=MHz",
    "GET /utterances/days": "station={station}",  # the tuned station's, private radio
    "GET /radio/scans": "lo=150&hi=450",
    "GET /radio/antenna_reach": "kind=whip",
    "GET /radio/moment": f"mhz={FM}",  # broadcast, which every token is given
    "GET /models/plan": "want=read&languages=de",
}
APART = {
    "GET /events": "walked apart, over pausing listening",
    "GET /receivers/{id}/closeup": "walked apart, of the receivers whose pictures are drawn",
}
CLOSEUP = "?lo=0&hi=2000"  # a close-up asked for of all the dial: cut to the receiver's window
PROXIED = {"X-Forwarded-For": "192.0.2.7"}  # through a proxy: another machine's request
# The radio routes that change something; ``walk`` gives each its receiver and body.
CHANGES = (
    "POST /radio/ear/keep",
    "POST /receivers/{id}",
    "POST /receivers/{id}/role",
    "POST /receivers/{id}/move",
    "POST /receivers/{id}/undo",
    "POST /receivers/{id}/loan/keep",
    "POST /radio/tune",
    "POST /stations/{id}/start",
    "POST /stations/{id}/stop",
    "DELETE /radio/scan",
    "POST /radio/scan",
    "POST /radio/look",
    "DELETE /radio/look",
    "POST /radio/look_around",
    "POST /radio/hand/{id}",
    "POST /radio/hand/{id}/station",
    "POST /radio/hand/{id}/scan",
    "DELETE /radio/hand/{id}/scan",
    "DELETE /radio/hand/{id}",
    "POST /notify/{id}/{answer}",
    "POST /notify/test",
    "POST /inputs/{id}/test",
    "POST /stations/{id}/microphone",
)
# The routes the barred token is refused alike, whatever is there (``refused_alike``).
ALIKE = (
    "POST /radio/ear",
    "POST /radio/ear/scan",
    "POST /radio/ear/scan/lockout",
    "POST /radio/tune",
    "POST /radio/hand/{id}",
    "POST /radio/hand/{id}/scan",
    "POST /radio/hand/{id}/lockout",
    "POST /stations",
    "POST /radio/look",
    "POST /radio/found",
    "POST /radio/heard/{freq}",
    "DELETE /radio/heard/{freq}",
    "DELETE /radio/heard",
    "POST /radio/notes/{freq}",
    "DELETE /radio/marks/{id}",
    "POST /radio/marks/{id}/ignore",
    "DELETE /radio/marks/{id}/ignore",
    "POST /radio/found/check",
    "DELETE /radio/found/{id}",
    "POST /radio/plan",
    "POST /radio/moment",
)
# The routes the walk leaves out, and why. The list doesn't grow: a route added is walked,
# but for one that ends the app the walk runs on (POST /stop).
LEFT_OUT_MOST = 80
NO_PLACE = "answers nothing that places a receiver or a frequency"
SETTING = "an admin token's setting: answers the setting, no receiver's place"
TESTED = "where the token says, tested in tests/web/test_v1_radio_withheld.py"
LEFT_OUT: dict[str, str] = {
    **dict.fromkeys(
        (
            "POST /stations/{id}/confirm",
            "DELETE /stations/{id}",
            "POST /pause",
            "POST /resume",
            "POST /ask",
            "POST /digest",
            "POST /digest/{id}/cancel",
            "POST /digest/speak",
            "POST /digest/speech/stop",
            "POST /probe",
            "POST /remote/probe",
            "POST /playlist",
            "POST /catalog/stations/refresh",
            "POST /hear",
            "DELETE /hear/{id}",
            "POST /jobs/{job}/test",
            "POST /programs/look",
            "POST /setup/steps/{id}",
            "POST /setup/skip",
            "POST /setup/restart",
            "POST /setup/goals",
            "POST /setup/languages",
            "POST /setup/jobs/{job}",
            "POST /stations/{id}/translate-later",
            "DELETE /translate-later/{id}",
            "DELETE /receivers/{id}",
            "POST /receivers/{id}/monitor",
            "DELETE /radio/ear/scan",
            "POST /radio/antennas",
            "POST /radio/antennas/{id}",
            "DELETE /radio/antennas/{id}",
            "DELETE /radio/receivers/{id}/check",
            "POST /rules/try",
            "POST /rules/suggest",
        ),
        NO_PLACE,
    ),
    **dict.fromkeys(
        (
            "POST /jobs/{job}",
            "POST /jobs/{job}/key",
            "DELETE /jobs/{job}/key",
            "POST /online/{cls}",
            "POST /setup/where",
            "POST /setup/downloads",
            "DELETE /setup/downloads",
            "POST /radio/confirmations/{kind}/{act}",
            "DELETE /radio/confirmations/{kind}/{act}",
            "POST /radio/ear/take",
            "POST /radio/policy/{cls}",
            "DELETE /radio/policy",
            "POST /radio/region",
            "POST /node",
            "POST /retention",
            "POST /home-language",
            "POST /models/chain",
            "POST /models/{id}/fetch",
            "POST /models/{id}/stop",
            "POST /models/{id}/remove",
            "POST /guides/videos/download",
            "POST /guides/videos/stop",
            "DELETE /guides/videos",
            "POST /models/{id}/accept",
            "POST /recheck",
            "POST /catalog/models",
            "POST /rules",
            "DELETE /rules/{id}",
            "POST /rules/{id}/enable",
            "POST /rules/{id}/mute",
            "POST /alerts/settings",
            "POST /digest/schedule",
            "DELETE /digest/schedule",
            "POST /outputs",
            "DELETE /outputs/{id}",
            "POST /outputs/{id}/test",
            "POST /tokens",
            "DELETE /tokens/{id}",
            "POST /terms/accept",
        ),
        SETTING,
    ),
    "DELETE /radio/ear": TESTED,
    "POST /receivers/{id}/set-aside": "lets a receiver go for another program: its answer is the "
    "receiver as GET /receivers/{id} gives it to the token, walked, and the ids of the stations "
    "it stopped",
    "POST /stations/{id}": "changes a station's own settings, which the token gives",
    "POST /receivers": "adds a receiver where the token says",
    "POST /radio/receivers/{id}/check": "starts a check, which stops the receiver's stations a "
    "few seconds: its answer is the check GET /radio/receivers/{id}/check gives, walked",
    "DELETE /receivers/{id}/loan": "a lent receiver sent back where it is saved: its answer "
    "is the receiver's id and no loan",
    "POST /stop": "ends the app the walk runs on; its answer is {stopping: true} alone "
    "(tests/web/test_v1_stop.py)",
}


# The answers that are refusals, by label, and why; every other answer is 200.
NOTIFICATION = "0b5f6a5e-0000-4000-8000-000000000000"
REFUSED = {
    "GET /catalog/models /catalog/models": 400,  # the model hub is online: not reached here
    "GET /digests/{id} /digests/1": 404,  # no digest is made here
    "GET /hear/{id} /hear/trial.00000000": 404,  # no address is heard here
    "POST /receivers/{id}/move /receivers/b/move [pinned]": 409,  # code pinned
    # A notification's answer is a program's on this machine, with the page's header: refused.
    f"POST /notify/{{id}}/{{answer}} /notify/{NOTIFICATION}/shown": 403,
    "POST /notify/test /notify/test": 403,
    "POST /inputs/{id}/test /inputs/line-in/test": 404,  # no sound input is plugged in here
    # The tuned station is radio, not a microphone: nothing to let out.
    "POST /stations/{id}/microphone /stations/talkback/microphone": 409,
}
# And to the barred token only: the tuned station, of private radio, is none to it (each of
# its routes answers as for an id no station has), and a tune aimed at private radio is refused
# (not_given), nothing made.
BARRED_REFUSED = {
    **REFUSED,
    **{
        f"{r.key} {r.path.format(id='talkback')}": 404
        for r in ROUTES
        if r.path.startswith("/stations/{id}") and (r.method == "GET" or r.key in CHANGES)
    },
    "POST /radio/tune /radio/tune [in Hear it's window]": 403,
    # Each receiver whose picture is drawn sits where it may not be told: no close-up of it.
    **{f"GET /receivers/{{id}}/closeup /receivers/{r}/closeup{CLOSEUP}": 403 for r in "fabc"},
}
AFTER = re.compile(r" \[after [^]]*\]$")  # a GET's label in a later round, which answers alike
# A number standing alone: not inside a word or a longer number.
NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?!\w)(?!\.\d)")


# A number-like word: digits, joined by points or dashes ("401-2689" in an id), standing alone.
WORD = re.compile(r"(?<![\d.])\d+(?:[.-]\d+)*(?!\d)")


def words_in(text: str) -> list[tuple[str, int, int]]:
    """Each number-like word of ``text`` and each run of its dash-joined parts (a range
    written "162.2817-164.6817", an id's "401-2689" inside a longer one), with where it is."""
    out = []
    for m in WORD.finditer(text):
        parts, at = m.group().split("-"), m.start()
        starts = [at + sum(len(p) + 1 for p in parts[:i]) for i in range(len(parts))]
        for i in range(len(parts)):
            for j in range(i + 1, len(parts) + 1):
                word = "-".join(parts[i:j])
                out.append((word, starts[i], starts[i] + len(word)))
    return out


def found(
    text: str, hz: dict[str, tuple[int, ...]], forms: dict[str, tuple[str, ...]]
) -> list[str]:
    """Each place ``text`` says, with the words around it: of the numbers written to ``LONG``
    figures or more (a shorter one a measure, a time or a count holds by chance), read as Hz,
    kHz or MHz, any within 2 Hz of one of its frequencies or, of a place that spans (a
    receiver's window, a range swept), any inside that span where the kind of radio isn't one
    the barred token is given (a midpoint, an edge rounded); or one of its written ``forms`` (as
    a view rounds it, as an id carries it). Zeros that lead or trail are no figures: 400.0, a
    band's edge in the band plan, says no more than 400."""
    at: set[tuple[str, int, int]] = set()
    spans = {place: (min(v), max(v)) for place, v in hz.items() if len(v) > 1}
    for m in NUMBER.finditer(text):
        if figures(m.group()) < LONG:
            continue
        x = float(m.group())
        read = (x, x * 1e3, x * 1e6)
        for place, values in hz.items():
            lo, hi = spans.get(place, (math.inf, -math.inf))
            inside = any(
                lo - 2 <= f <= hi + 2 and bandplan.privacy_of(f, "cept") not in GIVEN for f in read
            )
            if inside or any(min(abs(f - v) for f in read) <= 2 for v in values):
                at.add((place, m.start(), m.end()))
    places_of: dict[str, set[str]] = {}
    for place, fs in forms.items():
        for f in fs:
            places_of.setdefault(f, set()).add(place)
    for word, s, e in words_in(text):
        at |= {(place, s, e) for place in places_of.get(word, ())}
    return [f"{p}: ...{text[max(0, s - 70) : e + 30]}..." for p, s, e in sorted(at)]


class Walk:
    """One walk on its own world, by a control token ``who`` and an admin token ``admin`` given
    the same kinds: each answer by label (route key, status, body)."""

    def __init__(self, w: Withheld, who: str, admin: str) -> None:
        self.w, self.who, self.admin = w, who, admin
        self.bodies: dict[str, tuple[str, int, Any]] = {}
        self.sent: dict[str, Any] = {}  # each request's body, by label
        self.reader: Walk | None = None  # the reader's answers, beside it (``read_along``)
        self.named: dict[int, int] = {}  # each alert its lines' hits name -> its status to it
        stations = self.by("GET", "/stations")["stations"]
        self.name = next(s["name"] for s in stations if s["id"] == w.station)
        self.covered_name = next(s["name"] for s in stations if s["id"] == w.covered)
        rate = w.node.app.config.devices[0].sample_rate
        self.hz = {**w.hz, "cover": edges(COVER_HZ, rate), "nudged": edges(NUDGED_HZ, rate)}
        self.forms = {**w.forms}
        for place in ("cover", "nudged"):
            self.forms[place] = tuple(f for x in self.hz[place] for f in written(x))

    def ask(self, key: str, path: str, body: Any = None, tag: str = "", tok: str = "") -> Any:
        status, data, _ = call(self.w.node, key.split()[0], path, tok or self.who, body=body)
        label = f"{key} {path}" + (f" [{tag}]" if tag else "")
        self.bodies[label], self.sent[label] = (key, status, data), body
        return data

    def draw(self) -> None:
        """Each receiver whose picture is drawn: its waterfall, which opens a free one; its
        spectrum, once drawn; and its close-up, walked."""
        for rid in self.w.drawn:
            self.by("GET", f"/receivers/{rid}/waterfall")
            path = f"/receivers/{rid}/spectrum"
            wait_for(lambda p=path: self.by("GET", p)["spectrum"] is not None, 20)
            self.ask("GET /receivers/{id}/closeup", f"/receivers/{rid}/closeup{CLOSEUP}")

    def by(self, method: str, path: str, body: Any = None, tok: str | None = None) -> Any:
        """A step of a token given every kind, between walked ones: not walked."""
        status, data, _ = call(self.w.node, method, path, tok or self.w.every, body=body)
        assert status == 200, (method, path, data)
        return data

    def gets(self, after: str = "") -> None:
        """Every GET route, each receiver or station it takes; labelled ``after`` an act."""
        for r in ROUTES:
            if r.method != "GET" or r.key in APART:
                continue
            needs = [p.name for p in r.params if p.required]
            assert not needs or r.key in QUERIES, f"{r.key} needs {needs}: give it in QUERIES"
            query = f"?{QUERIES[r.key].format(station=self.w.station)}" if r.key in QUERIES else ""
            tok = self.admin if r.scope == "admin" else self.who
            for given in self.paths(r.key, r.path):
                tag = f"after {after}" if after else ""
                self.ask(r.key, r.path.format(**given) + query, tag=tag, tok=tok)

    def paths(self, key: str, path: str) -> list[dict[str, str]]:
        """What a route with parts in its path is given: each receiver, the tuned station, or
        an id nothing here has (its refusal is walked)."""
        if "{" not in path:
            return [{}]
        if path.startswith(("/receivers/", "/radio/receivers/", "/radio/hand/")):
            return [{"id": rid} for rid in self.w.receivers]
        if path.startswith("/stations/"):
            return [{"id": self.w.station}]
        given = {
            "GET /digests/{id}": "1",  # no digest is made here
            "GET /alerts/{id}": "1",  # the alert the line said raised
            "GET /hear/{id}": "trial.00000000",  # no address is heard here
            "GET /models/{id}/remove": "m",  # the one model of the stand-in registry
        }
        assert key in given, f"{key} has a part in its path: say what it is given"
        return [{"id": given[key]}]

    def writer(self, station: str) -> str | None:
        """The receiver writing ``station`` now, if one is."""
        for d in self.by("GET", "/receivers")["devices"]:
            if any(s["id"] == station and s["running"] for s in d.get("stations") or []):
                return d["id"]
        return None

    def events(self) -> None:
        """The events stream, every kind of event, over one change: listening paused."""
        conn = http.client.HTTPConnection(*self.w.node.server.server_address, timeout=5)
        conn.request(
            "GET",
            "/api/v1/events?events=utterance,alert,status,rds,scan&format=ndjson",
            headers={"Authorization": f"Bearer {self.who}"},
        )
        stream = conn.sock
        resp = conn.getresponse()
        lines: list[Any] = []
        paused = False
        try:
            assert resp.status == 200, resp.read()
            say(self.w)
            self.by("POST", "/pause")
            # Read on past the status that says paused, for what the pause brings after it (the
            # lines of the stations it stops), until nothing more comes for QUIET_S.
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    line = resp.readline().decode()
                except TimeoutError:
                    break
                if line.strip():
                    lines.append(json.loads(line))
                    if lines[-1].get("type") == "status" and lines[-1].get("paused"):
                        paused = True
                        stream.settimeout(QUIET_S)
        finally:
            resp.close()
            conn.close()
            self.by("POST", "/resume")
        assert paused, lines
        self.bodies["GET /events (over a pause)"] = ("GET /events", 200, lines)

    def agent(self, *, wait: bool = False) -> None:
        """The agent tools (``wavescribe mcp``), as its session in this process: a search for the
        line said and the lines heard; with ``wait``, the live events waited for while it is
        heard again instead."""
        session = Session(self.w.node.url, self.who)
        session.start()
        never = threading.Event()  # nothing cancels a tool's run
        if not wait:
            for tool, args in (("search", {"q": "Leuchtturm"}), ("list_utterances", {})):
                answer = session.run(session.ops[tool], args, never)
                self.bodies[f"MCP {tool}"] = (f"MCP {tool}", 200, answer)
            return
        events = next(o for o in session.ops.values() if o.tool_name == "wait_for_events")
        heard = threading.Timer(0.5, say, (self.w,))
        heard.start()
        try:
            heard_live = session.run(events, {"seconds": 3}, never)
        finally:
            heard.join()
        self.bodies["MCP wait_for_events"] = ("MCP wait_for_events", 200, heard_live)


def say(w: Withheld) -> None:
    """``SAID`` heard on the tuned station, with ``TRANSLATION``, then ``ALSO`` on the broadcast
    station on A: kept, read by the rules (``RULE``: one alert, first heard on the tuned
    station), and sent to the live events, as the running app does with a line it hears."""
    app, t = w.node.app, time.time() - 30
    if all(r["id"] != RULE["id"] for r in call(w.node, "GET", "/rules", w.every)[1]["rules"]):
        assert call(w.node, "POST", "/rules", token(w.node, "admin"), body=RULE)[0] == 200
    valley = next(s for s in app.config.stations if s.name == UNHEARD)
    for i, (st, said, english) in enumerate(
        ((app.config.get(w.station), SAID, TRANSLATION), (valley, ALSO, "The ferry isn't running"))
    ):
        samples = np.zeros(16000, dtype=np.float32)
        u = Utterance(st.id, 1, samples, t_start=t + i, t_end=t + i + 1, ready_at=t + i + 1.5)
        r = Result(st, u, Transcript(said, "de-DE", "fake-asr"), timings={"asr_ms": 12.0})
        r.translations["en"], r.translations_model = english, "fake-mt"
        app.hub.store_transcript(r)
        assert app.alerter is not None
        app.alerter.on_transcript(r)
        app.hub.store.add_translations(r)
        app.hub.on_result(r)
    wait_for(lambda: [len(a["stations"]) for a in app.store.alerts()] == [2])


def alerts_read(k: Walk) -> list[dict[str, Any]]:
    """The alerts ``GET /alerts`` and ``GET /alerts/{id}`` gave the walk."""
    out = []
    for key, status, data in k.bodies.values():
        if key == "GET /alerts" and status == 200:
            out += data["alerts"]
        elif key == "GET /alerts/{id}" and status == 200:
            out.append(data)
    return out


def hits_named(w: Withheld, k: Walk) -> dict[int, int]:
    """Each alert a hit of a line in the walk's answers names, and how ``GET /alerts/{id}``
    answers it to the same caller: 200 for each, or a hit points at an alert it isn't given."""
    named: set[int] = set()

    def look(x: Any) -> None:
        if isinstance(x, dict):
            hits = x.get("hits")
            if isinstance(hits, list):
                named.update(h["alert"] for h in hits if isinstance(h, dict) and "alert" in h)
            for v in x.values():
                look(v)
        elif isinstance(x, list):
            for v in x:
                look(v)

    for key, _, data in k.bodies.values():
        if key != "GET /openapi.json":  # its examples name none here
            look(data)
    return {a: call(w.node, "GET", f"/alerts/{a}", k.who)[0] for a in sorted(named)}


def said_in(k: Walk) -> list[str]:
    """The answers of the walk that hold a word of the line said or of its translation."""
    return [
        label
        for label, (_, _, data) in k.bodies.items()
        if any(w in json.dumps(data, ensure_ascii=False).lower() for w in SAID_WORDS)
    ]


def elsewhere(server: Any, path: str, tok: str | None = None) -> tuple[int, Any]:
    """A GET from another machine on the network: (status, JSON)."""
    conn = ElsewhereConnection(server)
    conn.request("GET", path, headers={"Authorization": f"Bearer {tok}"} if tok else {})
    resp = conn.getresponse()
    raw = resp.read()
    return resp.status, json.loads(raw) if raw else None


def read_along(w: Withheld, k: Walk) -> Walk:
    """The reader: a request with no token, from another machine on the network and through a
    proxy under ``--public-read``, on each route it reads (``READS``). Each is answered as the
    walking token is at that moment, which reads as another machine does (what may leave this
    machine), but ``GET /``, which names who asks; and its lines are the feed's to another
    machine, field for field. Its answers by label, for the walk's checks."""
    reader, server = Walk(w, "", k.admin), w.node.server
    public_read = getattr(server, "public_read", False)
    for r in ROUTES:
        if r.method != "GET" or r.key not in READS:
            continue
        query = f"?{QUERIES[r.key].format(station=w.station)}" if r.key in QUERIES else ""
        for given in k.paths(r.key, r.path):
            path = r.path.format(**given) + query
            want = call(w.node, "GET", path, k.who)[:2]
            got = {"on the network": elsewhere(server, f"/api/v1{path}")}
            server.public_read = True  # serve --public-read, for the request through a proxy
            try:
                got["through a proxy"] = call(w.node, "GET", path, headers=PROXIED)[:2]
            finally:
                server.public_read = public_read
            for how, answer in got.items():
                label = f"{r.key} {path} [{how}]"
                reader.bodies[label] = (r.key, *answer)
                if r.key == "GET /":
                    assert answer[1]["token"]["id"] == "reader", (label, answer)
                else:
                    assert answer == want, (label, answer, want)
    status, fed = elsewhere(server, "/feed/v1/utterances", token(w.node, "read"))
    lines = reader.bodies["GET /utterances /utterances [on the network]"][2]["utterances"]
    assert status == 200 and len(lines) == len(fed), (lines, fed)
    for line, given in zip(lines, fed, strict=True):
        assert {f: line[f] for f in given} == given, (line, given)
    return reader


def told_by_views(w: Withheld, tok: str) -> str:
    """Every view here that says where a receiver, a station or a find is, as one text."""
    lo, hi = (x / 1e6 for x in SCAN_HZ)
    paths = (
        "/receivers",
        *(f"/receivers/{rid}" for rid in w.receivers),
        "/radio",
        "/radio/ear",
        "/stations",
        f"/stations/{w.station}",
        f"/stations/{w.covered}",
        "/radio/events?hours=1",
        "/radio/catches",
        "/radio/scan",
        f"/radio/scans?lo={lo}&hi={hi}",
        "/radio/look",
        "/radio/heard",
        "/radio/found",
        "/radio/notes",
        "/radio/marks",
        "/radio/plan",
    )
    bodies = []
    for path in paths:
        status, data, _ = call(w.node, "GET", path, tok)
        assert status == 200, (path, data)
        bodies.append(json.dumps(data))
    return "\n".join(bodies)


@pytest.mark.parametrize("granted", [False, True], ids=["all-kept", "granted"])
def test_a_token_given_every_kind_is_told_each_secret_place(
    granted: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The world of tests/support/withheld.py is set: a token given every kind of radio, by reading
    all that is kept or by the ordinary grant, is told each of its secret places, one way or
    another, by the API's views of the receivers, the radio, the ear, the stations, the scans and
    the look, what was found, heard, saved and noted, the marks, the plan and what happened. A test
    of what a barred token is told walks that world."""
    with world(tmp_path, monkeypatch, granted=granted) as w:
        assert (w.barred is None) == granted == w.granted
        text = told_by_views(w, w.every)
    untold = [place for place, forms in w.forms.items() if not any(f in text for f in forms)]
    assert untold == []


def asides(w: Withheld, k: Walk) -> None:
    """The changes that touch no receiver: a notification answered, one tested, a sound input
    tested and the tuned station's words let out as a microphone's (admin calls)."""
    k.ask("POST /notify/{id}/{answer}", f"/notify/{NOTIFICATION}/shown")
    k.ask("POST /notify/test", "/notify/test")
    k.ask("POST /inputs/{id}/test", "/inputs/line-in/test", tok=k.admin)
    mic = f"/stations/{w.station}/microphone"
    k.ask("POST /stations/{id}/microphone", mic, {"leaves": True}, tok=k.admin)


def walk(w: Withheld, who: str, admin: str) -> tuple[Walk, int]:
    """The walk; returns it and the log's size when private radio's words stopped being kept
    (before the first route that changes something)."""
    w.node.server.api_limits = Unlimited()  # more requests than a token's burst, at once
    k = Walk(w, who, admin)
    say(w)  # what was said on the tuned station, kept before the first walk
    k.draw()
    k.gets()
    k.agent()  # the agent tools, while the line said is kept
    k.reader = read_along(w, k)  # and the reader, with no token
    k.named, k.reader.named = hits_named(w, k), hits_named(w, k.reader)

    k.by("POST", "/radio/policy/private", {"text_days": "never"}, tok=token(w.node, "admin"))
    assert bandplan.POLICIES["private"].text_days == 0  # from here, no place in the log
    quiet = w.log.stat().st_size
    # Hear it's loan kept: c stays where the loan has it, beside what it plays, which goes on.
    k.ask("POST /radio/ear/keep", "/radio/ear/keep")
    asides(w, k)
    k.gets("Hear it's loan kept")
    # C, which Hear it plays on with no loan now: a station tuned in its window, which it
    # writes; C moved a little, Hear it still in its window, then back.
    body = {"mhz": IN_EAR_WINDOW_MHZ, "device": "any"}
    k.ask("POST /radio/tune", "/radio/tune", body, "in Hear it's window")
    k.ask("POST /receivers/{id}/move", "/receivers/c/move", {"center_mhz": NUDGED_HZ / 1e6})
    k.ask("POST /receivers/{id}/undo", "/receivers/c/undo")
    k.ask("POST /receivers/{id}", "/receivers/a", {"gain_db": 25})
    k.ask("POST /receivers/{id}/role", "/receivers/a/role", {"role": "both"})
    k.ask("POST /receivers/{id}/move", "/receivers/b/move", {"center_mhz": FM})
    k.ask("POST /receivers/{id}/undo", "/receivers/b/undo")  # back to the kept loan's place
    # b sent to the tuned station, which it then plays, pinned to it: moving b away is refused
    # (a free receiver could go instead), then forced.
    k.by("POST", "/receivers/b/move", {"center_mhz": COVER_HZ / 1e6})
    wait_for(lambda: k.writer(w.station) == "b", 20)
    k.by("POST", f"/stations/{w.station}", {"device": "b"})
    k.ask("POST /receivers/{id}/move", "/receivers/b/move", {"center_mhz": FM}, "pinned")
    body = {"center_mhz": FM, "force": True}
    k.ask("POST /receivers/{id}/move", "/receivers/b/move", body, "forced")
    k.by("POST", f"/stations/{w.station}", {"device": "any"})
    # Whichever plays the tuned station now (or a, sent there) lent to be looked at elsewhere,
    # then kept there: the station stops, and another receiver could go instead.
    rid = k.writer(w.station)
    if rid is None:
        rid = "a"
        k.by("POST", "/receivers/a/move", {"center_mhz": COVER_HZ / 1e6})
        wait_for(lambda: k.writer(w.station) == "a", 20)
    body = {"center_mhz": FM_LOOK, "look": True, "take": True}
    k.ask("POST /receivers/{id}/move", f"/receivers/{rid}/move", body, "look")
    k.ask("POST /receivers/{id}/loan/keep", f"/receivers/{rid}/loan/keep")
    body = {"mhz": FM_TUNE, "device": "any", "language": "de-DE"}
    k.ask("POST /radio/tune", "/radio/tune", body)
    k.ask("POST /stations/{id}/start", f"/stations/{w.station}/start", {"retune": True})
    k.ask("POST /stations/{id}/stop", f"/stations/{w.station}/stop")
    # The sweeps: D's scan stopped; one over a range wholly private (to the barred token it
    # runs, told nothing of it), stopped; a look at a broadcast place, stopped; the setting.
    k.ask("DELETE /radio/scan", "/radio/scan")
    w.node.app.radio.wait_scan(20.0)  # one scan at a time: the next starts once this one ended
    lo, hi = (x / 1e6 for x in SCANNING_HZ)
    body = {"device": "d", "start_mhz": lo, "stop_mhz": hi}
    k.ask("POST /radio/scan", "/radio/scan", body)
    k.ask("DELETE /radio/scan", "/radio/scan", tag="again")
    w.node.app.radio.wait_scan(20.0)
    body = {"places": [{"mhz": FM_LOOK, "width_khz": 200}], "receivers": ["d"]}
    k.ask("POST /radio/look", "/radio/look", body)
    k.ask("DELETE /radio/look", "/radio/look")
    w.node.app.radio.wait_look(20.0)
    k.ask("POST /radio/look_around", "/radio/look_around", {"groups": ["broadcast"]})
    # The hand tuner on D, free now, at broadcast radio: its scan, a station made of it, closed.
    k.ask("POST /radio/hand/{id}", "/radio/hand/d", {"mhz": FM_HAND})
    body = {"freqs_mhz": [FM_HAND, FM_HAND + 0.2]}
    k.ask("POST /radio/hand/{id}/scan", "/radio/hand/d/scan", body)
    k.ask("DELETE /radio/hand/{id}/scan", "/radio/hand/d/scan")
    k.ask("POST /radio/hand/{id}/station", "/radio/hand/d/station", {"name": "Hand"})
    k.ask("DELETE /radio/hand/{id}", "/radio/hand/d")
    k.gets("the changes")
    k.events()
    k.agent(wait=True)
    return k, quiet


def told(k: Walk) -> dict[str, list[str]]:
    """The places each answer of the walk says, by label; a not_given refusal's frequency,
    the request's own, apart (``refused_alike`` holds every such refusal to one sentence), and
    each size read as the size it is (``sizes_apart``)."""
    out: dict[str, list[str]] = {}
    for label, (_, status, data) in k.bodies.items():
        data = sizes_apart(own_frequency_apart(status, data, k.sent.get(label)))
        hits = found(json.dumps(data, ensure_ascii=False), k.hz, k.forms)
        if hits:
            out[label] = hits
    return out


def sizes_apart(x: Any) -> Any:
    """``x`` without its sizes, at any depth: a whole number under a key that counts bytes
    (``db_bytes``, ``audio_bytes``). A size is no place, though a count of bytes has as many
    figures as a place may and can land in a window read as kHz or Hz (the store's 167936 bytes
    as 167.936 MHz, inside receiver B's); a place said under such a key is no size, and stays."""
    if isinstance(x, dict):
        return {
            k: sizes_apart(v)
            for k, v in x.items()
            if not (str(k).endswith("_bytes") and isinstance(v, int) and not isinstance(v, bool))
        }
    if isinstance(x, list):
        return [sizes_apart(v) for v in x]
    return x


def own_frequency_apart(status: int, data: Any, sent: Any) -> Any:
    """A not_given refusal (403) with the frequency its request sent, as its sentence starts
    with it, as ``<it>``: that, exactly, and nothing else of it or of any other answer."""
    if status != 403 or not isinstance(data, dict) or data.get("code") != "not_given":
        return data
    if not isinstance(sent, dict) or not isinstance(sent.get("mhz"), float):
        return data
    said, error = mhz_text(sent["mhz"]), str(data.get("error", ""))
    if not error.startswith(f"{said} MHz is a frequency for "):
        return data
    return {**data, "error": "<it>" + error[len(said) :]}


def every_form(hz: int) -> tuple[str, ...]:
    """A frequency written every way an answer may: in Hz, kHz and MHz, to the hertz with and
    without trailing zeros, and MHz rounded to four places down to one."""
    khz, mhz = hz / 1e3, hz / 1e6
    exact = (str(hz), f"{hz}.0", f"{khz:.3f}", f"{khz:.6f}", repr(khz), mhz_text(mhz))
    return (*exact, f"{mhz:.6f}", f"{mhz:.9f}", *(f"{mhz:.{n}f}" for n in (4, 3, 2, 1)))


def detector_checked(k: Walk) -> None:
    """The detector hides no leak in this world: every place is precise (``LONG`` figures or
    more in MHz, never a whole or round one, whose leak could read as a band's edge), each is
    flagged in every form that long (``every_form``) and, of a place that spans, a number near
    each edge inside it where the kind there isn't given; a band plan's own edge is not, nor a
    log line's measure (``unmeasured``), nor this machine's measures of itself, which hold fewer
    figures, wherever their values fall, nor a size in bytes as the walk reads it
    (``sizes_apart``)."""
    # A load, a process and memory inside the world's windows (a receiver's around 163.5 MHz,
    # those around 400 to 413 MHz): too short to be a place, and a place beside them still is.
    measures = {
        "system": {"load_1m": 164.39, "process": {"rss_mb": round(TUNED_HZ / 1e6, 1)}},
        "memory": {"wavescribe_gb": 164.39},
        "history": [{"t": 1.0, "cpu": 164.39, "footprint_mb": 405.8}],
    }
    assert found(json.dumps(measures), k.hz, k.forms) == [], measures
    place = {"problem": f"{mhz_text(TUNED_HZ / 1e6)} MHz"}
    said = {h.split(":")[0] for h in found(json.dumps(place), k.hz, k.forms)}
    beside = {h.split(":")[0] for h in found(json.dumps({**measures, **place}), k.hz, k.forms)}
    assert "tuned" in said and beside == said, (beside, said)
    # The store's size in bytes, as many figures as a place, inside receiver B's window read as
    # kHz: read as the size it is (``told``), and a place under such a key still a place.
    store = {"store": {"db_bytes": 167_936, "audio_bytes": 0}}
    assert found(json.dumps(store), k.hz, k.forms), store
    assert found(json.dumps(sizes_apart(store)), k.hz, k.forms) == [], store
    named = {"db_bytes": f"{mhz_text(TUNED_HZ / 1e6)} MHz"}
    assert found(json.dumps(sizes_apart(named)), k.hz, k.forms), named
    for place, values in k.hz.items():
        for v in values:
            assert figures(mhz_text(v / 1e6)) >= LONG, (place, v)
            for text in every_form(v):
                hits = [h for h in found(text, k.hz, k.forms) if h.startswith(f"{place}: ")]
                assert bool(hits) == (figures(text) >= LONG), text
        if len(values) > 1:
            lo, hi = min(values), max(values)
            for f in (lo + 1_234, (lo + hi) // 2 + 777, hi - 1_234):
                if bandplan.privacy_of(f, "cept") not in GIVEN:
                    assert found(f"{f / 1e6:.4f}", k.hz, k.forms), (place, f)
                    # A log line's measure there is none; the same number as a place is.
                    line = {"msg": "x", "total_ms": round(f / 1e6, 4), "mhz": round(f / 1e6, 4)}
                    assert found(json.dumps(unmeasured(line, k.w.station)), k.hz, k.forms)
                    del line["mhz"]
                    assert not found(json.dumps(unmeasured(line, k.w.station)), k.hz, k.forms)
    for edge in ("400.0", '"stop_mhz": 400.0', "[136.0, 174.0]", "470.0"):  # public band edges
        assert found(edge, k.hz, k.forms) == [], edge


def hidden_named(k: Walk) -> dict[str, list[str]]:
    """Each answer of the walk that names a station of private radio (the tuned one, the
    covered one) by id or by name, with the words around it, by label; the tuned station's id in
    the refusal of a route the walk gave it in the path, and in the answer of one it gave it in
    the query (``QUERIES``), its own input, apart."""
    names = {k.w.station, k.name, k.w.covered, k.covered_name}
    said = re.compile("|".join(rf"(?<![\w-]){re.escape(n)}(?![\w-])" for n in names), re.I)
    out: dict[str, list[str]] = {}
    for label, (_, _, data) in k.bodies.items():
        path = label.split(" ")[2] if label.count(" ") >= 2 else ""
        if path.startswith(f"/stations/{k.w.station}") and isinstance(data, dict):
            data = {**data, "error": str(data.get("error", "")).replace(repr(k.w.station), "")}
        if path.endswith(f"?station={k.w.station}") and isinstance(data, dict):
            data = {**data, "station": None}  # what it asked of, said back
        text = json.dumps(data, ensure_ascii=False)
        hits = [f"...{text[max(0, m.start() - 70) : m.end() + 30]}..." for m in said.finditer(text)]
        if hits:
            out[label] = hits
    return out


# What a log line measures, named by its key's unit or what it counts: a time, a level, a rate,
# a count. Never a place, though a value of one can fall inside a private span by chance (a
# stage's "total_ms": 162.9 inside a receiver's window at 162.3 to 164.7 MHz).
MEASURED = ("_ms", "_s", "_rtf", "_db")
COUNTED = frozenset({"ts", "t_start", "t_end", "seq", "chars"})


def unmeasured(x: Any, station: str) -> Any:
    """A log line without its measures (``MEASURED``, ``COUNTED``) and the station's id."""
    if isinstance(x, dict):
        return {
            f: unmeasured(v, station)
            for f, v in x.items()
            if v != station and f not in COUNTED and not f.endswith(MEASURED)
        }
    if isinstance(x, list):
        return [unmeasured(v, station) for v in x if v != station]
    return x


def logged(k: Walk, spans: list[tuple[int, int | None]]) -> list[str]:
    """The log lines in ``spans`` (byte offsets; None: the end) that say a place of the world,
    their measures and the station's id left out (``unmeasured``)."""
    out = []
    with k.w.log.open("rb") as f:
        for start, end in spans:
            f.seek(start)
            chunk = f.read() if end is None else f.read(end - start)
            for line in chunk.decode("utf-8").splitlines():
                text = json.dumps(unmeasured(json.loads(line), k.w.station), ensure_ascii=False)
                out += [f"{h}\n    in {line}" for h in found(text, k.hz, k.forms)]
    return out


def mhz(hz: int) -> float:
    return hz / 1e6


def refused_alike(w: Withheld) -> dict[str, list[Any]]:
    """The barred token's routes aimed at private radio, by a frequency or by an id, each with
    something there and with nothing there: the answers each gave (``ALIKE``), and whether
    anything changed (``"changed"``)."""
    node, barred = w.node, w.barred
    assert barred is not None
    app = node.app
    catalog = app.radio.catalog
    [hum] = [e for e in catalog.entries() if e.get("user_name") == "Hum"]
    heard = int(hum["freq_hz"])
    marks = call(node, "GET", "/radio/marks", w.every)[1]["marks"]
    mark = next(m["id"] for m in marks if m["privacy"] == "private")
    rows = call(node, "GET", "/radio/found", w.every)[1]["found"]
    row = next(r["id"] for r in rows if r["privacy"] == "private")

    def kept() -> str:
        state = (
            catalog.entries(),
            catalog.notes(),
            {i: (m.ignored, m.dismissed) for i, m in app.marks.marks.marks.items()},
            sorted(s.id for s in app.config.stations),
            sorted(app.running()),
            (app.ear.view() or {}).get("mhz"),
            [app.live.state(d.id).get("open") for d in app.config.devices],
            app.radio.look_status().get("phase"),
        )
        return json.dumps(state, sort_keys=True, default=str)

    # (route, [(path, body, what of it to read as the same) there, then where nothing is])
    asked: list[tuple[str, list[tuple[str, Any, list[str]]]]] = [
        (
            "POST /radio/found",
            [("/radio/found", {"mhz": mhz(f)}, []) for f in (SAVED_HZ, NOTHING_HZ)],
        ),
        (
            "POST /radio/heard/{freq}",
            [(f"/radio/heard/{f}", {"name": "Other"}, []) for f in (heard, NOTHING_HZ)],
        ),
        (
            "DELETE /radio/heard/{freq}",
            [(f"/radio/heard/{f}", None, []) for f in (heard, NOTHING_HZ)],
        ),
        (
            "POST /radio/notes/{freq}",
            [(f"/radio/notes/{f}", {"note": "again"}, []) for f in (NOTED_HZ, NOTHING_HZ)],
        ),
        ("POST /radio/ear", [("/radio/ear", {"mhz": mhz(NOTHING_HZ), "mode": "nfm"}, [])]),
        (
            "POST /radio/ear/scan",
            [("/radio/ear/scan", {"freqs_mhz": [mhz(NOTHING_HZ)], "mode": "nfm"}, [])],
        ),
        (
            "POST /radio/ear/scan/lockout",
            [("/radio/ear/scan/lockout", {"mhz": mhz(NOTHING_HZ)}, [])],
        ),
        ("POST /radio/tune", [("/radio/tune", {"mhz": mhz(NOTHING_HZ), "device": "any"}, [])]),
        ("POST /radio/hand/{id}", [("/radio/hand/d", {"mhz": mhz(NOTHING_HZ)}, [])]),
        (
            "POST /radio/hand/{id}/scan",
            [("/radio/hand/d/scan", {"freqs_mhz": [mhz(NOTHING_HZ)]}, [])],
        ),
        (
            "POST /radio/hand/{id}/lockout",
            [("/radio/hand/d/lockout", {"mhz": mhz(NOTHING_HZ)}, [])],
        ),
        (
            "POST /stations",
            [("/stations", {"mhz": [mhz(NOTHING_HZ)], "mode": "nfm", "name": "Other"}, [])],
        ),
        ("POST /radio/look", [("/radio/look", {"places": [{"mhz": mhz(NOTHING_HZ)}]}, [])]),
        (
            "DELETE /radio/marks/{id}",
            [(f"/radio/marks/{i}", None, [str(i)]) for i in (mark, NOBODY)],
        ),
        (
            "POST /radio/marks/{id}/ignore",
            [(f"/radio/marks/{i}/ignore", None, [str(i)]) for i in (mark, NOBODY)],
        ),
        (
            "DELETE /radio/marks/{id}/ignore",
            [(f"/radio/marks/{i}/ignore", None, [str(i)]) for i in (mark, NOBODY)],
        ),
        (
            "POST /radio/found/check",
            [("/radio/found/check", {"ids": [i]}, [mhz_text(i / 1e6)]) for i in (row, NOBODY)],
        ),
        (
            "DELETE /radio/found/{id}",
            [(f"/radio/found/{i}", None, [str(i), mhz_text(i / 1e6)]) for i in (row, NOBODY)],
        ),
        (
            "POST /radio/plan",
            [("/radio/plan", {"finds": [str(f)]}, [str(f)]) for f in (heard, NOTHING_HZ)],
        ),
        ("DELETE /radio/heard", [("/radio/heard", None, [])]),
        (
            "POST /radio/moment",
            [("/radio/moment", {"mhz": mhz(f)}, []) for f in (PLANTED_HZ, NOTHING_HZ)],
        ),
    ]
    assert {key for key, _ in asked} == set(ALIKE)
    before, out = kept(), {}
    for key, tries in asked:
        answers = []
        for path, body, own in tries:
            status, data, _ = call(node, key.split()[0], path, barred, body=body)
            words = str((data or {}).get("error"))
            for x in sorted(
                {*own, *(mhz_text(int(p) / 1e6) for p in re.findall(r"\d{6,}", path))},
                key=len,
                reverse=True,
            ):
                words = words.replace(x, "<it>")
            if isinstance(body, dict) and isinstance(body.get("mhz"), float):
                words = words.replace(mhz_text(body["mhz"]), "<it>")
            answers.append((status, (data or {}).get("code"), (data or {}).get("kind"), words))
        out[key] = answers
    out["changed"] = [before != kept()]
    return out


def test_a_place_is_found_however_it_is_written() -> None:
    hz = {"a": edges(163_481_700, 2_400_000)}
    forms = {"a": tuple(f for x in hz["a"] for f in written(x))}
    said = ("163.48170000000002", '"lo_hz": 162281700', "164681.7 kHz", "[162.2817, 164.6817]")
    inside = ("163.4917", "162.291", "[162.901, 164.123]", "163000100", "163.4817123")
    for text in (*said, *inside, "163.482 MHz", "163-4817-mhz"):
        assert found(text, hz, forms), text
    outside = ("1163.4817", "161.9012", "165.2345")
    short = ("164", "162.29", "[162.9, 164.1]", "163000000", "164.39", "163.48")  # a load's
    for text in (*outside, *short):
        assert found(text, hz, forms) == [], text


def test_a_not_given_refusal_sets_apart_only_the_frequency_its_request_sent() -> None:
    error = "446.00625 MHz is a frequency for walkie-talkies (PMR446), and this token isn't given"
    refused = {"error": error, "code": "not_given", "kind": "private"}
    apart = own_frequency_apart(403, refused, {"mhz": 446.00625})
    assert apart["error"] == "<it>" + error.removeprefix("446.00625"), apart
    assert own_frequency_apart(403, refused, {"mhz": 446.09375}) == refused  # another frequency
    assert own_frequency_apart(409, refused, {"mhz": 446.00625}) == refused  # another answer
    other = {**refused, "code": "acknowledge"}
    assert own_frequency_apart(403, other, {"mhz": 446.00625}) == other
    twice = {**refused, "error": f"{error} (446.00625 MHz)"}  # said again: only the start goes
    assert "446.00625" in own_frequency_apart(403, twice, {"mhz": 446.00625})["error"]


def test_every_route_is_walked_or_left_out_with_why() -> None:
    walked = {r.key for r in ROUTES if r.method == "GET"} | set(CHANGES) | set(ALIKE)
    keys = {r.key for r in ROUTES}
    assert keys - walked - set(LEFT_OUT) == set(), "walk these, or say why not"
    assert set(LEFT_OUT) & walked == set() and set(LEFT_OUT) <= keys
    assert set(CHANGES) <= keys and set(ALIKE) <= keys and set(APART) <= walked
    assert len(LEFT_OUT) <= LEFT_OUT_MOST, "walk the route added; this list doesn't grow"


def test_no_answer_places_a_kind_of_radio_the_token_is_not_given(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_outside: list[Any],  # noqa: F811 (the fixture, imported above)
) -> None:
    monkeypatch.delenv("HF_ENDPOINT", raising=False)  # the hub searched is its own
    planted = {"kind": "line", "mhz": PLANTED_HZ / 1e6, "level": 0.05}
    sky = {**withheld.SKY, "transmitters": [*withheld.SKY["transmitters"], planted]}
    monkeypatch.setattr(withheld, "SKY", sky)
    runs: dict[str, tuple[Walk, list[tuple[int, int | None]]]] = {}
    alike: dict[str, list[Any]] = {}
    for who in ("barred", "every"):
        (tmp_path / who).mkdir()
        with world(tmp_path / who, monkeypatch, granted=who == "every") as w:
            admin = token(w.node, "admin")  # given the kinds its world gives every token
            # Why A, at private radio, doesn't hear the broadcast station on it: where A sits
            # (its window) is said to a token given private radio and to no other. (The walk
            # moves A to broadcast radio, where it is said to every token.)
            stations = call(w.node, "GET", "/stations", getattr(w, who))[1]["stations"]
            why = next(s for s in stations if s["name"] == UNHEARD)["out_of_reach"]
            assert why and ("is outside" in why) == (w.barred is None), why
            k, quiet = walk(w, getattr(w, who), admin)
            if w.barred is not None:
                alike = refused_alike(w)
            # The private stations' names and ids have no digits, so a number is a place, and
            # differ from each other and from every word an answer says otherwise.
            detector_checked(k)
            names = (w.station, k.name, w.covered, k.covered_name)
            assert not re.search(r"\d", " ".join(names)), names
            assert len({n.lower() for n in names}) == 2, names
        runs[who] = (k, [(0, w.quiet), (quiet, None)])  # the log read once the app stopped
    assert set(no_outside) == {("name", "huggingface.co")}, no_outside  # the hub's search

    (barred, barred_spans), (every, every_spans) = runs["barred"], runs["every"]
    answered = {label: status for label, (_, status, _) in barred.bodies.items()}
    expected = {x: AFTER.sub("", x) for x in barred.bodies}  # each label: as it first was
    assert answered == {x: BARRED_REFUSED.get(first, 200) for x, first in expected.items()}
    answered = {label: status for label, (_, status, _) in every.bodies.items()}
    assert answered == {x: REFUSED.get(first, 200) for x, first in expected.items()}
    keys = {key for key, _, _ in barred.bodies.values()}
    assert keys >= {r.key for r in ROUTES if r.method == "GET"} | set(CHANGES)

    given = told(barred)
    said = "\n".join(f"{k}\n  " + "\n  ".join(v) for k, v in given.items())
    assert given == {}, f"told:\n{said}"
    named = hidden_named(barred)
    said = "\n".join(f"{k}\n  " + "\n  ".join(v) for k, v in named.items())
    assert named == {}, f"a station it can't see, named:\n{said}"
    # What was said there, and its translation: in no answer to the barred token; the every-kind
    # walk finds it in the search, the events stream and the agent's wait.
    assert said_in(barred) == [], said_in(barred)
    found_said = said_in(every)
    walked = {"GET /search /search?q=MHz", "GET /events (over a pause)"}
    agent = {"MCP search", "MCP list_utterances", "MCP wait_for_events"}
    assert walked | agent <= set(found_said), found_said
    # The reader, with no token, as the walking token on each of its routes (read_along): in
    # the barred world told nothing of private radio and none of its words; in the world that
    # sends every kind out, the line said, so a reader told nothing can't pass.
    assert barred.reader is not None and every.reader is not None
    assert told(barred.reader) == {} and hidden_named(barred.reader) == {}
    assert said_in(barred.reader) == []
    assert "GET /search /search?q=MHz [on the network]" in said_in(every.reader)
    # Each alert a line's hit names opens for the same caller: in the barred world too, where
    # the alert, first heard on private radio, is given as heard on broadcast radio.
    for k in (barred, barred.reader, every, every.reader):
        assert k.named and set(k.named.values()) == {200}, k.named
    # How an alert's delivery went, to a token that doesn't read everything kept here: whether
    # each action worked, never why; where its words matched, only where its words are given:
    # never to the barred token, which is given the alert as heard on broadcast radio.
    for k in (barred, barred.reader, every, every.reader):
        for a in alerts_read(k) or pytest.fail(f"no alert read by {k.who!r}"):
            outcomes = {o for x, o in a["actions"].items() if x != "covered_by"}
            assert outcomes <= {"ok", "failed", "not shown"}, a["actions"]
            assert ("spans" in a) == ("exact_words" in a) == bool(a["text"]), a
    assert not any("spans" in a for k in (barred, barred.reader) for a in alerts_read(k))
    for k in (every, every.reader):  # while its words are kept, which they aren't after
        assert any(a.get("spans") for a in alerts_read(k)), alerts_read(k)
    assert hidden_named(every)  # the every-kind walk names them: the search finds them
    every_told = told(every)
    shown = {h.split(":")[0] for hits in every_told.values() for h in hits}
    assert shown == set(every.hz)
    # Where C was saved before Hear it's loan, broadcast radio, which the barred token is
    # given: keeping the loan tells it, by its own kind (Hear it never played there).
    saved = next(d["center_mhz"] for d in DEVICES if d["id"] == "c")
    kept = barred.bodies["POST /radio/ear/keep /radio/ear/keep"][2]
    assert kept["moved"]["undo"] == {"center_mhz": saved}, kept
    labels = ("spectrum", "waterfall", "pinned", "forced", "look", "undo", "Hear it's window")
    for where in (*labels, "/receivers/c/move", "/receivers/c/undo"):
        assert any(where in label for label in every_told), where
    lines = logged(barred, barred_spans) + logged(every, every_spans)
    assert lines == [], "\n".join(lines)

    # The barred token, aimed at private radio: refused, and alike whatever is there.
    assert alike.pop("changed") == [False]
    by_frequency = ("POST /radio/found", "POST /radio/heard/{freq}", "DELETE /radio/heard/{freq}")
    for key, answers in alike.items():
        assert len(set(answers)) == 1, (key, answers)  # there or not, one answer
        status, code, kind, _ = answers[0]
        if key == "DELETE /radio/heard":
            assert status == 200, answers  # what it is given: nothing here
        elif key.startswith(("DELETE /radio/marks", "POST /radio/marks", "POST /radio/found/")):
            assert (status, code) == (404, "not_found"), (key, answers)  # no such id
        elif key.startswith("DELETE /radio/found/"):
            assert (status, code) == (404, "not_found"), (key, answers)
        elif key == "POST /radio/plan":
            assert (status, code) == (409, "unknown_find"), (key, answers)
        else:
            assert (status, code, kind) == (403, "not_given", "private"), (key, answers)
    assert set(by_frequency) <= set(alike)

    # The planted signal's level: the every-kind token's, never the barred one's.
    def levels(k: Walk) -> tuple[list[Any], bytes]:
        spectrum = k.bodies["GET /receivers/{id}/spectrum /receivers/a/spectrum"][2]["spectrum"]
        rows = k.bodies["GET /receivers/{id}/waterfall /receivers/a/waterfall"][2]["rows"]
        return spectrum["db"], base64.b64decode(rows[-1][1])

    line = every.bodies["GET /receivers/{id}/spectrum /receivers/a/spectrum"][2]["spectrum"]
    (db, row), (barred_db, barred_row) = levels(every), levels(barred)
    at = round((PLANTED_HZ - line["center_hz"]) / line["sample_rate"] * len(db) + len(db) / 2)
    assert db[at] is not None and db[at] > sorted(db)[len(db) // 2] + 10, db[at - 3 : at + 4]
    pixel = round(at * len(row) / len(db))
    assert row[pixel] != NO_LEVEL and barred_row[pixel] == NO_LEVEL
    assert barred_db[at] is None and set(barred_db) == {None}  # its window is private
