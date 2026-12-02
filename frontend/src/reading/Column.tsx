// One station's transcript: paragraphs split at pauses, times in the margin, newest at the bottom.
import {
  Suspense,
  lazy,
  memo,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { A, playReplay, startAndPlay, toggleAudio } from "../lib/audio";
import { columnLag } from "../lib/behind";
import { CAUGHT, caughtFeed } from "../lib/caught";
import { dirOf, langNameEn, leftOut, otherLang, pick, sameLang, shownLang } from "../lib/lang";
import {
  S,
  linesAround,
  loadEarlier,
  paused,
  postAction,
  running,
  setNotice,
  startStation,
  stationsChanged,
} from "../lib/live";
import { waits as waitsResume } from "./pause";
import { P } from "../lib/prefs";
import { dialHash, go, setCols } from "../lib/router";
import { nextTry, noText, overloaded, stateOf } from "../lib/station";
import { useTopics } from "../lib/store";
import { ago, day, hm, hms, whenLabel } from "../lib/time";
import { Menu, MenuItem, type MenuApi, isMenuKey, useMenu } from "../lib/menu";
import { keepsSystemMenu } from "../lib/ownMenu";
import { copyText } from "../lib/copy";
import type { Station, Utterance } from "../lib/types";
import { Icon } from "../components/Icon";
import { RdsMeta, RdsUnder } from "../components/StationSends";
import { rdsOf } from "../lib/rds";
import { WatchNotes } from "../components/Overload";
import { Button, Lamp, cx, toast } from "../components/ui";
import { V } from "../lib/view";
import { weakStarts } from "../lib/weak";
import {
  LATER_CHIP,
  LATER_CHIP_WHY,
  LATER_HELPS,
  PAUSED_LABEL,
  pausedOf,
  translatedLater,
} from "../lib/later";
import { LaterMenuBody, TranslationNote } from "./LaterNote";
import { useLaterIn } from "./later";
import { placeWords, watchListensWords } from "../manage/bands";
import { useBandPlan } from "../manage/bandplan";

const FLASH_MS = 2400; // how long a line asked for by a link stays marked
const PAGES_BACK = 20; // how far "Load earlier" may page back to reach such a line
import { channelHeads, channelText } from "./channels";
import { colNote, steady } from "./colNote";
import { StationMenu, useCardAsk } from "./StationMenu";
import { fromHere, lineCopy } from "./lineMenu";
import { askCard } from "../shell/cardAsk";
import { hearNow } from "../shell/card";
import { NowLine } from "./Summary";
import { T } from "./strings";
import { kindLabel, kindName, kindsFor } from "../lib/kinds";

/** Caught's empty line: which kinds' catches come here, and which a confirmation opens, from the
 * server's kind_rules; the fixed line only for a server without them. */
function caughtNone(): string {
  const k = kindsFor(S.kindRules, "caught");
  if (!k) return T.caughtNone;
  return T.caughtNoneFor(
    k.now.map((c) => kindName(S.kindNames, c)),
    k.after.map((a) => ({ label: kindLabel(S.kindNames, a.kind), act: a.act })),
  );
}
import { ready, whenReady } from "./ready";
import { topSeverity, utteranceWords, withInaudible } from "./text";
import { retrying } from "../lib/retry";

// Moving a receiver back to a station it doesn't hear is the control centre's: loaded only on the
// Wavescribe machine, and only for a station that needs it.
const MoveThere = lazy(retrying(() => import("../manage/MoveStation")));

const PARA_GAP_S = 3; // a pause this long starts a new paragraph…
const PARA_MAX_S = 45; // …and so does 45 s of continuous speech

/** A paragraph's span; null when its first line has no known time. */
export interface Para {
  start: number | null;
  end: number | null;
  utts: Utterance[];
}

/** A line without a known time joins nothing and nothing joins it: it stands alone, timed "?".
 * A watch's lines join only lines from the same channel. */
export function group(list: Utterance[]): Para[] {
  const paras: Para[] = [];
  for (const u of list) {
    const last = paras[paras.length - 1];
    const t = u.t_start;
    if (
      last &&
      t != null &&
      last.start != null &&
      last.end != null &&
      t - last.end < PARA_GAP_S &&
      t - last.start < PARA_MAX_S &&
      (last.utts[0].freq_hz ?? null) === (u.freq_hz ?? null)
    ) {
      last.utts.push(u);
      last.end = Math.max(last.end, t + u.duration);
    } else paras.push({ start: t, end: t == null ? null : t + u.duration, utts: [u] });
  }
  return paras;
}

/** The language a station speaks, in words: its own, or where the speech model tells each line's
 * (language "auto"), the ones it expects, if it was told any. */
export function spoken(st: Station): string {
  if (st.language !== "auto") return langNameEn(st.language);
  const expected = st.languages || [];
  return expected.length ? T.detectedOf(T.oneOf(expected.map(langNameEn))) : T.detected;
}

/** "Hebrew → English", or just "Hebrew" when the station is shown in its own language. */
export function langPair(st: Station): string {
  const shown = shownLang(st, P.lang);
  return sameLang(shown, st.language) ? spoken(st) : `${spoken(st)} → ${langNameEn(shown)}`;
}

export function lastTextAgo(id: string): string | null {
  const list = S.utts[id];
  const last = list?.[list.length - 1];
  if (!last || last.t_start == null) return null;
  return ago(Math.max(0, Date.now() / 1000 - (last.t_start + last.duration)));
}

export function Column({ id, onlyOne }: { id: string; onlyOne?: boolean }) {
  // Caught on the air reads like a station whose language is the reader's (lib/caught.ts).
  const caught = id === CAUGHT;
  useTopics(...(caught ? ["state", "prefs"] : ["state"]));
  const st = caught ? caughtFeed(T.caught, P.lang) : S.byId[id];
  const [span, setSpan] = useState<string | null>(null);
  if (!st) return null;
  return (
    <section className="col" aria-labelledby={`col-${id}`} data-id={id}>
      {caught ? (
        <CaughtHead st={st} span={span} onlyOne={onlyOne} />
      ) : (
        <ColumnHead st={st} span={span} onlyOne={onlyOne} />
      )}
      <Transcript st={st} onSpan={setSpan} />
    </section>
  );
}

/** Caught on the air's head: what it holds, the language it is read in, and how recent it is.
 * Nothing runs, so there is nothing to start, play or stop. */
function CaughtHead({
  st,
  span,
  onlyOne,
}: {
  st: Station;
  span: string | null;
  onlyOne?: boolean;
}) {
  useTopics("prefs", `utt:${st.id}`);
  const last = lastTextAgo(st.id);
  // Read as heard, each line's language is its chip; translated, the head says into what.
  const translated = !sameLang(shownLang(st, P.lang), st.language);
  return (
    <header className="col-head">
      <div className="col-title">
        <Icon name="antenna" size={12} className="col-mark" />
        <h2 id={`col-${st.id}`}>{st.name}</h2>
        <span className="col-actions">
          {!onlyOne && (
            <Button
              size="sm"
              variant="ghost"
              icon="close"
              aria-label={`${T.close} ${st.name}`}
              onClick={() => setCols(V.shown.filter((x) => x !== st.id))}
            />
          )}
        </span>
      </div>
      <p className="col-meta">
        <span>{T.caughtWhat}</span>
        {translated && <span>{langPair(st)}</span>}
        {last && <span className="num">{T.lastText(last)}</span>}
        {span && (
          <span className="col-span num" title="The time span in view">
            {span}
          </span>
        )}
      </p>
    </header>
  );
}

function ColumnHead({
  st,
  span,
  onlyOne,
}: {
  st: Station;
  span: string | null;
  onlyOne?: boolean;
}) {
  useTopics("status", "audio", "prefs", `utt:${st.id}`, "conn");
  const state = stateOf(st.id);
  const on = running(st.id);
  const stale = S.conn !== "live";
  const playing = A.playing === st.id;
  const last = on ? lastTextAgo(st.id) : null;
  const canListen = on && st.kind !== "remote" && !!S.live[st.id]?.connected && !stale; // remote: text only
  // Why its sound can't be heard, said when Listen is pressed (the card's own words, shell/card.ts).
  const noSound =
    on && !canListen
      ? hearNow(st, {
          on,
          playing,
          live: !stale,
          canControl: S.canControl,
          ready: ready(),
          connected: !!S.live[st.id]?.connected,
          detail: state.detail,
        }).why
      : null;
  const speech = !stale && state.lamp === "speech";
  // Translation lag matters only to someone reading the translation.
  const lag = on && !stale ? columnLag(S.live[st.id]) : null;
  const translated = !sameLang(shownLang(st, P.lang), st.language);
  // A watch's head says the channels it listens on, which the band plan tells.
  const bands = useBandPlan(st.watch != null);
  // Its receiver is tuned where it doesn't hear it: the reason, and on this machine the move back
  // where a centre hears it (not for a station switched off, which the move would start).
  const away = !on && !st.disabled && st.out_of_reach;
  const movable = S.manage && !!away && !!st.device && st.reach_center_mhz != null;
  // It can't start as it is set up (switched off, no source): the server's reason as its state.
  const cant = !on && !st.available && !away ? st.reason || T.unavailable : null;
  // All listening paused: one that starts again on resume says so; any other can be set to.
  const held = !on && paused();
  const rds = on ? rdsOf(S.live[st.id]?.rds) : null;
  const waits = held && waitsResume(st.id);
  // the head opens the station's card, as its ⋯ does
  const card = useCardAsk(true);
  return (
    <header className="col-head">
      <div className="col-title" {...card.context}>
        <Lamp state={stale ? "off" : state.lamp} />
        <h2 id={`col-${st.id}`} dir="auto">
          {st.name}
        </h2>
        <span className="col-actions">
          {on ? (
            <>
              <Button
                size="sm"
                variant={playing ? "primary" : "ghost"}
                icon={playing ? "stop" : "speaker"}
                aria-disabled={!canListen || undefined}
                title={noSound || undefined}
                onClick={() => (canListen ? toggleAudio(st.id) : toast(noSound || T.stillStarting))}
                aria-pressed={playing}
              >
                {playing ? T.stopListening : T.listen}
              </Button>
              {st.listen_only_run && S.canControl && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon="power"
                  onClick={() => startStation(st.id)}
                  aria-label={T.startWriting(st.name)}
                >
                  {T.start}
                </Button>
              )}
            </>
          ) : held && S.canControl && st.available && !st.disabled ? (
            !waits && (
              <Button
                size="sm"
                variant="secondary"
                icon="power"
                title={T.onResumeHint}
                onClick={() => postAction(`/api/stations/${st.id}/start`)}
                aria-label={`${T.startStation(st.name)}: ${T.onResumeHint}`}
              >
                {T.onResume}
              </Button>
            )
          ) : S.canControl && st.available && !st.disabled ? (
            <>
              {st.kind !== "remote" && (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="speaker"
                  aria-disabled={!ready() || undefined}
                  onClick={whenReady(() => startAndPlay(st.id))}
                  title={ready() ? T.startAndListenHint : T.stillStarting}
                >
                  {T.listen}
                </Button>
              )}
              <Button
                size="sm"
                variant="primary"
                icon="power"
                aria-disabled={!ready() || undefined}
                title={ready() ? undefined : T.stillStarting}
                onClick={whenReady(() => postAction(`/api/stations/${st.id}/start`))}
              >
                {T.start}
              </Button>
            </>
          ) : null}
          <StationMenu st={st} onlyOne={onlyOne} ask={card.ask} />
          {!onlyOne && (
            <Button
              size="sm"
              variant="ghost"
              icon="close"
              aria-label={`${T.close} ${st.name}`}
              onClick={() => setCols(V.shown.filter((x) => x !== st.id))}
            />
          )}
        </span>
      </div>
      <p className="col-meta">
        <span>{langPair(st)}</span>
        {st.watch && <span>{T.watching(watchListensWords(st.watch, bands))}</span>}
        {lag?.text && <span className="is-trouble num">{T.colBehind(lag.text)}</span>}
        {lag?.translation && translated && (
          <span className="num">{T.colTranslationBehind(lag.translation)}</span>
        )}
        {on && !stale && pausedOf(S.live[st.id]?.translation_paused) && (
          <span className="col-paused">{PAUSED_LABEL}</span>
        )}
        {away || cant ? (
          <span className="col-state is-trouble">{away ? T.outOfReach : cant}</span>
        ) : (
          (stale || !speech) && (
            <span
              className={cx("col-state", state.lamp === "trouble" && "is-trouble")}
              title={state.detail || undefined}
            >
              {stale ? T.reconnecting : waits ? T.pausedWord.toLowerCase() : state.label}
            </span>
          )
        )}
        {last && !speech && <span className="num">{T.lastText(last)}</span>}
        {overloaded(st.id) && !S.live[st.id]?.overload && (
          <span className="is-trouble">RF overload: lower the gain</span>
        )}
        {/* what the station sends along with its sound (RDS): its own text, quiet */}
        {on && !stale && <RdsMeta r={rds} />}
        {span && (
          <span className="col-span num" title="The time span in view">
            {span}
          </span>
        )}
      </p>
      {on && !stale && <RdsUnder r={rds} mhz={st.fm_mhz?.[0] ?? null} />}
      {st.watch && <WatchNotes id={st.id} />}
      <NowLine id={st.id} />
      {on || S.manage ? <TranslationNote st={st} /> : null}
      {away && (
        <div className="col-reach">
          <p>{st.out_of_reach}</p>
          {movable && (
            <Suspense fallback={null}>
              <MoveThere s={st} device={st.device!} onDone={stationsChanged} />
            </Suspense>
          )}
        </div>
      )}
    </header>
  );
}

