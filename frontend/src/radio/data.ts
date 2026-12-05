// The Radio screen's data. Everything the screen reads or changes goes through the adapters
// here, so the screen keeps one shape whatever the server's answers look like:
// - radioView(): the bands, the receivers and what was heard (GET /api/v1/radio);
// - waterfallSource(id): a receiver's waterfall as rows arrive (GET …/radio/receivers/<id>/
//   waterfall; from a server without it, the receiver's spectrum, polled);
// - moveReceiver(id, mhz): a receiver's window moved, and what that changed for the kept stations
//   (POST /api/v1/receivers/{id}/move); undoMove(id) puts it back (…/undo);
// - marksSource(lo, hi): what the detector marked on the air (GET /api/v1/radio/marks), none
//   while the server has no such endpoint; dismissMark(id) forgets a ghost;
// - ear: one frequency heard live (POST, GET and DELETE /api/v1/radio/ear); a server without it
//   answers 404, and the screen offers no Hear;
// and beside them the kept stations, what the store keeps, Keep itself, and what a reader on
// another machine may see (/api/state, which a read token reads).
import { fetchRead } from "../lib/auth";
import { confirmKind, takeBack } from "../lib/confirmations";
import { list, obj, text } from "../lib/guards";
import { ApiError, v1 } from "../lib/http";
import { type Retention, retentionOf } from "../lib/retention";
import type { KeptDays, KindRule, KindRules } from "../lib/kinds";
import { S } from "../lib/live";
import type { Band } from "../manage/bands";
import type { Catch, Note } from "../manage/catches";
import type { EventsAnswer } from "./eventMap";
import { earClient } from "./ear";
import {
  endLook,
  keepHere,
  lookAsk,
  readTake,
  rememberTake,
  type RxLoan,
  rxLoanOf,
  type TakeChoice,
} from "./loan";
import {
  groupsOf,
  type Look,
  type LookAround,
  lookAroundOf,
  type LookGroup,
  lookOf,
  type ScanJob,
  scanJobOf,
} from "./look";
import { fetchMarks, type Ladder, ladderOf, type Marks } from "./marks";
import { type MoveResult, moveResultOf } from "./moved";
import { type Followed, followedOf, findsQuery, type PlanAnswer, planOf } from "./plan";
import type { Span } from "./scale";
import { type Achievement, achievementsFrom } from "./setup/achievements";
import type { Antenna, AntennaKind, ReachRow, Texts } from "./setup/model";
import { antennasOf } from "./setup/model";
import { type Reach, reachOf } from "../lib/reach";
import { type HeldElsewhere, heldOf, type Trouble, troubleOf } from "./trouble";
import { fallOf, type Row, rowFromSpectrum, spectrumOf } from "./waterfall";
import { type Usb, usbOf } from "./usb";
import { type Covering, coveringOf, hearsNothingOf, policiesOf } from "./words";

/** What is kept of a kind of radio (What's kept in Settings), what listening to it asks, and what
 * may be done with it now: the server's rule for it (`offers`, `kept`, `fact`: lib/kinds.ts, read
 * through offers.ts), the sentence of each confirmation not given yet (`says`, by act) and the
 * kind's warning beside each tick. */
export interface Policy extends Partial<KindRule> {
  says?: Readonly<Record<string, string>> | null;
  warning?: string | null;
  /** Listening to this kind asks first, once for the kind: true while it is confirmed too. */
  needs_ack: boolean;
  /** "keep": as long as any station's text; "never": shown live, never stored (lib/kinds.ts daysOf). */
  text_days: KeptDays | null;
  audio: boolean;
  /** The sentence the person confirms before listening to this kind, as the server words it
   * (the radio view's `confirmations`), while that isn't confirmed yet; null (or absent) when
   * listening to it asks nothing now. The tick shows it as it is (need.tsx ListenTick). */
  asks?: string | null;
}
export type Policies = Record<string, Policy>;

/** What the store keeps of any station: speech audio's days or "never", text's days or "keep"
 * (lib/retention.ts). */
export type { Retention } from "../lib/retention";

