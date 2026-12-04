// A band's view, for a band whose channels talk now and then: Hear whoever talks (the ear goes
// round the band's channels in one receiver's window and plays whichever one someone talks on:
// POST /api/v1/radio/ear/scan) and Watch this band (a watch station writes down whatever is said
// on them). Which channels, on which receiver, and the words the band's view, Now playing and
// Caught say them in. Plain functions, so they can be tested without a page.
import { type Band, bandLabel } from "../manage/bands";
import { talksNowAndThen } from "../manage/catches";
import { hears } from "../manage/dial";
import { isOpen } from "./caught";
import type { Policies, Retention } from "./data";
import type { Ear, EarScan } from "./ear";
import { daysOf, offered, openNow } from "../lib/kinds";
import { audioDaysOf } from "../lib/retention";
import type { Rules } from "./offers";
import { days, fmtMhz, shownLive } from "./words";

/** A receiver's edges, lowest and highest MHz. */
type Span = readonly [number, number];

export const SCAN_NAME = "Hear whoever talks";

/** Whether a band's view offers either: narrowband voice that isn't broadcast (which talks all the
 * time) or digital (which gives only noise). */
export const talksSometimes = (b: Pick<Band, "mode" | "privacy">) => talksNowAndThen(b);

/** The sentence the band's tick shows, and the kind of radio it is about: a refusal's for
 * another kind than the band's (`privacy`), else the rule's (`ruled`) for the band's kind, else a
 * refusal's for the kind it named; none otherwise. A tick confirms only that kind (ear.ts
 * scanThroughV1). */
export function bandTick(
  ruled: string | null,
  privacy: string,
  refused: { code: string | null; says?: string | null; kind?: string | null } | null,
): { says: string | null; kind: string | null } {
  const asked =
    refused?.code === "acknowledge" && refused.says
      ? { says: refused.says, kind: refused.kind ?? null }
      : null;
  if (asked && asked.kind !== privacy) return asked;
  if (ruled) return { says: ruled, kind: privacy };
  return asked ?? { says: null, kind: null };
}

/** Whether the person's tick, given for the kind `okFor` (null: not given), stands for the
 * sentence shown now (`shown`, from bandTick): only for the very kind it was given for (`ok`).
 * Watch this band goes by it (`acked`) only where that sentence is about the band's own kind
 * (`privacy`); otherwise it asks for its own (undefined). */
export function tickedFor(
  okFor: string | null,
  shown: { says: string | null; kind: string | null },
  privacy: string,
): { ok: boolean; acked: boolean | undefined } {
  const ok = okFor != null && okFor === shown.kind;
  return { ok, acked: shown.says && shown.kind === privacy ? ok : undefined };
}

/** The band's channels, lowest first: its own list where it has one (walkie-talkies), else its
 * raster from its start (the mode's usual step where it gives none), to five decimals. */
export function bandChannels(
  b: Pick<Band, "start_mhz" | "stop_mhz" | "mode" | "step_khz" | "channels_mhz">,
): number[] {
  if (b.channels_mhz?.length) return [...b.channels_mhz].sort((x, y) => x - y);
  const step = (b.step_khz || (b.mode === "am" ? 25 : 12.5)) / 1000,
    out: number[] = [];
  for (let k = 0; ; k++) {
    const f = +(b.start_mhz + k * step).toFixed(5);
    if (f > b.stop_mhz + 1e-9) return out;
    out.push(f);
  }
}

/** The channels a receiver whose edges are `span` hears, as the server goes round them: inside its
 * window and clear of the spike at its centre. */
export const channelsIn = (
  chs: readonly number[],
  span: Span,
  mode: string | null,
  channelKhz?: number | null,
) => chs.filter((f) => hears([span[0], span[1]], f, mode, channelKhz));

/** Where it would listen: the receiver, the channels its window holds, and what keeps it from
 * taking them, if anything (a look around, a scan, the hand tuner, its trouble). */
export interface ScanOn<B> {
  rx: string;
  channels: number[];
  busy: B | null;
}

/** The receiver to hear whoever talks on, as the server picks it: the one the ear plays on if its
 * window holds any of the channels, else the one holding the most, the first of equals; one that
 * is busy only where none free holds any (then it says what keeps it). Null where no receiver's
 * window holds any: a receiver has to go there first. */
