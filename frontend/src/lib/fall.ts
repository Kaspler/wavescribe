// The waterfall's colour map: five stops from the noise floor's near black to a strong signal's near
// white, the tokens --fall-0 … --fall-4. Each look has its own map (sea for Chart, warm for
// Warm); the reader can pick the other in Display settings (prefs.fall, which sets data-fall on the
// page). Both rise in lightness at every step in normal and colour-blind vision, so strength
// always reads as brightness.
export type Rgb = [number, number, number];

const SEA: Rgb[] = [
  [5, 8, 11],
  [18, 64, 84],
  [46, 130, 151],
  [128, 197, 205],
  [232, 251, 251],
];
let cached: { key: string; stops: Rgb[] } | null = null;

function read(): Rgb[] {
  const css = getComputedStyle(document.documentElement);
  const out: Rgb[] = [];
  for (let i = 0; i < 5; i++) {
    const v = css.getPropertyValue(`--fall-${i}`).trim().replace("#", "");
    if (!/^[0-9a-f]{6}$/i.test(v)) return SEA;
    out.push([0, 2, 4].map((k) => parseInt(v.slice(k, k + 2), 16)) as Rgb);
  }
  return out;
}

/** The map's stops, read from the tokens once per choice rather than once per row. */
export function fallStops(): Rgb[] {
  const d = document.documentElement.dataset;
  const key = `${d.look || ""}|${d.fall || ""}`;
  if (cached?.key !== key) cached = { key, stops: read() };
  return cached.stops;
}

/** The colour for a strength `t` from 0 (the noise floor) to 1 (as strong as the map shows). */
export function fallRgb(t: number, stops: Rgb[] = fallStops()): Rgb {
  const x = Math.max(0, Math.min(1, t)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x)),
    f = x - i;
  return stops[i].map((a, k) => a + (stops[i + 1][k] - a) * f) as Rgb;
}
