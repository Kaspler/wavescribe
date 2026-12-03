// Radio · Caught: what the receivers wrote down without it being added as a station (what band
// watches caught), by frequency, newest first, with what the person noted about each frequency:
// the same catches and notes as Find's Caught here, grouped by manage/catches.ts. Only the kinds
// of radio the server's table lets Caught show now (`caught`: offers.ts). Plain functions, so they
// can be tested without a page.
import {
  bandsIn,
  type Catch,
  filterCatches,
  groupCatches,
  hasSpeech,
  type Note,
  type Spot,
} from "../manage/catches";
import { offerOf, openNow } from "../lib/kinds";
import { keptNothing, type Rules, settingOf } from "./offers";

/** Radio with its panel on Caught (the router's), Radio with its map on Events (Caught's map, the
 * panel on Caught as it opens), and Radio itself. */
export const CAUGHT_HASH = "#/radio/caught";
export const EVENTS_HASH = "#/radio/events";
export const RADIO_HASH = "#/radio";

/** Caught's lead: what it holds, and, for each kind it doesn't show now, why, from the server's
 * table (`rules`: S.kindRules, in the order the server lists the kinds): a fact as the server says
 * it, or what it waits for (keeping more of it, listening to it confirmed), the kind named as the
 * server names it in a sentence (`nameOf`, lib/kinds.ts). A kind one of the person's own settings
 * closes is said apart (caughtSettings), with the way to that setting. Never a tick here, and
 * nothing that urges one: the tick is where keeping more or listening is chosen. */
export function caughtLead(
  nameOf: (kind: string) => string,
  rules: Rules | null | undefined,
): string {
  return [CAUGHT_HEAD, caughtWhy(nameOf, rules)].filter(Boolean).join(" ");
}

/** Caught's first sentence. */
export const CAUGHT_HEAD =
  "What your receivers wrote down without it being added as a station: short pieces of speech, newest first.";
/** Caught's lead on a phone: one line, the rest of it behind its "?". */
export const CAUGHT_LINE = "Speech your receivers wrote down, newest first.";

/** The lead after its first sentence: each kind Caught doesn't show now, and why ("" for none). */
export function caughtWhy(
  nameOf: (kind: string) => string,
  rules: Rules | null | undefined,
): string {
  const out: string[] = [];
  // keeping more: where nothing of the kind is kept by default, keeping its words at all; where
  // some days are, keeping them longer
  const waits = (k: string, after: string) =>
    after === "listen"
      ? "until listening to it is confirmed"
      : after === "keep_more"
        ? keptNothing(rules, k)
          ? "until you confirm you may keep its words"
          : "until you choose keeping its words for longer"
        : null;
  for (const k of Object.keys(rules ?? {})) {
    const o = offerOf(rules, k, "caught");
    if (o?.now || o?.setting) continue;
    const w = o?.after ? waits(k, o.after) : null;
    out.push(o?.fact ?? `Not ${nameOf(k)}${w ? `, ${w}` : ""}.`);
  }
  return [...new Set(out)].join(" ");
}

/** The kinds Caught doesn't show now because one of the person's own settings closes it (private
 * radio once keeping more is ticked but its words are kept no days): each kind named, then the
 * server's sentence, which says where to change it (shown as plain text, What's kept a link). */
export function caughtSettings(
  nameOf: (kind: string) => string,
  rules: Rules | null | undefined,
): string[] {
  return Object.keys(rules ?? {}).flatMap((k) => {
    const said = settingOf(rules, k, "caught");
    return said ? [`Not ${nameOf(k)}. ${said}`] : [];
  });
}

/** Whether Caught shows what was caught of a kind now (the server's table; none without it). */
export const isOpen = (
  privacy: string | null | undefined,
  rules: Rules | null | undefined,
): boolean => openNow(rules, privacy, "caught");

/** Caught's two filters beside How far back: one band (null: all), and with speech only. */
export interface CaughtFilter {
  band: string | null;
  speech: boolean;
}
/** As Caught opens: every band, with speech only. */
export const CAUGHT_FILTER: CaughtFilter = { band: null, speech: true };

