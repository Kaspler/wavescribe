// The step what you hear moves by: the band's own (its channels, or its raster) until the person
// picks another in the listening bar, then that one for that band and kind of signal for as long
// as the page is open. One place for it, so the bar's buttons, its keys and ← → on a frequency
// selected all move by the same step.
import { v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { emit } from "../lib/store";
import { type Band } from "../manage/bands";
import { bandAt, type DialBand } from "../manage/dial";
import { type Step, stepLabel } from "../manage/tuning";
import { type Marks, markMode, nextSignal, NO_MARKS, parseMarks, sameMarks } from "./marks";
import { channelNo } from "./scan";
import { arrowStep, firstStep, stepOptions } from "./tune";
import { mhzWords, rxName } from "./words";

const chosen = new Map<string, Step>();
const key = (band: Pick<Band, "id"> | null | undefined, mode: string) =>
  `${band?.id ?? "-"}|${mode}`;

/** The channel heard at `mhz` in a band that lists its channels (scan.ts channelNo), for the
 * bar's sub-line; null elsewhere. */
export const channelOf = (band: Band | null, mhz: number): number | null =>
  band ? channelNo(band, mhz) : null;

/** The topic told when a step is picked (lib/store.ts). */
export const STEP_TOPIC = "step";

/** The topic told when Next signal is pointed at, or let go (aimNext). */
export const AIM_TOPIC = "next-aim";
let aimed: number | null = null;
/** Where Next signal goes from the arrow pointed at or focused in the listening bar; null while
 * none is. An open close-up rings it (Fine.tsx NextRing). */
export const aimedAt = () => aimed;
export function aimNext(mhz: number | null) {
  if (aimed === mhz) return;
  aimed = mhz;
  emit(AIM_TOPIC);
}

/** The step now for a band and kind of signal: the one picked, else the band's own. */
export function stepNow(
  band: (Parameters<typeof firstStep>[0] & Pick<Band, "id">) | null | undefined,
  mode: string,
): Step {
  return chosen.get(key(band, mode)) ?? firstStep(band, mode);
}

/** The person picks a step for this band and kind of signal. */
export function chooseStep(band: Pick<Band, "id"> | null | undefined, mode: string, s: Step) {
  chosen.set(key(band, mode), s);
  emit(STEP_TOPIC);
}

/** The steps offered there, the band's own first where it lists its channels. */
export const stepsThere = stepOptions;

/** Why a step or Next signal goes no further that way (`dir`: 1 up, -1 down), said in the bar
 * and by Radio's arrows alike: the end of the band it is heard in (`band`, as the page names it),
 * else of what the receiver playing it tunes (`rx`, its id); with `jump`, that no signal further
 * that way was found in the receivers' windows. */
export function endWords(
  dir: number,
  at: { band?: string | null; rx?: string | null; jump?: boolean },
): string {
  const way = dir > 0 ? "up" : "down";
  if (at.jump) return `No signal further ${way} in the receivers' windows.`;
  const what = at.band ?? `what ${at.rx ? rxName(at.rx) : "it"} tunes`;
  return `${dir > 0 ? "The top" : "The bottom"} of ${what}: no step further ${way}.`;
}

/** Where `n` steps from `mhz` go by the step now (ten with Shift is n = ±10), or null at an end. */
export const stepped = (
  mhz: number,
  n: number,
  band: (Parameters<typeof firstStep>[0] & Pick<Band, "id">) | null | undefined,
  mode: string,
  reach: readonly [number, number],
): number | null => arrowStep(mhz, n, stepNow(band, mode), band, mode, reach);

/** One arrow of the bar's pairs: what it is called, what it says when pointed at or focused, and
 * whether it is at an end (dimmed, still focusable, its tip saying why). */
export interface PairWord {
  label: string;
  tip: string;
  end: boolean;
}

const WAY = { [-1]: "Down", 1: "Up" } as const;
const KEY = { [-1]: "↓", 1: "↑" } as const;

/** The words of the bar's two pairs, down then up: the step's arrows by the step (`step`), at an
 * end where `ends` says why (endWords); Next signal's by where it goes (`next`, as written: "6040
 * kHz"), at an end where nothing was found that way. */
export function pairWords(
  step: Step,
  ends: { down: string | null; up: string | null },
  next: { down: string | null; up: string | null },
): { step: [PairWord, PairWord]; jump: [PairWord, PairWord] } {
  const size = step === "channels" ? "one channel" : stepLabel(step);
  const stepWord = (dir: 1 | -1): PairWord => {
    const label = `${WAY[dir]} ${size}`,
      end = dir > 0 ? ends.up : ends.down;
    return { label, tip: end ?? `${label} (${KEY[dir]})`, end: !!end };
  };
  const jumpWord = (dir: 1 | -1): PairWord => {
    const label = `Next signal ${WAY[dir].toLowerCase()}`,
      to = dir > 0 ? next.up : next.down;
    return {
      label,
      tip: to ? `${label}: ${to} (⌥${KEY[dir]})` : endWords(dir, { jump: true }),
      end: !to,
    };
  };
  return { step: [stepWord(-1), stepWord(1)], jump: [jumpWord(-1), jumpWord(1)] };
}

const NEXT_MS = 5000;

/** The windows of the receivers running now, as GET /api/v1/receivers gives them (`running`,
 * `span_mhz`, where Hear it or a look has one for now included): each once. */
export function receiverWindows(receivers: unknown): { lo: number; hi: number }[] {
  const out: { lo: number; hi: number }[] = [];
  for (const r of Array.isArray(receivers) ? receivers : []) {
    const span: unknown = r && typeof r === "object" ? Reflect.get(r, "span_mhz") : null;
    if (!r || !Reflect.get(r, "running") || !Array.isArray(span)) continue;
    const [lo, hi] = span;
    if (typeof lo !== "number" || typeof hi !== "number") continue;
    if (!out.some((w) => w.lo === lo && w.hi === hi)) out.push({ lo, hi });
  }
  return out;
}

/** What Next signal asks with: the receivers (their windows, without a look for dongles), or the
 * marks between `lo` and `hi`. Never the whole radio view, which costs the server far more. */
export type NextGet = (
  path: "/api/v1/receivers" | "/api/v1/radio/marks",
  query?: { lo: number; hi: number },
) => Promise<unknown>;

/** The marks in every running receiver's window: the windows asked for first, then one request
 * for each, put together (each mark once, lowest first). */
export async function askNextMarks(get: NextGet): Promise<Marks> {
  const list: unknown = await get("/api/v1/receivers");
  const windows = receiverWindows(
    list && typeof list === "object" ? Reflect.get(list, "devices") : null,
  );
  const each = await Promise.all(
    windows.map(async (w) => parseMarks(await get("/api/v1/radio/marks", w))),
  );
  const byId = new Map(each.flatMap((m) => m.marks).map((m) => [m.id, m]));
  return {
    ...(each[0] ?? NO_MARKS),
    available: each.some((m) => m.available),
    marks: [...byId.values()].sort((a, b) => a.mhz - b.mhz),
  };
}

const v1Next: NextGet = (path, query) =>
  path === "/api/v1/receivers"
    ? v1("GET", "/api/v1/receivers")
    : v1("GET", "/api/v1/radio/marks", { query });

/** A signal Next signal goes to: where, heard as its band's kind there (else as the mark is),
 * and written as the page writes a place (words.ts mhzWords). */
export interface NextTarget {
  mhz: number;
  mode: string;
  f: string;
}

/** Next signal each way from `mhz`: the nearest mark a receiver's window holds (marks.ts
 * nextSignal); null that way where there is none, or no marks yet. */
export function nextTargets(
  marks: Marks | null,
  mhz: number,
  bands: DialBand[],
): { down: NextTarget | null; up: NextTarget | null } {
  const to = (dir: 1 | -1): NextTarget | null => {
    const m = marks ? nextSignal(marks.marks, mhz, dir, []) : null;
    if (!m) return null;
    const b = bandAt(bands, m.mhz),
      mode = b?.mode || markMode(m.kind);
    return { mhz: m.mhz, mode, f: mhzWords(m.mhz, mode, b?.id ?? m.band) };
  };
  return { down: to(-1), up: to(1) };
}

/** The marks around what plays by hand at `mhz`, asked every few seconds while it does (on every
 * page, through /api/v1); null, and nothing asked, otherwise. */
export function useNextMarks(byHand: boolean): Marks | null {
  const { data } = usePoll(() => askNextMarks(v1Next), NEXT_MS, { on: byHand, same: sameMarks });
  return byHand ? data : null;
}
