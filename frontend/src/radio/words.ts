// What the Radio screen says, in one place: what is kept of each kind of radio and for how long,
// whether Keep is offered and whether it asks first, how many were heard in each band, what a
// receiver is doing, and where a kept station stands. Pure functions of what the server sends,
// so they can be tested without a page.
import {
  daysOf,
  kindFact,
  keptOf,
  type KindNames,
  type KindRules,
  kindWarning,
} from "../lib/kinds";
import { audioDaysOf, textDaysOf } from "../lib/retention";
import { khzFirst } from "../manage/bands";
import type { Heard, KeptStation, Policies, Policy, RadioReceiver, Retention } from "./data";
import type { StayTeaches } from "./marks";
import { foundWord as foundOf, keptNothing, offering, type Rules } from "./offers";
import type { HeldElsewhere, Trouble } from "./trouble";

/** A receiver's letter, as the page names receivers. */
export const rxName = (id: string) => id.toUpperCase();

/** The receivers' colour tokens, by letter, each with the scale band's neutral it shows until
 * the theme gives the token a colour. */
const RX_TOKENS = [
  ["a", "--band-ink"],
  ["b", "--band-ink-2"],
  ["c", "--band-lamp-off"],
] as const;

/** Each receiver's colour, as a CSS value, by id: receivers A, B and C read their own token
 * (`--rx-a`, `--rx-b`, `--rx-c`) wherever they are listed; any other id takes a token no
 * receiver has, in the order given (and they repeat past three). */
export function rxColours(ids: readonly string[]): Record<string, string> {
  const token: Record<string, (typeof RX_TOKENS)[number]> = {},
    used = new Set<string>();
  for (const id of ids) {
    const t = RX_TOKENS.find(([k]) => k === id.toLowerCase());
    if (t && !used.has(t[0])) {
      token[id] = t;
      used.add(t[0]);
    }
  }
  let n = 0;
  for (const id of ids) {
    if (token[id]) continue;
    const t = RX_TOKENS.find(([k]) => !used.has(k)) ?? RX_TOKENS[n++ % RX_TOKENS.length];
    token[id] = t;
    used.add(t[0]);
  }
  return Object.fromEntries(
    Object.entries(token).map(([id, [k, ink]]) => [id, `var(--rx-${k}, var(${ink}))`]),
  );
}

/** A frequency to the 10 Hz it needs, trailing zeros dropped: broadcast FM from one decimal
 * ("94.1", "92.25"), everything else from the kHz ("145.500", "446.00625"). The same wherever a
 * frequency is named: the dial, the panel, the list and the bar. */
export function fmtMhz(mhz: number, mode?: string | null): string {
  return mhz.toFixed(5).replace(mode === "wfm" ? /(\.\d\d*?)0+$/ : /(\.\d{3}\d*?)0+$/, "$1");
}

/** A find the server says to hear first (`listen_first`: a signal on medium wave or shortwave,
 * not yet listened to): never offered as a station, the one act on it is to hear it; `note` is
 * the server's sentence for it, as it is. Null for any other find. */
export function listenFirst(
  h: Pick<Heard, "listen_first" | "note"> | null | undefined,
): { note: string | null } | null {
  return h?.listen_first ? { note: h.note?.trim() || null } : null;
}

/** A list of finds in order: those the server saw sidebands beside first, then by frequency;
 * sidebands are never shown, only ordered by. */
export const sidebandsFirst = (
  a: { mhz: number; sidebands?: boolean },
  b: { mhz: number; sidebands?: boolean },
): number => Number(!!b.sidebands) - Number(!!a.sidebands) || a.mhz - b.mhz;

/** What the page calls something found at `mhz` that has no name yet: below 30 MHz (medium wave,
 * shortwave) a "signal" until it has been listened to, since much there is noise or data; above,
 * a "station". 30 MHz is the server's AUTO_NOTE_BELOW_HZ (radio/bandplan.py), where a band's
 * auto_note starts; no band straddles it, so the two agree. */
export const findNoun = (mhz: number): "signal" | "station" => (mhz < 30 ? "signal" : "station");

