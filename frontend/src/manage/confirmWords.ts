// What Wavescribe asks once per kind of radio (src/wavescribe/radio/confirmations.py), as the page
// shows it. The sentence a person confirms is always the server's (`says`), never worded here;
// this only reads a refusal for what it asks, and says who gave a confirmation and what taking
// one back stopped. Pure, so the node tests read it directly.

import type { KindNames, KindRules } from "../lib/kinds";
import { andWords } from "../lib/words";

export type Act = "listen" | "keep_more" | "send_out";
/** What a refusal asks (code `unconfirmed` or `acknowledge`), or a waiting line's: the kind, the
 * act and the sentence to confirm. */
export type Ask = { kind: string; act: Act; says: string };
export type Given = { at: number | null; by: string } | null;
/** `taking_back`: for each confirmation given, what taking it back does now, in the server's words
 * from its real behaviour and counts (null where it isn't given); `taking_back_count`: how much
 * that removes now, the number its DELETE answers as `count`. */
export type KindConfirmations = {
  name: string;
  acts: Partial<Record<Act, Given>>;
  says: Partial<Record<Act, string>>;
  taking_back?: Partial<Record<Act, string | null>>;
  taking_back_count?: Partial<Record<Act, number | null>>;
};
export type Confirmations = {
  kinds: Record<string, KindConfirmations>;
  waiting: Waiting[];
  /** Every kind's label, name and line, broadcast's included (lib/kinds.ts): the one name of a
   * kind anywhere; `kinds` holds only those that ask something. */
  kind_names?: KindNames;
  /** What may be done with each kind now and what is kept of it (lib/kinds.ts). */
  kind_rules?: KindRules;
};
/** `back_to_days`: the kind's default days, as the server writes them (a number, "keep" or "never"). */
export type Waiting = {
  kind: string;
  act: Act;
  line: string;
  back_to_days?: number | "keep" | "never" | null;
};

const ACTS: readonly string[] = ["listen", "keep_more", "send_out"];

/** The ask in a refusal's answer, wherever it came from (a policy, a station, a tuning); null when
 * it asks nothing, or doesn't say the sentence. */
export function askOf(data: unknown): Ask | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (d.code !== "unconfirmed" && d.code !== "acknowledge") return null;
  if (typeof d.kind !== "string" || typeof d.says !== "string" || !d.says) return null;
  const act =
    typeof d.act === "string" && ACTS.includes(d.act)
      ? (d.act as Act)
      : d.code === "acknowledge"
        ? "listen"
        : null;
  return act ? { kind: d.kind, act, says: d.says } : null;
}

/** The ask for one act on one kind, from the confirmations (its sentence as the server says it). */
export function askFor(c: Confirmations | null | undefined, kind: string, act: Act): Ask | null {
  const says = c?.kinds?.[kind]?.says?.[act];
  return says ? { kind, act, says } : null;
}

/** Whether listening to a kind asks first and isn't confirmed yet, as the confirmations view says
 * (a kind that asks nothing to listen to has no `listen` there: digital, broadcast). */
export function asksFirst(c: Confirmations | null | undefined, kind: string): boolean {
  const acts = c?.kinds?.[kind]?.acts;
  return !!acts && "listen" in acts && !acts.listen;
}

