// The right-hand side: what was clicked on the dial (a band, a frequency, a mark, a receiver), and
// the kept stations with where each one stands. Hear it and Keep are here, and Forget for a ghost;
// clicking anywhere else only shows.
import { useEffect, useState } from "react";
import { Button, Lamp, NeedLine, Tag, toast, useTold } from "../components/ui";
import { RdsBlock } from "../components/StationSends";
import { kindLabel } from "../lib/kinds";
import { S } from "../lib/live";
import { rdsHere } from "../lib/rds";
import { useTopics } from "../lib/store";
import { useHash } from "../lib/router";
import { waitsForTerms } from "../lib/waitsForTerms";
import { agoWords, hm } from "../lib/time";
import { bandLabel, bandName, type Band } from "../manage/bands";
import { bandAt, hears, onDial } from "../manage/dial";
import { openKeep } from "../shell/keep";
import {
  type Heard,
  ignoreMark,
  type KeptStation,
  type Policies,
  type RadioReceiver,
  type Retention,
} from "./data";
import { LadderRows, OtherFinds } from "./FindLadder";
import { MomentLine, useMoment } from "./Moment";
import { offerHere } from "./momentAsk";
import type { Sel } from "./Map";
import { RxActions, type RxActsOpts } from "./RxMenu";
import { earLabel, hearBlocked, NO_EAR } from "./ear";
import { bandLookLine, type Look } from "./look";
import {
  focusAfterKeep,
  KEEP_PLAYING,
  keepMark,
  keepOffered,
  keptSaying,
  type MarkFacts,
} from "./keepMark";
import { type EarApi, HearButton, hearHere, HearLines, HearNotes } from "./Hear";
import { ListenTick, noFreeWords } from "./need";
import { TuneFold } from "./HearDetails";
import { CAUGHT_HASH, EVENTS_HASH, RADIO_HASH } from "./caught";
import { RadioNote } from "./FirstNotes";
import { type Rules, UNLISTED } from "./offers";
import {
  type CaughtData,
  CaughtList,
  type CaughtPick,
  NoteBlock,
  notedAt,
  notedName,
} from "./CaughtList";
import { type FoundData, FoundList } from "./FoundList";
import { SaveHere } from "./SaveHere";
import { GuideLines } from "./BandGuide";
import { type Light, reachSays } from "./reach";
import { litStyle } from "./setup/light";
import { BandActs, useWatches, watchingOf } from "./BandActs";
import { bandCtx, ctxOn, markCtx, rowCtx } from "./CtxMenu";
import { ROW_ACTS } from "./ctxItems";
import { focusSoon, useStayHere } from "./hooks";
import { bandOfWatch, firstWatch, talksSometimes } from "./scan";
import type { Note } from "../manage/catches";
import {
  kindTitle,
  kindWords,
  lately,
  type Mark,
  type MarkLook,
  markWord,
  type Offer,
  sameSignal,
} from "./marks";
import {
  bandRange,
  coveringSentence,
  fmtMhz,
  fmtRange,
  heardName,
  heardNameAt,
  type Job,
  keepRule,
  keepText,
  keptState,
  type Lamp as LampState,
  rxName,
  shownLive,
  stayLabel,
  stayTitle,
  stayWords,
  mhzWords,
  findNoun,
  listenFirst,
  sidebandsFirst,
} from "./words";

/** Where a kept station stands, in the words its receiver's trouble is told in elsewhere. */
const keptOf = (p: PanelProps, k: KeptStation, live = shownLive(k.privacy, p.policies)) =>
  keptState(k, live, (rx) => p.jobs[rx]?.trouble ?? null);

const LAMP: Record<LampState, "on" | "trouble" | "off"> = { on: "on", wait: "trouble", off: "off" };

export interface PanelProps {
  bands: Band[];
  receivers: RadioReceiver[];
  heard: Heard[];
  policies: Policies;
  retention: Retention | null;
  kept: KeptStation[];
  /** Where each kept station is tuned, by id. */
  keptMhz: Record<string, number>;
  jobs: Record<string, Job>;
  /** The detector's marks, and how each looks now. */
  marks: Mark[];
  looks: Record<number, MarkLook>;
  onForget: (id: number) => void;
  sel: Sel;
  onSel: (s: Sel) => void;
  onChanged: () => void;
  toast: (text: string, bad?: boolean) => void;
  /** The ear: what is heard live, and Hear it. */
  ear: EarApi;
  /** Moves a receiver as its own drag or keys would (the line after a move says what it changed);
   * whether it moved. */
  onMove: (rx: string, mhz: number) => Promise<boolean>;
  /** What a receiver can do, as its menu offers it (RxMenu.tsx): Selected shows the same items
   * for the receiver chosen. */
  rxActs?: RxActsOpts;
  /** The name the person gave a frequency (Caught's notes, Find's), if any. */
  noted?: (mhz: number) => string | null;
  /** The person's notes (one store with Caught's), and asking for them again once one is saved. */
  notes?: Note[];
  onNoted?: () => Promise<void>;
  /** The look around now, or the last one: each band's view says what it found there. */
  look?: Look | null;
  /** The reach light beside the scale: a band's view says the server's why for it (the tap that
   * the light's hover is on a phone or a touch screen). */
  light?: Light | null;
  /** Each receiver's colour by id, as its chip has it (words.ts rxColours). */
  colours?: Record<string, string>;
}

