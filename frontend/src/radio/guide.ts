// A band explained to someone who knows no radio: what's on the air there, how often, what
// Wavescribe does with it, and what it takes to receive it. One shape for every band, keyed by
// the band plan's ids (bands.toml); the only place the page says what a band is (manage/bands.ts
// keeps the names). The plan already gives the band for the region in use, so
// none of this names a region. What Wavescribe does comes from the class's rules as the server
// sends them (its table, offers.ts), never from here: what may be done, and a fact where one
// rules it out.
import type { Policies, Retention } from "./data";
import { daysOf, kindFact } from "../lib/kinds";
import { AIR_HF_IDS, HAM_HF_IDS, SHIPS_HF_IDS, SW_IDS } from "../manage/bands";
import { audioDaysOf } from "../lib/retention";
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
  antennas: ["wire", "loop"],
  tip: "A long wire outside, or a loop turned towards the station, hears far more than a short antenna indoors.",
};
const SW: BandGuide = {
  on: "International broadcasters: news, talk and music from far away, often in several languages.",
  busy: "After dark: 49, 41 and 31 m. By day: 25 m and up.",
  antennas: ["wire"],
  tip: "A long wire outside hears far more than any short antenna indoors.",
};
const HAM_HF: BandGuide = {
  on: "Licensed radio amateurs talking across countries and continents. Much of it is Morse or data, which shows as a signal only.",
  busy: "Busiest in the evenings and at weekends; which band carries far changes through the day.",
  antennas: ["wire"],
};
const SHIPS_HF: BandGuide = {
  on: "Ships far out at sea and coast stations: calls, weather and safety messages. Much of it is data, which shows as a signal only.",
  antennas: ["wire"],
};
const AIR_HF: BandGuide = {
  on: "Aircraft over the oceans reporting to air traffic control, and weather read out for pilots at set times.",
  antennas: ["wire"],
};

const each = (ids: readonly string[], g: BandGuide) =>
  Object.fromEntries(ids.map((id): [string, BandGuide] => [id, g]));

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
  ...each(SW_IDS, SW),
  ...each(HAM_HF_IDS, HAM_HF),
  ...each(SHIPS_HF_IDS, SHIPS_HF),
  ...each(AIR_HF_IDS, AIR_HF),
  gnss: {
    on: "GPS, Galileo and other navigation satellites. Their signals arrive weaker than the hiss every receiver hears, so they don't show up here.",
    busy: "On the air all the time.",
  },
};

/** A band as the guide needs it. */
export interface GuideBand {
  id: string;
  start_mhz: number;
  stop_mhz: number;
  privacy: string;
  tunable: boolean;
  /** "ssb" where voice is mostly single sideband (manage/bands.ts). */
  voice?: "ssb" | null;
  /** The server's note for it (single sideband); null for nothing. */
  note?: string | null;
  /** Why no receiver here reaches it, in the server's words; null where one does. */
  reach_note?: string | null;
  /** Where scans offer nothing found yet (medium wave), in the server's words; null elsewhere. */
  finds_note?: string | null;
}

/** An antenna that suits a band: its kind, the length to pull it out to where it has one (rabbit
 * ears each arm, the rod its whole length: the server's `set_cm` for the band), and how it is
 * said. */
export interface GuideAntenna {
  kind: AntennaKind;
  cm: number | null;
  words: string;
}

/** Whether the catalogue says an antenna of `kind`, as it comes, is made for band `band` (its
 * reach there is `tuned`). */
export const madeFor = (kind: AntennaKind, band: string): boolean =>
  kind.reach?.find((r) => r.band === band)?.fit === "tuned";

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
    const name = kind.group
      ? `${kind.group.replace(/^White f/, "F")} ${kind.name.replace(/^For /, "for ")}`
      : kind.name;
    const words =
      cm == null
        ? name
        : kind.size?.label === "per arm"
          ? `${name}, each arm about ${cm} cm`
          : `${name}, about ${cm} cm`;
    out.push({ kind, cm, words });
  }
  return out;
}

/** What Wavescribe keeps of what's said there, in one line, from the class's rules as the server
 * sends them: the kind's fact where one rules out hearing it (no decoder), shown live and not
 * kept, or the words kept for so long (with the sound, where that is kept). */
export function doesWords(b: GuideBand, policies: Policies, retention: Retention | null): string {
  const fact = kindFact(policies, b.privacy);
  if (fact) return fact;
  if (shownLive(b.privacy, policies)) return "Shown live; nothing kept.";
  const p = policies[b.privacy];
  const text = daysOf(p?.text_days);
  const recorded = audioDaysOf(retention); // null: "never", or none recorded on this run
  const sound = !!p?.audio && (!retention || (retention.recording && recorded !== null));
  const long = text ? days(text) : "as long as everything else";
  // the sound ages out with the store's recordings: said apart where that isn't the words' days
  const soundDays = sound ? recorded : null;
  if (!sound) return `Words kept ${long}; no sound.`;
  if (soundDays && (!text || Math.abs(soundDays - text) > 1e-6))
    return `Words kept ${long}, sound ${days(soundDays)}.`;
  return `Words and sound kept ${long}.`;
}

/** Where listening to the class was confirmed, the state, said beside the way to take it back.
 * That Wavescribe asks first is said once, at the tick, when it asks; nothing here otherwise. */
export function asksWords(b: GuideBand, policies: Policies): string | null {
  const p = policies[b.privacy];
  if (kindFact(policies, b.privacy) || !p?.needs_ack || p.asks) return null;
  return "You confirmed this kind.";
}

/** Whether a receiver here reaches the band; where none does, why, in the server's words. */
export const reachWords = (b: GuideBand): string =>
  b.tunable ? "The small USB receiver reaches it." : (b.reach_note ?? "");

/** The whole guide for a band, in its order; null for a band it has no words for. `on` is one
 * line (its first sentence); `more`, the rest of it, goes in the fold with what it takes. */
export interface GuideLines {
  on: string;
  more: string | null;
  busy: string | null;
  does: string;
  asks: string | null;
  /** The band's note, in the server's words (where voice is single sideband, that AM gives
   * noise); null for none. */
  voice: string | null;
  /** Where scans offer nothing found yet (medium wave): how to add a station there, in the
   * server's words (the band's finds_note); null elsewhere. */
  finds: string | null;
  reach: string;
  antennas: GuideAntenna[];
  tip: string | null;
}
export function guideOf(
  b: GuideBand,
  policies: Policies,
  retention: Retention | null,
  kinds: readonly AntennaKind[],
): GuideLines | null {
  const g = GUIDE[b.id];
  if (!g) return null;
  const antennas = guideAntennas(b, kinds);
  const cut = g.on.search(/[.!?] /),
    first = cut < 0 ? g.on : g.on.slice(0, cut + 1);
  return {
    on: first,
    more: cut < 0 ? null : g.on.slice(cut + 2),
    busy: g.busy ?? null,
    does: doesWords(b, policies, retention),
    asks: asksWords(b, policies),
    voice: b.note?.trim() || null,
    finds: b.finds_note?.trim() || null,
    reach: reachWords(b),
    antennas,
    tip: antennas.length ? (g.tip ?? null) : null,
  };
}
