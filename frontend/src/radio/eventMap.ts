// Radio · Events: the map side of Caught. What happened over the last hour, day or week, one row
// per band where something did, each at its band's height on the scale, time running to "now" at
// the scale: a dot for each catch Caught lists (radio written down), a diamond for each alert from
// a kept station (whose home is Alerts). Dots of one kind that would sit on each other merge into
// one with their count. Where the server keeps what happened (GET /api/manage/radio/events), the
// rest comes from there too: something said where its words aren't kept (a grey dot: when, not
// what), a signal seen, a kept station writing (a bar over its hours), a receiver overloaded, and
// the receivers' own troubles (on their side, not as a band's). Plain functions, tested without a
// page.
import type { Spot } from "../manage/catches";
import { bandLabel } from "../manage/bands";

/** What the map's left side shows: the receivers' lanes (Signal), or what happened (Events). */
export type MapMode = "signal" | "events";
export type EvKind = "caught" | "alert" | "said" | "seen" | "writing" | "overload";

/** One thing that happened, on its band's row. */
export interface Ev {
  kind: EvKind;
  /** The catch's id, or the alert's. */
  id: number;
  /** When it began, epoch seconds. */
  t: number;
  mhz: number;
  /** Its row: the band it happened in, by id, or "f:<MHz>" where it is in no band on the scale. */
  row: string;
  /** When it ended, and how many it stands for (the server merges close ones), where known. */
  end?: number;
  count?: number;
  /** A kept station's (writing, an alert's), and the receiver's, where the server says. */
  station?: string | null;
  receiver?: string | null;
  /** Writing: a station only listened to, which writes nothing down. */
  listenOnly?: boolean;
  /** Seen: its shape ("wide", "narrow", "am"); overload: whether it clipped. */
  shape?: string | null;
  clipped?: boolean;
}

/** A receiver's trouble over the range: on its own side of the map, never as a band's event. */
export interface RxSpan {
  receiver: string;
  kind: "unplugged" | "busy" | "stalled" | "failed";
  t: number;
  end: number;
}

/** One event as GET /api/manage/radio/events gives it. */
export interface SrvEvent {
  kind: string;
  t_start: number;
  t_end: number;
  count: number;
  freq_hz: number;
  band: string | null;
  privacy: string | null;
  id?: number;
  station?: string | null;
  receiver?: string | null;
  listen_only?: boolean;
  shape?: string | null;
  clipped?: boolean;
  voice?: boolean | null;
  severity?: string;
  lo_hz?: number;
  hi_hz?: number;
}
/** GET /api/manage/radio/events: what happened by band over a range. */
export interface EventsAnswer {
  since: number;
  until: number;
  bucket_s: number;
  bands: {
    band: string;
    lo_hz: number;
    hi_hz: number;
    privacy: string;
    counts?: Record<string, number>;
    events: SrvEvent[];
  }[];
  receivers?: { kind: RxSpan["kind"]; t_start: number; t_end: number; receiver: string }[];
  elsewhere?: SrvEvent[];
  memory_only?: string[];
  truncated?: boolean;
}

/** A number that stays the same for the same event from one answer to the next (the server gives
 * ids to catches and alerts only): below zero, so it never meets a real id. */
function stableId(e: SrvEvent): number {
  const k = `${e.kind}|${Math.round(e.t_start)}|${e.freq_hz}|${e.station ?? ""}|${e.receiver ?? ""}`;
  let h = 5381;
  for (let i = 0; i < k.length; i++) h = ((h * 33) ^ k.charCodeAt(i)) >>> 0;
  return -1 - (h % 2_000_000_000);
}

const KINDS: readonly EvKind[] = ["alert", "said", "seen", "writing", "overload"];

/** What the server's answer puts on the map, besides the catches (whose dots stay Caught's own,
 * so that a dot is always one of Caught's): its alerts, what was said where its words aren't kept,
 * seen, written and overloaded, by row; the receivers' troubles; the kinds of radio whose marks
 * last only until Wavescribe stops; and whether some were left out. Something said comes as the
 * server sends it, never with words. */
