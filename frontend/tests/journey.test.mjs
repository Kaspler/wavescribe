// The first run's journey: the server's steps (setup.py) grouped into five pages, which the goals
// show, where it opens, what the downloads add up to and how far they are. Made-up models, sizes
// and receivers only; no country or language is assumed.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  PAGES,
  addPicks,
  comesFirst,
  downloadsNext,
  firstDoor,
  gbWords,
  pageState,
  pagesFor,
  picksTotal,
  pillWords,
  progress,
  startAt,
  startPicks,
  stepsOf,
  sumLine,
} from "../src/journey/words.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const IDS = [
  "terms",
  "intro",
  "where",
  "goals",
  "languages",
  "kinds",
  "equipment",
  "models",
  "stations",
  "alerts",
  "ready",
  "along_the_way",
];
const ALWAYS = ["terms", "intro", "where", "goals", "languages", "ready", "along_the_way"];
const journey = (o = {}) => {
  const shown = o.shown || ALWAYS;
  const st = o.states || {};
  return {
    steps: IDS.map((id) => ({
      id,
      shown: shown.includes(id),
      state: id === "terms" ? "done" : (st[id] ?? null),
      skippable: id !== "terms",
    })),
    next: null,
    goals: o.goals || [],
    country: null,
    on_air: { state: "unset", languages: [], words: null },
    declined: [],
    first_screen: o.first_screen ?? null,
    finished: o.finished ?? null,
    in_use: o.in_use ?? false,
  };
};
const goal = (id, chosen, receiver = false) => ({
  id,
  name: id,
  words: "",
  receiver,
  internet: id === "internet_stations",
  chosen,
});

test("every step the server has belongs to one page, terms aside (its own screen)", () => {
  const all = PAGES.flatMap((p) => p.steps);
  assert.deepEqual([...all].sort(), IDS.filter((x) => x !== "terms").sort());
  assert.equal(new Set(all).size, all.length);
});

test("the goals decide the pages: no receiver goal, no Receivers; no goal at all, no Downloads", () => {
  assert.deepEqual(
    pagesFor(journey()).map((p) => p.id),
    ["for", "you", "ready"],
  );
  const rx = journey({ shown: [...ALWAYS, "kinds", "equipment", "models"] });
  assert.deepEqual(
    pagesFor(rx).map((p) => p.id),
    ["for", "you", "get", "radio", "ready"],
  );
  assert.deepEqual(stepsOf(rx, PAGES[3]), ["kinds", "equipment"]);
});

test("it opens at the first page not answered, and from the start when all are", () => {
  const j = journey({
    shown: [...ALWAYS, "models"],
    states: { intro: "done", goals: "done", where: "skipped", languages: "done" },
  });
  assert.equal(pagesFor(j)[startAt(j)].id, "get");
  assert.equal(pageState(j, PAGES[1]), "done", "one step done, one skipped: done");
  const skipped = journey({ states: { intro: "skipped", goals: "skipped" } });
  assert.equal(pageState(skipped, PAGES[0]), "skipped");
  const all = journey({ states: Object.fromEntries(ALWAYS.map((x) => [x, "done"])) });
  assert.equal(startAt(all), 0);
});

test("the journey comes first only while it isn't finished and nothing is in use", () => {
  assert.equal(comesFirst(journey()), true);
  assert.equal(
    comesFirst(journey({ in_use: true })),
    false,
    "a home with a station or a model opens as it did",
  );
  assert.equal(comesFirst(journey({ finished: 1 })), false);
  assert.equal(comesFirst(null), false, "an older server, or another device");
});

test("what the choice adds up to, in one line", () => {
  assert.equal(
    sumLine([goal("fm_radio", false)]),
    "Nothing chosen yet: choose any, or skip this step.",
  );
  assert.equal(
    sumLine([goal("fm_radio", true, true), goal("translate", true)]),
    "It listens to FM and medium-wave stations near you, writes it down and translates it. A later step sets up the receiver.",
  );
  assert.equal(
    sumLine([goal("summaries", true)]),
    "It listens to what you add later, writes it down and sums it up and answers your questions.",
  );
});

