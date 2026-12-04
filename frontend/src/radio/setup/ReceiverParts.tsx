// A receiver's own settings, in the parts My setup shows: where it is
// tuned and its gain (and, behind Advanced, the width it takes in and its frequency correction),
// the question a retune asks before it leaves stations out, its stations out of reach with the
// move back, its state, the antenna test with the live spectrum and waterfall, its stations, and
// Remove. One copy: each page lays the parts out its own way.
import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { S } from "../../lib/live";
import {
  ActButton,
  Button,
  ConfirmButton,
  Field,
  Input,
  Select,
  Table,
  Tag,
  act,
  toast,
} from "../../components/ui";
import { type Any, ApiError, post, v1 } from "../../lib/http";
import { usePoll } from "../../lib/poll";
import {
  type Band,
  type Listening,
  listeningWords,
  watchListening,
  watchListensWords,
} from "../../manage/bands";
import { type Receiver, type Span, usable } from "../../manage/dial";
import { andWords } from "../../lib/words";
import type { RxStation } from "../data";
import { fallRgb, fallStops } from "../../lib/fall";
import { retrying } from "../../lib/retry";
import { gainInUse, rxName } from "./receivers";

// The reading view loads it on its own when a column offers the move: it stays its own piece.
const MoveThere = lazy(retrying(() => import("../../manage/MoveStation")));

const RATES: [string, string][] = [
  ["960000", "0.96 MS/s"],
  ["1200000", "1.2 MS/s"],
  ["1440000", "1.44 MS/s"],
  ["1920000", "1.92 MS/s"],
  ["2400000", "2.4 MS/s"],
];

/** How far either side of its centre a receiver hears a channel, in MHz, for saying so. */
const reach = ([lo, hi]: Span) => +((hi - lo) / 2).toFixed(2);

/** A receiver's tuning as it is being edited: the fields, Apply and the question a retune asks
 * first, and its stations it doesn't hear where it is tuned. */
export function useTuning(d: Receiver, reload: () => Promise<void>) {
  const [center, setCenter] = useState(String(d.center_mhz));
  const [gain, setGain] = useState(String(d.gain_db));
  const [rate, setRate] = useState(String(d.sample_rate));
  const [ppm, setPpm] = useState(String(d.ppm ?? 0));
  // Tuned elsewhere meanwhile (a move back to a station, from here or another page): the fields
  // follow, so Apply doesn't undo it.
  useEffect(() => {
    setCenter(String(d.center_mhz));
  }, [d.center_mhz]);
  useEffect(() => {
    setGain(String(d.gain_db));
  }, [d.gain_db]);
  // Its stations it doesn't hear where it is tuned, each with the move back where a centre hears
  // it (a switched-off one is left as it is: the move would start it).
  const outOfReach = (s: RxStation) => !!s.out_of_reach && !S.byId[s.id]?.disabled;
  const away = d.stations.filter(outOfReach);
  // The server's question before a retune leaves stations out; nothing has changed while it is asked.
  const [asked, setAsked] = useState<{ question: string; stops: string[] } | null>(null);
  // The question replaces Apply, and Apply the question: the focus goes along.
  const actions = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current || asked) actions.current?.querySelector<HTMLElement>("button")?.focus();
    opened.current = true;
  }, [!!asked]);
  const apply = async (confirmed = false) => {
    setAsked(null);
    let after: Any;
    try {
      after = await v1("POST", "/api/v1/receivers/{id}", {
        params: { id: d.id },
        body: {
          center_mhz: +center,
          gain_db: +gain,
          sample_rate: +rate,
          ppm: Math.round(+ppm) || 0,
          retune: confirmed,
        },
      });
    } catch (e) {
      if (e instanceof ApiError && e.code === "retune" && !confirmed) {
        setAsked({ question: e.message, stops: e.data.holders || [] });
        return;
      }
      throw e;
    }
    const was = new Set(away.map((s) => s.id));
    const left = ((after?.stations || []) as RxStation[])
      .filter((s) => outOfReach(s) && !was.has(s.id))
      .map((s) => s.name);
    toast(
      left.length
        ? `Receiver ${rxName(d.id)} retuned; out of its reach now: ${andWords(left)}`
        : "Receiver retuned; its stations restarted",
    );
    await reload();
  };
  // The move replaces its own button: the focus goes to Apply.
  const moved = async () => {
    await reload();
    requestAnimationFrame(() => actions.current?.querySelector<HTMLElement>("button")?.focus());
  };
  // No to the question: the fields go back to how the receiver is tuned.
  const keep = () => {
    setAsked(null);
    setCenter(String(d.center_mhz));
    setGain(String(d.gain_db));
    setRate(String(d.sample_rate));
    setPpm(String(d.ppm ?? 0));
  };
  return {
    center,
    setCenter,
    gain,
    setGain,
    rate,
    setRate,
    ppm,
    setPpm,
    away,
    asked,
    actions,
    apply,
    moved,
    keep,
  };
}
export type Tuning = ReturnType<typeof useTuning>;

