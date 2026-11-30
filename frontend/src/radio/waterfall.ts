// A lane's waterfall: rows of levels across what a receiver sees, built from what the server
// sends (its waterfall's lines, or, from a server without them, its spectrum now and then), kept
// for ten minutes, coloured through the page's waterfall map, and the plan for drawing them with
// time running left from the ruler. Pure functions, so they can be tested without a page.
import type { TimeMap } from "./scale";

/** A spectrum as `GET /api/manage/receivers/<id>/spectrum` sends it: levels in dB across the
 * receiver's sample rate around its centre, lowest frequency first. */
export interface Spectrum {
  t: number;
  center_hz: number;
  sample_rate: number;
  db: ArrayLike<number>;
}

/** One line of a waterfall: when, where the receiver was (MHz), and a level from 0 (the noise
 * floor) to 255 for each bin, lowest frequency first. */
export interface Row {
  t: number;
  centre: number;
  lo: number;
  hi: number;
  level: Uint8Array;
  /** When the receiver came to this place, where the server says (a row kept from before it is
   * from the place it left). */
  since?: number | null;
  /** Drawn from what a look around hears while it names FM stations (the waterfall answer's
   * `looking: "naming"`): the part it listens to now, a place of its own in its lane. */
  naming?: boolean;
}

/** The noise floor of a spectrum: the level a fifth of its bins stay under. */
export function noiseFloor(db: ArrayLike<number>): number {
  const v = Array.from(db).filter(Number.isFinite).sort((a, b) => a - b);
  return v.length ? v[Math.floor((v.length - 1) * 0.2)] : 0;
}

/** How many dB over the noise floor reach full brightness. */
export const RANGE_DB = 40;

/** A row from a spectrum: each level counted from the spectrum's own noise floor, so a weak
 * antenna and a strong one both show their stations against the same dark. */
export function rowFromSpectrum(s: Spectrum): Row {
  const floor = noiseFloor(s.db), n = s.db.length, level = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const t = (s.db[i] - floor + 3) / RANGE_DB;
    level[i] = Number.isFinite(t) ? Math.round(Math.min(1, Math.max(0, t)) * 255) : 0;
  }
  const half = s.sample_rate / 2;
  return { t: s.t, centre: s.center_hz / 1e6, lo: (s.center_hz - half) / 1e6, hi: (s.center_hz + half) / 1e6, level };
}

/** A waterfall as `GET /api/manage/radio/receivers/<id>/waterfall` answers it, read: its rows,
 * and what the answer says of the receiver. */
export interface Fall {
  rows: Row[];
  /** Open only while it is looked at: nothing else runs on it. */
  viewing: boolean;
  /** Listening is paused. */
  paused: boolean;
  /** What a look around does with the receiver: sweeping (no lines meanwhile), naming the FM
   * stations it found (the lines are of the part it listens to), or nothing. */
  looking: "sweeping" | "naming" | null;
}

