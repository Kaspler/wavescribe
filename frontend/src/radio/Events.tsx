// Radio · Events (eventMap.ts): the map side of Caught. Beside the map, in place of the receivers'
// lanes and funnels: one row per band where something happened, at its band's height on the
// scale, time running to "now" at the scale, a dot for each catch Caught lists and a diamond for
// each alert from a kept station; where the server keeps what happened (GET
// /api/manage/radio/events), also what was said where its words aren't kept (grey: when, not
// what), seen, written by a kept station (a bar) and overloaded, and the receivers' troubles along
// the foot.
// In the narrow list, the same rows with a small timeline each, above Caught's list. One choice
// for the map and the list: a dot chosen shows its catches in Caught, a catch chosen there lights
// its dot and row; anything else opens a small card pointing to its own home. Choosing only
// shows: nothing moves and nothing sounds.
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "../components/ui";
import { Icon } from "../components/Icon";
import { fetchRead } from "../lib/auth";
import { useTopics } from "../lib/store";
import { kindName, openNow } from "../lib/kinds";
import { S } from "../lib/live";
import { hm, whenLabel } from "../lib/time";
import type { Alert } from "../lib/types";
import { goToLine } from "../lib/view";
import { alertList, human } from "../reading/Alerts";
import { onDial } from "../manage/dial";
import type { Band } from "../manage/bands";
import type { CaughtData } from "./CaughtList";
import { type KeptStation, radioEvents, type RadioReceiver } from "./data";
import {
  alertEvents,
  axisTicks,
  caughtEvents,
  choose,
  type Cluster,
  clusterWords,
  countWords,
  type Ev,
  type EvKind,
  type EvRow,
  eventRows,
  type EvSel,
  isChosen,
  type MapMode,
  memoryWords,
  nextDot,
  placesOf,
  rangeWord,
  rowMarks,
  type RxSpan,
  rxSpanWords,
  rxTrouble,
  serverEvents,
  stationPlaces,
} from "./eventMap";
import { SETUP_HASH } from "./none";
import { useSize, usePoll } from "./hooks";
import { layout1D, type Ruler, type Span } from "./scale";
import { fmtMhz, rxName } from "./words";
import { nearestLine } from "./links";

/** The ranges Events offers: the same as Caught's How far back, which it shares. */
const RANGE: [number, string][] = [
  [1, "Hour"],
  [24, "Day"],
  [168, "Week"],
];
/** Each row's height: rows never come closer than this, however close their bands are. */
const ROW = 30;
/** Dots closer than this on the time axis become one. */
const NEAR = 12;
/** How often what happened is asked for while Events shows. */
const EVENTS_MS = 10000;

const reduced = () =>
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** What happened, for the map and the narrow list alike: the catches Caught lists (its filters and
 * range), and the server's record of the rest where it keeps one, else the alerts from kept
 * stations the page holds; in the band Caught's filter chose, where it chose one; the rows they
 * make, and the one choice. `on`: only while something shows them. */