function Transcript({ st, onSpan }: { st: Station; onSpan: (s: string | null) => void }) {
  const v = useTopics(`utt:${st.id}`, "prefs");
  // An older line a link asked for, with the lines around it, shown in place of the live ones
  // until "Back to live": the lines between it and now aren't loaded, and a gap would read as
  // silence.
  const [around, setAround] = useState<Utterance[] | null>(null);
  const aroundAt = useRef<number | null>(null);
  // A line of it translated afterwards: the window is read again, around the same line.
  useLaterIn(st.id, around, () => {
    const seg = aroundAt.current;
    if (seg != null)
      void linesAround(st.id, seg)
        .then((w) => {
          if (w) setAround((was) => was && w);
        })
        .catch(() => {});
  });
  const list = around || S.utts[st.id] || [];
  const paras = useMemo(() => group(list), [v, around]);
  // A watch's lines, and those caught on the air, each say their channel.
  const heads = channelHeads(paras, st.watch != null || st.id === CAUGHT);
  const shown = shownLang(st, P.lang);
  const body = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [behind, setBehind] = useState(false);
  const [more, setMore] = useState<"idle" | "busy" | "none" | "failed">("idle");
  const keep = useRef<number | null>(null); // distance from the bottom to restore after "Load earlier"
  const lastTop = useRef(0);

  const toLive = useCallback(() => {
    const b = body.current;
    if (b) b.scrollTop = b.scrollHeight;
  }, []);

  useLayoutEffect(() => {
    const b = body.current;
    if (!b) return;
    if (keep.current != null) {
      b.scrollTop = b.scrollHeight - keep.current;
      keep.current = null;
    } else if (follow.current) b.scrollTop = b.scrollHeight;
  }, [v]);

  useEffect(
    () => () => {
      S.reading.delete(st.id);
    },
    [st.id],
  );

  // Text that reflows after it is drawn (a banner above, the column resized, a translation
  // arriving in a stopped station) would leave a following column short of its newest line.
  useEffect(() => {
    const b = body.current;
    const inner = b?.firstElementChild;
    if (!b || !inner) return;
    const ro = new ResizeObserver(() => {
      if (follow.current) b.scrollTop = b.scrollHeight;
    });
    ro.observe(b);
    ro.observe(inner);
    return () => ro.disconnect();
  }, []);

  // A link asked for one line of this station (an alert's): page back to it if it's older than
  // what is loaded, bring it to the middle and mark it for a moment.
  const asked = useTopics("focus");
  useEffect(() => {
    const want = V.focus;
    if (!want || want.station !== st.id) return;
    V.focus = null;
    let live = true;
    const hold = () => {
      follow.current = false;
      keep.current = null;
      S.reading.add(st.id);
      setBehind(true);
    };
    (async () => {
      const loaded = S.utts[st.id] || [];
      const oldest = loaded.find((u) => u.id != null);
      // Older than the oldest line loaded: its own window where the server gives one, else page
      // back to it.
      if (!loaded.some((u) => u.id === want.id) && oldest && oldest.id! > want.id) {
        hold();
        const win = await linesAround(st.id, want.id).catch(() => null);
        if (!live) return;
        if (win) {
          aroundAt.current = want.id;
          setAround(win);
        } else {
          for (let i = 0; i < PAGES_BACK && live; i++) {
            if ((S.utts[st.id] || []).some((u) => u.id === want.id)) break;
            if (!(await loadEarlier(st.id).catch(() => 0))) break;
          }
        }
      }
      // The column draws what arrived on its next render: look for the line for a few frames.
      for (let f = 0; f < 30 && live; f++) {
        const b = body.current;
        const el = b?.querySelector<HTMLElement>(`[data-u="${want.id}"]`);
        if (b && el) {
          hold();
          // At once, not smoothly: a glide starts near the newest line, where scrolling turns
          // following back on, and the line can be pages away.
          const r = el.getBoundingClientRect(),
            box = b.getBoundingClientRect();
          b.scrollTop += r.top - box.top - (b.clientHeight - r.height) / 2;
          b.focus({ preventScroll: true });
          el.classList.add("u-flash");
          setTimeout(() => el.classList.remove("u-flash"), FLASH_MS);
          return;
        }
        await new Promise((ok) => requestAnimationFrame(ok));
      }
      if (live) setNotice(T.lineGone);
    })();
    return () => {
      live = false;
    };
  }, [asked, st.id]);

  const measureSpan = () => {
    const b = body.current;
    if (!b || follow.current) return onSpan(null);
    const top = b.scrollTop,
      bottom = top + b.clientHeight;
    let first: number | null = null,
      last: number | null = null;
    for (const el of b.querySelectorAll<HTMLElement>(".para")) {
      const y = el.offsetTop,
        h = el.offsetHeight;
      if (y + h < top) continue;
      if (y > bottom) break;
      const t = Number(el.dataset.t);
      if (first == null) first = t;
      last = t;
    }
    onSpan(
      first == null ? null : first === last ? whenLabel(first) : `${whenLabel(first)}–${hm(last!)}`,
    );
  };

  const onScroll = () => {
    const b = body.current!;
    const atEnd = b.scrollHeight - b.scrollTop - b.clientHeight < 48;
    if (atEnd && !around)
      follow.current = true; // the end of a window of older lines isn't now
    else if (b.scrollTop < lastTop.current) follow.current = false;
    lastTop.current = b.scrollTop;
    if (follow.current) S.reading.delete(st.id);
    else S.reading.add(st.id);
    setBehind(!follow.current);
    measureSpan();
  };

  const earlier = async () => {
    setMore("busy");
    const b = body.current!;
    keep.current = b.scrollHeight - b.scrollTop;
    follow.current = false;
    S.reading.add(st.id);
    setBehind(true);
    const top = b.scrollTop;
    try {
      const n = await loadEarlier(st.id);
      if (!n) keep.current = null;
      setMore(n ? "idle" : "none");
    } catch {
      // Nothing arrived, so nothing moves: the reader stays where they were, with a retry.
      keep.current = null;
      b.scrollTop = top;
      setMore("failed");
    }
  };

  const hasHistory = S.hasStore && list.some((u) => u.id != null);
  return (
    <div className="transcript-wrap">
      <div
        ref={body}
        className="transcript"
        tabIndex={0}
        onScroll={onScroll}
        role="log"
        aria-live="off"
        aria-label={`${st.name}: transcript`}
      >
        <div className="transcript-inner">
          {hasHistory && !around && (
            <div className="earlier">
              <Button
                size="sm"
                variant="ghost"
                icon={more === "failed" ? "refresh" : "history"}
                busy={more === "busy"}
                disabled={more === "none"}
                onClick={earlier}
              >
                {more === "none"
                  ? T.nothingEarlier
                  : more === "failed"
                    ? T.earlierFailed
                    : T.loadEarlier}
              </Button>
            </div>
          )}
          {paras.map((p, i) => (
            <ParaView
              key={p.utts[0].key}
              para={p}
              st={st}
              shown={shown}
              src={P.src}
              channel={heads[i]}
            />
          ))}
          <ColFoot st={st} empty={!list.length} />
        </div>
      </div>
      {behind && (
        <button
          type="button"
          className="jump"
          onClick={() => {
            follow.current = true;
            setBehind(false);
            setAround(null);
            S.reading.delete(st.id);
            onSpan(null);
            requestAnimationFrame(toLive);
          }}
        >
          <Icon name="arrowDown" size={14} /> {T.backToLive}
        </button>
      )}
    </div>
  );
}

