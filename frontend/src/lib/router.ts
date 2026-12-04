// Hash routes:
//   #/                every live station that fits (wide screens) or the station list (phones)
//   #/s/a,b           exactly these stations as columns
//   #/find            the search box, focused
//   #/find/<q>        search everything kept
//   #/ask             questions answered from what was said
//   #/summary         the last summary: on phones a page of its own, elsewhere beside the columns
//   #/earlier         Read · Earlier: what was said before, by day and time, for the stations
//                     read live (#/earlier/a,b for exactly these)
//   #/internet        Internet: stations from around the world, to hear and keep
//   #/internet/link   Internet · Paste a link (an address or a playlist)
//   #/settings/<page> alerts, languages, display, storage, connections, health
//   #/alert/<id>      one alert (an alert's page_url): the alerts open at it, and its station's
//                     column at what was said; the address then becomes that column's
//   #/terms           the terms of use, read again (from Help and Settings → About)
//   #/start           the first run's journey, again (from Settings → About), and at the first start
//   #/help            Help: the guides that ship with Wavescribe; #/help/<guide> one of them, and
//                     #/help/<guide>/<section> it at a section, by its GitHub anchor (help/links.ts)
// Older links (#/add/<page>, #/manage/<tab>, #/radio/<page>, #/listen, #/settings/stations) open
// the page that took their place (movedHash).
import { useSyncExternalStore } from "react";

export type Area = "settings";

export type Route =
  | { kind: "live" }
  | { kind: "cols"; ids: string[] }
  | { kind: "find"; q: string }
  | { kind: "ask" }
  | { kind: "summary" }
  | { kind: "earlier"; ids: string[] }
  | { kind: "internet"; link?: true }
  | { kind: "alert"; id: number }
  // look: #/radio/look, the Radio screen with Look around open; plan: #/radio/plan, with what you
  // can follow from here after a look; caught: #/radio/caught, with the panel on Caught (and
  // events: #/radio/events, its map on Events, Caught's map, beside it); at:
  // #/radio/at/<mhz>[/<kind>][/<time>], with that frequency selected (radioAt)
  | { kind: "radio"; look?: true; plan?: true; caught?: true; events?: true; at?: RadioAt }
  | { kind: "setup"; add?: boolean }
  // help: #/help, #/help/<guide>, #/help/<guide>/<section> (a heading's anchor)
  | { kind: "help"; guide?: string; section?: string }
  | { kind: "terms" }
  | { kind: "start" }
  | { kind: Area; page: string };

export const MAX_COLS = 4;

/** Where each screen is described for people: a section of a guide that ships, as
 * "FILE.md#anchor" (the whole guide without an anchor). A new kind of screen needs its line here,
 * since the type asks for every kind, and tests/web/test_docs_routes.py holds that each names a
 * section that exists. Settings' pages are each their own (SETTINGS_DESCRIBED). */
export const DESCRIBED: Record<Exclude<Route["kind"], Area>, string> = {
  live: "GETTING_STARTED.md#5-read-along-listen-translate",
  cols: "GETTING_STARTED.md#5-read-along-listen-translate",
  earlier: "GETTING_STARTED.md#earlier",
  find: "GETTING_STARTED.md#6-search-and-ask",
  ask: "GETTING_STARTED.md#6-search-and-ask",
  summary: "GETTING_STARTED.md#6-search-and-ask",
  internet: "GETTING_STARTED.md#4-choose-your-stations",
  alert: "GETTING_STARTED.md#7-get-alerts",
  radio: "RADIO.md#the-radio-page",
  setup: "RADIO.md#my-setup",
  help: "GETTING_STARTED.md#help-and-about",
  terms: "TERMS.md",
  start: "GETTING_STARTED.md#the-first-run",
};

/** Settings' pages (manage/Manage.tsx), each with the guide section that describes it. */
export const SETTINGS_DESCRIBED: Record<string, string> = {
  alerts: "GETTING_STARTED.md#7-get-alerts",
  languages: "GETTING_STARTED.md#3-download-the-models",
  display: "GETTING_STARTED.md#display",
  storage: "GETTING_STARTED.md#storage-and-privacy",
  connections: "GETTING_STARTED.md#connections",
  health: "GETTING_STARTED.md#health",
  about: "GETTING_STARTED.md#help-and-about",
};

