// What Now playing says and offers, from what the page's player plays (lib/audio.ts's A), the
// server's ear (the status event's `ear`) and its trials (`trials`): a frequency heard live, a
// station live, an internet address heard before anyone keeps it, a recording (with the live
// sound it paused), or why the ear or the address stopped. No page in it, so every state can be
// tested without one; NowPlaying.tsx draws it and does what its buttons ask.
import type { Trial } from "../lib/trials";
import type { Ear, Nearest } from "../radio/ear";

/** What the page's player plays (A in lib/audio.ts). */
export interface Sound {
  playing: string | null;
  label: string;
  replay: boolean;
  muted: boolean;
  waiting: { id: string; label: string } | null;
  /** The browser holds it back (lib/audio.ts's A.held). */
  held?: boolean;
}

/** An internet address heard before anyone keeps it (Hear it: lib/trials.ts): its id starts so,
 * which no station's does (the server's rule). */
export const isTrial = (id: string | null | undefined): id is string =>
  !!id && id.startsWith("trial.");

/** What the bar knows of an address now. */
export type TrialNow = Pick<Trial, "id" | "name" | "state" | "stopped" | "error">;

/** An address as the status lists it now (`trials`, S.trials). One the status listed before
 * (`seen`) and lists no more was forgotten, so it ended; null where the status gives no list (an
 * older server), or hasn't listed it yet (just asked for). */
export function trialNow(
  trials: readonly Trial[] | null | undefined,
  id: string | null | undefined,
  seen: boolean,
): TrialNow | null {
  if (!id || !trials) return null;
  return (
    trials.find((t) => t.id === id) ??
    (seen ? { id, name: "", state: "stopped", stopped: "ended", error: null } : null)
  );
}

/** The line under an address heard before it is kept. */
export const TRIAL_LINE = "From the internet, through Wavescribe · nothing kept";

/** Why an address stopped by itself, in the words the page says it: the server's own sentence
 * where it gives one (Check's words for why it never played, or how it ended). */
export function trialStoppedWords(t: Pick<Trial, "stopped" | "error">): string {
  const end = (m: string) => (/[.!?]$/.test(m) ? m : `${m}.`);
  switch (t.stopped) {
    case "failed":
      return t.error ? end(t.error) : "It didn't play.";
    case "ended":
      return t.error ? end(t.error) : "The address stopped sending sound.";
    case "replaced":
      return "Stopped for another address: two play at once at most.";
    case "paused":
      return "Listening is paused: resume it to hear anything.";
    case "unheard":
      return "Stopped: nothing was listening.";
    default:
      return "Stopped.";
  }
}

/** The ear hearing whoever talks on a band (radio/scan.ts), named as the bar names it: "Hearing
 * whoever talks on Amateurs 2 m". */
export const scanName = (band: string | null) =>
  band ? `Hearing whoever talks on ${band}` : "Hearing whoever talks";

/** A refusal of something asked from the bar (a step, Hear again, Back to live, Keep). */
export interface BarRefusal {
  mhz: number;
  code: string | null;
  message: string;
}

export interface BarInput {
  sound: Sound;
  /** The ear's source id in the player ("ear"). */
  earSource: string;
  /** The server's ear on this machine, as the status event last said; null for none. */
  ear: Ear | null;
  /** A kept station's frequency, in words ("98.3"), where it has one: the bar shows it beside
   * its name, as it does for what the ear plays. */
  stationFreq?: (id: string) => string | null;
  /** A kept station's name by its id. */
  stationName: (id: string) => string | null;
  /** A band's name by its id; null where the page doesn't know it. */
  bandName: (id: string) => string | null;
  /** The ear's channel in its band, where the band lists its channels (radio/scan.ts channelNo). */
  channel?: number | null;
  /** A frequency as its band writes it ("94.1", "446.006"). */
  fmt: (mhz: number, mode: string | null) => string;
  /** Whether Add as a station may be offered for the ear's kind now, with no tick (the server's
   * table: radio/offers.ts); null until known. */
  open: boolean | null;
  /** Kept from the bar, at this frequency. */
  kept: number | null;
  refusal: BarRefusal | null;
  /** This machine: the ear can be stepped and kept here. */
  here: boolean;
  /** Where a step down and up would go, null where it can't (no band known, an end of it). */
  steps: { down: number | null; up: number | null };
  /** What the ear hears in words (nothing for clear), and while it hears only noise the station
   * nearest that may be offered: radio/ear.ts's hearsWords and nearestOffer, for the ear now. */
  hears?: string | null;
  nearest?: Nearest | null;
  /** The server's note for hearing the kind that plays (digital radio: what it will sound like). */
  hearNote?: string | null;
  /** The internet address played in this window (playing, or the last one until closed), as the
   * status says it now (trialNow); null where none, or before the status knows it. */
  trial?: TrialNow | null;
  /** The id of that address played last in this window, while the bar may still speak of it. */
  lastTrial?: string | null;
  /** Whether the status lists the trials at all (an older server's doesn't): until it does, an
   * address isn't said to be opening, only named. */
  trialsKnown?: boolean;
}