/** The foot of a column's text, where the next line would come. While none is coming it says
 * why, calmly, and since when (colNote.ts): music is playing and is skipped, no voice is heard,
 * or the station can't be reached, with the source's own words for that under "Details". With
 * no text at all it says what the column waits for; "Waiting for speech…" only while the station
 * is being heard. */
function ColFoot({ st, empty }: { st: Station; empty: boolean }) {
  useTopics("status", "conn", "state", `utt:${st.id}`);
  const shown = useRef<{ kind: string; since: number | null }>({ kind: "", since: null });
  const on = running(st.id);
  const live = S.live[st.id];
  const list = S.utts[st.id];
  const last = list?.[list.length - 1];
  if (st.id === CAUGHT) return empty ? <p className="col-empty">{caughtNone()}</p> : null;
  const note =
    on && S.conn === "live"
      ? colNote(live, {
          kind: st.kind,
          writes: st.transcribe !== false && !noText(st) && !st.listen_only_run,
          lastText: last && last.t_start != null ? last.t_start + last.duration : null,
          watched: S.upSince[st.id] ?? null,
          now: Date.now() / 1000,
        })
      : null;
  if (note) {
    const next = "since" in note ? note.since : null;
    const since = shown.current.kind === note.kind ? steady(shown.current.since, next) : next;
    shown.current = { kind: note.kind, since };
    const when = since != null ? whenLabel(since) : null;
    return (
      <div className={cx("col-note", empty && "is-alone")}>
        <span className="col-note-lamp">
          <Lamp
            state={note.kind === "down" ? "trouble" : note.kind === "connecting" ? "wait" : "dim"}
          />
        </span>
        {note.kind === "down" ? (
          <div className="col-note-body">
            <p>
              {T.colDown[note.what]} {T.colKeepsTrying}
              {when ? ` ${T.colNothingSince(when)}` : ""}
            </p>
            {note.error && (
              <details className="col-note-more">
                <summary>{T.details}</summary>
                <p dir="auto">{note.error}</p>
                <p className="num">{nextTry({ retry_in_s: note.retryIn ?? undefined })}</p>
              </details>
            )}
          </div>
        ) : (
          <p className="col-note-body">
            {note.kind === "connecting"
              ? T.colConnecting
              : note.kind === "music"
                ? empty
                  ? T.colMusicYet
                  : T.colMusic(when!)
                : note.kind === "quiet"
                  ? empty
                    ? T.colQuietYet
                    : T.colQuiet(when!)
                  : T.colUnwritten(when!)}
          </p>
        )}
      </div>
    );
  }
  shown.current = { kind: "", since: null };
  if (!empty) return null;
  return (
    <p className="col-empty">
      {!on
        ? !st.disabled && st.out_of_reach
          ? null
          : T.stationOff
        : noText(st)
          ? T.noTextYet
          : st.transcribe === false
            ? T.listenOnly
            : T.waiting}
      {on && noText(st) && S.manage && (
        <>
          {" "}
          <button
            type="button"
            className="col-empty-link"
            onClick={() => go("#/settings/languages")}
          >
            {T.getModels}
          </button>
        </>
      )}
      {on && !noText(st) && st.transcribe === false && S.manage && st.kind !== "remote" && (
        <>
          {" "}
          <button
            type="button"
            className="col-empty-link"
            title={T.writeItDownHint}
            onClick={() => askCard(st.id, true)}
          >
            {T.writeItDown}
          </button>
        </>
      )}
    </p>
  );
}

