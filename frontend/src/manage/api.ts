// Settings' shared helpers: the formatters, the languages to offer. Requests go through
// lib/http.ts and server data is held with lib/poll.ts; Radio imports them, and its own timer,
// from here until it moves onto them.
import { useEffect, useRef } from "react";
import { docHash } from "../help/links";
import { get } from "../lib/http";
import { LANGS, langNameEn } from "../lib/lang";
import { S, stationsChanged } from "../lib/live";
import { usePoll } from "../lib/poll";
import { P } from "../lib/prefs";
import { emit } from "../lib/store";

export { type Any, ApiError, del, get, post } from "../lib/http";

/** Loads once and on demand (usePoll). */
export const useLoad = <T>(fn: () => Promise<T>) => usePoll(fn, null);

/** Runs `fn` every `ms` while the page is visible. */
export function useEvery(ms: number, fn: () => unknown, on = true) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!on) return;
    // A failed poll (the server restarting, say) is retried on the next tick, not left unhandled.
    const id = setInterval(() => {
      if (!document.hidden)
        Promise.resolve()
          .then(ref.current)
          .catch(() => {});
    }, ms);
    return () => clearInterval(id);
  }, [ms, on]);
}

/** A shipped guide, by its file name and section ("RADIO.md#the-law-where-you-are"), as the
 * address that opens it in Help: read from this machine, with no internet. */
export const docUrl = (name: string) => docHash(name);

/** After a station change, the reading view reloads its stations too, in every tab. */
export const refreshPage = () => stationsChanged().catch(() => {});

// -- formatting ------------------------------------------------------------------------------
export const num = (v: number | null | undefined, d = 1) =>
  v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d);
export const secs = (s: number | null | undefined) =>
  s == null ? "–" : s < 10 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`;

// What the speech models on this machine can write down, asked for once (Settings re-renders on
// "langs" when it arrives).
const modelLangs = new Set<string>();
let askedModels = false;
export function loadModelLangs() {
  if (askedModels) return;
  askedModels = true;
  get("/models")
    .then((v) => {
      for (const m of v.models || [])
        for (const l of m.languages || []) if (l !== "*") modelLangs.add(l);
      emit("langs");
    })
    .catch(() => {
      askedModels = false;
    });
}

/** Languages to offer, the likeliest first: this reader's, then the stations' own and their
 * translations, then every other one by its English name. */
export function knownLangs(
  stations: { language: string; translate_to?: string[] }[] = S.stations,
): string[] {
  const used = stations
    .flatMap((s) => [s.language, ...(s.translate_to || [])])
    .filter((t) => t && t !== "auto");
  const rest = [...new Set([...LANGS, ...modelLangs])].sort((a, b) =>
    langNameEn(a).localeCompare(langNameEn(b)),
  );
  return [...new Set([...(P.lang ? [P.lang] : []), ...used, ...rest])];
}

/** The reader's own language, offered as a translation unless the station already speaks it. */
export const readerLang = (spoken: string): string[] =>
  P.lang && primaryOf(P.lang) !== primaryOf(spoken) ? [P.lang] : [];
const primaryOf = (t: string) => (t || "").split("-")[0].toLowerCase();

export const SEVERITIES = ["critical", "high", "medium", "low"] as const;
export const SEV_WORD: Record<string, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};
