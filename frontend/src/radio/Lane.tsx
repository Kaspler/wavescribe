// One receiver's lane: its waterfall (newest at the ruler, older drifting left), drawn from what
// the receiver's history (history.ts) holds for the frequencies the lane shows, so a move, a look
// or a walk never clears it; its level now, its own scale, the names of what is in its window with the detector's marks on them, and its
// centre mark. Pointing at it says where the pointer is (a line across, and the frequency there or
// the mark's name and what a click does); a click hears that place, or the mark it is on or next
// to. Dragging it, or the wheel over it, scrolls the scale (the receiver moves by its handle); the
// picture says "settling…" while its receiver moves and "looking…" while the detector learns the
// window it came to rest on.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fallRgb, type Rgb, fallStops } from "../lib/fall";
import { type FallState, waterfallSource } from "./data";
import type { LaneName } from "./laneNames";
import { type Span, laneMhz, laneTicks, laneY, placeLabels, timeMap } from "./scale";
import { blitPlan, clock, historyOf, type Kept, pruneAll, sweptKey } from "./history";
import {
  drawPlan,
  MAX_ROWS,
  makeLut,
  paintColumn,
  paintRing,
  parseColour,
  RING_CHUNK,
  type Row,
  rowFromSweep,
  traceOf,
} from "./waterfall";
import type { LaneClose } from "./closeup";
import { FineLayer } from "./Fine";
import { fmtRange, hearsNothingSentence, type Job, rxName } from "./words";
import { Icon } from "../components/Icon";
import { Lamp } from "../components/ui";
import type { WalkFind } from "./look";
import { type LaneSweep, namingStrip, spectrumPath, sweepNote, sweepWords } from "./sweep";

/** Where the waterfall sits, so the lane's scale and the picture agree while the receiver moves. */
type Phase = "still" | "drag" | "settle";

/** A look's line under its lane (loan.ts lookLine) and its two ways out. */
export interface LaneLent {
  words: string;
  onKeep: () => void;
  onBack: () => void;
}

export interface LaneProps {
  id: string;
  /** Its colour, as a CSS value. */
  colour: string;
  span: Span;
  centre: number;
  top: number;
  h: number;
  w: number;
  lvl: number;
  tks: number;
  job: Job;
  phase: Phase;
  names: LaneName[];
  /** Whether the detector is learning its window ("looking") or can't look now ("paused"). */
  looking: "looking" | "paused" | null;
  /** A sentence for a lane with nothing to show, by why. */
  quiet: (s: FallState) => { title: string; text?: string } | null;
  onRows: (id: string, centre: number) => void;
  /** Dragging the picture: the scale scrolls by `dy` px from where the press began. */
  onPan?: (dy: number, done: boolean) => void;
  /** What the pointer's label says at `mhz` (on name `n`, if it is on or next to one): the
   * frequency, or the mark and what a click there does, in a few words. */
  tip: (id: string, mhz: number, n: LaneName | null) => string;
  /** A click: hear `mhz` (name `n`, if it was on or next to one). Never silent: what can't play
   * says why in the listening bar. */
  onHear: (id: string, mhz: number, n: LaneName | null) => void;
  /** Forget a ghost (its ×). */
  onForget: (markId: number) => void;
  /** It hears nothing in FM: one quiet line under the caption, with the way to its antenna. */
  hearsNothing?: boolean;
  /** Sent to cover for another receiver: what it says of that (coveringSentence), under the
   * caption beside what it writes. */
  covering?: string | null;
  /** Lent for a look (loan.ts): its line, with Keep it here and Send it back. */
  lent?: LaneLent | null;
  /** What its last sweep or look just found, for a few seconds (news.ts); told to a screen reader
   * by the screen, so shown only. */
  news?: { text: string; kind: string; n: number } | null;
  /** What you hear, where it lies in this lane: a line across and a label with its frequency, as
   * written ("94.1"). It only shows; Hear's own controls move it. */
  ear?: { mhz: number; words: string } | null;
  /** A look around holds it: the stretch it sweeps now (`span` is that stretch), named in the
   * caption, its spectrum once swept and its finds as they come, with one calm line (sweep.ts).
   * The waterfall shows all that the receiver's history holds in the stretch, scaled to fit; a
   * sweep takes in no lines, and once swept the stretch is kept as a row of its own; while it names
   * the FM stations it found, the part it listens to is marked in its place in the stretch, a new
   * part for each group of stations, its rows drawn there. */
  sweep?: LaneSweep | null;
  /** Walked by a look, window by window (look.ts walkingAt): which window of how many, and the
   * finds there, each drawn with how far it is identified. Its own picture is live meanwhile. */
  walk?: { n: number; of: number; finds: readonly WalkFind[] } | null;
  /** A secondary click on its name, top left: what the receiver can do (its menu), at the
   * pointer. Anywhere else in the lane, a secondary click is left as it is. */
  onMenu?: (at: { x: number; y: number }) => void;
  /** Not plugged in: its one action, Remove…, which opens My setup at it (nothing is removed
   * here). */
  onRemove?: () => void;
  /** Set aside for another program: Use it again (absent while that is under way). */
  onUseAgain?: () => void;
  /** A close-up open on it (closeup.ts): `span` is the part it shows, its fine rows drawn over
   * the coarse picture, its level drawn from the newest. */
  close?: LaneClose | null;
}

