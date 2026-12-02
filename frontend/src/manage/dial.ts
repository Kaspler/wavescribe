// Bands and receivers as the Radio screen reads them: the bands the tuner reaches, the band at a
// frequency or under a receiver's window, where in what a receiver takes in a channel is heard,
// and a frequency on its band's raster. Pure functions of what the server sends, so they can be
// tested without a page.
import type { Any } from "../lib/http";
import type { RxStation } from "../radio/data";
import type { Band } from "./bands";

/** What an RTL-SDR's tuner reaches, in MHz (TUNER_RANGE_HZ in radio/bandplan.py). */
export const TUNER_MHZ: readonly [number, number] = [24, 1766];

export type DialBand = Pick<Band, "id" | "start_mhz" | "stop_mhz" | "mode" | "privacy" | "tunable">;

/** The bands the tuner reaches, the ones the Radio screen draws. */
export const onDial = <B extends DialBand>(bands: B[]): B[] =>
  bands.filter((b) => b.tunable && b.start_mhz >= TUNER_MHZ[0] && b.stop_mhz <= TUNER_MHZ[1]);

/** The narrowest band holding `mhz`, or null outside the plan. */
export function bandAt<B extends DialBand>(bands: B[], mhz: number): B | null {
  let best: B | null = null;
  for (const b of bands) {
    if (
      b.start_mhz <= mhz &&
      mhz <= b.stop_mhz &&
      (!best || b.stop_mhz - b.start_mhz < best.stop_mhz - best.start_mhz)
    )
      best = b;
  }
  return best;
}

// -- what a receiver hears -----------------------------------------------------------------------

// Every view of a receiver gives `span_mhz` as its two edges, [lo, hi] in MHz: its centre ± half
// its sample rate. A channel is heard only some way inside those edges, and that rule is here
// once, as the server applies it (`hears` in config.py, `margin_hz` and `off_centre` in
// dsp/__init__.py).

/** A receiver's edges, [lo, hi] in MHz, as `span_mhz` gives them. */
export type Span = [number, number];

/** A receiver as `/api/manage/radio` and `/api/manage/receivers` give it, where it is set; the
 * fields this page doesn't decide on pass through. */
export interface Receiver {
  id: string;
  center_mhz: number;
  span_mhz: Span;
  stations: RxStation[];
  [field: string]: Any;
}

/** How far inside a receiver's edges a channel must sit to be heard, in MHz. Broadcast FM keeps
 * half the demodulator's 240 kHz working rate from the edge (CHANNEL_STOP_HZ), so the whole
 * 200 kHz channel is inside; a narrow channel keeps 60 kHz from it, clear of where the dongle's
 * own filter rolls off (NARROW_MARGIN_HZ). */
export const edgeMargin = (mode: string | null | undefined) => (mode === "wfm" ? 0.12 : 0.06);

/** The part of a receiver's span in which a channel of `mode` is heard. */
export function usable(span: Span, mode: string | null | undefined): Span {
  const m = edgeMargin(mode);
  return [span[0] + m, span[1] - m];
}

/** Whether a channel at `mhz` keeps clear of the spike at the centre of a dongle tuned to
 * `centre` (off_centre): broadcast FM always does, a narrow channel from a channel's width away. */
export const clearOfCentre = (
  mhz: number,
  centre: number,
  mode: string | null | undefined,
  channelKhz?: number | null,
) =>
  mode === "wfm" ||
  Math.abs(mhz - centre) >= (channelKhz || (mode === "am" ? 8.33 : 12.5)) / 1000 - 1e-9;

/** Whether a receiver whose edges are `span` hears a channel of `mode` at `mhz`: inside the
 * usable part, and for a narrow channel clear of the spike at its centre. The edges come rounded
 * to the Hz, so a channel on the limit counts as inside, as it does for the server. */
export function hears(
  span: Span,
  mhz: number,
  mode: string | null | undefined,
  channelKhz?: number | null,
): boolean {
  const [lo, hi] = usable(span, mode);
  return (
    mhz >= lo - 1e-6 &&
    mhz <= hi + 1e-6 &&
    clearOfCentre(mhz, (span[0] + span[1]) / 2, mode, channelKhz)
  );
}

// -- where a receiver looks ----------------------------------------------------------------------

/** A band as far as its raster goes: its channels, or the step its channels sit on. */
export type RasterBand = Pick<
  Band,
  "start_mhz" | "stop_mhz" | "mode" | "step_khz" | "channel_khz" | "channels_mhz"
>;

/** `mhz` on the band's raster: its nearest channel where the band lists them, else the nearest
 * step of its raster from the band's start, inside the band; to the kHz outside every band. */
export function onRaster(band: RasterBand | null | undefined, mhz: number): number {
  if (band?.channels_mhz?.length)
    return band.channels_mhz.reduce((p, c) => (Math.abs(c - mhz) < Math.abs(p - mhz) ? c : p));
  if (band?.step_khz) {
    const step = band.step_khz / 1000;
    const last = Math.floor((band.stop_mhz - band.start_mhz) / step + 1e-6);
    const n = Math.min(last, Math.max(0, Math.round((mhz - band.start_mhz) / step)));
    return +(band.start_mhz + n * step).toFixed(5);
  }
  return round3(mhz);
}

/** The band a receiver looking from lo to hi is said to be on: the band holding its centre,
 * else the band it shows most of, else null (it looks outside the plan). */
export function bandOfWindow<B extends DialBand>(bands: B[], lo: number, hi: number): B | null {
  const shown = onDial(bands);
  const centre = bandAt(shown, (lo + hi) / 2);
  if (centre) return centre;
  let best: B | null = null,
    most = 0;
  for (const b of shown) {
    const part = Math.min(hi, b.stop_mhz) - Math.max(lo, b.start_mhz);
    if (part > most) {
      best = b;
      most = part;
    }
  }
  return best;
}

const round3 = (v: number) => Math.round(v * 1000) / 1000;
