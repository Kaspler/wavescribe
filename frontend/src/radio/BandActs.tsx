// In a band's view, for a band whose channels talk now and then (scan.ts): Hear whoever talks,
// the ear going round the channels one receiver's window holds and playing whichever one someone
// talks on, with each channel that talked and Skip; and Watch this band, a watch station writing
// down whatever is said on them, or showing it live where the kind of radio's words aren't kept
// (the panel Find had), stopped where it was started. Where the band's kind of radio asks first,
// both wait for the same tick as Hear it, asked once above them.
import { asideRefusal } from "./aside";
import { useMemo, useState } from "react";
import { ActButton, Button, Lamp, NeedLine, type Told, useTold } from "../components/ui";
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import { del, post } from "../lib/http";
import { refreshPage } from "../manage/api";
import { type Band, bandLabel, bandName } from "../manage/bands";
import { useWatchesHere, WatchBand } from "./WatchPanel";
import type { Policies, RadioReceiver, Retention } from "./data";
import { type Busy, busyWith, hearRule, PAUSED_WORDS } from "./ear";
import type { EarApi } from "./Hear";
import type { Sel } from "./Map";
import { isOpen } from "./caught";
import type { Watching } from "./CaughtList";
import {
  bandChannels,
  bandOfWatch,
  bandTick,
  tickedFor,
  channelNo,
  channelsIn,
  channelWords,
  rowWords,
  SCAN_NAME,
  scanHint,
  scanOfBand,
  scanOn,
  scanRows,
  scanState,
  skippedWords,
  type Watch,
  watchingSay,
  watchKeeps,
  watchOfBand,
} from "./scan";
import { focusSoon } from "./hooks";
import { bandCtx, ctxOn, rowCtx } from "./CtxMenu";
import { TALKED_ACTS } from "./ctxItems";
import { ListenTick, noFreeWords } from "./need";
import { fmtMhz, type Job, rxName } from "./words";

/** The watch stations, as the page's state says them (drawn again when the stations change, not
 * on every status), and whether each runs now, as the radio view's receivers say. */
export function useWatches(
  receivers: readonly { stations: readonly { id: string; running: boolean }[] }[],
): Watch[] {
  useTopics("state");
  const on = new Set(
    receivers.flatMap((r) => r.stations.filter((s) => s.running).map((s) => s.id)),
  );
  const list: Watch[] = Object.values(S.byId)
    .filter((s) => s.watch != null)
    .map((s) => ({
      id: s.id,
      name: s.name,
      device: s.device ?? null,
      watch: s.watch!,
      privacy: s.privacy ?? null,
      running: on.has(s.id),
    }));
  const key = JSON.stringify(list);
  return useMemo(() => list, [key]);
}

/** Who watches what now, for Caught's empty sentence, by what each watch's kind of radio keeps
 * (scan.ts watchingSay), with the band of the first whose catches show there (else the first) to
 * show (`show`; none where it can't be shown). */
export function watchingOf(
  watches: readonly Watch[],
  bands: readonly Band[],
  policies: Policies,
  show?: (b: Band) => void,
): Watching | null {
  const on = watches
    .filter((w) => w.running)
    .map((w) => {
      const band = bandOfWatch(w, bands);
      return {
        w,
        band,
        rx: w.device,
        label: band ? bandLabel(band) : w.name,
        cls: w.privacy ?? band?.privacy ?? null,
      };
    });
  if (!on.length) return null;
  const say = watchingSay(
    on.map((x) => ({ rx: x.rx, band: x.label, cls: x.cls })),
    policies,
  );
  const first = (
    on.find((x) => isOpen(x.cls, policies) && !watchKeeps(x.cls, policies).live) ?? on[0]
  ).band;
  return {
    words: say.listed,
    many: say.many,
    apart: say.apart,
    band: first && show ? { name: bandLabel(first), show: () => show(first) } : null,
  };
}

/** What keeps a receiver from taking it, in the words the page says it in. */
const busyText = (rx: string, b: Busy) =>
  typeof b === "string" ? `Receiver ${rxName(rx)} is ${b} just now` : b.sentence.replace(/\.$/, "");
const end = (s: string) => (/[.!?]$/.test(s) ? s : `${s}.`);

export interface BandActsProps {
  band: Band;
  bands: Band[];
  ear: EarApi;
  receivers: RadioReceiver[];
  jobs: Record<string, Job>;
  policies: Policies;
  retention: Retention | null;
  onMove: (rx: string, mhz: number) => Promise<boolean>;
  onSel: (s: Sel) => void;
  onChanged: () => void;
  /** The receiver to offer the watch with, where it may watch (chosen from its menu). */
  prefer?: string;
}

