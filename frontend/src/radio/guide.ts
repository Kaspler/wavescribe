// A band explained to someone who knows no radio: what's on the air there, how often, what
// Wavescribe does with it, and what it takes to receive it. One shape for every band, keyed by
// the band plan's ids (bands.toml); the only place the page says what a band is (manage/bands.ts
// keeps the names). The plan already gives the band for the region in use, so
// none of this names a region. What Wavescribe does comes from the class's rules as the server
// sends them (its table, offers.ts), never from here: what may be done, and a fact where one
// rules it out.
import type { Policies, Retention } from "./data";
import { kindFact } from "../lib/kinds";
import type { AntennaKind } from "./setup/model";
import { days, shownLive } from "./words";

export interface BandGuide {
  /** What's on the air there: who, and speech or data. */
  on: string;
  /** How often it's busy; left out where that isn't known for sure. */
  busy?: string;
  /** Antenna kinds (the catalogue's keys) that suit it, in the picker's order, each shown only
   * where the catalogue agrees. */
  antennas?: string[];
  /** One more line on receiving it well, where there is one worth saying. */
  tip?: string;
}

const FM: BandGuide = {
  on: "Radio stations: music, news and talk. Many send their name along with the sound, so a station found here names itself.",
  busy: "On the air all day.",
  antennas: ["dipole", "rod", "fm"],
  tip: "Even a small indoor antenna hears the strong stations nearby; one by a window or outdoors brings in more distant ones.",
};
const AIR: BandGuide = {
  on: "Pilots and air traffic control, in short calls with silence between. Some airports also read out the weather and the runway in use, over and over.",
  busy: "Busy by day near airports and under flight paths, quieter at night.",
  antennas: ["dipole", "whip", "discone"],
  tip: "Aircraft high in the sky are heard from far away, the control tower only nearby. Put the antenna as high as you can.",
};
const HAM2: BandGuide = {
  on: "Licensed radio amateurs talking to each other, often through repeaters on high ground that pass a voice on over a wide area. Some of it is data or digital voice, which shows as a signal only.",
  busy: "Busiest in the evenings and at weekends.",
  antennas: ["dipole", "rubber", "glass-amateur"],
};
const HAM70: BandGuide = {
  on: "Licensed radio amateurs, mostly through repeaters nearby: stations on high ground that pass a voice on. Some of it is digital voice, which shows as a signal only.",
  busy: "Busiest in the evenings and at weekends.",
  antennas: ["dipole", "rubber", "glass-amateur"],
};
const MW: BandGuide = {
  on: "Medium-wave (AM) radio stations: news, talk and music. After dark, stations from far away come in too.",
  busy: "On the air all day.",
};

export const GUIDE: Record<string, BandGuide> = {
  fm: FM,
  "fm-americas": FM,
  "fm-japan": { ...FM, on: "Radio stations: music, news and talk.", antennas: ["dipole", "rod"] },
  airband: AIR,
  "airband-25": AIR,
  marine: {
    on: "Ships, harbours and coast stations. A call goes out on channel 16, then the talk moves to another channel. Coast stations read out weather and safety messages at set times.",
    busy: "Busy near the coast and on big rivers; inland, mostly silent.",
    antennas: ["dipole", "whip", "glass-marine"],
    tip: "Height matters more than anything.",
  },
  "weather-us": {
    on: "Weather forecasts and warnings, read out without a break.",
    busy: "On the air all the time, where a transmitter is in range.",
    antennas: ["dipole", "rubber", "whip"],
  },
  "2m": HAM2,
  "2m-wide": HAM2,
  "70cm": HAM70,
  "70cm-wide": HAM70,
  "land-mobile-vhf": {
    on: "The two-way radio of businesses and services: taxis, utilities, building sites and some public services, each on channels of its own. Some of it is digital, which shows as a signal only.",
    busy: "Mostly in working hours.",
  },
  pmr446: {
    on: "Licence-free walkie-talkies anyone can buy, used by families, on building sites and at events. Their range is short.",
    busy: "Now and then, more at weekends and during events.",
  },
  frs: {
    on: "Walkie-talkies used by families and outdoor groups (FRS and GMRS). Most of them reach only a short way.",
    busy: "Now and then, more at weekends.",
  },
  srd433: {
    on: "Car keys, weather stations, doorbells and other gadgets send short bursts of data here. Where they're allowed, low-power walkie-talkies talk here too.",
    busy: "Short bursts at any time.",
  },
  cb: {
    on: "Citizens' band: shared channels used by drivers and hobbyists.",
    busy: "Often quiet. On some days, when conditions carry signals far, voices from other countries come in.",
  },
  dab: {
    on: "Radio stations sent digitally, several sharing one signal.",
    busy: "On the air all the time where it's broadcast.",
  },
  "digital-emergency": {
    on: "The radio of police, fire and ambulance services. It's digital.",
    busy: "Its masts send all the time, whether or not anyone is talking.",
  },
  dvbt: {
    on: "Television channels sent digitally, several sharing one signal.",
    busy: "On the air all the time.",
  },
  cellular: {
    on: "Mobile phone networks: the masts, and the phones near them.",
    busy: "The masts send all the time.",
  },
  adsb: {
    on: "Aircraft send where they are, how high and how fast they fly, in short digital bursts several times a second.",
    busy: "Busy wherever aircraft fly within range.",
  },
  mw: MW,
  "mw-americas": MW,
  gnss: {
    on: "GPS, Galileo and other navigation satellites. Their signals arrive weaker than the hiss every receiver hears, so they don't show up here.",
    busy: "On the air all the time.",
  },
};