export function serverEvents(
  a: EventsAnswer,
  bands: readonly BandLike[],
): { evs: Ev[]; receivers: RxSpan[]; memoryOnly: string[]; truncated: boolean } {
  const evs: Ev[] = [];
  // A span the server keeps growing (a station seen all along) may have begun days before the
  // range: each is cut to the range asked for, and one wholly outside it is left out.
  const since = Number.isFinite(a.since) ? a.since : -Infinity,
    until = Number.isFinite(a.until) ? a.until : Infinity;
  const cut = (t0: number, t1: number) => {
    const end = Number.isFinite(t1) && t1 >= t0 ? t1 : t0;
    return end < since || t0 > until ? null : { t: Math.max(t0, since), end: Math.min(end, until) };
  };
  const take = (e: SrvEvent) => {
    const kind = e.kind as EvKind;
    if (!KINDS.includes(kind) || !Number.isFinite(e.t_start) || !(e.freq_hz > 0)) return;
    const at = cut(e.t_start, e.t_end);
    if (!at) return;
    const mhz = e.freq_hz / 1e6;
    evs.push({
      kind,
      id: kind === "alert" && typeof e.id === "number" ? e.id : stableId(e),
      t: at.t,
      end: at.end,
      count: Math.max(1, e.count || 1),
      mhz,
      row: rowKey(bands, mhz, e.band),
      station: e.station ?? null,
      receiver: e.receiver ?? null,
      ...(kind === "writing" ? { listenOnly: !!e.listen_only } : {}),
      ...(kind === "seen" ? { shape: e.shape ?? null } : {}),
      ...(kind === "overload" ? { clipped: !!e.clipped } : {}),
    });
  };
  for (const b of a.bands ?? [])
    for (const e of b.events ?? []) take({ ...e, band: e.band ?? b.band });
  for (const e of a.elsewhere ?? []) take(e);
  const receivers = (a.receivers ?? []).flatMap((r) => {
    const at = r.receiver && Number.isFinite(r.t_start) ? cut(r.t_start, r.t_end) : null;
    return at ? [{ receiver: r.receiver, kind: r.kind, t: at.t, end: at.end }] : [];
  });
  return { evs, receivers, memoryOnly: [...(a.memory_only ?? [])], truncated: !!a.truncated };
}

/** A row of the map: its band (or a frequency in none), its name, and where it lies on the scale. */
export interface EvRow {
  key: string;
  name: string;
  lo: number;
  hi: number;
}

/** Dots of one kind close enough to sit on each other, as one: its things, oldest first, and where
 * it is drawn. */
export interface Cluster {
  key: string;
  kind: EvKind;
  items: Ev[];
  x: number;
  /** A station writing: its bar's ends, and its place under the row's line (0 nearest), so that
   * two stations' hours never lie on each other or on the dots. */
  x0?: number;
  x1?: number;
  lane?: number;
}

/** What is chosen on the map or in Caught: some catches, or some alerts. One choice for both. */
export type EvSel = { kind: EvKind; ids: number[] } | null;

interface BandLike {
  id: string;
  name: string;
  start_mhz: number;
  stop_mhz: number;
}

/** The row a frequency belongs to: its band where that is on the scale, else the narrowest band
 * on the scale holding it, else its own. */
export function rowKey(
  bands: readonly BandLike[],
  mhz: number,
  band: string | null = null,
): string {
  if (band && bands.some((b) => b.id === band)) return band;
  let best: BandLike | null = null;
  for (const b of bands)
    if (
      b.start_mhz <= mhz &&
      mhz <= b.stop_mhz &&
      (!best || b.stop_mhz - b.start_mhz < best.stop_mhz - best.start_mhz)
    )
      best = b;
  return best ? best.id : `f:${mhz.toFixed(3)}`;
}

/** A dot for every catch Caught holds now (its filters and range applied): the map shows what
 * the list lists, and nothing else of Caught's. */
export function caughtEvents(spots: readonly Spot[], bands: readonly BandLike[]): Ev[] {
  return spots.flatMap((s) =>
    s.catches.map((c) => ({
      kind: "caught" as const,
      id: c.id,
      t: c.t_start,
      mhz: c.mhz,
      row: rowKey(bands, c.mhz, c.band),
    })),
  );
}

/** An alert as the page holds it, the fields the map reads. */
export interface AlertLike {
  id: number;
  first_at: number;
  stations: string[];
}

/** A diamond for each alert from a kept station that began in the last `hours`, at the frequency
 * that station is kept on (`placeOf`; null for a station that isn't one of the receivers', such
 * as an internet station, which has no place on the scale). Only on rows `openRow` lets through
 * (a kind that may be heard now). */
