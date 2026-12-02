/** What a station's RDS says about itself, as the page shows it: text the station sends along
 * with its sound (its name, what is on, a traffic announcement, other frequencies, its clock).
 * All of it is the station's own text, which anyone on the air can fill with any words: it is
 * shown as text only, never as markup or a link, and its clock is its claim. Plain functions, so
 * they can be tested without a page. */

export type RdsLike =
  { pi?: string | null; pty?: number | null; pty_name?: string | null } | null | undefined;

/** A station's RDS as the server sends it (`/api/state`, the status, the Listen receiver):
 * every field optional, those it hasn't confirmed left out or null. */
export interface RdsInfo {
  pi: string | null;
  ps: string | null;
  pty: number | null;
  pty_name: string | null;
  ptyn: string | null;
  tp: boolean;
  ta: boolean;
  rt: string | null;
  rt_plus: Record<string, string>;
  af: number[];
  ms: string | null;
  stereo: boolean | null;
  ecc: string | null;
  ct: string | null;
  ct_offset_min: number | null;
  seen: Record<string, number>;
}

/** Its programme type in the standard's words ("News", "Alarm test"…), only from a station whose
 * PI has repeated: the server counts nothing before (dsp/rds.py), and the page doesn't either,
 * so noise on an empty channel can never read as an alarm. Type 0 ("None") says nothing. */
export function programmeType(rds: RdsLike): string | null {
  return rds?.pi && rds.pty && rds.pty_name ? rds.pty_name : null;
}

/** The station's own words, made safe to show as one line of text: control characters and the
 * characters that reorder text (which could make it read as something else) become spaces. */
