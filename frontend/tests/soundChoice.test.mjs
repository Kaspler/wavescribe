// The Alert sound setting: four choices, Valve by default, and the two sounds of a family to
// hear before choosing it.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  SOUND_CHOICES,
  soundChoice,
  soundHint,
  soundUrl,
  soundsOf,
} from "../src/manage/soundChoice.ts";

test("the choices, in the order the setting shows them", () => {
  assert.deepEqual(
    SOUND_CHOICES.map((c) => c.label),
    ["Valve", "Wood", "System default", "None"],
  );
  assert.deepEqual(
    SOUND_CHOICES.map((c) => c.value),
    ["valve", "wood", "system", "none"],
  );
});

test("what the server says, or Valve when it says nothing it knows", () => {
  for (const v of ["valve", "wood", "system", "none"]) assert.equal(soundChoice(v), v);
  for (const v of [undefined, null, "", "Glass", 3])
    assert.equal(soundChoice(v), "valve", String(v));
});

test("each family has a high and a critical sound to play; the others have none", () => {
  assert.deepEqual(soundsOf("valve"), [
    ["valve-high", "High"],
    ["valve-critical", "Critical"],
  ]);
  assert.deepEqual(soundsOf("wood"), [
    ["wood-high", "High"],
    ["wood-critical", "Critical"],
  ]);
  assert.deepEqual(soundsOf("system"), []);
  assert.deepEqual(soundsOf("none"), []);
  assert.equal(soundUrl("wood-critical"), "/api/sounds/wood-critical.wav");
});

test("the hint says medium and below stay silent, and None says the notification still comes", () => {
  for (const c of ["valve", "wood", "system"])
    assert.match(soundHint(c), /Medium and low alerts and digests stay silent/);
  assert.match(soundHint("none"), /without a sound/);
});
