// Details under Hear it while a frequency plays: how strongly it comes in (words and a small
// meter, followed only while the fold is open), the kind of signal (the band's usual one first),
// the squelch where the kind has one, and last, under Advanced, the channel's width by hand for
// narrow FM and AM. A change goes to the ear at once and the sound goes on (EarApi.retune); a kept
// station plays as it is kept, so only its level shows. The step is the listening bar's (steps.ts),
// the one place it is chosen. Nothing here starts sound.
import { useEffect, useId, useRef, useState } from "react";
import { STEP_TOPIC, stepNow } from "./steps";
import { Select } from "../components/ui";
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import { type Band } from "../manage/bands";
import { bandAt } from "../manage/dial";
import { type Ear, earLabel, earOf, type HearAsk, sameMhz, squelchAsk, squelchStep } from "./ear";
import { earPlayer, type EarApi } from "./Hear";
import { fmtMhz } from "./words";
import {
  arrowStep,
  ownsArrows,
  hasSquelch,
  hasWidth,
  kindChoices,
  kindValue,
  levelWords,
  METER_TOP_DB,
  meterShare,
  modeOfKind,
  SQUELCH_DB,
  squelchAt,
  squelchPlace,
  squelchState,
  squelchWords,
  usualMode,
  widthChoices,
} from "./tune";

/** How long the squelch slider rests before the ear is asked, in ms. */
const SETTLE_MS = 400;

/** Whether Details was left open: it stays so from one frequency to the next (← →, another
 * row), for as long as the page is open. */
let leftOpen = false;

/** The channel width asked for by hand, and where: the ear doesn't say it, so it is known here
 * while the ear hears that frequency that way; anything else asked there is the usual width. */
let widthAt: { mhz: number; mode: string; khz: number } | null = null;
const widthOf = (e: Pick<Ear, "mhz" | "mode">) =>
  widthAt && sameMhz(widthAt.mhz, e.mhz) && widthAt.mode === e.mode ? widthAt.khz : null;

