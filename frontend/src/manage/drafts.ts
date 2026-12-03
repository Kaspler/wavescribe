// What an editor sends back: only what the person changed, and of a rule only what the server
// takes. Plain functions, so they can be tested without a page.

import { STATION_NAME_MAX } from "../lib/limits";

type Fields = Record<string, unknown>;

/** A station's name as a form is given it: a name filled in from elsewhere (a directory, a
 * station heard, what a station sends about itself) is cut to what /api/v1 takes, and the name
 * box takes no more (lib/limits.ts). */
export const stationName = (name: string): string =>
  Array.from(name).slice(0, STATION_NAME_MAX).join("");

/** Whether two values from the server, or from a form built in the same shape, say the same. */
export function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) && Array.isArray(b))
    return a.length === b.length && a.every((x, i) => same(x, b[i]));
  if (
    a &&
    b &&
    typeof a === "object" &&
    typeof b === "object" &&
    !Array.isArray(a) &&
    !Array.isArray(b)
  ) {
    const ka = Object.keys(a),
      kb = Object.keys(b);
    return ka.length === kb.length && ka.every((k) => same((a as Fields)[k], (b as Fields)[k]));
  }
  return false;
}

/** The fields of `draft` that differ from `saved`, as the draft has them. A station's change is
 * saved as an override of each field it names, so a field sent unchanged would read as "changed
 * here", and one the editor only carries (`acknowledge`, which may be true, a class or a list
 * of classes) could be rewritten in another form. */
export function changedFields(saved: Fields, draft: Fields): Fields {
  return Object.fromEntries(Object.entries(draft).filter(([k, v]) => !same(saved[k], v)));
}

/** What the server adds to a rule for the page; never saved back. A mute is set on its own
 * (lib/mutes.ts), not with the rule. */
const VIEW_ONLY = ["origin", "enabled", "languages", "muted", "muted_until"];

/** Empty, or the default the server assumes when the field is left out. */
const unset = (k: string, v: unknown) =>
  v === undefined ||
  v === null ||
  v === "" ||
  (Array.isArray(v) && !v.length) ||
  (typeof v === "object" && v !== null && !Array.isArray(v) && !Object.keys(v).length) ||
  (k === "verify" && v === false) ||
  (k === "unverified" && v === "lower") ||
  (k === "min_mentions" && v === 1) ||
  (k === "kind" && v === "keyword");

/** The rule to save, and the keys left out of it: the one being edited with the editor's fields
 * over it. A field the editor doesn't show passes through when the rule's kind takes it (`takes`,
 * the rules view's `rule_keys` for that kind); any other (a note in alerts.toml, a key from
 * another version) would have the rule refused, so it is left out and named in `dropped`, for
 * the page to say. Without `takes`, everything passes. A field emptied in the editor is left out,
 * so the server's default applies. `unverified` says what becomes of a match the model couldn't
 * check, so it goes only with `verify`: a rule whose check was switched off is saved without it,
 * which the server would otherwise refuse. */
export function ruleBody(
  saved: Fields | null,
  fields: Fields,
  takes?: readonly string[] | null,
): { body: Fields; dropped: string[] } {
  const out: Fields = { ...(saved || {}) };
  for (const k of VIEW_ONLY) delete out[k];
  for (const [k, v] of Object.entries(fields)) out[k] = v;
  for (const [k, v] of Object.entries(out)) if (unset(k, v)) delete out[k];
  if (!out.verify) delete out.unverified;
  const dropped = takes
    ? Object.keys(out)
        .filter((k) => !takes.includes(k))
        .sort()
    : [];
  for (const k of dropped) delete out[k];
  return { body: out, dropped };
}

/** Regular expressions typed one per line. */
export const lines = (text: string) =>
  text
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);

/** The words typed in a rule's "Words and phrases" box, comma-separated, as the suggestions are
 * asked for. */
export const boxWords = (text: string) =>
  text
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

/** The language the "Words and phrases" box takes its words in: the first of the person's own
 * (`own`, the page's "Read in", then the browser's), as its primary tag, the way rules key their
 * lists; null when none is known. */
export const boxLanguage = (own: readonly string[]): string | null =>
  own[0]?.split("-")[0].toLowerCase() || null;

/** A rule's word lists as they are saved, keyed by language: each language's list (one word per
 * line), with the words typed in the "Words and phrases" box added to the list of `yours`, the
 * box's language (`boxLanguage`). The box holds words in that language, so that is where they
 * match; with no language of theirs known, the box only feeds the suggestions. */
export function savedTerms(
  lists: Record<string, string>,
  box: string,
  yours: string | null,
): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  const add = (lang: string, words: string[]) => {
    if (words.length) out[lang] = [...new Set([...(out[lang] || []), ...words])];
  };
  for (const [lang, text] of Object.entries(lists)) add(lang, lines(text));
  if (yours) add(yours, boxWords(box));
  return out;
}

/** The box's placeholder, naming the language its words are saved in. `name` names a language
 * for the person. */
export const boxPlaceholder = (yours: string | null, name: (lang: string) => string) =>
  `Words in ${yours ? name(yours) : "your language"}, comma-separated`;

/** Said first under the box: where its words are listened for; null when they aren't saved. */
export const boxHeard = (yours: string | null, name: (lang: string) => string) =>
  yours ? `Listened for as typed on stations in ${name(yours)}.` : null;

/** Whether a rule of words would be saved with nothing to listen for, which the server refuses:
 * no word in any list, no ready-made topic and no pattern. */
export const needsWords = (
  terms: Record<string, string[]>,
  topics: readonly string[],
  regex: readonly string[],
) => !Object.keys(terms).length && !topics.length && !regex.length;
