// The page's live data: /api/state once per connection, then /api/events, shared by the tabs
// open in this browser (tabs.ts).
import { takeAlert } from "./alerts";
import { fetchRead, onWanted, streamWantsToken, ticketed, wanted } from "./auth";
import { ApiError, v1 } from "./http";
import { CAUGHT, feedOf } from "./caught";
import { lineOf } from "./heard";
import { sameLang } from "./lang";
import { withChange } from "./rds";
import { P, setPrefs } from "./prefs";
import { switchesOn } from "./startRefusal";
import { waitsForTerms } from "./waitsForTerms";
import { emit } from "./store";
import { type Conn, type Env, type Shared, type Sink, share } from "./tabs";
import { type Trial, trialsOf } from "./trials";
import type { Alert, Live, PageState, Station, Status, Utterance } from "./types";
import type { KindNames, KindRules } from "./kinds";

const MAX_ALERTS = 500;

const MAX_PER_STATION = 600; // utterances kept per station, so a page left open for days stays light
const HARD_MAX_PER_STATION = 3000; // even while someone reads old text, never more than this
const FRESH_MS = 2400;

export type { Conn };

export const S = {
  loaded: false,
  conn: "connecting" as Conn,
  stations: [] as Station[],
  byId: {} as Record<string, Station>,
  live: {} as Record<string, Live>,
  /** Since when this page has seen each running station connected without a break (seconds
   * since 1970): a column says that nothing was written down only for the time it watched. */
  upSince: {} as Record<string, number>,
  status: null as Status | null,
  /** Internet addresses heard before anyone keeps them (Hear it), from each status event:
   * null where the status doesn't carry them (an older server, another machine). */
  trials: null as Trial[] | null,
  canControl: false,
  audioRate: 16000,
  hasStore: false,
  manage: false,
  ask: null as string | null,
  askCode: null as string | null,
  digest: null as string | null,
  digestCode: null as string | null,
  mtModel: null as string | null,
  /** /api/state's kind_names: every kind of radio's label, name and line (lib/kinds.ts). */
  kindNames: null as KindNames | null,
  /** /api/state's kind_rules: what may be done with each kind now, and what is kept of it. */
  kindRules: null as KindRules | null,
  /** /api/state's topic_languages: where the rules that listen for topics have a word list. */
  topicLanguages: null as string[] | null,
  /** /api/state's invocation: how a command is typed in this install, for hints. */
  invocation: null as string | null,
  noncommercial: [] as string[],
  node: { name: "", url: "" },
  utts: {} as Record<string, Utterance[]>,
  index: new Map<string, Utterance>(),
  alerts: new Map<number, Alert>(),
  freshAlert: null as number | null,
  /** Counts the alerts that rang (new, or more serious), so the same alert can ring again. */
  rang: 0,
  fresh: new Set<string>(), // utterance keys that just arrived, for a brief highlight
  reading: new Set<string>(), // stations whose column is scrolled back: don't trim them
  notice: "" as string, // one line of trouble shown under the header
  /** The station whose Start the notice says was refused because it is switched off on the page
   * (code switched_off): the notice offers to switch it on. */
  switchOn: null as string | null,
  /** A station whose Start was pressed in a station list while its receiver is tuned where it
   * doesn't hear it (`startThere`). */
  startThere: null as string | null,
};

export const running = (id: string) => !!S.live[id] && !S.live[id].stopping;

export function setNotice(text: string, switchOn: string | null = null) {
  S.notice = text;
  S.switchOn = switchOn;
  emit("notice");
}

const STARTS_ON_RESUME = "Saved: it starts when listening resumes.";

/** Does a control through /api/v1 and says the server's reason where it refuses; true when it
 * was done. `start`: the station a Start is for, so "Switch it on" can be offered beside it. */
