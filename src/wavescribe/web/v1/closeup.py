# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: a close look at part of a running receiver's window (radio/closeup.py), fine
enough to tell stations 5 kHz apart. It is the page's close-up of a lane, as power only: what
a token may be given of it follows the receivers' pictures (``given.picture_open``), and a
receiver whose place the token may not be told isn't looked at closely at all."""

from __future__ import annotations

import math

from wavescribe.admin import UnknownReceiver
from wavescribe.radio.bandplan import kind_given, may_tell_where, privacy_of
from wavescribe.radio.closeup import MAX_BINS
from wavescribe.sources import sdr
from wavescribe.web.v1 import given
from wavescribe.web.v1.table import STARTS, Call, Param, Refused, arr, i, n, obj, route, s

CLOSEUP = obj(
    ["receiver", "lo_hz", "hi_hz", "bins", "bin_hz", "floor_db", "step_db", "rows"],
    description="the part of the window given, as it was cut to what the window holds (clear "
    "of its edges, at least 10 kHz wide), and its lines over the last 30 s at most. The first "
    "answers have no rows yet: a line averages half a second",
    receiver=s("the receiver's id"),
    center_hz=i("where the receiver is tuned"),
    sample_rate=i("how wide its window is, in Hz"),
    lo_hz=i("the lowest frequency of the part given"),
    hi_hz=i("the highest"),
    bins=i(
        "each line's slots: as many as asked, or fewer on a narrow part, where a slot is never "
        "finer than the spectrum resolves there (about 12 Hz at best): 1024 asked over 15 kHz on a "
        "2.4 MS/s receiver come as 819 of 18.3 Hz"
    ),
    bin_hz=n("each slot's width"),
    floor_db=n("a row's byte 0, in dB against full scale"),
    step_db=n("what each byte up adds"),
    rows=arr(arr({}), description=f"its lines, oldest first, each {given.ROW_WORDS}"),
)


@route(
    "GET",
    "/receivers/{id}/closeup",
    name="get_closeup",
    scope="control",
    tag="receivers",
    summary="A close look at part of a running receiver's window: fine power bins, worked out "
    "from what it takes in while asked",
    params=(
        Param("lo", n(minimum=0), "from (MHz), inside the receiver's window", required=True),
        Param("hi", n(minimum=0), "to (MHz)", required=True),
        Param("since", n(minimum=0), "only lines after this time (a row's first item)"),
        Param("bins", i(minimum=64, maximum=1024), "slots in a line (default 1024)"),
    ),
    response=CLOSEUP,
    example={
        "receiver": "a",
        "center_hz": 6_400_000,
        "sample_rate": 2_400_000,
        "lo_hz": 5_900_000,
        "hi_hz": 6_200_000,
        "bins": 1024,
        "bin_hz": 292.97,
        "floor_db": -120.0,
        "step_db": 0.5,
        "rows": [],
    },
    refusals=("bad_request", "not_found", "closed", "outside_window", "not_given", *STARTS),
)
def _closeup(call: Call) -> dict[str, object]:
    """Worked out from the IQ the receiver delivers anyway, from the first ask until 3 s after
    the last: nothing is tuned, started or kept for it, and a receiver nothing runs on is
    refused (``closed``), as is a part outside its window (``outside_window``). A receiver whose
    place this token may not be told is refused (``not_given``) before anything is worked out;
    in the lines, a slot that reaches a kind of radio not given has no value (255)."""
    classes, region = given.classes_of(call), call.app.radio.region()[0]
    rid = call.path["id"]
    ear = call.app.ear.on()
    heard = ear.kind if ear.receiver == rid else None

    def aimed(center_hz: float) -> None:
        if may_tell_where(classes, center_hz, region, heard):
            return
        kind = privacy_of(center_hz, region)
        given.aimed_kind(classes, kind if not kind_given(classes, kind) else heard)

    q = call.query
    lo, hi = float(q["lo"]) * 1e6, float(q["hi"]) * 1e6
    if not (math.isfinite(lo) and math.isfinite(hi) and hi > lo):
        raise Refused(400, "bad_request", "lo and hi are MHz, lo under hi, e.g. ?lo=5.9&hi=6.2")
    since = float(q["since"]) if q.get("since") is not None else None
    bins = int(q["bins"]) if q.get("bins") is not None else MAX_BINS
    d = next((x for x in call.app.config.devices if x.id == rid), None)
    if d is None:
        raise UnknownReceiver(rid)
    dev = sdr.find_device(d.serial)
    running = dev if dev is not None and dev.in_use else None  # never opened for this
    if running is not None:
        aimed(running.config.center_hz)
    out = call.app.views.closeups.ask(rid, running, lo, hi, bins, since)
    return given.picture_open(classes, out["lo_hz"], out["hi_hz"], out, True, region)
