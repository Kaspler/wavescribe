// The dial: the antenna line and the time axis on top; one lane per receiver, each joined by its
// funnel to its window on the ruler; the ruler from the receivers' lowest reach at the bottom to
// their highest at the top with the bands, the receivers' handles, what you hear and a dot for each
// mark the detector made; beside it the reach light (one receiver's, in its colour; the others as
// thin marks) and the band names, fading with it.
// The ruler zooms (− whole +, the keys + − 0, Ctrl and the wheel, a pinch) and, zoomed in,
// scrolls (the wheel over it or over a lane, or dragging either): that changes the view only.
// Clicking only shows (on the right); dragging a handle, or the keys on a focused window, move a
// receiver.
// In Events (Events.tsx), what happened takes the place of the lanes, the funnels and the
// receivers' windows: a row per band at its height on the scale; the scale, its zoom and its
// light stay as they are.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icon";
import { toast } from "../components/ui";
import { bandLabel, type Band } from "../manage/bands";
import { bandAt, bandOfWindow, onDial } from "../manage/dial";
import type { FallState, RadioReceiver } from "./data";
import { S } from "../lib/live";
import { isMenuKey } from "../lib/menu";
import { useSize } from "./hooks";
import { Lane, type LaneLent } from "./Lane";
import type { WalkFind } from "./look";
import type { LaneName } from "./laneNames";
import { kindTitle, type Mark, type MarkLook, rulerDots } from "./marks";
import { markState } from "./pointWords";
import { type Light, lightLabel, nameLevel, reachSays } from "./reach";
import { litStyle, rowOf, segments } from "./setup/light";
import type { LaneSweep } from "./sweep";
import type { MapGeo } from "./Events";
import {
  clampView,
  DESK,
  funnelEdge,
  funnelPath,
  glideAt,
  inView,
  laneLayout,
  layout1D,
  makeRuler,
  panView,
  rulerEnds,
  rulerTicks,
  type Span,
  timeLabels,
  underShortwave,
  unnamed,
  type View,
  viewOver,
  viewShowing,
  viewSpan,
  viewWords,
  zoomView,
} from "./scale";
import {
  bandTravel,
  centreRanges,
  keyTravel,
  rulerDrag,
  spanAt,
  travelTo,
  widthOf,
} from "./travel";
import {
  bandRange,
  bottomNote,
  coveringSentence,
  fmtMhz,
  fmtRange,
  foundWord,
  type Job,
  pinWords,
  rxName,
  topNote,
} from "./words";
import { IDLE_DIAL } from "./none";
import { bandCtx, ctxOn, markCtx } from "./CtxMenu";

/** What is chosen; a band chosen from a receiver's menu says `with` which receiver Watch this band offers. */
export type Sel =
  | { t: "band"; id: string; with?: string }
  | { t: "freq"; mhz: number; mode?: string }
  | { t: "rx"; id: string }
  | { t: "mark"; id: number; mhz: number }
  | null;
export type Phase = "still" | "drag" | "settle";

export interface DialProps {
  bands: Band[];
  receivers: RadioReceiver[];
  /** Each receiver's colour by id (rxColours in words.ts): its handle, window, funnel and lane. */
  colours: Record<string, string>;
  /** Where each receiver's window is centred on screen: its own, or where it is being moved. */
  centres: Record<string, number>;
  phases: Record<string, Phase>;
  jobs: Record<string, Job>;
  counts: Record<string, number>;
  kept: Record<string, number>;
  names: (rx: RadioReceiver, lo: number, hi: number) => LaneName[];
  /** The detector's marks over the whole dial, and how each looks now. */
  marks: Mark[];
  looks: Record<number, MarkLook>;
  /** Whether each receiver's window is being looked at just now, or can't be. */
  looking: Record<string, "looking" | "paused" | null>;
  onForget: (id: number) => void;
  sel: Sel;
  onSel: (s: Sel) => void;
  /** Inside a lane: what the pointer's label says at a point (or a mark), and a click there,
   * which hears it. */
  tip: (rx: string, mhz: number, n: LaneName | null) => string;
  onHear: (rx: string, mhz: number, n: LaneName | null) => void;
  /** A mark's dot on the scale clicked: hear it. */
  onHearMark?: (id: number) => void;
  /** A receiver goes to centre `c`: shown only ("no"), sent now, or sent once the keys rest. */
  onTravel: (id: string, c: number, send: "no" | "now" | "soon") => void;
  onCancel: (id: string) => void;
  onRows: (id: string, centre: number) => void;
  quiet: (rx: RadioReceiver, s: FallState) => { title: string; text?: string } | null;
  /** The receivers that hear nothing in FM (words.ts): their lanes say so. */
  hearsNothing: ReadonlySet<string>;
  /** Receivers lent for a look, by id: their lanes say so, with Keep it here and Send it back. */
  lent?: Readonly<Record<string, LaneLent>>;
  /** Each receiver a look walks, by id (look.ts walkingAt): its window count and finds there. */
  walks?: Readonly<Record<string, { n: number; of: number; finds: readonly WalkFind[] }>>;
  /** What each receiver's last sweep or look just found, for a few seconds (news.ts), by id. */
  news?: Readonly<Record<string, { text: string; kind: string; n: number }>>;
  /** The find sound, on or muted, beside the scale's key (findSound.ts). */
  findSound?: { on: boolean; toggle: () => void };
  /** At the head of the dial, over the band names: Go to a frequency. */
  head?: ReactNode;
  /** Under it, across the dial: Look around for me, a look's state, what it found. */
  top?: ReactNode;
  /** Above it all, across the dial: whose antenna the light is, and the way to My setup. */
  antenna?: ReactNode;
  /** The reach light beside the scale (reach.ts lightOf): one receiver's, in its colour, each band
   * as likely, possible or unlikely as the server rates it; the others as thin marks; null where
   * no receiver has an antenna. */
  light?: Light | null;
  /** What you hear while it plays: its frequency, as written ("94.1"), and the receiver it rides;
   * marked on the scale, and in that receiver's lane. */
  ear?: { mhz: number; words: string; rx: string | null; lent?: boolean } | null;
  /** A look's stretches while it runs: lit on the scale where swept, the one being swept, and
   * those to come (look.ts sweepOf). */
  sweep?: { lo: number; hi: number; state: "done" | "now" | "wait" }[];
  /** Each receiver a look holds, by id: the stretch it sweeps now (its outlined window glides
   * there and its lane shows that stretch), the stretch's spectrum once swept, and its finds
   * (sweep.ts useSweeps). */
  sweeps?: Readonly<Record<string, LaneSweep>>;
  /** Opens what receiver `rx` can do (its menu), from `from` (the focus goes back there), at the
   * pointer `at` for a secondary click on its lane's name, or by its window's handle with
   * Shift+F10 or the context-menu key. */
  onMenu?: (rx: string, from: HTMLElement | null, at: { x: number; y: number } | null) => void;
  /** A receiver not plugged in: Remove… in its lane opens My setup at it. */
  onRemove?: (rx: string) => void;
  /** Events in place of the lanes, the funnels and the receivers' windows (Events.tsx TimeMap),
   * drawn from where the dial puts each frequency; with what goes over it in the time row. */
  events?: ((g: MapGeo) => ReactNode) | null;
  eventsBar?: ReactNode;
  /** Signal or Events, in the time row by the scale's MHz. */
  switcher?: ReactNode;
  /** A receiver set aside for another program: Use it again, in its lane (absent while that is
   * under way). */
  onUseAgain?: (rx: string) => void;
  /** The kept stations pinned to each receiver, by name (words.ts pinsOf): a pin by its window on
   * the scale, and why it resists a move. */
  pins?: Readonly<Record<string, string[]>>;
  /** A calm note in the row above the map, at its right (an achievement just reached). */
  note?: ReactNode;
  /** With no receiver to show: the dial greyed, its bands only (what one would hear here), and
   * this in place of the lanes (NoReceiver.tsx). Only a band can be chosen there: what it is
   * shows in place of what a receiver is (BandGuide.tsx); nothing moves. */
  idle?: ReactNode;
}

