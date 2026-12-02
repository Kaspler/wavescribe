// The trials in a status event (Hear it, before Keep): read as the server sends them.
import assert from "node:assert/strict";
import { test } from "node:test";
import { trialById, trialsOf } from "../src/lib/trials.ts";

const trial = (over = {}) => ({
  id: "trial.0a1b2c3d",
  url: "https://radio.example.test/live",
  name: "radio.example.test",
  from: "internet",
  written: false,
  audio_url: "/audio/trial.0a1b2c3d.pcm",
  state: "playing",
  stopped: null,
  error: null,
  started: 1764300000,
  listeners: 1,
  ...over,
});

test("a status without trials says nothing of them; an empty list is none", () => {
  assert.equal(trialsOf(undefined), null);
  assert.equal(trialsOf(null), null);
  assert.equal(trialsOf({}), null); // an older server, or another machine's status
  assert.equal(trialsOf({ trials: null }), null);
  assert.deepEqual(trialsOf({ trials: [] }), []);
});

test("trials are kept as sent, in order; what isn't one is left out", () => {
  const stopped = trial({
    id: "trial.ffff0000",
    state: "stopped",
    stopped: "failed",
    error: "Connection refused",
  });
  const got = trialsOf({
    trials: [stopped, null, 3, { id: "x" }, trial({ state: "nonsense" }), trial()],
  });
  assert.deepEqual(got, [stopped, trial()]);
});

test("a trial is found by its id, and a gone one is null", () => {
  const list = trialsOf({ trials: [trial()] });
  assert.equal(trialById(list, "trial.0a1b2c3d")?.name, "radio.example.test");
  assert.equal(trialById(list, "trial.99999999"), null);
  assert.equal(trialById(null, "trial.0a1b2c3d"), null);
  assert.equal(trialById(list, null), null);
});
