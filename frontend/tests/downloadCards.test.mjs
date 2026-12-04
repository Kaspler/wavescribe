// What to download: one card per thing to download, under it what it does for the person, never one row
// per job; each model counted once.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  apartWords,
  cardFlips,
  doesWords,
  modelCards,
  picksTotal,
  startPicks,
  withoutWords,
} from "../src/journey/words.ts";

const M = (id, gb, o = {}) => ({
  id,
  name: id,
  size_gb: gb,
  installed: false,
  recommended: false,
  tier: "default",
  accepted: true,
  ...o,
});
const QWEN = M("Qwen", 5.5, { recommended: true }),
  MAD = M("MADLAD", 2.8),
  PARA = M("Parakeet", 2.3, { recommended: true }),
  WHIS = M("Whisper", 1.5);
const J = (id, name, models, o = {}) => ({
  id,
  name,
  declinable: !id.startsWith("speech"),
  declined: false,
  state: "needs_download",
  words: `${name}: needs`,
  needs_gb: 5.5,
  models,
  source: "built_in",
  sources: [],
  ...o,
});
const his = [
  J("translation", "Translated into your languages", [QWEN, MAD]),
  J("rules_in_words", "Alerts described in your words", [QWEN]),
  J("summaries", "Summaries and questions", [QWEN]),
];

test("three jobs on one model: one card, one tick, what it does in one sentence, one size", () => {
  const cards = modelCards(his, startPicks(his));
  assert.equal(cards.length, 1);
  assert.equal(cards[0].model.id, "Qwen");
  assert.equal(cards[0].on, true);
  assert.equal(
    doesWords(cards[0].uses),
    "Translates what's written down, tells you when something you described is said, sums it up and answers your questions.",
  );
  assert.deepEqual(
    cards[0].common.map((m) => m.id),
    ["Qwen"],
    "only models every job lists: MADLAD isn't the alerts'",
  );
  assert.equal(picksTotal(his, startPicks(his)).gb, 5.5, "downloads once");
});

test("translation on one model, the assistant on another: two cards; one job reads as well as three", () => {
  const jobs = [
    J("translation", "Translated into your languages", [
      { ...MAD, recommended: true },
      { ...QWEN, recommended: false },
    ]),
    ...his.slice(1),
  ];
  const cards = modelCards(jobs, startPicks(jobs));
  assert.deepEqual(
    cards.map((c) => c.model.id),
    ["MADLAD", "Qwen"],
  );
  assert.equal(doesWords(cards[0].uses), "Translates what's written down.");
  assert.equal(
    doesWords(cards[1].uses),
    "Tells you when something you described is said, sums it up and answers your questions.",
  );
});

test("speech models group the same way: one model for several languages is one card", () => {
  const jobs = [
    J("speech:pt", "Speech to text: Portuguese", [PARA, WHIS]),
    J("speech:es", "Speech to text: Spanish", [PARA, WHIS]),
  ];
  const cards = modelCards(jobs, startPicks(jobs));
  assert.equal(cards.length, 1);
  assert.equal(doesWords(cards[0].uses), "Writes down Portuguese and Spanish.");
  assert.deepEqual(
    cards[0].common.map((m) => m.id),
    ["Parakeet", "Whisper"],
  );
  assert.equal(
    withoutWords(cards[0].jobs),
    "Without it: nothing in Portuguese is written down; nothing in Spanish is written down. You can add it any time in Settings → Languages.",
  );
});

test("unticked: what then doesn't happen, from each job; switched off jobs stay on the card", () => {
  const off = his.map((j) => ({ ...j, declined: true }));
  const cards = modelCards(off, startPicks(off));
  assert.equal(cards.length, 1);
  assert.equal(cards[0].on, false);
  assert.equal(
    withoutWords(cards[0].jobs),
    "Without it: lines stay in the language they're heard in; alerts only on the words you choose; no summaries and no questions. You can add it any time in Settings → Languages.",
  );
  const one = [his[0], his[1], { ...his[2], declined: true }];
  const c = modelCards(one, startPicks(one))[0];
  assert.equal(c.on, true);
  assert.deepEqual(
    c.off.map((j) => j.id),
    ["summaries"],
    "said as Not for …, with Use it for that too",
  );
});

test("on this Mac: no tick, still what it does; a job this Mac can't do or that waits for a choice is a card without a model", () => {
  const here = his.map((j) => ({ ...j, state: "ready", models: [{ ...QWEN, installed: true }] }));
  const c = modelCards(here, startPicks(here))[0];
  assert.equal(c.model.installed, true);
  assert.equal(c.on, true);
  const odd = [
    J("translation", "Translated into your languages", [], {
      state: "needs_choice",
      words: "Translated into your languages: choose the languages you read first",
    }),
    J("summaries", "Summaries and questions", [QWEN], {
      state: "cant",
      words: "Summaries and questions: this Mac can't. It needs 16 GB of memory.",
    }),
  ];
  const cards = modelCards(odd, startPicks(odd));
  assert.deepEqual(
    cards.map((x) => [x.key, x.model]),
    [
      ["job:translation", null],
      ["job:summaries", null],
    ],
  );
});

test("a card's tick switches its jobs at the server: back on where off, off where no other model is picked", () => {
  const job = (id, o) => J(id, id, [QWEN, MAD], { declinable: true, declined: false, ...o });
  const jobs = [
    job("was-off", { declined: true }),
    job("only-this"),
    job("another-too"),
    job("fixed", { declinable: false }),
  ];
  const picks = { "only-this": ["Qwen"], "another-too": ["Qwen", "MADLAD"], fixed: ["Qwen"] };
  const ids = (on) => cardFlips(jobs, on, "Qwen", picks).map((j) => j.id);
  assert.deepEqual(ids(true), ["was-off"], "ticked: what was switched off comes back");
  assert.deepEqual(ids(false), ["only-this"], "unticked: never a job another model still does");
});

test("the switch is the server's own call, one per job, in order", async (t) => {
  const { declineJobs } = await import("../src/journey/state.ts");
  const sent = [];
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  globalThis.fetch = async (url, init) => {
    sent.push([init.method, url, init.body ?? null]);
    return new Response("{}", { status: 200 });
  };
  await declineJobs([{ id: "summaries" }, { id: "translation" }], true);
  await declineJobs([{ id: "summaries" }], false);
  assert.deepEqual(
    sent.map(([method, url, body]) => [method, url, JSON.parse(body)]),
    [
      ["POST", "/api/v1/setup/jobs/summaries", { declined: true }],
      ["POST", "/api/v1/setup/jobs/translation", { declined: true }],
      ["POST", "/api/v1/setup/jobs/summaries", { declined: false }],
    ],
  );
});

test("each job's own choice is one press away, and the press says whether it opens or closes it", () => {
  const opens = [apartWords(false, 1), apartWords(false, 2)];
  assert.notEqual(opens[0], opens[1], "with other models for all its jobs offered above, an or");
  for (const o of opens) assert.notEqual(apartWords(true, 2), o, "open, it says it closes");
  assert.equal(apartWords(true, 1), apartWords(true, 2));
});
