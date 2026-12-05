// A close-up's fine rows over its lane's waterfall (closeupRows.ts): asked once a second while it is
// open, drawn over the coarse history (stretched to the part beneath them), with a faint line
// where they start; what they can't cover shows the coarse picture through. Its head over them.
import { useEffect, useRef } from "react";
import { fallRgb, fallStops } from "../lib/fall";
import { useTopics } from "../lib/store";
import { CloseEdges, CloseHead } from "./CloseHead";
import type { LaneClose } from "./closeup";
import { finePicture, type Part, useCloseup } from "./closeupRows";
import { clock } from "./history";
import { laneY, timeMap } from "./scale";
import { AIM_TOPIC, aimedAt } from "./steps";
import { makeLut, type Row } from "./waterfall";

/** How often the picture is drawn again while no rows come, so time keeps moving in it. */
const TICK_MS = 500;
const dpr = () => Math.min(2, window.devicePixelRatio || 1);

/** Where Next signal goes, ringed while its arrow in the listening bar is pointed at or focused,
 * where it lies in the part shown (steps.ts aimedAt). */
export function NextRing(p: { part: Part; h: number }) {
  useTopics(AIM_TOPIC);
  const at = aimedAt();
  if (at == null || at < p.part.lo || at > p.part.hi) return null;
  const top = +laneY(at, p.part.lo, p.part.hi, p.h).toFixed(1);
  return <i className="rd-cu-ring" style={{ top }} aria-hidden="true" />;
}

export function FineLayer(p: {
  close: LaneClose;
  /** The picture's width and height, in CSS px. */
  w: number;
  h: number;
  /** The newest fine row after each answer (null once folded): the lane's level is drawn from it. */
  onRow: (row: Row | null) => void;
}) {
  const { look, error } = useCloseup(p.close.rx, p.close.asked, p.h * dpr());
  const c = useRef<HTMLCanvasElement>(null);
  const line = useRef<HTMLElement>(null);
  const lut = useRef<{ stops: unknown; lut: Uint8ClampedArray } | null>(null);
  const draw = () => {
    const el = c.current;
    if (!el || !look) return;
    const s = dpr(),
      wd = Math.max(1, Math.round(p.w * s)),
      hd = Math.max(1, Math.round(p.h * s));
    if (el.width !== wd || el.height !== hd) {
      el.width = wd;
      el.height = hd;
    }
    const stops = fallStops();
    if (lut.current?.stops !== stops)
      lut.current = { stops, lut: makeLut((t) => fallRgb(t, stops)) };
    const rows = look.kept.rows,
      now = Math.max(clock.now(), rows.at(-1)?.t ?? 0);
    const pic = finePicture(rows, timeMap(p.w), now, p.close.shown, wd, hd, s, lut.current.lut);
    el.getContext("2d")?.putImageData(new ImageData(pic.data, wd, hd), 0, 0);
    if (line.current) {
      line.current.hidden = pic.start == null;
      line.current.style.left = `${pic.start ?? 0}px`;
    }
  };
  const since = look?.kept.since ?? null;
  useEffect(() => {
    draw();
    p.onRow(look?.kept.rows.at(-1) ?? null);
  }, [since, look, p.w, p.h]);
  useEffect(() => () => p.onRow(null), []);
  useEffect(() => {
    const t = setInterval(draw, TICK_MS);
    return () => clearInterval(t);
  });
  return (
    <>
      <canvas ref={c} className="rd-fine" aria-hidden="true" />
      <i ref={line} className="rd-fine-start" aria-hidden="true" hidden />
      <CloseHead view={p.close} words={p.close.words} refused={error} />
      <CloseEdges close={p.close} h={p.h} />
      <NextRing part={p.close.shown} h={p.h} />
    </>
  );
}
