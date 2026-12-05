// How a frequency is heard, beyond Hear it: the kind of signal (the band's own unless the person
// picks another), where the kind has one the squelch (automatic, or a level set by hand), the
// step the arrow keys take, and how strongly it comes in, in words and as a share of a small
// meter. Pure, so it can be tested without a page.
import type { Band } from "../manage/bands";
import { defaultStep, type Step, stepChoices, stepFrom, stepLabel } from "../manage/tuning";
import { scaleOf } from "./setup/model";

/** The kinds of signal the ear can hear, by the server's mode. */
export const KINDS: readonly { mode: string; name: string }[] = [
  { mode: "wfm", name: "FM broadcast" },
  { mode: "nfm", name: "Two-way radio (narrow FM)" },
  { mode: "am", name: "AM" },
];
const kindName = (mode: string | null | undefined) =>
  KINDS.find((k) => k.mode === mode)?.name ?? null;

/** The mode the server takes where none is asked for: the band's, else narrow FM. */
export const usualMode = (band: Pick<Band, "mode"> | null | undefined): string =>
  band?.mode || "nfm";

/** The choices for Kind of signal: first the band's usual one, named, then each kind. The usual
 * one's value is "" (nothing asked: the server takes the band's). */
export function kindChoices(band: Pick<Band, "mode"> | null | undefined): [string, string][] {
  const usual = usualMode(band);
  return [
    ["", `${band ? "Usual for the band" : "Usual here"} (${kindName(usual) ?? usual})`],
    ...KINDS.map((k) => [k.mode, k.name] as [string, string]),
  ];
}

/** Which choice shows for what the ear plays: the usual one wherever it hears the usual way. */
export const kindValue = (
  mode: string | null | undefined,
  band: Pick<Band, "mode"> | null | undefined,
): string => (!mode || mode === usualMode(band) ? "" : mode);

/** The mode a choice asks for. */
export const modeOfKind = (value: string, band: Pick<Band, "mode"> | null | undefined): string =>
  value || usualMode(band);

/** The channel widths the server can cut, in kHz (dsp: 2.5 to 30), and its own where neither the
 * band nor the person gives one. */
const WIDTH_KHZ = { min: 2.5, max: 30 } as const;
const DEFAULT_WIDTH_KHZ: Record<string, number> = { nfm: 12.5, am: 8.33 };
/** The widths offered by hand: the hand tuner's rasters for the kind that a channel can be. */
const WIDTHS_KHZ: Record<string, number[]> = { nfm: [5, 6.25, 12.5, 25], am: [5, 8.33, 25] };

/** Narrow FM and AM can be heard wider or narrower than usual; broadcast FM can't. */
export const hasWidth = (mode: string | null | undefined): boolean =>
  mode === "nfm" || mode === "am";

const khz = (n: number) => +n.toFixed(2);

/** The width the server hears a channel at where none is asked for: the band's channel (or step),
 * where a channel of this kind can be that wide, else the kind's own. */
export function usualWidth(
  band: Pick<Band, "channel_khz" | "step_khz"> | null | undefined,
  mode: string,
): number | null {
  if (!hasWidth(mode)) return null;
  const w = band ? band.channel_khz || band.step_khz : null;
  return khz(w && w >= WIDTH_KHZ.min && w <= WIDTH_KHZ.max ? w : DEFAULT_WIDTH_KHZ[mode]);
}

/** The choices for Channel width: first the usual one, named, then the others; "" asks for none
 * (the server's own). */
export function widthChoices(
  band: Pick<Band, "channel_khz" | "step_khz"> | null | undefined,
  mode: string,
): [string, string][] {
  const usual = usualWidth(band, mode);
  if (usual == null) return [];
  return [
    ["", `${band ? "Usual for the band" : "Usual here"} (${usual} kHz)`],
    ...WIDTHS_KHZ[mode]
      .filter((w) => w !== usual)
      .map((w) => [String(w), `${w} kHz`] as [string, string]),
  ];
}

/** Narrow FM and AM have a squelch (quiet until a signal comes); broadcast FM has none. */
export const hasSquelch = (mode: string | null | undefined): boolean =>
  mode === "nfm" || mode === "am";

/** The squelch slider, in dB: at its left end the automatic squelch (as the hand tuner's), then a
 * level set by hand, from weak signals let through to only strong ones. */
export const SQUELCH_DB = { auto: -100, max: -20 } as const;

/** The slider's place for a squelch (null: automatic), and the squelch a place asks for. */
export const squelchPlace = (db: number | null | undefined): number =>
  db == null
    ? SQUELCH_DB.auto
    : Math.min(SQUELCH_DB.max, Math.max(SQUELCH_DB.auto, Math.round(db)));
export const squelchAt = (place: number): number | null =>
  place <= SQUELCH_DB.auto ? null : Math.min(SQUELCH_DB.max, Math.round(place));

