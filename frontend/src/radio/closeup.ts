// A close-up on the Radio map: which receiver shows a band, or the part round a station, and the
// part it shows (closeupFor); its head, scale, edges and empty line (closeView); the other lanes
// folded to a line each (closeLanes); and what opens, zooms and closes it (useCloseupOpen). Its
// fine rows are closeupRows.ts's. Pure but for the hook, so it can be tested without a page.
import { useEffect, useState } from "react";
import { useTopics } from "../lib/store";
import { bandLabel } from "../manage/bands";
import { type Step, type StepBand, stepOrigin } from "../manage/tuning";
import type { Part } from "./closeupRows";
import { GUIDE } from "./guide";
import { STEP_TOPIC, stepNow } from "./steps";
import { closeMhz, closeRange, fmtMhz, khzOf, rxName } from "./words";
import { inView, laneTicks, laneY } from "./scale";

/** What a close-up needs of a band: its id and edges (and whether it is on the dial). */
export interface CloseBand {
  id: string;
  start_mhz: number;
  stop_mhz: number;
  tunable?: boolean;
}

/** What a close-up needs of a receiver: what it sees now (data.ts span_mhz), and whether it is
 * set aside for another program. */
export interface CloseRx {
  id: string;
  span_mhz: readonly [number, number] | readonly number[];
  state?: string | null;
}

/** An open close-up: receiver `rx` (its `window`), the band chosen (null for a station's
 * surroundings), the part `shown` on its lane and the part `asked` of the server (what the
 * receiver sees of it); `inPart` where the band runs past the window. */
export interface Closeup {
  rx: string;
  band: string | null;
  window: Part;
  shown: Part;
  asked: Part;
  inPart: boolean;
}

/** How much round a station a close-up shows where no band of it lies in a window, in MHz. */
const AROUND_STATION = 0.3;
const r6 = (x: number) => +x.toFixed(6);
const width = (p: Part) => p.hi - p.lo;
const meet = (a: Part, b: Part): Part | null => {
  const lo = Math.max(a.lo, b.lo),
    hi = Math.min(a.hi, b.hi);
  return hi > lo ? { lo: r6(lo), hi: r6(hi) } : null;
};
const holds = (p: Part, mhz: number) => p.lo <= mhz && mhz <= p.hi;
const windowsOf = (receivers: readonly CloseRx[]) =>
  receivers
    .filter((r) => r.state !== "set_aside" && r.span_mhz.length === 2)
    .map((r) => ({ rx: r.id, window: { lo: r.span_mhz[0], hi: r.span_mhz[1] } }));

/** The close-up a band or a station opens: on the receiver whose window holds most of the band
 * (the first, between equals), the band whole (where it runs past the window, the rest left empty;
 * where it is wider than the window, the window's part of it). A station opens its band where a
 * window holds that band (one holding the station first), else the 300 kHz round it. Null where no
 * window holds it. */
export function closeupFor(
  receivers: readonly CloseRx[],
  target: { band?: CloseBand | null; mhz?: number | null },
  bands: readonly CloseBand[],
): Closeup | null {
  const wins = windowsOf(receivers);
  const at = target.mhz;
  const b =
    target.band ??
    (at != null
      ? (bands
          .filter((x) => x.start_mhz <= at && at <= x.stop_mhz)
          .sort((x, y) => x.stop_mhz - x.start_mhz - (y.stop_mhz - y.start_mhz))[0] ?? null)
      : null);
  if (b) {
    const whole = { lo: b.start_mhz, hi: b.stop_mhz };
    // a station: among the windows that hold it first, so it never lands outside the window shown
    const holding = at != null && !target.band ? wins.filter((w) => holds(w.window, at)) : [];
    let best: { rx: string; window: Part; asked: Part } | null = null;
    for (const w of holding.length ? holding : wins) {
      const asked = meet(whole, w.window);
      if (asked && (!best || width(asked) > width(best.asked))) best = { ...w, asked };
    }
    const fits = best && width(whole) <= width(best.window);
    if (best && (target.band || fits))
      return {
        rx: best.rx,
        band: b.id,
        window: best.window,
        shown: fits ? whole : best.asked,
        asked: best.asked,
        inPart: width(best.asked) < width(whole) - 1e-9,
      };
  }
  const mhz = at;
  if (mhz == null) return null;
  const w = wins.find((x) => holds(x.window, mhz));
  const part = w && meet({ lo: mhz - AROUND_STATION / 2, hi: mhz + AROUND_STATION / 2 }, w.window);
  return w && part
    ? { rx: w.rx, band: null, window: w.window, shown: part, asked: part, inPart: false }
    : null;
}

