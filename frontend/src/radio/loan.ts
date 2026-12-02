// A receiver lent to what you hear: where no window holds the frequency, the server's ear borrows
// one that can tune there (radio/ear.py): one that stops nothing first, then the one that stops
// least, then the nearest. One that stops something (stations written, watches, alerts that need
// them) is asked for first, unless the person said "always"; it goes back when listening ends.
// Staying is its own act (Keep receiver here), and while it is lent, a move of it is refused.
// Looking is a loan too: a receiver moved by its handle, its keys or a click goes there to look,
// under the same rules and the same one remembered answer, and goes back with Send it back or
// when a listen starts on another receiver; Keep it here makes it a move of its own.
// Every name the server gives this, in one place, so that a name changed there is one edit here.

/** The server's names: the fields a hear asks with, the codes it refuses with, its view's field,
 * the keep call and the setting. */
export const LOAN = {
  /** Hear: go ahead although taking the receiver stops something. */
  take: "take",
  /** Hear: stop the look around or scan that holds the only receiver that reaches it. */
  stopLook: "stop_look",
  /** Refused: taking the one receiver that reaches it would stop something (`would_stop`). */
  wouldStop: "would_stop",
  /** Refused: only a receiver busy looking around or scanning reaches it (`left_s`). */
  looking: "looking",
  /** Refused: only a receiver the hand tuner, a setup check or another program holds reaches it
   * (`holder`); also a move of a receiver while it is lent. */
  held: "held",
  /** Refused: Keep receiver here with nothing lent. */
  noLoan: "no_loan",
  /** The ear's view: the receiver lent, where it was, what waits for it. */
  view: "loan",
  /** The person keeps the lent receiver where it is (POST): {ear, moved, stopped, words}. */
  keepPath: "/ear/keep",
  /** The remembered answer: "ask" each time, or "always" take it without asking; read (GET) and
   * set (POST) as {take}. */
  setting: "radio.ear.take",
  settingPath: "/ear/take",
  /** A move that is a look: lent for as long as you look there (POST /receivers/<id>/move). */
  look: "look",
} as const;

/** A receiver's own loan (DELETE sends it back), and keeping it where it is (POST …/keep). */
export const rxLoanPath = (id: string) => `/receivers/${encodeURIComponent(id)}/loan`;

/** A receiver's loan as the radio view gives it (receivers[].loan): what for, where it goes back
 * to, where it is now, and the names of what waits for it meanwhile. */
export interface RxLoan {
  for: "look" | "ear";
  was_mhz: number | null;
  center_mhz: number | null;
  paused: string[];
}

export type TakeChoice = "ask" | "always";

/** A receiver lent to the ear: which, the centre it goes back to, where it is now, and the names
 * of what waits for it meanwhile (its stations). */
export interface Loan {
  receiver: string;
  was_mhz: number | null;
  center_mhz: number | null;
  paused: string[];
}

/** What taking a receiver would stop, as the server says it: the receiver, its sentence, the
 * stations and the watches that stop, and whether alerts can't fire meanwhile. */
export interface WouldStop {
  receiver: string;
  words: string;
  center_mhz: number | null;
  stations: string[];
  watches: string[];
  alerts: boolean;
}

/** A look around or scan holding the one receiver that reaches it, with the seconds it has left
 * (null where the server can't tell). */
export interface Looking {
  receiver: string;
  left_s: number | null;
  words: string;
}

const obj = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const names = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && !!x.trim()) : [];

/** The ear's view's loan; null for none. */
export function loanOf(ear: unknown): Loan | null {
  const o = obj(obj(ear)?.[LOAN.view]),
    rx = o ? str(o.receiver) : null;
  return o && rx
    ? {
        receiver: rx,
        was_mhz: num(o.was_mhz),
        center_mhz: num(o.center_mhz),
        paused: names(o.paused),
      }
    : null;
}

/** A receiver's loan in the radio view; null for none, or one this page doesn't know. */
export function rxLoanOf(x: unknown): RxLoan | null {
  const o = obj(x),
    f = o?.for === "look" || o?.for === "ear" ? o.for : null;
  return o && f
    ? { for: f, was_mhz: num(o.was_mhz), center_mhz: num(o.center_mhz), paused: names(o.paused) }
    : null;
}

/** A look's receiver, sent back where it was (`back`) or kept where it is now: what keeping it
 * changed, in the server's words ("" for none, and on sending it back). */
export async function endLook(call: Post, id: string, back: boolean): Promise<string> {
  const o = obj(
    await call(
      back ? "DELETE" : "POST",
      back ? rxLoanPath(id) : `${rxLoanPath(id)}/keep`,
      back ? undefined : {},
    ),
  );
  return back ? "" : (str(o?.words) ?? "");
}

/** A move's own fields for a look: always a look, taken although it stops something only when
 * told, and ending the look around that holds it only when told. */
export const lookAsk = (take: boolean, stopLook = false): Record<string, boolean> => ({
  [LOAN.look]: true,
  ...loanAsk({ take, stopLook }),
});

