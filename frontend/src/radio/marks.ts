// Marks: what the receivers' detector has seen on the air, as the Radio screen draws it on the
// lanes and the ruler. A mark is a place, a width, a kind, some times and a kind of radio; never
// sound, never words. The server says what state each is in (here, active, quiet, seen, ghost)
// and whether it is a place never found before (`new`); the screen decides only how that
// looks and what it says, and for how long it is New. A kind that stays quiet until hearing it
// is confirmed (the server's table, offers.ts) is only "seen": nothing on it is new or lit. Steady
// carriers are never marks, only counted. Pure functions, so they can be tested without a page.
import { foundWord, quiet, type Rules, UNLISTED } from "./offers";
import { type MarkNews, newsListOf } from "./news";

export type MarkKind = "wide" | "narrow" | "am";

/** How far a find is identified, as the server says it (`ladder` on each mark and each heard
 * entry): four rungs (Where, Shape, Sound, What it is), each saying only what was measured, or why
 * it waits. Every word here is the server's; the page writes none about what a signal is. */
export type LadderStatus = "seen" | "heard" | "confirmed" | "looks_like" | "unknown";
export type WaitReason =
  | "listening"
  | "probing"
  | "next"
  | "quiet"
  | "needs_receiver"
  | "needs_keeping"
  | "asks_first"
  | "not_yet";
/** What a free receiver staying on a find would learn: its name (FM), its sound, a voice, or only
 * its shape (it can't or may not listen to it). */
export type StayTeaches = "name" | "sound" | "voice" | "shape";
export interface Rung {
  n: number;
  /** "Where", "Shape", "Sound" or "What it is". */
  name: string;
  /** What it says, or null while it waits. */
  says: string | null;
  /** Why it waits, in words; null when it says something. */
  waits: { reason: WaitReason | null; words: string } | null;
}
export interface Ladder {
  /** Its id, its words ("Seen; not heard yet") and, only when unknown, what to try. */
  status: { id: LadderStatus | null; words: string; try: string | null };
  rungs: Rung[];
  /** The highest rung that says something. */
  rung: number | null;
  /** Who gave the name: the station itself (RDS), you, or nobody. */
  name_from: "station" | "you" | null;
  /** Only a sweep saw it: a pass sees shape, nothing more. */
  swept: boolean;
  ignored: boolean;
  /** What a lane says of it after its frequency, or null. */
  short: string | null;
  /** What a free receiver staying on it would learn (Stay here's words); "shape" where unsaid. */
  stay_teaches: StayTeaches;
}
export type MarkState = "here" | "active" | "quiet" | "seen" | "ghost";

/** A mark as `GET /api/manage/radio/marks` sends it, with `mhz` (its frequency to the kHz) added. */
export interface Mark {
  /** The server's number for it. */
  id: number;
  freq_hz: number;
  mhz: number;
  /** null for a kind this page doesn't know. */
  kind: MarkKind | null;
  width_hz: number | null;
  privacy: string;
  band: string | null;
  state: MarkState;
  rung: number | null;
  /** How far it is identified, in the server's words; null from a server that doesn't say. */
  ladder: Ladder | null;
  /** You said to ignore it: it stays on the scale and is never New. */
  ignored: boolean;
  steady: boolean;
  first_seen: number | null;
  last_seen: number | null;
  last_active: number | null;
  seen_looks: number;
  missed_looks: number;
  /** The user's name for it, or the one it sends; null if none, and always for digital. */
  name: string | null;
  /** The receivers whose window covers it now; empty when none does. The kept station on it, if
   * any, is found in the kept list by its frequency. */
  held_by: string[];
  /** A place never found before, as the server says (never for a kind that stays quiet until
   * hearing it is confirmed). Only such a mark is ever New. False where the server doesn't say. */
  new: boolean;
  /** It appeared while a receiver was looking: first seen after its window's first look (the
   * older, stricter rule). False where the server doesn't say. */
  appeared: boolean;
  /** How many looks in a row haven't seen it; null where the server doesn't say. */
  misses: number | null;
}

