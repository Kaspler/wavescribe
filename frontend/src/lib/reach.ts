// What a receiver's tuner reaches, as the server sends it: shared by Radio (moving a receiver,
// Go to) and the bar (Now playing), so it sits below both. A pure function.

/** What a receiver's tuner reaches, as ranges in MHz; between two ranges is a gap it can't tune. */
export type Reach = readonly (readonly [number, number])[];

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
      .map((r): [number, number] => [r[0], r[1]])
      .sort((a, b) => a[0] - b[0]);
    if (rs.length) return rs;
  }
  return TUNER;
}
