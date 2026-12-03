// How long it's kept (Settings → Storage and privacy): speech audio is a number of days or Never,
// text a number of days or No age limit, as the server writes them ("never", "keep"), so 0 means
// nothing there. Save refuses 0, as the server does, and sends the words; an older server's 0
// still reads as what it meant.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  AUDIO_EMPTY,
  AUDIO_ZERO,
  TEXT_EMPTY,
  TEXT_ZERO,
  audioDaysOf,
  retentionBody,
  retentionForm,
  textDaysOf,
} from "../src/lib/retention.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const NOW = { recording: true, audio_days: 7, audio_max_gb: 2, text_days: 365, audio_off: null };

test("the server's words open the form ticked, and its days as numbers", () => {
  assert.deepEqual(retentionForm(NOW), {
    audioNever: false,
    audioDays: "7",
    audioGb: "2",
    textKeep: false,
    textDays: "365",
  });
  const words = retentionForm({
    recording: false,
    audio_days: "never",
    audio_max_gb: 2,
    text_days: "keep",
  });
  assert.deepEqual(words, {
    audioNever: true,
    audioDays: "",
    audioGb: "2",
    textKeep: true,
    textDays: "",
  });
  // an older server wrote 0 for both: read as what it meant
  assert.deepEqual(
    retentionForm({ recording: false, audio_days: 0, audio_max_gb: 2, text_days: 0 }),
    words,
  );
  assert.equal(audioDaysOf({ audio_days: "never" }), null);
  assert.equal(audioDaysOf({ audio_days: null }), null, "none recorded on this run");
  assert.equal(textDaysOf({ text_days: "keep" }), null);
  assert.equal(textDaysOf({ text_days: 30 }), 30);
});

test("Save sends Never and No age limit as the words, and days as numbers", () => {
  const f = retentionForm(NOW);
  assert.deepEqual(retentionBody(f, NOW), { audio_days: 7, audio_max_gb: 2, text_days: 365 });
  assert.deepEqual(retentionBody({ ...f, audioNever: true, textKeep: true }, NOW), {
    audio_days: "never",
    audio_max_gb: 2,
    text_days: "keep",
  });
  assert.deepEqual(retentionBody({ ...f, audioDays: "2.5", textDays: "30" }, NOW), {
    audio_days: 2.5,
    audio_max_gb: 2,
    text_days: 30,
  });
  assert.deepEqual(
    retentionBody({ ...f, audioDays: " ", textDays: "" }, NOW),
    { audio_days: 7, audio_max_gb: 2, text_days: 365 },
    "an emptied field keeps its value",
  );
  // this run records no speech audio (audio_off): its days aren't sent
  const off = {
    ...NOW,
    recording: false,
    audio_days: null,
    audio_max_gb: null,
    audio_off: "Recording was switched off…",
  };
  assert.deepEqual(retentionBody(retentionForm(off), off), {
    audio_days: null,
    audio_max_gb: null,
    text_days: 365,
  });
});

test("more days than the store keeps is refused with nothing sent, in the store's own words", async () => {
  const L = await import("../src/lib/retention.ts");
  const f = retentionForm(NOW);
  assert.deepEqual(retentionBody({ ...f, audioDays: "3651" }, NOW), { refused: L.AUDIO_TOO_LONG });
  assert.deepEqual(retentionBody({ ...f, textDays: "36500.5" }, NOW), { refused: L.TEXT_TOO_LONG });
  assert.equal(
    L.AUDIO_TOO_LONG,
    "Speech audio can be kept at most 3650 days, so nothing was changed.",
  );
  assert.equal(L.TEXT_TOO_LONG, "Text can be kept at most 36500 days, so nothing was changed.");
  // the most is sent as it is
  assert.deepEqual(retentionBody({ ...f, audioDays: "3650", textDays: "36500" }, NOW), {
    audio_days: 3650,
    audio_max_gb: 2,
    text_days: 36500,
  });
  // the most /api/v1 takes, which refuses more in a schema's words
  const api = JSON.parse(readFileSync(new URL("../../docs/openapi.json", import.meta.url), "utf8"));
  const body = api.paths["/api/v1/retention"].post.requestBody.content["application/json"].schema;
  assert.equal(body.properties.audio_days.maximum, L.AUDIO_DAYS_MAX);
  assert.equal(body.properties.text_days.maximum, L.TEXT_DAYS_MAX);
});

test("0 days is refused with nothing sent, and an emptied field with nothing to keep says so", () => {
  const f = retentionForm(NOW);
  for (const zero of ["0", "0.0", "-1"]) {
    assert.deepEqual(retentionBody({ ...f, audioDays: zero }, NOW), { refused: AUDIO_ZERO });
    assert.deepEqual(retentionBody({ ...f, textDays: zero }, NOW), { refused: TEXT_ZERO });
  }
  assert.equal(
    AUDIO_ZERO,
    "Days kept must be more than 0, so nothing was changed. To record no speech audio, tick Never.",
  );
  assert.equal(
    TEXT_ZERO,
    "Days kept must be more than 0, so nothing was changed. To keep text with no age limit, tick No age limit.",
  );
  // unticked with no number typed: nothing to keep, so it asks for one
  const words = { recording: false, audio_days: "never", audio_max_gb: 2, text_days: "keep" };
  const opened = retentionForm(words);
  assert.deepEqual(retentionBody({ ...opened, audioNever: false }, words), {
    refused: AUDIO_EMPTY,
  });
  assert.deepEqual(retentionBody({ ...opened, textKeep: false }, words), { refused: TEXT_EMPTY });
  assert.deepEqual(retentionBody({ ...opened, audioNever: false, audioDays: "3" }, words), {
    audio_days: 3,
    audio_max_gb: 2,
    text_days: "keep",
  });
});

test("the form offers Never and No age limit beside the days, and asks the server nothing it refuses", () => {
  const s = src("manage/Status.tsx");
  assert.match(s, /<Check checked=\{f\.audioNever\}.*>\s*Never\s*<\/Check>/);
  assert.match(s, /<Check checked=\{f\.textKeep\}.*>\s*No age limit\s*<\/Check>/);
  assert.match(s, /retentionBody\(f, r\)/);
  assert.doesNotMatch(s, /0 stops recording|0: no limit|no limit\./, "0 is no choice any more");
});
