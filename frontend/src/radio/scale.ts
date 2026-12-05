// The Radio screen's geometry: the ruler from the tuner's lowest frequency at the bottom to its
// highest at the top, on a logarithmic scale; the receivers' windows on it, true to size; one lane
// per receiver laid out beside the ruler so that lanes never cross; the funnel joining a lane to
// its window; a lane's own scale; and how time runs left from the ruler in a waterfall. Pure
// functions, so they can be tested without a page.
import { AIR_HF_IDS, HAM_HF_IDS, SHIPS_HF_IDS, SW_IDS } from "../manage/bands";

export type Span = readonly [number, number];

/** Below 30 MHz the whole scale names only medium wave, and shortwave as one; shortwave's metre
 * bands are named from 2 times closer, the amateurs', ships' and aircraft's from 4 times; until
 * then they are drawn as dim bars with no name. */
const SW_BANDS = new Set(SW_IDS);
const OTHER_HF = new Set([...HAM_HF_IDS, ...SHIPS_HF_IDS, ...AIR_HF_IDS]);

/** Whether the scale leaves band `id` unnamed, a dim bar, `z` times closer (1: the whole scale),
 * with `chosen` the band chosen (from Go to, a find or a link), which is always named. */
export function unnamed(id: string, z: number, chosen: string | null): boolean {
  if (id === chosen) return false;
  if (z < 2) return SW_BANDS.has(id) || OTHER_HF.has(id);
  return z < 4 && OTHER_HF.has(id);
}

/** Whether band `id` is gathered under the one name Shortwave, `z` times closer: on the whole
 * scale, where its metre bands have no names of their own. */
export const underShortwave = (id: string, z: number): boolean => z < 2 && SW_BANDS.has(id);

/** The bottom and the top of the ruler where the receivers don't say otherwise, in MHz: what a
 * tuner without an upconverter reaches. Each receiver's own reach (`tunes_mhz`) sets the ends. */
export const LO = 24;
export const HI = 1766;

/** The map's columns and margins, in px: the funnel, the ruler, the band names, a lane's level
 * trace and its own scale, and the room left above and below the ruler. */
export interface Dims {
  fun: number;
  rul: number;
  lab: number;
  lvl: number;
  tks: number;
  pad: number;
  pb: number;
}
export const DESK: Dims = { fun: 124, rul: 66, lab: 236, lvl: 40, tks: 52, pad: 30, pb: 46 };

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export interface Ruler {
  /** Where `mhz` sits, in px from the top of the map; frequencies past the tuner sit at its ends.
   * Zoomed in, what lies outside the part in view sits above or below the ruler's run. */
  y(mhz: number): number;
  /** The frequency at `y` px from the top, kept inside the tuner's range. */
  mhz(y: number): number;
  /** The part of the scale in view, lowest and highest MHz: `ends` unless zoomed in. */
  view: Span;
}

/** The ruler on a map `height` px tall: the top of the part in view (`view`; by default all that
 * the receivers reach, `ends`, lowest and highest MHz) `d.pad` px from the top, its bottom `d.pb`
 * px from the bottom, log frequency in between. */
export function makeRuler(
  height: number,
  d: Pick<Dims, "pad" | "pb"> = DESK,
  ends: Span = [LO, HI],
  view?: Span | null,
): Ruler {
  const [lo, hi] = ends[0] > 0 && ends[1] > ends[0] ? ends : [LO, HI];
  const [vlo, vhi] = view && view[0] >= lo && view[1] <= hi && view[1] > view[0] ? view : [lo, hi];
  const l0 = Math.log(lo),
    l1 = Math.log(hi),
    v0 = Math.log(vlo),
    v1 = Math.log(vhi),
    run = Math.max(1, height - d.pad - d.pb);
  return {
    y: (mhz) => d.pad + ((v1 - Math.log(clamp(mhz, lo, hi))) / (v1 - v0)) * run,
    mhz: (y) => Math.exp(clamp(v1 - ((y - d.pad) / run) * (v1 - v0), l0, l1)),
    view: [vlo, vhi],
  };
}

/** How close the scale comes: the whole of it, or 2, 4, 8 or 16 times closer. */
export const ZOOMS = [1, 2, 4, 8, 16] as const;

/** A view of the scale, zoomed in: `z` times closer than the whole, around the middle `c` (in log
 * MHz). The whole scale is null. */
export interface View {
  z: number;
  c: number;
}

/** A view kept inside `ends` (its middle moved so that it doesn't run past either), null for the
 * whole scale. */