/** A frequency heard on the air (the heard catalogue). */
export interface Heard {
  freq_hz: number;
  mhz: number;
  band: string | null;
  label?: string | null;
  mode: string | null;
  privacy: string;
  level_db?: number | null;
  snr_db?: number | null;
  first_heard?: number | null;
  last_heard?: number | null;
  times?: number;
  rds?: { ps?: string | null } | null;
  name?: string | null;
  user_name?: string | null;
  /** The station it is, when it is one of this machine's. */
  station?: string | null;
  /** How far it is identified, in the server's words (null from a server that doesn't say). */
  ladder?: Ladder | null;
  /** A signal on medium wave or shortwave: never offered as a station; hearing it tells. */
  listen_first?: boolean;
  /** Something seen beside its carrier: it only goes higher in a list. */
  sidebands?: boolean;
  /** With listen_first: the server's sentence for it ("A signal at 6070 kHz. Listen to…"). */
  note?: string | null;
  /** What hearing it will sound like, said beside Hear it (a wide signal that isn't FM radio). */
  hear_note?: string | null;
}

/** One of a receiver's stations, as the radio and receivers views list them. */
export interface RxStation {
  id: string;
  name: string;
  /** Where it is tuned; a watch's is the middle of its window, where nothing need be heard (what
   * it listens on is bands.ts, watchListensWords). */
  mhz: number;
  running: boolean;
  /** Why the receiver, tuned as it is, doesn't hear it; null when it does. */
  out_of_reach: string | null;
  /** Where starting it moves the receiver, while it is out of reach; null when no centre hears
   * it, or it isn't out of reach. */
  reach_center_mhz: number | null;
}

export interface RadioReceiver {
  id: string;
  /** Its saved place: where it is tuned while nothing has it elsewhere. */
  center_mhz: number;
  /** What it sees now, lowest and highest MHz: where Hear it or a look has it for now, or a look
   * walks it, included (travel.ts nowCentre). The page draws and judges a receiver by this. */
  span_mhz: Span;
  /** What it sees at its saved place (`center_mhz`); the same as `span_mhz` while it is there,
   * and from an older server, which doesn't say. */
  saved_span_mhz: Span;
  /** What its tuner reaches, as ranges of MHz, lowest first; between two is a gap. */
  tunes_mhz: Reach;
  busy: string[];
  busy_code: string | null;
  scanning: boolean;
  /** Held by a look around (then busy_code is "scan"). */
  looking?: boolean;
  stations: RxStation[];
  /** Another program holding it, as far as the server can tell. */
  held_elsewhere: HeldElsewhere | null;
  /** "set_aside" while the person has set it aside for another program (Wavescribe doesn't open
   * it until it is taken back), else null; absent from an older server, which can't set one
   * aside. Read before `held_elsewhere`, which may still name the program that has it. */
  state?: "set_aside" | null;
  /** What keeps it from sending, as the server says now (the page holds it a little longer:
   * trouble.ts). */
  trouble: Trouble | null;
  /** Its detector: settling (its window just came to rest) or deaf; null where the server says
   * nothing of it. */
  session: { settling: boolean; deaf: boolean } | null;
  /** In broadcast FM, it has heard nothing in its window for a while (since when, if the server
   * says): likely no antenna, or one that doesn't suit the band. Not a trouble: it works. */
  hears_nothing?: { since: number | null } | null;
  /** Sent by the server to cover for a receiver that can't run: for which, and where it goes
   * back to once that one is back (words.ts); null while it isn't. */
  covering?: Covering | null;
  /** The antenna chosen for it, by id; null for none chosen yet, absent where the server doesn't
   * say. */
  antenna?: string | null;
  /** Lent for a look or to what you hear (loan.ts); null while it isn't, absent where the server
   * doesn't lend. */
  loan?: RxLoan | null;
  /** With an antenna, how likely each band of the region's plan is on it where it stands (one
   * row a band: the server's level and why), and the antenna's own lines (what it is tuned for,
   * what its place costs); null with none chosen, absent where the server doesn't say. */
  reach?: ReachRow[] | null;
  texts?: Texts | null;
  /** Its dongle's serial number, as the server lists it. */
  serial?: string;
}

