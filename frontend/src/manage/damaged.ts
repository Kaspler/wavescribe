// Files that couldn't be read as Wavescribe started (the server's damaged.py, `damaged_files` in
// every hub status): Health lists them in the server's own words. Plain functions, so the tests
// run them without a browser.

/** One file, as the server notes it: its sentence (`said`) already says what it means and what to
 * do; `by_hand`: a file a person writes, left as it is until it is corrected; `copy`: where a
 * file Wavescribe writes was set aside before it started afresh. */
export interface DamagedFile {
  file: string;
  /** The file in words ("the settings file"); absent from an older server. */
  name?: string;
  said: string;
  by_hand: boolean;
  copy: string | null;
  /** What setting it aside asks again, in this order: setup, terms, confirmations, licences. */
  asks_again?: string[];
  at: number;
}

export type Again = "setup" | "terms" | "confirmations" | "licences";

/** Each place asked again, in words and where it is, for Health's line under a file. */
export const AGAIN: Record<Again, [string, string]> = {
  setup: ["the first start", "#/start"],
  terms: ["the terms", "#/terms"],
  confirmations: ["your confirmations", "#/settings/storage"],
  licences: ["the licences you accepted", "#/settings/languages"],
};

const and = (l: string[]) =>
  l.length < 2 ? l.join("") : `${l.slice(0, -1).join(", ")} and ${l[l.length - 1]}`;

/** Why the page asks something again, from the files set aside at start that ask it: "asked
 * again because the settings file couldn't be read at start". Null where none does, or the
 * server doesn't say which (an older one): then the page says nothing of it. */
export function askedAgain(v: unknown, what: Again): string | null {
  const names = damagedRows(v)
    .filter((f) => Array.isArray(f.asks_again) && f.asks_again.includes(what))
    .map((f) => f.name || f.file);
  return names.length
    ? `asked again because ${and([...new Set(names)])} couldn't be read at start`
    : null;
}

/** A file's places asked again, known ones only, in the server's order. */
export const againOf = (f: DamagedFile): Again[] =>
  (f.asks_again ?? []).filter((a): a is Again => a in AGAIN);

/** The rows Health shows, from the status (anything else: none): a person's files first, since
 * they stay wrong until corrected, then the files set aside, each group oldest first. */
export function damagedRows(v: unknown): DamagedFile[] {
  if (!Array.isArray(v)) return [];
  const rows = v.filter(
    (f): f is DamagedFile =>
      !!f &&
      typeof f === "object" &&
      typeof f.file === "string" &&
      typeof f.said === "string" &&
      !!f.said,
  );
  return [...rows.filter((f) => f.by_hand), ...rows.filter((f) => !f.by_hand)];
}