/** A place as a heading says it: in a medium wave or shortwave broadcast band (`band`, its id), in
 * kHz alone, as people say it there ("6070 kHz"; MHz stays for copying and the title); elsewhere
 * below 30 MHz, MHz with its kHz beside ("28.400 MHz (28400 kHz)"); else MHz ("94.1 MHz"). */
export function mhzWords(mhz: number, mode?: string | null, band?: string | null): string {
  const khz = `${khzOf(mhz)} kHz`;
  if (inKhz(mhz, band)) return khz;
  const f = `${fmtMhz(mhz, mode)} MHz`;
  return mhz < 30 ? `${f} (${khz})` : f;
}

export const khzOf = (mhz: number) => `${+(mhz * 1000).toFixed(3)}`;

/** A frequency in a close-up (closeup.ts): in kHz below 30 MHz ("7400 kHz"), else in MHz. */
export const closeMhz = (mhz: number) => (mhz < 30 ? `${khzOf(mhz)} kHz` : `${fmtMhz(mhz)} MHz`);
/** …and its number alone, where the unit is said once nearby ("5905", "446.006"). */
export const closeNum = (mhz: number) => (mhz < 30 ? khzOf(mhz) : fmtMhz(mhz));
/** The part a close-up shows: "5900–6200 kHz" below 30 MHz, else "446.00–446.20 MHz". */
export const closeRange = (lo: number, hi: number) =>
  hi < 30 ? `${khzOf(lo)}–${khzOf(hi)} kHz` : `${fmtRange(lo, hi)} MHz`;
/** Whether a place is written in kHz first: below 30 MHz in medium wave or shortwave. */
const inKhz = (mhz: number, band?: string | null) => mhz < 30 && khzFirst(band);

/** The listening bar's frequency, as mhzWords writes it: its figure and unit ("6030", "kHz"). */
export const tunerFigure = (mhz: number, mode?: string | null, band?: string | null) =>
  inKhz(mhz, band)
    ? { shown: khzOf(mhz), unit: "kHz" as const }
    : { shown: fmtMhz(mhz, mode), unit: "MHz" as const };

/** A receiver's window, "92.22–94.38". */
export const fmtRange = (lo: number, hi: number) => `${lo.toFixed(2)}–${hi.toFixed(2)}`;

/** A band's extent, "87.5–108 MHz". */
export const bandRange = (b: { start_mhz: number; stop_mhz: number }, unit = true) =>
  `${+b.start_mhz.toFixed(3)}–${+b.stop_mhz.toFixed(3)}${unit ? " MHz" : ""}`;

export const days = (n: number) => (n === 1 ? "1 day" : `${+n.toFixed(1)} days`);

/** Whether what is heard of a kind is only shown as it comes, never stored: nothing of it is kept
 * now, as the server's table says (offers.ts keptNothing). */
export const shownLive = (cls: string, policies: Policies) => keptNothing(policies, cls);

/** What is kept of a kind of radio once kept, from its policy and the store's own retention:
 * "text kept 365 days · sound kept 7 days". */
export function keptFor(cls: string, policies: Policies, retention: Retention | null): string {
  const p = policies[cls];
  const own = daysOf(p?.text_days); // "keep" (null): as long as the store keeps text
  const text = own === null ? textDaysOf(retention) : own; // the store's "keep": no age limit
  const words = text ? `text kept ${days(text)}` : "text kept";
  const soundDays = audioDaysOf(retention); // null: "never", or none recorded on this run
  const audio = !!p?.audio && (!retention || (retention.recording && soundDays !== null));
  const sound = !audio
    ? "sound not kept"
    : soundDays
      ? `sound kept ${days(soundDays)}`
      : "sound kept";
  return `${words} · ${sound}`;
}

/** The keeping line under a band, a frequency or one of your stations: what is kept once it is
 * added ("band"), that nothing is kept until it is ("hand"), or what is kept of it ("kept"). */
export function keepText(
  cls: string,
  kind: "band" | "hand" | "kept",
  policies: Policies,
  retention: Retention | null,
): string {
  // a kind with a fact (no words to keep) and one shown live: what is kept, as the server says it
  if (kindFact(policies, cls) || shownLive(cls, policies))
    return keptOf(policies, cls)?.line ?? "Shown live · nothing kept";
  if (kind === "hand") return "Nothing is kept until you add it";
  const line = keptFor(cls, policies, retention);
  return kind === "band" ? `Once added: ${line}` : line[0].toUpperCase() + line.slice(1);
}

