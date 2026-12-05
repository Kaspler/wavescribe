// Go to a frequency: what a person types for one ("101.5", "101,5", "101.5 MHz", "446.00625",
// "145500 kHz", "1440k"), read as MHz, or why it can't be gone to, in plain words: it isn't a frequency,
// or it is past what the receivers reach.
import { khzFirst, SW_IDS } from "../manage/bands";
import type { Reach } from "../lib/reach";

/** Another reading of what was typed, offered beside it, never taken unasked: the frequency it
 * would be as kHz, and the line that asks ("Meant 1440 kHz, medium wave?"), or null where the
 * line above already says it. */
export type Offer = { mhz: number; words: string | null };
export type GoTo = { mhz: number; offer?: Offer } | { error: string; offer?: Offer };

/** A field written in kHz (the listening bar's below 30 MHz): what the receivers there reach,
 * which tells a bare number's kHz from its MHz. */
export type UnitHint = { unit: "kHz"; reaches: readonly Reach[] };

/** A band as Go to reads it: where it is, and, where no receiver here reaches it, the server's
 * sentence for why. */
export interface GoToBand {
  id: string;
  start_mhz: number;
  stop_mhz: number;
  reach_note?: string | null;
}

/** What Go to's field shows before anything is typed: kHz too, where a receiver reaches medium
 * wave and shortwave. */
export const goToHint = (reaches: readonly Reach[]): string =>
  reaches.some((r) => r.some(([lo]) => lo < 24)) ? "101.5 or 1440k" : "101.5 MHz";

const UNITS: Record<string, [number, string]> = {
  ghz: [1000, "GHz"],
  mhz: [1, "MHz"],
  khz: [0.001, "kHz"],
  hz: [1e-6, "Hz"],
};

/** The frequency in `text`, in MHz to the hertz, if the receivers (`reaches`, one per receiver)
 * reach it; else why not. Null for nothing typed. With no receiver known, any frequency is taken.
 * A bare number stays MHz: where its digits as kHz name a medium wave or shortwave broadcast
 * channel (`bands`), or where it is out of reach as MHz but not as kHz, the kHz is offered.
 * Below what the receivers reach in a band none reaches, the server's sentence (`reach_note`).
 * In a field written in kHz (`hint`), a bare number is read by inKhzField. */
export function goTo(
  text: string,
  reaches: readonly Reach[],
  bands: readonly GoToBand[] = [],
  hint: UnitHint | null = null,
): GoTo | null {
  // spaces between groups of three digits ("145 500 kHz") are a thousands mark
  const t = text
    .trim()
    .toLowerCase()
    .replace(/(\d) (?=\d{3}(?!\d))/g, "$1")
    .replace(/\s+/g, " ");
  if (!t) return null;
  const m = /^(\d+(?:[.,]\d*)?|[.,]\d+) ?([gmk]?hz|k)?$/.exec(t);
  if (!m)
    return { error: `${quoted(text)} isn't a frequency. Type one such as 101.5 or 145500 kHz.` };
  const num = m[1].replace(",", "."),
    [k, unit] = UNITS[m[2] === "k" ? "khz" : (m[2] ?? "mhz")];
  if (hint && !m[2]) return inKhzField(+num, hint);
  const mhz = Math.round(Number(num) * k * 1e6) / 1e6;
  const { ranges, inReach } = reachTogether(reaches);
  // the same digits as kHz, for a bare number only
  const asKhz = m[2] ? null : Math.round(Number(num) * 1000) / 1e6;
  if (inReach(mhz)) {
    const b = asKhz != null && asKhz < 30 ? bandOf(bands, asKhz, khzFirst) : null;
    return b && asKhz != null && inReach(asKhz)
      ? { mhz, offer: { mhz: asKhz, words: `Meant ${+num} kHz, ${familyOf(b.id)}?` } }
      : { mhz };
  }
  const said = `${+num} ${unit}`,
    one = reaches.length === 1;
  const who = one ? "the receiver reaches" : "the receivers reach",
    span = `${spans(ranges)} MHz`;
  // a comma before three digits, out of reach as a decimal mark but in reach as a thousands mark
  // ("145,500 kHz"): what to type for it. "101,500" is in reach as 101.5 and taken as that.
  const grouped = /^\d{1,3},\d{3}$/.test(m[1]) ? Number(m[1].replace(",", "")) : null;
  const thousands =
    grouped !== null && inReach(Math.round(grouped * k * 1e6) / 1e6)
      ? ` If you meant ${grouped} ${unit}, type it without the comma.`
      : "";
  if (mhz < ranges[0][0]) {
    // in a band none here reaches: why, in the server's words
    const note = bandOf(bands, mhz, (id) => !!id)?.reach_note;
    return { error: note || `${said} is below what ${who}: ${span}.${thousands}` };
  }
  if (mhz > ranges[ranges.length - 1][1]) {
    // a number with no unit, too high for MHz but in reach as kHz: offered, never taken
    if (asKhz != null && inReach(asKhz))
      return {
        error: `${said} is above what ${who}: ${span}. If you meant ${+num} kHz, type ${+num}k.`,
        offer: { mhz: asKhz, words: null },
      };
    return { error: `${said} is above what ${who}: ${span}.${thousands}` };
  }
  return {
    error: `No receiver reaches ${said}: ${one ? "it reaches" : "they reach"} ${span}.${thousands}`,
  };
}