/** The bytes of a base64 string; null when it isn't one. */
export function bytesOf(b64: string): Uint8Array | null {
  try {
    const s = atob(b64), out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

/** A row from one waterfall line: bytes that each say `step` dB more than byte 0, counted like a
 * spectrum's levels (rowFromSpectrum), from the line's own noise floor (the byte a fifth of the
 * line stays under), so the lanes and the Listen scope colour the same strength alike. */
export function rowFromLine(t: number, bytes: Uint8Array, centre_hz: number, lo_hz: number, hi_hz: number, step: number): Row {
  const n = bytes.length, count = new Uint32Array(256);
  for (let i = 0; i < n; i++) count[bytes[i]]++;
  let floor = 0;
  for (let seen = 0, want = Math.floor((n - 1) * 0.2); floor < 255; floor++) if ((seen += count[floor]) > want) break;
  const map = new Uint8Array(256), level = new Uint8Array(n);
  for (let b = 0; b < 256; b++) map[b] = Math.round(Math.min(1, Math.max(0, ((b - floor) * step + 3) / RANGE_DB)) * 255);
  for (let i = 0; i < n; i++) level[i] = map[bytes[i]];
  return { t, centre: centre_hz / 1e6, lo: lo_hz / 1e6, hi: hi_hz / 1e6, level };
}

/** A waterfall answer read: each line a row (oldest first; a line that isn't `bins` bytes of
 * base64, or comes before the last, is left out), with `moved_at` as each row's `since`, and
 * marked `naming` while a look names FM stations with the receiver. */
export function fallOf(v: unknown): Fall {
  const o = (v && typeof v === "object" ? v : {}) as Record<string, unknown>;
  const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : null);
  const centre = num(o.center_hz), rate = num(o.sample_rate), bins = num(o.bins);
  const lo = num(o.lo_hz) ?? (centre != null && rate != null ? centre - rate / 2 : null);
  const hi = num(o.hi_hz) ?? (centre != null && rate != null ? centre + rate / 2 : null);
  const step = num(o.step_db) ?? 0, since = num(o.moved_at);
  const looking = o.looking === "sweeping" || o.looking === "naming" ? o.looking : null;
  const rows: Row[] = [];
  if (centre != null && lo != null && hi != null && hi > lo && step > 0 && Array.isArray(o.rows)) {
    for (const r of o.rows) {
      if (!Array.isArray(r) || typeof r[1] !== "string") continue;
      const t = num(r[0]), bytes = bytesOf(r[1]);
      if (t == null || !bytes || !bytes.length || (bins != null && bytes.length !== bins)) continue;
      if (rows.length && t <= rows[rows.length - 1].t) continue;
      rows.push({ ...rowFromLine(t, bytes, centre, lo, hi, step), since, ...(looking === "naming" ? { naming: true } : {}) });
    }
  }
  return { rows, viewing: o.viewing === true, paused: o.paused === true, looking };
}

/** The level of `row` at `mhz`, between the two nearest bins (bin i sits at
 * lo + (i + 0.5) · width / n); null outside what the row covers. */
export function levelAt(row: Row, mhz: number): number | null {
  const n = row.level.length;
  if (!n || mhz < row.lo || mhz > row.hi) return null;
  const b = ((mhz - row.lo) / (row.hi - row.lo)) * n - 0.5;
  const i = Math.max(0, Math.min(n - 1, Math.floor(b))), j = Math.min(n - 1, i + 1), f = Math.max(0, Math.min(1, b - i));
  return row.level[i] * (1 - f) + row.level[j] * f;
}

/** How many rows a lane keeps at most: ten minutes (HISTORY_S) at the server's eight rows a
 * second is 4800, so the oldest part of the lane is drawn out to "10 min", with room to spare. */
export const MAX_ROWS = 5000;

/** The rows of one receiver, oldest first, each with its number `k` (one more than the row
 * before), at most `maxAge` seconds old (HISTORY_S in scale.ts) and MAX_ROWS many. A row no newer
 * than the last is dropped; a row from another centre starts afresh, since the receiver moved. */
export class Rows {
  rows: (Row & { k: number })[] = [];
  private next = 0;
  readonly maxAge: number;
  constructor(maxAge = 600) {
    this.maxAge = maxAge;
  }

  /** Adds a row; "moved" when it cleared what was there, "added", or "same" when dropped. Rows
   * kept from before the receiver came to the row's place (`since`) go too, even back at the
   * same centre, and so do a look's naming rows when its own come again, and the other way. */
  push(row: Row): "added" | "moved" | "same" {
    const last = this.rows[this.rows.length - 1];
    if (last && row.t <= last.t) return "same";
    const moved = !!last && (Math.abs(row.centre - last.centre) > 1e-6 || (row.since != null && last.t < row.since) || !!row.naming !== !!last.naming);
    if (moved) this.rows = [];
    this.rows.push({ ...row, k: this.next++ });
    const cut = row.t - this.maxAge;
    let drop = 0;
    while (drop < this.rows.length - 1 && (this.rows[drop].t < cut || this.rows.length - drop > MAX_ROWS)) drop++;
    if (drop) this.rows.splice(0, drop);
    return moved ? "moved" : "added";
  }

  get latest(): (Row & { k: number }) | null {
    return this.rows[this.rows.length - 1] ?? null;
  }

  clear() {
    this.rows = [];
  }
}

/** One draw: rows `k0` to `k0 + n − 1` stretched from `x` to `x + w`, in whole device pixels
 * from the left. */
export interface BlitOp {
  k0: number;
  n: number;
  x: number;
  w: number;
}

/** How rows, oldest first, are drawn across a lane on the time map `tm` (timeMap in scale.ts) on
 * a screen of `scale` device pixels to the CSS pixel: the newest at the right edge, each recent
 * row as wide as the time since the one before (a gap longer than `maxGap` seconds stays empty),
 * older ones gathered in 16 stretches that each draw their rows squeezed together.
 *
 * Neighbours always meet: a row's left edge is where the row before it ends, worked out the same
 * way, so a stretch reaches back past its own start to the newest row of the stretch before; and
 * every edge falls on a whole device pixel, so no column is left half drawn between two draws,
 * whatever the scale (1, 1.25, 1.5, 2). Without this the background showed through as thin dark
 * lines at the stretches' fixed edges. A row that comes to no width there is covered by its
 * neighbours. */
export function blitPlan(rows: readonly { t: number; k: number }[], tm: TimeMap, maxGap = 2, scale = 1): BlitOp[] {
  if (!rows.length || tm.w <= 0 || !(scale > 0)) return [];
  const now = rows[rows.length - 1].t, ops: BlitOp[] = [];
  const px = (x: number) => Math.round(x * scale);
  // where row i ends on the right (its time), and where it starts on the left: where the row
  // before it ends, unless more than maxGap seconds lie between them
  const right = (i: number) => px(tm.x(now - rows[i].t));
  const left = (i: number) => {
    if (i > 0 && rows[i].t - rows[i - 1].t <= maxGap) return right(i - 1);
    const lone = rows.length > 1 ? rows[1].t - rows[0].t : 0.5;
    return Math.max(0, px(tm.x(now - rows[i].t + Math.min(maxGap, i > 0 ? rows[i].t - rows[i - 1].t : lone))));
  };
  // the recent part, a row at a time
  let i = rows.length - 1;
  for (; i >= 0; i--) {
    if (tm.x(now - rows[i].t) <= tm.old) break;
    const a = left(i), b = right(i);
    if (b > a) ops.push({ k0: rows[i].k, n: 1, x: a, w: b - a });
  }
  // the older part, squeezed: rows grouped by the stretch they fall in
  const parts = 16;
  for (let m = parts - 1; m >= 0 && i >= 0; m--) {
    const aMax = tm.age((tm.old * m) / parts);
    if (now - rows[i].t > aMax) continue; // the next row is older than this stretch
    let j = i;
    while (j > 0 && now - rows[j - 1].t <= aMax) j--;
    // rows j … i fall in this stretch
    const a = Math.max(0, left(j)), b = right(i);
    if (b > a) ops.push({ k0: rows[j].k, n: i - j + 1, x: a, w: b - a });
    i = j - 1;
  }
  return ops;
}

/** Draws a plan (blitPlan, in device pixels) onto a lane's canvas `g` from `ring`, which keeps row
 * k in column k % MAX_ROWS, `hd` px tall, as `to` px tall (the lane's height while the ring waits
 * to be painted again at it); a draw that runs past the ring's end is split there, at a whole
 * pixel. Squeezed stretches are smoothed; a single row is drawn sharp. */
export function drawPlan(g: CanvasRenderingContext2D, ring: CanvasImageSource, ops: readonly BlitOp[], hd: number, to = hd) {
  for (const op of ops) {
    g.imageSmoothingEnabled = op.n > 1;
    const p0 = op.k0 % MAX_ROWS, first = Math.min(op.n, MAX_ROWS - p0);
    const w1 = first < op.n ? Math.round((op.w * first) / op.n) : op.w;
    g.drawImage(ring, p0, 0, first, hd, op.x, 0, w1, to);
    if (first < op.n) g.drawImage(ring, 0, 0, op.n - first, hd, op.x + w1, 0, op.w - w1, to);
  }
}

/** The waterfall's colours for the 256 levels, r, g, b each, from `colour`: the page's map
 * (lib/fall.ts), which gives a strength from 0 (the noise floor) to 1 (as strong as it shows).
 * A level is already counted that way (rowFromSpectrum), so the lanes and the Listen scope
 * colour the same strength alike. */
export function makeLut(colour: (t: number) => readonly [number, number, number]): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(256 * 3);
  for (let v = 0; v < 256; v++) lut.set(colour(v / 255), v * 3);
  return lut;
}