export function clampView(ends: Span, v: View | null): View | null {
  if (!v || !(v.z > 1)) return null;
  const z = Math.min(ZOOMS[ZOOMS.length - 1], v.z),
    l0 = Math.log(ends[0]),
    l1 = Math.log(ends[1]),
    h = (l1 - l0) / 2 / z;
  return { z, c: clamp(v.c, l0 + h, l1 - h) };
}

/** The part of the scale a view shows, lowest and highest MHz: all of `ends` for the whole scale. */
export function viewSpan(ends: Span, v: View | null): Span {
  const w = clampView(ends, v);
  if (!w) return ends;
  const h = (Math.log(ends[1]) - Math.log(ends[0])) / 2 / w.z;
  // never a rounding past the ends, which the ruler would take for no view at all
  return [Math.max(ends[0], Math.exp(w.c - h)), Math.min(ends[1], Math.exp(w.c + h))];
}

/** One step closer (`dir` 1) or farther (−1), keeping `at` MHz where it is on the screen; at the
 * whole scale or as close as it goes, the view stays and says which (`limit`). */
export function zoomView(
  ends: Span,
  v: View | null,
  dir: 1 | -1,
  at: number,
): { view: View | null; limit: "whole" | "closest" | null } {
  const z0 = clampView(ends, v)?.z ?? 1,
    i = ZOOMS.indexOf(z0 as (typeof ZOOMS)[number]);
  const z = ZOOMS[clamp(i + dir, 0, ZOOMS.length - 1)];
  if (z === z0) return { view: clampView(ends, v), limit: dir < 0 ? "whole" : "closest" };
  if (z === 1) return { view: null, limit: null };
  const [a, b] = viewSpan(ends, v).map(Math.log),
    f = Math.log(clamp(at, ends[0], ends[1]));
  // where `at` sits from the top of the view, 0 to 1, stays where it sits
  const p = (b - f) / (b - a),
    span = (Math.log(ends[1]) - Math.log(ends[0])) / z;
  return { view: clampView(ends, { z, c: f + p * span - span / 2 }), limit: null };
}

/** The view moved along the scale by `dl` in log MHz (up, to higher frequencies, when positive). */
export function panView(ends: Span, v: View | null, dl: number): View | null {
  const w = clampView(ends, v);
  return w && clampView(ends, { z: w.z, c: w.c + dl });
}

/** The view moved just enough to show `lo` to `hi` MHz (a band, a receiver's window) with a
 * margin of a tenth of the view; its middle where it doesn't fit. The whole scale shows anything. */
export function viewShowing(ends: Span, v: View | null, lo: number, hi: number): View | null {
  const w = clampView(ends, v);
  if (!w) return null;
  const [a, b] = viewSpan(ends, w).map(Math.log),
    m = (b - a) / 10,
    l = Math.log(lo),
    h = Math.log(hi);
  if (h - l > b - a - 2 * m) return clampView(ends, { z: w.z, c: (l + h) / 2 });
  if (l < a + m) return clampView(ends, { z: w.z, c: w.c - (a + m - l) });
  if (h > b - m) return clampView(ends, { z: w.z, c: w.c + (h - (b - m)) });
  return w;
}

/** The closest view that shows all of `lo` to `hi` MHz, with a tenth of it to spare on each side,
 * around its middle; the whole scale where none closer does. */
export function viewOver(ends: Span, lo: number, hi: number): View | null {
  const all = Math.log(ends[1]) - Math.log(ends[0]),
    need = (Math.log(hi) - Math.log(lo)) * 1.25;
  const z = [...ZOOMS].reverse().find((k) => all / k >= need) ?? 1;
  return clampView(ends, { z, c: (Math.log(lo) + Math.log(hi)) / 2 });
}

/** The view's words for a screen reader and the zoom's own label: "4 times closer: 88 to 115 MHz",
 * or "the whole scale, 24 to 1766 MHz". */
export function viewWords(ends: Span, v: View | null): string {
  const w = clampView(ends, v),
    [lo, hi] = viewSpan(ends, w),
    f = (x: number) => (x < 10 ? x.toFixed(1) : String(Math.round(x)));
  return w
    ? `${w.z} times closer: ${f(lo)} to ${f(hi)} MHz`
    : `The whole scale, ${f(lo)} to ${f(hi)} MHz`;
}

/** A tick on the ruler, and its number where it carries one. */
export interface Tick {
  mhz: number;
  y: number;
  label: string | null;
}

/** The ruler's ticks: on the whole scale, the usual ones (TICKS, numbered where MAJOR); zoomed in,
 * in each decade the finest round step that leaves `gap` px between ticks, numbered at the finest
 * round step that leaves `labelGap` px, and no number crowding the one above it. */