/** The person's own confirmation that they may listen to the band's kind of radio: the server's
 * sentence while it is asked (`tick`, else null), whether it is given (`ok`), and what was pressed
 * for meanwhile (`told`): a button waiting for it points at it, never ticks it. */
interface Tick {
  tick: string | null;
  /** The kind of radio the sentence is about. */
  tickKind: string | null;
  ok: boolean;
  /** The tick as Watch goes by it (scan.ts tickedFor). */
  acked: boolean | undefined;
  told: Told;
}
const TICK_ID = "rd-band-tick";

/** Hear whoever talks where the ear plays here, Watch this band where this Wavescribe watches;
 * where listening to the band's kind of radio isn't confirmed yet (or the server asked), the one
 * tick above both, which each waits for, until it is confirmed: then never again for that kind. */
export function BandActs(p: BandActsProps) {
  const b = p.band,
    m = p.ear.m;
  const here = useWatchesHere(),
    rx = watchDevice(b, p.receivers, p.jobs, p.prefer);
  const refused = m.scanRefusal?.band === b.id ? m.scanRefusal : null;
  const { says: tick, kind: tickKind } = bandTick(
    hearRule(b.privacy, p.policies).tick,
    b.privacy,
    refused,
  );
  const warning = p.policies[tickKind ?? b.privacy]?.warning ?? null;
  // the tick is the person's for the kind its sentence was about: another kind's comes unticked
  const [okFor, setOkFor] = useState<string | null>(null);
  const { ok, acked } = tickedFor(okFor, { says: tick, kind: tickKind }, b.privacy);
  const setOk = (v: boolean) => setOkFor(v ? tickKind : null);
  const told = useTold();
  const scans = m.missing === false,
    watches = here && !!rx;
  if (!scans && !watches) return null;
  return (
    <div
      className="rd-block rd-bacts"
      onKeyDown={ctxOn(() => bandCtx(b.id, bandName(b))).onKeyDown}
    >
      {tick && (
        <ListenTick
          id={TICK_ID}
          says={tick}
          warning={warning}
          checked={ok}
          onChange={setOk}
          told={told}
        />
      )}
      {scans && (
        <WhoeverTalks {...p} tick={tick} tickKind={tickKind} ok={ok} acked={acked} told={told} />
      )}
      {watches && (
        <WatchIt
          {...p}
          rx={rx!}
          tick={tick}
          tickKind={tickKind}
          ok={ok}
          acked={acked}
          told={told}
        />
      )}
    </div>
  );
}

