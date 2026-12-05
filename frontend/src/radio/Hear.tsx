// Hear it, in the Selected panel and the narrow list: a frequency heard live on whichever running
// receiver covers it, through the page's one player. The ear's state lives with the screen (useEar),
// since there is one for the whole Wavescribe; the panel (or the list) shows the button and what it
// says about the frequency selected. A server without the ear offers no Hear; nothing else changes.
import {
  type Dispatch,
  type ReactNode,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { Button, Lamp } from "../components/ui";
import { A, playSource, stopAudio } from "../lib/audio";
import { S, paused as isPaused } from "../lib/live";
import { on, useTopics } from "../lib/store";
import { parse, type RadioAt } from "../lib/router";
import { waitsForTerms } from "../lib/waitsForTerms";
import { RADIO_HASH } from "./caught";
import { ear as client, type Policies, type RadioReceiver } from "./data";
import {
  type Busy,
  busyWith,
  chooseSquelch,
  type Ear,
  hearBlocked,
  EAR0,
  EAR_SOURCE,
  earActions,
  earBusy,
  type EarClient,
  type EarRefusal,
  EAR_STOPPED,
  type EarEvent,
  type EarModel,
  type EarPlayer,
  earOf,
  earStep,
  type HearAsk,
  quietRefusal,
  type ScanReq,
  hearHint,
  hearRule,
  type HearView,
  hearView,
  openSquelch,
  PAUSED_WORDS,
  sameMhz,
} from "./ear";
import { type Rules, UNLISTED } from "./offers";
import type { Job } from "./words";

/** The ear's sound, through the page's one player: it plays /audio/ear.pcm as it plays a station
 * live, and whatever played before stops. Now playing (components/NowPlaying.tsx) shows it. */
export const earPlayer: EarPlayer = {
  start: (label, ask) => playSource(EAR_SOURCE, label, ask),
  stop() {
    if (A.playing === EAR_SOURCE) stopAudio();
  },
  playing: () => A.playing === EAR_SOURCE,
};

/** How often the ear is asked about while it plays or is asked for, in ms, where the status event
 * doesn't carry it. */
const EAR_MS = 1000;

export interface EarApi {
  m: EarModel;
  /** Listening is paused on this Wavescribe. */
  paused: boolean;
  /** Hear it: its refusal, or null where it plays. */
  hear: (req: HearAsk) => Promise<EarRefusal | null>;
  /** The same while the ear's sound plays here, which goes on as it is (earActions.retune). */
  retune: (req: HearAsk) => Promise<EarRefusal | null>;
  /** Hear whoever talks on a band's channels; stop going round (staying on the channel it is
   * on); skip a channel of it, or stop skipping it. */
  scan: (req: ScanReq) => Promise<void>;
  stay: () => Promise<void>;
  skip: (mhz: number, on: boolean) => Promise<void>;
  stop: () => void;
  /** Rendered once by the screen: it follows the page's sound and the status event, so the screen
   * itself re-renders only when the ear changes. */
  watch: ReactNode;
}

/** The ear, for the screen (earActions in ear.ts does the work): asked once whether the server has
 * one, then told by the status event, which carries it on the machine that has one; a server whose
 * status doesn't is asked about once a second while the ear plays or is asked for, only while the
 * page is visible. */
export function useEar(player: EarPlayer = earPlayer, server: EarClient = client): EarApi {
  const [m, dispatch] = useReducer(earStep, EAR0);
  const [paused, setPaused] = useState(isPaused);
  const [told, setTold] = useState(false);
  // a refusal waiting for the terms of use: their own panel asks for them, so Hear it is just as
  // it was, with nothing said of it here
  const acts = useMemo(
    () => earActions(server, player, (e) => dispatch(quietRefusal(e, waitsForTerms))),
    [server, player],
  );
  useEffect(() => {
    acts.ask();
  }, [acts]);
  // stopped from the bar or Stop Sound: nothing asked or refused is left behind
  useEffect(() => on(EAR_STOPPED, () => dispatch({ t: "stop" })), []);
  const busy = earBusy(m) && !told;
  useEffect(() => {
    if (!busy) return;
    const id = setInterval(() => {
      if (!document.hidden) acts.ask();
    }, EAR_MS);
    const wake = () => {
      if (!document.hidden) acts.ask();
    };
    document.addEventListener("visibilitychange", wake);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [busy, acts]);
  const watch = (
    <EarWatch
      player={player}
      acts={acts}
      dispatch={dispatch}
      onPaused={setPaused}
      onTold={setTold}
      mine={m.ear}
    />
  );
  return {
    m,
    paused,
    hear: acts.hear,
    retune: acts.retune,
    scan: acts.scan,
    stay: acts.stay,
    skip: acts.skip,
    stop: acts.stop,
    watch,
  };
}

/** What of the status event's ear the panel says: what it hears in words (the server holds each
 * a moment) and the station nearest, but not its level, which changes all the time; while it
 * hears whoever talks, who talks, which channels came alive and which are skipped, but not their
 * levels or the seconds. */
const keyOf = (e: Ear | null) =>
  JSON.stringify(
    e && [
      e.mhz,
      e.mode,
      e.receiver,
      e.kept,
      e.privacy,
      e.band,
      e.retention,
      e.stopped,
      e.hears,
      e.nearest_mark,
      e.scan && [
        e.scan.freqs_mhz.length,
        e.scan.mode,
        e.scan.holding_mhz,
        e.scan.locked_out_mhz,
        e.scan.hits,
      ],
      e.skipped,
    ],
  );
const earKey = (v: unknown) => keyOf(earOf(v));

/** Follows the page's sound, the status event's ear and the pause, telling the ear only what
 * changed: an end of the sound that wasn't Stop is looked into (earActions.soundEnded). */
function EarWatch(p: {
  player: EarPlayer;
  acts: ReturnType<typeof earActions>;
  dispatch: Dispatch<EarEvent>;
  onPaused: (on: boolean) => void;
  onTold: (on: boolean) => void;
  mine: Ear | null;
}) {
  useTopics("audio", "status");
  const { acts, dispatch } = p;
  const sound = p.player.playing(),
    paused = isPaused();
  const carries = !!S.status && "ear" in S.status,
    key = carries ? earKey(S.status!.ear) : null;
  const was = useRef(sound);
  useEffect(() => {
    if (sound === was.current) return;
    was.current = sound;
    dispatch({ t: "sound", on: sound });
    if (!sound) acts.soundEnded();
  }, [sound, acts, dispatch]);
  useEffect(() => {
    if (key != null) acts.told(earOf(S.status?.ear));
  }, [key, acts]);
  // an answer that came after the status event had already said more of the same ear (what it
  // hears): the status event's, once, so the panel and the bar say the same
  const mine = keyOf(p.mine),
    told = carries ? earOf(S.status!.ear) : null,
    same = !!(told && p.mine && sameMhz(told.mhz, p.mine.mhz));
  useEffect(() => {
    if (key != null && same && key !== mine) acts.told(earOf(S.status?.ear));
  }, [mine]);
  useEffect(() => p.onPaused(paused), [paused, p.onPaused]);
  useEffect(() => p.onTold(carries), [carries, p.onTold]);
  return null;
}

export interface HearProps {
  ear: EarApi;
  mhz: number;
  /** It in words, as the panel writes it ("94.1"). */
  f: string;
  mode: string | null;
  /** Its name, for what the page says plays. */
  name: string | null;
  /** The person's tick, where its kind asks first; null where it doesn't ask. */
  tick: boolean | null;
  /** The kind whose sentence the tick is shown with: all it confirms. */
  tickKind?: string | null;
  /** Each kind's rule (offers.ts), for the station nearest. */
  rules?: Rules | null;
  /** A receiver covering it now, and whether one could go there. */
  cover: string | null;
  reachable: boolean;
  /** What keeps a receiver from taking Hear: a scan, the hand tuner, or its trouble. */
  busy: (rx: string) => Busy | null;
  /** The class of radio at a frequency as the page knows it, and a frequency in words: for the
   * station nearest, offered while the ear hears only noise. */
  classOf?: (mhz: number) => string | null | undefined;
  fmt?: (mhz: number) => string;
  nameAt?: (mhz: number) => string | null | undefined;
}

/** What the panel says about the frequency with the ear, given the state now. */
export const hearOf = (p: HearProps): HearView =>
  hearView(p.ear.m, p.mhz, p.f, {
    paused: p.ear.paused,
    cover: p.cover,
    busy: p.busy,
    classOf: p.classOf,
    fmt: p.fmt,
    nameAt: p.nameAt,
    rules: p.rules,
  });

/** Hear it at a frequency, as the panel and the narrow list both offer it: where its kind may be
 * heard (the server's table: never where a fact rules it out, `fact` then says it), where the
 * server has an ear, a frequency that was only once on the air too; the tick first where its
 * kind waits for one, or where the server asked for it there (`tick`: the server's sentence to
 * confirm, else null; `warning`, the kind's, beside it); any free or movable receiver may be
 * offered to go there. `cls` is its band's class, null off the band plan. `hv` is null where
 * nothing is offered. */
export function hearHere(
  o: Omit<HearProps, "tick" | "reachable" | "busy"> & {
    cls: string | null;
    policies: Policies;
    receivers: readonly RadioReceiver[];
    jobs: Record<string, Job>;
    /** The sentence the person ticked: a tick holds only for the sentence it was given to. */
    ticked: string | null;
  },
): {
  tick: string | null;
  warning: string | null;
  fact: string | null;
  /** The server's note beside Hear it (digital radio: what it will sound like). */
  note: string | null;
  hp: HearProps;
  hv: HearView | null;
} {
  const rule = hearRule(o.cls, o.policies);
  const on = rule.offer && o.ear.m.missing === false;
  const r = o.ear.m.refusal,
    asked = r?.code === "acknowledge" && sameMhz(r.mhz, o.mhz) ? (r.says ?? null) : null,
    ruled = o.cls ?? UNLISTED;
  // the server asking for another kind than the rule's: its sentence, so a tick confirms that one
  const theirs = asked && r?.kind && r.kind !== ruled ? r.kind : null;
  const tick = on ? (theirs ? asked : (rule.tick ?? asked)) : null;
  const tickKind = !tick ? null : rule.tick && !theirs ? ruled : (r?.kind ?? null);
  const hp: HearProps = {
    ear: o.ear,
    mhz: o.mhz,
    f: o.f,
    mode: o.mode,
    name: o.name,
    tick: tick ? o.ticked === tick : null,
    tickKind,
    cover: o.cover,
    reachable: o.receivers.some((rx) => o.jobs[rx.id]?.free || o.jobs[rx.id]?.movable),
    busy: (rx) => busyWith(o.jobs[rx]),
    classOf: o.classOf,
    fmt: o.fmt,
    nameAt: o.nameAt,
    rules: o.policies,
  };
  const warning = !tick
    ? null
    : theirs
      ? (o.policies[theirs]?.warning ?? null)
      : (rule.warning ?? o.policies[ruled]?.warning ?? null);
  return { tick, warning, fact: rule.fact, note: rule.note, hp, hv: on ? hearOf(hp) : null };
}

/** An address that opens Radio at a frequency (#/radio/at/<mhz>[/<kind>], lib/router.ts): `show`
 * is called once each time one is arrived at, once the radio view is there (`ready`). `leave`,
 * told whether that frequency is still the one shown, puts #/radio in its place once it isn't
 * (without a step in the history), so the same link shows it again; `mhz` is the one arrived at,
 * while it is shown. */
export function useArrival(hash: string, ready: boolean, show: (at: RadioAt) => void) {
  const shown = useRef<number | null>(null);
  const [, bump] = useState(0);
  const route = parse(hash),
    at = route.kind === "radio" ? (route.at ?? null) : null;
  useEffect(() => {
    if (!ready || !at) return;
    shown.current = at.mhz;
    show(at);
  }, [hash, ready]);
  return {
    mhz: () => shown.current,
    /** The address is left for `to` once what it showed is no longer selected (Radio, or Events
     * where the map shows that). */
    leave(still: boolean, to: string = RADIO_HASH) {
      if (shown.current == null || still) return;
      shown.current = null;
      if (location.hash.startsWith(AT_PREFIX)) {
        history.replaceState(history.state, "", to);
        bump((n) => n + 1);
      }
    },
  };
}
const AT_PREFIX = "#/radio/at/";

/** The focus on Hear it inside `root` once it shows (the ear may not have answered yet: a few
 * frames are waited for); where its kind asks first, on the tick before it; else on `fallback`.
 * Called once what was arrived at is on the page. */
export function focusHear(root: string, fallback: string, frames = 45) {
  const hear = Array.from(document.querySelectorAll<HTMLButtonElement>(`${root} button`)).find(
    (b) => b.textContent?.trim().startsWith("Hear it"),
  );
  // where its kind asks first and the tick isn't given, the tick first
  const tick = hear
    ?.closest(".rd-block")
    ?.querySelector<HTMLInputElement>("input[type=checkbox]:not(:checked)");
  if (hear && !hear.disabled && !tick) return hear.focus();
  if (tick) return tick.focus();
  if (frames > 0) return void requestAnimationFrame(() => focusHear(root, fallback, frames - 1));
  document.querySelector<HTMLElement>(fallback)?.focus();
}

/** Hear it, or Stop while it plays here. Never greyed out for a tick not given or a receiver not
 * free: pressed then, `onBlocked` points at what it needs; greyed only where the line under it
 * says why. */
export function HearButton(
  p: HearProps & {
    view: HearView;
    onBlocked?: (why: "tick" | "free") => void;
    secondary?: boolean;
  },
) {
  const v = p.view;
  if (v.state === "playing")
    return (
      <Button variant="secondary" icon="stop" data-act="stop" onClick={p.ear.stop}>
        Stop
      </Button>
    );
  const why = hearBlocked({ ...p, paused: p.ear.paused });
  const blocked = why === "tick" || why === "free" ? why : null,
    onBlocked = p.onBlocked;
  const point = blocked && onBlocked ? () => onBlocked(blocked) : undefined;
  return (
    <Button
      variant={p.secondary ? "secondary" : "primary"}
      icon="speaker"
      data-act="hear"
      busy={v.state === "opening"}
      disabled={why === "said" || (why != null && !point)}
      onClick={() => {
        if (point) return point();
        // a new listen: no squelch chosen yet, the band's own
        chooseSquelch(null);
        void p.ear.hear({
          mhz: p.mhz,
          mode: p.mode,
          acknowledge: p.tick === true ? (p.tickKind ?? null) : null,
          label: p.name ? `${p.name} · ${p.f} MHz` : `${p.f} MHz`,
        });
      }}
    >
      Hear it
    </Button>
  );
}

/** The notes beside Hear it (its kind's, the find's), each said once. */
export function HearNotes({ notes }: { notes: (string | null | undefined)[] }) {
  return [...new Set(notes)].filter(Boolean).map((n) => (
    <p key={n} className="rd-hint rd-hear-note">
      {n}
    </p>
  ));
}

/** What the ear says about the frequency: playing (with what it hears, where worth saying, and
 * what is kept of it), why it stopped or wasn't started (a receiver goes there by itself where one
 * can), or the nearest station while it hears only noise; else, before it is pressed, which
 * receiver it would ride. Its sentences are told to a screen reader as they change. */
export function HearLines(
  p: HearProps & {
    view: HearView;
    onMove?: (rx: string, mhz: number) => Promise<boolean>;
    onNearest?: (mhz: number, name: string | null) => void;
  },
) {
  const v = p.view;
  // the squelch keeps it quiet: the server's sentence, and one press to open it
  const pe = p.ear.m.ear,
    quiet = v.state === "playing" && pe?.squelch_words && sameMhz(pe.mhz, p.mhz) ? pe : null,
    opens = quiet?.squelch_lowest_db != null;
  const lamp =
    v.state === "playing"
      ? "speech"
      : v.state === "opening" || v.state === "idle"
        ? null
        : "trouble";
  const hint =
    v.state === "idle"
      ? p.ear.paused
        ? PAUSED_WORDS
        : hearHint(p.cover, p.reachable, p.cover ? p.busy(p.cover) : null)
      : null;
  return (
    <>
      <div role="status" className="rd-hear">
        {v.words && (
          <p className={`rd-hear-l s-${v.state}`}>
            {lamp && <Lamp state={lamp} />}
            <span>
              {v.words}
              {v.kept && <span className="rd-hear-k"> {v.kept}</span>}
              {v.hears && <span className="rd-hear-q"> {v.hears}</span>}
              {v.note && <span className="rd-hear-q"> {v.note}</span>}
            </span>
          </p>
        )}
      </div>
      {quiet && (
        <div className="rd-actions">
          <p className="rd-hint rd-squelch">{quiet.squelch_words}</p>
          {opens && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                void openSquelch(
                  p.ear.retune,
                  quiet,
                  p.name ? `${p.name} · ${p.f} MHz` : `${p.f} MHz`,
                  p.tick === true ? (p.tickKind ?? null) : null,
                )
              }
            >
              Open the squelch
            </Button>
          )}
        </div>
      )}
      {v.nearest && p.onNearest && (
        <div className="rd-actions">
          <Button
            variant="secondary"
            size="sm"
            icon="speaker"
            onClick={() => p.onNearest!(v.nearest!.mhz, v.nearest!.name)}
            title={`Hear ${v.nearest.name ? `${v.nearest.name} on ` : ""}${p.fmt ? p.fmt(v.nearest.mhz) : v.nearest.mhz} MHz instead`}
          >
            {v.nearest.words}
          </Button>
        </div>
      )}
      {hint && <p className="rd-hint">{hint}</p>}
    </>
  );
}
