// What's kept of each kind of radio (Settings → Radio, manage/Radio.tsx): which kinds have a row,
// the choices of how long each kind's text is kept, what a row says under its choice, and the
// sentence at the table's foot. Plain functions, so they can be tested without a page.
import { daysOf, foundLine, heardEver, keptLine, type KindRules } from "../lib/kinds";

/** The table's columns. */
export const KEPT_COLS = [
  { label: "Kind of radio" },
  { label: "Kept for" },
  { label: "Audio kept" },
  { label: "Leaves this machine" },
];

/** Every kind the server keeps a policy for, in its order, but broadcast: its row is the fixed one
 * above the others ("Like any station"). The page holds no list of kinds of its own. */
export const keptKinds = (policies: Record<string, unknown> | null | undefined): string[] =>
  Object.keys(policies ?? {}).filter((c) => c !== "broadcast");

const KEEP: [string, string][] = [
  ["never", "Never: shown live only"],
  ["1", "1 day"],
  ["3", "3 days"],
  ["7", "7 days"],
  ["30", "30 days"],
  ["keep", "Like broadcast stations"],
];

const days = (n: number) => (n === 1 ? "1 day" : `${+n.toFixed(1)} days`);

/** A kind's days as the server writes them and the choice writes them back: a number of days,
 * "keep" (as long as broadcast stations' text, null) or "never" (0); never 0 itself. */
export const daysValue = (d: number | null): number | "keep" | "never" =>
  d === null ? "keep" : d === 0 ? "never" : d;

/** The choice's value read back as the server takes it: "keep", "never" or a number of days. */
export const chosenDays = (value: string): number | "keep" | "never" =>
  value === "keep" || value === "never" ? value : +value;

/** One kind's row: what is chosen now (`value`) among its choices (`options`, with the server's
 * own number of days added where it isn't one of them), whether anything of it is ever heard
 * (`hearable`: else no sound switch, and Never keeps where and when it was found, so it reads
 * "Not kept" rather than "shown live only"), and the server's lines under the choice: what is
 * kept (`line`) and how long where its finds were heard is kept (`found`). */
export function keptRow(
  rules: KindRules | null | undefined,
  cls: string,
  textDays: unknown,
): {
  value: string;
  options: [string, string][];
  hearable: boolean;
  line: string | null;
  found: string | null;
} {
  const d = daysOf(typeof textDays === "number" || textDays === "never" ? textDays : null);
  const value = String(daysValue(d));
  const hearable = heardEver(rules, cls);
  const keep = hearable
    ? KEEP
    : KEEP.map(([k, l]): [string, string] => [k, k === "never" ? "Not kept" : l]);
  const options =
    keep.some(([k]) => k === value) || d === null
      ? keep
      : [...keep, [value, days(d)] as [string, string]];
  return {
    value,
    options,
    hearable,
    line: keptLine(rules, cls),
    found: foundLine(rules, cls),
  };
}

/** The sentence at the table's foot: changes apply at once; where private radio was found only
 * for a server whose rows don't say it (no kind's found line); what leaving this machine covers. */
export function keptFoot(rules: KindRules | null | undefined, kinds: string[]): string {
  return [
    "Changes apply at once, also to what's already kept: a shorter time removes older text within a minute.",
    ...(kinds.some((c) => foundLine(rules, c))
      ? []
      : [
          'Where private radio was found is kept as long as its text: with "Never", only until Wavescribe stops, and choosing "Never" again removes what was saved of it at once.',
        ]),
    '"Leaves this machine" covers the text feed, webhooks, mesh messages and other Wavescribes following this one. An alert carries what was said where that kind\'s text is kept.',
  ].join(" ");
}