/** The policies as the page reads them, from the radio view: each kind's, with what may be done
 * with it now (the confirmations' `kind_rules`: offers.ts reads it), the sentence of each of its
 * confirmations not given yet (`says`, by act; `asks`, listening's), and its warning (the
 * confirmations' `kind_names`). Read here, not in data.ts, so the playing bar has it without the
 * Radio page's module. */
export function policiesOf(raw: unknown, confirmations: unknown): Policies {
  const o = (v: unknown): Record<string, unknown> =>
    v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
  const conf = o(confirmations),
    kinds = o(conf.kinds),
    rules = o(conf.kind_rules) as KindRules,
    names = o(conf.kind_names) as KindNames,
    out: Policies = {};
  for (const [kind, p] of Object.entries(o(raw))) {
    const c = o(kinds[kind]),
      acts = o(c.acts),
      sentences = o(c.says),
      says: Record<string, string> = {};
    for (const [act, given] of Object.entries(acts)) {
      const line = sentences[act];
      if (given == null && typeof line === "string" && line.trim()) says[act] = line;
    }
    out[kind] = {
      ...(p as Policy),
      ...rules[kind],
      says,
      asks: says.listen ?? null,
      warning: kindWarning(names, kind),
    };
  }
  return out;
}

/** Whether Add as a station is offered for a kind of radio, and the tick it waits for first: open,
 * or behind the server's sentence for the confirmation it waits for (with the kind's warning), as
 * the server's table says (offers.ts); else not offered, with the kind's fact where it has one.
 * Nothing off the band plan is offered. */
export function keepRule(
  cls: string | null | undefined,
  policies: Rules,
): { offer: boolean; tick: string | null; warning: string | null; fact: string | null } {
  const o = cls ? offering(policies, cls, "add") : { state: "none" as const };
  return {
    offer: o.state === "open" || o.state === "tick",
    tick: o.state === "tick" ? o.says : null,
    warning: o.state === "tick" ? o.warning : null,
    fact: o.state === "fact" ? o.fact : null,
  };
}

/** How many were heard in each band, by band id: every find counts, whatever its kind. */
export function bandCounts(
  heard: readonly Pick<Heard, "band" | "privacy">[],
): Record<string, number> {
  const n: Record<string, number> = {};
  for (const h of heard) if (h.band) n[h.band] = (n[h.band] || 0) + 1;
  return n;
}

/** "seen" for a find of a kind that stays quiet until hearing it is confirmed, else "found"
 * (offers.ts). */
export const foundWord = (cls: string, rules: Rules | null | undefined) => foundOf(rules, cls);

/** What a heard frequency is called: the name given to it, else the one it sends; null if none. */
export const heardName = (h: Pick<Heard, "user_name" | "name" | "rds">): string | null =>
  h.user_name || h.name || h.rds?.ps?.trim() || null;

/** The name heard within 6 kHz of `mhz` (heardName), or null. */
export function heardNameAt(heard: readonly Heard[], mhz: number): string | null {
  const h = heard.find((x) => Math.abs(x.mhz - mhz) <= 0.006);
  return h ? heardName(h) : null;
}

/** A receiver's trouble after "is", on its chip and in its lane's caption. */
export const TROUBLE_WORDS: Record<Trouble, string> = {
  unplugged: "unplugged",
  busy: "in use elsewhere",
  stalled: "not answering",
  failed: "not starting",
};

/** The sentence for a receiver's trouble: the server's own where it has one (what a kept station
 * waits for, radio/keeper.py), so the receivers bar, the lane and the kept list say the same. */
export function troubleSentence(id: string, t: Trouble): string {
  const A = rxName(id);
  if (t === "unplugged") return `Receiver ${A} isn't plugged in.`;
  if (t === "busy") return `Receiver ${A} is in use by another program.`;
  if (t === "stalled") return `Receiver ${A} isn't answering.`;
  return `Receiver ${A} doesn't start.`;
}

