// One receiver's lane: its waterfall (newest at the ruler, older drifting left), its level now,
// its own scale, the names of what is in its window with the detector's marks on them, and its
// centre mark. Dragging it, or the wheel over it, moves the receiver; the picture follows the
// pointer and says "settling…" until the receiver sends from its new place, and "looking…" while
// the detector learns the window it came to rest on.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fallRgb, type Rgb, fallStops } from "../lib/fall";
import { type FallState, waterfallSource } from "./data";
import type { LaneName } from "./marks";
import { type Span, laneMhz, laneTicks, laneY, placeLabels, timeMap } from "./scale";
import { blitPlan, drawPlan, MAX_ROWS, makeLut, paintColumn, paintRing, parseColour, RING_CHUNK, Rows, traceOf } from "./waterfall";
import { fmtMhz, fmtRange, hearsNothingSentence, type Job, rxName } from "./words";
import { SETUP_HASH } from "./none";
import { Icon } from "../components/Icon";
import { Lamp } from "../components/ui";
import { type LaneSweep, namingStrip, spectrumPath, sweepNote, sweepWords } from "./sweep";

/** Where the waterfall sits, so the lane's scale and the picture agree while the receiver moves. */
type Phase = "still" | "drag" | "settle";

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
  quiet: (s: FallState) => { title: string; text: string } | null;
  onRows: (id: string, centre: number) => void;
  onDrag: (id: string, dy: number, done: boolean, moved: boolean) => void;
  onWheel: (id: string, deltaY: number) => void;
  onPickName: (n: LaneName) => void;
  onPickLane: (id: string) => void;
  /** What a click at `mhz` (on name `n`, if any) would hear, as written ("91.1"), or null where
   * it only shows, as above. */
  canHear?: (id: string, mhz: number, n: LaneName | null) => string | null;
  /** Hear `mhz` (name `n`, if the click was on one). */
  onHear?: (id: string, mhz: number, n: LaneName | null) => void;
  /** Forget a ghost (its ×). */
  onForget: (markId: number) => void;
  /** It hears nothing in FM: one quiet line under the caption, with the way to its antenna. */
  hearsNothing?: boolean;
  /** It heard nothing on radio stations in the look that ended (words.ts heardNothingSentence):
   * the same quiet line, where it doesn't already hear nothing now. */
  heardNothing?: string | null;
  /** Sent to cover for another receiver: what it says of that (coveringSentence), under the
   * caption beside what it writes. */
  covering?: string | null;
  /** What you hear, where it lies in this lane: a line across and a label with its frequency, as
   * written ("94.1"). It only shows; Hear's own controls move it. */
  ear?: { mhz: number; words: string } | null;
  /** A look around holds it: the stretch it sweeps now (`span` is that stretch), named in the
   * caption, its spectrum once swept and its finds as they come, with one calm line (sweep.ts).
   * A sweep takes in no picture; while it names the FM stations it found, the waterfall shows the
   * part it listens to, in its place in the stretch, a new part for each group of stations. */
  sweep?: LaneSweep | null;
  /** A secondary click on its name, top left: what the receiver can do (its menu), at the
   * pointer. Anywhere else in the lane, a secondary click is left as it is. */
  onMenu?: (at: { x: number; y: number }) => void;
  /** Not plugged in: its one action, Remove…, which opens My setup at it (nothing is removed
   * here). */
  onRemove?: () => void;
  /** Set aside for another program: Use it again (absent while that is under way). */
  onUseAgain?: () => void;
}

const dpr = () => Math.min(2, window.devicePixelRatio || 1);
/** How long a lane's size rests before its waterfall is painted again at the new height. */
const RESIZE_REST_MS = 200;