export function stationText(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const s = v
    .replace(/[\u0000-\u001f\u007f-\u009f‎‏‪-‮⁦-⁩]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return s || null;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** A station's RDS from the server's answer; null for none. */
export function rdsOf(v: unknown): RdsInfo | null {
  const o = v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
  if (!o) return null;
  const plus: Record<string, string> = {};
  if (o.rt_plus && typeof o.rt_plus === "object" && !Array.isArray(o.rt_plus)) {
    for (const [k, t] of Object.entries(o.rt_plus as Record<string, unknown>)) {
      const s = stationText(t);
      if (s) plus[k] = s;
    }
  }
  const seen: Record<string, number> = {};
  if (o.seen && typeof o.seen === "object")
    for (const [k, t] of Object.entries(o.seen as Record<string, unknown>))
      if (num(t) != null) seen[k] = t as number;
  return {
    pi: stationText(o.pi),
    ps: stationText(o.ps),
    pty: num(o.pty),
    pty_name: stationText(o.pty_name),
    ptyn: stationText(o.ptyn),
    tp: o.tp === true,
    ta: o.ta === true,
    rt: stationText(o.rt),
    rt_plus: plus,
    af: Array.isArray(o.af)
      ? o.af.filter((f): f is number => num(f) != null && (f as number) > 0)
      : [],
    ms: o.ms === "music" || o.ms === "speech" ? o.ms : null,
    stereo: typeof o.stereo === "boolean" ? o.stereo : null,
    ecc: stationText(o.ecc),
    ct: typeof o.ct === "string" ? o.ct : null,
    ct_offset_min: num(o.ct_offset_min),
    seen,
  };
}

/** A change event (`rds`: {station, changed: {field: value}}) laid over what the page had. */
export function withChange(was: unknown, changed: unknown): Record<string, unknown> | null {
  const c =
    changed && typeof changed === "object" && !Array.isArray(changed)
      ? (changed as Record<string, unknown>)
      : null;
  if (!c) return (was as Record<string, unknown>) ?? null;
  const base = was && typeof was === "object" ? (was as Record<string, unknown>) : {};
  return { ...base, ...c };
}

/** What Radio's panel shows for a frequency: a kept station's while it runs (`kept`, its live
 * status's rds), else what the ear sends while it plays that frequency (`near` says whether two
 * frequencies are the same channel). */
export function rdsHere(
  kept: unknown,
  ear: { mhz: number; rds_info?: unknown } | null | undefined,
  mhz: number,
  near: (a: number, b: number) => boolean,
): RdsInfo | null {
  return rdsOf(kept) ?? (ear && near(ear.mhz, mhz) ? rdsOf(ear.rds_info) : null);
}

/** "Now: <title> · <artist>" from RadioText Plus, or what is on from it; null when it says
 * neither. */
export function nowPlaying(r: RdsInfo | null | undefined): string | null {
  if (!r) return null;
  const title = r.rt_plus["item.title"],
    artist = r.rt_plus["item.artist"];
  if (title || artist) return `Now: ${[title, artist].filter(Boolean).join(" · ")}`;
  const on = r.rt_plus["programme.now"];
  return on ? `Now: ${on}` : null;
}

/** What the station says is on, in one line: RadioText Plus where it names it, else its
 * radiotext as it is. */
export const whatsOn = (r: RdsInfo | null | undefined): string | null =>
  nowPlaying(r) ?? r?.rt ?? null;

export const TRAFFIC_NOW = "Traffic announcement now";
/** Only while the station flags one on now, and only from a station whose PI has repeated. */
export const trafficNow = (r: RdsInfo | null | undefined): boolean => !!r?.pi && r.ta;

/** The programme type: the station's own word for it where it sends one, else the standard's
 * name for its number. */
export const programmeName = (r: RdsInfo | null | undefined): string | null =>
  (r?.pi ? r.ptyn : null) ?? programmeType(r);

const mhz = (f: number) => f.toFixed(1);

/** "Also on 98.1, 101.3 MHz": the other frequencies it says carry the same programme, the one
 * heard left out; null for none. */
export function alsoOn(r: RdsInfo | null | undefined, heardMhz?: number | null): string | null {
  const other = [
    ...new Set(
      (r?.af ?? []).filter((f) => heardMhz == null || Math.abs(f - heardMhz) > 0.05).map(mhz),
    ),
  ].sort((a, b) => Number(a) - Number(b));
  return other.length ? `Also on ${other.join(", ")} MHz` : null;
}

const CLOCK_FRESH_S = 300; // a clock not confirmed in five minutes isn't shown: it sends one a minute

/** "The station's own clock says 14:02": its time of day as it sends it, at its own offset from
 * UTC; null when it sends none, it is malformed, or it hasn't been confirmed for a while. */
export function stationClock(
  r: RdsInfo | null | undefined,
  now = Date.now() / 1000,
): string | null {
  const m = r?.ct?.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})Z$/);
  if (!r || !m) return null;
  const seen = r.seen.ct;
  if (seen != null && now - seen > CLOCK_FRESH_S) return null;
  const utc = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
  if (!Number.isFinite(utc)) return null;
  const local = new Date(utc + (r.ct_offset_min ?? 0) * 60_000);
  const hh = String(local.getUTCHours()).padStart(2, "0"),
    mm = String(local.getUTCMinutes()).padStart(2, "0");
  return `The station's own clock says ${hh}:${mm}`;
}

/** Whether there is anything to show beyond its name. */
export const sendsMore = (r: RdsInfo | null | undefined, heardMhz?: number | null): boolean =>
  !!(whatsOn(r) || trafficNow(r) || programmeName(r) || alsoOn(r, heardMhz) || stationClock(r));

export const RDS_EXPLAIN = "Text the station sends along with its sound.";
export const RDS_GUIDE = "RADIO.md#what-an-fm-station-sends-about-itself-rds";

const SEEN_KEY = "wavescribe.rdsExplained";
let thisVisit = false;

/** The explanation is for a first sight: shown through the visit in which this device first
 * shows a station's text, then no more. `store`: where that is remembered (none: every visit). */
export function firstSight(
  store: Pick<Storage, "getItem" | "setItem"> | null = (() => {
    try {
      return localStorage;
    } catch {
      return null;
    }
  })(),
): boolean {
  if (thisVisit) return true;
  try {
    if (store?.getItem(SEEN_KEY)) return false;
    store?.setItem(SEEN_KEY, "1");
  } catch {
    // not remembered: it is said again next visit
  }
  thisVisit = true;
  return true;
}

/** For the tests: forget this visit's first sight. */
export const _resetSight = () => {
  thisVisit = false;
};
