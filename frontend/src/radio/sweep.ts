// A look around in motion on the dial: for each receiver the look holds, the stretch it sweeps now
// (its outlined window on the scale glides there, and its lane shows that stretch), the stretch's
// spectrum once it is swept, and what it found there as the finds come in. The server sends a
// stretch's spectrum when the stretch is done, as the receiver moves on; so a finished stretch
// stays in its lane a few seconds, said to be done, before the lane follows the receiver. The
// page only shows: nothing here moves a receiver.
import { useEffect, useRef, useState } from "react";
import { hasEdges, isLooking, type Look, type LookFind, type ScanJob, type Spectrum } from "./look";
import { quiet, type Rules } from "./offers";

/** How long a finished stretch stays in its lane once the receiver has moved on. */
export const DWELL_MS = 3000;
/** How long a find is New after this page first saw it. */
export const NEW_MS = 60_000;

/** A find written in a sweeping lane. */
export interface SweepFind {
  key: string;
  mhz: number;
  label: string;
  /** First seen within NEW_MS, of a kind that isn't quiet. */
  isNew: boolean;
  /** Of a kind that stays quiet until hearing it is confirmed (offers.ts): seen, never New. */
  seenOnly: boolean;
}

/** What a sweeping receiver's lane shows. */
export interface LaneSweep {
  lo: number;
  hi: number;
  /** Which stretch it is, of how many the look sweeps. */
  n: number;
  of: number;
  /** Sweeping it, naming its stations, or done (kept in the lane a moment). */
  phase: "sweep" | "rds" | "done";
  spectrum: Spectrum | null;
  finds: SweepFind[];
}

/** A stretch kept in its lane after the receiver moved on. */
export interface Held {
  run: number;
  n: number;
  until: number;
}

/** Which stretch each receiver is on, by its index in `runs`: the run with its edges and its
 * receiver (a receiver letting go has none). */
function onRun(l: Look, id: string): number {
  const r = l.receivers.find((x) => x.id === id);
  if (!r || r.phase === "letting_go" || !hasEdges(r)) return -1;
  const i = l.runs.findIndex(
    (x) => x.receiver === id && x.lo_mhz === r.lo_mhz && x.hi_mhz === r.hi_mhz,
  );
  return i >= 0 ? i : l.runs.findIndex((x) => x.lo_mhz === r.lo_mhz && x.hi_mhz === r.hi_mhz);
}

/** Its place in the look, counting the stretches done first, then those being swept now in order. */
function placeOf(l: Look, run: number): number {
  const active = l.runs
    .map((r, i) => ({ r, i }))
    .filter(({ r }) => r.state === "sweeping" || r.state === "naming");
  const k = active.findIndex((a) => a.i === run);
  return l.runs.filter((r) => r.state === "done").length + (k >= 0 ? k + 1 : 0);
}

/** Its name in the lane: the name it sends (RDS), else its channel as the band names it, else its
 * frequency. */
export function findLabel(s: LookFind, fmt: (mhz: number, mode: string | null) => string): string {
  return s.rds?.ps?.trim() || (s.channel != null && s.label ? s.label : fmt(s.mhz, s.mode));
}

/** What the look found between `lo` and `hi`, of every kind, never its own spurs: New for NEW_MS
 * after `firstSeen` says the page first saw it, a kind that stays quiet until hearing it is
 * confirmed only seen (the server's table, `rules`). */
export function findsIn(
  l: Look,
  lo: number,
  hi: number,
  firstSeen: ReadonlyMap<number, number>,
  now: number,
  fmt: (mhz: number, mode: string | null) => string,
  rules?: Rules | null,
): SweepFind[] {
  return l.signals
    .filter((s) => !s.spur && s.mhz >= lo && s.mhz <= hi)
    .map((s) => {
      const seenOnly = quiet(rules, s.privacy),
        t = firstSeen.get(s.freq_hz) ?? 0;
      return {
        key: `f-${s.freq_hz}`,
        mhz: s.mhz,
        label: findLabel(s, fmt),
        isNew: !seenOnly && t > 0 && now - t < NEW_MS,
        seenOnly,
      };
    })
    .sort((a, b) => Number(b.isNew) - Number(a.isNew) || b.mhz - a.mhz);
}

