// Models: what this machine can run, in which order, and where more come from.
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { langNameEn } from "../lib/lang";
import {
  NEED_LABEL,
  afterRemoval,
  cutText,
  damagedText,
  downloadState,
  fitWords,
  keptText,
  leadText,
  licenceName,
  licenceNeed,
  memoryText,
  modelName,
  modelSize,
  neededModels,
  needsLicence,
  onAirSpeech,
  optionalOffer,
  progressText,
  roomForAll,
  roomText,
  sentence,
} from "../lib/models";
import { sizeText } from "../lib/words";
import { S } from "../lib/live";
import {
  RECHECK_LABEL,
  RECHECK_NONE,
  RECHECK_OFF,
  RECHECK_UNNEEDED,
  isWhisper,
  recheckCounts,
  recheckGives,
  recheckOf,
  recheckOffer,
} from "../lib/recheck";
import { useTopics } from "../lib/store";
import { H } from "./home";
import { Icon } from "../components/Icon";
import { budgetWords, memoryWords } from "./memory";
import {
  ActButton,
  Advanced,
  Button,
  Check,
  Fold,
  Input,
  Section,
  Select,
  Switch,
  Table,
  Tag,
  type Tone,
  act,
  cx,
  toast,
} from "../components/ui";
import type { SetModelChain } from "../lib/api-types";
import { type Any, ApiError, type V1Ask, v1 } from "../lib/http";
import { modelSearchLong } from "../lib/limits";
import { usePoll } from "../lib/poll";
import { refreshPage } from "./api";
import { WhereModels } from "./WhereModels";
import { AskedAgain } from "./AskedAgain";

const CAPS: [string, string, string][] = [
  [
    "asr",
    "Speech recognition",
    "Each station uses the first installed model in this order that speaks its language and fits. A station can also name its own: on its card, ⋯ beside its name, then Edit.",
  ],
  ["translate", "Translation", "The first installed model in this order is used."],
  [
    "vad",
    "Speech detection (voice activity)",
    "Finds where someone speaks, so only speech is transcribed. The first installed model in this order is used.",
  ],
  [
    "gate",
    "Music filter (music gate)",
    "Drops songs before they are transcribed. The first installed model in this order is used.",
  ],
  ["langid", "Language identification", "The first installed model in this order is used."],
];
const TIER: Record<string, [string, Tone, string]> = {
  default: [
    "permissive",
    "good",
    "a permissive licence (conditions such as attribution may apply)",
  ],
  "opt-in": ["extra terms", "warn", "extra terms: read and accept them before downloading"],
  restricted: [
    "non-commercial",
    "warn",
    "non-commercial only: accept with a non-commercial acknowledgement",
  ],
  byo: ["your own", "muted", "your own model: you're responsible for its licence"],
};

const downloadsRun = (m: Any) =>
  !!m &&
  Object.values(m.downloads || {}).some(
    (d: Any) => d.state === "running" || d.state === "stopping",
  );

