# SPDX-License-Identifier: Apache-2.0
"""What this machine has heard: every signal a scan found, by frequency, with its RDS name when
it sent one. Built only from your own receptions, so it describes your location and needs no
outside data. Kept in ``data/radio/heard.json``; the last scans' spectra in ``data/radio/scans/``.

Private radio (walkie-talkies, CB, anything no band plan lists) follows what is kept of its
text (``bandplan.POLICIES``): with the default, "never", what a scan finds of it lives in
memory for this run only, shown and tunable like any find, and nothing of it reaches the disk:
not in the heard list, and not in a saved scan, whose signals leave it out and whose spectrum
is flat where private radio is. Kept for some days, it is written like the rest and goes when
its days are up (``prune``). A digital signal is a find like any other, its frequency and time
kept for digital radio's own days (by default as long as a station's words), and held in memory
only where those are 0, as private radio's are (``keeps``). What was said is never kept here,
for any class.
"""

from __future__ import annotations

import json
import statistics
import threading
import time
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from wavescribe import damaged
from wavescribe.files import write_atomic
from wavescribe.home import DATA_DIR
from wavescribe.radio import bandplan, offers
from wavescribe.radio.marks import Went, heard_reach
from wavescribe.radio.scan import SPUR_BIN_HZ, Signal, Sweep


def heard_order(e: Mapping[str, Any]) -> tuple[bool, int]:
    """The order of what was heard: by frequency, except that among the signals on medium wave
    and shortwave (``listen_first``) those with something seen beside their carrier
    (``sidebands``), likelier to carry sound, come first."""
    return (bool(e.get("listen_first")) and not e.get("sidebands"), int(e["freq_hz"]))


DEFAULT_DIR = DATA_DIR / "radio"
KEEP_SCANS = 20
MAX_NAME, MAX_NOTE, MAX_TAGS = 80, 2000, 20
MAX_NOTES = 5_000  # frequencies with a note: the file is read whole, so it stays small
MAX_UNKEPT = 5_000  # private finds held in memory; past it, those heard longest ago go
DAY_S = 86_400.0
VOLATILE_RDS = ("ct", "ct_offset_min", "seen", "ta", "ms", "rt_plus")  # not kept with a frequency
LEFT_OUT = "private_left_out"  # a saved scan's key: its private radio was taken out


GATED = ("private", "digital")  # the kinds whose finds are written only while they are kept


def keeps(privacy: object) -> bool:
    """Whether a find of this kind may be written: private radio while its text is kept (not
    "never"), digital radio while the frequency and time of its finds are
    (``bandplan.where_days``); every other kind always. A class this version doesn't know counts
    as private."""
    kind = privacy if privacy in bandplan.POLICIES else "private"
    return kind not in GATED or bandplan.where_days(str(kind)) != 0


def keeps_private() -> bool:
    """Whether what is found of private radio may be written: its text is kept (not "never")."""
    return keeps("private")


def _private(privacy: object) -> bool:
    """Private radio, or a class this version doesn't know (counted as private, as for the
    policy)."""
    return privacy == "private" or privacy not in bandplan.POLICIES


def _hear_note(e: Mapping[str, Any]) -> str | None:
    """A heard entry's note beside its Hear it, from its kind, width and mode now."""
    kind = e.get("privacy")
    fm = e.get("mode") == "wfm"
    return offers.hear_note(
        kind if isinstance(kind, str) else None, wide=bool(e.get("wide")), fm=fm
    )


def _went(find: Mapping[str, Any]) -> Went:
    """What scans heard (a heard entry, a saved scan's find), as a change of region that took
    it out counts it."""
    return Went(str(find["privacy"]), int(find["freq_hz"]), heard_reach(find), False)


def _kind_in(find: Mapping[str, Any], region: str) -> str:
    """The kind a heard entry or a saved scan's find is of under ``region``: the stricter of
    the one it was found as and the one its place has there (a wide one's by its width, where
    it was kept)."""
    hz = float(find["freq_hz"])
    width = find.get("width_hz") if find.get("wide") else None
    here = bandplan.privacy_of(hz, region, float(width) if width else None)
    return bandplan.stricter_kind(str(find.get("privacy")), here)


