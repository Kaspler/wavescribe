// A receiver's trouble: what keeps it from sending, as the radio view says it (each receiver's
// `trouble`), what a screen reader is told of it, and when its lane stops asking for its
// waterfall. The server keeps a trouble until samples really come again, and looks again at a
// receiver in trouble by itself, whoever looks; so the page shows the trouble for as long as the
// view says it, and asks nothing of the receiver meanwhile. Pure functions, so they can be tested
// without a page; the words are in words.ts.

/** What keeps a receiver from sending: unplugged, held by another program ("busy"), open but
 * sending nothing while it is restarted ("stalled"), or ending without a word for another
 * reason ("failed"). */
export type Trouble = "unplugged" | "busy" | "stalled" | "failed";

const KINDS: readonly string[] = ["unplugged", "busy", "stalled", "failed"];

/** The server's `trouble`, or null for anything this page doesn't know. */
export const troubleOf = (x: unknown): Trouble | null =>
  typeof x === "string" && KINDS.includes(x) ? (x as Trouble) : null;

/** Another program holding a receiver, as far as the server can tell: its name, and whether it is
 * another Wavescribe. */
export interface HeldElsewhere {
  program: string | null;
  wavescribe: boolean;
}

/** The server's `held_elsewhere`: null when nothing else holds the receiver. */
export function heldOf(x: unknown): HeldElsewhere | null {
  if (!x) return null;
  if (typeof x !== "object") return { program: null, wavescribe: false };
  const o = x as Record<string, unknown>;
  const program = typeof o.program === "string" && o.program.trim() ? o.program.trim() : null;
  return { program, wavescribe: o.other_wavescribe === true };
}

/** What the server says of a receiver that tells its trouble. */
type Said = {
  trouble?: Trouble | null;
  held_elsewhere?: unknown;
  busy_code?: string | null;
  state?: string | null;
};

/** What keeps a receiver from sending, from what the server says of it: its `trouble`, else
 * another program seen holding it, which is "busy" too. Null: nothing. One the person set aside
 * for another program has none: another program holding it is what it was set aside for, so
 * `state` is read before `held_elsewhere`. */
export function seenTrouble(rx: Said): Trouble | null {
  if (rx.state === "set_aside") return null;
  return rx.trouble ?? (rx.held_elsewhere || rx.busy_code === "other_program" ? "busy" : null);
}

/** Troubles found this soon after the page first hears from the server were there as it opened:
 * the chips say them, and a screen reader isn't told. */
export const OPENING_MS = 5000;

/** What keeps each receiver in trouble from sending, by id; one not there has none. */
export type Troubles = Readonly<Record<string, Trouble>>;

/** The troubles the radio view says now (`seenTrouble` of each receiver listed): one starts, changes
 * and ends as the view says. The same object as `was` when nothing changed. */
export function troublesOf(was: Troubles, receivers: readonly (Said & { id: string })[]): Troubles {
  const now: Record<string, Trouble> = {};
  for (const rx of receivers) {
    const t = seenTrouble(rx);
    if (t) now[rx.id] = t;
  }
  const ids = Object.keys(now);
  return ids.length === Object.keys(was).length && ids.every((id) => was[id] === now[id])
    ? was
    : now;
}

/** What a screen reader is told when the troubles go from `was` to `now`: a receiver's sentence
 * once as it goes into trouble (or into another), and once that it is back; nothing while it
 * lasts. `listed`: the receivers there now (one taken away isn't back). */
export function troubleNews(
  was: Troubles,
  now: Troubles,
  listed: readonly string[],
  say: (id: string, t: Trouble) => string,
  back: (id: string) => string,
): string {
  const out: string[] = [];
  for (const id of [...new Set([...Object.keys(was), ...Object.keys(now)])].sort()) {
    const a = was[id],
      b = now[id];
    if (b && a !== b) out.push(say(id, b));
    else if (a && !b && listed.includes(id)) out.push(back(id));
  }
  return out.join(" ");
}
