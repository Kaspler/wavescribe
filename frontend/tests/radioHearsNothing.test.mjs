// A working receiver that hears nothing in broadcast FM: what the server says (hears_nothing), the
// one quiet sentence its lane, its chip and the simple list say, that a receiver in trouble says
// its trouble instead, and what a screen reader is told (once as it appears, nothing as it goes).
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";
import {
  HEARS_NOTHING_WORD,
  hearingNothing,
  hearsNothingNews,
  hearsNothingOf,
  hearsNothingSentence,
} from "../src/radio/words.ts";

const B = "Receiver B hears nothing here.";

test("the server's hears_nothing is read as it says, and anything else is nothing", () => {
  assert.deepEqual(hearsNothingOf({ since: 1800000000 }), { since: 1800000000 });
  // it says so without saying since when: still so
  assert.deepEqual(hearsNothingOf({}), { since: null });
  assert.deepEqual(hearsNothingOf({ since: "soon" }), { since: null });
  // absent, null, or not an object: nothing
  for (const x of [undefined, null, false, 0, "", "yes", true])
    assert.equal(hearsNothingOf(x), null, String(x));
});

test("one short sentence, never a verdict (the likely cause is the manual's), and a quiet word for the chip", () => {
  assert.equal(hearsNothingSentence("b"), B);
  assert.equal(HEARS_NOTHING_WORD, "hears nothing");
  assert.doesNotMatch(
    hearsNothingSentence("b") + HEARS_NOTHING_WORD,
    /broken|fault|error|fail|heard|encrypt|private|digital|safe|secure/i,
  );
});

test("only receivers that say so hear nothing, and one in trouble says its trouble instead", () => {
  const rxs = [
    { id: "a", hears_nothing: null },
    { id: "b", hears_nothing: { since: 1 } },
    { id: "c", hears_nothing: { since: 2 } },
    { id: "d" },
  ];
  assert.deepEqual(
    hearingNothing(rxs, () => false),
    ["b", "c"],
  );
  assert.deepEqual(
    hearingNothing(rxs, (id) => id === "c"),
    ["b"],
  );
  assert.deepEqual(
    hearingNothing([], () => false),
    [],
  );
});

test("a screen reader is told once as a receiver starts to hear nothing, and nothing as it stops", () => {
  assert.equal(hearsNothingNews([], ["b"]), B);
  // while it lasts, and as it goes: nothing
  assert.equal(hearsNothingNews(["b"], ["b"]), "");
  assert.equal(hearsNothingNews(["b"], []), "");
  // two at once, in one line, in order; one already so isn't told again
  assert.equal(hearsNothingNews([], ["c", "b"]), `${B} ${hearsNothingSentence("c")}`);
  assert.equal(hearsNothingNews(["b"], ["b", "c"]), hearsNothingSentence("c"));
});

/** The page's own modules import without extensions, as Vite resolves them. */
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

test("the radio view gives each receiver its hears_nothing, and none where the server doesn't say", async () => {
  const { radioView } = await import("../src/radio/data.ts");
  const base = {
    id: "a",
    center_mhz: 92,
    span_mhz: [90.8, 93.2],
    tunes_mhz: [[24, 1766]],
    stations: [],
  };
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [
        { ...base },
        { ...base, id: "b", hears_nothing: { since: 1800000000 } },
        { ...base, id: "c", hears_nothing: null },
      ],
    });
  const v = await radioView();
  assert.deepEqual(
    v.receivers.map((r) => [r.id, r.hears_nothing]),
    [
      ["a", null],
      ["b", { since: 1800000000 }],
      ["c", null],
    ],
  );
  assert.deepEqual(
    hearingNothing(v.receivers, () => false),
    ["b"],
  );
});