export function alertEvents(
  alerts: readonly AlertLike[],
  placeOf: (station: string) => number | null,
  bands: readonly BandLike[],
  hours: number,
  now: number,
  openRow: (row: string) => boolean = () => true,
): Ev[] {
  const since = now - hours * 3600,
    out: Ev[] = [];
  for (const a of alerts) {
    if (!(a.first_at >= since && a.first_at <= now + 60)) continue;
    const mhz = a.stations.map(placeOf).find((m): m is number => m != null);
    if (mhz == null) continue;
    const row = rowKey(bands, mhz);
    if (openRow(row)) out.push({ kind: "alert", id: a.id, t: a.first_at, mhz, row });
  }
  return out;
}

/** Where each kept station is, in MHz: where a receiver writes it, else where it is kept, else the
 * middle of the band it watches. */
export function stationPlaces(
  kept: readonly {
    id: string;
    fm_mhz?: number[] | null;
    mhz?: number[] | null;
    watch?: string | [number, number] | null;
  }[],
  receivers: readonly { stations: readonly { id: string; mhz: number }[] }[],
  bands: readonly BandLike[],
): Record<string, number> {
  const out: Record<string, number> = {};
  for (const rx of receivers) for (const s of rx.stations) out[s.id] ??= s.mhz;
  for (const k of kept) {
    if (out[k.id] != null) continue;
    const f = k.fm_mhz?.[0] ?? k.mhz?.[0];
    if (f != null) {
      out[k.id] = f;
      continue;
    }
    const w = k.watch;
    const b = typeof w === "string" ? bands.find((x) => x.id === w) : null;
    if (b) out[k.id] = Math.sqrt(b.start_mhz * b.stop_mhz);
    else if (Array.isArray(w) && w[1] > w[0]) out[k.id] = Math.sqrt(w[0] * w[1]);
  }
  return out;
}

/** The rows where something happened, highest on the scale first. */
export function eventRows(evs: readonly Ev[], bands: readonly BandLike[]): EvRow[] {
  const keys = [...new Set(evs.map((e) => e.row))];
  return keys
    .map((key): EvRow => {
      const b = bands.find((x) => x.id === key);
      if (b) return { key, name: bandLabel(b), lo: b.start_mhz, hi: b.stop_mhz };
      const mhz = evs.find((e) => e.row === key)!.mhz;
      return { key, name: `${mhz.toFixed(3)} MHz`, lo: mhz, hi: mhz };
    })
    .sort((a, z) => z.lo * z.hi - a.lo * a.hi);
}

/** Things of one kind closer than `near` px on the time axis become one dot, drawn between its
 * first and last, each kind oldest first; a station writing is a bar over its hours instead. */
export function clusters(evs: readonly Ev[], xOf: (t: number) => number, near = 12): Cluster[] {
  const out: Cluster[] = [];
  for (const kind of ["caught", "said", "seen", "overload", "alert"] as const) {
    let c: (Cluster & { x0: number; x1: number }) | null = null;
    for (const e of evs.filter((x) => x.kind === kind).sort((a, b) => a.t - b.t || a.id - b.id)) {
      const x = xOf(e.t);
      if (c && x - c.x1 < near) {
        c.items.push(e);
        c.x1 = x;
        c.x = (c.x0 + c.x1) / 2;
      } else {
        c = { key: `${kind}-${e.id}`, kind, items: [e], x, x0: x, x1: x };
        out.push(c);
      }
    }
  }
  return out.map(({ key, kind, items, x }) => ({ key, kind, items, x }));
}

/** A row's marks in the order the keys go through them: its dots, and a bar for each station
 * writing, by where they sit. */
export function rowMarks(evs: readonly Ev[], xOf: (t: number) => number, near = 12): Cluster[] {
  const ends: number[] = [];
  const bars = evs
    .filter((e) => e.kind === "writing")
    .sort((a, b) => a.t - b.t)
    .map((e): Cluster => {
      const x0 = xOf(e.t),
        x1 = Math.max(x0 + 2, xOf(e.end ?? e.t));
      let lane = ends.findIndex((x) => x < x0 - 2);
      if (lane < 0) lane = ends.length;
      ends[lane] = x1;
      return {
        key: `writing-${e.id}`,
        kind: "writing",
        items: [e],
        x: (x0 + x1) / 2,
        x0,
        x1,
        lane,
      };
    });
  return [...clusters(evs, xOf, near), ...bars].sort((a, b) => a.x - b.x);
}

