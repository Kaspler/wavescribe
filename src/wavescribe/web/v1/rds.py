# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: what the FM stations on a radio receiver send about themselves (RDS): now, and
as it changed (radio/rds_changes.py). The decoder (dsp/rds.py) says what each field needs
before it is reported.

Radiotext, the programme type name and RadioText Plus are the station's own text, and anyone on
the air can send a name or a text: each answer carries ``untrusted: true``. The clock time is
the station's claim, never used to set anything. What a token reads follows ``Call.exports``,
as for what was heard (web/v1/heard.py)."""

from __future__ import annotations

from typing import Any

from wavescribe.web.v1.table import (
    Call,
    Param,
    arr,
    b,
    i,
    n,
    no_station,
    nullable,
    obj,
    route,
    s,
)

UNTRUSTED = b("always true: a station's name and text can be anything anyone on the air sends")

RDS = obj(
    ["pi", "ps", "tp", "ta", "seen"],
    pi=nullable(s("programme identification, 4 hex digits: the same on every frequency of a "
                  "programme")),
    ps=nullable(s("the station's name, up to 8 characters")),
    pty=nullable(i("programme type, 0 to 31")),
    pty_name=nullable(s("the programme type, named as in Europe's table (North America numbers "
                        "them differently)")),
    ptyn=nullable(s("programme type name: the station's own word for what is on, up to 8 "
                    "characters")),
    tp=b("the station carries traffic announcements"),
    ta=b("a traffic announcement is on now"),
    ms=nullable(s("music or speech, as the station flags what it sends now")),
    stereo=nullable(b("the station flags its sound as stereo")),
    rt=nullable(s("radiotext: what's on, a headline, up to 64 characters")),
    rt_plus=obj(additional=s(), description="RadioText Plus: parts of the radiotext by what "
                "they are (item.title, item.artist, programme.now…)"),
    af=arr(n(), description="other frequencies with the same programme, MHz"),
    ecc=nullable(s("extended country code, 2 hex digits: with the PI's first digit, the "
                   "country")),
    ct=nullable(s("the station's clock, UTC, to the minute (ISO 8601): its claim only")),
    ct_offset_min=nullable(i("the station's local time offset from UTC, minutes")),
    groups=i("RDS groups taken from this station since its decoder started"),
    seen=obj(additional=n(), description="each field → when it was last confirmed, in seconds "
             "since 1970"),
)  # fmt: skip
RDS_EXAMPLE = {
    "pi": "2F15", "ps": "EXAMPLE", "pty": 1, "pty_name": "News", "ptyn": None, "tp": True,
    "ta": False, "ms": "speech", "stereo": True, "rt": "Now: Rain on the Roof by The Example "
    "Band", "rt_plus": {"item.title": "Rain on the Roof", "item.artist": "The Example Band"},
    "af": [92.7, 95.1], "ecc": "E1", "ct": "2026-11-29T08:00Z", "ct_offset_min": 60,
    "groups": 5120, "seen": {"pi": 1764403205.2, "ps": 1764403204.9, "rt": 1764403201.0},
}  # fmt: skip
STATION_RDS = obj(["station", "rds"], station=s(), rds=RDS)
CHANGE = obj(
    ["id", "station", "time", "changed"],
    id=i("the change's number: after= goes on from it"), station=s(),
    time=n("when it was seen, in seconds since 1970"),
    changed=obj(description="each field that changed, with its new value (as in an RDS "
                "object; pty with pty_name)"),
)  # fmt: skip
CHANGE_EXAMPLE = {"id": 41, "station": "fm-news", "time": 1764403205.2,
                  "changed": {"rt": "Traffic: the ring road is closed", "rt_plus": {}}}  # fmt: skip


def _readings(call: Call) -> dict[str, dict[str, Any]]:
    """The running stations' RDS as the pipeline's status gives it, those the token may read."""
    running = (call.hub.status() or {}).get("stations") or {}
    leaving = call.exports()
    return {sid: st["rds"] for sid, st in running.items()
            if st.get("rds") and (leaving is None or sid in leaving.stations)}  # fmt: skip


@route("GET", "/rds", name="list_rds", core=True, scope="read", tag="rds",
       summary="What each running FM station sends about itself (RDS): name, programme type, "
       "traffic flags, radiotext and the rest",
       response=obj(["stations", "untrusted"], stations=arr(STATION_RDS), untrusted=UNTRUSTED),
       example={"stations": [{"station": "fm-news", "rds": RDS_EXAMPLE}],
                "untrusted": True})  # fmt: skip
def _list(call: Call) -> Any:
    """Only stations on a radio receiver in FM send RDS, and only once their decoder has taken
    something: a station not listed sends none, or nothing yet."""
    return {"stations": [{"station": sid, "rds": rds} for sid, rds in _readings(call).items()],
            "untrusted": True}  # fmt: skip


@route("GET", "/stations/{id}/rds", name="get_station_rds", scope="read", tag="rds",
       summary="What one station sends about itself (RDS)",
       response=obj(["station", "rds", "untrusted"], station=s(), rds=nullable(RDS),
                    untrusted=UNTRUSTED),
       example={"station": "fm-news", "rds": RDS_EXAMPLE, "untrusted": True},
       refusals=("not_found",))  # fmt: skip
def _get(call: Call) -> Any:
    """``rds`` is null for a station that isn't running, isn't FM on a radio receiver, or hasn't
    sent anything the decoder could take yet."""
    sid = call.path["id"]
    leaving = call.exports()
    known = {st.id for st in call.app.config.stations}
    if sid not in known or (leaving is not None and sid not in leaving.stations):
        raise no_station(sid)
    return {"station": sid, "rds": _readings(call).get(sid), "untrusted": True}


@route("GET", "/rds/changes", name="list_rds_changes", scope="read", tag="rds",
       summary="What the stations' RDS said as it changed: a new name, programme type, "
       "traffic announcement, radiotext",
       params=(Param("after", i(minimum=0), "only the changes after this one (its id); 0, the "
                     "default, from the oldest kept"),
               Param("stations", arr(s()), "only these stations (ids, comma-separated)"),
               Param("limit", i(minimum=1, maximum=1000), "at most this many (default 100)")),
       response=obj(["changes", "latest", "untrusted"], changes=arr(CHANGE),
                    latest=i("the latest change's id: after= this to get only what comes next"),
                    untrusted=UNTRUSTED),
       example={"changes": [CHANGE_EXAMPLE], "latest": 41, "untrusted": True})  # fmt: skip
def _changes(call: Call) -> Any:
    """Kept in memory, the last 2000 changes of all stations, until Wavescribe stops. A field
    counts once the station's decoder has confirmed it, so a decoder starting again records
    nothing until it has; the clock time isn't followed. Live, the same changes come as `rds`
    events (`/events?events=rds`)."""
    pipeline = getattr(call.hub, "pipeline", None)
    if pipeline is None:
        return {"changes": [], "latest": 0, "untrusted": True}
    leaving = call.exports()
    wanted = set(call.query.get("stations") or []) or None
    if leaving is not None:
        wanted = set(leaving.stations) if wanted is None else wanted & set(leaving.stations)
    log = pipeline.rds_changes
    found = log.since(int(call.query.get("after") or 0), wanted,
                      int(call.query.get("limit") or 100))  # fmt: skip
    return {"changes": found, "latest": log.latest, "untrusted": True}
