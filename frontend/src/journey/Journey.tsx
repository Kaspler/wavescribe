// The first run as a short journey of five pages: what for, where you are and the languages, what
// to download, the receivers (My setup itself), and ready. Each page leads with the one thing most
// people need; detail is one step deeper. Every choice is the server's (setup.py's routes): each
// page saves as it goes, Continue marks its steps done, Skip this step marks them skipped, and
// Skip setup leaves with today's defaults. Nothing is chosen for the person.
import { lazy, Suspense, useCallback, useEffect, useId, useRef, useState } from "react";
import { Icon } from "../components/Icon";
import { ActButton, Button, Check, LangChips, ListPick, toast } from "../components/ui";
import { go } from "../lib/router";
import { offerLanguages } from "../lib/offer";
import { langNameEn } from "../lib/lang";
import type { SetSetupJob, SetSetupStep } from "../lib/api-types";
import { type Any, v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { VIDEOS, fetching, keepVideos, loadVideos, mbWords, toGet } from "../lib/guideVideos";
import { GB, MB } from "../lib/words";
import { progressText } from "../lib/models";
import { useTopics } from "../lib/store";
import { useDocumentTitle } from "../lib/title";
import { AskedAgain } from "../manage/AskedAgain";
import { ConfirmTick } from "../manage/Confirm";
import { type Ask, type Confirmations, askFor, takingBack } from "../manage/confirmWords";
import { HomeChoiceEdit, saveHome, useHome } from "../manage/home";
import { choiceOf } from "../lib/homeLanguage";
import { leaveJourney } from "./state";
import { readTerms, termsWait } from "../terms/state";
import { W as TW } from "../terms/words";
import { waitsForTerms } from "../lib/waitsForTerms";
import {
  ART,
  asksOf,
  type Goal,
  type Job,
  type Journey as JourneyView,
  type OrderItem,
  type Page,
  type Queue,
  KINDS_ASK,
  KINDS_WHY,
  type ModelCard,
  addPicks,
  cardWays,
  countryOptions,
  doesWords,
  modelCards,
  withoutWords,
  countrySuggestions,
  downloadsNext,
  firstDoor,
  gbWords,
  listening,
  pageState,
  pagesFor,
  picksTotal,
  pillWords,
  progress,
  BACK_PAGE,
  readyHead,
  readyRows,
  type GoalVerdict,
  type ReadyRow,
  startAt,
  stepsOf,
  sumLine,
} from "./words";
import "./journey.css";

const Receivers = lazy(() =>
  import("../radio/setup/OneByOne").then((m) => ({ default: m.ReceiversOneByOne })),
);
const PICS = import.meta.glob("./art/*.svg", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;
/** A picture from journey/art, coloured by the page (its strokes are currentColor). */
const Art = ({ name, className = "jy-art" }: { name?: string; className?: string }) =>
  name && PICS[`./art/${name}.svg`] ? (
    <span
      className={className}
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: PICS[`./art/${name}.svg`] }}
    />
  ) : null;

type Ready = Any;

