// The Internet place's words (shell/InternetPage.tsx): a directory station's line, what a pasted
// link is, whether an address is kept already, and what Hear it can do now. Plain functions, so
// they can be tested without a page.

/** A station as the directory gives it (catalog/stations.py CatalogStation). */
export interface DirStation {
  name: string;
  url: string;
  homepage?: string;
  country?: string;
  countrycode?: string;
  languages?: string[];
  tags?: string[];
  codec?: string;
  bitrate_kbps?: number;
  hls?: boolean;
  /** The directory's last check reached it. */
  ok?: boolean;
}

/** "MP3, 128 kbit/s"; "HLS" for a stream in pieces; "" when nothing is known. */
export function formatWords(
  codec?: string | null,
  kbps?: number | null,
  hls?: boolean | null,
): string {
  const what = [codec?.trim().toUpperCase(), kbps ? `${kbps} kbit/s` : ""]
    .filter(Boolean)
    .join(", ");
  return hls ? [what, "HLS"].filter(Boolean).join(" · ") : what;
}

/** A row's line under the name: "Spain · Spanish, Catalan · MP3, 128 kbit/s". `lang` names a
 * BCP-47 tag in words. */
export function rowMeta(st: DirStation, lang: (tag: string) => string): string {
  const langs = (st.languages || []).slice(0, 2).map(lang).join(", ");
  return [st.country || st.countrycode, langs, formatWords(st.codec, st.bitrate_kbps, st.hls)]
    .filter(Boolean)
    .join(" · ");
}

/** The longest address Wavescribe checks, plays or reads a playlist from (POST /api/v1/probe,
 * /playlist and /hear take this many characters). */
export const ADDRESS_MAX = 2000;
/** The longest directory search (GET /api/v1/catalog/stations' q). */
export const SEARCH_MAX = 200;
/** The longest name a station heard before keeping it is given (POST /api/v1/hear's name). */
export const TRIAL_NAME_MAX = 120;

/** What was pasted: a playlist's own text (several lines), a playlist's address (.m3u, .pls, .xspf;
 * not .m3u8, which is a stream in pieces), a stream's address, an address longer than any
 * Wavescribe takes (`long`), or nothing usable. */
export type LinkKind = "text" | "playlist" | "address" | "long" | "bad";
export function linkKind(pasted: string): LinkKind {
  const t = pasted.trim();
  if (!t) return "bad";
  if (
    /\r?\n/.test(t) &&
    (/^#EXTM3U/im.test(t) || /^\[playlist\]/im.test(t) || /^https?:\/\//im.test(t))
  )
    return "text";
  if (!/^https?:\/\/\S+$/i.test(t)) return "bad";
  if (Array.from(t).length > ADDRESS_MAX) return "long";
  return /\.(m3u|pls|xspf)(\?|#|$)/i.test(t) ? "playlist" : "address";
}

/** A station's name as a trial is given it: its spaces as single spaces, cut to
 * `TRIAL_NAME_MAX` characters (a directory's names can run longer). */
export function trialName(name: string): string {
  return Array.from(name.split(/\s+/).filter(Boolean).join(" ")).slice(0, TRIAL_NAME_MAX).join("");
}

/** Two addresses that name the same stream: the scheme and host in any case, a trailing slash. */
export function sameAddress(a: string | null | undefined, b: string | null | undefined): boolean {
  const norm = (u: string) => {
    const t = u.trim().replace(/\/+$/, "");
    const m = /^([a-z]+:\/\/[^/]+)(.*)$/i.exec(t);
    return m ? m[1].toLowerCase() + m[2] : t;
  };
  return !!a && !!b && norm(a) === norm(b);
}

/** A kept station with this address: its id, name and whether it is switched off. */
export function keptAt<
  T extends {
    id: string;
    name: string;
    stream?: string | null;
    stream_hls?: string | null;
    disabled?: boolean | null;
  },
>(url: string, stations: readonly T[]): T | null {
  return stations.find((s) => sameAddress(s.stream, url) || sameAddress(s.stream_hls, url)) || null;
}

/** A trial as Hear it sees it (lib/trials.ts). */
export interface TrialLike {
  state: "starting" | "playing" | "stopped";
  stopped?: string | null;
  error?: string | null;
}

/** What Hear it does now: hear it, wait while it starts ("Trying…"), or stop it; and why it
 * stopped, in the server's words, when it ended or never played. */
export function hearState(
  trial: TrialLike | null,
  playing: boolean,
  asking: boolean,
): { act: "hear" | "trying" | "stop"; why: string | null } {
  if (asking) return { act: "trying", why: null };
  if (trial && trial.state !== "stopped" && playing)
    return { act: trial.state === "starting" ? "trying" : "stop", why: null };
  if (trial?.state === "stopped" && (trial.stopped === "failed" || trial.stopped === "ended")) {
    return {
      act: "hear",
      why:
        trial.error ||
        (trial.stopped === "ended" ? "The station stopped sending sound." : "It didn't play."),
    };
  }
  if (trial?.state === "stopped" && trial.stopped === "paused")
    return { act: "hear", why: "Listening is paused: resume it to hear stations." };
  return { act: "hear", why: null };
}