export function useEvents({
  on,
  caught,
  kept,
  receivers,
  bands,
  now,
}: {
  on: boolean;
  caught: CaughtData;
  kept: readonly KeptStation[];
  receivers: readonly RadioReceiver[];
  bands: readonly Band[];
  now: number;
}) {
  useTopics("alerts");
  const hours = caught.hours;
  const shown = useMemo(() => onDial([...bands]), [bands]);
  const alerts = alertList().list;
  // the server's record, asked again at once when the range changes; an answer for another range
  // than the one chosen waits for the next. A server that keeps none is not asked again until the
  // page is opened anew.
  const [none, setNone] = useState(false);
  const srv = usePoll(
    async () => {
      const a = await radioEvents(hours);
      if (!a) setNone(true);
      return a;
    },
    EVENTS_MS,
    on && !none,
  );
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (on && !none) void srv.reload().then(() => srv.reload());
  }, [hours]);
  const ans =
    srv.data && Math.abs(srv.data.until - srv.data.since - hours * 3600) < 600 ? srv.data : null;
  const fromSrv = useMemo(() => (ans ? serverEvents(ans, shown) : null), [ans, shown]);
  const evs: Ev[] = useMemo(() => {
    if (!on) return [];
    const places = stationPlaces(kept, receivers, shown);
    // an alert's row, where the server has no events to say: a kind that may be heard now
    const open = (row: string) => {
      const b = shown.find((x) => x.id === row);
      return !b || openNow(S.kindRules, b.privacy, "hear");
    };
    const rest = fromSrv
      ? fromSrv.evs
      : alertEvents(alerts, (id) => places[id] ?? null, shown, hours, now, open);
    const all = [...caughtEvents(caught.spots ?? [], shown), ...rest];
    return caught.filter.band ? all.filter((e) => e.row === caught.filter.band) : all;
  }, [on, caught.spots, hours, caught.filter.band, alerts, kept, receivers, shown, now, fromSrv]);
  const rows = useMemo(() => eventRows(evs, shown), [evs, shown]);
  const [sel, setSel] = useState<EvSel>(null);
  // a choice gone from the map (the range or a filter changed, or it aged out) goes too
  useEffect(() => {
    if (sel && !evs.some((e) => e.kind === sel.kind && sel.ids.includes(e.id))) setSel(null);
  }, [evs, sel]);
  // `reveal` counts choices made on the map: Caught brings the first catch chosen into view
  const [reveal, setReveal] = useState(0);
  const pick = (kind: EvKind, ids: readonly number[], fromMap: boolean) => {
    setSel((s) => choose(s, kind, ids));
    if (fromMap) setReveal((n) => n + 1);
  };
  // a kept station's name: an alert's (by its first kept station), a station writing's
  const stationName = (id: string | null | undefined) =>
    id ? (kept.find((k) => k.id === id)?.name ?? S.byId[id]?.name ?? null) : null;
  const names = (e: Ev) => {
    if (e.kind !== "alert") return stationName(e.station);
    const a = S.alerts.get(e.id),
      st = a?.stations.find((x) => kept.some((k) => k.id === x)) ?? e.station;
    return stationName(st);
  };
  const memory = fromSrv
    ? memoryWords(
        fromSrv.memoryOnly.filter((c) =>
          evs.some((e) => e.kind !== "caught" && shown.find((b) => b.id === e.row)?.privacy === c),
        ),
        (c) => kindName(S.kindNames, c),
      )
    : null;
  const count =
    countWords(evs, hours) +
    (fromSrv?.truncated ? " · not all of it fits: a shorter range shows the rest" : "");
  return {
    evs,
    rows,
    sel,
    setSel,
    pick,
    reveal,
    names,
    stationName,
    count,
    receivers: fromSrv?.receivers ?? [],
    memory,
    server: !!fromSrv,
  };
}
export type EventsData = ReturnType<typeof useEvents>;

/** What the map shows, in the time row by the scale: Signal (the receivers' lanes) or Events. */
export function MapSwitch({ mode, onMode }: { mode: MapMode; onMode: (m: MapMode) => void }) {
  return (
    <div className="seg rd-mapsw" role="group" aria-label="The map shows">
      <button
        type="button"
        aria-pressed={mode === "signal"}
        onClick={() => onMode("signal")}
        title="What the receivers pick up now: a lane each, with its waterfall."
      >
        Signal
      </button>
      <button
        type="button"
        aria-pressed={mode === "events"}
        onClick={() => onMode("events")}
        title="What happened over the last hour, day or week: a row for each band, the map side of Caught."
      >
        Events
      </button>
    </div>
  );
}

/** Over the time map: how far back (Caught's own How far back, shared), and what the map holds. */
export function EventsBar({
  hours,
  onHours,
  count,
}: {
  hours: number;
  onHours: (h: number) => void;
  count: string;
}) {
  return (
    <div className="rd-evbar">
      <div className="seg rd-evrange" role="group" aria-label="How far back">
        {RANGE.map(([h, l]) => (
          <button key={h} type="button" aria-pressed={hours === h} onClick={() => onHours(h)}>
            {l}
          </button>
        ))}
      </div>
      <span className="rd-evbar-n" role="status" title={count}>
        {count}
      </span>
    </div>
  );
}

/** What the time map knows of the dial: the ruler (where each frequency sits), the width of the
 * lanes' side (`w`) and up to the scale (`xr`), the height, the ruler's run, and the part in view. */
export interface MapGeo {
  r: Ruler;
  w: number;
  xr: number;
  h: number;
  top: number;
  bottom: number;
  view: Span;
}

/** The card for what was chosen, other than catches (Caught shows those). */
export type CardOf = (c: Cluster, close: () => void) => ReactNode;