export default function Journey() {
  const [j, setJ] = useState<JourneyView | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [ready, setReady] = useState<Ready | null>(null);
  const [queue, setQueue] = useState<Queue | null>(null);
  // The screens' videos: ticked by default when a version lists any (the project's own small help),
  // optional, and their own download beside the models'.
  const [videosOn, setVideosOn] = useState(true);
  useTopics("videos", "terms");
  useEffect(() => {
    loadVideos(readVideos);
  }, []);
  usePoll(() => loadVideos(readVideos, true), 2000, { on: fetching(VIDEOS.list) });
  // The models chosen on Downloads, kept here so the foot's button reads the same choice.
  const [picks, setPicks] = useState<Record<string, string[]> | null>(null);
  const sizes = useRef<Record<string, number | null>>({});
  const main = useRef<HTMLElement>(null);
  const load = useCallback(async () => {
    const v = (await v1("GET", "/api/v1/setup")) as unknown as JourneyView;
    setJ(v);
    setAt((a) => (a == null ? startAt(v) : a));
    return v;
  }, []);
  const loadReady = useCallback(async () => {
    const [r, q] = await Promise.all([
      v1("GET", "/api/v1/setup/ready") as Promise<unknown> as Promise<Ready>,
      (v1("GET", "/api/v1/setup/downloads") as Promise<unknown> as Promise<Queue>).catch(
        () => null,
      ),
    ]);
    setReady(r);
    setQueue(q);
    setPicks((p) => addPicks(p, (r.jobs || []) as Job[]));
    for (const job of r.jobs || [])
      for (const m of job.models || []) sizes.current[m.id] = m.size_gb;
  }, []);
  useEffect(() => {
    load();
    loadReady();
  }, [load, loadReady]);
  useDocumentTitle("Welcome");
  // While the downloads run, how far they are, every few seconds.
  const running = queue?.state === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => {
      if (!document.hidden) loadReady().catch(() => {});
    }, 3000);
    return () => clearInterval(t);
  }, [running, loadReady]);
  if (!j || at == null)
    return (
      <div className="jy">
        <p className="jy-loading">Loading…</p>
      </div>
    );
  const pages = pagesFor(j);
  const i = Math.min(at, pages.length - 1);
  const page = pages[i];
  const last = i === pages.length - 1;
  const p = progress(queue, sizes.current, (ready?.order || []) as OrderItem[]);
  const mark = async (state: "done" | "skipped") => {
    for (const id of stepsOf(j, page))
      await v1("POST", "/api/v1/setup/steps/{id}", {
        params: { id: id as SetSetupStep["params"]["id"] }, // the server's own step ids
        body: { state },
      });
  };
  const show = (n: number) => {
    setAt(n);
    main.current?.scrollTo({ top: 0 });
    main.current?.focus({ preventScroll: true });
  };
  const leave = async (hash: string) => {
    const v = await (v1("GET", "/api/v1/setup") as Promise<unknown> as Promise<JourneyView>).catch(
      () => null,
    );
    leaveJourney(v);
    go(hash);
  };
  const next = async () => {
    await mark("done");
    const v = await load();
    if (last) return leave(firstDoor(v.first_screen).hash);
    await loadReady();
    show(Math.min(i + 1, pagesFor(v).length - 1));
  };
  const skip = async () => {
    await mark("skipped");
    const v = await load();
    if (last) return leave(firstDoor(v.first_screen).hash);
    show(Math.min(i + 1, pagesFor(v).length - 1));
  };
  const skipAll = async () => {
    await v1("POST", "/api/v1/setup/skip");
    await leave("#/");
  };
  return (
    <div className="jy">
      <header className="jy-top">
        <span className="jy-brand">Wavescribe</span>
        <ol className="jy-rail" aria-label="Setting up">
          {pages.map((pg, n) => {
            const st = pageState(j, pg);
            return (
              <li
                key={pg.id}
                className={
                  n === i
                    ? "is-now"
                    : st === "done"
                      ? "is-done"
                      : st === "skipped"
                        ? "is-skipped"
                        : ""
                }
              >
                <button
                  type="button"
                  onClick={() => show(n)}
                  aria-current={n === i ? "step" : undefined}
                  disabled={n === i}
                  title={st === "skipped" ? "Skipped: its defaults apply" : undefined}
                >
                  <span className="jy-n">
                    {st === "done" && n !== i ? (
                      <Icon name="check" size={12} />
                    ) : st === "skipped" && n !== i ? (
                      "–"
                    ) : (
                      n + 1
                    )}
                  </span>
                  {pg.name}
                </button>
              </li>
            );
          })}
        </ol>
        <p className="jy-phone-step">
          Step {i + 1} of {pages.length} · {page.name}
        </p>
        <span className="jy-sp" />
        {p.total > 0 && (
          <span className="jy-pill" role="status">
            <span className="jy-pill-bar">
              <i style={{ width: `${Math.round((p.done / p.total) * 100)}%` }} />
            </span>
            {pillWords(p)}
          </span>
        )}
        <Button variant="ghost" size="sm" onClick={skipAll}>
          Skip setup
        </Button>
      </header>
      <main className="jy-main" ref={main} tabIndex={-1} id="main">
        <div className={page.id === "radio" ? "jy-col is-wide" : "jy-col"}>
          {page.id !== "for" && (
            <p className="jy-eyebrow is-step">
              Step {i + 1} of {pages.length}
            </p>
          )}
          {page.id === "for" && <ForPage j={j} onChange={setJ} />}
          {page.id === "you" && <YouPage j={j} reload={load} />}
          {page.id === "get" && ready && picks && (
            <GetPage
              ready={ready}
              queue={queue}
              picks={picks}
              setPicks={setPicks}
              reload={loadReady}
              onQueue={setQueue}
              videosOn={videosOn}
              onVideos={setVideosOn}
            />
          )}
          {page.id === "radio" && (
            <RadioPage one={(ready?.receivers?.set_up?.length ?? 0) <= 1} goals={j.goals} />
          )}
          {page.id === "ready" && ready && (
            <ReadyPage
              j={j}
              ready={ready}
              queue={queue}
              go={(id) => {
                const n = pages.findIndex((x) => x.id === id);
                return n < 0 ? null : () => show(n);
              }}
            />
          )}
        </div>
      </main>
      <Foot
        page={page}
        first={i === 0}
        last={last}
        j={j}
        ready={ready}
        queue={queue}
        picks={picks || {}}
        videosOn={videosOn}
        onBack={() => show(i - 1)}
        onSkip={skip}
        onNext={next}
        onDownload={async (ids) => {
          setQueue((await v1("POST", "/api/v1/setup/downloads", { body: { ids } })) as Queue);
        }}
      />
    </div>
  );
}

