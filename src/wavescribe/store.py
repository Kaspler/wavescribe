# SPDX-License-Identifier: Apache-2.0
"""The store: every utterance with its transcript and translations, searchable, in one SQLite file.

WAL mode and one connection behind a lock. Writes are a few rows per utterance, so contention is
negligible. Searches, which may scan, read through a second, read-only connection. Text is kept
for a configurable age (about 1 KB per utterance). Speech audio goes to a bounded
``AudioArchive`` so a timestamp can be replayed; music and silence are never stored.
Alerts, their mentions (for highlighting) and their translated summaries live here too.

Search uses FTS5 with the trigram tokenizer, which matches substrings in any script (languages
written without spaces included), ignoring case and accents: "agua" finds "águas". Queries with a
word shorter than three characters fall back to a LIKE scan (in a phrase, only when all its words
are that short). ``wavescribe.search`` then keeps the hits where each word starts a word, unless
it was written ``*word``, and where each phrase has its words in order.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import glob
import json
import logging
import math
import os
import queue
import shutil
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from datetime import time as clock_time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from wavescribe.audio import SAMPLE_RATE
from wavescribe.clock import PruneClock
from wavescribe.config import Station
from wavescribe.log import event
from wavescribe.outside.source import place_fields
from wavescribe.pipeline import Result
from wavescribe.radio.achievements import Recorder
from wavescribe.search import lookups as search_lookups
from wavescribe.search import match as search_match
from wavescribe.search import parse as search_terms
from wavescribe.search import snippet as search_snippet
from wavescribe.search import spellings as search_spellings
from wavescribe.translate.checks import is_left_out, later_flag, left_out_flag, without_flag
from wavescribe.units import GB, MB

if TYPE_CHECKING:
    from wavescribe.alerts import Alert
    from wavescribe.radio.bandplan import Exports
    from wavescribe.radio.watch import Catch
    from wavescribe.rules import Hit

log = logging.getLogger(__name__)

# Free space on the data folder's disk above which what couldn't be kept for want of it is tried
# as kept again (``Store.cant_keep``): the next write that fails says so again at once.
FREE_AGAIN_BYTES = 100 * MB
CANT_KEEP = {
    "words": "Nothing new is kept: the disk is full. Free some space on this Mac, or keep less "
    "sound in Settings → Storage and privacy; keeping starts again by itself.",
    "sound": "The sound isn't kept: the disk is full (the words still are). Free some space on "
    "this Mac, or keep less sound in Settings → Storage and privacy; it starts again by "
    "itself.",
}
# The disk the store is on can't be reached: unplugged, or failing. SQLite's open files stay
# dead after it is plugged in again, so it takes a new start; a write that works clears it.
GONE_SAID = (
    "Nothing new is kept: the disk the data is on can't be reached; it may have been unplugged. "
    "Plug it back in, then stop and start again."
)


class DiskFull(sqlite3.OperationalError):
    """A write the store couldn't make because the disk is full. Said once, as it starts
    (``Store.cant_keep``), never at each write; what heard it goes on without keeping it."""


def disk_full(e: BaseException) -> bool:
    """Whether ``e`` says the disk is full: SQLite's own code, or the system's."""
    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return True
    if isinstance(e, sqlite3.OperationalError):
        code = getattr(e, "sqlite_errorcode", None)
        return code == sqlite3.SQLITE_FULL or "database or disk is full" in str(e)
    return False


class DiskGone(DiskFull):
    """A write the store couldn't make because its disk can't be reached (unplugged, or
    failing). Caught where ``DiskFull`` is, and said once the same way, in words of its own."""


def disk_gone(e: BaseException) -> bool:
    """Whether ``e`` says the disk can't be reached: SQLite's I/O error, or the system's."""
    if isinstance(e, OSError) and e.errno in (errno.EIO, errno.ENXIO, errno.ENODEV):
        return True
    if isinstance(e, sqlite3.OperationalError):
        code = getattr(e, "sqlite_errorcode", None)
        return (code is not None and code & 0xFF == sqlite3.SQLITE_IOERR) or (
            "disk i/o error" in str(e).lower()
        )
    return False


def _unless_full(fn: Callable[..., Any]) -> Callable[..., Any]:
    """A write that hears nothing back: on a full disk it is left out, already said once."""

    @functools.wraps(fn)
    def write(self: Store, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(self, *args, **kwargs)
        except DiskFull:
            return None

    return write


class NewerData(RuntimeError):
    """A store written by a newer Wavescribe than this one, which can't read it: names the
    version that wrote it (the one that last opened it, where it says so and isn't this one's
    own number), and what to do. In the Mac app, which has one data folder, that is installing
    that version; on the command line, another home too. A copy this version can read, which
    the newer one kept as it brought the store up to date (``copy_name``), is named."""

    def __init__(self, path: Path | str, by: str | None) -> None:
        from wavescribe import __version__
        from wavescribe.ready import mac_app

        if by == __version__:  # a build that carried this one's number: it can't be told apart
            by = None
        self.path, self.by = path, by
        newer = f"a newer Wavescribe, {by}," if by else "a newer Wavescribe,"
        that = f"Wavescribe {by} or newer" if by else "the newer Wavescribe that wrote it"
        copy = copy_name(Path(path), SCHEMA_VERSION)
        if mac_app():
            what = f"Wavescribe's data was written by {newer} and this one ({__version__})"
            then = f"Install {that} to carry on with it."
            where = f"in the data folder, as data/{copy.name}"
        else:
            what = f"The data in {path} was written by {newer} and this one ({__version__})"
            then = f"Use {that}, or start with another home (--home)."
            where = f"beside it, as {copy.name}"
        kept = (
            f" A copy as it was before that version brought it up to date is {where}."
            if copy.is_file()
            else ""
        )
        super().__init__(f"{what} can't read it. Nothing in it was changed. {then}{kept}")


def copy_name(path: Path, version: int) -> Path:
    """Where the store at schema ``version`` is copied before it is brought up to date:
    ``wavescribe.schema-17.db`` beside ``wavescribe.db``, which the version that used it then
    opens. One per schema: a later copy from the same schema takes its place."""
    return path.with_name(f"{path.stem}.schema-{version}{path.suffix}")


# A copy being written is written to all along; one untouched this long was left by a run that
# was killed while it copied (``_keep_copy``).
PART_STALE_S = 60.0


def _remove_left_parts(path: Path) -> None:
    """Remove the half copies runs killed while copying left beside the store, each as large
    as the store: every later start would add one. One written to lately is another run's,
    still copying, and stays."""
    pattern = f"{glob.escape(path.stem)}.schema-*{glob.escape(path.suffix)}.*.part*"
    for left in path.parent.glob(pattern):
        with contextlib.suppress(OSError):
            if time.time() - left.stat().st_mtime >= PART_STALE_S:
                left.unlink()
                event(log, "store_half_copy_removed", copy=left.name)


class NotCopied(RuntimeError):
    """A store that wasn't brought up to date, because the copy kept from before couldn't be
    made: left as it was, so the version that used it before still opens it."""

    def __init__(self, path: Path, version: int, cause: BaseException) -> None:
        from wavescribe.home import folder_problem

        self.path, self.version, self.code = path, version, folder_problem(path.parent, cause)
        if self.code == "full":
            why = "there isn't room on its disk for the copy kept from before"
            then = "Make room on that disk, then start again."
        elif self.code == "read_only":
            why = "the copy kept from before can't be written in its folder"
            then = "Make the folder writable, or start with another home (--home)."
        else:
            why = "the copy kept from before couldn't be made"
            then = (
                "Start again; if it says this again, start with another home (--home) and "
                "keep this folder as it is."
            )
        super().__init__(
            f"The data in {path} wasn't brought up to date for this version, as {why}. Nothing "
            f"in it was changed, so the version that used it before still opens it. {then}"
        )


def _remove_part(part: Path) -> None:
    """Remove a copy that wasn't finished, and the journal SQLite may have left beside it."""
    for left in (part, part.with_name(part.name + "-journal")):
        with contextlib.suppress(OSError):
            left.unlink()


def _keep_copy(db: sqlite3.Connection, path: Path, version: int) -> Path:
    """Copies the store, schema ``version``, beside it before it is brought up to date, so it
    can be given back to the version that used it: one consistent copy through SQLite's backup,
    with what the WAL holds, as a file of its own. It is written under a passing name and then
    put in place, so one that fails leaves no half file and no earlier copy replaced. Where it
    can't be made (no room for it: the store and its WAL, at most), ``NotCopied``."""
    copy = copy_name(path, version)
    part = copy.with_name(f"{copy.name}.{os.getpid()}.part")
    started = time.monotonic()
    try:
        need = sum(
            p.stat().st_size for p in (path, path.with_name(path.name + "-wal")) if p.exists()
        )
        try:
            free: int | None = shutil.disk_usage(path.parent).free
        except OSError:
            free = None  # not known: tried, and SQLite says if it runs out
        if free is not None and free < need:
            raise OSError(errno.ENOSPC, f"{need} bytes needed for the copy, {free} free")
        out = sqlite3.connect(part)
        try:
            db.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")  # one file, without a WAL beside it
        finally:
            out.close()
        os.replace(part, copy)
    except (OSError, sqlite3.Error) as e:
        _remove_part(part)
        event(
            log,
            "store_not_copied",
            logging.WARNING,
            from_version=version,
            copy=str(copy),
            error=str(e),
        )
        raise NotCopied(path, version, e) from e
    except BaseException:  # a stop (Quit, kill): its half copy goes with it
        _remove_part(part)
        raise
    event(
        log,
        "store_copied",
        from_version=version,
        copy=str(copy),
        bytes=copy.stat().st_size,
        ms=round((time.monotonic() - started) * 1000),
    )
    return copy


def _open(path: Path) -> sqlite3.Connection:
    """The store's connection, brought up to date: a folder it can't use, or an upgrade that
    fails, is said in a plain sentence (``home.FolderUnusable``, ``UpgradeFailed``) and the
    store is left as it was; one a newer version wrote is refused (``NewerData``). An older
    store is copied as it is before anything in it changes (``_keep_copy``); without the copy
    it isn't brought up to date (``NotCopied``)."""
    from wavescribe.home import FolderUnusable

    db: sqlite3.Connection | None = None
    version = 0
    try:
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")  # durable enough; much less disk I/O
        db.execute("PRAGMA foreign_keys = ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            by = _written_by(db)
            db.close()
            raise NewerData(path, by)
        _remove_left_parts(path)
        if 0 < version < SCHEMA_VERSION:
            try:
                _keep_copy(db, path, version)
            except NotCopied:
                db.close()
                raise
        # New tables, triggers and indexes (IF NOT EXISTS): a no-op once there, harmless to the
        # version that used the store before, which doesn't read them.
        db.executescript(_SCHEMA)
        if version < SCHEMA_VERSION:
            _upgrade(db, version)
        _note_written_by(db)
        return db
    except sqlite3.Error as e:
        if db is not None:
            with contextlib.suppress(sqlite3.Error):
                db.close()
        if isinstance(e, sqlite3.OperationalError) and (
            disk_full(e)
            or disk_gone(e)
            or not os.access(path.parent, os.W_OK)
            or "readonly" in str(e)
            or "unable to open" in str(e)
        ):
            raise FolderUnusable(path.parent, e) from e
        if not isinstance(e, sqlite3.OperationalError) and (
            "not a database" in str(e) or "malformed" in str(e)
        ):
            raise StoreDamaged(path) from e
        if 0 < version < SCHEMA_VERSION:
            raise UpgradeFailed(path, version, e) from e
        raise


def _upgrade(db: sqlite3.Connection, version: int) -> None:
    """From ``version`` to ``SCHEMA_VERSION`` in one transaction: all of it, or nothing (the
    store as it was, which the version that used it before still opens). Each step looks at
    the columns there are, so a store any earlier step left behind comes up to date too."""

    def columns(table: str) -> set[str]:
        return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}

    def add(table: str, column: str, kind: str) -> None:
        if column not in columns(table):
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    db.execute("BEGIN IMMEDIATE")
    try:
        add("transcripts", "flags", "TEXT NOT NULL DEFAULT ''")  # 1 -> 2: from the ASR checks
        # 3 -> 4: LLM rules (the deliveries table is new, so CREATE made it)
        add("alerts", "kind", "TEXT NOT NULL DEFAULT 'keyword'")
        add("alerts", "reason", "TEXT")
        add("segments", "privacy", "TEXT")  # 4 -> 5: each row's class, so its retention lasts
        add("alerts", "privacy", "TEXT")  # 5 -> 6: alerts carry their stations' classes too
        add("segments", "freq_hz", "INTEGER")  # 6 -> 7: the frequency, for a watch's many
        add("deliveries", "delivery", "TEXT")  # 7 -> 8: which delivery (outbox is new)
        add("deliveries", "after_restart", "INTEGER NOT NULL DEFAULT 0")
        add("alerts", "checked", "INTEGER")  # 8 -> 9: whether the LLM's check answered
        add("marks", "let_go", "INTEGER NOT NULL DEFAULT 0")  # 11 -> 12: marks let go at the cap
        add("alerts", "spans", "TEXT NOT NULL DEFAULT '[]'")  # 13 -> 14: what matched
        add("alerts", "exact_words", "INTEGER")
        add("marks", "ignored", "INTEGER NOT NULL DEFAULT 0")  # 15 -> 16: not to be told again
        add("alerts", "place", "TEXT")  # 16 -> 17: where the LLM that had a part answered
        add("marks", "sound", "TEXT")  # 17 -> 18: what a short listen heard, kept with it
        # Pruning by class looks rows up by (class, age). Broadcast is never pruned that way
        # and is most of the rows, so it stays out of the index. Schema 5 indexed every row
        # with a class, which was right while broadcast rows had none.
        db.execute("DROP INDEX IF EXISTS segments_privacy")
        db.execute(
            "CREATE INDEX IF NOT EXISTS segments_class ON segments (privacy, t_start) "
            f"WHERE {_PRUNED_BY_CLASS}"
        )
        for fts in ("transcripts_fts", "translations_fts"):
            # Remove deleted rows from the index in place (a setting the index keeps). By
            # default FTS5 writes tombstones and reclaims space only at a later merge, so
            # pruning wouldn't shrink anything.
            db.execute(f"INSERT INTO {fts} ({fts}, rank) VALUES ('secure-delete', 1)")
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    if version:
        event(log, "store_upgraded", from_version=version, to_version=SCHEMA_VERSION)


def _note_written_by(db: sqlite3.Connection) -> None:
    """Note this version as the last to open the store, so an older one can say which to use.
    On a full disk it isn't noted: the store still opens, and the first write says so."""
    from wavescribe import __version__

    if _written_by(db) == __version__:
        return
    try:
        db.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('written_by', ?)", (__version__,)
        )
    except sqlite3.OperationalError as e:
        if not disk_full(e):
            raise


