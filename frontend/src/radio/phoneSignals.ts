// A close-up on a phone (PhoneClose.tsx): the simple list has no waterfall and no scale, so a
// receiver's row opens to its band's signals as rows, in frequency order, with a strip showing the
// newest fine row and where each signal sits. Pure, so it can be tested without a page.
import { type CloseBand, type Closeup, type CloseRx, type CloseTick, closeupFor } from "./closeup";
import type { Part } from "./closeupRows";
import { type Row, levelAt } from "./waterfall";

/** The close-up a phone's receiver row opens: of band `band` where its window holds some of it,
 * else its whole window; null where it sees nothing (set aside, or no window). */
export function phoneCloseup(
  rx: CloseRx,
  bands: readonly CloseBand[],
  band: string | null,
): Closeup | null {
  const b = band ? bands.find((x) => x.id === band) : null;
  const c = b ? closeupFor([rx], { band: b }, bands) : null;
  if (c || rx.state === "set_aside" || rx.span_mhz.length !== 2) return c;
  const window = { lo: rx.span_mhz[0], hi: rx.span_mhz[1] };
  return { rx: rx.id, band: null, window, shown: window, asked: window, inPart: false };
}

/** One signal in a phone's close-up: its frequency, the kept name there (else null), and what it
 * does now: "playing", the kept station's state, or the detector's words for its mark. */
export interface PhoneSignal {
  mhz: number;
  name: string | null;
  words: string;
  playing: boolean;
}

/** Within 6 kHz: the same signal. */
const same = (a: number, b: number) => Math.abs(a - b) <= 0.006;

/** The signals in `part`, lowest first: each kept station there (`words` its state), each mark
 * no kept station stands for (`words` its state, markState), and where you hear (`ear`) where
 * neither is. */
export function phoneSignals(
  part: Part,
  marks: readonly { mhz: number; words: string }[],
  kept: readonly { mhz: number; name: string; words: string }[],
  ear: number | null,
): PhoneSignal[] {
  const inPart = (mhz: number) => mhz >= part.lo && mhz <= part.hi;
  const out: Omit<PhoneSignal, "playing">[] = kept
    .filter((k) => inPart(k.mhz))
    .map((k) => ({ mhz: k.mhz, name: k.name, words: k.words }));
  for (const m of marks)
    if (inPart(m.mhz) && !out.some((s) => same(s.mhz, m.mhz)))
      out.push({ mhz: m.mhz, name: null, words: m.words });
  if (ear != null && inPart(ear) && !out.some((s) => same(s.mhz, ear)))
    out.push({ mhz: ear, name: null, words: "" });
  return out
    .sort((a, b) => a.mhz - b.mhz)
    .map((s) => {
      const playing = ear != null && same(s.mhz, ear);
      return { ...s, playing, words: playing ? "playing" : s.words };
    });
}

/** How many signal rows show before "Show N more". */
export const PHONE_ROWS = 7;

/** Where along a strip `w` px wide frequency `mhz` of `part` lies, lowest on the left. */
export const stripX = (mhz: number, part: Part, w: number) =>
  +(((mhz - part.lo) / (part.hi - part.lo)) * w).toFixed(1);

/** The strip's line: the fine row's level across `part`, every 2 px of `w`, from its quietest
 * (at the foot of `h`) to its loudest (near the top); a gap where it has no value. Null without a
 * row. */
export function stripLine(row: Row | null, part: Part, w: number, h: number): string | null {
  if (!row || !(part.hi > part.lo) || !(w > 0)) return null;
  const pts: (number | null)[] = [];
  for (let x = 0; x <= w; x += 2) pts.push(levelAt(row, part.lo + ((part.hi - part.lo) * x) / w));
  const got = pts.filter((p): p is number => p != null);
  if (!got.length) return null;
  const lo = Math.min(...got),
    span = Math.max(...got) - lo || 1;
  let d = "",
    pen = false;
  pts.forEach((p, i) => {
    if (p == null) return void (pen = false);
    d += `${pen ? "L" : "M"}${i * 2} ${+(h - 2 - ((p - lo) / span) * (h - 6)).toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** The least room between two labels under a strip, in px. */
const STRIP_LABEL_PX = 48;

/** A close-up's ticks (closeTicks, worked out over the strip's width `w` as a lane's height) laid
 * across it, lowest on the left, with a label at most every STRIP_LABEL_PX. */
export function stripTicks(ticks: readonly CloseTick[], w: number) {
  let last = -Infinity;
  return ticks
    .map((t) => ({ x: +(w - t.y).toFixed(1), label: t.label, on: t.on }))
    .sort((a, b) => a.x - b.x)
    .map((t) => {
      const keep = t.label != null && t.x - last >= STRIP_LABEL_PX;
      if (keep) last = t.x;
      return { ...t, label: keep ? t.label : null };
    });
}
