// The station list: every station as a channel on the receiver's rack, with its lamp, its level on
// a printed scale, Start for the ones that are off and a menu for the rest. Clicking a station reads
// it; the + beside it (or a click with Shift) adds it as a further column; the orange pointer marks
// the stations on screen. Each one's ⋯ opens its card, which plays it. "Edit list" chooses which
// stations this device shows; Add a station asks whether it comes from the internet or the radio.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { A } from "../lib/audio";
import { CAUGHT, caughtFeed } from "../lib/caught";
import { pick, shownLang } from "../lib/lang";
import { placeRows } from "../lib/hold";
import { S, paused, pressStart, running, startStation, startThere } from "../lib/live";
import { P, setPrefs, visible } from "../lib/prefs";
import { MAX_COLS, go, parse, setCols, useHash } from "../lib/router";
import { levelOf, noText, stateOf } from "../lib/station";
import { useTopics } from "../lib/store";
import type { Station } from "../lib/types";
import { V } from "../lib/view";
import { Icon } from "../components/Icon";
import { inputMark } from "../lib/inputs";
import { InputMark } from "./InputMark";
import { Lamp, cx } from "../components/ui";
import { lastTextAgo, spoken } from "./Column";
import { held, hold, letGo } from "./held";
import { noteRunning, waits } from "./pause";
import { StationMenu, useCardAsk } from "./StationMenu";
import { T } from "./strings";
import { ready, whenReady } from "./ready";
import { withInaudible } from "./text";
import { AddStation } from "../shell/places";

// Whether the off list is open is this browser's choice, remembered.
const OFF_KEY = "wavescribe.rack.off";
function offOpen(): boolean {
  try {
    return localStorage.getItem(OFF_KEY) !== "closed";
  } catch {
    return true;
  }
}

/** Reads a station alone, or with `beside` adds it as a further column (or takes it away). */
function read(id: string, beside: boolean) {
  if (!beside) return setCols([id]);
  const now = V.shown;
  if (now.includes(id)) setCols(now.filter((x) => x !== id));
  else setCols([...now, id].slice(-MAX_COLS));
}

/** Shows or hides a station on this device; it keeps running either way. */
export function showHere(id: string, show: boolean) {
  setPrefs({ hidden: show ? P.hidden.filter((x) => x !== id) : [...P.hidden, id] });
}

/** What the station list says when no station is running. With none at all, the reading area
 * beside it has the ways to a first one (FirstScreen), so the list only says so. */
export function NoneRunning({ off }: { off: number }) {
  if (paused() && S.stations.length) return <>{T.pausedShort}</>;
  if (!S.stations.length) return <>{S.manage ? T.noStationsYet : T.noStationsReader}</>;
  if (!off) return <>{T.allHidden}</>;
  return <>{S.canControl ? T.noneRunning : T.noStationsReader}</>;
}

export function Rack() {
  useTopics("state", "status", "prefs", "shown", "conn", "audio", "held");
  const route = parse(useHash());
  const [editing, setEditing] = useState(false);
  // Live: sending now. A station that is down or still connecting is listed, not counted. A
  // station just started keeps its row among the stopped ones for a moment (held.ts); the counts
  // say what runs all the same.
  const { on, off, live, stopped } = placeRows(
    S.stations.filter((s) => visible(s.id)),
    running,
    (id) => !!S.live[id]?.connected,
    (id) => held.has(id),
  );
  // While paused, the stations that start again on resume are listed apart from those stopped.
  noteRunning();
  const waiting = paused() ? off.filter((s) => waits(s.id)) : [];
  const rest = waiting.length ? off.filter((s) => !waiting.includes(s)) : off;
  const stale = S.conn !== "live";
  const canEdit = S.stations.length > 1 || P.hidden.length > 0;
  if (editing) {
    return (
      <nav className="rack" aria-label={T.stations}>
        <EditList done={() => setEditing(false)} />
      </nav>
    );
  }
  return (
    <nav
      className={cx("rack", stale && "is-stale")}
      aria-label={T.stations}
      onPointerMove={() => held.stir()}
      onPointerLeave={(e) => {
        if (e.pointerType === "mouse") letGo();
      }}
    >
      <button
        type="button"
        className="rack-all"
        aria-pressed={route.kind === "live"}
        title={T.allLiveHint}
        onClick={() => go("#/")}
        aria-keyshortcuts="0"
        aria-label={`${T.allLive}, ${live} live`}
      >
        <Icon name="columns" />
        <span>{T.allLive}</span>
        <span className="rack-count num" aria-hidden="true">
          {live}
        </span>
      </button>
      <ol className="rack-list">
        {on.map((st, i) => (
          <Channel key={st.id} st={st} n={i + 1} shown={V.shown.includes(st.id)} stale={stale} />
        ))}
        {!on.length && off.length === stopped && S.loaded && (
          <li className="rack-empty">
            <NoneRunning off={off.length} />
          </li>
        )}
      </ol>
      {S.manage ? <CaughtLink /> : <CaughtRow shown={V.shown.includes(CAUGHT)} />}
      {waiting.length > 0 && <OffStations off={waiting} stopped={waiting.length} waiting />}
      {rest.length > 0 && <OffStations off={rest} stopped={stopped - waiting.length} />}
      {(S.manage || canEdit) && (
        <div className="rack-foot">
          {S.manage && <AddStation className="rack-foot-btn" up />}
          {canEdit && (
            <button
              type="button"
              className="rack-foot-btn"
              onClick={() => setEditing(true)}
              title={T.editListHint}
            >
              <Icon name="eye" />
              {T.editList}
            </button>
          )}
        </div>
      )}
    </nav>
  );
}