export function scanOn<B>(
  chs: readonly number[],
  rxs: readonly { id: string; span_mhz: Span }[],
  mode: string | null,
  channelKhz: number | null | undefined,
  earRx: string | null,
  busy: (rx: string) => B | null,
): ScanOn<B> | null {
  const all = rxs
    .map((r) => ({
      rx: r.id,
      channels: channelsIn(chs, r.span_mhz, mode, channelKhz),
      busy: busy(r.id),
    }))
    .filter((x) => x.channels.length);
  const free = all.filter((x) => x.busy == null),
    from = free.length ? free : all;
  if (!from.length) return null;
  return (
    from.find((x) => x.rx === earRx) ??
    from.reduce((a, x) => (x.channels.length > a.channels.length ? x : a))
  );
}

/** Whether the scan the ear runs is this band's: its kind of signal, and every channel in it. */
export const scanOfBand = (
  s: Pick<EarScan, "mode" | "freqs_mhz">,
  b: Pick<Band, "start_mhz" | "stop_mhz" | "mode">,
) =>
  s.mode === b.mode && s.freqs_mhz.every((f) => f >= b.start_mhz - 1e-6 && f <= b.stop_mhz + 1e-6);

/** What the ear does on the receiver it rides, after that receiver's letter, for its lane, chip
 * and row (it isn't free while the ear is on it): "you hear 446.03125 on it", or "hearing whoever
 * talks on Walkie-talkies"; null where it rides none. */
export function earRides(
  e: Pick<Ear, "receiver" | "mhz" | "mode" | "band" | "stopped" | "scan"> | null | undefined,
  bands: readonly Band[],
): { rx: string; words: string } | null {
  if (!e || e.stopped || !e.receiver) return null;
  if (!e.scan) return { rx: e.receiver, words: `you hear ${fmtMhz(e.mhz, e.mode)} on it` };
  const b = bands.find((x) => scanOfBand(e.scan!, x)) ?? bands.find((x) => x.id === e.band);
  return {
    rx: e.receiver,
    words: b ? `hearing whoever talks on ${bandLabel(b)}` : "hearing whoever talks",
  };
}

const plural = (n: number, one: string, many = `${one}s`) =>
  `${n === 1 ? "one" : n} ${n === 1 ? one : many}`;
const RX = (id: string) => id.toUpperCase();

/** Before it is pressed: what it does, and where. `on` as scanOn gives it; `total`, the band's
 * channels; `busy`, what keeps its receiver, in the words the page says it in ("Receiver C is
 * looking around just now"). */
export function scanHint(
  on: { rx: string; channels: number[] } | null,
  total: number,
  busy: string | null,
): string {
  const nothing = "Nothing is kept or written.";
  if (!on) return `No receiver is on it now; you're asked before one goes there. ${nothing}`;
  if (busy) return `${busy}: ${SCAN_NAME} once it's free.`;
  const n = on.channels.length,
    rest = total - n;
  const which =
    rest > 0
      ? `the ${plural(n, "channel")} in ${RX(on.rx)}'s window`
      : n === 1
        ? "its one channel"
        : `its ${n} channels`;
  return `Plays whichever of ${which} someone talks on${rest > 0 ? `; ${rest} more are outside it` : ""}.`;
}

/** Its channel number, where the band lists its channels (walkie-talkies: channel 3); else null. */
export function channelNo(b: Pick<Band, "channels_mhz">, mhz: number): number | null {
  const i = b.channels_mhz?.findIndex((c) => Math.abs(c - mhz) <= 0.002) ?? -1;
  return i >= 0 ? i + 1 : null;
}

/** A channel in words: "446.03125, channel 3", or its frequency. */
export const channelWords = (
  b: Pick<Band, "channels_mhz">,
  mhz: number,
  fmt: (mhz: number) => string,
) => {
  const n = channelNo(b, mhz);
  return n ? `${fmt(mhz)}, channel ${n}` : fmt(mhz);
};

/** While it runs: what it hears, on how many channels and where. */
export function scanState(
  s: Pick<EarScan, "freqs_mhz" | "holding_mhz">,
  rx: string | null,
  ch: (mhz: number) => string,
): string {
  const where = `Hearing the ${plural(s.freqs_mhz.length, "channel")}${rx ? ` in ${RX(rx)}'s window` : ""}`;
  return s.holding_mhz != null
    ? `${where}: someone talks on ${ch(s.holding_mhz)}.`
    : `${where}: waiting for someone to talk.`;
}

/** The channels its receiver's window leaves out, after a move of it: "3 channels are outside what
 * C hears now."; null for none. */
