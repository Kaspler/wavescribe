// The simple list: the Radio screen on a phone, on another machine reading this one, or in a
// window too narrow for the map: what each receiver does, the kept stations and what was heard
// lately, each a row of its own with its words on it (nothing on hover). A reader on another
// machine sees only what this machine lets leave it (each kind's, as the server's table says), and
// it changes nothing. On the Mac itself, Go to a frequency says what is there and offers Hear it as
// the panel beside the map does: the same tick, the same words, the same "Move C there".
import { useEffect, useRef, useState } from "react";
import { ApiError, post } from "../lib/http";
import { ActButton, Button, NeedLine, toast, useTold } from "../components/ui";
import { keptOf, kindLabel } from "../lib/kinds";
import { S } from "../lib/live";
import { usePoll } from "../lib/poll";
import { useHash } from "../lib/router";
import { hm } from "../lib/time";
import { waitsForTerms } from "../lib/waitsForTerms";
import { bandLabel, type Band } from "../manage/bands";
import { refreshPage } from "../manage/api";
import { bandAt, bandOfWindow, hears, onDial } from "../manage/dial";
import { openKeep } from "../shell/keep";
import type { Note, Spot } from "../manage/catches";
import {
  keptStations,
  marksSource,
  moveReceiver,
  radioView,
  readerView,
  type KeptStation,
  type RadioView,
  type ReaderView,
  type Retention,
  retention,
  setAside,
} from "./data";
import { CAUGHT_HASH, EVENTS_HASH } from "./caught";
import { noteOf } from "./aboutNote";
import { AskedNote, RadioNote } from "./FirstNotes";
import { isLooking, LOOK_HASH } from "./look";
import { foundByGroup, LookChooser, LookFound, LookHead, stopAll, useLook } from "./LookAround";
import { useWatches, watchingOf } from "./BandActs";
import { CaughtList, NoteBlock, notedAt, notedName, useCaught } from "./CaughtList";
import { EventCard, EventRows, revealRow, useEvents } from "./Events";
import type { Cluster } from "./eventMap";
import { earLabel, hearBlocked, NO_EAR } from "./ear";
import {
  type EarApi,
  focusHear,
  HearButton,
  hearHere,
  HearLines,
  HearNotes,
  useArrival,
  useEar,
} from "./Hear";
import { ListenTick, noFreeWords } from "./need";
import { keptNothing, UNLISTED } from "./offers";
import { LadderRows } from "./FindLadder";
import { TuneFold } from "./HearDetails";
import { GoTo } from "./GoToField";
import { focusAfterKeep, keepMark, keepOffered, keptSaying, type MarkFacts } from "./keepMark";
import { BandFold, BandRows } from "./BandGuide";
import { NoneState } from "./NoReceiver";
import { noneOf } from "./none";
import {
  focusSoon,
  OWN_MOVE_MS,
  useClock,
  useCoverReturns,
  useHearsNothing,
  useStayHere,
  useTroubles,
} from "./hooks";
import { markWord, sameMarks, sameSignal } from "./marks";
import { earRides, type Watch, watchRowWords } from "./scan";
import { barText, movedBar, refusedBar } from "./moved";
import { seenTrouble, type Troubles } from "./trouble";
import { AddReceiver } from "./AddReceiver";
import { SetupLink, setupWhy } from "./SetupLink";
import {
  coveringSentence,
  fmtMhz,
  foundWord,
  hearsNothingSentence,
  heardName,
  jobsOf,
  keepRule,
  keptState,
  rxColours,
  rxName,
  shownLive,
  stayLabel,
  stayTitle,
  stayWords,
  type TroubleWords,
  mhzWords,
  listenFirst,
} from "./words";
import { PLAN_HASH } from "./plan";
import { PlanSheet } from "./PlanSheet";
import { rulerEnds } from "./scale";
import { CtxHost } from "./CtxMenu";

/** `remote`: read from another machine, where nothing can be changed ("Change this on the
 * Mac."); else a narrow window on the Wavescribe machine itself. */
export function SimpleList({ remote }: { remote: boolean }) {
  return remote ? <RemoteList /> : <LocalList />;
}

// My setup, Add a receiver and Go to are this machine's: a reader on another one has no way in.
// Add a receiver is the bar's own (AddReceiver.tsx): plug it in, the hardware guide, Look again,
// and the serial number behind its own link.
const Head = ({
  remote,
  why = null,
  add = null,
  children,
}: {
  remote: boolean;
  why?: string | null;
  add?: React.ReactNode;
  children?: React.ReactNode;
}) => (
  <div className="rd-sv-head">
    <h1>Radio</h1>
    {!remote && add}
    {!remote && <SetupLink why={why} />}
    {/* what a wider window adds is said once, at the end (WIDER) */}
    {remote && <p className="rd-sv-note">Change this on the Mac.</p>}
    {children}
  </div>
);

/** What the narrow list leaves out, where it is. */
const WIDER = "In a wider window: the map, Hear whoever talks and Watch a band.";

interface Row {
  key: string;
  title: string;
  lamp?: "on" | "wait" | "off";
  line?: string;
  sub?: string;
  href?: string;
  /** A way onwards under a row that isn't a link itself. */
  link?: { href: string; text: string };
  /** What can be done to it there, with its name for a screen reader (a stop, unless said). */
  act?: { text: string; label: string; run: () => Promise<unknown>; stop?: boolean };
}