def _set(d: dict[str, Any], key: str, value: object) -> None:
    if value:
        d[key] = value
    else:
        d.pop(key, None)


def _read_json(path: Path, what: str) -> Any:
    """A file the radio keeps, or None when there is none. One that can't be read is set aside
    as a dated copy (damaged.py) and started afresh: ``what`` says what that loses."""
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (ValueError, UnicodeDecodeError) as e:
        damaged.set_aside(path, e, what, name=FILE_NAMES.get(what, "a file the radio keeps"))
        return None


HEARD_AFRESH = "what the radio heard starts afresh"
SPURS_AFRESH = "each receiver's own signals are learnt again"
FILE_NAMES = {
    HEARD_AFRESH: "the list of what the radio heard",
    SPURS_AFRESH: "the list of each receiver's own signals",
}


class Catalog:
    def __init__(self, root: Path = DEFAULT_DIR) -> None:
        self.root = root
        self.path = root / "heard.json"
        self._lock = threading.Lock()
        # This run only: private finds not written (as heard.json's entries), and whole the
        # saved scans whose file leaves private radio out, or that have no file, by file name.
        self._unkept: dict[str, dict[str, Any]] = {}
        self._recent: dict[str, dict[str, Any]] = {}

    def _read(self) -> dict[str, Any]:
        data = _read_json(self.path, HEARD_AFRESH)
        if not isinstance(data, dict):
            return {"version": 1, "entries": {}}
        data.setdefault("entries", {})
        return data

    def _write(self, data: dict[str, Any]) -> None:
        write_atomic(self.path, json.dumps(data, ensure_ascii=False, indent=1))

    def entries(self) -> list[dict[str, Any]]:
        """Everything heard: what is written, and the private finds of this run that aren't,
        each with the note beside its Hear it (``offers.hear_note``), worked out as it is read."""
        with self._lock:
            data = self._read()
            unkept = [dict(e) for e in self._unkept.values()]
        heard = [*data["entries"].values(), *unkept]
        return sorted([{**e, "hear_note": _hear_note(e)} for e in heard], key=heard_order)

    def record(
        self,
        signals: list[Signal],
        *,
        serial: str,
        start_hz: float,
        stop_hz: float,
        sweep: Sweep | None = None,
        now: float | None = None,
        device: str | None = None,
        what: str | None = None,
        ranges: Sequence[tuple[float, float]] | None = None,
        region: str = bandplan.AUTO,
    ) -> dict[str, Any]:
        """Merge a scan's findings. Entries inside the scanned range (or ``ranges``, the
        stretches a look around swept) that weren't heard this time are kept, marked with when
        they were last heard. ``device`` is the receiver's id and ``what`` the band or range the
        scan was asked for, kept with the scan; ``region`` is the band plan it was scanned
        under (for where private radio is in the spectrum saved). Private finds go to memory
        only while private radio isn't kept (``keeps_private``)."""
        now = now or time.time()
        with self._lock:
            data = self._read()
            entries: dict[str, Any] = data["entries"]
            for s in signals:
                if s.spur:  # the receiver's own: not a signal on the air
                    continue
                key = str(s.freq_hz)
                here = entries if keeps(s.privacy) else self._unkept
                there = self._unkept if here is entries else entries
                # One place per frequency: a find whose class changed (another region) moves.
                # What memory held of a kind while it wasn't kept is never written.
                was = there.pop(key, None)
                if here is entries and was is not None and not keeps(was.get("privacy")):
                    was = None
                e = here.get(key) or was or {"freq_hz": s.freq_hz, "first_heard": now, "times": 0}
                e.update(
                    {
                        "mhz": round(s.mhz, 5),
                        "band": s.band,
                        "label": s.label,
                        "mode": s.mode,
                        "wide": s.wide,  # as wide as the detector notes a wide signal
                        "privacy": s.privacy,
                        "level_db": s.level_db,
                        "snr_db": s.snr_db,
                        "last_heard": now,
                        "times": e.get("times", 0) + 1,
                        "serial": serial,
                        "seen": s.seen,
                        "passes": s.passes,
                        "listen_first": s.listen_first,  # MW or SW, as the last scan saw it
                        "sidebands": s.sidebands,
                        "note": s.note,
                    }
                )
                if s.rds and s.privacy == "broadcast":
                    # What a station is, not what it said at that moment (its clock, when each
                    # field was confirmed).
                    rds = {
                        k: v
                        for k, v in s.rds.items()
                        if v not in (None, [], "", {}) and k not in VOLATILE_RDS
                    }
                    e["rds"] = {**e.get("rds", {}), **rds}
                    if rds.get("ps"):
                        e["name"] = rds["ps"]
                here[key] = e
            heard = {str(s.freq_hz) for s in signals}
            swept = ranges or [(start_hz, stop_hz)]
            for found in (entries, self._unkept):
                for key, e in found.items():
                    if any(lo <= e["freq_hz"] <= hi for lo, hi in swept):
                        e["missing"] = key not in heard
            self._bound_unkept()
            # How many it found, as written: never a count of a kind that isn't kept.
            found = sum(keeps(s.privacy) for s in signals)
            data["last_scan"] = {
                "t": now,
                "serial": serial,
                "device": device,
                "what": what,
                "start_hz": start_hz,
                "stop_hz": stop_hz,
                "found": found,
            }
            self._write(data)
        if sweep is not None:
            self.save_scan(now, serial, sweep, signals, device, what, region=region)
        return data["last_scan"]

    def _bound_unkept(self) -> None:
        """Under the lock: at most ``MAX_UNKEPT`` private finds in memory, those heard longest
        ago let go first (a run of weeks looking around unlisted spectrum mustn't grow)."""
        over = len(self._unkept) - MAX_UNKEPT
        if over > 0:
            oldest = sorted(self._unkept, key=lambda k: self._unkept[k].get("last_heard", 0))
            for key in oldest[:over]:
                del self._unkept[key]

    def name(self, freq_hz: int, name: str | None, *, kinds: Collection[str] | None = None) -> None:
        """A name the user gives a frequency (overrides RDS). KeyError when the scans found
        nothing there, or, for a caller given only the kinds of radio ``kinds`` (None: every
        kind), nothing of those kinds: then nothing changes."""
        if name and len(name) > MAX_NAME:
            raise ValueError(f"a name is at most {MAX_NAME} characters")
        with self._lock:
            data = self._read()
            # A private find not kept takes its name in memory, as it is held.
            e = data["entries"].get(str(freq_hz)) or self._unkept.get(str(freq_hz))
            if e is None or not bandplan.kind_given(kinds, e.get("privacy")):
                raise KeyError(freq_hz)
            if name:
                e["user_name"] = name
            else:
                e.pop("user_name", None)
            if str(freq_hz) in data.get("notes", {}):  # one name for a frequency, wherever given
                _set(data["notes"][str(freq_hz)], "name", name or "")
            elif str(freq_hz) not in data["entries"]:
                return  # nothing written changed
            self._write(data)

    # -- what the user knows about a frequency (a name, a note, tags) ----------------------

    def note(
        self,
        freq_hz: int,
        *,
        name: str | None = None,
        note: str | None = None,
        tags: list[str] | None = None,
        saved: bool | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Note something about a frequency (a watch's catches show it). None leaves a field
        as it is; "" or [] clears it. The name is the heard catalogue's name for it too.
        ``saved``: the place is saved by hand to look at later (radio/found.py), when (False:
        not any more)."""
        from wavescribe.dsp import check_tunable

        check_tunable(freq_hz)  # a note is about something a receiver can hear
        if name is not None and len(name) > MAX_NAME:
            raise ValueError(f"a name is at most {MAX_NAME} characters")
        if note is not None and len(note) > MAX_NOTE:
            raise ValueError(f"a note is at most {MAX_NOTE} characters")
        if tags is not None:
            tags = list(dict.fromkeys(t.strip() for t in tags if t.strip()))
            if len(tags) > MAX_TAGS or any(len(t) > MAX_NAME for t in tags):
                raise ValueError(f"at most {MAX_TAGS} tags of {MAX_NAME} characters each")
        with self._lock:
            data = self._read()
            notes = data.setdefault("notes", {})
            if str(freq_hz) not in notes and len(notes) >= MAX_NOTES:
                raise ValueError(f"at most {MAX_NOTES} frequencies can have a note: clear some")
            n = notes.setdefault(str(freq_hz), {"freq_hz": freq_hz})
            for key, value in (("name", name), ("note", note), ("tags", tags)):
                if value is not None:
                    _set(n, key, value)
            n["t"] = now or time.time()
            if saved:
                n.setdefault("saved", n["t"])
            elif saved is not None:
                n.pop("saved", None)
            heard = data["entries"].get(str(freq_hz)) or self._unkept.get(str(freq_hz))
            if heard is not None and name is not None:
                _set(heard, "user_name", name)
            if set(n) <= {"freq_hz", "t"}:  # nothing left to say about it
                del notes[str(freq_hz)]
            self._write(data)
        return self.note_for(freq_hz) or {"freq_hz": freq_hz}

    def note_for(self, freq_hz: int) -> dict[str, Any] | None:
        """What the user noted about a frequency, with the heard catalogue's name for it."""
        return self.notes().get(freq_hz)

    def notes(self, *, kinds: Collection[str] | None = None) -> dict[int, dict[str, Any]]:
        """What the user noted about each frequency, with the names given to the finds there.
        For a caller given only the kinds of radio ``kinds`` (None: every kind), nothing at a
        find of another kind: a name given to it says where that radio is."""
        with self._lock:
            data = self._read()
            unkept = [dict(e) for e in self._unkept.values()]
        out = {int(k): dict(v) for k, v in data.get("notes", {}).items()}
        finds = [*data["entries"].values(), *unkept]
        for e in finds:
            if e.get("user_name"):
                out.setdefault(e["freq_hz"], {"freq_hz": e["freq_hz"]})["name"] = e["user_name"]
        for e in finds:
            if not bandplan.kind_given(kinds, e.get("privacy")):
                out.pop(int(e["freq_hz"]), None)
        return out

    def forget(self, freq_hz: int | None = None, *, kinds: Collection[str] | None = None) -> None:
        """Forget what the scans found at ``freq_hz``, or everything they found. For a caller
        given only the kinds of radio ``kinds`` (None: every kind), only finds of those kinds:
        the rest stays, as if it weren't there."""
        with self._lock:
            data = self._read()
            for held in (data["entries"], self._unkept):
                for key in [str(freq_hz)] if freq_hz is not None else list(held):
                    e = held.get(key)
                    if e is not None and bandplan.kind_given(kinds, e.get("privacy")):
                        del held[key]
            self._write(data)

    def save_scan(
        self,
        now: float,
        serial: str,
        sweep: Sweep,
        signals: list[Signal],
        device: str | None,
        what: str | None,
        part: int | None = None,
        region: str = bandplan.AUTO,
    ) -> None:
        """Keep a scan's spectrum and signals (the last ``KEEP_SCANS``); ``part`` numbers the
        runs of a look around, one file each. While private radio isn't kept, the file leaves
        it out (``left_out``: its signals, and its spectrum where private radio is under
        ``region``), and none is written of a scan that was all private radio; the whole scan
        is held in memory for this run, for ``last_scan`` and the stills."""
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{serial}"
        name += f"-{part + 1:02d}.json" if part is not None else ".json"
        scan = {
            "t": now,
            "serial": serial,
            "device": device,
            "what": what,
            "seconds": round(sweep.seconds, 1),
            "spectrum": sweep.downsampled(),
            "signals": [s.to_dict() for s in signals],
        }
        with self._lock:
            written = scan
            if not keeps("digital"):  # its finds' frequencies and times aren't kept
                written = {
                    **scan,
                    "signals": [s for s in scan["signals"] if s.get("privacy") != "digital"],
                }
            if not keeps_private():
                cleaned = left_out(written, region)
                if cleaned is not None:
                    self._recent[name] = scan
                    self._bound_recent()
                    written = cleaned if cleaned["spectrum"] is not None else None
            if written is not None:
                self._write_scan(name, written)
            self._trim_scans()

    def _scans(self) -> Path:
        return self.root / "scans"

    def _write_scan(self, name: str, scan: dict[str, Any]) -> None:
        # The new file's name ends in .tmp, never .json: a reader never sees one half written.
        write_atomic(self._scans() / name, json.dumps(scan, ensure_ascii=False))

    def _trim_scans(self) -> None:
        d = self._scans()
        for old in sorted(d.glob("*.json"))[:-KEEP_SCANS] if d.is_dir() else []:
            old.unlink(missing_ok=True)

    def _bound_recent(self) -> None:
        for name in sorted(self._recent)[:-KEEP_SCANS]:
            del self._recent[name]

    def recent_scans(self) -> list[tuple[str, dict[str, Any]]]:
        """The scans of this run held whole in memory (their files leave private radio out, or
        there is none), by file name: what the stills show while Wavescribe runs."""
        with self._lock:
            return sorted(self._recent.items())

    def reregion(self, region: str, *, carry: bool = True) -> set[Went]:
        """Every heard entry, and every find in the saved scans, of the stricter of its kind
        and the one its place has under ``region`` (``bandplan.stricter_kind``): one whose kind
        is no longer kept goes from heard.json, and from the saved scans, whose spectrum goes flat
        where the new plan has private radio (``_reregion_scans``); with ``carry`` it is held in
        memory for this run, as a scan would file it now (``prune``'s ``carry``). The finds that
        went (``marks.Went``)."""
        with self._lock:
            data = self._read()
            entries: dict[str, Any] = data["entries"]
            changed = False
            for held in (entries, self._unkept):
                for e in held.values():
                    now = _kind_in(e, region)
                    changed |= held is entries and now != e.get("privacy")
                    e["privacy"] = now
            went: set[Went] = set()
            for key in [k for k, e in entries.items() if not keeps(e.get("privacy"))]:
                e = entries.pop(key)
                went.add(_went(e))
                if carry:
                    self._unkept.setdefault(key, e)
            self._bound_unkept()
            if changed:
                self._write(data)
            return went | self._reregion_scans(region, carry)

    def _reregion_scans(self, region: str, carry: bool) -> set[Went]:
        """``reregion`` for the saved scans, under the lock: each find of its stricter kind,
        the ones no longer kept taken out; and, while private radio isn't kept or the scan
        already left it out, left out again for ``region`` (``left_out``: its spectrum flat
        where the new plan has private radio). With ``carry`` the whole scan is held in memory
        for this run; one left with nothing to show goes. The finds taken out, as
        ``reregion`` gives them."""
        d, went = self._scans(), set[Went]()
        for path in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                scan = json.loads(path.read_text("utf-8"))
                signals = [dict(s, privacy=_kind_in(s, region)) for s in scan["signals"]]
                now = {**scan, "signals": [s for s in signals if keeps(s["privacy"])]}
                out = [s for s in signals if not keeps(s["privacy"])]
                if scan.get(LEFT_OUT) or not keeps_private():
                    now = left_out(now, region) or now
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue  # one written by hand, or broken: the others are still seen to
            went |= {_went(s) for s in out}
            if now == scan:
                continue
            if carry and now.get(LEFT_OUT) and not scan.get(LEFT_OUT):
                self._recent.setdefault(path.name, scan)
            if now.get(LEFT_OUT) and now["spectrum"] is None:
                path.unlink(missing_ok=True)
            else:
                self._write_scan(path.name, now)
        self._bound_recent()
        return went

    # -- what is kept of private radio, as its rules change and its days pass -----------------

    def prune(
        self,
        days: float | None,
        region: str = bandplan.AUTO,
        *,
        now: float | None = None,
        carry: bool = True,
        kind: str = "private",
    ) -> None:
        """Bring what is written of private radio (or digital radio, ``kind``: its finds'
        frequencies and times, without the saved spectra's flattening, which is private radio's
        alone) in line with how long it is kept: ``days``
        0 is never, a number that many days from when it was last heard, None no limit of its
        own. Never: every private find goes from heard.json, and every saved scan leaves
        private radio out (``left_out``, its spectrum read under ``region``), a scan that was
        all of it going whole; with ``carry`` what goes is held in memory for the rest of
        this run, as though found in it (a change of setting), without it it is just gone (at
        start: an earlier version, or an earlier setting, wrote it). Kept: what memory held is
        written, and what is past its days goes."""
        now = time.time() if now is None else now
        cutoff = None if days is None else now - days * DAY_S

        def ours(e: dict[str, Any]) -> bool:
            p = e.get("privacy")
            return _private(p) if kind == "private" else p == kind

        with self._lock:
            data = self._read()
            entries: dict[str, Any] = data["entries"]
            changed = False
            if days == 0:
                for key in [k for k, e in entries.items() if ours(e)]:
                    e = entries.pop(key)
                    if carry:
                        self._unkept.setdefault(key, e)
                    changed = True
                self._bound_unkept()
            else:
                for key in [k for k, e in self._unkept.items() if ours(e)]:
                    e = self._unkept[key]
                    if key not in entries and (cutoff is None or e.get("last_heard", 0) >= cutoff):
                        entries[key] = self._unkept.pop(key)
                        changed = True
                past = [
                    k
                    for k, e in entries.items()
                    if ours(e) and cutoff is not None and e.get("last_heard", 0) < cutoff
                ]
                for key in past:
                    del entries[key]
                    changed = True
            if changed:
                self._write(data)
            if kind == "private":
                self._prune_scans(days, cutoff, region, carry)
            elif days == 0:
                self._drop_from_scans(kind)

    def _drop_from_scans(self, kind: str) -> None:
        """Under the lock: the finds of ``kind`` taken out of every saved scan (its spectrum
        stays: a measurement of the band, not a find)."""
        d = self._scans()
        for path in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                scan = json.loads(path.read_text("utf-8"))
                signals = scan.get("signals") or []
                kept = [
                    s for s in signals if not (isinstance(s, dict) and s.get("privacy") == kind)
                ]
            except (OSError, ValueError, TypeError, AttributeError):
                continue  # one written by hand, or broken: the others are still seen to
            if len(kept) != len(signals):
                self._write_scan(path.name, {**scan, "signals": kept})

    def _prune_scans(
        self, days: float | None, cutoff: float | None, region: str, carry: bool
    ) -> None:
        """``prune`` for the saved scans, under the lock."""
        d = self._scans()
        if days != 0:  # kept: what memory held whole is written whole, within its days
            for name, scan in sorted(self._recent.items()):
                if cutoff is None or float(scan.get("t") or 0) >= cutoff:
                    self._write_scan(name, scan)
                    del self._recent[name]
            self._trim_scans()
        for path in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                scan = json.loads(path.read_text("utf-8"))
                if not isinstance(scan, dict) or scan.get(LEFT_OUT):
                    continue
                if days != 0 and (cutoff is None or float(scan.get("t") or 0) >= cutoff):
                    continue  # within its days
                cleaned = left_out(scan, region)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue  # one written by hand, or broken: the others are still seen to
            if cleaned is None:
                continue
            if carry and days == 0:
                self._recent.setdefault(path.name, scan)
            if cleaned["spectrum"] is None:
                path.unlink(missing_ok=True)
            else:
                self._write_scan(path.name, cleaned)
        self._bound_recent()

    # -- each receiver's own signals (learnt with no antenna) -------------------------------

    def spurs(self, serial: str) -> list[int]:
        data = _read_json(self.root / "spurs.json", SPURS_AFRESH) or {}
        return [int(f) for f in (data.get(serial) or {}).get("freqs_hz", [])]

    def spur_info(self) -> dict[str, Any]:
        data = _read_json(self.root / "spurs.json", SPURS_AFRESH) or {}
        # No bin_hz: learnt by an earlier version, at about 87 kHz, blind to narrow lines.
        return {
            k: {"t": v.get("t"), "count": len(v.get("freqs_hz", [])), "bin_hz": v.get("bin_hz")}
            for k, v in data.items()
        }

    def save_spurs(
        self,
        serial: str,
        freqs_hz: list[int],
        start_hz: float,
        stop_hz: float,
        now: float | None = None,
    ) -> None:
        path = self.root / "spurs.json"
        with self._lock:
            data = _read_json(path, SPURS_AFRESH) or {}
            data[serial] = {
                "t": now or time.time(),
                "start_hz": start_hz,
                "stop_hz": stop_hz,
                "bin_hz": SPUR_BIN_HZ,  # what learn_spurs sweeps at
                "freqs_hz": sorted(int(f) for f in freqs_hz),
            }
            write_atomic(path, json.dumps(data, indent=1))

    def forget_spurs(self, serial: str) -> None:
        path = self.root / "spurs.json"
        with self._lock:
            data = _read_json(path, SPURS_AFRESH)
            if not data:
                return
            data.pop(serial, None)
            write_atomic(path, json.dumps(data, indent=1))

    def last_scan(self) -> dict[str, Any] | None:
        """The newest scan saved, whole as this run made it when it is held in memory (its file
        leaves private radio out, or there is none)."""
        d = self.root / "scans"
        files = sorted(d.glob("*.json")) if d.exists() else []
        with self._lock:
            held = max(self._recent.items(), default=None)
        if held is not None and (not files or held[0] >= files[-1].name):
            scan = dict(held[1])
        elif not files:
            return None
        else:
            try:
                scan = json.loads(files[-1].read_text("utf-8"))
            except json.JSONDecodeError:
                return None
        if not isinstance(scan, dict):
            return None
        for key in ("device", "what"):  # scans saved before they named these have None
            scan.setdefault(key, None)
        return scan


def left_out(scan: dict[str, Any], region: str) -> dict[str, Any] | None:
    """A saved scan with private radio taken out, or None when it holds none: its private
    signals left out, and its spectrum flat (at the median of the rest) at each point whose
    stretch reaches private radio under ``region`` (``private_points``), so that no peak says
    where a walkie-talkie talked. ``spectrum`` is None when every point is private: nothing is
    left to show. The copy says so (``LEFT_OUT``)."""
    signals = scan.get("signals") or []
    kept = [s for s in signals if not (isinstance(s, dict) and _private(s.get("privacy")))]
    sp = scan.get("spectrum")
    spectrum: Any = sp
    if isinstance(sp, dict) and sp.get("db"):
        db = list(sp["db"])
        mask = private_points(
            float(sp["start_mhz"]) * 1e6, float(sp["stop_mhz"]) * 1e6, len(db), region
        )
        rest = [x for x, p in zip(db, mask, strict=True) if not p]
        if any(mask):
            if not rest:
                spectrum = None
            else:
                floor = round(float(statistics.median(rest)), 1)
                spectrum = {**sp, "db": [floor if p else x for x, p in zip(db, mask, strict=True)]}
    if len(kept) == len(signals) and spectrum is sp:
        return None
    return {**scan, "signals": kept, "spectrum": spectrum, LEFT_OUT: True}


def private_points(start_hz: float, stop_hz: float, n: int, region: str) -> list[bool]:
    """Of a spectrum's ``n`` points from ``start_hz`` to ``stop_hz`` (each the strongest of
    its slot, ``Sweep.downsampled``), those whose slot reaches private radio anywhere: a band
    of that class, or spectrum no band plan lists (``bandplan.privacy_of``)."""
    if n <= 0 or stop_hz <= start_hz:
        return [False] * max(n, 0)
    private = [
        (a, b)
        for a, b, band in bandplan.stretches(start_hz, stop_hz, region)
        if (band.privacy if band is not None else "private") == "private"
    ]
    return bandplan.slots_reached(private, start_hz, stop_hz, n)