interface MapProps {
  ev: EventsData;
  hours: number;
  now: number;
  bands: readonly Band[];
  /** A dot chosen (by click or the keys): its catches show in Caught, anything else its card. */
  onPick: (c: Cluster) => void;
  card: CardOf;
  /** Said in the middle while nothing is in the range. */
  empty: ReactNode;
  /** Each receiver's colour, for its troubles along the foot. */
  colours?: Record<string, string>;
  /** A moment a link asked to show ("Show on the dial" from a line in Read), marked on the map. */
  moment?: number | null;
}

const weekday = new Intl.DateTimeFormat([], { weekday: "short" });
const tickLabel = (t: number, hours: number) => (hours > 24 ? weekday.format(t * 1000) : hm(t));

/** The words a mark says: its kind, its band's name, its times, a station's name. */
function dotWords(c: Cluster, row: EvRow, bands: readonly Band[], names: (e: Ev) => string | null) {
  const mode = (f: number) => fmtMhz(f, bands.find((b) => b.id === row.key)?.mode);
  return clusterWords(c, row.name, whenLabel, mode, names);
}
const HINT: Record<EvKind, string> = {
  caught: "Click to show it in Caught",
  alert: "Click to see it",
  said: "Click to see it",
  seen: "Click to see it",
  writing: "Click to see it",
  overload: "Click to see it",
};

/** Focus within the marks: one stop for them all (the one chosen, else the newest on the top row),
 * the arrow keys between them. */
function useDots(placed: { clusters: Cluster[] }[], sel: EvSel) {
  const [at, setAt] = useState<string | null>(null);
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const flat = placed.flatMap((r) => r.clusters);
  const stop =
    (at && flat.some((c) => c.key === at) ? at : null) ??
    flat.find((c) => isChosen(c, sel))?.key ??
    placed[0]?.clusters[placed[0].clusters.length - 1]?.key ??
    null;
  const onKey = (e: React.KeyboardEvent, r: number, i: number) => {
    const to = nextDot(
      placed.map((p) => p.clusters),
      [r, i],
      e.key,
    );
    if (!to) return;
    e.preventDefault();
    e.stopPropagation();
    const key = placed[to[0]].clusters[to[1]].key;
    setAt(key);
    refs.current.get(key)?.focus();
  };
  const ref = (key: string) => (el: HTMLButtonElement | null) => {
    if (el) refs.current.set(key, el);
    else refs.current.delete(key);
  };
  return { stop, onKey, ref, focus: (key: string) => refs.current.get(key)?.focus(), setAt };
}

/** One mark: a dot (a diamond for an alert, a ring for something seen, a frame for an overload),
 * or a bar over a station's hours; `top` where it sits (the narrow rows centre it). */
function Mark({
  c,
  words,
  on,
  stop,
  top,
  w,
  dots,
  r,
  i,
  onPick,
  controls,
}: {
  c: Cluster;
  words: string;
  on: boolean;
  stop: boolean;
  top?: number;
  w: number;
  dots: ReturnType<typeof useDots>;
  r: number;
  i: number;
  onPick: (c: Cluster) => void;
  controls: string;
}) {
  const n = c.items.reduce((k, e) => k + (e.count ?? 1), 0),
    bar = c.kind === "writing";
  // a bar lies under the row's line, a lane for each that overlaps another
  const style: React.CSSProperties = bar
    ? {
        left: c.x0,
        width: Math.max(4, (c.x1 ?? 0) - (c.x0 ?? 0)),
        top: top == null ? undefined : top + 7 + (c.lane ?? 0) * 5,
        ...(top == null ? { marginTop: -4 + (c.lane ?? 0) * 5 } : {}),
      }
    : { left: c.x, top };
  return (
    <button
      ref={dots.ref(c.key)}
      type="button"
      className={`rd-ev k-${c.kind}${on ? " sel" : ""}${n > 1 && !bar ? " many" : ""}${c.items.some((e) => e.listenOnly) ? " quiet" : ""}`}
      style={style}
      tabIndex={stop ? 0 : -1}
      aria-pressed={on}
      aria-label={words}
      title={`${words}. ${HINT[c.kind]}.`}
      aria-controls={on && c.kind !== "caught" ? controls : undefined}
      onFocus={() => dots.setAt(c.key)}
      onClick={() => onPick(c)}
      onKeyDown={(e) => dots.onKey(e, r, i)}
    >
      <i aria-hidden="true" />
      {n > 1 && !bar && (
        <b className={c.x + 24 > w ? "l" : undefined} aria-hidden="true">
          {n}
        </b>
      )}
    </button>
  );
}