/** Back, Skip this step and the one primary action. On Downloads the action starts them. */
function Foot({
  page,
  first,
  last,
  j,
  ready,
  queue,
  picks,
  videosOn,
  onBack,
  onSkip,
  onNext,
  onDownload,
}: {
  page: Page;
  first: boolean;
  last: boolean;
  j: JourneyView;
  ready: Ready | null;
  queue: Queue | null;
  picks: Record<string, string[]>;
  videosOn: boolean;
  onBack: () => void;
  onSkip: () => Promise<void>;
  onNext: () => Promise<void>;
  onDownload: (ids: string[]) => Promise<void>;
}) {
  let label = last ? `Finish: ${firstDoor(j.first_screen).words}` : "Continue";
  let off = false,
    why: string | null = null;
  let run = onNext;
  if (page.id === "get" && ready) {
    const started = !!queue?.batches?.length;
    const total = picksTotal(ready.jobs as Job[], picks);
    const videosMb = videosOn ? toGet(VIDEOS.list) : 0;
    // Only the videos chosen, and already on their way: nothing more to start here.
    const n = downloadsNext(
      total,
      ready.disk_free_gb ?? null,
      started || (!total.ids.length && fetching(VIDEOS.list)),
      (videosMb * MB) / GB,
    );
    label = n.label;
    off = n.off;
    why = n.why;
    if (!started && (total.ids.length || videosMb)) {
      run = async () => {
        if (total.ids.length) await onDownload(total.ids);
        // The videos' refusal (no room, say) is said, and the first start carries on without them.
        // Refused for the terms, it stays here: the panel asks, and the person presses again themselves.
        if (videosMb)
          await v1("POST", "/api/v1/guides/videos/download")
            .then(keepVideos)
            .catch((e: Error) => {
              if (waitsForTerms(e)) throw e;
              toast(e.message);
            });
        await onNext();
      };
    }
  }
  return (
    <footer className="jy-foot">
      {!first && (
        <Button onClick={onBack} icon="left">
          <span className="jy-back-word">Back</span>
        </Button>
      )}
      <span className="jy-sp" />
      {!last && (
        <ActButton variant="ghost" run={onSkip}>
          Skip this step
        </ActButton>
      )}
      <ActButton
        variant="primary"
        run={run}
        disabled={off}
        aria-describedby={why ? "jy-why" : undefined}
      >
        {label}
      </ActButton>
      {why && (
        <span className="sr-only" id="jy-why">
          {why}
        </span>
      )}
    </footer>
  );
}

// -- 1. What for ---------------------------------------------------------------------------------

function GoalTile({ g, onToggle }: { g: Goal; onToggle: () => void }) {
  return (
    <button type="button" className="jy-goal" aria-pressed={g.chosen} onClick={onToggle}>
      <Art name={ART[g.id]} />
      <span className="jy-goal-t">{g.name}</span>
      <span className="jy-goal-d">{g.words}</span>
      <span className="jy-tick" aria-hidden="true">
        <Icon name="check" size={12} />
      </span>
    </button>
  );
}

function ForPage({ j, onChange }: { j: JourneyView; onChange: (j: JourneyView) => void }) {
  const toggle = async (id: string) => {
    const on = j.goals.filter((g) => (g.id === id ? !g.chosen : g.chosen)).map((g) => g.id);
    onChange({ ...j, goals: j.goals.map((g) => ({ ...g, chosen: on.includes(g.id) })) });
    onChange(
      (await v1("POST", "/api/v1/setup/goals", { body: { goals: on } })) as unknown as JourneyView,
    );
  };
  const listen = j.goals.filter(listening),
    doing = j.goals.filter((g) => !listening(g));
  return (
    <>
      <p className="jy-eyebrow">Welcome</p>
      <h1>Wavescribe listens to the radio for you</h1>
      <AskedAgain what="setup" className="jy-said" />
      <p className="jy-lead">
        It writes down what is said and keeps it on this Mac. Once it's set up, it needs no
        internet. A few short steps; skip any of them, and change anything later in Settings.
      </p>
      <h2>What do you want to listen to?</h2>
      <div className="jy-goals is-four">
        {listen.map((g) => (
          <GoalTile key={g.id} g={g} onToggle={() => toggle(g.id)} />
        ))}
      </div>
      <h2>And what should it do with it?</h2>
      <p className="jy-q">It always writes it down. Choose any of these as well.</p>
      <div className="jy-goals is-three">
        {doing.map((g) => (
          <GoalTile key={g.id} g={g} onToggle={() => toggle(g.id)} />
        ))}
      </div>
      <p className="jy-sum" aria-live="polite">
        {sumLine(j.goals)}
      </p>
    </>
  );
}

// -- 2. Where you are, and the languages -------------------------------------------------------