/** `after` goes under the first section (what this machine can run, and what to download). */
export function Models({ before, after }: { before?: React.ReactNode; after?: React.ReactNode }) {
  // asked for again and again while a download runs
  const {
    data: m,
    error,
    reload,
  } = usePoll(
    async (): Promise<Any> => v1("GET", "/api/v1/models"),
    (v) => (downloadsRun(v) ? 2500 : null),
  );
  // the languages said at the first start to be spoken on the radio: offered before any station
  const { data: langs } = usePoll(
    async (): Promise<Any> => v1("GET", "/api/v1/setup/languages").catch(() => null),
    null,
  );
  // The home's languages, chosen above, decide whether a translator is recommended.
  useTopics("home");
  const home = H.home ? `${H.home.state} ${H.home.translate_to.join(" ")}` : "";
  const seenHome = useRef(home);
  useEffect(() => {
    if (seenHome.current && home !== seenHome.current) reload();
    seenHome.current = home;
  }, [home]);
  // When a download finishes, the reading view loads the stations again: they have text now.
  const was = useRef<Record<string, string>>({});
  useEffect(() => {
    const now: Record<string, string> = Object.fromEntries(
      Object.values(m?.downloads || {}).map((d: Any) => [d.model, d.state]),
    );
    if (Object.entries(now).some(([id, st]) => st === "done" && was.current[id] === "running"))
      refreshPage();
    was.current = now;
  }, [m]);
  if (!m)
    return <p className="m-loading">{error ? `Couldn't load the models: ${error}` : "Loading…"}</p>;
  const mc = m.machine;
  return (
    <>
      {before}
      <Section
        id="mod-mac"
        title="This machine"
        description={`${budgetWords(mc)} “Fits, but tight” means a model fits but leaves little room for the others.`}
      >
        <p className="m-spec num">
          {mc.chip} · {memoryWords(mc)} · {mc.gpu_cores ?? "?"}-core GPU ·{" "}
          {mc.performance_cores ?? "?"}+{mc.efficiency_cores ?? "?"} CPU cores
          {mc.bandwidth_gbs ? ` · ${mc.bandwidth_gbs} GB/s` : ""}
        </p>
        <Recommended
          m={m}
          reload={reload}
          onAir={(langs?.on_air?.languages as string[] | undefined) || []}
        />
      </Section>
      <WhereModels
        builtIn={
          m.llm
            ? modelName(
                m.models.find((e: Any) => e.id === m.llm),
                m.llm,
              )
            : null
        }
      />
      {after}
      <Downloads d={m.downloads || {}} models={m.models} reload={reload} />
      {CAPS.filter(([c]) => m.models.some((e: Any) => e.capability === c)).map(
        ([cap, label, desc]) => (
          <ModelSection key={cap} cap={cap} label={label} desc={desc} m={m} reload={reload} />
        ),
      )}
      <Advanced id="models-more" label="Find more models">
        <Catalogue reload={reload} />
      </Advanced>
    </>
  );
}

/** What the stations need, one row per job, each with its models in order and whether one of
 * them is installed; the missing first choices download with one click. */
