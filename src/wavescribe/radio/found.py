# SPDX-License-Identifier: Apache-2.0
"""Everything found, in one list (the page's Found, ``GET /api/v1/radio/found``, ``radio
found``): every place where something was found, by itself, with what was learnt about it, and
the places saved by hand to look at later.

A row is one place: a mark (what a receiver's detector or a sweep saw there, radio/marks.py)
with what the heard catalogue knows at it (radio/catalog.py), an entry of the heard catalogue
no mark holds, or a place saved by hand (a note with ``saved``, catalog.py). Its ``id`` is its
frequency in Hz. Its ``state`` is the mark's (``here``, ``active``, ``quiet``, ``seen``,
``ghost``: not seen since ``last_seen``), ``seen`` for a catalogue entry the last scan there
found (``ghost`` if it didn't), and ``saved`` for a place saved by hand where nothing was found.
Its ``words`` are the ladder's few words (radio/ladder.py), else its name.

Saved is not listened to: nothing here writes, watches or tunes. What each kind of radio keeps
rules the rows as it rules marks and the catalogue: private radio's finds are held in memory
for the run by default, and a place saved by hand is the person's own note, kept like a note.
Newest first: by when it was first found, or saved.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from wavescribe.radio import bandplan
from wavescribe.radio.kinds import name as kind_name
from wavescribe.radio.marks import STICKY_HZ, WIDE, WIDE_STICKY
from wavescribe.refusal import Refusal

LIMIT, LIMIT_MAX = 200, 1000
STATES = ("here", "active", "quiet", "seen", "ghost", "saved")


def _reach(row: Mapping[str, Any]) -> float:
    return WIDE_STICKY * float(row["_width"]) if row["kind"] == WIDE else STICKY_HZ


def _near(rows: Sequence[dict[str, Any]], freq_hz: int) -> dict[str, Any] | None:
    near = [r for r in rows if abs(r["freq_hz"] - freq_hz) <= _reach(r)]
    return min(near, key=lambda r: abs(r["freq_hz"] - freq_hz)) if near else None


def rows(
    marks: Iterable[Mapping[str, Any]],
    heard: Iterable[Mapping[str, Any]],
    notes: Mapping[int, Mapping[str, Any]],
    region: str,
) -> list[dict[str, Any]]:
    """Every place found or saved, newest first: ``marks`` as the marks view gives them,
    ``heard`` the catalogue's entries, ``notes`` what the person noted (those with ``saved``
    are places saved by hand)."""
    out: list[dict[str, Any]] = []
    for m in marks:
        out.append(
            {
                "id": int(m["freq_hz"]),
                "freq_hz": int(m["freq_hz"]),
                "band": m.get("band"),
                "kind": m["kind"],
                "privacy": m.get("privacy"),
                "words": (m.get("ladder") or {}).get("short") or m.get("name"),
                "name": m.get("name"),
                "state": m["state"],
                "new": bool(m.get("new")),
                "first_seen": m["first_seen"],
                "last_seen": m["last_seen"],
                "last_active": m.get("last_active"),
                "mark": m["id"],
                "saved": None,
                "_width": m.get("width_hz") or 0.0,
                "_heard": None,
                "_saved": None,
            }
        )
    for e in heard:
        f = int(e["freq_hz"])
        name = e.get("user_name") or e.get("name")
        row = _near(out, f)
        if row is not None and row["mark"] is not None:
            row["_heard"] = f
            row["name"] = row["name"] or name
            row["words"] = row["words"] or name
            row["first_seen"] = min(row["first_seen"], float(e.get("first_heard") or 1e18))
            continue
        wide = e.get("mode") == "wfm"
        out.append(
            {
                "id": f,
                "freq_hz": f,
                "band": e.get("band"),
                "kind": WIDE if wide else None,
                "privacy": e.get("privacy"),
                "words": name,
                "name": name,
                "state": "ghost" if e.get("missing") else "seen",
                "new": False,
                "first_seen": float(e.get("first_heard") or e.get("last_heard") or 0.0),
                "last_seen": float(e.get("last_heard") or 0.0),
                "last_active": None,
                "mark": None,
                "saved": None,
                "_width": 200_000.0 if wide else 0.0,
                "_heard": f,
                "_saved": None,
            }
        )
    for f, n in notes.items():
        if not n.get("saved"):
            continue
        saved = {"t": float(n["saved"]), "name": n.get("name"), "note": n.get("note")}
        row = _near(out, int(f))
        if row is not None and row["saved"] is None:
            row["saved"], row["_saved"] = saved, int(f)
            continue
        band = bandplan.lookup(int(f), region)
        out.append(
            {
                "id": int(f),
                "freq_hz": int(f),
                "band": band.id if band else None,
                "kind": None,
                "privacy": (band.privacy if band and band.privacy else "private"),
                "words": n.get("name"),
                "name": n.get("name"),
                "state": "saved",
                "new": False,
                "first_seen": saved["t"],
                "last_seen": None,
                "last_active": None,
                "mark": None,
                "saved": saved,
                "_width": 0.0,
                "_heard": None,
                "_saved": int(f),
            }
        )
    unique: dict[int, dict[str, Any]] = {}
    for r in out:
        unique.setdefault(r["id"], r)
    return sorted(unique.values(), key=lambda r: -float(r["first_seen"] or 0.0))


def public(row: Mapping[str, Any]) -> dict[str, Any]:
    """A row as the page and the API give it: without what only this module uses."""
    return {k: v for k, v in row.items() if not k.startswith("_")}


def page(
    found: Sequence[Mapping[str, Any]],
    *,
    band: str | None = None,
    limit: int = LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of ``found`` (of one band, with ``band``): ``found``, ``total`` (of that
    band), ``offset``, ``limit``."""
    limit = max(1, min(int(limit), LIMIT_MAX))
    offset = max(0, int(offset))
    chosen = [r for r in found if band is None or r["band"] == band]
    return {
        "found": [public(r) for r in chosen[offset : offset + limit]],
        "total": len(chosen),
        "offset": offset,
        "limit": limit,
    }