/** Where it is tuned and its gain: its own, and the gain it runs at there where that differs,
 * with the server's reason (gainInUse). */
export function TuningFields({ d, t }: { d: Receiver; t: Tuning }) {
  const use = gainInUse(d);
  return (
    <div className="m-form m-form-4">
      <Field
        id={`c-${d.id}`}
        label="Tuned to (MHz)"
        hint={`Its centre, the middle of what it takes in. The receiver's own spike sits there, so nothing is heard exactly there; FM stations up to ${reach(usable(d.span_mhz, "wfm"))} MHz either side are, and narrow channels up to ${reach(usable(d.span_mhz, "nfm"))} MHz.`}
      >
        <Input
          id={`c-${d.id}`}
          type="number"
          step={0.05}
          value={t.center}
          onChange={(e) => t.setCenter(e.target.value)}
        />
      </Field>
      <Field
        id={`g-${d.id}`}
        label="Gain (dB)"
        hint="How much it amplifies, 0–49.6. Too much overloads it and adds false signals; too little loses weak stations."
      >
        <Input
          id={`g-${d.id}`}
          type="number"
          step={0.1}
          value={t.gain}
          onChange={(e) => t.setGain(e.target.value)}
        />
        {use && (
          <p className="m-hint su-gain-use">
            <span className="num">{use.db} dB</span> where it is tuned now.
            {use.why && <> {use.why}</>}
          </p>
        )}
      </Field>
    </div>
  );
}

/** The width it takes in and its frequency correction: kept behind Advanced by both pages. */
export function WidthFields({ d, t }: { d: Receiver; t: Tuning }) {
  return (
    <div className="m-form m-form-4">
      <Field
        id={`r-${d.id}`}
        label="Width it takes in"
        hint="Samples per second (sample rate): wider hears more of the band at once and costs more CPU."
      >
        <Select
          id={`r-${d.id}`}
          value={t.rate}
          onChange={(e) => t.setRate(e.target.value)}
          options={RATES}
        />
      </Field>
      <Field
        id={`p-${d.id}`}
        label="Frequency correction"
        hint="Its crystal's error in parts per million (ppm), as rtl_test -p measures it. 0 for one with a TCXO."
      >
        <Input
          id={`p-${d.id}`}
          type="number"
          step={1}
          min={-500}
          max={500}
          value={t.ppm}
          onChange={(e) => t.setPpm(e.target.value)}
        />
      </Field>
    </div>
  );
}

/** Apply, or the question a retune asks before it leaves stations out, in Apply's place. */
export function ApplyBar({ t }: { t: Tuning }) {
  return (
    <>
      {t.asked && (
        <p className="m-line" role="status">
          {t.asked.question}
        </p>
      )}
      <div ref={t.actions} className="m-actions">
        {t.asked ? (
          <>
            <ActButton key="yes" variant="primary" run={() => t.apply(true)}>
              {t.asked.stops.length
                ? `Stop ${andWords(t.asked.stops)} and apply`
                : "Apply all the same"}
            </ActButton>
            <Button variant="ghost" onClick={t.keep}>
              Keep it as it is
            </Button>
          </>
        ) : (
          // Its own button, not the yes still busy with the retune: that one can't take the focus.
          <ActButton key="apply" variant="primary" run={() => t.apply()}>
            Apply
          </ActButton>
        )}
      </div>
    </>
  );
}

/** Its stations it doesn't hear where it is tuned, each with the move back where one is. */
export function AwayNotes({ d, t }: { d: Receiver; t: Tuning }) {
  return (
    <>
      {t.away.map((s) => (
        <div key={s.id} className="m-trouble">
          <p>{s.out_of_reach}</p>
          {s.reach_center_mhz != null && (
            <Suspense fallback={null}>
              <MoveThere s={s} device={d.id} onDone={t.moved} />
            </Suspense>
          )}
        </div>
      ))}
    </>
  );
}

