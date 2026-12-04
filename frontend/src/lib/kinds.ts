// The kinds of radio as the server names them (one table: radio/confirmations.py), the only names
// a kind has on the page: `label`, the short title for rows, cards and lists; `name`, as it stands
// in a sentence; `words`, what it covers in one line. Served as `kind_names` in /api/state and in
// the confirmations view. The page names no kind itself: a server without the table shows the
// kind's id. Pure, so the node tests read it directly.

export interface KindName {
  label: string;
  name: string;
  words?: string | null;
  warning?: string | null;
}
export type KindNames = Record<string, KindName>;

/** Everything the page says of a kind, from the table it has: `names` is /api/state's kind_names
 * (S.kindNames, on any device) or the confirmations view's (on this machine). `fallback`: an
 * older server's in-sentence name for it (the confirmations' own). The one reader of the table:
 * every page that names a kind goes through this or the three below. */
export function kindOf(
  names: KindNames | null | undefined,
  kind: string,
  fallback?: string | null,
): { label: string; name: string; words: string | null } {
  return {
    label: kindLabel(names, kind, fallback),
    name: kindName(names, kind, fallback),
    words: kindWords(names, kind),
  };
}

/** A kind's title for a row, a card or a list. `fallback`: an older server's name for it (the
 * confirmations' own), given a capital as a title. */
export function kindLabel(
  names: KindNames | null | undefined,
  kind: string,
  fallback?: string | null,
): string {
  const label = names?.[kind]?.label;
  if (label) return label;
  const name = fallback || kind;
  return name.charAt(0).toUpperCase() + name.slice(1);
}

/** A kind's name inside a sentence. */
export function kindName(
  names: KindNames | null | undefined,
  kind: string,
  fallback?: string | null,
): string {
  return names?.[kind]?.name || fallback || kind;
}

/** What a kind covers, in the server's one line; null where it gives none. */
export function kindWords(names: KindNames | null | undefined, kind: string): string | null {
  return names?.[kind]?.words || null;
}

/** A kind's plain warning, the line beside its tick: what the law may say where you live and
 * what to check. Null where the server gives none. */
export function kindWarning(names: KindNames | null | undefined, kind: string): string | null {
  return names?.[kind]?.warning || null;
}

/** The kind's warning a tick carries above it until it is given, where its place doesn't show its
 * own (`warning` false); null otherwise. */
export function tickWarning(
  names: KindNames | null | undefined,
  kind: string,
  warning: boolean,
  given: boolean,
): string | null {
  return warning && !given ? kindWarning(names, kind) : null;
}

// -- what may be done with a kind, and what is kept of it ----------------------------------------
// `kind_rules`, beside kind_names in /api/state and the confirmations view (radio/confirmations.py):
// the page holds no set of kinds of its own, so what it offers for a kind, and what it says is
// kept, come from here.

export type KindAct = "add" | "hear" | "scan" | "watch" | "ear" | "caught";
/** `now`: may it be done now; `after`: the confirmation that opens it, else null; `fact`: why it
 * can't be, whatever is confirmed, else null; `setting`: where one of the person's own settings
 * closes it now, the sentence that says so and where to change it, else null. */
export interface KindOffer {
  now: boolean;
  after: "listen" | "keep_more" | null;
  fact: string | null;
  setting?: string | null;
  /** The server's note said beside the act where it is open (hear on digital radio: what it will
   * sound like); none elsewhere. */
  note?: string | null;
}
/** A kind's days as the server writes them: a number of days (more than 0), "keep" (as long as
 * the store keeps any text) or "never" (nothing kept). An older answer said 0 and null. */
export type KeptDays = number | "keep" | "never";

/** A kind's days as a number to compare or count with: "never" 0, "keep" (or none said) null. */
export function daysOf(d: KeptDays | null | undefined): number | null {
  if (d === "never") return 0;
  return typeof d === "number" ? d : null;
}

