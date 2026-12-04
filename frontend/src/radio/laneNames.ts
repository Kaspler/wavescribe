// The names written on a lane of the Radio screen: kept stations, the detector's marks and what
// scans heard there, most telling first. Pure, so it can be tested without a page.
import {
  findLabel,
  inSpan,
  type Ladder,
  type Mark,
  type MarkLook,
  markRank,
  sameSignal,
} from "./marks";

/** A name written on a lane. */
export interface LaneName {
  key: string;
  mhz: number;
  label: string;
  /** A kept station written now (a lamp before it), a find without a name (quieter), the one
   * shown on the right. */
  kept: boolean;
  dim: boolean;
  sel: boolean;
  /** The detector's mark there, if there is one. */
  mark: { id: number; look: MarkLook } | null;
}

/** What a lane names, most telling first (a name that would crowd one already placed is left
 * out): the kept stations in its window, each with its mark; then the marks, by markRank; then
 * what scans heard there that no mark stands for, named first. `fmt` writes a frequency as its band
 * does. */
export function laneNames(
  lo: number,
  hi: number,
  heard: readonly {
    mhz: number;
    band: string | null;
    privacy: string;
    name: string | null;
    ladder?: Ladder | null;
  }[],
  keptOn: readonly { id: string; name: string; mhz: number; on: boolean }[],
  marks: readonly Mark[],
  looks: Readonly<Record<number, MarkLook>>,
  sel: { mhz: number | null; mark: number | null },
  fmt: (mhz: number, band: string | null) => string,
): LaneName[] {
  const out: LaneName[] = [],
    used = new Set<number>();
  const near = (a: number, b: number) => Math.abs(a - b) < 0.006;
  const selAt = (mhz: number, id: number | null) =>
    (id != null && sel.mark === id) || (sel.mhz != null && near(sel.mhz, mhz));
  const here = inSpan(marks, lo, hi);
  for (const k of keptOn) {
    if (k.mhz <= lo || k.mhz >= hi) continue;
    const m = here.find((x) => !used.has(x.id) && sameSignal(x, k.mhz)) ?? null;
    if (m) used.add(m.id);
    out.push({
      key: `k-${k.id}`,
      mhz: k.mhz,
      label: k.name,
      kept: k.on,
      dim: false,
      sel: selAt(k.mhz, m?.id ?? null),
      mark: m && { id: m.id, look: looks[m.id] },
    });
  }
  const rest = here
    .filter((m) => !used.has(m.id))
    .sort(
      (a, b) =>
        markRank(looks[a.id]) - markRank(looks[b.id]) || Number(!!b.name) - Number(!!a.name),
    );
  for (const m of rest) {
    const h = heard.find((x) => sameSignal(m, x.mhz));
    const only = !!looks[m.id]?.seenOnly,
      name = m.name || h?.name || null;
    const l = findLabel(fmt(m.mhz, m.band ?? h?.band ?? null), m.ladder ?? h?.ladder, name);
    out.push({
      key: `m-${m.id}`,
      mhz: m.mhz,
      label: l.label,
      kept: false,
      dim: !l.named || only,
      sel: selAt(m.mhz, m.id),
      mark: { id: m.id, look: looks[m.id] },
    });
  }
  const others = heard
    .filter(
      (h) =>
        h.mhz > lo &&
        h.mhz < hi &&
        !keptOn.some((k) => near(k.mhz, h.mhz)) &&
        !here.some((m) => sameSignal(m, h.mhz)),
    )
    .sort((a, b) => Number(!!b.name) - Number(!!a.name));
  for (const h of others) {
    const l = findLabel(fmt(h.mhz, h.band), h.ladder, h.name);
    out.push({
      key: `h-${h.mhz}`,
      mhz: h.mhz,
      label: l.label,
      kept: false,
      dim: !l.named,
      sel: selAt(h.mhz, null),
      mark: null,
    });
  }
  return out;
}