class StoreDamaged(RuntimeError):
    """A store file SQLite can't read as a database: damaged. Left as it is."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(
            f"The data in {path} can't be read: the file is damaged. Nothing in it was changed. "
            "Start with another home (--home), or move that file elsewhere to start afresh here."
        )


class UpgradeFailed(RuntimeError):
    """A store that couldn't be brought up to date for this version, for a reason other than
    its folder: the upgrade was undone, so the version that used it before still opens it."""

    def __init__(self, path: Path, version: int, cause: BaseException) -> None:
        self.path, self.version = path, version
        super().__init__(
            f"The data in {path} couldn't be brought up to date for this version. Nothing in "
            "it was changed, so the version that used it before still opens it. Start again; "
            "if it says this again, start with another home (--home) and keep this folder as "
            "it is."
        )


def _written_by(db: sqlite3.Connection) -> str | None:
    """The version of Wavescribe that last opened this store, or None (one from before it was
    noted)."""
    try:
        row = db.execute("SELECT value FROM meta WHERE key = 'written_by'").fetchone()
    except sqlite3.DatabaseError:
        return None
    return str(row[0]) if row and row[0] else None


SCHEMA_VERSION = 18  # 2: transcripts.flags; 3: alerts; 4: deliveries, alerts.kind/reason;
# 5: segments.privacy; 6: the class on every row, alerts.privacy; 7: catches, segments.freq_hz;
# 8: outbox, deliveries.delivery and after_restart; 9: alerts.checked; 10: achievements;
# 11: marks; 12: marks.let_go; 13: digests; 14: radio_events; 15: alerts.spans and exact_words;
# 16: marks.ignored; 17: alerts.place; 18: marks.sound
# Beside the schema, in ``meta``: the version of Wavescribe that last opened the store
# (``written_by``), so an older one that can't read it can say which to use (``NewerData``).
# Snippet markers around matches; the page turns them into <mark>.
HIT_START, HIT_END = "\x02", "\x03"


@dataclass(frozen=True)
class KeptStation:
    """A station as the store keeps it (``Store.stations``), read as ``events.station_ref``
    reads a configured one."""

    id: str
    name: str
    language: str
    privacy: str | None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY,
    station_id TEXT NOT NULL,
    t_start REAL NOT NULL,              -- epoch seconds
    t_end REAL NOT NULL,
    kind TEXT NOT NULL DEFAULT 'speech',
    audio_path TEXT,                    -- relative to the audio archive; NULL once pruned
    audio_bytes INTEGER NOT NULL DEFAULT 0,
    privacy TEXT,                       -- the station's privacy class when this was heard;
                                        -- NULL in rows from before every row carried it
    freq_hz INTEGER                     -- where it was heard, for radio; NULL otherwise
);
CREATE INDEX IF NOT EXISTS segments_station_time ON segments (station_id, t_start);
CREATE INDEX IF NOT EXISTS segments_audio ON segments (t_start) WHERE audio_path IS NOT NULL;
CREATE TABLE IF NOT EXISTS transcripts (
    segment_id INTEGER PRIMARY KEY REFERENCES segments (id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    confidence REAL,
    latency_ms REAL,
    flags TEXT NOT NULL DEFAULT ''      -- comma-separated ASR check flags, e.g. 'lang:es'
);
CREATE TABLE IF NOT EXISTS translations (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES segments (id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    latency_ms REAL,
    UNIQUE (segment_id, lang)
);
-- Alerts: one row per rule firing, with repeats inside the cooldown folded in as mentions.
-- The quote keeps the source text after its transcript is pruned; alerts are small and rare
-- (at most one per rule per cooldown), so they are kept.
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL,             -- highest severity among its mentions
    first_at REAL NOT NULL,
    last_at REAL NOT NULL,
    stations TEXT NOT NULL,             -- comma-separated station ids, first heard first
    language TEXT NOT NULL,             -- of the quote
    quote TEXT NOT NULL,                -- source-language text of the first mention
    terms TEXT NOT NULL,                -- JSON list of the pack terms that matched
    mentions INTEGER NOT NULL DEFAULT 1,
    segment_id INTEGER REFERENCES segments (id) ON DELETE SET NULL,  -- first mention
    status TEXT NOT NULL DEFAULT 'pending',  -- pending|delivered|partial|failed|logged|covered
                                        -- |muted (kept, not announced: its rule was muted)
    delivered_at REAL,                  -- set only once an action confirmed delivery
    delivered_severity TEXT,
    actions TEXT NOT NULL DEFAULT '{}', -- JSON: action -> "ok" or the failure
    kind TEXT NOT NULL DEFAULT 'keyword',  -- keyword|llm
    reason TEXT,                        -- the LLM's reason (LLM rules, verified keyword hits)
    privacy TEXT,                       -- comma-separated classes its stations had when they
                                        -- were heard; NULL in rows from before it was kept
    checked INTEGER,                    -- a rule with verify: 1 the LLM confirmed the match,
                                        -- 0 it was raised without its answer; NULL otherwise
    spans TEXT NOT NULL DEFAULT '[]',   -- JSON [[start, end], ...]: what matched, in the quote
    place TEXT,                         -- where the LLM that made or checked it answered:
                                        -- built_in|this_mac|own_computer|online; NULL none
    exact_words INTEGER                 -- a rule in words: 1 the spans are the LLM's exact
                                        -- words, 0 it gave none that are in the line
);
CREATE INDEX IF NOT EXISTS alerts_last ON alerts (last_at);
CREATE TABLE IF NOT EXISTS alert_mentions (
    alert_id INTEGER NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    segment_id INTEGER NOT NULL REFERENCES segments (id) ON DELETE CASCADE,
    severity TEXT NOT NULL,
    terms TEXT NOT NULL,                -- JSON list
    spans TEXT NOT NULL,                -- JSON [[start, end], ...] character offsets in the text
    PRIMARY KEY (alert_id, segment_id)
);
CREATE INDEX IF NOT EXISTS alert_mentions_segment ON alert_mentions (segment_id);
-- What webhooks and feed pushes sent, kept so "did it go out?" survives a restart. Small:
-- one row per request; the newest 10,000 are kept.
CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY,
    output_id TEXT NOT NULL,
    event TEXT NOT NULL,                -- alert|utterance|batch|test
    ref TEXT,                           -- alert id or segment ids
    t REAL NOT NULL,
    ok INTEGER NOT NULL,
    status INTEGER,                     -- HTTP status, if a response came back
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 1,
    ms REAL,
    delivery TEXT,                      -- an alert's delivery id (X-Wavescribe-Delivery)
    after_restart INTEGER NOT NULL DEFAULT 0  -- the alert had waited through a restart
);
CREATE INDEX IF NOT EXISTS deliveries_t ON deliveries (t);
-- Alerts on their way to an output that haven't got there yet (outputs.py), so that a restart
-- doesn't lose them. A row is written before the first try and deleted when the other end has
-- the alert or refuses it for good, when the alert is too old to send, or when its output is
-- removed. Bounded per output (outputs.QUEUE_MAX rows) and by age (alert_max_age_hours).
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY,
    output_id TEXT NOT NULL,
    delivery_id TEXT NOT NULL UNIQUE,   -- what the other end tells a repeat by
    event TEXT NOT NULL,                -- JSON: the alert event as it is sent
    raised_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_at REAL NOT NULL DEFAULT 0,    -- not tried before this
    privacy TEXT,                       -- comma-separated classes of the radio its words were
                                        -- heard on; NULL when the event carries no words
    first_at REAL                       -- the alert's first mention: what retention counts from
);
CREATE TABLE IF NOT EXISTS alert_summaries (
    alert_id INTEGER NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    PRIMARY KEY (alert_id, lang)
);
-- What watches caught (radio/watch.py): one row per transmission, words or none. Its words are
-- the segments of the same station and frequency over the same moments.
CREATE TABLE IF NOT EXISTS catches (
    id INTEGER PRIMARY KEY,
    station_id TEXT NOT NULL,
    freq_hz INTEGER NOT NULL,
    t_start REAL NOT NULL,              -- the transmission's first moment above the noise
    t_end REAL NOT NULL,
    mode TEXT NOT NULL,
    band TEXT,
    label TEXT NOT NULL DEFAULT '',
    snr_db REAL,
    peak_db REAL,
    voice INTEGER,                      -- 1 someone spoke, 0 nobody did, NULL not checked
    reason TEXT,                        -- 'carrier': on for minutes; 'overload': too close
    privacy TEXT NOT NULL               -- the watch's class, which decides how long it stays
);
CREATE INDEX IF NOT EXISTS catches_time ON catches (t_start);
CREATE INDEX IF NOT EXISTS catches_freq ON catches (freq_hz, t_start);
-- Achievements (radio/achievements.py): which were reached and when, nothing else. Written
-- once each, by the engine only; no retention prunes them.
CREATE TABLE IF NOT EXISTS achievements (
    id TEXT PRIMARY KEY,
    reached_at REAL NOT NULL
);
-- Marks (radio/marks.py): places where a receiver's detector saw something, never audio or
-- words. Written whole now and then (radio/marking.py), with only the marks whose class keeps
-- text, for as long as it keeps it: private and digital radio stay out by default.
CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY,
    freq_hz INTEGER NOT NULL,
    kind TEXT NOT NULL,                 -- 'wide', 'narrow' or 'am'
    width_hz REAL NOT NULL,
    privacy TEXT NOT NULL,
    band TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    first_snr_db REAL NOT NULL,
    seen_looks INTEGER NOT NULL DEFAULT 0,
    missed_looks INTEGER NOT NULL DEFAULT 0,
    first_look REAL,
    last_look REAL,
    steady INTEGER NOT NULL DEFAULT 0,
    ghost INTEGER NOT NULL DEFAULT 0,
    last_active REAL,
    dismissed INTEGER NOT NULL DEFAULT 0,
    looks_like TEXT,
    name TEXT,
    let_go INTEGER NOT NULL DEFAULT 0,  -- a mark let go at the cap: its place, nothing more
    ignored INTEGER NOT NULL DEFAULT 0, -- the person asked not to be told it is new
    sound TEXT                          -- what a short listen heard: speech, music, speech:<lang>
);
-- What happened on the radio over time (radio/history.py): spans of one kind at one place,
-- never words. Written only for classes that keep text, as long as they keep it
-- (``prune_history``): private radio stays out by default, digital services always.
CREATE TABLE IF NOT EXISTS radio_events (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- writing|seen|said|overload|unplugged|busy|stalled|failed
    t_start REAL NOT NULL,
    t_end REAL NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,   -- transmissions or finds in the span
    freq_hz INTEGER,
    band TEXT,
    privacy TEXT,                       -- NULL: a receiver's own event, which has no class
    receiver TEXT,
    station_id TEXT,
    how TEXT,                           -- seen, said: wide|narrow|am; writing: text|listen
    lo_hz INTEGER,                      -- overload: the receiver's window then
    hi_hz INTEGER,
    level REAL                          -- overload: the worst share of samples clipped
);
CREATE INDEX IF NOT EXISTS radio_events_end ON radio_events (t_end);
-- Summaries made (digest/), asked for or on a schedule: what each said, for the list of past
-- ones. Kept as long as the text they were made from (``prune_digests``), the newest
-- DIGESTS_KEPT at most. AUTOINCREMENT, so that an id a page keeps never names another one.
CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,           -- the id its answer carried
    made_at REAL NOT NULL,
    scheduled INTEGER NOT NULL,         -- 1 on a schedule, 0 asked for
    kind TEXT NOT NULL,                 -- digest|now
    since REAL NOT NULL,                -- the window it covers
    until REAL NOT NULL,
    stations TEXT NOT NULL,             -- comma-separated: the stations it is about
    names TEXT NOT NULL,                -- JSON: their names then
    language TEXT NOT NULL,             -- the reader's
    outcome TEXT NOT NULL,              -- points|nothing_said|not_read|nothing_stood_out|unsourced
    text TEXT NOT NULL,
    notice TEXT,
    counts TEXT NOT NULL,               -- JSON, as the answer's
    details TEXT NOT NULL,              -- JSON: the rest of the answer (points, sources, alerts…)
    heard_on TEXT NOT NULL,             -- comma-separated: every station whose name or words it
                                        -- carries, its alerts' included
    privacy TEXT                        -- comma-separated classes those words were heard under;
                                        -- NULL when none was recorded
);
CREATE VIRTUAL TABLE IF NOT EXISTS transcripts_fts USING fts5 (
    text, content='transcripts', content_rowid='segment_id',
    tokenize='trigram remove_diacritics 1'
);
CREATE VIRTUAL TABLE IF NOT EXISTS translations_fts USING fts5 (
    text, content='translations', content_rowid='id', tokenize='trigram remove_diacritics 1'
);
CREATE TRIGGER IF NOT EXISTS transcripts_ai AFTER INSERT ON transcripts BEGIN
    INSERT INTO transcripts_fts (rowid, text) VALUES (new.segment_id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS transcripts_ad AFTER DELETE ON transcripts BEGIN
    INSERT INTO transcripts_fts (transcripts_fts, rowid, text)
        VALUES ('delete', old.segment_id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS transcripts_au AFTER UPDATE ON transcripts BEGIN
    INSERT INTO transcripts_fts (transcripts_fts, rowid, text)
        VALUES ('delete', old.segment_id, old.text);
    INSERT INTO transcripts_fts (rowid, text) VALUES (new.segment_id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS translations_ai AFTER INSERT ON translations BEGIN
    INSERT INTO translations_fts (rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS translations_ad AFTER DELETE ON translations BEGIN
    INSERT INTO translations_fts (translations_fts, rowid, text)
        VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS translations_au AFTER UPDATE ON translations BEGIN
    INSERT INTO translations_fts (translations_fts, rowid, text)
        VALUES ('delete', old.id, old.text);
    INSERT INTO translations_fts (rowid, text) VALUES (new.id, new.text);
END;
"""