/** The band chips of a close-up on `window`: the bands in it, lowest first, each `inPart` where
 * it runs past the window. */
export const chipsIn = (window: Part, bands: readonly CloseBand[]) =>
  bands
    .filter((b) => b.tunable !== false && meet(window, { lo: b.start_mhz, hi: b.stop_mhz }))
    .sort((a, b) => a.start_mhz - b.start_mhz)
    .map((b) => ({ id: b.id, inPart: b.start_mhz < window.lo || b.stop_mhz > window.hi }));

/** One tick of a close-up's scale: where it is, its number (null for none) and whether what you
 * hear is on it. */
export interface CloseTick {
  mhz: number;
  y: number;
  label: string | null;
  on: boolean;
}

/** Ticks closer than this are left out, but for the numbered ones; numbers keep this far apart
 * (channel numbers, being short, half as far). */
const TICK_GAP_PX = 3,
  LABEL_GAP_PX = 30;
const EVERY = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
const everyFor = (gap: number, need: number) => EVERY.find((m) => m * gap >= need) ?? 1000;

/** A close-up's scale over `part` in a lane `h` px tall, by the step the listening bar moves by
 * (`step`, steps.ts stepNow): each channel, numbered as its users know it (1 to 16), where it goes
 * channel by channel; else a tick each step on the band's raster (tuning.ts stepOrigin), a number
 * each few (each 25 kHz at 5 kHz steps), in kHz below 30 MHz. The tick of `playing`, what you hear,
 * is lit. With no step (no band), the lane's own scale. */
export function closeTicks(
  part: Part,
  h: number,
  band: StepBand | null,
  step: Step | null,
  playing: number | null,
): CloseTick[] {
  const { lo, hi } = part;
  if (!(hi > lo) || !(h > 0)) return [];
  const px = h / (hi - lo),
    y = (mhz: number) => laneY(mhz, lo, hi, h);
  const chans = step === "channels" ? (band?.channels_mhz ?? []) : [];
  if (chans.length) {
    const gap = chans.length > 1 ? Math.abs(chans[1] - chans[0]) : hi - lo,
      every = everyFor(gap * px, LABEL_GAP_PX / 2);
    return chans
      .map((mhz, i) => ({ mhz, n: i + 1 }))
      .filter((c) => c.mhz >= lo - 1e-9 && c.mhz <= hi + 1e-9)
      .map((c, i) => ({
        mhz: c.mhz,
        y: y(c.mhz),
        label: i % every ? null : String(c.n),
        on: playing != null && Math.abs(playing - c.mhz) < gap / 2,
      }));
  }
  if (typeof step !== "number" || !(step > 0))
    return laneTicks(lo, hi, h).map((t) => ({ ...t, on: false }));
  const s = step / 1000,
    o = stepOrigin(band, step),
    every = everyFor(s * px, LABEL_GAP_PX),
    all = s * px >= TICK_GAP_PX;
  const fmt = (mhz: number) => (hi < 30 ? khzOf(mhz) : fmtMhz(mhz));
  const out: CloseTick[] = [];
  for (let k = Math.ceil((lo - o) / s - 1e-6); o + k * s <= hi + 1e-9; k++) {
    const numbered = ((k % every) + every) % every === 0;
    if (!all && !numbered) continue;
    const mhz = +(o + k * s).toFixed(6);
    out.push({
      mhz,
      y: y(mhz),
      label: numbered ? fmt(mhz) : null,
      on: playing != null && Math.abs(playing - mhz) < s / 2,
    });
  }
  return out;
}

/** Where a pointer at `mhz` lands in a close-up of `part`: the nearest channel, or the nearest
 * step on the band's raster (closeTicks' ticks), never past the part; with no step, where it is. */
export function snapTo(part: Part, band: StepBand | null, step: Step | null, mhz: number): number {
  const at = Math.min(part.hi, Math.max(part.lo, mhz));
  const chans = (step === "channels" ? (band?.channels_mhz ?? []) : []).filter(
    (c) => c >= part.lo - 1e-9 && c <= part.hi + 1e-9,
  );
  if (chans.length) return chans.reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a));
  if (typeof step !== "number" || !(step > 0)) return at;
  const s = step / 1000,
    o = stepOrigin(band, step);
  let v = o + Math.round((at - o) / s) * s;
  if (v > part.hi + 1e-9) v -= s;
  if (v < part.lo - 1e-9) v += s;
  return +v.toFixed(6);
}