export type BarKind = "none" | "ear" | "elsewhere" | "station" | "trial" | "recording" | "stopped";

export interface BarView {
  kind: BarKind;
  /** Its name, if it has one ("Example FM"), and its frequency ("94.1 MHz"); or for a recording or
   * a station, what the player calls it. */
  name: string | null;
  freq: string | null;
  /** The line under it: the band, the receiver, whether the sound is off. */
  sub: string;
  /** What needs saying: a live sound paused, why it stopped, why a step was refused. */
  warn: string | null;
  /** Said once after a Keep from the bar. */
  note: string | null;
  /** What the ear hears, where worth saying: a weak signal, or only noise. */
  hears: string | null;
  /** While it hears only noise: the nearest station, one click away. */
  nearest: Nearest | null;
  /** While the squelch keeps it quiet: the server's sentence, beside Open the squelch. */
  squelch: string | null;
  /** The server's note for hearing its kind (digital radio: what it will sound like). */
  hearNote: string | null;
  can: {
    step: boolean;
    down: boolean;
    up: boolean;
    keep: boolean;
    back: boolean;
    mute: boolean;
    play: boolean;
    again: boolean;
    stop: boolean;
    close: boolean;
    volume: boolean;
  };
  /** What a screen reader is told when it changes (once: it changes only with the state). */
  say: string;
  /** The internet address the bar speaks of, for Stop and Close; absent otherwise. */
  trial?: string;
  /** The browser holds the sound back (A.held): one press goes on. */
  held?: boolean;
}

/** What the bar says while the browser holds the sound back, beside its one press (Hear it). */
export const HELD_WORDS = "Your browser is holding the sound back.";

const NONE: BarView["can"] = {
  step: false,
  down: false,
  up: false,
  keep: false,
  back: false,
  mute: false,
  play: false,
  again: false,
  stop: false,
  close: false,
  volume: false,
};
const near = (a: number, b: number) => Math.abs(a - b) <= 0.006 + 1e-9;
const RX = (id: string) => id.toUpperCase();

/** Why the ear stopped by itself, for frequency `f` ("94.1"). */
export function stoppedWords(e: Pick<Ear, "stopped" | "receiver">, f: string): string {
  const on = e.receiver ? `receiver ${RX(e.receiver)}` : "its receiver";
  switch (e.stopped) {
    case "moved":
      return `No receiver on ${f} now: ${on} moved away.`;
    case "unplugged":
      return `No receiver on ${f} now: ${on} was unplugged.`;
    case "set_aside":
      return `No receiver on ${f} now: ${on} was set aside for another program.`;
    case "replaced":
      return `No receiver on ${f} now: a look around, tuning by hand or another program took ${on}.`;
    case "unheard":
      return "Stopped: nothing was listening.";
    default:
      return "Stopped.";
  }
}

/** A refusal of something asked from the bar, in plain words; `f` is its frequency in words. */
export function barRefusalWords(r: BarRefusal, f: string): string {
  switch (r.code) {
    case "acknowledge":
      return `${f} MHz asks you first: tick its sentence on the Radio page.`;
    case "no_receiver":
      return `No receiver covers ${f} MHz now: what played goes on.`;
    case "paused":
      return "Listening is paused: nothing plays until you resume.";
    // as radio/ear.ts asideRefusal says it (kept here: this file loads nothing)
    case "set_aside": {
      const m =
        r.message.trim() ||
        "That receiver is set aside: Wavescribe isn't using it. Use it again first.";
      return `${/[.!?]$/.test(m) ? m : `${m}.`} You'll find Use it again in the receiver's menu, beside its chip.`;
    }
  }
  const m = r.message.trim() || "That didn't work";
  return /[.!?]$/.test(m) ? m : `${m}.`;
}

/** The ear's name, where it has one: its kept station's, else (open broadcast radio only) the
 * name it sends. */
export function earName(e: Ear, stationName: (id: string) => string | null): string | null {
  if (e.kept) return stationName(e.kept);
  return e.privacy === "broadcast" ? e.rds : null;
}