/** What happens next, after the sentence: `stations` whether stations are kept on the receiver,
 * `held` what holds it, where the server can tell, and `away` whether stations pinned to it are
 * written by another receiver meanwhile (they come back to it). */
export function troubleNext(
  t: Trouble,
  stations: boolean,
  held: HeldElsewhere | null,
  away = false,
): string {
  if (t === "unplugged")
    return stations
      ? "Its stations wait and start again when it's back."
      : away
        ? "Its stations come back to it when it's back."
        : "Its picture comes back when it's plugged in again.";
  if (t === "busy") {
    const who = held?.wavescribe
      ? "Another Wavescribe has it. This one tries again by itself when the other lets go of it."
      : held?.program
        ? `${held.program} has it. Wavescribe tries again by itself when ${held.program} lets go of it.`
        : "Wavescribe tries again by itself when that program lets go of it.";
    return stations
      ? `${who} Its stations wait until then.`
      : away
        ? `${who} Its stations come back to it then.`
        : who;
  }
  if (t === "stalled")
    return `Wavescribe is restarting it. ${stations ? "Its stations carry on" : away ? "Its stations come back to it" : "Its picture comes back"} when it answers again.`;
  return stations
    ? "Wavescribe tries it again by itself. Its stations wait until it starts."
    : away
      ? "Wavescribe tries it again by itself. Its stations come back to it when it starts."
      : "Wavescribe tries it again by itself.";
}

/** Told to a screen reader once a receiver in trouble sends again. */
export const troubleBack = (id: string) => `Receiver ${rxName(id)} is back.`;

/** The server's `hears_nothing`: null unless it says the receiver hears nothing. */
export function hearsNothingOf(x: unknown): { since: number | null } | null {
  if (!x || typeof x !== "object") return null;
  const since = (x as Record<string, unknown>).since;
  return { since: typeof since === "number" && Number.isFinite(since) ? since : null };
}

/** The chip's quiet word for a receiver that hears nothing, and the sentence its lane, its chip's
 * description and the simple list say; the likely cause is the manual's, a click on the link away. */
export const HEARS_NOTHING_WORD = "hears nothing";
export const hearsNothingSentence = (id: string) => `Receiver ${rxName(id)} hears nothing here.`;

/** A receiver the server sent to cover for another that can't run: the one it covers for (null
 * where the server doesn't say), and where it goes back to, in MHz, once that one is back. */
export interface Covering {
  for: string | null;
  back_to_mhz: number;
}

/** The server's `covering`: null unless it says where the receiver goes back to. */
export function coveringOf(x: unknown): Covering | null {
  if (!x || typeof x !== "object") return null;
  const o = x as Record<string, unknown>,
    back = o.back_to_mhz,
    who = o.for;
  if (typeof back !== "number" || !Number.isFinite(back)) return null;
  return { for: typeof who === "string" && who.trim() ? who.trim() : null, back_to_mhz: back };
}

/** A receiver's centre, as a move's line writes it (moved.ts's centreWords): "446.1 MHz". */
const centre = (mhz: number) => `${+mhz.toFixed(3)} MHz`;

/** What a covering receiver's lane, chip and row say, beside what it writes. */
export function coveringSentence(c: Covering): string {
  const back = centre(c.back_to_mhz);
  return c.for
    ? `Covering for ${rxName(c.for)}. Goes back to ${back} when ${rxName(c.for)} is back.`
    : `Covering for another receiver. Goes back to ${back} when that one is back.`;
}

/** What a screen reader is told as covers end where they said (`was`: each receiver's cover
 * before, by id; `now`: the receivers now): one that covered and now doesn't, at the centre it
 * was to go back to, went back. Not one the person moved (`mine`): their move forgets the cover
 * where they put it, and its own line says so. */
export function coverReturns(
  was: Readonly<Record<string, Covering | null | undefined>>,
  now: readonly Pick<RadioReceiver, "id" | "center_mhz" | "covering">[],
  mine: (id: string) => boolean = () => false,
): string {
  return now
    .filter((rx) => {
      const c = was[rx.id];
      return c && !rx.covering && Math.abs(rx.center_mhz - c.back_to_mhz) < 0.0005 && !mine(rx.id);
    })
    .map((rx) => `${rxName(rx.id)} went back to ${centre(was[rx.id]!.back_to_mhz)}.`)
    .join(" ");
}

