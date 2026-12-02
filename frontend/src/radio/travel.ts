// Moving a receiver by hand: where its window's centre goes while its handle on the ruler is
// dragged, while its lane is dragged, and for each key or wheel step, always kept where the
// receiver can tune its whole window (`tunes`, the ranges its tuner reaches, which may have a gap
// between them). Pure functions, so they can be tested without a page.
import type { Span } from "./scale";

/** To the kHz: frequencies are never shown or sent finer. */
export const toKhz = (mhz: number) => Math.round(mhz * 1000) / 1000;

/** How wide a window is, in MHz. */
export const widthOf = (span: Span) => span[1] - span[0];

/** What a receiver's tuner reaches, as ranges in MHz; between two ranges is a gap it can't tune. */
export type Reach = readonly Span[];

/** What the tuner reaches where the server doesn't say per receiver. */
const TUNER: Reach = [[24, 1766]];

/** A receiver's reach as the server sends it (`tunes_mhz`): a list of [lo, hi] ranges, put lowest
 * first; one bare pair is taken as a single range, and anything else as the tuner's own reach. */
export function reachOf(v: unknown): Reach {
  const ok = (r: unknown): r is [number, number] =>
    Array.isArray(r) &&
    r.length === 2 &&
    typeof r[0] === "number" &&
    typeof r[1] === "number" &&
    r[0] < r[1];
  if (ok(v)) return [[v[0], v[1]]];
  if (Array.isArray(v)) {
    const rs = v
      .filter(ok)
      .map((r): Span => [r[0], r[1]])
      .sort((a, b) => a[0] - b[0]);
    if (rs.length) return rs;
  }
  return TUNER;
}

/** Where the centre of a window `width` MHz wide may be: in each range, far enough from its ends
 * for the whole window to fit inside it, to the kHz; lowest first. A range narrower than the
 * window gives none. */
export function centreRanges(width: number, tunes: Reach): [number, number][] {
  const half = width / 2;
  return tunes
    .map(([lo, hi]): [number, number] => [
      Math.ceil((lo + half) * 1000 - 1e-6) / 1000,
      Math.floor((hi - half) * 1000 + 1e-6) / 1000,
    ])
    .filter(([a, b]) => a <= b)
    .sort((x, y) => x[0] - y[0]);
}

/** The nearest centre to `c` where the whole window fits in one of the ranges. */
export function clampCentre(c: number, width: number, tunes: Reach): number {
  let best = toKhz(c),
    d = Infinity;
  for (const [a, b] of centreRanges(width, tunes)) {
    const v = Math.min(b, Math.max(a, toKhz(c)));
    if (Math.abs(v - c) < d) [best, d] = [v, Math.abs(v - c)];
  }
  return best;
}

/** Where travel from the centre `from` towards `to` ends: at `to` where the whole window fits;
 * else at the edge it reached on the way, the end of the range it was heading out of, at a gap or
 * at either end of what the tuner reaches. It never lands in a gap. */
export function travelTo(from: number, to: number, width: number, tunes: Reach): number {
  const rs = centreRanges(width, tunes),
    t = toKhz(to);
  if (!rs.length) return toKhz(from);
  if (rs.some(([a, b]) => t >= a && t <= b)) return t;
  if (t > from) {
    const below = rs.filter(([, b]) => b < t);
    return below.length ? below[below.length - 1][1] : rs[0][0];
  }
  const above = rs.filter(([a]) => a > t);
  return above.length ? above[0][0] : rs[rs.length - 1][1];
}

/** Dragging the handle on the logarithmic ruler: the pointer went from `f0` to `f` MHz, so the
 * centre moves by the same ratio. */
export const rulerDrag = (c0: number, f0: number, f: number, width: number, tunes: Reach) =>
  travelTo(c0, c0 * (f / f0), width, tunes);

/** Dragging a lane `h` px tall that shows `width` MHz: the picture follows the pointer, so pulling
 * it down `dy` px brings what was above into view, and the centre rises. */
export const laneDrag = (c0: number, dy: number, width: number, h: number, tunes: Reach) =>
  travelTo(c0, c0 + (dy * width) / h, width, tunes);