/** The time map beside the scale, in place of the lanes and funnels. */
export function TimeMap({
  g,
  ev,
  hours,
  now,
  bands,
  onPick,
  card,
  empty,
  colours = {},
  moment = null,
}: MapProps & { g: MapGeo }) {
  const left = 14,
    right = Math.max(left + 40, g.w - 10),
    span = hours * 3600;
  const xOf = (t: number) => left + (right - left) * Math.min(1, Math.max(0, 1 - (now - t) / span));
  // each row at its band's height: the middle of the part in view; a band outside the view at the
  // edge it lies past; rows never closer than ROW
  const [vlo, vhi] = g.view;
  const want = ev.rows.map((row) => {
    const off = row.lo > vhi ? "up" : row.hi < vlo ? "down" : null;
    const y =
      off === "up"
        ? g.top
        : off === "down"
          ? g.bottom
          : (g.r.y(Math.min(row.hi, vhi)) + g.r.y(Math.max(row.lo, vlo))) / 2;
    return { row, want: y, off };
  });
  const tops = layout1D(
    want.map((w) => ({ ideal: w.want, h: ROW })),
    0,
    g.top - ROW / 2 + 4,
    g.bottom + ROW / 2,
  );
  const placed = want.map((w, i) => ({
    ...w,
    y: tops[i] + ROW / 2,
    clusters: rowMarks(
      ev.evs.filter((e) => e.row === w.row.key),
      xOf,
      NEAR,
    ),
  }));
  const dots = useDots(placed, ev.sel);
  // the times along the top, none crowding the one before or "now"
  let lastX = right - 34;
  const ticks = axisTicks(hours, now).map((t) => {
    const x = xOf(t),
      label = lastX - x >= 44 && x >= left + 16 ? tickLabel(t, hours) : null;
    if (label) lastX = x;
    return { t, x, label };
  });
  const close = (key: string) => () => {
    ev.setSel(null);
    dots.focus(key);
  };
  // the moment a link from Read asked for, where it is in the range
  const at = moment != null && moment >= now - span && moment <= now + 60 ? xOf(moment) : null;
  // the receivers' troubles, a line each along the foot, over the key
  const rxs = [...new Set(ev.receivers.map((s) => s.receiver))];
  return (
    <div className="rd-tm" style={{ width: g.xr, height: g.h }}>
      <svg className="rd-tm-svg" width={g.xr} height={g.h} aria-hidden="true">
        {ticks.map((k) => (
          <line key={k.t} className="rd-tm-tick" x1={k.x} x2={k.x} y1={g.top - 8} y2={g.bottom} />
        ))}
        {placed.map((p) => {
          const on = p.clusters.some((c) => isChosen(c, ev.sel)),
            to = Math.min(g.bottom, Math.max(g.top, p.want));
          return (
            <g key={p.row.key} className={on ? "sel" : undefined}>
              {on && (
                <rect
                  className="rd-tm-rowbg"
                  x={0}
                  y={p.y - ROW / 2}
                  width={right + 8}
                  height={ROW}
                />
              )}
              <line className="rd-tm-row" x1={left} x2={right} y1={p.y} y2={p.y} />
              <path
                className="rd-tm-guide"
                d={`M${right} ${p.y} H${right + 16} L${g.xr - 3} ${to}`}
              />
            </g>
          );
        })}
        <line className="rd-tm-now" x1={right} x2={right} y1={g.top - 8} y2={g.bottom} />
        {at != null && <line className="rd-tm-at" x1={at} x2={at} y1={g.top - 8} y2={g.bottom} />}
      </svg>
      {ticks.map(
        (k) =>
          k.label && (
            <span key={k.t} className="rd-tm-t" aria-hidden="true" style={{ left: k.x }}>
              {k.label}
            </span>
          ),
      )}
      <span className="rd-tm-nowt" style={{ left: right }} aria-hidden="true">
        now
      </span>
      {at != null && (
        <span className="rd-tm-att" style={{ left: at, top: g.top - 6 }}>
          {whenLabel(moment!)}, from Read
        </span>
      )}
      <div
        role="group"
        aria-label={`What happened in the last ${rangeWord(hours)}, by band, newest at the scale. The arrow keys move between them.`}
      >
        {placed.map((p, r) => (
          <div
            key={p.row.key}
            role="group"
            aria-label={`${p.row.name}${p.off ? `, ${p.off === "up" ? "above" : "below"} the part of the scale in view` : ""}`}
          >
            <span
              className={`rd-tm-name${p.clusters.some((c) => isChosen(c, ev.sel)) ? " sel" : ""}`}
              style={{ top: p.y - 20, left }}
              aria-hidden="true"
            >
              {p.off && <span className="rd-tm-off">{p.off === "up" ? "↑ " : "↓ "}</span>}
              {p.row.name}
            </span>
            {p.clusters.map((c, i) => {
              const on = isChosen(c, ev.sel),
                x = c.kind === "writing" ? (c.x0 ?? c.x) : c.x;
              return [
                <Mark
                  key={c.key}
                  c={c}
                  words={dotWords(c, p.row, bands, ev.names)}
                  on={on}
                  stop={dots.stop === c.key}
                  top={p.y}
                  w={right}
                  dots={dots}
                  r={r}
                  i={i}
                  onPick={onPick}
                  controls="rd-ev-card"
                />,
                on && c.kind !== "caught" && (
                  <section
                    key={`${c.key}-card`}
                    id="rd-ev-card"
                    className={`rd-ev-card${p.y > g.h / 2 ? " up" : ""}`}
                    aria-label="What was chosen"
                    style={{
                      left: Math.max(8, Math.min(x - 28, g.xr - 300)),
                      top: p.y > g.h / 2 ? p.y - 16 : p.y + 16,
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        e.stopPropagation();
                        close(c.key)();
                      }
                    }}
                  >
                    {card(c, close(c.key))}
                  </section>
                ),
              ];
            })}
          </div>
        ))}
      </div>
      <div
        className="rd-tm-foot"
        style={{ width: right + 8, "--l": `${left}px` } as React.CSSProperties}
      >
        {rxs.map((id) => (
          <RxLine
            key={id}
            id={id}
            spans={ev.receivers.filter((s) => s.receiver === id)}
            xOf={xOf}
            colour={colours[id]}
          />
        ))}
        <Key ev={ev} />
      </div>
      {!ev.evs.length && (
        <div
          className="rd-tm-empty"
          style={{ left, width: right - left, top: g.top + (g.bottom - g.top) * 0.3 }}
        >
          {empty}
        </div>
      )}
    </div>
  );
}

