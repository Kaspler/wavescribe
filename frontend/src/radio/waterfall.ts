// A lane's waterfall: rows of levels across what a receiver sees, built from what the server
// sends (its waterfall's lines, or, from a server without them, its spectrum now and then, and the
// stretches a look or a scan sweeps), coloured through the page's waterfall map, painted into a
// lane's ring and drawn from it. What is kept, and where each row is drawn, is history.ts. Pure
// functions, so they can be tested without a page.

/** A spectrum as `GET /api/v1/receivers/{id}/spectrum` sends it: levels in dB across the
 * receiver's sample rate around its centre, lowest frequency first. */
export interface Spectrum {
  t: number;
  center_hz: number;
  sample_rate: number;
  db: ArrayLike<number>;
}

/** A spectrum line as the server sends it, read: null where there is none, or where it leaves
 * out where the receiver takes in; a level with no value is not a number, drawn dark. */
export function spectrumOf(
  v: { t?: number; center_hz?: number; sample_rate?: number; db?: (number | null)[] } | null,
): Spectrum | null {
  if (v?.t == null || v.center_hz == null || v.sample_rate == null) return null;
  const { t, center_hz, sample_rate } = v;
  return { t, center_hz, sample_rate, db: (v.db ?? []).map((x) => x ?? NaN) };
}

/** One line of a waterfall: when, where the receiver was (MHz), and a level from 0 (the noise
 * floor) to 255 for each bin, lowest frequency first. */
export interface Row {
  t: number;
  centre: number;
  lo: number;
  hi: number;
  level: Uint8Array;
  /** 1 for each bin with no value (a line's NO_VALUE byte): it is drawn as nothing and counted in
   * nothing. Absent when every bin has one. */
  none?: Uint8Array;
  /** When the receiver came to this place, where the server says (a row kept from before it is
   * from the place it left). */
  since?: number | null;
  /** Drawn from what a look around hears while it names FM stations (the waterfall answer's
   * `looking: "naming"`): the part it listens to now, a place of its own in its lane. */
  naming?: boolean;
}

/** The noise floor of a spectrum: the level a fifth of its bins stay under. */
export function noiseFloor(db: ArrayLike<number>): number {
  const v = Array.from(db)
    .filter(Number.isFinite)
    .sort((a, b) => a - b);
  return v.length ? v[Math.floor((v.length - 1) * 0.2)] : 0;
}

/** How many dB over the noise floor reach full brightness. */
export const RANGE_DB = 40;

/** A row from a spectrum: each level counted from the spectrum's own noise floor, so a weak
 * antenna and a strong one both show their stations against the same dark. */
export function rowFromSpectrum(s: Spectrum): Row {
  const half = s.sample_rate / 2;
  return {
    t: s.t,
    centre: s.center_hz / 1e6,
    lo: (s.center_hz - half) / 1e6,
    hi: (s.center_hz + half) / 1e6,
    level: levelsOf(s.db),
  };
}

/** Levels in dB as a row's: each from their noise floor, 0 to 255 (a bin with no number dark). */
function levelsOf(db: ArrayLike<number>): Uint8Array {
  const floor = noiseFloor(db),
    n = db.length,
    level = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const t = (db[i] - floor + 3) / RANGE_DB;
    level[i] = Number.isFinite(t) ? Math.round(Math.min(1, Math.max(0, t)) * 255) : 0;
  }
  return level;
}

/** A waterfall as `GET /api/v1/receivers/<id>/waterfall` answers it, read: its rows,
 * and what the answer says of the receiver. */
export interface Fall {
  rows: Row[];
  /** Open only while it is looked at: nothing else runs on it. */
  viewing: boolean;
  /** Listening is paused. */
  paused: boolean;
  /** What a look around does with the receiver: sweeping (no lines meanwhile), naming the FM
   * stations it found (the lines are of the part it listens to), walking it window by window (the
   * lines are its own, of the window it is at), or nothing. */
  looking: "sweeping" | "naming" | "walking" | null;
}

