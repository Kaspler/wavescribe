// The listening bar's keys, taken from anywhere a control doesn't use them first: ↓ ↑ a step
// (Shift: ten), ⌥↓ ⌥↑ the next signal, Escape or ⌘. stop. Pure, so they can be tested without a
// page.
import { useEffect, useRef } from "react";
import { P, setPrefs } from "../lib/prefs";

/** What the bar does with a key: stop, step `n` (±1, or ±10 with Shift), or jump to the next
 * signal that way; null leaves the key to the page. */
export type BarKey =
  { act: "stop" } | { act: "step"; n: number } | { act: "jump"; dir: 1 | -1 } | null;

/** What of a key event the bar reads. */
export interface KeyLike {
  key: string;
  shiftKey: boolean;
  altKey: boolean;
  metaKey: boolean;
  ctrlKey: boolean;
  defaultPrevented: boolean;
  /** Where it was pressed: an element, or anything with `closest` as an element has it. */
  target: object | null;
}

// where the keys belong to what has the focus
const FIELDS = "input, textarea, select, [contenteditable], [role=dialog], dialog, [role=menu]";

/** The key `k` for the bar, as `can` says what it may do now (step: something plays by hand;
 * stop: something plays). A receiver's handle keeps the plain ↑ ↓ for its window; Shift with
 * them steps what you hear. */
export function barKey(k: KeyLike, can: { step: boolean; stop: boolean }): BarKey {
  if ((!can.step && !can.stop) || k.defaultPrevented || k.ctrlKey) return null;
  const t = k.target,
    closest: unknown = t ? Reflect.get(t, "closest") : null;
  const inside = (sel: string) => typeof closest === "function" && !!closest.call(t, sel);
  const escape = k.key === "Escape" && !k.metaKey && !k.altKey && !inside(FIELDS);
  if (escape || (k.metaKey && k.key === "." && !k.altKey)) return can.stop ? { act: "stop" } : null;
  if (!can.step || k.metaKey || (k.key !== "ArrowUp" && k.key !== "ArrowDown")) return null;
  if (inside(`${FIELDS}, [role=listbox]`)) return null;
  const dir = k.key === "ArrowUp" ? 1 : -1;
  if (k.altKey) return { act: "jump", dir };
  if (!k.shiftKey && inside("[role=slider]")) return null;
  return { act: "step", n: dir * (k.shiftKey ? 10 : 1) };
}

/** The bar's step and Next signal keys while its pairs are drawn: `step` n steps, `jump` the next
 * signal that way. A held step key goes at HOLD's pace, Shift ten at a time; Next signal never
 * repeats: each one is a stop to listen. The first key used puts the keys hint away for good. */
export function useBarStepKeys(step: (n: number) => void, jump: (dir: 1 | -1) => void): void {
  const acts = useRef({ step, jump });
  acts.current = { step, jump };
  useEffect(() => {
    const keys = keyPacer();
    const on = (k: KeyboardEvent) => {
      const b = barKey(k, { step: true, stop: false });
      if (!b || b.act === "stop") return;
      k.preventDefault();
      if (!P.stepKeys) setPrefs({ stepKeys: true });
      if (b.act === "step") keys.down(k.key, k.repeat, () => acts.current.step(b.n));
      else if (!k.repeat) acts.current.jump(b.dir);
    };
    const off = (k: KeyboardEvent) => keys.up(k.key);
    const lost = () => keys.up();
    addEventListener("keydown", on);
    addEventListener("keyup", off);
    addEventListener("blur", lost);
    return () => {
      keys.up();
      removeEventListener("keydown", on);
      removeEventListener("keyup", off);
      removeEventListener("blur", lost);
    };
  }, []);
}

/** A step held, by its arrow or its key: the first repeat after `first` ms, then one every
 * `every` ms, so that each stop is heard. */
export const HOLD = { first: 500, every: 333 } as const;

/** `fire` now, then again as HOLD paces it until the function returned lets go. */
export function holding(fire: () => void): () => void {
  let t: ReturnType<typeof setTimeout> | null = null;
  const again = (ms: number) => {
    t = setTimeout(() => {
      fire();
      again(HOLD.every);
    }, ms);
  };
  fire();
  again(HOLD.first);
  return () => {
    if (t != null) clearTimeout(t);
    t = null;
  };
}

/** A held key at HOLD's pace whatever the keyboard repeats: its press starts it, its repeats are
 * let go, and letting it go (or, with no key, the window losing the focus) stops it. */
export function keyPacer() {
  let held: { key: string; stop: () => void } | null = null;
  return {
    down(key: string, repeat: boolean, fire: () => void) {
      if (repeat && held?.key === key) return;
      held?.stop();
      held = { key, stop: holding(fire) };
    },
    up(key?: string) {
      if (!held || (key != null && held.key !== key)) return;
      held.stop();
      held = null;
    },
  };
}

/** A pointer's hold on a step arrow: each press goes through `latest`, the press of the bar as it
 * is now, so a repeat steps from where the last one went and sees whether it is still busy.
 * `start` begins it (a hold already going is let go first); `stop` lets go. */
export function pressHold(latest: { current: () => void }) {
  let held: (() => void) | null = null;
  const stop = () => {
    held?.();
    held = null;
  };
  return {
    start() {
      stop();
      held = holding(() => latest.current());
    },
    stop,
  };
}