/** A CSS colour as the page's tokens write it ("#23221f", "#abc", "rgb(35 34 31)" or
 * "rgb(35, 34, 31)"), as r, g, b; null for anything else. */
export function parseColour(css: string): [number, number, number] | null {
  const s = css.trim();
  let m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(s);
  if (m) {
    const h = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
    return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
  }
  m = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(s);
  return m ? [+m[1], +m[2], +m[3]] : null;
}

/** One column of a lane `h` px tall that shows `lo` to `hi` MHz (highest at the top), as RGBA into
 * `out` from byte `at`, each pixel `stride` bytes below the one above (4: a column on its own):
 * the row's level where it covers the lane, the background elsewhere. */
export function paintColumn(row: Row, lo: number, hi: number, h: number, lut: Uint8ClampedArray, bg: readonly [number, number, number], out: Uint8ClampedArray, at = 0, stride = 4) {
  for (let y = 0; y < h; y++) {
    const f = hi - ((y + 0.5) / h) * (hi - lo), v = levelAt(row, f), o = at + y * stride;
    if (v == null) {
      out[o] = bg[0]; out[o + 1] = bg[1]; out[o + 2] = bg[2];
    } else {
      const q = Math.round(v) * 3;
      out[o] = lut[q]; out[o + 1] = lut[q + 1]; out[o + 2] = lut[q + 2];
    }
    out[o + 3] = 255;
  }
}

