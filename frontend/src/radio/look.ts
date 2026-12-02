// Look around (#/radio/look): the free receivers sweep the groups of bands chosen, and what they
// find shows on the dial and in each band's list. Its words and its reading of the server's look
// (GET /api/manage/radio/look) and of the radio view's groups. Plain functions, so they can be
// tested without a page. Groups are keyed by their id and named as the server names them, in
// the order the radio view gives them.
import { keptNothing, quiet, type Rules } from "./offers";

/** Where the chooser is, and Radio itself. */
export const LOOK_HASH = "#/radio/look";

/** A group of bands to look around in, as the radio view gives it. Choosing one asks nothing: a
 * sweep finds where signals are, never what they carry. */
export interface LookGroup {
  id: string;
  name: string;
  classes: string[];
}

/** Where a look looks, as the radio view gives it (`look_around`). */
export interface LookAround {
  /** The groups chosen; null until chosen (then `default`). */
  groups: string[] | null;
  default: string[];
  looked: string[];
  not_looked: string[];
  /** Why the choice can't be used now (a region changed since), or null. */
  refused: { error: string; code: string } | null;
  /** The receivers a look would take now. */
  free: string[];
  /** The receivers it skips, set aside for another program (an older server: none). */
  set_aside: string[];
  /** How long it would take on them; null when none is free or it can't tell yet. */
  estimate_s: number | null;
  /** What kind of time that is: at most (no FM station heard yet, so naming them is reckoned as
   * for a full band) or about (from what was heard); null without one, or from a server that
   * doesn't say, whose estimate reads as about. */
  estimate_kind: EstimateKind;
}

export type EstimateKind = "at_most" | "about" | null;
const kindOfEstimate = (k: unknown): EstimateKind => (k === "at_most" || k === "about" ? k : null);

export type LookPhase = "starting" | "looking" | "walking" | "waiting" | "done" | "error";

/** A find as the walk sees it at a window: where, how far it is identified (`rung`, the ladder's:
 * 1 where, 2 shape, 3 sound, 4 what it is), what its next rung waits on (the ladder's word:
 * "probing" while it is listened to; null for nothing), when last seen. */
export interface WalkFind {
  mhz: number;
  rung: number;
  waits: string | null;
  last_seen: number | null;
}

/** A receiver the walk has at a window now: where (centre and width) since when, and the finds
 * there. */
export interface WalkAt {
  receiver: string;
  center_mhz: number;
  span_mhz: number;
  since: number | null;
  finds: WalkFind[];
}

/** A place asked to be checked again (POST /radio/look with `places`): seen there or not (null
 * until visited), how far identified, what it waits on. */
export interface WalkPlace {
  mhz: number;
  seen: boolean | null;
  rung: number;
  waits: string | null;
}

/** The walk (POST /radio/look with `walk`): one receiver moved window by window, its own
 * waterfall live; how many windows of how many, how long it is expected to take and what is left,
 * and where each receiver is now. */
export interface Walk {
  windows_done: number;
  windows_total: number;
  expected_s: number | null;
  left_s: number | null;
  at: WalkAt[];
  places: WalkPlace[];
}

export interface LookRun {
  /** Its edges; null where the server gives none (never expected of a stretch, but nothing
   * breaks on one: it isn't listed, lit or counted). */
  lo_mhz: number | null;
  hi_mhz: number | null;
  bands: string[];
  state: "waiting" | "sweeping" | "naming" | "done" | "left_out" | "unswept" | "handed_on";
  receiver: string | null;
}

export interface LookFind {
  freq_hz: number;
  mhz: number;
  snr_db: number;
  band: string | null;
  label: string | null;
  mode: string | null;
  privacy: string;
  spur: boolean;
  rds?: { ps?: string | null } | null;
  /** Its channel on a channelled band (then `label` names it, "…, channel 16"); null elsewhere. */
  channel?: number | null;
  /** The few words a label shows after its frequency, as a mark's ladder gives them; null for a
   * kind of radio not confirmed, and where there are none. */
  short: string | null;
}

/** A finished stretch's spectrum: the strongest level each frequency reached while swept. */
export interface Spectrum {
  start_mhz: number;
  stop_mhz: number;
  db: number[];
}