/** A receiver's latest look: where it looked, when, whether its window had come to rest, and
 * whether it could see at all. */
export interface Look {
  receiver: string;
  lo_hz: number;
  hi_hz: number;
  t: number;
  settled: boolean;
  deaf: boolean;
}

export interface Marks {
  /** False while the server has no marks to give (it answers 404): the screen draws none and says
   * nothing about them. */
  available: boolean;
  /** Lowest first. */
  marks: Mark[];
  /** Steady carriers seen and not drawn. */
  steadyIgnored: number;
  /** Wide signals seen in bands that have only narrow channels, not drawn: nearly always a strong
   * broadcast station leaking in. 0 from a server that doesn't say. */
  wideIgnored: number;
  /** Marks let go this run because only so many are kept, the ones seen longest ago first. 0 from
   * a server that doesn't say. */
  letGo: number;
  looks: Look[];
  /** How many looks in a row a mark may go unseen before it is a ghost (the server's; 3 where it
   * doesn't say). */
  ghostLooks: number;
  /** What each sweep or look found, oldest first (news.ts); empty where the server doesn't say. */
  news: MarkNews[];
  /** The server says its news at all (then each find is said from it). */
  newsKnown: boolean;
}

export const NO_MARKS: Marks = {
  available: false,
  marks: [],
  steadyIgnored: 0,
  wideIgnored: 0,
  letGo: 0,
  looks: [],
  ghostLooks: 3,
  news: [],
  newsKnown: false,
};

const KINDS = new Set<string>(["wide", "narrow", "am"]);
const STATES = new Set<string>(["here", "active", "quiet", "seen", "ghost"]);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const count = (v: unknown) => Math.max(0, Math.floor(num(v) ?? 0));
/** A mark's id: a whole number, or one written as digits. */
const idOf = (v: unknown): number | null =>
  typeof v === "number" && Number.isSafeInteger(v)
    ? v
    : typeof v === "string" && /^\d{1,15}$/.test(v)
      ? Number(v)
      : null;

const LADDER_STATUS = new Set<string>(["seen", "heard", "confirmed", "looks_like", "unknown"]);
const WAITS = new Set<string>([
  "listening",
  "probing",
  "next",
  "quiet",
  "needs_receiver",
  "needs_keeping",
  "asks_first",
  "not_yet",
]);
const TEACHES = new Set<string>(["name", "sound", "voice", "shape"]);

/** A ladder as the server sends it, or null where it can't be read: a rung without words of its
 * own (what it says, or why it waits) is left out, and so is a status without words. */
export function ladderOf(v: unknown): Ladder | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Record<string, unknown>,
    st = (o.status && typeof o.status === "object" ? o.status : {}) as Record<string, unknown>;
  const words = text(st.words);
  if (!words) return null;
  const rungs: Rung[] = [];
  for (const r of Array.isArray(o.rungs) ? o.rungs : []) {
    const x = (r && typeof r === "object" ? r : {}) as Record<string, unknown>,
      n = num(x.n),
      name = text(x.name),
      says = text(x.says);
    const w = (x.waits && typeof x.waits === "object" ? x.waits : {}) as Record<string, unknown>,
      waits = text(w.words);
    if (n == null || !name || (!says && !waits)) continue;
    rungs.push({
      n,
      name,
      says,
      waits: says
        ? null
        : {
            reason:
              typeof w.reason === "string" && WAITS.has(w.reason) ? (w.reason as WaitReason) : null,
            words: waits!,
          },
    });
  }
  return {
    status: {
      id: typeof st.id === "string" && LADDER_STATUS.has(st.id) ? (st.id as LadderStatus) : null,
      words,
      try: text(st.try),
    },
    rungs: rungs.sort((a, b) => a.n - b.n),
    rung: num(o.rung),
    name_from: o.name_from === "station" || o.name_from === "you" ? o.name_from : null,
    swept: o.swept === true,
    ignored: o.ignored === true,
    short: text(o.short),
    stay_teaches:
      typeof o.stay_teaches === "string" && TEACHES.has(o.stay_teaches)
        ? (o.stay_teaches as StayTeaches)
        : "shape",
  };
}