/** The kinds of signal a link to a frequency may name (#/radio/at/<mhz>/<kind>). */
export const AT_KINDS = ["wfm", "nfm", "am"] as const;
export type AtKind = (typeof AT_KINDS)[number];
/** A frequency Radio opens at: in MHz, to the hertz, with its kind of signal when the link says,
 * and the moment it is about (seconds since 1970) when the link comes from a line in Read. */
export type RadioAt = { mhz: number; mode?: AtKind; t?: number };

const AT = /^#\/radio\/at\/([0-9]+(?:\.[0-9]{1,6})?)(?:\/([a-z]+))?(?:\/([0-9]{9,11}))?$/;

/** The address that opens Radio at a frequency, with its kind of signal when known: a link to
 * a frequency from anywhere. Arriving there selects the frequency and
 * puts the focus on Hear it; it never starts sound or moves a receiver. A kind Radio doesn't know
 * is left out. With a moment (`t`, seconds) within the last week, Radio shows Events around it,
 * the moment marked. */
export function radioAt(mhz: number, mode?: string | null, t?: number | null): string {
  const kind = mode && (AT_KINDS as readonly string[]).includes(mode) ? `/${mode}` : "";
  const when = t != null && Number.isFinite(t) && t > 0 ? `/${Math.floor(t)}` : "";
  return `#/radio/at/${+(Math.round(mhz * 1e6) / 1e6).toFixed(6)}${kind}${when}`;
}

/** "Show on the dial" for a line in Read: Radio at the frequency it was heard on, and its moment;
 * null for a line from the internet (no frequency). */
export const dialHash = (u: { freq_hz?: number | null; t_start?: number | null }): string | null =>
  u.freq_hz && u.freq_hz > 0 ? radioAt(u.freq_hz / 1e6, null, u.t_start ?? null) : null;

/** The frequency in a #/radio/at address, or null for one that names none Radio could show. */
function atOf(hash: string): RadioAt | null {
  const m = hash.match(AT);
  const mhz = m ? Number(m[1]) : NaN;
  if (!m || !(mhz > 0 && mhz < 100_000)) return null;
  const mode = (AT_KINDS as readonly string[]).includes(m[2] ?? "") ? (m[2] as AtKind) : undefined;
  const t = m[3] ? Number(m[3]) : undefined;
  return { mhz, ...(mode ? { mode } : {}), ...(t ? { t } : {}) };
}

/** Where each address of the earlier layouts went: Find stations (#/add) became Internet and
 * Radio's Look around, the stations' settings became each station's card in Read, the first
 * page's tabs (#/manage) and the Radio pages (#/radio) went to Settings, Radio and Internet, and
 * Listen (#/listen), the receiver tuned by hand, became Radio's Hear it. */
const MOVED: Record<string, string> = {
  "#/add/air": "#/radio/look",
  "#/add/internet": "#/internet",
  "#/settings/stations": "#/",
  "#/manage/status": "#/settings/health",
  "#/manage/stations": "#/",
  "#/manage/models": "#/settings/languages",
  "#/manage/alerts": "#/settings/alerts",
  "#/manage/outputs": "#/settings/connections",
  "#/manage/api": "#/settings/connections",
  "#/manage/listen": "#/radio",
  "#/manage/radio": "#/radio/look",
  "#/manage/receivers": "#/radio/setup",
  "#/radio/receivers": "#/radio/setup",
  "#/settings/receivers": "#/radio/setup",
  "#/radio/find": "#/radio/look",
  "#/radio/tune": "#/radio",
  "#/radio/kept": "#/settings/storage",
};
/** Where any other address under an earlier area goes. */
const MOVED_AREA: Record<string, string> = {
  add: "#/internet",
  manage: "#/settings/health",
  radio: "#/radio",
  listen: "#/radio",
};