export interface RadioView {
  bands: Band[];
  receivers: RadioReceiver[];
  heard: Heard[];
  policies: Policies;
  /** Receivers on USB that none set up uses yet, as the server lists them while none is set up
   * (listing them opens none); absent otherwise. */
  dongles?: Dongle[];
  /** Beside them, why the radio tools' listing failed, how many receivers macOS itself sees and
   * what holds one the tools didn't list (usb.ts); absent with them. */
  usb?: Usb;
  /** Whether the tools that see and tune a receiver are there (none can be seen without them). */
  tools?: { rtl_sdr: boolean; mac_app: boolean };
  /** The groups of bands to look around in, in the server's order, and where a look looks. */
  groups?: LookGroup[];
  look_around?: LookAround | null;
  /** A receiver's scan now, or the last one (look.ts scanJobOf); absent from a server that doesn't say. */
  scan?: ScanJob | null;
  /** The region whose band plan names the bands (the Mac's own where none was chosen), and where
   * that came from: "page", "config" or "locale". */
  region?: string;
  region_source?: string;
  /** The regions with a band plan, to choose from. */
  regions?: string[];
  /** What each dongle has learnt of its own signals, by serial: when, how many lines and at what
   * resolution (setup/receivers.ts learntWords). */
  spurs?: Record<string, { t: number; count: number; bin_hz: number | null }>;
  /** The kinds of antenna and the antennas known, as the server sends them; absent from a server
   * that doesn't keep antennas (this browser keeps them then: setup/api.ts setupOf). */
  antenna_kinds?: AntennaKind[];
  antennas?: Antenna[];
  /** The version of the antenna catalogue that goes with it (GET /radio/antenna_kinds gives the
   * catalogue: setup/api.ts useCatalogue). */
  antenna_catalogue?: string;
}

/** A receiver on USB, not set up yet: what the server lists of it. */
export interface Dongle {
  serial: string;
  vendor?: string;
  product?: string;
  held_elsewhere?: unknown;
  /** Another dongle on USB has its serial: Wavescribe, which opens one by its serial, can't tell
   * them apart until each has its own. */
  shared?: boolean;
}

/** A station as Settings lists it; the screen uses its radio stations as the kept list. */
export interface KeptStation {
  id: string;
  name: string;
  kind: string;
  device: string | null;
  fm_mhz?: number[] | null;
  mhz?: number[] | null;
  watch?: string | [number, number] | null;
  privacy: string;
  running: boolean;
  available: boolean;
  disabled?: boolean;
  reason: string | null;
  /** It should be written down, and plays without text until its models are downloaded (`reason`
   * says which). */
  listen_only?: boolean;
  /** What to know first where it is, in the server's words (single sideband); null for none. */
  note?: string | null;
  /** The language it was kept in: the one given, or the server's own when none was. */
  language?: string | null;
  out_of_reach: string | null;
  /** The receiver writing it, where the server says so; else its own receiver while it runs. */
  written_by?: string | null;
  /** Why it waits, where the server says so. */
  waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
  /** The server's sentence for why it waits, where it sends one ("Receiver C isn't plugged in."). */
  waiting_why?: string | null;
  /** The one receiver it waits for, by id, where the server says so: the one `waiting_why` names. */
  waiting_on?: string | null;
  /** The receiver it was given, or "any": whichever covers it. */
  receiver?: string | null;
  /** The receiver it keeps on it (or "any"), if pinned. */
  pinned?: string | null;
  /** Switched on: written whenever a receiver covers it. */
  kept?: boolean;
}

const LEVELS = ["likely", "possible", "unlikely"] as const;
const FITS = ["tuned", "near", "off", "deaf", "unknown"] as const;

/** A receiver's reach as the server gives it, rows it can't read left out; null with no antenna. */
export function reachRowsOf(v: unknown): ReachRow[] | null {
  if (!Array.isArray(v)) return null;
  return v.flatMap((x): ReachRow[] => {
    if (!x || typeof x !== "object") return [];
    const o = x as Record<string, unknown>;
    if (typeof o.band !== "string" || !LEVELS.includes(o.level as ReachRow["level"])) return [];
    return [
      {
        band: o.band,
        level: o.level as ReachRow["level"],
        why: typeof o.why === "string" ? o.why : "",
        score: typeof o.score === "number" && Number.isFinite(o.score) ? o.score : null,
        fit: FITS.includes(o.fit as (typeof FITS)[number]) ? (o.fit as ReachRow["fit"]) : null,
      },
    ];
  });
}