async function done(call: () => Promise<unknown>, start: string | null = null): Promise<boolean> {
  try {
    await call();
  } catch (e) {
    if (!(e instanceof ApiError)) setNotice("Couldn't reach Wavescribe: is it still running?");
    // Waiting for the terms of use: their own panel asks (terms/TermsAsk.tsx), not this notice.
    else if (!waitsForTerms(e)) setNotice(e.message, start && switchesOn(e.data) ? start : null);
    return false;
  }
  if (start && paused()) setNotice(STARTS_ON_RESUME);
  return true;
}

/** Start pressed (POST /api/v1/stations/{id}/start): the station starts in its own mode, or,
 * `listenOnly`, only to play for this run. True when it was done. */
export const pressStart = (id: string, listenOnly = false): Promise<boolean> =>
  done(
    () =>
      v1("POST", "/api/v1/stations/{id}/start", {
        params: { id },
        body: listenOnly ? { listen_only: true } : undefined,
      }),
    id,
  );

/** Stop pressed (POST /api/v1/stations/{id}/stop). True when it was done. */
export const pressStop = (id: string): Promise<boolean> =>
  done(() => v1("POST", "/api/v1/stations/{id}/stop", { params: { id } }));

/** The language a first visit reads in: the reader's own, if a station is translated into it,
 * else the most common first translation target. Null while no station is translated at all
 * (before a translator is downloaded): a choice saved then would stick as "original language". */
function firstLanguage(stations: Station[]): string | null {
  const targets = stations.flatMap((s) => s.translate_to);
  if (!targets.length) return null;
  for (const want of navigator.languages || []) {
    const hit = targets.find((t) => sameLang(t, want));
    if (hit) return hit;
  }
  const firsts = stations.map((s) => s.translate_to[0]).filter(Boolean);
  const count = (x: string) => firsts.filter((y) => y === x).length;
  return [...firsts].sort((a, b) => count(b) - count(a))[0] || null;
}

export async function loadState() {
  const r = await fetchRead("/api/state");
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  const state: PageState = await r.json();
  S.stations = state.stations;
  S.byId = Object.fromEntries(state.stations.map((s) => [s.id, s]));
  S.canControl = state.can_control;
  S.audioRate = state.audio_rate;
  S.hasStore = !!state.store;
  S.manage = !!state.manage;
  S.ask = state.ask;
  S.askCode = state.ask_code ?? null;
  S.digest = state.digest ?? null;
  S.digestCode = state.digest_code ?? null;
  S.mtModel = state.mt_model;
  S.kindNames = state.kind_names ?? null;
  S.kindRules = state.kind_rules ?? null;
  S.topicLanguages = Array.isArray(state.topic_languages) ? state.topic_languages : null;
  S.invocation = typeof state.invocation === "string" ? state.invocation : null;
  S.noncommercial = state.noncommercial || [];
  S.node = state.node;
  if (P.lang === null) {
    const lang = firstLanguage(state.stations);
    if (lang) setPrefs({ lang });
  }
  // Stored alerts don't say what changed lately; what this page heard of that is kept.
  S.alerts = new Map(
    (state.alerts || []).map((a) => [a.id, { ...a, lately: S.alerts.get(a.id)?.lately }]),
  );
  S.utts = {};
  S.index.clear();
  for (const u of state.recent) {
    S.index.set(u.key, u);
    (S.utts[u.station] ||= []).push(u);
  }
  // Caught on the air: one feed of what no station here heard (lib/caught.ts).
  for (const u of state.caught || []) {
    S.index.set(u.key, u);
    (S.utts[CAUGHT] ||= []).push(u);
  }
  S.loaded = true;
  heldBack = false;
  showConn();
  applyStatus(state.status);
  emit("state", "alerts", ...state.stations.map((s) => `utt:${s.id}`), `utt:${CAUGHT}`);
}

