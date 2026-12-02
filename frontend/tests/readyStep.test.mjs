// Ready: one row per goal with a short state, a thin bar while its download runs; a second goal
// on the same file says so; the heading from the state; what to press for what won't come by itself.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { readyHead, readyRows } from "../src/journey/words.ts";

const g = (id, verdict, missing = []) => ({
  id,
  name: `${id} goal`,
  verdict,
  words: `${id}: needs 5.5 GB more: the translator`,
  missing,
});
const M = (id, gb) => ({ kind: "model", id, name: id, size_gb: gb, noun: "the translator" });
const O = (id, gb, state = "missing", bytes = null, error = null) => ({
  id,
  name: id,
  size_gb: gb,
  why: "",
  state,
  bytes,
  total_bytes: bytes ? gb * 1e9 : null,
  error,
});
const run = (batches, current, done = []) => ({
  state: "running",
  batches,
  current,
  done,
  failed: [],
  refused: [],
});
const ALL = ["for", "you", "get", "radio", "ready"];
const two = [
  g("internet_stations", "ready_online"),
  g("translate", "needs_download", [M("big", 5.5)]),
  g("alerts", "ready"),
  g("summaries", "needs_download", [M("big", 5.5)]),
];

test("one file for two goals: the first row shows the download with its bar, the second says it is the same download, never the other goal's model", () => {
  const rows = readyRows(two, [O("big", 5.5, "downloading", 2.5e9)], run([["big"]], ["big"]));
  assert.deepEqual(
    rows.map((r) => [r.id, r.tone, r.words]),
    [
      ["internet_stations", "online", "needs the internet"],
      ["translate", "coming", "downloading · 2.5 GB of 5.5 GB"],
      ["alerts", "ready", "ready"],
      ["summaries", "coming", "same download as translations"],
    ],
  );
  assert.deepEqual(rows[1].bar, { done: 2.5, total: 5.5 });
  assert.equal(rows[3].bar, null);
  assert.ok(rows.every((r) => !/translator/.test(r.words)));
  const h = readyHead(rows, ALL);
  assert.equal(h.title, "Ready to start");
  assert.deepEqual(h.lead, ["Translations and summaries will start once the download finishes."]);
  assert.deepEqual(h.after, [
    "You can start now: Wavescribe carries on downloading. Keep the internet on until it finishes.",
    "After that everything here works with no internet, except internet stations.",
  ]);
});

test("two files: one downloading, one waiting its turn; their downloads finish", () => {
  const goals = [
    g("translate", "needs_download", [M("small", 2.8)]),
    g("summaries", "needs_download", [M("big", 5.5)]),
  ];
  const rows = readyRows(
    goals,
    [O("small", 2.8, "downloading", 0.9e9), O("big", 5.5)],
    run([["small"], ["big"]], ["small"]),
  );
  assert.deepEqual(
    rows.map((r) => r.words),
    ["downloading · 900 MB of 2.8 GB", "waiting to download · 5.5 GB"],
  );
  assert.equal(
    readyHead(rows, ALL).lead[0],
    "Translations and summaries will start once their downloads finish.",
  );
  assert.deepEqual(
    readyHead(rows, ALL).after[1],
    "After that everything here works with no internet.",
  );
});

test("failed, stopped, never started: Ready, without those, and the way back to Downloads", () => {
  const failed = readyRows(two, [O("big", 5.5, "failed", null, "the connection broke off")], {
    state: "done",
    batches: [["big"]],
    current: [],
    done: [],
    failed: [{ model: "big", state: "failed", error: "x" }],
    refused: [],
  });
  assert.equal(failed[1].words, "download failed");
  assert.equal(failed[3].words, "same download as translations");
  const h = readyHead(failed, ALL);
  assert.equal(h.title, "Ready, without translations and summaries");
  assert.deepEqual(h.lead, [
    "Go back to Downloads to get what's missing while the internet works.",
  ]);
  assert.deepEqual(h.after, ["What's ready works with no internet, except internet stations."]);
  assert.deepEqual(
    readyHead(failed, ["for", "you", "ready"]).lead,
    [],
    "a journey without Downloads never sends the person back to it",
  );
  assert.deepEqual(
    readyHead([], ["for", "you", "ready"]),
    {
      title: "Nothing chosen yet",
      lead: ["Go back to What for to choose what to listen to and what to do with it."],
      after: [],
      yes: true,
    },
    "no goal chosen: the way back to choose one, never to Downloads",
  );
  const stopped = readyRows(two, [O("big", 5.5, "missing", 2.1e9)], {
    state: "stopped",
    batches: [["big"]],
    current: [],
    done: [],
    failed: [{ model: "big", state: "stopped" }],
    refused: [],
  });
  assert.equal(stopped[1].words, "download stopped · 2.1 GB of 5.5 GB");
  assert.equal(
    readyRows(two, [O("big", 5.5)], null)[1].words,
    "not downloaded · 5.5 GB",
    "no room, or downloads skipped",
  );
});

test("switched off, a receiver missing, a choice missing, this Mac can't: each says what to press, once", () => {
  const rows = readyRows(
    [
      g("translate", "ready"),
      g("summaries", "declined"),
      g("fm_radio", "needs_receiver", [{ kind: "receiver", found: [{}] }]),
      g("alerts", "needs_choice"),
      g("air_sea", "cant", [{ kind: "cannot", words: "It needs 16 GB of memory." }]),
    ],
    [],
    null,
  );
  assert.deepEqual(
    rows.map((r) => r.words),
    [
      "ready",
      "switched off",
      "a receiver is plugged in: set it up",
      "choose the languages you read",
      "this Mac can't",
    ],
  );
  const h = readyHead(rows, ALL);
  assert.equal(
    h.title,
    "Ready, without summaries, FM and medium wave, alerts and aircraft and boats",
  );
  assert.deepEqual(h.lead, [
    "You switched it off: Settings → Languages brings it back.",
    "Go back to Receivers to set it up.",
    "Go back to Where you are to choose the languages you read.",
    "This Mac can't run aircraft and boats: it needs 16 GB of memory.",
  ]);
  assert.deepEqual(
    readyHead(rows, ["for", "ready"]).lead,
    [
      "You switched it off: Settings → Languages brings it back.",
      "This Mac can't run aircraft and boats: it needs 16 GB of memory.",
    ],
    "back only to the pages this journey has; Settings is always there",
  );
});

test("the page: rows with a native progress bar, the press buttons to the journey's own pages, a closed What's on this Mac, the list of what's still to come", () => {
  const j = readFileSync(new URL("../src/journey/Journey.tsx", import.meta.url), "utf8");
  assert.match(
    j,
    /\{r\.bar &&\s+\(?\s*<progress\s+max=\{r\.bar\.total \|\| 1\}\s+value=\{r\.bar\.done\}\s+aria-label=/,
  );
  assert.match(j, /<details className="jy-more jy-here">\s*<summary>What's on this Mac<\/summary>/);
  assert.match(
    j,
    /const coming = \(queue\?\.batches\?\.flat\(\) \|\| \[\]\)\.filter\(\(id\) => !done\.has\(id\)\);/,
  );
  assert.match(j, /<h2>Still to download, most useful first<\/h2>/);
  assert.match(
    j,
    /go=\{\(id\) => \{\s+const n = pages\.findIndex\(\(x\) => x\.id === id\);\s+return n < 0 \? null : \(\) => show\(n\);\s+\}\}/,
  );
});
