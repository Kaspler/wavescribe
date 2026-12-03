// Which part of an alert's quote a folded alert shows, and which words in it are marked: the
// words that matched, not only the opening of a long quote. Plain functions, so they can be
// tested without a page.

/** [start, end) in code points, as the server counts them. */
export type Span = [number, number];

/** A rule hit on the quoted utterance, as the server sends it with the utterance. */
interface HitLike {
  rule: string;
  alert?: number;
  spans: Span[];
}

/** What of an alert says where its words are (GET /api/v1/alerts, live alert events, a summary's
 * alerts): `spans` in the quote, a keyword's or the exact words a rule in words relied on;
 * `exact_words` false when that model gave none that are in the line. A server from before
 * either sends neither. */
export interface QuoteLike {
  id?: number;
  quote?: string;
  terms?: string[];
  kind?: string;
  spans?: unknown;
  exact_words?: boolean | null;
}

/** A quote longer than this many code points before its first match opens at the match. */
const OPENING = 90;
/** How much comes before the match when it does: enough to read it in context. */
const LEAD = 40;

const fold = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase();
const wordChar = /[\p{L}\p{N}]/u;
const space = /\s/u;

/** The spans of the utterance's hits that belong to this alert (or to the rules it names). */
export function alertSpans(hits: HitLike[], alertId: number, rules: string[]): Span[] {
  return hits
    .filter((h) => h.alert === alertId || rules.includes(h.rule))
    .flatMap((h) => h.spans)
    .sort((x, y) => x[0] - y[0]);
}

/** Spans in order, overlapping ones joined, each kept inside a text of `length` code points;
 * anything that isn't a span of it is left out. */
export function mergeSpans(spans: unknown, length: number): Span[] {
  if (!Array.isArray(spans)) return [];
  const ok = spans
    .filter(
      (s): s is Span =>
        Array.isArray(s) && s.length === 2 && Number.isInteger(s[0]) && Number.isInteger(s[1]),
    )
    .map(([a, b]): Span => [Math.max(0, a), Math.min(length, b)])
    .filter(([a, b]) => a < b)
    .sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  const out: Span[] = [];
  for (const [a, b] of ok) {
    const last = out[out.length - 1];
    if (last && a < last[1]) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out;
}

/** Where an alert's quote is marked: the server's own spans for it (a keyword's, or the exact
 * words a rule in words relied on), with the hits of the quoted utterance for this alert and the
 * rules it covers where that utterance is at hand (`said`, when its text is the quote). An alert
 * from before the server kept spans has its terms looked up instead; a rule in words never
 * does, so nothing is marked for it that the model didn't give. */
export function quoteSpans(
  a: QuoteLike,
  said?: { text: string; hits?: HitLike[] } | null,
  rules: string[] = [],
): Span[] {
  const quote = a.quote || "";
  if (!quote) return [];
  const length = Array.from(quote).length;
  const own = a.exact_words === false ? [] : Array.isArray(a.spans) ? a.spans : [];
  const fromLine =
    said && said.text === quote ? alertSpans(said.hits || [], a.id ?? -1, rules) : [];
  const marked = mergeSpans([...own, ...fromLine], length);
  if (marked.length || a.kind === "llm" || a.exact_words != null) return marked;
  return findTerms(quote, a.terms || []);
}

/** Said under a rule in words' alert when its model gave no exact words that are in the line
 * (`exact_words` false); nothing for any other alert. */
export const noExactWords = (a: QuoteLike): boolean => a.exact_words === false;

/** Where `terms` begin a word in `text`, ignoring case and accents, for when the utterance and
 * its hit spans aren't at hand. The rules match word stems, so this finds the usual forms (a term
 * and its plural) but can miss an inflected one; a trailing * in a term is dropped. */
export function findTerms(text: string, terms: string[]): Span[] {
  const chars = Array.from(text);
  const folded = chars.map(fold); // one entry per code point keeps the server's indices
  const out: Span[] = [];
  for (const term of terms) {
    const want = Array.from(fold(term.replace(/\*+$/, "").trim()));
    if (!want.length) continue;
    const joined = want.join("");
    for (let i = 0; i + want.length <= chars.length; i++) {
      if (i > 0 && wordChar.test(chars[i - 1])) continue;
      if (folded.slice(i, i + want.length).join("") !== joined) continue;
      let end = i + want.length;
      while (end < chars.length && wordChar.test(chars[end])) end++; // the whole word: "storm" marks "storms"
      out.push([i, end]);
      i = end;
    }
  }
  return out.sort((x, y) => x[0] - y[0]).filter((s, i, all) => !i || s[0] >= all[i - 1][1]);
}

/** Characters drawn about twice as wide as a Latin letter, counted twice for how far in a match
 * comes: a Chinese or Japanese line fills the folded lines in half as many characters. */
const wide = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}　-〿＀-￯]/u;
const width = (c: string) => (wide.test(c) ? 2 : 1);

/** Where a folded alert's text starts, in code points: at the beginning, unless the first match
 * comes late, then at a word a little before it. A script written without spaces (Chinese,
 * Japanese, Thai) has no word to start at, so it starts that far before the match. */
export function excerptStart(text: string, spans: Span[]): number {
  if (!spans.length) return 0;
  const chars = Array.from(text);
  const first = Math.min(...spans.map(([a]) => a));
  let before = 0;
  for (let k = 0; k < first && k < chars.length; k++) before += width(chars[k]);
  if (before <= OPENING) return 0;
  let back = first,
    lead = 0;
  while (back > 0 && lead < LEAD) lead += width(chars[--back]);
  let i = back;
  while (i < first && !space.test(chars[i - 1])) i++;
  return i < first || space.test(chars[first - 1]) ? i : back;
}

/** `text` cut into its marked and unmarked runs, in order: each mark a [start, end) span in code
 * points, with what it carries (a severity). A mark that overlaps an earlier one is left out. */
export function markParts<M>(
  text: string,
  marks: readonly (readonly [number, number, M])[],
): { text: string; mark: M | null }[] {
  const chars = Array.from(text); // the server counts code points, not UTF-16 units
  const out: { text: string; mark: M | null }[] = [];
  let pos = 0;
  for (const [a, b, m] of [...marks].sort((x, y) => x[0] - y[0])) {
    const from = Math.max(a, 0),
      to = Math.min(b, chars.length);
    if (from < pos || from >= to) continue;
    if (from > pos) out.push({ text: chars.slice(pos, from).join(""), mark: null });
    out.push({ text: chars.slice(from, to).join(""), mark: m });
    pos = to;
  }
  if (pos < chars.length || !out.length) out.push({ text: chars.slice(pos).join(""), mark: null });
  return out;
}
