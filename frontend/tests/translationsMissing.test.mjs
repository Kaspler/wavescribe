// A station's missing translations: some or all of them, and all of them for want of a model.
import assert from "node:assert/strict";
import { test } from "node:test";
import { intoOthers, missingShare, missingTag } from "../src/manage/translationsMissing.ts";

const st = (o) => ({
  language: "es",
  translate_to: ["fr", "de"],
  translate_to_missing: [],
  mt_model: null,
  ...o,
});

test("nothing missing, or a station only listened to: no tag", () => {
  assert.equal(missingShare(st({})), "none");
  assert.equal(missingTag(st({})), null);
  assert.equal(missingTag(st({ translate_to_missing: ["fr"], listen_only: true })), null);
});

test("some languages missing: the tag stays as it was", () => {
  assert.equal(missingShare(st({ translate_to_missing: ["fr"], mt_model: "some-mt" })), "some");
  assert.equal(
    missingTag(st({ translate_to_missing: ["fr"], mt_model: "some-mt" })),
    "some translations missing",
  );
});

test("every language missing for want of a translation model: they wait for one", () => {
  assert.equal(missingShare(st({ translate_to_missing: ["fr", "de"] })), "all");
  assert.equal(
    missingTag(st({ translate_to_missing: ["fr", "de"] })),
    "translations wait for a model",
  );
  assert.equal(
    missingTag(st({ translate_to: ["fr"], translate_to_missing: ["fr"] })),
    "translations wait for a model",
    "one language, missing",
  );
  assert.equal(
    missingTag(st({ translate_to: ["es", "fr-CA"], translate_to_missing: ["fr"] })),
    "translations wait for a model",
    "its own language isn't one it is translated into, and a regional tag is its language",
  );
});

test("every language missing although a translator is there: it can't do them, no model is awaited", () => {
  assert.equal(
    missingTag(st({ translate_to_missing: ["fr", "de"], mt_model: "some-mt" })),
    "translations missing",
  );
});

test("translated into: not its own language, and nothing with translating off", () => {
  assert.deepEqual(intoOthers(st({ translate_to: ["es-MX", "fr"] })), ["fr"]);
  assert.deepEqual(intoOthers(st({ translate: false })), []);
  assert.deepEqual(intoOthers({ language: "es" }), []);
});
