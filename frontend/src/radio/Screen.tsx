// The Radio screen (#/radio): on a wide enough window of the Wavescribe machine, the dial with
// one lane per receiver, the detector's marks on the lanes and the ruler, and the panel beside it;
// elsewhere, the simple list. `canControl` is the page state's: whether this page may change
// anything (only on the Wavescribe machine).
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../lib/http";
import { Icon } from "../components/Icon";
import { Lamp, toast } from "../components/ui";
import { useMenu } from "../lib/menu";
import { bandLabel } from "../manage/bands";
import { bandAt, bandOfWindow, hears, onDial, onRaster } from "../manage/dial";
import { usePoll } from "../lib/poll";
import { parse, useHash } from "../lib/router";
import { whenLabel } from "../lib/time";
import { waitsForTerms } from "../lib/waitsForTerms";
import { asideBar, asideWillStop, asideWorkingBar } from "./aside";
import {
  dismissMark,
  type FallState,
  loanCalls,
  lookCalls,
  type KeptStation,
  keptStations,
  marksSource,
  moveReceiver,
  radioView,
  type RadioReceiver,
  type RadioView,
  type Retention,
  retention,
  setAside,
  undoMove,
} from "./data";
import { Guard } from "./Guard";
import { KEPT_MOVE_TOPIC, takeKeptMove } from "./keptMove";
import { on } from "../lib/store";
import { earLabel, hearRule, sameMhz } from "./ear";
import { barSay } from "../components/barSaid";
import { kindName, kindWarning } from "../lib/kinds";
import { S } from "../lib/live";
import { clickSays, closeHearPanel, type HearDeps, hearByRules, openHearPanel } from "./hearAsk";
import { lookingOf as loanLooking, lookLine, wouldStopOf } from "./loan";
import type { LaneLent } from "./Lane";
import { countsWords, type LaneNews, laneNews, lookCounts, NEWS_HOLD_MS, newsAfter } from "./news";
import { findSoundOn, playFind, setFindSound } from "./findSound";
import { marginAt, pointTip, weakWords } from "./pointWords";
import { atCentres, nowCentre, spanAt, widthOf } from "./travel";
import { focusHear, useArrival, useEar } from "./Hear";
import {
  OWN_MOVE_MS,
  useClock,
  useCoverReturns,
  useHearsNothing,
  useTroubles,
  useWide,
} from "./hooks";
import { SimpleList } from "./List";
import { Dial, type Phase, type Sel } from "./Map";
import {
  finds,
  lookingOf,
  type MarkLook,
  markLook,
  markMode,
  newsOf,
  nextSignal,
  sameMarks,
  sameSignal,
  seenOnly,
  unhidden,
} from "./marks";
import { type LaneName, laneNames } from "./laneNames";
import { keptNothing, UNLISTED } from "./offers";
import { useStepKeys } from "./HearDetails";
import { stepReach } from "./tune";
import {
  type Bar,
  type BarAct,
  type BarOpts,
  barText,
  type LineAt,
  lineGone,
  type MoveResult,
  movedBar,
  refusedBar,
  runsNow,
  waitsNow,
} from "./moved";
import { rulerEnds } from "./scale";
import { GoTo } from "./GoToField";
import { hasEdges, isLooking, LOOK_HASH, lookCounted, sweepOf, walkingAt } from "./look";
import { bandOfGroup, LookChooser, LookHead, stopAll, useLook } from "./LookAround";
import { PLAN_HASH } from "./plan";
import { PlanSheet } from "./PlanSheet";
import { BandCard } from "./BandGuide";
import { NoneState } from "./NoReceiver";
import { noneOf } from "./none";
import { CAUGHT_HASH, EVENTS_HASH, RADIO_HASH } from "./caught";
import { noteOf } from "./aboutNote";
import { AskedNote } from "./FirstNotes";
import { rangeFor } from "./links";
import { CtxHost } from "./CtxMenu";

/** The moment a #/radio/at address names (a link from a line in Read), if any. */
const atMoment = (hash: string) => {
  const r = parse(hash);
  return r.kind === "radio" ? (r.at?.t ?? null) : null;
};
import { Panel, usePanelTab } from "./Panel";
import { useCaught } from "./CaughtList";
import { useFound } from "./FoundList";
import { EventCard, EventsBar, MapSwitch, TimeMap, useEvents } from "./Events";
import { type Cluster, type MapMode, mapEmptyWords } from "./eventMap";
import { useWatches, watchingOf } from "./BandActs";
import { type AntennaLine, antennaLine, antennaName, type Light, lightOf } from "./reach";
import { earRides } from "./scan";
import { useScanLane, useSweeps } from "./sweep";
import { RxMenu, type RxActsOpts } from "./RxMenu";
import { AddReceiver } from "./AddReceiver";
import { SetupLink, setupWhy } from "./SetupLink";
import { showReceiver } from "./setup/at";
import { focusSoon } from "./hooks";
import { setupOf, useCatalogue } from "./setup/api";
import { litStyle, rowOf } from "./setup/light";
import { SETUP_HASH } from "./none";
import { seenTrouble } from "./trouble";
import "./radio.css";
import {
  bandCounts,
  coveringSentence,
  fmtMhz,
  HEARS_NOTHING_WORD,
  hearsNothingSentence,
  heardName,
  type Job,
  jobsOf,
  pinsOf,
  rxColours,
  rxName,
  shownLive,
} from "./words";
import { AchievementNote, AchievementsEntry, useAchievementNote } from "./AchievementNote";

/** Narrower than this, the map doesn't fit: the screen is the simple list. */
export const MIN_WIDTH = 1100;

const NO_RX: RadioReceiver[] = [];

export default function RadioScreen({ canControl }: { canControl: boolean }) {
  const wide = useWide(MIN_WIDTH);
  if (!canControl) return <SimpleList remote />;
  if (!wide) return <SimpleList remote={false} />;
  return <RadioMap />;
}

interface Move {
  c: number;
  phase: Exclude<Phase, "still">;
}

/** How long the keys rest before a receiver is sent where they took it. */
const KEYS_REST_MS = 600;
/** How long a moved receiver may stay silent before its lane stops saying "settling…". */
const SETTLE_MAX_MS = 6000;
/** How often the marks are asked for: as the server's detector looks, and slowly while the server
 * has none to give. */
const MARKS_MS = 1000,
  NO_MARKS_MS = 15000;

