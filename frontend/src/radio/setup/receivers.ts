// A receiver's details as My setup says them, and where it offers a
// new one. Pure: no page or network here, so the node tests run it as it is.

/** A receiver as the page names it: receiver "c" is Receiver C, as on a front panel. */
export const rxName = (id: string) => (id.length === 1 ? id.toUpperCase() : id);

/** A receiver's id as the receivers file takes one: lowercase letters, digits, - or _, a letter or
 * digit first. */
const RX_ID = /^[a-z0-9][a-z0-9_-]*$/;

/** What a typed receiver id still needs, in words (the form says it before anything is sent);
 * null when it will do. */
export function rxIdNeed(id: string): string | null {
  const t = id.trim();
  if (!t) return "Give it a short id, such as a.";
  return RX_ID.test(t)
    ? null
    : "Its id is lowercase letters, digits, - or _, starting with a letter or digit, such as a or rx2.";
}

/** "Takes in 90.8–93.2 MHz around its centre.": the width a receiver takes in, where it is tuned. */
export function takesInWords([lo, hi]: [number, number]): string {
  return `Takes in ${+lo.toFixed(3)}–${+hi.toFixed(3)} MHz around its centre.`;
}

/** How often the setup pages ask which USB receivers are plugged in: every 2 s while none is set up
 * yet, since someone is plugging one in and watching for it, and every 10 s after that. The
 * server keeps its listing a few seconds, so asking often costs it little. `receivers`: how many
 * are set up, null until known. */
export const LOOKING_MS = 2000;
export const RX_EVERY_MS = 10000;
export const rxEvery = (receivers: number | null) => (receivers === 0 ? LOOKING_MS : RX_EVERY_MS);

/** The USB receivers plugged in that no receiver uses yet, as the listing gives them. */
export function freshDongles<D extends { serial: string }>(
  dongles: readonly D[] | null | undefined,
  devices: readonly { serial: string }[],
): D[] {
  return (dongles || []).filter((d) => !devices.some((x) => x.serial === d.serial));
}

/** Where My setup offers a receiver to add: as what it has, when it has none yet ("first"); at the
 * top, when one is plugged in and the tools can see it ("top"); otherwise in a quiet line after
 * the receivers ("end"). */
export type AddPlace = "first" | "top" | "end";
export function addPlace(receivers: number, fresh: number, tools: boolean): AddPlace {
  if (!receivers) return "first";
  return tools && fresh > 0 ? "top" : "end";
}

/** The radio stations a change of region would make less strict, held at their earlier kind of
 * radio until the operator confirms it (`privacy_region` differs from `privacy`). */
export function heldByRegion<S extends { privacy?: string | null; privacy_region?: string | null }>(
  stations: readonly S[] | null | undefined,
): S[] {
  return (stations || []).filter(
    (s) => s.privacy_region && s.privacy && s.privacy_region !== s.privacy,
  );
}

/** What a receiver has learnt of its own signals, as the radio view's `spurs` gives it per serial:
 * "12 lines, 28/11/2026"; null when it has learnt none. */
export function learntWords(info: { count: number; t: number } | null | undefined): string | null {
  if (!info) return null;
  return `${info.count} ${info.count === 1 ? "line" : "lines"}, ${new Date(info.t * 1000).toLocaleDateString()}`;
}

/** The scan job is learning this receiver's own signals (running or just ended). */
export const learningOn = (
  job: { learn_spurs?: boolean; device?: string } | null | undefined,
  id: string,
) => !!job?.learn_spurs && job.device === id;

/** A refusal of "Learn them once", as the page shows it: the server's sentence, and what to stop
 * first when the receiver runs stations (its `holders`), so the same press can pause them. A scan
 * already running (one runs at a time) or listening paused has no such way round: only the
 * sentence. */
export function learnRefusal(e: { message: string; code?: string; data?: { holders?: unknown } }): {
  sentence: string;
  pause: string[];
} {
  const holders = Array.isArray(e.data?.holders)
    ? e.data.holders.filter((h): h is string => typeof h === "string")
    : [];
  return { sentence: e.message, pause: e.code === "busy" ? holders : [] };
}

/** What a receiver's own signals are, and learning them once. */
export const OWN_SIGNALS =
  "A receiver picks up a few signals of its own: its crystal's harmonics, the computer's USB noise. Disconnect the antenna and let Wavescribe learn them once; scans then mark them and leave them out.";
/** Said beside "Learn them once": what learning takes, so a refusal while a look runs isn't a
 * surprise. */
export const ONE_SCAN =
  "Learning takes the one scan Wavescribe runs at a time, so no look around or scan can start until it ends.";

const andWords = (xs: readonly string[]) =>
  xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** Whether a receiver set up here isn't plugged in: it sends nothing, and either its last try
 * found it unplugged or the USB listing (when there is one) doesn't show its serial number. */
export function isGone(
  d: { serial: string; running?: boolean; trouble?: string | null },
  dongles: readonly { serial: string }[] | null | undefined,
): boolean {
  if (d.running) return false;
  if (d.trouble === "unplugged") return true;
  return Array.isArray(dongles) && !dongles.some((x) => x.serial === d.serial);
}

/** What My setup says of a receiver that isn't plugged in, and what Remove does to its stations:
 * they go with it, and what they wrote down stays. One from the stations file goes from there. */
export function goneWords(
  rx: string,
  stations: readonly string[],
  fromFile: boolean,
  inFile: readonly string[] = [],
): { line: string; confirm: string | null; after: string | null } {
  const n = stations.length;
  const its = n === 1 ? "its station" : `its ${n} stations`;
  if (fromFile)
    return {
      line: `Receiver ${rx} isn't plugged in. Plug it back in and it carries on; it is set in the stations file, so it is removed there.`,
      confirm: null,
      after: null,
    };
  // a station set in the stations file can't be removed here, and the receiver can't go before it
  if (inFile.length)
    return {
      line: `Receiver ${rx} isn't plugged in. Plug it back in and it carries on; to remove it, first remove ${andWords(inFile)} from the stations file, where ${inFile.length === 1 ? "it is" : "they are"} set.`,
      confirm: null,
      after: null,
    };
  return {
    line: `Receiver ${rx} isn't plugged in. Plug it back in and it carries on${n ? `, with ${its}` : ""}; or remove it, if it's gone for good.`,
    confirm: n ? `Remove it and ${its}` : `Remove Receiver ${rx}`,
    after: n
      ? `${n === 1 ? "Its station goes" : "Its stations go"} with it: ${andWords(stations)}. What ${n === 1 ? "it" : "they"} wrote down stays, in Earlier.`
      : null,
  };
}

/** The gain a receiver runs at where it is tuned now, said beside its own: the number from the
 * server's `gain_in_use_db` (never read out of a sentence), and, where it is capped below 30 MHz
 * at the band's measured gain, why, in the server's words (`gain_capped`). Null where it runs at
 * its own gain and nothing is said. */
export function gainInUse(d: Record<string, unknown>): { db: number; why: string | null } | null {
  const db = typeof d.gain_in_use_db === "number" ? d.gain_in_use_db : null;
  const why =
    typeof d.gain_capped === "string" && d.gain_capped.trim() ? d.gain_capped.trim() : null;
  if (db == null || (db === d.gain_db && !why)) return null;
  return { db, why };
}