function Recommended({
  m,
  reload,
  onAir,
}: {
  m: Any;
  reload: () => Promise<void>;
  onAir: string[];
}) {
  const byId = new Map<string, Any>(m.models.map((e: Any) => [e.id, e]));
  const job = (id: string) => (m.downloads || {})[id];
  const rows: [string, string, string[]][] = []; // key, label, model ids in order
  if (m.chains.vad?.length) rows.push(["vad", NEED_LABEL.vad, m.chains.vad]);
  if (m.chains.gate?.length) rows.push(["gate", NEED_LABEL.gate, m.chains.gate]);
  const byChain = new Map<string, string[]>();
  const none: string[] = [];
  for (const [lang, list] of Object.entries(m.recommended) as [string, Any[]][]) {
    if (lang === "translation") continue;
    if (!list.length) {
      none.push(lang);
      continue;
    }
    const key = list.map((r) => r.id).join(" ");
    byChain.set(key, [...(byChain.get(key) || []), lang]);
  }
  for (const [ids, langs] of byChain)
    rows.push([ids, `Speech in ${[...new Set(langs.map(langNameEn))].join(", ")}`, ids.split(" ")]);
  // the first start's languages no station speaks yet: their model, so a skipped or failed
  // download there is never a dead end here
  const air = onAirSpeech(m, onAir);
  for (const a of air)
    if (a.entry) rows.push([`air:${a.lang}`, `Speech in ${langNameEn(a.lang)}`, [a.entry.id]]);
  const unspoken = air.filter((a) => !a.entry).map((a) => a.lang);
  // A translator only once a language was chosen to translate into; else offered below.
  const tr: Any[] | undefined = m.recommended.translation;
  if (tr) rows.push(["translation", NEED_LABEL.translation, tr.map((r) => r.id)]);
  const extra = optionalOffer(m);
  const airNeeds = air.flatMap((a) =>
    a.entry && !a.entry.installed ? [{ what: [a.lang], entry: a.entry }] : [],
  );
  const needs = [...neededModels(m), ...airNeeds]
    .filter((n, i, all) => all.findIndex((x) => x.entry.id === n.entry.id) === i)
    .filter((n) => !["running", "stopping"].includes(job(n.entry.id)?.state));
  const ready = needs.filter((n) => !needsLicence(n.entry));
  const left = ready.reduce(
    (sum, n) => sum + (n.entry.left_bytes ?? (n.entry.size_gb || 0) * 1e9),
    0,
  );
  const [fits, room] = roomForAll(ready.map((n) => n.entry));
  const chain = (ids: string[]) =>
    ids.map((id, i) => (
      <span key={id}>
        {i > 0 && <span className="m-then">then</span>}
        {modelName(byId.get(id), id)}
      </span>
    ));
  const state = (ids: string[]) => {
    const have = ids.find((id) => byId.get(id)?.installed);
    if (have)
      return (
        <Tag tone="good">
          {have === ids[0] ? "installed" : `${modelName(byId.get(have))} installed`}
        </Tag>
      );
    const running = ids.map(job).find((j) => j?.state === "running");
    if (running)
      return (
        <span className="num-cell">
          downloading{running.percent != null ? ` ${Math.round(running.percent)}%` : "…"}
        </span>
      );
    const first = byId.get(ids[0]);
    if (!first) return <span className="is-trouble">nothing fits this machine</span>;
    if (needsLicence(first)) return <span className="m-muted">accept its licence below first</span>;
    const kept = keptText(first);
    if (kept) return <span className="m-muted">{kept}</span>;
    return (
      <span className="m-muted">not downloaded{first.size_gb ? ` · ${modelSize(first)}` : ""}</span>
    );
  };
  return (
    <div className="m-rec" id="mod-rec">
      <h4>
        {air.length
          ? "Recommended for your stations and languages"
          : "Recommended for your stations"}
      </h4>
      {onAir.filter((l) => l && l !== "auto").length > 0 && (
        <p className="m-hint">
          Languages on the radio, said at the first start:{" "}
          {[...new Set(onAir.filter((l) => l && l !== "auto"))].map(langNameEn).join(", ")}. Each
          gets its speech model here before any station speaks it.{" "}
          <a className="rd-link" href="#/start">
            Change them
          </a>
        </p>
      )}
      <Table
        caption="Recommended models"
        cols={[{ label: "For" }, { label: "Models, in order" }, { label: "State" }]}
      >
        {rows.map(([key, label, ids]) => (
          <tr key={key}>
            <td>{label}</td>
            <td className="m-chain">
              {ids.length ? chain(ids) : <span className="m-muted">–</span>}
            </td>
            <td>{state(ids)}</td>
          </tr>
        ))}
      </Table>
      {none.length > 0 && (
        <p className="m-trouble">
          Nothing installed speaks {none.map(langNameEn).join(", ")}: Find more models, below, looks
          for one online.
        </p>
      )}
      {unspoken.length > 0 && (
        <p className="m-trouble">
          No model here speaks {unspoken.map(langNameEn).join(", ")}: Find more models, below, looks
          for one online.
        </p>
      )}
      {!byChain.size && !none.length && !air.length && (
        <p className="m-hint">
          No speech model yet: one is offered here for each language your stations speak. Add a
          station first, from <a href="#/internet">the internet</a> or{" "}
          <a href="#/radio">the radio</a>, and its model downloads with the rest.
        </p>
      )}
      {ready.length > 0 && (
        <div className="m-actions">
          <ActButton
            variant="primary"
            icon="download"
            done="Downloads started"
            disabled={!fits}
            run={async () => {
              for (const n of ready)
                await v1("POST", "/api/v1/models/{id}/fetch", { params: { id: n.entry.id } });
              await reload();
            }}
          >
            Download what's missing{left >= 1e8 ? ` · ${sizeText(left)}` : ""}
          </ActButton>
          {fits && room && <span className="m-muted">{room}</span>}
        </div>
      )}
      {!fits && <p className="m-trouble">{room}</p>}
      {extra && (
        <OfferRow
          id="mod-optional"
          entry={extra.entry}
          job={job(extra.entry.id)}
          reload={reload}
          uses={`Optional. ${extra.uses}: `}
        />
      )}
      <p className="m-hint">
        Each job uses the first model in its order that is installed and fits this machine. Speech
        detection is needed for any text at all; the music filter keeps songs out of the
        transcripts.
      </p>
    </div>
  );
}

/** One model offered on a line of its own: Download (or why not yet, or how far it has come),
 * then what it is for, its name and its size; under it, when it won't fit, how much room it
 * needs. `uses` leads the words after the button. */
