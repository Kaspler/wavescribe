// Health: is every station heard and keeping up, and is this machine coping? Storage: how much
// is kept, and for how long.
import { useRef, useState } from "react";
import { columnLag, headerLag, headerProblem, skippedChecks } from "../lib/behind";
import { S } from "../lib/live";
import { type Lamp as LampState } from "../lib/station";
import { useTopics } from "../lib/store";
import { ago, day, hm } from "../lib/time";
import {
  ActButton,
  Advanced,
  Check,
  Field,
  Input,
  Lamp,
  LinkButton,
  Section,
  Table,
  Tag,
  cx,
} from "../components/ui";
import { retentionBody, retentionForm, type RetentionForm } from "../lib/retention";
import { T, behindLines, pausedLines } from "../reading/strings";
import { PAUSED_HEAD, PAUSED_LABEL, pausedOf, pausedOnly } from "../lib/later";
import { type Any, v1 } from "../lib/http";
import { MB, sizeKept } from "../lib/words";
import { usePoll } from "../lib/poll";
import { num, secs } from "./api";
import { checksLine } from "./checks";
import { alertsLine, meshLine } from "./deliveries";
import { footprintText, memoryLine } from "./memory";
import { offSaid } from "./off";
import { WaitingLines } from "./Confirm";
import { AGAIN, againOf, damagedRows } from "./damaged";

type StatusJson = Any; // allowed: the server status the page shows, read as loosely as before