/** Running or idle, overload, restarts, and whether it was added on the page. */
export function StatusTags({ d }: { d: Receiver }) {
  const over = d.clipped > 0.001;
  return (
    <>
      {d.running ? <Tag tone="good">running</Tag> : <Tag tone="muted">idle</Tag>}
      {over && <Tag tone="warn">overload {(d.clipped * 100).toFixed(2)}%</Tag>}
      {d.reconnects > 0 && <Tag tone="warn">{d.reconnects} restarts</Tag>}
      {d.origin === "page" && <Tag tone="accent">added here</Tag>}
    </>
  );
}

/** Test the antenna: runs the receiver with no station, for the spectrum. */
export function AntennaTest({ d, reload }: { d: Receiver; reload: () => Promise<void> }) {
  return (
    <>
      <ActButton
        variant="secondary"
        run={async () => {
          await v1("POST", "/api/v1/receivers/{id}/monitor", {
            params: { id: d.id },
            body: { on: !d.monitoring },
          });
          await reload();
        }}
      >
        {d.monitoring ? "Stop the antenna test" : "Test the antenna"}
      </ActButton>
      <span className="m-hint rd-inline">
        Runs the receiver with no station, so the spectrum shows what the antenna picks up.
      </span>
    </>
  );
}

/** Remove, for a receiver added on the page (one from the stations file stays there). */
export function RemoveReceiver({ d, reload }: { d: Receiver; reload: () => Promise<void> }) {
  if (d.origin !== "page") return null;
  return (
    <ConfirmButton
      icon="trash"
      confirm={`Remove receiver ${d.id}`}
      onConfirm={() =>
        act(async () => {
          await v1("DELETE", "/api/v1/receivers/{id}", { params: { id: d.id } });
          await reload();
        }, "Removed")
      }
    >
      Remove
    </ConfirmButton>
  );
}

