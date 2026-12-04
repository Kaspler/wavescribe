// What the pointer's label says over the picture: the frequency there; over a mark, what it is and
// what a click does, in a few words ("Valley FM, 98.3 MHz · on the air · click to hear", "145.500
// MHz · seen here before · click to hear", "446.100 MHz · digital radio: only noise"). Labels and
// states only: what a kind is, and what hearing it gives, is explained where it is chosen.
import type { MarkLook } from "./marks";

/** A mark's state in two or three words. */
export function markState(l: MarkLook): string {
  const after = l.after.replace(/^ · /, "");
  const s =
    l.shape === "here"
      ? "on the air now"
      : l.shape === "active"
        ? "active now"
        : l.shape === "missing"
          ? "not seen just now"
          : l.shape === "ghost"
            ? "seen here before"
            : l.shape === "seen"
              ? after || "seen before"
              : after || "quiet now";
  return l.isNew ? `new · ${s}` : s;
}

export interface PointAt {
  /** The frequency as its band writes it ("145.500"). */
  f: string;
  /** What is there: nothing (bare picture), a kept station, a mark, or what a look heard. */
  name: string | null;
  kept?: boolean;
  look?: MarkLook | null;
  /** Heard by a look, with no mark for it. */
  found?: boolean;
  /** Its kind is heard as noise (its hear cell has a note): the kind's name ("digital radio"). */
  noise?: string | null;
  /** The lane's receiver can't be used now, as said ("Receiver B · not plugged in"). */
  off?: string | null;
  /** Its antenna there, where the light says it is weak: "weak with rabbit ears, 52 cm each". */
  weak?: string | null;
  /** Inside the window but where it isn't heard (manage/dial.ts hears): too near its edge, or on
   * the spike at its centre. A click there still hears it: the server borrows a receiver for it. */
  margin?: "edge" | "centre" | null;
}

/** The margin's state in a few words. */
const MARGIN = { edge: "at the window's edge", centre: "at the window's centre" } as const;

/** Where a point inside a window `span` isn't heard: its edge, or its centre's spike (null where
 * it is heard). */
export function marginAt(
  span: readonly [number, number],
  mhz: number,
  heard: boolean,
): "edge" | "centre" | null {
  if (heard) return null;
  const c = (span[0] + span[1]) / 2,
    half = (span[1] - span[0]) / 2;
  return Math.abs(mhz - c) < half / 2 ? "centre" : "edge";
}

/** The antenna's word where the light rates the band below likely; null where it is likely or
 * not rated. */
export const weakWords = (
  level: string | null | undefined,
  antenna: string | null,
): string | null =>
  !antenna || !level || level === "likely"
    ? null
    : `${level === "unlikely" ? "weak" : "may be weak"} with ${antenna.replace(/^\w/, (c) => c.toLowerCase())}`;

/** The pointer's label at a point. */
export function pointTip(p: PointAt): string {
  const at = `${p.f} MHz`;
  if (p.off) return `${at} · ${p.off}`;
  const there = p.name != null || p.kept || p.look || p.found;
  const margin = p.margin ? MARGIN[p.margin] : null;
  if (!there)
    return [at, p.noise ? `${p.noise}: only noise` : null, margin, p.weak]
      .filter(Boolean)
      .join(" · ");
  const what = p.name && p.name !== p.f ? `${p.name}, ${at}` : at;
  const state = p.look
    ? markState(p.look)
    : p.kept
      ? "your station"
      : p.found
        ? "found by a look"
        : null;
  const act = p.noise ? `${p.noise}: only noise` : "click to hear";
  return [what, state, margin, p.weak, act].filter(Boolean).join(" · ");
}