/** The receivers that say they hear nothing, by id: those whose radio view says so, unless they
 * are in trouble (that says more). */
export const hearingNothing = (
  receivers: readonly Pick<RadioReceiver, "id" | "hears_nothing">[],
  inTrouble: (id: string) => boolean,
) => receivers.filter((rx) => rx.hears_nothing && !inTrouble(rx.id)).map((rx) => rx.id);

/** What a screen reader is told when receivers start to hear nothing (`was` to `now`, by id):
 * each one's sentence, once, as it appears; nothing as it goes. */
export function hearsNothingNews(was: readonly string[], now: readonly string[]): string {
  return [...now]
    .filter((id) => !was.includes(id))
    .sort()
    .map(hearsNothingSentence)
    .join(" ");
}

/** A receiver's trouble in words: `word` after "is", the `sentence`, and what happens `next`;
 * `stations`: kept stations wait on it. */
export interface TroubleWords {
  kind: Trouble;
  word: string;
  sentence: string;
  stations: boolean;
  next: string;
}

/** A receiver the person set aside for another program, in words: its lane's `line`, the
 * `sentence` its chip, its card and Hear say, and what happens meanwhile (`next`). Not a trouble:
 * the person chose it, so nothing is lit for it. */
export interface AsideWords {
  line: string;
  sentence: string;
  next: string;
}

/** The lane's line for a receiver set aside (the server's own words for its stations). */
export const ASIDE_LINE = "Set aside: Wavescribe isn't using it.";

/** A receiver set aside in words: `held`, the program the server sees holding it now; `stations`,
 * kept stations wait on it; `away`, stations pinned to it are written by another meanwhile. */
export function asideWords(
  id: string,
  held: HeldElsewhere | null,
  stations: boolean,
  away = false,
): AsideWords {
  const who = held?.wavescribe
    ? "Another Wavescribe has it now."
    : held?.program
      ? `${held.program} has it now.`
      : "Another program can use it now.";
  const kept = stations
    ? " Its stations wait for it, or another receiver writes them where one hears them."
    : away
      ? " Its stations are written by another receiver meanwhile."
      : "";
  return {
    line: ASIDE_LINE,
    sentence: `Receiver ${rxName(id)} is set aside for another program.`,
    next: `${who}${kept} Use it again to take it back.`,
  };
}

export interface Job {
  /** What it does, after its letter: "writing 2 stations", "free", "in use elsewhere". */
  words: string;
  /** Its running stations by name, split into those written and those only shown live. */
  writing: string[];
  showing: string[];
  /** Whether the page may move it now. */
  movable: boolean;
  /** Free: nothing runs on it (the ear may ride it: `hearing`). */
  free: boolean;
  /** What the ear does on it, where it rides it: "you hear 446.03125 on it" (scan.ts earRides). */
  hearing: string | null;
  /** What keeps it from sending, if anything does. */
  trouble: TroubleWords | null;
  /** Set aside for another program by the person (then nothing else is said of it). */
  aside?: AsideWords | null;
}

/** What a receiver is doing. `live(name)` says whether a station of it is only shown live;
 * `trouble` is what keeps it from sending (as the radio view says, trouble.ts), `stations`
 * whether kept stations wait on it, `away` whether stations pinned to it are written by
 * another receiver meanwhile (jobsOf says which), and `ear` what the ear does on it, where it
 * rides it (said instead of "free"). */