function YouPage({ j, reload }: { j: JourneyView; reload: () => Promise<JourneyView> }) {
  const [where, setWhere] = useState<Any | null>(null);
  const [langs, setLangs] = useState<Any | null>(null);
  const { home } = useHome();
  const [read, setRead] = useState(choiceOf(home));
  useEffect(() => {
    setRead(choiceOf(home));
  }, [home]);
  useEffect(() => {
    v1("GET", "/api/v1/setup/where").then(setWhere);
    v1("GET", "/api/v1/setup/languages").then(setLangs);
  }, []);
  const setCountry = async (c: string | null) => {
    setWhere(await v1("POST", "/api/v1/setup/where", { body: { country: c } }));
    await reload();
  };
  const setOnAir = async (v: string[] | "detect" | null) => {
    await v1("POST", "/api/v1/setup/languages", { body: { on_air: v } });
    setLangs(await v1("GET", "/api/v1/setup/languages"));
    await reload();
  };
  const reads = j.goals.some(
    (g) => g.chosen && ["translate", "summaries", "alerts"].includes(g.id),
  );
  const air = langs?.on_air || j.on_air;
  return (
    <>
      <h1>Where you are, and the languages</h1>
      <p className="jy-lead">Only what changes how Wavescribe works.</p>
      <div className="jy-row">
        <Art name="country" />
        <div>
          {/* The one label for the place, as My setup and Look around say it; the band plan is its detail. */}
          <h2 className="jy-h-top">Where you are</h2>
          <p className="jy-q">
            The country this Mac is in: it names the radio bands the way they're used there.
          </p>
          {where &&
            !where.country &&
            countrySuggestions(where).map((s) => (
              <p key={s.country} className="jy-suggest">
                Suggested from {s.from}: <b>{s.name}</b>{" "}
                <ActButton size="sm" run={() => setCountry(s.country)}>
                  Use {s.name}
                </ActButton>
              </p>
            ))}
          {where && (
            <ListPick
              id="jy-country"
              label="Country"
              value={where.country || ""}
              onChange={(c) => setCountry(c)}
              placeholder="Type a country…"
              options={countryOptions(where.countries)}
              none={(t) =>
                `No country called “${t}”: try its name in English or its two-letter code.`
              }
            />
          )}
          {where?.country && where.region_name && (
            <p className="jy-said">Radio bands as used in {where.region_name}.</p>
          )}
        </div>
      </div>
      <h2>Which languages are spoken on the radio you'll listen to?</h2>
      <p className="jy-q">Each gets the model that writes it down best.</p>
      <div className="jy-langs">
        <button
          type="button"
          className="chip jy-dk"
          aria-pressed={air.state === "detect"}
          onClick={() => setOnAir(air.state === "detect" ? null : "detect")}
        >
          I don't know yet
        </button>
        {air.state !== "detect" && (
          <LangChips
            value={air.languages}
            onChange={(v) => setOnAir(v.length ? v : null)}
            known={offerLanguages()}
            offer={langs?.stations_speak || []}
            label="Add a language spoken on the radio"
          />
        )}
      </div>
      {air.state === "detect" && (
        <p className="jy-said">
          {air.words || "Wavescribe works out the language from what it hears."}
        </p>
      )}
      {air.state === "set" && (
        <p className="jy-said">
          {air.languages.map(langNameEn).join(", ")}: each gets its own model on the next page.
        </p>
      )}
      {reads && home && (
        <>
          <h2>Which languages do you read?</h2>
          <p className="jy-q">Each line is put into these, under the original.</p>
          <HomeChoiceEdit
            value={read}
            onChange={(c) => {
              setRead(c);
              saveHome(c).catch(() => {});
            }}
          />
        </>
      )}
    </>
  );
}

// -- 3. What to download -------------------------------------------------------------------------

