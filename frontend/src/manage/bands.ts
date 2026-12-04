// The band plan as the page sees it (src/wavescribe/radio/bandplan.py): each band's record, the
// one set of names the page calls bands by, and how a frequency is written. What a band is, when
// it's busy and what it takes to receive is said in one place only: radio/guide.ts.

/** A band of the plan for the chosen region, as `/api/manage/radio` sends it. */
export interface Band {
  id: string;
  name: string;
  start_mhz: number;
  stop_mhz: number;
  /** Whether a receiver here reaches all of it. */
  tunable: boolean;
  /** The receivers that reach all of it, where the server says. */
  tunable_by?: string[];
  /** Why no receiver here reaches it, in the server's words; null where one does. */
  reach_note?: string | null;
  /** "ssb" where voice is mostly single sideband, which isn't demodulated: AM gives noise there. */
  voice?: "ssb" | null;
  /** What a listener should know first there, in the server's words (single sideband); null for
   * nothing. */
  note?: string | null;
  /** Where scans offer nothing found yet (medium wave): how to add a station there, in the
   * server's words; null elsewhere. */
  finds_note?: string | null;
  /** What leaving the language to be detected does here, in the server's words (below 30 MHz:
   * noise comes out as words); null elsewhere. */
  auto_note?: string | null;
  /** "wfm", "nfm" or "am"; null for a digital band, which gives only noise. */
  mode: string | null;
  /** broadcast, amateur, utility, private or digital: decides what is kept and what asks first. */
  privacy: string;
  step_khz: number | null;
  channel_khz: number | null;
  /** The channels, when the band has a fixed list (PMR446, marine); else a raster of step_khz. */
  channels_mhz: number[];
  regions: string[];
}

/** Each band's everyday name, and a shorter one to print on the dial where it is long or shared.
 * The band plan's own name stays the technical one. */
const NAMES: Record<string, { name: string; label?: string }> = {
  fm: { name: "FM radio" },
  "fm-americas": { name: "FM radio" },
  "fm-japan": { name: "FM radio" },
  mw: { name: "Medium wave" },
  "mw-americas": { name: "Medium wave" },
  airband: { name: "Aircraft" },
  "airband-25": { name: "Aircraft" },
  marine: { name: "Boats and ports" },
  "land-mobile-vhf": { name: "Business radio" },
  "weather-us": { name: "Weather radio" },
  "2m": { name: "Radio amateurs", label: "Amateurs 2 m" },
  "2m-wide": { name: "Radio amateurs", label: "Amateurs 2 m" },
  "70cm": { name: "Radio amateurs", label: "Amateurs 70 cm" },
  "70cm-wide": { name: "Radio amateurs", label: "Amateurs 70 cm" },
  pmr446: { name: "Walkie-talkies" },
  frs: { name: "Walkie-talkies" },
  srd433: { name: "Remotes and sensors" },
  cb: { name: "CB radio" },
  dab: { name: "Digital radio (DAB)", label: "Digital radio" },
  "digital-emergency": { name: "Emergency services" },
  dvbt: { name: "TV" },
  cellular: { name: "Phones and data" },
  adsb: { name: "Aircraft positions" },
  gnss: { name: "Satellite navigation", label: "Satnav" },
};

/** The shortwave and HF bands, by family (bands.toml's ids). */
export const SW_IDS = [
  ...["120", "90", "75", "60", "49", "41", "31", "25", "22", "19", "16", "15", "13", "11"].map(
    (m) => `sw-${m}m`,
  ),
  "sw-75m-asia",
  "sw-41m-americas",
];
export const HAM_HF_IDS = [
  "160m",
  "160m-wide",
  "80m",
  "80m-americas",
  "80m-asia",
  "60m",
  "40m",
  "40m-americas",
  "30m",
  "20m",
  "17m",
  "15m",
  "12m",
  "10m",
];
export const SHIPS_HF_IDS = ["4", "6", "8", "12", "16", "22"].map((n) => `marine-hf-${n}`);
export const AIR_HF_IDS = ["3", "3-4", "4", "5", "6", "8", "10", "11", "13", "18", "22"].map(
  (n) => `air-hf-${n}`,
);