export function jobOf(
  rx: Pick<RadioReceiver, "id" | "busy_code" | "held_elsewhere" | "scanning" | "stations"> & {
    looking?: boolean;
    state?: string | null;
  },
  live: (st: { name: string; mhz: number }) => boolean,
  trouble: Trouble | null = null,
  stations = false,
  away = false,
  ear: string | null = null,
): Job {
  const on = rx.stations.filter((s) => s.running);
  const writing = on.filter((s) => !live(s)).map((s) => s.name),
    showing = on.filter(live).map((s) => s.name);
  const base = { writing, showing, free: false, trouble: null, hearing: null };
  // set aside for another program: said first, before what another program holding it would say
  // (the server's held_elsewhere may still name it: that is what it was set aside for)
  if (rx.state === "set_aside")
    return {
      ...base,
      writing: [],
      showing: [],
      words: "set aside",
      movable: false,
      aside: asideWords(rx.id, rx.held_elsewhere, stations, away),
    };
  if (trouble) {
    const words = {
      kind: trouble,
      word: TROUBLE_WORDS[trouble],
      sentence: troubleSentence(rx.id, trouble),
      next: troubleNext(trouble, stations, rx.held_elsewhere, away),
      stations,
    };
    return { ...base, words: words.word, movable: false, trouble: words };
  }
  // held by a look around: it sweeps, so it isn't moved; it comes back once the look is done
  if (rx.looking) return { ...base, words: "looking around", movable: false };
  if (rx.scanning || rx.busy_code === "scan") return { ...base, words: "scanning", movable: false };
  if (rx.busy_code === "live") return { ...base, words: "tuned by hand", movable: false };
  if (rx.busy_code === "monitor") return { ...base, words: "testing its antenna", movable: false };
  // Check my setup has it for about 15 s (radio/check.py), its stations paused meanwhile
  if (rx.busy_code === "check") return { ...base, words: "checking its setup", movable: false };
  const parts: string[] = [];
  if (writing.length)
    parts.push(`writing ${writing.length === 1 ? writing[0] : `${writing.length} stations`}`);
  if (showing.length)
    parts.push(`showing ${showing.length === 1 ? showing[0] : `${showing.length} channels`} live`);
  // the ear on it: said where "free" would be, or after what it writes
  const free = !parts.length;
  if (ear) parts.push(ear);
  if (!parts.length) return { ...base, words: "free", movable: true, free: true };
  return { ...base, words: parts.join(" · "), movable: true, free, hearing: ear };
}

export type Lamp = "on" | "wait" | "off";

/** A receiver's id, unless it is "any" (whichever covers it) or none. */
const oneRx = (id: string | null | undefined) => (id && id !== "any" ? id : null);

/** The receiver a kept station's line in the kept list names: for one waiting on a receiver's
 * trouble, the one the server says it waits for (`waiting_on`); from an older server that doesn't
 * say, the receiver in its sentence (`waiting_why`), else the one it is pinned to or given. For
 * one running, the one writing it. Null: none in particular. `ids`: the receivers. An older
 * server lists a station under the receiver it was last put on, which can be another (one that
 * took it over and failed too), so there a receiver's own list doesn't say this. */
export function keptOn(k: KeptStation, ids: readonly string[]): string | null {
  if (k.waiting === "unplugged" || k.waiting === "held") {
    const on = oneRx(k.waiting_on);
    if (on && ids.includes(on)) return on;
    const named = k.waiting_why?.trim().match(/^Receiver (\S+) /)?.[1];
    return (
      (named && ids.find((id) => rxName(id) === named)) || oneRx(k.pinned) || oneRx(k.receiver)
    );
  }
  if (k.waiting || k.kept === false || !k.running || k.out_of_reach) return null;
  return k.written_by ?? k.device ?? null;
}

/** The receiver a kept station is pinned to while another writes it (it goes back there once it
 * can), else null. */
export function pinnedAway(k: KeptStation): string | null {
  const pin = oneRx(k.pinned),
    by = k.written_by ?? k.device;
  return pin && k.running && !k.waiting && k.kept !== false && !k.out_of_reach && by && by !== pin
    ? pin
    : null;
}

/** What each receiver is doing (jobOf), by id: `trouble` gives each one's, and kept stations
 * wait on the receiver their line in the kept list names (keptOn), so its chip, its lane and the
 * kept list agree on which receiver that is; stations pinned to a receiver and written by another
 * meanwhile come back to it (pinnedAway). */