function GetPage({
  ready,
  queue,
  picks,
  setPicks,
  reload,
  onQueue,
  videosOn,
  onVideos,
}: {
  ready: Ready;
  queue: Queue | null;
  picks: Record<string, string[]>;
  setPicks: (f: (p: Record<string, string[]> | null) => Record<string, string[]>) => void;
  reload: () => Promise<void>;
  onQueue: (q: Queue) => void;
  videosOn: boolean;
  onVideos: (on: boolean) => void;
}) {
  const jobs = (ready.jobs || []) as Job[];
  const started = !!queue?.batches?.length;
  const models = picksTotal(jobs, picks);
  // What is to download, the screens' videos with it when they are ticked.
  const videosMb = videosOn ? toGet(VIDEOS.list) : 0;
  const total = {
    ...models,
    gb: models.gb + (videosMb * MB) / GB,
    any: models.ids.length > 0 || videosMb > 0,
  };
  const free = ready.disk_free_gb as number | null;
  const always = jobs.find((x) => x.id === "listening");
  const rest = jobs.filter((x) => x.id !== "listening");
  const speech = rest.filter((x) => x.id.startsWith("speech"));
  const noSpeech =
    speech.length > 0 &&
    speech.every((x) => !(picks[x.id] || []).length && !x.models.some((m) => m.installed));
  const flip = (job: string, id: string, on: boolean) =>
    setPicks((p) => ({
      ...(p || {}),
      [job]: on ? [...(p?.[job] || []), id] : (p?.[job] || []).filter((x) => x !== id),
    }));
  // A card's tick: the model for all its jobs, or for none. Unticked, the jobs that can be switched
  // off are (what the person wants was asked on the goals step; Settings → Languages adds them back);
  // ticked, that is taken back. The server keeps the switch; the picks are the page's.
  const setCard = async (c: ModelCard, on: boolean, only: Job[] = c.jobs) => {
    const id = c.model!.id;
    setPicks((p) => {
      const n = { ...(p || {}) };
      for (const j of only)
        n[j.id] = on
          ? [...(n[j.id] || []).filter((x) => x !== id), id]
          : (n[j.id] || []).filter((x) => x !== id);
      return n;
    });
    const left = (j: Job) => (picks[j.id] || []).some((x) => x !== id);
    const flips = only.filter((j) => j.declinable && (on ? j.declined : !j.declined && !left(j)));
    for (const j of flips)
      await v1("POST", "/api/v1/setup/jobs/{job}", {
        params: { job: j.id as SetSetupJob["params"]["job"] }, // declinable ones only
        body: { declined: !on },
      });
    if (flips.length) await reload();
  };
  // Another model for every job of a card (only those all of them can use).
  const swap = async (c: ModelCard, id: string) => {
    setPicks((p) => {
      const n = { ...(p || {}) };
      for (const j of c.jobs) n[j.id] = [...(n[j.id] || []).filter((x) => x !== c.model!.id), id];
      return n;
    });
    const back = c.jobs.filter((j) => j.declinable && j.declined);
    for (const j of back)
      await v1("POST", "/api/v1/setup/jobs/{job}", {
        params: { job: j.id as SetSetupJob["params"]["job"] }, // declinable ones only
        body: { declined: false },
      });
    if (back.length) await reload();
  };
  const [apart, setApart] = useState<Record<string, boolean>>({});
  const stop = async () => {
    onQueue((await v1("DELETE", "/api/v1/setup/downloads")) as Queue);
  };
  return (
    <>
      <h1>What to download</h1>
      <p className="jy-lead">
        The models that do the work, chosen for what you asked and for this Mac. Each comes from its
        maker, once; after that it works with no internet.
      </p>
      <div className="jy-plan">
        {modelCards(rest, picks).map((c) => (
          <ModelCardView
            key={c.key}
            c={c}
            started={started}
            apart={!!apart[c.key]}
            picks={picks}
            onTick={(v) => setCard(c, v)}
            onAlso={() => setCard(c, true, c.off)}
            onSwap={(id) => swap(c, id)}
            onApart={() => setApart((a) => ({ ...a, [c.key]: !a[c.key] }))}
            onFlip={flip}
          />
        ))}
        {always && (
          <div className="jy-job">
            <p className="jy-job-what">
              Always needed{" "}
              <span className="jy-opt-x">
                {always.models.every((m) => m.installed)
                  ? "on this Mac"
                  : gbWords(
                      always.models
                        .filter((m) => !m.installed)
                        .reduce((t, m) => t + (m.size_gb || 0), 0),
                    )}
              </span>
            </p>
            <p className="jy-opt-x">
              Two small helpers: one hears where speech starts and stops, one tells speech from
              music.
            </p>
          </div>
        )}
        <VideosChoice on={videosOn} started={started} onFlip={onVideos} />
        {!started && termsWait() && (
          <p className="jy-terms" role="note">
            {TW.downloadWaits}{" "}
            <Button size="sm" onClick={() => readTerms()}>
              {TW.askRead}
            </Button>
          </p>
        )}
        <p className="jy-total">
          <b>{total.any ? `${gbWords(total.gb)} to download` : "Nothing to download"}</b>
          {free != null && (
            <span className="jy-opt-x">
              {" "}
              · {gbWords(free)} free on this Mac. What makes something useful soonest comes first.
            </span>
          )}
        </p>
      </div>
      {!started && free != null && total.gb > free && (
        <p className="jy-warn" role="status">
          Not enough room: {gbWords(total.gb)} to download and {gbWords(free)} free. Leave something
          out, choose a smaller one, or free some space on this Mac.
        </p>
      )}
      {!started && noSpeech && (
        <p className="jy-warn">
          Without a model that writes down speech, nothing is written down: you can still hear
          stations. Add one any time in Settings → Languages.
        </p>
      )}
      {total.any || started ? (
        <div className="jy-note">
          <Art name="offline" className="jy-art is-small" />
          <p>
            {started
              ? "The downloads are running. Carry on: they go on in the background, shown at the top."
              : "Once you press Download, carry on: the downloads go on in the background, shown at the top. After them, Wavescribe needs nothing from the internet."}
          </p>
        </div>
      ) : null}
      {started && queue?.state === "running" && (
        <p>
          <Button variant="ghost" size="sm" onClick={stop}>
            Stop the downloads
          </Button>
        </p>
      )}
    </>
  );
}

const readVideos = (): Promise<Any> => v1("GET", "/api/v1/guides/videos");

const VIDEO_WORDS = {
  title: "Short videos of each screen",
  optional: "optional",
  what: (n: number) => `${n} videos, one for each screen's note`,
  why: "Shown the first time you open a screen, with captions. Without them, each screen's note is text.",
  here: "on this Mac",
  getting: "downloading",
};

/** The screens' videos, as the last row: only when this version lists any; ticked by default,
 * optional, their size the server's; never part of Download what's missing. */