const dpr = () => Math.min(2, window.devicePixelRatio || 1);
/** A mark is hit from at least this far around its name (a target 24 px high at the least). */
const HIT_PX = 24;
/** A click on the picture this near a mark's frequency is a click on the mark. */
const SNAP_PX = 4;
/** How long a lane's size rests before its waterfall is painted again at the new height. */
const RESIZE_REST_MS = 200;
/** How often the picture is drawn again while no rows come, so time keeps moving in it. */
const TICK_MS = 500;
/** How old the newest line may be and still be drawn as the level now, in seconds. */
const LEVEL_S = 3;

/** The level now on canvas `c`, `H` px tall: the newest line `last` where it lies in the lane
 * (showing `span`), while it is recent (LEVEL_S). */
function drawTrace(
  c: HTMLCanvasElement,
  last: Row | null,
  { h: H, span }: { h: number; span: Span },
) {
  const s = dpr(),
    W = c.clientWidth;
  if (c.width !== Math.round(W * s) || c.height !== Math.round(H * s)) {
    c.width = Math.round(W * s);
    c.height = Math.round(H * s);
  }
  const g = c.getContext("2d");
  if (!g) return;
  g.setTransform(s, 0, 0, s, 0, 0);
  g.clearRect(0, 0, W, H);
  if (!last || Math.max(clock.now(), last.t) - last.t > LEVEL_S) return;
  const [lo, hi] = span,
    xs = traceOf(last, lo, hi, Math.round(H), W - 4);
  g.beginPath();
  g.moveTo(0, 0);
  xs.forEach((x, y) => g.lineTo(x ?? 0, y));
  g.lineTo(0, H);
  g.closePath();
  const ink = getComputedStyle(c).getPropertyValue("--band-ink").trim() || "#ebe8e1";
  g.fillStyle = ink;
  g.globalAlpha = 0.1;
  g.fill();
  g.globalAlpha = 0.85;
  g.strokeStyle = ink;
  g.lineWidth = 1;
  g.stroke();
  g.globalAlpha = 1;
}

/** What a screen reader hears of a lane after its name: set aside, not plugged in, the stretch a
 * look sweeps (`sw`, listening `at` a part of it), else what it shows and does. */
function laneWords(l: {
  aside: unknown;
  gone: boolean;
  sw: LaneSweep | null;
  at: Span | null;
  span: Span;
  words: string;
  viewing: unknown;
}): string {
  if (l.aside) return "set aside, Wavescribe isn't using it";
  if (l.gone) return "not plugged in";
  if (l.sw)
    return `${sweepWords(l.sw, fmtRange)}${l.at ? `, listening at ${fmtRange(l.at[0], l.at[1])} MHz` : ""}, for the look around`;
  const { span, words, viewing } = l;
  return `${fmtRange(span[0], span[1])} MHz, ${words}${viewing ? ", what it shows isn't kept" : ""}`;
}