function Rows({ rows, empty }: { rows: Row[]; empty: string }) {
  if (!rows.length) return <p className="rd-sv-empty">{empty}</p>;
  return (
    <ul className="rd-sv-rows">
      {rows.map((r) => {
        const body = (
          <>
            <span className="rd-sv-t">{r.title}</span>
            {r.line && (
              <span className="rd-sv-l">
                {r.lamp && <i className={`rd-dot ${r.lamp}`} aria-hidden="true" />}
                {r.line}
              </span>
            )}
            {r.sub && <span className="rd-sv-s">{r.sub}</span>}
            {(r.link || r.act) && !r.href && (
              <span className="rd-sv-acts">
                {r.link && (
                  <a className="rd-link rd-sv-a" href={r.link.href}>
                    {r.link.text}
                  </a>
                )}
                {r.act && (
                  <ActButton
                    size="sm"
                    variant="secondary"
                    icon={r.act.stop === false ? undefined : "stop"}
                    aria-label={r.act.label}
                    run={r.act.run}
                  >
                    {r.act.text}
                  </ActButton>
                )}
              </span>
            )}
          </>
        );
        return (
          <li key={r.key}>
            {r.href ? (
              <a className="rd-sv-row" href={r.href}>
                {body}
              </a>
            ) : (
              <div className="rd-sv-row">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

const Section = ({
  title,
  count,
  children,
  id,
}: {
  title: string;
  count?: number;
  children: React.ReactNode;
  id?: string;
}) => (
  <section className="rd-sv-sec" aria-label={title} id={id}>
    <h2>
      {title}
      {count != null && <span className="num rd-cnt">{count}</span>}
    </h2>
    {children}
  </section>
);

const NO_RX: RadioView["receivers"] = [];
const NO_BANDS: Band[] = [];

function LocalList() {
  const radio = usePoll(radioView, 4000),
    stations = usePoll(keptStations, 6000);
  const v = radio.data,
    kept = stations.data ?? [];
  // a receiver's trouble, as the radio view says it, and told once each way
  const trouble = useTroubles(v?.receivers);
  const deaf = useHearsNothing(v?.receivers, trouble.troubles);
  // a cover that ends where it said went back by itself, unless it is a receiver just moved here
  const own = useRef<Record<string, number>>({});
  const back = useCoverReturns(
    v?.receivers,
    (id) => Date.now() - (own.current[id] ?? 0) < OWN_MOVE_MS,
  );
  const ear = useEar();
  const [ret, setRet] = useState<Retention | null>(null);
  useEffect(() => {
    retention().then(setRet);
  }, []);
  // what was caught, as in the panel beside the map, with its Events rows; #/radio/caught (or
  // #/radio/events) brings it into view
  const caught = useCaught(true);
  // and its map: a row per band where something happened, above the list (Events.tsx)
  const now = useClock(5000);
  const evd = useEvents({
    on: true,
    caught,
    kept,
    receivers: v?.receivers ?? NO_RX,
    bands: v?.bands ?? NO_BANDS,
    now,
  });
  const pickDot = (c: Cluster) =>
    evd.pick(
      c.kind,
      c.items.map((e) => e.id),
      true,
    );
  // who watches a band, for Caught's empty sentence (the band's view, where a watch starts and
  // stops, is beside the map)
  const watches = useWatches(v?.receivers ?? []);
  // Stop watching, from the narrow list: then the next watch's Stop, or the page itself
  const stopWatch = async (id: string) => {
    await post(`/stations/${encodeURIComponent(id)}/stop`);
    await refreshPage();
    await Promise.all([radio.reload(), stations.reload()]);
    requestAnimationFrame(() => focusSoon("#rd-sv-watching button", "#main", 2));
  };
  // a receiver set aside for another program (on the wide screen's receiver menu): Use it again
  const useAgain = async (id: string) => {
    try {
      await setAside(id, false);
    } catch (e) {
      if (!waitsForTerms(e)) toast((e as Error).message, true);
    }
    await Promise.all([radio.reload(), stations.reload()]);
  };
  const noted = (mhz: number) => notedName(caught.notes, mhz);
  const hash = useHash();
  // the first-visit note this address is about: The radio around you under the heading, giving
  // way once a frequency is shown; Caught's or Events' in Caught
  const about = noteOf(hash);
  // Look around, where the server can: its head under Go to, what it found in its own section,
  // and #/radio/look in place of the list
  const offered = !!v?.groups?.length;
  const lk = useLook(offered, !!v?.receivers.some((rx) => rx.looking));
  const look = lk.look;
  useEffect(() => {
    if ((hash !== CAUGHT_HASH && hash !== EVENTS_HASH) || !v) return;
    document.getElementById("rd-sv-caught")?.scrollIntoView({
      block: "start",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [hash, !!v]);
  // a frequency gone to: what is there, under the head; and what a move made from there did
  const [at, setAt] = useState<number | null>(null);
  // the kind of signal an address asked for there (#/radio/at/<mhz>/<kind>), else its band's
  const [atKind, setAtKind] = useState<string | null>(null);
  const [moved, setMoved] = useState<{ n: number; text: string } | null>(null);
  const n = useRef(0);
  const show = (mhz: number | null, kind: string | null = null) => {
    setAt(mhz);
    setAtKind(kind);
    setMoved(null);
  };
  // #/radio/at/<mhz>[/<kind>]: what is there, under the head as Go to shows it, the focus on its
  // Hear it; nothing starts and no receiver moves; #/radio again once another is shown
  // (once the section shows it, not the one shown before: `arrived` counts arrivals, so the same
  // frequency arrived at again is shown again)
  const [arrived, setArrived] = useState(0);
  const arrival = useArrival(hash, !!v, (a) => {
    show(a.mhz, a.mode ?? null);
    setArrived((x) => x + 1);
  });
  useEffect(() => {
    arrival.leave(at != null && Math.abs(at - (arrival.mhz() ?? NaN)) <= 0.000001);
  }, [at]);
  useEffect(() => {
    if (!arrived) return;
    requestAnimationFrame(() => {
      document.getElementById("rd-sv-at")?.scrollIntoView({
        block: "start",
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
      focusHear("#rd-sv-at", "#rd-sv-at h2");
    });
  }, [arrived]);
  const goTo = (mhz: number) => {
    show(mhz);
    return `${fmtMhz(mhz, v ? bandAt(onDial(v.bands), mhz)?.mode : null)} MHz: shown under the field.`;
  };
  const liveOf = (sid: string) => {
    const k = kept.find((x) => x.id === sid);
    return !!k && !!v && shownLive(k.privacy, v.policies);
  };
  // "Move C there", as from the panel: the move's line is said under it, in the same words
  const onMove = async (rx: string, c: number) => {
    own.current[rx] = Date.now();
    try {
      const r = await moveReceiver(rx, c);
      setMoved({ n: ++n.current, text: barText(movedBar(r, { live: liveOf })) });
      await Promise.all([radio.reload(), stations.reload()]);
      return r.receiver.moved;
    } catch (e) {
      if (waitsForTerms(e)) return false;
      const text =
        e instanceof ApiError
          ? barText(
              refusedBar(
                rx,
                c,
                { status: e.status, code: e.code ?? null, message: e.message, data: e.data },
                { live: liveOf },
              ),
            )
          : (e as Error).message;
      setMoved({ n: ++n.current, text });
      return false;
    }
  };
  // Go to it, from Caught: what is there now, shown under the head as Go to shows it, the keys there
  const goFromCaught = (mhz: number) => {
    show(mhz);
    requestAnimationFrame(() => {
      const el = document.getElementById("rd-sv-at");
      el?.scrollIntoView({
        block: "start",
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
      el?.querySelector<HTMLElement>("button, input")?.focus({ preventScroll: true });
    });
  };
  // Keep, through the one Keep, as beside the map: once kept, the list asks again, the toast says
  // where a receiver went and what it left waiting, and the focus goes to the frequency, now its
  // station, under the head
  const keepThrough = (facts: MarkFacts) => {
    const mark = keepMark(facts);
    if (!mark || !v) return;
    openKeep(
      { mark },
      {
        onKept: (st) => {
          show(facts.mhz);
          Promise.all([radio.reload(), stations.reload()]).then(() =>
            focusAfterKeep(() =>
              document.querySelector<HTMLElement>("#rd-sv-at a, #rd-sv-at button"),
            ),
          );
          return keptSaying(st, v.receivers, kept);
        },
      },
    );
  };
  const factsOf = (
    mhz: number,
    mode: string | null,
    cls: string,
    band: Band | null,
    name: string | null,
  ): MarkFacts | null => {
    if (!v) return null;
    const jobs = jobsOf(
      v.receivers,
      kept,
      (id) => trouble.troubles[id] ?? null,
      (s) => shownLive(bandAt(onDial(v.bands), s.mhz)?.privacy ?? UNLISTED, v.policies),
    );
    return {
      mhz,
      mode,
      cls,
      band: band ? bandLabel(band) : null,
      voice: band?.note ?? null,
      auto: band?.auto_note ?? null,
      name,
      cover:
        v.receivers.find((rx) => hears([rx.span_mhz[0], rx.span_mhz[1]], mhz, mode))?.id ?? null,
      free: v.receivers.find((rx) => jobs[rx.id]?.free)?.id ?? null,
      movable: v.receivers.find((rx) => jobs[rx.id]?.movable)?.id ?? null,
      policies: v.policies,
      retention: ret,
    };
  };
  // Keep from Caught: the one Keep with its noted name; where no receiver can take it now, what is
  // there is shown under the head and says so
  const keepFromCaught = (s: Spot) => {
    const band =
      (s.band && v?.bands.find((x) => x.id === s.band)) ||
      (v ? bandAt(onDial(v.bands), s.mhz) : null);
    const facts = factsOf(s.mhz, s.mode, s.privacy, band ?? null, s.name || null);
    if (facts && keepMark(facts)) keepThrough(facts);
    else goFromCaught(s.mhz);
  };
  const isKept = (mhz: number) =>
    kept.some(
      (k) =>
        [...(k.fm_mhz ?? []), ...(k.mhz ?? [])].some((g) => near(g, mhz)) ||
        v?.receivers.some((rx) => rx.stations.some((st) => st.id === k.id && near(st.mhz, mhz))),
    );
  // only noise here: the nearest station is shown and heard instead
  const onNearest = (mhz: number, label: string | null) => {
    const md = v ? (bandAt(onDial(v.bands), mhz)?.mode ?? null) : null;
    show(mhz);
    ear.hear({ mhz, mode: md, acknowledge: false, label: earLabel(label, fmtMhz(mhz, md)) });
  };
  // no receiver to show: what a receiver is and what to get, as beside the map (no dial here)
  const none = v ? noneOf(v.receivers, (rx) => trouble.troubles[rx.id] ?? seenTrouble(rx)) : null;
  if (v && !none && offered && hash === LOOK_HASH) {
    const jobs = jobsOf(
      v.receivers,
      kept,
      (id) => trouble.troubles[id] ?? null,
      (s) => shownLive(bandAt(onDial(v.bands), s.mhz)?.privacy ?? UNLISTED, v.policies),
    );
    return (
      <main className="rd-sv rd-lookpage" id="main" tabIndex={-1}>
        <LookChooser
          v={v}
          jobs={jobs}
          onStarted={() => Promise.all([lk.reload(), radio.reload()])}
          phone
        />
      </main>
    );
  }
  if (v && !none && offered && hash === PLAN_HASH) {
    return (
      <main className="rd-sv rd-lookpage" id="main" tabIndex={-1}>
        <PlanSheet
          groups={v.groups ?? []}
          ends={rulerEnds(v.receivers.map((rx) => rx.tunes_mhz))}
          colours={rxColours(v.receivers.map((rx) => rx.id))}
          stopped={look?.phase === "error" && look.error === "cancelled"}
          policies={v.policies}
          retention={ret}
          onChanged={() => Promise.all([radio.reload(), stations.reload(), lk.reload()])}
          phone
        />
      </main>
    );
  }
  const groups = v?.groups ?? [];
  const found = look && v ? foundByGroup(look, groups, v.bands) : null;
  // a group in what the look found: its part of the Found section, its heading focused
  const toGroup = (g: string) => {
    const el = document.getElementById(`rd-found-${g}`);
    el?.scrollIntoView({
      block: "start",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
    el?.focus({ preventScroll: true });
  };
  return (
    <main
      className={`rd-sv${none ? " rd-sv-none" : ""}`}
      id="main"
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === "Escape" && evd.sel) {
          e.stopPropagation();
          evd.setSel(null);
        } else if (e.key === "Escape" && at != null) show(null);
      }}
    >
      <CtxHost />
      {v && none ? (
        <>
          <div className="rd-sv-head">
            <SetupLink why={setupWhy(v, (rx) => trouble.troubles[rx.id] ?? seenTrouble(rx))} />
          </div>
          <NoneState
            kind={none}
            rx={v.receivers.map((rx) => rxName(rx.id))}
            waiting={kept.filter((k) => !k.running && !k.disabled).map((k) => k.name)}
            dongles={v.dongles}
            tools={v.tools?.rtl_sdr ?? true}
            inApp={!!v.tools?.mac_app}
            asked={<AskedNote screen="radio" />}
            usb={v.usb}
            look={radio.reload}
            list={<BandRows bands={onDial(v.bands)} policies={v.policies} retention={ret} />}
          />
        </>
      ) : (
        <Head
          remote={false}
          why={v ? setupWhy(v, (rx) => trouble.troubles[rx.id] ?? null) : null}
          add={
            v && (
              <AddReceiver
                taken={v.receivers.map((rx) => rx.id)}
                plugged={
                  v.receivers.filter(
                    (rx) => (trouble.troubles[rx.id] ?? seenTrouble(rx)) !== "unplugged",
                  ).length
                }
                onAdded={() => {
                  radio.reload();
                }}
              />
            )
          }
        >
          <GoTo
            id="rd-sv-goto"
            reaches={v?.receivers.map((rx) => rx.tunes_mhz) ?? []}
            bands={v?.bands ?? []}
            onGo={goTo}
          />
          {v && offered && (
            <LookHead
              look={look}
              la={v.look_around ?? null}
              onStarted={() => Promise.all([lk.reload(), radio.reload()])}
              groups={groups}
              bands={v.bands}
              held={v.receivers.filter((rx) => rx.looking).map((rx) => rx.id)}
              phone
              onStop={() =>
                stopAll(lk.reload).then(() => {
                  radio.reload();
                })
              }
              leads={(g) => !!found?.has(g)}
              onGroup={toGroup}
              onPick={goFromCaught}
            />
          )}
        </Head>
      )}
      {v && !none && (
        <RadioNote about={about === "radio" ? about : null} busy={at != null} tuning={false} />
      )}
      {v && none ? null : !v ? (
        <p className="rd-sv-empty">
          {radio.error ? `The radio can't be shown: ${radio.error}` : "Loading…"}
        </p>
      ) : (
        <LocalRows
          v={v}
          kept={kept}
          troubles={trouble.troubles}
          hearsNothing={deaf.ids}
          rides={earRides(ear.m.ear, v.bands)}
          watches={watches.filter((w) => w.running)}
          ret={ret}
          onStop={stopWatch}
          onUseAgain={useAgain}
          at={
            at == null
              ? null
              : {
                  mhz: at,
                  kind: atKind,
                  ear,
                  moved,
                  onMove,
                  onNearest,
                  noted,
                  notes: caught.notes,
                  onNoted: caught.reloadNotes,
                  factsOf,
                  keepThrough,
                }
          }
          found={
            look && (isLooking(look) || found?.size) ? (
              <Section
                title="Found"
                count={
                  found?.size ? [...found.values()].reduce((n, l) => n + l.length, 0) : undefined
                }
                id="rd-sv-found"
              >
                <LookFound
                  look={look}
                  groups={groups}
                  bands={v.bands}
                  onShow={goFromCaught}
                  isKept={isKept}
                />
              </Section>
            ) : null
          }
          caught={
            <Section title="Caught" count={caught.spots?.length || undefined} id="rd-sv-caught">
              <RadioNote about={about === "radio" ? null : about} busy={false} />
              <CaughtList
                c={caught}
                bands={v.bands}
                phone
                onKeep={keepFromCaught}
                isKept={isKept}
                onGo={goFromCaught}
                watching={watchingOf(watches, v.bands, v.policies)}
                pick={{
                  chosen: evd.sel?.kind === "caught" ? evd.sel.ids : [],
                  onPick: (ids) => {
                    evd.pick("caught", ids, false);
                    revealRow();
                  },
                  reveal: evd.reveal,
                }}
                map={
                  <EventRows
                    ev={evd}
                    hours={caught.hours}
                    now={now}
                    bands={onDial(v.bands)}
                    onPick={pickDot}
                    card={(c, close) => (
                      <EventCard c={c} ev={evd} kept={kept} onClose={close} onShow={goFromCaught} />
                    )}
                  />
                }
              />
            </Section>
          }
        />
      )}
      {ear.watch}
      <p className="sr-only" aria-live="polite">
        {trouble.news && <span key={trouble.news.n}>{trouble.news.text}</span>}
      </p>
      <p className="sr-only" aria-live="polite">
        {deaf.news && <span key={deaf.news.n}>{deaf.news.text}</span>}
      </p>
      <p className="sr-only" aria-live="polite">
        {back && <span key={back.n}>{back.text}</span>}
      </p>
    </main>
  );
}

/** A frequency gone to, with the ear, and what a move made from there did. */
interface At {
  mhz: number;
  /** The kind of signal an address asked for there; null: its band's. */
  kind: string | null;
  ear: EarApi;
  moved: { n: number; text: string } | null;
  onMove: (rx: string, mhz: number) => Promise<boolean>;
  onNearest: (mhz: number, name: string | null) => void;
  /** The name the person gave a frequency, if any; the notes (one store with Caught's) and asking
   * for them again once one is saved. */
  noted: (mhz: number) => string | null;
  notes: Note[];
  onNoted: () => Promise<void>;
  /** What Keep needs to know of a frequency, and Keep through the one Keep. */
  factsOf: (
    mhz: number,
    mode: string | null,
    cls: string,
    band: Band | null,
    name: string | null,
  ) => MarkFacts | null;
  keepThrough: (facts: MarkFacts) => void;
}

function LocalRows({
  v,
  kept,
  troubles,
  hearsNothing,
  at,
  found,
  caught,
  rides,
  watches,
  ret,
  onStop,
  onUseAgain,
}: {
  v: RadioView;
  kept: KeptStation[];
  troubles: Troubles;
  hearsNothing: ReadonlySet<string>;
  at: At | null;
  found?: React.ReactNode;
  caught?: React.ReactNode;
  rides: ReturnType<typeof earRides>;
  /** The watches running now, under their own heading: a watch isn't a kept channel. */
  watches: readonly Watch[];
  ret: Retention | null;
  onStop: (id: string) => Promise<void>;
  onUseAgain: (id: string) => Promise<void>;
}) {
  const shown = onDial(v.bands),
    live = (mhz: number) => shownLive(bandAt(v.bands, mhz)?.privacy ?? UNLISTED, v.policies);
  const jobs = jobsOf(
    v.receivers,
    kept,
    (id) => troubles[id] ?? null,
    (s) => live(s.mhz),
    rides,
  );
  const rxRows: Row[] = v.receivers.map((rx) => {
    const home = bandOfWindow(shown, rx.span_mhz[0], rx.span_mhz[1]),
      job = jobs[rx.id];
    const title = [rxName(rx.id), home ? bandLabel(home) : "Outside the bands", job.words].join(
      " · ",
    );
    // in trouble: the sentence on its own line, and what happens next under it
    // covering for another: the same quiet sentence as its lane, with whatever else it says
    const cov = rx.covering ? coveringSentence(rx.covering) : null;
    // set aside for another program: said calmly, with Use it again
    if (job.aside)
      return {
        key: rx.id,
        title,
        lamp: "off",
        line: job.aside.sentence,
        sub: [job.aside.next, cov].filter(Boolean).join(" "),
        act: {
          text: "Use it again",
          label: `Use Receiver ${rxName(rx.id)} again`,
          run: () => onUseAgain(rx.id),
          stop: false,
        },
      };
    if (job.trouble)
      return {
        key: rx.id,
        title,
        lamp: "wait",
        line: job.trouble.sentence,
        sub: [job.trouble.next, cov].filter(Boolean).join(" "),
      };
    // hearing nothing: the same quiet sentence as its lane, and the way to its antenna
    if (hearsNothing.has(rx.id))
      return {
        key: rx.id,
        title,
        sub: [cov, hearsNothingSentence(rx.id)].filter(Boolean).join(" "),
        link: { href: "#/radio/setup", text: "Choose its antenna" },
      };
    return cov ? { key: rx.id, title, sub: cov } : { key: rx.id, title };
  });
  const mhzOf: Record<string, number> = {};
  for (const rx of v.receivers) for (const s of rx.stations) mhzOf[s.id] = s.mhz;
  const watchRows: Row[] = watches.map((w) => {
    const r = watchRowWords(w, v.bands, v.policies, ret);
    return {
      key: w.id,
      ...r,
      lamp: "on",
      link: { href: `#/s/${encodeURIComponent(w.id)}`, text: "Read" },
      act: { text: "Stop watching", label: `Stop watching ${r.title}`, run: () => onStop(w.id) },
    };
  });
  const keptRows: Row[] = kept
    .filter((k) => k.watch == null)
    .map((k) =>
      keptRow(
        k,
        mhzOf[k.id] ?? k.fm_mhz?.[0] ?? k.mhz?.[0] ?? null,
        v.bands,
        shownLive(k.privacy, v.policies),
        (rx) => jobs[rx]?.trouble ?? null,
      ),
    );
  const lately: Row[] = v.heard
    .filter((h) => !h.station)
    .sort((a, b) => (b.last_heard ?? 0) - (a.last_heard ?? 0))
    .slice(0, 8)
    .map((h) => {
      const b = (h.band && v.bands.find((x) => x.id === h.band)) || bandAt(shown, h.mhz);
      return {
        key: String(h.freq_hz),
        title: heardName(h) || `${fmtMhz(h.mhz, b?.mode)} MHz`,
        line: [
          h.last_heard ? hm(h.last_heard) : "",
          b ? bandLabel(b) : "",
          listenFirst(h)?.note ?? foundWord(h.privacy, v.policies),
        ]
          .filter(Boolean)
          .join(" · "),
      };
    });
  return (
    <>
      {at && (
        <AtSection
          key={at.mhz}
          at={at}
          v={v}
          kept={kept}
          mhzOf={mhzOf}
          live={live}
          jobs={jobs}
          ret={ret}
        />
      )}
      {found}
      <Section title="Receivers">
        <Rows rows={rxRows} empty="No receiver is set up." />
      </Section>
      {watchRows.length > 0 && (
        <Section title="Watching" id="rd-sv-watching">
          <Rows rows={watchRows} empty="" />
        </Section>
      )}
      <Section title="Your channels" count={keptRows.length}>
        <Rows rows={keptRows} empty="No station added yet." />
      </Section>
      {caught}
      <Section title="Heard lately">
        <Rows rows={lately} empty="Nothing heard lately." />
      </Section>
      {/* what this list leaves out, said once at its end, so nobody hunts for it */}
      <p className="rd-sv-note rd-sv-end">{WIDER}</p>
    </>
  );
}

const near = (a: number, b: number, khz = 6) => Math.abs(a - b) <= khz / 1000;
/** How far either side of a frequency gone to its mark is looked for, in MHz, and how often. */
const MARK_AROUND = 0.1,
  MARKS_MS = 5000;

/** What is at a frequency gone to, in the words the panel beside the map uses: the kept station
 * or the name heard there, its band and kind, what was found or seen there (with its ladder: the
 * heard entry's, else the detector's mark there, as beside the map), and which receiver's window
 * it is in; then Hear it, as the panel offers it (hearHere): the tick where its kind asks
 * first, with its warning, the kind's fact where one rules it out, why it can't be heard, "Move C
 * there" where none is on it, and the nearest station while it hears only noise. A move made from
 * here says what it did. */
export function AtSection({
  at,
  v,
  kept,
  mhzOf,
  live,
  jobs,
  ret,
}: {
  at: At;
  v: RadioView;
  kept: KeptStation[];
  mhzOf: Record<string, number>;
  live: (mhz: number) => boolean;
  jobs: ReturnType<typeof jobsOf>;
  ret: Retention | null;
}) {
  const mhz = at.mhz,
    shown = onDial(v.bands),
    b = bandAt(shown, mhz),
    h = v.heard.find((x) => near(x.mhz, mhz));
  // the detector's mark there, if it made one (a find only a sweep or a detector saw has no heard
  // entry): asked for just around it, as the map asks for the dial
  const marked = usePoll(() => marksSource(mhz - MARK_AROUND, mhz + MARK_AROUND), MARKS_MS, {
    same: sameMarks,
  });
  const m = marked.data?.marks.find((x) => sameSignal(x, mhz)) ?? null;
  const cls = b?.privacy ?? h?.privacy ?? m?.privacy ?? UNLISTED,
    mode = at.kind ?? b?.mode ?? h?.mode ?? null;
  const keptNear = (f: number) =>
    kept.find((x) => {
      const g = mhzOf[x.id] ?? x.fm_mhz?.[0] ?? x.mhz?.[0];
      return g != null && near(g, f);
    });
  const k = keptNear(mhz),
    st = k ? keptState(k, live(mhz), (rx) => jobs[rx]?.trouble ?? null) : null;
  const cover = v.receivers.find((rx) => hears([rx.span_mhz[0], rx.span_mhz[1]], mhz, mode));
  const name = k?.name || (h && heardName(h)) || m?.name || at.noted(mhz) || null;
  // a signal to hear first (the server's listen_first): its note said, Hear it its one act
  const first = k ? null : listenFirst(h);
  const what = [
    name && b ? bandLabel(b) : "",
    kindLabel(S.kindNames, cls),
    h || m ? `${markWord(cls, v.policies)} on the air` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const where = cover ? `In ${rxName(cover.id)}'s window` : "No receiver is on it";
  const f = fmtMhz(mhz, mode);
  // how far it is identified, in the server's words, as beside the map: the name only once the
  // ladder says what it is, the rungs under it, and nothing of the page's own about the signal
  const lad = m?.ladder ?? h?.ladder ?? null;
  const named =
    !!lad && (lad.status.id === "confirmed" || lad.status.id === "looks_like") && !!name;
  const row: Row =
    lad && !k
      ? {
          key: `at-${mhz}`,
          title: named && name ? name : "Found here",
          ...(first?.note ? { line: first.note } : {}),
          sub: where,
        }
      : {
          key: `at-${mhz}`,
          title: name || (b ? bandLabel(b) : "Not in a known band"),
          lamp: st?.lamp,
          line: st ? st.words : (first?.note ?? what),
          sub: st ? `${what} · ${where}` : where,
          href: k ? `#/s/${encodeURIComponent(k.id)}` : undefined,
        };
  const [ok, setOk] = useState(false);
  const nameAt = (g: number) => {
    const kk = keptNear(g),
      hh = v.heard.find((x) => near(x.mhz, g));
    return kk?.name || (hh && heardName(hh)) || null;
  };
  const {
    tick,
    warning,
    fact: hearFact,
    note: hearNote,
    hp,
    hv,
  } = hearHere({
    ear: at.ear,
    mhz,
    f,
    mode,
    name: name || null,
    cover: cover?.id ?? null,
    cls: b ? cls : null,
    policies: v.policies,
    receivers: v.receivers,
    jobs,
    ok,
    classOf: (g) => bandAt(shown, g)?.privacy ?? null,
    fmt: (g) => fmtMhz(g, bandAt(shown, g)?.mode ?? mode),
    nameAt,
  });
  // Add as a station, as beside the map: never once kept, as its kind's rule offers it
  const known = k || first ? null : at.factsOf(mhz, mode, cls, b ?? null, name || null);
  const facts = known && { ...known, playing: hv?.state === "playing" };
  const offer = !!facts && keepOffered(facts),
    mark = offer && facts ? keepMark(facts) : null;
  // what a fact rules out (no decoder: no sound, no words), said once in place of Hear it and Add
  const fact = k ? null : (hearFact ?? keepRule(b ? cls : null, v.policies).fact);
  // what Hear it and Keep still need, pointed at when pressed: the tick, or a receiver free (said
  // under the buttons from the start, as a problem once pressed)
  const told = useTold();
  // only a sweep saw it and nothing covers it: Keep the main button where it is offered, Hear it
  // beside it, Stay here a quiet link under them (or the one button where neither is offered),
  // its words from the ladder's stay_teaches, as beside the map
  const stay = !!lad?.swept && !cover && !k && (lad.rung ?? 0) < 4;
  const free = v.receivers.find((rx) => jobs[rx.id]?.free)?.id ?? null;
  const [staying, stayHere] = useStayHere(free, mhz, at.onMove, () => told.tell("rd-at-free"));
  const shapeLink = stay && (!!hv || offer);
  const noFree =
    (!!hv && hv.state !== "playing" && hearBlocked({ ...hp, paused: at.ear.paused }) === "free") ||
    (offer && !mark) ||
    (stay && !free);
  const hearBtn = hv && (
    <HearButton
      {...hp}
      view={hv}
      onBlocked={(w) => told.tell(w === "tick" ? "rd-at-tick" : "rd-at-free")}
      secondary={stay && offer}
    />
  );
  const keepBtn = offer && (
    <Button
      variant={hv && !stay ? "secondary" : "primary"}
      icon="plus"
      onClick={() => (mark && facts ? at.keepThrough(facts) : told.tell("rd-at-free"))}
    >
      Add as a station…
    </Button>
  );
  return (
    <Section title={`At ${mhzWords(mhz, mode, b?.id)}`} id="rd-sv-at">
      <Rows rows={[row]} empty="" />
      {lad && !k && (
        <div className="rd-sv-ladder">
          <LadderRows lad={lad} />
        </div>
      )}
      {fact && <p className="rd-fact">{fact}</p>}
      {at.ear.m.missing === true && <p className="rd-hint">{NO_EAR}</p>}
      {(stay || hv || offer) && (
        <div className="rd-block rd-sv-hear">
          {hv && tick && (
            <ListenTick
              id="rd-at-tick"
              says={tick}
              warning={warning}
              checked={ok}
              onChange={setOk}
              told={told}
            />
          )}
          <div className="rd-actions">
            {stay && offer ? (
              <>
                {keepBtn}
                {hearBtn}
              </>
            ) : (
              <>
                {hearBtn}
                {keepBtn}
              </>
            )}
            {stay && !shapeLink && (
              <Button
                variant="secondary"
                icon="pin"
                data-act="stay"
                busy={staying}
                onClick={stayHere}
                title={stayTitle(lad!.stay_teaches)}
              >
                {stayLabel(lad!.stay_teaches)}
              </Button>
            )}
          </div>
          {hv && <HearNotes notes={[hearNote, m?.hear_note ?? h?.hear_note]} />}
          {hv && <HearLines {...hp} view={hv} onMove={at.onMove} onNearest={at.onNearest} />}
          {offer && mark && <p className="rd-hint">{mark.note}</p>}
          {shapeLink ? (
            <p className="rd-hint rd-stay">
              <button
                type="button"
                className="rd-link"
                data-act="stay"
                aria-busy={staying || undefined}
                onClick={() => void (staying || stayHere())}
                title={stayTitle(lad!.stay_teaches)}
              >
                {stayLabel(lad!.stay_teaches)}
              </button>
              {free && <> · {stayWords(free)}</>}
            </p>
          ) : (
            stay && free && <p className="rd-hint">{stayWords(free)}</p>
          )}
          {noFree && (
            <NeedLine
              key={told.key("rd-at-free")}
              need={{
                id: "rd-at-free",
                say: noFreeWords(
                  v.receivers.map((rx) => rx.id),
                  jobs,
                ),
              }}
              told={told.is("rd-at-free")}
            />
          )}
          {hv?.state === "playing" && at.ear.m.ear && (
            <TuneFold
              ear={at.ear}
              e={at.ear.m.ear}
              band={b ?? null}
              tick={hp.tick}
              label={earLabel(name || null, f)}
            />
          )}
        </div>
      )}
      {!k && <NoteBlock n={notedAt(at.notes, mhz)} f={f} onNoted={at.onNoted} />}
      {b && <BandFold band={b} policies={v.policies} retention={ret} />}
      <p className="rd-sv-moved" role="status">
        {at.moved && <span key={at.moved.n}>{at.moved.text}</span>}
      </p>
    </Section>
  );
}

function keptRow(
  k: KeptStation,
  mhz: number | null,
  bands: Band[],
  live: boolean,
  trouble?: (rx: string) => TroubleWords | null,
): Row {
  // the same words as the panel beside the map
  const st = keptState(k, live, trouble),
    b = mhz != null ? bandAt(bands, mhz) : null;
  return {
    key: k.id,
    title: k.name,
    lamp: st.lamp,
    line: st.words,
    sub: [kindLabel(S.kindNames, k.privacy), mhz != null ? `${fmtMhz(mhz, b?.mode)} MHz` : ""]
      .filter(Boolean)
      .join(" · "),
    href: `#/s/${encodeURIComponent(k.id)}`,
  };
}

function RemoteList() {
  const view = usePoll(readerView, 10000);
  return (
    <main className="rd-sv" id="main" tabIndex={-1}>
      <Head remote />
      {!view.data ? (
        <p className="rd-sv-empty">
          {view.error ? `The radio can't be shown: ${view.error}` : "Loading…"}
        </p>
      ) : (
        <RemoteRows v={view.data} />
      )}
    </main>
  );
}

function RemoteRows({ v }: { v: ReaderView }) {
  const radio = v.stations.filter((s) => s.kind === "sdr");
  // the receivers this machine may say anything about: those its readable stations run on
  const byRx = new Map<string, typeof radio>();
  for (const s of radio) if (s.device) byRx.set(s.device, [...(byRx.get(s.device) || []), s]);
  const rxRows: Row[] = [...byRx.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([id, sts]) => {
      const on = sts.filter((s) => s.running && !s.out_of_reach);
      // what its kind keeps now, as the server's table says: written, or only shown live
      const live = (s: { privacy?: string | null }) =>
        keptNothing(S.kindRules, s.privacy ?? UNLISTED);
      const writing = on.filter((s) => !live(s)),
        showing = on.filter(live);
      const words = [
        writing.length
          ? `writing ${writing.length === 1 ? writing[0].name : `${writing.length} stations`}`
          : "",
        showing.length
          ? `showing ${showing.length === 1 ? showing[0].name : `${showing.length} channels`} live`
          : "",
      ]
        .filter(Boolean)
        .join(" · ");
      return { key: id, title: `${rxName(id)} · ${words || "nothing running"}` };
    });
  const keptRows: Row[] = radio.map((s) => {
    // what its kind keeps now and whether that may leave the Mac, as the server's table says: a
    // kind whose words stay there has no column to read here
    const cls = s.privacy ?? UNLISTED,
      stays = !keptOf(S.kindRules, cls)?.leaves;
    const row = keptRow(
      {
        ...s,
        privacy: cls,
        device: s.device ?? null,
        out_of_reach: s.out_of_reach ?? null,
      } as KeptStation,
      s.fm_mhz?.[0] ?? null,
      [],
      keptNothing(S.kindRules, cls),
    );
    return stays ? { ...row, sub: "Its text stays on the Mac.", href: undefined } : row;
  });
  const lately: Row[] = v.caught
    .slice(-8)
    .reverse()
    .map((u) => ({
      key: u.key,
      title: u.text,
      line: [
        u.t_start ? hm(u.t_start) : "",
        u.label || (u.freq_hz ? `${fmtMhz(u.freq_hz / 1e6)} MHz` : ""),
      ]
        .filter(Boolean)
        .join(" · "),
    }));
  return (
    <>
      <Section title="Receivers">
        <Rows rows={rxRows} empty="No receiver is in use." />
      </Section>
      <Section title="Your channels" count={keptRows.length}>
        <Rows rows={keptRows} empty="No station added yet." />
      </Section>
      <Section title="Heard lately">
        <Rows rows={lately} empty="Nothing heard lately." />
      </Section>
    </>
  );
}
