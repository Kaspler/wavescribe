// The one station card: its name and where it comes from, Hear it, what is kept of it, its
// languages, what to ask of it, Details with every technical field, Edit and Stop. The same card
// from Read's ⋯ (StationMenu), and for Radio's Selected and an internet row through its parts
// (CardFrame, CardFacts). A guard (the confirmation a kind of radio asks for) goes with it
// wherever it shows: a kept station's change of region here, a found one's from its caller.
import { Suspense, lazy, useEffect, useState, type ReactNode } from "react";
import { playsSound } from "../lib/inputs";
import { A, startAndPlay, stopAudio, toggleAudio } from "../lib/audio";
import { copyText } from "../lib/copy";
import { langNameEn, sameLang } from "../lib/lang";
import { S, pressStart, pressStop, running, startStation } from "../lib/live";
import { setCols } from "../lib/router";
import { type Lamp as LampState, stateOf } from "../lib/station";
import { emit, useTopics } from "../lib/store";
import type { Station } from "../lib/types";
import { Icon } from "../components/Icon";
import { Button, ConfirmButton, Fold, Lamp, cx } from "../components/ui";
import { type Any, v1 } from "../lib/http";
import { spoken } from "../reading/Column";
import { T } from "../reading/strings";
import { ready, whenReady } from "../reading/ready";
import { Chooser } from "../reading/Summary";
import { askNow } from "../reading/summaries";
import { type CardStation, type HearNow, detailRows, hearNow, keptWords, whereFrom } from "./card";
import "./shell.css";

// The station editor and the region's confirmation are Settings' own (manage/Stations.tsx),
// loaded with Settings' styles when first needed.
const settings = () =>
  Promise.all([import("../manage/Stations"), import("../manage/manage.css")]).then(([m]) => m);
// the station's settings, with how a radio of your own comes in (manage/InputPart.tsx)
const Editor = lazy(() =>
  settings().then(() => import("../manage/InputPart").then((m) => ({ default: m.EditorAndInput }))),
);
const RegionGuard = lazy(() => settings().then((m) => ({ default: m.RegionNote })));
// A station its receiver doesn't hear where it is tuned now: Move there starts it, moving the
// receiver first (and asking when that leaves other stations out).
const MoveThere = lazy(() => import("../manage/MoveThere"));

/** On this machine, what the stations list says of every station (models, address, receiver,
 * where it was set), with the receivers set up, asked once while a card is open and again after
 * an edit. */
const M = { view: null as Any | null, loading: null as Promise<void> | null };
function loadView(again = false): Promise<void> {
  if (M.loading && !again) return M.loading;
  M.loading = Promise.all([v1("GET", "/api/v1/stations"), v1("GET", "/api/v1/receivers")])
    .then(([v, r]) => {
      M.view = { stations: v.stations, devices: r.devices.map((d) => d.id) };
    })
    .catch(() => {})
    .finally(() => emit("cardview"));
  return M.loading;
}
function useManageView(id: string): { s: Any | null; devices: string[] } {
  useTopics("cardview");
  useEffect(() => {
    if (S.manage) void loadView();
  }, []);
  return {
    s: M.view?.stations?.find((x: Any) => x.id === id) || null,
    devices: M.view?.devices || [],
  };
}

/** The card's frame: lamp, name, where it comes from, and a close button. */
export function CardFrame({
  title,
  sub,
  lamp,
  onClose,
  children,
  labelId,
}: {
  title: string;
  sub: string;
  lamp?: LampState | null;
  onClose?: () => void;
  children: ReactNode;
  labelId?: string;
}) {
  return (
    <div className="card">
      <div className="card-head">
        {lamp && <Lamp state={lamp} />}
        <div className="card-titles">
          <h2 id={labelId} className="card-title" dir="auto">
            {title}
          </h2>
          <p className="card-sub">{sub}</p>
        </div>
        {onClose && (
          <Button
            size="sm"
            variant="ghost"
            icon="close"
            aria-label={`${T.close} ${title}`}
            onClick={onClose}
          />
        )}
      </div>
      <div className="card-body">{children}</div>
    </div>
  );
}