/** What each confirmation lets the kind do, as a short name beside it. */
export const ACT_WORDS: Record<Act, string> = {
  listen: "You may listen to it",
  keep_more: "You may keep more of it",
  send_out: "It may leave this Mac",
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Who gave a confirmation and when: "here, 29 Nov", "on the command line", "in the stations file". */
export function byWords(g: Given): string {
  if (!g) return "";
  const when = g.at
    ? (() => {
        const d = new Date(g.at * 1000);
        return `${d.getDate()} ${MONTHS[d.getMonth()]}`;
      })()
    : null;
  const who =
    g.by === "page"
      ? "here"
      : g.by === "cli"
        ? "on the command line"
        : g.by === "stations file"
          ? "in the stations file"
          : g.by === "earlier version"
            ? "in an earlier version"
            : g.by.startsWith("token ")
              ? "by a program with a token"
              : g.by;
  return when ? `${who}, ${when}` : who;
}

/** Whether the page can take it back: one the stations file gives is taken back only there. */
export const takeBackHere = (g: Given): boolean => !!g && g.by !== "stations file";

/** What taking one confirmation back does now, as the server says it; null from a server that
 * doesn't say. */
export const takingBack = (
  c: Confirmations | null | undefined,
  kind: string,
  act: Act,
): string | null => c?.kinds?.[kind]?.taking_back?.[act] || null;

/** How much taking one back removes now, as the server counted it when the view was read; null
 * from a server that doesn't count, where removal can't be ruled out. */
export const takingBackCount = (
  c: Confirmations | null | undefined,
  kind: string,
  act: Act,
): number | null => {
  const n = c?.kinds?.[kind]?.taking_back_count?.[act];
  return typeof n === "number" ? n : null;
};

/** The second press's button: it names removing only when something would be removed, or when the
 * server doesn't say. */
export const removeLabel = (count: number | null) =>
  count === 0 ? BACK_WORDS.plain : BACK_WORDS.remove;

/** Taking back keep-more removes what was kept of the kind: it asks a second press, after its
 * sentence. Listen and leave-this-Mac remove nothing, and take one press. */
export const asksTwice = (act: Act) => act === "keep_more";

export const BACK_WORDS = {
  once: "Take back",
  twice: "Take back…",
  lead: "If you take it back:",
  remove: "Take it back and remove what was kept",
  /** The second press when the server counts nothing to remove. */
  plain: "Take it back",
  leave: "Leave it",
  /** From a server that doesn't say what taking back does: the part that matters, and no more
   * (no time it doesn't give). */
  removes: "Taking it back removes what was kept of it under this confirmation.",
  fileOnly: "only the stations file takes it back",
};

/** A number of days kept, as the page says it ("keep" and "never" as the server writes them). */
export function daysWords(d: number | "keep" | "never" | null | undefined): string {
  if (d == null || d === "keep") return "as long as broadcast stations";
  if (d === 0 || d === "never") return "never";
  return d === 1 ? "1 day" : `${+d.toFixed(1)} days`;
}

/** The second choice beside a waiting line that has one: back to the default days. */
export const backLabel = (d: number | "keep" | "never" | null | undefined): string =>
  d == null ? "Back to the default" : `Back to ${daysWords(d)}`;

const count = (n: number, one: string, many: string) =>
  `${n === 1 ? "1" : n} ${n === 1 ? one : many}`;

/** What taking a confirmation back stopped (the answer's `stopped`), in one sentence. For leaving
 * this Mac, `said` is the answer's `taking_back`: what the server says taking it back does. */
export function stoppedWords(
  act: Act,
  stopped: Record<string, unknown> | null | undefined,
  said?: unknown,
): string {
  const s = stopped || {};
  if (act === "listen") {
    const stations = Array.isArray(s.stations) ? s.stations.length : 0;
    const tuned = Array.isArray(s.tuned) ? s.tuned.length : 0;
    const parts = [
      stations ? count(stations, "station", "stations") : "",
      s.ear ? "the ear" : "",
      tuned ? count(tuned, "receiver tuned by hand", "receivers tuned by hand") : "",
    ].filter(Boolean);
    return parts.length
      ? `Stopped ${andWords(parts)}. ${stations ? (stations === 1 ? "It stays" : "They stay") + " off until you confirm again." : ""}`.trim()
      : "Taken back. Nothing of it was playing.";
  }
  if (act === "keep_more") {
    // `text_days`: the days in effect after it (a kind whose keep-more is sound alone keeps its
    // own); `removes`: how much goes, as the server counted it. The lines removed take their sound
    // with them, so `sound` counts other lines, which stay without it. A find is said as what it
    // keeps everywhere else (found_line): its frequency and time.
    const t = s.text_days; // a number, "keep" or "never" (an older server: 0 or null)
    const d =
      t === "never"
        ? 0
        : t === "keep"
          ? null
          : typeof t === "number" || t === null
            ? (t as number | null)
            : undefined;
    const rm = (s.removes && typeof s.removes === "object" ? s.removes : {}) as Record<
      string,
      unknown
    >;
    const n = (k: string) => (typeof rm[k] === "number" ? (rm[k] as number) : 0);
    const gone = [
      n("lines")
        ? `${count(n("lines"), "line", "lines")} with ${n("lines") === 1 ? "its" : "their"} translations and sound`
        : "",
      n("sound")
        ? `the sound of ${count(n("sound"), n("lines") ? "more line" : "line", n("lines") ? "more lines" : "lines")}`
        : "",
      n("catches") ? count(n("catches"), "catch", "catches") : "",
      n("finds") ? `the frequency and time of ${count(n("finds"), "find", "finds")}` : "",
    ].filter(Boolean);
    const alerts = n("alerts")
      ? ` ${n("alerts") === 1 ? "1 alert keeps only that it was" : `${n("alerts")} alerts keep only that they were`} raised.`
      : "";
    const text =
      d === undefined
        ? ""
        : d === 0
          ? " Its text is no longer kept."
          : ` Its text is now kept ${daysWords(d)}.`;
    // Counted, and nothing to remove: said once, plainly (a server that doesn't count says nothing).
    const none =
      !gone.length && !alerts && s.removes && typeof s.removes === "object"
        ? " Nothing already kept is removed."
        : "";
    return `Its sound is no longer kept.${gone.length ? ` Within a minute this removes ${andWords(gone)}.` : ""}${none}${alerts}${text}`;
  }
  // Whether its alerts stop leaving too depends on the kind (amateur radio's still leave, without
  // the words), so the server's sentence is said; without one, only what holds for every kind.
  return typeof said === "string" && said.trim()
    ? said.trim()
    : "What is heard on it no longer leaves this Mac.";
}

/** A kind's row under What may go online (manage/WhereModels.tsx), as the server gives it: a kind
 * that can't be switched says where it always is (`fixed`); one that can, what its switch says
 * (`label`): going, waiting for its confirmation, or staying here. */
export function onlineWords(row: { switchable?: boolean; online?: boolean; waits?: boolean }): {
  fixed: string | null;
  label: string;
} {
  if (!row.switchable)
    return { fixed: row.online ? "Always goes" : "Stays on this Mac", label: "" };
  return {
    fixed: null,
    label: row.online ? "Goes" : row.waits ? "Waits for your confirmation" : "Stays here",
  };
}
