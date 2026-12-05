// Listening for a moment, asked for (docs/RADIO.md#listening-for-a-moment): a receiver whose window
// takes the frequency in listens to it at its next chance and says what it heard, in the server's
// words, with what adding it offers. Nothing is added, and no words or sound are kept. Plain
// functions, so they can be tested without a page.
import { confirmingOnce } from "../lib/confirmations";
import { ApiError, v1 } from "../lib/http";
import { waitsForTerms } from "../lib/waitsForTerms";
import { type Refused, refused } from "../manage/refusals";
import { type Offer, offerOf } from "./marks";

/** Its button, and the word a refusal's sentence names it by. */
export const MOMENT_NAME = "Listen for a moment";

export type MomentStateId = "waiting" | "listening" | "heard" | "missed" | "taken_back" | "none";
const STATES: readonly MomentStateId[] = [
  "waiting",
  "listening",
  "heard",
  "missed",
  "taken_back",
  "none",
];

/** A moment's listening as the server says it goes (GET /api/v1/radio/moment). */
export interface Moment {
  mhz: number;
  receiver: string | null;
  state: MomentStateId;
  /** How it stands, or what it heard: the server's words. */
  words: string | null;
  speech: boolean | null;
  music: boolean | null;
  sounds_like: string | null;
  /** The language is still being told: asked again for it. */
  telling: boolean;
  offer: Offer | null;
}

const flag = (v: unknown) => (typeof v === "boolean" ? v : null);
const str = (v: unknown) => (typeof v === "string" && v.trim() ? v : null);

/** A moment as the server sends it, or null where it can't be read. */
export function momentOf(v: unknown): Moment | null {
  if (!v || typeof v !== "object") return null;
  const o: Record<string, unknown> = Object.fromEntries(Object.entries(v)),
    state = STATES.find((x) => x === o.state);
  if (typeof o.mhz !== "number" || !state) return null;
  return {
    mhz: o.mhz,
    receiver: str(o.receiver),
    state,
    words: str(o.words),
    speech: flag(o.speech),
    music: flag(o.music),
    sounds_like: str(o.sounds_like),
    telling: o.telling === true,
    offer: offerOf(o.offer),
  };
}

/** Whether it is still going: asked again until it has heard (and told the language) or missed. */
export const goesOn = (m: Moment | null) =>
  !!m && (m.state === "waiting" || m.state === "listening" || (m.state === "heard" && m.telling));

export type Asked = { moment: Moment | null } | { refused: Refused } | { terms: true };

/** Ask for a moment's listening at `mhz`. `ticked`: the kind of radio the person ticked, which a
 * refusal for want of its confirmation confirms by its own call, once, before asking again.
 * A refusal comes back in the server's words; one waiting for the terms says nothing here (the
 * one panel asks for them). */
export async function askMoment(mhz: number, ticked: string | null): Promise<Asked> {
  try {
    const r = await confirmingOnce(ticked, () =>
      v1("POST", "/api/v1/radio/moment", { body: { mhz } }),
    );
    return { moment: momentOf(r.moment) };
  } catch (e) {
    if (waitsForTerms(e)) return { terms: true };
    if (e instanceof ApiError) return { refused: refused(e.message, e.data) };
    return { refused: refused(e instanceof Error ? e.message : String(e)) };
  }
}

/** How the moment asked for at `mhz` goes now. */
export const readMoment = async (mhz: number) =>
  momentOf((await v1("GET", "/api/v1/radio/moment", { query: { mhz } })).moment);

/** How long a moment is followed from its ask: the server's two minutes, and a margin. */
export const FOLLOW_S = 130;
/** Reads that fail in a row before it stops being asked about. */
export const FAILS_MAX = 3;
/** Said where it stopped being asked about with no answer. */
export const NO_ANSWER =
  "No answer came about it for a while, so it stopped asking. Listen for a moment again.";

/** A moment on the page: the answer or the refusal, asking, the person's tick for the kind a
 * refusal names, when it was asked (seconds), reads failed in a row, and why it stopped being
 * asked about. */
export interface MomentState {
  answer: Moment | null;
  refused: Refused | null;
  asking: boolean;
  ticked: boolean;
  since: number | null;
  fails: number;
  stopped: string | null;
}
export const NONE: MomentState = {
  answer: null,
  refused: null,
  asking: false,
  ticked: false,
  since: null,
  fails: 0,
  stopped: null,
};

/** After an ask, at `now`: its answer or refusal. The tick is given back whatever came: the
 * ask used it, and a confirmation taken back since is ticked again, never kept from before. */
export function asked(_s: MomentState, r: Asked, now: number): MomentState {
  if ("terms" in r) return NONE;
  if ("refused" in r) return { ...NONE, refused: r.refused };
  return { ...NONE, answer: r.moment, since: now };
}

/** After a read, at `now`: what it says (`read`), or one more failure (undefined). Still going
 * past FOLLOW_S from its ask, or after FAILS_MAX failures in a row, it stops and says so. */
export function afterRead(
  s: MomentState,
  read: Moment | null | undefined,
  now: number,
): MomentState {
  const next = read === undefined ? { ...s, fails: s.fails + 1 } : { ...s, answer: read, fails: 0 };
  const late = s.since != null && now - s.since >= FOLLOW_S;
  return goesOn(next.answer) && (next.fails >= FAILS_MAX || late)
    ? { ...next, stopped: NO_ANSWER }
    : next;
}

/** Whether it is asked about again. */
export const follows = (s: MomentState) => !s.stopped && goesOn(s.answer);

/** What adding it offers here: the moment's once it has heard, else the find's ladder's. */
export const offerHere = (m: Moment | null, ladder: Offer | null | undefined): Offer | null =>
  m?.state === "heard" ? m.offer : (ladder ?? null);