/** `channel`: the paragraph says the channel its lines were heard on (channels.ts). */
export const ParaView = memo(
  function ParaView({
    para,
    st,
    shown,
    src,
    channel,
  }: {
    para: Para;
    st: Station;
    shown: string;
    src: boolean;
    channel: boolean;
  }) {
    const [linked, setLinked] = useState<string | null>(null);
    const [reveal, setReveal] = useState<string | null>(null);
    const translated = !sameLang(shown, st.language);
    const ids = para.utts.filter((u) => u.audio && u.id != null).map((u) => u.id!);
    const pending = para.utts.some((u) => pick(u, st, shown)[2] === "pending");

    const keyOf = (e: React.SyntheticEvent) =>
      (e.target as HTMLElement).closest<HTMLElement>("[data-k]")?.dataset.k ?? null;
    const onClick = (e: React.MouseEvent) => {
      if (!translated || !window.getSelection()?.isCollapsed) return;
      const k = keyOf(e);
      if (k) setReveal(reveal === k ? null : k);
    };
    const revealed = reveal ? para.utts.find((u) => u.key === reveal) : null;
    // A line's menu, by a secondary click on its words (selected text keeps the system's), or by
    // Shift+F10 / the context-menu key on the paragraph's time, for its first line.
    const menu = useMenu(`line-${useId()}`);
    const onMenu = (e: React.MouseEvent<HTMLElement>) => {
      const k = keyOf(e);
      if (!k || keepsSystemMenu(e.target)) return;
      e.preventDefault();
      menu.show(k, e.currentTarget, { x: e.clientX, y: e.clientY });
    };
    const menuKey = (e: React.KeyboardEvent<HTMLElement>) => {
      if (!isMenuKey(e)) return;
      e.preventDefault();
      menu.show(para.utts[0].key, e.currentTarget);
    };
    const of = menu.of ? para.utts.find((u) => u.key === menu.of) : undefined;

    return (
      <div className="para" data-t={para.start}>
        {of && <LineMenu menu={menu} u={of} utts={para.utts} st={st} shown={shown} />}
        {ids.length ? (
          <button
            type="button"
            className="ts"
            title={`Play from ${hms(para.start)}`}
            aria-label={`Play from ${whenLabel(para.start)}`}
            onClick={() => playReplay(ids, `${st.name} ${hm(para.start)}`)}
            onKeyDown={menuKey}
          >
            <Icon name="play" size={10} />
            <time className="num">{whenLabel(para.start)}</time>
          </button>
        ) : (
          <time className="ts num" title={hms(para.start)}>
            {whenLabel(para.start)}
          </time>
        )}
        <div className="para-body">
          {channel && <p className="para-ch num">{channelText(para.utts[0], placeWords)}</p>}
          <p
            className="para-text"
            dir={dirOf(shown)}
            onClick={onClick}
            onContextMenu={onMenu}
            onMouseOver={src ? (e) => setLinked(keyOf(e)) : undefined}
            onMouseLeave={src ? () => setLinked(null) : undefined}
          >
            {para.utts.map((u, i) => (
              <UttView
                key={`${u.key}:${pick(u, st, shown)[2]}`}
                u={u}
                st={st}
                shown={shown}
                linked={linked === u.key}
                label={
                  !!labelOf(u, st, shown) &&
                  labelOf(u, st, shown) !== (i ? labelOf(para.utts[i - 1], st, shown) : "")
                }
                weak={weakStarts(para.utts, i)}
              />
            ))}
            {pending && !src && <span className="sr-only">{T.translating}</span>}
          </p>
          {src && translated && (
            <p className="para-src" dir={dirOf(st.language)} onContextMenu={onMenu}>
              {para.utts.map((u) => (
                <span
                  key={u.key}
                  data-k={u.key}
                  lang={u.language || st.language}
                  className={cx(linked === u.key && "is-linked")}
                  onMouseOver={() => setLinked(u.key)}
                >
                  {withInaudible(u.text)}{" "}
                </span>
              ))}
            </p>
          )}
          {!src && revealed && (
            <p
              className="para-src is-one"
              dir={dirOf(revealed.language || st.language)}
              lang={revealed.language || st.language}
            >
              <span className="para-src-lang">{langNameEn(revealed.language || st.language)}</span>
              {withInaudible(revealed.text)}
            </p>
          )}
        </div>
      </div>
    );
  },
  (a, b) =>
    a.shown === b.shown &&
    a.src === b.src &&
    a.st === b.st &&
    a.channel === b.channel &&
    a.para.utts.length === b.para.utts.length &&
    a.para.utts.every((u, i) => u === b.para.utts[i]),
);