const D = DESK;
/** The reach light's column beside the scale: its own light (10 px), then a thin mark (3 px) for
 * each other antenna, then room before the band names' leaders. */
const railOf = (others: number) => Math.max(32, 24 + 4 * others);
/** How long a window or a lane takes to glide to where it goes. */
const GLIDE_MS = 420;
const reducedMotion = () =>
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Each receiver's window as drawn: where it is, reached in GLIDE_MS, in log frequency, wherever
 * it goes (a key, Undo, Move there, a look's next stretch, the server's word), unless motion is
 * reduced; one sent on again before it arrived eases out from where it is. A window dragged by the
 * pointer (`still`) follows it at once. */
function useGlide(targets: Record<string, Span>, still: ReadonlySet<string>): Record<string, Span> {
  const st = useRef<Record<string, { from: Span; to: Span; t0: number; ease: "inout" | "out" }>>(
    {},
  );
  const shown = useRef<Record<string, Span>>({});
  const [, setFrame] = useState(0);
  const reduced = reducedMotion();
  const now = performance.now(),
    out: Record<string, Span> = {};
  let moving = false;
  for (const [id, to] of Object.entries(targets)) {
    const cur = shown.current[id],
      g = st.current[id];
    if (!cur || reduced || still.has(id)) {
      out[id] = to;
      delete st.current[id];
      continue;
    }
    if (!g || g.to[0] !== to[0] || g.to[1] !== to[1]) {
      if (cur[0] === to[0] && cur[1] === to[1]) {
        out[id] = to;
        delete st.current[id];
        continue;
      }
      st.current[id] = { from: cur, to, t0: now, ease: g ? "out" : "inout" };
    }
    const a = st.current[id],
      k = (now - a.t0) / GLIDE_MS;
    const at = (x: number, y: number) => Math.exp(glideAt(Math.log(x), Math.log(y), k, a.ease));
    out[id] = k >= 1 ? to : [at(a.from[0], to[0]), at(a.from[1], to[1])];
    if (k < 1) moving = true;
    else delete st.current[id];
  }
  shown.current = out;
  useEffect(() => {
    if (!moving) return;
    const f = requestAnimationFrame(() => setFrame((n) => n + 1));
    return () => cancelAnimationFrame(f);
  });
  return out;
}

/** Each lane's top as drawn: where the lanes' layout puts it, reached in GLIDE_MS (eased out, so a
 * lane sent on again follows smoothly), unless motion is reduced; at once where the view itself
 * changed (`view`: its size, zoom or scroll, the receivers in it), as the whole scale then does. */
function useTops(targets: Record<string, number>, view: string): Record<string, number> {
  const st = useRef<Record<string, { from: number; to: number; t0: number }>>({});
  const shown = useRef<Record<string, number>>({});
  const was = useRef(view);
  const [, setFrame] = useState(0);
  const jump = reducedMotion() || was.current !== view;
  was.current = view;
  const now = performance.now(),
    out: Record<string, number> = {};
  let moving = false;
  for (const [id, to] of Object.entries(targets)) {
    const cur = shown.current[id];
    if (cur == null || jump || Math.abs(cur - to) < 0.5) {
      out[id] = to;
      delete st.current[id];
      continue;
    }
    if (st.current[id]?.to !== to) st.current[id] = { from: cur, to, t0: now };
    const a = st.current[id],
      k = (now - a.t0) / GLIDE_MS;
    out[id] = glideAt(a.from, to, k, "out");
    if (k < 1) moving = true;
    else delete st.current[id];
  }
  shown.current = out;
  useEffect(() => {
    if (!moving) return;
    const f = requestAnimationFrame(() => setFrame((n) => n + 1));
    return () => cancelAnimationFrame(f);
  });
  return out;
}
/** How far a pinch, or Ctrl and the wheel, goes before the scale comes one step closer or farther. */
const PINCH_PX = 40;
/** How long a word at the zoom's ends ("As close as it goes.") stays beside it. */
const NOTE_MS = 2500;
/** ⇧↑ ⇧↓ on a window while nothing plays. */
export const NOTHING_HEARD =
  "Nothing is heard just now. On a receiver's handle, ↑ ↓ move its window; ⇧↑ ⇧↓ step what you hear by ten.";

