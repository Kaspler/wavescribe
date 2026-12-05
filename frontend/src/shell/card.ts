// The one station card's words (shell/StationCard.tsx): where a station comes from, what is kept of
// it, whether Hear it can play it now and why not, and the technical fields its Details hold.
// Plain functions of the station, so they can be tested without a page.

/** What the card is told of a station: the reading page's fields, and on the Wavescribe machine
 * the fields the stations view adds (GET /api/v1/stations). Every field may be missing. */
import type { KindNames } from "../lib/kinds";
import { type InputBrief, NOT_PLAYED, inputMark } from "../lib/inputs";
export interface CardStation {
  id: string;
  name: string;
  kind?: string; // stream | sdr | remote | input
  language?: string;
  running?: boolean;
  disabled?: boolean;
  available?: boolean;
  reason?: string | null;
  transcribe?: boolean;
  listen_only_run?: boolean;
  fm_mhz?: number[];
  mhz?: number[];
  device?: string | null;
  watch?: string | [number, number] | null;
  privacy?: string;
  // The stations view's:
  stream?: string | null;
  stream_hls?: string | null;
  mode?: string | null;
  remote?: string | null;
  remote_station?: string | null;
  asr_model?: string | null;
  mt_model?: string | null;
  translate?: boolean;
  origin?: string;
  overridden?: string[];
  priority?: number;
  receiver?: string | null;
  written_by?: string | null;
  /** A radio of your own's input; the stations view adds its name (on this machine only). */
  input?: (InputBrief & { device?: string | null }) | null;
}

/** "93.8 MHz", "93.8, 94.1 MHz": the frequencies a radio station is on; "" when none is known. */
const freqs = (s: CardStation) => {
  const f = s.mhz?.length ? s.mhz : s.fm_mhz || [];
  return f.length ? `${f.join(", ")} MHz` : "";
};

/** A stream's site, so the line stays short: the whole address is in Details. */
export function site(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return /^https?:\/\//.test(url) ? new URL(url).host.replace(/^www\./, "") : url;
  } catch {
    return url;
  }
}

/** A receiver as Radio names it: a one-letter id in capitals (A), any other id as it is
 * (radio/setup/receivers.ts names them alike; this module stays importable on its own). */
const rxName = (id: string) => (id.length === 1 ? id.toUpperCase() : id);

/** Where it comes from, in a few plain words: "On the air · 93.8 MHz · receiver A", "On the
 * internet · radio.example", "From another Wavescribe". */
export function whereFrom(s: CardStation): string {
  if (s.kind === "remote") return "From another Wavescribe";
  const mark = inputMark(s);
  if (mark) return ["A radio of your own", mark.name, s.input?.device].filter(Boolean).join(" · ");
  if (s.kind === "sdr") {
    const where = s.watch != null ? "listening across a band" : freqs(s);
    const rx = s.written_by || s.device;
    return ["On the air", where, rx ? `receiver ${rxName(rx)}` : ""].filter(Boolean).join(" · ");
  }
  const host = site(s.stream || s.stream_hls);
  return host ? `On the internet · ${host}` : "On the internet";
}

/** That it is one of your stations, said once: whether it is written down, and where that is read.
 * `stopped`: known to be stopped now (the page is connected and it isn't running), so it isn't
 * being written down; `canStart`: this page can start it, so its two buttons are told apart. */
export function keptWords(
  s: CardStation,
  o: { stopped?: boolean; canStart?: boolean } = {},
): string {
  if (s.disabled) return "Your station, switched off";
  if (s.transcribe === false) return "Your station · sound only, not written down";
  if (s.listen_only_run && s.running) return "Sound only: not written down until you start it";
  if (o.stopped)
    return o.canStart
      ? "Your station · stopped. Hear it plays it without writing it down; Start writes it down."
      : "Your station · stopped";
  return "Your station · written down, in Read";
}

/** What the card's Hear it can do now: stop what plays, play it live, start it and play it, or
 * nothing, with the reason. */