def of_app(app: Any, *, kinds: Collection[str] | None = None) -> list[dict[str, Any]]:
    """Every row, from the app's marks, heard catalogue and notes (``rows``); for a caller
    given only the kinds of radio ``kinds`` (None: every kind), only rows of those kinds, made
    of only what is of those kinds: a place saved beside a find of another kind is its own
    row, as if that find weren't there."""
    marks = app.marks.view(0.0, 1e12, kinds=kinds)["marks"] if getattr(app, "marks", None) else []
    catalog = app.radio.catalog
    heard = [e for e in catalog.entries() if bandplan.kind_given(kinds, e.get("privacy"))]
    out = rows(marks, heard, catalog.notes(kinds=kinds), app.radio.region()[0])
    return [r for r in out if bandplan.kind_given(kinds, r["privacy"])]


def refused_at(freq_hz: float | None, kind: str) -> Refusal:
    """The refusal of something a caller addressed by ``freq_hz``, a frequency of ``kind``, a kind
    of radio its token isn't given: code ``bandplan.NOT_GIVEN`` with that ``kind``. The one
    sentence for it, wherever the kind was judged (``given_at``; web/v1/given.py's
    ``aimed``). None: the caller never sent the frequency (what a receiver is tuned to), or
    the kind is more than a frequency's (a station's, as it would be made), and the sentence
    names none."""
    said = "It is" if freq_hz is None else f"{bandplan.mhz_text(freq_hz / 1e6)} MHz is a frequency"
    return Refusal(
        f"{said} for {kind_name(kind)}, and this token isn't given that kind of radio.",
        bandplan.NOT_GIVEN,
        kind=kind,
    )


def given_at(app: Any, freq_hz: int, kinds: Collection[str] | None) -> None:
    """Refuse (code ``bandplan.NOT_GIVEN``, with its ``kind``) a caller given only the kinds of
    radio ``kinds`` (None: every kind) what it addresses by a frequency of another kind, by the
    band plan (``privacy_of``: spectrum no plan lists is private), whatever is there or not: the
    caller sent the frequency, and its kind is the band plan's, so the refusal says nothing
    of what is there, and nothing changes."""
    kind = bandplan.privacy_of(freq_hz, app.radio.region()[0])
    if not bandplan.kind_given(kinds, kind):
        raise refused_at(freq_hz, kind)