/** What Now playing shows: nothing while nothing plays and the ear has nothing to say. */
export function barView(i: BarInput): BarView {
  const v = viewOf(i);
  // whatever plays here, while the browser holds it back: said, with one press to go on
  if (!i.sound.held || !i.sound.playing || v.kind === "none" || v.kind === "stopped") return v;
  return { ...v, held: true, warn: HELD_WORDS, say: `${v.say} ${HELD_WORDS}`.trim() };
}

/** The level the bar's Open the squelch asks for while its squelch is said closed, as the
 * server names it; null, no press (wide FM names none). */
export const opensAt = (v: BarView, e: Ear | null): number | null =>
  v.squelch && e ? e.squelch_lowest_db : null;

/** Nothing playing: the bar's every field empty, that each view below fills in. */
const none: BarView = {
  kind: "none",
  name: null,
  freq: null,
  sub: "",
  warn: null,
  note: null,
  hears: null,
  nearest: null,
  squelch: null,
  hearNote: null,
  can: NONE,
  say: "",
};

/** How the ear hears outside every band, said after "Not in a band". */
const HEARD_AS: Record<string, string> = { wfm: " · wide FM", nfm: " · narrow FM", am: " · AM" };
/** The sub-line's first words: the band and the channel heard in it, or how it hears outside. */
const bandPart = (e: Ear, i: BarInput) =>
  e.band
    ? [i.bandName(e.band), i.channel ? `channel ${i.channel}` : null].filter(Boolean).join(" · ")
    : `Not in a band${HEARD_AS[e.mode ?? ""] ?? ""}`;

