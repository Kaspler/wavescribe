// Earlier: the days the shown stations have text on, their names, the parts of a day, where it
// opens, and the sentence on how long text and sound are kept. Moments are made in the test's own
// time zone, as the page makes them in the browser's.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  clockOf,
  dateOf,
  dayWords,
  keptWords,
  mergeDays,
  minutesFrom,
  minutesOf,
  momentOf,
  openingMoment,
  partOf,
} from "../src/shell/moments.ts";

test("a day and a time of day make a moment, and back", () => {
  const t = momentOf("2026-11-27", 18 * 60 + 30);
  assert.equal(dateOf(t), "2026-11-27");
  assert.equal(minutesOf(t), 18 * 60 + 30);
  assert.equal(clockOf(18 * 60 + 30), "18:30");
  assert.equal(minutesFrom("7:05"), 7 * 60 + 5);
  assert.equal(minutesFrom("24:00"), null);
  assert.equal(minutesFrom("soon"), null);
});

test("the shown stations' days, merged, newest first", () => {
  const a = [
    { date: "2026-11-26", first: 10, last: 20 },
    { date: "2026-11-27", first: 30, last: 40 },
  ];
  const b = [
    { date: "2026-11-27", first: 25, last: 45 },
    { date: "2026-11-25", first: 1, last: 2 },
  ];
  assert.deepEqual(mergeDays([a, b]), [
    { date: "2026-11-27", first: 25, last: 45 },
    { date: "2026-11-26", first: 10, last: 20 },
    { date: "2026-11-25", first: 1, last: 2 },
  ]);
  assert.deepEqual(mergeDays([]), []);
});

test("a day's name", () => {
  const now = momentOf("2026-11-28", 9 * 60);
  assert.equal(dayWords("2026-11-28", now), "Today");
  assert.equal(dayWords("2026-11-27", now), "Yesterday");
  assert.equal(dayWords("2026-11-26", now), "Thu 26 Nov");
  assert.equal(
    dayWords("2026-11-27", momentOf("2026-11-28", 0)),
    "Yesterday",
    "just after midnight",
  );
});

test("the part of the day a time falls in", () => {
  assert.equal(partOf(8 * 60), "Morning");
  assert.equal(partOf(13 * 60), "Afternoon");
  assert.equal(partOf(18 * 60 + 30), "Evening");
  assert.equal(partOf(23 * 60), "Night");
  assert.equal(partOf(2 * 60), "Night", "after midnight is still the night");
});

test("Earlier opens an hour ago with text today, else at the end of the newest day", () => {
  const now = momentOf("2026-11-28", 15 * 60);
  const today = { date: "2026-11-28", first: momentOf("2026-11-28", 6 * 60), last: now - 60 };
  assert.equal(openingMoment([today], now), now - 3600);
  assert.equal(
    openingMoment([{ ...today, first: now - 600 }], now),
    now - 600,
    "not before today's first line",
  );
  const older = { date: "2026-11-26", first: 1, last: momentOf("2026-11-26", 22 * 60) };
  assert.equal(openingMoment([older], now), older.last);
  assert.equal(openingMoment([], now), now - 3600);
});

test("how long text and sound are kept, in words", () => {
  assert.equal(
    keptWords({ text_days: 365, audio_days: 30, audio_max_gb: 2, recording: true }),
    "Text is kept 365 days; the sound of speech 30 days, or until it fills 2 GB.",
  );
  assert.equal(
    keptWords({ text_days: "keep", audio_days: 7, audio_max_gb: 0, recording: true }),
    "Text is kept with no age limit; the sound of speech 7 days.",
  );
  assert.equal(
    keptWords({ text_days: 0, audio_days: 7, audio_max_gb: 0, recording: true }),
    "Text is kept with no age limit; the sound of speech 7 days.",
    "an older server's 0: the same",
  );
  assert.equal(
    keptWords({ text_days: 30, audio_days: "never", audio_max_gb: 2, recording: false }),
    "Text is kept 30 days; the sound of speech isn't kept, so lines don't play.",
  );
  assert.equal(
    keptWords({ text_days: 30, audio_days: null, audio_max_gb: null, recording: false }),
    "Text is kept 30 days; the sound of speech isn't kept, so lines don't play.",
  );
  assert.equal(
    keptWords({ text_days: 1, audio_days: 0, recording: true }),
    "Text is kept 1 day; the sound of speech isn't kept, so lines don't play.",
  );
  assert.equal(keptWords(null), null);
});
