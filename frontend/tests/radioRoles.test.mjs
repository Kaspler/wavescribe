// What a receiver is for, as its role picker posts it (POST /receivers/<id>/role): choosing the
// role its default is sends null, so it goes back to following the default, which changes with
// its stations; any other choice is sent as itself. Rows as the server lists receivers.
import assert from "node:assert/strict";
import { test } from "node:test";
import { roleOf, roleToSend } from "../src/radio/setup/cardWords.ts";

/** The body the picker posts when `chosen` is picked on receiver row `d`. */
const posted = (chosen, d) => JSON.parse(JSON.stringify({ role: roleToSend(chosen, d) }));

const chose = { id: "b", role: "look", role_default: false, role_when_default: "stations" };
const onDefault = { id: "a", role: "both", role_default: true, role_when_default: "both" };

test("choosing the role the default is posts null, back to the default", () => {
  assert.deepEqual(posted("stations", chose), { role: null });
});

test("any other role is posted as itself, chosen", () => {
  assert.deepEqual(posted("both", chose), { role: "both" });
  assert.deepEqual(posted("look", onDefault), { role: "look" });
  assert.deepEqual(posted("stations", onDefault), { role: "stations" });
});

test("the role shown is the one it has, else the one its default is", () => {
  assert.equal(roleOf(chose), "look");
  assert.equal(roleOf({ role_when_default: "stations" }), "stations");
  assert.equal(roleOf(undefined), "both");
});