/** Why an utterance isn't in the reader's language, if it isn't, or for a station whose speech
 * model tells each line's language, the language it told: the chip a run of them shares. A line
 * whose translation was left out says so, as "heard as" says its own reason. */
function labelOf(u: Utterance, st: Station, shown: string): string {
  const [, lang, state] = pick(u, st, shown);
  const other = otherLang(u);
  if (state === "untranslated")
    return leftOut(u, shown) != null ? T.noTranslation : langNameEn(lang);
  if (other) return T.heardAs(langNameEn(other));
  if (state === "" && translatedLater(u.flags, shown, sameLang)) return LATER_CHIP;
  return st.language === "auto" && sameLang(shown, st.language) && u.language
    ? langNameEn(u.language)
    : "";
}

/** A chip whose few words need a sentence: said beside it on hover and on focus, and on a tap
 * where there is neither. The sentence is the chip's description for a screen reader. */
export function HintChip({ label, hint }: { label: string; hint: string }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const chip = useRef<HTMLButtonElement>(null);
  const tip = useRef<HTMLSpanElement>(null);
  const id = useId();
  useLayoutEffect(() => {
    if (!open || !chip.current || !tip.current) return setPos(null);
    const r = chip.current.getBoundingClientRect();
    const w = tip.current.offsetWidth,
      h = tip.current.offsetHeight;
    const below = r.bottom + 6 + h <= innerHeight - 8;
    setPos({
      left: Math.max(8, Math.min(innerWidth - w - 8, r.left)),
      top: below ? r.bottom + 6 : Math.max(8, r.top - h - 6),
    });
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    const outside = (e: PointerEvent) => {
      if (!chip.current?.contains(e.target as Node)) close();
    };
    addEventListener("scroll", close, true); // the text moved from under it
    document.addEventListener("pointerdown", outside);
    return () => {
      removeEventListener("scroll", close, true);
      document.removeEventListener("pointerdown", outside);
    };
  }, [open]);
  return (
    <>
      <button
        ref={chip}
        type="button"
        className="u-lang u-hint"
        lang="en"
        dir="ltr"
        aria-describedby={id}
        onPointerEnter={(e) => {
          if (e.pointerType === "mouse") setOpen(true);
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse" && document.activeElement !== chip.current) setOpen(false);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.stopPropagation();
            setOpen(false);
          }
        }}
      >
        {label}
      </button>
      {createPortal(
        <span
          ref={tip}
          id={id}
          role="tooltip"
          className="pop u-tip"
          lang="en"
          dir="ltr"
          style={open ? { left: pos?.left ?? -9999, top: pos?.top ?? 0 } : { display: "none" }}
        >
          {hint}
        </span>,
        document.body,
      )}
    </>
  );
}

