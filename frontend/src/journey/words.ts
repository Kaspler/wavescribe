// The first run's journey in words and in pages: the server's steps (setup.py, GET /setup) grouped
// into the five pages a person sees, which of them their goals show, where to start, and the few
// sentences the page writes itself. Everything a person chooses is the server's; nothing here
// chooses for them. Pure, so the node tests read it directly.
import { andWords, GB, sizeText } from "../lib/words";

export type StepState = "done" | "skipped" | null;
export type JStep = { id: string; shown: boolean; state: StepState; skippable: boolean };
export type Goal = {
  id: string;
  name: string;
  words: string;
  receiver: boolean;
  internet: boolean;
  chosen: boolean;
};
export type Journey = {
  steps: JStep[];
  next: string | null;
  goals: Goal[];
  country: string | null;
  on_air: { state: "unset" | "detect" | "set"; languages: string[]; words: string | null };
  declined: string[];
  first_screen: string | null;
  finished: number | null;
  in_use: boolean;
};

/** The pages, each the server's steps it answers, in the order a person meets them. */
export const PAGES = [
  { id: "for", name: "What for", steps: ["intro", "goals"] },
  { id: "you", name: "Where you are", steps: ["where", "languages"] },
  { id: "get", name: "Downloads", steps: ["models"] },
  { id: "radio", name: "Receivers", steps: ["equipment", "kinds"] },
  { id: "ready", name: "Ready", steps: ["stations", "alerts", "ready", "along_the_way"] },
] as const;
export type Page = (typeof PAGES)[number];
export type PageId = Page["id"];

const shownSteps = (j: Journey, p: Page) =>
  j.steps.filter((s) => s.shown && (p.steps as readonly string[]).includes(s.id));

/** The pages the goals show: a page with no step shown (no receiver goal: no Receivers) is left out. */
export const pagesFor = (j: Journey): Page[] => PAGES.filter((p) => shownSteps(j, p).length > 0);

/** The ids of a page's steps to mark when it is left (done or skipped). */
export const stepsOf = (j: Journey, p: Page): string[] => shownSteps(j, p).map((s) => s.id);

/** How a page stands: done when its steps are all answered and one was done, skipped when all were skipped. */
export function pageState(j: Journey, p: Page): StepState {
  const s = shownSteps(j, p);
  if (!s.length || s.some((x) => x.state == null)) return null;
  return s.some((x) => x.state === "done") ? "done" : "skipped";
}

/** Where the journey opens: the first page with a step not answered yet; from the start when every
 * page is answered (#/start, opened again from Settings → About). */
export function startAt(j: Journey): number {
  const i = pagesFor(j).findIndex((p) => pageState(j, p) == null);
  return i < 0 ? 0 : i;
}

/** Whether the journey comes first when the page opens: not finished, and this home isn't in use
 * yet (no station, no model). A home in use opens as it always did; #/start opens the journey. */
export const comesFirst = (j: Journey | null): boolean => !!j && j.finished == null && !j.in_use;

/** Why some radio asks first, and what it asks before (the receivers page, beside the kinds). */
export const KINDS_WHY =
  "Broadcast stations are for everyone. Other radio is people talking to each other, and in many countries you may listen to some of it but not record or pass on what is said.";
export const KINDS_ASK =
  "So Wavescribe asks you once per kind, as that kind needs, before it listens to it, keeps what's said for longer, or sends it anywhere.";

/** The countries as the country picker finds them: the name shown (in the reader's language), and
 * also its English name and its two-letter code; the English name is shown beside it where it
 * differs, so a match on it is seen. */
export function countryOptions(
  countries: { code: string; name: string }[],
): { value: string; label: string; also: string[]; hint: string }[] {
  let en: Intl.DisplayNames | null = null;
  try {
    en = new Intl.DisplayNames(["en"], { type: "region" });
  } catch {
    en = null;
  }
  return countries.map(({ code, name }) => {
    let english: string | undefined;
    try {
      english = en?.of(code);
    } catch {
      english = undefined;
    }
    const other = english && english !== name && english !== code ? english : null;
    return {
      value: code,
      label: name,
      also: [...(other ? [other] : []), code],
      hint: other ? `${other} · ${code}` : code,
    };
  });
}