/** Where each receiver was when last seen: its run, and the place it was given then. */
export type Last = Record<string, { run: number; n: number }>;

/** Each sweeping receiver's lane now, and the stretches kept a moment (from `held` before, and
 * any a receiver has just finished and left). `last` is where each receiver was before. */
export function laneSweeps(
  l: Look | null,
  last: Readonly<Last>,
  held: Readonly<Record<string, Held>>,
  firstSeen: ReadonlyMap<number, number>,
  now: number,
  fmt: (mhz: number, mode: string | null) => string,
  rules?: Rules | null,
): { sweeps: Record<string, LaneSweep>; held: Record<string, Held>; last: Last } {
  const sweeps: Record<string, LaneSweep> = {},
    nextHeld: Record<string, Held> = {},
    nextLast: Last = {};
  if (!l) return { sweeps, held: nextHeld, last: nextLast };
  const ids = new Set([
    ...l.receivers.map((r) => r.id),
    ...Object.keys(last),
    ...Object.keys(held),
  ]);
  for (const id of ids) {
    const run = isLooking(l) ? onRun(l, id) : -1,
      was = last[id];
    // the place it keeps while on the same stretch, as stretches finish around it
    if (run >= 0) nextLast[id] = { run, n: was?.run === run ? was.n : placeOf(l, run) };
    // it has just left a stretch that is done: that stretch stays a moment, at the place it had
    let h = held[id];
    if (was != null && was.run !== run && l.runs[was.run]?.state === "done" && l.spectra[was.run])
      h = { run: was.run, n: was.n, until: now + DWELL_MS };
    if (h && h.until > now && l.runs[h.run]) {
      nextHeld[id] = h;
      const r = l.runs[h.run];
      if (hasEdges(r))
        sweeps[id] = {
          lo: r.lo_mhz,
          hi: r.hi_mhz,
          n: h.n,
          of: l.runs_total || l.runs.length,
          phase: "done",
          spectrum: l.spectra[h.run] ?? null,
          finds: findsIn(l, r.lo_mhz, r.hi_mhz, firstSeen, now, fmt, rules),
        };
      continue;
    }
    if (run < 0) continue;
    const r = l.runs[run],
      rx = l.receivers.find((x) => x.id === id)!;
    if (!hasEdges(r)) continue;
    sweeps[id] = {
      lo: r.lo_mhz,
      hi: r.hi_mhz,
      n: nextLast[id].n,
      of: l.runs_total || l.runs.length,
      phase: r.state === "done" ? "done" : rx.phase === "rds" ? "rds" : "sweep",
      spectrum: l.spectra[run] ?? null,
      finds: findsIn(l, r.lo_mhz, r.hi_mhz, firstSeen, now, fmt, rules),
    };
  }
  return { sweeps, held: nextHeld, last: nextLast };
}

/** A receiver's own scan (the radio view's `scan`), drawn in its lane as a look's stretch is:
 * the stretch it sweeps, what it found there so far, and its picture once it has one; a scan just
 * ended stays a moment (`ended`, when the page saw it end), so its picture is seen. Nothing for a
 * receiver that isn't on the dial, or a scan that ended before the page saw it run. */