export interface HearNow {
  act: "stop" | "play" | "start" | "none";
  why: string | null;
}

export function hearNow(
  s: CardStation,
  o: {
    on: boolean;
    playing: boolean;
    live: boolean;
    canControl: boolean;
    ready: boolean;
    connected?: boolean;
    detail?: string | null;
  },
): HearNow {
  if (o.playing) return { act: "stop", why: null };
  if (s.kind === "remote")
    return { act: "none", why: "Text only: no sound comes from another Wavescribe." };
  if (s.input && !s.input.keeps_sound) return { act: "none", why: NOT_PLAYED };
  if (!o.live) return { act: "none", why: "Not connected to Wavescribe right now." };
  if (o.on)
    return o.connected === false
      ? { act: "none", why: o.detail || "Not connected yet." }
      : { act: "play", why: null };
  if (!o.canControl) return { act: "none", why: "Only the Wavescribe machine can start stations." };
  if (s.disabled) return { act: "none", why: "Switched off: Edit switches it on again." };
  if (s.available === false) return { act: "none", why: s.reason || "Unavailable." };
  if (!o.ready) return { act: "none", why: "Wavescribe is still starting." };
  return { act: "start", why: null };
}

/** The kinds of signal, as a person who doesn't know the terms reads them; the term in brackets. */
const SIGNAL: Record<string, string> = {
  wfm: "FM broadcast (wide FM)",
  nfm: "two-way radio (narrow FM)",
  am: "AM",
  usb: "single sideband (USB)",
  lsb: "single sideband (LSB)",
};

/** Details: every technical field the station has, under a plain name, for those who want them.
 * Only the rows that apply, in the order a radio person looks for them. */
export function detailRows(s: CardStation, kinds?: KindNames | null): [string, string][] {
  const rows: [string, string | null | undefined | false][] = [
    ["Frequency", s.kind === "sdr" && s.watch == null && freqs(s)],
    [
      "Listens across",
      s.kind === "sdr" &&
        s.watch != null &&
        (Array.isArray(s.watch) ? `${s.watch[0]}–${s.watch[1]} MHz` : s.watch),
    ],
    [
      "Kind of signal",
      s.kind === "sdr" && (s.mode ? SIGNAL[s.mode.toLowerCase()] || s.mode : SIGNAL.wfm),
    ],
    [
      "Receiver",
      s.kind === "sdr" &&
        (s.receiver === "any" || !s.receiver
          ? s.written_by
            ? `${rxName(s.written_by)} now; any free one that hears it`
            : "any free one that hears it"
          : rxName(s.receiver)),
    ],
    // The server's label for the kind (lib/kinds.ts, kindLabel, done here: this module imports
    // nothing at run time), else the kind's id as a title.
    [
      "Kind of radio",
      s.kind === "sdr" &&
        s.privacy &&
        (kinds?.[s.privacy]?.label || s.privacy.charAt(0).toUpperCase() + s.privacy.slice(1)),
    ],
    ["Address", s.kind === "stream" && (s.stream || s.stream_hls)],
    ["From", s.kind === "remote" && [s.remote, s.remote_station].filter(Boolean).join(" → ")],
    [
      "Speech model",
      s.transcribe !== false &&
        (s.asr_model || (s.kind === "remote" ? "at the source" : "none downloaded")),
    ],
    ["Translation model", s.transcribe !== false && s.translate !== false && s.mt_model],
    ["Priority when busy", s.priority != null && `${s.priority} (1 comes first; 5 is the usual)`],
    [
      "Set in",
      s.origin === "page"
        ? "this page"
        : s.origin === "file"
          ? s.overridden?.length
            ? "the stations file, changed here"
            : "the stations file (stations.toml)"
          : null,
    ],
    ["Station id", s.id],
  ];
  return rows.filter((r): r is [string, string] => typeof r[1] === "string" && r[1] !== "");
}
