// The one Keep's shapes and words (shell/keep.ts, shell/KeepDialog.tsx): where a station comes
// from, in plain words, and what Keep sends for it. Plain functions, so they can be tested without
// a page.
import type { Need } from "../lib/needs";
import type { Refused } from "../manage/refusals";
import { andWords } from "../lib/words";
import type { KeptStation as ListedStation } from "../radio/data";

/** A frequency on the air, as the Radio screen knows it. `device` and `cover` are the receiver
 * Keep sends (radio/words keepWith: "any" with the receiver that covers it, or a receiver's id);
 * `asks`: the sentence the person ticks first, as the server words it, while listening to its
 * kind of radio isn't confirmed yet (radio/words keepRule); null where it asks nothing. */
export interface KeepMark {
  mhz: number;
  mode: string | null;
  name?: string | null;
  /** The language heard there, when the screen can tell; "" to ask which; else the stations'
   * default. */
  language?: string | null;
  /** broadcast, amateur, utility… (radio/bands.toml). */
  privacy: string;
  /** The band's name, for the tick's sentence: "I may receive ships where I am." */
  band?: string | null;
  /** Where voice is single sideband, the band's note in the server's words: said above Add as a
   * station, and listening only is the first choice there (text can still be chosen). */
  voice?: string | null;
  /** Its band's note on leaving the language to be detected (below 30 MHz), in the server's
   * words: said in place of the field's own while Detect it is ticked. */
  auto?: string | null;
  device: string;
  cover?: string | null;
  asks: string | null;
  /** What is kept of it once added ("Once added: text kept 365 days · sound not kept"). */
  kept?: string | null;
  /** What Keep does with the receivers ("Receiver B goes there to write it. No sound starts."). */
  note?: string | null;
  /** About the band and channel, under the title ("Marine VHF, channel 16. …"). */
  about?: string | null;
  /** It is one of the stations already: the sentence that says so, and Keep isn't offered. */
  already?: string | null;
  /** The receivers it may be kept on, to choose under Details when there are several; `moves`:
   * keeping it there moves that receiver. */
  receivers?: { id: string; label: string; moves?: boolean }[];
  /** The band's usual kind of signal, offered under Details beside the others. */
  bandMode?: string | null;
  /** Kept from a receiver tuned by hand (Radio, hearing by hand), by its id: what is tuned there
   * becomes the station, and hearing by hand ends. */
  live?: string | null;
}

/** A station on another Wavescribe, followed as text. */
export interface KeepFollow {
  url: string;
  station: string;
  token?: string | null;
  name: string;
  language?: string | null;
  translate_to?: string[];
  /** The other machine's own name. */
  node: string;
}

/** What is kept: an internet address heard with Hear it (its trial's id), an address (checked:
 * already played by the caller, so not checked again), a station on another Wavescribe, or a
 * frequency on the air. */
export type KeepSource =
  | { trial: string }
  | {
      address: string;
      name?: string | null;
      language?: string | null;
      hls?: boolean;
      checked?: boolean;
      detected?: boolean;
    }
  | { follow: KeepFollow }
  | { mark: KeepMark }
  | { input: Record<string, never> };

/** The station as the server made it: a row of the station list (radio/data.ts KeptStation), whose
 * `receiver` on the air is the receiver writing it now, where it went (`moved`), and null while
 * it waits for one. A string is the row's own field, the receiver it was given ("any" included).
 * `start_error`: why it didn't start, where it was kept started and couldn't. */
export type KeptStation = Omit<ListedStation, "receiver"> & {
  receiver?: { id: string; center_mhz: number; moved: boolean } | string | null;
  start_error?: string | null;
};

export interface KeepOptions {
  /** Called once it is kept, before the dialog closes. A sentence returned replaces the toast's
   * own (the Radio screen's, which knows which stations a moved receiver leaves waiting). */
  onKept?: (station: KeptStation) => string | void;
}

export type KeepKind = "trial" | "address" | "follow" | "mark";

export const kindOf = (s: KeepSource): KeepKind =>
  "trial" in s ? "trial" : "address" in s ? "address" : "follow" in s ? "follow" : "mark";