export function jobsOf(
  receivers: readonly RadioReceiver[],
  kept: readonly KeptStation[],
  trouble: (id: string) => Trouble | null,
  live: (st: { name: string; mhz: number }) => boolean,
  ear: { rx: string; words: string } | null = null,
): Record<string, Job> {
  const ids = receivers.map((rx) => rx.id),
    waited = new Set(kept.map((k) => keptOn(k, ids))),
    away = new Set(kept.map(pinnedAway));
  // a receiver another covers for gets its stations back too, pinned or not (the server's cover)
  for (const rx of receivers) if (rx.covering?.for) away.add(rx.covering.for);
  return Object.fromEntries(
    receivers.map((rx) => [
      rx.id,
      jobOf(
        rx,
        live,
        trouble(rx.id),
        waited.has(rx.id),
        away.has(rx.id),
        ear?.rx === rx.id ? ear.words : null,
      ),
    ]),
  );
}

/** Where a kept station stands: written (or shown live) now and by which receiver, waiting and
 * why, or off. The why is the server's (`waiting`); a receiver's trouble is told in the server's
 * sentence (`waiting_why`), the one its chip and lane show, and where an older server sends none,
 * in the same words for the receiver it waits for (`waiting_on`), else the one it is pinned to or
 * given. A station running on a receiver in trouble (`rxTrouble`, by receiver: one that stalled)
 * waits too, in that receiver's words. */
export function keptState(
  st: KeptStation,
  live: boolean,
  rxTrouble?: (rx: string) => TroubleWords | null,
): { lamp: Lamp; words: string } {
  const by = st.written_by ?? st.device;
  const now = (who: string | null | undefined) =>
    `${live ? "Shown live" : "Written"} now${who ? ` by ${rxName(who)}` : ""}`;
  const own = oneRx(st.waiting_on) ?? oneRx(st.pinned) ?? oneRx(st.receiver),
    why = st.waiting_why?.trim();
  // the server's own sentence where it already says it waits ("Waits for A: you moved B…"), as it is
  const trouble = (t: Trouble, none: string) =>
    why && /^wait/i.test(why) ? why : `Waiting: ${why || (own ? troubleSentence(own, t) : none)}`;
  switch (st.waiting) {
    case "off":
      return { lamp: "off", words: "Switched off" };
    case "confirm":
      return { lamp: "wait", words: "Waiting: needs your confirmation that you may receive it" };
    case "no_receiver":
      return { lamp: "wait", words: "Waiting: no receiver covers it" };
    case "unplugged":
      return {
        lamp: "wait",
        words: trouble("unplugged", "The receiver that covers it isn't plugged in."),
      };
    case "held":
      return {
        lamp: "wait",
        words: trouble("busy", "The receiver that covers it is in use by another program."),
      };
    case "turn":
      return { lamp: "wait", words: "Waiting its turn: Wavescribe writes no more at once" };
  }
  if (st.kept === false) return { lamp: "off", words: "Switched off" };
  if (st.running && !st.out_of_reach) {
    const t = by ? rxTrouble?.(by) : null;
    return t ? { lamp: "wait", words: `Waiting: ${t.sentence}` } : { lamp: "on", words: now(by) };
  }
  if (st.out_of_reach) return { lamp: "wait", words: "Waiting: no receiver covers it" };
  if (st.disabled || st.available === false)
    return { lamp: "off", words: st.reason ? `Off: ${st.reason}` : "Switched off" };
  return { lamp: "off", words: "Switched off" };
}

/** The receiver Keep sends, and what it says before it is pressed. A receiver lent where the
 * frequency plays (`lent`: to Hear it, or to be looked at there): its own id, so it stays there to
 * write it. Else, where a receiver's window covers the frequency (`cover`), "any": whichever covers
 * it writes it, and nothing moves. Else a free receiver (or, failing one, any that may move) goes
 * there, by its own id. Null: none can. */
export function keepWith(
  cover: string | null,
  free: string | null,
  movable: string | null,
  lent: string | null = null,
): { device: string; cover: string | null; hint: string } | null {
  if (lent)
    return {
      device: lent,
      cover: lent,
      hint: `${rxName(lent)} stays here to write it, rather than going back where it was.`,
    };
  if (cover) return { device: "any", cover, hint: `Written while ${rxName(cover)} covers it.` };
  const rx = free ?? movable;
  return rx ? { device: rx, cover: null, hint: `${rxName(rx)} goes there to write it.` } : null;
}

