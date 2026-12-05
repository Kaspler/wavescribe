// The shapes /api/state and /api/events send (src/wavescribe/web/server.py, events.py).
import type { KindNames, KindRules } from "./kinds";
import type { Brief } from "./jobs";
import type { Drops, Lag, Load } from "./behind";
import type { InputBrief, LiveInput } from "./inputs";
import type { Trial } from "./trials";

export type Severity = "low" | "medium" | "high" | "critical";
export const SEVERITIES: Severity[] = ["low", "medium", "high", "critical"];

export interface Station {
  id: string;
  name: string;
  language: string;
  translate_to: string[];
  priority: number;
  available: boolean;
  reason: string | null;
  running: boolean;
  asr_model: string | null;
  transcribe: boolean; // false: listened to, not written down
  /** Started only to play, for this run: not written down until started again without it. Absent
   * from servers that can't start a station that way. */
  listen_only_run?: boolean;
  kind: string;
  disabled: boolean;
  fm_mhz?: number[];
  /** The kind of radio it counts as (broadcast, amateur, utility, private…); streams are
   * broadcast. */
  privacy?: string;
  /** Set after a change of region would make the station's kind of radio less strict: it keeps
   * `privacy` until the operator confirms, and this is what the region says. */
  privacy_region?: string;
  /** Its receiver's id; null for a stream or another machine's station. */
  device?: string | null;
  /** A watch: every channel of a band (its id) or of a range in MHz, each line with its own. */
  watch?: string | [number, number] | null;
  /** The languages a watch or a station in language "auto" expects ([]: any the model tells);
   * null for a station in one language. */
  languages?: string[] | null;
  /** Why its receiver doesn't hear it where that is tuned now, as a sentence; null when it does. */
  out_of_reach?: string | null;
  /** Where starting it moves its receiver, while it is out of reach; null when no centre hears
   * it, or it isn't out of reach. */
  reach_center_mhz?: number | null;
  /** A radio of the person's own, heard through a sound input (kind "input"): by cable or by
   * microphone, and whether its sound is kept and played (never a microphone's). Null for any
   * other station, absent from an older server. */
  input?: InputBrief | null;
}

export interface Hit {
  rule: string;
  severity: Severity;
  spans: [number, number][];
  /** The alert this hit raised or joined, when it raised one. */
  alert?: number;
}

export interface Utterance {
  id: number | null;
  key: string;
  station: string;
  /** Null when the store holds no finite time for it. */
  t_start: number | null;
  duration: number;
  language: string | null;
  text: string;
  translations: Record<string, string>;
  pending: string[];
  final: boolean;
  audio: boolean;
  flags?: string[];
  hits?: Hit[];
  /** Where it was heard: the channel a watch caught it on, or a radio station's own frequency
   * (null for a stream); the band plan's id for it (null off the plan) and its number in that
   * band's channel list (null where the band has none); and the plan's name for it, said only
   * where the page has none (reading/channels.ts). */
  freq_hz?: number | null;
  band?: string | null;
  channel?: number | null;
  label?: string | null;
  /** Caught on the air: heard of open radio by something that isn't a station here, so read in
   * that feed rather than a station's column (lib/caught.ts). */
  caught?: boolean;
}

export interface Alert {
  id: number;
  rule: string;
  severity: Severity;
  first_at: number;
  last_at: number;
  stations: string[];
  language: string;
  quote: string;
  terms: string[];
  mentions: number;
  segment_id: number | null;
  status: string;
  actions?: Record<string, string | number> & { covered_by?: number };
  /** When its delivery last reached someone, once its actions (a voice among them) were done. */
  delivered_at?: number | null;
  kind: string;
  reason: string | null;
  /** A rule with a check by the LLM: true when it confirmed the match, false when it couldn't
   * answer (the alert was raised without it, and `reason` says why and at what severity), null
   * or absent when nothing was checked. */
  checked?: boolean | null;
  /** Where in `quote` the words that made it match are, [start, end) in code points: a keyword's,
   * or the exact words a rule in words relied on. Empty when the quote isn't the line. */
  spans?: [number, number][];
  /** A rule in words: true when `spans` are its model's own words, false when it gave none that
   * are in the line (nothing is marked, and the alert says so); null for other rules and rows
   * from before it was kept. */
  exact_words?: boolean | null;
  summaries: Record<string, string>;
  /** What this event changed; live events only (lib/alerts.ts). */
  change?: "new" | "escalated" | "reminder" | "ended" | "update";
  /** The page's own note of a quiet change since the alert was announced: still being
   * mentioned, or over. */
  lately?: "reminder" | "ended";
  /** Where the model that raised or checked it ran, kept as it was then (lib/jobs.ts, Placed);
   * absent when no model had a part in it, and on older alerts. */
  place?: string | null;
  place_words?: string | null;
  leaves?: boolean | null;
}

/** A receiver overloaded by a transmitter close by, as the server reports it: when it was last
 * seen (epoch seconds), where the transmitter was, and what to do, in its own words. */
export interface Overload {
  t: number;
  /** The channel it was caught on (`on_channel` true); off the channels, the transmitter's own
   * frequency to the kHz, where nothing was caught; null where that isn't clear or known. */
  freq_hz: number | null;
  /** Whether the transmitter was on one of the watch's channels: true, false, or null where no
   * one channel stood out, and for the hand tuner, which doesn't say. */
  on_channel: boolean | null;
  message: string;
}