/** A squelch in words: automatic, or the level it opens at and what that lets through. */
export function squelchWords(db: number | null | undefined): string {
  if (db == null) return "Automatic: it opens for a signal and stays quiet between them.";
  const t = (db - SQUELCH_DB.auto) / (SQUELCH_DB.max - SQUELCH_DB.auto);
  const what =
    t < 0.34
      ? "weak signals come through"
      : t < 0.67
        ? "stronger signals come through"
        : "only strong signals come through";
  return `Opens at ${String(Math.round(db)).replace("-", "−")} dB: ${what}.`;
}

/** How strongly it comes in, as the server judges it over the window's floor: a word and the dB,
 * null until it says. */
export function levelWords(
  hears: "clear" | "weak" | "noise" | null | undefined,
  overFloorDb: number | null | undefined,
): string | null {
  if (overFloorDb == null || !Number.isFinite(overFloorDb)) return null;
  const word =
    hears === "clear"
      ? "Clear"
      : hears === "weak"
        ? "Weak"
        : hears === "noise"
          ? "Only noise"
          : null;
  const db = `${Math.max(0, Math.round(overFloorDb))} dB over the noise`;
  return word ? `${word}: ${db}` : `${db[0].toUpperCase()}${db.slice(1)}`;
}

/** The meter's top, in dB over the floor: a strong local station. */
export const METER_TOP_DB = 40;
/** The share of the meter a level fills, 0 to 1. */
export const meterShare = (overFloorDb: number | null | undefined): number =>
  overFloorDb == null || !Number.isFinite(overFloorDb)
    ? 0
    : Math.min(1, Math.max(0, overFloorDb / METER_TOP_DB));

/** What the squelch is doing, where the kind has one: open while something comes through. */
export const squelchState = (open: boolean | null | undefined): string | null =>
  open == null ? null : open ? "Something is coming through." : "Quiet until a signal comes.";

type StepBand = Pick<Band, "start_mhz" | "stop_mhz" | "mode" | "step_khz" | "channels_mhz">;

/** The band a step follows: the one there, where it is heard its way; else none (the mode's own
 * raster). */
const stepBand = (band: StepBand | null | undefined, mode: string) =>
  band && band.mode === mode ? band : null;

/** The steps the bar's menu offers, as it names them ("12.5 kHz steps", "Channel by channel"):
 * where the band is heard its own way, the band's own first and `own`; then the others, from the
 * finest. */
export function stepOptions(
  band: StepBand | null | undefined,
  mode: string,
): { value: string; label: string; own?: boolean }[] {
  const b = stepBand(band, mode),
    own = b ? defaultStep(b, mode) : null;
  const named = (s: Step) => ({
    value: String(s),
    label: s === "channels" ? "Channel by channel" : `${stepLabel(s)} steps`,
  });
  const rest = stepChoices(b, mode).filter((s) => s !== own);
  return [...(own != null ? [{ ...named(own), own: true }] : []), ...rest.map(named)];
}
export const firstStep = (band: StepBand | null | undefined, mode: string): Step =>
  defaultStep(stepBand(band, mode), mode);
export const stepOf = (value: string): Step => (value === "channels" ? "channels" : Number(value));

/** How far ← → go outside every band: the reach of the receiver it plays on (`rx`) where it is
 * one of `receivers`, else from the lowest to the highest any of them tunes (their `tunes_mhz`). */
export function stepReach(
  receivers: readonly { id: string; tunes_mhz?: readonly (readonly number[])[] | null }[],
  rx: string | null | undefined,
): [number, number] {
  const own = rx ? receivers.find((r) => r.id === rx) : undefined;
  return scaleOf(own ? own.tunes_mhz : receivers.flatMap((r) => r.tunes_mhz ?? []));
}

/** Where ← or → (Shift for ten) goes from `mhz`: along the band's channels or raster, within the
 * band where it is heard its way, else the receiver's `reach` (stepReach); null where it doesn't
 * move (an end). */
export function arrowStep(
  mhz: number,
  n: number,
  step: Step,
  band: StepBand | null | undefined,
  mode: string,
  reach: readonly [number, number],
): number | null {
  const b = stepBand(band, mode);
  // outside a band, the receiver's own reach; where it is, it stays, never pushed to an end
  const range: [number, number] = b
    ? [b.start_mhz, b.stop_mhz]
    : [Math.min(reach[0], mhz), Math.max(reach[1], mhz)];
  const to = stepFrom(mhz, n, step, b, range);
  return Math.abs(to - mhz) < 0.0005 ? null : to;
}

/** Whether ← → belong to the page here, not to a control that uses them itself. */
export const ownsArrows = (el: Element | null): boolean =>
  !el?.closest?.(
    "input, textarea, select, [contenteditable], [role=slider], [role=dialog], [role=tablist], dialog",
  );