/** A look, running or ended, as GET /api/manage/radio/look gives it. */
export interface Look {
  phase: LookPhase;
  error: string | null;
  what: string;
  looked: string[];
  not_looked: string[];
  started: number;
  seconds: number;
  estimate_s: number | null;
  estimate_kind: EstimateKind;
  /** What is left of it now, as the server learns it (naming once its listens are counted, a
   * stretch handed on); null while it holds no receiver. */
  left_s: number | null;
  left_kind: EstimateKind;
  swept: number;
  runs_done: number;
  runs_total: number;
  runs: LookRun[];
  /** The receivers it holds: sweeping, naming stations, or being let go (`letting_go`: nothing
   * left in its reach, on its way out, with no edges and no bands). */
  receivers: (LookRun & { id: string; phase: "sweep" | "rds" | "letting_go" })[];
  found: Record<string, number>;
  signals: LookFind[];
  /** Each stretch's spectrum (as `runs`), null until it is done. */
  spectra: (Spectrum | null)[];
  gave_up: { receiver: string; for: string[]; at: number }[];
  /** The receivers whose sweep of radio stations found nothing in this look (sorted): barred
   * from that stretch, another took it; the note says so, and to check the antenna. */
  heard_nothing: string[];
  note: string | null;
  /** The receivers it was asked to look with (`receivers` on POST /radio/look: Look around with A
   * alone); null for every free one. */
  chosen: string[] | null;
  /** The walk, where it walks; null otherwise and from a server without it. */
  walk: Walk | null;
}

const arr = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
const strs = (v: unknown): string[] =>
  arr<unknown>(v).filter((x): x is string => typeof x === "string");
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

export function groupsOf(raw: unknown): LookGroup[] {
  return arr<Record<string, unknown>>(raw)
    .filter((g) => g && typeof g.id === "string")
    .map((g) => ({
      id: g.id as string,
      name: typeof g.name === "string" ? g.name : (g.id as string),
      classes: strs(g.classes),
    }));
}

export function lookAroundOf(raw: unknown): LookAround | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>,
    refused = r.refused as Record<string, unknown> | null;
  return {
    groups: Array.isArray(r.groups) ? strs(r.groups) : null,
    default: strs(r.default),
    looked: strs(r.looked),
    not_looked: strs(r.not_looked),
    refused:
      refused && typeof refused.error === "string"
        ? { error: refused.error, code: String(refused.code ?? "") }
        : null,
    free: strs(r.free),
    set_aside: strs(r.set_aside),
    estimate_s: num(r.estimate_s),
    estimate_kind: kindOfEstimate(r.estimate_kind),
  };
}

export function spectrumOf(raw: unknown): Spectrum | null {
  const s = raw as Partial<Spectrum> | null;
  if (
    !s ||
    typeof s.start_mhz !== "number" ||
    typeof s.stop_mhz !== "number" ||
    !Array.isArray(s.db) ||
    s.db.length < 2
  )
    return null;
  return {
    start_mhz: s.start_mhz,
    stop_mhz: s.stop_mhz,
    db: s.db.filter((x) => typeof x === "number"),
  };
}

const PHASES: LookPhase[] = ["starting", "looking", "walking", "waiting", "done", "error"];

function walkOf(raw: unknown): Walk | null {
  if (!raw || typeof raw !== "object") return null;
  const w = raw as Record<string, unknown>;
  const finds = (v: unknown): WalkFind[] =>
    arr<Record<string, unknown>>(v)
      .filter((f) => f && num(f.mhz) != null)
      .map((f) => ({
        mhz: num(f.mhz)!,
        rung: num(f.rung) ?? 0,
        waits: typeof f.waits === "string" ? f.waits : null,
        last_seen: num(f.last_seen),
      }));
  return {
    windows_done: num(w.windows_done) ?? 0,
    windows_total: num(w.windows_total) ?? 0,
    expected_s: num(w.expected_s),
    left_s: num(w.left_s),
    at: arr<Record<string, unknown>>(w.at)
      .filter((a) => a && typeof a.receiver === "string" && num(a.center_mhz) != null)
      .map((a) => ({
        receiver: a.receiver as string,
        center_mhz: num(a.center_mhz)!,
        span_mhz: num(a.span_mhz) ?? 2.28,
        since: num(a.since),
        finds: finds(a.finds),
      })),
    places: arr<Record<string, unknown>>(w.places)
      .filter((p) => p && num(p.mhz) != null)
      .map((p) => ({
        mhz: num(p.mhz)!,
        seen: typeof p.seen === "boolean" ? p.seen : null,
        rung: num(p.rung) ?? 0,
        waits: typeof p.waits === "string" ? p.waits : null,
      })),
  };
}

