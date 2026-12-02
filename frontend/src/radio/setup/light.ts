// The three-level light: each band likely, possible or unlikely with an antenna where it stands, as
// the server gives it (`reach`), placed on the receiver's scale. The page draws the levels and
// says the server's whys; it works none of them out. Pure: no imports at run time.

export type Level = "likely" | "possible" | "unlikely";
export interface Row {
  band: string;
  level: Level;
  why: string;
}
export interface BandSpan {
  id: string;
  start_mhz: number;
  stop_mhz: number;
}

/** How much light each level gets: full, half, none. */
export const ALPHA: Record<Level, number> = { likely: 1, possible: 0.5, unlikely: 0 };
/** The key beside the light, in the server's own three words. */
export const KEY: [Level, string][] = [
  ["likely", "Likely"],
  ["possible", "Possible"],
  ["unlikely", "Unlikely"],
];

/** The light in a receiver's own colour: the very value its chip has where the page gives its
 * chips `colours` (each receiver's colour by id: words.ts rxColours, which also colours a
 * receiver past C), else its letter's token; the neutral one with no receiver named. */
export const litStyle = (
  rx: string | null | undefined,
  colours?: Readonly<Record<string, string>>,
): Record<string, string> | undefined =>
  rx ? { "--ant-lit": colours?.[rx] ?? `var(--rx-${rx}, var(--lit, #f1e6d2))` } : undefined;

export const rowOf = (rows: readonly Row[] | null | undefined, band: string): Row | null =>
  rows?.find((r) => r.band === band) ?? null;

/** Each band with a row, where it sits and how much light it gets; a band without one is left dark. */
export function segments(
  rows: readonly Row[] | null | undefined,
  bands: readonly BandSpan[],
): { band: string; lo: number; hi: number; alpha: number }[] {
  if (!rows?.length) return [];
  return bands.flatMap((b) => {
    const r = rowOf(rows, b.id);
    return r ? [{ band: b.id, lo: b.start_mhz, hi: b.stop_mhz, alpha: ALPHA[r.level] ?? 0 }] : [];
  });
}

/** The bands likely here, by name, low to high. */
export function likelyNames(
  rows: readonly Row[] | null | undefined,
  bands: readonly BandSpan[],
  name: (b: BandSpan) => string,
): string[] {
  return bands
    .slice()
    .sort((a, b) => a.start_mhz - b.start_mhz)
    .filter((b) => rowOf(rows, b.id)?.level === "likely")
    .map(name);
}

const and = (xs: string[]) =>
  xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** Under the light: what the antenna is tuned for (the server's line) and the bands likely here.
 * With no band likely the page adds nothing: the server's line says how things stand, and the page
 * gives no verdict of its own. */
export function sayLine(tuned: string | null | undefined, likely: string[]): string {
  const l = likely.length ? `Likely here: ${and(likely)}.` : "";
  return [tuned, l].filter(Boolean).join(" ");
}