/** One receiver's troubles over the range, on its own line along the foot: where it was not
 * plugged in, taken, silent or failing. Each says when, and its card points to My setup. */
function RxLine({
  id,
  spans,
  xOf,
  colour,
  narrow = false,
}: {
  id: string;
  spans: RxSpan[];
  xOf: (t: number) => number;
  colour?: string;
  narrow?: boolean;
}) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div className="rd-tm-rxl" style={{ "--c": colour } as React.CSSProperties}>
      <b className="rd-tm-rxn" aria-hidden="true">
        {rxName(id)}
      </b>
      {spans.map((s, i) => {
        const words = rxSpanWords(s, rxName(id), whenLabel),
          x0 = xOf(s.t),
          x1 = Math.max(x0 + 3, xOf(s.end));
        return [
          <button
            key={i}
            type="button"
            className={`rd-tm-rx${open === i ? " sel" : ""}`}
            style={{ left: x0, width: x1 - x0 }}
            aria-label={words}
            title={words}
            aria-pressed={open === i}
            onClick={() => setOpen(open === i ? null : i)}
          />,
          open === i && (
            <section
              key={`c${i}`}
              className={`rd-ev-card ${narrow ? "is-static" : "up"}`}
              aria-label="What was chosen"
              style={narrow ? undefined : { left: Math.max(8, x0 - 28), top: -8 }}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  setOpen(null);
                }
              }}
            >
              <div className="rd-ev-card-h">
                <p className="rd-ev-when">
                  {whenLabel(s.t)} to {whenLabel(s.end)} · Receiver {rxName(id)}
                </p>
                <button
                  type="button"
                  className="rd-ev-x"
                  aria-label="Close"
                  onClick={() => setOpen(null)}
                >
                  <Icon name="close" size={14} aria-hidden="true" />
                </button>
              </div>
              <p className="rd-ev-what">
                Receiver {rxName(id)} was {rxTrouble(s.kind)}: nothing was heard on it then.
              </p>
              <div className="rd-actions">
                <a className="btn btn-secondary btn-sm" href={SETUP_HASH}>
                  Open My setup
                </a>
              </div>
            </section>
          ),
        ];
      })}
    </div>
  );
}