/** The country suggestions from this Mac's settings, the time zone's first: the list where the
 * server gives one, else its one suggestion (an older server). Never applied by themselves. */
export function countrySuggestions(
  where: { suggestions?: unknown; suggestion?: unknown } | null,
): { country: string; name: string; from: string }[] {
  const ok = (s: unknown): s is { country: string; name: string; from: string } =>
    !!s &&
    typeof s === "object" &&
    typeof (s as { country?: unknown }).country === "string" &&
    typeof (s as { name?: unknown }).name === "string" &&
    typeof (s as { from?: unknown }).from === "string";
  if (!where) return [];
  if (Array.isArray(where.suggestions)) return where.suggestions.filter(ok);
  return ok(where.suggestion) ? [where.suggestion] : [];
}

/** The goals in two groups: what to listen to (each needs a receiver or the internet) and what to do with it. */
export const LISTEN = ["internet_stations", "fm_radio", "amateurs", "air_sea"];
export const listening = (g: Goal) => LISTEN.includes(g.id) || g.receiver || g.internet;

/** The kind of radio each receiver goal listens to (setup.py's goals, radio/bandplan.py's kinds).
 * Whether listening to it asks first is the server's (its confirmations), never decided here; no
 * goal leads to private radio, so its tick is never offered. */
export const GOAL_KIND: Record<string, string> = {
  fm_radio: "broadcast",
  amateurs: "amateur",
  air_sea: "utility",
};

/** The kinds of radio the chosen goals listen to, in the goals' order. */
export const asksOf = (goals: Goal[]): string[] => [
  ...new Set(goals.filter((g) => g.chosen && GOAL_KIND[g.id]).map((g) => GOAL_KIND[g.id])),
];

/** The picture beside each goal (journey/art); none for a goal this page doesn't know. */
export const ART: Record<string, string> = {
  internet_stations: "internet-only",
  fm_radio: "receiver-hand",
  amateurs: "amateurs",
  air_sea: "craft",
  translate: "translate",
  alerts: "tell",
  summaries: "ask",
};

const FX: Record<string, string> = {
  internet_stations: "stations on the internet",
  fm_radio: "FM and medium-wave stations near you",
  amateurs: "radio amateurs",
  air_sea: "aircraft and boats",
  translate: "translates it",
  alerts: "tells you when your words are said",
  summaries: "sums it up and answers your questions",
};

/** Under the goals, what the choice adds up to, in one line. */
export function sumLine(goals: Goal[]): string {
  const on = goals.filter((g) => g.chosen);
  if (!on.length) return "Nothing chosen yet: choose any, or skip this step.";
  const l = on.filter(listening).map((g) => FX[g.id] || g.name.toLowerCase());
  const d = on.filter((g) => !listening(g)).map((g) => FX[g.id] || g.name.toLowerCase());
  const rx = on.some((g) => g.receiver) ? " A later step sets up the receiver." : "";
  return `It listens to ${l.length ? andWords(l) : "what you add later"}, writes it down${d.length ? ` and ${andWords(d)}` : ""}.${rx}`;
}

/** The size of a download in GB as the server gives it (decimal), as people read it. */
export const gbWords = (gb: number): string => (gb <= 0 ? "nothing" : sizeText(gb * GB));

/** What "Not now" on a job means, said beside it. */
export const NOT_NOW: Record<string, string> = {
  translation: "lines stay in the language they're heard in",
  rules_in_words: "alerts only on the words you choose",
  summaries: "no summaries and no questions",
};

export type JobModel = {
  id: string;
  name: string;
  size_gb: number | null;
  installed: boolean;
  recommended: boolean;
  tier: string;
  accepted: boolean;
};
// sources: where a job's model can come from; "built_in" is Wavescribe's own downloads, and other
// ways to run a model are offered only where the server lists them.
export type Job = {
  id: string;
  name: string;
  declinable: boolean;
  declined: boolean;
  state: string;
  words: string;
  needs_gb: number | null;
  models: JobModel[];
  source: string;
  sources?: string[];
};

const WAYS: Record<string, string> = {
  program: "in a model program you already run",
  online: "on an online service with your own key",
};