export function TuneFold({
  ear,
  e,
  band,
  tick,
  label,
}: {
  ear: EarApi;
  /** What the ear plays here now. */
  e: Ear;
  band: Band | null;
  /** The person's tick, where its kind asks first; null where it doesn't ask. */
  tick: boolean | null;
  /** It in the page's words, for what plays. */
  label: string;
}) {
  const id = useId();
  const [open, setOpen] = useState(leftOpen);
  const mode = e.mode || usualMode(band);
  // the width by hand: sent only once set, kept while the kind is, the usual again for another
  const [width, setWidth] = useState(() => widthOf(e));
  useEffect(() => setWidth(widthOf(e)), [e.mhz, e.mode]);
  const ask = (o: { mode?: string; squelch_db?: number | null; channel_khz?: number | null }) => {
    const md = o.mode ?? mode;
    const ch =
      md !== mode || !hasWidth(md) ? null : "channel_khz" in o ? (o.channel_khz ?? null) : width;
    widthAt = ch != null ? { mhz: e.mhz, mode: md, khz: ch } : null;
    setWidth(ch);
    void ear.retune({
      mhz: e.mhz,
      mode: md,
      acknowledge: tick === true,
      // the squelch only once chosen here; then it goes with each ask while it is heard this way
      ...squelchAsk(e.mhz, md, o),
      label,
      ...(ch != null ? { channel_khz: ch } : {}),
    });
  };
  // the squelch: the slider moves at once, and the ear is asked once it rests
  const [place, setPlace] = useState(squelchPlace(e.squelch_db));
  useEffect(() => setPlace(squelchPlace(e.squelch_db)), [e.squelch_db, e.mhz]);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const slide = (v: number) => {
    setPlace(v);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => ask({ squelch_db: squelchAt(v) }), SETTLE_MS);
  };
  const kept = e.kept != null;
  return (
    <details
      className="rd-tune"
      open={open}
      onToggle={(ev) => {
        leftOpen = (ev.currentTarget as HTMLDetailsElement).open;
        setOpen(leftOpen);
      }}
    >
      <summary>
        Details<span className="sr-only"> of how it is heard</span>
      </summary>
      <div className="rd-tune-body">
        {open && <Level e={e} />}
        {kept ? (
          <p className="rd-hint">It plays as your station is set up.</p>
        ) : (
          <>
            <div className="rd-tune-f">
              <label htmlFor={`${id}-kind`}>Kind of signal</label>
              <Select
                id={`${id}-kind`}
                value={kindValue(e.mode, band)}
                options={kindChoices(band)}
                onChange={(ev) => ask({ mode: modeOfKind(ev.target.value, band) })}
              />
            </div>
            {hasSquelch(mode) && (
              <div className="rd-tune-f">
                <label htmlFor={`${id}-sq`}>Squelch</label>
                <input
                  id={`${id}-sq`}
                  className="rd-tune-range"
                  type="range"
                  min={SQUELCH_DB.auto}
                  max={SQUELCH_DB.max}
                  step={1}
                  value={place}
                  aria-describedby={`${id}-sq-w`}
                  aria-valuetext={
                    squelchAt(place) == null ? "Automatic" : `Opens at ${squelchAt(place)} dB`
                  }
                  onChange={(ev) => slide(+ev.target.value)}
                />
                <p className="rd-hint" id={`${id}-sq-w`}>
                  {squelchWords(squelchAt(place))}
                </p>
              </div>
            )}
          </>
        )}
        {!kept && hasWidth(mode) && (
          <details className="rd-tune-adv">
            <summary>Advanced</summary>
            <div className="rd-tune-f">
              <label htmlFor={`${id}-width`}>Channel width</label>
              <Select
                id={`${id}-width`}
                value={width == null ? "" : String(width)}
                aria-describedby={`${id}-width-w`}
                options={widthChoices(band, mode)}
                onChange={(ev) => ask({ channel_khz: ev.target.value ? +ev.target.value : null })}
              />
              <p className="rd-hint" id={`${id}-width-w`}>
                Wider if the voice sounds loud and broken; narrower lets in less noise.
              </p>
            </div>
          </details>
        )}
      </div>
    </details>
  );
}

/** How strongly it comes in: the status event's ear where it is this one, else what the ear
 * last said; a word and the dB, and a meter. */
function Level({ e }: { e: Ear }) {
  useTopics("status");
  const told = earOf(S.status?.ear);
  const now = told && sameMhz(told.mhz, e.mhz) ? told : e;
  const words = levelWords(now.hears, now.over_floor_db);
  const sq = hasSquelch(now.mode) ? squelchState(now.squelch_open) : null;
  const db = now.over_floor_db;
  return (
    <div className="rd-tune-lv">
      <div className="rd-tune-level">
        <span
          className="rd-meter"
          role="meter"
          aria-label="How strongly it comes in"
          aria-valuemin={0}
          aria-valuemax={METER_TOP_DB}
          aria-valuenow={
            db == null ? undefined : Math.min(METER_TOP_DB, Math.max(0, Math.round(db)))
          }
          aria-valuetext={words ?? "Not measured yet"}
        >
          <span style={{ transform: `scaleX(${meterShare(db)})` }} />
        </span>
        <span>{words ?? "Not measured yet"}.</span>
      </div>
      {/* on its own line, kept even while empty: it changes by itself, and moves nothing */}
      {hasSquelch(now.mode) && <p className="rd-tune-sq">{sq}</p>}
    </div>
  );
}

/** ← → on a frequency selected, from anywhere on the page but a control that uses them itself
 * (the focus may be nowhere after a click on the dial): it moves by the step (Shift: ten), along
 * the band's channels or raster, and what plays there moves with it, the sound going on;
 * requests don't pile up (one at a time, the last one asked for next). A focus in the panel goes
 * to the new frequency's heading. The step is the listening bar's (steps.ts): the band's own until
 * the person picks one there. ⌥← ⌥→ jump to the next signal that way
 * (`jump`: marks.ts nextSignal), by the same rules, what plays there heard as its band's kind
 * (or the one picked, in the same band). `said`: the frequency now, once per step, for a screen
 * reader, or that there is no signal further that way. */