export function Dial(p: DialProps) {
  const [lzRef, { w: W, h: H }] = useSize<HTMLDivElement>();
  const idle = p.idle != null;
  // the reach light takes a column of its own between the scale and the band names
  const lt = idle ? null : (p.light ?? null),
    rail = lt ? railOf(lt.others.length) : 0,
    lab = D.lab + rail;
  const LW = Math.max(0, W - D.fun - D.rul - lab),
    xr = LW + D.fun;
  const ENDS = rulerEnds(p.receivers.map((rx) => rx.tunes_mhz)),
    [LO, HI] = ENDS;
  const ev = !idle && p.events ? p.events : null;
  // the part of the scale in view: the whole, or zoomed in around a middle (never in the greyed dial)
  const [view, setView] = useState<View | null>(null);
  const vw = idle ? null : clampView(ENDS, view),
    zoomed = !!vw;
  const r = makeRuler(H, D, ENDS, vw ? viewSpan(ENDS, vw) : null);
  const [vlo, vhi] = r.view,
    top = D.pad,
    bottom = H - D.pb,
    run = Math.max(1, bottom - top);
  const allBands = onDial(p.bands);
  const shownBands = zoomed
    ? allBands.filter((b) => b.stop_mhz >= vlo && b.start_mhz <= vhi)
    : allBands;
  const nested = (b: Band) =>
    allBands.some(
      (o) =>
        o !== b &&
        o.start_mhz <= b.start_mhz &&
        o.stop_mhz >= b.stop_mhz &&
        o.stop_mhz - o.start_mhz > b.stop_mhz - b.start_mhz,
    );
  // a receiver a look holds is drawn on the stretch it sweeps; every window glides where it goes,
  // but the one the pointer drags by its handle, which follows the pointer at once
  const own = (rx: RadioReceiver) => spanAt(p.centres[rx.id] ?? rx.center_mhz, rx.span_mhz);
  const drag = useRef<{
    id: string;
    pid: number;
    y0: number;
    c0: number;
    f0: number;
    moved: boolean;
    off: boolean;
  } | null>(null);
  const held = new Set(drag.current?.moved ? [drag.current.id] : []);
  const glide = useGlide(
    Object.fromEntries(
      p.receivers.map((rx) => {
        const sw = p.sweeps?.[rx.id];
        return [rx.id, sw ? ([sw.lo, sw.hi] as Span) : own(rx)];
      }),
    ),
    held,
  );
  const span = (rx: RadioReceiver) => glide[rx.id] ?? own(rx);
  const laid = H
    ? laneLayout(
        p.receivers.map((rx) => ({ id: rx.id, span: span(rx) })),
        H,
        r,
      )
    : [];
  // and each lane eases to where the layout puts it, its funnel with it
  const tops = useTops(
    Object.fromEntries(laid.map((l) => [l.id, l.top])),
    `${H} ${vlo} ${vhi} ${p.receivers.map((rx) => rx.id).join(" ")}`,
  );
  const lanes = laid.map((l) => ({ ...l, top: tops[l.id] ?? l.top }));
  // each window as the view shows it: a window outside comes to a point at the edge it lies past
  const shown = (it: (typeof lanes)[number]) => inView(it.win, top, bottom);
  const selBand = p.sel?.t === "band" ? p.sel.id : null;
  const selMark = p.sel?.t === "mark" ? p.sel.id : null;
  const dots = H ? rulerDots(p.marks, p.looks, r.y) : [];
  const homeOf = (rx: RadioReceiver) => {
    const s = span(rx);
    return bandOfWindow(allBands, s[0], s[1])?.id ?? null;
  };

  // what the view does is told once to a screen reader; at either end of the zoom, beside it too
  const [said, setSaid] = useState<{ text: string; n: number; note: boolean } | null>(null);
  const saidN = useRef(0);
  const tell = (text: string, note = false) => setSaid({ text, n: ++saidN.current, note });
  useEffect(() => {
    if (!said?.note) return;
    const t = setTimeout(
      () => setSaid((s) => (s && s.n === said.n ? { ...s, note: false } : s)),
      NOTE_MS,
    );
    return () => clearTimeout(t);
  }, [said]);

  // where + and − zoom around: the band chosen, else the frequency or receiver chosen, else what
  // you hear, else the middle of the view
  const anchor = (): number => {
    const s = p.sel;
    if (s?.t === "band") {
      const b = allBands.find((x) => x.id === s.id);
      if (b) return Math.sqrt(b.start_mhz * b.stop_mhz);
    }
    if (s && (s.t === "freq" || s.t === "mark")) return s.mhz;
    if (s?.t === "rx") {
      const rx = p.receivers.find((x) => x.id === s.id);
      if (rx) return p.centres[rx.id] ?? rx.center_mhz;
    }
    return p.ear?.mhz ?? Math.sqrt(vlo * vhi);
  };
  const setTold = (next: View | null) => {
    setView(next);
    tell(viewWords(ENDS, next));
  };
  const zoom = (dir: 1 | -1, at?: number) => {
    const z = zoomView(ENDS, vw, dir, at ?? anchor());
    if (z.limit)
      return tell(z.limit === "whole" ? "This is the whole scale." : "As close as it goes.", true);
    // + and − keep the band chosen in view
    const b =
      at == null && p.sel?.t === "band"
        ? allBands.find((x) => x.id === (p.sel as { id: string }).id)
        : null;
    setTold(b ? viewShowing(ENDS, z.view, b.start_mhz, b.stop_mhz) : z.view);
  };
  const whole = () => (zoomed ? setTold(null) : tell("The whole scale is in view.", true));
  const lzTop = () => lzRef.current?.getBoundingClientRect().top ?? 0;

  // Ctrl and the wheel, or a pinch (Ctrl and the wheel in most browsers, a gesture in Safari),
  // zoom around the frequency under the pointer; zoomed in, the wheel over the scale, its names,
  // the funnels or a lane scrolls along it.
  const live = useRef({
    zoomed,
    idle,
    run,
    zoomAt: (_dir: 1 | -1, _y: number) => {},
    pan: (_px: number) => {},
  });
  live.current = {
    zoomed,
    idle,
    run,
    zoomAt: (dir, y) => zoom(dir, r.mhz(y - lzTop())),
    pan: (px) => setView((v) => panView(ENDS, v, (px / run) * Math.log(vhi / vlo))),
  };
  useEffect(() => {
    const el = lzRef.current;
    if (!el) return;
    let acc = 0,
      last = 0,
      cool = 0,
      base = 1;
    const onWheel = (e: WheelEvent) => {
      const L = live.current;
      if (L.idle) return;
      const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
      if (e.ctrlKey) {
        e.preventDefault();
        const now = performance.now();
        if (now - last > 300) acc = 0;
        last = now;
        acc += dy;
        if (now < cool || Math.abs(acc) < PINCH_PX) return;
        L.zoomAt(acc < 0 ? 1 : -1, e.clientY);
        acc = 0;
        cool = now + 180;
        return;
      }
      // over the scale or a lane alike, the wheel scrolls the scale (a receiver moves by its handle)
      if (!L.zoomed) return;
      e.preventDefault();
      L.pan(-dy);
    };
    type Gesture = Event & { scale: number; clientY: number };
    const start = (e: Event) => {
      e.preventDefault();
      base = 1;
    };
    const change = (e: Event) => {
      e.preventDefault();
      const g = e as Gesture,
        k = g.scale / base;
      if (live.current.idle || (k < 1.5 && k > 1 / 1.5)) return;
      live.current.zoomAt(k > 1 ? 1 : -1, g.clientY);
      base = g.scale;
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    el.addEventListener("gesturestart", start);
    el.addEventListener("gesturechange", change);
    return () => {
      el.removeEventListener("wheel", onWheel);
      el.removeEventListener("gesturestart", start);
      el.removeEventListener("gesturechange", change);
    };
  }, []);

  // Zoomed in, dragging the scale (not a handle or a mark) scrolls along it, and two fingers on a
  // touch screen pinch it; a press that doesn't move still chooses the band there.
  const pan = useRef<{ pid: number; y0: number; v0: View | null; moved: boolean } | null>(null);
  const touches = useRef(new Map<number, number>());
  const pinch = useRef<number | null>(null);
  const panned = useRef(false);
  const panDown = (e: React.PointerEvent) => {
    if (idle || e.button !== 0 || (e.target as HTMLElement).closest(".rd-brk, .rd-tab, .rd-mk"))
      return;
    if (e.pointerType === "touch") {
      touches.current.set(e.pointerId, e.clientY);
      if (touches.current.size === 2) {
        const [a, b] = [...touches.current.values()];
        pinch.current = Math.abs(a - b);
        pan.current = null;
        return;
      }
    }
    if (!zoomed) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    pan.current = { pid: e.pointerId, y0: e.clientY, v0: vw, moved: false };
  };
  const panMove = (e: React.PointerEvent) => {
    if (touches.current.has(e.pointerId)) touches.current.set(e.pointerId, e.clientY);
    if (pinch.current != null && touches.current.size === 2) {
      const [a, b] = [...touches.current.values()],
        d = Math.abs(a - b);
      if (pinch.current > 0 && (d / pinch.current >= 1.5 || d / pinch.current <= 1 / 1.5)) {
        zoom(d > pinch.current ? 1 : -1, r.mhz((a + b) / 2 - lzTop()));
        pinch.current = d;
      }
      return;
    }
    const d = pan.current;
    if (!d || d.pid !== e.pointerId) return;
    const dy = e.clientY - d.y0;
    if (!d.moved && Math.abs(dy) <= 3) return;
    d.moved = true;
    setView(panView(ENDS, d.v0, (dy / run) * Math.log(vhi / vlo)));
  };
  const panUp = (e: React.PointerEvent) => {
    touches.current.delete(e.pointerId);
    if (touches.current.size < 2) pinch.current = null;
    const d = pan.current;
    if (!d || d.pid !== e.pointerId) return;
    pan.current = null;
    if (d.moved) {
      panned.current = true;
      tell(viewWords(ENDS, vw));
    }
  };

  // Zoomed in, choosing something outside the view (a frequency gone to, a receiver's chip) brings
  // it into view; the zoom stays.
  const selKey = JSON.stringify(p.sel);
  useEffect(() => {
    const s = p.sel;
    if (!vw || !s) return;
    let want: Span | null = null;
    if (s.t === "band") {
      const b = allBands.find((x) => x.id === s.id);
      if (b) want = [b.start_mhz, b.stop_mhz];
    } else if (s.t === "freq" || s.t === "mark") want = [s.mhz, s.mhz];
    else if (s.t === "rx") {
      const rx = p.receivers.find((x) => x.id === s.id);
      if (rx) want = span(rx);
    }
    if (want) setView((v) => viewShowing(ENDS, v, want[0], want[1]));
  }, [selKey]);

  // + − and 0 anywhere on the screen, never while typing in a field or in a dialog
  const keyZoom = useRef((_e: KeyboardEvent) => {});
  keyZoom.current = (e) => {
    const t = e.target as HTMLElement | null;
    if (
      idle ||
      e.defaultPrevented ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      t?.closest?.(
        "input, textarea, select, [contenteditable='true'], [role='dialog'], [role='menu']",
      )
    )
      return;
    if (e.key === "+" || e.key === "=") zoom(1);
    else if (e.key === "-" || e.key === "_") zoom(-1);
    else if (e.key === "0") whole();
    else return;
    e.preventDefault();
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => keyZoom.current(e);
    addEventListener("keydown", h);
    return () => removeEventListener("keydown", h);
  }, []);

  // dragging a handle on the ruler (`drag`, above)
  const grab = (rx: RadioReceiver, off: boolean) => (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = {
      id: rx.id,
      pid: e.pointerId,
      y0: e.clientY,
      c0: p.centres[rx.id] ?? rx.center_mhz,
      f0: r.mhz(e.clientY - lzTop()),
      moved: false,
      off,
    };
  };
  const slide = (rx: RadioReceiver) => (e: React.PointerEvent) => {
    const d = drag.current;
    // a receiver shown at the edge, outside the view, is brought into view by a click, not dragged
    if (!d || d.pid !== e.pointerId || d.off || !p.jobs[rx.id]?.movable) return;
    if (!d.moved && Math.abs(e.clientY - d.y0) <= 2) return;
    d.moved = true;
    p.onTravel(
      rx.id,
      rulerDrag(d.c0, d.f0, r.mhz(e.clientY - lzTop()), widthOf(rx.span_mhz), rx.tunes_mhz),
      "no",
    );
  };
  const drop = (rx: RadioReceiver) => (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.pid !== e.pointerId) return;
    drag.current = null;
    if (!d.moved) return p.onSel({ t: "rx", id: rx.id });
    p.onTravel(
      rx.id,
      rulerDrag(d.c0, d.f0, r.mhz(e.clientY - lzTop()), widthOf(rx.span_mhz), rx.tunes_mhz),
      "now",
    );
  };
  const lost = (rx: RadioReceiver) => (e: React.PointerEvent) => {
    if (drag.current?.pid !== e.pointerId) return;
    const moved = drag.current.moved;
    drag.current = null;
    if (moved) p.onCancel(rx.id);
  };
  const keys = (rx: RadioReceiver) => (e: React.KeyboardEvent) => {
    if (p.onMenu && isMenuKey(e)) {
      e.preventDefault();
      return p.onMenu(rx.id, e.currentTarget as HTMLElement, null);
    }
    if (e.key === "Escape" && p.phases[rx.id] === "drag") {
      e.stopPropagation();
      return p.onCancel(rx.id);
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      return p.onSel({ t: "rx", id: rx.id });
    }
    // ⇧↑ ⇧↓ step what you hear by ten (the listening bar takes them), not the window
    if (e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      if (!p.ear) {
        e.preventDefault();
        toast(NOTHING_HEARD);
      }
      return;
    }
    if (!p.jobs[rx.id]?.movable) return;
    // ↑ ↓ half a window; Page Up and Page Down band by band
    const at = p.centres[rx.id] ?? rx.center_mhz,
      w = widthOf(rx.span_mhz);
    const c =
      e.key === "PageUp" || e.key === "PageDown"
        ? bandTravel(at, e.key === "PageUp" ? 1 : -1, w, rx.tunes_mhz, allBands)
        : keyTravel(at, e.key, w, rx.tunes_mhz);
    if (c == null) return;
    e.preventDefault();
    e.stopPropagation();
    p.onTravel(rx.id, c, "soon");
  };

  // dragging a lane's picture scrolls the scale, zoomed in, as dragging the scale does; the
  // receiver moves by its handle
  const lanePan0 = useRef<{ v0: View | null } | null>(null);
  const onLanePan = (dy: number, done: boolean) => {
    if (!zoomed) return;
    lanePan0.current ??= { v0: vw };
    setView(panView(ENDS, lanePan0.current.v0, (dy / run) * Math.log(vhi / vlo)));
    if (done) {
      lanePan0.current = null;
      tell(viewWords(ENDS, vw));
    }
  };

  // the band names in view, never overlapping, each as near the part of its band in view as the
  // others allow; between the ruler's two end notes while they all fit there, else the whole height
  // on the whole scale, below 30 MHz: medium wave, and shortwave as one name, which comes closer
  // to show its metre bands; at 2 times those, and the rest of HF from 4 times (scale.ts unnamed)
  const z = vw?.z ?? 1;
  const dim = (b: Band) => unnamed(b.id, z, selBand);
  const named = shownBands.filter((b) => !dim(b));
  const sws = shownBands.filter((b) => underShortwave(b.id, z));
  const swAll: Band | null = sws.length
    ? {
        ...sws[0],
        id: "shortwave",
        start_mhz: Math.min(...sws.map((b) => b.start_mhz)),
        stop_mhz: Math.max(...sws.map((b) => b.stop_mhz)),
      }
    : null;
  const labBands = swAll ? [...named, swAll] : named;
  const tight = labBands.length * 27 > H - 8;
  const labs = labBands.map((b) => {
    const full = selBand === b.id,
      a = Math.max(b.start_mhz, vlo),
      z = Math.min(b.stop_mhz, vhi);
    return {
      b,
      full,
      group: b === swAll,
      ideal: (r.y(z) + r.y(a)) / 2,
      h: (tight ? 19 : 24) + (full ? 15 : 0),
    };
  });
  const gap = tight ? 2 : 3,
    need = labs.reduce((t, L) => t + L.h + gap, 0);
  const topEnd = vhi >= HI * (1 - 1e-9),
    botEnd = vlo <= LO * (1 + 1e-9);
  const yTop = Math.max(top, r.y(HI)),
    yBot = Math.min(bottom, r.y(LO));
  const ends = H > 0 && need <= yBot - yTop;
  const labTops = H ? layout1D(labs, gap, ends ? yTop : 4, ends ? yBot : H - 4) : [];

  // handles that would sit on each other step aside
  const tabX: number[] = [];
  const tabs = p.receivers.map((rx) => {
    const it = lanes.find((l) => l.id === rx.id),
      w = it ? shown(it) : null;
    const mid = w?.mid ?? 0,
      x = tabX.filter((t) => Math.abs(t - mid) < 19).length;
    tabX.push(mid);
    return { rx, it, w, x };
  });

  const wfW = Math.max(0, LW - D.lvl - D.tks);
  // each band's light over its stretch of the scale, soft above and below (never thinner than 14
  // px), the narrower bands over the wider ones; its why on hover, and a click shows the band
  const byWidth = [...shownBands].sort(
    (a, b) => b.stop_mhz - b.start_mhz - (a.stop_mhz - a.start_mhz),
  );
  const lightSegs = (rows: NonNullable<Light["rows"]>, cls: string, ids: string[]) =>
    segments(rows, byWidth).map((s) => {
      const t = r.y(s.hi),
        bt = r.y(s.lo),
        h = Math.max(14, bt - t + 10),
        band = byWidth.find((x) => x.id === s.band)!;
      return (
        <i
          key={s.band}
          className={cls}
          title={`${bandLabel(band)}. ${reachSays(ids, rows, s.band)} Click to see it.`}
          style={{ top: (t + bt) / 2 - h / 2, height: h, opacity: s.alpha }}
          onClick={() => p.onSel({ t: "band", id: s.band })}
        />
      );
    });
  const pickRuler = (e: React.MouseEvent) => {
    if (panned.current) return void (panned.current = false);
    if ((e.target as HTMLElement).closest(".rd-brk, .rd-tab, .rd-mk, .rd-rl i")) return;
    const f = r.mhz(e.clientY - lzTop()),
      b = bandAt(allBands, f);
    // with a receiver chosen (its chip or handle), a click on the scale sends it there to look, as
    // its handle would (a look: loan.ts); else it shows the band there
    const chosen = p.sel?.t === "rx" ? p.sel.id : null;
    const rx = chosen ? p.receivers.find((x) => x.id === chosen && p.jobs[x.id]?.movable) : null;
    if (rx)
      return p.onTravel(
        rx.id,
        travelTo(p.centres[rx.id] ?? rx.center_mhz, f, widthOf(rx.span_mhz), rx.tunes_mhz),
        "now",
      );
    if (b) p.onSel({ t: "band", id: b.id });
  };
  const hoverRuler = (e: React.PointerEvent) => {
    if ((e.target as HTMLElement).closest(".rd-brk, .rd-tab, .rd-mk, .rd-rl i")) return;
    const f = r.mhz(e.clientY - lzTop()),
      b = bandAt(allBands, f);
    const lv = lt?.rows && b ? rowOf(lt.rows, b.id)?.level : null;
    const light = lv && lt ? ` · Receiver ${lightLabel(lt.ids)}: ${lv}` : "";
    const move = zoomed ? " · drag or scroll to move along the scale" : "";
    // where none of the receivers tunes, said as a state: nothing there can be heard
    const none =
      p.receivers.length > 0 &&
      !p.receivers.some((rx) => rx.tunes_mhz.some(([a, z]) => f >= a && f <= z))
        ? " · no receiver reaches it"
        : "";
    (e.currentTarget as HTMLElement).title =
      `${f < 100 ? f.toFixed(1) : Math.round(f)} MHz${b ? ` · ${bandLabel(b)}: click to see it` : ""}${none}${light}${move}`;
  };
  const scaleWords = `${Math.round(vlo)} to ${Math.round(vhi)} MHz${zoomed ? `, ${vw!.z} times closer` : ""}`;

  return (
    <section
      className={`rd-dial${idle ? " rd-idle" : ""}`}
      aria-label={idle ? "Radio" : "The dial"}
    >
      {!idle && p.antenna}
      <div
        className="rd-tbar"
        style={{
          gridTemplateColumns: idle
            ? `${xr}px ${D.rul}px minmax(0, 1fr)`
            : `${LW}px ${D.fun + D.rul}px minmax(0, 1fr)`,
        }}
      >
        {idle ? (
          <div />
        ) : ev ? (
          <div className="rd-tb-time rd-tb-ev">{p.eventsBar}</div>
        ) : (
          <div
            className="rd-tb-time"
            role="group"
            aria-label="Time: newest on the right"
            title="Time: newest on the right"
          >
            <div style={{ position: "relative", width: wfW, height: "100%" }}>
              {timeLabels(wfW).map((t, i) => (
                <span
                  key={t.label}
                  className={i === 0 ? "now" : t.label === "10 min" ? "end" : undefined}
                  style={{ left: t.x }}
                >
                  {t.label}
                </span>
              ))}
            </div>
          </div>
        )}
        <div className="rd-tb-mid">
          {!idle && p.switcher}
          <span>MHz</span>
        </div>
        <div className="rd-tb-lab">
          {idle ? (
            <span className="rd-idle-cap" aria-hidden="true">
              {IDLE_DIAL}
            </span>
          ) : (
            p.head
          )}
        </div>
      </div>
      {!idle && (p.top || p.note) && (
        <div className="rd-lookbar">
          {p.top}
          <div className="rd-ach-at" role="status">
            {p.note}
          </div>
        </div>
      )}
      <div
        className={`rd-lz${zoomed ? " zoomed" : ""}`}
        ref={lzRef}
        style={
          {
            "--lab": `${lab}px`,
            "--rail": `${rail}px`,
            "--rul": `${D.rul}px`,
            "--fun": `${D.fun}px`,
          } as React.CSSProperties
        }
      >
        <div className="rd-dark" style={idle ? { left: xr } : undefined} />
        {idle && (
          <div className="rd-idle-in" style={{ width: xr }}>
            {p.idle}
          </div>
        )}
        {!idle && (
          <div
            className="rd-zoom"
            role="group"
            aria-label="Zoom the scale"
            style={{ right: lab + D.rul + 6 }}
          >
            <button
              type="button"
              aria-label="Zoom out"
              title="Farther: more of the scale. Also the − key, Ctrl and the wheel, or a pinch."
              onClick={() => zoom(-1)}
            >
              <Icon name="minus" size={13} aria-hidden="true" />
            </button>
            <button
              type="button"
              className="rd-zv"
              onClick={whole}
              aria-label={
                zoomed
                  ? `${vw!.z} times closer. Back to the whole scale`
                  : "The whole scale is in view"
              }
              title={
                zoomed
                  ? "Back to the whole scale. Also the 0 key."
                  : "The whole scale is in view. Zoom in with +."
              }
            >
              {zoomed ? `×${vw!.z}` : "whole"}
            </button>
            <button
              type="button"
              aria-label="Zoom in"
              title="Closer, around the band chosen. Also the + key, Ctrl and the wheel, or a pinch."
              onClick={() => zoom(1)}
            >
              <Icon name="plus" size={13} aria-hidden="true" />
            </button>
            {said?.note && (
              <span className="rd-zoom-note" aria-hidden="true">
                {said.text}
              </span>
            )}
          </div>
        )}
        {H > 0 && ev && ev({ r, w: LW, xr, h: H, top, bottom, view: r.view })}
        {H > 0 &&
          !ev &&
          lanes.map((it) => {
            const i = p.receivers.findIndex((x) => x.id === it.id),
              rx = p.receivers[i],
              s = span(rx);
            const ear =
              p.ear && p.ear.rx === rx.id && p.ear.mhz >= s[0] && p.ear.mhz <= s[1] ? p.ear : null;
            return (
              <Lane
                key={rx.id}
                id={rx.id}
                colour={p.colours[rx.id]}
                span={s}
                centre={(s[0] + s[1]) / 2}
                top={it.top}
                h={it.h}
                w={LW}
                lvl={D.lvl}
                tks={D.tks}
                job={p.jobs[rx.id]}
                phase={p.phases[rx.id] || "still"}
                names={p.names(rx, s[0], s[1])}
                looking={p.looking[rx.id] ?? null}
                quiet={(s) => p.quiet(rx, s)}
                onRows={p.onRows}
                onPan={onLanePan}
                onForget={p.onForget}
                tip={p.tip}
                onHear={p.onHear}
                hearsNothing={p.hearsNothing.has(rx.id)}
                covering={rx.covering ? coveringSentence(rx.covering) : null}
                lent={p.lent?.[rx.id] ?? null}
                news={p.news?.[rx.id] ?? null}
                walk={p.walks?.[rx.id] ?? null}
                ear={p.sweeps?.[rx.id] ? null : ear}
                sweep={p.sweeps?.[rx.id] ?? null}
                onMenu={
                  p.onMenu &&
                  ((at) =>
                    p.onMenu!(
                      rx.id,
                      document.querySelector<HTMLElement>(
                        `.rd-brk[data-rx="${CSS.escape(rx.id)}"]`,
                      ),
                      at,
                    ))
                }
                onRemove={p.onRemove && (() => p.onRemove!(rx.id))}
                onUseAgain={p.onUseAgain && (() => p.onUseAgain!(rx.id))}
              />
            );
          })}
        {!ev && (
          <svg className="rd-funnels" aria-hidden="true" width={W} height={H}>
            <defs>
              {lanes.map((it) => {
                const c = p.colours[it.id];
                return (
                  <linearGradient key={it.id} id={`rd-fg-${it.id}`} x1="0" x2="1" y1="0" y2="0">
                    <stop offset="0" style={{ stopColor: c, stopOpacity: 0.07 }} />
                    <stop offset="0.75" style={{ stopColor: c, stopOpacity: 0.22 }} />
                    <stop offset="1" style={{ stopColor: c, stopOpacity: 0.5 }} />
                  </linearGradient>
                );
              })}
            </defs>
            {lanes.map((it) => {
              const c = p.colours[it.id],
                w = shown(it),
                b1 = w.top,
                b2 = w.top + w.height;
              return (
                <g key={it.id}>
                  <path
                    d={funnelPath(LW, xr, it.top, it.top + it.h, b1, b2)}
                    fill={`url(#rd-fg-${it.id})`}
                  />
                  <path
                    d={funnelEdge(LW, xr, it.top, b1)}
                    style={{ fill: "none", stroke: c, strokeOpacity: 0.55 }}
                  />
                  <path
                    d={funnelEdge(LW, xr, it.top + it.h, b2)}
                    style={{ fill: "none", stroke: c, strokeOpacity: 0.55 }}
                  />
                </g>
              );
            })}
          </svg>
        )}
        <div
          className={`rd-ruler${!idle && p.sweep?.length ? " looking" : ""}`}
          style={{ left: xr }}
          role="group"
          aria-label={
            idle
              ? `The scale, ${LO} to ${HI} MHz, with the bands`
              : `The scale, ${scaleWords}, with the bands${ev ? "" : " and the receivers' windows"}`
          }
          onClick={pickRuler}
          onPointerMove={(e) => {
            panMove(e);
            hoverRuler(e);
          }}
          onPointerDown={panDown}
          onPointerUp={panUp}
          onPointerCancel={panUp}
        >
          {/* the scale itself; zoomed in, cut off where the view ends */}
          <div
            className="rd-strip"
            style={
              zoomed ? { clipPath: `inset(${top - 1}px -40px ${D.pb - 1}px -40px)` } : undefined
            }
          >
            {H > 0 && lt && (
              // the reach light: whose it is in its colour, each band full, half or dark, soft at its edges
              <span className="rd-rl" style={litStyle(lt.colour, p.colours)}>
                <span className="rd-rl-bed" style={{ top: r.y(HI), height: r.y(LO) - r.y(HI) }} />
                {lt.rows && lightSegs(lt.rows, "rd-rl-s", lt.ids)}
              </span>
            )}
            {H > 0 &&
              lt?.others.map((o, k) => (
                <span
                  key={o.ids.join("")}
                  className="rd-rl rd-rl-o"
                  style={{ ...litStyle(o.colour, p.colours), "--k": k } as React.CSSProperties}
                >
                  {lightSegs(o.rows, "rd-rl-m", o.ids)}
                </span>
              ))}
            <span className="rd-axis" />
            {H > 0 &&
              rulerTicks(r, ENDS).map((t) => (
                <span
                  key={t.mhz}
                  className={`rd-tick${t.label ? " major" : ""}`}
                  style={{ top: t.y }}
                >
                  <i />
                  {t.label && <b>{t.label}</b>}
                </span>
              ))}
            {H > 0 &&
              shownBands.map((b) => {
                const t = r.y(b.stop_mhz),
                  h = Math.max(2, r.y(b.start_mhz) - t);
                return (
                  <span
                    key={b.id}
                    className={`rd-bar${nested(b) ? " l1" : ""}${dim(b) ? " dim" : ""}${p.counts[b.id] ? " heard" : ""}${selBand === b.id ? " sel" : ""}`}
                    style={{ top: t - (h <= 2 ? 1 : 0), height: h }}
                  />
                );
              })}
            {H > 0 &&
              !idle &&
              p.sweep?.map((s) => {
                if (s.hi < LO || s.lo > HI) return null;
                const t = r.y(Math.min(s.hi, HI)),
                  h = Math.max(3, r.y(Math.max(s.lo, LO)) - t);
                return (
                  <span
                    key={`sw-${s.lo}-${s.hi}`}
                    className={`rd-sweep ${s.state}`}
                    style={{ top: t, height: h }}
                    aria-hidden="true"
                  />
                );
              })}
            {/* top to bottom, so the keys go through them in order */}
            {[...dots]
              .sort((a, b) => a.y - b.y)
              .map((d) => {
                const m = d.top,
                  l = p.looks[m.id],
                  one = d.ids.length === 1,
                  band = m.band && allBands.find((b) => b.id === m.band);
                const name = m.name || kindTitle(m.kind).toLowerCase();
                // its click hears it (the most telling of a crowd: the one drawn), and shows it
                const tip = one
                  ? `${name}, ${fmtMhz(m.mhz, band ? band.mode : null)} MHz · ${markState(l)} · click to hear`
                  : `${d.ids.length} marks here${band ? `, ${bandLabel(band)}` : ""} · click to hear ${name}`;
                const to: Sel =
                  one || !band ? { t: "mark", id: m.id, mhz: m.mhz } : { t: "band", id: band.id };
                // its menu, on what its click shows: the mark in Selected, or the band its marks crowd
                const ctx = ctxOn(
                  () =>
                    to.t === "mark"
                      ? markCtx(
                          `m${m.id}`,
                          `${m.name || kindTitle(m.kind)}, ${fmtMhz(m.mhz, band ? band.mode : null)} MHz`,
                        )
                      : bandCtx(to.id, bandLabel(band as Band)),
                  () => p.onSel(to),
                );
                return (
                  <span
                    key={d.ids.join(" ")}
                    className={`rd-mk d-${l.dot}${l.isNew ? " new" : ""}${selMark != null && d.ids.includes(selMark) ? " sel" : ""}`}
                    title={tip}
                    role="button"
                    tabIndex={0}
                    aria-label={tip}
                    style={{ top: d.y, opacity: l.fade < 1 ? l.fade : undefined }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        if (p.onHearMark) p.onHearMark(m.id);
                        else p.onSel(to);
                      } else ctx.onKeyDown?.(e);
                    }}
                    onClick={() => (p.onHearMark ? p.onHearMark(m.id) : p.onSel(to))}
                    onContextMenu={ctx.onContextMenu}
                  />
                );
              })}
            {/* an arrow only: its frequency is in the listening bar and on its lane, never over the scale's own labels */}
            {H > 0 && !idle && p.ear && (
              <span
                className="rd-ear"
                aria-hidden="true"
                title={`What you hear: ${p.ear.words} MHz`}
                style={{ top: r.y(p.ear.mhz) }}
              />
            )}
          </div>
          {H > 0 && lt && (
            <span
              className="rd-rl-who"
              aria-hidden="true"
              style={{ ...litStyle(lt.colour, p.colours), top: top - 17 }}
            >
              {lightLabel(lt.ids)}
            </span>
          )}
          {H > 0 &&
            !ev &&
            tabs.map(({ rx, it, w, x }) => {
              if (!it || !w) return null;
              const c = p.colours[rx.id],
                job = p.jobs[rx.id],
                s = span(rx),
                live = p.phases[rx.id] === "drag",
                off = w.off,
                sw = p.sweeps?.[rx.id];
              const gone = job?.trouble?.kind === "unplugged" || job?.aside ? " gone" : "";
              const reach = centreRanges(widthOf(rx.span_mhz), rx.tunes_mhz);
              const where = off
                ? `, ${off === "up" ? "above" : "below"} the part of the scale in view`
                : "";
              // pinned: a pin by its window, and why it resists a move, said as its handle takes the keys
              const pin = job?.movable && !sw && !gone ? pinWords(p.pins?.[rx.id] ?? []) : null;
              const tip = off
                ? `Receiver ${rxName(rx.id)}: ${fmtRange(s[0], s[1])} MHz, ${off === "up" ? "above" : "below"} the part of the scale in view. Click to bring it into view.`
                : sw
                  ? `Receiver ${rxName(rx.id)} is ${sw.phase === "done" ? "done with" : "sweeping"} ${fmtRange(sw.lo, sw.hi)} MHz for the look around.`
                  : p.ear?.lent && p.ear.rx === rx.id
                    ? `Receiver ${rxName(rx.id)}: lent to what you hear. Keep receiver ${rxName(rx.id)} here, in Now playing, to move it from there.`
                    : job?.movable
                      ? `Receiver ${rxName(rx.id)}: ${fmtRange(s[0], s[1])} MHz. Drag to move.${p.lent?.[rx.id] ? " Looking here for now." : ""}${pin ? ` ${pin}` : ""}`
                      : `Receiver ${rxName(rx.id)} is ${job?.words}.`;
              // a receiver that can't be moved says why as its handle takes the keys
              const why = job?.movable
                ? pin
                : job?.aside
                  ? `${job.aside.sentence} It can't be moved until you use it again.`
                  : job?.trouble
                    ? `${job.trouble.sentence} It can't be moved until it's back.`
                    : `It can't be moved while it is ${job?.words}.`;
              return [
                <span
                  key={`t-${rx.id}`}
                  className={`rd-tab${job?.movable ? "" : " fixed"}${live ? " live" : ""}${off ? ` off ${off}` : ""}${sw ? ` sweeping${sw.phase === "done" ? " done" : ""}` : ""}${gone}`}
                  aria-hidden="true"
                  title={tip}
                  style={
                    {
                      "--c": c,
                      "--x": x,
                      top: off === "up" ? w.mid + 9 : off === "down" ? w.mid - 9 : w.mid,
                    } as React.CSSProperties
                  }
                  onPointerDown={grab(rx, !!off)}
                  onPointerMove={slide(rx)}
                  onPointerUp={drop(rx)}
                  onPointerCancel={lost(rx)}
                >
                  <b>{rxName(rx.id)}</b>
                  {off && (
                    <Icon
                      name={off === "up" ? "arrowUp" : "arrowDown"}
                      size={10}
                      aria-hidden="true"
                    />
                  )}
                  {live && (
                    <span className="rd-tab-f">
                      {(p.centres[rx.id] ?? rx.center_mhz).toFixed(2)}
                    </span>
                  )}
                </span>,
                <span
                  key={`w-${rx.id}`}
                  className={`rd-brk${job?.movable ? "" : " fixed"}${off ? ` off ${off}` : ""}${sw ? ` sweeping${sw.phase === "done" ? " done" : ""}` : ""}${gone}`}
                  role="slider"
                  tabIndex={0}
                  data-rx={rx.id}
                  style={
                    {
                      "--c": c,
                      top: w.top,
                      height: off ? undefined : w.height,
                    } as React.CSSProperties
                  }
                  aria-label={`Receiver ${rxName(rx.id)}'s window on the scale`}
                  aria-orientation="vertical"
                  aria-valuemin={reach[0]?.[0]}
                  aria-valuemax={reach[reach.length - 1]?.[1]}
                  aria-valuenow={p.centres[rx.id] ?? rx.center_mhz}
                  aria-valuetext={
                    sw
                      ? `${fmtRange(sw.lo, sw.hi)} MHz, ${sw.phase === "done" ? "swept" : "sweeping"} for the look around${where}`
                      : `${fmtRange(s[0], s[1])} MHz, ${job?.words}${where}`
                  }
                  aria-readonly={!job?.movable || undefined}
                  title={tip}
                  aria-describedby={why ? `rd-fix-${rx.id}` : undefined}
                  onPointerDown={grab(rx, !!off)}
                  onPointerMove={slide(rx)}
                  onPointerUp={drop(rx)}
                  onPointerCancel={lost(rx)}
                  onKeyDown={keys(rx)}
                />,
                why && (
                  <span
                    key={`y-${rx.id}`}
                    id={`rd-fix-${rx.id}`}
                    className="rd-why"
                    style={{ top: w.mid }}
                  >
                    {why}
                  </span>
                ),
                pin && !off && (
                  <span
                    key={`p-${rx.id}`}
                    className="rd-pin"
                    style={{ "--c": c, top: w.mid } as React.CSSProperties}
                    aria-hidden="true"
                  >
                    <Icon name="pin" size={11} />
                  </span>
                ),
              ];
            })}
        </div>
        <svg className="rd-leaders" aria-hidden="true" height={H}>
          {labs.map((L, i) => {
            const y0 = L.ideal,
              y1 = (labTops[i] ?? 0) + (tight ? 9 : 11);
            return (
              <path
                key={L.b.id}
                className={selBand === L.b.id ? "sel" : undefined}
                d={`M2 ${y0.toFixed(1)} C14 ${y0.toFixed(1)} 14 ${y1.toFixed(1)} 26 ${y1.toFixed(1)}`}
              />
            );
          })}
        </svg>
        <div
          className={`rd-blabels${tight ? " tight" : ""}`}
          role="list"
          aria-label={
            idle
              ? IDLE_DIAL
              : zoomed
                ? `Bands from ${Math.round(vlo)} to ${Math.round(vhi)} MHz`
                : "Bands"
          }
          onPointerDown={panDown}
          onPointerMove={panMove}
          onPointerUp={panUp}
          onPointerCancel={panUp}
        >
          {ends && !idle && topEnd && (
            <span className="rd-end top" style={{ top: r.y(HI) }}>
              {topNote(HI)}
            </span>
          )}
          {ends && !idle && botEnd && (
            <span className="rd-end bot" style={{ top: r.y(LO) + 4 }}>
              {bottomNote(LO)}
            </span>
          )}
          {labs.map((L, i) => {
            // shortwave as one: its metre bands, closer in
            if (L.group)
              return (
                <div
                  key={L.b.id}
                  role="listitem"
                  className="rd-blab-li"
                  style={{ top: labTops[i] }}
                >
                  <button
                    type="button"
                    className="rd-blab rd-blab-group"
                    onClick={() => setTold(viewOver(ENDS, L.b.start_mhz, L.b.stop_mhz))}
                    title={`Shortwave, ${bandRange(L.b)}. Click to come closer to its bands.`}
                  >
                    <span className="n">
                      <span className="nt">Shortwave</span>
                    </span>
                  </button>
                </div>
              );
            const b = L.b,
              n = p.counts[b.id] || 0,
              k = p.kept[b.id] || 0,
              here = p.receivers.filter((rx) => homeOf(rx) === b.id);
            // greyed: the band's name, chosen to say what it is (again, to close it)
            if (idle) {
              const on = selBand === b.id;
              return (
                <div key={b.id} role="listitem" className="rd-blab-li" style={{ top: labTops[i] }}>
                  <button
                    type="button"
                    className={`rd-blab${on ? " sel" : ""}`}
                    aria-pressed={on}
                    aria-controls={on ? "rd-guide" : undefined}
                    onClick={() => p.onSel(on ? null : { t: "band", id: b.id })}
                    title={`${bandLabel(b)}, ${bandRange(b)}. ${on ? "Click to close it." : "Click to see what it is."}`}
                  >
                    <span className="n">
                      <span className="nt">{bandLabel(b)}</span>
                    </span>
                    {L.full && <span className="r">{bandRange(b, false)}</span>}
                  </button>
                </div>
              );
            }
            const meta = [
              n ? `${n} ${foundWord(b.privacy, S.kindRules)}` : "",
              k ? `${k} ${k === 1 ? "is your station" : "are your stations"}` : "",
            ]
              .filter(Boolean)
              .join(" · ");
            // fading with the light: as lit as the server rates the band, bright where something was heard
            const lv = nameLevel(lt, b.id, n > 0, selBand === b.id),
              why = lt && !n ? reachSays(lt.ids, lt.rows, b.id) : null;
            return (
              <div key={b.id} role="listitem" className="rd-blab-li" style={{ top: labTops[i] }}>
                <button
                  type="button"
                  className={`rd-blab${selBand === b.id ? " sel" : ""}${lv < 0.35 ? " far" : ""}`}
                  style={{ "--lv": lv.toFixed(2) } as React.CSSProperties}
                  aria-pressed={selBand === b.id}
                  onClick={() => p.onSel({ t: "band", id: b.id })}
                  {...ctxOn(
                    () => bandCtx(b.id, bandLabel(b)),
                    () => p.onSel({ t: "band", id: b.id }),
                  )}
                  title={`${bandLabel(b)}, ${bandRange(b)}${n ? `: ${n} ${n === 1 ? "signal" : "signals"} ${foundWord(b.privacy, S.kindRules)} here` : ""}. ${why ? `${why} ` : ""}Click to see it.`}
                >
                  <span className="n">
                    <span className="nt">{bandLabel(b)}</span>
                    {n > 0 && (
                      <span
                        className="hc"
                        aria-label={`${n} ${foundWord(b.privacy, S.kindRules)} here`}
                      >
                        {n}
                      </span>
                    )}
                    {here.map((rx) => (
                      <span
                        key={rx.id}
                        className="rd-rxc"
                        style={{ "--c": p.colours[rx.id] } as React.CSSProperties}
                        aria-label={`Receiver ${rxName(rx.id)} is here`}
                      >
                        {rxName(rx.id)}
                      </span>
                    ))}
                  </span>
                  {L.full && (
                    <span className="r">
                      <span className="rg">{bandRange(b, false)}</span>
                      {meta && (
                        <>
                          {" "}
                          <em>· {meta}</em>
                        </>
                      )}
                    </span>
                  )}
                </button>
              </div>
            );
          })}
        </div>
        {!idle && !ev && dots.length > 0 && (
          <p className="rd-mk-key" aria-hidden="true" style={{ right: lab, maxWidth: xr + D.rul }}>
            <span>
              <i className="rd-mk" />
              on the air
            </span>
            <span>
              <i className="rd-mk d-ring" />
              seen before
            </span>
            <span>
              <i className="rd-mk d-faint" />
              gone
            </span>
          </p>
        )}
        {!idle && !ev && p.findSound && (
          // the find sound's own toggle, by the scale: on while this screen is in front
          <button
            type="button"
            className={`rd-fsnd${p.findSound.on ? "" : " off"}`}
            aria-pressed={p.findSound.on}
            onClick={p.findSound.toggle}
            aria-label="Sound for finds"
            title={p.findSound.on ? "Sound for finds: on" : "Sound for finds: off"}
            style={{ right: lab }}
          >
            <Icon name={p.findSound.on ? "speaker" : "mute"} size={13} aria-hidden="true" />
          </button>
        )}
        {!idle && (
          <p className="sr-only" aria-live="polite">
            {said && <span key={said.n}>{said.text}</span>}
          </p>
        )}
      </div>
    </section>
  );
}