/** A refusal's would_stop (its data, or the data's own `would_stop` where it came with another
 * code, the kind's question first); null for none. */
export function wouldStopOf(code: string | null, data: Record<string, unknown>): WouldStop | null {
  const o = code === LOAN.wouldStop ? data : obj(data[LOAN.wouldStop]);
  const rx = o ? str(o.receiver) : null;
  if (!o || !rx) return null;
  return {
    receiver: rx,
    words: str(o.error) ?? "",
    center_mhz: num(o.center_mhz),
    stations: names(o.stations),
    watches: names(o.watches),
    alerts: o.alerts === true,
  };
}

/** A refusal's looking; null for none. */
export function lookingOf(
  code: string | null,
  data: Record<string, unknown>,
  message: string,
): Looking | null {
  if (code !== LOAN.looking) return null;
  const rx = str(data.receiver);
  return rx ? { receiver: rx, left_s: num(data.left_s), words: message } : null;
}

/** A refusal's held: the receiver and who holds it; null for none. */
export function heldOf(
  code: string | null,
  data: Record<string, unknown>,
): { receiver: string; holder: string | null } | null {
  const rx = code === LOAN.held ? str(data.receiver) : null;
  return rx ? { receiver: rx, holder: str(data.holder) } : null;
}

type Post = (m: "GET" | "POST" | "DELETE", path: string, body?: unknown) => Promise<unknown>;

/** The remembered answer; "ask" where the server says nothing else (an older one never borrows a
 * receiver, so it asks nothing either). */
export const takeChoiceOf = (answer: unknown): TakeChoice =>
  obj(answer)?.take === "always" ? "always" : "ask";
export const readTake = (call: Post) =>
  call("GET", LOAN.settingPath).then(takeChoiceOf, () => "ask" as TakeChoice);

/** Remembers the answer (Don't ask again, or Settings). */
export const rememberTake = (call: Post, take: TakeChoice) =>
  call("POST", LOAN.settingPath, { take });

/** Keeps the lent receiver where it is: a move of its own; the server's words say what waits now. */
export async function keepHere(call: Post): Promise<{ words: string; stopped: string[] }> {
  const o = obj(await call("POST", LOAN.keepPath, {}));
  return { words: str(o?.words) ?? "", stopped: names(o?.stopped) };
}

/** The hear call's own fields for these: only the ones said. */
export const loanAsk = (o: { take?: boolean; stopLook?: boolean }): Record<string, boolean> => ({
  ...(o.take ? { [LOAN.take]: true } : {}),
  ...(o.stopLook ? { [LOAN.stopLook]: true } : {}),
});

/** What a borrowed receiver leaves, where the server gave no sentence of its own: "Receiver A
 * leaves where it is while you listen here. Its 3 stations aren't heard or written down meanwhile,
 * and alerts on them can't fire. It goes back when you stop." For a look, "while you look here"
 * and "It goes back when you send it back." */
export function leavesWords(w: WouldStop, verb: "listen" | "look" = "listen"): string {
  const rx = w.receiver.toUpperCase(),
    n = w.stations.length,
    k = w.watches.length;
  const what = [
    n ? `its ${n === 1 ? "station" : `${n} stations`}` : null,
    k ? `${k === 1 ? "its watch" : `its ${k} watches`}` : null,
  ]
    .filter(Boolean)
    .join(" and ");
  const stops = what
    ? ` ${what[0].toUpperCase()}${what.slice(1)} ${n + k === 1 ? "isn't" : "aren't"} heard or written down meanwhile${w.alerts ? ", and alerts on them can't fire" : ""}.`
    : "";
  return `Receiver ${rx} leaves where it is while you ${verb} here.${stops} It goes back when you ${verb === "look" ? "send it back" : "stop"}.`;
}

/** A look's line, under its receiver's lane: "Looking here for now · 3 stations paused". */
export function lookLine(l: Pick<RxLoan, "paused">): string {
  const n = l.paused.length;
  return ["Looking here for now", n ? `${n} ${n === 1 ? "station" : "stations"} paused` : null]
    .filter(Boolean)
    .join(" · ");
}

/** The listening bar's line for a loan: "Receiver A is here for now · 3 stations paused". */
export function loanLine(l: Loan): string {
  const n = l.paused.length,
    rx = l.receiver.toUpperCase();
  return [
    `Receiver ${rx} is here for now`,
    n ? `${n} ${n === 1 ? "station" : "stations"} paused` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** How long a look or scan has left, in words: "about 40 s", "about 3 min"; null where unknown. */
export function leftWords(s: number | null): string | null {
  if (s == null || s < 0) return null;
  if (s < 90) return `about ${Math.max(5, Math.round(s / 5) * 5)} s`;
  return `about ${Math.round(s / 60)} min`;
}

/** The (d) choice's sentence: "Receiver C is looking around, about 40 s left." */
export function lookingWords(
  rx: string,
  what: "looking around" | "scanning",
  left: number | null,
): string {
  const w = leftWords(left);
  return `Receiver ${rx.toUpperCase()} is ${what}${w ? `, ${w} left` : ""}.`;
}