/** Whether a dot holds anything chosen. */
export const isChosen = (c: Pick<Cluster, "kind" | "items">, sel: EvSel) =>
  !!sel && sel.kind === c.kind && c.items.some((e) => sel.ids.includes(e.id));

/** Choosing a dot (or a catch in Caught): it is chosen, with all it holds; chosen again, nothing is. */
export function choose(sel: EvSel, kind: EvKind, ids: readonly number[]): EvSel {
  const same =
    !!sel &&
    sel.kind === kind &&
    sel.ids.length === ids.length &&
    ids.every((i) => sel.ids.includes(i));
  return same || !ids.length ? null : { kind, ids: [...ids] };
}

/** What a dot says to a screen reader and in its hover: "3 caught on Aircraft, 12:40 to 12:55",
 * "Caught on Aircraft at 12:40, 121.375 MHz", "Alert from Valley FM at 12:05". `who` names an
 * alert's station. */
export function clusterWords(
  c: Pick<Cluster, "kind" | "items">,
  row: string,
  when: (t: number) => string,
  mhz: (f: number) => string,
  who: (e: Ev) => string | null = () => null,
): string {
  const n = c.items.reduce((k, e) => k + (e.count ?? 1), 0),
    first = c.items[0],
    last = c.items[c.items.length - 1];
  const lastT =
    last.end && last.end > last.t && c.kind !== "caught" && c.kind !== "alert" ? last.end : last.t;
  const span =
    when(first.t) === when(lastT) ? `at ${when(first.t)}` : `${when(first.t)} to ${when(lastT)}`;
  const at = `${mhz(first.mhz)} MHz`,
    k = placesOf(c.items).length;
  if (c.kind === "caught")
    return n === 1
      ? `Caught on ${row} at ${when(first.t)}, ${at}`
      : `${n} caught on ${row}, ${span}`;
  if (c.kind === "said")
    return k > 1
      ? `Something said ${n} times on ${k} channels of ${row}, ${span}`
      : n === 1
        ? `Something said on ${row} ${span}, ${at}`
        : `Something said ${n} times on ${row}, ${span}, ${at}`;
  if (c.kind === "seen")
    return k > 1
      ? `${k} signals seen on ${row}, ${span}`
      : n === 1
        ? `Seen on ${row} ${span}, ${at}`
        : `Seen ${n} times on ${row}, ${span}, ${at}`;
  if (c.kind === "overload") return `A receiver overloaded on ${row}, ${span}`;
  if (c.kind === "writing")
    return `${who(first) ?? "One of your stations"} ${first.listenOnly ? "listened to" : "writing"} on ${row}, ${span}`;
  if (n > 1) return `${n} alerts on ${row}, ${span}`;
  const name = who(first);
  return `Alert from ${name ?? `one of your stations on ${row}`} at ${when(first.t)}`;
}

/** The frequencies a dot holds, lowest first: dots close in time on one row merge, and seen or said
 * on several frequencies, the card says so and shows each. */
export const placesOf = (items: readonly Ev[]): number[] =>
  [...new Set(items.map((e) => e.mhz))].sort((a, b) => a - b);

/** The range in a word: "hour", "day", "week". */
export const rangeWord = (hours: number) => (hours <= 1 ? "hour" : hours <= 24 ? "day" : "week");

/** The line beside Hour, Day, Week: what the map holds. */
export function countWords(evs: readonly Ev[], hours: number): string {
  // everything the map shows is counted, so it never says "nothing" over marks; "caught" stays
  // what it means in Caught: words written down
  const of = (k: EvKind) => evs.filter((e) => e.kind === k),
    s = (n: number) => (n === 1 ? "" : "s");
  const c = of("caught"),
    a = of("alert").length,
    bands = new Set(c.map((e) => e.row)).size;
  const seen = placesOf(of("seen")).length,
    said = of("said").reduce((n, e) => n + (e.count ?? 1), 0);
  const air = new Set(of("writing").map((e) => e.station ?? e.id)).size,
    over = of("overload").length;
  const rest = [
    a ? `${a} alert${s(a)} from your stations` : "",
    seen ? `${seen} signal${s(seen)} seen` : "",
    said ? `something said ${said === 1 ? "once" : `${said} times`}` : "",
    air ? `${air} of your stations on the air` : "",
    over ? `a receiver overloaded ${over === 1 ? "once" : `${over} times`}` : "",
  ].filter(Boolean);
  const range = `in the last ${rangeWord(hours)}`;
  const line = c.length
    ? [`${c.length} caught on ${bands} band${s(bands)} ${range}`, ...rest]
    : [...rest, `nothing caught ${range}`];
  const out = line.join(" · ");
  return out.charAt(0).toUpperCase() + out.slice(1);
}