const jobs = [
  {
    id: "listening",
    declinable: false,
    declined: false,
    models: [
      { id: "vad", size_gb: 0.002, installed: false, recommended: true, accepted: true },
      { id: "gate", size_gb: 0.004, installed: false, recommended: true, accepted: true },
    ],
  },
  {
    id: "speech:xx",
    declinable: false,
    declined: false,
    models: [
      { id: "asr1", size_gb: 2.3, installed: false, recommended: true, accepted: true },
      { id: "asr2", size_gb: 1.5, installed: false, recommended: false, accepted: true },
    ],
  },
  {
    id: "translation",
    declinable: true,
    declined: false,
    models: [{ id: "llm", size_gb: 5.5, installed: false, recommended: true, accepted: true }],
  },
  {
    id: "summaries",
    declinable: true,
    declined: false,
    models: [{ id: "llm", size_gb: 5.5, installed: false, recommended: true, accepted: true }],
  },
  {
    id: "rules_in_words",
    declinable: true,
    declined: true,
    models: [{ id: "llm", size_gb: 5.5, installed: false, recommended: true, accepted: true }],
  },
];

test("downloads start with each job's recommended models, shared ones counted once", () => {
  const picks = startPicks(jobs);
  assert.deepEqual(picks["speech:xx"], ["asr1"]);
  assert.deepEqual(picks.rules_in_words, [], "a job declined takes nothing");
  const t = picksTotal(jobs, picks);
  assert.deepEqual(t.ids.sort(), ["asr1", "gate", "llm", "vad"]);
  assert.equal(+t.gb.toFixed(3), 7.806);
  const installed = jobs.map((j) => ({
    ...j,
    models: j.models.map((m) => (m.id === "llm" ? { ...m, installed: true } : m)),
  }));
  assert.equal(
    picksTotal(installed, startPicks(installed)).ids.includes("llm"),
    false,
    "a model on this Mac isn't downloaded again",
  );
});

test("the button that leaves Downloads, and when there isn't room", () => {
  assert.deepEqual(downloadsNext({ ids: [], gb: 0 }, 50, false), {
    label: "Continue without downloads",
    off: false,
    why: null,
  });
  assert.equal(downloadsNext({ ids: ["a"], gb: 2 }, 50, false).label, "Download and continue");
  const full = downloadsNext({ ids: ["a"], gb: 8 }, 5, false);
  assert.equal(full.off, true);
  assert.match(full.why, /8\.0 GB to download and 5\.0 GB free/);
  assert.equal(
    downloadsNext({ ids: ["a"], gb: 8 }, 5, true).label,
    "Continue",
    "started already: on to the next page",
  );
});

test("how far the downloads are, from the queue and the running one's bytes", () => {
  const q = {
    state: "running",
    batches: [["vad", "gate"], ["asr1"]],
    current: ["asr1"],
    done: ["vad", "gate"],
    failed: [],
    refused: [{ model: "x", error: "Its licence isn't accepted." }],
  };
  const p = progress(q, { vad: 0.002, gate: 0.004, asr1: 2.3 }, [
    { id: "asr1", size_gb: 2.3, bytes: 1.2e9, total_bytes: 2.3e9, state: "downloading" },
  ]);
  assert.equal(+p.done.toFixed(3), 1.206);
  assert.equal(+p.total.toFixed(3), 2.306);
  assert.equal(p.running, true);
  assert.deepEqual(p.failed, [{ id: "x", error: "Its licence isn't accepted." }]);
  assert.equal(pillWords(p), "Downloading · 1.2 GB of 2.3 GB");
  assert.equal(pillWords({ done: 2.3, total: 2.3 }), "Downloads done");
  assert.equal(
    pillWords({ done: 0.006, total: 7.9, running: false, failed: [{ id: "x" }] }),
    "Downloads stopped · 6 MB of 7.9 GB",
    "every one failed: never Downloading",
  );
  assert.equal(
    pillWords({ done: 0, total: 7.9, running: true, failed: [{ id: "x" }] }),
    "Downloading · nothing of 7.9 GB",
    "still running: a failed one doesn't stop the rest",
  );
  assert.equal(progress(null, {}, []).total, 0);
  assert.equal(gbWords(0.006), "6 MB");
  assert.equal(gbWords(0.05), "50 MB", "decimal, as the server counts downloads");
  assert.equal(gbWords(12), "12.0 GB", "as the command line says it");
});

