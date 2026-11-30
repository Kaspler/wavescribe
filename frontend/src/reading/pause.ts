// While all listening is paused every station is stopped, and what starts again on resume is what
// ran when it paused. The page keeps reading those stations: their columns stay under All live and
// their rows sit under Paused rather than among the stopped ones. The server says which ones they
// are (status.resumes) when it sends it; until then the page goes by what it last saw running.
import { S, paused, running } from "../lib/live";

let seen: string[] = [];

/** What runs now, remembered for a pause to come. Called as the station list and columns draw. */
export function noteRunning() {
  if (!paused()) seen = S.stations.filter((s) => running(s.id)).map((s) => s.id);
}

/** Whether a station starts again when listening resumes: null while not paused, or when this
 * page opened during the pause and the server doesn't say. */
export function resumes(id: string): boolean | null {
  if (!paused()) return null;
  const told = (S.status as { resumes?: string[] } | null)?.resumes;
  if (Array.isArray(told)) return told.includes(id);
  return seen.length ? seen.includes(id) : null;
}

/** Stopped by the pause and, as far as the page knows, starting again on resume. */
export const waits = (id: string) => !running(id) && paused() && resumes(id) !== false;

/** Read under All live: live, or waiting for resume. */
export const readLive = (id: string) => running(id) || waits(id);