/** A line's menu: Play from here (where its sound is kept), Copy the line (as heard), Copy the
 * translation (where the column shows one), Copy with time and station. Nothing else plays. */
function LineMenu({
  menu,
  u,
  utts,
  st,
  shown,
}: {
  menu: MenuApi;
  u: Utterance;
  utts: Utterance[];
  st: Station;
  shown: string;
}) {
  const [text, , state] = pick(u, st, shown);
  const t = u.t_start;
  const ids = fromHere(utts, u.key);
  const dial = dialHash(u);
  const c = lineCopy({
    heard: u.text,
    translation: state === "" && text !== u.text ? text : null,
    station: st.name,
    when: day(t),
  });
  const then = (f: () => void) => () => {
    menu.close(true);
    f();
  };
  return (
    <Menu menu={menu} label={`The line at ${whenLabel(t)}`}>
      {ids.length > 0 && (
        <MenuItem onSelect={then(() => playReplay(ids, `${st.name} ${hm(t)}`))}>
          Play from here
        </MenuItem>
      )}
      {dial && (
        <MenuItem
          onSelect={then(() => {
            location.hash = dial;
          })}
        >
          Show on the dial
        </MenuItem>
      )}
      <MenuItem onSelect={then(() => copyText(c.line))}>Copy the line</MenuItem>
      {c.translation && (
        <MenuItem onSelect={then(() => copyText(c.translation!))}>Copy the translation</MenuItem>
      )}
      <MenuItem onSelect={then(() => copyText(c.withTime))}>Copy with time and station</MenuItem>
    </Menu>
  );
}