class Store:
    def __init__(
        self,
        path: Path,
        *,
        archive: AudioArchive | None = None,
        audio_dir: Path | None = None,
        max_text_age_days: float | None = None,
        prune_text_every_s: float = 600.0,
    ) -> None:
        """Open (or create) the store.

        ``max_text_age_days`` deletes older utterances. Speech can't arrive faster than real time,
        so an age limit is also a size limit: text costs about 5.5 bytes per character with its
        search index, and four talk stations with one translation add roughly 11-14 GB a year.
        (A byte cap was tried first, but FTS5 frees index pages only as it merges segments, so the
        database size lags behind deletions and a size-driven loop over-deletes.)

        ``audio_dir`` is where earlier runs archived audio, for a run that has no ``archive`` of
        its own: the files still go when their utterances do.
        """
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            from wavescribe.home import FolderUnusable

            raise FolderUnusable(path.parent, e) from e
        self.path = path
        self.archive = archive
        # The start option that left it with no audio archive ("--audio-days never"), if one did:
        # then recording can't be switched on until Wavescribe starts without it.
        self.audio_off: str | None = None
        # What can't be kept now for want of space (words, sound) -> since when (wall clock).
        self._cant: dict[str, float] = {}
        self._gone = False  # what can't be kept is for a disk that can't be reached, not full
        self._cant_lock = threading.Lock()
        if archive is not None:
            archive.on_full = lambda: self._cannot("sound")
        self._audio_dir = audio_dir
        self.max_text_age_s = None if max_text_age_days is None else max_text_age_days * 86400
        self._prune_text_every_s = prune_text_every_s
        self._next_text_prune = 0.0
        # What every prune counts age by: the wall clock, but not a step forward (clock.py).
        self.prune_now = PruneClock()
        self._pruner: threading.Thread | None = None
        # What is kept beside the store under the same rules (the heard list's private finds),
        # pruned whenever the store prunes: on its schedule, and soon after a rule changes.
        self.pruners: list[Callable[[], object]] = []
        self._wake_pruner = threading.Event()
        self._closing = threading.Event()
        self._lock = threading.RLock()
        self._db = _open(Path(path))
        # Searches read through a connection of their own. In WAL mode it reads while the main
        # one writes, so a slow scan (a word too short for the index, a wide time range) holds
        # up other searches, never the utterance that is being stored.
        self._read_lock = threading.Lock()
        self._reader = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
            isolation_level=None,
        )
        self._reader.row_factory = sqlite3.Row
        # Noted as lines and translations are stored here, and as names are read.
        self.achievements = Recorder(self._reach_achievement, self.achievements_reached())

    def close(self) -> None:
        self._closing.set()
        self._wake_pruner.set()
        if self._pruner is not None:
            self._pruner.join(timeout=10)
        if self.archive is not None:
            self.archive.close()
        with self._read_lock:
            self._reader.close()
        with self._lock:
            self._db.close()

    def set_retention(
        self,
        *,
        audio_days: float | None = None,
        audio_max_gb: float | None = None,
        text_days: float | None = None,
    ) -> None:
        """Change how long things are kept, from the next prune on: at once under
        ``keep_pruned``, else at the next write. ``audio_days`` 0 stops recording (what is kept
        still ages out); ``text_days`` 0 keeps text with no age limit. People and programs say
        "never" and "keep" for those (retention.py)."""
        if text_days is not None:
            self.max_text_age_s = text_days * 86400 if text_days > 0 else None
        if self.archive is not None:
            if audio_days is not None:
                self.archive.enabled = audio_days > 0
                if audio_days > 0:
                    self.archive.max_age_s = audio_days * 86400
            if audio_max_gb is not None and audio_max_gb > 0:
                self.archive.max_bytes = int(audio_max_gb * GB)
        self.prune_soon()

    def prune_soon(self) -> None:
        """Prune at the next chance (at once under ``keep_pruned``): what is kept just changed,
        here or in a class of radio's policy."""
        if self.archive is not None:
            self.archive.prune_soon()
        self._next_text_prune = 0.0
        self._wake_pruner.set()

    def keep_pruned(self, check_every_s: float = 60.0) -> None:
        """Prune now, and from now on in the background as well as on writes.

        Without it nothing ages out while nothing is written: overnight on a quiet channel,
        with every station stopped, or after recording was switched off. Call it once what is
        kept has been decided (``set_retention``, the radio policies): a prune before that
        would apply the defaults.
        """
        if self._pruner is None:
            self._pruner = threading.Thread(
                target=self._prune_loop, args=(check_every_s,), daemon=True, name="store-prune"
            )
            self._pruner.start()

    def _prune_loop(self, check_every_s: float) -> None:
        while not self._closing.is_set():
            try:
                self._prune_due()
            except Exception:
                if self._closing.is_set():
                    return  # the database was closed while a prune was running
                log.exception("pruning the store failed")
            self._wake_pruner.wait(check_every_s)
            self._wake_pruner.clear()

    def adopt_classes(self, stations: Iterable[Station]) -> None:
        """Give what was stored without a privacy class the class its station has now, when
        that isn't broadcast.

        Schema 5 wrote the class on a row only while the class kept text for a number of days,
        and never on an alert. Such rows say nothing of what they were heard under, so the
        stricter reading is taken where there is one: text kept while a class was set to "keep"
        is reached by a shorter retention later, and doesn't leave the machine. This can't be
        right every time. Rows of a station that has since been deleted, or moved to a
        broadcast frequency, stay unclassified: they are kept like broadcast text, and those of
        the moved station can be read from other machines. And unclassified rows that an id
        stored as a broadcast station, before it moved to another class, take that class.
        """
        from wavescribe.radio.bandplan import class_of

        classes = {s.id: class_of(s) for s in stations}
        with self._tx() as db:
            for station_id, privacy in classes.items():
                if privacy != "broadcast":
                    db.execute(
                        "UPDATE segments SET privacy = ? WHERE station_id = ? AND privacy IS NULL",
                        (privacy, station_id),
                    )
            unclassed = db.execute("SELECT id, stations FROM alerts WHERE privacy IS NULL")
            for alert_id, heard_on in unclassed.fetchall():
                known = sorted({classes[s] for s in heard_on.split(",") if s in classes})
                if known not in ([], ["broadcast"]):
                    db.execute(
                        "UPDATE alerts SET privacy = ? WHERE id = ?", (",".join(known), alert_id)
                    )

    def retention(self) -> dict[str, float | bool | None]:
        a = self.archive
        return {
            "recording": bool(a and a.enabled),
            "audio_days": round(a.max_age_s / 86400, 2) if a else None,
            "audio_max_gb": round(a.max_bytes / GB, 2) if a else None,
            "text_days": round(self.max_text_age_s / 86400, 2) if self.max_text_age_s else 0,
        }

    def stats(self) -> dict[str, Any]:
        """Sizes for the status panel: the database (with its WAL) and the audio archive."""
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*), MIN(t_start), COALESCE(SUM(audio_bytes), 0), "
                "COUNT(audio_path) FROM segments"
            ).fetchone()
        db_bytes = sum(
            p.stat().st_size
            for p in (self.path, self.path.with_name(self.path.name + "-wal"))
            if p.exists()
        )
        return {
            "utterances": row[0],
            "oldest": row[1],
            "db_bytes": db_bytes,
            "audio_bytes": row[2],
            "audio_files": row[3],
            "audio_skipped": self.archive.skipped if self.archive else 0,
        }

    def add_delivery(
        self,
        output_id: str,
        event: str,
        ref: str | None,
        ok: bool,
        status: int | None,
        error: str | None,
        attempts: int,
        ms: float | None,
        *,
        delivery: str | None = None,
        after_restart: bool = False,
    ) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO deliveries (output_id, event, ref, t, ok, status, error, attempts, "
                "ms, delivery, after_restart) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    output_id,
                    event,
                    ref,
                    time.time(),
                    int(ok),
                    status,
                    error,
                    attempts,
                    ms,
                    delivery,
                    int(after_restart),
                ),
            )
            # Bounded even when text is kept forever: the newest 10,000 requests are plenty.
            db.execute(
                "DELETE FROM deliveries WHERE id <= (SELECT MAX(id) FROM deliveries) - 10000"
            )

    def deliveries(self, output_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM deliveries", []
        if output_id:
            sql, args = sql + " WHERE output_id = ?", [output_id]
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY id DESC LIMIT ?", [*args, limit]).fetchall()
        return [
            {**dict(r), "ok": bool(r["ok"]), "after_restart": bool(r["after_restart"])}
            for r in rows
        ]

    # -- the outbox: alerts on their way to an output ----------------------------------------

    def outbox_add(
        self,
        output_id: str,
        delivery_id: str,
        event: str,
        raised_at: float,
        *,
        privacy: Iterable[str] | None = None,
        first_at: float | None = None,
    ) -> None:
        """Keep an alert delivery until it is over: ``event`` is the JSON that is sent.
        ``privacy`` names the classes of radio its words were heard on (None: it carries no
        words) and ``first_at`` the alert's first mention: the row goes when the store stops
        keeping such words (``prune_outbox``). Adding a delivery that is already there
        replaces what it carries and keeps its tries."""
        classes = None if privacy is None else ",".join(sorted(privacy))
        with self._tx() as db:
            db.execute(
                "INSERT INTO outbox (output_id, delivery_id, event, raised_at, privacy, first_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (delivery_id) DO UPDATE SET "
                "event = excluded.event, privacy = excluded.privacy",
                (output_id, delivery_id, event, raised_at, classes, first_at),
            )

    def outbox(self) -> list[dict[str, Any]]:
        """Every delivery that is waiting, oldest first; ``privacy`` as a list, or None."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM outbox ORDER BY id").fetchall()
        return [
            {
                **dict(r),
                "privacy": None
                if r["privacy"] is None
                else [c for c in r["privacy"].split(",") if c],
            }
            for r in rows
        ]

    def outbox_tried(self, delivery_id: str, attempts: int, next_at: float) -> None:
        """A delivery didn't get there: how often it was tried so far, and when it goes again."""
        with self._tx() as db:
            db.execute(
                "UPDATE outbox SET attempts = ?, next_at = ? WHERE delivery_id = ?",
                (attempts, next_at, delivery_id),
            )

    def outbox_remove(self, delivery_ids: Iterable[str]) -> None:
        """These deliveries are over: delivered, refused for good, too old or given up."""
        with self._tx() as db:
            db.executemany("DELETE FROM outbox WHERE delivery_id = ?", [(d,) for d in delivery_ids])

    def prune_outbox(self) -> int:
        """Take waiting deliveries off the disk once the store would no longer keep the words
        they carry: older than the text retention, or, for words heard on radio whose class
        keeps text for days or not at all, past that class's age (counted from the alert's
        first mention, as for the alert's own words). The output still has them in memory and
        goes on trying until its own age limit. Returns how many rows went."""
        from wavescribe.radio.bandplan import POLICIES

        now, gone = self.prune_now(), 0
        with self._tx() as db:
            if self.max_text_age_s is not None:
                gone += db.execute(
                    "DELETE FROM outbox WHERE privacy IS NOT NULL AND raised_at < ?",
                    (now - self.max_text_age_s,),
                ).rowcount
            for privacy, policy in POLICIES.items():
                if policy.text_days is not None:
                    gone += db.execute(
                        "DELETE FROM outbox WHERE instr(',' || privacy || ',', ?) > 0 "
                        "AND COALESCE(first_at, raised_at) < ?",
                        (f",{privacy},", now - policy.text_days * 86400),
                    ).rowcount
        if gone:
            event(log, "outbox_pruned", rows=gone)
        return gone

    def after(
        self,
        segment_id: int,
        *,
        station_ids: list[str] | None = None,
        until: float | None = None,
        limit: int = 500,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Utterances stored after ``segment_id`` (oldest first): what a feed client missed."""
        sql = "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id WHERE s.id > ?"
        args: list[Any] = [segment_id]
        if station_ids:
            sql += f" AND s.station_id IN ({','.join('?' * len(station_ids))})"
            args += station_ids
        if until is not None:
            sql += " AND s.t_start < ?"
            args.append(until)
        leaving, leaving_args = _exports_sql(exports)
        sql += leaving
        args += leaving_args
        with self._lock:
            ids = [r[0] for r in self._db.execute(sql + " ORDER BY s.id LIMIT ?", [*args, limit])]
            return self._payloads(ids)

    def between(
        self,
        since: float,
        until: float,
        *,
        station_ids: list[str] | None = None,
        limit: int = 10000,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Utterances that started in [since, until], in the order they were stored (exports).

        By segment id, not start time, so a page cut at ``limit`` holds every utterance up to
        its last id, and ``after(that id)`` goes on with none skipped: a station a few seconds
        behind the others stores an utterance after later-starting ones of other stations."""
        where, args = _window_sql(station_ids, since, until, exports)
        with self._lock:
            ids = [
                r[0]
                for r in self._db.execute(
                    "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                    f"WHERE 1 = 1{where} ORDER BY s.id LIMIT ?",
                    [*args, limit],
                )
            ]
            return self._payloads(ids)

    def last_id(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COALESCE(MAX(id), 0) FROM segments").fetchone()[0])

    def context(
        self,
        segment_id: int,
        *,
        before: int = 2,
        after: int = 1,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """An utterance with its neighbours on the same station (for webhook payloads)."""
        leaving, leaving_args = _exports_sql(exports)
        with self._lock:
            row = self._db.execute(
                "SELECT station_id FROM segments WHERE id = ?", (segment_id,)
            ).fetchone()
            if row is None:
                return []
            prev = self._db.execute(
                "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                f"WHERE s.station_id = ? AND s.id < ?{leaving} ORDER BY s.id DESC LIMIT ?",
                (row[0], segment_id, *leaving_args, before),
            ).fetchall()
            nxt = self._db.execute(
                "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                f"WHERE s.station_id = ? AND s.id >= ?{leaving} ORDER BY s.id LIMIT ?",
                (row[0], segment_id, *leaving_args, after + 1),
            ).fetchall()
            return self._payloads([r[0] for r in reversed(prev)] + [r[0] for r in nxt])

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN")
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException as e:
                # A COMMIT that fails (a full disk, a deferred constraint) leaves the transaction
                # open, and every later BEGIN would fail inside it. Some errors end it themselves.
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                if disk_full(e):
                    self._cannot("words")
                    raise DiskFull(str(e)) from e
                if disk_gone(e):
                    self._cannot("words", gone=True)
                    raise DiskGone(str(e)) from e
                raise
        if self._cant:  # it wrote: there is room again
            self._can_again("words")

    # -- a full disk, or one that can't be reached ---------------------------------------------

    def cant_keep(self) -> dict[str, Any] | None:
        """What can't be kept now because the disk is full, or can't be reached (``GONE_SAID``):
        ``what`` (``words``, which means nothing new is kept, or ``sound`` alone), ``since``
        (epoch seconds) and ``said``, the sentence the page's header, Health and the API give,
        with what to do; None while everything is kept. Space freed by hand is noticed here
        (not for a disk that can't be reached), so it's said no longer than it lasts; the next
        write that fails says it again."""
        with self._cant_lock:
            if not self._cant:
                return None
            if self._gone:  # no free space brings it back: only a write that works
                return {"what": "words", "since": self._cant["words"], "said": GONE_SAID}
        if self._free() >= FREE_AGAIN_BYTES:
            for what in ("words", "sound"):
                self._can_again(what)
            return None
        with self._cant_lock:
            if not self._cant:
                return None
            what = "words" if "words" in self._cant else "sound"
            return {"what": what, "since": min(self._cant.values()), "said": CANT_KEEP[what]}

    def _free(self) -> int:
        try:
            return shutil.disk_usage(self.path.parent).free
        except OSError:
            return 0

    def _cannot(self, what: str, *, gone: bool = False) -> None:
        with self._cant_lock:
            if what in self._cant and self._gone >= gone:
                return
            self._cant.setdefault(what, time.time())
            self._gone = self._gone or gone
        said = GONE_SAID if gone else CANT_KEEP[what]
        event(
            log,
            "cant_keep",
            level=logging.WARNING,
            what=what,
            free_mb=round(self._free() / MB),
            said=said,
        )
        if self.archive is not None:  # what it prunes next may give the room back
            self.archive.prune_soon()

    def _can_again(self, what: str) -> None:
        with self._cant_lock:
            since = self._cant.pop(what, None)
            if what == "words":
                self._gone = False
        if since is not None:
            event(log, "keeping_again", what=what, after_s=round(time.time() - since))

    # -- writes -----------------------------------------------------------------------------

    def add_station(self, station: Station) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO stations (id, name, language) VALUES (?, ?, ?) ON CONFLICT (id) "
                "DO UPDATE SET name = excluded.name, language = excluded.language",
                (station.id, station.name, station.language),
            )

    def stations(self) -> dict[str, KeptStation]:
        """The stations as Wavescribe last started them here (``add_station``), each with the
        class its newest stored line was heard under (None before rows carried one, or with
        nothing stored): what names a station when no stations file has it."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, name, language, (SELECT s.privacy FROM segments s "
                "WHERE s.station_id = stations.id ORDER BY s.t_start DESC LIMIT 1) AS privacy "
                "FROM stations"
            ).fetchall()
        return {r["id"]: KeptStation(r["id"], r["name"], r["language"], r["privacy"]) for r in rows}

    def marks(self) -> list[dict[str, Any]]:
        """The marks kept here (radio/marking.py reads them back), by id."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM marks ORDER BY id")]

    def save_marks(self, rows: list[dict[str, Any]]) -> None:
        """Keep exactly ``rows`` (``Marks.rows``): a mark not among them any more is gone. A
        class kept nowhere as things are now has the last word (``_prune_marks``), so rows
        chosen just before it was set to "never" don't outlive the change."""
        with self._tx() as db:
            db.execute("DELETE FROM marks")
            if rows:
                cols = list(rows[0])
                db.executemany(
                    f"INSERT INTO marks ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [tuple(r[c] for c in cols) for r in rows],
                )
            self._prune_marks(db, None)

    def prune_marks(self) -> int:
        """Marks past their class's text retention, or the store's own where the class keeps
        text like a station's: those of a class kept nowhere (private and digital radio, by
        default) all go, also those an earlier version or an earlier setting wrote."""
        with self._tx() as db:
            deleted = self._prune_marks(db, self.prune_now())
        if deleted:
            event(log, "marks_pruned", marks=deleted)
        return deleted

    def _prune_marks(self, db: sqlite3.Connection, now: float | None) -> int:
        """``prune_marks`` in ``db``'s transaction; with no ``now``, only the classes kept
        nowhere."""
        from wavescribe.radio.bandplan import POLICIES, where_days

        deleted = 0
        for privacy in POLICIES:
            days = where_days(privacy)
            if days is None:  # like a station's text
                if self.max_text_age_s is None:
                    continue
                days = self.max_text_age_s / 86400
            if days == 0:
                cur = db.execute("DELETE FROM marks WHERE privacy = ?", (privacy,))
            elif now is None:
                continue
            else:
                cur = db.execute(
                    "DELETE FROM marks WHERE privacy = ? AND last_seen < ?",
                    (privacy, now - days * 86400),
                )
            deleted += cur.rowcount
        if POLICIES["private"].text_days == 0:  # a class this version doesn't know is private
            known = ",".join("?" * len(POLICIES))
            deleted += db.execute(
                f"DELETE FROM marks WHERE privacy NOT IN ({known})", tuple(POLICIES)
            ).rowcount
        return deleted

    def achievements_reached(self) -> dict[str, float]:
        """Each achievement reached here, with when (radio/achievements.py)."""
        with self._lock:
            rows = self._db.execute("SELECT id, reached_at FROM achievements").fetchall()
        return {r["id"]: r["reached_at"] for r in rows}

    def _reach_achievement(self, achievement_id: str, at: float) -> bool:
        """Keep an achievement as reached at ``at``, unless it was already; whether it was new.
        Only ``self.achievements`` calls it, from the engine's own events."""
        with self._tx() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO achievements (id, reached_at) VALUES (?, ?)",
                (achievement_id, at),
            )
            return cur.rowcount == 1

    @_unless_full
    def add_transcript(self, result: Result, *, prune: bool = True) -> int | None:
        """Store an utterance and its source-language text; sets ``result.segment_id``.

        Utterances the ASR heard nothing in are not stored. Pipeline observer: call it before any
        observer that needs the segment id (the web view does). ``prune=False`` leaves what is due
        to ``prune_due``, for a caller that holds a lock of its own around this write.
        """
        u, t = result.utterance, result.transcript
        if not t.text:
            return None
        from wavescribe.radio.bandplan import class_of, policy_of, words_days

        policy = policy_of(result.station)
        if policy is not None and words_days(class_of(result.station)) == 0:
            if prune:
                self._prune_due()
            return None  # live only: shown on the page as it's heard, never written down
        with self._tx() as db:
            # The class goes on every row. How long the words are kept and whether they may
            # leave the machine is decided by the class they were heard under, whatever the
            # station's id means after a restart, a retune or its deletion.
            cur = db.execute(
                "INSERT INTO segments (station_id, t_start, t_end, privacy, freq_hz) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    result.station.id,
                    u.t_start,
                    u.t_start + u.duration,
                    class_of(result.station),
                    result.freq_hz,
                ),
            )
            segment_id = int(cur.lastrowid or 0)
            db.execute(
                "INSERT INTO transcripts "
                "(segment_id, lang, text, model, confidence, latency_ms, flags) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    segment_id,
                    t.language,
                    t.text,
                    t.model,
                    t.confidence,
                    result.timings.get("asr_ms"),
                    ",".join(result.flags),
                ),
            )
        result.segment_id = segment_id
        self.achievements.line_stored(result)
        audio_ok = policy is None or policy.audio
        if self.archive is not None and self.archive.enabled and u.samples.size and audio_ok:
            self.archive.submit(segment_id, result.station.id, u.t_start, u.samples, self._saved)
        if prune:
            self._prune_due()
        return segment_id

    def prune_due(self) -> None:
        """What ``add_transcript`` prunes after a write, when it was told not to."""
        self._prune_due()

    def _prune_due(self) -> None:
        """Everything whose time is up, at most once per ``prune_text_every_s``: text past the
        store's retention, text and alert words past their class's, and archived audio past
        its age or size limit, whether or not this run still records any."""
        with self._lock:  # a write and the background pruner may both find it due
            if time.monotonic() < self._next_text_prune:
                return
            self._next_text_prune = time.monotonic() + self._prune_text_every_s
        if self.max_text_age_s is not None:
            self.prune_text(max_age_s=self.max_text_age_s)
        self.prune_short_lived()
        self.prune_outbox()
        self.prune_catches()
        self.prune_history()
        self.prune_marks()
        self.prune_digests()
        if self.archive is not None:
            self.archive.maybe_prune(self)
        for prune in list(self.pruners):
            try:
                prune()
            except Exception:  # one failing mustn't keep the store from pruning
                log.exception("a prune beside the store failed")

    def prune_short_lived(self, batch: int = 200) -> int:
        """Text from radio whose privacy class keeps it for days, not the store's year
        (radio/bandplan.py), older than its class allows now: the user may have shortened it.
        Alerts raised on such radio lose their words at the same age.

        Works in batches so writers aren't blocked for long. Returns how many utterances were
        deleted.
        """
        from wavescribe.radio.bandplan import POLICIES

        deleted = 0
        for privacy, policy in POLICIES.items():
            if policy.text_days is None:
                continue
            cutoff = self.prune_now() - policy.text_days * 86400
            segments, more = 0, True
            while more and not self._closing.is_set():
                with self._lock:
                    rows = self._db.execute(
                        "SELECT id, audio_path FROM segments "
                        f"WHERE privacy = ? AND {_PRUNED_BY_CLASS} AND t_start < ? LIMIT ?",
                        (privacy, cutoff, batch),
                    ).fetchall()
                    more = len(rows) == batch
                    if not rows:
                        break
                    with self._tx() as db:
                        db.executemany(
                            "DELETE FROM segments WHERE id = ?", [(r["id"],) for r in rows]
                        )
                self._unlink_audio(r["audio_path"] for r in rows)
                segments += len(rows)
                time.sleep(0.01)  # let a waiting writer in: a big prune mustn't stop storing
            alerts = self._blank_alerts(privacy, cutoff)
            if segments or alerts:
                event(log, "text_pruned", privacy=privacy, segments=segments, alerts=alerts)
            deleted += segments
        return deleted

    def _blank_alerts(self, privacy: str, cutoff: float) -> int:
        """Take the words out of alerts first heard before ``cutoff`` on radio of one class:
        the quote, the matched terms and where they are, the LLM's reason and the translations.
        An alert outlives the utterance it quotes, so without this the words of a class kept for
        days would stay for good. The alert itself stays: which rule, when, on which stations,
        how severe."""
        heard = "instr(',' || privacy || ',', ?) > 0 AND first_at < ?"
        args = (f",{privacy},", cutoff)
        with self._tx() as db:
            db.execute(
                "DELETE FROM alert_summaries "
                f"WHERE alert_id IN (SELECT id FROM alerts WHERE {heard})",
                args,
            )
            blanked = db.execute(
                "UPDATE alerts SET quote = '', terms = '[]', reason = NULL, spans = '[]', "
                "exact_words = NULL "
                f"WHERE {heard} AND (quote <> '' OR terms <> '[]' OR reason IS NOT NULL)",
                args,
            )
            return blanked.rowcount

    def taken_back(self, privacy: str, *, before: float) -> dict[str, int]:
        """What taking back keeping more of one class removes (radio/service.py): ``lines``
        heard on it before ``before`` (seconds since 1970; ``math.inf``: all), with their
        translations and sound; ``sound``, the lines heard since that lose their sound; and of
        the same age, ``catches``, ``finds`` (its marks) and ``alerts`` that still hold words."""
        heard = "instr(',' || privacy || ',', ?) > 0 AND first_at < ?"
        with self._lock:
            db = self._db

            def one(sql: str, *args: Any) -> int:
                return int(db.execute(sql, args).fetchone()[0])

            return {
                "lines": one(
                    "SELECT COUNT(*) FROM segments "
                    f"WHERE privacy = ? AND {_PRUNED_BY_CLASS} AND t_start < ?",
                    privacy,
                    before,
                ),
                "sound": one(
                    "SELECT COUNT(*) FROM segments WHERE privacy = ? AND "
                    f"{_PRUNED_BY_CLASS} AND t_start >= ? AND audio_path IS NOT NULL",
                    privacy,
                    before,
                ),
                "catches": one(
                    "SELECT COUNT(*) FROM catches WHERE privacy = ? AND t_start < ?",
                    privacy,
                    before,
                ),
                "finds": one(
                    "SELECT COUNT(*) FROM marks WHERE privacy = ? AND last_seen < ?",
                    privacy,
                    before,
                ),
                "alerts": one(
                    f"SELECT COUNT(*) FROM alerts WHERE {heard} AND "
                    "(quote <> '' OR terms <> '[]' OR reason IS NOT NULL)",
                    f",{privacy},",
                    before,
                ),
            }

    def drop_sound(self, privacy: str, batch: int = 200) -> int:
        """Remove all the sound kept of one class, its lines staying as long as their class
        keeps them: keeping more of it was taken back, and no class keeps sound by default but
        broadcast radio. In batches, so writers aren't blocked for long. How many files went."""
        if privacy == "broadcast":
            return 0
        removed = 0
        while not self._closing.is_set():
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, audio_path FROM segments "
                    f"WHERE privacy = ? AND {_PRUNED_BY_CLASS} AND audio_path IS NOT NULL "
                    "LIMIT ?",
                    (privacy, batch),
                ).fetchall()
                if not rows:
                    break
                with self._tx() as db:
                    db.executemany(
                        "UPDATE segments SET audio_path = NULL, audio_bytes = 0 WHERE id = ?",
                        [(r["id"],) for r in rows],
                    )
            self._unlink_audio(r["audio_path"] for r in rows)
            removed += len(rows)
            time.sleep(0.01)  # let a waiting writer in
        if removed:
            event(log, "sound_removed", privacy=privacy, files=removed)
        return removed

    def _unlink_audio(self, paths: Iterable[str | None]) -> None:
        """Remove archived files whose rows are gone or no longer point at them. The archive's
        directory is known even when this run records nothing, so files of earlier runs don't
        outlive their text."""
        root = self.archive.root if self.archive is not None else self._audio_dir
        if root is None:
            return
        for rel in paths:
            if rel:
                (root / rel).unlink(missing_ok=True)

    @_unless_full
    def update_transcript(self, result: Result) -> None:
        """Pipeline observer for a line Whisper listened to again (``on_rechecked``,
        asr/recheck.py): its text, model and flags as the second opinion left them."""
        if result.segment_id is None:
            return
        t = result.transcript
        with self._tx() as db:
            db.execute(
                "UPDATE transcripts SET lang = ?, text = ?, model = ?, confidence = ?, flags = ? "
                "WHERE segment_id = ?",
                (
                    t.language,
                    t.text,
                    t.model,
                    t.confidence,
                    ",".join(result.flags),
                    result.segment_id,
                ),
            )

    @_unless_full
    def add_translations(self, result: Result) -> None:
        """Pipeline observer for finished results: store whatever translations they carry,
        and the line's flags when one was left out (``untranslated:en:remark``,
        translate/checks.py): they say which is missing and why."""
        left_out = is_left_out(result.flags)
        if result.segment_id is None or not (result.translations or left_out):
            return
        model = result.translations_model or "?"
        with self._tx() as db:
            if left_out:
                db.execute(
                    "UPDATE transcripts SET flags = ? WHERE segment_id = ?",
                    (",".join(result.flags), result.segment_id),
                )
            for lang, text in result.translations.items():
                db.execute(
                    "INSERT INTO translations (segment_id, lang, text, model, latency_ms) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT (segment_id, lang) DO UPDATE SET "
                    "text = excluded.text, model = excluded.model, "
                    "latency_ms = excluded.latency_ms",
                    (result.segment_id, lang, text, model, result.timings.get("mt_ms")),
                )
        self.achievements.translation_stored(result)

    def untranslated(
        self, station_id: str, targets: Iterable[str], since: float, until: float, scan: int
    ) -> list[dict[str, Any]]:
        """A station's lines heard between ``since`` and ``until`` (epoch seconds) that have no
        translation into one of ``targets`` or more, newest first, at most ``scan`` of them:
        ``{"id", "t_start", "language", "text", "flags", "missing"}``, where ``missing`` is the
        targets it has none into (translate/later.py leaves out those it is already in)."""
        targets = list(dict.fromkeys(targets))
        if not targets:
            return []
        has = "EXISTS (SELECT 1 FROM translations tr WHERE tr.segment_id = s.id AND tr.lang = ?)"
        cols = ", ".join(f"{has} AS has{i}" for i in range(len(targets)))
        lacking = " OR ".join(f"NOT {has}" for _ in targets)
        with self._lock:
            rows = self._db.execute(
                f"SELECT s.id, s.t_start, t.lang, t.text, t.flags, {cols} FROM segments s "
                "JOIN transcripts t ON t.segment_id = s.id WHERE s.station_id = ? "
                f"AND s.t_start >= ? AND s.t_start <= ? AND t.text != '' AND ({lacking}) "
                "ORDER BY s.t_start DESC LIMIT ?",
                (*targets, station_id, since, until, *targets, scan),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "t_start": r["t_start"],
                "language": r["lang"],
                "text": r["text"],
                "flags": [f for f in r["flags"].split(",") if f],
                "missing": [t for i, t in enumerate(targets) if not r[f"has{i}"]],
            }
            for r in rows
        ]

    def add_later_translations(
        self, segment_id: int, translations: dict[str, str], model: str, left_out: dict[str, str]
    ) -> list[str]:
        """Translations of a stored line made afterwards, on request (translate/later.py): each
        kept unless the line has one into that language already, and flagged
        ``translated:<language>:later`` in place of what said it was left out; ``left_out``
        gives the languages the model couldn't do this time, and why. The languages kept; none
        when the line is gone (pruned meanwhile)."""
        kept: list[str] = []
        with self._tx() as db:
            row = db.execute(
                "SELECT flags FROM transcripts WHERE segment_id = ?", (segment_id,)
            ).fetchone()
            if row is None:
                return kept
            flags = tuple(f for f in row["flags"].split(",") if f)
            for lang, text in translations.items():
                cur = db.execute(
                    "INSERT INTO translations (segment_id, lang, text, model, latency_ms) "
                    "VALUES (?, ?, ?, ?, NULL) ON CONFLICT (segment_id, lang) DO NOTHING",
                    (segment_id, lang, text, model),
                )
                if cur.rowcount:
                    later = later_flag(lang)
                    flags = (*(f for f in without_flag(flags, lang) if f != later), later)
                    kept.append(lang)
            for lang, why in left_out.items():
                flags = (*without_flag(flags, lang), left_out_flag(lang, why))
            db.execute(
                "UPDATE transcripts SET flags = ? WHERE segment_id = ?",
                (",".join(flags), segment_id),
            )
        return kept

    def add_alert(self, alert: Alert) -> int:
        """Insert a new alert with its first mention; sets ``alert.id``."""
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO alerts (rule_id, severity, first_at, last_at, stations, language, "
                "quote, terms, mentions, segment_id, status, kind, reason, privacy, checked, "
                "spans, exact_words, place) "
                # An utterance older than the text kept (one caught up after a pause) may be
                # pruned already: the alert is kept, without its link to the gone segment.
                "VALUES (?,?,?,?,?,?,?,?,?,(SELECT id FROM segments WHERE id = ?),?,?,?,?,?,?,?,?)",
                (
                    alert.rule_id,
                    alert.severity,
                    alert.first_at,
                    alert.last_at,
                    ",".join(alert.station_ids),
                    alert.language,
                    alert.quote,
                    json.dumps(alert.terms, ensure_ascii=False),
                    alert.mentions,
                    alert.segment_ids[0] if alert.segment_ids else None,
                    alert.status,
                    alert.kind,
                    alert.reason,
                    ",".join(alert.privacy) or None,
                    alert.checked,
                    json.dumps(alert.spans),
                    alert.exact_words,
                    alert.place,
                ),
            )
            alert.id = int(cur.lastrowid or 0)
        return alert.id

    def add_mention(self, alert: Alert, segment_id: int | None, hit: Hit) -> None:
        """Record one utterance's hit under an alert, and the alert's new totals."""
        with self._tx() as db:
            if segment_id is not None:
                db.execute(  # nothing to point at when its segment is pruned already
                    "INSERT OR REPLACE INTO alert_mentions "
                    "(alert_id, segment_id, severity, terms, spans) SELECT ?, ?, ?, ?, ? "
                    "WHERE EXISTS (SELECT 1 FROM segments WHERE id = ?)",
                    (
                        alert.id,
                        segment_id,
                        hit.severity,
                        json.dumps(hit.terms, ensure_ascii=False),
                        json.dumps(hit.spans),
                        segment_id,
                    ),
                )
            db.execute(
                "UPDATE alerts SET severity = ?, last_at = ?, stations = ?, mentions = ?, "
                "terms = ?, reason = ?, privacy = ?, checked = ?, place = ? WHERE id = ?",
                (
                    alert.severity,
                    alert.last_at,
                    ",".join(alert.station_ids),
                    alert.mentions,
                    json.dumps(alert.terms, ensure_ascii=False),
                    alert.reason,
                    ",".join(alert.privacy) or None,
                    alert.checked,
                    alert.place,
                    alert.id,
                ),
            )

    def update_delivery(self, alert: Alert) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE alerts SET status = ?, delivered_at = ?, delivered_severity = ?, "
                "actions = ? WHERE id = ?",
                (
                    alert.status,
                    alert.delivered_at,
                    alert.delivered_severity,
                    json.dumps(alert.actions, ensure_ascii=False),
                    alert.id,
                ),
            )

    def add_alert_summaries(self, alert: Alert, summaries: dict[str, str], model: str) -> None:
        with self._tx() as db:
            for lang, text in summaries.items():
                db.execute(
                    "INSERT OR REPLACE INTO alert_summaries (alert_id, lang, text, model) "
                    "VALUES (?, ?, ?, ?)",
                    (alert.id, lang, text, model),
                )

    def _saved(self, segment_id: int, rel_path: str, size: int) -> None:
        from wavescribe.radio.bandplan import POLICIES

        self._can_again("sound")  # a file was written: there is room for sound again
        with self._tx() as db:
            row = db.execute("SELECT privacy FROM segments WHERE id = ?", (segment_id,)).fetchone()
            cls = row["privacy"] if row is not None else None
            # Its kind's sound stopped being kept while the file was encoded (a confirmation
            # taken back): not kept, as one made after.
            allowed = cls in (None, "broadcast") or POLICIES.get(cls, POLICIES["private"]).audio
            kept = (
                row is not None
                and allowed
                and db.execute(
                    "UPDATE segments SET audio_path = ?, audio_bytes = ? WHERE id = ?",
                    (rel_path, size, segment_id),
                ).rowcount
            )
        if not kept:  # its utterance was pruned while the file was being encoded, or that
            self._unlink_audio([rel_path])
        assert self.archive is not None
        self.archive.maybe_prune(self)

    # -- reads ------------------------------------------------------------------------------

    def recent(
        self,
        station_id: str,
        *,
        limit: int = 300,
        before_id: int | None = None,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """The latest utterances of a station (oldest first), optionally older than a segment.

        Segment ids grow in arrival order, so they page exactly (timestamps are rounded on the
        page).
        """
        leaving, leaving_args = _exports_sql(exports)
        with self._lock:
            rows = self._db.execute(
                f"SELECT s.id FROM segments s WHERE s.station_id = ? AND s.id < ?{leaving} "
                "ORDER BY s.id DESC LIMIT ?",
                (station_id, before_id if before_id is not None else 2**62, *leaving_args, limit),
            ).fetchall()
            return self._payloads([r["id"] for r in reversed(rows)])

    def latest(
        self,
        *,
        station_ids: list[str] | None = None,
        since: float | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """The last ``limit`` utterances written down on these stations (all when None), heard
        since ``since``, oldest first: in the order they were stored, as ``recent``."""
        where, args = _window_sql(station_ids, since, None)
        with self._lock:
            rows = self._db.execute(
                "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                f"WHERE 1 = 1{where} ORDER BY s.id DESC LIMIT ?",
                [*args, limit],
            ).fetchall()
            return self._payloads([r["id"] for r in reversed(rows)])

    def around(
        self,
        station_id: str,
        segment_id: int,
        *,
        limit: int = 50,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """A station's utterances around one segment (oldest first): that segment if it is
        still kept, about half of ``limit`` before it and the rest after; near either end of
        what is kept, the other side fills the window."""
        leaving, leaving_args = _exports_sql(exports)
        args = (station_id, segment_id, *leaving_args, limit)
        with self._lock:
            before = [
                r["id"]
                for r in self._db.execute(
                    f"SELECT s.id FROM segments s WHERE s.station_id = ? AND s.id <= ?{leaving} "
                    "ORDER BY s.id DESC LIMIT ?",
                    args,
                )
            ]
            after = [
                r["id"]
                for r in self._db.execute(
                    f"SELECT s.id FROM segments s WHERE s.station_id = ? AND s.id > ?{leaving} "
                    "ORDER BY s.id LIMIT ?",
                    args,
                )
            ]
            n_before = min(len(before), max(limit - limit // 2, limit - len(after)))
            return self._payloads(before[:n_before][::-1] + after[: limit - n_before])

    def near(
        self,
        station_id: str,
        at: float,
        *,
        limit: int = 50,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """A station's utterances around a moment (oldest first), as ``around`` gives them
        about the line said then (``line_at``); empty when the station has none."""
        anchor = self.line_at(station_id, at, exports=exports)
        if anchor is None:
            return []
        return self.around(station_id, anchor, limit=limit, exports=exports)

    def line_at(self, station_id: str, at: float, *, exports: Exports | None = None) -> int | None:
        """The segment id of a station's line said at ``at``: the last one that started then or
        before, else the first after it (``at`` before everything kept). One seek in the
        (station, time) index each."""
        leaving, leaving_args = _exports_sql(exports)
        with self._lock:
            for side, order in (("<=", "DESC"), (">", "ASC")):
                row = self._db.execute(
                    f"SELECT s.id FROM segments s WHERE s.station_id = ? AND s.t_start {side} ?"
                    f"{leaving} ORDER BY s.t_start {order}, s.id {order} LIMIT 1",
                    (station_id, at, *leaving_args),
                ).fetchone()
                if row is not None:
                    return int(row[0])
        return None

    def days(
        self,
        station_id: str,
        *,
        tz: tzinfo | None = None,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """The days on which a station has text, oldest first: ``date`` (YYYY-MM-DD, the day in
        ``tz``, this machine's time zone when None) and the times of its ``first`` and ``last``
        line that day. At most ``MAX_DAYS``, the latest, and none more than a day ahead of this
        machine's clock (a line dated years ahead by a wrong clock would push the rest out).

        Without reading every line: the station's first and last line give the days to ask
        about, and one statement asks each of them for its first and last line, two seeks in
        the (station, time) index per day."""
        leaving, leaving_args = _exports_sql(exports)
        in_day = (
            " AND s.t_start >= json_extract(d.value, '$[1]')"
            " AND s.t_start < json_extract(d.value, '$[2]')"
        )

        def seek(where: str, order: str) -> str:
            return (
                f"(SELECT s.t_start FROM segments s WHERE s.station_id = ?{where}{leaving} "
                f"ORDER BY s.t_start {order} LIMIT 1)"
            )

        twice = (station_id, *leaving_args) * 2
        with self._lock:
            first, last = self._db.execute(
                f"SELECT {seek('', 'ASC')}, {seek('', 'DESC')}", twice
            ).fetchone()
            if first is None:
                return []
            spans = _day_spans(first, min(last, time.time() + 86400), tz)
            rows = self._db.execute(
                f"SELECT json_extract(d.value, '$[0]') AS date, {seek(in_day, 'ASC')} AS first, "
                f"{seek(in_day, 'DESC')} AS last FROM json_each(?) d",
                (*twice, json.dumps(spans)),
            ).fetchall()
        days = [
            {"date": r["date"], "first": round(r["first"], 2), "last": round(r["last"], 2)}
            for r in rows
            if r["first"] is not None  # a day without a line
        ]
        return sorted(days, key=lambda d: d["date"])

    def alerts(self, *, limit: int = 50, before_id: int | None = None) -> list[dict[str, Any]]:
        """The latest alerts, newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM alerts WHERE id < ? ORDER BY id DESC LIMIT ?",
                (before_id if before_id is not None else 2**62, limit),
            ).fetchall()
            return self._alert_payloads(rows)

    def alert(self, alert_id: int) -> dict[str, Any] | None:
        with self._lock:
            rows = self._db.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchall()
            found = self._alert_payloads(rows)
        return found[0] if found else None

    def _alert_payloads(self, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        summaries: dict[int, dict[str, str]] = {}
        models: dict[int, str] = {}
        for s in self._db.execute(
            f"SELECT alert_id, lang, text, model FROM alert_summaries WHERE alert_id IN ({marks})",
            ids,
        ):
            summaries.setdefault(s["alert_id"], {})[s["lang"]] = s["text"]
            models[s["alert_id"]] = s["model"]
        return [
            {
                "id": r["id"],
                "rule": r["rule_id"],
                "severity": r["severity"],
                "first_at": round(r["first_at"], 2),
                "last_at": round(r["last_at"], 2),
                "stations": r["stations"].split(","),
                "language": r["language"],
                "privacy": r["privacy"].split(",") if r["privacy"] else None,
                "quote": r["quote"],
                "terms": json.loads(r["terms"]),
                "mentions": r["mentions"],
                "segment_id": r["segment_id"],
                "status": r["status"],
                "delivered_at": r["delivered_at"],
                "delivered_severity": r["delivered_severity"],
                "actions": json.loads(r["actions"]),
                "kind": r["kind"],
                "reason": r["reason"],
                "checked": None if r["checked"] is None else bool(r["checked"]),
                "spans": json.loads(r["spans"]),
                "exact_words": None if r["exact_words"] is None else bool(r["exact_words"]),
                **place_fields(r["place"]),
                "summaries": summaries.get(r["id"], {}),
                "summaries_model": models.get(r["id"]),
            }
            for r in rows
        ]

    def search(
        self,
        query: str,
        *,
        station_id: str | None = None,
        limit: int = 50,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Utterances whose source text or any translation has every word of ``query`` at the
        start of a word, or anywhere for a word written ``*word``, and every phrase in double
        quotes with its words in order (``wavescribe.search``).

        Newest first. Each hit carries ``snippet`` (the matching text with HIT_START/HIT_END
        around matches), ``field`` ("source" or "translation") and ``field_lang``.
        """
        terms = search_terms(query)
        if not terms:
            return []
        words = search_lookups(terms)
        where, where_args = _exports_sql(exports)
        if station_id:
            where += " AND s.station_id = ?"
            where_args.append(station_id)
        # Each word as the text may write it: an apostrophe typed one way finds the others.
        spelt = [search_spellings(w) for w in words]
        if all(len(w) >= 3 for w in words):
            match = " AND ".join(  # FTS5 ANDs bare phrases, but not groups in brackets
                "(" + " OR ".join('"' + v.replace('"', '""') + '"' for v in vs) + ")"
                for vs in spelt
            )
            sql = f"""
                SELECT s.id, 'source' AS field, t.lang AS lang, s.t_start, t.text AS text
                FROM transcripts_fts
                JOIN transcripts t ON t.segment_id = transcripts_fts.rowid
                JOIN segments s ON s.id = t.segment_id
                WHERE transcripts_fts MATCH ?{where}
                UNION ALL
                SELECT s.id, 'translation', tr.lang, s.t_start, tr.text
                FROM translations_fts
                JOIN translations tr ON tr.id = translations_fts.rowid
                JOIN segments s ON s.id = tr.segment_id
                WHERE translations_fts MATCH ?{where}
                ORDER BY t_start DESC"""
            args: list[Any] = [match, *where_args, match, *where_args]
        else:  # trigrams can't index words under 3 characters: scan instead
            # % and _ are LIKE's wildcards: escaped, they are only themselves.
            like = " AND ".join(
                "(" + " OR ".join(["text LIKE ? ESCAPE '\\'"] * len(vs)) + ")" for vs in spelt
            )
            pats = [f"%{_like_literal(v)}%" for vs in spelt for v in vs]
            sql = f"""
                SELECT s.id, 'source' AS field, t.lang AS lang, s.t_start, t.text AS text
                FROM transcripts t JOIN segments s ON s.id = t.segment_id
                WHERE {like}{where}
                UNION ALL
                SELECT s.id, 'translation', tr.lang, s.t_start, tr.text
                FROM translations tr JOIN segments s ON s.id = tr.segment_id
                WHERE {like.replace("text", "tr.text")}{where}
                ORDER BY t_start DESC"""
            args = [*pats, *where_args, *pats, *where_args]
        with self._read_lock:
            # The index finds every word as a substring; keep the rows where each starts where
            # it may, one per utterance, preferring the source text, until ``limit`` are found.
            best: dict[int, tuple[sqlite3.Row, list[tuple[int, int]]]] = {}
            oldest = float("inf")
            try:
                for h in self._reader.execute(sql, args):
                    if len(best) >= limit and h["t_start"] < oldest:
                        break
                    spans = search_match(terms, h["text"])
                    if spans is None:
                        continue
                    known = best.get(h["id"])
                    if known is None and len(best) < limit:
                        best[h["id"]], oldest = (h, spans), h["t_start"]
                    elif known is not None and h["field"] == "source" != known[0]["field"]:
                        best[h["id"]] = (h, spans)
            except sqlite3.OperationalError as e:  # a query FTS5 can't parse
                log.info("search %r failed: %s", query, e)
                return []
            out = []
            for payload in self._payloads(list(best), self._reader):
                h, spans = best[payload["id"]]
                payload.update(
                    snippet=search_snippet(h["text"], spans, (HIT_START, HIT_END)),
                    field=h["field"],
                    field_lang=h["lang"],
                )
                out.append(payload)
            return sorted(out, key=lambda p: -p["t_start"])

    def find(
        self,
        terms: list[str],
        *,
        station_ids: list[str] | None = None,
        since: float | None = None,
        until: float | None = None,
        limit: int = 40,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Utterances whose source text or any translation contains any of ``terms``, best match
        first (BM25: rarer terms, and more of them, rank higher).

        The trigram index can't look up a term under 3 characters. Where words are that short as
        a rule (most Chinese, Japanese and Korean words are two characters), such terms are
        found by scanning the time range instead, and come after the indexed matches: those
        with more of the terms first, then the newest. Short terms in ASCII are skipped: as a
        substring, "de" is in most sentences of a language written in Latin letters.
        """
        words = sorted({w.strip().replace('"', "") for w in terms} - {""})
        indexed = [w for w in words if len(w) >= 3]
        scanned = [w for w in words if len(w) < 3 and not w.isascii()]
        where, args = _window_sql(station_ids, since, until, exports)
        ids: list[int] = []
        with self._read_lock:
            if indexed:
                match = " OR ".join(f'"{w}"' for w in indexed)
                sql = f"""
                    SELECT s.id, bm25(transcripts_fts) AS score
                    FROM transcripts_fts JOIN segments s ON s.id = transcripts_fts.rowid
                    WHERE transcripts_fts MATCH ?{where}
                    UNION ALL
                    SELECT s.id, bm25(translations_fts)
                    FROM translations_fts
                    JOIN translations tr ON tr.id = translations_fts.rowid
                    JOIN segments s ON s.id = tr.segment_id
                    WHERE translations_fts MATCH ?{where}
                    ORDER BY score LIMIT ?"""
                try:
                    found = self._reader.execute(sql, [match, *args, match, *args, limit * 3])
                    ids += [r[0] for r in found]
                except sqlite3.OperationalError as e:
                    log.info("find %r failed: %s", indexed, e)
            if scanned and since is not None:
                # CROSS JOIN keeps segments outermost: the time range picks the rows, and only
                # their text is read.
                said = " + ".join(["(t.text LIKE ?)"] * len(scanned))
                sql = f"""
                    SELECT id FROM (
                        SELECT s.id, s.t_start, {said} AS n
                        FROM segments s CROSS JOIN transcripts t ON t.segment_id = s.id
                        WHERE 1 = 1{where}
                        UNION ALL
                        SELECT s.id, s.t_start, {said}
                        FROM segments s CROSS JOIN translations t ON t.segment_id = s.id
                        WHERE 1 = 1{where}
                    ) WHERE n > 0 ORDER BY n DESC, t_start DESC LIMIT ?"""
                like = [f"%{w}%" for w in scanned]
                ids += [r[0] for r in self._reader.execute(sql, [*like, *args] * 2 + [limit * 3])]
            ids = list(dict.fromkeys(ids))[:limit]  # the best place of each utterance
            return self._payloads(ids, self._reader)

    def window(
        self,
        *,
        station_ids: list[str] | None = None,
        since: float | None = None,
        until: float | None = None,
        limit: int = 80,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Utterances in a time range, oldest first, evenly thinned to ``limit``."""
        where, args = _window_sql(station_ids, since, until, exports)
        with self._read_lock:
            ids = [
                r[0]
                for r in self._reader.execute(
                    "SELECT s.id FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                    f"WHERE 1 = 1{where} ORDER BY s.t_start",
                    args,
                )
            ]
            if len(ids) > limit:
                step = len(ids) / limit
                ids = [ids[int(i * step)] for i in range(limit)]
            return self._payloads(ids, self._reader)

    def count(
        self,
        *,
        station_ids: list[str] | None = None,
        since: float | None = None,
        until: float | None = None,
        exports: Exports | None = None,
    ) -> dict[str, int]:
        """How many utterances each station has in a time range; stations with none are left
        out."""
        where, args = _window_sql(station_ids, since, until, exports)
        with self._read_lock:
            rows = self._reader.execute(
                "SELECT s.station_id, COUNT(*) FROM segments s JOIN transcripts t "
                f"ON t.segment_id = s.id WHERE 1 = 1{where} GROUP BY s.station_id",
                args,
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    def heard(
        self, *, since: float, until: float, exports: Exports | None = None
    ) -> list[tuple[str, float, float]]:
        """When something was written down in a time range: the station, start and end of each
        utterance kept, oldest first. The store keeps no record of when a station was
        listened to; these moments are all it knows of it."""
        where, args = _window_sql(None, since, until, exports)
        with self._read_lock:
            rows = self._reader.execute(
                # Station by station, which the index is on: a time range alone would read
                # every row. The stations are found by seeking each next id in that index.
                "WITH RECURSIVE ids (id) AS (SELECT MIN(station_id) FROM segments UNION ALL "
                "SELECT (SELECT MIN(station_id) FROM segments WHERE station_id > ids.id) "
                "FROM ids WHERE ids.id IS NOT NULL) "
                "SELECT s.station_id, s.t_start, s.t_end FROM segments s "
                f"WHERE s.station_id IN (SELECT id FROM ids){where} ORDER BY s.t_start",
                args,
            ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def last_heard(self) -> dict[str, float]:
        """When each station last had something stored."""
        with self._lock:
            rows = self._db.execute(
                "SELECT station_id, MAX(t_start) FROM segments GROUP BY station_id"
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    def span(self) -> tuple[float, float] | None:
        """The first and last moment anything was stored, or None for an empty store."""
        with self._lock:
            row = self._db.execute("SELECT MIN(t_start), MAX(t_start) FROM segments").fetchone()
        return None if row[0] is None else (row[0], row[1])

    def audio_file(self, segment_id: int, *, exports: Exports | None = None) -> Path | None:
        if self.archive is None:
            return None
        leaving, leaving_args = _exports_sql(exports)
        with self._lock:
            row = self._db.execute(
                f"SELECT s.audio_path FROM segments s WHERE s.id = ?{leaving}",
                (segment_id, *leaving_args),
            ).fetchone()
        if row is None or row["audio_path"] is None:
            return None
        path = self.archive.root / row["audio_path"]
        return path if path.exists() else None

    def transcripts(
        self, *, since: float | None = None, batch: int = 5000
    ) -> Iterator[tuple[float, str, str, str, tuple[str, ...]]]:
        """Every stored utterance in arrival order: (t_start, station, language, text, flags).
        Read in batches, so a year of history doesn't load at once."""
        last = 0
        while True:
            with self._lock:
                rows = self._db.execute(
                    "SELECT s.id, s.t_start, s.station_id, t.lang, t.text, t.flags "
                    "FROM segments s JOIN transcripts t ON t.segment_id = s.id "
                    "WHERE s.id > ? AND s.t_start >= ? ORDER BY s.id LIMIT ?",
                    (last, since or 0.0, batch),
                ).fetchall()
            if not rows:
                return
            for r in rows:
                flags = tuple(f for f in r["flags"].split(",") if f)
                yield r["t_start"], r["station_id"], r["lang"], r["text"], flags
            last = rows[-1]["id"]

    def counts(self) -> dict[str, int]:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(audio_bytes), 0) AS b, "
                "COUNT(audio_path) AS a FROM segments"
            ).fetchone()
        return {
            "segments": row["n"],
            "audio_segments": row["a"],
            "audio_bytes": row["b"],
            "db_bytes": self.used_bytes(),
        }

    def used_bytes(self) -> int:
        """Bytes of the database in use (pages minus the free list); for monitoring."""
        with self._lock:
            pages = self._db.execute("PRAGMA page_count").fetchone()[0]
            free = self._db.execute("PRAGMA freelist_count").fetchone()[0]
            size = self._db.execute("PRAGMA page_size").fetchone()[0]
        return (pages - free) * size

    def prune_text(self, *, max_age_s: float, batch: int = 200) -> int:
        """Delete utterances (text, translations, index entries, audio) older than ``max_age_s``.

        Works in batches so writers aren't blocked for long. Returns how many were deleted.
        """
        cutoff = self.prune_now() - max_age_s
        deleted, more = 0, True
        while more and not self._closing.is_set():
            with self._lock:
                # By time, not by stopping at the first young row: a row dated in the future
                # (a clock that was wrong, in a database from before pushes were checked) would
                # hold back every older one behind it. The table is bounded by this very
                # pruning, so the scan stays small.
                rows = self._db.execute(
                    "SELECT id, audio_path FROM segments WHERE t_start < ? ORDER BY id LIMIT ?",
                    (cutoff, batch),
                ).fetchall()
                more = len(rows) == batch
                if not rows:
                    break
                with self._tx() as db:
                    ids = [r["id"] for r in rows]
                    db.execute(
                        f"DELETE FROM segments WHERE id IN ({','.join('?' * len(ids))})", ids
                    )
            self._unlink_audio(r["audio_path"] for r in rows)
            deleted += len(rows)
            time.sleep(0.01)  # let a waiting writer in: a big prune mustn't stop storing
        if deleted:
            event(log, "text_pruned", segments=deleted, used_bytes=self.used_bytes())
        return deleted

    def _payloads(
        self, ids: list[int], db: sqlite3.Connection | None = None
    ) -> list[dict[str, Any]]:
        """Utterances in the shape the web view uses for live ones (see web.server._payload),
        read through ``db`` (the main connection unless a search passes its own)."""
        if not ids:
            return []
        db = db or self._db
        marks = ",".join("?" * len(ids))
        rows = db.execute(
            f"SELECT s.id, s.station_id, s.t_start, s.t_end, s.audio_path, s.privacy, s.freq_hz, "
            f"t.lang, t.text, t.latency_ms, t.flags FROM segments s "
            f"JOIN transcripts t ON t.segment_id = s.id WHERE s.id IN ({marks})",
            ids,
        ).fetchall()
        translations: dict[int, dict[str, str]] = {}
        for tr in db.execute(
            f"SELECT segment_id, lang, text FROM translations WHERE segment_id IN ({marks})", ids
        ):
            translations.setdefault(tr["segment_id"], {})[tr["lang"]] = tr["text"]
        hits: dict[int, list[dict[str, Any]]] = {}
        for m in db.execute(
            f"SELECT m.segment_id, m.severity, m.spans, a.rule_id, a.id FROM alert_mentions m "
            f"JOIN alerts a ON a.id = m.alert_id WHERE m.segment_id IN ({marks})",
            ids,
        ):
            hits.setdefault(m["segment_id"], []).append(
                {
                    "rule": m["rule_id"],
                    "severity": m["severity"],
                    "alert": m["id"],
                    "spans": json.loads(m["spans"]),
                }
            )
        by_id = {
            r["id"]: {
                "id": r["id"],
                "key": f"{r['station_id']}:{r['id']}",
                "station": r["station_id"],
                "privacy": r["privacy"],
                "t_start": round(r["t_start"], 2),
                "duration": round(r["t_end"] - r["t_start"], 1),
                "language": r["lang"],
                "text": r["text"],
                "translations": translations.get(r["id"], {}),
                "pending": [],
                "final": True,
                "latency_ms": None,
                "audio": r["audio_path"] is not None,
                "flags": [f for f in r["flags"].split(",") if f],
                "hits": hits.get(r["id"], []),
                "freq_hz": r["freq_hz"],  # the hub adds its label (``WebHub.history``)
            }
            for r in rows
        }
        return [by_id[i] for i in ids if i in by_id]

    # -- summaries (digest/) -----------------------------------------------------------------

    def add_digest(
        self,
        digest: dict[str, Any],
        *,
        made_at: float,
        scheduled: bool = False,
        heard_on: Iterable[str] = (),
        privacy: Iterable[str] = (),
    ) -> int:
        """Keep a summary made (``Digest.payload``, the answer ``POST /api/digest`` gives),
        asked for or on a schedule, and let go of those beyond the newest ``DIGESTS_KEPT``.
        ``heard_on`` names every station whose name or words it carries (its own, its alerts'),
        and ``privacy`` the classes those words were heard under: who may read it (``digests``)
        and how long it is kept (``prune_digests``) follow from them, as for those lines."""
        window = digest["window"]
        details = {k: digest.get(k) for k in DIGEST_DETAILS}
        named = list(dict.fromkeys([*digest["stations"], *heard_on]))
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO digests (request_id, made_at, scheduled, kind, since, until, "
                "stations, names, language, outcome, text, notice, counts, details, heard_on, "
                "privacy) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    digest["id"],
                    made_at,
                    int(scheduled),
                    digest["kind"],
                    window["since"],
                    window["until"],
                    ",".join(digest["stations"]),
                    json.dumps(digest.get("names") or {}, ensure_ascii=False),
                    digest["language"],
                    digest["outcome"],
                    digest["text"],
                    digest.get("notice"),
                    json.dumps(digest["counts"], ensure_ascii=False),
                    json.dumps(details, ensure_ascii=False),
                    ",".join(named),
                    ",".join(sorted(set(privacy))) or None,
                ),
            )
            digest_id = int(cur.lastrowid or 0)
            db.execute(
                "DELETE FROM digests WHERE id NOT IN "
                "(SELECT id FROM digests ORDER BY id DESC LIMIT ?)",
                (DIGESTS_KEPT,),
            )
        return digest_id

    def digests(
        self,
        *,
        limit: int = 20,
        before_id: int | None = None,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """The summaries kept, newest first, ``limit`` at most, older than ``before_id``: each
        as ``digest`` gives one, without the answer's points, sources and alerts. With
        ``exports``, only those whose every station and class may leave this machine, left out
        before the limit, so a page isn't short while more follow."""
        with self._lock:
            rows = self._db.execute(
                f"SELECT {DIGEST_LISTED} FROM digests WHERE id < ? ORDER BY id DESC",
                (before_id if before_id is not None else 2**62,),
            ).fetchall()
        shown = [_digest_listed(r) for r in rows if _digest_shown(r, exports)]
        return shown[:limit]

    def digest(self, digest_id: int, *, exports: Exports | None = None) -> dict[str, Any] | None:
        """One summary kept, in the answer's shape (``Digest.payload``) with ``id`` its number
        here and ``request_id`` the answer's id, ``made_at`` and ``scheduled``; None when it
        isn't kept, or ``exports`` doesn't let it leave."""
        with self._lock:
            row = self._db.execute(
                f"SELECT *, {DIGEST_MODEL} FROM digests WHERE id = ?", (digest_id,)
            ).fetchone()
        if row is None or not _digest_shown(row, exports):
            return None
        return {**_digest_listed(row), **json.loads(row["details"])}

    def prune_digests(self) -> int:
        """Summaries past the age their text may have: the store's retention, and that of each
        class whose words one carries, counted from the start of its window, so that none
        outlives the lines it was made from."""
        from wavescribe.radio.bandplan import POLICIES

        now, gone = self.prune_now(), 0
        with self._tx() as db:
            if self.max_text_age_s is not None:
                gone += db.execute(
                    "DELETE FROM digests WHERE since < ?", (now - self.max_text_age_s,)
                ).rowcount
            for privacy, policy in POLICIES.items():
                if policy.text_days is not None:
                    gone += db.execute(
                        "DELETE FROM digests WHERE instr(',' || privacy || ',', ?) > 0 "
                        "AND since < ?",
                        (f",{privacy},", now - policy.text_days * 86400),
                    ).rowcount
        if gone:
            event(log, "digests_pruned", digests=gone)
        return gone

    # -- audio retention --------------------------------------------------------------------

    # -- catches (radio/watch.py) -----------------------------------------------------------

    @_unless_full
    def add_catch(self, catch: Catch) -> int | None:
        """Keep what a watch caught; sets ``catch.id``. Catch listener (``watch.subscribe``).

        A catch stays exactly as long as text of its class. So a class that keeps no text
        (private and digital radio, by default) keeps no catch either: when a channel was busy
        is part of what was heard there, as the words are."""
        from wavescribe.radio.bandplan import POLICIES, words_days

        policy = POLICIES.get(catch.privacy)
        if policy is None or words_days(catch.privacy) == 0:
            return None  # shown as it's caught, never written down
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO catches (station_id, freq_hz, t_start, t_end, mode, band, label, "
                "snr_db, peak_db, voice, reason, privacy) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    catch.station_id,
                    catch.freq_hz,
                    catch.t_start,
                    catch.t_end,
                    catch.mode,
                    catch.band,
                    catch.label,
                    catch.snr_db,
                    catch.peak_db,
                    None if catch.voice is None else int(catch.voice),
                    catch.reason,
                    catch.privacy,
                ),
            )
        catch.id = int(cur.lastrowid or 0)
        self._prune_due()
        return catch.id

    def catches(
        self,
        *,
        freq_hz: int | None = None,
        width_hz: float = 0,
        station_ids: list[str] | None = None,
        since: float | None = None,
        until: float | None = None,
        limit: int = 100,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """Catches, newest first, each with the words heard in it. ``freq_hz`` picks one
        channel, or with ``width_hz`` everything that far either side. With ``exports``, only
        what may leave this machine, words included."""
        from wavescribe.radio.bandplan import channel_of

        where, args = _exports_sql(exports, "c")
        if freq_hz is not None:
            where += " AND c.freq_hz BETWEEN ? AND ?"
            args += [freq_hz - width_hz, freq_hz + width_hz]
        if since is not None:
            where += " AND c.t_start >= ?"
            args.append(since)
        if until is not None:
            where += " AND c.t_start <= ?"
            args.append(until)
        if station_ids:
            where += f" AND c.station_id IN ({','.join('?' * len(station_ids))})"
            args.extend(station_ids)
        words_where, words_args = _exports_sql(exports)
        out = []
        with self._read_lock:
            rows = self._reader.execute(
                f"SELECT * FROM catches c WHERE 1 = 1{where} ORDER BY c.t_start DESC LIMIT ?",
                [*args, limit],
            ).fetchall()
            for r in rows:
                # Its words: what the same station transcribed on the same frequency, starting
                # within the catch (its audio begins a moment before, and ends a moment after).
                said = self._reader.execute(
                    "SELECT s.id, s.t_start, s.audio_path, t.lang, t.text FROM segments s "
                    "JOIN transcripts t ON t.segment_id = s.id WHERE s.station_id = ? "
                    f"AND s.freq_hz = ? AND s.t_start BETWEEN ? AND ?{words_where} "
                    "ORDER BY s.t_start",
                    [
                        r["station_id"],
                        r["freq_hz"],
                        r["t_start"] - CATCH_SLACK_S,
                        r["t_end"] + CATCH_SLACK_S,
                        *words_args,
                    ],
                ).fetchall()
                out.append(
                    {
                        "id": r["id"],
                        "station": r["station_id"],
                        "freq_hz": r["freq_hz"],
                        "mhz": r["freq_hz"] / 1e6,
                        "t_start": r["t_start"],
                        "t_end": r["t_end"],
                        "duration": round(r["t_end"] - r["t_start"], 2),
                        "mode": r["mode"],
                        "band": r["band"],
                        "label": r["label"],
                        "channel": channel_of(r["band"], r["freq_hz"]),
                        "snr_db": r["snr_db"],
                        "peak_db": r["peak_db"],
                        "voice": None if r["voice"] is None else bool(r["voice"]),
                        "reason": r["reason"],
                        "privacy": r["privacy"],
                        "utterances": [
                            {
                                "id": u["id"],
                                "t": u["t_start"],
                                "language": u["lang"],
                                "text": u["text"],
                                "translations": {},
                                # Its sound is kept, so it can be played: as a history row says,
                                # and under the same rule for another machine (``audio_file``).
                                "audio": u["audio_path"] is not None,
                            }
                            for u in said
                        ],
                    }
                )
            # Their translations: of the rows just read, so under the same rules as the words
            # (a class that keeps no text has none; with ``exports``, only what may leave).
            said_by_id: dict[int, list[dict[str, Any]]] = {}
            for c in out:  # one utterance may fall in two catches close together
                for u in c["utterances"]:
                    said_by_id.setdefault(u["id"], []).append(u)
            ids = list(said_by_id)
            for start in range(0, len(ids), 500):  # under SQLite's limit of bound values
                chunk = ids[start : start + 500]
                for tr in self._reader.execute(
                    "SELECT segment_id, lang, text FROM translations "
                    f"WHERE segment_id IN ({','.join('?' * len(chunk))})",
                    chunk,
                ):
                    for u in said_by_id[tr["segment_id"]]:
                        u["translations"][tr["lang"]] = tr["text"]
        return out

    def caught(
        self,
        kept: Iterable[str],
        *,
        before_id: int | None = None,
        around_id: int | None = None,
        at: float | None = None,
        limit: int = 300,
        exports: Exports | None = None,
    ) -> list[dict[str, Any]]:
        """What was caught on the air and isn't added as a station: the words heard in the
        catches of open radio, and of private radio while its words are kept
        (``bandplan.caught_classes``), whose station isn't one of ``kept``, as ``recent`` gives
        a station's (oldest first, ``limit`` at most, older than ``before_id``), or a window
        about ``around_id`` as ``around`` gives one, or about the line said at ``at`` as
        ``near`` does. With ``exports``, only what may leave this machine."""
        from wavescribe.radio.bandplan import caught_classes

        kept = sorted(set(kept))
        classes = caught_classes()
        opened = ",".join("?" * len(classes))
        where = f" AND c.privacy IN ({opened}) AND s.privacy IN ({opened})"
        args: list[Any] = [CATCH_SLACK_S, CATCH_SLACK_S, *classes, *classes]
        if kept:
            where += f" AND c.station_id NOT IN ({','.join('?' * len(kept))})"
            args += kept
        leaving, leaving_args = _exports_sql(exports)
        # Its words: as ``catches`` finds them, the same station's on the same frequency, starting
        # within the catch. A line in two catches close together is one line.
        joined = (
            "FROM segments s JOIN catches c ON c.station_id = s.station_id "
            "AND c.freq_hz = s.freq_hz AND s.t_start BETWEEN c.t_start - ? AND c.t_end + ? "
            f"WHERE 1 = 1{where}{leaving}"
        )
        base = f"SELECT DISTINCT s.id {joined}"
        args += leaving_args
        with self._lock:
            if around_id is None and at is not None:
                for side, order in (("<=", "DESC"), (">", "ASC")):
                    row = self._db.execute(
                        f"SELECT s.id {joined} AND s.t_start {side} ? "
                        f"ORDER BY s.t_start {order}, s.id {order} LIMIT 1",
                        (*args, at),
                    ).fetchone()
                    if row is not None:
                        around_id = int(row[0])
                        break
                else:
                    return []
            if around_id is None:
                rows = self._db.execute(
                    f"{base} AND s.id < ? ORDER BY s.id DESC LIMIT ?",
                    (*args, before_id if before_id is not None else 2**62, limit),
                ).fetchall()
                return self._payloads([r["id"] for r in reversed(rows)])
            near = (*args, around_id, limit)
            before = [
                r["id"]
                for r in self._db.execute(f"{base} AND s.id <= ? ORDER BY s.id DESC LIMIT ?", near)
            ]
            after = [
                r["id"]
                for r in self._db.execute(f"{base} AND s.id > ? ORDER BY s.id LIMIT ?", near)
            ]
            n_before = min(len(before), max(limit - limit // 2, limit - len(after)))
            return self._payloads(before[:n_before][::-1] + after[: limit - n_before])

    def prune_catches(self) -> int:
        """Catches past their class's text retention, or past the store's own: the same ages
        as the words they hold."""
        from wavescribe.radio.bandplan import POLICIES

        now, deleted = self.prune_now(), 0
        with self._tx() as db:
            for privacy, policy in POLICIES.items():
                if policy.text_days is not None:
                    cutoff = now - policy.text_days * 86400
                    deleted += db.execute(
                        "DELETE FROM catches WHERE privacy = ? AND t_start < ?", (privacy, cutoff)
                    ).rowcount
            if self.max_text_age_s is not None:
                cutoff = now - self.max_text_age_s
                deleted += db.execute("DELETE FROM catches WHERE t_start < ?", (cutoff,)).rowcount
        if deleted:
            event(log, "catches_pruned", catches=deleted)
        return deleted

    # -- the radio's history (radio/history.py) ----------------------------------------------

    def save_history(self, spans: list[tuple[int | None, dict[str, Any]]]) -> list[int]:
        """Write spans: each ``(row, values)`` updates its row, or is added where it has none
        (or its row was pruned meanwhile). Each one's row, in order."""
        out: list[int] = []
        with self._tx() as db:
            for row, v in spans:
                cols = list(v)
                if row is not None:
                    cur = db.execute(
                        f"UPDATE radio_events SET {', '.join(c + ' = ?' for c in cols)} "
                        "WHERE id = ?",
                        [*v.values(), row],
                    )
                    if cur.rowcount:
                        out.append(row)
                        continue
                cur = db.execute(
                    f"INSERT INTO radio_events ({', '.join(cols)}) "
                    f"VALUES ({', '.join('?' * len(cols))})",
                    list(v.values()),
                )
                out.append(int(cur.lastrowid or 0))
        return out

    def history(self, since: float, until: float) -> list[dict[str, Any]]:
        """The radio's history between ``since`` and ``until``: every span that overlaps."""
        with self._read_lock:
            rows = self._reader.execute(
                "SELECT * FROM radio_events WHERE t_end >= ? AND t_start <= ? ORDER BY t_start",
                (since, until),
            ).fetchall()
        return [dict(r) for r in rows]

    def history_catches(self, since: float, until: float) -> list[dict[str, Any]]:
        """The catches between ``since`` and ``until``, without their words: the map's dots."""
        with self._read_lock:
            rows = self._reader.execute(
                "SELECT id, station_id, freq_hz, t_start, t_end, band, privacy, voice "
                "FROM catches WHERE t_start <= ? AND t_end >= ? ORDER BY t_start",
                (until, since),
            ).fetchall()
        return [dict(r) for r in rows]

    def history_alerts(self, since: float, until: float) -> list[dict[str, Any]]:
        """The alerts between ``since`` and ``until`` whose first mention was heard on radio,
        where (its utterance's frequency, station and class), without their words."""
        with self._read_lock:
            rows = self._reader.execute(
                "SELECT a.id, a.severity, a.first_at, a.last_at, s.freq_hz, s.station_id, "
                "s.privacy FROM alerts a JOIN segments s ON s.id = a.segment_id "
                "WHERE a.first_at <= ? AND a.last_at >= ? AND s.freq_hz IS NOT NULL "
                "ORDER BY a.first_at",
                (until, since),
            ).fetchall()
        return [dict(r) for r in rows]

    def prune_history(self) -> int:
        """The radio's history past its class's keeping (``history.kept_days``): all of a
        class that keeps no text, at once when it was just switched so."""
        from wavescribe.radio.history import kept_days

        now, deleted = self.prune_now(), 0
        days = kept_days(self)
        with self._tx() as db:
            for privacy, d in days.items():
                if privacy is None:
                    deleted += db.execute(
                        "DELETE FROM radio_events WHERE privacy IS NULL AND t_end < ?",
                        (now - d * 86400,),
                    ).rowcount
                else:
                    deleted += db.execute(
                        "DELETE FROM radio_events WHERE privacy = ? AND t_end < ?",
                        (privacy, now - d * 86400 if d > 0 else math.inf),
                    ).rowcount
            known = [p for p in days if p is not None]
            deleted += db.execute(  # a class no policy names (none is written so): gone
                "DELETE FROM radio_events WHERE privacy IS NOT NULL AND privacy NOT IN "
                f"({','.join('?' * len(known))})",
                known,
            ).rowcount
        if deleted:
            event(log, "history_pruned", rows=deleted)
        return deleted

    def prune_audio(self, *, max_bytes: int, max_age_s: float) -> int:
        """Delete archived audio older than ``max_age_s`` or beyond ``max_bytes`` (oldest first).

        Returns how many files were removed. The text stays.
        """
        cutoff = self.prune_now() - max_age_s
        removed: list[tuple[int, str]] = []
        with self._lock:
            removed += [
                (r["id"], r["audio_path"])
                for r in self._db.execute(
                    "SELECT id, audio_path FROM segments "
                    "WHERE audio_path IS NOT NULL AND t_start < ?",
                    (cutoff,),
                )
            ]
            total = self._db.execute(
                "SELECT COALESCE(SUM(audio_bytes), 0) FROM segments "
                "WHERE audio_path IS NOT NULL AND t_start >= ?",
                (cutoff,),
            ).fetchone()[0]
            if total > max_bytes:
                for r in self._db.execute(
                    "SELECT id, audio_path, audio_bytes FROM segments "
                    "WHERE audio_path IS NOT NULL AND t_start >= ? ORDER BY t_start",
                    (cutoff,),
                ):
                    if total <= max_bytes:
                        break
                    removed.append((r["id"], r["audio_path"]))
                    total -= r["audio_bytes"]
            with self._tx() as db:
                db.executemany(
                    "UPDATE segments SET audio_path = NULL, audio_bytes = 0 WHERE id = ?",
                    [(i,) for i, _ in removed],
                )
        self._unlink_audio(rel for _, rel in removed)
        if removed:
            event(log, "audio_pruned", files=len(removed))
        return len(removed)


MAX_DAYS = 3660  # days ``Store.days`` lists at most: ten years, whatever a wrong clock wrote
DIGESTS_KEPT = 200  # summaries kept at most, the newest (``Store.add_digest``)
# What a summary's answer holds beyond the list's fields, kept whole in ``digests.details``.
DIGEST_DETAILS = (
    "points",
    "sources",
    "alerts",
    "unread",
    "model",
    "timings",
    "where",
    "online",
    "place",
    "place_words",
    "leaves",
)
DIGEST_MODEL = "json_extract(details, '$.model') AS model"  # the model that wrote it, or null
DIGEST_LISTED = (
    "id, request_id, made_at, scheduled, kind, since, until, stations, names, language, "
    f"outcome, text, notice, counts, heard_on, privacy, {DIGEST_MODEL}"
)


def _digest_listed(row: sqlite3.Row) -> dict[str, Any]:
    """A kept summary as the list of past ones gives it."""
    since, until = row["since"], row["until"]
    counts = json.loads(row["counts"])
    return {
        "id": row["id"],
        "request_id": row["request_id"],
        "made_at": round(row["made_at"], 2),
        "scheduled": bool(row["scheduled"]),
        "kind": row["kind"],
        "language": row["language"],
        "stations": row["stations"].split(","),
        "names": json.loads(row["names"]),
        "window": {"since": since, "until": until, "minutes": round((until - since) / 60, 1)},
        "outcome": row["outcome"],
        "text": row["text"],
        "notice": row["notice"],
        "counts": counts,
        # Made by an AI model (``Digest.payload``): once the model was called for it.
        "ai_generated": bool(counts.get("calls")),
        "model": row["model"],
    }


def _digest_shown(row: sqlite3.Row, exports: Exports | None) -> bool:
    """Whether a kept summary may be given to whoever ``exports`` stands for (None: this
    machine): every station whose name or words it carries, and every class they were heard
    under, as for an alert's words (``Exports.quotes``)."""
    if exports is None:
        return True
    classes = row["privacy"].split(",") if row["privacy"] else []
    return exports.quotes({"stations": row["heard_on"].split(","), "privacy": classes})


def _day_spans(first: float, last: float, tz: tzinfo | None) -> list[tuple[str, float, float]]:
    """Each day in ``tz`` (this machine's zone when None) from the one ``first`` is in to the
    one ``last`` is in, at most ``MAX_DAYS`` of the latest: its date and when it starts and
    ends, in seconds since 1970. A day is 23 or 25 hours long when the clocks change."""

    def start(day: date) -> float:
        return datetime.combine(day, clock_time(), tzinfo=tz).timestamp()

    to = datetime.fromtimestamp(last, tz).date()
    day = max(datetime.fromtimestamp(first, tz).date(), to - timedelta(days=MAX_DAYS - 1))
    spans = []
    while day <= to:
        after = day + timedelta(days=1)
        spans.append((day.isoformat(), start(day), start(after)))
        day = after
    return spans


# The condition of the segments_class index, spelled the same in every query that should use it.
_PRUNED_BY_CLASS = "privacy <> 'broadcast'"
CATCH_SLACK_S = 0.5  # a catch's audio runs this far either side of its time above the noise


def _like_literal(text: str) -> str:
    """``text`` for a LIKE pattern with ``ESCAPE '\\'``, its wildcards (% and _) escaped."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _exports_sql(exports: Exports | None, table: str = "s") -> tuple[str, list[Any]]:
    """SQL conditions on ``table`` (segments as ``s``, or catches) for rows that may leave this
    machine (``Exports.heard``); none for None, which is this machine reading its own store."""
    if exports is None:
        return "", []
    stations, classes = sorted(exports.stations), sorted(exports.classes)
    return (
        f" AND {table}.station_id IN ({','.join('?' * len(stations))})"
        f" AND ({table}.privacy IS NULL OR {table}.privacy IN ({','.join('?' * len(classes))}))",
        [*stations, *classes],
    )


def _window_sql(
    station_ids: list[str] | None,
    since: float | None,
    until: float | None,
    exports: Exports | None = None,
) -> tuple[str, list[Any]]:
    """SQL conditions on ``s`` (segments) for a set of stations and a time range, and for what
    may leave this machine when ``exports`` is given."""
    where, args = _exports_sql(exports)
    if since is not None:
        where += " AND s.t_start >= ?"
        args.append(since)
    if until is not None:
        where += " AND s.t_start <= ?"
        args.append(until)
    if station_ids:
        where += f" AND s.station_id IN ({','.join('?' * len(station_ids))})"
        args.extend(station_ids)
    return where, args


class AudioArchive:
    """Speech audio as Opus files (~2.5 KB/s at 20 kbit/s), bounded by age and total size.

    Encoding runs on its own thread through an ffmpeg subprocess (ffmpeg is GPL, so never
    in-process); if it falls behind, utterances are skipped rather than queued without bound.
    """

    def __init__(
        self,
        root: Path,
        *,
        max_bytes: int = 2 * GB,  # as Finder counts it, as Health does
        max_age_days: float = 7.0,
        bitrate: str = "20k",
        ffmpeg: str = "ffmpeg",
        prune_every_s: float = 300.0,
    ) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.max_age_s = max_age_days * 86400
        self._bitrate = bitrate
        self._ffmpeg = ffmpeg
        self._prune_every_s = prune_every_s
        self._next_prune = 0.0
        self.enabled = True  # False: keep pruning what is there, record nothing new
        # A file not written for want of space: the store says it once (``Store.cant_keep``).
        self.on_full: Callable[[], None] | None = None
        self._failing = False  # a save failed (not for room) and none has worked since: said
        self._q: queue.Queue[tuple[Any, ...] | None] = queue.Queue(maxsize=64)
        self.skipped = 0
        self._thread = threading.Thread(target=self._worker, daemon=True, name="audio-archive")
        self._thread.start()

    def submit(
        self,
        segment_id: int,
        station_id: str,
        t_start: float,
        samples: np.ndarray,
        on_saved: Callable[[int, str, int], None],
    ) -> None:
        day = time.strftime("%Y-%m-%d", time.localtime(t_start))
        rel = f"{station_id}/{day}/{segment_id}.ogg"
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        try:
            self._q.put_nowait((rel, pcm, segment_id, on_saved))
        except queue.Full:
            self.skipped += 1
            event(log, "drop", level=logging.WARNING, stage="audio_archive", station=station_id)

    def prune_soon(self) -> None:
        self._next_prune = 0.0

    def maybe_prune(self, store: Store) -> None:
        now = time.monotonic()
        if now >= self._next_prune:
            self._next_prune = now + self._prune_every_s
            store.prune_audio(max_bytes=self.max_bytes, max_age_s=self.max_age_s)

    def decode(self, path: Path) -> bytes:
        """The file back as s16le mono PCM at SAMPLE_RATE (for the page's player)."""
        cmd = [
            self._ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-i",
            str(path),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "pipe:1",
        ]
        return subprocess.run(cmd, capture_output=True, check=True, timeout=30).stdout

    def close(self) -> None:
        with contextlib.suppress(queue.Full):
            self._q.put(None, timeout=5)
        self._thread.join(timeout=10)

    def _worker(self) -> None:
        while (item := self._q.get()) is not None:
            rel, pcm, segment_id, on_saved = item
            path = self.root / rel
            cmd = [
                self._ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "s16le",
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                self._bitrate,
                "-application",
                "voip",
                str(path),
            ]
            try:
                # Inside the try: a full or read-only disk costs this utterance its audio, not
                # the thread, which also prunes and so is what frees the space again.
                path.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(cmd, input=pcm, capture_output=True, check=True, timeout=60)
                self._failing = False
                on_saved(segment_id, rel, path.stat().st_size)
            except (subprocess.SubprocessError, OSError) as e:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)  # what ffmpeg began, never a half file
                said = getattr(e, "stderr", None) or b""
                if self.on_full is not None and (disk_full(e) or b"No space left" in said):
                    self.on_full()  # not a line at each utterance
                elif not self._failing:  # its disk gone, say: once, until a save works again
                    self._failing = True
                    log.warning("could not archive audio for segment %s: %s", segment_id, e)
            except Exception:
                log.exception("audio archive callback failed for segment %s", segment_id)