/** A part as a close-up says it: in kHz below 30 MHz ("5900–6200 kHz"), else in MHz. */
export const partWords = (p: Part) => closeRange(p.lo, p.hi);

/** An open close-up as its lane shows it: the band's name (null round a station), a chip for each
 * band in the window, and what they do: `close` gives the lanes back (Whole window), `choose`
 * chooses a band (which opens it). */
export interface CloseView extends Closeup {
  label: string | null;
  chips: { id: string; label: string; inPart: boolean }[];
  close: () => void;
  choose: (band: string) => void;
  /** Its scale in a lane `h` px tall, with what you hear (`playing`) lit (closeTicks). */
  ticksIn: (h: number, playing: number | null) => CloseTick[];
  /** Where the pointer at `mhz` lands: the nearest step in the part (snapTo). */
  snap: (mhz: number) => number;
  /** Where the band runs past the window: moves the receiver to the band's middle, so it takes
   * in all of it; null where that isn't so. */
  move: (() => void) | null;
  /** A band with nothing on the air: that, and when it is busy (quietWords); else null. */
  quiet: { line: string; busy: string | null } | null;
  /** + − 0 while it is open: closer, farther, the whole window (zoomPart). */
  zoom: (dir: 1 | -1 | 0) => void;
  /** The wheel and a drag: the part scrolled by `frac` of its width, from `from` (where a drag
   * began) or from where it is (panPart). */
  pan: (frac: number, from?: Part | null) => void;
}

/** What + − 0 do (`key`), by what is looked at: the part while a close-up is `open`, else the
 * scale; null for any other key. */
export function zoomKey(
  key: string,
  open: boolean,
): { part: 1 | -1 | 0 } | { scale: 1 | -1 | 0 } | null {
  const dir =
    key === "+" || key === "=" ? 1 : key === "-" || key === "_" ? -1 : key === "0" ? 0 : null;
  return dir == null ? null : open ? { part: dir } : { scale: dir };
}

/** The narrowest a close-up comes, in MHz. */
const MIN_PART_MHZ = 0.01;
const clampPart = (lo: number, w: number, within: Part): Part => {
  const l = Math.min(within.hi - w, Math.max(within.lo, lo));
  return { lo: r6(l), hi: r6(l + w) };
};

/** A close-up `dir` closer (half as wide round its middle, down to 10 kHz) or farther (twice, up
 * to all of `within`, its window), or 0 for all of it. */
export function zoomPart(part: Part, within: Part, dir: 1 | -1 | 0): Part {
  if (!dir) return { lo: within.lo, hi: within.hi };
  const w = width(part),
    to = Math.min(width(within), Math.max(MIN_PART_MHZ, dir > 0 ? w / 2 : w * 2));
  return clampPart((part.lo + part.hi) / 2 - to / 2, to, within);
}

/** A close-up scrolled by `frac` of its width, up for more than 0, stopping at `within`'s edges. */
export const panPart = (part: Part, within: Part, frac: number): Part =>
  clampPart(part.lo + frac * width(part), width(part), within);

/** What the detector has of the dial (Map.tsx DialProps): its marks, how each looks now, and
 * whether each receiver's window is being learned. */
export interface Seen {
  marks: readonly { id: number; mhz: number }[];
  looks: Readonly<Record<number, { shape: string }>>;
  looking: Readonly<Record<string, string | null>>;
}

const ON_AIR = new Set(["here", "active"]);

/** A band close-up with nothing on the air in what its receiver sees (no mark there on the air
 * now, the detector done learning the window): "Nothing on the air in 49 m just now.", and when the
 * band is busy, as its guide says it (guide.ts); null otherwise, and round a station. Where else to
 * go is not guessed. */
export function quietWords(
  c: Closeup,
  label: string | null,
  marks: Seen["marks"],
  looks: Seen["looks"],
  looking: string | null | undefined,
): { line: string; busy: string | null } | null {
  if (!c.band || !label || looking) return null;
  const { lo, hi } = c.asked;
  const on = marks.some((m) => m.mhz >= lo && m.mhz <= hi && ON_AIR.has(looks[m.id]?.shape ?? ""));
  return on
    ? null
    : { line: `Nothing on the air in ${label} just now.`, busy: GUIDE[c.band]?.busy ?? null };
}

/** What a lane is given of the close-up open on it: the view, and what its receiver does. */
export type LaneClose = CloseView & { words: string };