export function rulerTicks(r: Ruler, ends: Span, gap = 7, labelGap = 26): Tick[] {
  const [lo, hi] = r.view;
  if (lo <= ends[0] * (1 + 1e-9) && hi >= ends[1] * (1 - 1e-9))
    return TICKS.filter((v) => v >= ends[0] && v <= ends[1]).map((v) => ({
      mhz: v,
      y: r.y(v),
      label: MAJOR.has(v) ? String(v) : null,
    }));
  const out: Tick[] = [];
  const steps = (k: number) =>
    [-3, -2, -1, 0].flatMap((e) => [1, 2, 5].map((m) => m * 10 ** (k + e)));
  for (let k = Math.floor(Math.log10(lo)); 10 ** k <= hi; k++) {
    const d0 = Math.max(lo, 10 ** k),
      d1 = Math.min(hi, 10 ** (k + 1));
    if (d1 <= d0) continue;
    // two ticks a step apart are closest at the top of this decade's part
    const apart = (s: number) => r.y(d1 - s) - r.y(d1);
    const all = steps(k),
      tick = all.find((s) => apart(s) >= gap) ?? 10 ** k;
    const num =
      all.find(
        (s) =>
          s >= tick && Math.abs(s / tick - Math.round(s / tick)) < 1e-9 && apart(s) >= labelGap,
      ) ?? 10 ** (k + 1);
    for (let n = Math.ceil(d0 / tick - 1e-9); n * tick < d1 + (d1 === hi ? 1e-9 : -1e-9); n++) {
      const v = +(n * tick).toFixed(6);
      const named = Math.abs(v / num - Math.round(v / num)) < 1e-6;
      out.push({ mhz: v, y: r.y(v), label: named ? String(+v.toFixed(3)) : null });
    }
  }
  // highest first, as read down the ruler; a number too near the one above it goes
  out.sort((a, b) => a.y - b.y);
  let last = -Infinity;
  for (const t of out) {
    if (!t.label) continue;
    if (t.y - last < labelGap - 4) t.label = null;
    else last = t.y;
  }
  return out;
}

/** A receiver's window as the part of the scale in view shows it: the drawn box (windowBox) kept
 * between `top` and `bottom` px; a window wholly outside comes to a point at the edge it lies past
 * (`off`: "up" above the view, "down" below it). */
export function inView(
  w: { top: number; height: number; mid: number },
  top: number,
  bottom: number,
): { top: number; height: number; mid: number; off: "up" | "down" | null } {
  if (w.top + w.height < top) return { top, height: 0, mid: top, off: "up" };
  if (w.top > bottom) return { top: bottom, height: 0, mid: bottom, off: "down" };
  const t = Math.max(top, w.top),
    b = Math.min(bottom, w.top + w.height);
  return { top: t, height: b - t, mid: (t + b) / 2, off: null };
}

/** The ruler's two ends for receivers that reach `reaches` (each a list of ranges): the lowest
 * and the highest MHz any of them reaches; the tuner's own when there are none. */
export function rulerEnds(reaches: readonly (readonly Span[])[]): Span {
  let lo = Infinity,
    hi = -Infinity;
  for (const rs of reaches) for (const [a, b] of rs) [lo, hi] = [Math.min(lo, a), Math.max(hi, b)];
  return lo < hi ? [lo, hi] : [LO, HI];
}

/** The ruler's tick marks, in MHz, and the ones that carry their number: 1, 3 and 10 where it
 * reaches medium wave and shortwave, numbered as My setup's column numbers them. */
export const TICKS = [
  1, 3, 10, 30, 40, 50, 60, 70, 80, 90, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1500,
];
export const MAJOR = new Set([1, 3, 10, 30, 50, 100, 200, 500, 1000, 1500]);

/** Where a receiver's window is drawn on the ruler: true to size, but never under `min` px so it
 * can always be found, around the same middle. */
export function windowBox(
  span: Span,
  r: Ruler,
  min = 3,
): { top: number; height: number; mid: number } {
  const y1 = r.y(span[1]),
    y2 = r.y(span[0]),
    mid = (y1 + y2) / 2,
    h = Math.max(min, y2 - y1);
  return { top: mid - h / 2, height: h, mid };
}

/** Lays items out along one axis without overlap, each as near its `ideal` middle as it can be:
 * items that would touch are merged into a cluster centred on their ideals, and clusters stay
 * between `lo` and `hi`. Returns each item's top, in the order given. */