export function useStepKeys({
  mhz,
  bands,
  reach,
  ear,
  select,
  jump,
}: {
  mhz: number | null;
  bands: Band[];
  /** How far the arrows go outside every band (tune.ts stepReach). */
  reach: readonly [number, number];
  ear: EarApi;
  select: (mhz: number) => void;
  /** The next signal from `mhz` that way, with its name and the kind it is heard as there. */
  jump?: (mhz: number, dir: 1 | -1) => { mhz: number; name: string | null; mode: string } | null;
}) {
  const band = mhz == null ? null : (bandAt(bands, mhz) ?? null);
  const e = ear.m.ear,
    live = !!e && !e.stopped && earPlayer.playing();
  const mode =
    (live && mhz != null && sameMhz(e!.mhz, mhz) ? e!.mode : null) || band?.mode || "nfm";
  useTopics(STEP_TOPIC);
  const [said, setSaid] = useState<{ n: number; text: string } | null>(null);
  // where the ear was last sent from here, and one request at a time
  const sentTo = useRef<number | null>(null),
    busy = useRef(false),
    next = useRef<HearAsk | null>(null);
  if (!live) sentTo.current = null;
  const send = async (req: HearAsk) => {
    if (busy.current) {
      next.current = req;
      return;
    }
    busy.current = true;
    try {
      await ear.retune(req);
    } finally {
      busy.current = false;
      const n = next.current;
      next.current = null;
      if (n) void send(n);
    }
  };
  const say = (text: string) => setSaid((s) => ({ n: (s?.n ?? 0) + 1, text }));
  const onKey = (k: KeyboardEvent) => {
    if (mhz == null || k.defaultPrevented || k.metaKey || k.ctrlKey) return;
    if (k.key !== "ArrowLeft" && k.key !== "ArrowRight") return;
    if (!ownsArrows(k.target as Element)) return;
    const dir = k.key === "ArrowRight" ? 1 : -1;
    if (k.altKey && !jump) return;
    const hit = k.altKey ? jump!(mhz, dir) : null;
    const to = k.altKey
      ? (hit?.mhz ?? null)
      : arrowStep(mhz, dir * (k.shiftKey ? 10 : 1), stepNow(band, mode), band, mode, reach);
    if (k.altKey) k.preventDefault();
    if (to == null) {
      if (k.altKey) say(`No signal further ${dir > 0 ? "up" : "down"} in the receivers' windows.`);
      return;
    }
    k.preventDefault();
    // a jump to another band is heard as that band's kind; within this one, as it is now
    const there = bandAt(bands, to) ?? null;
    const md = hit && there?.id !== band?.id ? there?.mode || hit.mode : mode;
    const here =
      live && (sameMhz(e!.mhz, mhz) || (sentTo.current != null && sameMhz(sentTo.current, mhz)));
    const inPanel = !!document.activeElement?.closest?.(".rd-panel");
    select(to);
    if (inPanel)
      requestAnimationFrame(() =>
        requestAnimationFrame(() =>
          document.querySelector<HTMLElement>(".rd-panel .rd-bhead h2")?.focus(),
        ),
      );
    const f = fmtMhz(to, md);
    say(hit?.name ? `${hit.name}, ${f} MHz` : `${f} MHz`);
    if (here) {
      sentTo.current = to;
      void send({
        mhz: to,
        mode: md,
        acknowledge: false,
        ...squelchStep(mhz, to, md),
        label: earLabel(hit?.name ?? null, f),
      });
    }
  };
  const keys = useRef(onKey);
  keys.current = onKey;
  const on = mhz != null;
  useEffect(() => {
    if (!on) return;
    const h = (k: KeyboardEvent) => keys.current(k);
    addEventListener("keydown", h);
    return () => removeEventListener("keydown", h);
  }, [on]);
  return { said };
}
