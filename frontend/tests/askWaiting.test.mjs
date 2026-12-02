// Ask says why it waits while the built-in model loads (the stream's `waiting` event), in the
// server's sentence, where "Working out where to look…" stands, until the plan or text comes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const ask = readFileSync(new URL("../src/reading/Ask.tsx", import.meta.url), "utf8");

test("the waiting event's sentence stands in for the first line until anything else arrives", () => {
  assert.match(ask, /waiting\?: string \| null;/);
  assert.match(
    ask,
    /if \(name !== "waiting"\) turn\.waiting = null;\n\s+if \(name === "waiting"\)\s+turn\.waiting = typeof data\.says === "string" && data\.says\.trim\(\) \? data\.says : null;\n\s+else if \(name === "plan"\)/,
  );
  assert.match(
    ask,
    /\{t\.plan \? planLabel\(t\.plan\) : t\.done \? "" : t\.waiting \|\| "Working out where to look…"\}/,
  );
});