/** Medium wave, shortwave and the rest of HF: less tried, so tagged as the page tags what is
 * (a Tag with this word, as mesh alerts are), beside the band's name and the tuner line. */
export const EXPERIMENTAL = "experimental";
const MW_SW = new Set([
  "mw",
  "mw-americas",
  ...SW_IDS,
  ...HAM_HF_IDS,
  ...SHIPS_HF_IDS,
  ...AIR_HF_IDS,
]);
const KHZ_FIRST = new Set(["mw", "mw-americas", ...SW_IDS]);
/** Whether a band (by id) is medium wave or shortwave broadcasting, where a place is said in kHz
 * first ("6070 kHz"). */
export const khzFirst = (id: string | null | undefined): boolean => !!id && KHZ_FIRST.has(id);
/** Whether a band (by id) is medium wave or shortwave. */
export const mwSw = (id: string): boolean => MW_SW.has(id);

/** Shortwave and the rest of HF: each family's name, and on the dial its band's metres, or its
 * MHz where the band is named by them. */
Object.assign(NAMES, hfNames());
function hfNames(): Record<string, { name: string; label: string }> {
  const metres = (id: string) => /(\d+)m/.exec(id)?.[1] ?? id;
  const mhz = (id: string) => (/-(\d+(?:-\d+)?)$/.exec(id)?.[1] ?? id).replace("-", "–");
  return Object.fromEntries([
    ...SW_IDS.map((id) => [id, { name: "Shortwave radio", label: `Shortwave ${metres(id)} m` }]),
    ...HAM_HF_IDS.map((id) => [id, { name: "Radio amateurs", label: `Amateurs ${metres(id)} m` }]),
    ...SHIPS_HF_IDS.map((id) => [id, { name: "Ships at sea", label: `Ships ${mhz(id)} MHz` }]),
    ...AIR_HF_IDS.map((id) => [
      id,
      { name: "Aircraft over the ocean", label: `Aircraft ${mhz(id)} MHz` },
    ]),
  ]);
}

/** A band's everyday name ("Walkie-talkies"); a band this page has no name for is named as the
 * plan names it. */
export const bandName = (b: { id: string; name: string }): string => NAMES[b.id]?.name || b.name;

/** A band's name where it is one among others (printed on the dial, a button, a choice, a row): the
 * shorter one where the everyday name is long or shared ("Amateurs 2 m", "Amateurs 70 cm"). The
 * plan's own name is the technical one, shown beside it only where the detail is asked for. */
export const bandLabel = (b: { id: string; name: string }): string => {
  const n = NAMES[b.id];
  return n ? n.label || n.name : b.name;
};

/** The channel at `mhz` in a band's channel list, 1-based, within 2 kHz as the server finds it
 * (bandplan.channel_number); null off the list, or for a band without one. */
export function channelAt(
  b: { channels_mhz?: number[] },
  mhz: number | null | undefined,
): number | null {
  if (mhz == null || !b.channels_mhz?.length) return null;
  const i = b.channels_mhz.findIndex((c) => Math.abs(c - mhz) <= 0.002);
  return i < 0 ? null : i + 1;
}

/** What a frequency is, in the page's words: its band as the page calls it, then the channel's
 * number where the band numbers its channels ("Boats and ports, channel 16"), from the server's
 * `band` (the plan's id) and `channel`; a row that doesn't carry `channel` (what a scan heard
 * before) finds it in the band's list at `mhz`. Without `bands`, only a band the page has words
 * for is named. The plan's `label` stands where there is no band, or one the page can't name
 * (scanning a range, say "88 to 90 MHz"); "" where nothing is known. */
export function placeWords(
  e: { band?: string | null; channel?: number | null; label?: string | null; mhz?: number | null },
  bands: { id: string; name: string; channels_mhz?: number[] }[] = [],
): string {
  const b = e.band ? bands.find((x) => x.id === e.band) : undefined;
  const own = e.band ? NAMES[e.band] : undefined;
  const name = b ? bandLabel(b) : own ? own.label || own.name : null;
  if (!name) return e.label || "";
  const n = e.channel !== undefined ? e.channel : b ? channelAt(b, e.mhz) : null;
  return n != null ? `${name}, channel ${n}` : name;
}