/** Nothing on the map in the range: said calmly, with what would put something there. `watching`:
 * who watches a band Caught shows now ("C is watching Aircraft"), if anyone; `hidden`: the
 * filters in Caught hid what there was. */
export function mapEmptyWords(
  hours: number,
  watching: string | null,
  hidden: { band: string | null; speech: boolean } | null = null,
): string {
  const what = hidden
    ? `${hidden.band ? ` on ${hidden.band}` : ""}${hidden.speech ? " with speech" : ""}`
    : "";
  const lead = `Nothing caught${what} in the last ${rangeWord(hours)}.`;
  if (hidden) return `${lead} Caught's filters choose what shows here too.`;
  if (watching)
    return `${lead} ${watching}: whatever it writes down shows here, as a dot at the band's height.`;
  return `${lead} A watch on a band writes down what is said on its channels, and each catch shows here as a dot at the band's height. An alert from one of your stations shows as a diamond.`;
}

/** A receiver's trouble in words, for its mark on the map: "Receiver C not plugged in, 10:00 to
 * 11:30". */
export function rxSpanWords(s: RxSpan, name: string, when: (t: number) => string): string {
  return `Receiver ${name} ${rxTrouble(s.kind)}, ${when(s.t)} to ${when(s.end)}`;
}

/** A receiver's trouble in a few words: "not plugged in". */
export const rxTrouble = (kind: RxSpan["kind"]) =>
  ({
    unplugged: "not plugged in",
    busy: "taken by another program",
    stalled: "sending nothing",
    failed: "not working",
  })[kind] ?? kind;

/** Said once, where the map holds marks of a kind of radio the server keeps only in memory; each
 * kind by its name in a sentence (`nameOf`: the server's, lib/kinds.ts). */
export function memoryWords(
  classes: readonly string[],
  nameOf: (kind: string) => string,
): string | null {
  if (!classes.length) return null;
  const list = classes.map(nameOf),
    and = list.some((n) => / and /.test(n)) ? ", and " : " and "; // a name with "and" in it stays one
  const said =
    list.length === 1 ? list[0] : `${list.slice(0, -1).join(", ")}${and}${list[list.length - 1]}`;
  return `The marks for ${said} last only until Wavescribe stops.`;
}

/** The times written along the top: every 10 minutes for an hour, every 3 hours for a day, each
 * midnight for a week, on this machine's clock, newest first. */
export function axisTicks(
  hours: number,
  now: number,
  offsetS = -new Date(now * 1000).getTimezoneOffset() * 60,
): number[] {
  const step = hours <= 1 ? 600 : hours <= 24 ? 3 * 3600 : 86400,
    since = now - hours * 3600,
    out: number[] = [];
  for (let t = Math.floor((now + offsetS) / step) * step - offsetS; t >= since; t -= step)
    out.push(t);
  return out;
}

/** Where focus goes from dot `at` (row, index) with a key: ← → along its row, ↑ ↓ to the nearest in
 * time on the row above or below, Home and End to its row's ends; null where it stays. */
export function nextDot(
  rows: readonly (readonly { x: number }[])[],
  at: readonly [number, number],
  key: string,
): [number, number] | null {
  const [r, i] = at,
    row = rows[r];
  if (!row) return null;
  if (key === "ArrowLeft") return i > 0 ? [r, i - 1] : null;
  if (key === "ArrowRight") return i < row.length - 1 ? [r, i + 1] : null;
  if (key === "Home") return [r, 0];
  if (key === "End") return [r, row.length - 1];
  if (key !== "ArrowUp" && key !== "ArrowDown") return null;
  const x = row[i].x;
  for (
    let k = r + (key === "ArrowUp" ? -1 : 1);
    k >= 0 && k < rows.length;
    k += key === "ArrowUp" ? -1 : 1
  ) {
    if (!rows[k].length) continue;
    let best = 0;
    rows[k].forEach((d, j) => {
      if (Math.abs(d.x - x) < Math.abs(rows[k][best].x - x)) best = j;
    });
    return [k, best];
  }
  return null;
}