export function scanLane(
  s: ScanJob | null | undefined,
  ids: readonly string[],
  ended: number | null,
  now: number,
  fmt: (mhz: number, mode: string | null) => string,
  rules?: Rules | null,
): Record<string, LaneSweep> {
  if (!s || !ids.includes(s.device)) return {};
  const done = s.phase === "done" || s.phase === "error";
  if (done && (ended == null || now - ended > DWELL_MS || s.phase === "error")) return {};
  const finds = s.signals
    .filter((f) => !f.spur && f.mhz >= s.start_mhz && f.mhz <= s.stop_mhz)
    .map((f) => ({
      key: `f-${f.freq_hz}`,
      mhz: f.mhz,
      label: findLabel(f, fmt),
      isNew: false,
      seenOnly: quiet(rules, f.privacy),
    }))
    .sort((a, b) => b.mhz - a.mhz);
  return {
    [s.device]: {
      lo: s.start_mhz,
      hi: s.stop_mhz,
      n: 0,
      of: 0,
      phase: done ? "done" : s.phase === "rds" ? "rds" : "sweep",
      spectrum: s.spectrum,
      finds,
    },
  };
}

/** How far a running scan has got, as a share of it, while it says; null when it can't. */
export const scanShare = (s: ScanJob | null | undefined): number | null =>
  s && s.phase === "sweep" && s.total > 1
    ? Math.max(0, Math.min(99, Math.round((100 * s.done) / s.total)))
    : null;

/** The scan's lane, kept a moment once the page saw it end. */
export function useScanLane(
  s: ScanJob | null | undefined,
  ids: readonly string[],
  fmt: (mhz: number, mode: string | null) => string,
  rules?: Rules | null,
): Record<string, LaneSweep> {
  const seen = useRef<{ started: string | null; ended: number | null }>({
    started: null,
    ended: null,
  });
  const [, setTick] = useState(0);
  const running = !!s && s.phase !== "done" && s.phase !== "error",
    key = s ? `${s.device}@${s.started}` : null;
  if (running) seen.current = { started: key, ended: null };
  else if (s && seen.current.started === key && seen.current.ended == null)
    seen.current.ended = Date.now();
  const ended = seen.current.ended;
  useEffect(() => {
    if (ended == null) return;
    const t = setTimeout(() => setTick((n) => n + 1), DWELL_MS + 50);
    return () => clearTimeout(t);
  }, [ended]);
  return scanLane(s, ids, ended, Date.now(), fmt, rules);
}

/** A sweeping lane's caption: "sweeping 87.4–108.1 MHz · 2 of 5". */
export function sweepWords(
  s: Pick<LaneSweep, "lo" | "hi" | "n" | "of" | "phase">,
  range: (lo: number, hi: number) => string,
): string {
  const at = `${range(s.lo, s.hi)} MHz`,
    of = s.n > 0 && s.of > 0 ? ` · ${s.n} of ${s.of}` : "";
  if (s.phase === "rds") return `naming the stations in ${at}${of}`;
  if (s.phase === "done") return `swept ${at}${of} · done`;
  return `sweeping ${at}${of}`;
}

/** The one calm label under it, what its picture is (the manual says why): the strongest each
 * frequency reached once swept, nothing new before (what was seen there earlier stays drawn), and
 * while it names FM stations the part it listens to, once `picture` says that is marked. */
export function sweepNote(s: Pick<LaneSweep, "spectrum" | "phase">, picture = false): string {
  const swept = s.spectrum ? "strongest while swept" : null;
  if (s.phase === "rds")
    return [swept, picture ? "the part it listens to for names" : "listening for names"]
      .filter(Boolean)
      .join(" · ");
  return swept ?? "nothing new until swept";
}

/** Where the part a receiver listens to while it names stations (`at`, lo and hi in MHz) lies in
 * its lane, `h` px tall, showing `lo`–`hi`: its top and height in px, highest frequency at the
 * top as on the scale. None unless the lane is naming the stations in its stretch. */
export function namingStrip(
  sw: Pick<LaneSweep, "phase"> | null,
  at: readonly [number, number] | null,
  lo: number,
  hi: number,
  h: number,
): { top: number; h: number } | null {
  if (sw?.phase !== "rds" || !at || !(hi > lo) || !(at[1] > at[0])) return null;
  const y = (mhz: number) => ((hi - mhz) / (hi - lo)) * h;
  return { top: y(at[1]), h: y(at[0]) - y(at[1]) };
}