/** An antenna's own lines, as given; null with none. */
export function textsOf(v: unknown): Texts | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Record<string, unknown>,
    s = (x: unknown) => (typeof x === "string" && x.trim() ? x : null);
  return { tuned: s(o.tuned), place: s(o.place) };
}

/** A dongle the radio view lists: one with a serial (the rest as the server says it). */
const isDongle = (d: Record<string, unknown>): d is Record<string, unknown> & Dongle =>
  typeof d.serial === "string";

export async function radioView(dongles = false): Promise<RadioView> {
  // with dongles: the USB receivers plugged in and not used yet, even where receivers are set up
  const v = await v1("GET", "/api/v1/radio", { query: dongles ? { dongles: true } : {} });
  // what may be done with each kind now, fresher here than in the page's state (a tick just given):
  // every page that reads the table (Caught, the narrow list) reads it again
  if (v.confirmations?.kind_rules) S.kindRules = v.confirmations.kind_rules as KindRules;
  return {
    bands: v.bands || [],
    heard: (v.heard || []).map((h) => ({
      ...h,
      band: h.band ?? null,
      mode: h.mode ?? null,
      times: h.times ?? undefined,
      ladder: ladderOf(h.ladder),
    })),
    policies: policiesOf(v.policies, v.confirmations),
    receivers: (v.receivers || []).map((r: any): RadioReceiver => ({
      id: r.id,
      center_mhz: r.center_mhz,
      span_mhz: [r.span_mhz[0], r.span_mhz[1]],
      saved_span_mhz: Array.isArray(r.saved_span_mhz)
        ? [r.saved_span_mhz[0], r.saved_span_mhz[1]]
        : [r.span_mhz[0], r.span_mhz[1]],
      // where its window may lie: its paths (an upconverter's two, a tuner's gap), else what it
      // tunes; a move takes the side of the switch its target is on (travel.ts)
      tunes_mhz: reachOf(r.tuner_reach?.paths_mhz?.length ? r.tuner_reach.paths_mhz : r.tunes_mhz),
      busy: r.busy || [],
      busy_code: r.busy_code ?? null,
      scanning: !!r.scanning,
      looking: !!r.looking,
      stations: r.stations || [],
      held_elsewhere: heldOf(r.held_elsewhere),
      ...("state" in r ? { state: r.state === "set_aside" ? ("set_aside" as const) : null } : {}),
      trouble: troubleOf(r.trouble),
      session:
        r.session && typeof r.session === "object"
          ? { settling: !!r.session.settling, deaf: !!r.session.deaf }
          : null,
      hears_nothing: hearsNothingOf(r.hears_nothing),
      covering: coveringOf(r.covering),
      ...("loan" in r ? { loan: rxLoanOf(r.loan) } : {}),
      ...("antenna" in r ? { antenna: typeof r.antenna === "string" ? r.antenna : null } : {}),
      ...("reach" in r ? { reach: reachRowsOf(r.reach), texts: textsOf(r.texts) } : {}),
      ...(typeof r.serial === "string" ? { serial: r.serial } : {}),
    })),
    ...(Array.isArray(v.antenna_kinds) ? antennasOf(v.antenna_kinds, v.antennas) : {}),
    ...(typeof v.antenna_catalogue === "string" ? { antenna_catalogue: v.antenna_catalogue } : {}),
    ...(Array.isArray(v.dongles) ? { dongles: v.dongles.filter(isDongle), usb: usbOf(v) } : {}),
    ...(v.tools && typeof v.tools === "object"
      ? { tools: { rtl_sdr: v.tools.rtl_sdr !== false, mac_app: !!v.tools.mac_app } }
      : {}),
    ...(Array.isArray(v.groups) ? { groups: groupsOf(v.groups) } : {}),
    ...(typeof v.region === "string"
      ? {
          region: v.region,
          region_source: typeof v.region_source === "string" ? v.region_source : "",
        }
      : {}),
    ...("look_around" in v ? { look_around: lookAroundOf(v.look_around) } : {}),
    ...("scan" in v ? { scan: scanJobOf(v.scan) } : {}),
  };
}