export interface KindKept {
  line: string;
  days: KeptDays | null;
  sound: boolean;
  leaves: boolean;
  /** How long the frequency and time of this kind's finds are kept, in a sentence; null where `line` says it. */
  found_line?: string | null;
}
/** `marks_quiet`: its marks show only as seen on the dial now, never as found, until listening to
 * it is confirmed. */
export interface KindRule {
  offers?: Partial<Record<KindAct, KindOffer>>;
  kept?: KindKept;
  fact?: string | null;
  marks_quiet?: boolean;
}
export type KindRules = Record<string, KindRule>;

/** What the server says of one act for a kind; null where it says nothing (an older server). */
export function offerOf(
  rules: KindRules | null | undefined,
  kind: string,
  act: KindAct,
): KindOffer | null {
  return rules?.[kind]?.offers?.[act] ?? null;
}

/** Whether anything of a kind can ever be heard: now, or once a confirmation opens it. False only
 * where the server says neither (Wavescribe has no decoder for it); a server without the rules
 * says nothing, so the page keeps what it showed: true. */
export function heardEver(rules: KindRules | null | undefined, kind: string): boolean {
  const o = offerOf(rules, kind, "hear");
  return o ? o.now || o.after != null : true;
}

/** Whether an act may be done on a kind now, with no tick; false where the server says nothing. */
export function openNow(
  rules: KindRules | null | undefined,
  kind: string | null | undefined,
  act: KindAct,
): boolean {
  return !!kind && offerOf(rules, kind, act)?.now === true;
}

/** Whether an act is offered on a kind at all: now, or behind the confirmation that opens it (the
 * person's own tick, where the act is); false where a fact rules it out or the server says nothing. */
export function offered(
  rules: KindRules | null | undefined,
  kind: string | null | undefined,
  act: KindAct,
): boolean {
  const o = kind ? offerOf(rules, kind, act) : null;
  return !!o && !o.fact && (o.now || o.after != null);
}

/** A kind's fact, said in place of what it rules out whatever is confirmed ("Wavescribe doesn't
 * decode digital radio: it shows that a signal is there."); null where it has none. */
export function kindFact(
  rules: KindRules | null | undefined,
  kind: string | null | undefined,
): string | null {
  return (kind && rules?.[kind]?.fact) || null;
}

/** What is kept of a kind, whole: its line, how many days ("never": nothing; "keep": as long as the
 * store keeps it), its sound, whether it may leave this Mac; null where the server says nothing. */
export function keptOf(
  rules: KindRules | null | undefined,
  kind: string | null | undefined,
): KindKept | null {
  return (kind && rules?.[kind]?.kept) || null;
}

/** What is kept of a kind, in the server's one line ("Words kept 7 days", "Frequency and time of
 * each find kept", "Shown live · nothing kept"); null where it gives none. */
export function keptLine(rules: KindRules | null | undefined, kind: string): string | null {
  return rules?.[kind]?.kept?.line || null;
}

/** How long where a kind's finds were heard is kept (frequency and time), the server's sentence. */
export function foundLine(rules: KindRules | null | undefined, kind: string): string | null {
  return rules?.[kind]?.kept?.found_line || null;
}

/** The kinds an act is offered for, in the server's order: `now`, those it may be done for now;
 * `after`, those a confirmation opens, with that act. A kind with neither (a fact says why) is
 * in neither list. Null where the server gives no rules. */
export function kindsFor(
  rules: KindRules | null | undefined,
  act: KindAct,
): { now: string[]; after: { kind: string; act: "listen" | "keep_more" }[] } | null {
  if (!rules) return null;
  const now: string[] = [],
    after: { kind: string; act: "listen" | "keep_more" }[] = [];
  for (const [kind, rule] of Object.entries(rules)) {
    const o = rule?.offers?.[act];
    if (o?.now) now.push(kind);
    else if (o?.after) after.push({ kind, act: o.after });
  }
  return { now, after };
}