function OfferRow({
  id,
  entry,
  job,
  reload,
  uses = "",
}: {
  id: string;
  entry: Any;
  job?: Any;
  reload: () => Promise<void>;
  uses?: string;
}) {
  const busy = ["running", "stopping"].includes(job?.state);
  const [fits, room] = roomText(entry.left_bytes, entry.free_bytes);
  return (
    <>
      <div className="m-actions">
        {busy ? (
          <span className="num-cell">
            downloading{job.percent != null ? ` ${Math.round(job.percent)}%` : "…"}
          </span>
        ) : needsLicence(entry) ? (
          <span className="m-muted">accept its licence below first</span>
        ) : (
          <ActButton
            variant="secondary"
            icon="download"
            done="Download started"
            disabled={!fits}
            aria-describedby={id}
            run={async () => {
              await v1("POST", "/api/v1/models/{id}/fetch", { params: { id: entry.id } });
              await reload();
            }}
          >
            Download
          </ActButton>
        )}
        <span id={id} className="m-muted">
          {uses}
          {modelName(entry)}
          {entry.size_gb ? `, ${modelSize(entry)}` : ""}.
        </span>
      </div>
      {!busy && !fits && <p className="m-trouble">{room}</p>}
    </>
  );
}

/** The second listen (lib/recheck.ts), at the head of Speech recognition: one switch, what it
 * gives and costs, and how it went while on; with no second model installed, that is said, and
 * the model to download is offered as other optional ones are. */
function Recheck({ m, reload }: { m: Any; reload: () => Promise<void> }) {
  useTopics("state");
  const [v, setV] = useState(() => recheckOf(m.recheck));
  useEffect(() => setV(recheckOf(m.recheck)), [m.recheck]);
  // Its counts move while it works: asked for now and then while it can.
  const counts = usePoll(() => v1("GET", "/api/v1/recheck"), 15000, { on: !!v?.on && !!v?.model });
  useEffect(() => {
    if (counts.data) setV(recheckOf(counts.data));
  }, [counts.data]);
  if (!v) return null;
  const byId = new Map<string, Any>(m.models.map((e: Any) => [e.id, e]));
  const doing = v.model ? byId.get(v.model) : undefined;
  const langs = [
    ...new Set(
      S.stations
        .filter((s) => s.transcribe && s.kind !== "remote" && s.language !== "auto")
        .map((s) => s.language),
    ),
  ];
  const offer = v.model ? null : recheckOffer(m, langs);
  const installed = m.models.some((e: Any) => isWhisper(e) && e.installed);
  const switchTo = (on: boolean) =>
    act(
      async () => setV(recheckOf(await v1("POST", "/api/v1/recheck", { body: { on } }))),
      on ? "Second listen on" : "Second listen off",
    );
  return (
    <div className="m-recheck">
      <div className="m-row">
        <Switch label={RECHECK_LABEL} checked={v.on} onChange={(on) => void switchTo(on)} />
      </div>
      <p className="m-hint">{recheckGives((doing ?? offer)?.fit?.need_gb)}</p>
      {!v.model ? (
        <>
          <p className="m-item-sub">{installed ? RECHECK_UNNEEDED : RECHECK_NONE}</p>
          {offer && (
            <OfferRow
              id="mod-recheck-get"
              entry={offer}
              job={(m.downloads || {})[offer.id]}
              reload={reload}
            />
          )}
        </>
      ) : v.on ? (
        <p className="m-item-sub">{recheckCounts(v, modelName(doing, v.model))}</p>
      ) : (
        <p className="m-item-sub">{RECHECK_OFF}</p>
      )}
    </div>
  );
}

/** One row per download; on a phone each is one block, its state and progress under the model's
 * name (manage.css, .m-dl-table). */
export function Downloads({
  d,
  models,
  reload,
}: {
  d: Record<string, Any>;
  models: Any[];
  reload: () => Promise<void>;
}) {
  const rows = Object.values(d);
  if (!rows.length) return null;
  const byId = new Map<string, Any>(models.map((e) => [e.id, e]));
  return (
    <Section id="mod-dl" title="Downloads">
      {/* The button sits under the state, so a narrow screen keeps it in view. */}
      <div className="m-dl-table">
        <Table
          caption="Downloads"
          cols={[{ label: "Model" }, { label: "State" }, { label: "Progress" }]}
        >
          {rows.map((j) => {
            const [word, detail] = downloadState(j);
            const busy = j.state === "running" || j.state === "stopping";
            const again =
              (j.state === "stopped" || j.state === "failed") && !byId.get(j.model)?.installed;
            const name = modelName(byId.get(j.model), j.model);
            return (
              <tr key={j.model}>
                <td className="m-dl-name">{name}</td>
                <td className="m-dl-state">
                  <span className={cx(j.state === "failed" && "is-trouble")}>{word}</span>
                  {detail && (
                    <div className={cx("m-hint", j.state === "failed" && "is-trouble")}>
                      {detail}
                    </div>
                  )}
                  {j.state === "running" && (
                    <div className="m-dl-act">
                      <ActButton
                        size="sm"
                        icon="stop"
                        run={async () => {
                          await v1("POST", "/api/v1/models/{id}/stop", { params: { id: j.model } });
                          await reload();
                        }}
                      >
                        Stop
                      </ActButton>
                    </div>
                  )}
                  {again && (
                    <div className="m-dl-act">
                      <ActButton
                        size="sm"
                        icon="download"
                        done="Download started"
                        run={async () => {
                          await v1("POST", "/api/v1/models/{id}/fetch", {
                            params: { id: j.model },
                          });
                          await reload();
                        }}
                      >
                        {againText(byId.get(j.model))}
                      </ActButton>
                    </div>
                  )}
                </td>
                <td className="m-dl-progress">{busy && <DownloadProgress j={j} name={name} />}</td>
              </tr>
            );
          })}
        </Table>
      </div>
    </Section>
  );
}