/** The look around now, or the last one; null before the first (GET /api/v1/radio/look). */
export async function lookNow(): Promise<Look | null> {
  return lookOf((await v1("GET", "/api/v1/radio/look")).look);
}

/** Looks around with every free receiver in `groups` (or only `receivers`), naming FM stations as
 * it goes and then walking what it swept window by window, and keeps the groups as where to look;
 * no group sends none, so it looks where it was chosen to. It asks no confirmation. Refused with
 * 409 paused, looking, no_receiver, bad_receiver, out_of_band, or set_aside. */
export async function startLook(groups: string[], receivers?: string[]): Promise<Look | null> {
  const body = { rds: true, walk: true, ...(receivers ? { receivers } : {}) };
  const sent = groups.length ? { groups, ...body } : body;
  return lookOf((await v1("POST", "/api/v1/radio/look", { body: sent })).look);
}

/** Stops all of it; what it found so far stays. */
export async function stopLook(): Promise<Look | null> {
  return lookOf((await v1("DELETE", "/api/v1/radio/look")).look);
}

/** Looks around with receiver `device` alone, in the groups chosen to look in: a look given that
 * receiver, which the page follows like any other. Refused while it looks around already
 * (looking), with no_receiver where it isn't free, or while listening is paused. */
export async function lookAlone(device: string, groups: string[]): Promise<void> {
  await startLook(groups, [device]);
}

/** What a receiver set aside, or taken back, ended there, as the server names it. */
export type AsideStopped =
  "look" | "hear" | "watch" | "station" | "live" | "monitor" | "scan" | "check";

/** Sets receiver `id` aside for another program (`on`), or takes it back: Wavescribe lets go of it
 * at once and doesn't open it until then, a restart included. The answer is what that ended there
 * (setting aside can take some seconds: rtl_sdr is let go first). */
export async function setAside(id: string, on: boolean): Promise<{ stopped: AsideStopped[] }> {
  const r: { stopped?: unknown } = await v1("POST", "/api/v1/receivers/{id}/set-aside", {
    params: { id },
    body: { on },
  });
  const known: readonly string[] = [
    "look",
    "hear",
    "watch",
    "station",
    "live",
    "monitor",
    "scan",
    "check",
  ];
  return {
    stopped: (Array.isArray(r?.stopped) ? r.stopped : []).filter(
      (x): x is AsideStopped => typeof x === "string" && known.includes(x),
    ),
  };
}

/** Starts learning a receiver's own signals, with its antenna disconnected: the one scan
 * Wavescribe runs at a time (POST /api/v1/radio/scan). `pause` stops the stations it runs until
 * it is done. Returns the scan job. */
export async function learnOwnSignals(device: string, pause = false) {
  const body = { device, band: "all", learn_spurs: true, ...(pause ? { pause: true } : {}) };
  return (await v1("POST", "/api/v1/radio/scan", { body })).scan;
}

/** Stops the scan running (a receiver looking around alone); what it found so far stays. */
export async function stopLookAlone(): Promise<void> {
  await v1("DELETE", "/api/v1/radio/scan");
}

/** What you can follow from here (plan.ts): the server's proposal, or with `finds` its plan for
 * that choice (in the order ticked). Nothing changes. Null for an answer that can't be read. */
export async function planNow(finds?: readonly string[]): Promise<PlanAnswer | null> {
  return planOf(
    await v1("GET", "/api/v1/radio/plan", { query: finds ? { finds: findsQuery(finds) } : {} }),
  );
}

/** Follows the finds chosen, as the plan `plan` (its id) has them, once each kind of radio that
 * asks first the person ticked here is confirmed, by its own call. Refused as a whole with the
 * server's sentence; 409 `changed` carries the plan as it stands now (`data.plan`). */
export async function followPlan(body: {
  finds: readonly string[];
  acknowledge: readonly string[];
  plan: string;
}): Promise<Followed> {
  for (const kind of new Set(body.acknowledge)) await confirmKind(kind, "listen");
  const { finds, plan } = body;
  return followedOf(await v1("POST", "/api/v1/radio/plan", { body: { finds: [...finds], plan } }));
}

/** The achievements, as My setup lists them (GET /radio/achievements); null from a server without
 * them (404) or an answer that can't be read. */
