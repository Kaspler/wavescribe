// Which first-visit note Radio's own view shows by its address (FirstNotes.tsx places it). Pure,
// so the node tests read it directly.
import { screenOf } from "../lib/firstVisit";
import { parse } from "../lib/router";

/** The note a Radio address is about, as the header's ? names it, where Radio itself shows it: The
 * radio around you, Caught's or Events'; none at a frequency link, which is already about that
 * frequency (Look around's and the plan's pages show their own). */
export function noteOf(hash: string): string | null {
  const s = screenOf(parse(hash));
  return s === "radio" || s === "caught" || s === "events" ? s : null;
}