/** What the marks mean: those the map holds now; and once,
 * where it holds them, which marks last only until Wavescribe stops. */
const KEY: [EvKind, string][] = [
  ["caught", "Words caught"],
  ["alert", "Alert, from one of your stations"],
  ["said", "Something said"],
  ["seen", "Seen, nothing written down"],
  ["writing", "Your station writing"],
  ["overload", "Receiver overloaded"],
];
/** A key's words: something said is when and where, never what. */
const keyWords = (k: EvKind, l: string) => (k === "said" ? `${l}, not what` : l);
function Key({ ev }: { ev: EventsData }) {
  const has = new Set(ev.evs.map((e) => e.kind));
  // a key to nothing is no help: it shows once there is something to read it by
  if (!ev.evs.length && !ev.receivers.length) return null;
  return (
    <p className="rd-tm-key">
      {/* only the marks the map holds now */}
      {KEY.filter(([k]) => has.has(k)).map(([k, l]) => (
        <span key={k}>
          <i className={`rd-evk k-${k}`} aria-hidden="true" />
          {keyWords(k, l)}
        </span>
      ))}
      {ev.receivers.length > 0 && (
        <span>
          <i className="rd-evk k-rx" aria-hidden="true" />
          Receiver in trouble
        </span>
      )}
      {ev.memory && <span className="rd-tm-mem">{ev.memory}</span>}
    </p>
  );
}

/** The card for what was chosen on the map, other than catches: when, what, and the way to its
 * own home. `onShow` shows a frequency on the dial (Signal), where Hear it and Keep are. */
export function EventCard({
  c,
  ev,
  kept,
  onClose,
  onShow,
}: {
  c: Cluster;
  ev: EventsData;
  kept: readonly KeptStation[];
  onClose: () => void;
  onShow?: (mhz: number) => void;
}) {
  if (c.kind === "alert")
    return <AlertCard ids={c.items.map((e) => e.id)} kept={kept} onClose={onClose} />;
  const e = c.items[c.items.length - 1],
    n = c.items.reduce((k, x) => k + (x.count ?? 1), 0),
    fs = placesOf(c.items),
    k = fs.length;
  const f =
    k > 1
      ? `${fmtMhz(fs[0], null)} to ${fmtMhz(fs[k - 1], null)} MHz`
      : `${fmtMhz(e.mhz, null)} MHz`;
  const first = c.items[0],
    end = Math.max(...c.items.map((x) => x.end ?? x.t));
  const when =
    whenLabel(first.t) === whenLabel(end)
      ? whenLabel(first.t)
      : `${whenLabel(first.t)} to ${whenLabel(end)}`;
  const long =
    end - first.t >= 90
      ? `, for ${Math.round((end - first.t) / 60)} min`
      : end - first.t >= 1
        ? `, for ${Math.round(end - first.t)} s`
        : "";
  const head = (text: string) => (
    <div className="rd-ev-card-h">
      <p className="rd-ev-when">{text}</p>
      <button type="button" className="rd-ev-x" aria-label="Close" onClick={onClose}>
        <Icon name="close" size={14} aria-hidden="true" />
      </button>
    </div>
  );
  if (c.kind === "said") {
    return (
      <>
        {head(
          `${when} · ${f}${k > 1 ? ` · ${n} times on ${k} channels` : n > 1 ? ` · ${n} times` : long}`,
        )}
        <p className="rd-ev-what">
          Something was said here: when, not what. Its words aren't kept.
        </p>
      </>
    );
  }
  if (c.kind === "seen") {
    const by = e.receiver
      ? `while Receiver ${rxName(e.receiver)} watched`
      : "while a receiver looked around";
    return (
      <>
        {head(`${when} · ${f}${k === 1 && n > 1 ? ` · ${n} times` : ""}`)}
        <p className="rd-ev-what">
          Seen {by}: {k > 1 ? `${k} signals` : "a signal"}, nothing written down.
        </p>
        {onShow && k === 1 && (
          <div className="rd-actions">
            <Button size="sm" variant="secondary" onClick={() => onShow(e.mhz)}>
              Show it on the dial
            </Button>
          </div>
        )}
        {onShow && k > 1 && (
          <div className="rd-actions rd-ev-fs" role="group" aria-label="Show one on the dial">
            <span>Show one on the dial:</span>
            {fs.slice(0, 6).map((m) => (
              <Button
                key={m}
                size="sm"
                variant="secondary"
                aria-label={`Show ${fmtMhz(m, null)} MHz on the dial`}
                onClick={() => onShow(m)}
              >
                {fmtMhz(m, null)}
              </Button>
            ))}
          </div>
        )}
      </>
    );
  }
  if (c.kind === "overload") {
    return (
      <>
        {head(`${when}${long}`)}
        <p className="rd-ev-what">
          {e.receiver ? `Receiver ${rxName(e.receiver)}` : "A receiver"} was overloaded: too strong
          a signal nearby, so it heard less{e.clipped ? " and its sound clipped" : ""}.
        </p>
        <div className="rd-actions">
          <a className="btn btn-secondary btn-sm" href="#/settings/health">
            Open Health
          </a>
        </div>
      </>
    );
  }
  // one of your stations writing (or only listened to): its hours, and Read it where it writes
  const name = ev.stationName(e.station) ?? "One of your stations";
  return (
    <>
      {head(`${name}, one of your stations`)}
      <p className="rd-ev-what">
        {e.listenOnly
          ? `Listened to from ${whenLabel(e.t)} to ${whenLabel(e.end ?? e.t)}; nothing written down.`
          : `Writing from ${whenLabel(e.t)} to ${whenLabel(e.end ?? e.t)}.`}
      </p>
      {!e.listenOnly && e.station && (
        <div className="rd-actions">
          <Button size="sm" variant="primary" onClick={() => readFrom(e.station!, e.t)}>
            Read from {whenLabel(e.t)}
          </Button>
        </div>
      )}
    </>
  );
}