/** Details: the technical fields, folded away for those who want them. */
export function CardFacts({
  rows,
  id = "card.details",
}: {
  rows: [string, string][];
  id?: string;
}) {
  if (!rows.length) return null;
  return (
    <Fold id={id} summary="Details" className="card-more">
      <dl className="card-facts">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className={cx(/^(https?:|[a-z0-9.-]+$)/.test(v) && "mono")}>{v}</dd>
          </div>
        ))}
      </dl>
    </Fold>
  );
}

/** "Spanish → English, Dutch · follows your languages" or "· its own languages": what it speaks,
 * what it is written in, and whether Translate into reaches it. `follows` null: not said (another
 * machine's station, or an older server), so nothing is added. */
export function langLine(st: Station, follows: boolean | null): string {
  const into = (st.translate_to || []).filter((t) => !sameLang(t, st.language)).map(langNameEn);
  const pair = into.length ? `${spoken(st)} → ${into.join(", ")}` : `${spoken(st)}, not translated`;
  return follows === true
    ? `${pair} · follows your languages`
    : follows === false
      ? `${pair} · its own languages`
      : pair;
}

/** A kept station's card, from the reading page's station and, on this machine, the stations
 * view. `onlyOne`: shown alone in Read, so "Show only this station" isn't offered. */
/** `editFirst`: opened with its editor (a column's "Write it down…"). */
/** The card's Hear it, or its Stop while it plays; none for a microphone's station (its sound is
 * never played: the line above says why). `startsHere`: Start shows, and leads. */
function HearIt({
  hear,
  startsHere,
  onClick,
}: {
  hear: HearNow;
  startsHere: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      variant={hear.act === "stop" || startsHere ? "secondary" : "primary"}
      icon={hear.act === "stop" ? "stop" : "play"}
      disabled={hear.act === "none"}
      onClick={onClick}
      aria-describedby={hear.why ? "card-hear-why" : undefined}
    >
      {hear.act === "stop" ? "Stop" : "Hear it"}
    </Button>
  );
}