/** How far one key moves a window `width` MHz wide: the arrows half a window; up is higher. Null
 * for any other key (Page Up and Page Down go band by band: bandTravel). */
export function keyStep(key: string, width: number): number | null {
  switch (key) {
    case "ArrowUp":
      return width / 2;
    case "ArrowDown":
      return -width / 2;
    default:
      return null;
  }
}

/** A band as Page Up and Page Down go through them. */
export type StepBand = { start_mhz: number; stop_mhz: number; privacy?: string | null };

/** Page Up and Page Down: band by band. From the band the centre `c` is in (its start; between
 * bands, `c` itself), the next band that starts above (`dir` 1) or below (-1), whatever its kind
 * of radio (what is found there shows, even where nothing can be heard); the window goes to that
 * band's middle, or as near as the receiver reaches while its window still holds some of the band;
 * a band it can't reach any of is passed over. Null past the top or the bottom band. */
export function bandTravel(
  c: number,
  dir: 1 | -1,
  width: number,
  tunes: Reach,
  bands: readonly StepBand[],
): number | null {
  let here: StepBand | null = null;
  for (const b of bands) {
    if (
      b.start_mhz <= c &&
      c <= b.stop_mhz &&
      (!here || b.stop_mhz - b.start_mhz < here.stop_mhz - here.start_mhz)
    )
      here = b;
  }
  const from = here ? here.start_mhz : c,
    at = toKhz(c);
  const next = bands
    .filter((b) => (dir > 0 ? b.start_mhz > from + 1e-6 : b.start_mhz < from - 1e-6))
    .sort((a, b) => dir * (a.start_mhz - b.start_mhz));
  for (const b of next) {
    const to = clampCentre((b.start_mhz + b.stop_mhz) / 2, width, tunes);
    const holds = to + width / 2 > b.start_mhz && to - width / 2 < b.stop_mhz;
    if (holds && (dir > 0 ? to > at : to < at)) return to;
  }
  return null;
}

/** Where a key moves the centre, or null for a key that doesn't move it. A step stops at a gap's
 * edge; the next step in the same direction crosses to the near edge of the range beyond. */
export function keyTravel(c: number, key: string, width: number, tunes: Reach): number | null {
  const d = keyStep(key, width);
  if (d == null) return null;
  const n = travelTo(c, c + d, width, tunes);
  if (n !== toKhz(c)) return n;
  const rs = centreRanges(width, tunes);
  if (d > 0) {
    const next = rs.find(([a]) => a > c);
    return next ? next[0] : n;
  }
  const prev = rs.filter(([, b]) => b < c).pop();
  return prev ? prev[1] : n;
}

/** One notch of the wheel over a lane: as an arrow key, wheel up for higher. */
export const wheelTravel = (c: number, deltaY: number, width: number, tunes: Reach) =>
  deltaY === 0 ? c : (keyTravel(c, deltaY < 0 ? "ArrowUp" : "ArrowDown", width, tunes) ?? c);

/** The window a centre gives a receiver whose window is `span` now. */
export function spanAt(c: number, span: Span): Span {
  const half = widthOf(span) / 2;
  return [toKhz(c - half), toKhz(c + half)];
}

/** Where a receiver is tuned now: the middle of what it takes in now (the radio view's `span_mhz`,
 * Hear it's or a look's loan and a walk included), which needn't be its saved place
 * (`center_mhz`). */
export const nowCentre = (rx: { span_mhz: Span }) =>
  Math.round(((rx.span_mhz[0] + rx.span_mhz[1]) / 2) * 1e6) / 1e6;

/** The receivers where the screen draws them: each one's window at its centre in `centres` (where
 * it is dragged, walked or lent, as the page knows it first), else where the radio view says it is
 * now. The page judges by these, never by the saved places: which receiver covers a frequency
 * when it is added, the band on a receiver's chip, the band a watch is offered on. */
export function atCentres<R extends { id: string; span_mhz: Span }>(
  receivers: readonly R[],
  centres: Readonly<Record<string, number>>,
): R[] {
  return receivers.map((rx) => {
    const c = centres[rx.id];
    return c == null || Math.abs(c - nowCentre(rx)) < 0.0005
      ? rx
      : { ...rx, span_mhz: spanAt(c, rx.span_mhz) };
  });
}
