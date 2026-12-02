// Which languages to offer when the person chooses one to translate into or to read a summary in.
// No language comes first by the program's choice: the person's own (the page's "Read in", then
// the browser's), then the ones their stations are translated into, then every other by its name.
import { firstThen, systemLanguages } from "./homeLanguage";
import { LANGS, langNameEn } from "./lang";
import { S } from "./live";
import { P } from "./prefs";

/** The languages this person's own system reads, offered first and never chosen for them. */
export const ownLanguages = (): string[] =>
  systemLanguages(typeof navigator === "undefined" ? [] : navigator.languages || [], P.lang);

/** Every language to offer, the person's own first. */
export function offerLanguages(): string[] {
  const used = S.stations.flatMap((s) => s.translate_to || []);
  const rest = [...LANGS].sort((a, b) => langNameEn(a).localeCompare(langNameEn(b)));
  return firstThen(ownLanguages(), [...new Set([...used, ...rest])]);
}