/** The button that downloads a model again: Continue with what is left when an earlier
 * download kept part of it, else Start again. */
function againText(e: Any): string {
  if (!e || !keptText(e)) return "Start again";
  return `Continue${e.left_bytes ? ` · ${sizeText(e.left_bytes)}` : ""}`;
}

/** A running download's bar, how much has arrived, and its speed with the time left. */
function DownloadProgress({ j, name }: { j: Any; name: string }) {
  const [amount, pace] = progressText(j);
  return (
    <>
      <progress max={100} value={j.percent ?? 0} aria-label={`${name} downloaded`} />
      <div>{amount}</div>
      <div className="m-muted">{pace}</div>
    </>
  );
}

function ModelSection({
  cap,
  label,
  desc,
  m,
  reload,
}: {
  cap: string;
  label: string;
  desc: string;
  m: Any;
  reload: () => Promise<void>;
}) {
  const chain: string[] = m.chains[cap] || [];
  const entries: Any[] = m.models
    .filter((e: Any) => e.capability === cap)
    .sort((a: Any, b: Any) => (a.chain_position ?? 999) - (b.chain_position ?? 999));
  const setChain = async (ids: string[], done: string) => {
    await act(
      () =>
        v1("POST", "/api/v1/models/chain", {
          body: { capability: cap as V1Ask<SetModelChain>["body"]["capability"], ids },
        }),
      done,
    );
    await reload();
  };
  const move = (id: string, delta: number) => {
    const ids = [...chain];
    const i = ids.indexOf(id),
      j = i + delta;
    if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    return setChain(ids, "Order saved; stations switch model at their next line");
  };
  return (
    <Section id={`mod-${cap}`} title={label} description={desc}>
      {cap === "asr" && <Recheck m={m} reload={reload} />}
      <ol className="m-list">
        {entries.map((e) => (
          <ModelRow
            key={e.id}
            e={e}
            job={(m.downloads || {})[e.id]}
            chain={chain}
            move={move}
            setChain={setChain}
            reload={reload}
          />
        ))}
      </ol>
    </Section>
  );
}

/** A model's row: its name, whether it is here and fits, and its actions; under them what it
 * does for the person and its size, what its licence asks before a download, and anything wrong;
 * the measurements, the licence and its tier, the credits and the source under Details. */
