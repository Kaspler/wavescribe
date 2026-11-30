// A station's card asked for from elsewhere on the page: taken once, by its own station, never late.
import assert from "node:assert/strict";
import { test } from "node:test";
import { makeAsks } from "../src/shell/asks.ts";

test("an ask is taken once, by its own station", () => {
  const a = makeAsks(5000);
  a.ask("valley", true, 0);
  assert.equal(a.take("harbour", 10), null);
  assert.deepEqual(a.take("valley", 10), { edit: true });
  assert.equal(a.take("valley", 20), null);
});

test("an ask nobody took in time lapses; a newer one replaces it", () => {
  const a = makeAsks(5000);
  a.ask("valley", false, 0);
  assert.equal(a.take("valley", 6000), null);
  a.ask("valley", false, 0);
  a.ask("harbour", true, 100);
  assert.equal(a.take("valley", 200), null);
  assert.deepEqual(a.take("harbour", 1000), { edit: true });
});