/** One running station as the pipeline reports it. */
export interface Live {
  connected: boolean;
  reconnects: number;
  /** Seconds since audio last arrived from its source; null when none has yet. */
  last_data_age?: number | null;
  in_speech: boolean;
  /** The music gate dropped its last utterance as a song, and it is still playing or just ended. */
  music: boolean;
  /** Seconds since an utterance last passed the gate (since it was started, when none has). */
  quiet_s: number;
  level: number;
  stopping: boolean;
  signal_db?: number | null;
  clipped?: number;
  remote?: boolean;
  /** FM: what the station sends about itself (RDS). */
  rds?: Record<string, unknown> | null; // as the server sends it; lib/rds.ts reads it (rdsOf)
  /** Walkie-talkie, aircraft and amateur channels: whether anyone is transmitting. */
  squelch_open?: boolean | null;
  /** A watch deaf across its whole window for 3 s or more: what keeps it from catching, in the
   * server's words, and why, a transmitter close by overloading the receiver or noise. */
  warning?: string | null;
  deaf?: "overload" | "interference" | null;
  /** A watch's last overload, while it lasts and for 10 minutes after (lib/overload.ts). */
  overload?: Overload | null;
  /** Why its capture failed, while it is down, and how soon it is tried again. */
  error?: string;
  retry_in_s?: number;
  /** How far its text and translation are behind the radio, and what was skipped in the last
   * 10 minutes to keep up (lib/behind.ts). */
  behind_s?: Partial<Lag> | null;
  dropped?: Partial<Drops> | null;
  /** While its translation is paused because the machine fell behind: since when, the lines left
   * untranslated since, and the server's sentence (lib/later.ts). */
  translation_paused?: { since: number; lines: number; message: string } | null;
  /** A radio of your own: its input's live level, and why it hears nothing (lib/inputs.ts). */
  input?: LiveInput["input"];
}

export interface Status {
  ready: boolean;
  /** Files that couldn't be read at start (manage/damaged.ts). */
  damaged_files?: unknown;
  asr_queue?: number;
  mt_queue?: number;
  asr_busy?: number;
  mt_busy?: number;
  dropped?: Record<string, number>;
  /** Whether this machine keeps up with every running station. */
  load?: Load | null;
  /** How listening stands; "problem" while nothing (or not everything) can be heard, and why in
   * `problem`, one plain sentence. Absent from an older server. */
  state?: "listening" | "paused" | "loading" | "problem";
  problem?: string | null;
  /** Changes whenever a station is added, changed or removed. */
  stations_rev?: number | string;
  stations: Record<string, Live>;
  /** All listening paused on this machine (POST /api/v1/pause), and since when (epoch s). */
  paused?: boolean;
  paused_since?: number | null;
  /** What plays by hand (the ear: GET /api/v1/radio/ear's answer), on this machine only: null when
   * nothing does, absent from a server without it and on another machine. */
  ear?: Record<string, unknown> | null;
  /** Internet addresses heard before anyone keeps them (Hear it): this machine's only, as
   * `trialsOf` reads them (lib/trials.ts). */
  trials?: Trial[];
  /** Where the assistant runs, in brief (lib/jobs.ts): the header's mark when what it is sent
   * leaves this Mac. Absent from a server without it, null on one without an assistant. */
  jobs?: { assistant?: Brief } | null;
  /** A station on a microphone runs: the header says so on every page. */
  microphone_on?: boolean;
}

export interface PageState {
  /** Every kind of radio's label, name and line (lib/kinds.ts); absent from an older server. */
  kind_names?: KindNames;
  /** What may be done with each kind now and what is kept of it (lib/kinds.ts); absent from an older server. */
  kind_rules?: KindRules;
  stations: Station[];
  can_control: boolean;
  store: boolean;
  mt_model: string | null;
  ask: string | null;
  /** Why Ask is off, as a code: no_store, no_llm, not_set_up, remote_off, or unavailable. */
  ask_code?: string | null;
  /** Why summaries (POST /api/v1/digest) can't be had here, or null when they can, and why as a
   * code: no_store, no_llm, not_set_up, remote_off, or unavailable. */
  digest?: string | null;
  digest_code?: string | null;
  noncommercial: string[];
  audio_rate: number;
  recent: Utterance[];
  /** Caught on the air's newest lines, oldest first; absent from servers that have no such feed. */
  caught?: Utterance[];
  alerts: Alert[];
  /** The languages (primary subtags) in which a rule that listens for topics has a word list;
   * null when no rule that is on listens for topics, or alerts are off (reading/rulesNote.ts). */
  topic_languages?: string[] | null;
  /** How a command is typed in this install: "uv run wavescribe" or "wavescribe". */
  invocation?: string | null;
  status: Status;
  node: { name: string; url: string };
  manage: boolean;
}

export interface SearchHit {
  id: number;
  station: string;
  t_start: number | null;
  language: string;
  field: string;
  field_lang: string;
  snippet: string;
  text: string;
  translations: Record<string, string>;
  audio: boolean;
  /** The line's flags, as a transcript line has them ("weak": heard through hiss). */
  flags?: string[];
}