export function ModelRow({
  e,
  job,
  chain,
  move,
  setChain,
  reload,
}: {
  e: Any;
  job?: Any;
  chain: string[];
  move: (id: string, d: number) => Promise<void> | undefined;
  setChain: (ids: string[], done: string) => Promise<void>;
  reload: () => Promise<void>;
}) {
  const [accepting, setAccepting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [nc, setNc] = useState(false);
  const pos = chain.indexOf(e.id);
  const name = modelName(e);
  const [, , tierText] = TIER[e.tier] || [e.tier, "neutral", e.tier];
  const [fitWord, fitTone] = fitWords(e.fit.level);
  const any = e.languages.includes("*");
  const langs = any
    ? "Any language"
    : e.languages.length > 8
      ? `${e.languages.length} languages`
      : e.languages.map(langNameEn).join(", ");
  const needsAccept = (e.tier === "opt-in" || e.tier === "restricted") && !e.accepted;
  const need = licenceNeed(e);
  const downloading = !e.installed && (job?.state === "running" || job?.state === "stopping");
  const [fits, room] =
    e.installed || downloading ? [true, null] : roomText(e.left_bytes, e.free_bytes);
  // Not whole on disk any more: said in the server's words, and fetched again rather than continued.
  const damaged = downloading ? null : damagedText(e);
  const kept = downloading || damaged ? null : keptText(e); // a download that stopped, or ended with Wavescribe
  const cut = downloading || damaged ? null : cutText(e);
  const link = (href: string, text: ReactNode) => (
    <a href={href} target="_blank" rel="noopener">
      {text}
    </a>
  );
  const facts: [string, ReactNode][] = [
    ["Tested", e.tested || "Not tested with Wavescribe yet"],
    ["Memory", memoryText(e.fit)],
    ...(e.speed ? [["Speed", e.speed] as [string, ReactNode]] : []),
    ...(room && fits ? [["Disk", room] as [string, ReactNode]] : []),
    ["Languages", any ? "Any language" : e.languages.map(langNameEn).join(", ")],
    [
      "Licence",
      <>
        {e.license_url ? link(e.license_url, licenceName(e.license)) : licenceName(e.license)}:{" "}
        {tierText}
      </>,
    ],
    ...(e.attribution ? [["Credits", e.attribution] as [string, ReactNode]] : []),
    ...(e.notes ? [["Notes", e.notes] as [string, ReactNode]] : []),
    ...(e.upstream
      ? [
          [
            "Source",
            /^https?:\/\//.test(e.upstream)
              ? link(e.upstream, e.upstream.replace(/^https?:\/\//, ""))
              : e.upstream,
          ] as [string, ReactNode],
        ]
      : []),
    ["Runs with", e.backend],
    ["Model id", <code>{e.id}</code>],
  ];
  return (
    <li className={cx("m-item", "m-model", pos < 0 && "is-off")}>
      {/* On a phone the two halves of the head come apart: what it is first, then the lead
          line, then what you can do (manage.css, .m-model). */}
      <div className="m-item-head">
        <span className="m-model-what">
          <span
            className={cx("m-pos", pos < 0 && "is-out")}
            aria-label={pos >= 0 ? `Number ${pos + 1} in the order` : "Not in the order"}
          >
            {pos >= 0 ? pos + 1 : "–"}
          </span>
          <strong className={cx(!e.name && "mono")}>{name}</strong>
          {e.loaded ? (
            <Tag tone="good">loaded</Tag>
          ) : damaged ? (
            <Tag tone="warn">not whole</Tag>
          ) : e.in_use.length ? (
            <Tag tone="accent">planned: {e.in_use.join(", ")}</Tag>
          ) : e.installed ? (
            <Tag tone="muted">installed</Tag>
          ) : downloading ? (
            <Tag tone="accent">
              downloading{job.percent != null ? ` ${Math.round(job.percent)}%` : "…"}
            </Tag>
          ) : kept ? (
            <Tag tone="muted">part downloaded</Tag>
          ) : (
            <Tag tone="muted">not downloaded</Tag>
          )}
          <Tag tone={fitTone}>{fitWord}</Tag>
          {e.origin === "catalog" && <Tag>found online</Tag>}
        </span>
        <span className="m-spacer" />
        <span className="m-model-do">
          {!e.installed &&
            !downloading &&
            e.origin !== "local" &&
            (needsAccept ? (
              <Button size="sm" aria-expanded={accepting} onClick={() => setAccepting(!accepting)}>
                Accept the licence…
              </Button>
            ) : (
              <ActButton
                size="sm"
                variant="primary"
                icon="download"
                done="Download started"
                disabled={!fits}
                run={async () => {
                  await v1("POST", "/api/v1/models/{id}/fetch", { params: { id: e.id } });
                  await reload();
                }}
              >
                {damaged
                  ? "Download again"
                  : kept
                    ? againText(e)
                    : `Download${e.size_gb ? ` · ${modelSize(e)}` : ""}`}
              </ActButton>
            ))}
          {(e.installed || kept || damaged) && e.removable && (
            <Button
              size="sm"
              variant="ghost"
              icon="trash"
              aria-expanded={removing}
              onClick={() => setRemoving(!removing)}
            >
              Remove…
            </Button>
          )}
          {pos >= 0 ? (
            <span className="m-order">
              <Button
                size="sm"
                variant="ghost"
                icon="up"
                aria-label={`Move ${name} earlier`}
                title="Earlier in the order"
                disabled={pos === 0}
                onClick={() => move(e.id, -1)}
              />
              <Button
                size="sm"
                variant="ghost"
                icon="down"
                aria-label={`Move ${name} later`}
                title="Later in the order"
                disabled={pos === chain.length - 1}
                onClick={() => move(e.id, 1)}
              />
              {chain.length > 1 && (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="minus"
                  aria-label={`Leave ${name} out of the order`}
                  title="Leave out of the order"
                  onClick={() =>
                    setChain(
                      chain.filter((x) => x !== e.id),
                      `${name} left out of the order`,
                    )
                  }
                />
              )}
            </span>
          ) : (
            (e.installed || e.origin === "catalog") && (
              <Button
                size="sm"
                icon="plus"
                onClick={() => setChain([...chain, e.id], `${name} added at the end of the order`)}
              >
                Add to the order
              </Button>
            )
          )}
        </span>
      </div>
      <p className="m-lead">{leadText(e, langs)}</p>
      {need && (
        <p className="m-licence-need">
          {need[0]} (
          {e.license_url ? link(e.license_url, licenceName(e.license)) : licenceName(e.license)})
          {need[1]}
        </p>
      )}
      {damaged && <p className="m-trouble">{damaged}</p>}
      {kept && (
        <p className="m-item-sub">
          {kept}: Continue goes on from there, and Remove frees the space.
        </p>
      )}
      {cut && <p className="m-item-sub">{cut}</p>}
      {room && !fits && <p className="m-trouble">{room}</p>}
      {e.unsafe_targets.length > 0 && (
        <p className="m-trouble">Unsafe: in our tests it invented facts in translation.</p>
      )}
      {e.error && <p className="m-trouble">Failed to load: {e.error}</p>}
      <Fold id={`model.${e.id}`} summary="Details" className="m-details">
        <dl className="m-facts">
          {facts.map(([label, value]) => (
            <Fragment key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </Fragment>
          ))}
        </dl>
      </Fold>
      {accepting && (
        <div className="m-edit">
          <p className="m-line">
            {name} is under {e.license}.{" "}
            <a href={e.license_url} target="_blank" rel="noopener">
              Read the licence <Icon name="external" size={12} />
            </a>{" "}
            before accepting.
          </p>
          <AskedAgain what="licences" before="If you accepted it before" />
          {e.tier === "restricted" && (
            <Check checked={nc} onChange={setNc}>
              I will use it for non-commercial purposes only
            </Check>
          )}
          <div className="m-actions">
            <ActButton
              variant="primary"
              done="Accepted"
              disabled={e.tier === "restricted" && !nc}
              run={async () => {
                await v1("POST", "/api/v1/models/{id}/accept", {
                  params: { id: e.id },
                  body: { license: e.license, non_commercial: nc },
                });
                setAccepting(false);
                await reload();
              }}
            >
              I accept {e.license}
            </ActButton>
            <Button variant="ghost" onClick={() => setAccepting(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {removing && <RemoveWell e={e} close={() => setRemoving(false)} reload={reload} />}
    </li>
  );
}

/** Removing a downloaded model, asked in place: what it frees, or why it can't go now (a running
 * station or the translator uses it, or it is being downloaded). */
function RemoveWell({
  e,
  close,
  reload,
}: {
  e: Any;
  close: () => void;
  reload: () => Promise<void>;
}) {
  const { data: r, error } = usePoll(
    async (): Promise<Any> => v1("GET", "/api/v1/models/{id}/remove", { params: { id: e.id } }),
    null,
    { key: e.id },
  );
  const [refused, setRefused] = useState<string | null>(null);
  const why = refused || r?.refusal;
  if (!r)
    return (
      <div className="m-edit">
        <p className="m-line">
          {error ? `Couldn't check what it frees: ${error}` : "Checking what it frees…"}
        </p>
      </div>
    );
  if (why || !r.on_disk) {
    return (
      <div className="m-edit">
        <p className="m-trouble" role="status">
          {why ? sentence(why) : `Nothing of ${modelName(e)} is on this disk.`}
        </p>
        <div className="m-actions">
          <Button variant="ghost" onClick={close}>
            Close
          </Button>
        </div>
      </div>
    );
  }
  const after = e.in_use.length ? afterRemoval(e.capability) : null;
  const remove = async () => {
    try {
      const done: Any = await v1("POST", "/api/v1/models/{id}/remove", { params: { id: e.id } });
      toast(`${modelName(e)} removed: ${sizeText(done.freed)} freed`);
      close();
      await reload();
      refreshPage();
    } catch (err) {
      if (err instanceof ApiError && err.code)
        setRefused(err.message); // in use since it was asked
      else throw err;
    }
  };
  return (
    <div className="m-edit">
      <p className="m-line">
        Removing {modelName(e)} frees {sizeText(r.size)} on this disk. You can download it again
        later.
      </p>
      {r.shared >= 1e6 && (
        <p className="m-hint">
          Another {sizeText(r.shared)} stays: another model in the Hugging Face cache uses the same
          files.
        </p>
      )}
      {after && <p className="m-hint">{after}</p>}
      <div className="m-actions">
        <ActButton variant="danger" icon="trash" run={remove}>
          Remove · {sizeText(r.size)}
        </ActButton>
        <Button variant="ghost" onClick={close}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function Catalogue({ reload }: { reload: () => Promise<void> }) {
  const [q, setQ] = useState("");
  const [cap, setCap] = useState("asr");
  const [rows, setRows] = useState<Any[] | null>(null);
  const search = async () => {
    // a paste longer than the hub search takes is said so, not cut short or sent
    const long = modelSearchLong(q);
    if (long) throw new Error(long);
    const capability = cap === "translate" ? "translate" : "asr";
    const r = await v1("GET", "/api/v1/catalog/models", { query: { q, capability } });
    setRows(r.results as Any[]);
  };
  return (
    <Section
      id="mod-cat"
      title="Search online"
      description="Searches MLX models on Hugging Face: the only network use on this page, and only when you search. Licences are sorted into the same tiers as above. Models with no licence, or one that excludes the EU, are never offered. Added models are pinned to the version found and marked untested."
    >
      <div className="m-row">
        <Input
          type="search"
          value={q}
          placeholder="e.g. whisper, parakeet, qwen"
          aria-label="Search models"
          className="m-grow"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") act(search);
          }}
        />
        <Select
          value={cap}
          aria-label="Capability"
          onChange={(e) => setCap(e.target.value)}
          options={[
            ["asr", "Speech recognition"],
            ["translate", "Translation"],
          ]}
        />
        <ActButton variant="primary" icon="search" run={search}>
          Search online
        </ActButton>
      </div>
      {rows && (
        <Table
          caption="Found online"
          empty="Nothing found."
          cols={[
            { label: "Model" },
            { label: "Licence" },
            { label: "Size and fit" },
            { label: "Downloads", num: true },
            { label: "", width: "1%" },
          ]}
        >
          {rows.map((x) => {
            const [fitWord, fitTone] = fitWords(x.fit.level);
            const [tierWord, tierTone] = TIER[x.tier] || [x.tier, "neutral"];
            return (
              <tr key={x.repo}>
                <td>
                  <a
                    href={`https://huggingface.co/${x.repo}`}
                    target="_blank"
                    rel="noopener"
                    className="mono"
                  >
                    {x.repo}
                  </a>
                  {x.upstream && <div className="m-hint">conversion of {x.upstream}</div>}
                  {(x.caveats || []).map((c: string) => (
                    <div key={c} className="m-hint is-trouble">
                      {c}
                    </div>
                  ))}
                </td>
                <td>
                  <Tag tone={tierTone}>{tierWord}</Tag>{" "}
                  <span className="m-muted">{x.license || "none"}</span>
                </td>
                <td>
                  {x.weights_gb ? `${x.weights_gb.toFixed(1)} GB ` : "? "}
                  <Tag tone={fitTone}>{fitWord}</Tag>
                </td>
                <td className="num">
                  {x.downloads.toLocaleString()} · {x.likes} likes
                </td>
                <td>
                  {x.offered ? (
                    <ActButton
                      size="sm"
                      run={async () => {
                        const added: Any = await v1("POST", "/api/v1/catalog/models", {
                          body: { model: x, capability: cap === "translate" ? "translate" : "asr" },
                        });
                        toast(`${added.id} added (${added.tier}); download it from its section`);
                        await reload();
                      }}
                    >
                      Add
                    </ActButton>
                  ) : (
                    <span className="m-muted">{x.reason || "not offered"}</span>
                  )}
                </td>
              </tr>
            );
          })}
        </Table>
      )}
    </Section>
  );
}