/** A stretch's edges as numbers, or null; its bands a list. */
const edged = <T extends LookRun>(r: T): T => ({
  ...r,
  lo_mhz: num(r.lo_mhz),
  hi_mhz: num(r.hi_mhz),
  bands: strs(r.bands),
});

/** A stretch with both edges, the low one first. */
export const hasEdges = (r: LookRun): r is LookRun & { lo_mhz: number; hi_mhz: number } =>
  r.lo_mhz != null && r.hi_mhz != null && r.hi_mhz > r.lo_mhz;

export function lookOf(raw: unknown): Look | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  if (!PHASES.includes(r.phase as LookPhase)) return null;
  const found: Record<string, number> = {};
  for (const [k, v] of Object.entries((r.found as Record<string, unknown>) || {}))
    if (typeof v === "number") found[k] = v;
  return {
    phase: r.phase as LookPhase,
    error: typeof r.error === "string" ? r.error : null,
    what: typeof r.what === "string" ? r.what : "",
    looked: strs(r.looked),
    not_looked: strs(r.not_looked),
    started: num(r.started) ?? 0,
    seconds: num(r.seconds) ?? 0,
    estimate_s: num(r.estimate_s),
    estimate_kind: kindOfEstimate(r.estimate_kind),
    swept: Math.min(Math.max(num(r.swept) ?? 0, 0), 1),
    left_s: num(r.left_s),
    left_kind: kindOfEstimate(r.left_kind),
    runs_done: num(r.runs_done) ?? 0,
    runs_total: num(r.runs_total) ?? 0,
    runs: arr<LookRun>(r.runs).map(edged),
    receivers: arr<Look["receivers"][number]>(r.receivers)
      .filter((x) => x && typeof x.id === "string")
      .map(edged),
    found,
    signals: arr<LookFind>(r.signals)
      .filter((s) => s && typeof s.freq_hz === "number")
      .map((s) => ({
        ...s,
        short: typeof s.short === "string" && s.short.trim() ? s.short.trim() : null,
      })),
    spectra: arr<unknown>(r.spectra).map(spectrumOf),
    gave_up: arr(r.gave_up),
    heard_nothing: [...new Set(strs(r.heard_nothing))].sort(),
    note: typeof r.note === "string" && r.note.trim() ? r.note.trim() : null,
    chosen: Array.isArray(r.chosen) ? strs(r.chosen) : null,
    walk: walkOf(r.walk),
  };
}

/** Where each receiver the walk has is now, by id: the window it is at, how many windows of how
 * many (this one counted), and the finds there; none unless the look walks. */
export function walkingAt(
  l: Look | null,
): Record<string, { center_mhz: number; n: number; of: number; finds: WalkFind[] }> {
  const out: Record<string, { center_mhz: number; n: number; of: number; finds: WalkFind[] }> = {};
  if (!l || l.phase !== "walking" || !l.walk) return out;
  const w = l.walk;
  for (const a of w.at)
    out[a.receiver] = {
      center_mhz: a.center_mhz,
      n: Math.min(w.windows_done + 1, w.windows_total || w.windows_done + 1),
      of: w.windows_total,
      finds: a.finds,
    };
  return out;
}

/** A receiver's scan, as the radio view's `scan` says it: which receiver, what and where it
 * sweeps, how far it has got, its spectrum once it has one and what it found. */
export interface ScanJob {
  device: string;
  what: string;
  start_mhz: number;
  stop_mhz: number;
  phase: string;
  done: number;
  total: number;
  /** When it started (seconds): which scan it is. */
  started: number;
  spectrum: Spectrum | null;
  signals: LookFind[];
}

