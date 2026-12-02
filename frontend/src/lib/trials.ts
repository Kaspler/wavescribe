// Internet addresses heard before anyone keeps them (Hear it: POST /api/manage/hear), as this
// machine's status event carries them: what the player shows of a trial, and why one stopped.
// Another machine's status never carries them (the server leaves them out), nor an older server's.

export type TrialState = "starting" | "playing" | "stopped";
/** Why a trial stopped: nobody listened for a few seconds, the address ended, it never played,
 * a newer trial took its place, or listening was paused. */
export type TrialStop = "unheard" | "ended" | "failed" | "replaced" | "paused";

export interface Trial {
  /** "trial." and 8 hex digits: never a station's id. */
  id: string;
  url: string;
  /** As given, else the address's host without "www.". */
  name: string;
  from: "internet";
  /** Always false: nothing of a trial is written down. */
  written: false;
  /** The trial's audio as a station's (s16le), for the page's one player. */
  audio_url: string;
  state: TrialState;
  /** Null while it runs. */
  stopped: TrialStop | null;
  /** Why it never played, or how it ended, in the words Check gives; null otherwise. */
  error: string | null;
  /** When it started, in seconds since 1970. */
  started: number;
  listeners: number;
}

/** The trials in a status event, oldest first: those running and the last few stopped. Null where
 * the event doesn't say (an older server, another machine); an entry that isn't a trial is left
 * out. */
export function trialsOf(status: { trials?: unknown } | null | undefined): Trial[] | null {
  const list = status?.trials;
  if (!Array.isArray(list)) return null;
  return list.filter((x): x is Trial => {
    const t = x as Partial<Trial> | null;
    return (
      !!t &&
      typeof t === "object" &&
      typeof t.id === "string" &&
      typeof t.url === "string" &&
      typeof t.audio_url === "string" &&
      (t.state === "starting" || t.state === "playing" || t.state === "stopped")
    );
  });
}

/** The trial with this id, among those the last status carried; null when it is gone or unknown. */
export const trialById = (
  trials: readonly Trial[] | null,
  id: string | null | undefined,
): Trial | null => (id && trials?.find((t) => t.id === id)) || null;
