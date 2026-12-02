// What a new radio station's request says of the language spoken there. A plain function, so it
// can be tested without a page.

/** What a request says of the language spoken: one language, or "auto" for the speech model to
 * tell each line's, with the languages it mostly is when the person gave any. `languages` goes
 * with "auto" only: the server refuses it beside one language. */
export function spokenFields(
  lang: string,
  languages: string[] = [],
): { language: string; languages?: string[] } {
  const language = lang.trim();
  return language === "auto" && languages.length ? { language, languages } : { language };
}