/** An address the server plays as HLS (its playlist names the pieces), told by its ending. */
export const isHls = (url: string) => /\.m3u8(\?|#|$)/i.test(url.trim());

/** What a new internet station sends for its sound. */
export const streamFields = (
  url: string,
  hls?: boolean,
): { stream: string } | { stream_hls: string } =>
  (hls ?? isHls(url)) ? { stream_hls: url.trim() } : { stream: url.trim() };

/** A stream's site, without "www.": "radio.example" from "https://www.radio.example/live.mp3";
 * the address as it is when it isn't one. */
export function siteOf(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** The dialog's line under its title: where the station comes from. `mhz`: the frequency as the
 * page writes it (radio/words fmtMhz). */
export function whereWords(s: KeepSource, mhz = ""): string {
  if ("trial" in s) return "On the internet";
  if ("address" in s) return ["On the internet", siteOf(s.address)].filter(Boolean).join(" · ");
  if ("follow" in s) return `From another Wavescribe · ${s.follow.node}`;
  if ("input" in s) return "A radio of your own · through this Mac's sound input";
  return ["On the air", mhz && `${mhz} MHz`, s.mark.band].filter(Boolean).join(" · ");
}

/** The receiver writing a station on the air just added, as the answer says it (`receiver`, else
 * the view's `written_by`); null while it waits for one. */
export const writtenNow = (st: Pick<KeptStation, "receiver" | "written_by">): string | null => {
  const r = st.receiver;
  return (r && typeof r === "object" ? r.id : null) ?? st.written_by ?? null;
};

/** What the toast says of a frequency on the air just added as a station, in one line: whether its
 * text starts now (a receiver writes it) or it waits for a receiver to be there. Added for its
 * sound only (`listen`): that, and where its receiver went if one moved. */
export function keptOnAir(st: KeptStation, listen = false): string {
  const r = st.receiver;
  const went = r && typeof r === "object" && r.moved ? r.id.toUpperCase() : null;
  if (listen)
    return `Added ${st.name}, sound only${went ? `: receiver ${went} went there` : ""}. Nothing is written down.`;
  return writtenNow(st) ? ADDED_NOW : ADDED_WAITS;
}

/** Added, and a receiver writes it from now on. */
export const ADDED_NOW = "Added. Text starts now.";
/** Added, and no receiver is where it is: it waits, and is written once one is there. */
export const ADDED_WAITS = "Added. It's written whenever a receiver is there.";

/** The answer to the server's question before a receiver moves: what the move stops, if anything. */
export const moveWords = (stops: readonly string[]) =>
  stops.length
    ? `Stop ${stops.length > 1 ? `${stops.slice(0, -1).join(", ")} and ${stops[stops.length - 1]}` : stops[0]} and add it`
    : "Move it and add it";

/** The question Keep asks before adding again with `retune`, from the server's retune refusal:
 * its sentence as it is, and the yes. A move asks to stop what it stops; the gain heard by hand,
 * which the receiver's other stations take too (`gainStations` given, even empty), only to add
 * it. Null for any
 * other refusal, or once the yes was given. */
export function retuneAsk(
  no: Pick<Refused, "code" | "text" | "stops" | "gainStations">,
  retune: boolean,
): { question: string; stops: string[]; yes: string } | null {
  if (no.code !== "retune" || retune) return null;
  return {
    question: no.text,
    stops: no.stops,
    yes: no.gainStations ? "Add as a station" : moveWords(no.stops),
  };
}

/** What adding still needs before the station can be added, in the order the dialog asks: the
 * station's name (an address has none of its own), the language spoken, the home's languages
 * while they were never chosen, the person's tick for a kind of radio that asks for it, and the
 * receiver that tunes a frequency. Keep's button stays pressable; it says these instead. */
export const keepMissing = (o: {
  input?: boolean;
  name: boolean;
  lang: boolean;
  into: boolean;
  tick: boolean;
  receiver: boolean;
}): Need[] =>
  (
    [
      o.input && { id: "keep-input", say: "Choose the input its sound comes in through." },
      o.name && {
        id: "keep-name",
        say: "Give it a name: it's how it's shown on the reading page.",
      },
      o.lang && { id: "keep-lang", say: "Choose the language spoken, or tick Detect it." },
      o.into && { id: "keep-into", say: "Choose a language to translate into, or None." },
      o.tick && { id: "keep-tick", say: "Tick this to add it." },
      o.receiver && { id: "keep-rx", say: "Choose the receiver that tunes it." },
    ] as (Need | false)[]
  ).filter((n): n is Need => !!n);

/** The dialog's answer back, before its button: what adding it does with the choices as they stand, in
 * one plain line, so what looks chosen and what is chosen can't differ. `spoken`: the language's
 * name, "" while none is given; `into`: the names of the languages chosen to translate into. */
export function keepSays(o: {
  does: string;
  follow: boolean;
  spoken: string;
  detect: boolean;
  into: readonly string[];
  none: boolean;
}): string {
  if (o.follow)
    return o.into.length
      ? `Once added: its text comes from the other Wavescribe, translated into ${andWords(o.into)}.`
      : "Once added: its text comes from the other Wavescribe.";
  if (o.does === "listen") return "Once added: sound only, nothing is written down.";
  const words = o.detect
    ? "written down in whichever language is spoken"
    : o.spoken
      ? `written down in ${o.spoken}`
      : "written down once you give the language spoken";
  if (o.does !== "translate") return `Once added: ${words}, not translated.`;
  if (o.into.length) return `Once added: ${words}, and translated into ${andWords(o.into)}.`;
  return `Once added: ${words}. Nothing is chosen to translate into yet.`;
}
