# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: what a request is given of radio, when its token was given only some kinds of
radio (``classes``, as ``Call.exports`` gives them; None: every kind). One rule for each sort of
thing, all of them ``bandplan.kind_given`` and ``bandplan.may_tell_where``:

- a thing found (a signal, a find, a mark) of a kind not given is left out (``found``);
- a frequency (a place to check again, what a walk finds) is given where its kind is
  (``told_at``);
- a range swept (a scan's, a look's run) is given only where every kind over it is, as far as
  a signal inside it reaches past its edges (``range_told``: ``bandplan.may_tell_range``, the
  rule the log and the marks judge a range by), and with it what says it (``SWEPT``: its words,
  a warning that names where it reached);
- a power bin within a narrowband signal's reach (``bandplan.EDGE_HZ``) of a kind not given has
  no value, as a range is judged (``withheld_bins``): null in a list of dB, ``NO_LEVEL`` in a
  waterfall row's bytes. A missing reading is the same. Where a
  picture reaches is left out where its range is, and then no bin of it has a value: beside
  bins with no value, a level would say where the kinds' edges fall in it, and so where it is;
  and so is anything said of all its power, such as how much of it clipped (``SUMMED``);
- whatever a request aims at a frequency of a kind not given (tuning, hearing, a scan's channel,
  making a station) is refused, 403 ``not_given`` with that ``kind``, nothing done (``aimed``):
  the request said the frequency, and its kind is the band plan's, so the refusal tells nothing;
  the refusal is the domain's (``found.refused_at``), which the table answers 403, as naming
  what was heard refuses it;