const LOADING = "Loading models… stations start once they're ready.";
let lastReady: boolean | null = null;
let seenRev: unknown = undefined;
const lookedUp = new Set<string>();
function applyStatus(status: Status) {
  S.status = status;
  S.live = status.stations || {};
  S.trials = trialsOf(status);
  const now = Date.now() / 1000;
  S.upSince = Object.fromEntries(
    Object.entries(S.live)
      .filter(([, s]) => s?.connected && !s.stopping)
      .map(([id]) => [id, S.upSince[id] ?? now]),
  );
  // Stations added or removed elsewhere (another tab, a phone, the command line) reach the page
  // without a reload: by the server's count of station changes where it sends one, else by a
  // running station this page doesn't know, looked up once.
  if (S.loaded) {
    const rev = status.stations_rev;
    const unknown = Object.keys(S.live).filter(
      (id) => !Object.hasOwn(S.byId, id) && !lookedUp.has(id),
    );
    if ((rev !== undefined && seenRev !== undefined && rev !== seenRev) || unknown.length) {
      unknown.forEach((id) => lookedUp.add(id));
      loadState().catch(() => {});
    }
    seenRev = rev;
  }
  if (status.ready !== lastReady) {
    lastReady = status.ready;
    if (!status.ready) setNotice(LOADING);
    else if (S.notice === LOADING) setNotice("");
  }
  if (!status.paused && S.notice === STARTS_ON_RESUME) setNotice(""); // resumed, here or elsewhere
  emit("status");
}

function upsert(u: Utterance) {
  const prev = S.index.get(u.key);
  S.index.set(u.key, u);
  const feed = feedOf(u); // its station's column, or Caught on the air
  const list = (S.utts[feed] ||= []);
  const at = prev ? list.indexOf(prev) : -1;
  if (at >= 0) list[at] = u;
  else list.push(u);
  // New text, and a translation that just replaced its placeholder, fade in once.
  if (!prev || prev.pending.length > u.pending.length) {
    S.fresh.add(u.key);
    setTimeout(() => S.fresh.delete(u.key), FRESH_MS);
  }
  // Trim old text only while nobody is reading it (or past a hard cap).
  if (
    list.length > HARD_MAX_PER_STATION ||
    (list.length > MAX_PER_STATION && !S.reading.has(feed))
  ) {
    list.splice(0, list.length - MAX_PER_STATION + 50).forEach((old) => S.index.delete(old.key));
  }
  emit(`utt:${feed}`, "utt");
}

/** A change in what a station sends about itself (RDS), laid over its last status until the
 * next status brings the whole of it. */
function applyRds(c: { station?: unknown; changed?: unknown }) {
  const id = typeof c?.station === "string" ? c.station : null;
  const live = id ? S.live[id] : undefined;
  if (!id || !live) return;
  S.live = { ...S.live, [id]: { ...live, rds: withChange(live.rds, c.changed) } };
  emit("status");
}

function upsertAlert(a: Alert) {
  const { alert, rings } = takeAlert(S.alerts.get(a.id), a);
  S.alerts.set(a.id, alert);
  if (rings) {
    S.freshAlert = a.id;
    S.rang++;
  }
  if (S.alerts.size > MAX_ALERTS) {
    // a page left open for weeks: keep the newest (ids grow in arrival order)
    const ids = [...S.alerts.keys()].sort((x, y) => x - y);
    ids.slice(0, ids.length - MAX_ALERTS).forEach((id) => S.alerts.delete(id));
  }
  emit("alerts");
}

/** One station's lines from the store (or Caught on the air's), oldest first: those just before a
 * line, about one or about a moment, as GET /api/v1/utterances reads a window. */
async function windowOf(
  id: string,
  window: { before_id: number } | { around_id: number } | { at: number },
  limit?: number,
): Promise<Utterance[]> {
  const r = await v1("GET", "/api/v1/utterances", { query: { stations: [id], ...window, limit } });
  return r.utterances.map(lineOf);
}

/** Older text for one station, from the store; returns how many arrived. A failed request throws,
 * so it isn't mistaken for the start of the history. */
export async function loadEarlier(id: string): Promise<number> {
  const list = S.utts[id] || [];
  const oldest = list.find((u) => u.id != null);
  if (!oldest) return 0;
  const older = await windowOf(id, { before_id: oldest.id! });
  if (!older.length) return 0;
  older.forEach((u) => S.index.set(u.key, u));
  S.utts[id] = [...older, ...list];
  emit(`utt:${id}`);
  return older.length;
}