function RadioMap() {
  // each view with when it was asked for: a move's line is checked only against views asked after it
  const asked = useRef(new WeakMap<RadioView, number>());
  const radio = usePoll(async () => {
    const t = Date.now(),
      view = await radioView();
    asked.current.set(view, t);
    return view;
  }, 2000);
  // and the kept stations, with when they were asked for: a move's line says what still holds of
  // them only from a view asked after it
  const stationsAsked = useRef(new WeakMap<KeptStation[], number>());
  const stations = usePoll(async () => {
    const t = Date.now(),
      list = await keptStations();
    stationsAsked.current.set(list, t);
    return list;
  }, 4000);
  const [ret, setRet] = useState<Retention | null>(null);
  useEffect(() => {
    retention().then(setRet);
  }, []);
  const [sel, setSel] = useState<Sel>(null);
  const [moves, setMoves] = useState<Record<string, Move>>({});
  // the line after the last move: what it changed, or why it didn't happen; `n` counts them, so
  // each is told to a screen reader once
  // `r` and `opts`: a move's answer, from which the line is said again as the stations change
  const [guard, setGuard] = useState<{
    bar: Bar;
    rx: string;
    n: number;
    line: LineAt;
    r?: MoveResult;
    opts?: BarOpts;
  } | null>(null);
  const said = useRef(0);
  const guardEl = useRef<HTMLDivElement>(null);
  const [acting, setActing] = useState(false);
  const refocus = useRef(false);
  const ear = useEar();
  // what a receiver can do: one menu, from the button after its chip, or a secondary click or
  // Shift+F10 on the chip or its lane's name
  const rxMenu = useMenu("rd-rxmenu");
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  useEffect(() => () => Object.values(timers.current).forEach(clearTimeout), []);

  // the marks over the whole dial: asked once a second while there are any to give
  const ends = useRef<readonly [number, number]>([24, 1766]);
  const marked = usePoll(
    () => marksSource(ends.current[0], ends.current[1]),
    (m) => (!m || m.available ? MARKS_MS : NO_MARKS_MS),
    { same: sameMarks },
  );
  const [forgot, setForgot] = useState<ReadonlySet<number>>(() => new Set());
  // a click to hear while its receiver moves or settles is taken once it rests; "Listen when it's
  // done" once its receiver is done looking around or scanning (hearAt, below)
  const queued = useRef<{ rx: string; go: () => void } | null>(null);
  const waiting = useRef<{ rx: string; done: () => void }[]>([]);
  const phasesNow = useRef<Record<string, Phase>>({});
  const moving = useRef(new Set<string>());
  useEffect(() => {
    const q = queued.current;
    if (q && phasesNow.current[q.rx] !== "drag" && !moving.current.has(q.rx)) {
      queued.current = null;
      q.go();
    }
    const busyNow = (id: string) =>
      !!v?.receivers.find(
        (x) => x.id === id && (x.looking || x.scanning || x.busy_code === "scan"),
      );
    const ready = waiting.current.filter((w) => !busyNow(w.rx));
    if (!ready.length) return;
    waiting.current = waiting.current.filter((w) => !ready.includes(w));
    ready.forEach((w) => w.done());
  });
  // New lasts a minute from when a mark was first seen: the clock is read often enough to end it
  // near then
  const now = useClock(5000);

  const v = radio.data;
  const bands = useMemo(() => v?.bands ?? [], [v]);
  const shown = useMemo(() => onDial(bands), [bands]);
  const policies = v?.policies ?? {};
  const kept = useMemo(() => stations.data ?? [], [stations.data]);
  // What the map's left side shows: the receivers' lanes (Signal), or what happened (Events, the
  // map side of Caught: it opens Caught beside it, and shares its range, filters and choice).
  // Events has its own address, #/radio/events, so a link can come back to it.
  const [mode, setMode] = useState<MapMode>(() =>
    location.hash === EVENTS_HASH ? "events" : "signal",
  );
  // a moment a link from Read asked to see (#/radio/at/<mhz>/<kind>/<time>): marked on Events
  const [moment, setMoment] = useState<number | null>(null);
  const tabs = usePanelTab();
  const caught = useCaught(tabs.tab === "caught" || mode === "events");
  // Found, beside it, asked for often while its tab is open
  const found = useFound(tabs.tab === "found");
  const evd = useEvents({
    on: mode === "events",
    caught,
    kept,
    receivers: v?.receivers ?? NO_RX,
    bands,
    now,
  });
  const watches = useWatches(v?.receivers ?? NO_RX);
  // the antenna catalogue, fetched once per version, for its line on how sure the reach light is
  const cat = useCatalogue(v?.antenna_catalogue);
  // one choice at a time: something chosen on the dial lets a dot or a catch go
  useEffect(() => {
    if (sel) evd.setSel(null);
  }, [sel]);
  const live = (mhz: number) => shownLive(bandAt(bands, mhz)?.privacy ?? UNLISTED, policies);
  // what keeps a receiver from sending, as the radio view says; its lane asks for nothing
  // meanwhile, and a screen reader is told once as it starts and once as it ends
  const trouble = useTroubles(v?.receivers);
  // a working receiver that hears nothing in FM says so, quietly, and is told once as it starts
  const deaf = useHearsNothing(v?.receivers, trouble.troubles);
  // a receiver sent to cover going back by itself is told once; one the person just moved isn't
  const ownMoves = useRef<Record<string, number>>({});
  const back = useCoverReturns(
    v?.receivers,
    (id) => Date.now() - (ownMoves.current[id] ?? 0) < OWN_MOVE_MS,
  );
  // the receiver the ear rides says so, instead of "free"
  const jobs: Record<string, Job> = jobsOf(
    v?.receivers ?? [],
    kept,
    (id) => trouble.troubles[id] ?? null,
    (s) => live(s.mhz),
    earRides(ear.m.ear, v?.bands ?? []),
  );
  const keptMhz: Record<string, number> = {};
  for (const rx of v?.receivers ?? []) for (const s of rx.stations) keptMhz[s.id] = s.mhz;
  for (const k of kept)
    if (keptMhz[k.id] == null && (k.fm_mhz?.[0] ?? k.mhz?.[0]) != null)
      keptMhz[k.id] = (k.fm_mhz?.[0] ?? k.mhz?.[0])!;
  if (v) ends.current = rulerEnds(v.receivers.map((rx) => rx.tunes_mhz));
  const { marks, hidden } = useMemo(
    () => unhidden(marked.data?.marks ?? [], forgot),
    [marked.data, forgot],
  );
  useEffect(() => {
    if (hidden.size !== forgot.size) setForgot(hidden);
  }, [hidden, forgot]);
  const looks = useMemo(() => {
    const out: Record<number, MarkLook> = {};
    for (const m of marks) {
      const covered =
        m.held_by.length > 0 ||
        (v?.receivers ?? []).some((rx) => m.mhz > rx.span_mhz[0] && m.mhz < rx.span_mhz[1]);
      out[m.id] = markLook(m, now, whenLabel, {
        covered,
        memoryOnly: keptNothing(policies, m.privacy),
        quiet: seenOnly(m.privacy, policies),
      });
    }
    return out;
  }, [marks, now, v, policies]);
  // Look around: offered where the server can look around (it names the groups); asked quickly
  // while one runs or holds a receiver. #/radio/look is where to look.
  const hash = useHash();
  useEffect(() => {
    if (hash === EVENTS_HASH) setMode("events");
    // a frequency with its moment opens Events (on arrival, below); one without it, Signal
    else if (
      hash === RADIO_HASH ||
      hash === CAUGHT_HASH ||
      (hash.startsWith("#/radio/at/") && !atMoment(hash))
    )
      setMode("signal");
  }, [hash]);
  const offered = !!v?.groups?.length;
  const lk = useLook(offered, !!v?.receivers.some((rx) => rx.looking));
  // an achievement the moment it is reached: a calm note above the map
  const ach = useAchievementNote(!!v);
  const look = lk.look;
  // while it runs, each receiver it holds is drawn on the stretch it sweeps, its lane showing that;
  // a receiver's own scan is drawn the same way in its lane
  const scanned = useScanLane(v?.scan, v?.receivers.map((rx) => rx.id) ?? [], fmtMhz, policies);
  const looked = useSweeps(look, fmtMhz, policies),
    sweeps = { ...scanned, ...looked };
  // and each receiver it walks goes window by window, its own picture live
  const walks = walkingAt(look);
  // and its line counts what its sweeps found so far, from the marks' news
  const lookNow =
    look && isLooking(look) && marked.data?.newsKnown
      ? countsWords(
          lookCounts(
            marked.data.news,
            look.started,
            look.runs
              .filter(hasEdges)
              .map((r) => ({ lo_hz: r.lo_mhz * 1e6, hi_hz: r.hi_mhz * 1e6 })),
          ),
        )
      : "";
  // while it runs, what it found so far counts in its bands before its stretch is marked
  const heardNow = v?.heard ?? [];
  const lookExtra = isLooking(look)
    ? lookCounted(look).filter((s) => !heardNow.some((h) => Math.abs(h.mhz - s.mhz) < 0.006))
    : [];
  const counts = bandCounts(finds([...heardNow, ...lookExtra], marks));
  // a new mark is told to a screen reader once, if its kind of radio may be followed (a server
  // without the marks' news; one with it says each find below)
  const told = useRef(new Set<number>());
  const [news, setNews] = useState("");
  useEffect(() => {
    if (!bands.length || marked.data?.newsKnown) return; // said once the bands are known, with the band's name
    const said: string[] = [];
    for (const m of marks) {
      if (told.current.has(m.id) || !looks[m.id]?.isNew) continue;
      told.current.add(m.id);
      const b = m.band ? bands.find((x) => x.id === m.band) : null;
      const line = newsOf(m, looks[m.id], b ? bandLabel(b) : null, (f) => fmtMhz(f, b?.mode));
      if (line) said.push(line);
    }
    if (said.length) setNews(said.join(". "));
  }, [marks, looks, bands]);
  // what each sweep or look found: one line under its receiver's lane for a few seconds, told to a
  // screen reader as well, with a soft sound while the screen is in front (findSound.ts); what came
  // before the screen opened isn't news
  const newsSince = useRef<number | null>(null);
  const [laneSaid, setLaneSaid] = useState<Record<string, LaneNews & { n: number }>>({});
  const [findSnd, setFindSnd] = useState(findSoundOn);
  const saidN = useRef(0);
  useEffect(() => {
    const d = marked.data;
    if (!d?.available || !d.newsKnown) return;
    const last = d.news.length ? d.news[d.news.length - 1].t : 0;
    if (newsSince.current == null) return void (newsSince.current = last);
    const fresh = newsAfter(d.news, newsSince.current);
    newsSince.current = Math.max(newsSince.current, last);
    const byId = new Map(d.marks.map((m) => [m.id, m]));
    const lines = fresh
      .map((n) =>
        laneNews(
          n,
          (id) => byId.get(id),
          (f) => fmtMhz(f, bandAt(bands, f)?.mode),
          d.ghostLooks,
          (m) => seenOnly(m.privacy, policies),
        ),
      )
      .filter((l): l is LaneNews => !!l);
    if (!lines.length) return;
    setLaneSaid((s) => {
      const o = { ...s };
      for (const l of lines) o[l.receiver] = { ...l, n: ++saidN.current };
      return o;
    });
    setNews(lines.map((l) => `Receiver ${rxName(l.receiver)}: ${l.text}`).join(". "));
    // the most telling one sounds, once
    const top = (["new", "back", "gone", "still"] as const).find((k) =>
      lines.some((l) => l.kind === k),
    );
    if (top) playFind(top);
  }, [marked.data, bands, policies]);
  // each line goes once it has been there a few seconds
  useEffect(() => {
    const ns = Object.values(laneSaid);
    if (!ns.length) return;
    const newest = Math.max(...ns.map((l) => l.n));
    const tm = setTimeout(
      () =>
        setLaneSaid((s) => Object.fromEntries(Object.entries(s).filter(([, l]) => l.n > newest))),
      NEWS_HOLD_MS,
    );
    return () => clearTimeout(tm);
  }, [laneSaid]);
  const keptBand: Record<string, number> = {};
  for (const k of kept) {
    const b = keptMhz[k.id] != null ? bandAt(shown, keptMhz[k.id]) : null;
    if (b) keptBand[b.id] = (keptBand[b.id] || 0) + 1;
  }

  const clear = (id: string) => {
    clearTimeout(timers.current[id]);
    delete timers.current[id];
    setMoves((m) => {
      if (!(id in m)) return m;
      const n = { ...m };
      delete n[id];
      return n;
    });
  };
  // a kept station's name, and the receiver it waits for (as the stations view says, else the
  // one the moved receiver covered for)
  const nameOf = (sid: string) => kept.find((x) => x.id === sid)?.name ?? null;
  const waitsFor = (sid: string, coveredFor: string | null) => {
    const on = kept.find((x) => x.id === sid)?.waiting_on?.trim();
    return on && on !== "any" ? on : coveredFor;
  };
  // A move's line as it holds now: of the stations it left waiting, those that still wait (each
  // one's waiting_on in a stations view asked after the line), and of those it stopped, those not
  // running again on any receiver; told to a screen reader once, as it first was (below), and not
  // again as a sentence goes.
  const shownBar = (g: NonNullable<typeof guard>): Bar => {
    const list = stations.data;
    if (!g.r || !list || (stationsAsked.current.get(list) ?? 0) < g.line.shown) return g.bar;
    const k = (sid: string) => list.find((x) => x.id === sid);
    return movedBar(g.r, {
      ...g.opts,
      stillWaits: (sid) => waitsNow(k(sid)),
      runsAgain: (sid) => runsNow(k(sid)),
    });
  };
  // whether a kept station is only shown live (its kind's words aren't kept), never written
  const liveOf = (sid: string) => {
    const k = kept.find((x) => x.id === sid);
    return k ? shownLive(k.privacy, policies) : false;
  };
  // whether receiver `id` writes anything after a move: what it ran before, less what the move
  // stopped or handed to another, with what it started or was handed
  const writesAfter = (id: string, r: MoveResult) => {
    const on = new Set(
      v?.receivers
        .find((x) => x.id === id)
        ?.stations.filter((x) => x.running)
        .map((x) => x.id),
    );
    for (const x of r.stopped) on.delete(x.id);
    for (const x of r.handed)
      if (x.to === id) on.add(x.id);
      else on.delete(x.id);
    for (const x of r.started) on.add(x.id);
    for (const x of r.failed) on.delete(x.id);
    return on.size > 0;
  };
  const showBar = (
    bar: Bar | null,
    rx: string,
    at: number | null,
    r?: MoveResult,
    opts?: BarOpts,
  ) =>
    setGuard(bar && { bar, rx, n: ++said.current, line: { rx, at, shown: Date.now() }, r, opts });
  // an Add that kept a lent receiver where it was lent: the line says what that stopped, with Undo,
  // as for any move
  const keptMoveNow = useRef<() => void>(() => {});
  keptMoveNow.current = () => {
    const r = takeKeptMove();
    if (!r) return;
    const opts: BarOpts = { live: liveOf, name: nameOf, waitsFor: (sid) => waitsFor(sid, null) };
    showBar(movedBar(r, opts), r.receiver.id, r.receiver.center_mhz, r, opts);
    void Promise.all([radio.reload(), stations.reload()]);
  };
  useEffect(() => on(KEPT_MOVE_TOPIC, () => keptMoveNow.current()), []);
  // the server moved the line's receiver since (sent it to cover, or back): the line goes, with its
  // Undo and offers, silently (the lane shows where it is); not while a move of the page's runs
  useEffect(() => {
    if (!guard || !v || acting) return;
    if (lineGone(guard.line, v.receivers, asked.current.get(v) ?? 0)) closeBar(); // the keys, if it had them, to the receiver's mark
  }, [v, guard, acting]);
  // A receiver goes to `c` by `call` (a move, Undo, or a move anyway), and the bar says what that
  // changed; the answer is whether it moved. Keyboard travel, dragging, the bar's own buttons and
  // Hear's "Move <it> there" all come here.
  const go = async (
    id: string,
    c: number,
    call: () => Promise<MoveResult>,
    undid = false,
  ): Promise<boolean> => {
    clearTimeout(timers.current[id]);
    ownMoves.current[id] = Date.now();
    setMoves((m) => ({ ...m, [id]: { c, phase: "settle" } }));
    refocus.current = !!guardEl.current?.contains(document.activeElement);
    setActing(true);
    // what it covered for before the move: the receiver the stations it leaves waiting wait for
    const coveredFor = v?.receivers.find((x) => x.id === id)?.covering?.for ?? null;
    moving.current.add(id);
    try {
      const r = await call();
      moving.current.delete(id);
      setActing(false);
      const opts: BarOpts = {
        live: liveOf,
        undid,
        name: nameOf,
        waitsFor: (sid) => waitsFor(sid, coveredFor),
      };
      // a look's lane says it, with what it paused; a move of its own says what it changed here
      if (!r.look || r.failed.length)
        showBar(movedBar(r, opts), id, r.receiver.center_mhz, r, opts);
      else setGuard(null);
      await Promise.all([radio.reload(), stations.reload()]);
      // a receiver left with nothing to write sends nothing to settle on; any other, its first
      // row from there
      if (!r.receiver.moved || !writesAfter(id, r)) clear(id);
      else timers.current[id] = setTimeout(() => clear(id), SETTLE_MAX_MS);
      return r.receiver.moved;
    } catch (e) {
      moving.current.delete(id);
      clear(id);
      setActing(false);
      // waiting for the terms of use: their own panel asks, the receiver stays where it was
      if (waitsForTerms(e)) return false;
      // a look that would stop something, or whose receiver a look around holds: the one panel
      // asks once, as for hearing (no tick)
      const ws = e instanceof ApiError ? wouldStopOf(e.code ?? null, e.data) : null;
      const lk =
        e instanceof ApiError
          ? loanLooking(e.code ?? null, { receiver: id, ...e.data }, e.message)
          : null;
      if (ws || lk) {
        openHearPanel({
          f: fmtMhz(c, bandAt(bands, c)?.mode),
          name: null,
          tick: null,
          wouldStop: ws,
          looking: lk ? { ...lk, what: "looking around" } : null,
          verb: "look",
          go: (o) => {
            closeHearPanel();
            if (o.always) loanCalls.remember("always").catch(() => {});
            const again = () =>
              go(id, c, () =>
                moveReceiver(id, c, false, { take: !!ws || o.take, stopLook: o.stopLook }),
              );
            if (o.whenDone)
              void new Promise<void>((done) => {
                waiting.current.push({ rx: id, done });
              }).then(again);
            else void again();
          },
        });
        return false;
      }
      if (e instanceof ApiError)
        showBar(
          refusedBar(
            id,
            c,
            { status: e.status, code: e.code ?? null, message: e.message, data: e.data },
            { live: liveOf },
          ),
          id,
          v?.receivers.find((x) => x.id === id)?.center_mhz ?? null,
        );
      else toast((e as Error).message, true);
      return false;
    } finally {
      setActing(false);
    }
  };
  const send = async (id: string, c: number, force = false): Promise<boolean> => {
    const rx = v?.receivers.find((x) => x.id === id);
    if (!rx) return (clear(id), false);
    if (Math.abs(c - rx.center_mhz) < 0.0005 && !force) return (clear(id), true);
    // the next move: the line about the last one goes
    if (!guardEl.current?.contains(document.activeElement)) setGuard(null);
    // a move by the handle, its keys or the scale is a look: lent there until sent back (loan.ts)
    return go(id, c, () => moveReceiver(id, c, force, { take: false }));
  };
  // Leaving the bar (Leave it, or its ×) gives the keys back to the receiver's mark on the scale.
  const closeBar = () => {
    const had = guardEl.current?.contains(document.activeElement),
      rx = guard?.rx;
    setGuard(null);
    if (had && rx)
      document.querySelector<HTMLElement>(`.rd-brk[data-rx="${CSS.escape(rx)}"]`)?.focus();
  };
  // Setting a receiver aside for another program, or using it again: the line beside the
  // receivers says it is under way (the server lets go of the dongle first: some seconds), then
  // what it stopped there; its chip and lane say it meanwhile.
  const asideGo = async (id: string, on: boolean) => {
    refocus.current = !!guardEl.current?.contains(document.activeElement);
    setActing(true);
    showBar(asideWorkingBar(id, on), id, null);
    try {
      const r = await setAside(id, on);
      setActing(false);
      showBar(asideBar(id, on, r.stopped), id, null);
      await Promise.all([radio.reload(), stations.reload()]);
    } catch (e) {
      setActing(false);
      if (waitsForTerms(e)) return closeBar();
      showBar(
        {
          tone: "trouble",
          lead: (e as Error).message || "That didn't work.",
          rest: [],
          acts: [],
          label: `Receiver ${rxName(id)}`,
        },
        id,
        null,
      );
    }
  };
  // what setting it aside would stop, said before the person confirms
  const asideStops = (id: string) => {
    const rx = v?.receivers.find((x) => x.id === id),
      e = ear.m.ear;
    return rx && jobs[id]
      ? asideWillStop(rx, jobs[id], kept, !!e && !e.stopped && e.receiver === id)
      : [];
  };
  const act = (a: BarAct) => {
    if (a.kind === "leave") return closeBar();
    if (a.kind === "back") return asideGo(a.rx, false);
    if (a.kind === "undo") return go(a.rx, a.mhz, () => undoMove(a.rx), true);
    return send(a.rx, a.mhz, a.kind === "force");
  };
  // a new line, after one of its own buttons: the keys stay on the line
  useEffect(() => {
    if (!guard || !refocus.current) return;
    refocus.current = false;
    const el = guardEl.current;
    (el?.querySelector<HTMLElement>("button:not(:disabled)") ?? el)?.focus();
  }, [guard]);
  const onTravel = (id: string, c: number, how: "no" | "now" | "soon") => {
    setMoves((m) => ({ ...m, [id]: { c, phase: "drag" } }));
    clearTimeout(timers.current[id]);
    if (how === "now") send(id, c);
    else if (how === "soon") timers.current[id] = setTimeout(() => send(id, c), KEYS_REST_MS);
  };
  // The first row from where the receiver went ends its settling.
  const onRows = (id: string, centre: number) => {
    setMoves((m) => {
      const mv = m[id];
      if (!mv || mv.phase !== "settle" || Math.abs(mv.c - centre) > 0.002) return m;
      clearTimeout(timers.current[id]);
      const n = { ...m };
      delete n[id];
      return n;
    });
  };
  // #/radio/at/<mhz>[/<kind>]: that frequency selected (with the kind the address names) and the
  // focus on its Hear it; nothing starts and no receiver moves. The address stays while it is
  // selected, and gives way to #/radio once something else is, so the same link works again.
  // (the focus once the panel shows it, not the one shown before)
  const focusNext = useRef(false);
  const at = useArrival(hash, !!v, (a) => {
    focusNext.current = true;
    setSel(a.mode ? { t: "freq", mhz: a.mhz, mode: a.mode } : { t: "freq", mhz: a.mhz });
    // from a line in Read: Events around its moment, marked, where Events reaches back that far
    const h = a.t ? rangeFor(a.t, Date.now() / 1000) : null;
    if (h) {
      setMode("events");
      caught.setHours(h);
      setMoment(a.t!);
    } else setMoment(null);
  });
  useEffect(() => {
    at.leave(
      !!sel && (sel.t === "freq" || sel.t === "mark") && sameMhz(sel.mhz, at.mhz() ?? NaN),
      mode === "events" ? EVENTS_HASH : RADIO_HASH,
    );
    if (!focusNext.current) return;
    focusNext.current = false;
    requestAnimationFrame(() => focusHear(".rd-panel", ".rd-panel .rd-bhead h2"));
  }, [sel]);
  // Selected follows what the listening bar tunes to (its steps, a frequency typed, the keys): where
  // it showed what played before, it shows what plays now; anything else chosen, or nothing, stays
  // (so starting to listen from a list never pulls the panel away from it)
  const earMhz = ear.m.ear && !ear.m.ear.stopped ? ear.m.ear.mhz : null;
  const earWas = useRef<number | null>(null);
  useEffect(() => {
    const was = earWas.current;
    earWas.current = earMhz;
    if (earMhz == null || (was != null && sameMhz(was, earMhz))) return;
    setSel((s) => {
      const at = s && (s.t === "freq" || s.t === "mark") ? s.mhz : null;
      if (at != null && sameMhz(at, earMhz)) return s;
      if (!s || !(at != null && was != null && sameMhz(at, was))) return s;
      const m = marks.find((x) => sameSignal(x, earMhz));
      return m ? { t: "mark", id: m.id, mhz: m.mhz } : { t: "freq", mhz: earMhz };
    });
  }, [earMhz]);
  // ← → on a frequency selected: the next one by the band's step, what plays there following it;
  // ⌥← ⌥→: the next signal that way in any receiver's window
  const stepper = useStepKeys({
    mhz: sel && (sel.t === "freq" || sel.t === "mark") ? sel.mhz : null,
    bands: shown,
    reach: stepReach(v?.receivers ?? [], ear.m.ear?.receiver),
    ear,
    select: (to) => {
      const m = marks.find((x) => sameSignal(x, to));
      setSel(m ? { t: "mark", id: m.id, mhz: m.mhz } : { t: "freq", mhz: to });
    },
    jump: (from, dir) => {
      const m = nextSignal(
        marks,
        from,
        dir,
        (v?.receivers ?? []).map((rx) => rx.span_mhz),
      );
      return m && { mhz: m.mhz, name: m.name, mode: markMode(m.kind) };
    },
  });

  if (!v) {
    return (
      <main className="rd rd-loading" id="main" tabIndex={-1}>
        <p>{radio.error ? `The radio can't be shown: ${radio.error}` : "Loading the radio…"}</p>
      </main>
    );
  }
  // no receiver to show (none set up, or every one unplugged): what a receiver is, over the dial
  // greyed; the radio view, asked every 2 s, says when one is plugged in
  const none = noneOf(v.receivers, (rx) => trouble.troubles[rx.id] ?? seenTrouble(rx));
  if (none) {
    const waiting = kept.filter((k) => !k.running && !k.disabled).map((k) => k.name);
    // a band chosen on the scale says what it is in place of what a receiver is; Escape, its ×
    // or choosing it again closes it, back to the band on the scale
    const chosen = sel?.t === "band" ? (onDial(bands).find((b) => b.id === sel.id) ?? null) : null;
    const close = () => {
      const at = chosen && document.querySelector<HTMLElement>('.rd-blab[aria-pressed="true"]');
      setSel(null);
      at?.focus();
    };
    return (
      <main
        className="rd rd-none-screen"
        id="main"
        tabIndex={-1}
        onKeyDown={(e) => {
          if (e.key === "Escape" && chosen) {
            e.stopPropagation();
            close();
          }
        }}
      >
        <div className="rd-rxbar" role="group" aria-label="Receivers">
          <SetupLink why={setupWhy(v, (rx) => trouble.troubles[rx.id] ?? seenTrouble(rx))} />
        </div>
        <div className="rd-work rd-work-none">
          <Dial
            bands={bands}
            receivers={[]}
            colours={{}}
            centres={{}}
            phases={{}}
            jobs={{}}
            counts={{}}
            kept={{}}
            names={() => []}
            marks={[]}
            looks={{}}
            looking={{}}
            onForget={() => {}}
            sel={chosen ? { t: "band", id: chosen.id } : null}
            onSel={setSel}
            onTravel={() => {}}
            onCancel={() => {}}
            onRows={() => {}}
            quiet={() => null}
            hearsNothing={new Set()}
            tip={() => ""}
            onHear={() => {}}
            idle={
              <NoneState
                kind={none}
                rx={v.receivers.map((rx) => rxName(rx.id))}
                waiting={waiting}
                dongles={v.dongles}
                tools={v.tools?.rtl_sdr ?? true}
                inApp={!!v.tools?.mac_app}
                asked={<AskedNote screen="radio" />}
                usb={v.usb}
                look={radio.reload}
                head={
                  chosen ? (
                    <BandCard
                      key={chosen.id}
                      band={chosen}
                      policies={policies}
                      retention={ret}
                      onClose={close}
                    />
                  ) : undefined
                }
              />
            }
          />
        </div>
        {ear.watch}
        <p className="sr-only" aria-live="polite">
          {trouble.news && <span key={trouble.news.n}>{trouble.news.text}</span>}
        </p>
      </main>
    );
  }
  const centres: Record<string, number> = {},
    phases: Record<string, Phase> = {};
  // a receiver lent to what you hear is drawn where it is for now (the radio view keeps the centre
  // it goes back to apart); one nothing moves, where the radio view says it is now
  const lent = ear.m.ear && !ear.m.ear.stopped ? (ear.m.ear.loan ?? null) : null;
  // and one lent for a look says so under its lane, with its two ways out
  const lentLines: Record<string, LaneLent> = {};
  const endLook = (id: string, back: boolean) => () => {
    (back ? lookCalls.back(id) : lookCalls.keep(id)).then(
      (said) => {
        if (said) toast(said);
        return Promise.all([radio.reload(), stations.reload()]);
      },
      (e) => toast((e as Error).message, true),
    );
  };
  for (const rx of v.receivers) {
    if (rx.loan?.for === "look")
      lentLines[rx.id] = {
        words: lookLine(rx.loan),
        onKeep: endLook(rx.id, false),
        onBack: endLook(rx.id, true),
      };
    const lc = rx.loan?.center_mhz ?? (lent?.receiver === rx.id ? lent.center_mhz : null);
    centres[rx.id] = moves[rx.id]?.c ?? walks[rx.id]?.center_mhz ?? lc ?? nowCentre(rx);
    phases[rx.id] = moves[rx.id]?.phase ?? "still";
  }
  // and judged where it is drawn, never by its saved place: what covers a frequency to add, the
  // band on its chip, the band a watch is offered on
  const here = atCentres(v.receivers, centres);
  const selMhz = sel?.t === "freq" ? sel.mhz : null,
    selMark = sel?.t === "mark" ? sel.id : null;
  // a click inside a lane, or on a mark on the scale, hears that point, or the mark it is on; it is
  // shown on the right too. Whatever it needs first is asked once, in one panel (hearAsk.ts);
  // whatever keeps it from playing is said in the listening bar: no click is ever silent.
  const pointOf = (mhz: number, n: LaneName | null) => {
    const m = n?.mark ? (marks.find((x) => x.id === n.mark!.id) ?? null) : null,
      b = bandAt(shown, m?.mhz ?? mhz);
    // a point on the band's channels or raster; a name where it is
    return {
      m,
      b,
      cls: m?.privacy ?? b?.privacy ?? null,
      at: n ? n.mhz : onRaster(b, mhz),
      mode: b?.mode ?? null,
    };
  };
  const tipAt = (rx: string, mhz: number, n: LaneName | null) => {
    const { b, cls, at, mode } = pointOf(mhz, n),
      job = jobs[rx];
    const noise = hearRule(cls, policies).note;
    const off = job?.trouble || job?.aside ? `Receiver ${rxName(rx)} · ${job.words}` : null;
    // where the light rates its antenna weak for the band, in a few words; it can still be tried
    const sr = setup.receivers.find((x) => x.id === rx),
      ant = sr?.antenna ? setup.antennas.find((a) => a.id === sr.antenna) : null;
    const weak = weakWords(
      b && sr?.reach ? rowOf(sr.reach, b.id)?.level : null,
      ant ? antennaName(ant, setup.kinds) : null,
    );
    // inside the window where it isn't heard: its edge, or the spike at its centre
    const vr = v.receivers.find((x) => x.id === rx),
      sp = vr ? spanAt(centres[rx] ?? vr.center_mhz, vr.span_mhz) : null;
    const span: [number, number] | null = sp ? [sp[0], sp[1]] : null;
    const margin = span ? marginAt(span, at, hears(span, at, mode, b?.channel_khz)) : null;
    return pointTip({
      f: fmtMhz(at, mode),
      name: n ? n.label : null,
      kept: !!n?.kept,
      look: n?.mark?.look ?? null,
      found: !!n && !n.mark && !n.kept,
      noise: noise ? kindName(S.kindNames, cls ?? UNLISTED) : null,
      off,
      weak,
      margin,
    });
  };
  phasesNow.current = phases;
  const hearDeps: HearDeps = {
    hear: (req) => (earPlaying ? ear.retune(req) : ear.hear(req)),
    say: barSay,
    remember: (t) => {
      loanCalls.remember(t).catch(() => {});
    },
    whenDone: (rx) =>
      new Promise((done) => {
        waiting.current.push({ rx, done });
      }),
  };
  const earPlaying = !!ear.m.ear && !ear.m.ear.stopped && ear.m.sound;
  const hearAt = (rx: string, mhz: number, n: LaneName | null) => {
    const { m, at, mode, cls } = pointOf(mhz, n);
    setSel(m ? { t: "mark", id: m.id, mhz: m.mhz } : { t: "freq", mhz: at });
    const f = fmtMhz(at, mode),
      name = n && !n.mark && !/^\d/.test(n.label) ? n.label : m?.name || null;
    // while its receiver is dragged, or its move not yet answered, the click is taken once it is;
    // settling (the picture catching up) is no reason to wait
    if (phases[rx] === "drag" || moving.current.has(rx)) {
      queued.current = { rx, go: () => hearAt(rx, mhz, n) };
      return barSay(`${f} MHz plays once Receiver ${rxName(rx)} is there.`);
    }
    const said = clickSays({
      missing: ear.m.missing === true,
      paused: ear.paused,
      fact: hearRule(cls, policies).fact,
      f,
    });
    if (said) return barSay(said);
    barSay("");
    void hearByRules(
      hearDeps,
      { mhz: at, mode, acknowledge: false, label: earLabel(name, f), f, name, kind: cls },
      { warning: hearRule(cls, policies).warning ?? kindWarning(S.kindNames, cls ?? UNLISTED) },
    );
  };
  // the panel's Hear it (and its rows') by the same rules as a click: what the server asks first
  // (the kind's tick, what a receiver taken there stops meanwhile, the look holding it) is asked in
  // the one panel, never dropped
  const panelEar: typeof ear = {
    ...ear,
    hear: (req) => {
      const { cls } = pointOf(req.mhz, null),
        f = fmtMhz(req.mhz, req.mode),
        tail = ` · ${f} MHz`;
      const name = req.label.endsWith(tail) ? req.label.slice(0, -tail.length) : null;
      return hearByRules(
        hearDeps,
        { ...req, f, name, kind: cls },
        { warning: hearRule(cls, policies).warning ?? kindWarning(S.kindNames, cls ?? UNLISTED) },
      ).then(() => null);
    },
  };
  // the receiver whose window holds a frequency now, if one does
  const rxAt = (mhz: number) =>
    v.receivers.find((x) => {
      const c = centres[x.id],
        w = widthOf(x.span_mhz) / 2;
      return mhz > c - w && mhz < c + w;
    })?.id ?? "";
  // a mark on the scale: the receiver whose window holds it settles first, if one is moving
  const hearMark = (id: number) => {
    const m = marks.find((x) => x.id === id);
    if (!m) return;
    hearAt(rxAt(m.mhz), m.mhz, {
      key: `m-${m.id}`,
      mhz: m.mhz,
      label: m.name || "",
      kept: false,
      dim: false,
      sel: false,
      mark: { id: m.id, look: looks[m.id] },
    });
  };
  // a frequency typed at the head of the dial is shown as a click there would show it, and nothing
  // more: whatever its kind asks first is asked where it is shown
  // Where shall I look? (#/radio/look), in place of the dial, where the server can look around
  if (hash === LOOK_HASH && offered) {
    return (
      <main className="rd rd-lookpage" id="main" tabIndex={-1}>
        <LookChooser
          v={v}
          jobs={jobs}
          onStarted={() => Promise.all([lk.reload(), radio.reload()])}
        />
      </main>
    );
  }
  // What you can follow from here (#/radio/plan), likewise, from the finished look's line
  if (hash === PLAN_HASH && offered) {
    return (
      <main className="rd rd-lookpage" id="main" tabIndex={-1}>
        <PlanSheet
          groups={v.groups ?? []}
          ends={rulerEnds(v.receivers.map((rx) => rx.tunes_mhz))}
          colours={rxColours(v.receivers.map((rx) => rx.id))}
          stopped={look?.phase === "error" && look.error === "cancelled"}
          policies={policies}
          retention={ret}
          onChanged={() => Promise.all([radio.reload(), stations.reload(), lk.reload()])}
        />
      </main>
    );
  }
  // a group the look found in: its band in the panel, the band's heading focused
  const showBand = (id: string) => {
    setSel({ t: "band", id });
    requestAnimationFrame(() =>
      requestAnimationFrame(() =>
        document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
      ),
    );
  };
  const goTo = (mhz: number) => {
    setSel({ t: "freq", mhz });
    const b = bandAt(shown, mhz);
    return `${fmtMhz(mhz, b?.mode)} MHz${b ? `, ${bandLabel(b)}` : ""}: shown on the right.`;
  };
  const heard = v.heard.map((h) => ({
    mhz: h.mhz,
    band: h.band,
    privacy: h.privacy,
    name: heardName(h),
    ladder: h.ladder,
  }));
  const quiet = (rx: RadioReceiver, f: FallState) => {
    const job = jobs[rx.id],
      A = rxName(rx.id),
      idle = f.idle;
    // titles only: what each state means is the manual's
    // a receiver a look walks shows its own picture, as any free one
    if (job.words === "looking around")
      return f.looking === "walking" && !idle ? null : { title: "Looking around" };
    if (job.words === "scanning") return { title: "Scanning" };
    if (job.words === "tuned by hand") return { title: "Tuned by hand" };
    if (job.words === "testing its antenna") return { title: "Testing its antenna" };
    if (!idle) return null;
    if (f.paused) return { title: "Listening is paused" };
    // a server with a waterfall opens a free receiver while its lane is looked at
    if (job.free && f.ring) return { title: `Opening ${A}…` };
    if (job.free) return { title: `${A} is free` };
    return { title: "No picture yet" };
  };
  const fmtAt = (mhz: number, band: string | null) => {
    const b = band ? bands.find((x) => x.id === band) : bandAt(bands, mhz);
    return fmtMhz(mhz, b?.mode);
  };
  const names = (rx: RadioReceiver, lo: number, hi: number) =>
    laneNames(
      lo,
      hi,
      heard,
      rx.stations.map((s) => ({
        id: s.id,
        name: s.name,
        mhz: s.mhz,
        on: s.running && !s.out_of_reach,
      })),
      marks,
      looks,
      { mhz: selMhz, mark: selMark },
      fmtAt,
    );
  const colours = rxColours(v.receivers.map((rx) => rx.id));
  const looking: Record<string, "looking" | "paused" | null> = {};
  for (const rx of v.receivers)
    looking[rx.id] = lookingOf(rx.id, rx.session, marked.data?.looks ?? []);
  // forgetting a ghost hides it at once; the server is told, and keeps it hidden until it is on
  // the air again (a server without marks has nothing to tell)
  const forget = async (id: number) => {
    const m = marks.find((x) => x.id === id);
    setForgot((f) => new Set(f).add(id));
    if (sel?.t === "mark" && sel.id === id) {
      // back to its band's list, where it was chosen from
      const b = m && ((m.band && shown.find((x) => x.id === m.band)) || bandAt(shown, m.mhz));
      setSel(b ? { t: "band", id: b.id } : null);
      document.getElementById("rd-pane")?.focus();
    }
    try {
      await dismissMark(id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return;
      setForgot((f) => {
        const n = new Set(f);
        n.delete(id);
        return n;
      });
      if (!waitsForTerms(e)) toast((e as Error).message, true);
    }
  };

  // whose reach is lit beside the scale: the receiver chosen, else the first with an antenna, with
  // those on its antenna; the line above names the antennas, with the catalogue's note on how sure
  const setup = setupOf({
    receivers: v.receivers.map((rx) => ({ ...rx, serial: rx.serial ?? "" })),
    antenna_kinds: v.antenna_kinds,
    antennas: v.antennas,
  });
  const focusRx = sel?.t === "rx" ? sel.id : null;
  // what a receiver can do: one list, in its menu and in Selected when it is chosen (RxMenu.tsx)
  const rxActs: RxActsOpts = {
    receivers: here,
    jobs,
    bands: shown,
    groups: v.groups,
    lookAround: v.look_around,
    scan: v.scan,
    paused: ear.paused,
    onChanged: () => {
      radio.reload();
    },
    asideStops,
    onAside: (id, on) => {
      asideGo(id, on);
    },
    acting,
    onWatch: (rx, band) => {
      setSel({ t: "band", id: band, with: rx });
      focusSoon("#rd-watch-open", ".rd-panel .rd-bhead h2", 120);
    },
  };
  const light = lightOf(setup.receivers, focusRx);
  const antLine = antennaLine(
    setup.receivers,
    setup.antennas,
    setup.kinds,
    focusRx,
    light,
    cat?.texts.note ?? null,
  );
  // what you hear, marked on the scale and in its receiver's lane while it plays
  const e0 = ear.m.ear,
    earMark =
      e0 && !e0.stopped
        ? {
            mhz: e0.mhz,
            words: fmtMhz(e0.mhz, e0.mode),
            rx: e0.receiver,
            lent: e0.loan?.receiver === e0.receiver,
          }
        : null;
  // Events: switching opens Caught; a dot chosen shows its catches there (an alert, its card)
  const toMode = (m: MapMode) => {
    setMode(m);
    setMoment(null);
    const ours = [RADIO_HASH, CAUGHT_HASH, EVENTS_HASH].includes(location.hash),
      want = m === "events" ? EVENTS_HASH : tabs.tab === "caught" ? CAUGHT_HASH : RADIO_HASH;
    if (ours && location.hash !== want) history.replaceState(history.state, "", want);
    if (m === "events") tabs.pick("caught");
    else evd.setSel(null);
  };
  const pickDot = (c: Cluster) => {
    setSel(null);
    evd.pick(
      c.kind,
      c.items.map((e) => e.id),
      true,
    );
    if (c.kind === "caught") tabs.pick("caught");
  };
  const named = (id: string | null) =>
    id ? bandLabel(bands.find((b) => b.id === id) ?? { id, name: id }) : null;
  const filtered = caught.hidden && {
    band: named(caught.hidden.band),
    speech: caught.hidden.speech,
  };
  const mapEmpty = caught.spots
    ? mapEmptyWords(caught.hours, watchingOf(watches, bands, policies)?.words ?? null, filtered)
    : caught.error
      ? `What was caught can't be shown: ${caught.error}`
      : "Loading…";

  return (
    <main
      className="rd"
      id="main"
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === "Escape" && (sel || evd.sel)) {
          e.stopPropagation();
          setSel(null);
          evd.setSel(null);
        }
      }}
    >
      <h1 className="sr-only">Radio</h1>
      <div className="rd-rxbar" role="group" aria-label="Receivers">
        {here.map((rx) => {
          const job = jobs[rx.id],
            home = bandOfWindow(shown, rx.span_mhz[0], rx.span_mhz[1]),
            t = job.trouble,
            aside = job.aside;
          const hn = deaf.ids.has(rx.id) ? hearsNothingSentence(rx.id) : null,
            cov = rx.covering ? coveringSentence(rx.covering) : null;
          const why = [
            (t || aside) && `rd-why-${rx.id}`,
            cov && `rd-cov-${rx.id}`,
            !t && hn && `rd-hn-${rx.id}`,
          ]
            .filter(Boolean)
            .join(" ");
          // set aside: the person's choice, so nothing is lit for it
          const lamp = aside
            ? "off"
            : rx.looking && !t
              ? "on"
              : !job.movable
                ? "trouble"
                : job.free && !job.hearing
                  ? "off"
                  : "on";
          // in trouble, the chip says so in a word beside the lamp, and the sentence is its description
          return (
            <Fragment key={rx.id}>
              <span className="rd-rxpair" style={{ "--c": colours[rx.id] } as React.CSSProperties}>
                <button
                  type="button"
                  className={`rd-rxchip${sel?.t === "rx" && sel.id === rx.id ? " is-sel" : ""}${t ? " in-trouble" : ""}${aside ? " is-aside" : ""}`}
                  aria-pressed={sel?.t === "rx" && sel.id === rx.id}
                  aria-describedby={why || undefined}
                  onClick={() => setSel({ t: "rx", id: rx.id })}
                  {...rxMenu.context(rx.id)}
                  title={[
                    aside
                      ? `${aside.sentence} ${aside.next}`
                      : t
                        ? `${t.sentence} ${t.next}`
                        : (hn ?? `Receiver ${rxName(rx.id)}: ${job.words}`),
                    cov,
                  ]
                    .filter(Boolean)
                    .join(" ")}
                >
                  <Lamp state={lamp} />
                  <b>{rxName(rx.id)}</b>
                  <span className="w">{home ? bandLabel(home) : "Outside the bands"}</span>
                  {aside ? (
                    <span className="rd-rxt aside">
                      <span className="sr-only">: </span>set aside
                    </span>
                  ) : t ? (
                    <span className="rd-rxt">
                      <span className="sr-only">: </span>
                      {t.word}
                    </span>
                  ) : (
                    <span className="sr-only">: {job.words}</span>
                  )}
                  {hn && (
                    <span className="rd-rxq">
                      <span className="sr-only">, </span>
                      {HEARS_NOTHING_WORD}
                    </span>
                  )}
                </button>
                <button
                  className="rd-rxmenu-btn"
                  {...rxMenu.opener(rx.id, `What Receiver ${rxName(rx.id)} can do`)}
                >
                  <Icon name="down" size={14} aria-hidden="true" />
                </button>
              </span>
              {aside ? (
                <span className="sr-only" id={`rd-why-${rx.id}`}>
                  {aside.sentence} {aside.next}
                </span>
              ) : (
                t && (
                  <span className="sr-only" id={`rd-why-${rx.id}`}>
                    {t.sentence} {t.next}
                  </span>
                )
              )}
              {hn && (
                <span className="sr-only" id={`rd-hn-${rx.id}`}>
                  {hn}
                </span>
              )}
              {cov && (
                <span className="sr-only" id={`rd-cov-${rx.id}`}>
                  {cov}
                </span>
              )}
            </Fragment>
          );
        })}
        <AddReceiver
          taken={v.receivers.map((rx) => rx.id)}
          plugged={
            v.receivers.filter((rx) => (trouble.troubles[rx.id] ?? seenTrouble(rx)) !== "unplugged")
              .length
          }
          onAdded={() => {
            radio.reload();
          }}
        />
        {guard && (
          <Guard
            key={guard.n}
            ref={guardEl}
            bar={shownBar(guard)}
            busy={acting}
            onAct={act}
            onClose={closeBar}
          />
        )}
        <AchievementsEntry count={ach.count} />
        <SetupLink why={setupWhy(v, (rx) => trouble.troubles[rx.id] ?? seenTrouble(rx))} />
      </div>
      <div className="rd-work">
        <Dial
          bands={bands}
          receivers={v.receivers}
          antenna={antLine && <AntennaRow line={antLine} light={light} colours={colours} />}
          light={light}
          ear={earMark}
          colours={colours}
          centres={centres}
          phases={phases}
          jobs={jobs}
          counts={counts}
          kept={keptBand}
          names={names}
          marks={marks}
          looks={looks}
          looking={looking}
          onForget={forget}
          sel={sel}
          onSel={setSel}
          onTravel={onTravel}
          onCancel={clear}
          onRows={onRows}
          quiet={quiet}
          hearsNothing={deaf.ids}
          lent={lentLines}
          news={laneSaid}
          walks={walks}
          findSound={
            marked.data?.newsKnown
              ? {
                  on: findSnd,
                  toggle: () => {
                    setFindSound(!findSnd);
                    setFindSnd(!findSnd);
                  },
                }
              : undefined
          }
          tip={tipAt}
          onHear={hearAt}
          onHearMark={hearMark}
          head={
            <GoTo
              id="rd-goto"
              reaches={v.receivers.map((rx) => rx.tunes_mhz)}
              bands={v.bands}
              onGo={goTo}
              digits
            />
          }
          pins={pinsOf(kept)}
          note={ach.now && <AchievementNote key={ach.now.id} a={ach.now} onDone={ach.done} />}
          top={
            offered ? (
              <LookHead
                look={look}
                la={v.look_around ?? null}
                onStarted={() => Promise.all([lk.reload(), radio.reload()])}
                counts={lookNow}
                groups={v.groups ?? []}
                bands={bands}
                held={v.receivers.filter((rx) => rx.looking).map((rx) => rx.id)}
                done={Object.keys(looked).filter((id) => looked[id].phase === "done")}
                onStop={() =>
                  stopAll(lk.reload).then(() => {
                    radio.reload();
                  })
                }
                leads={(g) => !!look && !!bandOfGroup(look, g, bands, v.groups ?? [])}
                onGroup={(g) => {
                  const b = look && bandOfGroup(look, g, bands, v.groups ?? []);
                  if (b) showBand(b.id);
                }}
                onPick={(mhz) => {
                  setSel({ t: "freq", mhz });
                  requestAnimationFrame(() =>
                    requestAnimationFrame(() =>
                      document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
                    ),
                  );
                }}
              />
            ) : undefined
          }
          sweep={sweepOf(look)}
          sweeps={sweeps}
          onMenu={(id, from, at) => rxMenu.show(id, from, at)}
          onRemove={showReceiver}
          switcher={<MapSwitch mode={mode} onMode={toMode} />}
          eventsBar={<EventsBar hours={caught.hours} onHours={caught.setHours} count={evd.count} />}
          events={
            mode === "events"
              ? (g) => (
                  <TimeMap
                    g={g}
                    ev={evd}
                    hours={caught.hours}
                    now={now}
                    bands={shown}
                    onPick={pickDot}
                    empty={mapEmpty}
                    colours={colours}
                    moment={moment}
                    card={(c, close) => (
                      <EventCard
                        c={c}
                        ev={evd}
                        kept={kept}
                        onClose={close}
                        onShow={(mhz) => {
                          toMode("signal");
                          setSel({ t: "freq", mhz });
                        }}
                      />
                    )}
                  />
                )
              : null
          }
          onUseAgain={acting ? undefined : (id) => asideGo(id, false)}
        />
        <Panel
          tabs={tabs}
          caught={caught}
          about={noteOf(hash)}
          pick={
            mode === "events"
              ? {
                  chosen: evd.sel?.kind === "caught" ? evd.sel.ids : [],
                  onPick: (ids) => {
                    setSel(null);
                    evd.pick("caught", ids, false);
                  },
                  reveal: evd.reveal,
                  rangeAbove: true,
                }
              : undefined
          }
          bands={bands}
          receivers={here}
          heard={v.heard}
          policies={policies}
          retention={ret}
          kept={kept}
          keptMhz={keptMhz}
          marks={marks}
          looks={looks}
          onForget={forget}
          found={{
            data: found,
            onHear: (mhz, name) =>
              hearAt(
                rxAt(mhz),
                mhz,
                name
                  ? {
                      key: `f-${mhz}`,
                      mhz,
                      label: name,
                      kept: false,
                      dim: false,
                      sel: false,
                      mark: null,
                    }
                  : null,
              ),
            onChecked: () => {
              void Promise.all([lk.reload(), radio.reload()]);
            },
          }}
          jobs={jobs}
          sel={sel}
          onSel={setSel}
          toast={toast}
          onChanged={() => {
            radio.reload();
            stations.reload();
          }}
          ear={panelEar}
          onMove={(rx, mhz) => send(rx, mhz)}
          look={look}
          light={light}
          colours={colours}
          rxActs={rxActs}
        />
      </div>
      <CtxHost />
      <RxMenu menu={rxMenu} {...rxActs} />
      {ear.watch}
      <p className="sr-only" aria-live="polite">
        {news}
      </p>
      <p className="sr-only" aria-live="polite">
        {trouble.news && <span key={trouble.news.n}>{trouble.news.text}</span>}
      </p>
      <p className="sr-only" aria-live="polite">
        {deaf.news && <span key={deaf.news.n}>{deaf.news.text}</span>}
      </p>
      <p className="sr-only" aria-live="polite">
        {back && <span key={back.n}>{back.text}</span>}
      </p>
      <p className="sr-only" role="status">
        {guard && <span key={guard.n}>{barText(guard.bar)}</span>}
      </p>
      <p className="sr-only" role="status">
        {stepper.said && <span key={stepper.said.n}>{stepper.said.text}</span>}
      </p>
    </main>
  );
}

