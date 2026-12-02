// Settings → Alerts: which languages each keyword rule matches, and the running stations' languages
// no keyword rule has words for (the rules view's `languages` and `uncovered`).
import assert from "node:assert/strict";
import { test } from "node:test";
import { matchesLine, uncoveredLines } from "../src/manage/coverage.ts";

const NAMES = { fr: "French", pt: "Portuguese", es: "Spanish", nl: "Dutch" };
const lang = (t) => NAMES[t] || t;
const STATIONS = { "radio-example": "Radio Example", coast: "Coast Line", harbour: "Harbour Talk" };
const station = (id) => STATIONS[id] || id;

test("a keyword rule says the languages it has words for, in their names", () => {
  assert.equal(matchesLine(["pt"], lang), "Matches: Portuguese");
  assert.equal(matchesLine(["es", "pt"], lang), "Matches: Spanish, Portuguese");
});

test("a rule with a pattern matches any language; one with no words yet matches none", () => {
  assert.equal(matchesLine(null, lang), "Matches: any language");
  assert.equal(matchesLine([], lang), "Matches: no language yet");
});

test("a server that doesn't say leaves the rule's line as it was", () => {
  assert.equal(matchesLine(undefined, lang), null);
});

test("an uncovered language names its first station and how many more", () => {
  const [one] = uncoveredLines(
    [{ language: "fr", stations: ["radio-example", "coast"] }],
    null,
    lang,
    station,
  );
  assert.equal(
    one.sentence,
    "No keyword rule matches French yet (Radio Example, and 1 more). Add words in French, or use a rule in words.",
  );
  assert.equal(one.lead, "No keyword rule matches French yet (Radio Example, and 1 more).");
  assert.equal(one.add, "Add words in French");
  assert.equal(one.words, true);
});

test("one station is named alone", () => {
  const [one] = uncoveredLines([{ language: "nl", stations: ["harbour"] }], null, lang, station);
  assert.equal(one.lead, "No keyword rule matches Dutch yet (Harbour Talk).");
});

test("a rule in words isn't offered while no model can read for one", () => {
  const [one] = uncoveredLines([{ language: "fr", stations: ["coast"] }], "no_llm", lang, station);
  assert.equal(one.words, false);
  assert.equal(
    one.sentence,
    "No keyword rule matches French yet (Coast Line). Add words in French.",
  );
});

test("one line per language, in the server's order; none when every language is covered", () => {
  const out = uncoveredLines(
    [
      { language: "fr", stations: ["coast"] },
      { language: "nl", stations: ["harbour", "radio-example", "x"] },
    ],
    undefined,
    lang,
    station,
  );
  assert.deepEqual(
    out.map((l) => l.language),
    ["fr", "nl"],
  );
  assert.equal(out[1].lead, "No keyword rule matches Dutch yet (Harbour Talk, and 2 more).");
  assert.deepEqual(uncoveredLines([], null, lang, station), []);
  assert.deepEqual(uncoveredLines(undefined, null, lang, station), []);
});

test("a station not known by name is named by its id", () => {
  const [one] = uncoveredLines([{ language: "pt", stations: ["unknown-id"] }], null, lang, station);
  assert.equal(one.lead, "No keyword rule matches Portuguese yet (unknown-id).");
});

test("while a word rule is made, it says which stations' languages it has no words for yet, since matching never translates", async () => {
  const { wordsGap } = await import("../src/manage/coverage.ts");
  const name = (t) => ({ es: "Spanish", fr: "French", de: "German" })[t] || t;
  assert.equal(
    wordsGap(["es", "fr"], [], false, name),
    null,
    "no words yet: the form's Needed says so",
  );
  assert.equal(
    wordsGap(["es", "fr"], ["es"], true, name),
    null,
    "a pattern matches in any language",
  );
  assert.equal(
    wordsGap(["es", "es", "auto"], ["es"], false, name),
    null,
    "every station's language has words",
  );
  assert.equal(
    wordsGap(["es", "fr"], ["es"], false, name),
    "It matches only in the languages it has words for: none yet in French, so French stations won't match it. Suggest in each language can fill them.",
  );
  assert.match(
    wordsGap(["es", "fr", "de"], ["en"], false, name),
    /none yet in Spanish, French and German, so stations speaking them won't match it/,
  );
});
