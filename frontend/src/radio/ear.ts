// The Ear: hearing one frequency at a time, live, on whichever running receiver covers it. The
// server keeps at most one (POST /api/v1/radio/ear starts it, replacing any other; DELETE stops it;
// GET and the status event say what it plays); where no window holds the frequency it borrows a
// receiver that reaches it, by the server's rules (loan.ts), and nothing heard is kept or
// written. It can also hear whoever talks on a band's channels (POST /api/v1/radio/ear/scan): it
// goes to whichever one someone talks on. Here: its answers read, what the screen knows of it,
// and what the Selected panel says about one frequency. No page in it, so it can be tested
// without one.
import type { Hear, HearWhoeverTalks } from "../lib/api-types";
import { confirmingOnce } from "../lib/confirmations";
import { v1 } from "../lib/http";
import { openNow } from "../lib/kinds";
import {
  LOAN,
  type Loan,
  loanAsk,
  loanOf,
  type Looking,
  lookingOf,
  type WouldStop,
  wouldStopOf,
} from "./loan";
import { hearNote, offering, type Rules, UNLISTED } from "./offers";
import { hasSquelch } from "./tune";
import { findNoun } from "./words";

/** The ear's stream, as the page's player names a source (/audio/ear.pcm). */
export const EAR_SOURCE = "ear";
/** Told (lib/store.ts) when the person stops the ear from outside the Radio page (the bar's Stop,
 * Stop Sound): the page then forgets what it asked and what was refused, so the next click starts
 * clean. */
export const EAR_STOPPED = "earstopped";

/** What the server's ear plays. */
export interface Ear {
  mhz: number;
  mode: string | null;
  /** Narrowband: the fixed level its squelch opens at, in dB; null for the automatic squelch. */
  squelch_db: number | null;
  /** The receiver it rides. */
  receiver: string | null;
  /** The kept station whose channel it plays, if it is one. */
  kept: string | null;
  privacy: string | null;
  band: string | null;
  /** What is kept of it, in the server's words ("not kept until you add it"). */
  retention: string | null;
  signal_db: number | null;
  /** What it hears, as the server judges it against the window's floor (it holds a state a moment
   * before saying it): a clear station, a weak one, or only noise; null where it doesn't say. */
  hears: Hears | null;
  /** How far over the window's floor, in dB. */
  over_floor_db: number | null;
  /** While it hears only noise: the nearest station seen in the same window, as the server offers
   * it (a kind its table lets the ear offer); the page offers it only where it knows the class
   * (nearestOffer). */
  nearest_mark: { mhz: number; name: string | null } | null;
  squelch_open: boolean | null;
  /** While the squelch keeps it quiet, the server's sentence for it; null otherwise. */
  squelch_words: string | null;
  /** The lowest fixed squelch level, in dB: what Open the squelch asks for. */
  squelch_lowest_db: number | null;
  /** Its name off the air (RDS), if it sends one. */
  rds: string | null;
  /** All it sends along with its sound (RDS), as the server sends it: lib/rds.ts reads it. */
  rds_info?: Record<string, unknown> | null;
  started: number | null;
  /** Why it stopped by itself: its receiver "moved" away or was "unplugged", a scan, the hand
   * tuner or another program took it ("replaced"), or nothing read its sound ("unheard"). */
  stopped: string | null;
  /** Hearing whoever talks: the channels it goes round, while it does; null otherwise. `mhz`
   * (and `band`, `privacy`) is then the channel it is on: the one talking, or the last that did. */
  scan: EarScan | null;
  /** While it does: how many of the channels asked for its receiver's window leaves out (after a
   * move of it, those the new window doesn't hold). */
  skipped: number | null;
  /** While it does: how many of its channels are digital radio, left out wherever they are. */
  skipped_digital: number | null;
  /** A receiver lent to it, where no window held the frequency (loan.ts); null for none. */
  loan?: Loan | null;
  /** What to know first where it plays, in the server's words (where voice is single sideband,
   * that AM gives noise rather than words); absent for nothing to say. */
  note?: string;
}