/** Read at a moment of a station's: the line nearest it with words, brought into view in its
 * column (the server's /api/history?at=); its column at the newest where none is found. */
async function readFrom(station: string, t: number) {
  try {
    const r = await fetchRead(
      `/api/history?station=${encodeURIComponent(station)}&at=${Math.floor(t)}&limit=20`,
    );
    const list: unknown = r.ok ? await r.json() : null;
    const u = Array.isArray(list)
      ? nearestLine(list as { id: number | null; t_start: number | null; text: string }[], t)
      : null;
    if (u && u.id != null) return goToLine(station, u.id);
  } catch {
    // the column at its newest, below
  }
  location.hash = `#/s/${encodeURIComponent(station)}`;
}

/** The card for an alert chosen on the map: when, which kept station, what it heard, and the way
 * to its home: Open in Alerts, and Read this moment where its words are in Read. One older than
 * the alerts the page holds is asked for. */
export function AlertCard({
  ids,
  kept,
  onClose,
}: {
  ids: number[];
  kept: readonly KeptStation[];
  onClose: () => void;
}) {
  useTopics("alerts", "state");
  const [asked, setAsked] = useState<Record<number, Alert>>({});
  const missing = ids.filter((id) => !S.alerts.has(id) && !asked[id]);
  useEffect(() => {
    for (const id of missing.slice(0, 5)) {
      void fetchRead(`/api/alerts/${id}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((a: Alert | null) => {
          if (a) setAsked((m) => ({ ...m, [id]: a }));
        })
        .catch(() => {});
    }
  }, [missing.join(",")]);
  const all = ids
    .map((id) => S.alerts.get(id) ?? asked[id])
    .filter((a): a is Alert => !!a)
    .sort((a, b) => b.first_at - a.first_at);
  const a = all[0];
  const head = (text: ReactNode) => (
    <div className="rd-ev-card-h">
      <p className="rd-ev-when">{text}</p>
      <button type="button" className="rd-ev-x" aria-label="Close" onClick={onClose}>
        <Icon name="close" size={14} aria-hidden="true" />
      </button>
    </div>
  );
  if (!a)
    return (
      <>
        {head("An alert")}
        <p className="rd-ev-what">Loading…</p>
      </>
    );
  const st = a.stations.find((x) => kept.some((k) => k.id === x)) ?? a.stations[0];
  const name = kept.find((k) => k.id === st)?.name ?? S.byId[st]?.name ?? "One of your stations";
  const what = a.quote ? `“${a.quote}” matched ${human(a.rule)}.` : a.reason || `${human(a.rule)}.`;
  const readable = a.segment_id != null && Object.hasOwn(S.byId, st);
  return (
    <>
      {head(
        <>
          {whenLabel(a.first_at)} · {name}, one of your stations
          {ids.length > 1 && <span className="rd-ev-more"> and {ids.length - 1} more</span>}
        </>,
      )}
      <p className="rd-ev-what" dir="auto">
        {what}
      </p>
      <div className="rd-actions">
        <a className="btn btn-primary btn-sm" href={`#/alert/${a.id}`}>
          Open in Alerts
        </a>
        {readable && (
          <Button size="sm" variant="secondary" onClick={() => goToLine(st, a.segment_id!)}>
            Read this moment
          </Button>
        )}
      </div>
    </>
  );
}

/** The narrow list's Events: a row per band with a small timeline, the key under them; Caught's
 * list follows. */
export function EventRows({
  ev,
  hours,
  now,
  bands,
  onPick,
  card,
}: Omit<MapProps, "empty" | "colours">) {
  const [ref, { w }] = useSize<HTMLDivElement>();
  const pad = 7,
    span = hours * 3600;
  const xOf = (t: number) =>
    pad + Math.max(0, w - 2 * pad) * Math.min(1, Math.max(0, 1 - (now - t) / span));
  const placed = ev.rows.map((row) => ({
    row,
    clusters: w
      ? rowMarks(
          ev.evs.filter((e) => e.row === row.key),
          xOf,
          NEAR,
        )
      : [],
  }));
  const dots = useDots(placed, ev.sel);
  const chosen =
    ev.sel && ev.sel.kind !== "caught"
      ? placed.flatMap((p) => p.clusters).find((c) => isChosen(c, ev.sel))
      : null;
  const from = hours <= 1 ? hm(now - 3600) : hours <= 24 ? `yesterday ${hm(now)}` : "a week ago";
  return (
    <div className="rd-evrows" hidden={!ev.evs.length}>
      <div className="rd-evrow rd-evaxis" aria-hidden="true">
        <span />
        <div ref={ref}>
          <span>{from}</span>
          <span>now</span>
        </div>
      </div>
      <div
        role="group"
        aria-label={`What happened in the last ${rangeWord(hours)}, by band. The arrow keys move between them.`}
      >
        {placed.map((p, r) => {
          const on = p.clusters.some((c) => isChosen(c, ev.sel)),
            b = bands.find((x) => x.id === p.row.key);
          return (
            <div
              key={p.row.key}
              className={`rd-evrow${on ? " sel" : ""}`}
              role="group"
              aria-label={p.row.name}
            >
              <span className="rd-evrow-n" aria-hidden="true">
                {p.row.name}
                {b && (
                  <small>
                    {fmtMhz(b.start_mhz, b.mode)}–{fmtMhz(b.stop_mhz, b.mode)} MHz
                  </small>
                )}
              </span>
              <div className="rd-evrow-t">
                {p.clusters.map((c, i) => (
                  <Mark
                    key={c.key}
                    c={c}
                    words={dotWords(c, p.row, bands, ev.names)}
                    on={isChosen(c, ev.sel)}
                    stop={dots.stop === c.key}
                    w={w}
                    dots={dots}
                    r={r}
                    i={i}
                    onPick={onPick}
                    controls="rd-ev-card-n"
                  />
                ))}
              </div>
            </div>
          );
        })}
        {[...new Set(ev.receivers.map((x) => x.receiver))].map((id) => (
          <div
            key={`rx-${id}`}
            className="rd-evrow rd-evrow-rx"
            role="group"
            aria-label={`Receiver ${rxName(id)}`}
          >
            <span className="rd-evrow-n" aria-hidden="true">
              Receiver {rxName(id)}
            </span>
            <div className="rd-evrow-t">
              <RxLine
                id={id}
                spans={ev.receivers.filter((x) => x.receiver === id)}
                xOf={xOf}
                narrow
              />
            </div>
          </div>
        ))}
      </div>
      <Key ev={ev} />
      {chosen && (
        <section
          id="rd-ev-card-n"
          className="rd-ev-card is-static"
          aria-label="What was chosen"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              ev.setSel(null);
              dots.focus(chosen.key);
            }
          }}
        >
          {card(chosen, () => {
            ev.setSel(null);
            dots.focus(chosen.key);
          })}
        </section>
      )}
    </div>
  );
}

/** In the narrow list, a catch chosen in Caught brings its band's row into view above. */
export function revealRow() {
  requestAnimationFrame(() =>
    document
      .querySelector<HTMLElement>(".rd-evrow.sel")
      ?.scrollIntoView({ block: "nearest", behavior: reduced() ? "auto" : "smooth" }),
  );
}