/** The one line above the map: the antenna on each receiver shown (or that none is chosen), why
 * the scale is lit, and the way to My setup, where antennas are chosen. */
function AntennaRow({
  line,
  light,
  colours,
}: {
  line: AntennaLine;
  light: Light | null;
  colours: Record<string, string>;
}) {
  return (
    <p
      className={`rd-ant${line.ask ? " ask" : ""}`}
      title={line.note ?? undefined}
      style={light?.rows ? litStyle(light.colour, colours) : undefined}
    >
      <span className="rd-ant-t">
        {line.lead}{" "}
        {line.parts.map((g, i) => (
          <Fragment key={g.rx.join("")}>
            {i > 0 && " · on "}
            {g.rx.map((id, j) => (
              <Fragment key={id}>
                {j > 0 && (j === g.rx.length - 1 ? " and " : ", ")}
                <b>{rxName(id)}</b>
              </Fragment>
            ))}
            {line.ask ? "" : g.words !== null ? `: ${g.words}` : ": not chosen yet"}
          </Fragment>
        ))}
        {line.end}
        {line.tail && <span className="rd-ant-w"> {line.tail}</span>}
      </span>
      <a className="rd-ant-a" href={SETUP_HASH} aria-label={line.link.label}>
        {line.link.text}
      </a>
    </p>
  );
}
