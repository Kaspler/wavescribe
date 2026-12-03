// A new rule's id, made from what it listens for: its first few words, lowercased, without
// accents, joined by dashes, and unlike any rule already there. It can be changed under Advanced.

/** An id for a new rule of `kind` from `text`, the words or description it was given. */
export function ruleId(text: string, kind: string, taken: readonly string[]): string {
  const words =
    text
      .normalize("NFKD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .match(/[a-z0-9]+/g) || [];
  let base = "";
  for (const w of words) {
    const next = base ? `${base}-${w}` : w;
    if (next.length > 32) break;
    base = next;
    if (base.split("-").length >= 4) break;
  }
  if (!base) base = kind === "llm" ? "described" : kind === "keyword" ? "words" : kind;
  let id = base;
  for (let n = 2; taken.includes(id); n++) id = `${base}-${n}`;
  return id;
}

/** A rule's name as the server takes one (rules/__init__.py's `_RULE_ID`): a lowercase letter or
 * digit, then up to 40 more of those, dashes or underscores. The form's field has it as its
 * pattern. */
export const RULE_NAME = "[a-z0-9][a-z0-9_\\-]{0,40}";

/** Whether `id` is a name the server takes for a rule. */
export const ruleNamed = (id: string) => new RegExp(`^${RULE_NAME}$`).test(id);