/** Where a job can run besides a model on this Mac (its `sources`, as the server names them):
 * one line under the job's models, or null where it runs only here. Nothing is set up from the
 * first start: the line says where to do it later. */
export function anotherWay(job: Pick<Job, "sources" | "declined">): string | null {
  const ways = (job.sources || []).map((s) => WAYS[s]).filter(Boolean);
  if (job.declined || !ways.length) return null;
  return `It can also run ${ways.join(", or ")}: set that up later, under Settings → Languages, in Where models run.`;
}

// -- What to download: one card per model, not one row per job ---------------------------------

/** What a job does, as a verb phrase that joins with the others its model does. */
const DOES: Record<string, string> = {
  translation: "translates what's written down",
  rules_in_words: "tells you when something you described is said",
  summaries: "sums it up and answers your questions",
};
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
/** A speech job's language as its name says it ("Speech to text: Portuguese"); null for the one
 * that tells languages apart. */
const langOf = (j: Pick<Job, "id" | "name">): string | null =>
  j.id === "speech:auto" ? null : j.name.split(": ").slice(1).join(": ") || null;

/** What a model does for the jobs that use it, in one sentence: "Writes down Portuguese and
 * Spanish." or "Translates what's written down, tells you when something you described is said,
 * sums it up and answers your questions." */
export function doesWords(jobs: Pick<Job, "id" | "name">[]): string {
  const speech = jobs.filter((j) => j.id.startsWith("speech:"));
  const langs = speech.map(langOf).filter((l): l is string => !!l);
  const parts = [
    ...(speech.some((j) => j.id === "speech:auto")
      ? ["writes down speech, telling its languages apart"]
      : []),
    ...(langs.length ? [`writes down ${andWords(langs)}`] : []),
    ...jobs
      .filter((j) => !j.id.startsWith("speech:"))
      .map((j) => DOES[j.id] || j.name.toLowerCase()),
  ];
  if (!parts.length) return "";
  // A last part with its own "and" takes a comma, not a second "and".
  const joined =
    parts.length > 1 && / and /.test(parts[parts.length - 1]) ? parts.join(", ") : andWords(parts);
  return `${cap(joined)}.`;
}

/** What doesn't happen without a model, from what its jobs would have done, and where it can be
 * added later. */
export function withoutWords(jobs: Pick<Job, "id" | "name">[]): string {
  const parts = jobs.map((j) =>
    j.id.startsWith("speech:")
      ? langOf(j)
        ? `nothing in ${langOf(j)} is written down`
        : "nothing is written down"
      : NOT_NOW[j.id] || `no ${j.name.toLowerCase()}`,
  );
  return `Without it: ${parts.join("; ")}. You can add it any time in Settings → Languages.`;
}

/** One thing to download (or on this Mac), with the jobs it does: `uses`, those it is chosen for;
 * `off`, the card's jobs that won't use it (switched off, or another model chosen for them);
 * `common`, every model all its jobs can use, itself first. A job with nothing to choose (this
 * Mac can't, or it waits for the reading languages) is a card of its own with no model. */
export type ModelCard = {
  key: string;
  model: JobModel | null;
  jobs: Job[];
  uses: Job[];
  off: Job[];
  on: boolean;
  common: JobModel[];
};

/** The model a job would use: those picked for it, else the one on this Mac, else the
 * recommended one, else any it can have. */
function modelsOf(j: Job, picks: string[]): JobModel[] {
  const picked = picks
    .map((id) => j.models.find((m) => m.id === id))
    .filter((m): m is JobModel => !!m);
  if (picked.length) return picked;
  const one =
    j.models.find((m) => m.installed) ??
    j.models.find((m) => m.recommended && m.accepted) ??
    j.models.find((m) => m.accepted) ??
    j.models[0];
  return one ? [one] : [];
}

/** The downloads step as cards, one per model, in the jobs' order (each card where its first job
 * is). Each model is said once whatever the number of jobs it does. */