function markOf(v: unknown): Mark | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Record<string, unknown>;
  const freq = num(o.freq_hz),
    id = idOf(o.id);
  if (
    freq == null ||
    freq <= 0 ||
    id == null ||
    typeof o.state !== "string" ||
    !STATES.has(o.state)
  )
    return null;
  return {
    id,
    freq_hz: freq,
    mhz: Math.round(freq / 1000) / 1000,
    kind: typeof o.kind === "string" && KINDS.has(o.kind) ? (o.kind as MarkKind) : null,
    width_hz: num(o.width_hz),
    // a mark that doesn't say its kind of radio is read as what no band plan lists
    privacy: text(o.privacy) ?? UNLISTED,
    band: text(o.band),
    state: o.state as MarkState,
    rung: num(o.rung),
    ladder: ladderOf(o.ladder),
    ignored: o.ignored === true,
    steady: o.steady === true,
    first_seen: num(o.first_seen),
    last_seen: num(o.last_seen),
    last_active: num(o.last_active),
    seen_looks: count(o.seen_looks),
    missed_looks: count(o.missed_looks),
    name: text(o.name),
    held_by: Array.isArray(o.held_by)
      ? o.held_by.filter((r) => typeof r === "string" || typeof r === "number").map(String)
      : [],
    new: o.new === true,
    appeared: o.appeared === true,
    misses: num(o.misses),
  };
}

/** The marks endpoint's answer, as the screen keeps it: anything malformed is left out. */
export function parseMarks(body: unknown): Marks {
  const v = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
  const marks = (Array.isArray(v.marks) ? v.marks : [])
    .map(markOf)
    .filter((m): m is Mark => !!m)
    .sort((a, b) => a.freq_hz - b.freq_hz);
  const looks: Look[] = [];
  for (const l of Array.isArray(v.looks) ? v.looks : []) {
    const o = (l && typeof l === "object" ? l : {}) as Record<string, unknown>;
    const lo = num(o.lo_hz),
      hi = num(o.hi_hz),
      t = num(o.t);
    if (o.receiver == null || lo == null || hi == null || t == null) continue;
    looks.push({
      receiver: String(o.receiver),
      lo_hz: lo,
      hi_hz: hi,
      t,
      settled: o.settled !== false,
      deaf: o.deaf === true,
    });
  }
  const ghostLooks = count(v.ghost_looks) || 3;
  return {
    available: true,
    marks,
    steadyIgnored: count(v.steady_ignored),
    wideIgnored: count(v.wide_ignored),
    letGo: count(v.let_go),
    looks,
    ghostLooks,
    news: newsListOf(v.news),
    newsKnown: Array.isArray(v.news),
  };
}

/** An answer of the marks endpoint: a 404 is a server without marks yet, drawn as none; any other
 * refusal is an error (the poll asks again). */
export function marksFrom(status: number, body: unknown): Marks {
  if (status === 404) return NO_MARKS;
  if (status < 200 || status > 299) {
    const e =
      body && typeof body === "object" ? text((body as Record<string, unknown>).error) : null;
    throw new Error(e || `the marks can't be read (${status})`);
  }
  return parseMarks(body);
}

/** The marks endpoint for what the dial shows, `lo` to `hi` MHz (and one receiver's only, if given). */
export function marksPath(lo: number, hi: number, receiver?: string): string {
  const q = new URLSearchParams({ lo: String(+lo.toFixed(3)), hi: String(+hi.toFixed(3)) });
  if (receiver) q.set("receiver", receiver);
  return `/radio/marks?${q}`;
}