/** Hearing whoever talks, as the server says it (`scan` of the ear's view). */
export interface EarScan {
  freqs_mhz: number[];
  mode: string;
  /** The channel someone talks on now; null while nobody does. */
  holding_mhz: number | null;
  /** The channels skipped: by the person, or on one of the receiver's own spurs. */
  locked_out_mhz: number[];
  /** How often each channel came alive, by its frequency written to five decimals. */
  hits: Record<string, number>;
  seconds: number;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const obj = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

export type Hears = "clear" | "weak" | "noise";
const HEARS: readonly string[] = ["clear", "weak", "noise"];

/** The server's `nearest_mark` ({freq_hz, name}), in MHz; null for anything else. */
function nearestOf(v: unknown): Ear["nearest_mark"] {
  const o = obj(v),
    hz = o ? num(o.freq_hz) : null;
  return o && hz != null && hz > 0 ? { mhz: hz / 1e6, name: str(o.name) } : null;
}

const mhzList = (v: unknown): number[] =>
  Array.isArray(v) ? v.filter((x): x is number => typeof x === "number" && Number.isFinite(x)) : [];

/** The ear's `scan`; null for none, or one without channels. */
function scanOf(v: unknown): EarScan | null {
  const o = obj(v),
    freqs = o ? mhzList(o.freqs_mhz) : [];
  if (!o || !freqs.length) return null;
  const hits: Record<string, number> = {};
  for (const [k, n] of Object.entries(obj(o.hits) ?? {}))
    if (typeof n === "number" && n > 0) hits[k] = n;
  return {
    freqs_mhz: freqs,
    mode: str(o.mode) ?? "nfm",
    holding_mhz: num(o.holding_mhz),
    locked_out_mhz: mhzList(o.locked_out_mhz),
    hits,
    seconds: num(o.seconds) ?? 0,
  };
}

/** An answer's ear (`{ear}`, or the ear itself); null for none, or anything without a frequency. */
export function earOf(v: unknown): Ear | null {
  const o = obj(v),
    e = o && "ear" in o ? obj(o.ear) : o;
  const mhz = e ? num(e.mhz) : null;
  if (!e || mhz == null) return null;
  const rds = obj(e.rds);
  return {
    mhz,
    mode: str(e.mode),
    squelch_db: num(e.squelch_db),
    receiver: str(e.receiver),
    kept: str(e.kept),
    privacy: str(e.privacy),
    band: str(e.band),
    retention: str(e.retention),
    signal_db: num(e.signal_db),
    hears: typeof e.hears === "string" && HEARS.includes(e.hears) ? (e.hears as Hears) : null,
    over_floor_db: num(e.over_floor_db),
    nearest_mark: e.hears === "noise" ? nearestOf(e.nearest_mark) : null,
    squelch_open: typeof e.squelch_open === "boolean" ? e.squelch_open : null,
    squelch_words: str(e.squelch_words),
    squelch_lowest_db: num(e.squelch_lowest_db),
    rds: str(e.rds) ?? (rds ? str(rds.ps) : null),
    rds_info: rds,
    started: num(e.started),
    stopped: str(e.stopped),
    scan: scanOf(e.scan),
    skipped: num(e.skipped),
    skipped_digital: num(e.skipped_digital),
    loan: loanOf(e),
    ...((note) => (note ? { note } : {}))(str(e.note)),
  };
}

/** A refusal of Hear it: the frequency asked for, the server's code and sentence, and
 * for no_receiver the receiver nearest it (where it would go), if any is free to. */
export interface EarRefusal {
  mhz: number;
  status: number;
  code: string | null;
  message: string;
  nearest: { id: string; center_mhz: number } | null;
  /** acknowledge: the server's sentence the person confirms for that kind of radio, and the kind. */
  says?: string | null;
  kind?: string | null;
  /** Taking the one receiver that reaches it would stop something: what (loan.ts); it may come
   * with acknowledge, so the kind's question and what the receiver leaves are one panel. */
  wouldStop?: WouldStop | null;
  /** Only a receiver busy looking around or scanning reaches it (loan.ts). */
  looking?: Looking | null;
  /** The refusal's data as the server sent it (who holds a receiver, for held). */
  data?: Record<string, unknown>;
}

/** A refusal as lib/http.ts throws it (an ApiError), read for the ear. */
export function earRefusalOf(
  mhz: number,
  e: { status: number; code?: string | null; message: string; data: Record<string, unknown> },
): EarRefusal {
  const n = obj(e.data.nearest),
    id = n ? str(n.id) : null,
    c = n ? num(n.center_mhz) : null;
  return {
    mhz,
    status: e.status,
    code: e.code ?? null,
    message: e.message,
    nearest: id && c != null ? { id, center_mhz: c } : null,
    ...(e.code === "acknowledge"
      ? { says: str(e.data.says), kind: str(e.data.kind ?? e.data.privacy) }
      : {}),
    ...loanParts(e.code ?? null, e.data, e.message),
  };
}

/** A refusal's loan parts (loan.ts), only those it carries: what taking a receiver would stop, the
 * look holding the one that reaches it, and who holds a receiver (`held`). */
function loanParts(
  code: string | null,
  data: Record<string, unknown>,
  message: string,
): Pick<EarRefusal, "wouldStop" | "looking" | "data"> {
  const w = wouldStopOf(code, data),
    l = lookingOf(code, data, message);
  return {
    ...(w ? { wouldStop: w } : {}),
    ...(l ? { looking: l } : {}),
    ...(code === LOAN.held ? { data } : {}),
  };
}

/** What the screen knows of the ear. */
export interface EarModel {
  /** Hearing whoever talks asked for on a band (its id), not yet answered. */
  scanning?: string | null;
  /** Its last refusal, for that band, until something else is asked. */
  scanRefusal?: (EarRefusal & { band: string }) | null;
  /** The server has no ear (its route answers 404): Hear isn't offered. Null until asked. */
  missing: boolean | null;
  /** The server's ear as last told. */
  ear: Ear | null;
  /** A frequency asked for, not yet answered. */
  asking: number | null;
  /** The last refusal, until something else is asked. */
  refusal: EarRefusal | null;
  /** This page plays the ear's sound. */
  sound: boolean;
}

export const EAR0: EarModel = {
  missing: null,
  ear: null,
  asking: null,
  refusal: null,
  sound: false,
};

export type EarEvent =
  | { t: "missing" }
  | { t: "ask"; mhz: number }
  | { t: "scan_ask"; band: string }
  | { t: "scan_refused"; band: string; refusal: EarRefusal | null }
  | { t: "answer"; ear: Ear | null }
  | { t: "refused"; refusal: EarRefusal | null }
  | { t: "told"; ear: Ear | null }
  | { t: "sound"; on: boolean }
  | { t: "stop" };

/** `e` as the screen takes it where the refusal it carries is said elsewhere (`elsewhere`: the
 * terms of use, which their own panel asks for): the request ends refused, and nothing here says
 * so. A refusal of null is that. */
export function quietRefusal(e: EarEvent, elsewhere: (r: EarRefusal) => boolean): EarEvent {
  return (e.t === "refused" || e.t === "scan_refused") && e.refusal && elsewhere(e.refusal)
    ? { ...e, refusal: null }
    : e;
}

/** The model after `e`: a server without an ear, a frequency asked for, the server's answer or its
 * refusal, what it tells later (GET, the status event), this page's sound starting or ending, or
 * the person stopping it. */
export function earStep(m: EarModel, e: EarEvent): EarModel {
  switch (e.t) {
    case "missing":
      return { ...EAR0, missing: true };
    case "ask":
      return {
        ...m,
        missing: false,
        asking: e.mhz,
        refusal: null,
        scanning: null,
        scanRefusal: null,
      };
    case "scan_ask":
      return {
        ...m,
        missing: false,
        asking: null,
        refusal: null,
        scanning: e.band,
        scanRefusal: null,
      };
    case "scan_refused":
      // refused, it changes nothing on the server either
      return {
        ...m,
        missing: false,
        scanning: null,
        scanRefusal: e.refusal && { ...e.refusal, band: e.band },
      };
    case "answer":
      return {
        ...m,
        missing: false,
        asking: null,
        refusal: null,
        scanning: null,
        scanRefusal: null,
        ear: e.ear,
      };
    case "refused":
      // a refused ear changes nothing on the server: whatever played plays on
      return { ...m, missing: false, asking: null, refusal: e.refusal };
    case "told":
      // an answer on its way says more than a GET sent before it
      return m.asking != null && !e.ear
        ? { ...m, missing: false }
        : { ...m, missing: false, ear: e.ear };
    case "sound":
      return { ...m, sound: e.on };
    case "stop":
      return {
        ...m,
        asking: null,
        refusal: null,
        scanning: null,
        scanRefusal: null,
        ear: null,
        sound: false,
      };
  }
}

// -- talking to the server, and to the page's player ---------------------------------------------

/** What every place that offers Hear it says where the server has no ear: a click on the map,
 * Selected, a band's list, At. */
export const NO_EAR = "This Wavescribe can't play a frequency yet.";

/** The server has no ear yet: its route isn't there. */
export class NoEar extends Error {
  constructor() {
    super(NO_EAR);
  }
}

/** How the ear's requests go: /api/v1 (lib/http.ts `v1`), or a stand-in in tests; its answer, or
 * a refusal carrying `status`, `code`, `message` and `data`. */
export type Send = typeof v1;

type Refusal = {
  status: number;
  code?: string | null;
  message: string;
  data: Record<string, unknown>;
};
const refusalLike = (e: unknown): e is Refusal =>
  !!e &&
  typeof e === "object" &&
  typeof (e as Refusal).status === "number" &&
  typeof (e as Refusal).data === "object";
// a server without the ear: no route there (/api/v1 says no_route)
const noRoute = (e: unknown) =>
  refusalLike(e) && e.status === 404 && (!e.code || e.code === "no_route");

/** What the ear is asked to hear: a frequency, and how (its kind of signal, a fixed squelch level,
 * a channel width), each the server's own choice where not given. */
export interface EarAsk {
  mhz: number;
  mode?: string | null;
  /** The kind of radio whose sentence the person ticked, else null. */
  acknowledge?: string | null;
  squelch_db?: number | null;
  channel_khz?: number | null;
  /** Go ahead although the receiver taken stops something; stop the look around or scan holding
   * the one that reaches it (loan.ts). */
  take?: boolean;
  stopLook?: boolean;
}

/** Hearing whoever talks on these channels: how they are heard (`mode`, a channel width), the
 * person's confirmation (`acknowledge`: the kind of radio whose sentence they ticked, else null),
 * and only on `receiver` where given. */
export interface ScanAsk {
  freqs_mhz: number[];
  mode: string;
  channel_khz?: number | null;
  acknowledge?: string | null;
  receiver?: string | null;
}

export interface EarClient {
  /** Hears `mhz` live, replacing whatever the ear played (POST /api/v1/radio/ear). */
  hear(req: EarAsk): Promise<Ear | null>;
  /** Hears whoever talks on the channels, replacing whatever the ear played (POST …/ear/scan). */
  scan?(req: ScanAsk): Promise<Ear | null>;
  /** Stops going round, and goes on hearing the channel it is on (DELETE …/ear/scan). */
  stay?(): Promise<Ear | null>;
  /** Skips a channel of it, or stops skipping it (POST …/ear/scan/lockout). */
  skip?(mhz: number, on: boolean): Promise<Ear | null>;
  /** What the ear plays now (GET …/ear). */
  now(): Promise<Ear | null>;
  /** Stops it (DELETE …/ear). */
  stop(): Promise<void>;
}

/** The ear's requests on their way, by what they ask, whichever client sent them: the same ask
 * again meanwhile (a second click, or two ways one act reaches the ear) is answered by the one on
 * its way and never sent twice. Each one sent would start a borrowed receiver again. */
const onTheWay = new Map<string, Promise<unknown>>();
function once<T>(ask: object, send: () => Promise<T>): Promise<T> {
  const key = JSON.stringify(ask),
    was = onTheWay.get(key);
  if (was) return was as Promise<T>;
  const p: Promise<T> = send().finally(() => {
    if (onTheWay.get(key) === p) onTheWay.delete(key);
  });
  onTheWay.set(key, p);
  return p;
}

/** What Hear whoever talks asks: /api/v1's request, and the kind of radio whose sentence the
 * person ticked (null for none). */
export type ScanBody = HearWhoeverTalks["body"] & { acknowledge: string | null };

/** Hear whoever talks, through /api/v1, which takes a whole band's channels in one request. The
 * person's tick is never part of it there: refused for the very kind they ticked, that kind is
 * confirmed by its own call (lib/confirmations confirmKind), once, and the scan
 * asked again. A refusal for any other kind is thrown, so its own sentence is shown: a tick
 * confirms only the kind it was shown for. */
export const scanThroughV1 = ({ acknowledge, ...ask }: ScanBody): Promise<unknown> =>
  confirmingOnce(acknowledge || null, () => v1("POST", "/api/v1/radio/ear/scan", { body: ask }));

/** Hear it, through /api/v1. The person's tick is never part of the request there: refused for
 * the very kind they ticked (`ticked`), that kind is confirmed by its own call (lib/confirmations
 * confirmKind), once, and the frequency asked again. A refusal for any other kind is thrown, so
 * its own sentence is shown: a tick confirms only the kind it was shown for. */
async function hearThroughV1(
  send: Send,
  body: Hear["body"],
  ticked: string | null,
): Promise<unknown> {
  return confirmingOnce(ticked, () => send("POST", "/api/v1/radio/ear", { body }));
}

/** The ear's requests over `send`, and Hear whoever talks over `scanned`; a server without the
 * route (404, no code or no_route) throws NoEar, and stopping an ear there is nothing to do. */
export function earClient(
  send: Send = v1,
  scanned: (body: ScanBody) => Promise<unknown> = scanThroughV1,
): EarClient {
  const or = async <T>(f: () => Promise<T>): Promise<T> => {
    try {
      return await f();
    } catch (e) {
      throw noRoute(e) ? new NoEar() : e;
    }
  };
  return {
    hear: (req) => {
      const ticked = req.acknowledge ?? null,
        body = {
          mhz: req.mhz,
          mode: req.mode || undefined,
          // only what is asked for: else the server's own (the band's squelch, the band's width);
          // a squelch of null is the automatic one, chosen
          ...(req.squelch_db !== undefined ? { squelch_db: req.squelch_db } : {}),
          ...(req.channel_khz != null ? { channel_khz: req.channel_khz } : {}),
          ...loanAsk(req),
        };
      return or(() =>
        once({ ...body, acknowledge: ticked }, async () =>
          earOf(await hearThroughV1(send, body, ticked)),
        ),
      );
    },
    now: () => or(async () => earOf(await send("GET", "/api/v1/radio/ear"))),
    scan: (req) =>
      or(async () =>
        earOf(
          await scanned({
            freqs_mhz: req.freqs_mhz,
            mode: req.mode,
            acknowledge: req.acknowledge ?? null,
            ...(req.channel_khz != null ? { channel_khz: req.channel_khz } : {}),
            ...(req.receiver ? { receiver: req.receiver } : {}),
          }),
        ),
      ),
    stay: () => or(async () => earOf(await send("DELETE", "/api/v1/radio/ear/scan"))),
    skip: (mhz, on) =>
      or(async () =>
        earOf(await send("POST", "/api/v1/radio/ear/scan/lockout", { body: { mhz, on } })),
      ),
    async stop() {
      try {
        await send("DELETE", "/api/v1/radio/ear");
      } catch (e) {
        if (!noRoute(e)) throw e;
      }
    },
  };
}

/** The page's one player, as the ear uses it (lib/audio.ts's playSource; a stand-in in tests). */
export interface EarPlayer {
  /** Plays the ear's stream, called `label` wherever the page says what plays, once `ask` (the
   * request for the frequency) says yes: whatever the browser needs for sound is made at once,
   * in the click, and the stream asked for after. Whether it plays. */
  start(label: string, ask: () => Promise<boolean>): Promise<boolean>;
  /** Stops it, if it is what plays. */
  stop(): void;
  /** Whether the ear's stream is what plays. */
  playing(): boolean;
}

/** A request from the page: what to ask the ear, and its words wherever the page says what plays. */
export type HearAsk = EarAsk & { mode: string | null; acknowledge: string | null; label: string };
/** Hearing whoever talks, from a band's view (`band`, its id), with its words for the player. */
export type ScanReq = ScanAsk & { band: string; label: string };

/** What the screen does with the ear, over `client` and `player`, telling `tell` each change:
 * - ask(): what the ear plays (and whether the server has one);
 * - told(): the same, said by the status event;
 * - hear(): asks for a frequency; once the server answers, the sound starts (never before);
 * - retune(): the same while the ear's sound plays here: the server is asked for the new frequency
 *   or way of hearing it, and the sound goes on as it is (the ear's stream is one, whatever it
 *   hears); nothing playing here, it is hear();
 * - scan(): asks to hear whoever talks on a band's channels; the sound starts once it is answered,
 *   or goes on as it is where the ear already plays here;
 * - stay(), skip(): stops going round (it hears the channel it is on), skips a channel or not;
 * - stop(): the person's Stop: the sound, then the server's ear (the only time the page ends it);
 * - soundEnded(): the page's sound ended some other way (the ear stopped, a recording took the
 *   sound, Stop elsewhere on the page): the server is asked what the ear does now. */
export function earActions(client: EarClient, player: EarPlayer, tell0: (e: EarEvent) => void) {
  // the frequency the ear was last said to hear: a retune there only changes how
  let at: number | null = null;
  const tell = (e: EarEvent) => {
    if (e.t === "answer" || e.t === "told") at = e.ear && !e.ear.stopped ? e.ear.mhz : null;
    else if (e.t === "stop" || e.t === "missing") at = null;
    tell0(e);
  };
  // its refusal, or null where it plays
  const ask = async (req: HearAsk): Promise<EarRefusal | null> => {
    try {
      tell({ t: "answer", ear: await client.hear(req) });
      return null;
    } catch (e) {
      const r: EarRefusal =
        e instanceof NoEar
          ? { mhz: req.mhz, status: 404, code: "no_ear", message: e.message, nearest: null }
          : refusalLike(e)
            ? earRefusalOf(req.mhz, e)
            : { mhz: req.mhz, status: 0, code: null, message: (e as Error).message, nearest: null };
      tell(e instanceof NoEar ? { t: "missing" } : { t: "refused", refusal: r });
      return r;
    }
  };
  // the hear on its way: the same one asked again meanwhile is it, the sound not started twice
  let hearing: { key: string; p: Promise<EarRefusal | null> } | null = null;
  /** Hears `req`, the page's sound with it; its refusal, or null where it plays. */
  function hear(req: HearAsk): Promise<EarRefusal | null> {
    const key = JSON.stringify([
      req.mhz,
      req.mode,
      req.squelch_db,
      req.channel_khz,
      req.acknowledge ?? null,
      !!req.take,
      !!req.stopLook,
    ]);
    if (hearing?.key === key) return hearing.p;
    const p = (async () => {
      tell({ t: "ask", mhz: req.mhz });
      let refused: EarRefusal | null = null;
      await player.start(req.label, async () => (refused = await ask(req)) == null);
      return refused;
    })().finally(() => {
      if (hearing?.p === p) hearing = null;
    });
    hearing = { key, p };
    return p;
  }
  const told = (e: Ear | null) => {
    tell({ t: "told", ear: e });
    // stopped on the server (its receiver went): the sound here stops too, if it still plays
    if (e?.stopped && player.playing()) player.stop();
  };
  return {
    /** What the status event says the ear plays (it carries `ear` on the machine that has one). */
    told,
    async ask() {
      try {
        told(await client.now());
      } catch (e) {
        if (e instanceof NoEar) tell({ t: "missing" });
      }
    },
    hear,
    async retune(req: HearAsk): Promise<EarRefusal | null> {
      if (!player.playing()) return hear(req);
      // another frequency is asked for as Hear it asks; the same one goes on playing as it was
      // until the answer says how it plays now
      if (at == null || !sameMhz(at, req.mhz)) tell({ t: "ask", mhz: req.mhz });
      return ask(req);
    },
    async scan(req: ScanReq) {
      tell({ t: "scan_ask", band: req.band });
      const go = async () => {
        try {
          tell({ t: "answer", ear: await client.scan!(req) });
          return true;
        } catch (e) {
          if (e instanceof NoEar) tell({ t: "missing" });
          else {
            const r = refusalLike(e)
              ? earRefusalOf(req.freqs_mhz[0] ?? 0, e)
              : {
                  mhz: req.freqs_mhz[0] ?? 0,
                  status: 0,
                  code: null,
                  message: (e as Error).message,
                  nearest: null,
                };
            tell({ t: "scan_refused", band: req.band, refusal: r });
          }
          return false;
        }
      };
      // the ear's stream is one: playing here, it goes on with whoever talks
      if (player.playing()) await go();
      else await player.start(req.label, go);
    },
    async stay() {
      try {
        tell({ t: "answer", ear: await client.stay!() });
      } catch {
        /* the next ask says */
      }
    },
    async skip(mhz: number, on: boolean) {
      try {
        tell({ t: "answer", ear: await client.skip!(mhz, on) });
      } catch {
        /* the next ask says */
      }
    },
    async stop() {
      player.stop();
      tell({ t: "stop" });
      await client.stop().catch(() => {});
    },
    async soundEnded() {
      try {
        tell({ t: "told", ear: await client.now() });
      } catch {
        /* the next ask says */
      }
    },
  };
}

/** Whether the ear wants watching: asked for, playing, or sounding here. */
export const earBusy = (m: EarModel) => m.asking != null || m.sound || (!!m.ear && !m.ear.stopped);

/** The same frequency, to the channel: within 6 kHz. */
export const sameMhz = (a: number, b: number) => Math.abs(a - b) <= 0.006 + 1e-9;

/** The squelch the person chose for this listen (in Details, or Open the squelch), and where:
 * sent with each ask that goes on hearing it that way. Otherwise none is sent, and the server
 * takes the band's own. Kept here, beside the ear's asks, rather than in the ear's model: the
 * model is what the server says plays, which can't tell a level chosen from the band's own, and
 * the choice must outlive Details (drawn anew for each frequency) and be read by the bar's step,
 * which has no Details at all. */
let squelchChosen: { mhz: number; mode: string; db: number | null } | null = null;
/** The person chose a squelch here (null: none chosen any more). */
export function chooseSquelch(c: { mhz: number; mode: string; db: number | null } | null): void {
  squelchChosen = c;
}
/** What an ask at `mhz` heard as `mode` says of the squelch: the one chosen for it, else nothing. */
export function chosenSquelch(mhz: number, mode: string): { squelch_db?: number | null } {
  const c = squelchChosen;
  return c && hasSquelch(mode) && c.mode === mode && sameMhz(c.mhz, mhz)
    ? { squelch_db: c.db }
    : {};
}
/** Open the squelch: the lowest fixed level the server names (`squelch_lowest_db`), asked of
 * the ear playing `e` (`ask`: retune under Hear it, the ear itself in the bar), and chosen for
 * this listen. No level named (wide FM), nothing is asked. */
export function openSquelch(
  ask: (req: HearAsk) => Promise<unknown>,
  e: Ear,
  label: string,
  acknowledge: string | null = null,
): Promise<unknown> {
  const db = e.squelch_lowest_db;
  if (db == null) return Promise.resolve(null);
  chooseSquelch({ mhz: e.mhz, mode: e.mode ?? "", db });
  return ask({ mhz: e.mhz, mode: e.mode, acknowledge, squelch_db: db, label });
}

/** What an ask from Details at `mhz` heard as `mode` says of the squelch: the one the person
 * chooses with it (`o.squelch_db` given, null for Automatic), recorded for this listen; else the
 * one chosen before, else nothing. */
export function squelchAsk(
  mhz: number,
  mode: string,
  o: { squelch_db?: number | null } = {},
): { squelch_db?: number | null } {
  if ("squelch_db" in o) chooseSquelch({ mhz, mode, db: o.squelch_db ?? null });
  return chosenSquelch(mhz, mode);
}

/** A step from `from` to `to`, heard as `mode`: it goes on with the squelch chosen there, and
 * says it (else nothing). Details' arrows and the bar's step both ask this way. */
export function squelchStep(
  from: number,
  to: number,
  mode: string | null,
): { squelch_db?: number | null } {
  if (squelchChosen && sameMhz(squelchChosen.mhz, from))
    squelchChosen = { ...squelchChosen, mhz: to };
  return chosenSquelch(to, mode ?? "");
}

/** Where one frequency stands with the ear, for the Selected panel. */
export type HearState =
  | "idle"
  | "opening"
  | "playing"
  | "away"
  | "confirm"
  | "no_receiver"
  | "held"
  | "paused"
  | "refused";

export interface HearView {
  state: HearState;
  /** What the panel says, if anything. */
  words: string | null;
  /** While it plays: what it hears, where that is worth saying (hearsWords). */
  hears: string | null;
  /** While it hears only noise: the nearest station, to go to in one click (nearestOffer). */
  nearest: Nearest | null;
  /** The class's line while it plays: what is kept of it. */
  kept: string | null;
  /** A receiver that could go there, with where, for "Move <it> there". */
  move: { rx: string; mhz: number } | null;
  /** While it plays: the server's note for where it is (single sideband); absent for none. */
  note?: string;
}

/** What the ear hears, in words, beside what plays: nothing for a clear station (or where the
 * server doesn't say); a weak one; only noise. */
export const WEAK_WORDS = "Weak signal";
export const NOISE_WORDS = "Only noise here: no station on this frequency.";
export const hearsWords = (e: Pick<Ear, "hears">): string | null =>
  e.hears === "weak" ? WEAK_WORDS : e.hears === "noise" ? NOISE_WORDS : null;

/** The station to offer while the ear hears only noise, and its words. */
export interface Nearest {
  mhz: number;
  name: string | null;
  words: string;
}

/** The nearest station the server names while the ear hears only noise, to offer as one click
 * (unnamed below 30 MHz, a signal: findNoun):
 * only where its kind, as the page knows it there (`classOf`: the band's, or the mark's), may be
 * offered so now (the server's table, `ear`: offers.ts), never one whose kind it doesn't know,
 * even if the server sent it; never where the ear already is. Its name is the server's, else the
 * one the page knows there (`nameAt`: a kept station's), else its frequency (`fmt`: "98.3"). */
export function nearestOffer(
  e: Pick<Ear, "mhz" | "hears" | "nearest_mark">,
  classOf: (mhz: number) => string | null | undefined,
  fmt: (mhz: number) => string,
  nameAt?: (mhz: number) => string | null | undefined,
  rules?: Rules | null,
): Nearest | null {
  const n = e.hears === "noise" ? e.nearest_mark : null;
  if (!n || sameMhz(n.mhz, e.mhz)) return null;
  if (!openNow(rules, classOf(n.mhz), "ear")) return null;
  const name = n.name ?? (nameAt?.(n.mhz)?.trim() || null);
  const words = name ? `Nearest station: ${name}` : `Nearest ${findNoun(n.mhz)}: ${fmt(n.mhz)}`;
  return { mhz: n.mhz, name, words };
}

const letter = (id: string) => id.toUpperCase();
const stop = (s: string) => (/[.!?]$/.test(s) ? s : `${s}.`);
/** What is kept of what you hear, as a label after it: "· not kept" for anything not kept yet,
 * else the server's words without their stop. */
export const keptLabel = (w: string) =>
  `· ${/^not kept/i.test(w.trim()) ? "not kept" : w.trim().replace(/\.$/, "")}`;

export const PAUSED_WORDS = "Listening is paused: nothing plays until you resume.";
/** The server ended an ear whose sound nothing read for a while. */
export const UNHEARD_WORDS = "Stopped: nothing was listening.";

/** What keeps a receiver from taking Hear: what it is busy with ("scanning", "tuned by
 * hand"), or its trouble in the sentence the page says it in everywhere, and whether Hear waits
 * for it to be back (unplugged, not answering, not starting) rather than free (in use elsewhere). */
export type Busy = string | { sentence: string; back: boolean; until?: string };

/** A refusal because a receiver is set aside for another program (code `set_aside`): the
 * server's sentence as it comes (it ends "Use it again first"), and where that is on the page. */
export function asideRefusal(message: string): string {
  const m =
    message.trim() || "That receiver is set aside: Wavescribe isn't using it. Use it again first.";
  return `${/[.!?]$/.test(m) ? m : `${m}.`} ${ASIDE_WHERE}`;
}
/** Where Use it again is, said after a refusal. */
export const ASIDE_WHERE = "You'll find Use it again in the receiver's menu, beside its chip.";

/** "Receiver C is scanning just now", or the trouble's sentence; and what Hear waits for. */
const busyWords = (rx: string, b: Busy) =>
  typeof b === "string"
    ? { was: `Receiver ${letter(rx)} is ${b} just now`, until: "free" }
    : { was: b.sentence.replace(/\.$/, ""), until: b.until ?? (b.back ? "back" : "free") };

/** What the panel knows besides the ear: whether listening is paused here, the receiver whose
 * window covers the frequency, and what keeps a receiver from taking Hear (Busy; null when
 * nothing does). */
export interface HearAround {
  paused?: boolean;
  cover?: string | null;
  busy?: (rx: string) => Busy | null;
  /** The class of radio at a frequency, as the page knows it, and each kind's rule (for the
   * nearest station). */
  classOf?: (mhz: number) => string | null | undefined;
  rules?: Rules | null;
  /** A frequency in words ("98.3"), and the name the page knows there, if any. */
  fmt?: (mhz: number) => string;
  nameAt?: (mhz: number) => string | null | undefined;
}

/** What the panel says about `mhz` (`f` is it in words, "94.1"): opening while asked for; playing
 * while the ear plays it here, on which receiver and what is kept of it; why it stopped, when its
 * receiver went; a refusal in plain words (confirm, no receiver with the one that could go there,
 * its receiver busy with a scan or the hand tuner, paused); else nothing. */
export function hearView(m: EarModel, mhz: number, f: string, o: HearAround = {}): HearView {
  const none: HearView = {
    state: "idle",
    words: null,
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  };
  const busy = (rx: string | null | undefined) => (rx && o.busy ? o.busy(rx) : null);
  if (m.asking != null && sameMhz(m.asking, mhz))
    return { ...none, state: "opening", words: `Tuning in to ${f} MHz…` };
  const r = m.refusal;
  if (r && sameMhz(r.mhz, mhz)) {
    // the server rides no receiver a scan or the hand tuner has: it says no receiver; the page knows why
    const held = busy(o.cover),
      w = held ? busyWords(o.cover!, held) : null;
    switch (r.code) {
      case "acknowledge":
        return {
          ...none,
          state: "confirm",
          words:
            "Listening to this kind of radio asks you first: tick the sentence above if it's true for you, then Hear it again.",
        };
      case "no_receiver":
        if (w && r.nearest?.id === o.cover)
          return { ...none, state: "held", words: `${w.was}: Hear it once it's ${w.until}.` };
        // the one covering it, busy with something the page doesn't show (a look across the bands)
        if (r.nearest && r.nearest.id === o.cover)
          return {
            ...none,
            state: "held",
            words: `Receiver ${letter(r.nearest.id)} covers ${f} MHz but can't take it just now: Hear it again in a moment.`,
          };
        if (w) return { ...none, state: "held", words: `${w.was}: Hear it once it's ${w.until}.` };
        // a receiver goes there by itself where one can (a loan): refused, none tunes there
        return {
          ...none,
          state: "no_receiver",
          words: stop(r.message || `No receiver can hear ${f} MHz`),
        };
      // asked in the one panel (hearAsk.ts), not here
      case "would_stop":
      case "looking":
        return none;
      case "paused":
        return { ...none, state: "paused", words: PAUSED_WORDS };
      case "held":
        return {
          ...none,
          state: "held",
          words: w
            ? `${w.was}: Hear it once it's ${w.until}.`
            : stop(r.message || "Its receiver is busy just now"),
        };
      case "set_aside":
        return { ...none, state: "held", words: asideRefusal(r.message || "") };
    }
    // not as asked (no tuner goes there; a bad_ frequency, mode, width or squelch): refused, never
    // busy, whatever the status; another of Wavescribe's own refusals (409) is something busy
    const asked = r.code === "not_reached" || !!r.code?.startsWith("bad_");
    if (r.status === 409 && !asked)
      return { ...none, state: "held", words: stop(r.message || "Its receiver is busy just now") };
    return {
      ...none,
      state: "refused",
      words: stop(r.message || `${f} MHz can't be heard just now`),
    };
  }
  const e = m.ear;
  if (e && sameMhz(e.mhz, mhz)) {
    const on = e.receiver ? `receiver ${letter(e.receiver)}` : "its receiver";
    if (e.stopped === "moved")
      return { ...none, state: "away", words: `No receiver on ${f} now: ${on} moved away.` };
    if (e.stopped === "unplugged")
      return { ...none, state: "away", words: `No receiver on ${f} now: ${on} was unplugged.` };
    if (e.stopped === "set_aside")
      return {
        ...none,
        state: "away",
        words: `No receiver on ${f} now: ${on} was set aside for another program.`,
      };
    if (e.stopped === "unheard") return { ...none, state: "away", words: UNHEARD_WORDS };
    if (e.stopped === "replaced") {
      const held = busy(e.receiver);
      const why =
        held == null
          ? `a look around, tuning by hand or another program took ${on}.`
          : typeof held === "string"
            ? `${on} is ${held}.`
            : held.sentence;
      return { ...none, state: "held", words: `No receiver on ${f} now: ${why}` };
    }
    if (o.paused && !e.stopped && m.sound) return { ...none, state: "paused", words: PAUSED_WORDS };
    if (!e.stopped && m.sound) {
      // one line: where, then what is kept as a label ("You hear it on A · not kept"); Add as a
      // station says the rest on its hover
      const where = e.receiver ? `You hear it on ${letter(e.receiver)}` : "You hear it";
      const hears = hearsWords(e),
        nearest = o.classOf
          ? nearestOffer(e, o.classOf, o.fmt ?? ((x) => String(x)), o.nameAt, o.rules)
          : null;
      return {
        ...none,
        state: "playing",
        words: where,
        hears: hears && stop(hears),
        nearest,
        kept: e.retention ? keptLabel(e.retention) : null,
        ...(e.note ? { note: stop(e.note) } : {}),
      };
    }
  }
  return none;
}

/** Whether Hear is offered for a kind of radio, and the tick it waits for first: open, or behind
 * the server's sentence for the confirmation it waits for (words.ts policiesOf), with the kind's
 * warning, the same tick as Add as a station's; else not offered, with the kind's fact where it has
 * one (offers.ts reads the server's table). Off the band plan, as the kind of what no plan lists. */
export function hearRule(
  cls: string | null | undefined,
  policies: Rules,
): {
  offer: boolean;
  tick: string | null;
  warning: string | null;
  fact: string | null;
  note: string | null;
} {
  const o = offering(policies, cls ?? UNLISTED, "hear");
  return {
    // a kind the table doesn't carry is offered too: the server answers when it is pressed
    offer: o.state !== "fact",
    tick: o.state === "tick" ? o.says : null,
    warning: o.state === "tick" ? o.warning : null,
    fact: o.state === "fact" ? o.fact : null,
    // said beside Hear it, never in its place
    note: hearNote(policies, cls),
  };
}

/** What Hear says before it is pressed, as a label: which receiver it rides, or that it borrows
 * one (asked first only where that would stop something: hearAsk.ts), or that the one covering it
 * is busy (`held`: what with); null when no receiver could. */
export function hearHint(
  cover: string | null,
  reachable: boolean,
  held: Busy | null = null,
): string | null {
  if (cover && held) {
    const w = busyWords(cover, held);
    return reachable
      ? `${w.was}: Hear it borrows another.`
      : `${w.was}: Hear it once it's ${w.until}.`;
  }
  if (cover) return `Hear it uses ${letter(cover)}.`;
  if (reachable) return "Hear it borrows a receiver.";
  return null;
}

/** What keeps a receiver from taking Hear, from its job: its trouble (the server's ear doesn't
 * ride it then), else what a scan, the hand tuner or an antenna test has it for; null otherwise. */
export const busyWith = (
  job:
    | {
        words: string;
        movable: boolean;
        free: boolean;
        trouble?: { kind: string; sentence: string } | null;
        aside?: { sentence: string } | null;
      }
    | undefined,
): Busy | null =>
  job?.aside
    ? { sentence: job.aside.sentence, back: false, until: "in use again" }
    : job?.trouble
      ? { sentence: job.trouble.sentence, back: job.trouble.kind !== "busy" }
      : job && !job.movable && !job.free
        ? job.words
        : null;

/** What the page's sound is called while the ear plays: its name if it has one, and where. */
export const earLabel = (name: string | null, f: string) =>
  name ? `${name} · ${f} MHz` : `${f} MHz`;

/** Why Hear it can't play yet where something on the page answers it, or says why: the tick not
 * given (`tick`), or no receiver free to take it (`free`); null where it can, or where the line
 * under it already says why (listening paused, its receiver busy with nothing else free). */
export function hearBlocked(p: {
  cover: string | null;
  reachable: boolean;
  busy: (rx: string) => Busy | null;
  tick: boolean | null;
  paused: boolean;
}): "tick" | "free" | "said" | null {
  const held = p.cover != null && p.busy(p.cover) != null;
  if (p.paused) return "said";
  if (p.tick === false) return "tick";
  if ((p.cover != null && !held) || p.reachable) return null;
  return held ? "said" : "free";
}