export function modelCards(jobs: Job[], picks: Record<string, string[]>): ModelCard[] {
  const cards = new Map<string, ModelCard>();
  for (const j of jobs) {
    const ms =
      j.state === "cant" || j.state === "needs_choice" ? [] : modelsOf(j, picks[j.id] || []);
    for (const m of ms.length ? ms : [null]) {
      const key = m ? m.id : `job:${j.id}`;
      const c = cards.get(key) ?? {
        key,
        model: m,
        jobs: [],
        uses: [],
        off: [],
        on: false,
        common: [],
      };
      c.jobs.push(j);
      cards.set(key, c);
    }
  }
  for (const c of cards.values()) {
    const m = c.model;
    if (!m) continue;
    c.uses = c.jobs.filter(
      (j) => !j.declined && (m.installed || (picks[j.id] || []).includes(m.id)),
    );
    c.off = c.jobs.filter((j) => !c.uses.includes(j));
    c.on = c.uses.length > 0;
    c.common = [
      m,
      ...c.jobs[0].models.filter(
        (x) =>
          x.id !== m.id &&
          x.accepted &&
          !x.installed &&
          c.jobs.every((j) => j.models.some((y) => y.id === x.id)),
      ),
    ];
  }
  return [...cards.values()];
}

/** Where a card's jobs can run besides a model on this Mac: said once for the card. */
export const cardWays = (c: ModelCard): string | null =>
  anotherWay({ declined: false, sources: [...new Set(c.uses.flatMap((j) => j.sources || []))] });

/** The jobs a card's tick switches at the server, which keeps the switch (the picks are the
 * page's): ticked, those of `only` switched off come back on; unticked, those that can be switched
 * off are, unless another model than the card's (`id`) is picked for them. */
export const cardFlips = (
  only: Job[],
  on: boolean,
  id: string,
  picks: Record<string, string[]>,
): Job[] =>
  only.filter(
    (j) =>
      j.declinable && (on ? j.declined : !j.declined && !(picks[j.id] || []).some((x) => x !== id)),
  );

/** The button under a card that opens each job's own choice (`apart` once open, to close it):
 * `common`, how many models all its jobs can use, the "or" when they are offered above it. */
export const apartWords = (apart: boolean, common: number): string =>
  apart
    ? "Choose together"
    : common > 1
      ? "Or choose for each separately"
      : "Choose for each separately";

/** The models chosen to start with: each job's recommended ones not on this Mac yet, for every
 * job not declined. */
export function startPicks(jobs: Job[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const j of jobs)
    out[j.id] = j.declined
      ? []
      : j.models.filter((m) => m.recommended && !m.installed && m.accepted).map((m) => m.id);
  return out;
}

/** The picks as the jobs change: a job that appeared since (a language chosen on Where you are
 * brings its speech model, a reading language the translator) starts with its recommended model,
 * as on a page opened now; a job already there keeps what the person chose, none included. */
export function addPicks(
  p: Record<string, string[]> | null,
  jobs: Job[],
): Record<string, string[]> {
  const start = startPicks(jobs.filter((j) => !p || !(j.id in p)));
  return { ...start, ...(p || {}) };
}

/** What the picks add up to: each model once (jobs share one), only those not on this Mac. */
export function picksTotal(
  jobs: Job[],
  picks: Record<string, string[]>,
): { ids: string[]; gb: number; unknown: boolean } {
  const by = new Map<string, JobModel>();
  for (const j of jobs) for (const m of j.models) by.set(m.id, m);
  const ids = [
    ...new Set(jobs.filter((j) => !j.declined).flatMap((j) => picks[j.id] || [])),
  ].filter((id) => by.get(id) && !by.get(id)!.installed);
  let gb = 0,
    unknown = false;
  for (const id of ids) {
    const s = by.get(id)!.size_gb;
    if (s == null) unknown = true;
    else gb += s;
  }
  return { ids, gb, unknown };
}

/** The button that leaves the Downloads page, from what is chosen and the room there is. */
export function downloadsNext(
  total: { gb: number; ids: string[] },
  free: number | null,
  started: boolean,
  videosGb = 0,
): { label: string; off: boolean; why: string | null } {
  if (started) return { label: "Continue", off: false, why: null };
  if (!total.ids.length && !videosGb)
    return { label: "Continue without downloads", off: false, why: null };
  const gb = total.gb + videosGb; // the screens' videos, when ticked, count toward the room
  if (free != null && gb > free)
    return {
      label: "Not enough room",
      off: true,
      why: `Not enough room: ${gbWords(gb)} to download and ${gbWords(free)} free on this Mac. Leave something out, choose a smaller one, or free some space.`,
    };
  return { label: "Download and continue", off: false, why: null };
}

