// Which languages the alert rules have words for, in Settings → Alerts' words: each keyword
// rule's `languages` and the rules view's `uncovered` (the running stations' languages no
// keyword rule that is on has words for). Plain functions, so they can be tested without a page;
// the names of languages and stations come in from the page.

/** A language no keyword rule has words for, with the running stations that speak it. */
export interface Uncovered {
  language: string;
  stations: string[];
}

/** What a keyword rule's quiet line says about its languages: "Matches: Portuguese, Spanish".
 * `languages` is the rules view's: primary subtags, [] for none, null for a rule with a pattern,
 * which matches in any language. Nothing (null) from a server that doesn't say. */
export function matchesLine(
  languages: string[] | null | undefined,
  lang: (tag: string) => string,
): string | null {
  if (languages === undefined) return null;
  if (languages === null) return "Matches: any language";
  if (!languages.length) return "Matches: no language yet";
  return `Matches: ${languages.map(lang).join(", ")}`;
}

/** One line per uncovered language: what it says before its actions, the words of the action
 * that adds words in it, and whether "or use a rule in words" follows (not while no model can
 * read for such a rule: the rules view's `llm.code` is "no_llm"). `sentence`: the whole line as
 * text. */
export interface CoverLine {
  language: string;
  lead: string;
  add: string;
  words: boolean;
  sentence: string;
}

export function uncoveredLines(
  uncovered: Uncovered[] | null | undefined,
  llmCode: string | null | undefined,
  lang: (tag: string) => string,
  station: (id: string) => string,
): CoverLine[] {
  const words = llmCode !== "no_llm";
  return (uncovered || [])
    .filter((u) => u.language)
    .map((u) => {
      const name = lang(u.language);
      const ids = u.stations || [];
      const who = ids.length
        ? ` (${station(ids[0])}${ids.length > 1 ? `, and ${ids.length - 1} more` : ""})`
        : "";
      const lead = `No keyword rule matches ${name} yet${who}.`;
      const add = `Add words in ${name}`;
      return {
        language: u.language,
        lead,
        add,
        words,
        sentence: `${lead} ${add}${words ? ", or use a rule in words" : ""}.`,
      };
    });
}

/** Said while a word rule is made, as soon as it has words: the stations' languages it has none
 * for yet, since matching never translates. Null when there is nothing to say: no words yet, a
 * pattern (patterns match in any language), or every station's language has words. `covered`:
 * the languages with words typed or a chosen word list. */
export function wordsGap(
  stationLangs: string[],
  covered: string[],
  anyLanguage: boolean,
  lang: (tag: string) => string,
): string | null {
  if (anyLanguage || !covered.length) return null;
  const have = new Set(covered);
  const gap = [...new Set(stationLangs)].filter((l) => l && l !== "auto" && !have.has(l));
  if (!gap.length) return null;
  const names = gap.map(lang);
  const list =
    names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
  const who = names.length > 1 ? "stations speaking them" : `${names[0]} stations`;
  return `It matches only in the languages it has words for: none yet in ${list}, so ${who} won't match it. Suggest in each language can fill them.`;
}