/** How many of the ring's columns are painted at once when it is painted again (a new height, a
 * new theme): one image a few hundred kB, not one per row. */
export const RING_CHUNK = 512;

/** The ring's columns `c0` to `c0 + w − 1`, `h` px tall, as RGBA into `out` (w × h × 4 bytes): each
 * row of `rows` whose column (k % MAX_ROWS) falls there, from its own lowest to highest frequency,
 * and the background in every column no row has. */
export function paintRing(rows: readonly (Row & { k: number })[], c0: number, w: number, h: number, lut: Uint8ClampedArray, bg: readonly [number, number, number], out: Uint8ClampedArray) {
  for (let o = 0; o < w * h * 4; o += 4) {
    out[o] = bg[0]; out[o + 1] = bg[1]; out[o + 2] = bg[2]; out[o + 3] = 255;
  }
  for (const row of rows) {
    const c = (row.k % MAX_ROWS) - c0;
    if (c >= 0 && c < w) paintColumn(row, row.lo, row.hi, h, lut, bg, out, c * 4, w * 4);
  }
}

/** The level trace beside a waterfall: for each px of a lane `h` px tall that shows `lo` to `hi`
 * MHz, how far right the trace goes (0 to `w`); null where the row doesn't reach. */
export function traceOf(row: Row, lo: number, hi: number, h: number, w: number): (number | null)[] {
  const out: (number | null)[] = [];
  for (let y = 0; y <= h; y++) {
    const v = levelAt(row, hi - (y / h) * (hi - lo));
    out.push(v == null ? null : Math.min(1, Math.max(0, (v - 10) / 235)) * w);
  }
  return out;
}