/** A bare number `n` typed in a field written in kHz: the kHz where the hint's receivers reach
 * it, else the MHz where they reach that (94.1 typed at 6040 kHz is 94.1 MHz); in reach neither
 * way, both said. With no receiver known, the kHz. */
function inKhzField(n: number, hint: UnitHint): GoTo {
  const khz = Math.round(n * 1000) / 1e6,
    mhz = Math.round(n * 1e6) / 1e6;
  const { ranges, inReach } = reachTogether(hint.reaches);
  if (inReach(khz)) return { mhz: khz };
  if (inReach(mhz)) return { mhz };
  const who = hint.reaches.length === 1 ? "the receiver reaches" : "the receivers reach";
  return { error: `Neither ${n} kHz nor ${n} MHz is in reach: ${who} ${spans(ranges)} MHz.` };
}

/** The narrowest band of `bands` holding `mhz` whose id `ok` takes; null for none. */
function bandOf(
  bands: readonly GoToBand[],
  mhz: number,
  ok: (id: string) => boolean,
): GoToBand | null {
  let best: GoToBand | null = null;
  for (const b of bands)
    if (ok(b.id) && mhz >= b.start_mhz && mhz <= b.stop_mhz)
      if (!best || b.stop_mhz - b.start_mhz < best.stop_mhz - best.start_mhz) best = b;
  return best;
}

/** "medium wave" or "shortwave", as the offer names a broadcast band below 30 MHz. */
const familyOf = (id: string) => (SW_IDS.includes(id) ? "shortwave" : "medium wave");

/** What the receivers reach together, and whether a frequency is in it: with none known, any
 * frequency is. */
function reachTogether(reaches: readonly Reach[]) {
  const ranges = merged(reaches);
  const inReach = (f: number) => !ranges.length || ranges.some(([a, b]) => f >= a && f <= b);
  return { ranges, inReach };
}

/** The receivers' reaches as one, sorted, overlaps joined. */
function merged(reaches: readonly Reach[]): [number, number][] {
  const all = reaches
    .flatMap((r) => r.map(([a, b]) => [a, b] as [number, number]))
    .sort((x, y) => x[0] - y[0]);
  const out: [number, number][] = [];
  for (const [a, b] of all) {
    const last = out[out.length - 1];
    if (last && a <= last[1]) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out;
}

/** "24 to 1766", "24 to 1100 and 1250 to 1766". */
function spans(ranges: readonly [number, number][]): string {
  const s = ranges.map(([a, b]) => `${+a.toFixed(3)} to ${+b.toFixed(3)}`);
  return s.length > 1 ? `${s.slice(0, -1).join(", ")} and ${s[s.length - 1]}` : s[0];
}

/** What was typed, quoted, cut short if long. */
const quoted = (text: string) => {
  const t = text.trim().replace(/\s+/g, " ");
  return `“${t.length > 24 ? `${t.slice(0, 23).trimEnd()}…` : t}”`;
};

/** The digit a key starts Go to with: 1 to 9, by the key itself (e.code: some layouts need Shift
 * for digits), never with Cmd, Ctrl or Option, nor while typing in a field or in a dialog or a menu;
 * null for anything else. */
export function startDigit(
  e: Pick<KeyboardEvent, "code" | "metaKey" | "ctrlKey" | "altKey" | "defaultPrevented" | "target">,
): string | null {
  if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return null;
  const d = /^(?:Digit|Numpad)([1-9])$/.exec(e.code)?.[1] ?? null;
  const t = e.target as Element | null;
  return d &&
    !t?.closest?.(
      "input, textarea, select, [contenteditable='true'], [role='dialog'], [role='menu']",
    )
    ? d
    : null;
}