export function layout1D(
  items: readonly { ideal: number; h: number }[],
  gap: number,
  lo: number,
  hi: number,
): number[] {
  interface Cluster {
    members: number[];
    top: number;
    h: number;
  }
  const order = items.map((_, i) => i).sort((a, b) => items[a].ideal - items[b].ideal);
  const place = (c: Cluster) => {
    let off = 0,
      sum = 0;
    c.members.forEach((i, k) => {
      if (k) off += gap;
      sum += items[i].ideal - items[i].h / 2 - off;
      off += items[i].h;
    });
    c.h = off;
    c.top = clamp(sum / c.members.length, lo, Math.max(lo, hi - c.h));
  };
  const cl: Cluster[] = order.map((i) => ({ members: [i], top: 0, h: 0 }));
  cl.forEach(place);
  for (let guard = 0; guard < 200; guard++) {
    let merged = false;
    for (let k = 1; k < cl.length; k++) {
      const a = cl[k - 1],
        b = cl[k];
      if (a.top + a.h + gap > b.top + 0.01) {
        const c: Cluster = { members: a.members.concat(b.members), top: 0, h: 0 };
        place(c);
        cl.splice(k - 1, 2, c);
        merged = true;
        break;
      }
    }
    if (!merged) break;
  }
  const tops = new Array<number>(items.length);
  for (const c of cl) {
    let y = c.top;
    for (const i of c.members) {
      tops[i] = y;
      y += items[i].h + gap;
    }
  }
  return tops;
}

/** The tallest a lane gets with `n` lanes on the map; more lanes, shorter each. */
const LANE_CAP = [0, 440, 320, 226, 200];
export const LANE_GAP = 16;
export const LANE_MIN = 60;

/** How tall each of `n` lanes is on a map `height` px tall. */
export function laneHeight(n: number, height: number, d: Pick<Dims, "pad" | "pb"> = DESK): number {
  if (!n) return 0;
  const room = height - d.pad - d.pb - LANE_GAP * (n - 1);
  return Math.max(LANE_MIN, Math.min(LANE_CAP[n] ?? LANE_CAP[LANE_CAP.length - 1], room / n));
}

export interface LanePlace {
  id: string;
  /** The lane's top and height, in px from the top of the map. */
  top: number;
  h: number;
  /** The receiver's window on the ruler. */
  win: { top: number; height: number; mid: number };
}

/** One lane per receiver, each beside its window as near as the others allow, in the order given. */
export function laneLayout(
  windows: readonly { id: string; span: Span }[],
  height: number,
  r: Ruler,
  d: Pick<Dims, "pad" | "pb"> = DESK,
): LanePlace[] {
  const h = laneHeight(windows.length, height, d);
  const wins = windows.map((w) => windowBox(w.span, r));
  const tops = layout1D(
    wins.map((w) => ({ ideal: w.mid, h })),
    LANE_GAP,
    d.pad,
    height - d.pb,
  );
  return windows.map((w, i) => ({ id: w.id, top: tops[i], h, win: wins[i] }));
}

/** The filled funnel from a lane's right edge (x `x0`, from `top` to `bottom`) to its window on
 * the ruler (x `x1`, from `y1` to `y2`): two eased curves and the two straight ends. */
export function funnelPath(
  x0: number,
  x1: number,
  top: number,
  bottom: number,
  y1: number,
  y2: number,
): string {
  const k = (x1 - x0) * 0.55,
    f = (v: number) => +v.toFixed(1);
  return `M${f(x0)} ${f(top)} C${f(x0 + k)} ${f(top)} ${f(x1 - k)} ${f(y1)} ${f(x1)} ${f(y1)} L${f(x1)} ${f(y2)} C${f(x1 - k)} ${f(y2)} ${f(x0 + k)} ${f(bottom)} ${f(x0)} ${f(bottom)} Z`;
}

/** One edge of a funnel, from `a` on the lane to `b` on the ruler. */
export function funnelEdge(x0: number, x1: number, a: number, b: number): string {
  const k = (x1 - x0) * 0.55,
    f = (v: number) => +v.toFixed(1);
  return `M${f(x0)} ${f(a)} C${f(x0 + k)} ${f(a)} ${f(x1 - k)} ${f(b)} ${f(x1)} ${f(b)}`;
}

/** Inside a lane `h` px tall showing `lo` to `hi` MHz (highest at the top): where `mhz` is. */
export const laneY = (mhz: number, lo: number, hi: number, h: number) =>
  ((hi - mhz) / (hi - lo)) * h;
/** …and the frequency at `y`. */
export const laneMhz = (y: number, lo: number, hi: number, h: number) => hi - (y / h) * (hi - lo);

/** How far down a lane its caption reaches (one line from 8 px), and how tall a name's label is. */
export const CAP_PX = 28;
export const LABEL_PX = 18;

