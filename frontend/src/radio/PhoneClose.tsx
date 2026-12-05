// A close-up on a phone, under a receiver's row in the simple list (phoneSignals.ts): what it shows,
// with a chip for each band in the window and Whole window. One receiver's row is open at a time.
import { useState } from "react";
import { bandOfWindow, onDial } from "../manage/dial";
import type { Band } from "../manage/bands";
import { S } from "../lib/live";
import { usePoll } from "../lib/poll";
import { useTopics } from "../lib/store";
import { whenLabel } from "../lib/time";
import {
  type Closeup,
  type CloseRx,
  type CloseTick,
  type CloseView,
  closeView,
  type Seen,
  partWords,
} from "./closeup";
import { type KeptStation, marksSource, type Policies, type RadioReceiver } from "./data";
import { chooseSquelch, earOf, hearBlocked, type HearAsk } from "./ear";
import { type EarApi, hearHere } from "./Hear";
import { Icon } from "../components/Icon";
import { radioAt } from "../lib/router";
import { bandAt, hears } from "../manage/dial";
import { type Part, useCloseup } from "./closeupRows";
import { type Row, Rows } from "./listRows";
import { markLook, type MarkLook, seenOnly } from "./marks";
import { keptNothing } from "./offers";
import {
  PHONE_ROWS,
  type PhoneSignal,
  phoneCloseup,
  phoneSignals,
  stripLine,
  stripTicks,
  stripX,
} from "./phoneSignals";
import { markState } from "./pointWords";
import type { Row as FineRow } from "./waterfall";
import { closeNum, fmtMhz, type Job, rxColours, rxName } from "./words";
import "./phoneClose.css";

export function PhoneHead({ view: v }: { view: CloseView }) {
  const chip = (on: boolean) => `rd-pc-chip${on ? " on" : ""}`;
  return (
    <div className="rd-pc-head">
      <p className="rd-pc-cap">
        <span className="rd-rxc">{rxName(v.rx)}</span>
        <b>{v.label ?? "Whole window"}</b>
        <span className="num">{partWords(v.shown)}</span>
      </p>
      <div className="rd-pc-chips" role="group" aria-label="What the close-up shows">
        <button type="button" className={chip(!v.band)} aria-pressed={!v.band} onClick={v.close}>
          Whole window
        </button>
        {v.chips.map((c) => (
          <button
            key={c.id}
            type="button"
            className={chip(c.id === v.band)}
            aria-pressed={c.id === v.band}
            onClick={() => v.choose(c.id)}
          >
            {c.label}
            {c.inPart && <small> in part</small>}
          </button>
        ))}
      </div>
    </div>
  );
}

/** What of `part` lies past `window`, as [from, to] in MHz. */
function outside(part: Part, window?: Part): [number, number][] {
  const out: [number, number][] = [];
  if (window && window.lo > part.lo) out.push([part.lo, window.lo]);
  if (window && window.hi < part.hi) out.push([window.hi, part.hi]);
  return out;
}

/** The strip's width and height in its own units: it is drawn to the width it has. */
const STRIP_W = 360,
  STRIP_H = 64;

/** The newest fine row across the part (stripLine), where you hear marked over it, and the
 * close-up's steps under it (stripTicks). */
export function PhoneStrip(p: {
  row: FineRow | null;
  part: Part;
  ticks: readonly CloseTick[];
  ear: number | null;
  /** Where each signal listed under it is. */
  marks?: readonly number[];
  /** Its receiver's window: what lies past it is shaded. */
  window?: Part;
}) {
  const d = stripLine(p.row, p.part, STRIP_W, STRIP_H);
  const at = (mhz: number) => `${+((stripX(mhz, p.part, STRIP_W) / STRIP_W) * 100).toFixed(1)}%`;
  const ear = p.ear != null && p.ear >= p.part.lo && p.ear <= p.part.hi ? at(p.ear) : null;
  return (
    <div className="rd-pc-strip" aria-hidden="true">
      <svg viewBox={`0 0 ${STRIP_W} ${STRIP_H}`} preserveAspectRatio="none">
        {d && <path d={d} />}
        {outside(p.part, p.window).map(([a, b]) => (
          <rect
            key={a}
            className="rd-pc-past"
            x={stripX(a, p.part, STRIP_W)}
            width={stripX(b, p.part, STRIP_W) - stripX(a, p.part, STRIP_W)}
            y={0}
            height={STRIP_H}
          />
        ))}
      </svg>
      {ear && <i className="rd-pc-ear" style={{ left: ear }} />}
      {p.marks?.map((mhz) => (
        <i key={mhz} className="rd-pc-mk" style={{ left: at(mhz) }} />
      ))}
      <div className="rd-pc-tks">
        {stripTicks(p.ticks, STRIP_W).map((t) => (
          <span
            key={t.x}
            className={t.label ? "on" : undefined}
            style={{ left: `${(t.x / STRIP_W) * 100}%` }}
          >
            {t.label}
          </span>
        ))}
      </div>
    </div>
  );
}

