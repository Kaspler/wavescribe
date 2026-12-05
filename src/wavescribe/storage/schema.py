# SPDX-License-Identifier: Apache-2.0
"""The store's schema: its tables, triggers and indexes, its version, and the one upgrade that
brings an older store up to it."""

from __future__ import annotations

import logging
import sqlite3

from wavescribe.log import event

log = logging.getLogger("wavescribe.store")  # its events are the store's, as they always were

SCHEMA_VERSION = 18  # 2: transcripts.flags; 3: alerts; 4: deliveries, alerts.kind/reason;
# 5: segments.privacy; 6: the class on every row, alerts.privacy; 7: catches, segments.freq_hz;
# 8: outbox, deliveries.delivery and after_restart; 9: alerts.checked; 10: achievements;
# 11: marks; 12: marks.let_go; 13: digests; 14: radio_events; 15: alerts.spans and exact_words;
# 16: marks.ignored; 17: alerts.place; 18: marks.sound
# Beside the schema, in ``meta``: the version of Wavescribe that last opened the store
# (``written_by``), so an older one that can't read it can say which to use (``NewerData``).

# The condition of the segments_class index, spelled the same in every query that should use it.
_PRUNED_BY_CLASS = "privacy <> 'broadcast'"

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
    kind TEXT NOT NULL,                 -- writing|seen|said|overload|gain_lowered|unplugged|busy|
                                        -- stalled|failed
    t_start REAL NOT NULL,
    t_end REAL NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,   -- transmissions or finds in the span
    freq_hz INTEGER,
    band TEXT,
    privacy TEXT,                       -- NULL: a receiver's own event, which has no class
    receiver TEXT,
    station_id TEXT,
    how TEXT,                           -- seen, said: wide|narrow|am; writing: text|listen
    lo_hz INTEGER,                      -- overload: the receiver's window then;
                                        -- gain_lowered: the window
    hi_hz INTEGER,
    level REAL                          -- overload: the worst share of samples clipped;
                                        -- gain_lowered: the gain it stepped down to, dB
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
