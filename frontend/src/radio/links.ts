// Links between Radio and Read: "Read this moment" from a catch or something on the Events map
// opens Read at that line, where words exist; "Show on the dial" from a line in Read (the
// router's dialHash) opens Radio at its frequency and, within the last week, Events around its
// moment, marked. Pure, so it can be tested without a page.
import { CAUGHT } from "../lib/caught";
import type { Catch } from "../manage/catches";
import { openNow } from "../lib/kinds";
import type { Rules } from "./offers";

/** Where Read shows a catch's words: its station's column where that station is kept here, else
 * Caught on the air for a kind it shows now (the server's table, `caught`: its own rule,
 * web/server.py caught_line); and the line to bring into view, the first with words. Null where
 * nothing was written down, or where Read has no column for it. */
export function catchLine(
  c: Pick<Catch, "station" | "utterances" | "privacy">,
  kept: (id: string) => boolean,
  rules: Rules | null | undefined,
): { feed: string; id: number } | null {
  const u = c.utterances.find((x) => x.text.trim() && Number.isFinite(x.id));
  const feed = kept(c.station) ? c.station : openNow(rules, c.privacy, "caught") ? CAUGHT : null;
  return u && feed ? { feed, id: u.id } : null;
}

/** Of the lines around a moment, the one to bring into view: the nearest with words. */
export function nearestLine<T extends { id: number | null; t_start: number | null; text: string }>(
  lines: readonly T[],
  t: number,
): T | null {
  let best: T | null = null;
  for (const u of lines) {
    if (u.id == null || u.t_start == null || !u.text.trim()) continue;
    if (!best || Math.abs(u.t_start - t) < Math.abs(best.t_start! - t)) best = u;
  }
  return best;
}

/** The range of Events that holds a moment: the last hour, day or week; null for one older than
 * a week (or still to come), which Events can't show. */
export function rangeFor(t: number, now: number): 1 | 24 | 168 | null {
  const ago = now - t;
  if (!(ago >= -60) || ago > 168 * 3600) return null;
  return ago <= 3000 ? 1 : ago <= 23 * 3600 ? 24 : 168;
}
