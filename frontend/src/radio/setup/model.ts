// Antennas and receivers as the server gives them: the catalogue of kinds (GET
// /radio/antenna_kinds, fetched once per version), each antenna's and receiver's reach (one row a
// band: likely, possible or unlikely, with why) in GET /radio, and the reach of an antenna not
// saved yet (GET /radio/antenna_reach). The page draws these and works nothing out itself. Pure:
// no page or network here, so the node tests run it as it is.
import type { AntennaReach } from "../../lib/api-types";

export type Range = [lo: number, hi: number];
export type Place = "indoors" | "window" | "outdoors" | "roof";
export type Level = "likely" | "possible" | "unlikely";
/** What the antenna is at a band: tuned, near, off, deaf behind a filter, unknown for want of a
 * length, or null outside what the tuner tunes. */
export type Fit = "tuned" | "near" | "off" | "deaf" | "unknown" | null;
export interface ReachRow {
  band: string;
  level: Level;
  why: string;
  score: number | null;
  fit: Fit;
}
export interface Tuned {
  lo: number;
  hi: number;
  fit: "tuned" | "near";
}
/** An antenna's own lines: what it is tuned for, and what its place costs. */
export interface Texts {
  tuned?: string | null;
  place?: string | null;
}

export interface SizeRule {
  min_cm: number;
  max_cm: number;
  step_cm: number;
  default_cm: number;
  label: "per arm" | "length";
  /** False for a magnetic whip: saved without a length it has none, and `default_cm` is only where the field starts. */
  assumed?: boolean;
}
export interface AntennaKind {
  key: string;
  name: string;
  /** The group's name for the kinds shown under one choice (the white sticks), and its key. */
  group: string | null;
  group_key?: string | null;
  picture: string;
  size: SizeRule | null;
  suits_mhz: Range[] | null;
  weak_mhz: Range[] | null;
  note: string | null;
  looks?: string;
  pointed?: boolean;
  /** Whether one has a filter built in: never, sometimes (the person says) or always. */
  filtered?: "no" | "maybe" | "yes";
  /** The ranges printed on a log-periodic's label, where the person says which. */
  labelled_mhz?: Range[] | null;
  tuned_mhz?: Tuned[];
  /** At its usual length, the place not said. */
  reach?: ReachRow[];
  /** For a kind whose length is set (each arm of rabbit ears, a rod, a whip): the length to set
   * per band id, as the server works it out, only for the bands it has that length for; null for
   * a kind of fixed size. */
  set_cm: Record<string, number> | null;
  texts?: Texts;
}
export interface AntennaGroup {
  key: string;
  name: string;
  looks: string;
  kinds: string[];
  reach: ReachRow[];
}
export interface CatalogueTexts {
  strong: string;
  height: string;
  note: string;
  places: Record<string, string>;
  coated: string;
}
export interface Catalogue {
  version: string;
  region: string;
  antenna_kinds: AntennaKind[];
  antenna_groups: AntennaGroup[];
  texts: CatalogueTexts;
}

export interface Antenna {
  id: string;
  name: string;
  kind: string;
  size_cm: number | null;
  place: Place | null;
  chargers_near: boolean;
  filtered?: boolean | null;
  range_mhz?: Range | null;
  coated_glass?: boolean;
  suits_mhz: Range[];
  weak_mhz: Range[];
  receivers: string[];
  /** False for an element whose length isn't said; null for a kind without a length. */
  size_known?: boolean | null;
  tuned_mhz?: Tuned[];
  reach?: ReachRow[];
  texts?: Texts;
}
export interface RxSetup {
  id: string;
  serial: string;
  antenna: string | null;
  tuner: string | null;
  /** False until the stick has been opened once: its range is then the common one, unchecked. */
  tuner_checked: boolean;
  tunes_mhz: Range[];
  /** With an antenna: each band within what its tuner tunes, and the antenna's lines. */
  reach: ReachRow[] | null;
  texts: Texts | null;
}
export interface BandLike {
  id: string;
  start_mhz: number;
  stop_mhz: number;
  [k: string]: unknown;
}
export interface Setup {
  kinds: AntennaKind[];
  groups: AntennaGroup[];
  /** The lines said the same for every antenna; null until the catalogue is in. */
  texts: CatalogueTexts | null;
  antennas: Antenna[];
  receivers: RxSetup[];
  bands: BandLike[];
}

