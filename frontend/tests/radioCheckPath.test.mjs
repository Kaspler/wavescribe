// A receiver's check is asked where the server answers it: Check it and the folded receiver in the
// first run's Receivers step ask through the one path, and the API's table has it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { CHECK } from "../src/radio/setup/checkWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("a receiver's check is asked, run and stopped on a route the API has", () => {
  const row = src("lib/api-types.ts").match(new RegExp(`^  "${CHECK}": \\{([^}]*)\\};$`, "m"));
  assert.ok(row, `${CHECK} in the API's table`);
  for (const method of ["GET", "POST", "DELETE"]) assert.match(row[1], new RegExp(`\\b${method}:`));
});

test("Check it and a folded receiver ask the check through the one path", () => {
  const check = src("radio/setup/checkRun.ts");
  assert.equal(check.match(/v1\("(GET|POST|DELETE)", CHECK, \{ params: \{ id \} \}\)/g)?.length, 3);
  assert.match(src("radio/setup/Check.tsx"), /useCheck\(/);
  assert.match(src("radio/setup/OneByOne.tsx"), /askCheck\(rx\)/);
  for (const f of ["radio/setup/checkRun.ts", "radio/setup/Check.tsx", "radio/setup/OneByOne.tsx"])
    assert.doesNotMatch(src(f), /\/check[`"]/, `${f} spells the check's path itself`);
});