/** Asks for the marks with `get` (the path under /api/manage → its status and body). */
export async function fetchMarks(
  get: (path: string) => Promise<{ status: number; body: unknown }>,
  lo: number,
  hi: number,
): Promise<Marks> {
  const r = await get(marksPath(lo, hi));
  return marksFrom(r.status, r.body);
}

/** What of an answer the screen shows. A mark on the air now is seen again at every look; its
 * time and its count of looks show nowhere until it leaves, so they don't count. Nor does when
 * each receiver looked, only whether it was at rest and could see. Each new entry of the news is
 * said, so the latest one's time counts. */
function shownOf(v: Marks): unknown {
  const now = (m: Mark) => m.state === "here" || m.state === "active";
  return [
    v.available,
    v.steadyIgnored,
    v.wideIgnored,
    v.letGo,
    v.ghostLooks,
    v.news.length ? v.news[v.news.length - 1].t : 0,
    v.marks.map((m) => [
      m.id,
      m.freq_hz,
      m.kind,
      m.privacy,
      m.band,
      m.state,
      m.steady,
      m.first_seen,
      now(m) ? 0 : m.last_seen,
      m.last_active,
      m.name,
      m.held_by,
      m.new,
      m.misses,
      m.ignored,
      m.ladder,
    ]),
    [...v.looks].sort((a, b) => b.t - a.t).map((l) => [l.receiver, l.settled, l.deaf]),
  ];
}

/** Two answers that would draw the same: kept as the same object, so nothing redraws. */
export const sameMarks = (a: Marks | null, b: Marks | null) =>
  !!a && !!b && (a === b || JSON.stringify(shownOf(a)) === JSON.stringify(shownOf(b)));

/** Whether a kind's marks stay quiet: "seen", never lit or New, until hearing it is confirmed, and
 * any kind the server's table doesn't carry (offers.ts quiet). */
export const seenOnly = (cls: string, rules: Rules | null | undefined) => quiet(rules, cls);

/** "seen" for those, "found" for the rest. */
export const markWord = (cls: string, rules: Rules | null | undefined) => foundWord(rules, cls);

/** A mark's width in the words the screen uses: only ever "wide" or "narrow". */
export const kindWords = (k: MarkKind | null) => (k === "wide" ? "wide" : "narrow");

/** What an unnamed mark is called. */
export const kindTitle = (k: MarkKind | null) =>
  k === "wide" ? "A wide signal" : "A narrow signal";

/** How long a mark the server calls `new` shows New from when it was first seen, in seconds: the
 * page's call. */
export const NEW_HOLD_S = 60;

/** How a mark is drawn: as the server says, except that a wide mark "seen" while a receiver's
 * window covers it now is "missing": not seen just now, and looked for again. */
export type Shape = "here" | "active" | "quiet" | "missing" | "seen" | "ghost";

export interface MarkLook {
  shape: Shape;
  /** Its New tag: only on a mark of a kind of radio that may be followed. */
  isNew: boolean;
  /** Of a kind that stays quiet until hearing it is confirmed (seenOnly): quiet ink, never lit,
   * never New. */
  seenOnly: boolean;
  /** After its name on a lane: " · quiet now, last active 14:02". */
  after: string;
  /** Its state on the right: "Quiet now · last active 14:02". */
  words: string;
  /** Its dot on the ruler: filled, lit (talking now, of a kind that isn't quiet), dim, a ring, or
   * faint. */
  dot: "fill" | "lit" | "dim" | "ring" | "faint";
  /** How opaque it is drawn: 1, less for a ghost as it ages. */
  fade: number;
  /** Whether it can be forgotten: ghosts only. */
  dismiss: boolean;
  /** Whether Add as a station may be offered for it (its kind of radio's own rule still applies:
   * open, behind its tick, or a fact). */
  keep: boolean;
}

/** The faintest a ghost's name gets. Its outline (1 px of --band-ink) at this opacity is 4.5:1 or
 * more against the lane in every look and theme: 4.9:1 at the least (Warm, light), as drawn. */
export const GHOST_FLOOR = 0.55;