export function scanJobOf(raw: unknown): ScanJob | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>,
    lo = num(r.start_mhz),
    hi = num(r.stop_mhz);
  if (typeof r.device !== "string" || lo == null || hi == null || !(hi > lo)) return null;
  return {
    device: r.device,
    what: typeof r.what === "string" ? r.what : "",
    start_mhz: lo,
    stop_mhz: hi,
    phase: typeof r.phase === "string" ? r.phase : "starting",
    done: num(r.done) ?? 0,
    total: num(r.total) ?? 0,
    started: num(r.started) ?? 0,
    spectrum: spectrumOf(r.spectrum),
    signals: arr<LookFind>(r.signals)
      .filter((s) => s && typeof s.freq_hz === "number")
      .map((s) => ({
        ...s,
        short: typeof s.short === "string" && s.short.trim() ? s.short.trim() : null,
      })),
  };
}

/** A look still at it: starting, sweeping, walking, or waiting for a receiver to come free. */
export const isLooking = (l: Look | null | undefined): boolean =>
  !!l &&
  (l.phase === "starting" ||
    l.phase === "looking" ||
    l.phase === "walking" ||
    l.phase === "waiting");

/** "B", "B and C", "A, B and C". */
export function letters(ids: readonly string[]): string {
  const L = ids.map((x) => x.toUpperCase());
  return L.length <= 1 ? (L[0] ?? "") : `${L.slice(0, -1).join(", ")} and ${L[L.length - 1]}`;
}

/** A count of halves in words: 3 → "1½", 4 → "2". */
const halves = (n: number) => `${Math.floor(n / 2) || ""}${n % 2 ? "½" : ""}`;

/** How long, from seconds, in words on the scale a person says it: "A few seconds.", "About half
 * a minute.", "About 1½ minutes.", "About 4 minutes.", "About 2 hours."; where the server reckons
 * it at most, "Up to about 1½ minutes."; nothing at all where the server can't tell (null). */
export function aboutWords(s: number | null | undefined, kind: EstimateKind = null): string | null {
  if (s == null || !Number.isFinite(s) || s < 0) return null;
  const h = Math.round(s / 30),
    m = Math.round(s / 60);
  const t =
    s < 15
      ? "a few seconds"
      : `about ${h === 1 ? "half a minute" : h === 2 ? "a minute" : h < 6 ? `${halves(h)} minutes` : m < 90 ? `${m} minutes` : `${halves(Math.round(s / 1800))} hours`}`;
  return kind === "at_most" ? `Up to ${t}.` : `${t[0].toUpperCase()}${t.slice(1)}.`;
}

/** The look's state at the head of the dial, in one line: who looks (each receiver it sweeps
 * with, and each the radio view says it holds: `held`), or what it waits for; and each receiver
 * whose lane still shows the stretch it finished (`done`, sweep.ts) said to be done with it, so
 * the line names every receiver the scale shows in the look. */
export function lookingWords(
  l: Look,
  held: readonly string[] = [],
  done: readonly string[] = [],
): string {
  if (l.phase === "waiting") return "Waiting for a receiver to come free.";
  // one being let go is on its way out: not named, though the radio view still says it holds it
  const going = new Set(l.receivers.filter((r) => r.phase === "letting_go").map((r) => r.id));
  const who = [...new Set([...l.receivers.map((r) => r.id), ...held])]
    .filter((id) => !going.has(id))
    .sort();
  const over = [...new Set(done)].filter((id) => !who.includes(id)).sort();
  const doneWords = over.length
    ? `${letters(over)} ${over.length === 1 ? "is" : "are"} done with ${over.length === 1 ? "its stretch" : "their stretches"}.`
    : null;
  if (l.phase === "starting" || (!who.length && !doneWords)) return "Starting to look around.";
  if (!who.length) return doneWords!;
  return `Looking around with ${letters(who)}.${doneWords ? ` ${doneWords}` : ""}`;
}

