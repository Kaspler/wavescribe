// Where the antennas should hear, on the Radio screen: the reach light beside the scale and the one
// line above the map that says whose antenna it is, with the way to My setup. The levels, their
// whys and the antenna's lines are the server's (GET /radio: each receiver's `reach` and `texts`);
// the page picks whose light to show and draws it as My setup does (setup/light.ts), and works
// none of it out. Pure functions, so they can be tested without a page.
import { ALPHA, rowOf } from "./setup/light";
import {
  type Antenna,
  type AntennaKind,
  type ReachRow,
  type Texts,
  antennaWords,
  lengthUnsaid,
} from "./setup/model";

/** What the light needs of a receiver: its antenna (by id) and, with one, its reach and lines. */
export interface LightRx {
  id: string;
  antenna?: string | null;
  reach?: readonly ReachRow[] | null;
  texts?: Texts | null;
}

/** One light at a time: the reach of the receiver chosen (else of the first with an antenna), in
 * its colour, shared with the receivers on the same antenna; the others as thin marks, one an
 * antenna, each in its first receiver's colour. */
export interface Light {
  /** Whose light it is, in the receivers' order: "A · B" for two on one antenna. */
  ids: string[];
  /** The receiver whose colour it is: the one chosen. */
  colour: string;
  /** Its rows; null where no antenna is chosen for it, and its light is dark. */
  rows: readonly ReachRow[] | null;
  /** What its antenna is tuned for, in the server's words. */
  tuned: string | null;
  others: { ids: string[]; colour: string; rows: readonly ReachRow[] }[];
}

/** The light for receivers `rxs` with `chosen` picked on the screen (or none); null where no
 * receiver has an antenna, so nothing can be lit. */
export function lightOf(rxs: readonly LightRx[], chosen: string | null): Light | null {
  const has = (r: LightRx) => r.reach != null;
  if (!rxs.some(has)) return null;
  const main = (chosen ? rxs.find((r) => r.id === chosen) : undefined) ?? rxs.find(has)!;
  const same = (r: LightRx) => r.id === main.id || (!!main.antenna && r.antenna === main.antenna);
  const others: (Light["others"][number] & { antenna: string | null })[] = [];
  for (const r of rxs) {
    if (same(r) || !has(r)) continue;
    const g = r.antenna ? others.find((o) => o.antenna === r.antenna) : undefined;
    if (g) g.ids.push(r.id);
    else others.push({ antenna: r.antenna ?? null, ids: [r.id], colour: r.id, rows: r.reach! });
  }
  return {
    ids: rxs.filter(same).map((r) => r.id),
    colour: main.id,
    rows: main.reach ?? null,
    tuned: main.texts?.tuned ?? null,
    others: others.map(({ antenna: _, ...o }) => o),
  };
}

/** "A · B": whose light, as its label beside the scale says it. */
export const lightLabel = (ids: readonly string[]) => ids.map((x) => x.toUpperCase()).join(" · ");

/** How bright a band's name is beside the light, 0 to 1: as lit as the band (full, half or dark,
 * as the server rates it), but fully bright where something was heard on it, where it is chosen,
 * and with nothing lit. */
export function nameLevel(
  light: Light | null,
  band: string,
  heard: boolean,
  chosen: boolean,
): number {
  if (!light?.rows || heard || chosen) return 1;
  const r = rowOf(light.rows, band);
  return r ? (ALPHA[r.level] ?? 1) : 1;
}

/** A band's light for receivers `ids` ("Receiver A · B: likely"), as its hover and its place in
 * Selected say it: the word only; what a band takes is in its guide's fold. Null where the server
 * rates nothing there. */
export function reachSays(
  ids: readonly string[],
  rows: readonly ReachRow[] | null | undefined,
  band: string,
): string | null {
  const r = rowOf(rows, band);
  if (!r) return null;
  return `Receiver ${lightLabel(ids)}: ${r.level}.`;
}

/** "Window whip (magnetic whip)", "Rabbit ears, 52 cm each": an antenna as a person would say it
 * (its name, then what it is as My setup says it). */