export function Lane(p: LaneProps) {
  const wf = useRef<HTMLCanvasElement>(null);
  const lv = useRef<HTMLCanvasElement>(null);
  const hist = useRef(historyOf(p.id));
  const paint = useRef<{
    ring: HTMLCanvasElement;
    hd: number;
    bg: string;
    stops: Rgb[];
    lut: Uint8ClampedArray;
    rgb: [number, number, number];
  } | null>(null);
  // the part a look listens to while it names FM stations, where the rows are of that (lo, hi)
  const [nameAt, setNameAt] = useState<Span | null>(null);
  const [fall, setFall] = useState<FallState | null>(null);
  const wfW = Math.max(0, p.w - p.lvl - p.tks);
  const geo = useRef({ wfW, h: p.h, span: p.span });
  geo.current = { wfW, h: p.h, span: p.span };
  const cb = useRef(p);
  cb.current = p;

  // The ring: one column per row kept, painted once across the row's own frequencies; the visible
  // canvas is drawn from it, each row where its frequencies lie in the lane. It is painted again
  // when the theme or the waterfall's colours (a setting) change. At a new height (the window
  // resized, a lane more or less) it is drawn stretched as it is, and painted again once the size
  // has rested: ten minutes of rows take a few dozen ms to paint.
  const resting = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(resting.current), []);
  const ensureRing = (force = false) => {
    const c = wf.current;
    if (!c) return null;
    const hd = Math.max(1, Math.round(geo.current.h * dpr()));
    const bg = getComputedStyle(c).getPropertyValue("--band").trim(),
      stops = fallStops();
    let r = paint.current;
    const fresh = !r || r.bg !== bg || r.stops !== stops || force;
    if (!fresh && r && r.hd !== hd) {
      clearTimeout(resting.current);
      resting.current = setTimeout(() => {
        if (ensureRing(true)) blit();
      }, RESIZE_REST_MS);
    }
    if (fresh) {
      const rgb = parseColour(bg) || [12, 12, 11];
      const ring = r?.ring || document.createElement("canvas");
      ring.width = MAX_ROWS;
      ring.height = hd;
      r = paint.current = { ring, hd, bg, stops, lut: makeLut((t) => fallRgb(t, stops)), rgb };
      // painted a chunk of columns at a time: a few images, not one per row kept
      const g = ring.getContext("2d")!,
        kept = hist.current.rows;
      for (let c0 = 0; c0 < MAX_ROWS; c0 += RING_CHUNK) {
        const w = Math.min(RING_CHUNK, MAX_ROWS - c0),
          img = new ImageData(w, hd);
        paintRing(kept, c0, w, hd, r.lut, rgb, img.data);
        g.putImageData(img, c0, 0);
      }
    }
    return r;
  };
  const paintRow = (row: Kept) => {
    const r = paint.current;
    if (!r) return;
    const img = new ImageData(1, r.hd);
    paintColumn(row, row.lo, row.hi, r.hd, r.lut, r.rgb, img.data);
    r.ring.getContext("2d")!.putImageData(img, row.k % MAX_ROWS, 0);
  };
  // Drawn on each answer, at a new size or span, and every TICK_MS meanwhile: now is the server's
  // time as the page reckons it, so what was seen drifts left while nothing new comes.
  const lastBlit = useRef(0);
  const blit = () => {
    const c = wf.current,
      r = ensureRing();
    if (!c || !r) return;
    lastBlit.current = performance.now();
    const { wfW: w, h, span } = geo.current,
      s = dpr(),
      cw = Math.max(1, Math.round(w * s)),
      hd = Math.max(1, Math.round(h * s));
    if (c.width !== cw || c.height !== hd) {
      c.width = cw;
      c.height = hd;
    }
    const g = c.getContext("2d")!;
    g.fillStyle = `rgb(${r.rgb.join(" ")})`;
    g.fillRect(0, 0, c.width, c.height);
    const hs = hist.current,
      now = Math.max(clock.now(), hs.newest);
    hs.prune(now);
    drawPlan(g, r.ring, blitPlan(hs.rows, timeMap(w), now, span, hd, s), r.hd);
  };
  // the level now: the newest line (a close-up's own, while one is open), while it is recent
  const fineLast = useRef<Row | null>(null);
  const trace = () =>
    lv.current && drawTrace(lv.current, fineLast.current ?? hist.current.latest, geo.current);

  // Rows arrive while the lane is on screen, a few at a time, each kept in the receiver's history
  // and painted into the ring; what was kept before shows at once. While the receiver is in
  // trouble, the lane asks for nothing: the server tries it again.
  const source = useRef<ReturnType<typeof waterfallSource> | null>(null);
  useEffect(() => {
    hist.current = historyOf(p.id);
    const src = (source.current = waterfallSource(
      p.id,
      (batch) => {
        const hs = hist.current,
          added: Kept[] = [];
        for (const row of batch) {
          const got = hs.push(row);
          if (got) added.push(got);
        }
        if (!added.length) return;
        const last = added[added.length - 1],
          centre = last.centre;
        clock.seen(last.t);
        if (ensureRing()) for (const row of added) paintRow(row);
        blit();
        trace();
        setNameAt((was) =>
          !last.naming
            ? null
            : was && was[0] === last.lo && was[1] === last.hi
              ? was
              : [last.lo, last.hi],
        );
        // a look's naming is no move of the receiver's own
        if (!last.naming) cb.current.onRows(cb.current.id, centre);
      },
      setFall,
    ));
    src.hold(!!cb.current.job.trouble || !!cb.current.job.aside);
    return () => {
      src.stop();
      source.current = null;
    };
  }, [p.id]);
  // naming over, the part it listened to is no longer marked; its rows stay where they were seen
  const looking = fall?.looking ?? null;
  useEffect(() => {
    if (looking !== "naming") setNameAt(null);
  }, [looking]);
  // a stretch a look or a scan swept: kept once, as a row over the time it took, from when this
  // lane saw it begin
  const sw = p.sweep ?? null,
    swAt = sw?.phase === "sweep" ? `${sw.lo}:${sw.hi}` : null,
    swSpec = sw?.spectrum ?? null;
  const sweptFrom = useRef<{ at: string; t: number } | null>(null);
  useEffect(() => {
    if (swAt && sweptFrom.current?.at !== swAt) sweptFrom.current = { at: swAt, t: clock.now() };
  }, [swAt]);
  useEffect(() => {
    if (!sw || !swSpec) return;
    const from = sweptFrom.current?.at === `${sw.lo}:${sw.hi}` ? sweptFrom.current.t : null;
    const got = hist.current.sweep(rowFromSweep(swSpec, 0), sweptKey(swSpec), from, clock.now());
    if (!got) return;
    if (ensureRing()) paintRow(got);
    blit();
  }, [swSpec]);
  // in trouble, or set aside for another program (Wavescribe doesn't open it), it asks for no rows
  const held = !!p.job.trouble || !!p.job.aside;
  useEffect(() => {
    source.current?.hold(held);
  }, [held]);

  // A new size, a new span (the receiver moving, a look's stretch), or a new theme, draws again
  // from the rows kept: a window the receiver comes to shows at once what was seen there.
  const [lo, hi] = p.span;
  useLayoutEffect(() => {
    if (!paint.current && !hist.current.rows.length) return;
    blit();
    trace();
  }, [wfW, p.h, lo, hi]);
  // time keeps moving while nothing comes; an answer just drawn is left as it is
  useEffect(() => {
    const t = setInterval(() => {
      if (document.hidden || performance.now() - lastBlit.current < TICK_MS - 50) return;
      pruneAll(clock.now());
      if (!paint.current) return;
      blit();
      trace();
    }, TICK_MS);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    const m = matchMedia("(prefers-color-scheme: dark)");
    const again = () =>
      requestAnimationFrame(() => {
        if (paint.current || hist.current.rows.length) {
          blit();
          trace();
        }
      });
    m.addEventListener("change", again);
    const mo = new MutationObserver(again);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      m.removeEventListener("change", again);
      mo.disconnect();
    };
  }, []);

  const host = useRef<HTMLDivElement>(null);
  // its name, top left: a secondary click there opens the receiver's menu (the overlay it sits in
  // lets every click through, so the point is checked against where the name is drawn)
  const capEl = useRef<HTMLSpanElement>(null);
  const menuAt = (e: React.MouseEvent) => {
    const r = capEl.current?.getBoundingClientRect();
    if (
      !p.onMenu ||
      !r ||
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      return;
    e.preventDefault();
    p.onMenu({ x: e.clientX, y: e.clientY });
  };
  // the pointer's line across the lane and its label: drawn straight onto the page as the pointer
  // moves, so the lane isn't drawn again for it
  const ptLine = useRef<HTMLSpanElement>(null),
    ptLab = useRef<HTMLSpanElement>(null);
  const pointer = (at: { x: number; y: number; text: string; mark: boolean } | null) => {
    const l = ptLine.current,
      t = ptLab.current,
      el = host.current;
    if (!l || !t || !el) return;
    el.classList.toggle("on-mark", !!at?.mark);
    l.hidden = t.hidden = !at;
    if (!at) return;
    l.style.top = `${at.y}px`;
    t.textContent = at.text;
    // beside the pointer, above the line; turned to the left near the right edge
    const w = t.offsetWidth,
      x = at.x + 14 + w > wfW ? Math.max(4, at.x - 14 - w) : at.x + 14;
    t.style.left = `${x}px`;
    t.style.top = `${Math.max(2, at.y - 24)}px`;
  };

  // A press that moves more than a few pixels drags: the scale scrolls by it. Else it is a click.
  const drag = useRef<{ y0: number; pid: number; moved: boolean } | null>(null);
  const down = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { y0: e.clientY, pid: e.pointerId, moved: false };
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.pid !== e.pointerId) return;
    const dy = e.clientY - d.y0;
    if (!d.moved && Math.abs(dy) <= 4) return;
    if (!d.moved) {
      host.current?.classList.add("dragging");
      pointer(null);
    }
    d.moved = true;
    p.onPan?.(dy, false);
  };
  const up = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.pid !== e.pointerId) return;
    drag.current = null;
    host.current?.classList.remove("dragging");
    if (d.moved) return p.onPan?.(e.clientY - d.y0, true);
    // a click is for hearing: the mark it is on or next to, else that point
    const { n, mhz } = pointAt(e);
    p.onHear(p.id, mhz, n);
  };
  const cancel = (e: React.PointerEvent) => {
    if (drag.current?.pid !== e.pointerId) return;
    const moved = drag.current.moved;
    drag.current = null;
    host.current?.classList.remove("dragging");
    if (moved) p.onPan?.(0, true);
  };

  const ticks = p.close?.ticksIn(p.h, p.ear?.mhz ?? null) ?? laneTicks(lo, hi, p.h);
  // names in the order given (what matters most first), none crowding one already placed, and
  // none up beside the caption: under its line where over it would reach there
  // swept by a look: its finds there in place of the names (New first), of every kind
  const fresh = new Set(sw?.finds.filter((f) => f.isNew).map((f) => f.key)),
    seen = new Set(sw?.finds.filter((f) => f.seenOnly).map((f) => f.key));
  const names: LaneName[] = sw
    ? sw.finds.map((f) => ({
        key: f.key,
        mhz: f.mhz,
        label: f.label,
        kept: false,
        dim: f.seenOnly || /^\d/.test(f.label),
        sel: false,
        mark: null,
      }))
    : p.names;
  const ys = names.map((n) => laneY(n.mhz, lo, hi, p.h));
  const shown = placeLabels(ys, p.h).map((o) => ({ ...o, n: names[o.i], y: ys[o.i] }));
  const spec = sw?.spectrum ? spectrumPath(sw.spectrum, lo, hi, wfW, p.h) : null;
  // naming the FM stations it found: the part it listens to, marked in its place in the stretch
  // (its rows are drawn there, as every row is, at its own frequencies)
  const nm = namingStrip(sw, nameAt, lo, hi, p.h);
  // in trouble, the lane says so instead of a picture; else, while it moves, "settling…" says enough
  const t = p.job.trouble,
    aside = !t ? (p.job.aside ?? null) : null;
  // not plugged in: dimmed, named so, nothing tuned, looked at or heard in it until it's back;
  // set aside for another program, the same, calmly, with Use it again
  const gone = t?.kind === "unplugged" || !!aside;
  const q = t
    ? { title: t.sentence, text: t.next }
    : aside
      ? { title: aside.line, text: aside.next }
      : sw || fall === null
        ? null
        : p.quiet({ ...fall, idle: fall.idle && p.phase === "still" });
  const cap =
    !t && (p.job.writing.length || p.job.showing.length)
      ? [
          p.job.writing.length ? `writing ${p.job.writing.join(", ")}` : "",
          p.job.showing.length ? `showing ${p.job.showing.join(", ")} live` : "",
          p.job.hearing ?? "",
        ]
          .filter(Boolean)
          .join(" · ")
      : p.job.words;
  // "looking…" once the window is at rest; while it moves, "settling…" says enough
  const look = p.phase === "still" && !q ? p.looking : null,
    viewing = !t && p.job.free && fall?.viewing;
  // what is under the pointer: a mark, hit on its name or within HIT_PX of it (a target at least
  // 24 px high), or a mark a few px from the point (SNAP_PX); else the frequency at that height
  function pointAt(e: { clientX: number; clientY: number }) {
    const r = host.current!.getBoundingClientRect(),
      y = e.clientY - r.top;
    let n: LaneName | null = null,
      best = Infinity;
    if (!q) {
      for (const el of host.current!.querySelectorAll<HTMLElement>(".rd-tname[data-k]")) {
        const b = el.getBoundingClientRect(),
          o = shown.find((s) => s.n.key === el.dataset.k);
        if (!o) continue;
        const padY = Math.max(0, (HIT_PX - b.height) / 2) + 2,
          padX = 6;
        const inside =
          e.clientX >= b.left - padX &&
          e.clientX <= b.right + padX &&
          e.clientY >= b.top - padY &&
          e.clientY <= b.bottom + padY;
        const d = Math.abs(o.y - y);
        if ((inside || d <= SNAP_PX) && d < best) {
          n = o.n;
          best = d;
        }
      }
      // a mark too crowded to be named here, a few px away
      if (!n)
        names.forEach((x, i) => {
          const d = Math.abs(ys[i] - y);
          if (d <= SNAP_PX && d < best) {
            n = x;
            best = d;
          }
        });
    }
    const free = laneMhz(y, lo, hi, p.h),
      at = n ? n.mhz : (p.close?.snap(free) ?? free); // a close-up snaps to the step
    return { n, mhz: at, y: n || p.close ? laneY(at, lo, hi, p.h) : y, x: e.clientX - r.left };
  }
  const hover = (e: React.PointerEvent) => {
    if (drag.current) return;
    const at = pointAt(e);
    pointer({ x: at.x, y: at.y, text: p.tip(p.id, at.mhz, at.n), mark: !!at.n });
  };
  return (
    <div
      ref={host}
      className={`rd-lane${p.phase !== "still" ? " moving" : ""}${p.job.movable ? "" : " fixed"}${t ? " in-trouble" : ""}${aside ? " in-trouble is-aside" : ""}${gone ? " gone" : ""}${sw && !t ? " sweeping" : ""}${p.close ? " closeup" : ""}`}
      style={{ "--c": p.colour, top: p.top, height: p.h, width: p.w } as React.CSSProperties}
      role="group"
      onContextMenu={menuAt}
      aria-label={`Receiver ${rxName(p.id)}'s lane: ${laneWords({ aside, gone, sw: t ? null : sw, at: nm ? nameAt : null, span: [lo, hi], words: p.job.words, viewing })}`}
    >
      <div
        className="rd-wf"
        onPointerDown={down}
        onPointerMove={(e) => {
          move(e);
          hover(e);
        }}
        onPointerUp={up}
        onPointerCancel={cancel}
        onPointerLeave={() => pointer(null)}
      >
        <canvas ref={wf} aria-hidden="true" />
        {p.close && (
          <FineLayer
            close={p.close}
            w={wfW}
            h={p.h}
            onRow={(r) => {
              fineLast.current = r;
              trace();
            }}
          />
        )}
        <div className="rd-desat" aria-hidden="true" />
        {nm && !t && (
          <span className="rd-naming" aria-hidden="true" style={{ top: nm.top, height: nm.h }} />
        )}
        {spec && !t && (
          <svg className="rd-spec" aria-hidden="true" width={wfW} height={p.h}>
            <path className="f" d={spec.fill} />
            <path className="l" d={spec.line} />
          </svg>
        )}
      </div>
      <div
        className="rd-lvl"
        onPointerDown={down}
        onPointerMove={(e) => {
          move(e);
          hover(e);
        }}
        onPointerUp={up}
        onPointerCancel={cancel}
        onPointerLeave={() => pointer(null)}
      >
        <canvas ref={lv} aria-hidden="true" />
      </div>
      <div
        className="rd-tks"
        aria-hidden="true"
        onPointerDown={down}
        onPointerMove={(e) => {
          move(e);
          hover(e);
        }}
        onPointerUp={up}
        onPointerCancel={cancel}
        onPointerLeave={() => pointer(null)}
      >
        {ticks.map((t) => (
          <span key={t.mhz} className={t.on ? "on" : undefined} style={{ top: t.y }}>
            <i />
            {t.label}
          </span>
        ))}
      </div>
      <div className="rd-ov" aria-hidden="true">
        <span ref={capEl} className="rd-cap">
          <span className="rd-rxc">{rxName(p.id)}</span>
          {aside ? (
            <span className="rd-cap-w">Receiver {rxName(p.id)} · set aside</span>
          ) : gone ? (
            <span className="rd-cap-w">Receiver {rxName(p.id)} · not plugged in</span>
          ) : sw && !t ? (
            <span className="rd-cap-sw">{sweepWords(sw, fmtRange)}</span>
          ) : (
            <>
              <span className="num">{fmtRange(lo, hi)} MHz</span>
              <span className="rd-cap-w">· {cap}</span>
              {p.walk && !t && p.walk.of > 0 && (
                <span className="rd-cap-l">
                  · window {p.walk.n} of {p.walk.of}
                </span>
              )}
              {look === "looking" && <span className="rd-cap-l">· looking…</span>}
              {look === "paused" && (
                <span
                  className="rd-cap-w"
                  title="The detector can't look here just now. Nothing is called gone meanwhile."
                >
                  · looking paused
                </span>
              )}
            </>
          )}
        </span>
        {look === "looking" && !sw && <i className="rd-look" />}
        {p.walk &&
          !t &&
          p.walk.finds
            .filter((f) => f.mhz >= lo && f.mhz <= hi)
            .map((f) => (
              // how far each find there is identified, a dot a rung (where, shape, sound, what it is),
              // the next one pulsing while it waits on being listened to
              <span
                key={f.mhz}
                className={`rd-wk${f.waits === "probing" ? " wait" : ""}`}
                style={{ top: laneY(f.mhz, lo, hi, p.h), left: Math.max(0, wfW - 44) }}
              >
                {[1, 2, 3, 4].map((k) => (
                  <i
                    key={k}
                    className={k <= f.rung ? "on" : k === f.rung + 1 ? "next" : undefined}
                  />
                ))}
              </span>
            ))}
        {!q && !sw && <span className="rd-dcl" style={{ top: laneY(p.centre, lo, hi, p.h) }} />}
        {p.ear &&
          p.ear.mhz >= lo &&
          p.ear.mhz <= hi && [
            <span key="el" className="rd-ear-l" style={{ top: laneY(p.ear.mhz, lo, hi, p.h) }} />,
            // left of the picture, clear of the finds' names (on the right); near the top, just under
            // the caption
            <span
              key="ec"
              className="rd-ear-chip"
              style={{
                top: laneY(p.ear.mhz, lo, hi, p.h),
                transform: `translateY(${Math.max(3, 26 - laneY(p.ear.mhz, lo, hi, p.h))}px)`,
              }}
              title={`What you hear: ${p.ear.words} MHz`}
            >
              <Icon name="ear" size={13} aria-hidden="true" />
              <b>{p.ear.words}</b>
            </span>,
          ]}
        <span ref={ptLine} className="rd-pt" hidden />
        <span ref={ptLab} className="rd-pt-l" hidden />
        {q && !t && !aside && (
          <span className="rd-quiet">
            <b>{q.title}</b>
            {q.text}
          </span>
        )}
      </div>
      {!q && shown.length > 0 && (
        // the names: each one a stop for the keys, top to bottom, that Enter hears (a click on the
        // picture finds them by where they are: pointAt); the pointer's line shows where one is
        <div
          className="rd-ov rd-nm"
          role="group"
          aria-label={`Finds in Receiver ${rxName(p.id)}'s lane`}
        >
          {[...shown]
            .sort((a, b) => a.y - b.y)
            .map(({ n, y, top, below }) => {
              const l = n.mark?.look;
              const cls = `rd-tname${n.kept ? " kept" : ""}${n.dim ? " dim" : ""}${n.sel ? " sel" : ""}${below ? " below" : ""}${l ? ` mk s-${l.shape}${l.seenOnly ? " only" : ""}${l.isNew ? " new" : ""}` : ""}`;
              const tip = p.tip(p.id, n.mhz, n);
              return (
                <span
                  key={n.key}
                  data-k={n.key}
                  className={cls}
                  style={
                    {
                      top: below ? top : y - 2,
                      "--fade": l && l.fade < 1 ? l.fade : undefined,
                    } as React.CSSProperties
                  }
                  role="button"
                  tabIndex={0}
                  aria-label={tip}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      p.onHear(p.id, n.mhz, n);
                    }
                  }}
                  onFocus={() =>
                    pointer({
                      x: Math.max(4, wfW - 260),
                      y: laneY(n.mhz, lo, hi, p.h),
                      text: tip,
                      mark: true,
                    })
                  }
                  onBlur={() => pointer(null)}
                >
                  {(l?.isNew || fresh.has(n.key)) && (
                    <b className="rd-new" aria-hidden="true">
                      New
                    </b>
                  )}
                  <span className="tn-l" aria-hidden="true">
                    {n.label}
                  </span>
                  {l?.after && (
                    <span className="rd-after" aria-hidden="true">
                      {l.after}
                    </span>
                  )}
                  {seen.has(n.key) && (
                    <span className="rd-after" aria-hidden="true">
                      {" "}
                      · seen
                    </span>
                  )}
                  {l?.dismiss && (
                    // a mouse's shortcut: the keys have Forget it in Selected
                    <button
                      type="button"
                      className="rd-x"
                      tabIndex={-1}
                      aria-hidden="true"
                      title="Forget it: it shows again if it comes back on the air"
                      onClick={() => p.onForget(n.mark!.id)}
                    >
                      <Icon name="close" size={11} aria-hidden="true" />
                    </button>
                  )}
                </span>
              );
            })}
        </div>
      )}
      {sw && !t && (
        <div className="rd-notes">
          <p className="rd-note rd-sw-note">{sweepNote(sw, !!nm)}</p>
        </div>
      )}
      {!sw && (p.covering || ((p.hearsNothing || p.lent || p.news) && !t)) && (
        <div className="rd-notes">
          {p.news && !t && (
            <p key={p.news.n} className={`rd-note rd-said k-${p.news.kind}`} aria-hidden="true">
              {p.news.text}
            </p>
          )}
          {p.covering && <p className="rd-note rd-cov">{p.covering}</p>}
          {p.lent && !t && (
            <p className="rd-note rd-lent">
              {p.lent.words} ·{" "}
              <button
                type="button"
                className="rd-link"
                data-act="look-keep"
                onClick={p.lent.onKeep}
              >
                Keep it here
              </button>
              {" · "}
              <button
                type="button"
                className="rd-link"
                data-act="look-back"
                onClick={p.lent.onBack}
              >
                Send it back
              </button>
            </p>
          )}
          {p.hearsNothing && !t && (
            <p className="rd-note rd-hn">
              {hearsNothingSentence(p.id)}{" "}
              <a className="rd-hn-a" href="#/radio/setup">
                Choose its antenna
              </a>
            </p>
          )}
        </div>
      )}
      {aside && (
        <div className="rd-ov">
          <p className="rd-quiet">
            <b>{aside.line}</b>
            {aside.next}
            {p.onUseAgain && (
              <button
                type="button"
                className="btn btn-secondary btn-sm rd-gone-rm"
                onClick={p.onUseAgain}
                title={`Wavescribe opens Receiver ${rxName(p.id)} again, and its stations come back to it`}
              >
                Use it again
              </button>
            )}
          </p>
        </div>
      )}
      {t && (
        <div className="rd-ov">
          <p className="rd-quiet">
            <b>
              <Lamp state="trouble" onBand />
              {t.sentence}
            </b>
            {t.next}
            {gone && p.onRemove && (
              <button
                type="button"
                className="btn btn-secondary btn-sm rd-gone-rm"
                onClick={p.onRemove}
                aria-label={`Remove Receiver ${rxName(p.id)}…`}
                title={`Opens My setup at Receiver ${rxName(p.id)}, where removing it says what happens to its stations before anything is done`}
              >
                Remove…
              </button>
            )}
          </p>
        </div>
      )}
    </div>
  );
}