function WhoeverTalks(p: BandActsProps & Tick) {
  const b = p.band,
    ear = p.ear,
    m = ear.m,
    mode = b.mode ?? "nfm",
    { tick, ok } = p;
  const chs = useMemo(() => bandChannels(b), [b]);
  const e = m.ear && !m.ear.stopped ? m.ear : null;
  const on = scanOn<Busy>(chs, p.receivers, mode, b.channel_khz, e?.receiver ?? null, (rx) =>
    busyWith(p.jobs[rx]),
  );
  const refused = m.scanRefusal?.band === b.id ? m.scanRefusal : null;
  const scan = e?.scan && scanOfBand(e.scan, b) ? e.scan : null;
  const fmt = (mhz: number) => fmtMhz(mhz, mode),
    ch = (mhz: number) => channelWords(b, mhz, fmt);
  const busy = on?.busy != null ? busyText(on.rx, on.busy) : null;
  const ask = (rx: string | null, freqs: number[]) =>
    ear.scan({
      band: b.id,
      label: bandLabel(b),
      freqs_mhz: freqs,
      mode,
      channel_khz: b.channel_khz,
      acknowledge: tick && ok ? p.tickKind : null,
      receiver: rx,
    });
  // none holds any: the server says which receiver could go there; moved, it is asked again on
  // the channels its window holds there
  const moveThere = async () => {
    const n = refused?.nearest;
    if (!n || !(await p.onMove(n.id, n.center_mhz))) return;
    const rx = p.receivers.find((r) => r.id === n.id),
      w = rx ? rx.span_mhz[1] - rx.span_mhz[0] : 2.4;
    const there = channelsIn(
      chs,
      [n.center_mhz - w / 2, n.center_mhz + w / 2],
      mode,
      b.channel_khz,
    );
    await ask(n.id, there.length ? there : chs);
  };
  // Stay: the going round ends on the channel it is on, which Selected then shows, playing
  const stay = async (mhz: number) => {
    await ear.stay();
    p.onSel({ t: "freq", mhz });
    requestAnimationFrame(() =>
      document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
    );
  };

  if (scan && e) {
    const rows = scanRows(scan),
      talked = (mhz: number) => (scan.hits[mhz.toFixed(5)] ?? 0) > 0;
    const at = scan.holding_mhz ?? (talked(e.mhz) ? e.mhz : null),
      n = at != null ? channelNo(b, at) : null;
    const skipped = skippedWords(e.skipped, e.receiver);
    return (
      <section className="rd-scan" aria-label={SCAN_NAME}>
        <div role="status" className="rd-hear">
          <p className={`rd-hear-l s-${m.sound ? "playing" : "held"}`}>
            <Lamp state={m.sound ? (scan.holding_mhz != null ? "speech" : "wait") : "trouble"} />
            <span>
              {scanState(scan, e.receiver, ch)}
              {!m.sound && " It plays in another window."}
            </span>
          </p>
        </div>
        <div className="rd-actions">
          <Button variant="secondary" icon="stop" onClick={ear.stop}>
            Stop
          </Button>
          {at != null && m.sound && (
            <Button
              variant="ghost"
              onClick={() => stay(at)}
              title={`Stop going round, and go on hearing ${ch(at)} MHz`}
            >
              Stay on {n ? `channel ${n}` : fmt(at)}
            </Button>
          )}
        </div>
        {skipped && <p className="rd-hint">{skipped}</p>}
        {rows.length ? (
          <ul className="rd-ents rd-scan-rows" aria-label="Channels someone talked on">
            {rows.map((r) => {
              const no = channelNo(b, r.mhz);
              return (
                <li
                  key={r.mhz}
                  className={`rd-scan-row${r.now ? " is-now" : ""}${r.skipped ? " is-off" : ""}`}
                  {...ctxOn((t) =>
                    rowCtx(
                      `t${r.mhz}`,
                      no ? `Channel ${no}, ${fmt(r.mhz)} MHz` : `${fmt(r.mhz)} MHz`,
                      t.closest("li"),
                      TALKED_ACTS,
                    ),
                  )}
                >
                  <span className="num rd-f" data-copy={`${fmt(r.mhz)} MHz`}>
                    {fmt(r.mhz)}
                  </span>
                  <span className="rd-ent-t">
                    {no && <span className="rd-nm">Channel {no}</span>}
                    <span className="rd-sub">{rowWords(r)}</span>
                  </span>
                  {r.now && <Lamp state="speech" label="Talking now" />}
                  <Button
                    size="sm"
                    variant="ghost"
                    data-act="skip"
                    onClick={() => ear.skip(r.mhz, !r.skipped)}
                    aria-label={`${r.skipped ? "Don't skip" : "Skip"} ${ch(r.mhz)}`}
                  >
                    {r.skipped ? "Don't skip" : "Skip"}
                  </Button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="rd-hint">Nobody has talked yet.</p>
        )}
      </section>
    );
  }

  const why =
    refused &&
    (refused.code === "acknowledge"
      ? `Listening to this kind of radio asks you first: tick the sentence above if it's true for you, then ${SCAN_NAME} again.`
      : refused.code === "paused"
        ? PAUSED_WORDS
        : refused.code === "set_aside"
          ? asideRefusal(refused.message || "")
          : end(refused.message || `${SCAN_NAME} can't start just now`));
  // greyed out only where the line under it says why (listening paused, its receiver busy); without
  // the tick, pressing it points at the tick
  return (
    <section className="rd-scan" aria-label={SCAN_NAME}>
      <div className="rd-actions">
        <Button
          variant="primary"
          icon="speaker"
          data-act="scan"
          busy={m.scanning === b.id}
          disabled={ear.paused || !!busy}
          onClick={() =>
            tick && !ok ? p.told.tell(TICK_ID) : ask(on?.rx ?? null, on?.channels ?? chs)
          }
        >
          {SCAN_NAME}
        </Button>
      </div>
      <div role="status" className="rd-hear">
        {why && (
          <p className="rd-hear-l s-refused">
            <Lamp state="trouble" />
            <span>{why}</span>
          </p>
        )}
      </div>
      {refused?.code === "band" && refused.nearest && (
        <div className="rd-actions">
          <Button
            variant="secondary"
            size="sm"
            onClick={moveThere}
            title={`Move receiver ${rxName(refused.nearest.id)} so that its window holds the band's channels, then ${SCAN_NAME.toLowerCase()}`}
          >
            Move {rxName(refused.nearest.id)} there
          </Button>
        </div>
      )}
      {!why && (
        <p className="rd-hint">{ear.paused ? PAUSED_WORDS : scanHint(on, chs.length, busy)}</p>
      )}
    </section>
  );
}

/** The receiver a watch is offered with: the one asked for, where it is free or may be moved;
 * else of those, the one whose window holds most of the band, then a free one (none of its
 * stations to ask about), then the first; else the first of all. */
function watchDevice(
  b: Band,
  rxs: RadioReceiver[],
  jobs: Record<string, Job>,
  prefer?: string,
): RadioReceiver | null {
  const ok = (r: RadioReceiver) => jobs[r.id]?.movable || jobs[r.id]?.free;
  const asked = rxs.find((r) => r.id === prefer);
  if (asked && ok(asked)) return asked;
  const over = (r: RadioReceiver) =>
    Math.max(0, Math.min(r.span_mhz[1], b.stop_mhz) - Math.max(r.span_mhz[0], b.start_mhz));
  return (
    [...rxs]
      .filter(ok)
      .sort(
        (x, y) => over(y) - over(x) || Number(!!jobs[y.id]?.free) - Number(!!jobs[x.id]?.free),
      )[0] ??
    rxs[0] ??
    null
  );
}

function WatchIt(p: BandActsProps & Tick & { rx: RadioReceiver }) {
  const b = p.band,
    rx = p.rx,
    { tick, ok } = p;
  const watches = useWatches(p.receivers);
  const [asking, setAsking] = useState(false);
  const watched = watches.find((w) => w.running && watchOfBand(w, b));
  // the focus on what replaces the button, once the radio view says the watch runs or stopped
  const focus = (id: string) => focusSoon(`#${id}`, ".rd-panel .rd-bhead h2", 240);
  const done = async () => {
    await refreshPage();
    p.onChanged();
  };
  if (watched) {
    // a slice of the band, where it is wider than a receiver hears at once: which
    const by = watched.device ? rxName(watched.device) : null,
      w = watched.watch;
    const what = Array.isArray(w) ? `${w[0].toFixed(3)}–${w[1].toFixed(3)} MHz of it` : "it";
    const keeps = watchKeeps(watched.privacy ?? b.privacy, p.policies, p.retention);
    return (
      <section className="rd-watch" aria-label="Watching">
        <p className="rd-hear-l s-playing">
          <Lamp state="speech" />
          <span>
            {by
              ? `${by} is watching ${what}`
              : `${what[0].toUpperCase()}${what.slice(1)} is watched`}
            : {keeps.running}
          </span>
        </p>
        <div className="rd-actions">
          <ActButton
            id="rd-watch-stop"
            variant="secondary"
            icon="stop"
            data-act="unwatch"
            run={async () => {
              await post(`/stations/${encodeURIComponent(watched.id)}/stop`);
              await done();
              focus("rd-watch-open");
            }}
          >
            Stop watching
          </ActButton>
          <a className="rd-link" href={`#/s/${encodeURIComponent(watched.id)}`}>
            Read
          </a>
        </div>
      </section>
    );
  }
  const job = p.jobs[rx.id];
  const others = p.receivers.filter((r) => r.id !== rx.id);
  // the receiver offered is the best that may watch: where even it can't, none can, and why is
  // said under the button from the start, as a problem once pressed
  const noFree = !job?.movable && !job?.free && rx.busy_code !== "live";
  const FREE_ID = "rd-watch-free";
  // what it keeps, said before it starts and while it is asked: the kind of radio's policy
  const hint = <p className="rd-hint">{watchKeeps(b.privacy, p.policies, p.retention).idle}</p>;
  return (
    <section className="rd-watch" aria-label="Watching">
      {asking ? (
        <WatchBand
          band={b}
          device={rx.id}
          holders={rx.stations.filter((s) => s.running).map((s) => s.name)}
          byHand={rx.busy_code === "live"}
          letGo={(id) => del(`/live/${encodeURIComponent(id)}`)}
          liveClosed={() => {}}
          free={others.find((r) => p.jobs[r.id]?.free)?.id ?? null}
          others={others.map((r) => r.id)}
          needsAck={!!tick}
          acked={p.acked}
          onNeed={() => p.told.tell(TICK_ID)}
          watches={watches}
          bands={p.bands}
          onDone={async () => {
            setAsking(false);
            await done();
            focus("rd-watch-stop");
          }}
          onCancel={() => {
            setAsking(false);
            focus("rd-watch-open");
          }}
        />
      ) : (
        <div className="rd-actions">
          <Button
            id="rd-watch-open"
            variant="secondary"
            icon="antenna"
            data-act="watch"
            onClick={() =>
              tick && !ok ? p.told.tell(TICK_ID) : noFree ? p.told.tell(FREE_ID) : setAsking(true)
            }
          >
            Watch this band with {rxName(rx.id)}
          </Button>
        </div>
      )}
      {!asking && noFree && (
        <NeedLine
          key={p.told.key(FREE_ID)}
          need={{
            id: FREE_ID,
            say: noFreeWords(
              p.receivers.map((r) => r.id),
              p.jobs,
            ),
          }}
          told={p.told.is(FREE_ID)}
        />
      )}
      {hint}
    </section>
  );
}