export type OrderItem = {
  id: string;
  name: string;
  size_gb: number | null;
  why: string;
  state: string;
  bytes: number | null;
  total_bytes: number | null;
  error: string | null;
};

export type Queue = {
  state: string;
  batches: string[][];
  current: string[];
  done: string[];
  failed: unknown[];
  refused: unknown[];
};
// done holds model ids; failed and refused hold {model, error}
const idOf = (x: unknown) =>
  typeof x === "string"
    ? x
    : x && typeof x === "object" && "model" in x
      ? String((x as { model: unknown }).model)
      : "";
const errOf = (x: unknown) =>
  x && typeof x === "object" && "error" in x ? String((x as { error: unknown }).error) : null;

/** How far the journey's downloads are (GET /setup/downloads), in GB: the ones finished, and the
 * bytes of the ones running (from the ready order); with the ones that failed or were refused. */
export function progress(
  q: Queue | null,
  sizes: Record<string, number | null>,
  order: OrderItem[],
): {
  done: number;
  total: number;
  running: boolean;
  failed: { id: string; error: string | null }[];
} {
  if (!q || !q.batches.length) return { done: 0, total: 0, running: false, failed: [] };
  const sz = (id: string) => sizes[id] ?? order.find((o) => o.id === id)?.size_gb ?? 0;
  const ids = q.batches.flat();
  const total = ids.reduce((t, id) => t + sz(id), 0);
  let done = q.done.map(idOf).reduce((t, id) => t + sz(id), 0);
  for (const id of q.current) {
    const o = order.find((x) => x.id === id);
    if (o?.bytes) done += o.bytes / 1e9;
  }
  const failed = [...q.failed, ...q.refused].map((x) => ({ id: idOf(x), error: errOf(x) }));
  return { done: Math.min(done, total), total, running: q.state === "running", failed };
}

/** The pill at the top while models download: "Downloading · 1.2 GB of 2.4 GB", or done; once
 * the downloads have stopped with some that failed, that they stopped (never "Downloading"). */
export function pillWords(p: {
  done: number;
  total: number;
  running?: boolean;
  failed?: unknown[];
}): string {
  if (p.total && p.done >= p.total - 0.005) return "Downloads done";
  const far = `${gbWords(p.done)} of ${gbWords(p.total)}`;
  if (p.running === false && p.failed?.length) return `Downloads stopped · ${far}`;
  return `Downloading · ${far}`;
}

/** Where Ready's button opens: the screen the goals call first. */
export const FIRST: Record<string, { hash: string; words: string }> = {
  radio: { hash: "#/radio", words: "Open Radio" },
  read: { hash: "#/", words: "Open Read" },
  alerts: { hash: "#/settings/alerts", words: "Open Alerts" },
};
export const firstDoor = (screen: string | null) => FIRST[screen || "read"] || FIRST.read;

// -- Ready: one row per goal, with how far its download is ---------------------------------------

export type GoalVerdict = {
  id: string;
  name: string;
  verdict: string;
  words: string;
  chosen?: boolean;
  internet?: boolean;
  missing?: {
    kind: string;
    id?: string;
    name?: string;
    size_gb?: number | null;
    words?: string;
    found?: unknown[];
  }[];
};

/** What a goal is called inside a sentence ("Ready, without translations"). */
const GOAL_NOUN: Record<string, string> = {
  internet_stations: "text from internet stations",
  fm_radio: "FM and medium wave",
  amateurs: "radio amateurs",
  air_sea: "aircraft and boats",
  translate: "translations",
  alerts: "alerts",
  summaries: "summaries",
};
const nounOf = (g: Pick<GoalVerdict, "id" | "name">) => GOAL_NOUN[g.id] || g.name.toLowerCase();

/** A row's state. `tone`: ready; online (works while the internet is up); coming (a download is
 * running or waits its turn); stuck (it won't get there by itself: a download that failed,
 * stopped or never started, a receiver or a choice missing); off (switched off by you); cant.
 * `does`: what to press, said once for the rows that share it. `file`: the downloads it waits for. */