/** Where a lane writes the names of what is in its window (`ys`, each line's height from the
 * lane's top, most important first): over its line, or under it where over would reach into the
 * caption, and never up into the caption, which runs across the lane however narrow it is. A name
 * that would crowd one already placed, or run past the lane's foot, is left out. For each placed
 * name: its index in `ys`, its label's top, and whether that is under its line. */
export function placeLabels(
  ys: readonly number[],
  h: number,
): { i: number; top: number; below: boolean }[] {
  const out: { i: number; top: number; below: boolean }[] = [];
  ys.forEach((y, i) => {
    if (!(y >= 0) || y > h - 4) return;
    let top = y - 2 - LABEL_PX,
      below = false;
    if (top < CAP_PX) {
      top = Math.max(y + 2, CAP_PX);
      below = true;
    }
    if (top + LABEL_PX > h || out.some((o) => Math.abs(o.top - top) < 15)) return;
    out.push({ i, top, below });
  });
  return out;
}

const STEPS = [0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100];

/** A lane's own scale: the finest round step that leaves at least 34 px between numbers (a
 * receiver's window of a few MHz, or a look's stretch of tens while it sweeps), and its marks,
 * none within 8 px of the lane's ends. */
export function laneTicks(
  lo: number,
  hi: number,
  h: number,
): { mhz: number; y: number; label: string | null; on?: boolean }[] {
  const span = hi - lo;
  if (!(span > 0) || !(h > 0)) return [];
  const step = STEPS.find((s) => span / s <= h / 34) ?? STEPS[STEPS.length - 1];
  const dec = step >= 1 ? (Number.isInteger(step) ? 0 : 1) : step >= 0.1 ? 1 : step >= 0.01 ? 2 : 3;
  const out: { mhz: number; y: number; label: string | null }[] = [];
  for (let n = Math.ceil(lo / step - 1e-9); n * step <= hi + 1e-9; n++) {
    const mhz = +(n * step).toFixed(6),
      y = laneY(mhz, lo, hi, h);
    if (y < 8 || y > h - 8) continue;
    out.push({ mhz, y, label: mhz.toFixed(dec) });
  }
  return out;
}

/** How far back a waterfall goes, in seconds. */
export const HISTORY_S = 600;
/** The pace the time axis is drawn at: px per second in its recent part. */
export const PX_PER_S = 8;

export interface TimeMap {
  /** The lane's width, and where the recent part starts: right of `old`, a second is PX_PER_S px. */
  w: number;
  old: number;
  /** Where something `age` seconds old is drawn, from the left; now is at the right edge. */
  x(age: number): number;
  /** How old what is drawn at `x` is, in seconds. */
  age(x: number): number;
}

/** Time runs left from the ruler: the last stretch at a steady pace (half the width, at most
 * 240 px, at least 40), older time squeezed logarithmically, HISTORY_S in all. */
export function timeMap(w: number): TimeMap {
  const recent = clamp(Math.round(w * 0.5), 40, 240),
    old = w - recent;
  const r = recent / PX_PER_S,
    lr = Math.log(HISTORY_S / r);
  return {
    w,
    old,
    x: (a) => (a <= r ? w - a * PX_PER_S : old * (1 - Math.log(a / r) / lr)),
    age: (x) => (x >= old ? (w - x) / PX_PER_S : r * Math.exp((1 - x / old) * lr)),
  };
}

/** The time axis's labels at a lane `w` px wide, newest first: "now" at the right edge (written
 * leftwards from it), "10 min" at the left edge (written rightwards), the others centred on their
 * place. One that would crowd its neighbour is left out; the two ends always stay. */
export function timeLabels(w: number, minGap = 44): { x: number; label: string }[] {
  const tm = timeMap(w);
  const out: { x: number; label: string }[] = [{ x: w, label: "now" }];
  for (const [a, label] of [
    [10, "10 s"],
    [60, "1 min"],
    [300, "5 min"],
  ] as const) {
    const x = tm.x(a);
    if (out[out.length - 1].x - x >= minGap + (out.length === 1 ? 12 : 0) && x >= minGap + 24)
      out.push({ x, label });
  }
  out.push({ x: 0, label: "10 min" });
  return out;
}

/** Where a glide from `a` to `b` is at `k` (0 at its start, 1 at its end): eased in and out; or
 * only out, for one sent on again before it arrived, so each new start doesn't stall it. */
export function glideAt(a: number, b: number, k: number, ease: "inout" | "out" = "inout"): number {
  const t = Math.min(1, Math.max(0, k));
  const e = ease === "out" ? 1 - (1 - t) ** 3 : t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
  return t >= 1 ? b : a + (b - a) * e;
}