/** A ghost's opacity by how long ago it was last seen, in seconds: it fades in steps as it ages,
 * never out, and never below GHOST_FLOOR. It goes only when forgotten, or when the server drops
 * it. */
export function ghostFade(ageS: number): number {
  if (!(ageS < 600)) return ageS < 3600 ? 0.7 : ageS < 6 * 3600 ? 0.62 : GHOST_FLOOR;
  return 0.8;
}

/** How a mark looks and what it says at `now` (seconds). `clock` writes a time ("14:02");
 * `covered`: a receiver's window covers it now (else: whether the server says one does);
 * `memoryOnly`: its kind of radio is kept only for this run, so its times say so; `quiet`: its kind
 * stays quiet until hearing it is confirmed (seenOnly, from the server's table). */
export function markLook(
  m: Mark,
  now: number,
  clock: (t: number) => string,
  opts: { covered?: boolean; memoryOnly?: boolean; quiet?: boolean } = {},
): MarkLook {
  const only = !!opts.quiet,
    memoryOnly = !!opts.memoryOnly,
    covered = opts.covered ?? m.held_by.length > 0;
  const shape: Shape = m.state === "seen" && covered && m.kind === "wide" ? "missing" : m.state;
  // New for a minute from when it was first seen, where the server calls it a place never found
  // before (that alone decides); a page clock a little behind the server's (a first time just
  // ahead of `now`) is still New
  const isNew = !only && m.new && m.first_seen != null && now - m.first_seen < NEW_HOLD_S;
  const since = memoryOnly ? " (since Wavescribe started)" : "";
  const at = (t: number | null) => (t == null ? null : clock(t));
  const active = at(m.last_active),
    last = at(m.last_seen);
  let after = "",
    words: string;
  switch (shape) {
    case "here":
      words = "On the air now";
      break;
    case "active":
      after = " · active now";
      words = "Active now";
      break;
    case "quiet":
      after = active ? ` · quiet now, last active ${active}` : " · quiet now";
      words = active ? `Quiet now · last active ${active}${since}` : "Quiet now";
      break;
    case "missing":
      // looked for again at the next looks: a ghost only if it stays away
      after = " · not seen just now, looking again";
      words = "Not seen just now · looking again";
      break;
    case "seen":
      after = last ? ` · seen ${last}` : "";
      words = last ? `Last seen ${last}${since}` : "Seen before";
      break;
    case "ghost":
      after = last ? ` · not seen since ${last}` : " · not seen now";
      words = last ? `Not seen now · last seen ${last}${since}` : "Not seen now";
      break;
  }
  if (isNew) words = `New here · ${words[0].toLowerCase()}${words.slice(1)}`;
  const dot =
    shape === "ghost"
      ? "faint"
      : shape === "seen"
        ? "ring"
        : shape === "quiet" || shape === "missing"
          ? "dim"
          : shape === "active" && !only
            ? "lit"
            : "fill";
  const fade =
    shape === "ghost" ? ghostFade(m.last_seen == null ? Infinity : now - m.last_seen) : 1;
  return {
    shape,
    isNew,
    seenOnly: only,
    after,
    words,
    dot,
    fade,
    dismiss: shape === "ghost",
    keep: shape !== "ghost",
  };
}

/** Which mark tells most, when there is room for one: new first, then talking, on the air,
 * missing, quiet, seen, and ghosts last. */
const RANK: Record<Shape, number> = { active: 1, here: 2, missing: 3, quiet: 4, seen: 5, ghost: 6 };
export const markRank = (l: MarkLook) => (l.isNew ? 0 : RANK[l.shape]);

/** How near a frequency is to a mark to be the same signal, in MHz: a quarter of a channel of its
 * kind (wide 50 kHz, else 3 kHz). */
export const sameTol = (k: MarkKind | null) => (k === "wide" ? 0.05 : 0.003);
export const sameSignal = (m: Pick<Mark, "mhz" | "kind">, mhz: number) =>
  Math.abs(m.mhz - mhz) <= sameTol(m.kind) + 1e-9;