export function parse(hash: string): Route {
  hash = movedHash(hash) ?? hash; // an older link reads as the page that took its place
  let m = hash.match(/^#\/s\/(.*)$/);
  if (m) return { kind: "cols", ids: m[1].split(",").filter(Boolean).slice(0, MAX_COLS) };
  // The search box, focused, with nothing typed yet (the Mac app's Edit → Find…, ⌘F).
  if (hash === "#/find") return { kind: "find", q: "" };
  m = hash.match(/^#\/find\/(.+)$/);
  if (m) {
    let q = m[1];
    try {
      q = decodeURIComponent(q);
    } catch {
      /* keep it raw */
    }
    return { kind: "find", q };
  }
  if (hash === "#/ask") return { kind: "ask" };
  if (hash === "#/summary") return { kind: "summary" };
  m = hash.match(/^#\/earlier(?:\/(.*))?$/);
  if (m)
    return { kind: "earlier", ids: (m[1] || "").split(",").filter(Boolean).slice(0, MAX_COLS) };
  if (hash === "#/internet") return { kind: "internet" };
  if (hash === "#/internet/link") return { kind: "internet", link: true };
  m = hash.match(/^#\/alert\/(\d+)$/);
  if (m) return { kind: "alert", id: Number(m[1]) };
  if (hash === "#/radio") return { kind: "radio" };
  if (hash === "#/radio/setup") return { kind: "setup" };
  // My setup at adding a receiver (the Mac app's Radio → Add a Receiver…).
  if (hash === "#/radio/setup/add") return { kind: "setup", add: true };
  if (hash === "#/radio/look") return { kind: "radio", look: true };
  if (hash === "#/radio/plan") return { kind: "radio", plan: true };
  if (hash === "#/radio/caught") return { kind: "radio", caught: true };
  if (hash === "#/radio/events") return { kind: "radio", caught: true, events: true };
  if (hash.startsWith("#/radio/at/")) {
    const at = atOf(hash);
    return at ? { kind: "radio", at } : { kind: "radio" };
  }
  if (hash === "#/terms") return { kind: "terms" };
  if (hash === "#/start") return { kind: "start" };
  m = hash.match(/^#\/help(?:\/([^/]*)(?:\/(.*))?)?$/);
  if (m) {
    const [guide, section] = [m[1], m[2]].map((x) => (x ? decoded(x) : undefined));
    return guide
      ? section
        ? { kind: "help", guide, section }
        : { kind: "help", guide }
      : { kind: "help" };
  }
  m = hash.match(/^#\/settings(?:\/([a-z]+))?/);
  if (m) return { kind: "settings", page: m[1] || "" };
  return { kind: "live" };
}

function decoded(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** Whether `hash` shows reading: the live columns, chosen columns, a search, a question, a
 * summary or Earlier. Only these are where the header's Read link may lead back to. */
export function isReading(hash: string): boolean {
  if (movedHash(hash)) return false;
  const { kind } = parse(hash);
  return (
    kind === "live" ||
    kind === "cols" ||
    kind === "find" ||
    kind === "ask" ||
    kind === "summary" ||
    kind === "earlier"
  );
}

/** The Radio screen's own addresses: current, never moved. */
const RADIO_HASHES = new Set([
  "#/radio",
  "#/radio/setup",
  "#/radio/setup/add",
  "#/radio/look",
  "#/radio/plan",
  "#/radio/caught",
  "#/radio/events",
]);

/** The hash an older link should be replaced with, or null if it is current. */
export function movedHash(hash: string): string | null {
  if (RADIO_HASHES.has(hash) || atOf(hash)) return null;
  if (/^#\/help\/terms(\/|$)/.test(hash)) return "#/terms"; // the terms guide is the terms page
  if (hash === "#/add/internet/address") return ADDRESS_HASH; // to type an address, as before
  const m = hash.match(/^#\/(add|manage|radio|settings|listen)(?=\/|$)(?:\/([a-z]*))?/);
  if (!m) return null;
  const moved = MOVED[`#/${m[1]}${m[2] ? `/${m[2]}` : ""}`];
  return moved ?? (m[1] === "settings" ? null : MOVED_AREA[m[1]]); // a #/radio/at naming no frequency too
}

/** Internet · Paste a link, arriving to type a stream's own address: that field has the focus. */
export const ADDRESS_HASH = "#/internet/link";

/** Where an alert opens: the column of the first of its stations this page has, else the live
 * columns (a station gone since, or one another machine may not see). */
export function alertHash(stations: string[], known: (id: string) => boolean): string {
  const st = stations.find(known);
  return st ? `#/s/${st}` : "#/";
}

const sub = (l: () => void) => {
  addEventListener("hashchange", l);
  return () => removeEventListener("hashchange", l);
};
const hash = () => location.hash;
// The same snapshot outside a browser (React's server snapshot), for a component rendered to its
// markup in the page's tests; the browser never asks for it.
export const useHash = () => useSyncExternalStore(sub, hash, hash);
export const go = (hash: string) => {
  if (location.hash !== hash) location.hash = hash;
};
export const setCols = (ids: string[]) => go(`#/s/${ids.join(",")}`);