/** The channels a watch listens on: how many, their numbers in a band that numbers them (else
 * null), and the first and last in MHz. */
export interface Listening {
  channels: number;
  first: number | null;
  last: number | null;
  lo: number;
  hi: number;
  step_khz: number;
}

/** A narrowband channel's raster where no band gives one (DEFAULT_CHANNEL_HZ for nfm). */
const DEFAULT_STEP_KHZ = 12.5;

/** The band a watch is planned with: its own, or the narrowest one at the middle of its range. */
function watchBand(watch: string | number[], bands: Band[]): Band | undefined {
  if (typeof watch === "string") return bands.find((b) => b.id === watch);
  const mid = (watch[0] + watch[1]) / 2;
  return bands
    .filter((b) => b.start_mhz <= mid && mid <= b.stop_mhz)
    .sort((a, b) => a.stop_mhz - a.start_mhz - (b.stop_mhz - b.start_mhz))[0];
}

/** What a watch listens on, as the server plans it (radio/watch.py, _plan): the band's own
 * channels where it lists them, numbered from 1, else the channels of its raster from the band's
 * start, inside the band or the range [lo, hi] MHz. Null for a band the plan lacks, or a range
 * with no channel. */
export function watchListening(watch: string | number[], bands: Band[]): Listening | null {
  const band = watchBand(watch, bands);
  let lo: number, hi: number;
  if (typeof watch !== "string") [lo, hi] = [watch[0], watch[1]];
  else if (band) [lo, hi] = [band.start_mhz, band.stop_mhz];
  else return null;
  const step = band?.step_khz || DEFAULT_STEP_KHZ;
  if (band?.channels_mhz.length) {
    const nums = band.channels_mhz
      .map((c, i) => [c, i + 1] as const)
      .filter(([c]) => lo - 1e-9 <= c && c <= hi + 1e-9);
    if (!nums.length) return null;
    return {
      channels: nums.length,
      first: nums[0][1],
      last: nums[nums.length - 1][1],
      lo: nums[0][0],
      hi: nums[nums.length - 1][0],
      step_khz: step,
    };
  }
  const start = band ? band.start_mhz : 0;
  const s = step / 1000;
  const first = Math.ceil((lo - start) / s - 1e-9),
    last = Math.floor((hi - start) / s + 1e-9);
  if (last < first) return null;
  return {
    channels: last - first + 1,
    first: null,
    last: null,
    lo: start + first * s,
    hi: start + last * s,
    step_khz: step,
  };
}

/** A frequency in MHz to the nearest kHz, by way of whole hertz: 433.0125 is 433.013, whatever
 * the float holds. */
const kHzText = (mhz: number) => (Math.round(Math.round(mhz * 1e6) / 1e3) / 1e3).toFixed(3);

/** "channels 1–16, 446.006 to 446.194 MHz"; "channel 8, 446.094 MHz"; "161 channels 12.5 kHz
 * apart, 430.000 to 432.000 MHz". The frequencies to a kHz. */
export function listeningWords(l: Listening): string {
  if (l.channels === 1)
    return `${l.first != null ? `channel ${l.first}` : "one channel"}, ${kHzText(l.lo)} MHz`;
  const which =
    l.first != null
      ? `channels ${l.first}–${l.last}`
      : `${l.channels} channels ${+l.step_khz.toFixed(4)} kHz apart`;
  return `${which}, ${kHzText(l.lo)} to ${kHzText(l.hi)} MHz`;
}

/** What a watch listens on, where a receiver's tuning would otherwise be the only frequency shown:
 * "Walkie-talkies, listening on channels 1–16, 446.006 to 446.194 MHz". A range names the band
 * it lies in, or else itself. Without the band plan (or a band it lacks) only the band's name or
 * the range is said: the channels can't be told. */
export function watchListensWords(watch: string | number[], bands: Band[] | null): string {
  const band = bands ? watchBand(watch, bands) : undefined;
  const range = typeof watch === "string" ? null : `${kHzText(watch[0])}–${kHzText(watch[1])} MHz`;
  const name = band
    ? bandName(band)
    : (range ?? bandName({ id: watch as string, name: watch as string }));
  const l = bands ? watchListening(watch, bands) : null;
  return l ? `${name}, listening on ${listeningWords(l)}` : name;
}