export type ReadyRow = {
  id: string;
  name: string;
  noun: string;
  tone: "ready" | "online" | "coming" | "stuck" | "off" | "cant";
  words: string;
  bar: { done: number; total: number } | null;
  does: "goals" | "downloads" | "receiver" | "receivers" | "languages" | "settings" | null;
  file: string | null;
  why?: string;
};

/** One row per goal chosen, from the ready verdicts, the ready order (bytes of each running
 * download) and the journey's queue (GET /setup/downloads). A row waiting for the same file(s) as
 * a row before it says so, rather than the same progress twice; a row's words never name another
 * goal's model ("the translator"), only how far its own download is. */
export function readyRows(goals: GoalVerdict[], order: OrderItem[], q: Queue | null): ReadyRow[] {
  const seen = new Map<string, ReadyRow>();
  const done = new Set((q?.done || []).map(idOf));
  const failed = new Map(
    [...(q?.failed || []), ...(q?.refused || [])].map((x) => [
      idOf(x),
      x as { state?: string; error?: string | null },
    ]),
  );
  const queued = new Set(q?.state === "running" ? q.batches.flat() : []);
  const current = new Set(q?.current || []);
  return goals.map((g): ReadyRow => {
    const base = { id: g.id, name: g.name, noun: nounOf(g), bar: null, does: null, file: null };
    const miss = g.missing || [];
    switch (g.verdict) {
      case "ready":
        return { ...base, tone: "ready", words: "ready" };
      case "ready_online":
        return { ...base, tone: "online", words: "needs the internet" };
      case "declined":
        return { ...base, tone: "off", words: "switched off", does: "settings" };
      case "cant":
        return {
          ...base,
          tone: "cant",
          words: "this Mac can't",
          why: miss.find((m) => m.kind === "cannot")?.words,
        };
      case "needs_choice":
        return {
          ...base,
          tone: "stuck",
          words: "choose the languages you read",
          does: "languages",
        };
      case "needs_receiver": {
        const found = (miss.find((m) => m.kind === "receiver")?.found || []).length > 0;
        return {
          ...base,
          tone: "stuck",
          words: found ? "a receiver is plugged in: set it up" : "needs a receiver",
          does: found ? "receivers" : "receiver",
        };
      }
    }
    const models = miss
      .filter((m) => m.kind === "model" && m.id)
      .map((m) => ({ id: m.id!, gb: m.size_gb ?? order.find((o) => o.id === m.id)?.size_gb ?? 0 }));
    const file = models
      .map((m) => m.id)
      .sort()
      .join(" ");
    const first = seen.get(file);
    if (first && file)
      return {
        ...base,
        tone: first.tone,
        words: `same download as ${first.noun}`,
        file,
        does: first.does,
      };
    const total = models.reduce((s, m) => s + m.gb, 0);
    let got = 0;
    for (const m of models) {
      const o = order.find((x) => x.id === m.id);
      got += done.has(m.id) ? m.gb : (o?.bytes || 0) / 1e9;
    }
    got = Math.min(got, total);
    const far = `${gbWords(got)} of ${gbWords(total)}`;
    const broke = models.find(
      (m) =>
        failed.get(m.id)?.state !== "stopped" &&
        (failed.has(m.id) || order.find((o) => o.id === m.id)?.state === "failed"),
    );
    const stopped =
      !broke &&
      models.some(
        (m) => failed.get(m.id)?.state === "stopped" || (q?.state === "stopped" && !done.has(m.id)),
      );
    const running = models.some(
      (m) => current.has(m.id) || order.find((o) => o.id === m.id)?.state === "downloading",
    );
    const waits = models.some((m) => queued.has(m.id) && !done.has(m.id));
    let row: ReadyRow;
    if (broke) row = { ...base, tone: "stuck", words: "download failed", does: "downloads", file };
    else if (stopped)
      row = {
        ...base,
        tone: "stuck",
        words: got > 0 ? `download stopped · ${far}` : "download stopped",
        does: "downloads",
        file,
      };
    else if (running || (waits && got > 0))
      row = {
        ...base,
        tone: "coming",
        words: `downloading · ${far}`,
        bar: { done: got, total },
        file,
      };
    else if (waits)
      row = { ...base, tone: "coming", words: `waiting to download · ${gbWords(total)}`, file };
    else
      row = {
        ...base,
        tone: "stuck",
        words: total ? `not downloaded · ${gbWords(total)}` : "not downloaded",
        does: "downloads",
        file,
      };
    if (file) seen.set(file, row);
    return row;
  });
}