export function antennaName(
  a: Pick<Antenna, "name" | "kind" | "size_cm">,
  kinds: readonly AntennaKind[],
): string {
  const what = antennaWords(
    kinds.find((k) => k.key === a.kind),
    a.size_cm,
  );
  return a.name && a.name.toLowerCase() !== what.toLowerCase()
    ? `${a.name} (${what.replace(/^\w/, (c) => c.toLowerCase())})`
    : what;
}

/** The line above the map, read in order: `lead`, each antenna with the receivers it feeds
 * (`words` null: none chosen for them yet), `end`, then the way to My setup (`link`: "Change", or
 * "Which one?" where one isn't chosen). Labels and states only: what the lit antenna is tuned
 * for is on the line's hover (`note`), with how sure the light is; `tail` stays empty. */
export interface AntennaLine {
  /** No antenna chosen for any receiver shown: nothing is lit for them, and the line asks. */
  ask: boolean;
  lead: string;
  parts: { rx: string[]; words: string | null }[];
  end: string;
  tail: string;
  link: { text: string; label: string };
  /** Said once, on the line's hover: how sure the light is (the catalogue's line); null until it is in. */
  note: string | null;
}

const L = (ids: readonly string[]) => ids.map((x) => x.toUpperCase());
const and = (xs: readonly string[]) =>
  xs.length <= 1 ? (xs[0] ?? "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** The line for receivers `rxs` (each with its antenna's id, or null for none chosen), from the
 * antennas known: for receiver `focus` and those on its antenna when one is chosen on the screen,
 * else for all of them; with what `light` is tuned for, and the catalogue's `note`. Null with no
 * receiver. */
export function antennaLine(
  rxs: readonly { id: string; antenna: string | null }[],
  antennas: readonly Pick<Antenna, "id" | "name" | "kind" | "size_cm" | "size_known">[],
  kinds: readonly AntennaKind[],
  focus: string | null,
  light: Light | null,
  note: string | null = null,
): AntennaLine | null {
  const f = focus ? rxs.find((r) => r.id === focus) : undefined;
  const shown = f
    ? rxs.filter((r) => r.id === f.id || (!!f.antenna && r.antenna === f.antenna))
    : rxs;
  if (!shown.length) return null;
  const known = (r: { antenna: string | null }) => antennas.find((a) => a.id === r.antenna) ?? null;
  const groups: { rx: string[]; a: (typeof antennas)[number] | null }[] = [];
  for (const r of shown) {
    const a = known(r),
      g = groups.find((x) => (x.a?.id ?? null) === (a?.id ?? null));
    if (g) g.rx.push(r.id);
    else groups.push({ rx: [r.id], a });
  }
  // the receivers with an antenna first; those without after
  groups.sort((x, y) => Number(!x.a) - Number(!y.a));
  const set = groups.filter((g) => g.a),
    unset = groups.filter((g) => !g.a).flatMap((g) => g.rx);
  const label = (q: string) => `${q} Choose the antenna on ${and(L(unset))} in My setup`;
  if (!set.length) {
    const q = unset.length > 1 ? "Which ones?" : "Which one?";
    return {
      ask: true,
      lead: unset.length > 1 ? "Antennas on" : "Antenna on",
      parts: [{ rx: unset, words: null }],
      end: ": not chosen",
      tail: "",
      link: { text: q, label: label(q) },
      note,
    };
  }
  // what the light is tuned for; whose it is where the line names more than one antenna. An
  // antenna whose length isn't said: its line asks for the length once, under Your antennas in
  // My setup, not here
  const lit = light?.rows ? light : null;
  const litAntenna = lit ? known(rxs.find((r) => r.id === lit.ids[0]) ?? { antenna: null }) : null;
  const tuned = lit && !lengthUnsaid(litAntenna) ? lit.tuned : null;
  const whose = lit && set.length > 1 ? `Lit: ${and(L(lit.ids))}'s antenna.` : "";
  return {
    ask: false,
    lead: "Antenna on",
    parts: groups.map((g) => ({ rx: g.rx, words: g.a ? antennaName(g.a, kinds) : null })),
    end: "",
    tail: "",
    link: unset.length
      ? {
          text: `Which one is on ${and(L(unset))}?`,
          label: label(`Which one is on ${and(L(unset))}?`),
        }
      : { text: "Change", label: "Change the antennas in My setup" },
    note: [whose, tuned ?? "", note ?? ""].filter(Boolean).join(" ") || null,
  };
}