/** What hearing from a phone's close-up needs: the list's ear and what each receiver does. */
export interface PhoneEar {
  ear: EarApi;
  jobs: Record<string, Job>;
}

/** What the list does for a phone's close-up: hear (its ear), and move a receiver as Go to's
 * "Move C there" does (`onMove`), the move's line said in `moved`. */
export interface PhoneAct {
  ear: EarApi;
  onMove: (rx: string, mhz: number) => Promise<boolean>;
  moved: { n: number; text: string } | null;
}

/** Where a close-up says something of its band: the server's words for a refusal, else a band
 * with nothing on the air (closeup.ts quietWords). */
export function PhoneSaid(p: { view: Pick<CloseView, "quiet">; refused: string | null }) {
  const q = p.view.quiet;
  if (p.refused)
    return (
      <p className="rd-pc-said" role="status">
        {p.refused}
      </p>
    );
  return (
    q && (
      <p className="rd-pc-said">
        <b>{q.line}</b> {q.busy}
      </p>
    )
  );
}

/** Past its receiver's window: what it is, and the same Move as on the Mac; once pressed, the
 * move's line. */
function PhoneOut(p: { view: CloseView; moved: PhoneAct["moved"] }) {
  const [asked, setAsked] = useState<number | null>(null);
  const v = p.view,
    who = rxName(v.rx),
    move = v.move;
  if (!move || !v.label) return null;
  const said = p.moved && asked != null && p.moved.n > asked ? p.moved.text : null;
  return (
    <div className="rd-pc-out">
      <b>Outside {who}'s window</b>
      <button
        type="button"
        className="rd-pc-move"
        onClick={() => {
          setAsked(p.moved?.n ?? 0);
          move();
        }}
      >
        Move {who} to take in all of {v.label}
      </button>
      <p className="rd-sv-moved" role="status">
        {said}
      </p>
    </div>
  );
}

/** What a tap on signal `s` does: heard at once by Hear it's rules (hearHere), or, where they ask
 * first (its kind's tick, listening paused, nothing free to hear it on), opened in Go to
 * (radioAt), where its tick waits for the person, never ticked for them. */
export function phoneTap(
  s: { mhz: number; name: string | null },
  x: PhoneEar & Pick<PhoneData, "receivers" | "bands" | "policies">,
): { hear: HearAsk } | { go: string } {
  const shown = onDial(x.bands),
    b = bandAt(shown, s.mhz),
    mode = b?.mode ?? null;
  const cover = x.receivers.find((rx) => hears([rx.span_mhz[0], rx.span_mhz[1]], s.mhz, mode));
  const f = fmtMhz(s.mhz, mode);
  const { tick, hp, hv } = hearHere({
    ear: x.ear,
    mhz: s.mhz,
    f,
    mode,
    name: s.name,
    cover: cover?.id ?? null,
    cls: b ? b.privacy : null,
    policies: x.policies,
    receivers: x.receivers,
    jobs: x.jobs,
    ticked: null,
    classOf: (g) => bandAt(shown, g)?.privacy ?? null,
    fmt: (g) => fmtMhz(g, bandAt(shown, g)?.mode ?? mode),
    nameAt: () => null,
  });
  if (!hv || tick || hearBlocked({ ...hp, paused: x.ear.paused }))
    return { go: radioAt(s.mhz, mode) };
  const label = s.name ? `${s.name} · ${f} MHz` : `${f} MHz`;
  return { hear: { mhz: s.mhz, mode, acknowledge: null, label } };
}

/** A tap, done: heard (a refusal opens Go to there, which says it), or Go to. */
async function tapped(t: ReturnType<typeof phoneTap>, ear: EarApi) {
  if ("go" in t) return void (location.hash = t.go);
  chooseSquelch(null);
  if (await ear.hear(t.hear)) location.hash = radioAt(t.hear.mhz, t.hear.mode);
}

/** The signals as rows, in frequency order: the frequency, the kept name, what it does; a tap
 * hears one (onTap), except the one playing; past PHONE_ROWS, "Show N more". */
