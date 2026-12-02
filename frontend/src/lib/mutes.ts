// Muting a rule for a while (POST /api/manage/rules/<id>/mute; alerts/mute.py on the server): its
// alerts are still written down and listed, marked muted, and none is announced or sent. Each
// rule in GET /api/manage/rules says `muted` and `muted_until` (epoch seconds; null while muted
// means until it is switched back on). No event says when a mute ends, so the page counts to the
// end itself and asks again. Plain functions, so they can be tested without a page.

export type MuteChoice = "hour" | "tomorrow" | "until_unmuted";

/** The three ways to mute, in the words of the rule's menu, the shortest first. */
export const MUTE_CHOICES: { value: MuteChoice; title: string }[] = [
  { value: "hour", title: "Mute for an hour" },
  { value: "tomorrow", title: "Mute until tomorrow morning" },
  { value: "until_unmuted", title: "Mute until I switch it back on" },
];

/** What muting does, said where it is chosen. */
export const MUTE_SAYS =
  "Its alerts are still written down and listed as muted. Nothing is announced or sent.";

/** "Tomorrow morning" is the next 07:00 on this Mac's clock, as the server counts it. */
export const MORNING_HOUR = 7;
const HOUR_S = 3600;

/** The next 07:00 after `now` (epoch seconds), local time: 01:00 gives 07:00 the same day. */
export function nextMorning(now: number): number {
  const d = new Date(now * 1000);
  d.setHours(MORNING_HOUR, 0, 0, 0);
  if (d.getTime() <= now * 1000) d.setDate(d.getDate() + 1); // the date, not 24 h: a clock change keeps 07:00
  return d.getTime() / 1000;
}

/** When a mute chosen at `now` would end (epoch seconds), or null for "until switched back on". */
export const muteEnd = (choice: MuteChoice, now: number): number | null =>
  choice === "hour" ? now + HOUR_S : choice === "tomorrow" ? nextMorning(now) : null;

/** A rule as the rules view gives it, as far as muting goes. */
export interface Mutable {
  id?: string;
  muted?: boolean;
  muted_until?: number | null;
}

/** Whether the server can mute this rule: one from before muting says nothing of it. */
export const canMute = (r: Mutable): boolean => typeof r.muted === "boolean";

/** Whether the rule is muted at `now`: a mute whose time has passed is over, as on the server,
 * even before the page has asked again. */
export const isMuted = (r: Mutable, now: number): boolean =>
  !!r.muted && (r.muted_until == null || r.muted_until > now);

/** A rule's mute in words: "Muted until 07:00", or "Muted" until it is switched back on. `clock`
 * writes a time of day (lib/time.ts, hm). */
export const mutedWords = (
  until: number | null | undefined,
  clock: (t: number) => string,
): string => (until == null ? "Muted" : `Muted until ${clock(until)}`);

/** Under each way to mute in the menu, when it would end ("Until 15:40"); nothing for the one
 * that lasts until switched back on. */
export function choiceLine(
  choice: MuteChoice,
  now: number,
  clock: (t: number) => string,
): string | null {
  const end = muteEnd(choice, now);
  return end == null ? null : `Until ${clock(end)}`;
}

/** The soonest end still ahead of `now` (epoch seconds) among the muted rules, or null. */
export function nextMuteEnd(
  rules: readonly Mutable[] | null | undefined,
  now: number,
): number | null {
  let soonest: number | null = null;
  for (const r of rules || []) {
    const t = r.muted ? r.muted_until : null;
    if (typeof t === "number" && t > now && (soonest == null || t < soonest)) soonest = t;
  }
  return soonest;
}

/** setTimeout's longest wait; a later end is waited for in steps. */
const MAX_WAIT_MS = 2 ** 31 - 1;
/** After the end, a moment more, so the server's clock has passed it too. */
const AFTER_MS = 1000;

interface Timers {
  setTimeout: (fn: () => void, ms: number) => unknown;
  clearTimeout: (id: never) => void;
}

/** Calls `onEnd` once the soonest mute among `rules` has ended (a second after it), so the page
 * can ask again; returns what cancels it. Nothing is waited for when no mute has an end. */
export function whenMuteEnds(
  rules: readonly Mutable[] | null | undefined,
  onEnd: () => void,
  now: () => number = Date.now,
  timers: Timers = globalThis as unknown as Timers,
): () => void {
  let id: unknown = null;
  const wait = () => {
    const end = nextMuteEnd(rules, now() / 1000);
    if (end == null) return;
    const ms = end * 1000 + AFTER_MS - now();
    id =
      ms > MAX_WAIT_MS
        ? timers.setTimeout(wait, MAX_WAIT_MS)
        : timers.setTimeout(onEnd, Math.max(0, ms));
  };
  wait();
  return () => {
    if (id != null) timers.clearTimeout(id as never);
  };
}