export async function achievementsNow(): Promise<Achievement[] | null> {
  try {
    return achievementsFrom(await v1("GET", "/api/v1/radio/achievements"));
  } catch {
    return null;
  }
}

/** The person confirms that they may listen to a kind of radio (lib/confirmations confirmKind,
 * the call every place that confirms makes): their own tick, sent as they give it, kept for the
 * kind. The answer is every kind's confirmations;
 * `given` is false where it was given already. */
export async function confirmListen(kind: string): Promise<void> {
  await confirmKind(kind, "listen");
}

/** Takes back the person's confirmation that they may listen to a kind of radio
 * (lib/confirmations takeBack), as easily as it was given: the kind as the server names it, whether it was given (`withdrawn`), and what that stopped (words.ts stoppedWords). */
export async function withdrawListen(kind: string): Promise<{
  name: string;
  withdrawn: boolean;
  stopped: { stations: string[]; ear: boolean; tuned: string[] };
}> {
  const r = obj(await takeBack(kind, "listen"));
  const s = obj(r?.stopped) ?? {};
  const strs = (v: unknown) => list(v).filter((x): x is string => typeof x === "string");
  return {
    name: text(obj(obj(r?.kinds)?.[kind])?.name) ?? kind,
    withdrawn: r?.withdrawn !== false,
    stopped: { stations: strs(s.stations), ear: s.ear === true, tuned: strs(s.tuned) },
  };
}

/** What band watches caught in the last `hours` (GET /api/catches): the list Find's Caught here
 * reads. A server that watches no band answers 404: nothing caught. */
export async function caughtList(hours: number): Promise<Catch[]> {
  const r = await fetchRead(`/api/catches?hours=${hours}&limit=500`);
  if (r.status === 404) return [];
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(body.error || `${r.status} ${r.statusText}`, body, r.status);
  return Array.isArray(body.catches) ? body.catches : [];
}

/** What happened by band over the last `hours` (GET /api/v1/radio/events): null where the
 * server doesn't answer it yet, and Events makes do with Caught's catches and the alerts. */
export async function radioEvents(hours: number): Promise<EventsAnswer | null> {
  try {
    return await v1("GET", "/api/v1/radio/events", { query: { hours } });
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return null;
    throw e;
  }
}

/** What the person noted about frequencies (GET /api/v1/radio/notes). */
export async function radioNotes(): Promise<Note[]> {
  return (await v1("GET", "/api/v1/radio/notes")).notes;
}

/** Notes a frequency: its name, tags and note, as Find's Caught here saves them. */
export async function saveNote(
  freq_hz: number,
  n: { name: string; note: string; tags: string[] },
): Promise<void> {
  await v1("POST", "/api/v1/radio/notes/{freq}", { params: { freq: String(freq_hz) }, body: n });
}

/** A band watch as kept: a band's id, or [lo_mhz, hi_mhz]; null for none. */
const watchOf = (w: string | number[] | null | undefined): KeptStation["watch"] =>
  typeof w === "string" ? w : w?.length === 2 ? [w[0], w[1]] : null;

/** This machine's radio stations: the kept list. */
export async function keptStations(): Promise<KeptStation[]> {
  const v = await v1("GET", "/api/v1/stations");
  // a radio station's row: the fields the server sends with every one, where the answer leaves
  // them out, as none
  return (v.stations || []).flatMap((s): KeptStation[] =>
    s.kind === "sdr"
      ? [
          {
            ...s,
            device: s.device ?? null,
            privacy: s.privacy ?? "",
            available: s.available ?? true,
            reason: s.reason ?? null,
            out_of_reach: s.out_of_reach ?? null,
            watch: watchOf(s.watch),
          },
        ]
      : [],
  );
}

/** What the store keeps; null when this run keeps nothing, or it can't be told. */
export async function retention(): Promise<Retention | null> {
  try {
    return retentionOf(await v1("GET", "/api/v1/health"));
  } catch {
    return null;
  }
}

/** A receiver's spectrum line now, read (waterfall.ts spectrumOf). */
const spectrumNow = async (id: string) =>
  spectrumOf((await v1("GET", "/api/v1/receivers/{id}/spectrum", { params: { id } })).spectrum);