/** Keep's request, asked with `ask` (one POST /radio/tune on that device): on `device`; where that
 * is "any" and the server doesn't take it yet (code no_receiver: no receiver has that id), again on
 * `cover`, the receiver that covers the frequency. */
export async function keepVia<T>(
  ask: (device: string) => Promise<T>,
  device: string,
  cover: string | null,
): Promise<T> {
  try {
    return await ask(device);
  } catch (e) {
    if (device === "any" && cover && (e as { code?: unknown } | null)?.code === "no_receiver")
      return ask(cover);
    throw e;
  }
}

/** The ruler's two ends, at the top and the bottom of what the receivers reach. */
export const topNote = (hi: number) => `${+hi.toFixed(3)} MHz`;
export const bottomNote = (lo: number) => `${+lo.toFixed(3)} MHz`;

/** What taking back listening to a kind of radio stopped (the answer's `stopped`), with the
 * kind as the server names it: the ear, the receivers tuned by hand to it, and its stations,
 * switched off until it is confirmed again. What was found or heard stays. */
export function stoppedWords(
  name: string,
  s: { stations?: readonly string[]; ear?: boolean; tuned?: readonly string[] },
): string {
  const parts = [
    ...(s.ear ? ["Hear it"] : []),
    ...(s.tuned ?? []).map((d) => `listening by hand on ${rxName(d)}`),
  ];
  const list =
    parts.length < 2
      ? parts.join("")
      : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  const n = s.stations?.length ?? 0;
  const off = n
    ? ` ${n === 1 ? "Its station is" : `Its ${n} stations are`} switched off until you confirm again.`
    : "";
  return `Taken back: listening to ${name} asks you again.${list ? ` Stopped: ${list}.` : ""}${off} What was found or heard stays.`;
}

/** Said under a confirmation's tick once a button waiting for it is pressed: what it needs, never
 * the confirmation's own words, which are the server's (need.tsx ListenTick). */
export const CONFIRM_SAY = "Tick this first if it's true for you: only you can confirm it.";

/** What Stay here does, said under it: the free receiver moves there and stays, and nothing plays.
 * A staying receiver measures the shape and, where it may, listens for a moment (the server's
 * probe) without a sound here; nothing is written until a station is added. */
export const stayWords = (rx: string) => `${rxName(rx)} goes there and stays.`;

/** Stay here's words, from what staying would learn (the ladder's `stay_teaches`): more (a name,
 * its sound, a voice) where a staying receiver may listen for a moment, else only its shape. */
export const stayLabel = (t: StayTeaches) =>
  t === "shape" ? "Stay here to see its shape" : "Stay here to learn more";
export const stayTitle = (t: StayTeaches) =>
  t === "shape"
    ? "A free receiver moves here and stays: it shows the shape, nothing plays"
    : "A free receiver moves here and stays: it listens for a moment, nothing plays";

/** Why no receiver can take it: each one and what it is doing, in the words its handle says. */
export function noFreeWords(
  ids: readonly string[],
  jobs: Record<string, Pick<Job, "words"> | undefined>,
): string {
  const parts = ids.map((id) => `${rxName(id)} is ${jobs[id]?.words ?? "busy"}`);
  const list =
    parts.length > 1
      ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`
      : (parts[0] ?? "");
  return list ? `No receiver is free: ${list}.` : "No receiver is free.";
}

/** Why a receiver resists a move: the kept stations pinned to it (by name), which a move that
 * would stop them asks about first (Move anyway, or Leave it); null for none. */
export function pinWords(names: readonly string[]): string | null {
  if (!names.length) return null;
  const list =
    names.length === 1
      ? names[0]
      : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return `It is pinned to ${list}: a move that would stop ${names.length === 1 ? "it" : "them"} asks first.`;
}

/** The kept stations pinned to each receiver, by name, by receiver id; one kept on "any" is pinned
 * to none. */
export function pinsOf(
  kept: readonly Pick<KeptStation, "name" | "pinned">[],
): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const k of kept) if (k.pinned && k.pinned !== "any") (out[k.pinned] ??= []).push(k.name);
  return out;
}