/** The panel's tab, and Caught with it: the screen holds them, since Events, the map side of
 * Caught, opens Caught and reads what it holds. */
export interface PanelOwn {
  tabs: PanelTabs;
  caught: CaughtData;
  /** In Events: the catches chosen there and on the map, choosing one, and How far back over
   * the map rather than in Caught. */
  pick?: CaughtPick;
  /** The first-visit note Radio's address is about (FirstNotes.tsx noteOf), at the panel's top. */
  about?: string | null;
  /** Found (FoundList.tsx), where the server lists it: its data, hearing a place, and following
   * the look Check again starts. */
  found?: {
    data: FoundData;
    onHear: (mhz: number, name: string | null) => void;
    onChecked: () => void;
  } | null;
}

/** What Keep needs to know of a frequency, as this panel knows it: the receiver covering it now,
 * one free, one that may move there. */
function factsAt(
  p: PanelProps,
  mhz: number,
  mode: string | null,
  cls: string,
  band: Band | null,
  name: string | null,
): MarkFacts {
  return {
    mhz,
    mode,
    cls,
    band: band ? bandLabel(band) : null,
    voice: band?.note ?? null,
    auto: band?.auto_note ?? null,
    name,
    cover: coverOf(p.receivers, mhz, mode)?.id ?? null,
    free: p.receivers.find((rx) => p.jobs[rx.id]?.free)?.id ?? null,
    movable: p.receivers.find((rx) => p.jobs[rx.id]?.movable)?.id ?? null,
    policies: p.policies,
    retention: p.retention,
  };
}

/** Keep a frequency with the one Keep, in the language an offer says (`offered`). Once kept: the
 * screen asks again, the toast says where a receiver went and what it left waiting, and the
 * focus goes to the frequency, now its station, in Selected. */