/** How old a spectrum may be and still count as what the receiver sees now, in seconds. */
const STALE_S = 5;

/** How long a lane may go without a row before it says it has no picture, in ms. */
const QUIET_MS = 3000;

/** What a lane's waterfall says of its receiver, beside the rows. */
export interface FallState {
  /** Nothing has come from the receiver for a while. */
  idle: boolean;
  /** Open only while its lane is looked at: nothing else runs on it. */
  viewing: boolean;
  /** Listening is paused. */
  paused: boolean;
  /** The server keeps a waterfall; false: the rows are built from its spectrum now and then. */
  ring: boolean;
  /** What a look around does with it, where the server says: "sweeping" (no rows meanwhile) or
   * "naming" (the rows are of the part it listens to for the names FM stations send). */
  looking: "sweeping" | "naming" | "walking" | null;
}

const sameState = (a: FallState | null, b: FallState) =>
  !!a &&
  a.idle === b.idle &&
  a.viewing === b.viewing &&
  a.paused === b.paused &&
  a.ring === b.ring &&
  a.looking === b.looking;

/** A receiver's waterfall as it arrives: `onRows` with each answer's new rows, oldest first, and
 * `onState` whenever what it says of the receiver changes. The rows come from the server's
 * waterfall (eight a second, asked for every `everyMs` with the time of the last one), or, where
 * the server has no waterfall (404), from its spectrum, about twice a second. Asking keeps a free
 * receiver open to be looked at, so it goes on, every `idleMs`, while nothing comes. `hold(true)`
 * asks nothing while the receiver is in trouble (the server tries it again by itself);
 * `hold(false)` asks again, at once. Asks only while the page is visible, never two at once;
 * `stop()` ends it. */
export function waterfallSource(
  id: string,
  onRows: (rows: Row[]) => void,
  onState: (s: FallState) => void,
  everyMs = 500,
  idleMs = 2000,
): { stop(): void; hold(on: boolean): void } {
  let timer: ReturnType<typeof setTimeout> | null = null,
    stopped = false,
    asking = false,
    state: FallState | null = null;
  let ring: boolean | null = null,
    since: number | null = null,
    lastRow = 0,
    empty = 0,
    held = false;
  const rx = encodeURIComponent(id);
  const tell = (
    got: boolean,
    viewing = false,
    paused = false,
    looking: FallState["looking"] = null,
  ) => {
    const now = Date.now();
    if (got) lastRow = now;
    empty = got ? 0 : empty + 1;
    const s = { idle: now - lastRow > QUIET_MS, viewing, paused, ring: ring === true, looking };
    if (!sameState(state, s)) onState((state = s));
  };
  const fromRing = async () => {
    try {
      const v = await v1("GET", "/api/v1/receivers/{id}/waterfall", {
        params: { id: rx },
        query: since != null ? { since } : {},
      });
      const f = fallOf(v);
      ring = true;
      if (stopped) return;
      if (f.rows.length) {
        since = f.rows[f.rows.length - 1].t;
        onRows(f.rows);
      }
      tell(f.rows.length > 0, f.viewing, f.paused, f.looking);
    } catch (e) {
      // no such route: this server has no waterfall yet
      if (e instanceof ApiError && e.status === 404 && !e.code && ring === null) ring = false;
      else throw e;
    }
  };
  const fromSpectrum = async () => {
    const line = await spectrumNow(rx);
    if (stopped) return;
    // a spectrum left from before (the receiver stopped making them a while ago) isn't now
    const fresh = !!line?.db.length && line.t > Date.now() / 1000 - STALE_S;
    if (line && fresh) onRows([rowFromSpectrum(line)]);
    tell(fresh);
  };
  const next = () => {
    if (stopped || asking || timer || document.hidden || held) return;
    timer = setTimeout(tick, empty > 6 ? idleMs : ring === false ? 450 : everyMs);
  };
  const tick = async () => {
    timer = null;
    if (stopped || asking || document.hidden || held) return;
    asking = true;
    try {
      if (ring !== false) await fromRing();
      if (ring === false && !stopped) await fromSpectrum();
    } catch {
      /* the next ask tries again */
    }
    asking = false;
    next();
  };
  const wake = () => {
    if (!document.hidden && !timer) tick();
  };
  document.addEventListener("visibilitychange", wake);
  tick();
  return {
    hold(on: boolean) {
      if (on === held) return;
      held = on;
      if (timer) clearTimeout(timer);
      timer = null;
      if (!on) wake(); // the trouble is over: ask now
    },
    stop() {
      stopped = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
    },
  };
}