/** The marks inside a lane showing `lo` to `hi` MHz, never on its very edges. */
export const inSpan = (marks: readonly Mark[], lo: number, hi: number) =>
  marks.filter((m) => m.mhz > lo && m.mhz < hi);

/** ⌥← ⌥→: the nearest signal below (-1) or above (1) `mhz` among the marks drawn: on the air now
 * (no ghost), in a receiver's window now (`spans`, or a window the server says holds it), never a
 * steady carrier; the one selected now is passed over. Null where there is none that way. */
export function nextSignal(
  marks: readonly Mark[],
  mhz: number,
  dir: 1 | -1,
  spans: readonly (readonly [number, number])[],
): Mark | null {
  const held = (m: Mark) =>
    m.held_by.length > 0 || spans.some(([lo, hi]) => m.mhz > lo && m.mhz < hi);
  const ahead = marks.filter(
    (m) =>
      m.state !== "ghost" &&
      !(m.steady && m.kind !== "wide") &&
      held(m) &&
      (m.mhz - mhz) * dir > sameTol(m.kind) + 1e-9,
  );
  return ahead.sort((a, b) => (a.mhz - b.mhz) * dir)[0] ?? null;
}

/** The kind of signal a mark is heard as, outside every band: a wide one as FM broadcast. */
export const markMode = (k: MarkKind | null) => (k === "wide" ? "wfm" : k === "am" ? "am" : "nfm");

/** A dot on the ruler: at `y`, standing for the marks `ids` (closer than a few px share one), drawn
 * as the most telling of them, `top`. */
export interface RulerDot {
  y: number;
  ids: number[];
  top: Mark;
}

/** The ruler's dots: one per mark at its frequency, wherever it is (in a receiver's window or not);
 * marks less than `gap` px apart share one dot. */
export function rulerDots(
  marks: readonly Mark[],
  looks: Readonly<Record<number, MarkLook>>,
  y: (mhz: number) => number,
  gap = 4,
): RulerDot[] {
  const placed = marks.map((m) => ({ m, y: y(m.mhz) })).sort((a, b) => a.y - b.y);
  const out: { ms: { m: Mark; y: number }[] }[] = [];
  for (const p of placed) {
    const last = out[out.length - 1];
    if (last && p.y - last.ms[last.ms.length - 1].y < gap) last.ms.push(p);
    else out.push({ ms: [p] });
  }
  return out.map(({ ms }) => {
    const best = ms.reduce((a, b) => (markRank(looks[b.m.id]) < markRank(looks[a.m.id]) ? b : a));
    return { y: best.y, ids: ms.map((p) => p.m.id), top: best.m };
  });
}

/** A find's label on a lane, `f` its frequency as its band writes it: the name its ladder gives
 * (the station's own, else yours), as it is; else the frequency, then " · " and the ladder's few
 * words (`short`: "listening…", "talk, French", "voice"…) when it has some. From a server that
 * sends no ladder: the name it has, else the frequency. */
export function findLabel(
  f: string,
  lad: Ladder | null | undefined,
  name: string | null,
): { label: string; named: boolean } {
  if (lad)
    return lad.short && lad.name_from
      ? { label: lad.short, named: true }
      : { label: lad.short ? `${f} · ${lad.short}` : f, named: false };
  return name ? { label: name, named: true } : { label: f, named: false };
}

/** How many other finds "Other finds lately" lists. */
export const LATELY = 5;

/** One of the other finds lately: its frequency as its band writes it, and its words. */
export interface Lately {
  id: number;
  mhz: number;
  f: string;
  words: string | null;
}

/** The other finds lately: the marks seen most recently, never the one shown, a ghost or one you
 * ignore; each by the name its ladder gives, else the ladder's few words, else where it is (its
 * first rung): all the server's words. */