/** Which stations this device shows. Hidden ones keep running for everyone else. */
function EditList({ done }: { done: () => void }) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  return (
    <>
      <div className="rack-edit-head">
        <p id="rack-edit-h">{T.showHere}</p>
        <button type="button" className="rack-foot-btn" onClick={done}>
          <Icon name="check" />
          {T.done}
        </button>
      </div>
      <ul className="rack-list rack-edit" aria-labelledby="rack-edit-h">
        {S.stations.map((st, i) => {
          const on = visible(st.id);
          return (
            <li key={st.id}>
              <button
                ref={i === 0 ? first : undefined}
                type="button"
                className={cx("rack-edit-row", !on && "is-hidden")}
                aria-pressed={on}
                onClick={() => showHere(st.id, !on)}
              >
                <Icon name={on ? "eye" : "eyeOff"} />
                <span className="ch-title" dir="auto">
                  {st.name}
                </span>
                <span className="rack-edit-state">{on ? T.shown : T.hidden}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className="rack-empty">{T.hiddenNote}</p>
    </>
  );
}

/** A row's peek at its last lines: shown a moment after the pointer or the focus comes, gone
 * as it leaves. */
function usePeek() {
  const [peek, setPeek] = useState(false);
  const timer = useRef(0);
  const show = () => {
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setPeek(true), 380);
  };
  const hide = () => {
    clearTimeout(timer.current);
    setPeek(false);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  return { peek, show, hide };
}

function Channel({
  st,
  n,
  shown,
  stale,
}: {
  st: Station;
  n: number;
  shown: boolean;
  stale: boolean;
}) {
  const state = stateOf(st.id);
  const mark = inputMark(st);
  const level = stale ? 0 : levelOf(st.id);
  const playing = A.playing === st.id;
  // A lit lamp already says "speech"; the word appears only for the states a lamp can't name.
  const word = stale ? T.reconnecting : state.lamp === "speech" ? null : state.label;
  const ref = useRef<HTMLButtonElement>(null);
  const { peek, show, hide } = usePeek();
  const card = useCardAsk(); // a secondary click on the row opens its card, as its ⋯ does
  return (
    <li
      className={cx("ch", shown && "is-shown", playing && "is-playing")}
      onPointerEnter={show}
      onPointerLeave={hide}
    >
      <button
        ref={ref}
        type="button"
        className="ch-main"
        aria-pressed={shown}
        onFocus={show}
        onBlur={hide}
        {...card.context}
        onClick={(e) => {
          hide();
          read(st.id, e.altKey || e.metaKey || e.shiftKey);
        }}
        aria-keyshortcuts={n <= 9 ? String(n) : undefined}
        aria-label={`${st.name}${mark ? `, ${mark.name}` : ""}, ${spoken(st)}, ${stale ? "unknown" : state.label}${shown ? ", shown" : ""}`}
      >
        <span className="ch-name">
          <Lamp state={stale ? "off" : state.lamp} onBand />
          <span className="ch-title" dir="auto">
            {st.name}
          </span>
          <InputMark st={st} />
        </span>
        <span className="ch-sub">
          <span>{spoken(st)}</span>
          {word && (
            <span
              className={cx(state.lamp === "trouble" && "is-trouble")}
              title={state.detail || undefined}
            >
              {word}
            </span>
          )}
        </span>
        <span
          className="ticks"
          style={{ "--lv": level.toFixed(3) } as React.CSSProperties}
          aria-hidden="true"
        >
          <span className="ticks-lit" />
        </span>
      </button>
      <span className="ch-actions">
        {playing && (
          <span className="ch-playing" title={T.playingNow}>
            <Icon name="speaker" />
            <span className="sr-only">{T.playingNow}</span>
          </span>
        )}
        {st.listen_only_run && S.canControl && (
          <button
            type="button"
            className="btn btn-band btn-sm btn-icon ch-btn"
            onClick={() => startStation(st.id)}
            aria-label={T.startWriting(st.name)}
            title={T.startWriting(st.name)}
          >
            <Icon name="power" />
          </button>
        )}
        {(!shown || V.shown.length > 1) && !st.listen_only_run && (
          <button
            type="button"
            className="btn btn-band btn-sm btn-icon ch-btn ch-add"
            onClick={() => read(st.id, true)}
            aria-label={shown ? T.closeColumn(st.name) : T.readBeside(st.name)}
            title={shown ? T.closeColumn(st.name) : T.readBeside(st.name)}
          >
            <Icon name={shown ? "close" : "plus"} />
          </button>
        )}
        <StationMenu st={st} side ask={card.ask} />
      </span>
      {peek && !shown && <Peek st={st} anchor={ref} />}
    </li>
  );
}

/** Caught on the air (lib/caught.ts): one row, read like a station's, while it has lines or is
 * on screen. Nothing runs there, so it has no lamp, level or menu: its mark says it is radio. */
function CaughtRow({ shown }: { shown: boolean }) {
  useTopics(`utt:${CAUGHT}`, "prefs");
  const ref = useRef<HTMLButtonElement>(null);
  const [peek, setPeek] = useState(false);
  const timer = useRef(0);
  const show = () => {
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setPeek(true), 380);
  };
  const hide = () => {
    clearTimeout(timer.current);
    setPeek(false);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  if (!S.utts[CAUGHT]?.length && !shown) return null;
  const st = caughtFeed(T.caught, P.lang);
  const last = lastTextAgo(CAUGHT);
  return (
    <ul className="rack-list rack-caught">
      <li
        className={cx("ch", "ch-caught", shown && "is-shown")}
        onPointerEnter={show}
        onPointerLeave={hide}
      >
        <button
          ref={ref}
          type="button"
          className="ch-main"
          aria-pressed={shown}
          onFocus={show}
          onBlur={hide}
          onClick={(e) => {
            hide();
            read(CAUGHT, e.altKey || e.metaKey || e.shiftKey);
          }}
          aria-label={`${st.name}, ${T.caughtSub}${last ? `, ${T.lastText(last)}` : ""}${shown ? ", shown" : ""}`}
        >
          <span className="ch-name">
            <Icon name="antenna" size={12} className="ch-mark" />
            <span className="ch-title">{st.name}</span>
          </span>
          <span className="ch-sub">
            <span>{T.caughtSub}</span>
            {last && <span className="num">{T.caughtAgo(last)}</span>}
          </span>
        </button>
        <span className="ch-actions">
          {(!shown || V.shown.length > 1) && (
            <button
              type="button"
              className="btn btn-band btn-sm btn-icon ch-btn ch-add"
              onClick={() => read(CAUGHT, true)}
              aria-label={shown ? T.closeColumn(st.name) : T.readBeside(st.name)}
              title={shown ? T.closeColumn(st.name) : T.readBeside(st.name)}
            >
              <Icon name={shown ? "close" : "plus"} />
            </button>
          )}
        </span>
        {peek && !shown && <Peek st={st} anchor={ref} />}
      </li>
    </ul>
  );
}

/** On the Wavescribe machine, what was caught on the air lives in Radio · Caught: the rail says how
 * much today and leads there. Another device reads it as a column (CaughtRow). */
function CaughtLink() {
  useTopics(`utt:${CAUGHT}`);
  const all = S.utts[CAUGHT];
  if (!all?.length) return null;
  const today = caughtToday(all.map((u) => u.t_start));
  return (
    <a className="rack-caught-link" href="#/radio/caught">
      <Icon name="antenna" size={14} />
      <span>{T.caughtLink(today)}</span>
    </a>
  );
}

/** How many of these times fall on today, here. */
export function caughtToday(times: readonly (number | null)[], now = new Date()): number {
  const day = now.toDateString();
  return times.filter((t) => t != null && new Date(t * 1000).toDateString() === day).length;
}

/** What a station not on screen is saying now, beside its row. */
function Peek({ st, anchor }: { st: Station; anchor: React.RefObject<HTMLButtonElement | null> }) {
  useTopics(`utt:${st.id}`);
  const box = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: -9999, top: 0 });
  useLayoutEffect(() => {
    const r = anchor.current?.closest(".ch")?.getBoundingClientRect();
    const h = box.current?.offsetHeight ?? 120;
    if (r) setPos({ left: r.right + 8, top: Math.max(8, Math.min(innerHeight - h - 8, r.top)) });
  }, [anchor]);
  const shown = shownLang(st, P.lang);
  const lines = (S.utts[st.id] || [])
    .slice(-3)
    .map((u) => pick(u, st, shown))
    .filter(([, , s]) => s !== "pending");
  const last = lastTextAgo(st.id);
  return (
    <div ref={box} className="pop peek" style={{ left: pos.left, top: pos.top }} role="tooltip">
      {lines.length ? (
        <p className="peek-text" dir="auto">
          {lines.map(([text, lang], i) => (
            <span key={i} lang={lang}>
              {withInaudible(text)}{" "}
            </span>
          ))}
        </p>
      ) : (
        <p className="peek-text is-empty">
          {noText(st) ? T.noTextYet : st.transcribe === false ? T.listenOnly : T.waiting}
        </p>
      )}
      <p className="peek-meta">
        {last ? `${T.lastText(last)} · ` : ""}
        {T.peekHint}
      </p>
    </div>
  );
}

/** `off`: the rows listed here; `stopped`: how many of them aren't running (a station just
 * started keeps its row for a moment). */
function OffStations({
  off,
  stopped,
  waiting,
}: {
  off: Station[];
  stopped: number;
  waiting?: boolean;
}) {
  const [open, setOpenState] = useState(offOpen);
  const setOpen = (v: boolean) => {
    setOpenState(v);
    try {
      localStorage.setItem(OFF_KEY, v ? "open" : "closed");
    } catch {
      /* private mode: not remembered */
    }
  };
  return (
    <section className="rack-off" aria-label={waiting ? T.pausedHead : T.notRunning}>
      <button
        type="button"
        className="rack-head"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        aria-label={`${waiting ? T.pausedHead : T.notRunning}: ${stopped}`}
      >
        <Icon name="right" className="rack-chev" />
        {waiting ? T.pausedHead : T.off}
        <span className="rack-count num" aria-hidden="true">
          {stopped}
        </span>
      </button>
      {open && (
        <ol className="rack-list">
          {off.map((st) => {
            const shown = V.shown.includes(st.id);
            // Paused: these start on resume anyway; any other is set to start then (On resume).
            const startable = !waiting && S.canControl && st.available && !st.disabled;
            const later = paused();
            const started = running(st.id); // held in place after a start from here
            const state = started ? stateOf(st.id) : null;
            const away = !st.disabled && st.out_of_reach;
            // Out of reach, on this machine: Start opens its column, where the move is pressed.
            const there = S.manage && !!away && !!st.device && st.reach_center_mhz != null;
            const word = away
              ? T.outOfReach
              : !st.available
                ? T.unavailable
                : state
                  ? state.label
                  : noText(st)
                    ? T.noText
                    : null;
            return (
              <li key={st.id} className={cx("ch", "ch-off", shown && "is-shown")}>
                <button
                  type="button"
                  className="ch-main"
                  aria-pressed={shown}
                  onClick={(e) => read(st.id, e.altKey || e.metaKey || e.shiftKey)}
                  title={st.available ? undefined : st.reason || T.unavailable}
                  aria-label={`${st.name}, ${spoken(st)}, ${state ? state.label : st.available ? T.off.toLowerCase() : away ? T.outOfReach : T.unavailable}${shown ? ", shown" : ""}`}
                >
                  <span className="ch-name">
                    <Lamp state={state ? state.lamp : "off"} onBand />
                    <span className="ch-title" dir="auto">
                      {st.name}
                    </span>
                  </span>
                  <span className="ch-sub">
                    {/* Paused, On resume is wider than Start: the language gives way rather than show cut. */}
                    {!(later && (startable || there) && !started) && <span>{spoken(st)}</span>}
                    {word && <span className={cx(away && "is-trouble")}>{word}</span>}
                  </span>
                </button>
                {(startable || there) && !started && (
                  <span className="ch-actions">
                    <button
                      type="button"
                      className="btn btn-band btn-sm ch-btn ch-start"
                      aria-disabled={!ready() || undefined}
                      onClick={whenReady(() => {
                        hold(st.id);
                        if (!there) pressStart(st.id);
                        else {
                          startThere(st.id);
                          read(st.id, false);
                        }
                      })}
                      aria-label={
                        later
                          ? `${T.startStation(st.name)}: ${T.onResumeHint}`
                          : T.startStation(st.name)
                      }
                      title={!ready() ? T.stillStarting : later ? T.onResumeHint : undefined}
                    >
                      <Icon name="power" />
                      {later ? T.onResume : T.start}
                    </button>
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