/** The ear: one frequency heard live on whichever running receiver covers it (ear.ts). Never moves
 * a receiver: with none covering it, refused with code no_receiver and the nearest receiver that
 * could go there. Nothing heard is kept or written. */
export const ear = earClient();
/** The ear's borrowed receiver (loan.ts): the remembered answer, read and set, and keeping it where
 * it is. */
export const loanCalls = {
  take: () => readTake(),
  remember: (t: TakeChoice) => rememberTake(t),
  keep: () => keepHere(),
};

/** The marks between `lo` and `hi` MHz (the whole dial), polled about once a second. A server
 * without the marks endpoint answers 404: that is no marks (`available` false), not an error. */
export function marksSource(lo: number, hi: number): Promise<Marks> {
  return fetchMarks(
    async (query) => {
      try {
        return { status: 200, body: await v1("GET", "/api/v1/radio/marks", { query }) };
      } catch (e) {
        if (e instanceof ApiError) return { status: e.status, body: e.data };
        throw e;
      }
    },
    lo,
    hi,
  );
}

/** Ignores a mark (`on`), or takes that back; says whether it is ignored now. Ignoring only stops
 * its New: it stays on the scale and its ladder goes on. */
export async function ignoreMark(id: number, on: boolean): Promise<boolean> {
  const r = await v1(on ? "POST" : "DELETE", "/api/v1/radio/marks/{id}/ignore", {
    params: { id: String(id) },
  });
  return r.ignored === true;
}

/** Forgets a ghost: the server hides it until it is on the air again. */
export async function dismissMark(id: number): Promise<void> {
  await v1("DELETE", "/api/v1/radio/marks/{id}", { params: { id: String(id) } });
}

/** Moves a receiver's window to centre on `mhz`, and says what that changed (moved.ts). Refused
 * with code "pinned" (`pinned`, the stations it would stop) when it would stop stations pinned to
 * it, unless `force`; with 409 (code "held") while a scan or the hand tuner holds it. With `look`
 * it is a look (loan.ts): lent there until sent back, refused with "would_stop" where it would stop
 * something, unless `look.take` (or the remembered answer is "always"). */
export async function moveReceiver(
  id: string,
  mhz: number,
  force = false,
  look?: { take: boolean; stopLook?: boolean },
): Promise<MoveResult> {
  const r = await v1("POST", "/api/v1/receivers/{id}/move", {
    params: { id },
    body: { center_mhz: mhz, force, ...(look ? lookAsk(look.take, look.stopLook) : {}) },
  });
  return moveResultOf(r, id, mhz);
}

/** A look's receiver sent back where it was, or kept where it is. */
export const lookCalls = {
  back: (id: string) => endLook(id, true),
  keep: (id: string) => endLook(id, false),
};

/** Puts a receiver back where it was before its last move; the answer is a move's. */
export async function undoMove(id: string): Promise<MoveResult> {
  return moveResultOf(await v1("POST", "/api/v1/receivers/{id}/undo", { params: { id } }), id);
}

/** What a reader on another machine may see: the stations it may read, and what was caught on
 * the air lately. */
export interface ReaderView {
  stations: {
    id: string;
    name: string;
    kind: string;
    device?: string | null;
    privacy?: string;
    running: boolean;
    available: boolean;
    out_of_reach?: string | null;
    reason: string | null;
    disabled?: boolean;
    fm_mhz?: number[] | null;
  }[];
  caught: {
    key: string;
    station: string;
    t_start: number | null;
    text: string;
    band?: string | null;
    label?: string | null;
    freq_hz?: number | null;
  }[];
}

export async function readerView(): Promise<ReaderView> {
  const r = await fetchRead("/api/state");
  if (!r.ok) throw new ApiError(`${r.status} ${r.statusText}`, {}, r.status);
  const v = await r.json();
  return { stations: v.stations || [], caught: v.caught || [] };
}