/** What is left of it, where the server can tell: what it says is left now (its sweeps by how
 * far they have got, then naming by the listens left), else its estimate less the time taken;
 * while a receiver names stations, said so first, so a minute of naming never reads as a
 * countdown run out. */
export function leftWords(l: Look): string | null {
  // the walk says its own: what is left of it, else how long it is expected to take
  if (l.phase === "walking" && l.walk) {
    const w = l.walk;
    if (w.left_s != null) return aboutWords(w.left_s, "about")?.replace(/\.$/, " left.") ?? null;
    return w.expected_s != null
      ? (aboutWords(w.expected_s, "about")?.replace(/^About/, "Takes about") ?? null)
      : null;
  }
  if (l.phase !== "looking") return null;
  const now = l.left_s != null;
  if (!now && l.estimate_s == null) return null;
  const s = now ? l.left_s! : Math.max(l.estimate_s! - l.seconds, 0);
  const left = aboutWords(s, now ? l.left_kind : l.estimate_kind)?.replace(/\.$/, " left.") ?? null;
  const naming = l.receivers.some((r) => r.phase === "rds");
  return naming && left ? `Naming the stations found. ${left}` : left;
}

/** What is left of it as a label on its line: "about 1 min left", "a few seconds left", "takes
 * about 1 min" as a walk begins (before it can tell what is left), "naming the stations found ·
 * about 2 min left" while a receiver names them; null where the server can't tell. */
export function leftLabel(l: Look): string | null {
  const span = (s: number) =>
    s < 15
      ? "a few seconds"
      : s < 5400
        ? `about ${Math.max(1, Math.round(s / 60))} min`
        : `about ${Math.round(s / 3600)} h`;
  if (l.phase === "walking" && l.walk) {
    const w = l.walk;
    return w.left_s != null
      ? `${span(w.left_s)} left`
      : w.expected_s != null
        ? `takes ${span(w.expected_s)}`
        : null;
  }
  if (l.phase !== "looking") return null;
  const now = l.left_s != null;
  if (!now && l.estimate_s == null) return null;
  const s = now ? l.left_s! : Math.max(l.estimate_s! - l.seconds, 0);
  const left = `${(now ? l.left_kind : l.estimate_kind) === "at_most" ? `up to ${span(s).replace(/^about /, "")}` : span(s)} left`;
  return l.receivers.some((r) => r.phase === "rds") ? `naming the stations found · ${left}` : left;
}

/** The groups whose names read as plain words inside a sentence, so lower-cased there; the
 * others read as the names of a band and keep their capital ("3 on Ships"). */
const PLAIN = new Set(["broadcast", "walkie-talkies", "other"]);

/** A group's finds inside a sentence: "7 radio stations", "1 radio station", "3 on Ships",
 * "2 on Amateur radio", "4 on walkie-talkies and business radio", "5 on everything else": the
 * name as the server sends it, lower-cased where it reads as words rather than a name. */
export function countWords(g: Pick<LookGroup, "id" | "name">, n: number): string {
  if (g.id === "broadcast") {
    const many = g.name.toLowerCase();
    return n === 1 ? `1 ${many.replace(/s$/, "")}` : `${n} ${many}`;
  }
  return `${n} on ${PLAIN.has(g.id) ? g.name.toLowerCase() : g.name}`;
}

/** What a look found, in the radio view's order of groups: "Found 12: 7 radio stations, 3 on
 * Ships and 2 on Amateur radio", or with one group only "Found 6 radio stations" (foundSeps).
 * Null while it found nothing. Its own spurs aren't counted (the server's count leaves them out
 * too). */
export function foundWords(
  l: Look,
  groups: readonly LookGroup[],
): { total: number; parts: { id: string; words: string }[] } | null {
  const parts = groups
    .filter((g) => (l.found[g.id] ?? 0) > 0)
    .map((g) => ({ id: g.id, words: countWords(g, l.found[g.id]) }));
  const total = groups.reduce((n, g) => n + (l.found[g.id] ?? 0), 0);
  return total ? { total, parts } : null;
}

/** How the found line reads around its groups: what comes before the first ("Found 12: ", or
 * "Found " where one group found everything, which the total would only repeat), what goes
 * before each of the others (", ", and " and " before the last), and the full stop. */