/** The view a lane is given, by what its receiver does now (words.ts Job): no Move where the page
 * may not move it. */
export const laneClose = (v: CloseView, job: { words: string; movable: boolean }): LaneClose => ({
  ...v,
  words: job.words,
  move: job.movable ? v.move : null,
});

/** Where a close-up's part runs past its receiver's window, in a lane `h` px tall: each edge of
 * the window inside the part, where it is drawn, what lies outside it (from, to, in px) and what
 * it says. */
export function closeEdges(
  c: Closeup,
  h: number,
): { mhz: number; y: number; outside: [number, number]; words: string }[] {
  const { lo, hi } = c.shown,
    at = (mhz: number) => +laneY(mhz, lo, hi, h).toFixed(1),
    who = `${rxName(c.rx)}'s window`;
  const out: ReturnType<typeof closeEdges> = [];
  if (c.window.hi < hi - 1e-9) {
    const y = at(c.window.hi);
    out.push({
      mhz: c.window.hi,
      y,
      outside: [0, y],
      words: `${who} ends at ${closeMhz(c.window.hi)}`,
    });
  }
  if (c.window.lo > lo + 1e-9) {
    const y = at(c.window.lo);
    out.push({
      mhz: c.window.lo,
      y,
      outside: [y, h],
      words: `${who} starts at ${closeMhz(c.window.lo)}`,
    });
  }
  return out;
}

export type NamedBand = CloseBand & StepBand & { id: string; name: string };

export function closeView(
  c: Closeup,
  bands: readonly NamedBand[],
  close: () => void,
  choose: (band: string) => void,
  travel?: (rx: string, mhz: number) => void,
  seen?: Seen,
): CloseView {
  const named = (id: string) => {
    const b = bands.find((x) => x.id === id);
    return b ? bandLabel(b) : id;
  };
  const chips = chipsIn(c.window, bands).map((ch) => ({ ...ch, label: named(ch.id) }));
  // the scale follows the step the listening bar moves by in the band
  const band = bands.find((x) => x.id === c.band) ?? null,
    step = band ? stepNow(band, band.mode ?? "") : null;
  const ticksIn = (h: number, playing: number | null) =>
    closeTicks(c.shown, h, band, step, playing);
  const snap = (mhz: number) => snapTo(c.shown, band, step, mhz);
  // shown whole past the window's edge: a move to its middle takes it all in
  const past = c.shown.lo < c.window.lo - 1e-9 || c.shown.hi > c.window.hi + 1e-9;
  const mid = band ? r6((band.start_mhz + band.stop_mhz) / 2) : null;
  const move = travel && past && mid != null ? () => travel(c.rx, mid) : null;
  const label = c.band ? named(c.band) : null;
  const quiet = seen ? quietWords(c, label, seen.marks, seen.looks, seen.looking[c.rx]) : null;
  const still = () => {};
  return { ...c, label, chips, close, choose, ticksIn, snap, move, quiet, zoom: still, pan: still };
}

/** A folded lane's height while a close-up is open, and the room between it and the open lane. */
export const FOLD_PX = 30;
const FOLD_GAP = 6;

/** The lanes while lane `open` shows a close-up: from `top` to `bottom`, the others keep their
 * order, each folded to a line, those above it at the top and those below at the bottom; the open
 * one takes the height between. `order` is the lanes' ids from the top. */
export function foldLanes(
  order: readonly string[],
  open: string,
  top: number,
  bottom: number,
): { id: string; top: number; h: number; folded: boolean }[] {
  const at = order.indexOf(open),
    step = FOLD_PX + FOLD_GAP,
    n = order.length;
  const h = Math.max(FOLD_PX, bottom - top - (n - 1) * step);
  return order.map((id, i) =>
    i === at
      ? { id, top: top + at * step, h, folded: false }
      : {
          id,
          top: i < at ? top + i * step : bottom - (n - i) * step + FOLD_GAP,
          h: FOLD_PX,
          folded: true,
        },
  );
}

interface Placed {
  id: string;
  top: number;
  h: number;
  win: { top: number; height: number; mid: number };
}

/** The lanes as the dial draws them (`laid` by scale.ts laneLayout, each at `tops` while it
 * glides), and where each one's funnel goes on the ruler (`y`, in view from `top` to `bottom`):
 * its window; with close-up `cu` open on one of them, that lane takes the height and its funnel
 * narrows to the part shown, the others folded (foldLanes). */
