// The Behind note: the server's reason as a sentence, and "Too many stations" said once.
import assert from "node:assert/strict";
import { test } from "node:test";
import { behindLines } from "../src/reading/strings.ts";

test("a reason that names too many stations isn't followed by the same words", () => {
  const got = behindLines(5, "Too many stations for this Mac: translation is 5 minutes behind");
  assert.equal(got[1], "Too many stations for this Mac: translation is 5 minutes behind.");
  assert.equal(got[2], "Stop a station, or turn off translation for one.");
  assert.equal(got.join(" ").match(/Too many stations/g).length, 1);
});

test("another reason ends as a sentence, with the whole advice after it", () => {
  const got = behindLines(null, "Translation is 4 minutes behind");
  assert.equal(got[1], "Translation is 4 minutes behind.");
  assert.match(got[2], /^Too many stations for this Mac/);
});

test("no reason: how late and what to do", () => {
  assert.equal(behindLines(3, null).length, 2);
  assert.equal(behindLines(3, "Already a sentence.")[1], "Already a sentence.");
});