/** The stations the receiver carries: where, whether running, and how strong. */
export function StationsTable({ d, bands }: { d: Receiver; bands: Band[] }) {
  return (
    <Table
      caption={`Stations on receiver ${d.id}`}
      empty="No station uses this receiver yet."
      cols={[
        { label: "Station" },
        { label: "MHz", num: true },
        { label: "Running" },
        { label: "Signal" },
      ]}
    >
      {d.stations.map((s: Any) => {
        // A watch's frequency is the middle of its window: its channels are said instead.
        const w = S.byId[s.id]?.watch;
        const l = w != null ? watchListening(w, bands) : null;
        return (
          <tr key={s.name}>
            <td dir="auto">{s.name}</td>
            <td className="num">
              {w != null ? (l ? listeningWords(l) : watchListensWords(w, bands)) : s.mhz.toFixed(2)}
            </td>
            <td>{s.running ? "yes" : "no"}</td>
            <td className="num-cell">
              {s.signal_db != null ? (
                <>
                  {s.signal_db} dBFS{s.clipped > 0.001 && <Tag tone="warn">overload</Tag>}
                </>
              ) : (
                "–"
              )}
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

/** Starts learning the receiver's own signals, with its antenna disconnected: the one scan
 * Wavescribe runs at a time. `pause` stops the stations it runs until it is done. Returns the scan
 * job. On /api/manage until /api/v1's scan takes `learn_spurs` and `pause`. */
export async function learnOwnSignals(device: string, pause = false): Promise<Any> {
  return (
    await post("/radio/scan", {
      device,
      band: "all",
      learn_spurs: true,
      ...(pause ? { pause: true } : {}),
    })
  ).scan;
}

/** What a watch on the receiver listens on, for the spectrum to shade: its first and last channel,
 * by station id. */
type Watched = Record<string, Listening>;

/** The live spectrum and its waterfall. Both sit on the instrument's dark surface in either theme. */
export function Spectrum({ d, bands }: { d: Any; bands: Band[] }) {
  const spec = useRef<HTMLCanvasElement>(null);
  const fall = useRef<HTMLCanvasElement>(null);
  const [note, setNote] = useState(
    "The spectrum shows while the receiver runs: start one of its stations, or test the antenna.",
  );
  // asked as it shows, then about twice a second; a failed ask leaves the last one drawn
  const { data } = usePoll(
    async () =>
      (await v1("GET", "/api/v1/receivers/{id}/spectrum", { params: { id: d.id } })) as Any,
    450,
    { key: d.id },
  );
  // the receiver and the bands as they are now, for drawing each answer once as it comes
  const held = useRef({ d, bands });
  held.current = { d, bands };
  useEffect(() => {
    if (!data) return;
    const { d, bands } = held.current;
    const s = data.spectrum;
    if (!s) {
      setNote(
        "No spectrum: the receiver isn't running. Start one of its stations, or test the antenna.",
      );
      return;
    }
    const css = getComputedStyle(document.documentElement);
    const tok = (n: string) => css.getPropertyValue(n).trim() || "#888";
    const watched: Watched = {};
    for (const st of d.stations) {
      const w = S.byId[st.id]?.watch;
      const l = w != null ? watchListening(w, bands) : null;
      if (l) watched[st.id] = l;
    }
    const shaded = d.stations
      .filter((st: Any) => watched[st.id])
      .map((st: Any) => ` Shaded: what ${st.name} listens on, ${listeningWords(watched[st.id])}.`)
      .join("");
    setNote(
      `Tuned to ${(s.center_hz / 1e6).toFixed(3)} MHz, in the middle: a spike there is the receiver's own, and nothing is heard exactly there · gain ${s.gain_db} dB. Peaks are stations; a flat floor with no peaks means no antenna, or too little gain.${shaded}`,
    );
    drawSpectrum(spec.current!, s, d, watched, tok);
    drawFall(fall.current!, s);
  }, [data]);
  return (
    <figure className="m-scope">
      <canvas
        ref={spec}
        className="m-spectrum"
        width={1024}
        height={180}
        role="img"
        aria-label={`Spectrum of receiver ${d.id}`}
      />
      <canvas
        ref={fall}
        className="m-fall"
        width={512}
        height={140}
        role="img"
        aria-label={`Waterfall of receiver ${d.id}`}
      />
      <figcaption className="m-hint">{note}</figcaption>
    </figure>
  );
}

function drawSpectrum(
  canvas: HTMLCanvasElement,
  s: Any,
  d: Any,
  watched: Watched,
  tok: (n: string) => string,
) {
  const ctx = canvas.getContext("2d")!;
  const W = canvas.width,
    H = canvas.height,
    lo = -100,
    hi = -10;
  ctx.clearRect(0, 0, W, H);
  ctx.strokeStyle = tok("--band-tick");
  ctx.fillStyle = tok("--band-ink-2");
  ctx.font = `20px ${tok("--font")}`;
  ctx.lineWidth = 1;
  for (let db = -90; db <= -20; db += 20) {
    const y = H - ((db - lo) / (hi - lo)) * H;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(W, y);
    ctx.stroke();
    ctx.fillText(`${db} dB`, 6, y - 6);
  }
  const start = s.center_hz - s.sample_rate / 2;
  const at = (mhz: number) => ((mhz * 1e6 - start) / s.sample_rate) * W;
  for (const st of d.stations) {
    ctx.fillStyle = tok("--accent");
    const l = watched[st.id];
    if (l) {
      // A watch's frequency is the middle of its window, where nothing need be heard: its channels
      // are shaded instead, half a channel past the first and last.
      const half = l.step_khz / 2e3;
      const x0 = at(l.lo - half),
        x1 = at(l.hi + half);
      ctx.globalAlpha = 0.22;
      ctx.fillRect(x0, 0, Math.max(2, x1 - x0), H);
      ctx.globalAlpha = 1;
      ctx.fillText(st.name, Math.min(W - 180, x1 + 6), 24);
      continue;
    }
    const x = at(st.mhz);
    ctx.fillRect(x - 1, 0, 2, H);
    ctx.fillText(`${st.name} ${st.mhz.toFixed(1)}`, Math.min(W - 180, x + 6), 24);
  }
  ctx.strokeStyle = s.clipped > 0.001 ? tok("--band-lamp-trouble") : tok("--band-ink");
  ctx.lineWidth = 2;
  ctx.beginPath();
  s.db.forEach((v: number, i: number) => {
    const x = (i / (s.db.length - 1)) * W;
    const y = H - ((Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo)) * H;
    if (i) ctx.lineTo(x, y);
    else ctx.moveTo(x, y);
  });
  ctx.stroke();
}

/** One row per poll, scrolling down. Noise stays near the band's black; signal warms through the
 * accent to near white, one hue family so strength reads as brightness. */
function drawFall(canvas: HTMLCanvasElement, s: Any) {
  const ctx = canvas.getContext("2d")!;
  const W = canvas.width,
    H = canvas.height;
  ctx.drawImage(canvas, 0, 0, W, H - 1, 0, 1, W, H - 1);
  const row = ctx.createImageData(W, 1);
  const n = s.db.length;
  const stops = fallStops();
  for (let x = 0; x < W; x++) {
    const c = fallRgb((s.db[Math.floor((x / W) * n)] + 100) / 80, stops);
    row.data.set([c[0], c[1], c[2], 255], x * 4);
  }
  ctx.putImageData(row, 0, 0);
}
