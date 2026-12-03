// A line heard through hiss on a weak FM station (the flag `weak`) carries a quiet "weak signal"
// mark, once per run of such lines in a paragraph; Ask says how many it left out.
import assert from "node:assert/strict";
import { test } from "node:test";
import { resultOf } from "../src/lib/heard.ts";
import { weakSignal, weakStarts } from "../src/lib/weak.ts";
import { T } from "../src/reading/strings.ts";

test("the flag, among the others", () => {
  assert.equal(weakSignal({ flags: ["weak"] }), true);
  assert.equal(weakSignal({ flags: ["lang:es", "weak", "untranslated:en:remark"] }), true);
  assert.equal(weakSignal({ flags: ["lang:es"] }), false);
  assert.equal(weakSignal({ flags: ["weakness"] }), false, "only the whole flag");
  assert.equal(weakSignal({ flags: [] }), false);
  assert.equal(weakSignal({}), false);
});

test("the mark starts each run of weak lines, and only there", () => {
  const w = { flags: ["weak"] },
    c = { flags: [] };
  const para = [w, w, c, w, c, c, w, w, w];
  assert.deepEqual(
    para.map((_, i) => weakStarts(para, i)),
    [true, false, false, true, false, false, true, false, false],
  );
  assert.deepEqual(
    [c].map((_, i) => weakStarts([c], i)),
    [false],
  );
});

test("a search result carries the line's flags, and the mark goes by them", () => {
  // As GET /api/v1/search gives it: the line, and the text the words were found in.
  const hit = resultOf({
    utterance: {
      type: "utterance",
      id: 7,
      station: { id: "valley", name: "Valley FM" },
      time: "1970-01-01T00:16:40Z",
      t_start: 1000,
      language: "es",
      text: "…",
      translations: { en: "…" },
      flags: ["weak"],
      hits: [],
      audio: false,
    },
    snippet: "…",
    field: "translation",
    field_lang: "en",
  });
  assert.deepEqual(hit, {
    id: 7,
    station: "valley",
    t_start: 1000,
    language: "es",
    field: "translation",
    field_lang: "en",
    snippet: "…",
    text: "…",
    translations: { en: "…" },
    audio: false,
    flags: ["weak"],
  });
  assert.equal(weakSignal(hit), true);
  assert.equal(
    weakSignal({ ...hit, flags: undefined }),
    false,
    "a server from before says nothing",
  );
});

test("a phone row's last two lines: a run that began before them is marked on the first shown", () => {
  const w = { flags: ["weak"] },
    c = { flags: [] };
  const shown = [w, w, w].slice(-2);
  assert.deepEqual(
    shown.map((_, i) => weakStarts(shown, i)),
    [true, false],
  );
  const after = [w, c].slice(-2);
  assert.deepEqual(
    after.map((_, i) => weakStarts(after, i)),
    [true, false],
  );
  const late = [c, w].slice(-2);
  assert.deepEqual(
    late.map((_, i) => weakStarts(late, i)),
    [false, true],
  );
});

test("the words", () => {
  assert.equal(T.weakSignal, "weak signal");
  assert.match(T.weakSignalWhy, /^Heard through hiss: the FM signal was weak here/);
  assert.match(T.weakSignalWhy, /never raises an alert above low, and summaries leave it out\.$/);
  assert.equal(T.weakLeftOut(1), "1 weak-signal line left out");
  assert.equal(T.weakLeftOut(12), "12 weak-signal lines left out");
  assert.equal(T.weakLeftOut(1200), "1,200 weak-signal lines left out");
});
