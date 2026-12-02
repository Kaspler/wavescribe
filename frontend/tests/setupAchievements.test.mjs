// My setup's achievements: shown as the server sends them, or not at all.
import assert from "node:assert/strict";
import { test } from "node:test";
import { achievementsFrom } from "../src/radio/setup/achievements.ts";

const six = [
  {
    id: "first_words",
    title: "First words written",
    takes: "A line written down.",
    reached_at: 1764303120.5,
  },
  { id: "name_off_the_air", title: "A name off the air", takes: "A name read.", reached_at: null },
  { id: "two_receivers", title: "Two receivers at once", takes: "Two at once.", reached_at: null },
  { id: "amateurs_talking", title: "Amateurs talking", takes: "Amateur radio.", reached_at: null },
  {
    id: "first_translation",
    title: "A first translation",
    takes: "A translation.",
    reached_at: 1764300000,
  },
  { id: "up_with_the_birds", title: "Up with the birds", takes: "Early.", reached_at: null },
];

test("the server's six, in its order and words", () => {
  const got = achievementsFrom({ achievements: six });
  assert.deepEqual(
    got.map((a) => a.id),
    six.map((a) => a.id),
  );
  assert.equal(got[0].reached_at, 1764303120.5);
  assert.equal(got[1].reached_at, null);
  assert.equal(got[4].title, "A first translation");
});

test("nothing it can't read: the section stays away", () => {
  assert.equal(achievementsFrom(null), null);
  assert.equal(achievementsFrom({}), null);
  assert.equal(achievementsFrom({ achievements: [] }), null);
  assert.equal(achievementsFrom({ achievements: [{ id: "x", title: 3, takes: "t" }] }), null);
});

test("a time it can't read counts as not reached", () => {
  const got = achievementsFrom({
    achievements: [{ id: "a", title: "A", takes: "t", reached_at: "soon" }],
  });
  assert.equal(got[0].reached_at, null);
});