function VideosChoice({
  on,
  started,
  onFlip,
}: {
  on: boolean;
  started: boolean;
  onFlip: (on: boolean) => void;
}) {
  const list = VIDEOS.list;
  if (!list.videos.length) return null;
  const n = list.videos.length;
  const job = list.download;
  return (
    <div className="jy-job">
      <p className="jy-job-what">
        {VIDEO_WORDS.title} <span className="jy-opt-x">{VIDEO_WORDS.optional}</span>
      </p>
      <ul className="jy-opts">
        <li>
          {list.left_mb <= 0 ? (
            <span className="jy-opt-on">
              <Icon name="check" size={12} /> {VIDEO_WORDS.what(n)}{" "}
              <span className="jy-opt-x">{VIDEO_WORDS.here}</span>
            </span>
          ) : fetching(list) && job ? (
            <span className="jy-opt-x">
              {VIDEO_WORDS.what(n)}: {VIDEO_WORDS.getting}, {progressText(job).join(" · ")}
            </span>
          ) : (
            <Check checked={on} disabled={started} onChange={onFlip}>
              {VIDEO_WORDS.what(n)} <span className="jy-opt-x">{mbWords(list.left_mb)}</span>
            </Check>
          )}
        </li>
      </ul>
      {job?.state === "failed" && job.error && !fetching(list) && (
        <p className="jy-opt-x is-failed">{job.error}</p>
      )}
      <p className="jy-opt-x">{VIDEO_WORDS.why}</p>
    </div>
  );
}

/** One thing to download and what it does for the person: its tick, its size, what it does (or what
 * doesn't happen without it); another model for all its jobs one step deeper, and each job's own
 * choice behind "Choose separately". */