function keepThrough(p: PanelProps, facts: MarkFacts, show?: () => void, offered?: Offer | null) {
  const mark = keepMark(facts, offered);
  if (!mark) return;
  openKeep(
    { mark },
    {
      onKept: (st) => {
        p.onChanged();
        show?.();
        focusAfterKeep(() => document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2"));
        return keptSaying(st, p.receivers, p.kept);
      },
    },
  );
}

const near = (a: number, b: number, khz = 6) => Math.abs(a - b) <= khz / 1000;
/** The station added at `mhz`, if one is. */
const keptAt = (p: PanelProps, mhz: number) =>
  p.kept.find((x) => p.keptMhz[x.id] != null && near(p.keptMhz[x.id], mhz));
/** A place chosen from a list: the mark there, if one is, else the frequency. */
const markOrFreq = (marks: readonly Mark[], mhz: number): Sel => {
  const m = marks.find((x) => sameSignal(x, mhz));
  return m ? { t: "mark", id: m.id, mhz: m.mhz } : { t: "freq", mhz };
};

export type Tab = "this" | "kept" | "caught" | "found";

/** The panel's tab. Caught has its own address (#/radio/caught): it opens there, and choosing it
 * there or away from it says so in the address, without a new step in the history. */
export function usePanelTab() {
  const hash = useHash();
  const [tab, setTab] = useState<Tab>(() =>
    location.hash === CAUGHT_HASH || location.hash === EVENTS_HASH ? "caught" : "this",
  );
  useEffect(() => {
    if (hash === CAUGHT_HASH || hash === EVENTS_HASH) setTab("caught");
    else if (hash === RADIO_HASH) setTab((t) => (t === "caught" ? "this" : t));
  }, [hash]);
  // #/radio/events is the map's address (Screen's), whichever tab is open beside it: it stays
  const pick = (t: Tab) => {
    setTab(t);
    const want = t === "caught" ? CAUGHT_HASH : RADIO_HASH;
    if (location.hash !== want && (location.hash === RADIO_HASH || location.hash === CAUGHT_HASH))
      history.replaceState(history.state, "", want);
  };
  return { tab, setTab, pick };
}
export type PanelTabs = ReturnType<typeof usePanelTab>;

export function Panel(p: PanelProps & PanelOwn) {
  const { tab, setTab, pick } = p.tabs,
    caught = p.caught;
  const show = (s: Sel) => {
    pick("this");
    p.onSel(s);
  };
  // whatever is chosen on the dial (or from what a look found) shows in Selected
  useEffect(() => {
    if (p.sel) setTab("this");
  }, [p.sel]);
  const noted = (mhz: number) => notedName(caught.notes, mhz);
  const q = { ...p, noted, notes: caught.notes, onNoted: caught.reloadNotes };
  // Keep from Caught: the one Keep with what was caught there and the name noted for it; once
  // kept, Selected shows it. Where no receiver can take it now, Selected shows the frequency and
  // says so.
  const keepFrom = (s: {
    mhz: number;
    mode: string;
    privacy: string;
    band: string | null;
    name: string;
  }) => {
    const band = (s.band && p.bands.find((x) => x.id === s.band)) || bandAt(onDial(p.bands), s.mhz);
    const facts = factsAt(q, s.mhz, s.mode, s.privacy, band ?? null, s.name || null);
    if (!keepMark(facts)) {
      show({ t: "freq", mhz: s.mhz });
      requestAnimationFrame(() =>
        document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
      );
      return;
    }
    keepThrough(q, facts, () => show({ t: "freq", mhz: s.mhz }));
  };
  const isKept = (mhz: number) =>
    p.kept.some((k) => p.keptMhz[k.id] != null && near(p.keptMhz[k.id], mhz));
  // Caught's empty sentence: who watches a band Caught shows now, and that band one click away;
  // else a band to watch, shown in Selected with Watch this band taking the focus
  const watching = watchingOf(useWatches(p.receivers), p.bands, p.policies, (b) => {
    show({ t: "band", id: b.id });
    focusSoon(".rd-panel .rd-bhead h2");
  });
  const toWatch = firstWatch(
    onDial(p.bands),
    p.receivers.map((rx) => rx.span_mhz),
    p.policies,
  );
  const onWatch = toWatch
    ? () => {
        show({ t: "band", id: toWatch.id });
        focusSoon("#rd-watch-open", ".rd-panel .rd-bhead h2");
      }
    : undefined;
  const waiting = p.kept.filter((k) => keptOf(p, k).lamp !== "on").length;
  const n = caught.spots?.length ?? 0;
  const fd = p.found && p.found.data.list ? p.found : null;
  const labelled =
    tab === "kept" && p.kept.length
      ? "rd-tab-kept"
      : tab === "caught"
        ? "rd-tab-caught"
        : tab === "found" && fd
          ? "rd-tab-found"
          : "rd-tab-this";
  return (
    <aside className="rd-panel" aria-label="Selected">
      <div className="rd-ptabs" role="tablist" aria-label="Panel">
        <button
          type="button"
          role="tab"
          id="rd-tab-this"
          aria-selected={tab === "this"}
          aria-controls="rd-pane"
          onClick={() => pick("this")}
        >
          Selected
        </button>
        {p.kept.length > 0 && (
          <button
            type="button"
            role="tab"
            id="rd-tab-kept"
            aria-selected={tab === "kept"}
            aria-controls="rd-pane"
            onClick={() => pick("kept")}
          >
            Your stations <span className="num rd-cnt">{p.kept.length}</span>
            {waiting > 0 && <Lamp state="trouble" label={`${waiting} waiting`} />}
          </button>
        )}
        <button
          type="button"
          role="tab"
          id="rd-tab-caught"
          aria-selected={tab === "caught"}
          aria-controls="rd-pane"
          onClick={() => pick("caught")}
        >
          Caught{n > 0 && <span className="num rd-cnt">{n}</span>}
        </button>
        {fd && (
          <button
            type="button"
            role="tab"
            id="rd-tab-found"
            aria-selected={tab === "found"}
            aria-controls="rd-pane"
            onClick={() => pick("found")}
          >
            Found
            {fd.data.list!.total > 0 && <span className="num rd-cnt">{fd.data.list!.total}</span>}
          </button>
        )}
      </div>
      <div
        className="rd-pane"
        id="rd-pane"
        tabIndex={-1}
        role="tabpanel"
        aria-labelledby={labelled}
      >
        <RadioNote about={p.about ?? null} busy={!!p.sel} />
        {tab === "kept" && p.kept.length ? (
          <KeptList {...q} onSel={show} />
        ) : tab === "caught" ? (
          <CaughtList
            c={caught}
            bands={p.bands}
            onKeep={keepFrom}
            isKept={isKept}
            watching={watching}
            onWatch={onWatch}
            pick={p.pick}
          />
        ) : tab === "found" && fd ? (
          <FoundList
            f={fd.data}
            bands={p.bands}
            onShow={(mhz) => show(markOrFreq(p.marks, mhz))}
            onHear={fd.onHear}
            onChecked={fd.onChecked}
          />
        ) : (
          <This {...q} onSel={show} />
        )}
      </div>
    </aside>
  );
}

function This(p: PanelProps) {
  const s = p.sel;
  if (s?.t === "band") {
    const b = p.bands.find((x) => x.id === s.id);
    if (b) return <BandView {...p} band={b} />;
  }
  // each frequency its own: a tick given for one isn't given for the next
  if (s?.t === "freq")
    return <FreqView key={`${s.mhz}${s.mode ?? ""}`} {...p} mhz={s.mhz} want={s.mode ?? null} />;
  if (s?.t === "mark") {
    // a mark gone from the answer (forgotten, or dropped by the server) leaves its frequency
    const m = p.marks.find((x) => x.id === s.id);
    return <FreqView key={`m${s.id}`} {...p} mhz={m?.mhz ?? s.mhz} mark={m ?? null} />;
  }
  if (s?.t === "rx") {
    const rx = p.receivers.find((x) => x.id === s.id);
    if (rx) return <RxView {...p} rx={rx} />;
  }
  return (
    <div className="rd-intro">
      <p>Nothing selected.</p>
    </div>
  );
}

const KeepLine = ({ text }: { text: string }) => <p className="rd-kline">{text}</p>;

/** The receiver whose window covers `mhz` for a channel of `mode`, if any. */
const coverOf = (receivers: RadioReceiver[], mhz: number, mode: string | null) =>
  receivers.find((rx) => hears([rx.span_mhz[0], rx.span_mhz[1]], mhz, mode)) || null;

/** What is said under a row of a band's list: its mark's state where it has one, else found or seen. */
const rowState = (cls: string, look: MarkLook | null, rules: Rules) =>
  look ? look.words : markWord(cls, rules) === "seen" ? "Seen" : "Found";

function BandView(p: PanelProps & { band: Band }) {
  const b = p.band;
  const inBand = (band: string | null, mhz: number) =>
    band === b.id || (!band && bandAt(onDial(p.bands), mhz)?.id === b.id);
  // what scans heard here, each with its mark if the detector made one, then the marks no heard
  // frequency stands for
  const heard = p.heard.filter((h) => inBand(h.band, h.mhz));
  const marks = p.marks.filter((m) => inBand(m.band, m.mhz));
  // each row's few words from its ladder (the mark's, else the heard entry's): what a lane says
  // after the frequency, or nothing, never a sentence of the page's own
  const rows: {
    key: string;
    mhz: number;
    name: string | null;
    short: string | null;
    privacy: string;
    last: number | null;
    mark: Mark | null;
    first: { note: string | null } | null;
    sidebands?: boolean;
  }[] = [
    ...heard.map((h) => {
      const mark = marks.find((m) => sameSignal(m, h.mhz)) ?? null;
      return {
        key: `h-${h.freq_hz}`,
        mhz: h.mhz,
        name: heardName(h),
        short: (mark?.ladder ?? h.ladder)?.short ?? null,
        privacy: h.privacy,
        last: h.last_heard ?? null,
        mark,
        first: listenFirst(h),
        sidebands: h.sidebands,
      };
    }),
    ...marks
      .filter((m) => !heard.some((h) => sameSignal(m, h.mhz)))
      .map((m) => ({
        key: `m-${m.id}`,
        mhz: m.mhz,
        name: m.name,
        short: m.ladder?.short ?? null,
        privacy: m.privacy,
        last: m.last_seen,
        mark: m,
        first: null,
      })),
  ].sort(sidebandsFirst);
  const here = p.receivers.filter(
    (rx) => rx.span_mhz[0] < b.stop_mhz && rx.span_mhz[1] > b.start_mhz,
  );
  const lookLine = p.look ? bandLookLine(p.look, b, hm, p.policies) : null;
  // how likely it is with the antenna lit beside the scale, and why, in the server's words
  const reach = p.light?.rows ? reachSays(p.light.ids, p.light.rows, b.id) : null;
  // Hear it and Add as a station on a row, as its kind's rule offers them now: Hear it where it
  // asks nothing first (the row shows it in Selected, where the tick is, otherwise); Add through
  // the one Keep, which asks the kind's tick itself
  const toHeading = () =>
    requestAnimationFrame(() =>
      document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
    );
  const hearRow = (sel: Sel, mhz: number, name: string | null) => {
    p.onSel(sel);
    p.ear.hear({
      mhz,
      mode: b.mode,
      acknowledge: null,
      label: earLabel(name, fmtMhz(mhz, b.mode)),
    });
    toHeading();
  };
  return (
    <div>
      <div className="rd-bhead">
        <h2 tabIndex={-1} {...ctxOn(() => bandCtx(b.id, bandName(b)))}>
          {bandName(b)}
        </h2>
        <span className="num rd-mono">{bandRange(b)}</span>
        <Tag>{kindLabel(S.kindNames, b.privacy)}</Tag>
      </div>
      {/* what it is, what Wavescribe does with it and what it takes: as with no receiver */}
      <GuideLines
        key={b.id}
        band={b}
        policies={p.policies}
        retention={p.retention}
        onChanged={p.onChanged}
      />
      {reach && (
        <p className="rd-reach-why" style={litStyle(p.light!.colour, p.colours)}>
          {reach}
        </p>
      )}
      <p className="rd-where">
        {here.length
          ? `In ${here.map((rx) => `${rxName(rx.id)}'s`).join(" and ")} window now`
          : "No receiver is on it"}
      </p>
      {lookLine && <p className="rd-lookline">{lookLine}</p>}
      {talksSometimes(b) && (
        <BandActs
          key={b.id}
          band={b}
          bands={p.bands}
          ear={p.ear}
          receivers={p.receivers}
          jobs={p.jobs}
          policies={p.policies}
          retention={p.retention}
          onMove={p.onMove}
          onSel={p.onSel}
          onChanged={p.onChanged}
          prefer={p.sel?.t === "band" ? p.sel.with : undefined}
        />
      )}
      <section className="rd-block" aria-labelledby="rd-here-h">
        <h3 className="rd-h3" id="rd-here-h">
          What's here
        </h3>
        {rows.length ? (
          <ul className="rd-ents">
            {rows.map((h) => {
              const k = p.kept.find((x) => p.keptMhz[x.id] != null && near(p.keptMhz[x.id], h.mhz));
              const nm = k?.name || h.name;
              const st = k && keptOf(p, k),
                look = h.mark ? (p.looks[h.mark.id] ?? null) : null;
              const sub = [
                k && st
                  ? `Your station · ${st.words}`
                  : (h.first?.note ?? rowState(h.privacy, look, p.policies)),
                look ? null : agoWords(h.last),
              ]
                .filter(Boolean)
                .join(" · ");
              const sel: Sel = h.mark
                ? { t: "mark", id: h.mark.id, mhz: h.mark.mhz }
                : { t: "freq", mhz: h.mhz };
              const pick = () => p.onSel(sel);
              const open = !look?.dismiss;
              // Hear it from the one rule (hearHere), where it asks nothing first and a receiver can
              // take it: a ghost's frequency too, which can still be tuned
              const hh = hearHere({
                ear: p.ear,
                mhz: h.mhz,
                f: fmtMhz(h.mhz, b.mode),
                mode: b.mode,
                name: nm || null,
                cover: coverOf(p.receivers, h.mhz, b.mode)?.id ?? null,
                cls: b.privacy,
                policies: p.policies,
                receivers: p.receivers,
                jobs: p.jobs,
                ticked: null,
              });
              const playing = hh?.hv?.state === "playing";
              const canHear =
                !!hh?.hv &&
                !hh.tick &&
                !p.ear.paused &&
                (playing || (hh.hp.cover != null && !hh.hp.busy(hh.hp.cover)) || hh.hp.reachable);
              // a signal to hear first: Hear it is its one act, never Add
              const facts =
                !k && open && !h.first && (!look || look.keep)
                  ? {
                      ...factsAt(p, h.mhz, b.mode, h.privacy, b, nm || null),
                      playing: hh?.hv?.state === "playing",
                    }
                  : null;
              const canKeep = !!facts && !!keepMark(facts);
              const said = nm || `${fmtMhz(h.mhz, b.mode)} MHz`;
              return (
                <li
                  key={h.key}
                  className={canHear || canKeep ? "rd-ent-row" : undefined}
                  {...ctxOn((t) => rowCtx(h.key, said, t.closest("li"), ROW_ACTS))}
                >
                  <button
                    type="button"
                    className="rd-ent"
                    onClick={pick}
                    aria-label={`${said}: ${sub}. Show it`}
                  >
                    <span className="num rd-f" data-copy={`${fmtMhz(h.mhz, b.mode)} MHz`}>
                      {fmtMhz(h.mhz, b.mode)}
                    </span>
                    <span className="rd-ent-t">
                      {(nm || h.short) && (
                        <span className={nm ? "rd-nm" : "rd-nm un"}>{nm || h.short}</span>
                      )}
                      <span className="rd-sub">{sub}</span>
                    </span>
                    {k && <Lamp state={LAMP[st!.lamp]} label="Your station" />}
                  </button>
                  {(canHear || canKeep) && (
                    <span className="rd-ent-acts">
                      {canHear &&
                        (playing ? (
                          <Button
                            size="sm"
                            icon="stop"
                            data-act="stop"
                            onClick={p.ear.stop}
                            aria-label={`Stop ${said}`}
                          >
                            Stop
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            icon="speaker"
                            data-act="hear"
                            onClick={() => hearRow(sel, h.mhz, nm || null)}
                            aria-label={`Hear ${said}`}
                          >
                            Hear it
                          </Button>
                        ))}
                      {canKeep && (
                        <Button
                          size="sm"
                          variant="ghost"
                          icon="plus"
                          data-act="keep"
                          data-menu="Add as a station…"
                          onClick={() =>
                            keepThrough(p, facts!, () => p.onSel({ t: "freq", mhz: h.mhz }))
                          }
                          aria-label={`Add ${said} as a station…`}
                        >
                          Add as a station…
                        </Button>
                      )}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="rd-hint">Nothing heard here yet.</p>
        )}
        {p.ear.m.missing === true && <p className="rd-hint">{NO_EAR}</p>}
      </section>
    </div>
  );
}

/** A frequency, or a mark the detector made (given, or the one at the frequency): what it is, its
 * state, where it is covered, what is kept of it, Hear it and Add as a station (or Forget, for a
 * ghost), as its kind's rule offers them (the server's table). Where its kind asks first, one tick
 * serves both, with the kind's warning; where a fact rules them out, the fact is said in their
 * place. */
function FreqView(p: PanelProps & { mhz: number; mark?: Mark | null; want?: string | null }) {
  const shown = onDial(p.bands),
    h = p.heard.find((x) => near(x.mhz, p.mhz));
  const m = p.mark !== undefined ? p.mark : (p.marks.find((x) => sameSignal(x, p.mhz)) ?? null),
    look = m ? (p.looks[m.id] ?? null) : null;
  const b =
    (h?.band && p.bands.find((x) => x.id === h.band)) ||
    (m?.band && p.bands.find((x) => x.id === m.band)) ||
    bandAt(shown, p.mhz);
  // its kind of signal: as an address asked for it (#/radio/at/<mhz>/<kind>), else its band's
  const cls = b?.privacy || h?.privacy || m?.privacy || UNLISTED,
    mode = p.want ?? b?.mode ?? h?.mode ?? null;
  const k = keptAt(p, p.mhz);
  const live = shownLive(cls, p.policies),
    st = k && keptOf(p, k, live);
  const cover = coverOf(p.receivers, p.mhz, mode);
  // a name the person noted there counts too, on every kind of radio: their own
  const name = k?.name || (h && heardName(h)) || m?.name || p.noted?.(p.mhz) || null;
  // how far it is identified, in the server's words: its heading is its name only once the ladder
  // says what it is (confirmed, or looks like) and a name exists; a kept station keeps its own
  const lad = m?.ladder ?? h?.ladder ?? null;
  const named =
    !!lad && (lad.status.id === "confirmed" || lad.status.id === "looks_like") && !!name;
  const what = [
    b ? bandLabel(b) : "Not in a band",
    m ? kindWords(m.kind) : "",
    h || m ? `${markWord(cls, p.policies)} on the air` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const title =
    k?.name ||
    (lad
      ? named
        ? name!
        : "Found here"
      : name ||
        (look?.shape === "ghost"
          ? "Was on the air here"
          : m
            ? kindTitle(m.kind)
            : `Unnamed ${findNoun(p.mhz)}`));
  const f = fmtMhz(p.mhz, mode);
  // Add as a station: as its kind's rule offers it, never once kept; through the one Keep, which
  // asks its own tick where the kind asks first and answers a move's question itself
  // a signal to hear first (the server's listen_first): its note said, Hear it its one act
  const first = k ? null : listenFirst(h);
  const keepOn = !k && !first && !look?.dismiss && (!look || look.keep);
  const [ticked, setTicked] = useState<string | null>(null);
  // what Hear it and Keep still need, pointed at when pressed: the tick, or a receiver free
  const told = useTold();
  // the class at another frequency, as this panel takes it here: its band's, else the mark's there
  const classAt = (mhz: number) =>
    bandAt(shown, mhz)?.privacy ?? p.marks.find((x) => sameSignal(x, mhz))?.privacy ?? null;
  const fmtAt = (mhz: number) => fmtMhz(mhz, bandAt(shown, mhz)?.mode ?? mode);
  // and the name it knows there: a kept station's, else what was heard there
  const nameAt = (mhz: number) => keptAt(p, mhz)?.name || heardNameAt(p.heard, mhz);
  // Hear it: anything on the air now its kind's rule offers, where the server has an ear; the
  // server may ask for the tick where the settings didn't: then it is shown too
  const {
    tick: hearTick,
    warning,
    fact: hearFact,
    note: hearNote,
    hp,
    hv,
  } = hearHere({
    ear: p.ear,
    mhz: p.mhz,
    f,
    mode,
    name: name || null,
    cover: cover?.id ?? null,
    cls: b ? cls : null,
    policies: p.policies,
    receivers: p.receivers,
    jobs: p.jobs,
    ticked,
    classOf: classAt,
    fmt: fmtAt,
    nameAt,
  });
  const asks = hearTick;
  const facts = {
    ...factsAt(p, p.mhz, mode, cls, b ?? null, name || null),
    playing: hv?.state === "playing",
  };
  const offer = keepOn && keepOffered(facts),
    mark = offer ? keepMark(facts) : null;
  // what a fact rules out (no decoder: no sound, no words), said once in place of Hear it and Add
  const fact =
    !k && !look?.dismiss
      ? (hearFact ?? (keepOn ? keepRule(b ? cls : null, p.policies).fact : null))
      : null;
  // Listen for a moment (Hear it's tick, where it is shown, is the one it waits for), and what
  // adding it offers once speech was heard: said above Add, which takes its language
  const moment = useMoment(p.mhz, {
    says: asks ?? null,
    kind: hp.tickKind ?? null,
    ticked: !!asks && ticked === asks,
    tell: () => told.tell("rd-freq-tick"),
    warningOf: (c) => p.policies[c]?.warning ?? null,
  });
  const said = offer ? offerHere(moment.mo.answer, lad?.offer) : null;
  // only a sweep saw it and no receiver covers it: keeping it is what teaches its sound and name,
  // so Keep is the main button where it is offered, with Hear it beside it where it is offered;
  // Stay here (a free receiver moves there, measures its shape and, where it may, listens for a
  // moment: the ladder's stay_teaches says which) is a quiet link under them, or the one button
  // where neither is offered
  const stay = !!lad?.swept && !cover && !k && !look?.dismiss && (lad.rung ?? 0) < 4;
  const [staying, stayHere] = useStayHere(facts.free, p.mhz, p.onMove, () =>
    told.tell("rd-freq-free"),
  );
  const shapeLink = stay && (!!hv || offer);
  // no receiver free to take it: said under the buttons from the start, as a problem once pressed
  const noFree =
    (!!hv && hv.state !== "playing" && hearBlocked({ ...hp, paused: p.ear.paused }) === "free") ||
    (offer && !mark) ||
    (stay && !facts.free);
  const hearBtn = hv && (
    <HearButton
      {...hp}
      view={hv}
      onBlocked={(w) => told.tell(w === "tick" ? "rd-freq-tick" : "rd-freq-free")}
      secondary={stay && offer}
    />
  );
  const keepBtn = offer && (
    <Button
      variant={hv && !stay ? "secondary" : "primary"}
      icon="plus"
      data-act="keep"
      data-menu="Add as a station…"
      title={mark?.note === KEEP_PLAYING ? KEEP_PLAYING : undefined}
      onClick={() => (mark ? keepThrough(p, facts, undefined, said) : told.tell("rd-freq-free"))}
    >
      Add as a station…
    </Button>
  );
  // only noise here: the nearest station is selected and heard instead, and the panel's heading
  // (now its) takes the focus the button had
  const toNearest = (mhz: number, label: string | null) => {
    const nm = p.marks.find((x) => sameSignal(x, mhz)) ?? null,
      md = bandAt(shown, mhz)?.mode ?? mode;
    p.onSel(nm ? { t: "mark", id: nm.id, mhz: nm.mhz } : { t: "freq", mhz });
    p.ear.hear({ mhz, mode: md, acknowledge: null, label: earLabel(label, fmtMhz(mhz, md)) });
    requestAnimationFrame(() =>
      document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
    );
  };
  // its menu (CtxMenu.tsx): on its heading, or Shift+F10 on anything in it
  const ctx = ctxOn(() => markCtx(m ? `m${m.id}` : `${p.mhz}`, `${title}, ${f} MHz`));
  return (
    <div className="rd-fv" onKeyDown={ctx.onKeyDown}>
      <button
        type="button"
        className="rd-back"
        onClick={() => p.onSel(b ? { t: "band", id: b.id } : null)}
      >
        ← {b ? bandLabel(b) : "Back"}
      </button>
      <div className="rd-bhead">
        <h2 tabIndex={-1} {...ctx}>
          {title}
        </h2>
        <span className="num rd-mono" data-copy={`${f} MHz`} title={`${f} MHz`}>
          {mhzWords(p.mhz, mode, b?.id)}
        </span>
      </div>
      {lad ? <LadderRows lad={lad} /> : <p className="rd-what">{what}</p>}
      {first?.note && <p className="rd-what rd-first">{first.note}</p>}
      <RdsHere station={k?.id ?? null} ear={p.ear} mhz={p.mhz} />
      {look && <p className={`rd-mstate${look.isNew ? " new" : ""}`}>{look.words}</p>}
      <p className="rd-where">
        {cover ? `In ${rxName(cover.id)}'s window` : "No receiver is on it"}
      </p>
      {st && (
        <p className="rd-state">
          <Lamp state={LAMP[st.lamp]} />
          {st.words}
        </p>
      )}
      {/* while it plays, what is kept is said on the line that says you hear it */}
      {(k || !look?.dismiss) && !(hv?.state === "playing" && !k) && (
        <KeepLine text={keepText(cls, k ? "kept" : "hand", p.policies, p.retention)} />
      )}
      {/* a ghost: Hear it as anywhere (its frequency can still be tuned), and Forget it */}
      {look?.dismiss && (
        <div className="rd-actions">
          <Button
            variant="secondary"
            icon="close"
            data-act="forget"
            onClick={() => p.onForget(m!.id)}
          >
            Forget it
          </Button>
          <span className="rd-hint">It shows again if it comes back on the air.</span>
        </div>
      )}
      <div className="rd-block">
        {asks && (
          <ListenTick
            id="rd-freq-tick"
            says={asks}
            warning={warning}
            checked={ticked === asks}
            onChange={(on) => setTicked(on ? asks : null)}
            told={told}
          />
        )}
        {fact && <p className="rd-fact">{fact}</p>}
        {p.ear.m.missing === true && <p className="rd-hint">{NO_EAR}</p>}
        {said && <p className="rd-offer">{said.words}</p>}
        {(stay || hv || offer || k) && (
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
            {k && (
              <a className="rd-link" href={`#/s/${encodeURIComponent(k.id)}`}>
                Read
              </a>
            )}
            {!k && <SaveHere mhz={p.mhz} name={name || null} />}
          </div>
        )}
        {hv && <HearNotes notes={[hearNote, m?.hear_note ?? h?.hear_note]} />}
        {hv && <HearLines {...hp} view={hv} onMove={p.onMove} onNearest={toNearest} />}
        {offer && mark && mark.note !== KEEP_PLAYING && <p className="rd-hint">{mark.note}</p>}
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
            {facts.free && <> · {stayWords(facts.free)}</>}
          </p>
        ) : (
          stay && facts.free && <p className="rd-hint">{stayWords(facts.free)}</p>
        )}
        {!k && !look?.dismiss && !fact && <MomentLine {...moment} />}
        {noFree && (
          <NeedLine
            key={told.key("rd-freq-free")}
            need={{
              id: "rd-freq-free",
              say: noFreeWords(
                p.receivers.map((rx) => rx.id),
                p.jobs,
              ),
            }}
            told={told.is("rd-freq-free")}
          />
        )}
        {hv?.state === "playing" && p.ear.m.ear && (
          <TuneFold
            ear={p.ear}
            e={p.ear.m.ear}
            band={b ?? null}
            ticked={hp.tick === true ? (hp.tickKind ?? null) : null}
            label={earLabel(name || null, f)}
          />
        )}
      </div>
      {m && !k && !look?.dismiss && (
        // ignoring only stops its New: it stays on the scale and its ladder goes on
        <IgnoreLine m={m} />
      )}
      {lad && !k && (
        // the other finds: never a kept station's place (it has its own list, Kept)
        <OtherFinds
          items={lately(
            p.marks.filter(
              (x) =>
                !p.kept.some((kk) => p.keptMhz[kk.id] != null && sameSignal(x, p.keptMhz[kk.id])),
            ),
            m?.id ?? null,
            (x) => fmtAt(x.mhz),
          )}
          onShow={(id, mhz) => p.onSel({ t: "mark", id, mhz })}
        />
      )}
      {/* a name, tags and note, as in Caught: not added as a station (a station has its own name); the person's own, on any kind */}
      {!k && p.notes && p.onNoted && (
        <NoteBlock n={notedAt(p.notes, p.mhz)} f={f} onNoted={p.onNoted} />
      )}
    </div>
  );
}

/** Ignore under a find, and once ignored its way back: as the server answered last, until the
 * marks say so too. */
function IgnoreLine({ m }: { m: Mark }) {
  const [ignoredNow, setIgnoredNow] = useState<{ id: number; on: boolean } | null>(null);
  const ignored = ignoredNow?.id === m.id ? ignoredNow.on : m.ignored;
  const ignore = async (on: boolean) => {
    try {
      setIgnoredNow({ id: m.id, on: await ignoreMark(m.id, on) });
    } catch (e) {
      if (!waitsForTerms(e)) toast(e instanceof Error ? e.message : String(e), true);
    }
  };
  return (
    <p className="rd-hint rd-ign">
      {ignored ? (
        <>
          Ignored ·{" "}
          <button
            type="button"
            className="rd-link"
            data-act="unignore"
            onClick={() => void ignore(false)}
          >
            Stop ignoring it
          </button>
        </>
      ) : (
        <button
          type="button"
          className="rd-link"
          data-act="ignore"
          title="It stays on the scale, just not announced"
          onClick={() => void ignore(true)}
        >
          Ignore
        </button>
      )}
    </p>
  );
}

/** What a broadcast station here sends along with its sound (RDS): a kept station's while it
 * runs, else the ear's while it plays this frequency. */
function RdsHere({ station, ear, mhz }: { station: string | null; ear: EarApi; mhz: number }) {
  useTopics("status");
  return (
    <RdsBlock r={rdsHere(station ? S.live[station]?.rds : null, ear.m.ear, mhz, near)} mhz={mhz} />
  );
}

function RxView(p: PanelProps & { rx: RadioReceiver }) {
  const rx = p.rx,
    job = p.jobs[rx.id];
  return (
    <div>
      <div className="rd-bhead">
        <h2>Receiver {rxName(rx.id)}</h2>
        <span className="num rd-mono">{fmtRange(rx.span_mhz[0], rx.span_mhz[1])} MHz</span>
      </div>
      {job?.aside ? (
        <>
          <p className="rd-what">{job.aside.sentence}</p>
          <p className="rd-hint rd-block">{job.aside.next}</p>
        </>
      ) : job?.trouble ? (
        <>
          <p className="rd-what">
            <Lamp state="trouble" />
            {job.trouble.sentence}
          </p>
          <p className="rd-hint rd-block">{job.trouble.next}</p>
        </>
      ) : (
        <p className="rd-what">{job ? job.words[0].toUpperCase() + job.words.slice(1) : ""}.</p>
      )}
      {rx.covering && <p className="rd-hint rd-block">{coveringSentence(rx.covering)}</p>}
      {rx.stations.length > 0 && (
        <ul className="rd-kl">
          {rx.stations.map((s) => {
            const k = p.kept.find((x) => x.id === s.id),
              st = k ? keptOf(p, k) : null;
            return (
              <li key={s.id} className="rd-kli">
                <button
                  type="button"
                  className="rd-kli-b"
                  onClick={() => p.onSel({ t: "freq", mhz: s.mhz })}
                >
                  <span className="rd-kt">
                    <b>{s.name}</b>
                    <span className="num rd-mono">
                      {fmtMhz(s.mhz, bandAt(p.bands, s.mhz)?.mode)}
                    </span>
                  </span>
                  {st && (
                    <span className="rd-st">
                      <Lamp state={LAMP[st.lamp]} />
                      {st.words}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {!job?.movable && (
        <p className="rd-hint rd-block">
          {job?.aside
            ? "It can't be moved until you use it again."
            : job?.trouble
              ? "It can't be moved until it's back."
              : `It can't be moved while it is ${job?.words}.`}
        </p>
      )}
      {/* the same items as its menu (what it does now is said above) */}
      {p.rxActs && <RxActions id={rx.id} {...p.rxActs} skipNow />}
    </div>
  );
}

function KeptList(p: PanelProps) {
  const rows = p.kept.map((k) => ({ k, st: keptOf(p, k) }));
  const on = rows.filter((x) => x.st.lamp === "on").length,
    wait = rows.filter((x) => x.st.lamp === "wait").length,
    off = rows.length - on - wait;
  const sum = [on && `${on} on now`, wait && `${wait} waiting`, off && `${off} off`]
    .filter(Boolean)
    .join(" · ");
  return (
    <section aria-label="Your stations">
      <p className="rd-hint rd-ksum">{sum}</p>
      <ul className="rd-kl">
        {rows.map(({ k, st }) => {
          const mhz = p.keptMhz[k.id],
            mode = mhz != null ? bandAt(p.bands, mhz)?.mode : null;
          // a watch shows its band; one with neither a frequency nor a band is only a row, not a
          // button that does nothing
          const band =
            mhz == null && k.watch != null ? bandOfWatch({ watch: k.watch }, p.bands) : null;
          const sel: Sel =
            mhz != null ? { t: "freq", mhz, open: true } : band ? { t: "band", id: band.id } : null;
          const body = (
            <>
              <span className="rd-kt">
                <b>{k.name}</b>
                {mhz != null ? (
                  <span className="num rd-mono">{fmtMhz(mhz, mode)}</span>
                ) : (
                  band && <span className="rd-mono">{bandLabel(band)}</span>
                )}
              </span>
              <span className="rd-st">
                <Lamp state={LAMP[st.lamp]} />
                {st.words}
              </span>
            </>
          );
          return (
            <li key={k.id} className="rd-kli">
              {sel ? (
                <button type="button" className="rd-kli-b" onClick={() => p.onSel(sel)}>
                  {body}
                </button>
              ) : (
                <div className="rd-kli-b is-row">{body}</div>
              )}
              <a className="rd-link" href={`#/s/${encodeURIComponent(k.id)}`}>
                Read
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
