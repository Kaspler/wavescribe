// Point at a place, hear it: what follows a click (on the picture, the scale, a mark) or a
// frequency typed in the listening bar. The ear is asked at once; whatever it needs first comes
// back from the server and is asked in one panel at most, once: the kind's own question (never
// ticked for the person), what a receiver taken there leaves meanwhile, or the look around or
// scan holding the one that reaches it. Anything else is said in the listening bar. Nothing here
// draws: HearAskDialog.tsx shows the panel, components/barSaid.ts the bar's words.
import { emit } from "../lib/store";
import { type EarRefusal, type HearAsk, NO_EAR, PAUSED_WORDS } from "./ear";
import { heldOf, LOAN, type Looking, lookingWords, type TakeChoice, type WouldStop } from "./loan";

/** What the person chose in the panel. */
export interface HearGo {
  /** The kind's question answered yes (the person's own tick). */
  acknowledge: boolean;
  /** Take the receiver although it leaves something meanwhile. */
  take: boolean;
  /** Don't ask again about taking a receiver: always do it. */
  always: boolean;
  /** Stop the look around or scan now. */
  stopLook: boolean;
  /** Wait for the look around or scan to end, then hear it. */
  whenDone: boolean;
}

/** The one panel: what it asks, for which frequency, and what its yes does. */
export interface HearPanel {
  n: number;
  /** The frequency in words ("146.100") and its name, if any. */
  f: string;
  name: string | null;
  /** The kind's question: the server's sentence, the kind's warning, and the kind it asks for. */
  tick: { says: string; warning: string | null; kind: string | null } | null;
  wouldStop: WouldStop | null;
  looking: (Looking & { what: "looking around" | "scanning" }) | null;
  /** A look, not a listen: a receiver moved there by its handle, its keys or a click on the scale
   * (loan.ts). Never a kind's tick: that is asked only for hearing. */
  verb?: "look";
  go: (o: HearGo) => void;
}

let panel: HearPanel | null = null;
export const HEAR_ASK_TOPIC = "hearask";
export const hearPanel = () => panel;
export function openHearPanel(p: Omit<HearPanel, "n">) {
  panel = { ...p, n: (panel?.n ?? 0) + 1 };
  emit(HEAR_ASK_TOPIC);
}
export function closeHearPanel() {
  if (!panel) return;
  panel = null;
  emit(HEAR_ASK_TOPIC);
}

/** What the flow needs from the page: the ear, the bar, remembering the answer, and the look. */
export interface HearDeps {
  hear: (req: HearAsk) => Promise<EarRefusal | null>;
  say: (text: string) => void;
  remember: (take: TakeChoice) => void;
  /** Stops the look around or scan holding `rx` (the page's own call, for an older server). */
  stopLook?: (rx: string) => Promise<void>;
  /** Resolves once `rx` is done looking around or scanning. */
  whenDone?: (rx: string) => Promise<void>;
}

export type HearReq = HearAsk & { f: string; name: string | null; kind?: string | null };

/** The (d) case known to the page before asking: the receiver that reaches it is busy looking
 * around or scanning. */
export type Busy = Looking & { what: "looking around" | "scanning" };

/** Hears `req` by the rules: plays it, or asks the one panel, or says why in the bar. Whether it
 * plays now. */
export async function hearByRules(
  d: HearDeps,
  req: HearReq,
  pre: { busy?: Busy | null; warning?: string | null } = {},
): Promise<boolean> {
  if (pre.busy) {
    openPanel(d, req, null, null, pre.busy, null);
    return false;
  }
  const r = await d.hear(req);
  if (!r) return true;
  const tick =
    r.code === "acknowledge"
      ? {
          says: r.says || r.message,
          warning: pre.warning ?? null,
          kind: r.kind ?? req.kind ?? null,
        }
      : null;
  const looking = r.looking ? { ...r.looking, what: "looking around" as const } : null;
  if (tick || r.wouldStop || looking) {
    openPanel(d, req, tick, r.wouldStop ?? null, looking, pre.warning ?? null);
    return false;
  }
  d.say(refusedWords(r, req.f));
  return false;
}

/** What a click says at once, without asking the server: the server has no ear, listening is
 * paused, or a fact rules its kind out (no decoder for it); null where it asks. */
export function clickSays(o: {
  missing: boolean;
  paused: boolean;
  fact: string | null;
  f: string;
}): string | null {
  if (o.missing) return NO_EAR;
  if (o.paused) return PAUSED_WORDS;
  if (o.fact) return `${o.f} MHz: ${o.fact}`;
  return null;
}

/** Who holds a receiver, in the page's words. */
const HOLDERS: Record<string, string> = {
  live: "tuned by hand",
  check: "checking its setup",
  monitor: "testing its antenna",
  ear: "lent to what you hear",
  look: "lent for a look",
};

/** A refusal the bar says, short: who has the receiver, else the server's own words. */
export function refusedWords(
  r: Pick<EarRefusal, "code" | "message" | "status"> & { data?: Record<string, unknown> },
  f: string,
): string {
  const held = r.code === LOAN.held && r.data ? heldOf(r.code, r.data) : null;
  if (held)
    return `${f} MHz: Receiver ${held.receiver.toUpperCase()} is ${(held.holder && HOLDERS[held.holder]) || "used by another program"} just now.`;
  if (r.code === "no_ear") return NO_EAR;
  return r.message || `${f} MHz can't be heard just now.`;
}

function openPanel(
  d: HearDeps,
  req: HearReq,
  tick: HearPanel["tick"],
  wouldStop: WouldStop | null,
  looking: Busy | null,
  warning: string | null,
) {
  openHearPanel({
    f: req.f,
    name: req.name,
    tick,
    wouldStop,
    looking,
    go: (o) => {
      closeHearPanel();
      if (o.always) d.remember("always");
      const again: HearReq = {
        ...req,
        // a tick confirms only the kind whose sentence it was shown with
        acknowledge: o.acknowledge ? (tick?.kind ?? null) : req.acknowledge,
        take: req.take || o.take,
        stopLook: o.stopLook,
      };
      if (looking && o.stopLook && d.stopLook) {
        void d
          .stopLook(looking.receiver)
          .then(() => hearByRules(d, { ...again, stopLook: false }, { warning }));
      } else if (looking && o.whenDone && d.whenDone) {
        d.say(`${req.f} MHz plays once Receiver ${looking.receiver.toUpperCase()} is done.`);
        void d.whenDone(looking.receiver).then(() => hearByRules(d, again, { warning }));
      } else void hearByRules(d, again, { warning });
    },
  });
}

/** The panel's heading: what will play. */
export const panelTitle = (p: Pick<HearPanel, "f" | "name">) =>
  p.name ? `${p.name} · ${p.f} MHz` : `${p.f} MHz`;

/** The (d) line, as the panel says it. */
export const busyLine = (b: Busy) => lookingWords(b.receiver, b.what, b.left_s);