export function lately(
  marks: readonly Mark[],
  here: number | null,
  fmt: (m: Mark) => string,
): Lately[] {
  return marks
    .filter((m) => m.id !== here && m.state !== "ghost" && !m.ignored && m.ladder)
    .sort((a, b) => (b.last_seen ?? 0) - (a.last_seen ?? 0))
    .slice(0, LATELY)
    .map((m) => {
      const f = fmt(m),
        lad = m.ladder!;
      return {
        id: m.id,
        mhz: m.mhz,
        f,
        words: lad.short ?? lad.rungs.find((r) => r.n === 1)?.says ?? null,
      };
    });
}

/** A name written on a lane. */
export interface LaneName {
  key: string;
  mhz: number;
  label: string;
  /** A kept station written now (a lamp before it), a find without a name (quieter), the one
   * shown on the right. */
  kept: boolean;
  dim: boolean;
  sel: boolean;
  /** The detector's mark there, if there is one. */
  mark: { id: number; look: MarkLook } | null;
}

/** What a lane names, most telling first (a name that would crowd one already placed is left
 * out): the kept stations in its window, each with its mark; then the marks, by markRank; then
 * what scans heard there that no mark stands for, named first. `fmt` writes a frequency as its band
 * does. */
export function laneNames(
  lo: number,
  hi: number,
  heard: readonly {
    mhz: number;
    band: string | null;
    privacy: string;
    name: string | null;
    ladder?: Ladder | null;
  }[],
  keptOn: readonly { id: string; name: string; mhz: number; on: boolean }[],
  marks: readonly Mark[],
  looks: Readonly<Record<number, MarkLook>>,
  sel: { mhz: number | null; mark: number | null },
  fmt: (mhz: number, band: string | null) => string,
): LaneName[] {
  const out: LaneName[] = [],
    used = new Set<number>();
  const near = (a: number, b: number) => Math.abs(a - b) < 0.006;
  const selAt = (mhz: number, id: number | null) =>
    (id != null && sel.mark === id) || (sel.mhz != null && near(sel.mhz, mhz));
  const here = inSpan(marks, lo, hi);
  for (const k of keptOn) {
    if (k.mhz <= lo || k.mhz >= hi) continue;
    const m = here.find((x) => !used.has(x.id) && sameSignal(x, k.mhz)) ?? null;
    if (m) used.add(m.id);
    out.push({
      key: `k-${k.id}`,
      mhz: k.mhz,
      label: k.name,
      kept: k.on,
      dim: false,
      sel: selAt(k.mhz, m?.id ?? null),
      mark: m && { id: m.id, look: looks[m.id] },
    });
  }
  const rest = here
    .filter((m) => !used.has(m.id))
    .sort(
      (a, b) =>
        markRank(looks[a.id]) - markRank(looks[b.id]) || Number(!!b.name) - Number(!!a.name),
    );
  for (const m of rest) {
    const h = heard.find((x) => sameSignal(m, x.mhz));
    const only = !!looks[m.id]?.seenOnly,
      name = m.name || h?.name || null;
    const l = findLabel(fmt(m.mhz, m.band ?? h?.band ?? null), m.ladder ?? h?.ladder, name);
    out.push({
      key: `m-${m.id}`,
      mhz: m.mhz,
      label: l.label,
      kept: false,
      dim: !l.named || only,
      sel: selAt(m.mhz, m.id),
      mark: { id: m.id, look: looks[m.id] },
    });
  }
  const others = heard
    .filter(
      (h) =>
        h.mhz > lo &&
        h.mhz < hi &&
        !keptOn.some((k) => near(k.mhz, h.mhz)) &&
        !here.some((m) => sameSignal(m, h.mhz)),
    )
    .sort((a, b) => Number(!!b.name) - Number(!!a.name));
  for (const h of others) {
    const l = findLabel(fmt(h.mhz, h.band), h.ladder, h.name);
    out.push({
      key: `h-${h.mhz}`,
      mhz: h.mhz,
      label: l.label,
      kept: false,
      dim: !l.named,
      sel: selAt(h.mhz, null),
      mark: null,
    });
  }
  return out;
}