def save(
    app: Any,
    freq_hz: int,
    *,
    name: str | None = None,
    note: str | None = None,
    kinds: Collection[str] | None = None,
) -> dict[str, Any]:
    """Save the place at ``freq_hz`` by hand, with a ``name`` and a ``note`` if given: its row
    as the caller is given it (``of_app``). A caller given only the kinds of radio ``kinds``
    (None: every kind) is refused a frequency of another kind (``given_at``)."""
    given_at(app, freq_hz, kinds)
    app.radio.catalog.note(freq_hz, name=name, note=note, saved=True)
    return public(saved_at(of_app(app, kinds=kinds), freq_hz))


def name_heard(
    app: Any, freq_hz: int, name: str | None, *, kinds: Collection[str] | None = None
) -> None:
    """Name what the scans found at ``freq_hz`` (``Catalog.name``): KeyError when they
    found nothing there the caller is given. A caller given only the kinds of radio ``kinds``
    (None: every kind) is refused a frequency of another kind (``given_at``)."""
    given_at(app, freq_hz, kinds)
    app.radio.catalog.name(freq_hz, name, kinds=kinds)


def forget_heard(
    app: Any, freq_hz: int | None = None, *, kinds: Collection[str] | None = None
) -> None:
    """Forget what the scans found at ``freq_hz``, or all they found that the caller is given
    (``Catalog.forget``). A caller given only the kinds of radio ``kinds`` (None: every
    kind) is refused a frequency of another kind (``given_at``)."""
    if freq_hz is not None:
        given_at(app, freq_hz, kinds)
    app.radio.catalog.forget(freq_hz, kinds=kinds)


def find(found: Sequence[Mapping[str, Any]], row_id: int) -> Mapping[str, Any]:
    """The row with this id; else the one listing a place saved, or heard by the scans, there
    (``radio found forget 145.6`` where that place is listed in a find's row at 145.601)."""
    for key in ("id", "_saved", "_heard"):
        for r in found:
            if r[key] == row_id:
                return r
    raise KeyError(row_id)


def saved_at(found: Sequence[Mapping[str, Any]], freq_hz: int) -> Mapping[str, Any]:
    """The row a place saved at ``freq_hz`` is listed in: its own, or the find's it is at."""
    for r in found:
        if r["_saved"] == freq_hz:
            return r
    raise KeyError(freq_hz)


def forget(app: Any, row: Mapping[str, Any]) -> dict[str, Any]:
    """Forget one place: its mark until it is on the air again (``Marks.dismiss``), the heard
    catalogue's entry, and that it was saved by hand (its name and note stay as notes)."""
    gone = []
    if row["mark"] is not None and app.marks.dismiss(int(row["mark"])):
        gone.append("mark")
    if row["_heard"] is not None:
        app.radio.catalog.forget(int(row["_heard"]))
        gone.append("heard")
    if row["_saved"] is not None:
        app.radio.catalog.note(int(row["_saved"]), saved=False)
        gone.append("saved")
    return {"forgot": row["id"], "what": gone}


def places(chosen: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The places to look at again, as ``RadioService.check_places`` takes them."""
    return [
        {
            "mhz": r["freq_hz"] / 1e6,
            **({"width_khz": float(r["_width"]) / 1e3} if r["kind"] == WIDE else {}),
        }
        for r in chosen
    ]


def check(
    app: Any, chosen: Sequence[Mapping[str, Any]], receivers: Sequence[str] | None = None
) -> Any:
    """Look at ``chosen`` places again, and only them (``RadioService.check_places``: a look
    with no sweep, over only the windows that hold them, each place answered in the look's
    ``walk.places``); refused as a look around is (``no_receiver`` where none is free)."""
    return app.radio.check_places(
        places=places(chosen), receivers=list(receivers) if receivers else None
    )