export function foundSeps(f: { total: number; parts: readonly unknown[] }): {
  lead: string;
  before: (i: number) => string;
} {
  const n = f.parts.length;
  return {
    lead: n === 1 ? "Found " : `Found ${f.total}: `,
    before: (i) => (i === 0 ? "" : i === n - 1 ? " and " : ", "),
  };
}

/** The found line as plain text (what a screen reader and the tests read). */
export function foundText(f: { total: number; parts: readonly { words: string }[] }): string {
  const s = foundSeps(f);
  return `${s.lead}${f.parts.map((p, i) => s.before(i) + p.words).join("")}.`;
}

/** An ended look's line when it found nothing: plain, never a fault. */
export const NOTHING_FOUND = "Found nothing this time.";

/** What to try then. Radio stations are on all the time, so a look at them that found nothing
 * points at the antenna (My setup is offered beside it); other bands can be quiet for hours, which
 * Look around's note says (help/notes.ts), so there it is nothing. */
export function nothingAdvice(
  receivers: readonly string[],
  looked: readonly string[],
): string | null {
  if (!looked.includes("broadcast")) return null;
  return `Check ${receivers.length === 1 ? `${letters(receivers)}'s` : "each receiver's"} antenna and cable.`;
}

/** What an ended look says after what it found, beside the server's note: the page's own advice
 * (`advice`: the antenna, then the gain, or that quiet bands are quiet) where it found nothing,
 * and whether to offer My setup, where the antenna is checked. Where a receiver heard nothing on
 * radio stations, the note already says to check its antenna: never the advice too, only the way
 * there. Something found, or stopped or failed before anything was swept: neither. */
export function endedAdvice(l: Look, found: boolean): { advice: string | null; setup: boolean } {
  const quiet = !found && !(l.phase === "error" && l.error && l.error !== "cancelled");
  if (!quiet) return { advice: null, setup: false };
  if (l.heard_nothing.length) return { advice: null, setup: true };
  if (l.error === "cancelled" || l.runs_done <= 0) return { advice: null, setup: false };
  return { advice: nothingAdvice(sweptWith(l), l.looked), setup: l.looked.includes("broadcast") };
}

/** The stretches to list: one handed on to another receiver (`handed_on`), or one a receiver that
 * heard nothing there swept and another then took again, only as it ended (the later one); each
 * with its place in `runs` (and `spectra`). */
export function finalRuns(l: Pick<Look, "runs" | "heard_nothing">): { r: LookRun; i: number }[] {
  const out: { r: LookRun; i: number }[] = [];
  l.runs.forEach((r, i) => {
    const again =
      r.state === "handed_on" ||
      (!!r.receiver &&
        l.heard_nothing.includes(r.receiver) &&
        l.runs.some(
          (o, j) =>
            j > i &&
            o.receiver !== r.receiver &&
            o.bands.some((b) => r.bands.includes(b)) &&
            hasEdges(o) &&
            hasEdges(r) &&
            o.lo_mhz < r.hi_mhz &&
            r.lo_mhz < o.hi_mhz,
        ));
    if (!again) out.push({ r, i });
  });
  return out;
}

/** The receivers a look swept with: each stretch's, as the server last said. */
export const sweptWith = (l: Look) =>
  [...new Set(l.runs.map((r) => r.receiver).filter((x): x is string => !!x))].sort();

/** What a finished stretch found, beside its state: "6 found", "nothing found"; its own spurs
 * left out, a kind that stays quiet until hearing it is confirmed seen (offers.ts, `rules`). Null
 * for a stretch not done. */
export function stretchFound(l: Look, r: LookRun, rules: Rules | null | undefined): string | null {
  if (r.state !== "done" || !hasEdges(r)) return null;
  const here = l.signals.filter((s) => !s.spur && s.mhz >= r.lo_mhz && s.mhz <= r.hi_mhz);
  if (!here.length) return "nothing found";
  const seen = here.filter((s) => quiet(rules, s.privacy)).length,
    found = here.length - seen;
  return [found ? `${found} found` : "", seen ? `${seen} seen` : ""].filter(Boolean).join(", ");
}