test("Ready opens the screen the goals call first", () => {
  assert.equal(firstDoor("radio").hash, "#/radio");
  assert.equal(firstDoor(null).words, "Open Read");
  assert.equal(firstDoor("alerts").hash, "#/settings/alerts");
});

test("the shell opens the journey after the terms, and #/start opens it again", () => {
  const app = src("App.tsx");
  assert.ok(
    app.indexOf("const first = wanted() ? null : screen();") < app.search(/const journey =\s/),
    "the terms come first",
  );
  assert.match(
    app,
    /route\.kind === "start" \|\| fromJourney \|\| \(!JS\.left && comesFirst\(JS\.view\)\)/,
  );
  assert.match(src("manage/About.tsx"), /href="#\/start">Go through it again</);
});

test("the journey chooses nothing for the person, and its Receivers step is My setup itself", () => {
  const j = src("journey/Journey.tsx");
  assert.match(j, /<Receivers \/>/);
  assert.match(j, /ReceiversOneByOne/);
  assert.doesNotMatch(j, /acknowledge/, "no kind of radio is confirmed here");
  assert.match(j, /v1\("POST", "\/api\/v1\/setup\/skip"\)/);
  // the one confirmation arrives with the confirmations branch, in the server's own words
  assert.doesNotMatch(j, /I may listen to/);
  // other ways to run a model appear only where the server lists them: none yet
  assert.doesNotMatch(j, /Use a model I already have|Use an online service/);
  // the exact place waits for Radio's map
  assert.doesNotMatch(j, /locate|Where exactly/);
});

test("a job that appears after the first load starts with its recommended model; one already there keeps the person's choice", () => {
  const m = (id, o = {}) => ({
    id,
    name: id,
    size_gb: 1,
    installed: false,
    recommended: true,
    tier: "default",
    accepted: true,
    ...o,
  });
  const first = addPicks(null, [{ id: "listening", models: [m("vad")] }]);
  assert.deepEqual(first, { listening: ["vad"] });
  const later = addPicks({ listening: [], summaries: ["big"] }, [
    { id: "listening", models: [m("vad")] },
    { id: "speech:es", models: [m("asr"), m("other", { recommended: false })] },
    { id: "summaries", models: [m("small")] },
    { id: "translation", declined: true, models: [m("mt")] },
  ]);
  assert.deepEqual(later, {
    listening: [],
    "speech:es": ["asr"],
    summaries: ["big"],
    translation: [],
  });
  assert.match(src("journey/Journey.tsx"), /setPicks\(\(p\) => addPicks\(p, /);
});

test("Ready's heading is true for good: what this Mac can't run or what the person switched off never keeps the rest from being ready; 'yet' only when nothing works or comes", async () => {
  const { readyHead, readyRows } = await import("../src/journey/words.ts");
  const g = (id, verdict, missing = []) => ({ id, name: id, verdict, words: "", missing });
  const head = (goals, order = [], q = null) =>
    readyHead(readyRows(goals, order, q), ["for", "you", "get", "radio", "ready"]);
  assert.equal(
    head([g("translate", "ready"), g("summaries", "declined")]).title,
    "Ready, without summaries",
  );
  assert.deepEqual(head([g("translate", "ready"), g("internet_stations", "ready_online")]).after, [
    "Everything here works with no internet, except internet stations.",
  ]);
  assert.equal(head([g("internet_stations", "ready_online")]).title, "Ready.");
  assert.equal(
    head([g("translate", "ready"), g("summaries", "cant")]).title,
    "Ready, without summaries",
  );
  assert.deepEqual(head([g("summaries", "cant")]), {
    title: "Not ready",
    lead: ["This Mac can't run summaries."],
    after: [],
    yes: false,
  });
  assert.equal(
    head([g("fm_radio", "needs_receiver", [{ kind: "receiver", found: [] }])]).title,
    "Not ready yet",
  );
});

test("the place has one label, Where you are, as My setup and Look around say it; the band plan is its detail once a country is chosen", () => {
  const j = src("journey/Journey.tsx");
  assert.match(j, /<h2 className="jy-h-top">Where you are<\/h2>/);
  assert.doesNotMatch(j, /Which country is this Mac in/);
  assert.match(
    j,
    /\{where\?\.country && where\.region_name &&\s+\(?\s*<p className="jy-said">Radio bands as used in \{where\.region_name\}\.<\/p>\s*\)?\s*\}/,
  );
});
