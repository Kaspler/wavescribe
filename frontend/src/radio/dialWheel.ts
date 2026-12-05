// The wheel on the Radio dial: Ctrl and the wheel, or a pinch (Ctrl and the wheel in most
// browsers, a gesture in Safari), zoom around the frequency under the pointer; zoomed in, the
// wheel over the scale, its names, the funnels or a lane scrolls along it.
import { type RefObject, useEffect } from "react";

/** How far a pinch, or Ctrl and the wheel, goes before the scale comes one step closer or farther. */
const PINCH_PX = 40;

/** What the wheel does now, read at each turn: nothing while the dial is greyed (`idle`);
 * `pan` only while there is somewhere to scroll (`zoomed`). */
export interface WheelNow {
  zoomed: boolean;
  idle: boolean;
  zoomAt: (dir: 1 | -1, y: number) => void;
  pan: (px: number) => void;
}

const num = (e: Event, k: string) => {
  const v = Reflect.get(e, k);
  return typeof v === "number" ? v : null;
};

export function useDialWheel(at: RefObject<HTMLElement | null>, live: RefObject<WheelNow>): void {
  useEffect(() => {
    const el = at.current;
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
    const start = (e: Event) => {
      e.preventDefault();
      base = 1;
    };
    const change = (e: Event) => {
      e.preventDefault();
      const scale = num(e, "scale"),
        y = num(e, "clientY");
      if (scale == null || y == null) return;
      const k = scale / base;
      if (live.current.idle || (k < 1.5 && k > 1 / 1.5)) return;
      live.current.zoomAt(k > 1 ? 1 : -1, y);
      base = scale;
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
}