/** What was caught, of the kinds Caught shows now (`rules`), in the last `hours` that the filters
 * let through (with speech only, as it opens), by frequency, the frequency with the newest catch
 * first; a note made here wins over the one a catch came with. */
export function caughtSpots(
  list: readonly Catch[],
  notes: readonly Note[],
  hours: number,
  now: number,
  f: CaughtFilter = CAUGHT_FILTER,
  rules?: Rules | null,
): Spot[] {
  const open = list.filter((c) => isOpen(c.privacy, rules));
  return groupCatches(filterCatches([...open], { band: f.band, speech: f.speech, hours }, now), [
    ...notes,
  ]);
}

/** The bands what Caught shows was caught in, in the last `hours`, for the band filter; and the one
 * chosen, while nothing of it is caught in them, so that it can be seen and taken back. */
export function caughtBands(
  list: readonly Catch[],
  hours: number,
  now: number,
  chosen: string | null = null,
  rules?: Rules | null,
): string[] {
  const ids = bandsIn(
    filterCatches(
      list.filter((c) => isOpen(c.privacy, rules)),
      { band: null, speech: false, hours },
      now,
    ),
  );
  return chosen && !ids.includes(chosen) ? [...ids, chosen] : ids;
}

/** Which filters hid everything there was in the range, to be named in the empty sentence: the
 * band where one is chosen, speech where its filter on its own hides what is left; null where
 * nothing was there to hide. */
export function hiddenBy(
  list: readonly Catch[],
  hours: number,
  now: number,
  f: CaughtFilter,
  rules?: Rules | null,
): { band: string | null; speech: boolean } | null {
  const n = (g: CaughtFilter) => caughtSpots(list, [], hours, now, g, rules).length;
  if (n(f) > 0 || n({ band: null, speech: false }) === 0) return null;
  return { band: f.band, speech: f.speech && n({ band: f.band, speech: false }) > 0 };
}

/** What a catch with no words says in their place. */
export const noWords = (c: Pick<Catch, "voice" | "utterances">) =>
  hasSpeech(c as Catch)
    ? "Speech; no words written down."
    : c.voice === false
      ? "No speech in it."
      : "Not checked for speech.";

/** The words written down of a catch, in one line; null when none were. */
export function wordsOf(c: Catch): string | null {
  const t = c.utterances
    .map((u) => u.text.trim())
    .filter(Boolean)
    .join(" ");
  return t || null;
}

/** The pieces of a catch whose sound is kept (the server says `audio` of each), for Hear it; none
 * where it says nothing, or where Caught doesn't show its kind now. */
export function soundOf(c: Catch, rules: Rules | null | undefined): number[] {
  if (!isOpen(c.privacy, rules)) return [];
  return c.utterances.filter((u) => (u as { audio?: unknown }).audio === true).map((u) => u.id);
}

/** Nothing to list: nothing caught in this range (`by`: on the band chosen, or with speech, where
 * the filters hid everything; `band` in the words the page names it), or nothing caught yet at
 * all; and who watches what now (scan.ts watchingSay): `watching`, the watches whose catches show
 * here ("C is watching Aircraft"), and `apart`, the sentence said of watches whose catches never
 * do. */
export function emptyWords(
  range: string,
  ever: boolean,
  watching: string | null = null,
  many = false,
  apart: string | null = null,
  by: { band: string | null; speech: boolean } | null = null,
): string {
  const rest = apart ? ` ${apart}` : "";
  const what = by ? `${by.band ? ` on ${by.band}` : ""}${by.speech ? " with speech" : ""}` : "";
  if (ever || by)
    return `Nothing caught${what} in the ${range}.${watching ? ` ${watching}.` : ""}${rest}`;
  if (watching)
    return `Nothing caught yet. ${watching}: what ${many ? "they catch" : "it catches"} shows here.${rest}`;
  // where catches come from is Watch a band's, beside it, and the manual's
  return apart ? `Nothing caught yet.${rest}` : "Nothing caught yet.";
}

/** How often a frequency was caught: "once", "3 times". */
export const timesWords = (n: number) => (n === 1 ? "once" : `${n} times`);
