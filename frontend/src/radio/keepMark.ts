// Keep from Radio: what the one Keep (shell/keep.ts) is given for a frequency on the air, and what
// its toast says once kept. The panel beside the map, its Caught tab, the narrow list and the bar
// all ask here, so each keeps the same way. Plain functions, so they can be tested without a page.
import type { KeepMark, KeptStation } from "../shell/keep";
import { ADDED_NOW, ADDED_WAITS, writtenNow } from "../shell/keepWords";
import type { Policies, Retention } from "./data";
import type { Offer } from "./marks";
import { idsOf, waitingWords } from "./moved";
import { keepRule, keepText, keepWith, rxName } from "./words";

export interface MarkFacts {
  mhz: number;
  mode: string | null;
  /** Its kind of radio, by the server's id: its band's, else what was heard there. */
  cls: string;
  /** Its band's name, as the page writes it; null off every known band (then nothing is kept). */
  band: string | null;
  /** Its band's note, in the server's words, where voice is single sideband; null for none. */
  voice?: string | null;
  /** Its band's note on leaving the language to be detected, in the server's words; null for none. */
  auto?: string | null;
  /** The name known there: a heard name, a noted one; null for none. */
  name?: string | null;
  /** The receiver whose window covers it now, a free one, one that may move there. */
  cover: string | null;
  /** It plays here now (Hear it): keeping it leaves the sound as it is. */
  playing?: boolean;
  /** The receiver playing it where it is lent (to Hear it, or to be looked at there): Keep sends
   * that receiver, which stays there to write it (radio/words keepWith). */
  lent?: string | null;
  free: string | null;
  movable: string | null;
  policies: Policies;
  retention: Retention | null;
}

/** Whether Radio offers Add as a station here at all (as its kind's rule says, on a known band:
 * open, or behind its tick). */
export const keepOffered = (f: Pick<MarkFacts, "cls" | "band" | "policies">) =>
  keepRule(f.band ? f.cls : null, f.policies).offer;

/** The mark the one Keep keeps: written by the receiver lent where it plays, which stays there;
 * else by whichever receiver covers it ("any", with the one covering it now as the fallback),
 * else by one going there; the tick where its kind asks first,
 * with its band's name; what is kept of it; what Keep does with the receivers. Null where its
 * kind's rule doesn't offer it (a fact rules it out, or off the bands) or no receiver can take
 * it. In the language an offer says (`offer`), else the stations' default. */
export function keepMark(f: MarkFacts, offer: Offer | null = null): KeepMark | null {
  const rule = keepRule(f.band ? f.cls : null, f.policies);
  const plan = keepWith(f.cover, f.free, f.movable, f.lent ?? null);
  if (!rule.offer || !plan) return null;
  return asOffered(
    {
      mhz: f.mhz,
      mode: f.mode,
      name: f.name || null,
      privacy: f.cls,
      band: f.band,
      device: plan.device,
      cover: plan.cover,
      asks: rule.tick,
      kept: keepText(f.cls, "band", f.policies, f.retention),
      note: f.playing && plan.cover ? KEEP_PLAYING : plan.hint,
      ...(f.voice ? { voice: f.voice } : {}),
      ...(f.auto ? { auto: f.auto } : {}),
    },
    offer,
  );
}

/** The mark as an offer adds it (marks.ts Offer): in the language it sounds like, or with none,
 * so Keep asks which ("" leaves the field empty); no offer, the mark as it is. */
export const asOffered = (mark: KeepMark, offer: Offer | null): KeepMark =>
  offer ? { ...mark, language: offer.language ?? "" } : mark;

/** What Add as a station does while the frequency plays, its window's receiver writing it from then on. */
export const KEEP_PLAYING = "Adding it as a station writes it down from now on; the sound goes on.";

/** The toast once kept from Radio: the one line Keep says (shell/keepWords keptOnAir: its text
 * starts now, or it waits for a receiver), and where a receiver went to write it, with the kept
 * stations it left waiting (for the receiver it was covering, where it was covering for one). */
export function keptSaying(
  st: KeptStation,
  receivers: readonly { id: string; covering?: { for: string | null } | null }[],
  kept: readonly { id: string; name: string; waiting_on?: string | null }[],
): string {
  const r = st.receiver,
    went = r && typeof r === "object" && r.moved ? r.id : null;
  if (!went) return writtenNow(st) ? ADDED_NOW : ADDED_WAITS;
  const coveredFor = receivers.find((x) => x.id === went)?.covering?.for ?? null;
  const waits = waitingWords(
    idsOf(st.waiting),
    (id) => kept.find((k) => k.id === id)?.name ?? id,
    (id) => {
      const on = kept.find((k) => k.id === id)?.waiting_on?.trim();
      return on && on !== "any" ? on : coveredFor;
    },
  );
  return [`${ADDED_NOW} Receiver ${rxName(went)} went there to write it.`, ...waits].join(" ");
}

/** Once the dialog has closed and given the focus back, it goes where the kept thing now is. */
export function focusAfterKeep(find: () => HTMLElement | null | undefined): void {
  requestAnimationFrame(() => requestAnimationFrame(() => find()?.focus()));
}