/** The lowest and highest a receiver of this kind tunes; the scale runs between them. */
export const SCALE: Range = [24, 1766];
/** The points every strip marks, so a row of cards compares at a glance. */
export const MARKS = [30, 100, 500, 1500];

export const PLACES: [Place, string][] = [
  ["indoors", "Indoors"],
  ["window", "Window"],
  ["outdoors", "Outdoors"],
  ["roof", "Roof"],
];
/** The same, as said in a sentence. */
export const PLACE_WORDS: Record<Place, string> = {
  indoors: "indoors",
  window: "by a window",
  outdoors: "outdoors",
  roof: "on the roof",
};

/** "Rabbit ears, 52 cm each": a saved antenna or a draft as a person would say it. */
/** Its length isn't said, so the server's line on what it suits asks for it (`texts.tuned`): that
 * line shows once, under Your antennas, linked to the length; elsewhere it is left out. */
export const lengthUnsaid = (a: { size_known?: boolean | null } | null | undefined) =>
  a?.size_known === false;

export function antennaWords(k: AntennaKind | undefined, cm: number | null): string {
  if (!k) return "An antenna";
  const name = k.group
    ? `${GLASS.replace(/^White f/, "F")} ${k.name.replace(/^For /, "for ")}`
    : k.name;
  if (!k.size || cm == null) return name;
  return `${name}, ${cm} cm${k.size.label === "per arm" ? " each" : ""}`;
}

/** The page's whole picture of antennas and receivers: GET /radio as it is, with the catalogue's
 * kinds (their looks, sizes and reach) once it is in, else the kinds' fields the view carries. */
export function setupFrom(
  radio: {
    receivers?: { id: string; serial: string; [k: string]: unknown }[];
    antenna_kinds?: AntennaKind[];
    antennas?: Antenna[];
    bands?: BandLike[];
  },
  cat: Catalogue | null = null,
): Setup {
  return {
    kinds: cat?.antenna_kinds || radio.antenna_kinds || [],
    groups: cat?.antenna_groups || [],
    texts: cat?.texts || null,
    antennas: radio.antennas || [],
    bands: radio.bands || [],
    receivers: (radio.receivers || []).map((r) => {
      const x = r as unknown as Partial<RxSetup>;
      return {
        id: r.id,
        serial: r.serial,
        antenna: x.antenna ?? null,
        tuner: x.tuner ?? null,
        tuner_checked: !!x.tuner_checked,
        tunes_mhz: x.tunes_mhz || [SCALE],
        reach: x.reach ?? null,
        texts: x.texts ?? null,
      };
    }),
  };
}

export interface Draft {
  name: string;
  kind: string;
  size_cm: number | null;
  place: Place | null;
  chargers_near: boolean;
  filtered?: boolean | null;
  range_mhz?: Range | null;
  coated_glass?: boolean;
}

/** Checks a draft as the server will: a known kind, and a length only where the kind has one,
 * within its range (a magnetic whip may have none said). Returns the refusal's words, or null. */
export function refusal(d: Draft, kinds: AntennaKind[]): string | null {
  const k = kinds.find((x) => x.key === d.kind);
  if (!k) return "Choose which kind it is.";
  if (d.range_mhz && !(d.range_mhz[0] > 0 && d.range_mhz[1] > d.range_mhz[0]))
    return "The printed range goes from a lower number to a higher one.";
  if (!k.size) return d.size_cm == null ? null : "This kind has no length to set.";
  if (d.size_cm == null) return null;
  if (d.size_cm < k.size.min_cm || d.size_cm > k.size.max_cm)
    return `Its length goes from ${k.size.min_cm} to ${k.size.max_cm} cm.`;
  return null;
}

/** The query for the reach of an antenna not saved yet (GET /api/v1/radio/antenna_reach): only
 * what is said. */
export function reachQuery(
  d: Pick<Draft, "kind" | "size_cm" | "place" | "filtered" | "range_mhz" | "coated_glass">,
  receiver?: string | null,
): AntennaReach["query"] {
  return {
    kind: d.kind,
    ...(d.size_cm != null ? { size_cm: d.size_cm } : {}),
    ...(d.place ? { place: d.place } : {}),
    ...(d.filtered != null ? { filtered: d.filtered } : {}),
    ...(d.range_mhz ? { range_mhz: `${d.range_mhz[0]}-${d.range_mhz[1]}` } : {}),
    ...(d.coated_glass ? { coated_glass: true } : {}),
    ...(receiver ? { receiver } : {}),
  };
}

export const GLASS = "White fibreglass stick";
