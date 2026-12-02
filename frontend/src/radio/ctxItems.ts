// Radio's context menus (CtxMenu.tsx): which buttons in sight each one repeats, and in what
// order. A button a menu may repeat says so with data-act (and data-menu where the menu's words
// are fuller than its own); the frequency a menu
// copies is a data-copy, as it is shown, with MHz. Plain, so it can be tested with a few made-up
// elements instead of a page.

/** What one menu is about: where its buttons are, looked in in order when it opens (for each act,
 * the first button that does it wins), which acts it repeats in that order, and whether it ends
 * with Copy the frequency. */
export interface CtxSpec {
  key: string;
  /** The menu's name, for a screen reader: what it is about. */
  label: string;
  scopes: () => readonly (Root | null)[];
  acts: readonly string[];
  copy?: boolean;
}

export interface Btn {
  dataset: Record<string, string | undefined>;
  textContent: string | null;
  disabled?: boolean;
  getAttribute(name: string): string | null;
  closest(sel: string): unknown;
  getClientRects?(): { length: number };
  click(): void;
}
export interface Root {
  querySelectorAll(sel: string): ArrayLike<unknown>;
  querySelector(sel: string): unknown;
}

/** One item: a button in sight, pressed for you; `last` ones remove something and come after a
 * line, after Copy. */
export interface Found {
  act: string;
  title: string;
  el: Btn;
  last: boolean;
}

/** Acts that remove something: last, after a line. */
export const LAST_ACTS: readonly string[] = ["forget"];

/** A mark on the scale, or a frequency, as Selected shows it (its heading opens the same menu):
 * Hear it or Stop, whichever it shows; Keep as a station…; Move ‹receiver› there while Hear shows
 * it; Copy the frequency; Forget it. */
export const MARK_ACTS = ["hear", "stop", "keep", "move", "forget"] as const;
/** A band's name, on the scale and in Selected: Watch this band with ‹receiver› or Stop watching,
 * as its view shows; Hear whoever talks, where it shows. No Copy. */
export const BAND_ACTS = ["watch", "unwatch", "scan"] as const;
/** A row in a band's list (What's here): Hear it or Stop, and Keep, where the row offers them. */
export const ROW_ACTS = ["hear", "stop", "keep"] as const;
/** A channel someone talked on, while Hear whoever talks goes round: Skip or Don't skip. */
export const TALKED_ACTS = ["skip"] as const;
/** An entry in Caught: Hear it where its sound is kept, Read this moment where its words are in
 * Read, Keep as a station… where offered, and Add a name, tags or a note (or Edit). */
export const CAUGHT_ACTS = ["hear", "read", "keep", "note"] as const;

/** Greyed out or hidden: never repeated (the menu leaves it out, it doesn't grey it). */
const usable = (b: Btn) =>
  !b.disabled &&
  b.getAttribute("aria-disabled") !== "true" &&
  !b.closest("[hidden], [inert]") &&
  (b.getClientRects?.().length ?? 1) > 0;

/** The buttons a menu repeats, those that remove something last; and the frequency it copies.
 * Nothing is found for an act no button in sight does. */
export function ctxFind(
  roots: readonly (Root | null)[],
  acts: readonly string[],
  copy: boolean,
): { found: Found[]; copy: string | null } {
  const btns = roots.flatMap((r) =>
    r ? (Array.from(r.querySelectorAll("[data-act]")) as Btn[]) : [],
  );
  const found: Found[] = [];
  for (const act of acts) {
    const b = btns.find((x) => x.dataset.act === act && usable(x));
    if (b)
      found.push({
        act,
        title: (b.dataset.menu || b.textContent || "").replace(/\s+/g, " ").trim(),
        el: b,
        last: LAST_ACTS.includes(act),
      });
  }
  let text: string | null = null;
  for (const r of copy ? roots : []) {
    const c = r?.querySelector("[data-copy]") as {
      dataset: Record<string, string | undefined>;
    } | null;
    if (c?.dataset.copy) {
      text = c.dataset.copy;
      break;
    }
  }
  return { found: [...found.filter((f) => !f.last), ...found.filter((f) => f.last)], copy: text };
}