export function PhoneSignals(p: {
  signals: readonly PhoneSignal[];
  onTap?: (s: PhoneSignal) => void;
}) {
  const [all, setAll] = useState(false);
  const shown = all ? p.signals : p.signals.slice(0, PHONE_ROWS),
    more = p.signals.length - shown.length;
  return (
    <>
      <ul className="rd-pc-rows">
        {shown.map((s) => (
          <li key={s.mhz} className={s.playing ? "on" : undefined}>
            {s.playing || !p.onTap ? (
              <SignalWords s={s} />
            ) : (
              <button type="button" onClick={() => p.onTap?.(s)}>
                <SignalWords s={s} />
                <Icon name="right" size={14} aria-hidden="true" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {more > 0 && (
        <button type="button" className="rd-pc-more" onClick={() => setAll(true)}>
          Show {more} more
        </button>
      )}
    </>
  );
}

const SignalWords = ({ s }: { s: PhoneSignal }) => (
  <>
    <span className="rd-pc-f num">{closeNum(s.mhz)}</span>
    <span className="rd-pc-n">{s.name}</span>
    <span className="rd-pc-w">{s.words}</span>
  </>
);

/** What a phone's close-up needs of the list: the radio view and the kept stations. */
export interface PhoneData {
  receivers: readonly RadioReceiver[];
  bands: Band[];
  policies: Policies;
  kept: readonly KeptStation[];
}

const MARKS_MS = 5000;

/** The signals in close-up `c`: the detector's marks there (asked every MARKS_MS while it is
 * open), each in its state's words, the kept stations there, and where you hear. */
function useSignals(
  c: Closeup | null,
  d: PhoneData,
  ear: number | null,
): { signals: PhoneSignal[]; seen: Seen | undefined } {
  const part = c?.shown ?? null;
  const marked = usePoll(
    () => (part ? marksSource(part.lo, part.hi) : Promise.resolve(null)),
    MARKS_MS,
    { on: !!part, key: part && `${part.lo}|${part.hi}` },
  );
  if (!part) return { signals: [], seen: undefined };
  const now = Date.now(),
    got = marked.data?.marks ?? [];
  const looks: Record<number, MarkLook> = {};
  for (const m of got)
    looks[m.id] = markLook(m, now, whenLabel, {
      covered: true,
      memoryOnly: keptNothing(d.policies, m.privacy),
      quiet: seenOnly(m.privacy, d.policies),
    });
  const marks = got.map((m) => ({ mhz: m.mhz, words: markState(looks[m.id]) }));
  // until the marks are in, nothing is said of a band being empty
  const looking = Object.fromEntries(d.receivers.map((r) => [r.id, r.looking ? "looking" : null]));
  const seen = marked.data ? { marks: got, looks, looking } : undefined;
  const on: Record<string, number> = {};
  for (const rx of d.receivers) for (const s of rx.stations) on[s.id] = s.mhz;
  const kept = d.kept.flatMap((k) => {
    const mhz = on[k.id] ?? k.fm_mhz?.[0] ?? k.mhz?.[0];
    return mhz == null ? [] : [{ mhz, name: k.name, words: k.running ? "kept · writing" : "kept" }];
  });
  return { signals: phoneSignals(part, marks, kept, ear), seen };
}

/** The close-up receiver `rx` opens to: the band its window sits in, else its whole window. */
export function PhoneClose(p: {
  rx: CloseRx;
  d: PhoneData & Partial<PhoneEar & PhoneAct>;
  colour?: string;
}) {
  const [lo, hi] = p.rx.span_mhz;
  const bands = p.d.bands;
  const [band, setBand] = useState(() => bandOfWindow(onDial(bands), lo, hi)?.id ?? null);
  const c = phoneCloseup(p.rx, bands, band);
  const { look, error } = useCloseup(c && p.rx.id, c?.asked ?? null, STRIP_W * 2);
  useTopics("status");
  const ear = (S.manage ? earOf(S.status?.ear)?.mhz : null) ?? null;
  const { signals, seen } = useSignals(c, p.d, ear);
  const { ear: ear0, jobs, onMove } = p.d;
  if (!c) return null;
  const travel = onMove && ((rx: string, mhz: number) => void onMove(rx, mhz));
  const v = closeView(
    c,
    bands,
    () => setBand(null),
    (id) => setBand(id),
    travel,
    seen,
  );
  const style: React.CSSProperties & { "--c"?: string } = { "--c": p.colour };
  return (
    <div className="rd-pc" style={style}>
      <PhoneHead view={v} />
      <PhoneSaid view={v} refused={error} />
      <PhoneOut view={v} moved={p.d.moved ?? null} />
      <PhoneStrip
        row={look?.kept.rows.at(-1) ?? null}
        part={v.shown}
        ticks={v.ticksIn(STRIP_W, ear)}
        ear={ear}
        marks={signals.map((s) => s.mhz)}
        window={v.window}
      />
      <PhoneSignals
        signals={signals}
        onTap={
          ear0 && jobs
            ? (s) => void tapped(phoneTap(s, { ...p.d, ear: ear0, jobs }), ear0)
            : undefined
        }
      />
    </div>
  );
}

/** The receivers' rows, each opening to its close-up (one at a time). */
export function ReceiverRows(p: {
  rows: Row[];
  d: {
    v: Omit<PhoneData, "kept">;
    kept: readonly KeptStation[];
    jobs: Record<string, Job>;
  } & PhoneAct;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const { v, ...more } = p.d;
  const colours = rxColours(v.receivers.map((x) => x.id));
  const rows = p.rows.map((r) => {
    const rx = v.receivers.find((x) => x.id === r.key);
    if (!rx || !phoneCloseup(rx, v.bands, null)) return r;
    const on = open === r.key;
    const toggle = () => setOpen(on ? null : r.key);
    return {
      ...r,
      open: {
        on,
        toggle,
        body: on && <PhoneClose rx={rx} d={{ ...v, ...more }} colour={colours[rx.id]} />,
      },
    };
  });
  return <Rows rows={rows} empty="No receiver is set up." />;
}