/** Lines of one station read again from the store where they are loaded, by id: a translation
 * made afterwards, on request, reaches the page this way, since no event carries it. Each read
 * asks for the run of loaded lines from the newest of them back (at most 100 at a time); returns
 * how many were replaced. */
export async function refreshLines(id: string, ids: number[]): Promise<number> {
  let want = new Set(ids);
  let n = 0;
  for (let round = 0; round < 10 && want.size; round++) {
    const list = S.utts[id] || [];
    const loaded = list.filter((u) => u.id != null && want.has(u.id));
    if (!loaded.length) break;
    const hi = Math.max(...loaded.map((u) => u.id!));
    const lo = Math.min(...loaded.map((u) => u.id!));
    const span = Math.min(100, list.filter((u) => u.id != null && u.id >= lo && u.id <= hi).length);
    const fresh = await windowOf(id, { before_id: hi + 1 }, span).catch(() => []);
    if (!fresh.length) break;
    const cur = S.utts[id] || [];
    for (const u of fresh) {
      if (u.id == null || !want.has(u.id)) continue;
      const at = cur.findIndex((x) => x.id === u.id);
      if (at < 0) continue;
      const next = { ...u, key: cur[at].key };
      S.index.set(next.key, next);
      cur[at] = next;
      n++;
    }
    // what came back answers for every line from its oldest up, translated or not
    const oldest = Math.min(...fresh.map((u) => u.id ?? hi));
    want = new Set([...want].filter((x) => x < oldest));
  }
  if (n) emit(`utt:${id}`, "utt");
  return n;
}

// A browser holds back a request it has no free connection for, without an error; this long
// without an answer means that is what happened.
const STUCK_MS = 10000;

const RETRY_MS = 3000;

/** The events stream, reopened after the browser gives up on it. */
function openStream(sink: Sink) {
  ticketed("/api/events").then(
    (url) => stream(sink, url),
    () => {
      sink.conn("reconnecting");
      setTimeout(() => openStream(sink), RETRY_MS);
    },
  );
}

function stream(sink: Sink, url: string) {
  const es = new EventSource(url);
  // A ticket works once: the browser reconnecting with the same address would be refused.
  const spent = url.includes("ticket=");
  let stuck = 0;
  const arm = () => {
    clearTimeout(stuck);
    stuck = window.setTimeout(() => {
      if (es.readyState === EventSource.CONNECTING) sink.conn("blocked");
    }, STUCK_MS);
  };
  arm();
  es.onopen = () => {
    clearTimeout(stuck);
    sink.conn("live");
    sink.opened();
  };
  es.onerror = () => {
    sink.conn("reconnecting");
    if (es.readyState === EventSource.CLOSED || spent) {
      // the browser gave up (the server answered with an error), or can't reconnect with a spent
      // ticket: try again ourselves, unless reading now needs a token
      clearTimeout(stuck);
      es.close();
      streamWantsToken().then((wants) => {
        if (!wants) setTimeout(() => openStream(sink), RETRY_MS);
      });
    } else arm();
  };
  for (const name of ["utterance", "status", "alert", "rds"])
    es.addEventListener(name, (e) => sink.event(name, (e as MessageEvent).data));
}

const LOCK = "wavescribe-events";

/** Locks exist only where the page is served securely (localhost counts); elsewhere, every tab
 * keeps its own stream. */
function browserEnv(): Env {
  const locks = navigator.locks;
  let bc: BroadcastChannel | null = null;
  try {
    bc = new BroadcastChannel(LOCK);
  } catch {
    bc = null;
  }
  const holdForGood = () => new Promise<void>(() => {});
  return {
    acquire: locks
      ? (lead, follow) => {
          locks.request(LOCK, { ifAvailable: true }, (lock) => {
            if (lock) {
              lead();
              return holdForGood();
            }
            follow();
            locks.request(LOCK, () => {
              lead();
              return holdForGood();
            });
            return undefined;
          });
        }
      : null,
    channel: bc && {
      post: (m) => bc.postMessage(m),
      listen: (f) => {
        bc.onmessage = (e) => f(e.data);
      },
    },
    open: openStream,
  };
}