- a station of a kind not given is none to it (``hidden_stations``), but in the stations a
  setting names (a rule's, an output's, the digest schedule's), given as saved to a token that
  may read the setting, so that sending one back as it was read never names fewer
  (``stations_out``'s ``settings``);
- why a station's receiver doesn't hear it (its ``out_of_reach``, and every sentence that holds
  it) is said as the token may be told it, where the receiver sits only where its kind is
  given (``reach_said``).

Who does which: here, at the edge, every answer and refusal (``table._run``) leaves a hidden
station out of each list (``stations_out``), and the out-of-reach sentence kept for the page is
put as the domain words it for the token's kinds (``said_out``, ``config.out_of_reach_words``);
every other sentence that names a station or a place, the domain words for the caller's kinds
itself (its ``kinds=``), and none is cut here."""

from __future__ import annotations

import base64
import math
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING, Any, TypeGuard

from wavescribe import sound_input
from wavescribe.config import out_of_reach_words, station_kind
from wavescribe.dsp import DEFAULT_CHANNEL_HZ, WFM_CHANNEL_HZ
from wavescribe.radio import bandplan, offers
from wavescribe.radio.bandplan import kind_given, may_tell_where, privacy_of
from wavescribe.radio.found import refused_at
from wavescribe.radio.live import Tuning, band_channel_hz
from wavescribe.radio.receiver import NO_LEVEL
from wavescribe.radio.scan import SPECTRUM_POINTS
from wavescribe.radio.words import A_STATION

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.web.v1.table import Call

Kinds = Collection[str] | None
# What says the range a scan sweeps: its words too (a run's bands, a range cut to the tuner,
# an error that names it).
SWEPT = ("start_mhz", "stop_mhz", "start_hz", "stop_hz", "what", "band", "note", "error")
SUMMED = ("clipped", "noise_db")  # what a receiver's picture says of all its power
# What the API's description says of each, as this module gives it.
NO_VALUE = (
    "null where it has no value: no reading there, or a kind of radio this token may not be given"
)
ROW_WORDS = (
    "[time, base64 bytes], a byte for each equal slot, lowest frequency first: level = "
    "floor_db + byte * step_db; 255 is no value (no reading there, or a kind of radio this "
    "token may not be given)"
)
SWEEP_WORDS = (
    "As far as this token may be given it: what was found of a kind of radio not given is "
    "left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's "
    "lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach "
    "(start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is "
    "null: no value"
)
LOOK_WORDS = (
    "As far as this token may be given it: finds of a kind of radio not given are left out, "
    "and a group's count with them (null); each run's and each sweeping receiver's reach "
    "(lo_mhz, hi_mhz, bands) only where every kind over it is given; each picture (spectra) "
    "with its reach only where every kind over it is given, and every level null (no value) "
    "where its reach is left out; of the walk, where a "
    "walking receiver is (center_mhz), what it finds and the places checked again only where "
    "their kind is given"
)


def classes_of(call: Any) -> frozenset[str] | None:
    """The kinds of radio a request may be given (``Call.exports``): None, every kind, for a
    token that reads all that is kept, used on this machine."""
    leaving = call.exports()
    return None if leaving is None or call.every_kind() else leaving.classes


def aimed(
    classes: Kinds,
    hz: object,
    region: str,
    width_hz: float | None = None,
    act: str | None = None,
    kind: str | None = None,
) -> None:
    """Refuse (``not_given``) a request aimed at ``hz`` (a channel ``width_hz`` wide, as a scan
    hears it) when its kind of radio isn't given; nothing when it is, or ``hz`` is no number
    (the body's own checks answer that), or a fact rules ``act`` out on that kind for every
    token (``offers.offer``), which the act's own refusal says. ``kind``: the kind what is
    there is held under where it is known (a find's own), else the place's."""
    if classes is None or not _number(hz):
        return
    kind = kind or privacy_of(float(hz), region, width_hz)
    if not kind_given(classes, kind) and not (act and offers.offer(kind, act)["fact"]):
        raise refused_at(float(hz), kind)


def channel_aimed(
    classes: Kinds, body: dict[str, Any], region: str, act: str | None = None
) -> None:
    """Refuse (``not_given``) hearing or tuning ``body``'s ``mhz`` (Hear it, the hand tuner)
    when its kind of radio, judged as wide as its channel will be heard (its mode, else the
    band's, and its width, as radio/live.py sets them), isn't given."""
    mhz = body.get("mhz")
    if classes is None or not _number(mhz):
        return
    hz = round(float(mhz) * 1e6)
    band = bandplan.lookup(hz, region)
    mode = str(body.get("mode") or (band.mode if band and band.mode else "nfm"))
    if mode != "wfm" and mode not in DEFAULT_CHANNEL_HZ:
        return  # no such mode: its own refusal answers
    khz = body.get("channel_khz")
    asked = float(khz) * 1e3 if _number(khz) and khz > 0 else None
    channel = None if mode == "wfm" else asked or band_channel_hz(band, mode)
    aimed(classes, hz, region, Tuning(hz, mode, channel_hz=channel).width_hz, act)


def aimed_kind(classes: Kinds, kind: str | None) -> None:
    """Refuse (``not_given``) a request aimed at what a receiver is tuned to, of the kind of
    radio ``kind``, when that kind isn't given. The request never said that frequency, so the
    refusal doesn't name it."""
    if classes is not None and not kind_given(classes, kind):
        raise refused_at(None, str(kind or "private"))


# What a station's body holds beside what makes it: a route's own choices, and the page's.
NOT_MADE = frozenset({"start", "retune", "asr_model", "mt_model", "disabled"})


def station_aimed(classes: Kinds, body: dict[str, Any], region: str, app: Any = None) -> None:
    """Refuse (``not_given``) making a station, or moving one, to a kind of radio that isn't
    given: a radio station by each of its frequencies (``fm_mhz`` as wide as an FM channel,
    ``mhz`` where it is), a watch by every kind in the band or range it watches, as the
    stations file judges them (config.py ``radio_policy``), refused by the sentence that names
    no frequency: where in the range that kind is, the request never said. With ``app``, a
    station to be made from ``body`` is refused by the kind it would be
    (``config.station_kind``: its floor, its channel's width, a remote one's stated kind), with
    the app's defaults and receivers."""
    if classes is None:
        return
    for key, width in (("fm_mhz", WFM_CHANNEL_HZ), ("mhz", None)):
        freqs = body.get(key)
        for f in freqs if isinstance(freqs, list) else [freqs]:
            if _number(f):
                aimed(classes, float(f) * 1e6, region, width)
    watch = body.get("watch")
    lo = hi = None
    if isinstance(watch, list) and len(watch) == 2 and all(_number(x) for x in watch):
        lo, hi = float(watch[0]) * 1e6, float(watch[1]) * 1e6
    elif isinstance(watch, str):
        band = next((b for b in bandplan.bands() if b.id == watch), None)
        lo, hi = (band.start_hz, band.stop_hz) if band is not None else (None, None)
    if lo is not None and hi is not None and hi > lo:
        # Every kind the range reaches, as ``may_tell_range`` tells a range.
        for kind, _ in bandplan.kinds_over(lo, hi, region):
            if not kind_given(classes, kind):
                raise refused_at(None, kind)
    if app is None:
        return
    made = {k: v for k, v in body.items() if k not in NOT_MADE and v not in (None, "", [])}
    devices = {d.id: d for d in app.config.devices}
    kind = station_kind({**app.base.defaults, **made, "id": "station"}, devices, region)
    if kind is not None and not kind_given(classes, kind):
        raise refused_at(None, kind)


def event_out(hidden: dict[str, str], event: dict[str, Any]) -> dict[str, Any] | None:
    """An event of the stream (``/events``) as an answer gives it (``stations_out``): None when
    it is a ``hidden`` station's (``hidden_of``; its ``station``: an alert first heard on one,
    as ``GET /alerts`` leaves it out whole), otherwise without the hidden stations it lists."""
    kept = stations_out(hidden, [event])
    return kept[0] if kept else None


def sees_room(call: Call) -> bool:
    """Whether a request is told of a station on a microphone kept on this machine
    (``sound_input.stays_here``): the page, or an admin token, on this machine; nothing else
    knows of it, nor may act on it."""
    return bool(call.here) and call.may("admin")


def kept_here(app: App | None) -> dict[str, str]:
    """The stations on a microphone kept on this machine, id -> name."""
    if app is None:
        return {}
    return {s.id: s.name for s in app.config.stations if sound_input.stays_here(s)}


def hidden_of(call: Call) -> dict[str, str]:
    """The stations a request is told nothing of (``stations_out``): those of a kind of radio
    it isn't given (``hidden_stations``), and, unless it sees the room (``sees_room``), those
    on a microphone kept on this machine: no row, no level, whether it runs, nor its lines."""
    classes = classes_of(call)
    hidden = hidden_stations(call.app, classes) if classes is not None else {}
    return hidden if sees_room(call) else {**hidden, **kept_here(call.app)}


def hidden_stations(app: Any, classes: Kinds) -> dict[str, str]:
    """The stations of a kind of radio not given, id -> name: none to the request, in every
    answer, and an id route answers as for no such station. A run without settings (no
    ``app``) has none: only routes that need no token answer there."""
    if classes is None or app is None:
        return {}
    return {s.id: s.name for s in app.config.stations if not kind_given(classes, s.privacy)}


def reach_said(app: Any, classes: Kinds) -> dict[str, str]:
    """Each station's out-of-reach sentence as kept (the page's, which says where its receiver
    sits) -> as a request given the kinds ``classes`` may be told it
    (``config.out_of_reach_words``), where the two differ; none in a run without settings."""
    if classes is None or app is None:
        return {}
    out: dict[str, str] = {}
    for s in app.config.stations:
        if s.out_of_reach:
            told = out_of_reach_words(s, kinds=classes)
            if told != s.out_of_reach:
                out[s.out_of_reach] = told or ""
    return out


def said_out(said: dict[str, str], x: Any) -> Any:
    """An answer with each kept sentence of ``said`` (``reach_said``) as the request may be
    told it, alone or inside other words (a station's reason it can't start, a check's line), at
    any depth."""
    if not said:
        return x
    if isinstance(x, str):
        for kept, told in said.items():
            x = x.replace(kept, told)
        return x
    if isinstance(x, dict):
        return {k: said_out(said, v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [said_out(said, v) for v in x]
    return x


# Where an answer lists stations, by id or by name (a station's own row, a receiver's and those
# it is the own receiver of or paused, what a move stopped, started, handed or left waiting, what
# resume starts again, what a start left out, what a refusal would stop or keeps pinned): a
# hidden station is left out of each.
STATION_LISTS = ("stations", "stopped", "started", "handed", "failed", "unfit", "waiting")
STATION_LISTS += ("resumes", "assigned", "paused", "pinned", "watches", "alerts", "writing")
STATION_LISTS += ("following", "in_use")  # those the home language follows; a model's users
# What a receiver is busy with: a hidden station there is "a station", said once, as the radio's
# own words say it (``words.told_names``).
TOLD_ONCE = ("busy",)
# Maps keyed by a station's id (the pipeline's state, its children's, how each station followed
# from another machine or pushed here stands): a hidden one is left out.
STATION_MAPS = ("stations", "children", "remote")


def stations_out(
    hidden: dict[str, str], x: Any, *, settings: Collection[str] = (), saved: bool = False
) -> Any:
    """An answer without the ``hidden`` stations (``hidden_stations``): left out of each list
    of stations (``STATION_LISTS``), each map keyed by a station's id (``STATION_MAPS``), and
    any row of a list that belongs to one (``station``, ``station_id``), at any depth; in a list
    of what a receiver is busy with (``TOLD_ONCE``), "a station" for them, once. Under the
    answer's keys ``settings`` (``Route.settings``: settings as saved), the stations a setting
    names (``stations``) are as saved: an empty list there means every station, so one left out
    would widen the setting sent back."""
    if not hidden:
        return x
    names = set(hidden.values())
    if isinstance(x, dict):
        out: dict[str, Any] = {}
        for k, v in x.items():
            if k in STATION_LISTS and isinstance(v, list) and not (saved and k == "stations"):
                v = [i for i in v if not _is_hidden(hidden, names, i)]
            elif k in TOLD_ONCE and isinstance(v, list):
                kept = [i for i in v if not _is_hidden(hidden, names, i)]
                v = kept + [A_STATION] * (len(kept) < len(v) and A_STATION not in kept)
            if k in STATION_MAPS and isinstance(v, dict):
                v = {sid: s for sid, s in v.items() if sid not in hidden}
            out[k] = stations_out(hidden, v, saved=saved or k in settings)
        return out
    if isinstance(x, list):
        return [stations_out(hidden, i, saved=saved) for i in x if not _belongs(hidden, i)]
    return x


def _is_hidden(hidden: dict[str, str], names: set[str], item: Any) -> bool:
    """Whether an entry of a list of stations is a hidden one: by its id, or by its id or name
    given as it is."""
    if isinstance(item, dict):
        return item.get("id") in hidden or _belongs(hidden, item)
    return isinstance(item, str) and (item in hidden or item in names)


def _belongs(hidden: dict[str, str], item: Any) -> bool:
    """Whether a row is of a hidden station (its ``station``, as an id or a reference, or its
    ``station_id``)."""
    if not isinstance(item, dict):
        return False
    st = item.get("station")
    sid = st.get("id") if isinstance(st, dict) else st
    return (isinstance(sid, str) and sid in hidden) or item.get("station_id") in hidden


def found(classes: Kinds, rows: Sequence[Any], key: str = "privacy") -> list[Any]:
    """``rows`` of the kinds given; one with no kind recorded counts as private."""
    if classes is None:
        return list(rows)
    return [r for r in rows if isinstance(r, dict) and kind_given(classes, r.get(key))]


def told_at(classes: Kinds, mhz: Any, region: str) -> bool:
    """Whether a frequency (MHz) may be given: where its kind is given."""
    if classes is None:
        return True
    return _number(mhz) and may_tell_where(classes, float(mhz) * 1e6, region)


def range_told(classes: Kinds, lo_hz: Any, hi_hz: Any, region: str) -> bool:
    """Whether a range swept may be given: every kind of radio over it is, as far as a signal
    centred inside it reaches past its edges (``bandplan.may_tell_range``, the one rule the log
    and the marks judge a range by)."""
    if classes is None:
        return True
    if not (_number(lo_hz) and _number(hi_hz)):
        return False
    return bandplan.may_tell_range(classes, float(lo_hz), float(hi_hz), region)


def picture_open(
    classes: Kinds, lo_hz: Any, hi_hz: Any, view: dict[str, Any], told: bool, region: str
) -> dict[str, Any]:
    """A receiver's picture (a spectrum line's ``db``, a waterfall's ``rows``, equal slots from
    ``lo_hz`` to ``hi_hz``) with no value in each slot that reaches a kind not given, or in
    every slot when where it takes in isn't ``told``; and ``SUMMED`` left out when any slot has
    no value."""
    if classes is None:
        return view
    placed = told and _number(lo_hz) and _number(hi_hz) and hi_hz > lo_hz
    n = len(view["db"]) if isinstance(view.get("db"), list) else None
    out = dict(view)
    withheld = False
    if n is not None:
        mask = withheld_bins(classes, lo_hz, hi_hz, n, region) if placed else [True] * n
        out["db"] = [None if m else x for x, m in zip(view["db"], mask, strict=True)]
        withheld = any(mask)
    if isinstance(view.get("rows"), list):
        out["rows"], hid = _rows_open(
            classes, lo_hz if placed else 0, hi_hz if placed else 0, view["rows"], region
        )
        withheld = withheld or hid
    if withheld:
        out = {k: v for k, v in out.items() if k not in SUMMED}
    return out


def withheld_bins(classes: Kinds, start_hz: Any, stop_hz: Any, n: int, region: str) -> list[bool]:
    """Of ``n`` equal slots of power from ``start_hz`` to ``stop_hz``, those within a narrowband
    signal's reach (``bandplan.EDGE_HZ``) of a kind of radio not given (True), since such a
    signal centred there spreads into them: judged as a range is (``bandplan.kinds_over``), so
    spectrum no plan lists counts inside the picture only. A spectrum with no stretch is all
    withheld."""
    if classes is None:
        return [False] * n
    if not (_number(start_hz) and _number(stop_hz)) or stop_hz <= start_hz:
        return [True] * n
    reach = bandplan.EDGE_HZ
    around = bandplan.stretches(start_hz - reach, stop_hz + reach, region, (start_hz, stop_hz))
    barred = [
        (a - reach, b + reach)
        for a, b, band in around
        if (band is not None or start_hz <= a < b <= stop_hz)
        and not kind_given(classes, band.privacy if band is not None else "private")
    ]
    return bandplan.slots_reached(barred, start_hz, stop_hz, n)


def bins_open(classes: Kinds, start_hz: Any, stop_hz: Any, db: Any, region: str) -> Any:
    """``db``, power in equal slots from ``start_hz`` to ``stop_hz``, with null in each slot
    that reaches a kind of radio not given."""
    if classes is None or not isinstance(db, list):
        return db
    mask = withheld_bins(classes, start_hz, stop_hz, len(db), region)
    return [None if m else x for x, m in zip(db, mask, strict=True)]


def _rows_open(
    classes: Kinds, lo_hz: Any, hi_hz: Any, rows: list[Any], region: str
) -> tuple[list[Any], bool]:
    """A waterfall's rows (``[t, base64 bytes]``, equal slots from ``lo_hz`` to ``hi_hz``), with
    ``NO_LEVEL`` in each slot that reaches a kind of radio not given (all of them with no
    stretch), and whether any slot was."""
    out: list[Any] = []
    mask: list[bool] | None = None
    for row in rows:
        line = bytearray(base64.b64decode(row[1]))
        if mask is None or len(mask) != len(line):
            mask = withheld_bins(classes, lo_hz, hi_hz, len(line), region)
        for i, m in enumerate(mask):
            if m:
                line[i] = NO_LEVEL
        out.append([row[0], base64.b64encode(bytes(line)).decode("ascii")])
    return out, bool(mask) and any(mask)


def no_value(db: Any) -> Any:
    """A list of levels with no value in any of them."""
    return [None] * len(db) if isinstance(db, list) else db


def spectrum_open(classes: Kinds, sp: Any, region: str) -> Any:
    """A sweep's picture (``start_mhz``, ``stop_mhz``, ``db``, ``warnings``) whole when every
    kind over it is given; else without where it reaches, and no level of it has a value."""
    if classes is None or not isinstance(sp, dict):
        return sp
    a, b = sp.get("start_mhz"), sp.get("stop_mhz")
    if _number(a) and _number(b) and range_told(classes, float(a) * 1e6, float(b) * 1e6, region):
        return sp
    out = {k: v for k, v in sp.items() if k not in ("start_mhz", "stop_mhz", "warnings")}
    if "db" in out:
        out["db"] = no_value(out["db"])
    return out


def still_open(classes: Kinds, still: Any, lo_mhz: float, hi_mhz: float, region: str) -> Any:
    """A still of the dial (``radio/stills.py`` ``crop``: the stretch ``lo_mhz`` to ``hi_mhz``
    the request asked for, cut from a saved scan) as ``classes`` may be given it: its picture
    spans the stretch asked for, with no value where the scan didn't reach (so where a scan
    began or ended is never told inside a stretch of a kind not given) and where a slot reaches
    a kind not given; its finds of those kinds; what the scan swept (``what``) left out, which
    the stretch doesn't judge. None, as for no scan, when nothing of it is left to give.

    A stretch that would take more slots of the scan's width than a scan keeps
    (``SPECTRUM_POINTS``) is given in that many equal slots, each the strongest level inside
    it: each of the scan's slots judged as in the picture of the stretch first, then each wider
    slot by its own edges, so none carries a level of a kind not given."""
    if classes is None or not isinstance(still, dict):
        return still
    out = {k: v for k, v in still.items() if k != "what"}
    out["signals"] = found(classes, still.get("signals") or [])
    sp = still.get("spectrum")
    sp = sp if isinstance(sp, dict) else {}
    db, a, b = sp.get("db"), sp.get("start_mhz"), sp.get("stop_mhz")
    if not (isinstance(db, list) and db and _number(a) and _number(b) and b > a):
        out.pop("spectrum", None)
    else:
        step = (b - a) / len(db)
        before = max(0, int((a - lo_mhz) / step))  # slots from the stretch's start to the scan's
        after = max(0, int((hi_mhz - b) / step))
        start, stop = a - before * step, b + after * step
        if before + len(db) + after <= SPECTRUM_POINTS:
            padded = [None] * before + list(db) + [None] * after
        else:  # the scan's slots as the picture would judge them, then in wider ones
            near = math.ceil(bandplan.EDGE_HZ / (step * 1e6)) + 1  # past the reach of its edges
            lo_k, hi_k = min(before, near), min(after, near)
            fine = (a - lo_k * step) * 1e6, (b + hi_k * step) * 1e6, lo_k + len(db) + hi_k
            mask = withheld_bins(classes, *fine, region)[lo_k : lo_k + len(db)]
            kept = [None if m else x for x, m in zip(db, mask, strict=True)]
            padded = _wider(kept, a, step, start, stop, SPECTRUM_POINTS)
        levels = bins_open(classes, start * 1e6, stop * 1e6, padded, region)
        out["spectrum"] = {
            **sp,
            "start_mhz": round(start, 6),
            "stop_mhz": round(stop, 6),
            "db": levels,
        }
    if not out["signals"] and not any(x is not None for x in out.get("spectrum", {}).get("db", [])):
        return None
    return out


def _wider(db: list[Any], a: float, step: float, start: float, stop: float, n: int) -> list[Any]:
    """``db``, levels in slots ``step`` wide from ``a``, in ``n`` equal slots from ``start`` to
    ``stop``: each the strongest level whose slot's middle is inside it, or None."""
    width = (stop - start) / n
    out: list[Any] = [None] * n
    for i, x in enumerate(db):
        if x is not None:
            j = min(n - 1, max(0, int((a + (i + 0.5) * step - start) / width)))
            out[j] = x if out[j] is None else max(out[j], x)
    return out


def sweep_open(classes: Kinds, scan: Any, region: str) -> Any:
    """A scan (its job as it runs, or one saved) as a request given ``classes`` may have it:
    its finds of those kinds (``signals``), the range it sweeps (``SWEPT``, and the runs of a
    look around it does) only where every kind over it is given, and each picture of it
    (``spectrum``, ``spectra``) as ``spectrum_open`` gives it."""
    if classes is None or not isinstance(scan, dict):
        return scan
    out = dict(scan)
    if isinstance(scan.get("signals"), list):
        out["signals"] = found(classes, scan["signals"])
    lo, hi = _range_hz(scan)
    if lo is not None and not range_told(classes, lo, hi, region):
        out = {k: v for k, v in out.items() if k not in SWEPT}
    if "spectrum" in out:
        out["spectrum"] = spectrum_open(classes, out["spectrum"], region)
    if isinstance(out.get("spectra"), list):
        out["spectra"] = [spectrum_open(classes, sp, region) for sp in out["spectra"]]
    plan = out.get("look_around")
    if isinstance(plan, dict) and isinstance(plan.get("runs"), list):
        out["look_around"] = {**plan, "runs": runs_open(classes, plan["runs"], region)}
    return out


def runs_open(classes: Kinds, runs: Sequence[Any], region: str) -> list[Any]:
    """The runs of a look around (``lo_mhz``, ``hi_mhz``, ``bands``), each where it reaches only
    when every kind over it is given."""
    out = []
    for r in runs:
        if isinstance(r, dict) and r.get("lo_mhz") is not None:
            lo, hi = r.get("lo_mhz"), r.get("hi_mhz")
            told = _number(lo) and _number(hi) and range_told(classes, lo * 1e6, hi * 1e6, region)
            if not told:
                r = {k: v for k, v in r.items() if k not in ("lo_mhz", "hi_mhz", "bands")}
        out.append(r)
    return out


def _range_hz(scan: dict[str, Any]) -> tuple[float | None, float | None]:
    """Where a scan sweeps, in Hz: its own range, else its picture's."""
    for lo, hi, scale in (("start_mhz", "stop_mhz", 1e6), ("start_hz", "stop_hz", 1.0)):
        a, b = scan.get(lo), scan.get(hi)
        if _number(a) and _number(b):
            return float(a) * scale, float(b) * scale
    sp = scan.get("spectrum")
    a, b = (sp.get("start_mhz"), sp.get("stop_mhz")) if isinstance(sp, dict) else (None, None)
    if _number(a) and _number(b):
        return float(a) * 1e6, float(b) * 1e6
    if any(scan.get(k) is not None for k in SWEPT):
        return 0.0, 0.0  # says what it sweeps, with nothing to judge it by: left out
    return None, None


def _number(x: Any) -> TypeGuard[float]:
    return isinstance(x, (int, float)) and not isinstance(x, bool)