/** The "no translation" chip. Its sentence says why; where translating it afterwards can help (the
 * Mac was busy, or no model was ready) the chip opens a menu with that sentence and the offer to
 * translate the station's untranslated lines, on the Wavescribe machine. */
function NoTranslationChip({ st, why, lang }: { st: Station; why: string; lang: string }) {
  const hint = T.noTranslationWhy(why, langNameEn(lang));
  if (!S.manage || !S.canControl || !LATER_HELPS.has(why))
    return <HintChip label={T.noTranslation} hint={hint} />;
  return <LaterChip st={st} hint={hint} />;
}

function LaterChip({ st, hint }: { st: Station; hint: string }) {
  const menu = useMenu(`lt-${useId().replace(/:/g, "")}`);
  const open = menu.opener("chip", hint);
  return (
    <>
      <button
        {...open}
        className="u-lang u-hint"
        lang="en"
        dir="ltr"
        onClick={(e) => {
          e.stopPropagation();
          open.onClick?.(e);
        }}
      >
        {T.noTranslation}
      </button>
      {/* drawn outside the line's paragraph: a list can't sit inside a paragraph */}
      {menu.of &&
        createPortal(
          <Menu menu={menu} label={hint} className="later-menu">
            <LaterMenuBody st={st} hint={hint} menu={menu} />
          </Menu>,
          document.body,
        )}
    </>
  );
}