/** A band as the guide needs it. */
export interface GuideBand { id: string; start_mhz: number; stop_mhz: number; privacy: string; tunable: boolean }

/** An antenna that suits a band: its kind, the length to pull it out to where it has one (rabbit
 * ears each arm, the rod its whole length: the server's `set_cm` for the band), and how it is
 * said. */
export interface GuideAntenna { kind: AntennaKind; cm: number | null; words: string }

/** Whether the catalogue says an antenna of `kind`, as it comes, is made for band `band` (its
 * reach there is `tuned`). */
export const madeFor = (kind: AntennaKind, band: string): boolean => kind.reach?.find((r) => r.band === band)?.fit === "tuned";

/** The antennas from the picture set that suit a band, as the guide lists them, from the server's
 * catalogue of `kinds` (none until it is in): one whose length is set where the catalogue gives
 * a length for the band (`set_cm`), one of a fixed size only where the catalogue says it is made
 * for the band. The page works out no length. */
export function guideAntennas(b: GuideBand, kinds: readonly AntennaKind[]): GuideAntenna[] {
  const out: GuideAntenna[] = [];
  for (const key of GUIDE[b.id]?.antennas ?? []) {
    const kind = kinds.find((k) => k.key === key);
    if (!kind) continue;
    const cm = kind.set_cm?.[b.id] ?? null;
    const fits = kind.size ? cm != null : madeFor(kind, b.id);
    if (!fits) continue;
    const name = kind.group ? `${kind.group.replace(/^White f/, "F")} ${kind.name.replace(/^For /, "for ")}` : kind.name;
    const words = cm == null ? name : kind.size?.label === "per arm" ? `${name}, each arm about ${cm} cm` : `${name}, about ${cm} cm`;
    out.push({ kind, cm, words });
  }
  return out;
}

/** What Wavescribe does with what's said there, from the class's rules as the server sends them:
 * the kind's fact where one rules out hearing it (no decoder), shown live and not kept, or written
 * down and kept for so long (with its sound, where that is kept). */
export function doesWords(b: GuideBand, policies: Policies, retention: Retention | null): string {
  const fact = kindFact(policies, b.privacy);
  if (fact) return fact;
  if (shownLive(b.privacy, policies)) return "Wavescribe shows what's said live, as it's said. Nothing is written down or kept.";
  const p = policies[b.privacy];
  const lead = b.privacy === "broadcast" ? "Wavescribe writes down what's said on a station you add." : "Wavescribe writes down what's said on a channel you add or a band you watch.";
  const text = p?.text_days ?? null;
  const sound = !!p?.audio && (!retention || (retention.recording && (retention.audio_days ?? 0) > 0));
  const words = text ? `kept ${days(text)} on this Mac` : "kept as long as everything else";
  // the sound ages out with the store's recordings: said apart where that isn't the words' days
  const soundDays = sound ? retention?.audio_days ?? null : null;
  const kept = !sound ? `The words are ${words}; no sound is kept.`
    : soundDays && (!text || Math.abs(soundDays - text) > 1e-6) ? `The words are ${words}, the sound ${days(soundDays)}.`
    : `The words and the sound are ${words}.`;
  return `${lead} ${kept}`;
}

/** Where listening to the class asks first: that Wavescribe asks once for the kind, the first
 * time, or that it was confirmed. Nothing where a fact rules hearing it out. */
export function asksWords(b: GuideBand, policies: Policies): string | null {
  const p = policies[b.privacy];
  if (kindFact(policies, b.privacy) || !p?.needs_ack) return null;
  if (!p.asks) return "You confirmed you may listen to this kind of radio, so nothing here asks again.";
  const what = shownLive(b.privacy, policies) ? "plays or shows" : "plays or writes down";
  return `The first time it ${what} anything of this kind of radio, Wavescribe asks you to confirm, once, that you may listen to it where you are.`;
}

/** Whether the small USB receiver reaches the band. */
export const reachWords = (b: GuideBand): string =>
  b.tunable ? "The small USB receiver reaches it." : "The small USB receiver doesn't reach it.";

/** The whole guide for a band, in its order; null for a band it has no words for. */
export interface GuideLines { on: string; busy: string | null; does: string; asks: string | null; reach: string; antennas: GuideAntenna[]; tip: string | null }
export function guideOf(b: GuideBand, policies: Policies, retention: Retention | null, kinds: readonly AntennaKind[]): GuideLines | null {
  const g = GUIDE[b.id];
  if (!g) return null;
  const antennas = guideAntennas(b, kinds);
  return {
    on: g.on, busy: g.busy ?? null, does: doesWords(b, policies, retention), asks: asksWords(b, policies),
    reach: reachWords(b), antennas, tip: antennas.length ? g.tip ?? null : null,
  };
}