// What the header shows: the stream's state, unless this tab's own requests are held back.
let streamConn: Conn = "connecting";
let heldBack = false;
function showConn() {
  const c = heldBack ? "blocked" : streamConn;
  if (c !== S.conn) {
    S.conn = c;
    emit("conn");
  }
}

let shared: Shared | null = null;

/** The lines around one stored segment, for showing a line that is no longer loaded; null where
 * that line isn't among them (no longer kept, or not given to this reader) or none can be read. */
export async function linesAround(
  id: string,
  seg: number,
  limit = 60,
): Promise<Utterance[] | null> {
  const list = await windowOf(id, { around_id: seg }, limit).catch(() => null);
  return list?.some((u) => u.id === seg) ? list : null;
}

/** One station's lines about a moment (seconds since 1970), oldest first: Read → Earlier. */
export const linesAt = (id: string, at: number, limit: number): Promise<Utterance[]> =>
  windowOf(id, { at }, limit);

/** One live event, from this tab's stream or passed on by the tab that holds it. */
export function takeEvent(name: string, data: string) {
  let parsed;
  try {
    parsed = JSON.parse(data);
  } catch {
    return; // a malformed event: skip it, keep the stream
  }
  if (name === "utterance") upsert(parsed);
  else if (name === "status") applyStatus(parsed);
  else if (name === "alert") upsertAlert(parsed);
  else if (name === "rds") applyRds(parsed);
}

export function connect() {
  onWanted(() => emit("auth"));
  const reload = () =>
    loadState().catch((e) => {
      if (!wanted()) setNotice(`Couldn't load the stations: ${e.message}`);
    });
  shared = share(browserEnv(), {
    event: takeEvent,
    conn(c) {
      streamConn = c;
      showConn();
    },
    opened: reload,
    stations: reload,
  });
  addEventListener("pagehide", () => shared?.leave());
  setTimeout(() => {
    if (!S.loaded && !wanted() && streamConn !== "reconnecting") {
      heldBack = true;
      showConn();
    }
  }, STUCK_MS);
}

/** Starts a station in its own mode: one started only to play is written down from now on. */
export async function startStation(id: string) {
  if (await pressStart(id)) await stationsChanged().catch(() => {});
}

/** Whether all listening is paused on this Wavescribe. */
export const paused = () => !!S.status?.paused;

/** Pauses all listening on this machine, or resumes it (POST /api/v1/pause, /resume). The
 * status that follows says so too; this shows it at once. */
export async function setPaused(on: boolean) {
  const asked = () => (on ? v1("POST", "/api/v1/pause") : v1("POST", "/api/v1/resume"));
  if (!(await done(asked)) || !S.status) return;
  S.status = {
    ...S.status,
    paused: on,
    paused_since: on ? (S.status.paused_since ?? Date.now() / 1000) : null,
  };
  if (on) S.live = {};
  else if (S.notice === STARTS_ON_RESUME) setNotice("");
  emit("status");
}

/** "Switch it on", where Start was refused because the station is switched off on the page: on,
 * then started, as Start was pressed for. */
export async function switchOnAndStart(id: string) {
  setNotice("");
  const on = () =>
    v1("POST", "/api/v1/stations/{id}", { params: { id }, body: { disabled: false } });
  if (await done(on)) await startStation(id);
}

/** Start, pressed in a station list on a station its receiver doesn't hear where it is tuned:
 * the move that brings it back (MoveThere, in its column, which the caller opens) is pressed
 * there, where the server's question fits when the move leaves other stations out. */
export function startThere(id: string) {
  S.startThere = id;
  emit("startThere");
}

/** After this tab changed the stations: reloads them here and in the other tabs. */
export function stationsChanged() {
  shared?.changed();
  return loadState();
}