/** Which band plan names the bands, in one quiet line: the region, and where it came from. */
const REGION_NAMES: Record<string, string> = {
  cept: "Europe (CEPT)",
  "1": "Africa, the Middle East and the rest of Region 1",
  "2": "the Americas (Region 2)",
  "3": "Asia and the Pacific (Region 3)",
  jp: "Japan",
};
const REGION_FROM: Record<string, string> = {
  config: ", from the stations file",
  zone: ", from this Mac's time zone",
  locale: ", from this Mac's region",
};
/** Where you are, as its detail says it: the band plan and where it was taken from ("band plan for
 * Europe (CEPT), from this Mac's region."), under the label "Where you are". */
export function regionWords(
  region: string | null | undefined,
  source: string | null | undefined,
): string | null {
  if (!region) return null;
  return `band plan for ${REGION_NAMES[region] ?? region}${(source && REGION_FROM[source]) || ""}.`;
}

/** A band's line in its own view, as the look stands there: here now and what so far, coming
 * later, or what it found and when (`at` writes the time). The finds of a kind that stays quiet
 * until hearing it is confirmed are seen, never found (offers.ts, `rules`); null where the look
 * doesn't sweep the band. */
export function bandLookLine(
  l: Look,
  band: { id: string; privacy: string },
  at: (t: number) => string,
  rules: Rules | null | undefined,
): string | null {
  const runs = l.runs.filter((r) => r.bands.includes(band.id) && r.state !== "handed_on");
  if (!runs.length) return null;
  const n = l.signals.filter((s) => s.band === band.id && !s.spur).length;
  const seen = quiet(rules, band.privacy),
    word = seen ? "seen" : "found";
  const none = seen ? "saw nothing here" : "found nothing here";
  if (isLooking(l)) {
    if (runs.some((r) => r.state === "sweeping" || r.state === "naming"))
      return `The look is here now: ${n} ${word} so far.`;
    if (runs.every((r) => r.state === "done"))
      return n ? `${n} ${word} by this look.` : `This look ${none}.`;
    return runs.some((r) => r.state === "waiting") ? "The look comes here later." : null;
  }
  if (!runs.some((r) => r.state === "done")) return null;
  return n
    ? `${n} ${word} by the look at ${at(l.started)}.`
    : `The look at ${at(l.started)} ${none}.`;
}

/** The stretches to light on the scale while a look runs: those done, the one being swept, and
 * those still to come; never those it leaves out. */
export function sweepOf(
  l: Look | null,
): { lo: number; hi: number; state: "done" | "now" | "wait" }[] {
  if (!l || !isLooking(l)) return [];
  return l.runs.flatMap((r) => {
    const state =
      r.state === "done"
        ? "done"
        : r.state === "sweeping" || r.state === "naming"
          ? "now"
          : r.state === "waiting"
            ? "wait"
            : null;
    return state && hasEdges(r) ? [{ lo: r.lo_mhz, hi: r.hi_mhz, state }] : [];
  });
}

/** What the look found that the dial counts in its bands while it runs, before each stretch's
 * finds are marked: every find of any kind, never its own spurs. */
export function lookCounted(
  l: Look | null,
): { mhz: number; band: string | null; privacy: string }[] {
  if (!l) return [];
  return l.signals
    .filter((s) => !s.spur)
    .map((s) => ({ mhz: s.mhz, band: s.band, privacy: s.privacy }));
}

/** A stretch of a look in plain words, by its state: who sweeps it, or why it isn't swept. */
export function stretchWords(r: LookRun): string {
  const who = r.receiver ? r.receiver.toUpperCase() : null;
  switch (r.state) {
    case "waiting":
      return "Waiting for a receiver";
    case "sweeping":
      return who ? `Being swept by ${who}` : "Being swept";
    case "naming":
      return who ? `Naming its stations, with ${who}` : "Naming its stations";
    case "done":
      return "Done";
    case "left_out":
      return "Left out: no receiver here reaches it";
    case "unswept":
      return "Not looked at: no receiver came free";
    case "handed_on":
      return who
        ? `Given to another receiver: ${who} heard too little here`
        : "Given to another receiver";
    default:
      return String(r.state);
  }
}