export function closeLanes<L extends Placed>(
  laid: readonly L[],
  tops: Readonly<Record<string, number>>,
  cu: Closeup | null,
  y: (mhz: number) => number,
  top: number,
  bottom: number,
): (L & { folded: boolean; to: { top: number; height: number } })[] {
  const open = cu && laid.some((l) => l.id === cu.rx) ? cu : null;
  const order = [...laid].sort((a, b) => a.top - b.top).map((l) => l.id);
  const folds = open ? foldLanes(order, open.rx, top, bottom) : [];
  return laid.map((l) => {
    const f = folds.find((x) => x.id === l.id);
    if (!open || !f)
      return { ...l, top: tops[l.id] ?? l.top, folded: false, to: inView(l.win, top, bottom) };
    const t = y(open.shown.hi),
      b = y(open.shown.lo);
    const to = f.folded ? l.win : { top: t, height: b - t, mid: (t + b) / 2 };
    return { ...l, top: f.top, h: f.h, folded: f.folded, to: inView(to, top, bottom) };
  });
}

/** What a close-up is opened on: a band, or a station's frequency. */
export type CloseTarget = { band: string } | { mhz: number } | null;

/** What is open after the choice becomes `sel`: a band chosen opens it, and so does a station's
 * row in Your stations (`open`); choosing something else, in it or elsewhere, leaves it as it is,
 * and nothing chosen (Escape) closes it. */
export function closeTargetAfter(
  was: CloseTarget,
  sel: { t: string; id?: string | number; mhz?: number; open?: boolean } | null,
): CloseTarget {
  if (!sel) return null;
  if (sel.t === "band" && typeof sel.id === "string") return { band: sel.id };
  if (sel.t === "freq" && sel.open && sel.mhz != null) return { mhz: sel.mhz };
  return was;
}

type SelLike = Parameters<typeof closeTargetAfter>[1];

/** The close-up open on the Radio map, as the choice `sel` goes (closeTargetAfter), on the
 * receivers' windows as they are now (closeupFor); `close` folds it, the choice left as it is. */
export function useCloseupOpen(
  {
    sel,
    receivers,
    onSel,
    onTravel,
    marks,
    looks,
    looking,
  }: Seen & {
    sel: SelLike;
    receivers: readonly CloseRx[];
    onSel: (s: { t: "band"; id: string }) => void;
    onTravel: (rx: string, mhz: number, send: "now") => void;
  },
  bands: readonly NamedBand[],
): { closeup: CloseView | null; close: () => void } {
  const [to, setTo] = useState<CloseTarget>(null);
  const key = JSON.stringify(sel);
  useTopics(STEP_TOPIC); // a step picked in the listening bar: the scale follows it
  useEffect(() => setTo((was) => closeTargetAfter(was, sel)), [key]);
  const band = to && "band" in to ? (bands.find((b) => b.id === to.band) ?? null) : null;
  const c0 = !to ? null : closeupFor(receivers, "band" in to ? { band } : { mhz: to.mhz }, bands);
  // zoomed or scrolled: kept while the same close-up stays open on the same window
  const [moved, setMoved] = useState<{ key: string; part: Part } | null>(null);
  const was =
    c0 && `${c0.rx}|${c0.band}|${c0.shown.lo}|${c0.shown.hi}|${c0.window.lo}|${c0.window.hi}`;
  const c = c0 && moved && moved.key === was ? withPart(c0, moved.part) : c0;
  const within = c0 && {
    lo: Math.min(c0.window.lo, c0.shown.lo),
    hi: Math.max(c0.window.hi, c0.shown.hi),
  };
  const move = (to: Part) => was && setMoved({ key: was, part: to });
  const close = () => setTo(null);
  const choose = (id: string) => onSel({ t: "band", id });
  const travel = (rx: string, mhz: number) => onTravel(rx, mhz, "now");
  const seen = { marks, looks, looking };
  const view = c &&
    within && {
      ...closeView(c, bands, close, choose, travel, seen),
      zoom: (dir: 1 | -1 | 0) => move(zoomPart(c.shown, c0.window, dir)),
      pan: (frac: number, from?: Part | null) => move(panPart(from ?? c.shown, within, frac)),
    };
  return { closeup: view || null, close };
}

/** A close-up showing `part` instead (zoomed or scrolled): asked for what its window holds of it. */
const withPart = (c: Closeup, part: Part): Closeup => ({
  ...c,
  shown: part,
  asked: meet(part, c.window) ?? c.asked,
});
