// Health says Wavescribe's own memory in one quiet line, and nothing for an older server.
import assert from "node:assert/strict";
import { test } from "node:test";
import { memoryLine } from "../src/manage/memory.ts";

const NB = " ";

test("the peak since start and the models' cache; what is in use is the Memory row's, not said twice", () => {
  const memory = {
    footprint_gb: 6.7,
    peak_footprint_gb: 11.0,
    mlx_active_gb: 4.9,
    mlx_cache_gb: 0.8,
    mlx_peak_gb: 10.0,
  };
  assert.equal(memoryLine(memory), `Memory: peak 11${NB}GB since start; models' cache 0.8${NB}GB.`);
});

test("one decimal, as the server rounds it, and no trailing .0", () => {
  const line = memoryLine({ footprint_gb: 1.0, peak_footprint_gb: 23.6, mlx_cache_gb: 0 });
  assert.equal(line, `Memory: peak 23.6${NB}GB since start; models' cache 0${NB}GB.`);
});

test("before a model on the graphics processor loads, no cache is said", () => {
  const memory = {
    footprint_gb: 0.3,
    peak_footprint_gb: 0.4,
    mlx_active_gb: null,
    mlx_cache_gb: null,
    mlx_peak_gb: null,
  };
  assert.equal(memoryLine(memory), `Memory: peak 0.4${NB}GB since start.`);
});

test("off macOS, only the peak is known", () => {
  assert.equal(
    memoryLine({ footprint_gb: null, peak_footprint_gb: 1.2 }),
    `Memory: peak 1.2${NB}GB since start.`,
  );
  assert.equal(
    memoryLine({ footprint_gb: null, peak_footprint_gb: null, mlx_cache_gb: 0.5 }),
    `Memory: models' cache 0.5${NB}GB.`,
  );
});

test("an older server sends no memory, or one that knows nothing: no line", () => {
  assert.equal(memoryLine(undefined), null);
  assert.equal(memoryLine(null), null);
  assert.equal(
    memoryLine({ footprint_gb: null, peak_footprint_gb: null, mlx_cache_gb: null }),
    null,
  );
  assert.equal(
    memoryLine({ footprint_gb: "6.7", peak_footprint_gb: -1, mlx_cache_gb: Number.NaN }),
    null,
  );
});

test("above this Mac's budget for Wavescribe, it says so after what is in use", () => {
  const memory = {
    footprint_gb: 11.2,
    peak_footprint_gb: 13.4,
    mlx_cache_gb: 1.0,
    budget_gb: 10.0,
    over_budget: true,
  };
  assert.equal(
    memoryLine(memory),
    `Memory: 11.2${NB}GB in use, more than this Mac's 10${NB}GB budget for Wavescribe, peak 13.4${NB}GB since start; models' cache 1${NB}GB.`,
  );
});

test("within the budget, or with no budget known, nothing about it", () => {
  const within = {
    footprint_gb: 6.7,
    peak_footprint_gb: 11.0,
    mlx_cache_gb: 0.8,
    budget_gb: 10.0,
    over_budget: false,
  };
  assert.equal(memoryLine(within), `Memory: peak 11${NB}GB since start; models' cache 0.8${NB}GB.`);
  assert.doesNotMatch(memoryLine({ ...within, budget_gb: null, over_budget: null }), /budget/);
  assert.doesNotMatch(
    memoryLine({ ...within, over_budget: "yes" }),
    /budget/,
    "only the server's true",
  );
  assert.doesNotMatch(memoryLine(within), /in use/);
});