const PRESS: Record<NonNullable<ReadyRow["does"]>, string> = {
  goals: "Go back to What for to choose what to listen to and what to do with it.",
  downloads: "Go back to Downloads to get what's missing while the internet works.",
  receiver: "Plug in a receiver, then set it up in Radio → My setup.",
  receivers: "Go back to Receivers to set it up.",
  languages: "Go back to Where you are to choose the languages you read.",
  settings: "You switched it off: Settings → Languages brings it back.",
};

/** The journey's page a line sends the person back to; the others are pressed outside it. */
export const BACK_PAGE: Partial<Record<NonNullable<ReadyRow["does"]>, PageId>> = {
  goals: "for",
  downloads: "get",
  receivers: "radio",
  languages: "you",
};

/** Ready's heading and the lines under it, from the rows: "Ready." when everything chosen works;
 * "Nothing chosen yet" with no goal, and the way back to choose;
 * "Ready to start" while downloads still come, with what they bring; "Ready, without …" for what
 * won't get there by itself (switched off included), with what to press; "Not ready yet" when
 * nothing works or comes. `lead`, under the heading; `after`, under the rows: with downloads
 * running, that the person can start now and keep the internet on, then that it works with no internet
 * (internet stations excepted). What this Mac can't run never keeps the rest from being ready.
 * `pages`: this journey's pages; a line sending the person back to one it hasn't isn't said. */
export function readyHead(
  rows: ReadyRow[],
  pages: readonly PageId[],
): {
  title: string;
  lead: string[];
  after: string[];
  yes: boolean;
} {
  const works = rows.filter((r) => r.tone === "ready" || r.tone === "online");
  const coming = rows.filter((r) => r.tone === "coming");
  const without = rows.filter((r) => r.tone === "stuck" || r.tone === "off" || r.tone === "cant");
  const except = rows.some((r) => r.id === "internet_stations" && r.tone !== "off")
    ? ", except internet stations"
    : "";
  const lead: string[] = [],
    after: string[] = [];
  const here = (d: NonNullable<ReadyRow["does"]>) => {
    const page = BACK_PAGE[d];
    return !page || pages.includes(page);
  };
  // no goal chosen: nothing to wait for, and the way to choose one
  if (!rows.length)
    return {
      title: "Nothing chosen yet",
      lead: here("goals") ? [PRESS.goals] : [],
      after,
      yes: true,
    };
  if (coming.length) {
    const files = new Set(coming.map((r) => r.file)).size;
    lead.push(
      `${cap(andWords(coming.map((r) => r.noun)))} will start once ${files > 1 ? "their downloads finish" : "the download finishes"}.`,
    );
  }
  for (const r of without) {
    const say =
      r.tone === "cant"
        ? `This Mac can't run ${r.noun}${r.why ? `: ${r.why.charAt(0).toLowerCase()}${r.why.slice(1).replace(/\.$/, "")}` : ""}.`
        : r.does && here(r.does)
          ? PRESS[r.does]
          : null;
    if (say && !lead.includes(say)) lead.push(say);
  }
  const some = without.length ? "what's ready" : "everything here";
  if (coming.length) {
    after.push(
      "You can start now: Wavescribe carries on downloading. Keep the internet on until it finishes.",
    );
    after.push(`After that ${some} works with no internet${except}.`);
  } else if (works.some((r) => r.tone === "ready")) {
    after.push(`${cap(some)} works with no internet${except}.`);
  } else if (works.length) {
    after.push("Internet stations always need the internet.");
  }
  if (!works.length && !coming.length)
    return {
      title:
        without.length && without.every((r) => r.tone === "cant") ? "Not ready" : "Not ready yet",
      lead,
      after,
      yes: false,
    };
  if (without.length)
    return {
      title: `Ready, without ${andWords(without.map((r) => r.noun))}`,
      lead,
      after,
      yes: true,
    };
  return { title: coming.length ? "Ready to start" : "Ready.", lead, after, yes: true };
}