export function Status() {
  const {
    data: s,
    error,
    reload,
  } = usePoll(async (): Promise<Any> => v1("GET", "/api/v1/health"), 5000);
  // Whether a rule that is on asks the model to confirm its matches: the checks' line is said
  // then, even before the first check. Rules change on another page, so once is enough.
  const { data: rules } = usePoll(
    () =>
      v1("GET", "/api/v1/rules")
        .then((v) => v.rules as Any[])
        .catch(() => [] as Any[]),
    null,
  );
  const verifyOn = !!rules?.some((r) => r.enabled && r.verify);
  if (!s)
    return <p className="m-loading">{error ? `Couldn't load the status: ${error}` : "Loading…"}</p>;
  const problem = headerProblem(s);
  const damaged = damagedRows(s.damaged_files);
  return (
    <>
      {/* As the header's lamp says it, in the same words. */}
      {problem !== null && (
        <p className="m-trouble st-problem">
          <strong>{T.problem}:</strong> {problem || "something can't be heard."}
        </p>
      )}
      {/* Only while there are any: no lamp or toast for a file set aside, which started afresh. */}
      {damaged.length > 0 && (
        <Section
          id="st-damaged"
          title="Files that couldn't be read at start"
          description="Everything else started as usual."
        >
          <ul className="m-list st-damaged">
            {damaged.map((f) => (
              <li key={f.file} className="m-item">
                <p>{f.said}</p>
                {againOf(f).length > 0 && (
                  <p className="m-hint">
                    Asked again:{" "}
                    {againOf(f).map((a, i, l) => (
                      <span key={a}>
                        {i === 0 ? "" : i === l.length - 1 ? " and " : ", "}
                        <a href={AGAIN[a][1]}>{AGAIN[a][0]}</a>
                      </span>
                    ))}
                    .
                  </p>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}
      {s.notifier === "none" && (
        <Section
          id="st-notify"
          title="Notifications are off"
          description="Notifications are turned off for Wavescribe in System Settings, so alerts show here and in the alerts list, without a notification or a sound. To have them again: System Settings → Notifications → Wavescribe."
        />
      )}
      {s.certificates === false && (
        <Section
          id="st-certificates"
          title="https certificates aren't checked"
          description="The ffmpeg that plays internet stations here plays an https station even when its certificate isn't valid (expired, self-signed or made out for another name). ffmpeg 9 and later check it, as a browser does: install ffmpeg 9 or later, or use the Mac app, which carries its own."
        />
      )}
      {s.radio_waiting?.length > 0 && (
        <Section
          id="st-waiting"
          title="Waiting for your answer"
          description="Some of what you chose for radio that isn't broadcast waits for you to confirm it. Text you kept stays while it waits."
        >
          <WaitingLines lines={s.radio_waiting} then={reload} />
        </Section>
      )}
      <StationHealth s={s} />
      <Machine s={s} />
      {Object.keys(s.outputs || {}).length > 0 && <OutputHealth outs={s.outputs} />}
      <Advanced id="health-pipeline" label="Models and queues">
        <Pipeline s={s} verifyOn={verifyOn} />
      </Advanced>
    </>
  );
}

export function Storage() {
  const { data: s, error } = usePoll(async (): Promise<Any> => v1("GET", "/api/v1/health"), null);
  if (!s)
    return (
      <p className="m-loading">{error ? `Couldn't load the storage: ${error}` : "Loading…"}</p>
    );
  return <Retention s={s} />;
}

/** A number and its unit never part at a line end (a phone's narrow State cell); "quiet 1 s" is
 * kept whole as well. */
const together = (s: string) => s.replace(/(\d) (s|min|h)\b/g, "$1\u00a0$2");

/** A size on the disk as the server gives it, in `unit` bytes: 340 MB, 1.2 GB (decimal). */
const diskText = (v: number | null | undefined, unit = 1) => (v == null ? "–" : sizeKept(v * unit));

function stationLamp(st: Any): [LampState, string] {
  if (st.remote)
    return st.connected
      ? ["on", `following, ${st.received || 0} received`]
      : ["trouble", `reconnecting${st.error ? `: ${st.error}` : ""}`];
  if (st.stopping) return ["wait", "stopping"];
  if (!st.connected && st.error) {
    const next =
      st.retry_in_s >= 1
        ? together(`next try in ${Math.ceil(st.retry_in_s)} s`)
        : "trying again now";
    return ["trouble", `down: ${st.error} · ${next}`];
  }
  if (!st.connected) return ["trouble", "reconnecting"];
  if (st.music) return ["dim", "music"];
  if (st.in_speech) return ["speech", "speech"];
  return ["on", `quiet\u00a0${together(ago(st.quiet_s || 0))}`];
}

/** Whether the machine keeps up, live from the status the page already receives. */
function KeepingUp() {
  useTopics("status");
  const lag = headerLag(S.status);
  const skipped = skippedChecks(S.status);
  if (!lag.behind && !skipped) return null;
  return (
    <div className="m-note" role="status">
      {lag.behind && pausedOnly(S.status) ? (
        <p>
          <strong>{PAUSED_HEAD}.</strong> {pausedLines(S.status?.load?.reason).join(" ")}
        </p>
      ) : (
        lag.behind && (
          <p>
            <strong>{T.behindBy(lag.minutes)}.</strong>{" "}
            {behindLines(lag.minutes, S.status?.load?.reason).join(" ")}
          </p>
        )
      )}
      {skipped > 0 && <p className="is-trouble">{T.checksSkipped}</p>}
    </div>
  );
}

export function StationHealth({ s }: { s: StatusJson }) {
  useTopics("status");
  const pl = s.pipeline || {};
  const rows = Object.entries(pl.stations || {}) as [string, Any][];
  const signal = rows.some(([, st]) => st.signal_db != null); // only radios report one
  return (
    <Section
      id="st-health"
      title="Stations"
      description="From the end of what was said to its text and to its translation, over the last 10 minutes: the usual time (p50) and the slow one (p95). On talk without pauses, a slow time of about 10 s is normal: a line is cut only after 20 s, at its last short pause, so its text waits for the rest of that stretch. A stream's own delay behind the broadcast, often 5–30 s, comes on top."
    >
      <KeepingUp />
      <div className="m-lag">
        <Table
          caption="Running stations"
          empty="No station is running."
          cols={[
            { label: "Station" },
            { label: "State" },
            ...(signal ? [{ label: "Signal" }] : []),
            { label: "Text, usual", num: true },
            { label: "slow", num: true },
            { label: "Translated, usual", num: true },
            { label: "slow", num: true },
            { label: "Lines", num: true },
          ]}
        >
          {rows.map(([id, st]) => {
            const [lamp, state] = stationLamp(st);
            const lag = (pl.lag || {})[id] || {};
            const late = columnLag(S.live[id]);
            const over = st.clipped > 0.001;
            return (
              <tr key={id}>
                <td>
                  <span className="m-station">
                    <Lamp state={lamp} />
                    {S.byId[id]?.name || id}
                  </span>
                </td>
                <td className={cx(lamp === "trouble" && "is-trouble")}>
                  {state}
                  {st.reconnects ? ` · ${st.reconnects} reconnects` : ""}
                  {late.text && <span className="is-trouble"> · {T.colBehind(late.text)}</span>}
                  {late.translation && ` · ${T.colTranslationBehind(late.translation)}`}
                  {pausedOf(S.live[id]?.translation_paused) && ` · ${PAUSED_LABEL}`}
                </td>
                {signal && (
                  <td className="num-cell">
                    {st.signal_db != null ? (
                      <>
                        {st.signal_db} dBFS{over && <Tag tone="warn">overload</Tag>}
                      </>
                    ) : (
                      "–"
                    )}
                  </td>
                )}
                <td className="num">{secs(lag.text_p50)}</td>
                <td className="num">{secs(lag.text_p95)}</td>
                <td className="num">{secs(lag.translated_p50)}</td>
                <td className="num">{secs(lag.translated_p95)}</td>
                <td className="num">{lag.n ?? 0}</td>
              </tr>
            );
          })}
        </Table>
      </div>
    </Section>
  );
}

interface Meter {
  label: string;
  value: string;
  detail: string;
  key: string;
  max?: number;
  unit: (v: number) => string;
  trouble?: boolean;
}

function Machine({ s }: { s: Any }) {
  const sys = s.system || {};
  const p = sys.process || {},
    mem = sys.memory || {},
    cpu = sys.cpu || {},
    gpu = sys.gpu || {};
  const pow = sys.power || {},
    disk = sys.disk || {},
    net = sys.network || {};
  const pressure = mem.pressure && mem.pressure !== "normal";
  const battery =
    pow.battery_percent != null
      ? `battery ${Math.round(pow.battery_percent)}%${pow.on_ac ? ", on power" : pow.minutes_remaining ? `, ${num(pow.minutes_remaining / 60)} h left` : ""}`
      : "no battery reading";
  const meters: Meter[] = [
    {
      label: "Memory",
      key: "footprint_mb",
      value: footprintText(p.footprint_mb),
      unit: footprintText,
      trouble: pressure,
      detail: `Wavescribe's footprint · system ${num(mem.used_gb)} of ${num(mem.total_gb, 0)} GB used${mem.swap_used_gb ? `, swap ${num(mem.swap_used_gb)} GB` : ""}${pressure ? `, pressure ${mem.pressure}` : ""}`,
    },
    {
      label: "CPU",
      key: "process_cpu",
      value: p.cpu_percent == null ? "measuring…" : `${num(p.cpu_percent, 0)}%`,
      unit: (v) => `${num(v, 0)}%`,
      detail: `of one core · whole machine ${num(cpu.total_percent, 0)}% of ${cpu.cores || "?"} cores`,
    },
    {
      label: "GPU",
      key: "gpu",
      max: 100,
      value: `${num(gpu.utilization_percent, 0)}%`,
      unit: (v) => `${num(v, 0)}%`,
      detail: `whole GPU at that instant, so it's spiky · ${num(gpu.in_use_memory_gb ?? gpu.allocated_memory_gb)} GB in use`,
    },
    {
      label: "Power",
      key: "watts",
      value: pow.system_watts != null ? `${num(pow.system_watts)} W` : "–",
      unit: (v) => `${num(v)} W`,
      detail: `whole machine · ${battery}`,
    },
    {
      label: "Disk free",
      key: "disk_free_gb",
      value: disk.free_gb != null ? `${num(disk.free_gb, 0)} GB` : "–",
      unit: (v) => `${num(v, 0)} GB`,
      trouble: disk.free_percent != null && disk.free_percent < 10,
      detail: `${num(disk.free_percent, 0)}% · database ${diskText(disk.db_mb, MB)} · audio ${diskText(disk.audio_mb, MB)}`,
    },
    {
      label: "Network",
      key: "rx_kbps",
      value: net.rx_kbps == null ? "measuring…" : `${num(net.rx_kbps, 0)} kbit/s in`,
      unit: (v) => `${num(v, 0)} kbit/s`,
      detail: `${num(net.tx_kbps, 0)} kbit/s out: streams, outputs and the feed`,
    },
  ];
  const hist: Any[] = s.history || [];
  const memory = memoryLine(s.memory);
  return (
    <Section
      id="st-mac"
      title="This machine"
      description={`The last hour, sampled every 15 s. Up ${ago(s.uptime_s)}.`}
    >
      <ul className="meters">
        {meters.map((m) => (
          <li key={m.key} className={cx("meter", m.trouble && "is-trouble")}>
            <span className="meter-label">{m.label}</span>
            <span className="meter-value num">{m.value}</span>
            <Trace
              label={m.label}
              times={hist.map((x) => x.t)}
              values={hist.map((x) => x[m.key])}
              max={m.max}
              unit={m.unit}
            />
            <span className="meter-detail">{m.detail}</span>
          </li>
        ))}
      </ul>
      {memory && <p className="m-hint">{memory}</p>}
    </Section>
  );
}

/** One measurement over the last hour: a thin line from zero, with a readout under the pointer. */
function Trace({
  values,
  times,
  max,
  unit,
  label,
}: {
  values: (number | null)[];
  times: number[];
  max?: number;
  unit: (v: number) => string;
  label: string;
}) {
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<SVGSVGElement>(null);
  const W = 240,
    H = 32;
  const pts = values
    .map((v, i) => [i, v] as const)
    .filter((x): x is readonly [number, number] => x[1] != null);
  if (pts.length < 2) return <span className="trace trace-empty">collecting…</span>;
  const top = max ?? (Math.max(...pts.map(([, v]) => v)) * 1.15 || 1);
  const n = values.length - 1 || 1;
  const x = (i: number) => (i / n) * W;
  const y = (v: number) => H - 1 - Math.min(1, v / top) * (H - 3);
  const line = pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const hit =
    at != null ? pts.reduce((a, b) => (Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a)) : null;
  const lo = Math.min(...pts.map(([, v]) => v)),
    hi = Math.max(...pts.map(([, v]) => v));
  return (
    <span className="trace">
      <svg
        ref={box}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`${label}, last hour: ${unit(lo)} to ${unit(hi)}`}
        onPointerMove={(e) => {
          const r = box.current!.getBoundingClientRect();
          setAt(Math.round(((e.clientX - r.left) / r.width) * n));
        }}
        onPointerLeave={() => setAt(null)}
      >
        <line className="trace-base" x1="0" x2={W} y1={H - 0.5} y2={H - 0.5} />
        <polyline points={line} />
        {hit && <line className="trace-cursor" x1={x(hit[0])} x2={x(hit[0])} y1="0" y2={H} />}
      </svg>
      {hit && (
        <span className="trace-tip num" style={{ left: `${(hit[0] / n) * 100}%` }}>
          {hm(times[hit[0]])} · {unit(hit[1])}
        </span>
      )}
    </span>
  );
}

function Pipeline({ s, verifyOn }: { s: Any; verifyOn: boolean }) {
  const pl = s.pipeline || {};
  const models = pl.models || {};
  const errors = Object.entries(models.errors || {});
  const dropped = Object.entries(pl.dropped || {});
  const llm = s.llm_rules;
  const checks = llm ? checksLine(llm.verify, verifyOn) : null;
  return (
    <Section
      id="st-pipe"
      title="What's loaded"
      description={`Speech: ${(models.asr || []).join(", ") || "none loaded"} · translation: ${models.mt || "loads when first needed"}`}
    >
      {models.loading && (
        <p className="m-line">
          <Tag tone="warn">loading {models.loading}</Tag>
        </p>
      )}
      {errors.length > 0 && (
        <p className="m-trouble">{errors.map(([k, v]) => `${k}: ${v}`).join("; ")}</p>
      )}
      <Table
        caption="Queues"
        cols={[
          { label: "Queue" },
          { label: "Waiting", num: true },
          { label: "Busy, last minute", num: true },
        ]}
      >
        <tr>
          <td>Speech recognition</td>
          <td className="num">{pl.asr_queue ?? "–"}</td>
          <td className="num">{Math.round((pl.asr_busy || 0) * 100)}%</td>
        </tr>
        <tr>
          <td>Translation and described rules</td>
          <td className="num">{pl.mt_queue ?? "–"}</td>
          <td className="num">{Math.round((pl.mt_busy || 0) * 100)}%</td>
        </tr>
      </Table>
      <p className="m-hint">
        {dropped.length
          ? `Dropped since start: ${dropped.map(([k, v]) => `${k} ${v}`).join(", ")}. `
          : "Nothing dropped since start. "}
        {llm &&
          `Described rules: ${llm.checks} checks, ${llm.matches} matches${llm.last_ms ? `, the last took ${(llm.last_ms / 1000).toFixed(1)} s` : ""}${llm.error ? `, error: ${llm.error}` : ""}. `}
        {checks && `${checks} `}
        This node: {s.node?.name} ({s.node?.url || location.origin}).
      </p>
    </Section>
  );
}

function OutputHealth({ outs }: { outs: Record<string, Any> }) {
  return (
    <Section id="st-outs" title="Connections">
      <Table
        caption="Connections"
        cols={[
          { label: "Connection" },
          { label: "Sent", num: true },
          { label: "Failed", num: true },
          { label: "Dropped", num: true },
          { label: "Queued", num: true },
          { label: "Last error" },
        ]}
      >
        {Object.entries(outs).map(([id, o]) => (
          <tr key={id}>
            <td>
              {id}
              {o.waiting && (
                <>
                  {" "}
                  <Tag tone="warn">waiting</Tag>
                </>
              )}
              {o.mesh?.cap_reached && (
                <>
                  {" "}
                  <Tag tone="warn">daily cap reached</Tag>
                </>
              )}
              {alertsLine(o) && <span className="m-cell-note is-wide">{alertsLine(o)}</span>}
              {meshLine(o.mesh, hm) && (
                <span className="m-cell-note is-wide">{meshLine(o.mesh, hm)}</span>
              )}
            </td>
            <td className="num">{o.sent}</td>
            <td className="num">{o.failed}</td>
            <td className="num">{o.dropped}</td>
            <td className="num">{o.queued}</td>
            <td className={o.last_error ? "is-trouble" : "m-muted"}>{o.last_error || "–"}</td>
          </tr>
        ))}
      </Table>
    </Section>
  );
}

export function Retention({ s }: { s: StatusJson }) {
  const st = s.store;
  const r = st?.retention || {};
  // speech audio's days or Never, text's days or No age limit: 0 is neither (lib/retention.ts)
  const [f, setF] = useState<RetentionForm>(() => retentionForm(r));
  const edit = (change: Partial<RetentionForm>) => setF((was) => ({ ...was, ...change }));
  if (!st) {
    return (
      <Section id="st-keep" title="Nothing is kept">
        <p className="m-line">
          {offSaid(s.store_off) ??
            "This run keeps nothing (it was started with --no-store), so there's no history, search, replay or Ask."}
        </p>
      </Section>
    );
  }
  const since = Math.round(Date.now() / 1000) - 86400;
  const recOff = r.audio_days == null;
  return (
    <Section
      id="st-keep"
      title="How long it's kept"
      description={`${st.utterances.toLocaleString()} lines since ${day(st.oldest)} · database ${diskText(st.db_bytes)} · speech audio ${diskText(st.audio_bytes)} in ${st.audio_files.toLocaleString()} files`}
      actions={
        r.recording ? (
          <Tag tone="good">recording speech</Tag>
        ) : (
          <Tag tone="muted">not recording</Tag>
        )
      }
    >
      <div className="m-form m-form-3">
        <Field
          id={!recOff && f.audioNever ? undefined : "ret-audio"}
          label="Keep speech audio (days)"
          hint={
            recOff
              ? (offSaid(r.audio_off) ??
                "Recording is off: Wavescribe was started with audio keeping off, so this can't change until it starts again.")
              : f.audioNever
                ? "Speech audio isn't recorded from now on; what was recorded goes as it ages."
                : "Each line's audio replays from its time in the transcript."
          }
        >
          {recOff ? (
            <Input id="ret-audio" type="number" value="" disabled />
          ) : (
            <div className="m-spoken">
              {!f.audioNever && (
                <Input
                  id="ret-audio"
                  type="number"
                  min={0.5}
                  step={0.5}
                  value={f.audioDays}
                  onChange={(e) => edit({ audioDays: e.target.value })}
                />
              )}
              <Check checked={f.audioNever} onChange={(audioNever) => edit({ audioNever })}>
                Never
              </Check>
            </div>
          )}
        </Field>
        <Field
          id={f.textKeep ? undefined : "ret-text"}
          label="Keep text (days)"
          hint="Four talk stations add about 11 GB a year."
        >
          <div className="m-spoken">
            {!f.textKeep && (
              <Input
                id="ret-text"
                type="number"
                min={1}
                step={1}
                value={f.textDays}
                onChange={(e) => edit({ textDays: e.target.value })}
              />
            )}
            <Check checked={f.textKeep} onChange={(textKeep) => edit({ textKeep })}>
              No age limit
            </Check>
          </div>
        </Field>
      </div>
      <Advanced id="storage">
        <div className="m-form m-form-3">
          <Field
            id="ret-cap"
            label="Audio cap (GB)"
            hint="Above this, the oldest audio goes first."
          >
            <Input
              id="ret-cap"
              type="number"
              min={0}
              step={0.5}
              value={f.audioGb}
              disabled={r.audio_max_gb == null}
              onChange={(e) => edit({ audioGb: e.target.value })}
            />
          </Field>
        </div>
        <p className="m-line">
          <LinkButton
            href={`/feed/v1/utterances?format=ndjson&since=${since}&limit=10000`}
            variant="ghost"
            icon="download"
          >
            Last 24 h as NDJSON
          </LinkButton>
          <span className="m-hint rd-inline">One JSON object per line, for scripts.</span>
        </p>
      </Advanced>
      <div className="m-actions">
        <ActButton
          variant="primary"
          done="Saved"
          run={() => {
            // 0 days is refused here as the server refuses it; an emptied field keeps its value
            const body = retentionBody(f, r);
            return "refused" in body
              ? Promise.reject(new Error(body.refused))
              : v1("POST", "/api/v1/retention", { body });
          }}
        >
          Save
        </ActButton>
        <LinkButton
          href={`/feed/v1/utterances?format=csv&since=${since}&limit=10000`}
          icon="download"
        >
          Last 24 h as CSV
        </LinkButton>
      </div>
      <p className="m-hint">
        Only speech is kept: the music gate drops songs before transcription. Recorded broadcasts
        are copyrighted, so keep them for your own use.
      </p>
    </Section>
  );
}