export function skippedWords(n: number | null | undefined, rx: string | null): string | null {
  if (!n) return null;
  return `${n === 1 ? "One channel is" : `${n} channels are`} outside what ${rx ? RX(rx) : "its receiver"} hears now.`;
}

/** The channels nothing decodes (the server's `skipped_digital`) hearing whoever talks left out,
 * the kind not named by the page: "2 channels are left out: …"; null for none. */
export function skippedDigitalWords(n: number | null | undefined): string | null {
  if (!n) return null;
  return n === 1
    ? "One channel is left out: it would only sound like noise."
    : `${n} channels are left out: they would only sound like noise.`;
}

/** The channels hearing whoever talks left out, in words (outside its window, digital radio);
 * null for none. */
export function leftOutWords(e: Pick<Ear, "skipped" | "skipped_digital" | "receiver">) {
  const w = [skippedWords(e.skipped, e.receiver), skippedDigitalWords(e.skipped_digital)];
  return w.filter(Boolean).join(" ") || null;
}

/** A channel's line under it: talking now, how often it talked, skipped. */
export interface ScanRow {
  mhz: number;
  times: number;
  now: boolean;
  skipped: boolean;
}

const key = (mhz: number) => mhz.toFixed(5);

/** The channels worth a line: those that talked, the one talking now, and those skipped (which can
 * be taken back), by frequency. The others wait unlisted. */
export function scanRows(s: EarScan): ScanRow[] {
  const near = (a: number, b: number) => Math.abs(a - b) < 1e-5;
  return s.freqs_mhz
    .map((mhz) => ({
      mhz,
      times: s.hits[key(mhz)] ?? 0,
      now: s.holding_mhz != null && near(s.holding_mhz, mhz),
      skipped: s.locked_out_mhz.some((x) => near(x, mhz)),
    }))
    .filter((r) => r.times > 0 || r.now || r.skipped)
    .sort((a, b) => a.mhz - b.mhz);
}

/** What a row says: "talking now", "talked 3 times", "skipped". */
export function rowWords(r: ScanRow): string {
  const times = r.times ? `talked ${r.times === 1 ? "once" : `${r.times} times`}` : null;
  return [r.now ? "talking now" : times, r.skipped ? "skipped" : null].filter(Boolean).join(" · ");
}

// -- watching a band -------------------------------------------------------------------------

/** A watch station, as the page's state says it. */
export interface Watch {
  id: string;
  name: string;
  device: string | null;
  watch: string | [number, number];
  privacy: string | null;
  running: boolean;
}

/** Whether a watch listens to this band: the band itself, or a slice of it. */
export const watchOfBand = (
  w: Pick<Watch, "watch">,
  b: Pick<Band, "id" | "start_mhz" | "stop_mhz">,
) =>
  w.watch === b.id ||
  (Array.isArray(w.watch) && w.watch[0] >= b.start_mhz - 1e-6 && w.watch[1] <= b.stop_mhz + 1e-6);

/** The band a watch listens to, among `bands`. */
export const bandOfWatch = <B extends Pick<Band, "id" | "start_mhz" | "stop_mhz">>(
  w: Pick<Watch, "watch">,
  bands: readonly B[],
) => bands.find((b) => w.watch === b.id) ?? bands.find((b) => watchOfBand(w, b)) ?? null;

/** What a watch of a kind of radio does with what it hears, by the policy in effect for that kind
 * (the person's own, which the radio view carries): where its words are never kept, it is shown
 * live in Read and gone, and not even a catch is written; else it is written down, for the kind's
 * days or as long as the store keeps anything, with its sound where the kind's sound is kept and
 * the store records. With no policy to go by, it is said to be shown live. `idle` is said under
 * Watch this band, `running` after "B is watching it: ". */
export function watchKeeps(
  cls: string | null | undefined,
  policies: Policies,
  retention: Retention | null = null,
): { live: boolean; idle: string; running: string } {
  const c = cls ?? "",
    p = policies[c];
  if (!p || shownLive(c, policies)) {
    return {
      live: true,
      idle: "Shown live in Read; nothing kept.",
      running: "what's said shows live in Read and isn't kept.",
    };
  }
  const text = daysOf(p?.text_days);
  const soundDays = audioDaysOf(retention); // null: "never", or none recorded on this run
  const sound = !!p?.audio && (!retention || (retention.recording && soundDays !== null));
  const own = sound ? " and its sound" : "";
  // the sound ages out with the store's recordings: said apart where that isn't the words' days
  const apart = sound && text && soundDays && Math.abs(soundDays - text) > 1e-6 ? soundDays : null;
  const kept = (mac: string) =>
    apart
      ? `words kept ${days(text!)}${mac}, sound ${days(apart)}`
      : text
        ? `kept ${days(text)}${mac}`
        : "kept as long as everything else";
  const idle = kept(" on this Mac");
  return {
    live: false,
    idle: `Writes down whatever is said on its channels, each line with its channel${own}. ${idle[0].toUpperCase()}${idle.slice(1)}.`,
    running: `whatever is said on its channels is written down, with its channel${own}${apart ? "; " : ", and "}${kept("")}.`,
  };
}