/** The groups ticked: the choice kept, else the default. */
export const chosenOf = (la: LookAround | null): string[] => (la ? (la.groups ?? la.default) : []);

/** What each group is, for someone curious: by its id, the name being the server's. */
export const GROUP_WHAT: Record<string, string> = {
  broadcast: "Music, news and talk from stations near you",
  aircraft: "Pilots and air traffic control",
  ships: "Ships, harbours and coast stations",
  amateur: "Licensed hobbyists talking to each other",
  weather: "Weather broadcasts",
  "walkie-talkies": "People nearby on handheld radios",
  other: "Remotes, sensors, digital broadcasts and phone masts",
};

/** The chooser's lead: what a look does, and which kinds' finds last only until Wavescribe stops,
 * as the server's table keeps them now (`rules`, offers.ts keptNothing), each named in a sentence
 * (`nameOf`: the server's, lib/kinds.ts). */
export function lookLead(
  nameOf: (kind: string) => string,
  rules: Rules | null | undefined,
): string {
  const brief = Object.keys(rules ?? {})
    .filter((k) => keptNothing(rules, k))
    .map(nameOf);
  const list =
    brief.length > 1 ? `${brief.slice(0, -1).join(", ")} or ${brief[brief.length - 1]}` : brief[0];
  return `Your free receivers sweep the bands you tick. Finds show on the scale${brief.length ? `; those on ${list} last until Wavescribe stops` : ""}.`;
}
export const KEPT_WIN = "Your stations always get a receiver back.";

/** The line under Look around for me: how long and with which receivers, which keep writing
 * what; nothing about time where the server can't tell. */
export function startWords(
  la: LookAround,
  writing: readonly { rx: string; names: string[] }[],
): string {
  const time = la.free.length ? aboutWords(la.estimate_s, la.estimate_kind) : null;
  const who = !la.free.length
    ? "No receiver is free just now: it waits for one."
    : time
      ? `${time.replace(/\.$/, "")} with ${letters(la.free)}.`
      : `With ${letters(la.free)}.`;
  // those set aside for another program are skipped, and said so
  const aside = la.set_aside ?? [],
    one = aside.length === 1;
  const skipped = aside.length
    ? `${letters(aside)} ${one ? "is" : "are"} set aside for another program, so ${one ? "it isn't" : "they aren't"} used.`
    : null;
  const keeps = writing
    .filter((w) => w.names.length && !la.free.includes(w.rx))
    .map((w) => {
      const n = w.names;
      return `${w.rx.toUpperCase()} keeps writing ${n.length > 2 ? `${n[0]}, ${n[1]} and ${n.length - 2} more` : n.join(" and ")}.`;
    });
  return [who, ...(skipped ? [skipped] : []), ...keeps, KEPT_WIN].join(" ");
}

/** Where Look around for me looks without asking: the groups chosen last (the server keeps them
 * once a look starts or a choice is made), of those offered here, with their names as "Looking
 * in:" says them, in the order they were chosen (the order the server sweeps them in). Null the
 * first time (nothing chosen yet), where the choice can't be used now (`refused`) or where none of
 * it is left: then the button asks, as Where shall I look? does. */
export function lookingIn(
  la: Pick<LookAround, "groups" | "refused"> | null,
  groups: readonly LookGroup[],
): { ids: string[]; words: string } | null {
  if (!la?.groups || la.refused) return null;
  const on = inOrder(la.groups, groups);
  return on.length ? { ids: on.map((g) => g.id), words: on.map((g) => g.name).join(", ") } : null;
}

/** The groups `ids` names that are offered here, in the order of `ids`. */
const inOrder = (ids: readonly string[], groups: readonly LookGroup[]): LookGroup[] =>
  ids.flatMap((id) => groups.find((g) => g.id === id) ?? []);

/** The groups a look looks in, by name, in the order it sweeps them, which is the order they were
 * chosen in ("Looking in:" while it runs). */
export const groupNames = (ids: readonly string[], groups: readonly LookGroup[]): string =>
  inOrder(ids, groups)
    .map((g) => g.name)
    .join(", ");