export function StationCard({
  st,
  onClose,
  onlyOne,
  labelId,
  editFirst,
}: {
  st: Station;
  onClose?: () => void;
  onlyOne?: boolean;
  labelId?: string;
  editFirst?: boolean;
}) {
  useTopics("audio", "status", `live:${st.id}`, "state");
  const { s: view, devices } = useManageView(st.id);
  const [pick, setPick] = useState(false);
  const [editing, setEditing] = useState(!!editFirst);
  const on = running(st.id);
  const state = stateOf(st.id);
  const live = S.conn === "live";
  const merged: CardStation = { ...st, ...(view || {}), running: on };
  const hear = hearNow(merged, {
    on,
    playing: A.playing === st.id,
    live,
    canControl: S.canControl,
    ready: !!S.status?.ready,
    connected: on ? !!S.live[st.id]?.connected : undefined,
    detail: state.detail,
  });
  const sums = S.hasStore && !S.digest;
  // Out of reach: its receiver is tuned where it can't hear it, and could go there.
  const away = !st.disabled && !!st.out_of_reach && !!st.device && st.reach_center_mhz != null;
  // an internet station's address, as Details shows it
  const address = merged.kind === "stream" ? merged.stream || merged.stream_hls || null : null;
  const hearIt = () =>
    hear.act === "stop"
      ? stopAudio()
      : hear.act === "play"
        ? toggleAudio(st.id)
        : startAndPlay(st.id);
  // Start shows: stopped, and this page may start it where it is
  const startsHere = !on && S.canControl && !!st.available && !st.disabled && !(S.manage && away);
  return (
    <CardFrame
      title={st.name}
      sub={whereFrom(merged)}
      lamp={live && on ? state.lamp : "off"}
      onClose={onClose}
      labelId={labelId}
    >
      {view?.privacy_region && (
        <Suspense fallback={null}>
          <RegionGuard
            s={view}
            reload={async () => {
              await loadView(true);
            }}
          />
        </Suspense>
      )}
      {hear.act === "none" && hear.why && (
        <p id="card-hear-why" className="m-hint card-why">
          {hear.why}
        </p>
      )}
      <div className="card-acts">
        {/* On a stopped station Start leads, as in its column's head: Read is for what is written. */}
        {playsSound(merged) && <HearIt hear={hear} startsHere={startsHere} onClick={hearIt} />}
        {!on && S.manage && away && (
          <Suspense fallback={null}>
            <MoveThere
              s={{ id: st.id, name: st.name }}
              device={st.device!}
              onDone={async () => {
                await loadView(true);
              }}
            />
          </Suspense>
        )}
        {startsHere && (
          <Button
            variant="primary"
            icon="power"
            aria-disabled={!ready() || undefined}
            title={ready() ? undefined : T.stillStarting}
            onClick={whenReady(() => pressStart(st.id))}
          >
            {T.start}
          </Button>
        )}
        {on && st.listen_only_run && S.canControl && (
          <Button variant="secondary" icon="power" onClick={() => startStation(st.id)}>
            {T.startWriting(st.name)}
          </Button>
        )}
        <span className="card-kept">
          <Icon name="check" size={14} />
          {keptWords(merged, {
            stopped: live && !on,
            canStart: startsHere && hear.act === "start",
          })}
        </span>
      </div>
      {hear.why && hear.act === "none" && <p className="card-why">{hear.why}</p>}
      <p className="card-line">
        <Icon name="languages" size={14} />
        {langLine(st, typeof view?.follows_home === "boolean" ? view.follows_home : null)}
      </p>
      {pick ? (
        <div className="card-pick">
          <Chooser one={st.id} onDone={() => setPick(false)} />
        </div>
      ) : (
        (sums || !onlyOne) && (
          <div className="card-asks">
            {sums && on && (
              <Button
                size="sm"
                variant="ghost"
                icon="ask"
                onClick={() => {
                  onClose?.();
                  askNow(st.id);
                }}
              >
                {T.nowAsk}
              </Button>
            )}
            {sums && (
              <Button size="sm" variant="ghost" icon="summary" onClick={() => setPick(true)}>
                {T.summaryOfThis}
              </Button>
            )}
            {!onlyOne && (
              <Button
                size="sm"
                variant="ghost"
                icon="columns"
                onClick={() => {
                  onClose?.();
                  setCols([st.id]);
                }}
              >
                {T.showOnly}
              </Button>
            )}
          </div>
        )
      )}
      <CardFacts rows={detailRows(merged, S.kindNames)} />
      {editing && view && (
        <div className="card-edit">
          <Suspense fallback={<p className="card-why">Loading…</p>}>
            <Editor
              s={view}
              devices={devices}
              reload={async () => {
                await loadView(true);
              }}
            />
          </Suspense>
        </div>
      )}
      {/* the copies sit after the actions, before Stop */}
      <div className="card-foot">
        {S.manage && view && (
          <Button
            size="sm"
            variant={editing ? "secondary" : "ghost"}
            icon={editing ? "close" : "edit"}
            aria-expanded={editing}
            onClick={() => setEditing(!editing)}
          >
            {editing ? "Close the editor" : "Edit"}
          </Button>
        )}
        <Button size="sm" variant="ghost" icon="copy" onClick={() => copyText(st.name)}>
          Copy its name
        </Button>
        {address && (
          <Button size="sm" variant="ghost" icon="copy" onClick={() => copyText(address)}>
            Copy its address
          </Button>
        )}
        {S.canControl && on && (
          <ConfirmButton
            size="sm"
            variant="ghost"
            icon="power"
            confirm={T.stopStationConfirm}
            onConfirm={async () => {
              await pressStop(st.id);
            }}
          >
            {T.stopStation}
          </ConfirmButton>
        )}
      </div>
    </CardFrame>
  );
}