/** The band suggested for a first watch: one a receiver's window holds whole where it is now
 * (`spans`, never its saved place), whose channels talk now and then, whose kind may be watched
 * (now, or behind its tick, which the watch then asks for) and whose catches Caught shows now (the
 * server's table: so nothing is suggested whose finds Caught would hold back, and no kind that
 * stays quiet is nudged); the narrowest first. Null where none is: a band no receiver is on is
 * never offered. */
export function firstWatch<
  B extends Pick<Band, "id" | "start_mhz" | "stop_mhz" | "mode" | "privacy">,
>(bands: readonly B[], spans: readonly Span[], rules: Rules | null | undefined): B | null {
  const held = (b: B) => spans.some((s) => s[0] <= b.start_mhz && s[1] >= b.stop_mhz);
  const fits = bands.filter(
    (b) =>
      held(b) &&
      talksNowAndThen(b) &&
      offered(rules, b.privacy, "watch") &&
      openNow(rules, b.privacy, "caught"),
  );
  return [...fits].sort((x, y) => x.stop_mhz - x.start_mhz - (y.stop_mhz - y.start_mhz))[0] ?? null;
}

/** Who watches what, for Caught: "C is watching Aircraft", joined with "and". */
export function watchingWords(ws: readonly { rx: string | null; band: string }[]): string | null {
  if (!ws.length) return null;
  const one = (w: { rx: string | null; band: string }) =>
    `${w.rx ? RX(w.rx) : "A receiver"} is watching ${w.band}`;
  const all = ws.map(one);
  return all.length === 1 ? all[0] : `${all.slice(0, -1).join(", ")} and ${all[all.length - 1]}`;
}

/** A running watch in the narrow list, under Watching (a watch isn't a kept channel): its band,
 * or the slice of it, who watches it, and what it keeps, by its kind of radio's policy. */
export function watchRowWords(
  w: Watch,
  bands: readonly Band[],
  policies: Policies,
  retention: Retention | null = null,
): { title: string; line: string; sub: string } {
  const b = bandOfWatch(w, bands);
  const slice = Array.isArray(w.watch)
    ? ` ${w.watch[0].toFixed(3)}–${w.watch[1].toFixed(3)} MHz`
    : "";
  const k = watchKeeps(w.privacy ?? b?.privacy, policies, retention).running;
  return {
    title: b ? `${bandLabel(b)}${slice}` : w.name,
    line: `${w.device ? RX(w.device) : "A receiver"} is watching it`,
    sub: `${k[0].toUpperCase()}${k.slice(1)}`,
  };
}

/** Who watches what now, for Caught's empty sentence, by what each watch's kind of radio keeps
 * (its policy): `listed`, the watches whose catches Caught lists (a kind Caught shows now, the
 * server's table: "C is watching Aircraft"); `apart`, said of the others, whose catches it doesn't
 * list: shown live in Read and not kept, or written down in Read. */
export function watchingSay(
  ws: readonly { rx: string | null; band: string; cls: string | null }[],
  policies: Policies,
): { listed: string | null; many: boolean; apart: string | null } {
  const live = ws.filter((w) => watchKeeps(w.cls, policies).live);
  const listed = ws.filter((w) => !live.includes(w) && isOpen(w.cls, policies));
  const read = ws.filter((w) => !live.includes(w) && !listed.includes(w));
  const they = (n: number, one: string, many: string) => (n > 1 ? many : one);
  const apart = [
    live.length
      ? `${watchingWords(live)}: ${they(live.length, "it shows", "they show")} live in Read; nothing is kept, so nothing is listed here.`
      : null,
    read.length
      ? `${watchingWords(read)}: what ${they(read.length, "it writes", "they write")} down is in Read, not listed here.`
      : null,
  ]
    .filter(Boolean)
    .join(" ");
  return { listed: watchingWords(listed), many: listed.length > 1, apart: apart || null };
}