export function Lane(p: LaneProps) {
  const wf = useRef<HTMLCanvasElement>(null);
  const lv = useRef<HTMLCanvasElement>(null);
  const rows = useRef(new Rows());
  const paint = useRef<{ ring: HTMLCanvasElement; hd: number; bg: string; stops: Rgb[]; lut: Uint8ClampedArray; rgb: [number, number, number] } | null>(null);
  const [rowCentre, setRowCentre] = useState<number | null>(null);
  // the part a look listens to while it names FM stations, where the rows are of that (lo, hi)
  const [nameAt, setNameAt] = useState<Span | null>(null);
  const [fall, setFall] = useState<FallState | null>(null);
  const wfW = Math.max(0, p.w - p.lvl - p.tks);
  const geo = useRef({ wfW, h: p.h });
  geo.current = { wfW, h: p.h };
  const cb = useRef(p);
  cb.current = p;

  // The ring: one column per row, painted once; the visible canvas is drawn from it. It is
  // painted again when the theme or the waterfall's colours (a setting) change. At a new height
  // (the window resized, a lane more or less) it is drawn stretched as it is, and painted again
  // once the size has rested: ten minutes of rows take a few dozen ms to paint.
  const resting = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(resting.current), []);
  const ensureRing = (force = false) => {
    const c = wf.current;
    if (!c) return null;
    const hd = Math.max(1, Math.round(geo.current.h * dpr()));
    const bg = getComputedStyle(c).getPropertyValue("--band").trim(), stops = fallStops();
    let r = paint.current;
    const fresh = !r || r.bg !== bg || r.stops !== stops || force;
    if (!fresh && r && r.hd !== hd) {
      clearTimeout(resting.current);
      resting.current = setTimeout(() => { if (ensureRing(true)) blit(); }, RESIZE_REST_MS);
    }
    if (fresh) {
      const rgb = parseColour(bg) || [12, 12, 11];
      const ring = r?.ring || document.createElement("canvas");
      ring.width = MAX_ROWS;
      ring.height = hd;
      r = paint.current = { ring, hd, bg, stops, lut: makeLut((t) => fallRgb(t, stops)), rgb };
      // painted a chunk of columns at a time: a few images, not one per row kept
      const g = ring.getContext("2d")!, kept = rows.current.rows;
      for (let c0 = 0; c0 < MAX_ROWS; c0 += RING_CHUNK) {
        const w = Math.min(RING_CHUNK, MAX_ROWS - c0), img = new ImageData(w, hd);
        paintRing(kept, c0, w, hd, r.lut, rgb, img.data);
        g.putImageData(img, c0, 0);
      }
    }
    return r;
  };
  const paintRow = (row: (typeof rows.current.rows)[number]) => {
    const r = paint.current;
    if (!r) return;
    const img = new ImageData(1, r.hd);
    paintColumn(row, row.lo, row.hi, r.hd, r.lut, r.rgb, img.data);
    r.ring.getContext("2d")!.putImageData(img, row.k % MAX_ROWS, 0);
  };
  const blit = () => {
    const c = wf.current, r = ensureRing();
    if (!c || !r) return;
    const { wfW: w, h } = geo.current, s = dpr(), cw = Math.max(1, Math.round(w * s)), hd = Math.max(1, Math.round(h * s));
    if (c.width !== cw || c.height !== hd) {
      c.width = cw;
      c.height = hd;
    }
    const g = c.getContext("2d")!;
    g.fillStyle = `rgb(${r.rgb.join(" ")})`;
    g.fillRect(0, 0, c.width, c.height);
    drawPlan(g, r.ring, blitPlan(rows.current.rows, timeMap(w), 2, s), r.hd, hd);
  };
  const trace = () => {
    const c = lv.current, last = rows.current.latest;
    if (!c) return;
    const s = dpr(), W = c.clientWidth, H = geo.current.h;
    if (c.width !== Math.round(W * s) || c.height !== Math.round(H * s)) {
      c.width = Math.round(W * s);
      c.height = Math.round(H * s);
    }
    const g = c.getContext("2d")!;
    g.setTransform(s, 0, 0, s, 0, 0);
    g.clearRect(0, 0, W, H);
    if (!last) return;
    const xs = traceOf(last, last.lo, last.hi, Math.round(H), W - 4);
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
  };

  // Rows arrive while the lane is on screen, a few at a time; nothing is drawn between them.
  // While the receiver is in trouble, the lane asks for nothing: the server tries it again.
  const source = useRef<ReturnType<typeof waterfallSource> | null>(null);
  useEffect(() => {
    rows.current = new Rows();
    const src = (source.current = waterfallSource(p.id, (batch) => {
      let moved = false;
      const added: typeof rows.current.rows = [];
      for (const row of batch) {
        const got = rows.current.push(row);
        if (got === "same") continue;
        if (got === "moved") {
          moved = true;
          added.length = 0;
        }
        added.push(rows.current.latest!);
      }
      if (!added.length) return;
      // a move repaints what is kept (only rows from the new place); else the new rows alone
      if (moved) ensureRing(true);
      else if (ensureRing()) for (const row of added) paintRow(row);
      blit();
      trace();
      const last = rows.current.latest!, centre = last.centre;
      setNameAt((was) => (!last.naming ? null : was && was[0] === last.lo && was[1] === last.hi ? was : [last.lo, last.hi]));
      setRowCentre(centre);
      // a look's naming is no move of the receiver's own
      if (!last.naming) cb.current.onRows(cb.current.id, centre);
    }, setFall));
    src.hold(!!cb.current.job.trouble || !!cb.current.job.aside);
    return () => {
      src.stop();
      source.current = null;
    };
  }, [p.id]);
  // naming over, the server drops its picture, and so does the lane
  const looking = fall?.looking ?? null;
  useEffect(() => {
    if (looking === "naming" || !rows.current.latest?.naming) return;
    rows.current.clear();
    setNameAt(null);
    setRowCentre(null);
    if (ensureRing(true)) blit();
    trace();
  }, [looking]);
  // set aside for another program, likewise: Wavescribe doesn't open it, so there is no picture
  const held = !!p.job.trouble || !!p.job.aside;
  useEffect(() => { source.current?.hold(held); }, [held]);

  // A new size, or a new theme, repaints from the rows kept.
  useLayoutEffect(() => {
    if (!rows.current.rows.length) return;
    blit();
    trace();
  }, [wfW, p.h]);
  useEffect(() => {
    const m = matchMedia("(prefers-color-scheme: dark)");
    const again = () => requestAnimationFrame(() => { if (rows.current.rows.length) { blit(); trace(); } });
    m.addEventListener("change", again);
    const mo = new MutationObserver(again);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => { m.removeEventListener("change", again); mo.disconnect(); };
  }, []);

  // The wheel steps the window; the page doesn't scroll under it.
  const host = useRef<HTMLDivElement>(null);
  // its name, top left: a secondary click there opens the receiver's menu (the overlay it sits in
  // lets every click through, so the point is checked against where the name is drawn)
  const capEl = useRef<HTMLSpanElement>(null);
  const menuAt = (e: React.MouseEvent) => {
    const r = capEl.current?.getBoundingClientRect();
    if (!p.onMenu || !r || e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
    e.preventDefault();
    p.onMenu({ x: e.clientX, y: e.clientY });
  };
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const on = (e: WheelEvent) => {
      if (!cb.current.job.movable || Math.abs(e.deltaY) < 1) return;
      e.preventDefault();
      cb.current.onWheel(cb.current.id, e.deltaY);
    };
    el.addEventListener("wheel", on, { passive: false });
    return () => el.removeEventListener("wheel", on);
  }, []);

  // Dragging: the picture slides under the pointer.
  const drag = useRef<{ y0: number; pid: number; moved: boolean } | null>(null);
  const down = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { y0: e.clientY, pid: e.pointerId, moved: false };
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.pid !== e.pointerId || !p.job.movable) return;
    const dy = e.clientY - d.y0;
    if (!d.moved && Math.abs(dy) <= 4) return;
    d.moved = true;
    p.onDrag(p.id, dy, false, true);
  };
  const up = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.pid !== e.pointerId) return;
    drag.current = null;
    if (d.moved) p.onDrag(p.id, e.clientY - d.y0, true, true);
    else {
      // a click is for hearing: the name under the pointer, else that point; where it can't be
      // heard, the name is shown on the right, else the receiver
      const { n, mhz } = pointAt(e);
      if (p.onHear && p.canHear?.(p.id, mhz, n)) p.onHear(p.id, mhz, n);
      else if (n) p.onPickName(n);
      else p.onPickLane(p.id);
    }
  };
  const cancel = (e: React.PointerEvent) => {
    if (drag.current?.pid !== e.pointerId) return;
    const moved = drag.current.moved;
    drag.current = null;
    if (moved) p.onDrag(p.id, 0, true, false);
  };

  const [lo, hi] = p.span, width = hi - lo;
  // While it moves, the picture is drawn where the receiver was: shifted, it lines up with the
  // lane's scale, which shows where it is going.
  const shift = rowCentre == null || p.phase === "still" ? 0 : ((p.centre - rowCentre) / width) * p.h;
  const ticks = laneTicks(lo, hi, p.h);
  // names in the order given (what matters most first), none crowding one already placed, and
  // none up beside the caption: under its line where over it would reach there
  // swept by a look: its finds there in place of the names (New first), of every kind
  const sw = p.sweep ?? null;
  const fresh = new Set(sw?.finds.filter((f) => f.isNew).map((f) => f.key)), seen = new Set(sw?.finds.filter((f) => f.seenOnly).map((f) => f.key));
  const names: LaneName[] = sw ? sw.finds.map((f) => ({ key: f.key, mhz: f.mhz, label: f.label, kept: false, dim: f.seenOnly || /^\d/.test(f.label), sel: false, mark: null })) : p.names;
  const ys = names.map((n) => laneY(n.mhz, lo, hi, p.h));
  const shown = placeLabels(ys, p.h).map((o) => ({ ...o, n: names[o.i], y: ys[o.i] }));
  const spec = sw?.spectrum ? spectrumPath(sw.spectrum, lo, hi, wfW, p.h) : null;
  // naming the FM stations it found: the picture is of the part it listens to, drawn in its place
  // in the stretch (squeezed to it); a sweep has no picture, nor has naming the page can't place
  const nm = namingStrip(sw, nameAt, lo, hi, p.h), noPic = sw ? !nm : !!nameAt;
  const picStyle = nm
    ? { transformOrigin: "0 0", transform: `translateY(${nm.top.toFixed(1)}px) scaleY(${(nm.h / Math.max(1, p.h)).toFixed(4)})` }
    : shift ? { transform: `translateY(${shift.toFixed(1)}px)` } : undefined;
  // in trouble, the lane says so instead of a picture; else, while it moves, "settling…" says enough
  const t = p.job.trouble, aside = !t ? p.job.aside ?? null : null;
  // not plugged in: dimmed, named so, nothing tuned, looked at or heard in it until it's back;
  // set aside for another program, the same, calmly, with Use it again
  const gone = t?.kind === "unplugged" || !!aside;
  const q = t ? { title: t.sentence, text: t.next } : aside ? { title: aside.line, text: aside.next } : sw || fall === null ? null : p.quiet({ ...fall, idle: fall.idle && p.phase === "still" });
  const cap = !t && (p.job.writing.length || p.job.showing.length)
    ? [p.job.writing.length ? `writing ${p.job.writing.join(", ")}` : "", p.job.showing.length ? `showing ${p.job.showing.join(", ")} live` : "", p.job.hearing ?? ""].filter(Boolean).join(" · ")
    : p.job.words;
  // "looking…" once the window is at rest; while it moves, "settling…" says enough
  const look = p.phase === "still" && !q ? p.looking : null, viewing = !t && p.job.free && fall?.viewing;
  // what is under the pointer: a name (the one placed there), else the frequency at that height
  function pointAt(e: React.PointerEvent) {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const y = e.clientY - r.top, hit = q ? undefined : shown.find((o) => Math.abs(o.top + 9 - y) < 11);
    return { n: hit?.n ?? null, mhz: hit ? hit.n.mhz : laneMhz(y, lo, hi, p.h) };
  }
  const hover = (e: React.PointerEvent) => {
    if (drag.current) return;
    const { n, mhz } = pointAt(e), hears = p.onHear ? p.canHear?.(p.id, mhz, n) ?? null : null;
    const ghost = n?.mark?.look?.shape === "ghost";
    (e.currentTarget as HTMLElement).title = n
      ? ghost ? `${n.label}: seen here before, not now · click for when` : `${n.label}: click to ${hears ? "hear it here" : "see it"}`
      : `${hears ?? fmtMhz(mhz)} MHz${hears ? " · click to hear" : ""}${p.job.movable ? " · drag to move" : ""}`;
  };
  return (
    <div
      ref={host}
      className={`rd-lane${p.phase !== "still" ? " moving" : ""}${p.job.movable ? "" : " fixed"}${t ? " in-trouble" : ""}${aside ? " in-trouble is-aside" : ""}${gone ? " gone" : ""}${sw && !t ? " sweeping" : ""}${noPic ? " no-pic" : ""}`}
      style={{ "--c": p.colour, top: p.top, height: p.h, width: p.w } as React.CSSProperties}
      role="group" onContextMenu={menuAt}
      aria-label={aside ? `Receiver ${rxName(p.id)}'s lane: set aside, Wavescribe isn't using it` : gone ? `Receiver ${rxName(p.id)}'s lane: not plugged in` : sw && !t ? `Receiver ${rxName(p.id)}'s lane: ${sweepWords(sw, fmtRange)}${nm && nameAt ? `, listening at ${fmtRange(nameAt[0], nameAt[1])} MHz` : ""}, for the look around` : `Receiver ${rxName(p.id)}'s lane: ${fmtRange(lo, hi)} MHz, ${p.job.words}${viewing ? ", what it shows isn't kept" : ""}`}
    >
      <div className="rd-wf" onPointerDown={down} onPointerMove={(e) => { move(e); hover(e); }} onPointerUp={up} onPointerCancel={cancel}>
        <canvas ref={wf} aria-hidden="true" style={picStyle} />
        <div className="rd-desat" aria-hidden="true" />
        {nm && !t && <span className="rd-naming" aria-hidden="true" style={{ top: nm.top, height: nm.h }} />}
        {spec && !t && (
          <svg className="rd-spec" aria-hidden="true" width={wfW} height={p.h}>
            <path className="f" d={spec.fill} />
            <path className="l" d={spec.line} />
          </svg>
        )}
      </div>
      <div className="rd-lvl" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel}>
        <canvas ref={lv} aria-hidden="true" style={picStyle} />
      </div>
      <div className="rd-tks" aria-hidden="true" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel}>
        {ticks.map((t) => (
          <span key={t.label} style={{ top: t.y }}><i />{t.label}</span>
        ))}
      </div>
      <div className="rd-ov" aria-hidden="true">
        <span ref={capEl} className="rd-cap">
          <span className="rd-rxc">{rxName(p.id)}</span>
          {aside ? <span className="rd-cap-w">Receiver {rxName(p.id)} · set aside</span> : gone ? <span className="rd-cap-w">Receiver {rxName(p.id)} · not plugged in</span> : sw && !t ? <span className="rd-cap-sw">{sweepWords(sw, fmtRange)}</span> : <>
            <span className="num">{fmtRange(lo, hi)} MHz</span>
            <span className="rd-cap-w">· {cap}{viewing ? " · what it shows isn't kept" : ""}</span>
            {look === "looking" && <span className="rd-cap-l">· looking…</span>}
            {look === "paused" && <span className="rd-cap-w" title="The detector can't look here just now. Nothing is called gone meanwhile.">· looking paused</span>}
          </>}
        </span>
        {look === "looking" && !sw && <i className="rd-look" />}
        {!q && !sw && <span className="rd-dcl" style={{ top: laneY(p.centre, lo, hi, p.h) }} />}
        {!q && p.ear && p.ear.mhz >= lo && p.ear.mhz <= hi && [
          <span key="el" className="rd-ear-l" style={{ top: laneY(p.ear.mhz, lo, hi, p.h) }} />,
          <span key="ec" className="rd-ear-chip" style={{ top: laneY(p.ear.mhz, lo, hi, p.h) }} title={`What you hear: ${p.ear.words} MHz`}>
            <Icon name="ear" size={13} aria-hidden="true" /><b>{p.ear.words}</b>
          </span>,
        ]}
        {!q && shown.map(({ n, y, top, below }) => {
          const l = n.mark?.look;
          const cls = `rd-tname${n.kept ? " kept" : ""}${n.dim ? " dim" : ""}${n.sel ? " sel" : ""}${below ? " below" : ""}${l ? ` mk s-${l.shape}${l.seenOnly ? " only" : ""}${l.isNew ? " new" : ""}` : ""}`;
          return (
            <span key={n.key} className={cls} style={{ top: below ? top : y - 2, "--fade": l && l.fade < 1 ? l.fade : undefined } as React.CSSProperties}>
              {(l?.isNew || fresh.has(n.key)) && <b className="rd-new">New</b>}
              <span className="tn-l">{n.label}</span>
              {l?.after && <span className="rd-after">{l.after}</span>}
              {seen.has(n.key) && <span className="rd-after"> · seen</span>}
              {l?.dismiss && (
                <button type="button" className="rd-x" tabIndex={-1} aria-label={`Forget ${n.label}`} title="Forget it: it shows again if it comes back on the air" onClick={() => p.onForget(n.mark!.id)}>
                  <Icon name="close" size={11} aria-hidden="true" />
                </button>
              )}
            </span>
          );
        })}
        {q && !t && !aside && (
          <span className="rd-quiet">
            <b>{q.title}</b>
            {q.text}
          </span>
        )}
      </div>
      {sw && !t && (
        <div className="rd-notes">
          <p className="rd-note rd-sw-note">{sweepNote(sw, !!nm)}</p>
        </div>
      )}
      {!sw && (p.covering || ((p.hearsNothing || p.heardNothing) && !t)) && (
        <div className="rd-notes">
          {p.covering && <p className="rd-note rd-cov">{p.covering}</p>}
          {p.hearsNothing && !t && (
            <p className="rd-note rd-hn">
              {hearsNothingSentence(p.id)} <a className="rd-hn-a" href="#/radio/setup">Choose its antenna</a>
            </p>
          )}
          {p.heardNothing && !p.hearsNothing && !t && (
            <p className="rd-note rd-hn">
              {p.heardNothing} <a className="rd-hn-a" href={SETUP_HASH}>Open My setup</a>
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
              <button type="button" className="btn btn-secondary btn-sm rd-gone-rm" onClick={p.onUseAgain}
                      title={`Wavescribe opens Receiver ${rxName(p.id)} again, and its stations come back to it`}>
                Use it again
              </button>
            )}
          </p>
        </div>
      )}
      {t && (
        <div className="rd-ov">
          <p className="rd-quiet">
            <b><Lamp state="trouble" onBand />{t.sentence}</b>
            {t.next}
            {gone && p.onRemove && (
              <button type="button" className="btn btn-secondary btn-sm rd-gone-rm" onClick={p.onRemove} aria-label={`Remove Receiver ${rxName(p.id)}…`}
                      title={`Opens My setup at Receiver ${rxName(p.id)}, where removing it says what happens to its stations before anything is done`}>
                Remove…
              </button>
            )}
          </p>
        </div>
      )}
    </div>
  );
}
