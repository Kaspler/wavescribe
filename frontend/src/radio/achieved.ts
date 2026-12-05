// An achievement the moment it is reached, on the map: a calm note, once, for one reached while the
// page is open. Only the server reaches them (GET /api/v1/radio/achievements, radio/achievements.py), and
// only for radio open to everyone: never for a kind that asks first, nor for private or digital
// radio, so the page has nothing to leave out. No runtime imports, so the node tests load it.
import type { Achievement } from "./setup/achievements";

/** Where the achievements are listed, the one place the note's press goes: the page's address
 * (Read · Earlier, whose side shows them: radio/setup/AlongTheWay.tsx), the id of the list's
 * heading there, and the place in words. Moving the list elsewhere is this line. */
export const ACHIEVEMENTS_HOME = {
  hash: "#/earlier",
  heading: "su-ach-h",
  where: "Earlier",
} as const;

/** How long the note stays (longer while it is pointed at or has the focus). */
export const NOTE_MS = 7000;

/** What the server's list says that is new: the first answer only learns what is reached already
 * (`seen` null; reached before `since`, the page's start, isn't news), each later one gives those
 * reached since, oldest first. */
export function newlyReached(
  seen: ReadonlySet<string> | null,
  list: readonly Achievement[],
  since: number,
): { seen: Set<string>; fresh: Achievement[] } {
  const reached = list.filter((a) => a.reached_at != null);
  const known = new Set(seen ?? reached.filter((a) => a.reached_at! < since).map((a) => a.id));
  const fresh = reached
    .filter((a) => !known.has(a.id))
    .sort((a, b) => a.reached_at! - b.reached_at!);
  for (const a of fresh) known.add(a.id);
  return { seen: known, fresh };
}
