// A station's translations its translator lacks (the stations view's translate_to_missing): some
// of them, or all of them; and all of them for want of any translation model, which the row says
// as "translations wait for a model". Plain functions with no imports, tested without a page.

// As lib/lang.ts says it: one language whatever its region.
const primary = (t: string | null | undefined) =>
  (t || "").replace("_", "-").split("-")[0].toLowerCase();
const sameLang = (a: string | null | undefined, b: string | null | undefined) =>
  !!a && !!b && primary(a) === primary(b);

export interface Translating {
  language: string;
  translate?: boolean;
  translate_to?: string[];
  translate_to_missing?: string[];
  /** The translator it would use; none when no translation model is downloaded. */
  mt_model?: string | null;
  listen_only?: boolean;
}

/** The languages it is translated into: not its own, and none when translating is off. */
export const intoOthers = (s: Translating): string[] =>
  s.translate === false ? [] : (s.translate_to || []).filter((t) => !sameLang(t, s.language));

/** None missing, some, or all of them. */
export function missingShare(s: Translating): "none" | "some" | "all" {
  const missing = s.translate_to_missing || [];
  if (!missing.length || s.listen_only) return "none";
  return intoOthers(s).every((t) => missing.some((m) => sameLang(m, t))) ? "all" : "some";
}

/** The row's tag: null when nothing is missing. */
export function missingTag(s: Translating): string | null {
  const share = missingShare(s);
  if (share === "none") return null;
  if (share === "some") return "some translations missing";
  return s.mt_model ? "translations missing" : "translations wait for a model";
}