/** The bytes of a base64 string; null when it isn't one. */
export function bytesOf(b64: string): Uint8Array | null {
  try {
    const s = atob(b64),
      out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

/** The byte a waterfall line has where it gives no value (a bin withheld from the caller); real
 * levels stop at 254. */
export const NO_VALUE = 255;

/** A row from one waterfall line: bytes that each say `step` dB more than byte 0, counted like a
 * spectrum's levels (rowFromSpectrum), from the line's own noise floor (the byte a fifth of the
 * bins with a value stay under), so the lanes and the Listen scope colour the same strength
 * alike. A NO_VALUE byte is a bin with no value (`none`). */
export function rowFromLine(
  t: number,
  bytes: Uint8Array,
  centre_hz: number,
  lo_hz: number,
  hi_hz: number,
  step: number,
): Row {
  const n = bytes.length,
    count = new Uint32Array(256);
  for (let i = 0; i < n; i++) count[bytes[i]]++;
  let floor = 0;
  for (let seen = 0, want = Math.floor((n - count[NO_VALUE] - 1) * 0.2); floor < NO_VALUE; floor++)
    if ((seen += count[floor]) > want) break;
  const map = new Uint8Array(256),
    level = new Uint8Array(n);
  for (let b = 0; b < NO_VALUE; b++)
    map[b] = Math.round(Math.min(1, Math.max(0, ((b - floor) * step + 3) / RANGE_DB)) * 255);
  let none: Uint8Array | undefined;
  for (let i = 0; i < n; i++) {
    level[i] = map[bytes[i]];
    if (bytes[i] === NO_VALUE) (none ??= new Uint8Array(n))[i] = 1;
  }
  return {
    t,
    centre: centre_hz / 1e6,
    lo: lo_hz / 1e6,
    hi: hi_hz / 1e6,
    level,
    ...(none ? { none } : {}),
  };
}

/** A waterfall answer read: each line a row (oldest first; a line that isn't `bins` bytes of
 * base64, or comes before the last, is left out), with `moved_at` as each row's `since`, and
 * marked `naming` while a look names FM stations with the receiver. */
export function fallOf(v: unknown): Fall {
  const o = (v && typeof v === "object" ? v : {}) as Record<string, unknown>;
  const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : null);
  const centre = num(o.center_hz),
    rate = num(o.sample_rate),
    bins = num(o.bins);
  const lo = num(o.lo_hz) ?? (centre != null && rate != null ? centre - rate / 2 : null);
  const hi = num(o.hi_hz) ?? (centre != null && rate != null ? centre + rate / 2 : null);
  const step = num(o.step_db) ?? 0,
    since = num(o.moved_at);
  const looking =
    o.looking === "sweeping" || o.looking === "naming" || o.looking === "walking"
      ? o.looking
      : null;
  const rows: Row[] = [];
  if (centre != null && lo != null && hi != null && hi > lo && step > 0 && Array.isArray(o.rows)) {
    for (const r of o.rows) {
      if (!Array.isArray(r) || typeof r[1] !== "string") continue;
      const t = num(r[0]),
        bytes = bytesOf(r[1]);
      if (t == null || !bytes || !bytes.length || (bins != null && bytes.length !== bins)) continue;
      if (rows.length && t <= rows[rows.length - 1].t) continue;
      rows.push({
        ...rowFromLine(t, bytes, centre, lo, hi, step),
        since,
        ...(looking === "naming" ? { naming: true } : {}),
      });
    }
  }
  return { rows, viewing: o.viewing === true, paused: o.paused === true, looking };
}

/** The level of `row` at `mhz`, between the two nearest bins (bin i sits at
 * lo + (i + 0.5) · width / n); null outside what the row covers, and where the nearest bin has no
 * value. Next to such a bin, the nearer bin's level alone: no level spreads into a bin without one. */
export function levelAt(row: Row, mhz: number): number | null {
  const n = row.level.length;
  if (!n || mhz < row.lo || mhz > row.hi) return null;
  const b = ((mhz - row.lo) / (row.hi - row.lo)) * n - 0.5;
  const i = Math.max(0, Math.min(n - 1, Math.floor(b))),
    j = Math.min(n - 1, i + 1),
    f = Math.max(0, Math.min(1, b - i));
  const none = row.none;
  if (none && (none[i] || none[j])) {
    const k = f < 0.5 ? i : j;
    return none[k] ? null : row.level[k];
  }
  return row.level[i] * (1 - f) + row.level[j] * f;
}

/** How many rows a receiver's history keeps at most (history.ts): ten minutes (HISTORY_S) at the
 * server's eight rows a second is 4800, with room to spare; a lane's ring has a column for each. */
export const MAX_ROWS = 5000;

/** A row from a stretch a look or a scan swept (look.ts Spectrum: the strongest level each
 * frequency reached, its first and last values at the stretch's edges), each level counted from
 * the stretch's own noise floor as a spectrum's are, at time `t`. */
export function rowFromSweep(
  s: { start_mhz: number; stop_mhz: number; db: ArrayLike<number> },
  t: number,
): Row {
  const n = s.db.length,
    half = n > 1 ? (s.stop_mhz - s.start_mhz) / (n - 1) / 2 : 0;
  return {
    t,
    centre: (s.start_mhz + s.stop_mhz) / 2,
    lo: s.start_mhz - half,
    hi: s.stop_mhz + half,
    level: levelsOf(s.db),
  };
}

/** One draw (history.ts blitPlan): rows `k0` to `k0 + n − 1`, their ring columns, stretched over
 * `x` to `x + w` and `y` to `y + h`, in device pixels from the lane's top left. */
export interface BlitOp {
  k0: number;
  n: number;
  x: number;
  w: number;
  y: number;
  h: number;
}

/** Draws a plan (history.ts blitPlan, in device pixels) onto a lane's canvas `g` from `ring`, which
 * keeps row k in column k % MAX_ROWS, painted `hd` px tall across the row's own frequencies; each
 * draw lands where its rows' frequencies lie in the lane. A draw that runs past the ring's end is
 * split there, at a whole pixel. Squeezed stretches are smoothed; a single row is drawn sharp. */
export function drawPlan(
  g: CanvasRenderingContext2D,
  ring: CanvasImageSource,
  ops: readonly BlitOp[],
  hd: number,
) {
  for (const op of ops) {
    g.imageSmoothingEnabled = op.n > 1;
    const p0 = op.k0 % MAX_ROWS,
      first = Math.min(op.n, MAX_ROWS - p0);
    const w1 = first < op.n ? Math.round((op.w * first) / op.n) : op.w;
    g.drawImage(ring, p0, 0, first, hd, op.x, op.y, w1, op.h);
    if (first < op.n) g.drawImage(ring, 0, 0, op.n - first, hd, op.x + w1, op.y, op.w - w1, op.h);
  }
}

/** The waterfall's colours for the 256 levels, r, g, b each, from `colour`: the page's map
 * (lib/fall.ts), which gives a strength from 0 (the noise floor) to 1 (as strong as it shows).
 * A level is already counted that way (rowFromSpectrum), so the lanes and the Listen scope
 * colour the same strength alike. */
export function makeLut(
  colour: (t: number) => readonly [number, number, number],
): Uint8ClampedArray {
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
    const h =
      m[1].length === 3
        ? m[1]
            .split("")
            .map((c) => c + c)
            .join("")
        : m[1];
    return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
  }
  m = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(s);
  return m ? [+m[1], +m[2], +m[3]] : null;
}