/** A spectrum as a path in a lane `w` × `h` px (frequency down, highest at the top as on the scale;
 * level out from the right edge, where the scale is): at most one point a pixel row, the strongest
 * there; the middle of the levels (the noise floor, about) at the edge, the strongest across
 * `reach` of the width, so what stands out of the noise does; never fewer than MIN_DB across it,
 * so a stretch of noise alone stays low. */
const MIN_DB = 20;
export function spectrumPath(
  s: Spectrum,
  lo: number,
  hi: number,
  w: number,
  h: number,
  reach = 0.82,
): { line: string; fill: string } | null {
  const n = s.db.length;
  if (n < 2 || !(hi > lo) || h < 2 || w < 2) return null;
  const rows = Math.max(2, Math.round(h)),
    peak: number[] = new Array(rows).fill(-Infinity);
  const step = (s.stop_mhz - s.start_mhz) / (n - 1);
  for (let i = 0; i < n; i++) {
    const f = s.start_mhz + i * step;
    if (f < lo || f > hi) continue;
    const y = Math.min(rows - 1, Math.max(0, Math.round(((hi - f) / (hi - lo)) * (rows - 1))));
    if (s.db[i] > peak[y]) peak[y] = s.db[i];
  }
  const got = peak.filter((v) => v > -Infinity).sort((a, b) => a - b);
  if (got.length < 2) return null;
  const floor = got[Math.floor(got.length * 0.5)],
    top = got[got.length - 1],
    span = Math.max(MIN_DB, top - floor);
  const pts: string[] = [];
  for (let y = 0; y < rows; y++) {
    if (peak[y] === -Infinity) continue;
    const x = w - Math.max(0, Math.min(1, (peak[y] - floor) / span)) * w * reach;
    pts.push(`${x.toFixed(1)} ${((y / (rows - 1)) * h).toFixed(1)}`);
  }
  if (pts.length < 2) return null;
  const line = `M${pts.join(" L")}`,
    y0 = pts[0].split(" ")[1],
    y1 = pts[pts.length - 1].split(" ")[1];
  return { line, fill: `${line} L${w} ${y1} L${w} ${y0} Z` };
}

/** The lanes of a look in motion, kept as the look is polled. */
export function useSweeps(
  l: Look | null,
  fmt: (mhz: number, mode: string | null) => string,
  rules?: Rules | null,
): Record<string, LaneSweep> {
  const state = useRef<{
    last: Last;
    held: Record<string, Held>;
    seen: Map<number, number>;
    started: number | null;
    first: boolean;
  }>({ last: {}, held: {}, seen: new Map(), started: null, first: true });
  const [tick, setTick] = useState(0);
  const now = Date.now(),
    st = state.current;
  // New is for this look: what it finds while the page watches. What a look had already found
  // when the page opened on it is not New.
  if (l && l.started !== st.started) {
    st.seen = new Map();
    st.started = l.started;
  }
  if (l)
    for (const s of l.signals)
      if (!st.seen.has(s.freq_hz)) st.seen.set(s.freq_hz, st.first ? 0 : now);
  if (l) st.first = false;
  const out = laneSweeps(l, st.last, st.held, st.seen, now, fmt, rules);
  st.last = out.last;
  st.held = out.held;
  // a kept stretch leaves its lane when its moment is over, even without a new poll
  const until = Math.min(Infinity, ...Object.values(out.held).map((h) => h.until));
  useEffect(() => {
    if (until === Infinity) return;
    const t = setTimeout(() => setTick((n) => n + 1), Math.max(50, until - Date.now() + 20));
    return () => clearTimeout(t);
  }, [until, tick]);
  return out.sweeps;
}