/** The marks to draw: a ghost forgotten on this page stays hidden while it is a ghost (and the
 * server hides it once told); once it is on the air again it shows, and is no longer forgotten.
 * Returns the marks to draw and what is still forgotten. */
export function unhidden(
  marks: readonly Mark[],
  hidden: ReadonlySet<number>,
): { marks: Mark[]; hidden: Set<number> } {
  const still = new Set(hidden),
    shown: Mark[] = [];
  for (const m of marks) {
    if (!hidden.has(m.id)) shown.push(m);
    else if (m.state !== "ghost") {
      still.delete(m.id);
      shown.push(m);
    }
  }
  return { marks: shown, hidden: still };
}

/** The finds to count per band: what scans heard, and each mark no heard frequency stands for.
 * Ghosts are left out, and so is what scans heard where only a ghost is now: a count says what is
 * there, not what once was. */
export function finds<H extends { mhz: number; band: string | null; privacy: string }>(
  heard: readonly H[],
  marks: readonly Mark[],
): { band: string | null; privacy: string }[] {
  const there = marks.filter((m) => m.state !== "ghost"),
    gone = marks.filter((m) => m.state === "ghost");
  const still = heard.filter(
    (h) => there.some((m) => sameSignal(m, h.mhz)) || !gone.some((m) => sameSignal(m, h.mhz)),
  );
  return [
    ...still,
    ...there
      .filter((m) => !heard.some((h) => sameSignal(m, h.mhz)))
      .map((m) => ({ band: m.band, privacy: m.privacy })),
  ];
}

/** The quiet line for what is seen and left undrawn (steady carriers, stray wide signals), and
 * what each is, in plain sentences; empty when there is nothing. */
export function ignoredWords(steady: number, wide: number): { text: string; title: string } {
  const parts: string[] = [],
    why: string[] = [];
  if (steady > 0) {
    parts.push(`${steady} steady ${steady === 1 ? "carrier" : "carriers"}`);
    why.push(
      steady === 1
        ? "A steady carrier is a constant tone that carries nothing: a device left on, or one of the receiver's own."
        : "Steady carriers are constant tones that carry nothing: devices left on, or the receiver's own.",
    );
  }
  if (wide > 0) {
    parts.push(`${wide} stray wide ${wide === 1 ? "signal" : "signals"}`);
    why.push(
      wide === 1
        ? "A stray wide signal is a wide signal where this band has only narrow ones, usually a strong broadcast station leaking in."
        : "Stray wide signals are wide signals where the band has only narrow ones, usually strong broadcast stations leaking in.",
    );
  }
  if (!parts.length) return { text: "", title: "" };
  why.push(steady + wide === 1 ? "It isn't marked." : "They aren't marked.");
  return { text: `Ignoring ${parts.join(" and ")}`, title: why.join(" ") };
}

/** Whether a receiver's window is being looked at just now ("looking"), or can't be ("paused"):
 * from its session in the radio view where the server gives one, else from its latest look. */
export function lookingOf(
  id: string,
  session: { settling: boolean; deaf: boolean } | null | undefined,
  looks: readonly Look[],
): "looking" | "paused" | null {
  if (session) return session.settling ? "looking" : session.deaf ? "paused" : null;
  const l = looks.filter((x) => x.receiver === id).sort((a, b) => b.t - a.t)[0];
  return !l ? null : !l.settled ? "looking" : l.deaf ? "paused" : null;
}

/** What a screen reader is told of a new mark, once: only for kinds of radio that may be followed. */
export function newsOf(
  m: Mark,
  look: MarkLook,
  where: string | null,
  fmt: (mhz: number) => string,
): string | null {
  if (!look.isNew || look.seenOnly) return null;
  return `New here: ${m.name || kindTitle(m.kind).toLowerCase()} at ${fmt(m.mhz)} MHz${where ? `, ${where}` : ""}`;
}