function ModelCardView({
  c,
  started,
  apart,
  picks,
  onTick,
  onAlso,
  onSwap,
  onApart,
  onFlip,
}: {
  c: ModelCard;
  started: boolean;
  apart: boolean;
  picks: Record<string, string[]>;
  onTick: (on: boolean) => void;
  onAlso: () => void;
  onSwap: (id: string) => void;
  onApart: () => void;
  onFlip: (job: string, id: string, on: boolean) => void;
}) {
  const m = c.model;
  const radio = useId();
  if (!m) {
    // Nothing to choose: this Mac can't, or it waits for the languages the person reads.
    const j = c.jobs[0];
    return (
      <div className="jy-job is-off">
        <p className="jy-job-what">{j.name}</p>
        <p className="jy-job-no">
          {stop(
            j.words.startsWith(`${j.name}: `) ? cap1(j.words.slice(j.name.length + 2)) : j.words,
          )}
        </p>
      </div>
    );
  }
  const size = m.size_gb != null ? gbWords(m.size_gb) : "size not known";
  const ways = c.on ? cardWays(c) : null;
  const choosing = !started && !m.installed;
  // Every other model any of its jobs can use, counted once.
  const others = new Set(
    c.jobs.flatMap((j) =>
      j.models.filter((x) => x.id !== m.id && x.accepted && !x.installed).map((x) => x.id),
    ),
  ).size;
  return (
    <div
      className={`jy-job${c.on ? "" : " is-off"}${m.installed || !m.accepted ? " no-tick" : ""}`}
    >
      {m.installed ? (
        <p className="jy-job-what">
          <span className="jy-opt-on">
            <Icon name="check" size={12} /> {m.name} <span className="jy-opt-x">on this Mac</span>
          </span>
        </p>
      ) : !m.accepted ? (
        <p className="jy-job-what">
          {m.name} <span className="jy-opt-x">{size}</span>
        </p>
      ) : (
        <Check checked={c.on} disabled={started} onChange={onTick}>
          <span className="jy-card-name">{m.name}</span>{" "}
          <span className="jy-opt-x">
            {size}
            {m.recommended ? " · recommended for this Mac" : ""}
          </span>
        </Check>
      )}
      <p className={c.on ? "jy-card-does" : "jy-card-does is-off"}>
        {!m.accepted
          ? "Its licence asks for your yes first, in Settings → Languages."
          : c.on
            ? doesWords(c.uses)
            : withoutWords(c.jobs)}
      </p>
      {c.on && c.off.length > 0 && !m.installed && (
        <p className="jy-opt-x jy-card-not">
          Not for {c.off.map((j) => j.name.toLowerCase()).join(", ")}.{" "}
          {!started && (
            <button type="button" className="jy-link" onClick={onAlso}>
              Use it for that too
            </button>
          )}
        </p>
      )}
      {ways && <p className="jy-opt-x jy-job-way">{ways}</p>}
      {/* The depth, one press away: another model for all its jobs (one of those every job can
          use), and below it each job's own choice. */}
      {choosing && others > 0 && (
        <details className="jy-more" open={apart || undefined}>
          <summary>Other models ({others})</summary>
          {c.common.length > 1 && (
            <div
              className="jy-opts"
              role="radiogroup"
              aria-label={`The model for: ${c.jobs.map((j) => j.name.toLowerCase()).join(", ")}`}
            >
              {c.common.map((x) => (
                <label key={x.id} className="jy-radio">
                  <input
                    type="radio"
                    name={radio}
                    checked={x.id === m.id && c.on}
                    onChange={() => (x.id === m.id ? onTick(true) : onSwap(x.id))}
                  />
                  <span>
                    {x.name}{" "}
                    <span className="jy-opt-x">
                      {x.size_gb != null ? gbWords(x.size_gb) : "size not known"}
                      {x.recommended ? " · recommended for this Mac" : ""}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          )}
          {c.jobs.length > 1 && (
            <p className="jy-job-acts">
              <button type="button" className="jy-link" aria-expanded={apart} onClick={onApart}>
                {apart
                  ? "Choose together"
                  : c.common.length > 1
                    ? "Or choose for each separately"
                    : "Choose for each separately"}
              </button>
            </p>
          )}
        </details>
      )}
      {apart &&
        choosing &&
        c.jobs.map((j) => (
          <div key={j.id} className="jy-apart">
            <p className="jy-apart-what">{j.name}</p>
            <ModelList
              job={j}
              picks={picks[j.id] || []}
              started={started}
              onFlip={(id, v) => onFlip(j.id, id, v)}
            />
          </div>
        ))}
    </div>
  );
}

const cap1 = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const stop = (s: string) => (/[.!?:]$/.test(s) ? s : `${s}.`);

/** A job's models: the ones on this Mac, recommended or chosen in sight; the others one step deeper. */
function ModelList({
  job,
  picks,
  started,
  onFlip,
}: {
  job: Job;
  picks: string[];
  started: boolean;
  onFlip: (id: string, on: boolean) => void;
}) {
  const near = (m: Job["models"][number]) => m.installed || m.recommended || picks.includes(m.id);
  const row = (m: Job["models"][number]) => (
    <li key={m.id}>
      {m.installed ? (
        <span className="jy-opt-on">
          <Icon name="check" size={12} /> {m.name} <span className="jy-opt-x">on this Mac</span>
        </span>
      ) : m.accepted ? (
        <Check checked={picks.includes(m.id)} disabled={started} onChange={(v) => onFlip(m.id, v)}>
          {m.name}{" "}
          <span className="jy-opt-x">
            {m.size_gb != null ? gbWords(m.size_gb) : "size not known"}
            {m.recommended ? " · recommended for this Mac" : ""}
          </span>
        </Check>
      ) : (
        <span className="jy-opt-x">
          {m.name}: its licence asks for your yes first, in Settings → Languages.
        </span>
      )}
    </li>
  );
  const others = job.models.filter((m) => !near(m));
  return (
    <>
      <ul className="jy-opts">{job.models.filter(near).map(row)}</ul>
      {others.length > 0 && (
        <details className="jy-more">
          <summary>Other models ({others.length})</summary>
          <ul className="jy-opts">{others.map(row)}</ul>
        </details>
      )}
    </>
  );
}

// -- 4. Receivers: My setup itself ---------------------------------------------------------------

function RadioPage({ one, goals }: { one: boolean; goals: Goal[] }) {
  const [kinds, setKinds] = useState<Any | null>(null);
  const [confs, setConfs] = useState<Confirmations | null>(null);
  const loadConfs = useCallback(
    () =>
      (v1("GET", "/api/v1/radio/confirmations") as Promise<unknown> as Promise<Confirmations>).then(
        setConfs,
        () => setConfs(null),
      ),
    [],
  );
  useEffect(() => {
    v1("GET", "/api/v1/setup/kinds").then(setKinds, () => setKinds(null));
    loadConfs();
  }, [loadConfs]);
  // The tick for listening to a kind, offered only for a goal chosen that asks it (never for one
  // not chosen: no nudge), unticked, in the server's sentence; leaving it, Wavescribe asks later.
  const asked = asksOf(goals)
    .map((kind) => askFor(confs, kind, "listen"))
    .filter((a): a is Ask => !!a);
  return (
    <>
      <h1>Your receivers</h1>
      <p className="jy-lead">
        {one
          ? "The antenna it has, what it does, and a short check that it hears."
          : "One at a time: the antenna each has, what it does, and a short check that it hears."}{" "}
        All of it stays in Radio → My setup.
      </p>
      <Suspense fallback={<p className="jy-loading">Loading…</p>}>
        <Receivers />
      </Suspense>
      {kinds && (
        <section className="jy-kinds" aria-labelledby="jy-kinds-h">
          <h2 id="jy-kinds-h">Some radio is meant for everyone; some isn't</h2>
          {/* The reason first, then what Wavescribe does about it (confirmations.py asks: listening asks
              for aircraft, ships and private radio only; keeping longer and sending out for every
              kind but broadcast; the default keeps some kinds' text for days, so "for longer"). */}
          <p className="jy-q">{KINDS_WHY}</p>
          <p className="jy-q">{KINDS_ASK}</p>
          {asked.map((ask) => (
            <div key={ask.kind} className="jy-confirm">
              <ConfirmTick
                ask={ask}
                given={confs?.kinds?.[ask.kind]?.acts?.listen ?? null}
                back={takingBack(confs, ask.kind, "listen")}
                onChanged={loadConfs}
              />
              {!confs?.kinds?.[ask.kind]?.acts?.listen && (
                <p className="jy-said">Or leave it: Wavescribe asks the first time you listen.</p>
              )}
            </div>
          ))}
          <details>
            <summary>Which is which</summary>
            <ul>
              {(kinds.kinds as Any[]).map((k) => (
                <li key={k.id}>
                  <span>
                    <b>{k.name}</b>
                    <small>{k.words}</small>
                  </span>
                  <span className="jy-tag">{k.rule_words}</span>
                </li>
              ))}
            </ul>
            {kinds.words && <p className="jy-legal">{kinds.words}</p>}
          </details>
        </section>
      )}
    </>
  );
}

// -- 5. Ready ----------------------------------------------------------------------------------

/** The button back to the journey's page for what won't get there by itself (BACK_PAGE). */
const BACK_TO: Partial<Record<NonNullable<ReadyRow["does"]>, string>> = {
  goals: "Back to What for",
  downloads: "Back to Downloads",
  receivers: "Back to Receivers",
  languages: "Back to Where you are",
};

/** Ready: a heading from the state, one row per goal with how far its download is (a thin bar
 * while it runs), what to press for what won't get there by itself, and below, folded, what is
 * already on this Mac; the list of downloads shows only what is still to come. It updates in place
 * while the downloads run. */
function ReadyPage({
  j,
  ready,
  queue,
  go,
}: {
  j: JourneyView;
  ready: Ready;
  queue: Queue | null;
  go: (page: string) => (() => void) | null;
}) {
  const chosen = j.goals.filter((g) => g.chosen).map((g) => g.id);
  const goals = (ready.goals as GoalVerdict[]).filter((g) => chosen.includes(g.id));
  const order = (ready.order || []) as OrderItem[];
  const rows = readyRows(goals, order, queue);
  const head = readyHead(
    rows,
    pagesFor(j).map((p) => p.id),
  );
  const done = new Set((queue?.done || []).map(String));
  const coming = (queue?.batches?.flat() || []).filter((id) => !done.has(id));
  const here = [
    ...new Map(
      ((ready.jobs as Job[]) || [])
        .flatMap((x) => x.models)
        .filter((m) => m.installed || done.has(m.id))
        .map((m) => [m.id, m.name]),
    ).values(),
  ];
  // nothing chosen: back to choose
  const backs = [...new Set(rows.length ? rows.map((r) => r.does) : (["goals"] as const))]
    .map((d) => {
      const page = d && BACK_PAGE[d];
      return d && page && BACK_TO[d] ? { page, words: BACK_TO[d], open: go(page) } : null;
    })
    .filter((b) => b?.open);
  return (
    <>
      <h1>{head.title}</h1>
      {head.lead.map((l) => (
        <p key={l} className="jy-lead">
          {l}
        </p>
      ))}
      {backs.length > 0 && (
        <p className="jy-backs">
          {backs.map((b) => (
            <Button key={b!.page} size="sm" onClick={b!.open!}>
              {b!.words}
            </Button>
          ))}
        </p>
      )}
      <div className="jy-ready">
        <Art name="offline" />
        <div>
          <ul className="jy-checks">
            {rows.map((r) => (
              <li key={r.id} className={`is-${r.tone}`}>
                <span className="jy-dot" aria-hidden="true" />
                <span className="jy-check-what">{r.name}</span>
                <span className="jy-check-state">
                  {r.words}
                  {r.bar && (
                    <progress
                      max={r.bar.total || 1}
                      value={r.bar.done}
                      aria-label={`${r.name}: ${r.words}`}
                    />
                  )}
                </span>
              </li>
            ))}
          </ul>
          {head.after.map((l) => (
            <p key={l} className="jy-after">
              {l}
            </p>
          ))}
          <details className="jy-more jy-here">
            <summary>What's on this Mac</summary>
            <ul>
              {here.map((name) => (
                <li key={name}>{name}</li>
              ))}
              {(ready.on_this_mac || []).map((x: Any) => (
                <li key={x.what}>{x.words}</li>
              ))}
            </ul>
          </details>
        </div>
      </div>
      {coming.length > 0 && (
        <>
          <h2>Still to download, most useful first</h2>
          <ul className="jy-queue">
            {coming.map((id) => {
              const o = order.find((x) => x.id === id);
              const failed = o?.state === "failed";
              return (
                <li key={id}>
                  <span>
                    {o?.why ? o.why.charAt(0).toUpperCase() + o.why.slice(1) : id}
                    <small>{o?.name || id}</small>
                  </span>
                  <span className={failed ? "jy-opt-x is-failed" : "jy-opt-x"}>
                    {o?.state === "downloading" && o.bytes
                      ? `${gbWords(o.bytes / 1e9)} of ${gbWords((o.total_bytes || 0) / 1e9 || o.size_gb || 0)}`
                      : failed
                        ? `failed: ${o.error || "try again later"}`
                        : queue?.state === "running"
                          ? "waiting"
                          : o?.bytes
                            ? `stopped · ${gbWords(o.bytes / 1e9)} of ${gbWords(o.size_gb || 0)}`
                            : "not downloaded"}
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </>
  );
}