function viewOf(i: BarInput): BarView {
  const s = i.sound,
    e = i.ear;
  const f = e ? i.fmt(e.mhz, e.mode) : "";
  const refused = i.refusal && e ? barRefusalWords(i.refusal, i.fmt(i.refusal.mhz, e.mode)) : null;
  const earSub = (muted: boolean, extra?: string) =>
    [
      e ? bandPart(e, i) : null,
      e?.receiver ? `on ${RX(e.receiver)}` : null,
      muted ? "sound off" : null,
      extra ?? null,
    ]
      .filter(Boolean)
      .join(" · ");

  // a recording, with the live sound it paused (an internet address paused stops by itself a few
  // seconds after: then why, and nothing to go back to)
  if (s.replay) {
    const w = s.waiting,
      wf = w && (w.id === i.earSource ? (e ? f : null) : w.label);
    const gone = w && isTrial(w.id) && i.trial?.id === w.id && i.trial.stopped ? i.trial : null;
    const warn = gone
      ? `${gone.name || w!.label}: ${trialStoppedWords(gone)}`
      : w
        ? `live ${wf ?? w.label} paused while this plays`
        : null;
    return {
      ...none,
      kind: "recording",
      name: `Recording · ${s.label}`,
      sub: "",
      warn,
      can: { ...NONE, back: !!w && !gone, stop: true, volume: true },
      say: `Playing a recording: ${s.label}${warn ? `; ${warn}` : ""}.`,
    };
  }
  // the ear stopped by itself: why, until it is heard again or closed (its sound ends with it)
  const stopped = (): BarView => {
    const why = stoppedWords(e!, f);
    return {
      ...none,
      kind: "stopped",
      name: earName(e!, i.stationName),
      freq: `${f} MHz`,
      sub: earSub(false),
      warn: refused ?? why,
      can: { ...NONE, again: i.here, close: true },
      say: refused ?? why,
    };
  };
  // hearing whoever talks on a band: the band, the channel someone talks on (held there), Stop;
  // no step or Keep, which would hear one frequency instead
  const scanning = (elsewhere: boolean): BarView => {
    const sc = e!.scan!,
      name = scanName(e!.band ? i.bandName(e!.band) : null),
      held = sc.holding_mhz != null;
    const n = sc.freqs_mhz.length;
    const sub = [
      `${n} ${n === 1 ? "channel" : "channels"}`,
      e!.receiver ? `on ${RX(e!.receiver)}` : null,
      held ? null : "waiting for someone to talk",
      !elsewhere && s.muted ? "sound off" : null,
      elsewhere ? "not playing in this window" : null,
    ]
      .filter(Boolean)
      .join(" · ");
    return {
      ...none,
      kind: elsewhere ? "elsewhere" : "ear",
      name,
      freq: held ? `${f}, held` : null,
      sub,
      warn: refused,
      can: elsewhere
        ? { ...NONE, play: true, stop: true }
        : { ...NONE, mute: true, stop: true, volume: true },
      say:
        refused ??
        `${name}: ${held ? `someone talks on ${f} MHz` : "waiting for someone to talk"}${elsewhere ? ", not in this window" : ""}.`,
    };
  };
  // the ear, sounding here
  if (s.playing === i.earSource) {
    // asked for, not yet told
    if (!e)
      return {
        ...none,
        kind: "ear",
        name: null,
        freq: s.label,
        sub: "Tuning in…",
        can: { ...NONE, stop: true, volume: true },
        say: `Tuning in to ${s.label}.`,
      };
    if (e.stopped) return stopped();
    if (e.scan) return scanning(false);
    const name = earName(e, i.stationName),
      keep = i.here && i.open === true && !e.kept && (i.kept == null || !near(i.kept, e.mhz));
    const kept = i.kept != null && near(i.kept, e.mhz);
    // what it hears, in words (nothing for clear), and while only noise the station nearest; the
    // step and Keep stay as they are
    const hears = i.hears ?? null,
      nearest = (i.here && i.nearest) || null;
    const playing = `Playing ${name ? `${name}, ` : ""}${f} MHz${e.receiver ? ` on receiver ${RX(e.receiver)}` : ""}.`;
    const squelch = e.squelch_words,
      hearNote = i.hearNote || null;
    const said = [playing, hears && (/[.!?]$/.test(hears) ? hears : `${hears}.`), hearNote, squelch]
      .filter(Boolean)
      .join(" ");
    return {
      ...none,
      kind: "ear",
      name,
      freq: `${f} MHz`,
      sub: earSub(s.muted),
      warn: refused,
      note: kept ? "Your station: written whenever a receiver covers it." : null,
      hears,
      nearest,
      squelch,
      hearNote,
      can: {
        ...NONE,
        step: i.here,
        down: i.here && i.steps.down != null,
        up: i.here && i.steps.up != null,
        keep,
        mute: true,
        stop: true,
        volume: true,
      },
      say: refused ?? said,
    };
  }
  // an internet address heard before anyone keeps it: its name, where it comes from, nothing kept,
  // and Keep (the one Keep, on this machine) while it plays; why it stopped, once it has
  const t = i.trial ?? null;
  const trialStopped = (id: string, label: string | null): BarView => {
    const why = trialStoppedWords(t!),
      name = t!.name || label || "The address";
    return {
      ...none,
      kind: "stopped",
      name,
      sub: TRIAL_LINE,
      warn: why,
      can: { ...NONE, close: true },
      say: `${name}: ${why}`,
      trial: id,
    };
  };
  if (isTrial(s.playing)) {
    const mine = t?.id === s.playing ? t : null;
    if (mine?.stopped) return trialStopped(s.playing, s.label);
    const name = mine?.name || s.label,
      opening = !!i.trialsKnown && (!mine || mine.state === "starting");
    return {
      ...none,
      kind: "trial",
      name,
      sub: [TRIAL_LINE, opening ? "opening…" : null, s.muted ? "sound off" : null]
        .filter(Boolean)
        .join(" · "),
      can: { ...NONE, keep: i.here, mute: true, stop: true, volume: true },
      say: opening
        ? `Opening ${name}, from the internet.`
        : `Playing ${name}, from the internet, through Wavescribe. Nothing is kept.`,
      trial: s.playing,
    };
  }
  // a station live
  if (s.playing) {
    const sf = i.stationFreq?.(s.playing) ?? null;
    return {
      ...none,
      kind: "station",
      name: s.label,
      freq: sf ? `${sf} MHz` : null,
      sub: s.muted ? "Live · sound off" : "Live",
      can: { ...NONE, mute: true, stop: true, volume: true },
      say: `Playing ${s.label}, live.`,
    };
  }
  // the address played here stopped by itself: why, until closed
  if (!s.playing && i.lastTrial && t?.id === i.lastTrial && t.stopped)
    return trialStopped(t.id, null);
  if (!e) return none;
  if (e.stopped) return stopped();
  if (e.scan) return scanning(true);
  // the ear plays on the server, but not in this window (after a reload, or from another one)
  return {
    ...none,
    kind: "elsewhere",
    name: earName(e, i.stationName),
    freq: `${f} MHz`,
    sub: earSub(false, "not playing in this window"),
    warn: refused,
    can: { ...NONE, play: true, stop: true },
    say: refused ?? `${f} MHz plays, not in this window.`,
  };
}
