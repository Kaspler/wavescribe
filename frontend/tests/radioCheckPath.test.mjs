// A receiver's check is asked where the server answers it: Check it and the folded receiver in the
// first run's Receivers step build the one path, and the server's routes take it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { checkPath } from "../src/radio/setup/checkWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const API = readFileSync(new URL("../../src/wavescribe/web/api.py", import.meta.url), "utf8");
// The server's /api/manage routes, as web/api.py adds them: [method, pattern].
const ROUTES = [...API.matchAll(/@route\(\s*"(\w+)",\s*r?"([^"]+)"\s*\)/g)].map(([, m, p]) => [
  m,
  new RegExp(`^/api/manage${p.replaceAll("(?P<", "(?<").replaceAll("\\\\", "\\")}$`),
]);
const answered = (method, path) =>
  ROUTES.some(([m, r]) => m === method && r.test(`/api/manage${path}`));

test("a receiver's check is asked, run and stopped on a route the server has", () => {
  for (const method of ["GET", "POST", "DELETE"])
    assert.ok(answered(method, checkPath("rx-b")), `${method} ${checkPath("rx-b")}`);
  assert.equal(checkPath("rx b"), "/radio/receivers/rx%20b/check");
});

test("Check it and a folded receiver ask the check through the one path", () => {
  for (const f of ["radio/setup/Check.tsx", "radio/setup/OneByOne.tsx"]) {
    const s = src(f);
    assert.match(s, /checkPath\(/, f);
    assert.doesNotMatch(s, /\/check`/, `${f} spells the check's path itself`);
  }
});