/** `weak`: the line starts a run heard through hiss, which its quiet chip says once (lib/weak). */
function UttView({
  u,
  st,
  shown,
  linked,
  label,
  weak,
}: {
  u: Utterance;
  st: Station;
  shown: string;
  linked: boolean;
  label: boolean;
  weak: boolean;
}) {
  const [text, lang, state] = pick(u, st, shown);
  const other = otherLang(u);
  const why = state === "untranslated" ? leftOut(u, shown) : null; // its translation was left out
  const hits = u.hits || [];
  const fresh = S.fresh.has(u.key);
  if (state === "pending") {
    // Grey means "not yet in your language": the words as heard, until the translation replaces
    // them. Names and numbers can be read before it arrives.
    return (
      <span
        data-k={u.key}
        data-u={u.id ?? undefined}
        lang={lang}
        dir="auto"
        className={cx("u", "u-pending", linked && "is-linked")}
        title={`Translating into ${langNameEn(shown)}`}
      >
        {weak && <HintChip label={T.weakSignal} hint={T.weakSignalWhy} />}
        {withInaudible(text)}{" "}
      </span>
    );
  }
  // What "heard as" and "no translation" mean is the chip's own hint, on hover, focus or a tap.
  const title = [
    hits.length ? `Alert rule: ${[...new Set(hits.map((h) => h.rule))].join(", ")}` : "",
    state === "untranslated" && why == null ? `Not translated into ${langNameEn(shown)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const sev = hits.length ? topSeverity(hits.map((h) => h.severity)) : null;
  return (
    <span
      data-k={u.key}
      data-u={u.id ?? undefined}
      lang={lang}
      dir="auto"
      title={title || undefined}
      className={cx(
        "u",
        fresh && "u-fresh",
        state === "untranslated" && "u-untranslated",
        other && "u-other",
        sev && text !== u.text && `u-hit kw-${sev}`,
        linked && "is-linked",
      )}
    >
      {label &&
        (why != null ? (
          <NoTranslationChip st={st} why={why} lang={lang} />
        ) : labelOf(u, st, shown) === LATER_CHIP ? (
          <HintChip label={LATER_CHIP} hint={LATER_CHIP_WHY} />
        ) : other ? (
          <HintChip
            label={labelOf(u, st, shown)}
            hint={T.heardAsWhy(
              langNameEn(other),
              st.language === "auto" ? null : langNameEn(st.language),
            )}
          />
        ) : (
          <span className="u-lang">{labelOf(u, st, shown)}</span>
        ))}
      {weak && <HintChip label={T.weakSignal} hint={T.weakSignalWhy} />}
      {utteranceWords(u, text)}{" "}
    </span>
  );
}
