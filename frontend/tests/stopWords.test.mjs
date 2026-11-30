// What Stop Sound says once done.
import assert from "node:assert/strict";
import { test } from "node:test";
import { stoppedWords } from "../src/lib/stopWords.ts";

test("stop every sound names what stopped, or says nothing was playing", () => {
  assert.equal(stoppedWords(true, "Valley FM"), "Stopped Valley FM. Writing goes on.");
  assert.equal(stoppedWords(true, " "), "Stopped the sound. Writing goes on.");
  assert.equal(stoppedWords(false, ""), "Nothing is playing in this window.");
});
