// What a new radio station's request says of the language spoken there. A plain function, so it
// can be tested without a page.
import { bandAt, type DialBand } from "./dial";

/** What the language field says while Detect it is ticked: what detecting takes, then the band's
 * own note where the server gives one (`auto_note`, below 30 MHz). */
export const DETECT =
  "Needs a model that tells languages apart (Whisper) and is slower than a known language.";
export const detectHint = (autoNote?: string | null): string => {
  const note = autoNote?.trim();
  return note ? `${DETECT} ${note}` : DETECT;
};

/** A kept station's band's note on leaving the language to be detected, from the server's bands:
 * at its first frequency; null off every band, where the band has none, or for a stream. */
export function autoNoteAt(
  bands: readonly (DialBand & { auto_note?: string | null })[] | null | undefined,
  s: { mhz?: number[] | null; fm_mhz?: number[] | null },
): string | null {
  const f = (s.mhz || s.fm_mhz || [])[0];
  if (typeof f !== "number" || !bands?.length) return null;
  return bandAt([...bands], f)?.auto_note?.trim() || null;
}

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