/** One column of a lane `h` px tall that shows `lo` to `hi` MHz (highest at the top), as RGBA into
 * `out` from byte `at`, each pixel `stride` bytes below the one above (4: a column on its own):
 * the row's level where it covers the lane and has one, the background elsewhere. */
export function paintColumn(
  row: Row,
  lo: number,
  hi: number,
  h: number,
  lut: Uint8ClampedArray,
  bg: readonly [number, number, number],
  out: Uint8ClampedArray,
  at = 0,
  stride = 4,
) {
  for (let y = 0; y < h; y++) {
    const f = hi - ((y + 0.5) / h) * (hi - lo),
      v = levelAt(row, f),
      o = at + y * stride;
    if (v == null) {
      out[o] = bg[0];
      out[o + 1] = bg[1];
      out[o + 2] = bg[2];
    } else {
      const q = Math.round(v) * 3;
      out[o] = lut[q];
      out[o + 1] = lut[q + 1];
      out[o + 2] = lut[q + 2];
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
export function paintRing(
  rows: readonly (Row & { k: number })[],
  c0: number,
  w: number,
  h: number,
  lut: Uint8ClampedArray,
  bg: readonly [number, number, number],
  out: Uint8ClampedArray,
) {
  for (let o = 0; o < w * h * 4; o += 4) {
    out[o] = bg[0];
    out[o + 1] = bg[1];
    out[o + 2] = bg[2];
    out[o + 3] = 255;
  }
  for (const row of rows) {
    const c = (row.k % MAX_ROWS) - c0;
    if (c >= 0 && c < w) paintColumn(row, row.lo, row.hi, h, lut, bg, out, c * 4, w * 4);
  }
}

/** The level trace beside a waterfall: for each px of a lane `h` px tall that shows `lo` to `hi`
 * MHz, how far right the trace goes (0 to `w`); null where the row doesn't reach or has no value. */
export function traceOf(row: Row, lo: number, hi: number, h: number, w: number): (number | null)[] {
  const out: (number | null)[] = [];
  for (let y = 0; y <= h; y++) {
    const v = levelAt(row, hi - (y / h) * (hi - lo));
    out.push(v == null ? null : Math.min(1, Math.max(0, (v - 10) / 235)) * w);
  }
  return out;
}
