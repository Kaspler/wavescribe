// The first-visit notes' memory, in this browser only: which screens' notes have shown, which were
// put off (Not now) or hidden (Don't show again), and whether notes show by themselves at all.
// Nothing leaves this browser, which is why the API and the command line have no part of it.
//
// The rules (the designer's first-visit sheet, approved): a screen's note shows by itself the first
// time the screen opens; Not now hides it, and it comes back once by itself in a later visit (a
// visit: one opening of the page); Don't show again: never by itself on that screen. Any note opens
// again from the header's ? (About this screen) or Help, whatever was chosen. The rules are plain
// functions over a record, so the tests run them without a browser.
import type { Route } from "./router";

/** One screen's note: in how many visits it showed by itself, the last of them, whether it was
 * put off or hidden, and the visit it was closed in (closed for the rest of that visit). */
export interface Seen {
  visits: number;
  last?: string;
  later?: true;
  never?: true;
  closed?: string;
}
export interface Notes {
  off?: true;
  screens: Record<string, Seen>;
}

export const NO_NOTES: Notes = { screens: {} };

/** Whether a screen's note shows by itself in this visit. `after`: a note that waits for another
 * to have shown in an earlier visit (Tuning by hand waits for The radio around you). */
export function showsItself(r: Notes, screen: string, visit: string, after?: string): boolean {
  if (r.off) return false;
  const s = r.screens[screen];
  // One note at a time: the one it waits for must have shown in an earlier visit, and not show now.
  if (after) {
    const a = r.screens[after];
    if (!a || a.last === visit || showsItself(r, after, visit)) return false;
  }
  if (!s) return true;
  if (s.never || s.closed === visit) return false;
  if (s.last === visit) return true; // still showing in this visit, not closed
  return s.visits === 0 || (s.visits === 1 && !!s.later);
}

const at = (r: Notes, screen: string, s: Seen): Notes => ({
  ...r,
  screens: { ...r.screens, [screen]: s },
});

/** The record once a note showed by itself in this visit (counted once per visit). */
export function afterShown(r: Notes, screen: string, visit: string): Notes {
  const s = r.screens[screen] ?? { visits: 0 };
  return s.last === visit ? r : at(r, screen, { ...s, visits: s.visits + 1, last: visit });
}

/** Not now: closed for this visit, and back once by itself in a later visit (if it hasn't been). */
export function afterNotNow(r: Notes, screen: string, visit: string): Notes {
  const s = r.screens[screen] ?? { visits: 0 };
  return at(r, screen, { ...s, later: true, closed: visit });
}

/** Don't show again: never by itself on this screen. */
export function afterNever(r: Notes, screen: string, visit: string): Notes {
  const s = r.screens[screen] ?? { visits: 0 };
  return at(r, screen, { ...s, never: true, closed: visit });
}

/** How many screens' notes were hidden with Don't show again. */
export const hiddenCount = (r: Notes) => Object.values(r.screens).filter((s) => s.never).length;

/** Show them all again: each note shows by itself once more, on its screen. The switch stays. */
export const allAgain = (r: Notes): Notes => ({
  ...(r.off ? { off: true as const } : {}),
  screens: {},
});

/** The switch in Help: notes show by themselves, or only when opened. */
export const setOn = (r: Notes, on: boolean): Notes =>
  on ? { screens: r.screens } : { off: true, screens: r.screens };

/** Radio's views whose notes Radio's own pages place (radio/): until one is, its screen has no
 * note anywhere, so neither the header's ? nor Help offers one that wouldn't show. */
export const PLACED_IN_RADIO = new Set<string>([
  "radio",
  "tuning",
  "look",
  "plan",
  "caught",
  "events",
]);

/** The screen a route shows, as the notes name it; null where no note belongs (the terms, the
 * first start) or the route is a frequency link (Radio opened at a frequency, already about it). */
export function screenOf(route: Route): string | null {
  switch (route.kind) {
    case "find":
      return route.q ? "find" : null; // the search's note is about results, shown once there are some
    case "live":
    case "cols":
    case "earlier":
    case "ask":
    case "summary":
    case "internet":
    case "setup":
    case "help":
      return route.kind;
    case "radio": {
      if (route.at) return null;
      const s = route.look
        ? "look"
        : route.plan
          ? "plan"
          : route.events
            ? "events"
            : route.caught
              ? "caught"
              : "radio";
      return PLACED_IN_RADIO.has(s) ? s : null;
    }
    case "settings":
      return route.page || null;
    default:
      return null;
  }
}

// ── this browser ──────────────────────────────────────────────────────────────────────────────

const KEY = "wavescribe.notes";
/** This visit: one opening of the page. */
export const VISIT = Math.random().toString(36).slice(2, 10);

let cache: Notes | null = null;

/** The record, read once from this browser; with storage blocked, an empty one that still holds
 * for this visit (so Not now hides a note until the page is opened again). */
export function notes(): Notes {
  if (cache) return cache;
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "null");
    cache =
      v && typeof v === "object" && v.screens && typeof v.screens === "object"
        ? (v as Notes)
        : NO_NOTES;
  } catch {
    cache = NO_NOTES; // private window or blocked storage: notes show once per visit
  }
  return cache;
}

export function keepNotes(r: Notes) {
  cache = r;
  try {
    localStorage.setItem(KEY, JSON.stringify(r));
  } catch {
    /* not remembered past this visit */
  }
}

/** What the page shows beyond the rules: a note opened from ? or Help (`open`); the screen whose
 * note was just hidden, which says so in one line for the rest of the visit (`hidden`); and Help
 * asked to open at its notes section (`toNotes`, from that line's link). */
export const NOTE: { open: string | null; hidden: string | null; toNotes: boolean } = {
  open: null,
  hidden: null,
  toNotes: false,
};
