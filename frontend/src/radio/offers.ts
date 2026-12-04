// What Radio offers for each kind of radio, read from the server's one table (`kind_rules`,
// lib/kinds.ts) and never from a set of kinds of the page's own. Nothing a person can confirm is
// forbidden to them: an act is open now, or open behind its kind's tick (the server's sentence
// and the kind's warning, right where the act is, never ticked for them), or ruled out by a fact
// said in its place (digital radio has no decoder here). Pure, so the node tests read it directly.
import {
  daysOf,
  type KeptDays,
  type KindAct,
  type KindOffer,
  type KindRule,
  keptOf,
  offerOf,
} from "../lib/kinds";

/** Each kind's rule as the page has it: the radio view's policies (words.ts policiesOf: the rule,
 * with the sentences of the confirmations not given yet and the kind's warning), or /api/state's
 * table alone (S.kindRules) on a page without the radio view. */
export type Rules = Readonly<
  Record<
    string,
    KindRule & { says?: Readonly<Record<string, string>> | null; warning?: string | null }
  >
>;

/** The kind the server gives to anything no band plan lists (radio/bandplan.py privacy_of): a
 * frequency off every band is read as that kind's. */
export const UNLISTED = "private";

const NONE: KindOffer = { now: false, after: null, fact: null };
/** One act on one kind, as the table says it; a kind or an act it doesn't carry: not offered. */
const at = (
  rules: Rules | null | undefined,
  cls: string | null | undefined,
  act: KindAct,
): KindOffer => (cls ? offerOf(rules, cls, act) : null) ?? NONE;

/** The server's note beside Hear it for a kind (digital radio: what it will sound like); null
 * for none. Off the band plan, as the kind of what no plan lists. */
export const hearNote = (rules: Rules | null | undefined, cls: string | null | undefined) =>
  at(rules, cls ?? UNLISTED, "hear").note || null;

/** How the page offers an act on a kind: `open`, offered now; `tick`, offered behind the kind's
 * tick, with the server's sentence for the confirmation it waits for and the kind's warning;
 * `fact`, not offered, its fact said in its place; `none`, not offered and nothing to say (a kind
 * the table doesn't carry, or a confirmation given that something else still holds). */
export type Offering =
  | { state: "open" }
  | { state: "tick"; after: string; says: string; warning: string | null }
  | { state: "fact"; fact: string }
  | { state: "none" };

export function offering(
  rules: Rules | null | undefined,
  cls: string | null | undefined,
  act: KindAct,
): Offering {
  const o = at(rules, cls, act),
    r = cls ? rules?.[cls] : undefined;
  if (o.now) return { state: "open" };
  if (o.fact) return { state: "fact", fact: o.fact };
  const says = o.after ? r?.says?.[o.after] : null;
  return o.after && says
    ? { state: "tick", after: o.after, says, warning: r?.warning ?? null }
    : { state: "none" };
}

/** Whether what is found of a kind stays quiet on the dial (seen, never lit or New), as the server
 * keeps its marks (radio/marking.py): the table's `marks_quiet`, until listening to it is
 * confirmed; and a kind the table doesn't carry. */
export function quiet(rules: Rules | null | undefined, cls: string | null | undefined): boolean {
  const r = cls ? rules?.[cls] : undefined;
  return r ? r.marks_quiet === true : true;
}

/** Where one of the person's own settings closes an act on a kind now (private radio's Caught on
 * the air once keeping more is ticked but its words are kept no days): the server's sentence,
 * which says where to change it; else null. Never a fact, never a tick. */
export const settingOf = (
  rules: Rules | null | undefined,
  cls: string | null | undefined,
  act: KindAct,
): string | null => at(rules, cls, act).setting || null;

/** Where the settings of what's kept are (Settings, Storage and privacy), as a setting's sentence
 * names them. */
export const WHATS_KEPT = "What's kept";
/** A setting's sentence around its last "What's kept", which the page makes the way there; null
 * where it doesn't name it. */
export function settingParts(says: string): [string, string] | null {
  const i = says.lastIndexOf(WHATS_KEPT);
  return i < 0 ? null : [says.slice(0, i), says.slice(i + WHATS_KEPT.length)];
}

/** "seen" for what stays quiet, "found" for the rest. */
export const foundWord = (rules: Rules | null | undefined, cls: string | null | undefined) =>
  quiet(rules, cls) ? "seen" : "found";

/** Whether nothing of a kind is kept now (the table's days, else the policy's `text_days`, in the
 * radio view, are "never"): its words, where it has any, are only shown as they come, and where and when
 * each find was made lasts only until Wavescribe stops. */
export function keptNothing(
  rules:
    | (Rules & Readonly<Record<string, { text_days?: KeptDays | null } | undefined>>)
    | null
    | undefined,
  cls: string | null | undefined,
): boolean {
  const k = keptOf(rules, cls);
  return k ? daysOf(k.days) === 0 : !!cls && daysOf(rules?.[cls]?.text_days) === 0;
}
